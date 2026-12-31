from __future__ import annotations

import copy
from typing import Any

import pytest

from .test_deck_saves_as_sent_browser import NAME, both_finishes
from .test_fixall_g2_saves_after_check_browser import _pasted_unseen, _without
from .test_fixall_g2_saves_browser import _fresh, _lines, _paste
from .test_fixall_g2_third_check_browser import WARNED, _again, _warned_add, _words
from .test_lost_answers_browser import EDIT, Lost, _move, _quiet_saves, _undo, lost, two_rows
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

__all__ = ["both_finishes", "lost", "two_rows"]

RING = "Sol Ring"


def _stale(lost: Lost) -> None:
    done: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        said = answer.json()
        rows = [r for r in said["rows"] if r["relation_id"] not in said["new_rows"]]
        route.fulfill(status=answer.status, json={**said, "stale": True, "rows": rows})

    lost.page.route(EDIT, take)


def _only_ring(lost: Lost, count: int) -> dict[str, Any]:
    cards = lost.server.ark.decks[42]["cards"]
    row = lost.rows(RING)[0]
    cards[:] = [r for r in cards if r not in lost.rows(RING)] + [row]
    row["quantity"] = count
    _fresh(lost)
    return row


def _add(lost: Lost, text: str, stale: bool = True) -> None:
    if stale:
        _pasted_unseen(lost, text)
        return
    _lines(lost)
    _without(lost, NAME)
    _paste(lost, text)
    lost.note("Added")
    _quiet_saves(lost)


def _copy_to(lost: Lost, row: dict[str, Any], count: int, category: str) -> None:
    twin = copy.deepcopy(row)
    twin.update(id=row["id"] + 9500, quantity=count, categories=[category])
    lost.server.ark.decks[42]["cards"].append(twin)


def _undone(lost: Lost) -> str:
    _undo(lost)
    lost.note("Undone")
    _quiet_saves(lost)
    return _words(lost)


def _redo_there(lost: Lost) -> bool:
    return bool(lost.page.locator(".histtools button", has_text="Redo").is_visible())


@pytest.mark.parametrize("stale", [True, False])
@pytest.mark.parametrize("left", [2, 3])
@pytest.mark.parametrize("more", ["", f"\n2 {NAME}"])
def test_undo_of_an_add_never_goes_below_the_copies_from_before(
    lost: Lost, stale: bool, left: int, more: str
) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"2 {RING}{more}", stale)
    assert row["quantity"] == 4
    row["quantity"] = left
    _undo(lost)
    expect(lost.page.locator(".deck-toast .msg")).not_to_contain_text("Added")
    _quiet_saves(lost)
    assert lost.rows(RING)[0]["quantity"] == left, lost.said()
    if more:
        assert lost.count(NAME) == 0, lost.said()
        assert (f"1 {RING} stayed: changed somewhere else since." in _words(lost)) == (left == 3)


@pytest.mark.parametrize("more", ["", "\n1 Swamp"])
def test_a_gone_card_of_a_list_does_not_hold_back_two_lines_of_another(
    both_finishes: Lost, more: str
) -> None:
    lost = both_finishes
    swamps = lost.count("Swamp")
    _add(lost, f"1 {NAME}\n2 {NAME} *F*\n2 {RING} *F*{more}")
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows(RING) or r["modifier"] != "Foil"]
    said = _undone(lost)
    assert lost.count(NAME) == 0 and lost.count("Swamp") == swamps
    assert "stayed" not in said, said


@pytest.mark.parametrize("stale", [True, False])
def test_copies_moved_out_of_an_added_row_are_named_and_not_added_again(lost: Lost, stale: bool) -> None:
    _add(lost, f"3 {NAME}", stale)
    row = lost.rows(NAME)[0]
    row["quantity"] = 1
    _copy_to(lost, row, 2, "Sideboard")
    said = _undone(lost)
    assert lost.count(NAME) == 2
    assert f"2 {NAME} stayed: changed somewhere else since." in said, said
    assert not _redo_there(lost)


