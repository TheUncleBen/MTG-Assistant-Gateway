from __future__ import annotations

import re
from pathlib import Path

import pytest

from .test_editor_browser import PNG, _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import back_page, frame, open_page, quiet

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


OPEN = "() => [...document.querySelectorAll('details.dd[open]')].map(d => d.querySelector(':scope > summary').getAttribute('aria-label') || d.querySelector(':scope > summary').innerText.trim()).concat([...document.querySelectorAll('.ctxmenu[role=menu]')].map(m => m.getAttribute('aria-label')))"  # noqa: E501
STATE = "() => ({ menu: !!(history.state && history.state.mtglayer), open: document.querySelectorAll('details.dd[open], .ctxmenu[role=menu]').length })"  # noqa: E501

CLOSED = (
    "() => !(history.state && history.state.mtglayer)"
    " && !document.querySelector('details.dd[open], .ctxmenu[role=menu]')"
)


def _two_menus(page):
    a = page.locator(".stackhead .kebab").first
    assert a.count() == 1 and a.is_visible(), "the page needs the category menu"
    a.scroll_into_view_if_needed()
    found = [a, page.locator(".tabbar details.more > summary")]
    assert found[1].is_visible(), "the page needs two visible menus"
    return found


def _tap(page, locator):
    box = locator.bounding_box()
    page.evaluate(
        "() => { window.__tapped = false;"
        " addEventListener('click', () => { window.__tapped = true; }, {once: true, capture: true}); }"
    )
    page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.wait_for_function("() => window.__tapped")
    frame(page)


def _open(server: Server):
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    p = sync_playwright().start()
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True, is_mobile=True)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_page(page, f"{server.base}/account/details")
    open_page(page, f"{server.base}/decks/42")
    page.locator(".stackhead .kebab").first.wait_for(timeout=5000)
    return p, browser, page, errors


BUTTONS = (
    "[document.querySelector('.stackhead .kebab'), document.querySelector('.tabbar details.more > summary')]"
)
RACE = (
    "([ai, bi]) => { const s = " + BUTTONS + "; window.MtgMenu.close(false); s[bi].click();"
    " return document.querySelectorAll('details.dd[open], .ctxmenu[role=menu]').length; }"
)
BACK_AND_OPEN = "(bi) => { const s = " + BUTTONS + "; history.back(); s[bi].click(); }"


def test_a_menu_opened_straight_from_another_keeps_its_back_entry(server: Server) -> None:
    p, browser, page, errors = _open(server)
    try:
        url = page.url
        a, b = _two_menus(page)
        _tap(page, a)
        assert page.evaluate(STATE) == {"menu": True, "open": 1}
        assert page.evaluate("() => document.querySelector('.ctxmenu').getBoundingClientRect().top") > 160
        box = b.bounding_box()
        page.evaluate(
            "() => { window.__clicks = 0; addEventListener('click', () => { window.__clicks++; }, true); }"
        )
        page.touchscreen.tap(195, 120)
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_function("() => window.__clicks >= 2")
        frame(page)
        quiet(page)
        assert page.evaluate(STATE) == {"menu": True, "open": 1}, page.evaluate(OPEN)
        page.go_back(wait_until="commit")
        page.wait_for_function(CLOSED)
        quiet(page)
        assert page.url == url, "Back left the page"
        assert page.evaluate(STATE) == {"menu": False, "open": 0}
        back_page(page)
        assert page.url.endswith("/account/details"), "the menus left exactly one entry behind"
        assert errors == []
    finally:
        browser.close()
        p.stop()


def test_closing_one_menu_and_opening_another_quickly_goes_back_once(server: Server) -> None:
    p, browser, page, errors = _open(server)
    try:
        url = page.url
        a, _b = _two_menus(page)
        _tap(page, a)
        assert page.evaluate(STATE) == {"menu": True, "open": 1}
        assert page.evaluate(RACE, [0, 1]) == 1, "B did not open in the same instant A closed"
        quiet(page)
        assert page.url == url, "the page was left while a menu was opening"
        assert page.evaluate(STATE) == {"menu": True, "open": 1}, page.evaluate(OPEN)
        page.go_back(wait_until="commit")
        page.wait_for_function(CLOSED)
        quiet(page)
        assert page.url == url, "Back left the page"
        assert page.evaluate(STATE) == {"menu": False, "open": 0}
        back_page(page)
        assert page.url.endswith("/account/details"), "a second Back should leave the deck, not stay"
        assert errors == []
    finally:
        browser.close()
        p.stop()


def _settled(page) -> None:
    page.wait_for_function("() => window.__pops >= 1", timeout=10000)
    page.evaluate(
        """async () => {
          for (;;) {
            const before = [window.__pops, history.length, JSON.stringify(history.state),
              document.querySelectorAll('details.dd[open], .ctxmenu[role=menu]').length].join();
            await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            await new Promise(r => setTimeout(r, 0));
            const after = [window.__pops, history.length, JSON.stringify(history.state),
              document.querySelectorAll('details.dd[open], .ctxmenu[role=menu]').length].join();
            if (before === after) return;
          }
        }"""
    )


POPS = "() => { window.__pops = 0; addEventListener('popstate', () => { window.__pops++; }); }"


def test_back_in_the_same_instant_as_opening_another_menu_stays_on_the_page(server: Server) -> None:
    p, browser, page, errors = _open(server)
    try:
        url = page.url
        length = page.evaluate("() => history.length")
        a, _b = _two_menus(page)
        _tap(page, a)
        page.wait_for_function(
            "() => !!(history.state && history.state.mtglayer)"
            " && document.querySelectorAll('details.dd[open], .ctxmenu[role=menu]').length === 1"
        )
        assert page.evaluate("() => history.length") == length + 1
        page.evaluate(POPS)
        page.evaluate(BACK_AND_OPEN, 1)
        _settled(page)
        assert page.url == url, "Back together with a menu button left the page"
        state = page.evaluate(STATE)
        assert state in ({"menu": False, "open": 0}, {"menu": True, "open": 1}), state
        assert page.evaluate("() => history.length") == length + 1
        if state["open"]:
            page.evaluate("() => { window.__pops = 0; }")
            page.go_back(wait_until="commit")
            _settled(page)
            assert page.url == url and page.evaluate(STATE) == {"menu": False, "open": 0}
        back_page(page)
        assert page.url.endswith("/account/details"), "one more Back leaves the deck exactly once"
        assert errors == []
    finally:
        browser.close()
        p.stop()


def test_back_with_a_menu_open_closes_it_and_stays(server: Server) -> None:
    p, browser, page, errors = _open(server)
    try:
        url = page.url
        a, _b = _two_menus(page)
        _tap(page, a)
        page.go_back(wait_until="commit")
        page.wait_for_function(CLOSED)
        quiet(page)
        assert page.url == url and page.evaluate(STATE) == {"menu": False, "open": 0}
        back_page(page)
        assert page.url.endswith("/account/details"), "closing by Back gave nothing back a second time"
        assert errors == []
    finally:
        browser.close()
        p.stop()
