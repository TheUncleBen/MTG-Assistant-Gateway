from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium, _page
from .test_editor_browser import _link
from .test_folder_view_browser import server
from .test_suggest_browser import Server
from .waits import expect, frame, open_page, poll, settled

pytest.importorskip("playwright")

__all__ = ["server"]

MINE = "**/api/decks/mine**"
LIST = "#decks-list"
DONE = "() => !document.querySelector('#decks-list[aria-busy]')"
PACKAGES = ".dkhead .hubseg a[href*='show=packages']"

ASKS = """(() => {
  window.__asks = [];
  const real = window.fetch;
  window.fetch = (u, o) => { if (String(u).includes('/api/decks/mine')) window.__asks.push(String(u));
    return real.call(window, u, o); };
})()"""


@contextmanager
def decks_page(server: Server, path: str = "/decks", width: int = 1280, init: str = "") -> Iterator:

    exe = _chromium()
    sid = _link(server)
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        page.add_init_script(ASKS)
        if init:
            page.add_init_script(init)
        open_page(page, f"{server.base}{path}")
        page.wait_for_selector("ul.decklist .deck", timeout=10_000)
        yield page, errors
        browser.close()


def held_lists(page) -> list:
    held: list = []
    page.route(MINE, lambda r: held.append(r))
    return held


def type_twice(page, held: list) -> None:
    page.locator("#q").fill("a")
    poll(page, lambda: len(held) == 1)
    page.locator("#q").fill("at")
    poll(page, lambda: len(held) == 2)


def answer(route, word: str) -> None:
    route.fulfill(json={"html": f"<p id='said'>{word}</p>", "total": 1})


def asked(page) -> int:
    return page.evaluate("() => window.__asks.length")


def test_an_older_browser_that_fails_to_abort_still_sends_the_newer_load(server: Server) -> None:
    init = "AbortController.prototype.abort = () => { throw new TypeError('no'); };"
    with decks_page(server, init=init) as (page, errors):
        held = held_lists(page)
        type_twice(page, held)
        answer(held[1], "newer")
        expect(page.locator("#said")).to_have_text("newer")
        assert errors == []


def test_a_superseded_load_is_cut_off(server: Server) -> None:
    with decks_page(server) as (page, errors):
        failed: list = []
        page.on("requestfailed", lambda r: failed.append(r.url))
        held = held_lists(page)
        type_twice(page, held)
        poll(page, lambda: len(failed) == 1)
        assert failed[0].split("q=")[1].split("&")[0] == "a"


def test_a_slow_older_answer_never_draws_over_a_newer_one_where_loads_cannot_be_cut_off(
    server: Server,
) -> None:
    with decks_page(server, init="window.AbortController = undefined;") as (page, errors):
        held = held_lists(page)
        type_twice(page, held)
        answer(held[1], "newer")
        expect(page.locator("#said")).to_have_text("newer")
        with page.expect_response(MINE):
            answer(held[0], "older")
        frame(page)
        assert page.locator("#said").inner_text() == "newer"


def test_a_cut_off_load_shows_no_error_and_leaves_the_address_to_the_newer_one(server: Server) -> None:
    with decks_page(server) as (page, errors):
        before = page.url
        held = held_lists(page)
        type_twice(page, held)
        frame(page)
        assert page.locator(f"{LIST} .notice.error").count() == 0
        assert page.url == before
        held[1].continue_()
        page.wait_for_function("() => location.search.includes('q=at')")


@pytest.mark.parametrize("width", [1280], ids=["desktop"])
def test_a_folders_way_back_is_drawn_above_the_title_never_under_the_filters(
    server: Server, width: int
) -> None:
    with decks_page(server, "/decks?folder=501", width) as (page, errors):
        page.locator("#q").fill("zur")
        page.wait_for_function("() => location.search.includes('q=zur')")
        page.locator("#q").fill("")
        page.wait_for_function("() => !location.search.includes('q=')")
        page.wait_for_function(DONE)
        back = page.locator("main a.ui-back")
        assert back.count() == 1
        assert back.bounding_box()["y"] < page.locator("main .dkhead h1").bounding_box()["y"]


def test_back_redraws_the_list_and_boxes_for_the_address_and_keeps_that_address(server: Server) -> None:
    with decks_page(server) as (page, errors):
        start = page.url
        names = page.locator("ul.decklist .deck .name:visible")
        everyone = names.all_inner_texts()
        page.locator(PACKAGES).click()
        page.wait_for_function("() => location.search.includes('show=packages')")
        page.locator("#q").fill("zzzz")
        page.wait_for_function("() => location.search.includes('q=zzzz')")
        page.wait_for_function(DONE)
        sent = asked(page)
        page.go_back()
        expect(names).to_have_text(everyone)
        page.wait_for_function(DONE)
        assert page.locator("#q").input_value() == ""
        assert asked(page) > sent
        assert page.url == start


def test_a_ctrl_press_on_the_switch_opens_a_new_tab_as_usual(server: Server) -> None:
    with decks_page(server) as (page, errors):
        start = page.url
        page.evaluate(
            "() => window.addEventListener('click', e => { window.__kept = e.ctrlKey && !e.defaultPrevented;"
            " e.preventDefault(); })"
        )
        page.locator(PACKAGES).click(modifiers=["Control"])
        assert page.evaluate("() => window.__kept") is True
        settled(page)
        assert page.url == start


def test_the_phones_combined_sort_asks_for_the_list_once(server: Server) -> None:
    with decks_page(server, width=390) as (page, errors):
        sort = page.locator("#listform .sortcw select")
        value = sort.evaluate("s => [...s.options].find(o => o.value === 'name|desc').value")
        sort.evaluate(
            "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }", value
        )
        page.wait_for_function("() => location.search.includes('order=name')")
        settled(page)
        assert asked(page) == 1


def test_show_with_nothing_changed_only_closes_the_sheet(server: Server) -> None:
    with decks_page(server, width=390) as (page, errors):
        start = page.url
        before = asked(page)
        page.locator("#listform .sp-open").click()
        page.locator("#listform .sp-show").click()
        expect(page.locator("html.sp-sheet-open")).to_have_count(0)
        page.wait_for_function(DONE)
        settled(page)
        assert asked(page) == before
        assert page.url == start


def test_the_list_looks_pending_at_once_while_the_ask_waits_for_a_pause_in_typing(server: Server) -> None:
    with decks_page(server) as (page, errors):
        before = asked(page)
        seen = page.locator("#q").evaluate(
            "q => { q.value = 'at'; q.dispatchEvent(new Event('input', {bubbles: true}));"
            " const busy = document.querySelector('#decks-list').getAttribute('aria-busy');"
            " return [busy, window.__asks.length]; }"
        )
        assert seen == ["true", before]
        poll(page, lambda: asked(page) == before + 1)


def test_a_filter_changed_in_the_phones_sheet_keeps_the_sheets_history_entry(server: Server) -> None:
    with decks_page(server, width=390) as (page, errors):
        page.locator("#listform .sp-open").click()
        expect(page.locator("html.sp-sheet-open")).to_have_count(1)
        entry = page.evaluate("() => history.state")
        page.locator("#q").evaluate(
            "q => { q.value = 'at'; q.dispatchEvent(new Event('input', {bubbles: true})); }"
        )
        page.wait_for_function("() => location.search.includes('q=at')")
        assert entry
        assert page.evaluate("() => history.state") == entry
