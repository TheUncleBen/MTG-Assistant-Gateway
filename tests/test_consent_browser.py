from __future__ import annotations

import glob
import json
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from mtg_gateway.app import create_app
from mtg_gateway.db import Database
from mtg_gateway.oidc import OIDCClient, pkce_pair

from .conftest import (
    CLIENT_ID,
    CLIENT_SECRET,
    IDP,
    FakeIdP,
    guard_page_focused,
    guard_ready_for_tap,
    make_settings,
)
from .test_cimd import CLIENT_URL, DocHost, document
from .test_scan_browser import _free_port, _serve
from .waits import open_page

pytest.importorskip("playwright")


def _chromium_path() -> str | None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        if Path(p.chromium.executable_path).exists():
            return None
    for pattern in ("/opt/pw-browsers/chromium-*/chrome-linux/chrome", "/usr/bin/chromium*"):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return "missing"


async def _outside(request: Request) -> Response:
    return PlainTextResponse(f"outside:{request.url.path}")


class _LocalIdP(FakeIdP):
    def __init__(self, authorize_url: str) -> None:
        super().__init__()
        self.authorize_url = authorize_url

    async def discovery(self, req: Request) -> Response:
        data = await super().discovery(req)
        body = json.loads(data.body)
        body["authorization_endpoint"] = self.authorize_url
        return JSONResponse(body)


class Server:
    def __init__(self, tmp_path: Path):
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.outside_port = _free_port()
        self.outside = f"http://127.0.0.1:{self.outside_port}"
        self.redirect = f"{self.outside}/cb"
        settings = make_settings(
            tmp_path, public_url=self.base, allowed_hosts=["127.0.0.1", f"127.0.0.1:{self.port}"]
        )
        self.db = Database(settings.db_path)
        self.idp = _LocalIdP(f"{self.outside}/application/o/authorize/")
        idp_http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.idp.app), base_url="https://idp.test"
        )
        oidc = OIDCClient(
            IDP, CLIENT_ID, CLIENT_SECRET, settings.callback_url, settings.oidc_scopes, http=idp_http
        )
        self.docs = DocHost()
        self.docs.serve(body=document(redirect_uris=[self.redirect]))
        self.app = create_app(settings, db=self.db, oidc=oidc, cimd=self.docs.fetcher())
        outside_app = Starlette(routes=[Route("/{rest:path}", _outside, methods=["GET"])])
        self.servers = [
            uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning")),
            uvicorn.Server(
                uvicorn.Config(outside_app, host="127.0.0.1", port=self.outside_port, log_level="warning")
            ),
        ]
        self.threads = [
            threading.Thread(target=_serve(s, port), daemon=True)
            for s, port in zip(self.servers, (self.port, self.outside_port), strict=True)
        ]

    def start(self) -> None:
        for t in self.threads:
            t.start()
        for url in (f"{self.base}/healthz", f"{self.outside}/healthz"):
            for _ in range(100):
                try:
                    if httpx.get(url, timeout=1).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.1)
            else:
                raise RuntimeError(f"{url} did not come up")

    def stop(self) -> None:
        for s in self.servers:
            s.should_exit = True
        for t in self.threads:
            t.join(timeout=10)

    def authorize_url(self) -> str:
        _verifier, challenge = pkce_pair()
        q = {
            "client_id": CLIENT_URL,
            "redirect_uri": self.redirect,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "cs1",
        }
        return f"{self.base}/authorize?" + "&".join(
            f"{k}={httpx.QueryParams({k: v})[k]}" for k, v in q.items()
        )


def _unlock(page) -> None:
    page.wait_for_selector("form.guarded")
    page.mouse.move(5, 5)
    page.mouse.move(60, 90, steps=5)


def _chromium_or_skip() -> str | None:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