@pytest.mark.parametrize("stale", [True, False])
def test_copies_moved_out_of_a_grown_row_are_named(lost: Lost, stale: bool) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"2 {RING}\n2 {NAME}", stale)
    row["quantity"] = 1
    _copy_to(lost, row, 3, "Sideboard")
    said = _undone(lost)
    assert lost.count(NAME) == 0 and lost.count(RING) == 4
    assert f"2 {RING} stayed: changed somewhere else since." in said, said
    assert not _redo_there(lost)


@pytest.mark.parametrize("stale", [True, False])
def test_a_grown_row_that_is_gone_does_not_hold_back_the_rest(lost: Lost, stale: bool) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"2 {RING}\n2 {NAME}", stale)
    lost.server.ark.decks[42]["cards"].remove(row)
    said = _undone(lost)
    assert lost.count(NAME) == 0 and lost.count(RING) == 0
    assert "stayed" not in said, said


def test_a_new_row_that_stayed_is_named_although_an_older_one_is_gone(lost: Lost) -> None:
    old = _only_ring(lost, 1)
    _add(lost, f"1 {RING} *F*\n2 {NAME}")
    lost.server.ark.decks[42]["cards"].remove(old)
    _again(lost.rows(RING)[0])
    said = _undone(lost)
    assert lost.count(NAME) == 0 and lost.count(RING) == 1
    assert f"1 {RING} stayed: changed somewhere else since." in said, said
    assert not _redo_there(lost)


def test_copies_that_stayed_are_named_once(lost: Lost) -> None:
    _lines(lost)
    _without(lost, NAME)
    _stale(lost)
    _paste(lost, f"2 {NAME}\nSB: 1 {NAME}\n2 {RING} *F*")
    lost.note("Added")
    _quiet_saves(lost)
    main, side = sorted(lost.rows(NAME), key=lambda r: "Sideboard" in (r["categories"] or []))
    lost.server.ark.decks[42]["cards"].remove(main)
    side["quantity"] = 3
    said = _undone(lost)
    assert lost.count(NAME) == 2
    assert said.count("stayed") == 1 and f"2 {NAME} stayed" in said, said


def test_an_undone_add_says_nothing_after_the_next_change(lost: Lost) -> None:
    _warned_add(lost)
    _undo(lost)
    lost.note("Undone.")
    _move(lost, NAME, "Artifact")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])
    lost.page.wait_for_timeout(4000)
    assert WARNED not in lost.said()


def test_the_last_words_come_although_every_look_meets_a_change(lost: Lost) -> None:
    _warned_add(lost)
    looks: list[Any] = []

    def hold(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") and len(looks) < 7:
            looks.append(route)
        else:
            route.fallback()

    lost.page.route(EDIT, hold)
    for i in range(6):
        poll(lost.page, lambda i=i: len(looks) > i)
        lost.menu(NAME).locator(".qtyrow .step").nth(1 if i % 2 == 0 else 0).click()
        lost.page.keyboard.press("Escape")
        _quiet_saves(lost)
        looks[i].continue_()
    if lost.page.locator(".deck-toast .msg", has_text=WARNED).count() == 0:
        poll(lost.page, lambda: len(looks) > 6 or WARNED in lost.said())
    for route in looks[6:]:
        route.continue_()
    lost.note(WARNED)


@pytest.mark.parametrize("width", [390, 1366])
def test_the_counters_keep_their_look_and_warn_in_red(lost: Lost, width: int) -> None:
    page = lost.page
    page.set_viewport_size({"width": width, "height": 844})
    look = "(n) => { const s = getComputedStyle(n); return [s.color, parseFloat(s.fontSize), s.fontWeight]; }"
    open_page(page, f"{lost.server.base}/decks/42/help", idle=False)
    area = page.locator("textarea[data-words]").first
    count = page.locator("[data-words-count]").first
    calm = count.evaluate(look)
    area.fill("three short words")
    warned = count.evaluate(look)
    assert calm[1] == warned[1] < area.evaluate(look)[1]
    assert warned[0] != calm[0] and int(warned[2]) >= 700
    open_page(page, f"{lost.server.base}/decks/new-package", idle=False)
    assert page.locator("#np-name-c").evaluate(look) == calm
