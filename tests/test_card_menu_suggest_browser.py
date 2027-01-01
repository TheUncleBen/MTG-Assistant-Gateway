from __future__ import annotations

import re
from pathlib import Path

import pytest

from .test_editor_browser import PNG
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import expect, open_page

pytest.importorskip("playwright")


def _server(tmp_path: Path, **over: object) -> Server:
    s = Server(tmp_path, **over)
    s.sf.catalog = s.sf.names_catalog()
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    s.start()
    return s


def _exe() -> str | None:
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    return exe


def _context(browser, server: Server, sid: str, width: int):
    touch = width < 900
    ctx = browser.new_context(
        viewport={"width": width, "height": 860}, has_touch=touch, is_mobile=touch, reduced_motion="reduce"
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    return ctx


def _menu_items(page) -> list[str]:
    menu = page.locator(".ctxmenu.cs-menu")
    menu.wait_for(timeout=3000)
    return [t.strip() for t in menu.locator("[role=menuitem]").all_inner_texts()]


def _open_menu(page, row, width: int) -> None:
    if width < 900:
        box = row.bounding_box()
        assert box
        x, y = box["x"] + 20, box["y"] + box["height"] / 2
        touch = {"pointerType": "touch", "clientX": x, "clientY": y, "isPrimary": True}
        row.dispatch_event("pointerdown", touch)
        page.locator(".ctxmenu.cs-menu").wait_for(timeout=3000)
    else:
        row.click(button="right")


@pytest.mark.parametrize("width", [390, 1280])
def test_the_top_bar_suggestions_get_the_card_menu_only(tmp_path: Path, width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path, watchlists_enabled=True)
    try:
        sid = server.sign_in()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            page = _context(browser, server, sid, width).new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            open_page(page, f"{server.base}/account/details")
            if width < 600:
                page.locator(".topbar .searchbtn").click()
            box = page.locator("#site-q")
            box.click()
            box.press_sequentially("sol", delay=30)
            row = page.locator("#site-q-list [role=option][data-name='Sol Ring']")
            row.wait_for(timeout=3000)
            page.locator("#site-q-list [role=option] .rich").first.wait_for(timeout=3000)
            assert page.locator(".topbar .suggest-list .wbtn").count() == 0
            _open_menu(page, row, width)
            assert _menu_items(page) == ["Open card", "Watch this card", "Open on Scryfall"]
            page.locator(".ctxmenu.cs-menu button", has_text="Watch this card").click()
            toast = page.locator(".toast.cards-toast")
            toast.wait_for(timeout=5000)
            assert re.fullmatch(
                r"“Sol Ring” added to your watchlist, with a price alert: "
                r"under \$\d+\.\d\d · over \$\d+\.\d\d\.",
                toast.locator(".msg").inner_text(),
            ), toast.locator(".msg").inner_text()
            watched = server.app.state.gateway.prices.watched_cards("user-1")
            assert [w["name"] for w in watched] == ["Sol Ring"]
            assert page.evaluate("document.documentElement.scrollWidth") <= width
            if width < 600 and not page.locator("#site-q").is_visible():
                page.locator(".topbar .searchbtn").click()
            box.click()
            row.wait_for(timeout=3000)
            _open_menu(page, row, width)
            page.locator(".ctxmenu.cs-menu button", has_text="Open card").click()
            page.wait_for_url(re.compile(r".*/cards\?q=Sol(%20|\+)Ring$"), timeout=5000)
            assert errors == []
            browser.close()
    finally:
        server.stop()


def test_the_top_bar_menu_has_no_watch_with_watchlists_off(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path, watchlists_enabled=False)
    try:
        sid = server.sign_in()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            page = _context(browser, server, sid, 1280).new_page()
            open_page(page, f"{server.base}/account/details")
            box = page.locator("#site-q")
            box.click()
            box.press_sequentially("sol", delay=30)
            row = page.locator("#site-q-list [role=option][data-name='Sol Ring']")
            row.wait_for(timeout=3000)
            row.click(button="right")
            assert _menu_items(page) == ["Open card", "Open on Scryfall"]
            page.keyboard.press("Escape")
            assert page.locator(".ctxmenu.cs-menu").count() == 0
            deck_row = page.locator("#site-q-list li.go").first
            deck_row.wait_for(timeout=3000)
            deck_row.click(button="right")
            page.wait_for_timeout(300)
            assert page.locator(".ctxmenu.cs-menu").count() == 0
            browser.close()
    finally:
        server.stop()


def test_a_pen_hold_opens_the_menu_and_a_slide_or_a_later_key_does_not_stick(server_cards) -> None:
    from playwright.sync_api import sync_playwright

    server, exe = server_cards
    sid = server.sign_in()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = _context(browser, server, sid, 390).new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_page(page, f"{server.base}/cards?q=sol")
        pic = page.locator(".cc .pic").first
        box = pic.bounding_box()
        assert box
        x, y = box["x"] + 30, box["y"] + 30
        pointer = {"clientX": x, "clientY": y, "isPrimary": True, "bubbles": True}
        menu = page.locator(".ctxmenu.cs-menu")
        pic.dispatch_event("pointerdown", {**pointer, "pointerType": "pen"})
        menu.wait_for(timeout=3000)
        pic.dispatch_event("pointerup", {**pointer, "pointerType": "pen"})
        page.keyboard.press("Escape")
        assert menu.count() == 0
        pic.dispatch_event("pointerdown", {**pointer, "pointerType": "touch"})
        for i in (1, 2, 3):
            pic.dispatch_event("pointermove", {**pointer, "clientY": y + 4 * i, "pointerType": "touch"})
        page.wait_for_timeout(800)
        assert menu.count() == 0
        pic.dispatch_event("pointerup", {**pointer, "clientY": y + 12, "pointerType": "touch"})
        pic.dispatch_event("pointerdown", {**pointer, "pointerType": "touch"})
        menu.wait_for(timeout=3000)
        pic.dispatch_event("pointerup", {**pointer, "pointerType": "touch"})
        page.keyboard.press("Escape")
        assert menu.count() == 0
        page.wait_for_timeout(500)
        pic.focus()
        page.keyboard.press("Enter")
        page.locator(".cardview.open").wait_for(timeout=3000)
        assert errors == []
        browser.close()


@pytest.fixture
def server_cards(tmp_path: Path):
    from .test_cardsearch_browser import CATALOG

    s = Server(tmp_path, watchlists_enabled=True)
    s.sf.catalog = CATALOG + [f"Filler Card {i}" for i in range(50)]
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    s.start()
    try:
        yield s, _exe()
    finally:
        s.stop()


def test_the_list_stays_open_when_the_box_gets_its_focus_back_at_once(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    exe = _exe()
    server = _server(tmp_path)
    try:
        sid = server.sign_in()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            page = _context(browser, server, sid, 1280).new_page()
            open_page(page, f"{server.base}/account/details")
            box = page.locator("#site-q")
            box.click()
            box.press_sequentially("sol", delay=30)
            page.locator("#site-q-list li.go").first.wait_for(timeout=3000)
            page.evaluate("() => { const q = document.getElementById('site-q'); q.blur(); q.focus(); }")
            page.wait_for_timeout(300)
            assert page.locator("#site-q-list").is_visible()
            assert page.locator("#site-q-list li.go").first.is_visible()
            page.evaluate("() => document.getElementById('site-q').blur()")
            expect(page.locator("#site-q-list")).to_be_hidden()
            assert not page.locator("#site-q-list").is_visible()
            browser.close()
    finally:
        server.stop()