def _launch(p, exe: str | None):
    args = ["--disable-features=IsolateSandboxedIframes"]
    if exe:
        return p.chromium.launch(executable_path=exe, args=["--no-sandbox", *args])
    return p.chromium.launch(args=args)


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def test_consent_buttons_navigate_off_site(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")

    with sync_playwright() as p:
        browser = (
            p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        )
        try:
            page = browser.new_page()
            console: list[str] = []
            page.on("console", lambda m: console.append(m.text))

            open_page(page, server.authorize_url(), idle=False)
            assert "Example Assistant" in page.content()
            _unlock(page)
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
            assert "outside:/application/o/authorize/" in page.content()

            open_page(page, server.authorize_url(), idle=False)
            _unlock(page)
            page.get_by_role("button", name="Deny").click()
            page.wait_for_url(f"{server.outside}/cb**", timeout=10_000)
            parsed = urlparse(page.url)
            assert f"{parsed.scheme}://{parsed.netloc}{parsed.path}" == server.redirect
            q = parse_qs(parsed.query)
            assert q["error"] == ["access_denied"] and q["state"] == ["cs1"]
            assert not [m for m in console if "form-action" in m or "Refused" in m], console
        finally:
            browser.close()


APPROVE = "form.guarded button[value=approve]"


def test_consent_click_guard_defeats_a_double_click_swap(server: Server) -> None:
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_page()
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            assert page.is_disabled(APPROVE)
            page.locator(APPROVE).scroll_into_view_if_needed()
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            guard_page_focused(page)
            page.evaluate(
                "() => { window.dispatchEvent(new Event('blur')); window.__swappedAt = performance.now(); }"
            )
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_timeout(400)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            since = page.evaluate("() => performance.now() - window.__swappedAt")
            assert page.is_disabled(APPROVE), f"unlocked {since:.0f} ms after the swap"
            page.mouse.move(10, 10)
            page.mouse.move(80, 120, steps=4)
            expect(page.locator(APPROVE)).to_be_enabled(timeout=5000)
            page.evaluate("window.dispatchEvent(new Event('blur'))")
            assert page.is_disabled(APPROVE)
            assert not [e for e in errors if "Content Security Policy" in e or "Refused" in e], errors
        finally:
            browser.close()


class _Clock:
    def __init__(self) -> None:
        self.now = time.time()

    def time(self) -> float:
        return self.now


def test_consent_page_without_javascript_enforces_a_minimum_delay(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    from playwright.sync_api import sync_playwright

    from mtg_gateway import clickguard

    clock = _Clock()
    monkeypatch.setattr(clickguard, "time", clock)
    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(java_script_enabled=False).new_page()
            open_page(page, server.authorize_url(), idle=False)
            assert not page.locator("form.guarded").is_visible()
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_load_state()
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            clock.now += clickguard.MIN_FORM_AGE - 0.05
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_load_state()
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            clock.now += 1.2
            page.get_by_role("button", name="Approve and sign in").click()
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()


def test_consent_on_a_phone_unlocks_with_a_first_tap(server: Server) -> None:
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(has_touch=True, is_mobile=True).new_page()
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            page.wait_for_timeout(1000)
            guard_ready_for_tap(page)
            page.wait_for_timeout(1000)
            page.locator(APPROVE).scroll_into_view_if_needed()
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.touchscreen.tap(x, y)
            page.wait_for_timeout(100)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            expect(page.locator(APPROVE)).to_be_enabled(timeout=5000)
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()


def test_consent_unlocking_tap_is_swallowed_even_when_its_click_comes_late(server: Server) -> None:
    from playwright.sync_api import expect, sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            page = browser.new_context(has_touch=True, is_mobile=True).new_page()
            open_page(page, server.authorize_url(), idle=False)
            page.wait_for_selector(APPROVE)
            page.wait_for_timeout(1000)
            guard_page_focused(page)
            page.evaluate(
                "(sel) => { window.dispatchEvent(new Event('blur'));"
                " const b = document.querySelector(sel);"
                " for (const t of ['touchstart', 'touchend'])"
                " b.dispatchEvent(new TouchEvent(t, {bubbles: true, cancelable: true})); }",
                APPROVE,
            )
            expect(page.locator(APPROVE)).to_be_enabled()
            page.evaluate("(sel) => document.querySelector(sel).click()", APPROVE)
            page.wait_for_timeout(300)
            assert page.url.startswith(f"{server.base}/authorize/confirm"), page.url
            page.locator(APPROVE).scroll_into_view_if_needed()
            box = page.locator(APPROVE).bounding_box()
            assert box is not None
            page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_url(f"{server.outside}/application/o/authorize/**", timeout=10_000)
        finally:
            browser.close()
