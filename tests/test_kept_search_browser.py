from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from .test_scan_browser import _chromium_path
from .test_search_panel_browser import PICK_ORDER
from .test_suggest_browser import Server
from .waits import expect, frame, history_step, open_page, poll, quiet

pytest.importorskip("playwright")

FORMAT = "select[name=format]"
IDLE = "() => !document.querySelector('#s-results[aria-busy]')"
TILES = "ul.decklist li.deck"


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Server]:
    s = Server(tmp_path)
    s.ark.search_page_size = 2
    for did in range(100, 110):
        s.ark.decks[did] = dict(s.ark.decks[42], id=did, name=f"Public deck number {did}")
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
def search(browser, server: Server) -> Iterator:
    opened = []

    def make(path: str = "/search?name=deck", *, width: int = 1280, init: str = ""):
        phone = width < 600
        ctx = browser.new_context(viewport={"width": width, "height": 860}, has_touch=phone, is_mobile=phone)
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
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


def _hold(page) -> list:
    held: list = []
    page.route(
        lambda u: urlparse(u).path == "/search",
        lambda r: held.append(r) if r.request.resource_type == "fetch" else r.continue_(),
    )
    return held


def _choose(page, selector: str, value: str) -> None:
    page.locator(selector).evaluate(PICK_ORDER, value)


def _query(page) -> dict:
    return parse_qs(urlparse(page.url).query)


def _until(page, part: str) -> None:
    page.wait_for_function(f"() => location.search.includes('{part}')")
    page.wait_for_function(IDLE)


def _open_sheet(page) -> None:
    page.locator(".sp-open").click()
    page.locator("#sp-filters.open").wait_for()


def test_enter_on_a_deck_link_opens_the_deck_without_also_searching_its_text(search) -> None:
    page = search("/search")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url))
    page.locator("#s-name").fill("https://archidekt.com/decks/42")
    page.locator("#s-name").press("Enter")
    page.wait_for_url("**/decks/42")
    assert [u for u in asked if urlparse(u).path == "/search"] == []


def test_a_browser_that_throws_on_abort_still_runs_the_next_search(search) -> None:
    page = search(init="AbortController.prototype.abort = function () { throw new Error('old'); };")
    _choose(page, FORMAT, "3")
    _until(page, "format=3")
    _choose(page, "#s-order", "-createdAt")
    _until(page, "order=-createdAt")
    assert page.evaluate("() => window.__same")


def test_a_slow_older_answer_never_draws_over_a_newer_search(search) -> None:
    page = search(init="window.AbortController = undefined;")
    held = _hold(page)
    with page.expect_request(lambda r: "format=3" in r.url):
        _choose(page, FORMAT, "3")
    with page.expect_request(lambda r: "order=-createdAt" in r.url):
        _choose(page, "#s-order", "-createdAt")
    poll(page, lambda: len(held) == 2)
    answer = "<div id='s-results'><p class='which'>{}</p></div>"
    with page.expect_response(lambda r: r.request == held[0].request) as old:
        held[0].fulfill(content_type="text/html", body=answer.format("older"))
    old.value.finished()
    frame(page)
    assert page.locator("#s-results .which").count() == 0
    held[1].fulfill(content_type="text/html", body=answer.format("newer"))
    expect(page.locator("#s-results .which")).to_have_text("newer")


def test_a_sheets_search_that_lands_after_the_sheet_closed_pushes_no_entry_of_its_own(
    search,
) -> None:
    page = search(width=390)
    _open_sheet(page)
    held = _hold(page)
    with page.expect_request(lambda r: "format=3" in r.url):
        _choose(page, FORMAT, "3")
    page.locator(".sp-sheet-head .close").click()
    quiet(page)
    pushed = "() => !!(history.state && history.state.search)"
    assert not page.evaluate(pushed)
    poll(page, lambda: held)
    held[0].continue_()
    _until(page, "format=3")
    assert not page.evaluate(pushed)


