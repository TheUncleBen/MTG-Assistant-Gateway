from __future__ import annotations

from pathlib import Path

import pytest

from .test_proposal_review_browser import _proposals
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import SCROLL_WATCH, open_page, scrolled

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, writes_enabled=True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize("width,height", [(412, 860), (360, 740)])
def test_apply_is_on_the_first_screen_of_a_phone(server: Server, width: int, height: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, edit, _details = _proposals(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        try:
            ctx = browser.new_context(
                viewport={"width": width, "height": height}, is_mobile=True, has_touch=True
            )
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            open_page(page, f"{server.base}/proposals/{edit}")
            apply_text = page.locator(".apply .choice-lead").first.inner_text()
            assert apply_text.count(".") <= 2 and "How it works" in apply_text, apply_text
            link = page.locator(".apply a", has_text="How it works")
            assert link.get_attribute("href") == "/guide#how-approve"
            assert "reads the result back" not in apply_text
            hint = page.locator("form.guarded .guard-hint")
            assert len(hint.inner_text()) <= 80, hint.inner_text()
            apply = page.locator("form.guarded button[value=apply]")
            reject = page.locator("form.guarded button[value=reject]")
            for b in (apply, reject):
                box = b.bounding_box()
                assert box and box["y"] + box["height"] <= height and box["y"] >= 0, (box, height)
                assert box["height"] >= 44
            assert page.evaluate("() => scrollY") == 0
            page.evaluate(SCROLL_WATCH)
            page.mouse.wheel(0, 2000)
            scrolled(page)
            box = apply.bounding_box()
            assert box["y"] + box["height"] <= height and box["y"] >= 0, box
            hint_box = page.locator("form.guarded .guard-hint").bounding_box()
            if hint_box:
                assert hint_box["y"] + hint_box["height"] <= box["y"] + 1, (hint_box, box)
            last = page.locator(".apply").bounding_box()
            assert last["y"] + last["height"] <= box["y"] + 1, (last, box)
        finally:
            browser.close()
