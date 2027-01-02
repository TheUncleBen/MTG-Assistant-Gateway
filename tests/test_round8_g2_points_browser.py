from __future__ import annotations

import re
from typing import Any

import pytest

from .test_deck_category_as_picked_browser import _open
from .test_fixall_g2_saves_browser import _all_picked
from .test_lost_answers_browser import EDIT, Lost, _quiet_saves, _undo, lost
from .test_round8_g2_browser import RING, _bar, _category_menu, _finishes, _set_finish
from .waits import expect, open_page, poll, resize, settled

__all__ = ["lost"]

REFUSED = {"ok": False, "error": "rate_limited", "message": "Archidekt is busy. Try again in a minute."}


def _refuse(lost: Lost, nth: int) -> list[int]:
    seen: list[int] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        seen.append(1)
        if len(seen) == nth:
            route.fulfill(status=429, json=REFUSED)
            return
        route.continue_()

    lost.page.route(EDIT, take)
    return seen


@pytest.mark.parametrize("nth", [1, 2])
def test_try_again_saves_the_rest_of_a_selection_as_one_change(lost: Lost, nth: int) -> None:
    cards = _finishes(lost, "Normal", "Normal")
    _refuse(lost, nth)
    _all_picked(lost)
    _set_finish(lost, "foil")
    again = _bar(lost).get_by_role("button", name="Try again")
    expect(again).to_be_visible()
    assert ("cards are saved." in _bar(lost).inner_text()) is (nth == 2)
    again.click()
    expect(_bar(lost)).to_contain_text("Finish set to foil.")
    _quiet_saves(lost)
    main = [c for c in cards if not {"Maybeboard", "Commander"} & set(c.get("categories") or [])]
    assert [(c["card"]["oracleCard"]["name"], c["categories"]) for c in main if c["modifier"] != "Foil"] == []
    _undo(lost)
    lost.note("Undone.")
    assert all(c["modifier"] == "Normal" for c in main)


def test_try_again_leaves_out_a_card_that_is_no_longer_picked(lost: Lost) -> None:
    cards = _finishes(lost, "Normal", "Normal")
    _refuse(lost, 1)
    _all_picked(lost)
    _set_finish(lost, "foil")
    again = _bar(lost).get_by_role("button", name="Try again")
    expect(again).to_be_visible()
    lost.card(RING).first.click()
    again.click()
    expect(_bar(lost)).to_contain_text("Finish set to foil.")
    _quiet_saves(lost)
    assert {c["modifier"] for c in cards if c["card"]["oracleCard"]["name"] == RING} == {"Normal"}


@pytest.mark.parametrize("width", [360, 412])
def test_the_view_button_has_the_arrow_of_the_pick_lists(lost: Lost, width: int) -> None:
    resize(lost.page, {"width": width, "height": 900})
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    button = lost.page.locator(".toolbar .viewbtn")
    expect(button).to_be_visible()
    off, same = button.evaluate(
        """(b) => { const s = b.querySelector('svg.chev'), q = s.getBoundingClientRect(),
          r = b.getBoundingClientRect(), i = document.createElement('i');
          i.style.color = 'var(--orange-text)'; b.append(i);
          const same = getComputedStyle(i).color === getComputedStyle(s).color; i.remove();
          return [Math.abs(q.top + q.bottom - r.top - r.bottom) / 2, same]; }"""
    )
    assert off <= 1.5 and same


def test_both_boxes_for_a_new_category_ask_the_same(lost: Lost) -> None:
    _open(lost, Simic_Signet=["Ramp"])
    _category_menu(lost, "Ramp").get_by_role("menuitem", name="Add category").click()
    box = lost.page.locator(".mtgbox:visible")
    field = box.get_by_label("Category name")
    expect(field).to_have_attribute("placeholder", "e.g. Removal")


def test_a_row_that_opens_a_box_ends_in_dots(lost: Lost) -> None:
    lost.card(RING).first.click(button="right")
    expect(lost.page.get_by_role("menuitem", name="Lock categories…", exact=True)).to_have_count(1)


def test_the_undo_box_is_as_wide_as_the_boxes_beside_it(lost: Lost) -> None:
    resize(lost.page, {"width": 1280, "height": 800})
    lost.page.route(
        "**/undo-form",
        lambda route: route.fulfill(
            content_type="text/html",
            body="<div id='undo-confirm'><h2>Aesi</h2><p>Undo puts the deck back as it was before.</p></div>",
        ),
    )
    lost.page.evaluate(
        """async () => { const f = document.createElement('form'); f.method = 'post'; f.action = '/undo-form';
          f.setAttribute('data-undo-box', ''); f.innerHTML = '<button>Undo</button>';
          document.querySelector('main').append(f);
          const s = document.createElement('script'); s.src = '/static/undo-box.js';
          await new Promise((ok) => { s.onload = ok; document.head.append(s); });
          f.querySelector('button').click(); }"""
    )
    box = lost.page.locator(".mtgbox:visible")
    poll(lost.page, lambda: box.count() == 1)
    settled(lost.page)
    assert box.evaluate("(b) => b.offsetWidth / parseFloat(getComputedStyle(b).fontSize)") <= 31


