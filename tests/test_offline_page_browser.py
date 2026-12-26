from __future__ import annotations

import os
import signal
import socket
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from .test_scan_browser import _chromium_path, _free_port, _held_socket
from .test_suggest_browser import Server
from .waits import open_page, reload_page

pytest.importorskip("playwright")


class Relay:
    def __init__(self, target: int) -> None:
        self.target = target
        self.port = _free_port()
        self.up = True
        self.refuse: bytes | None = None
        self.live: set[socket.socket] = set()
        self._stop = False
        self._sock = _held_socket(self.port)
        self._sock.listen(64)
        self._sock.settimeout(0.1)
        threading.Thread(target=self._loop, daemon=True).start()

    def cut(self) -> None:
        self.up = False
        for c in list(self.live):
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def restore(self) -> None:
        self.up = True

    def close(self) -> None:
        self._stop = True
        self.cut()

    def _loop(self) -> None:
        while not self._stop:
            try:
                c, _ = self._sock.accept()
            except (TimeoutError, OSError):
                continue
            if not self.up:
                c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
                c.close()
                continue
            threading.Thread(target=self._pipe, args=(c,), daemon=True).start()
        self._sock.close()

    def _pipe(self, c: socket.socket) -> None:
        try:
            u = socket.create_connection(("127.0.0.1", self.target))
        except OSError:
            c.close()
            return
        self.live.update((c, u))

        def pump(a: socket.socket, b: socket.socket) -> None:
            try:
                while data := a.recv(65536):
                    if a is c and self.refuse and self.refuse in data:
                        a.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\x01\x00\x00\x00\x00\x00\x00\x00")
                        break
                    b.sendall(data)
            except OSError:
                pass
            finally:
                for x in (a, b):
                    try:
                        x.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    self.live.discard(x)

        threading.Thread(target=pump, args=(c, u), daemon=True).start()
        pump(u, c)


@pytest.fixture
def served(tmp_path: Path):
    s = Server(tmp_path)
    relay = Relay(s.port)
    s.app.state.gateway.settings.allowed_hosts.append(f"127.0.0.1:{relay.port}")
    s.start()
    try:
        yield s, relay, f"http://127.0.0.1:{relay.port}"
    finally:
        relay.close()
        s.stop()


def _offline(page) -> bool:
    return page.title().startswith("You're offline")


STUCK_AFTER = 180


def _kill_children() -> None:
    me = str(os.getpid())
    for d in Path("/proc").glob("[0-9]*"):
        try:
            ppid = (d / "stat").read_text().rsplit(")", 1)[1].split()[1]
        except (OSError, IndexError):
            continue
        if ppid == me:
            try:
                os.kill(int(d.name), signal.SIGKILL)
            except OSError:
                pass


class Steps:
    def __init__(self) -> None:
        self.now = "starting Chromium"


def _drive(served, run: Callable[[Any, Any, str, Relay, Steps], None]) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    server, relay, base = served
    sid = server.sign_in()
    steps = Steps()
    stuck = threading.Event()

    def give_up() -> None:
        stuck.set()
        _kill_children()

    watchdog = threading.Timer(STUCK_AFTER, give_up)
    watchdog.daemon = True
    watchdog.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            ctx = browser.new_context()
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": base}])
            page = ctx.new_page()
            page.set_default_timeout(15_000)
            steps.now = "first load and the service worker getting ready"
            open_page(page, f"{base}/decks", idle=False)
            ready = (
                "Promise.race([navigator.serviceWorker.ready.then(() => true),"
                " new Promise(r => setTimeout(() => r(false), 15000))])"
            )
            assert page.evaluate(ready), "the service worker never became ready"
            open_page(page, f"{base}/decks", idle=False)
            assert page.evaluate("!!navigator.serviceWorker.controller")
            run(page, ctx, base, relay, steps)
            steps.now = "closing Chromium"
            browser.close()
    except Exception:
        if stuck.is_set():
            pytest.fail(f"stuck for {STUCK_AFTER} s during: {steps.now}")
        raise
    finally:
        watchdog.cancel()
    assert not stuck.is_set(), f"stuck for {STUCK_AFTER} s during: {steps.now}"


def _wait_for_title(page, start: str, timeout_ms: int) -> None:
    page.wait_for_function(
        "t => document.readyState !== 'loading' && document.title.startsWith(t)",
        arg=start,
        timeout=timeout_ms,
    )


