from __future__ import annotations

import re

import pytest

from . import ui_popups as U
from .test_overflow_sweep_browser import Server, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import poll

pytest.importorskip("playwright")

FAILED = """() => [...document.querySelectorAll('main .thumbbtn img')]
  .filter((i) => i.currentSrc && i.complete && !i.naturalWidth).length"""
NAMED = "() => document.querySelectorAll('main .thumbbtn img.img-broken + .img-fallback').length"


def test_a_picture_that_failed_before_the_script_came_still_gets_its_tile(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with U.pictured(server), sync_playwright() as p:
        sid, _ = _seed(server)
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 940, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.fulfill(status=404))
        held: list = []
        ctx.route("**/static/feedback.js*", held.append)
        page = ctx.new_page()
        page.goto(f"{server.base}/collection?view=list", wait_until="commit")
        poll(page, lambda: held and page.evaluate(FAILED) > 3)
        assert page.evaluate(NAMED) == 0
        failed = page.evaluate(FAILED)
        held[0].continue_()
        page.wait_for_load_state("load")
        assert page.evaluate(NAMED) >= failed
        assert (
            page.evaluate("() => document.querySelectorAll('main .img-fallback + .img-fallback').length") == 0
        )
        browser.close()