def test_the_rules_a_deck_breaks_are_said_once(lost: Lost) -> None:
    _finishes(lost, "Normal", "Normal")
    seen: list[int] = []

    def take(route: Any) -> None:
        answer = route.fetch()
        if '"refresh"' in (route.request.post_data or ""):
            route.fulfill(response=answer)
            return
        seen.append(1)
        said = [
            "The deck now breaks its format's rules: size.",
            "The deck now breaks its format's rules: size; copies.",
        ]
        route.fulfill(response=answer, json={**answer.json(), "warnings": [said[len(seen) - 1]]})

    lost.page.route(EDIT, take)
    _all_picked(lost)
    _set_finish(lost, "foil")
    lost.note("breaks its format's rules: size; copies.")
    assert lost.said().count("breaks its format's rules") == 1, lost.said()


def test_deck_stats_has_bars_and_deck_reports_a_document(lost: Lost) -> None:
    same = lost.page.evaluate(
        """() => [['#stats', 'stats'], ['/reports?deck_id=42', 'report']].map(([end, name]) => {
          const a = [...document.querySelectorAll('a[href]')].find((l) =>
            l.getAttribute('href').endsWith(end) && l.textContent.includes('Deck ')
            && l.querySelector('svg'));
          return a ? a.querySelector('svg').innerHTML === window.MtgMenu.icon(name).innerHTML : null; })"""
    )
    assert same == [True, True]


def test_deleting_a_category_names_the_choice_for_its_cards(lost: Lost) -> None:
    _open(lost, Simic_Signet=["Ramp"], Sol_Ring=["Ramp"])
    _category_menu(lost, "Ramp").get_by_role("menuitem", name="Delete").click()
    box = lost.page.locator(".mtgbox:visible")
    expect(box.locator("label[for=catmove]")).to_have_text("Its cards")
    pick = box.locator("#catmove")
    pick.select_option(label="Stay, without a category")
    expect(box).to_contain_text("cards stay in the deck, listed by their type or their other category.")
    expect(box).to_contain_text("a snapshot of the deck as it was before is kept under History")


SECOND = """() => { const body = document.createElement('div');
  body.innerHTML = '<input id="second">'; window.MtgBox.open({ title: 'Second', body }); }"""


@pytest.mark.parametrize("good", [True, False])
def test_a_late_rename_leaves_the_box_that_is_open_now(lost: Lost, good: bool) -> None:
    page, held = lost.page, []
    page.route(re.compile(r"/decks/api/decks/42/rename$"), held.append)
    page.locator(".banner button[aria-haspopup=menu]:visible", has_text="More").click()
    page.get_by_role("menuitem", name="Rename…").click()
    page.locator("#dk-name").fill("Another name")
    page.locator(".mtgbox:visible .acts button", has_text="Rename").click()
    poll(page, lambda: bool(held))
    page.keyboard.press("Escape")
    expect(page.locator("#dk-name")).to_have_count(0)
    page.evaluate(SECOND)
    page.locator("#second").fill("typed here")
    held[0].fulfill(
        json={"ok": good, "message": "Archidekt refused the change."},
        status=200 if good else 502,
        headers={"X-MTG-Answered": "1", "Content-Type": "application/json"},
    )
    toast = page.locator(".toast", has_text="Renamed to “Another name”" if good else "was not renamed")
    expect(toast).to_be_visible()
    if good:
        expect(toast.get_by_role("button", name="Reload")).to_be_visible()
    else:
        expect(toast).to_contain_text("Archidekt refused the change.")
    expect(page.locator("#second")).to_have_value("typed here")


def test_a_rename_without_an_answer_is_asked_again_and_done_once(lost: Lost) -> None:
    ids: list[str] = []

    def take(route: Any) -> None:
        ids.append(route.request.headers.get("x-save-id", ""))
        if len(ids) == 1:
            route.fetch()
            route.abort()
            return
        route.continue_()

    lost.page.route(re.compile(r"/decks/api/decks/42/rename$"), take)
    said = lost.page.evaluate(
        """() => window.MtgMenu.post('/decks/api/decks/42/rename', { name: 'Once more' })"""
    )
    assert said["ok"] and len(ids) == 2 and ids[0] and ids[0] == ids[1]
    assert lost.server.ark.decks[42]["name"] == "Once more"


@pytest.mark.parametrize("height", [420, 900])
def test_the_menu_of_a_card_opens_below_the_top_bar(lost: Lost, height: int) -> None:
    page = lost.page
    resize(page, {"width": 1280, "height": height})
    open_page(page, f"{lost.server.base}/decks/42?view=list")
    row = page.locator(f'.deckview .row[data-card^="{RING}"]').first
    row.scroll_into_view_if_needed()
    row.click(button="right")
    menu = page.locator("[role=menu]:visible").last
    menu.wait_for()
    settled(page)
    bar = page.locator("header.topbar").evaluate("e => e.getBoundingClientRect().bottom")
    assert menu.evaluate("e => e.getBoundingClientRect().top") >= bar
    drawn = menu.evaluate(
        """(m) => Object.fromEntries([...m.querySelectorAll('[role=menuitem]')].map(b => [
          b.textContent.trim(),
          b.querySelector('svg') ? b.querySelector('svg').innerHTML : '']))"""
    )
    same = page.evaluate("() => { const i = window.MtgMenu.icon('card'); return i.innerHTML; }")
    assert drawn["Open card"][:30] == same[:30], drawn["Open card"]