def test_a_search_landing_while_the_sheet_is_giving_back_its_entry_keeps_its_address(search) -> None:
    page = search(
        width=390,
        init="const later = window.setTimeout;"
        " window.setTimeout = function (f, ms) { return ms === 1500 ? 0 : later.apply(this, arguments); };",
    )
    held = _hold(page)
    with page.expect_request(lambda r: "format=3" in r.url):
        _choose(page, FORMAT, "3")
    _open_sheet(page)
    page.evaluate(
        "() => { const back = history.back.bind(history);"
        " history.back = () => { history.back = back; window.__back = back; }; }"
    )
    page.locator(".sp-sheet-head .close").click()
    page.wait_for_function("() => !!window.__back")
    poll(page, lambda: held)
    held[0].continue_()
    page.wait_for_function(IDLE)
    history_step(page, "() => window.__back()")
    assert _query(page).get("format") == ["3"], page.url


def test_a_page_that_cannot_be_read_in_place_is_opened_at_its_address(search) -> None:
    page = search()
    page.set_default_timeout(5000)
    page.route(
        lambda u: urlparse(u).path == "/search",
        lambda r: r.fulfill(status=500) if r.request.resource_type == "fetch" else r.continue_(),
    )
    with page.expect_navigation(url="**format=3**"):
        _choose(page, FORMAT, "3")
    assert page.evaluate("() => window.__same") is None


def test_text_typed_in_the_sheet_is_searched_as_its_own_entry_by_show_results(search) -> None:
    page = search(width=390)
    _open_sheet(page)
    page.locator("#sp-filters input[type=text]:visible").first.fill("zed")
    page.locator(".sp-show").click()
    _until(page, "zed")
    quiet(page)
    history_step(page, "() => history.back()")
    assert "zed" not in page.url and urlparse(page.url).path == "/search", page.url


def test_back_and_forward_set_the_forms_boxes_to_match_the_address(search) -> None:
    page = search()
    _choose(page, FORMAT, "3")
    _until(page, "format=3")
    history_step(page, "() => history.back()")
    page.wait_for_function(IDLE)
    assert page.locator(FORMAT).input_value() == ""
    history_step(page, "() => history.forward()")
    page.wait_for_function(IDLE)
    assert page.locator(FORMAT).input_value() == "3"


def test_a_drop_down_the_address_does_not_name_goes_back_to_any(search) -> None:
    page = search("/search?format=3")
    _choose(page, FORMAT, "")
    page.wait_for_function("() => !location.search.includes('format=3')")
    page.wait_for_function(IDLE)
    history_step(page, "() => history.back()")
    page.wait_for_function(IDLE)
    assert page.locator(FORMAT).input_value() == "3"
    history_step(page, "() => history.forward()")
    page.wait_for_function(IDLE)
    assert page.locator(FORMAT).input_value() == ""


def test_setting_the_form_from_the_address_sends_no_search_so_forward_survives(search) -> None:
    page = search()
    _choose(page, FORMAT, "3")
    _until(page, "format=3")
    _choose(page, "#s-order", "-createdAt")
    _until(page, "order=-createdAt")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if urlparse(r.url).path == "/search" else None)
    history_step(page, "() => history.back()")
    page.wait_for_function(IDLE)
    assert len(asked) == 1, asked
    history_step(page, "() => history.forward()")
    page.wait_for_function(IDLE)
    assert _query(page).get("order") == ["-createdAt"], page.url


def test_load_more_still_works_after_the_results_were_redrawn(search) -> None:
    page = search("/search")
    _choose(page, FORMAT, "3")
    _until(page, "format=3")
    before = page.locator(TILES).count()
    page.locator("#s-more [data-more]").click()
    page.wait_for_function(f"() => document.querySelectorAll('{TILES}').length > {before}")


def test_load_more_continues_the_search_on_screen_not_the_one_in_the_address(search) -> None:
    page = search("/search?format=3")
    _choose(page, "#s-order", "-createdAt")
    _until(page, "order=-createdAt")
    held = _hold(page)
    with page.expect_request(lambda r: urlparse(r.url).path == "/search"):
        page.evaluate("() => history.back()")
    assert "order" not in _query(page)
    with page.expect_request("**/search/api/decks?*") as more:
        page.locator("#s-more [data-more]").click()
    sent = parse_qs(urlparse(more.value.url).query)
    assert sent["order"] == ["-createdAt"] and sent["page"] == ["2"], sent
    poll(page, lambda: held)
