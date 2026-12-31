from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest

from .test_editor_browser import _link
from .test_forum_browser import _seed
from .test_kept_feedback_2_browser import chrome, tab
from .test_printing_picker_browser import Server as DeckServer
from .test_suggest_browser import Server
from .waits import expect, open_page, page_ready, quiet

pytest.importorskip("playwright")

__all__ = ["chrome"]


@pytest.fixture(scope="module")
def decks(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[DeckServer, str]]:
    s = DeckServer(tmp_path_factory.mktemp("decks"))
    s.start()
    try:
        yield s, s.sign_in_and_link()
    finally:
        s.stop()


@contextmanager
def goldfish(chrome, decks, strip_token: bool = False) -> Iterator:
    server, sid = decks
    with tab(chrome, server, sid=sid) as (page, errors):
        if strip_token:

            def without(route) -> None:
                got = route.fetch()
                body = re.sub(r"<input[^>]*name=.?csrf.?[^>]*>", "", got.text())
                route.fulfill(response=got, body=body)

            page.route("**/decks/42/goldfish", without)
        open_page(page, f"{server.base}/decks/42/goldfish")
        yield page, errors


def act(page, name: str) -> None:
    page.locator(f".gf-controls [data-act={name}]").click()


def first_in_hand(page) -> str:
    return page.locator("#gf-hand .gf-card").first.get_attribute("data-id")


