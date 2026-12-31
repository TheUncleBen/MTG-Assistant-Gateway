from __future__ import annotations

import os

import pytest

from . import test_kept_data_safe_browser as base
from .test_fixall_G5_saves_browser import BACK, OFFLINE, STRIP, _list, _lost_plus, _stopped
from .test_kept_data_safe_browser import ROWS, SECOND, Planned, _free, _owned, _plus, _put
from .waits import expect, open_page

pytest.importorskip("playwright")
opened, server = base.opened, base.server
COUNT = ".collection .ui-bar[aria-label='Selected cards'] .count"


def test_minus_in_select_mode_keeps_the_count_right(opened, server):
    page, a, b = opened, _put(server, 1), _put(server, 5, condition=2)
    _list(page, server)
    page.locator(".collection .col-select").click()
    for rid in (a, b):
        page.locator(f"li[data-id='{rid}'] .chk input").check()
    page.locator(f"li[data-id='{a}'] form.qty button[value=dec]").first.click()
    expect(page.locator(COUNT)).to_have_text("1 selected", timeout=15000)


def test_the_saved_before_note_goes_when_the_card_menu_adds_a_card(opened, server):
    page, rid = opened, _put(server)
    _list(page, server)
    _lost_plus(page, server, rid)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("already saved this", timeout=15000)
    page.evaluate("() => window.MtgMenu.collect('Cultivate')")
    expect(page.locator(STRIP)).to_have_count(0, timeout=15000)


def test_a_card_that_did_go_is_not_counted_as_picked(opened, server):
    page, a = opened, _put(server, 1)
    _put(server, 5, condition=2)
    _list(page, server)
    where = _stopped(server, page, [a], 0)
    del server.ark.collections["alice"][a]
    server.app.state.gateway.collection._first_pages.clear()
    open_page(page, server.base + where)
    expect(page.locator(COUNT)).to_have_text("0 selected", timeout=15000)


def test_a_search_lets_go_of_picks_that_are_not_shown(opened, server):
    page, first = opened, _put(server, 1)
    for n in range(90):
        _put(server, n + 2)
    _list(page, server)
    open_page(page, server.base + _stopped(server, page, [first], 0))
    expect(page.locator(COUNT)).to_have_text("1 selected1 not shown yet", timeout=15000)
    page.locator("#col-q").fill("nothing")
    expect(page.locator(COUNT)).to_have_text("0 selected", timeout=15000)


def test_a_save_sent_while_the_browser_says_offline_keeps_its_number(opened, server):
    page, rid = opened, _put(server)
    _list(page, server)
    Planned(page, ROWS, "lost", SECOND["too many"])
    page.evaluate(OFFLINE)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("not known", timeout=15000)
    page.evaluate(BACK)
    for _ in range(2):
        _free(page, rid)
        _plus(page, rid)
        page.wait_for_timeout(800)
    assert _owned(server) == [3]


@pytest.mark.parametrize("first", ["offline", "lost"])
def test_a_save_that_is_not_known_shows_the_way_to_sign_in(opened, server, first):
    page, rid = opened, _put(server)
    _list(page, server)
    Planned(page, ROWS, *["never"] * (1 if first == "offline" else 3), *[SECOND["signed out"]] * 9)
    if first == "offline":
        page.evaluate(OFFLINE)
    _plus(page, rid)
    note = page.locator(STRIP)
    expect(note).to_contain_text("not known", timeout=15000)
    page.evaluate(BACK)
    _free(page, rid)
    _plus(page, rid)
    expect(note).to_contain_text("signed out, so it is not known whether Sol Ring was changed", timeout=15000)
    expect(note.get_by_text("Sign in", exact=True)).to_have_count(1)


def test_cards_not_shown_yet_are_named_on_a_phone_too(opened, server):
    page, first = opened, _put(server, 1)
    for n in range(90):
        _put(server, n + 2)
    _list(page, server)
    page.set_viewport_size({"width": 360, "height": 800})
    open_page(page, server.base + _stopped(server, page, [first], 0))
    words = page.locator(COUNT + " .unseen")
    expect(words).to_have_text("1 not shown yet", timeout=15000)
    assert words.evaluate("(e) => e.getBoundingClientRect().width > 40")
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    if where := os.environ.get("MTG_SHOTS"):
        page.screenshot(path=f"{where}/unseen.png")
