"""0.7.48 loop pass 3, F1 (IR-50): a browser check measures the finished page.

On a starved CI runner Playwright's "networkidle" returned with the document still loading, so the
UI matrix measured pages before site.css applied (a title at the browser's 2em of a 16 px root, 32
px, instead of the site's 28 px; facts lines with no dots), and a page still being read from
Archidekt can be measured on its "being read" frame or halfway through the reload that replaces
it. tests/waits.py open_page waits for the finished page; tests/test_page_ready_rule.py keeps every
browser test on it. Here the browser's CPU is slowed 30x, as the review reproduced it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mtg_gateway import latepage

from .test_overflow_sweep_browser import _seed
from .test_overflow_sweep_browser import server as _sweep_server
from .test_scan_browser import _chromium_path
from .waits import open_page

pytest.importorskip("playwright")

server = _sweep_server

PROBE = """() => ({ready: document.readyState, late: !!document.querySelector('[data-late]'),
  root: getComputedStyle(document.documentElement).fontSize,
  preload: document.documentElement.classList.contains('preload'),
  sheets: [...document.querySelectorAll('link[rel=stylesheet]')].every(l => l.sheet),
  h1: (h => h ? getComputedStyle(h).fontSize : null)(document.querySelector('main h1'))})"""

TRIES = 5


def _exe() -> str | None:
    exe = _chromium_path()  # outside sync_playwright: it starts its own
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


def _browser(p, exe: str | None):  # noqa: ANN001, ANN202
    return p.chromium.launch(**({"executable_path": exe} if exe else {}), args=["--no-sandbox"])


def _slow_page(browser, s, sid: str, *, block_check: bool = False):  # noqa: ANN001, ANN202
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
    if block_check:  # the deck page's /check long-poll would keep the network busy
        ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda r: r.abort())
    page = ctx.new_page()
    ctx.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": 30.0})
    return ctx, page


def test_open_page_returns_on_the_styled_page_when_the_browser_is_slow(server) -> None:  # noqa: ANN001
    """On 34e3c79 the old open (goto with "networkidle") returned 6 of 6 times with the package
    page still "loading" at this slow-down (FIX-LOG, F1)."""
    from playwright.sync_api import sync_playwright

    exe = _exe()
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    with sync_playwright() as p:
        browser = _browser(p, exe)
        for _ in range(TRIES):
            ctx, page = _slow_page(browser, server, sid)
            r = open_page(page, f"{server.base}/decks/42/package", timeout=120_000)
            got = page.evaluate(PROBE)
            assert r is not None and r.status == 200
            assert got["ready"] == "complete" and got["sheets"] and not got["preload"], got
            assert got["root"] == "14px", got  # site.css is applied: the site's root size
            ctx.close()
        browser.close()


@pytest.fixture
def late_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Every slow page comes first as the "being read" frame (LATE_AFTER 0, read when the app is
    built), as on a busy runner where Goldfish took 3.9 s."""
    monkeypatch.setattr(latepage, "LATE_AFTER", 0.0)
    gen = _sweep_server.__wrapped__(tmp_path) if hasattr(_sweep_server, "__wrapped__") else None
    if gen is None:  # pytest keeps the undecorated function under _get_wrapped_function
        gen = _sweep_server._get_wrapped_function()(tmp_path)
    s = next(gen)
    yield s
    try:
        next(gen)
    except StopIteration:
        pass


@pytest.mark.parametrize("path", ["/decks/42/compare", "/notifications"])
def test_open_page_waits_out_the_being_read_frame(late_server, path: str) -> None:  # noqa: ANN001
    from playwright.sync_api import sync_playwright

    exe = _exe()
    sid, _pending = _seed(late_server)
    late_server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    with sync_playwright() as p:
        browser = _browser(p, exe)
        ctx, page = _slow_page(browser, late_server, sid, block_check=True)
        for _ in range(TRIES):
            page.goto("about:blank")
            r = open_page(page, late_server.base + path, timeout=120_000, idle=False)
            got = page.evaluate(PROBE)
            assert r is not None and r.status == 200
            assert got["ready"] == "complete" and not got["late"] and got["sheets"], got
            assert got["h1"] == "28px", got  # the finished page's title, in the site's look
        ctx.close()
        browser.close()