def test_the_same_sentence_said_twice_is_announced_twice(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        act(page, "keep")
        said = "() => document.getElementById('gf-live').textContent === 'Everything untapped.'"
        act(page, "untap")
        page.wait_for_function(said)
        at_once = page.evaluate(
            "() => { document.querySelector('.gf-controls [data-act=untap]').click();"
            " return document.getElementById('gf-live').textContent; }"
        )
        assert at_once == ""
        page.wait_for_function(said)
        assert errors == []


def test_an_empty_zone_shows_the_sites_empty_state_with_a_bold_line_over_a_quiet_one(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        empty = page.locator("#gf-graveyard .gf-row > .ui-empty")
        assert empty.count() == 1
        look = "e => [getComputedStyle(e).fontWeight, getComputedStyle(e).color]"
        head, rest = empty.locator("p").nth(0), empty.locator("p").nth(1)
        assert head.inner_text() == "No cards in the graveyard"
        assert int(head.evaluate(look)[0]) >= 700 > int(rest.evaluate(look)[0])
        assert head.evaluate(look)[1] != rest.evaluate(look)[1]
        assert errors == []


DONE = """() => [...document.querySelectorAll('#gf-guide .gf-steps li')]
  .filter(li => li.classList.contains('done')).map(li => li.getAttribute('data-step'))"""


@pytest.mark.parametrize(("mulligans", "expected"), [(0, False), (2, True)], ids=["kept", "mulligan"])
def test_the_bottom_step_is_ticked_only_when_a_mulligan_needed_it(chrome, decks, mulligans, expected) -> None:
    with goldfish(chrome, decks) as (page, errors):
        for _ in range(mulligans):
            act(page, "mulligan")
        act(page, "keep")
        if mulligans:
            page.locator("#gf-hand .gf-card").first.click()
            act(page, "bottom")
        done = page.evaluate(DONE)
        assert "hand" in done
        assert ("bottom" in done) is expected
        assert errors == []


def test_hiding_the_guide_without_a_session_token_lasts_for_the_page_and_sends_nothing(chrome, decks) -> None:
    with goldfish(chrome, decks, strip_token=True) as (page, errors):
        assert page.locator("input[name=csrf]").count() == 0
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        page.locator("#gf-guide [data-guide=hide]").click()
        page.locator("#gf-guide").wait_for(state="hidden")
        assert sent == []
        assert errors == []


def test_the_keyboard_stays_in_the_controls_when_the_pressed_button_goes_away(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        keep = page.locator(".gf-controls [data-act=keep]")
        keep.focus()
        page.keyboard.press("Enter")
        keep.wait_for(state="hidden")
        where = "() => !!document.activeElement.closest('.gf-controls') && !document.activeElement.hidden"
        assert page.evaluate(where)
        assert errors == []


def test_the_focus_a_closing_viewer_gives_back_never_beats_the_card_that_was_moved(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        act(page, "keep")
        cid = first_in_hand(page)
        page.locator(".gf-controls [data-act=draw]").focus()
        page.locator("#gf-hand .gf-card").first.dispatch_event("click")
        page.locator(".cardview.open .acts button", has_text="Play to the battlefield").click()
        page.locator(f"#gf-battlefield .gf-card[data-id='{cid}']").wait_for()
        page.locator(".cardview.open").wait_for(state="detached")
        quiet(page)
        focused = page.evaluate("document.activeElement.getAttribute('data-id')")
        assert focused == cid
        assert errors == []


def menu_rows(page) -> list[str]:
    page.locator("#gf-hand .gf-card").first.click(button="right")
    page.locator(".ctxmenu[role=menu]").wait_for()
    return page.locator(".ctxmenu [role=menuitem]").all_inner_texts()


MOVES = ("Play to the battlefield", "Put in the graveyard", "Exile")


def test_a_card_offers_no_game_moves_before_the_hand_is_kept_in_viewer_or_menu(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        rows = menu_rows(page)
        assert any("Copy name" in r for r in rows)
        assert not [r for r in rows if r.strip() in MOVES]
        page.keyboard.press("Escape")
        page.locator(".ctxmenu").wait_for(state="detached")
        quiet(page)
        page.locator("#gf-hand .gf-card").first.click()
        page.locator(".cardview.open").wait_for()
        for label in MOVES:
            expect(page.locator(".cardview.open button", has_text=label)).to_have_count(0)
        page.keyboard.press("Escape")
        expect(page.locator(".cardview.open")).to_have_count(0)
        quiet(page)
        act(page, "keep")
        page.locator("#gf-hand .gf-card").first.click()
        for label in MOVES:
            expect(page.locator(".cardview.open button", has_text=label)).to_have_count(1)
        assert errors == []


def test_the_games_own_moves_sit_above_copy_name_in_the_card_menu(chrome, decks) -> None:
    with goldfish(chrome, decks) as (page, errors):
        act(page, "keep")
        rows = [r.strip() for r in menu_rows(page)]
        copy = rows.index("Copy name")
        assert [rows.index(label) < copy for label in MOVES] == [True, True, True]
        assert errors == []


def two_faced_library(route) -> None:
    got = route.fetch()
    head, rest = got.text().split("id='goldfish-data'>", 1)
    data, tail = rest.split("</script>", 1)
    deck = json.loads(data)
    for card in deck["library"]:
        card["faces"] = [{"name": "Front"}, {"name": "Back"}]
    body = f"{head}id='goldfish-data'>{json.dumps(deck)}</script>{tail}"
    route.fulfill(response=got, body=body)


def test_opening_a_card_in_the_game_looks_only_that_card_up_once(chrome, decks) -> None:
    server, sid = decks
    with tab(chrome, server, sid=sid) as (page, errors):
        page.route("**/decks/42/goldfish", two_faced_library)
        open_page(page, f"{server.base}/decks/42/goldfish")
        asked: list[str] = []
        page.on(
            "request", lambda r: asked.append(urlsplit(r.url).path) if r.resource_type == "fetch" else None
        )
        name = page.locator("#gf-command .gf-card").get_attribute("data-card")
        page.locator("#gf-command .gf-card").click()
        view = page.locator(".cardview.open")
        view.wait_for()
        page_ready(page, idle=True)
        assert name in view.inner_text()
        assert asked == ["/cards/api/text"]
        page.keyboard.press("Escape")
        expect(view).to_have_count(0)
        act(page, "keep")
        with page.expect_request("**/cards/api/text**", timeout=5000):
            page.locator("#gf-hand .gf-card").first.click()
        page_ready(page, idle=True)
        assert asked == ["/cards/api/text"] * 2
        assert errors == []


@pytest.fixture(scope="module")
def forum(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    s = Server(tmp_path_factory.mktemp("forum"))
    _seed(s.ark)
    s.ark.forum_threads[710001]["owner"] = "alice"
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s, _link(s)
    finally:
        s.stop()


@pytest.mark.parametrize(("thread", "offered"), [(700002, 1), (710001, 0)], ids=["someone-elses", "own"])
def test_report_comment_is_offered_on_someone_elses_first_post_only(chrome, forum, thread, offered) -> None:
    server, sid = forum
    with tab(chrome, server, sid=sid) as (page, errors):
        open_page(page, f"{server.base}/forum/thread/{thread}")
        assert page.locator(".fm-post[data-own]").count() == 1 - offered
        page.locator(".fm-post .ph .kebab").click()
        menu = page.locator(".ctxmenu[role=menu]")
        menu.wait_for()
        assert menu.locator("[role=menuitem]", has_text="Copy link").count() == 1
        assert menu.locator("[role=menuitem]", has_text="Report post").count() == offered
        assert errors == []


@pytest.fixture(scope="module")
def guide(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    s = Server(tmp_path_factory.mktemp("guide"))
    s.start()
    try:
        yield s, s.sign_in()
    finally:
        s.stop()


def test_a_live_guide_search_that_fails_is_quiet_and_the_forms_search_still_works(chrome, guide) -> None:
    server, sid = guide
    with tab(chrome, server, sid=sid) as (page, errors):
        open_page(page, f"{server.base}/guide")
        page.route("**/search.json*", lambda r: r.abort())
        with page.expect_event("requestfailed"):
            page.locator("#guide-q").fill("deck")
        page.locator("#guide-q").press("Enter")
        page.wait_for_url("**/guide/search?q=deck")
        page_ready(page)
        assert page.locator("main a[href^='/guide/']").count() > 0
        assert errors == []


@pytest.mark.parametrize(("width", "unfolded"), [(390, False), (1280, True)], ids=["phone", "wide"])
def test_the_guides_contents_start_folded_on_a_phone_only(chrome, guide, width, unfolded) -> None:
    server, sid = guide
    with tab(chrome, server, width, sid=sid) as (page, errors):
        open_page(page, f"{server.base}/guide")
        topics = page.evaluate(
            "[...document.querySelectorAll('main a[href^=\"/guide/\"]')].map(a => a.getAttribute('href'))"
        )
        open_page(page, server.base + next(h for h in topics if "#" not in h and "search" not in h))
        assert page.evaluate("document.querySelector('details.gnav').open") is unfolded
        assert page.locator("details.gnav nav a").first.is_visible() is unfolded
        assert errors == []
