from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlparse

import pytest

from .test_cardsearch_browser import CATALOG
from .test_scan_browser import _chromium_path
from .test_search_panel_browser import PICK_ORDER
from .test_suggest_browser import Server
from .waits import frame, history_step, open_page, quiet

pytest.importorskip("playwright")

IDLE = "() => !document.querySelector('#s-results[aria-busy]')"
PICK = "#sp-filters details.pickm"


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    tmp: Path = tmp_path_factory.mktemp("vb05c")
    s = Server(tmp)
    s.sf.catalog = CATALOG
    s.app.state.gateway.scan.names.set_names(CATALOG)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def phone(browser, server: Server) -> Iterator:
    opened = []

    def make(path: str, *, init: str = ""):
        ctx = browser.new_context(viewport={"width": 390, "height": 860}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
        ctx.route("https://cards.scryfall.io/**", lambda r: r.abort())
        opened.append(ctx)
        page = ctx.new_page()
        if init:
            page.add_init_script(init)
        open_page(page, f"{server.base}{path}")
        page.evaluate("() => { window.__same = true; }")
        return page

    yield make
    for ctx in opened:
        ctx.close()


def _open_sheet(page) -> None:
    page.locator(".sp-open").click()
    page.locator("#sp-filters.open").wait_for()
    quiet(page)


def _open_pick(page):
    pick = page.locator(PICK).first
    pick.locator("summary").click()
    page.locator(".pickm-scrim").wait_for(state="attached")
    quiet(page)
    return pick


def _state(pick) -> tuple[bool, bool]:
    return (
        pick.evaluate("d => d.open"),
        pick.evaluate("d => d.closest('#sp-filters').classList.contains('open')"),
    )


def test_the_phones_back_closes_only_the_open_pick_list(phone) -> None:
    page = phone("/cards?q=s")
    _open_sheet(page)
    pick = _open_pick(page)
    history_step(page, "() => history.back()")
    assert _state(pick) == (False, True)


def test_an_open_pick_lists_backdrop_lies_under_the_list_and_over_the_rest_of_the_sheet(phone) -> None:
    page = phone("/cards?q=s")
    _open_sheet(page)
    pick = _open_pick(page)
    hit = pick.evaluate(
        "d => { const pop = d.querySelector('.pickm-pop'), box = pop.getBoundingClientRect();"
        " const head = d.closest('#sp-filters').getBoundingClientRect();"
        " const at = y => document.elementFromPoint(box.left + box.width / 2, y);"
        " const beside = at((Math.max(head.top, 0) + box.top) / 2);"
        " return {gap: box.top - Math.max(head.top, 0), beside: beside && beside.className,"
        " list: pop.contains(at(box.top + box.height / 2))}; }"
    )
    assert hit["gap"] > 8 and hit["beside"] == "pickm-scrim" and hit["list"], hit


def test_escape_closes_the_pick_list_and_leaves_the_sheet_open(phone) -> None:
    page = phone("/cards?q=s")
    _open_sheet(page)
    pick = _open_pick(page)
    page.keyboard.press("Escape")
    frame(page)
    assert _state(pick) == (False, True)


def test_a_sheet_opened_by_a_tap_puts_no_focus_ring_on_close(phone) -> None:
    page = phone("/search?name=deck")
    focused = "() => document.activeElement.matches('.sp-sheet-head .close')"
    page.locator(".sp-open").focus()
    page.keyboard.press("Enter")
    page.locator("#sp-filters.open").wait_for()
    assert page.evaluate(focused)
    page.keyboard.press("Escape")
    quiet(page)
    page.locator(".sp-open").tap()
    page.locator("#sp-filters.open").wait_for()
    frame(page)
    assert not page.evaluate(focused)
    assert page.evaluate("() => document.activeElement.id") == "sp-filters"


def test_a_filter_applied_in_the_sheet_keeps_the_history_entrys_state(phone) -> None:
    page = phone("/search?name=deck")
    _open_sheet(page)
    before = page.evaluate("() => history.state")
    assert before["mtglayer"] == 1
    page.locator("select[name=format]").evaluate(PICK_ORDER, "3")
    page.wait_for_function("() => location.search.includes('format=3')")
    assert before.items() <= (page.evaluate("() => history.state") or {}).items()


def test_a_frame_that_refuses_replace_state_still_filters_in_place(phone) -> None:
    page = phone(
        "/search?name=deck",
        init="const real = history.replaceState.bind(history);"
        " history.replaceState = function (s, t, url) {"
        " if (String(url).indexOf('format=') >= 0) throw new DOMException('sandboxed', 'SecurityError');"
        " return real(s, t, url); };",
    )
    _open_sheet(page)
    with page.expect_response(lambda r: "format=3" in r.url) as got:
        page.locator("select[name=format]").evaluate(PICK_ORDER, "3")
    got.value.finished()
    page.wait_for_function(IDLE)
    quiet(page)
    assert page.evaluate("() => window.__same")


def test_a_page_with_no_redraw_of_its_own_reloads_the_address_forward_lands_on(phone) -> None:
    page = phone("/cards?q=s")
    page.evaluate("() => history.pushState(null, '', '/cards?q=shelob')")
    history_step(page, "() => history.back()")
    assert page.evaluate("() => window.__same")
    with page.expect_event("load"):
        page.evaluate("() => { history.forward(); }")
    assert page.url.endswith("q=shelob")
    assert page.evaluate("() => window.__same") is None


def test_the_panels_own_back_is_not_taken_for_a_back_press_and_redraws_nothing(phone) -> None:
    page = phone("/search?name=deck")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if urlparse(r.url).path == "/search" else None)
    page.evaluate(
        "() => { window.__layer = MtgLayers.open({name: 'probe', close() {}});"
        " MtgSearchPanel.address('/search?name=other'); }"
    )
    history_step(page, "() => MtgLayers.release(window.__layer)")
    frame(page)
    assert asked == [] and page.evaluate("() => window.__same")
