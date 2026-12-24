from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_menu_browser import _chromium, _page
from .test_printing_picker_browser import Server, _choose, _tiles
from .waits import expect, history_step, open_page, poll, settled

pytest.importorskip("playwright")

PRINTS = "**/scan/api/prints?*"
ONE_PRINT = re.compile(r"/scan/api/prints\?.*number=")
LEA = {"set": "lea", "number": "270"}
SLD = {"set": "sld", "number": "1075"}

OPEN = """o => MtgPrintPick.open({name: 'Sol Ring', current: o.current || undefined, finish: o.finish,
  onPick: () => {}, onWatch: () => Promise.resolve()})"""


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator:

    _chromium()
    server = Server(tmp_path_factory.mktemp("vb04b"), page_size=4)
    server.start()
    try:
        sid = server.sign_in_and_link()
        with borrowed() as p:
            yield p, server, sid
    finally:
        server.stop()


@contextmanager
def deck(site: tuple, width: int = 1280) -> Iterator:
    p, server, sid = site
    browser, page, errors = _page(p, server, sid, width, service_workers="block")
    try:
        open_page(page, f"{server.base}/decks/42?view=text")
        yield page, errors
    finally:
        browser.close()


def picker(page, *, current: dict | None = None, finish: str = "normal") -> None:
    page.evaluate(OPEN, {"current": current, "finish": finish})
    page.locator(".printpick.open").wait_for()


def listed(page) -> None:
    page.locator(".printpick .pptile").first.wait_for()


def printing(set_code: str, number: str, **extra: object) -> dict:
    return {
        "set": set_code,
        "collector_number": number,
        "set_name": set_code.upper(),
        "lang": "en",
        "paper": True,
        "finishes": ["nonfoil"],
        "prices": {},
        **extra,
    }


def answer(cards: list[dict], more: bool = False) -> str:
    return json.dumps({"ok": True, "cards": cards, "has_more": more, "total_cards": 9})


def fails(route) -> None:
    route.fulfill(status=500, content_type="application/json", body='{"ok": false, "message": "No."}')


@pytest.mark.parametrize(
    "made,have,lands",
    [
        (["foil", "nonfoil"], "etched", "normal"),
        (["etched", "nonfoil"], "foil", "normal"),
        (["etched", "foil"], "normal", "etched"),
        (["nonfoil", "foil"], "foil", "foil"),
    ],
    ids=["nonfoil-over-first", "nonfoil-over-etched", "first-without-nonfoil", "own-finish-kept"],
)
def test_a_card_moving_to_a_printing_without_its_finish_prefers_non_foil(
    site: tuple, made: list, have: str, lands: str
) -> None:
    with deck(site) as (page, errors):
        got = page.evaluate("([m, h]) => MtgPrintPick.finishOn({finishes: m}, h)", [made, have])
        assert got["finish"] == lands and errors == []


def test_a_card_name_is_looked_up_exactly_never_as_the_start_of_another_name(site: tuple) -> None:
    with deck(site) as (page, errors):
        cards = [{"name": "Goblin Guide", "oracle_id": "g"}, {"name": "Goblin // Soldier", "oracle_id": "t"}]
        page.route("**/scan/api/peek?*", lambda r: r.fulfill(json={"ok": True, "cards": cards[:1]}))
        found = "n => MtgPrintPick.oracleFor(n, null).then(id => id, e => e.kind)"
        assert page.evaluate(found, "Goblin") == "not_found"
        page.unroute("**/scan/api/peek?*")
        page.route("**/scan/api/peek?*", lambda r: r.fulfill(json={"ok": True, "cards": cards}))
        assert page.evaluate(found, "Goblin") == "t"
        assert errors == []


def test_a_current_printing_beyond_the_first_page_is_asked_for_and_shown(site: tuple) -> None:
    with deck(site) as (page, errors):
        picker(page, current=LEA)
        expect(page.locator(".printpick .pptile.current")).to_contain_text("LEA #270")
        assert errors == []


def test_the_list_still_works_when_the_cards_own_printing_cannot_be_fetched(site: tuple) -> None:
    with deck(site) as (page, errors):
        page.route(ONE_PRINT, fails)
        with page.expect_response(ONE_PRINT) as asked:
            picker(page, current=LEA)
        asked.value.finished()
        settled(page)
        assert len(_tiles(page)) >= 2
        assert page.locator(".printpick .ppstatus.error").count() == 0
        assert errors == []


def test_a_current_printing_seen_on_a_page_stays_through_a_filter_that_reloads_the_list(site: tuple) -> None:
    with deck(site) as (page, errors):
        page.route(ONE_PRINT, fails)
        picker(page, current=SLD)
        expect(page.locator(".printpick .pptile.current")).to_contain_text("SLD #1075")
        _choose(page, "Frame", "1993 frame")
        expect(page.locator(".printpick .pptile", has_text="LEA #270")).to_have_count(1)
        expect(page.locator(".printpick .pptile.current")).to_contain_text("SLD #1075")
        assert errors == []


def test_a_printing_repeated_because_a_page_shifted_is_listed_once(site: tuple) -> None:
    with deck(site) as (page, errors):
        first = [printing("aaa", "1"), printing("bbb", "2")]
        second = [printing("bbb", "2"), printing("ccc", "3")]
        page.route(
            PRINTS,
            lambda r: r.fulfill(
                content_type="application/json",
                body=answer(second) if "page=2" in r.request.url else answer(first, more=True),
            ),
        )
        picker(page)
        listed(page)
        page.locator(".printpick .ppmore button").click()
        expect(page.locator(".printpick .pptile", has_text="CCC #3")).to_have_count(1)
        assert page.locator(".printpick .pptile", has_text="BBB #2").count() == 1
        assert errors == []


