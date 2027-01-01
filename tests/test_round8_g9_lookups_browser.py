from __future__ import annotations

from urllib.parse import urlparse

import pytest

from mtg_gateway import browse

from .test_kept_search_browser import browser, search, server
from .waits import frame, poll

pytest.importorskip("playwright")

__all__ = ["browser", "search", "server"]

NO_CONNECTION = "No connection; the precons could not be looked up."


def _tiles(page) -> list[int]:
    return page.evaluate(
        "() => [...document.querySelectorAll('section.pre-grp')].map(g => g.querySelectorAll('li').length)"
    )


def _precons(server, search, monkeypatch, sets: int = 1):
    ark = server.ark
    for did in range(100, 110):
        del ark.decks[did]
    ark.decks[999] = {**ark.decks[42], "id": 999, "name": "Zephyr Starter", "private": False}
    monkeypatch.setattr(browse, "PRECON_SETS", sets)
    return search("/precons?view=grid")


@pytest.mark.parametrize("fails", [False, True])
def test_a_late_load_more_leaves_a_new_search_alone(server, search, fails: bool) -> None:
    server.ark.decks[500] = dict(server.ark.decks[42], id=500, name="Zephyr")
    page = search()
    held: list = []
    page.route(lambda u: urlparse(u).path == "/search/api/decks", lambda r: held.append(r))
    page.locator("#s-more [data-more]").click()
    poll(page, lambda: len(held) == 1)
    page.locator("#s-name").fill("zephyr")
    page.keyboard.press("Enter")
    page.wait_for_function("() => document.querySelector('#s-count').textContent === '1 deck'")
    if fails:
        held[0].abort()
    else:
        held[0].continue_()
        held[0].request.response()
    page.wait_for_timeout(200)
    frame(page)
    assert page.locator("#s-count").inner_text() == "1 deck"
    assert page.locator("ul.decklist li.deck").count() == 1
    assert page.locator(".toast").count() == 0


def test_a_new_search_loads_more_while_an_old_load_more_still_runs(server, search) -> None:
    page = search()
    held: list = []

    def handle(route) -> None:
        if held:
            route.continue_()
        else:
            held.append(route)

    page.route(lambda u: urlparse(u).path == "/search/api/decks", handle)
    page.locator("#s-more [data-more]").click()
    poll(page, lambda: len(held) == 1)
    page.locator("#s-name").fill("public")
    page.keyboard.press("Enter")
    page.wait_for_function("() => new URLSearchParams(location.search).get('name') === 'public'")
    before = page.locator("ul.decklist li.deck").count()
    page.locator("#s-more [data-more]").click()
    poll(page, lambda: page.locator("ul.decklist li.deck").count() > before)


def test_a_double_click_on_load_more_sets_adds_each_deck_once(server, search, monkeypatch) -> None:
    page = _precons(server, search, monkeypatch)
    assert _tiles(page) == [1]
    page.locator(".loadmore [data-load-more]").evaluate("a => { a.click(); a.click(); }")
    poll(page, lambda: len(_tiles(page)) == 2)
    page.wait_for_load_state("networkidle")
    frame(page)
    assert _tiles(page) == [1, 1]
    assert page.locator(".toast").count() == 0


def test_a_failed_precon_lookup_is_told_and_the_old_decks_go(server, search, monkeypatch) -> None:
    page = _precons(server, search, monkeypatch, sets=6)
    assert page.locator("#pre-count").inner_text() == "2 decks in 2 sets"
    page.context.set_offline(True)
    page.locator("#pre-q").fill("zzzz")
    page.locator("main .notice.error").wait_for(timeout=5000)
    assert page.locator("main .notice.error").inner_text() == NO_CONNECTION + " Try again."
    assert _tiles(page) == [] and page.locator("#pre-count").inner_text() == ""
    assert page.locator("main[aria-busy]").count() == 0
    page.context.set_offline(False)
    page.locator("#pre-q").fill("zephyr")
    poll(page, lambda: _tiles(page) == [1])
    assert page.locator("main .notice.error").count() == 0
    assert page.locator("#pre-count").inner_text() == "1 of 2 decks"


def test_a_late_load_more_of_precons_leaves_a_new_filter_alone(server, search, monkeypatch) -> None:
    page = _precons(server, search, monkeypatch)
    held: list = []
    page.route(
        lambda u: urlparse(u).path == "/precons/api/sets",
        lambda r: r.continue_() if "q=zephyr" in r.request.url else held.append(r),
    )
    page.locator(".loadmore [data-load-more]").click()
    poll(page, lambda: len(held) == 1)
    page.locator("#pre-q").fill("zephyr")
    poll(page, lambda: page.locator("#pre-count").inner_text() == "1 of 2 decks")
    held[0].continue_()
    page.wait_for_timeout(300)
    assert _tiles(page) == [1] and page.locator(".toast").count() == 0