def test_one_reload_after_the_connection_returns_loads_the_page(served) -> None:
    def run(page, ctx, base: str, relay: Relay, steps: Steps) -> None:
        steps.now = "the gateway cut off, then back"
        relay.cut()
        open_page(page, f"{base}/history", idle=False)
        assert _offline(page)
        relay.restore()
        reload_page(page, idle=False)
        assert page.title().startswith("Assistant: History"), page.title()

        steps.now = "the Try again link"
        relay.cut()
        open_page(page, f"{base}/history", idle=False)
        assert _offline(page)
        relay.restore()
        with page.expect_navigation():
            page.get_by_role("link", name="Try again").click()
        assert page.title().startswith("Assistant: History"), page.title()

        steps.now = "the browser stopping the idle worker while offline"
        cdp = ctx.new_cdp_session(page)
        cdp.send("ServiceWorker.enable")
        relay.cut()
        open_page(page, f"{base}/decks", idle=False)
        assert _offline(page)
        cdp.send("ServiceWorker.stopAllWorkers")
        relay.restore()
        reload_page(page, idle=False)
        assert page.title().startswith("My decks"), page.title()

    _drive(served, run)


CHECK_EVERY = 5.0


def test_the_offline_page_reloads_itself_once_the_connection_is_back(served) -> None:

    def run(page, ctx, base: str, relay: Relay, steps: Steps) -> None:
        steps.now = "the browser offline, then online again"
        ctx.set_offline(True)
        open_page(page, f"{base}/history", idle=False)
        assert _offline(page)
        ctx.set_offline(False)
        _wait_for_title(page, "Assistant: History", int((CHECK_EVERY - 1) * 1000))

        steps.now = "the gateway checked every few seconds while cut off"
        checks: list[float] = []
        page.on("request", lambda r: checks.append(time.monotonic()) if r.url.endswith("/healthz") else None)
        relay.cut()
        open_page(page, f"{base}/history", idle=False)
        assert _offline(page)
        shown = time.monotonic()
        page.wait_for_timeout(2 * CHECK_EVERY * 1000 + 1500)
        assert _offline(page), page.title()
        assert 2 <= len(checks) <= 3, [round(t - shown, 1) for t in checks]
        assert all(b - a >= CHECK_EVERY - 1 for a, b in zip(checks, checks[1:], strict=False)), checks

        steps.now = "the gateway back: the page loads by itself"
        relay.restore()
        _wait_for_title(page, "Assistant: History", int((CHECK_EVERY + 6) * 1000))
        after = len(checks)
        page.wait_for_timeout(CHECK_EVERY * 1000 + 1000)
        assert len(checks) == after, "the checks went on after the page had loaded"

    _drive(served, run)


def test_the_worker_keeps_trying_a_failed_load_for_about_five_seconds(served) -> None:

    def run(page, ctx, base: str, relay: Relay, steps: Steps) -> None:
        steps.now = "a 2.5 s drop during a page load"
        relay.cut()
        back = threading.Timer(2.5, relay.restore)
        back.start()
        try:
            open_page(page, f"{base}/history", idle=False)
        finally:
            back.cancel()
            relay.restore()
        assert page.title().startswith("Assistant: History"), page.title()

        steps.now = "a longer cut shows the offline page after the tries"
        relay.cut()
        started = time.monotonic()
        open_page(page, f"{base}/history", idle=False)
        took = time.monotonic() - started
        assert _offline(page)
        assert 4.0 <= took <= 12.0, took
        relay.restore()

    _drive(served, run)


def test_a_browser_that_knows_it_is_offline_gets_the_offline_page_at_once(served) -> None:

    def run(page, ctx, base: str, relay: Relay, steps: Steps) -> None:
        steps.now = "the browser offline"
        ctx.set_offline(True)
        started = time.monotonic()
        open_page(page, f"{base}/history", idle=False)
        took = time.monotonic() - started
        assert _offline(page)
        assert took < 2.5, took
        steps.now = "back online: the page loads by itself"
        ctx.set_offline(False)
        _wait_for_title(page, "Assistant: History", int((CHECK_EVERY - 1) * 1000))

    _drive(served, run)


def test_a_page_that_keeps_failing_is_reloaded_three_times_at_most(served) -> None:

    def run(page, ctx, base: str, relay: Relay, steps: Steps) -> None:
        loads: list[float] = []
        page.on("load", lambda: loads.append(time.monotonic()))
        steps.now = "a page that keeps failing while /healthz answers"
        relay.refuse = b"GET /history "
        open_page(page, f"{base}/history", idle=False)
        assert _offline(page)
        deadline = time.monotonic() + 4 * 2 * (CHECK_EVERY + 1) + 10
        while len(loads) < 4 and time.monotonic() < deadline:
            page.wait_for_timeout(500)
        assert len(loads) == 4, len(loads)
        page.wait_for_function("() => document.readyState === 'complete'")
        page.wait_for_timeout(2 * (CHECK_EVERY + 1) * 1000 + 2000)
        assert len(loads) == 4, len(loads)
        assert _offline(page), page.title()
        steps.now = "Try again once the page loads"
        relay.refuse = None
        with page.expect_navigation():
            page.get_by_role("link", name="Try again").click()
        assert page.title().startswith("Assistant: History"), page.title()

    _drive(served, run)