@pytest.mark.parametrize("sent", ["The gateway is tired.", "The gateway is tired"], ids=["stop", "no-stop"])
def test_a_refusal_ends_with_exactly_one_full_stop(site: tuple, sent: str) -> None:
    with deck(site) as (page, errors):
        page.route(PRINTS, lambda r: r.fulfill(status=500, json={"ok": False, "message": sent}))
        picker(page)
        status = page.locator(".printpick .ppstatus.error")
        expect(status).to_contain_text("tired")
        text = status.text_content() or ""
        assert "tired. " in text and "tired.." not in text
        assert errors == []


def test_a_printing_nobody_has_priced_says_so_and_never_shows_a_zero(site: tuple) -> None:
    with deck(site) as (page, errors):
        words = page.evaluate("p => MtgPrintPick.tile(p).textContent", printing("aaa", "1"))
        assert "Not priced yet" in words and "$" not in words
        assert errors == []


REACHES_SEARCH = """() => { const q = document.querySelector('#pp-q');
  document.activeElement.blur(); q.focus(); return document.activeElement === q; }"""


def test_the_list_under_the_phone_preview_is_out_of_reach_until_the_screen_is_wide(site: tuple) -> None:
    with deck(site, width=390) as (page, errors):
        picker(page)
        listed(page)
        assert page.evaluate(REACHES_SEARCH)
        tile = page.locator(".printpick .pptile").first
        tile.click()
        expect(page.locator(".printpick .ppback")).to_be_visible()
        assert not page.evaluate(REACHES_SEARCH)
        assert page.evaluate("() => document.querySelector('.ppscroll').inert")
        page.set_viewport_size({"width": 1280, "height": 900})
        poll(page, lambda: page.evaluate(REACHES_SEARCH))
        assert not page.evaluate("() => document.querySelector('.ppscroll').inert")
        assert errors == []


def test_the_phones_back_closes_the_picker_and_stays_on_the_page(site: tuple) -> None:
    with deck(site, width=390) as (page, errors):
        page.evaluate("() => history.pushState(null, '', '#cards')")
        address = page.url
        picker(page)
        listed(page)
        history_step(page, "() => history.back()")
        expect(page.locator(".printpick.open")).to_have_count(0)
        assert page.url == address and errors == []


def test_the_binder_is_read_once_however_often_in_my_binder_is_chosen(site: tuple) -> None:
    with deck(site) as (page, errors):
        reads: list[str] = []
        page.on("request", lambda r: reads.append(r.url) if "/collection/api/rows" in r.url else None)
        picker(page)
        listed(page)
        mine, every = (page.locator(f".printpick .ppscope [data-scope={s}]") for s in ("mine", "all"))
        with page.expect_response("**/collection/api/rows?*") as first:
            mine.click()
        first.value.finished()
        settled(page)
        every.click()
        mine.click()
        settled(page)
        assert len(reads) == 1 and errors == []


def watches(page, *finishes: str) -> None:
    rows = [{"set": "aaa", "collector_number": "1", "finish": f} for f in finishes]
    page.route("**/watchlist/api/card?*", lambda r: r.fulfill(json={"ok": True, "watches": rows}))


def one_foil_printing(page) -> None:
    cards = [printing("aaa", "1", finishes=["nonfoil", "foil"])]
    page.route(PRINTS, lambda r: r.fulfill(content_type="application/json", body=answer(cards)))


@pytest.mark.parametrize("finish,watched", [("foil", True), ("normal", False)])
def test_only_the_watched_finish_of_a_printing_says_it_is_on_the_watchlist(
    site: tuple, finish: str, watched: bool
) -> None:
    with deck(site) as (page, errors):
        one_foil_printing(page)
        watches(page, "foil")
        with page.expect_response("**/watchlist/api/card?*") as read:
            picker(page, finish=finish)
        read.value.finished()
        listed(page)
        settled(page)
        button = page.locator(".pppreview .ppwatch")
        assert button.is_disabled() is watched
        assert page.locator(".pppreview .ppwatched").count() == int(watched)
        assert errors == []


def test_watch_stays_offered_without_an_error_when_the_watches_cannot_be_read(site: tuple) -> None:
    with deck(site) as (page, errors):
        one_foil_printing(page)
        held: list = []
        page.route("**/watchlist/api/card?*", lambda r: held.append(r))
        picker(page)
        listed(page)
        poll(page, lambda: len(held) == 1)
        with page.expect_response("**/watchlist/api/card?*") as read:
            fails(held[0])
        read.value.finished()
        settled(page)
        assert page.locator(".pppreview .ppwatch").is_enabled()
        assert page.locator(".printpick .ppstatus.error").count() == 0
        assert errors == []


def test_focus_moves_to_the_watchlist_link_when_the_pressed_watch_button_is_switched_off(site: tuple) -> None:
    with deck(site) as (page, errors):
        one_foil_printing(page)
        watches(page)
        picker(page)
        listed(page)
        button = page.locator(".pppreview .ppwatch")
        button.focus()
        page.keyboard.press("Enter")
        expect(button).to_be_disabled()
        expect(page.locator(".pppreview .ppwatched")).to_be_focused()
        assert errors == []
