from __future__ import annotations

import copy
from typing import Any

import pytest

from .test_deck_category_as_picked_browser import _add as _add_picked
from .test_deck_category_as_picked_browser import _ends, _open, _review
from .test_deck_saves_as_sent_browser import NAME, both_finishes
from .test_fixall_g2_saves_after_check_browser import _pasted_unseen, _without
from .test_fixall_g2_saves_browser import _all_picked, _bulk, _checked, _fresh, _lines, _paste
from .test_fixall_g2_third_check_browser import WARNED, _again, _warned_add, _words
from .test_lost_answers_browser import EDIT, Lost, _move, _quiet_saves, _undo, lost, two_rows
from .waits import expect, open_page, poll, resize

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
        rows = [r for r in said["rows"] if r["relation_id"] not in said.get("new_rows", [])]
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


def _quick(lost: Lost) -> None:
    lost.add(RING)
    lost.note("Added")
    _quiet_saves(lost)


def _page_count(lost: Lost, name: str) -> int:
    rows = lost.page.locator(f'.deckview .row[data-card="{name}"]')
    return sum(int(n) for n in rows.evaluate_all("(all) => all.map((r) => r.dataset.qty)"))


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


@pytest.mark.parametrize("own", [1, 3])
def test_undo_of_two_quick_adds_stops_at_the_copies_from_before(lost: Lost, own: int) -> None:
    row = _only_ring(lost, own)
    _quick(lost)
    row["quantity"] = own
    _quick(lost)
    assert row["quantity"] == own + 1
    _undone(lost)
    assert row["quantity"] == own
    _undo(lost)
    _quiet_saves(lost)
    lost.note("Undone")
    assert row["quantity"] == own


@pytest.mark.parametrize("left", [2, 3])
def test_undo_of_a_quick_add_after_a_move_stops_at_the_copies_from_before(lost: Lost, left: int) -> None:
    row = _only_ring(lost, 3)
    _quick(lost)
    row["quantity"] = left
    _move(lost, RING, "Sorcery")
    _quiet_saves(lost)
    _undone(lost)
    _undo(lost)
    _quiet_saves(lost)
    lost.note("Undone" if left == 3 else "changed somewhere else")
    assert row["quantity"] == left == _page_count(lost, RING)


def test_undo_of_a_plus_stops_at_the_copies_from_before(lost: Lost) -> None:
    row = _only_ring(lost, 3)
    lost.menu(RING).locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    poll(lost.page, lambda: row["quantity"] == 4)
    _quiet_saves(lost)
    row["quantity"] = 3
    _move(lost, RING, "Sorcery")
    _quiet_saves(lost)
    _undone(lost)
    _undo(lost)
    _quiet_saves(lost)
    assert row["quantity"] == 3, lost.said()


@pytest.mark.parametrize("stale", [True, False])
def test_a_card_raised_elsewhere_does_not_hold_back_the_rest(lost: Lost, stale: bool) -> None:
    row = _only_ring(lost, 2)
    swamps = lost.count("Swamp")
    _add(lost, f"1 {RING}\n2 {NAME}\n1 Swamp", stale)
    row["quantity"] = 5
    _undone(lost)
    assert (lost.count(NAME), lost.count("Swamp"), row["quantity"]) == (0, swamps, 4), lost.said()
    assert _redo_there(lost)


@pytest.mark.parametrize("stale", [True, False])
def test_the_page_shows_the_count_of_a_card_left_out_and_redo_works(lost: Lost, stale: bool) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"2 {RING}\n2 {NAME}", stale)
    row["quantity"] = 2
    _undone(lost)
    assert _page_count(lost, RING) == 2
    lost.page.locator(".histtools button", has_text="Redo").click()
    lost.note("Redone")
    _quiet_saves(lost)
    assert (lost.count(RING), lost.count(NAME)) == (2, 2), lost.said()
    assert _page_count(lost, RING) == 2


@pytest.mark.parametrize("stale", [True, False])
def test_an_added_row_moved_beside_a_larger_one_loses_no_strange_copy(lost: Lost, stale: bool) -> None:
    _add(lost, f"1 {NAME}\nSB: 3 {NAME}\n1 {RING} *F*", stale)
    row = next(r for r in lost.rows(NAME) if r["quantity"] == 1)
    row.update(categories=["Sideboard"], quantity=3)
    said = _undone(lost)
    assert row["quantity"] >= 2 and lost.count(NAME) == 2
    assert f"2 copies of {NAME} stayed: that change didn't add them." in said, said


@pytest.mark.parametrize("how", ["other gone, moved", "other moved", "swapped"])
def test_undo_takes_no_more_from_a_raised_row_than_one_line_added(both_finishes: Lost, how: str) -> None:
    lost = both_finishes
    small = f"1 {NAME} *F*" if how == "other moved" else f"SB: 1 {NAME}"
    _add(lost, f"3 {NAME}\n{small}\n1 {RING} *F*")
    large, row = sorted(lost.rows(NAME), key=lambda r: -r["quantity"])
    row["quantity"] = 3
    if how == "other gone, moved":
        lost.server.ark.decks[42]["cards"].remove(large)
        row["categories"] = ["Sorcery"]
    else:
        large["categories"] = ["Sideboard"]
        row["categories"] = ["Sorcery"]
    said = _undone(lost)
    assert row["quantity"] >= 2, said
    moved = how == "other gone, moved"
    why = (
        f"{NAME} stayed: changed somewhere else since."
        if moved
        else f"2 copies of {NAME} stayed: that change"
    )
    assert why in said, said
    assert _redo_there(lost) is not moved


@pytest.mark.parametrize("view", ["", "&q=set"])
def test_a_refused_undo_shows_the_deck_as_it_is(lost: Lost, view: str) -> None:
    row = _only_ring(lost, 1)
    code = row["card"]["edition"]["editioncode"]
    where = f"/decks/42?view=text{view and '&q=' + code}"
    open_page(lost.page, f"{lost.server.base}{where}", idle=False)
    _quick(lost)
    row["quantity"] = 1
    _copy_to(lost, row, 1, "Ramp")
    twin = lost.rows(RING)[-1]
    if view:
        twin["card"] = {**twin["card"], "edition": {**row["card"]["edition"], "editioncode": "zzz"}}
    _undo(lost)
    _quiet_saves(lost)
    assert lost.count(RING) == 2
    assert _page_count(lost, RING) == (1 if view else 2)


def test_a_failed_undo_leaves_no_menu_on_a_card_that_is_gone(lost: Lost) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"1 {RING}\n2 {NAME}", False)
    size = lost.page.locator(".banner").inner_text()
    held: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' not in (route.request.post_data or ""):
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        elif held:
            route.continue_()
        else:
            held.append(route)

    lost.page.route(EDIT, take)
    lost.page.locator(".histtools button", has_text="Undo").click()
    poll(lost.page, lambda: bool(held))
    lost.note("Undoing…")
    lost.server.ark.decks[42]["cards"].remove(row)
    lost.menu(RING)
    held[0].continue_()
    lost.note("Undo not saved")
    expect(lost.page.locator(".ctxmenu")).to_have_count(0)
    assert _page_count(lost, RING) == 0
    assert lost.page.locator(".banner").inner_text() != size


def test_an_added_row_moved_beside_another_goes_out_too(lost: Lost) -> None:
    _add(lost, f"1 {NAME}\nSB: 3 {NAME}")
    next(r for r in lost.rows(NAME) if r["quantity"] == 1)["categories"] = ["Sideboard"]
    said = _undone(lost)
    assert lost.count(NAME) == 0
    assert "stayed" not in said, said


@pytest.mark.parametrize("stale", [True, False])
def test_the_page_shows_copies_split_off_elsewhere_after_an_undo(lost: Lost, stale: bool) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"2 {RING}\nSB: 1 {RING}\n2 {NAME}", stale)
    row["quantity"] = 2
    _copy_to(lost, row, 2, "Ramp")
    _undone(lost)
    assert (lost.count(RING), lost.count(NAME)) == (4, 0)
    assert _page_count(lost, RING) == 4


def test_a_hidden_row_that_grew_is_not_called_changed(lost: Lost) -> None:
    _lines(lost)
    _without(lost, NAME)
    row = _only_ring(lost, 2)
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q=Forest", idle=False)
    _stale(lost)
    _paste(lost, f"1 {RING}\nSB: 1 {RING}\n1 {NAME}")
    lost.note("Added")
    _quiet_saves(lost)
    side = next(r for r in lost.rows(RING) if r is not row)
    lost.server.ark.decks[42]["cards"].remove(side)
    said = _undone(lost)
    assert (lost.count(RING), lost.count(NAME)) == (2, 0)
    assert "stayed" not in said, said
    assert _redo_there(lost)


def test_a_gone_card_does_not_hold_back_a_card_that_grew_and_got_a_row(both_finishes: Lost) -> None:
    lost = both_finishes
    _only_ring(lost, 1)
    _add(lost, f"1 {RING}\n1 {RING} *F*\n2 {NAME}")
    lost.server.ark.decks[42]["cards"].remove(lost.rows(NAME)[0])
    said = _undone(lost)
    assert lost.count(RING) == 1
    assert "stayed" not in said, said


def test_two_rows_of_one_card_that_stay_are_named_once(both_finishes: Lost) -> None:
    lost = both_finishes
    _add(lost, f"1 {NAME}\n1 {NAME} *F*\n1 {RING}", False)
    for row in lost.rows(NAME):
        row["quantity"] += 1
    said = _undone(lost)
    assert lost.count(NAME) == 2
    assert f"2 copies of {NAME} stayed: that change didn't add them." in said, said


def test_a_failed_undo_keeps_its_words_beside_the_late_ones(lost: Lost) -> None:
    fails = [True]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            if fails:
                route.fulfill(status=502, json={"ok": False, "error": "archidekt", "message": "Resting."})
            else:
                route.continue_()
            return
        if '"undo"' in (route.request.post_data or ""):
            route.fulfill(status=502, json={"ok": False, "error": "archidekt", "message": "Resting."})
            return
        answer = route.fetch()
        route.fulfill(status=answer.status, json={**answer.json(), "stale": True, "warnings": [WARNED]})

    lost.page.route(EDIT, take)
    lost.add("Swamp")
    lost.note("Refreshing")
    lost.page.locator(".histtools button", has_text="Undo").click()
    lost.note("Undo not saved")
    fails.clear()
    lost.note(WARNED)
    assert "Undo not saved" in lost.said()


@pytest.mark.parametrize("width", [390, 1366])
def test_the_counters_keep_their_look_and_warn_in_red(lost: Lost, width: int) -> None:
    page = lost.page
    resize(page, {"width": width, "height": 844})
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


def test_an_unread_undo_of_a_removal_keeps_the_older_changes_in_reach(lost: Lost) -> None:
    _only_ring(lost, 2)
    _lines(lost)
    _quick(lost)
    lost.remove(NAME)
    poll(lost.page, lambda: lost.count(NAME) == 0)
    _quiet_saves(lost)
    _stale(lost)
    _undo(lost)
    lost.note("Undone.")
    _quiet_saves(lost)
    assert _page_count(lost, NAME) == lost.count(NAME) == 1
    assert "Older changes can't be undone here any more" not in _words(lost)
    had = lost.count(RING)
    lost.page.locator(".histtools button", has_text="Undo").click()
    poll(lost.page, lambda: lost.count(RING) == had - 1)


@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize("zone", ["", "SB: "])
def test_undo_leaves_a_strange_copy_although_the_sum_is_the_same(
    both_finishes: Lost, zone: str, split: bool
) -> None:
    lost = both_finishes
    _add(lost, f"1 {NAME}\n{zone}2 {NAME} *F*\n1 {RING} *F*")
    normal, foil = sorted(lost.rows(NAME), key=lambda r: r["modifier"] == "Foil")
    normal["quantity"], foil["quantity"] = 2, 1
    if split:
        _copy_to(lost, foil, 1, "Ramp")
    said = _undone(lost)
    assert normal["quantity"] == 1 and normal in lost.rows(NAME)
    assert lost.count(NAME) == (2 if split else 1)
    assert f"{NAME} stayed" in said, said
    assert not _redo_there(lost)


@pytest.mark.parametrize("more", ["", f"\n2 {NAME}"])
def test_a_line_left_alone_goes_out_whole_whatever_else_was_added(both_finishes: Lost, more: str) -> None:
    lost = both_finishes
    _only_ring(lost, 2)
    _add(lost, f"1 {RING}\n3 {RING} *F*{more}")
    foil = next(r for r in lost.rows(RING) if r["modifier"] == "Foil")
    foil["quantity"] = 4
    said = _undone(lost)
    assert (foil["quantity"], lost.count(RING), lost.count(NAME)) == (1, 3, 0)
    assert f"1 copy of {RING} stayed: that change didn't add it." in said, said


def test_a_strange_copy_in_a_row_that_grew_is_named(lost: Lost) -> None:
    row = _only_ring(lost, 2)
    _quick(lost)
    row["quantity"] = 4
    said = _undone(lost)
    assert row["quantity"] == 3
    assert f"1 copy of {RING} stayed: that change didn't add it." in said, said


def test_a_filtered_page_shows_a_new_row_that_fits(lost: Lost) -> None:
    row = _only_ring(lost, 1)
    code = row["card"]["edition"]["editioncode"]
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q={code}", idle=False)
    _quick(lost)
    _copy_to(lost, row, 2, "Ramp")
    _undone(lost)
    assert lost.count(RING) == _page_count(lost, RING) == 3


def _slow_reads(lost: Lost) -> list[Any]:
    held: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") and not held:
            held.append(route)
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    return held


def test_undoing_ends_when_the_cards_are_kept(lost: Lost) -> None:
    _add(lost, f"12 {NAME}", False)
    held = _slow_reads(lost)
    lost.page.locator(".histtools button", has_text="Undo").click()
    lost.note("Undoing…")
    held[0].continue_()
    lost.page.get_by_role("button", name="Keep them").wait_for()
    assert "Undoing" not in lost.said()
    lost.page.get_by_role("button", name="Keep them").click()
    _quiet_saves(lost)
    assert lost.count(NAME) == 12
    assert "Added 12 cards" in lost.said() and "Undoing" not in lost.said()


def test_a_slow_redo_says_that_it_runs(lost: Lost) -> None:
    _add(lost, f"2 {NAME}", False)
    _undone(lost)
    held: list[Any] = []
    lost.page.route(EDIT, held.append)
    lost.page.locator(".histtools button", has_text="Redo").click()
    lost.note("Redoing…")
    assert "Undoing" not in lost.said()
    lost.page.unroute(EDIT)
    held[0].continue_()
    lost.note("Redone.")
    assert "Redoing" not in lost.said()


def test_a_failed_undo_keeps_its_words_beside_a_plus_that_was_waiting(lost: Lost) -> None:
    row = _only_ring(lost, 2)
    _add(lost, f"1 {RING}\n2 {NAME}", False)
    held: list[Any] = []
    refused: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            if held:
                route.continue_()
            else:
                held.append(route)
        elif refused:
            route.continue_()
        else:
            refused.append(True)
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})

    lost.page.route(EDIT, take)
    lost.page.locator(".histtools button", has_text="Undo").click()
    poll(lost.page, lambda: bool(held))
    lost.menu(RING).locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    held[0].continue_()
    poll(lost.page, lambda: row["quantity"] == 4)
    _quiet_saves(lost)
    lost.note("Saved.")
    assert "Undo not saved" in lost.said()


def test_lines_that_went_into_one_row_go_out_when_nothing_changed(lost: Lost) -> None:
    _add(lost, f"1 {NAME}\n1 {NAME}\nSB: 3 {NAME}\n1 {RING} *F*")
    said = _undone(lost)
    assert lost.count(NAME) == 0, said
    assert "stayed" not in said, said


def test_a_list_goes_out_whole_when_a_row_grew_and_nothing_changed(both_finishes: Lost) -> None:
    lost = both_finishes
    _only_ring(lost, 1)
    _add(lost, f"1 {RING}\n1 {RING} *F*\nSB: 3 {RING}\n2 {NAME}")
    said = _undone(lost)
    assert (lost.count(RING), lost.count(NAME)) == (1, 0), said
    assert "stayed" not in said, said


def _held_first(lost: Lost) -> list[Any]:
    held: list[Any] = []

    def take(route: Any) -> None:
        if held or '"refresh"' in (route.request.post_data or ""):
            route.continue_()
        else:
            held.append(route)

    lost.page.route(EDIT, take)
    return held


def _press(lost: Lost, word: str) -> None:
    lost.page.locator(".histtools button", has_text=word).click()


def _plus(lost: Lost, name: str) -> None:
    lost.menu(name).locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")


def test_a_refused_undo_beside_a_waiting_plus_shows_the_decks_count(lost: Lost) -> None:
    row = _only_ring(lost, 2)
    lost.add("Swamp")
    lost.note("Added")
    _quiet_saves(lost)
    _plus(lost, RING)
    poll(lost.page, lambda: row["quantity"] == 3)
    _quiet_saves(lost)
    held = _held_first(lost)
    _press(lost, "Undo")
    poll(lost.page, lambda: bool(held))
    _plus(lost, "Swamp")
    row["quantity"] = 7
    row["id"] += 9000
    row["card"] = {**row["card"], "collectorNumber": "999"}
    held[0].continue_()
    lost.note("This is what the deck shows now.")
    _quiet_saves(lost)
    assert _page_count(lost, RING) == 7


def test_a_refused_redo_keeps_its_words_beside_a_waiting_plus(lost: Lost) -> None:
    _only_ring(lost, 2)
    _add(lost, f"1 {RING}\n2 {NAME}", False)
    _undone(lost)
    held = _held_first(lost)
    _press(lost, "Redo")
    poll(lost.page, lambda: bool(held))
    _plus(lost, RING)
    held[0].fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
    lost.note("Saved.")
    _quiet_saves(lost)
    assert "Redo not saved" in lost.said()


@pytest.mark.parametrize("first", [1, 2])
def test_plain_lines_go_out_whole_when_they_went_into_a_foil_row(both_finishes: Lost, first: int) -> None:
    lost = both_finishes
    row = _only_ring(lost, 1)
    row["modifier"] = "Foil"
    _add(lost, f"{first} {RING}\nSB: 3 {RING}\n1 {NAME}")
    said = _undone(lost)
    assert (lost.count(RING), lost.count(NAME)) == (1, 0), said
    assert "stayed" not in said, said


@pytest.mark.parametrize("how", ["finish changed", "grown row gone"])
def test_a_change_that_touches_no_count_holds_back_nothing(both_finishes: Lost, how: str) -> None:
    lost = both_finishes
    old = _only_ring(lost, 1)
    if how == "finish changed":
        _add(lost, f"1 {NAME}\n3 {NAME} *F*\n1 {RING}")
        next(r for r in lost.rows(NAME) if r["modifier"] == "Foil")["modifier"] = "Normal"
    else:
        _add(lost, f"1 {RING}\n3 {RING} *F*\n1 {NAME}")
        lost.server.ark.decks[42]["cards"].remove(old)
    said = _undone(lost)
    assert (lost.count(NAME), lost.count(RING)) == (0, 1 if how == "finish changed" else 0), said
    assert "stayed" not in said, said


def test_undoing_stays_until_the_undo_ends(lost: Lost) -> None:
    _only_ring(lost, 2)
    _quick(lost)
    held = _slow_reads(lost)
    _press(lost, "Undo")
    lost.note("Undoing…")
    toast = lost.page.locator(".deck-toast")
    assert toast.locator(".msg").inner_text().startswith("Undoing…")
    expect(toast.get_by_role("button", name="Undo", exact=True)).to_be_disabled()
    _plus(lost, NAME)
    lost.page.wait_for_timeout(10000)
    lost.note("Undoing…")
    held[0].continue_()
    poll(lost.page, lambda: lost.count(RING) == 2)
    _quiet_saves(lost)
    assert "Undoing" not in lost.said()


def test_undoing_comes_back_after_the_question_is_answered_with_yes(lost: Lost) -> None:
    _add(lost, f"12 {NAME}", False)
    _press(lost, "Undo")
    yes = lost.page.locator("button.danger:visible", has_text="Remove ")
    yes.wait_for()
    held: list[Any] = []
    lost.page.route(EDIT, held.append)
    yes.last.click()
    lost.note("Undoing…")
    lost.page.unroute(EDIT)
    held[0].continue_()
    lost.note("Undone.")
    assert lost.count(NAME) == 0


def test_what_an_undo_left_can_be_read_beside_a_waiting_plus(lost: Lost) -> None:
    _add(lost, f"3 {NAME}\n1 {RING} *F*", False)
    lost.rows(NAME)[0]["quantity"] = 5
    held = _slow_reads(lost)
    _press(lost, "Undo")
    poll(lost.page, lambda: bool(held))
    _plus(lost, "Forest")
    held[0].continue_()
    lost.note("Saved.")
    _quiet_saves(lost)
    assert f"2 copies of {NAME} stayed: that change didn't add them." in _words(lost)
    toast = lost.page.locator(".deck-toast")
    expect(toast.get_by_role("button", name="Redo", exact=True)).to_have_count(0)


def _refused_undo_beside(lost: Lost, name: str) -> None:
    held = _slow_reads(lost)
    refused: list[bool] = []

    def refuse(route: Any) -> None:
        if refused or '"refresh"' in (route.request.post_data or ""):
            route.fallback()
        else:
            refused.append(True)
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})

    lost.page.route(EDIT, refuse)
    _press(lost, "Undo")
    poll(lost.page, lambda: bool(held))
    _plus(lost, name)
    held[0].continue_()
    lost.note("Undo not saved")
    lost.note("Saved")
    _quiet_saves(lost)


@pytest.mark.parametrize("beside", ["Forest", RING])
def test_the_words_of_a_failed_undo_go_when_the_next_one_works(lost: Lost, beside: str) -> None:
    _add(lost, f"2 {NAME}", False)
    _refused_undo_beside(lost, beside)
    _press(lost, "Undo")
    _quiet_saves(lost)
    _press(lost, "Undo")
    _quiet_saves(lost)
    lost.note("Undone.")
    assert lost.count(NAME) == 0
    assert "Undo not saved" not in lost.said() and "breaks" not in lost.said(), lost.said()


def test_a_refused_undo_keeps_its_words_beside_a_custom_card(lost: Lost) -> None:
    _add(lost, f"2 {NAME}", False)
    _refused_undo_beside(lost, "Grizzled Mentor")
    assert "Undo not saved" in lost.said()


def test_undoing_stays_when_a_plus_of_a_custom_card_is_taken_back(lost: Lost) -> None:
    _add(lost, f"2 {NAME}", False)
    held = _slow_reads(lost)
    _press(lost, "Undo")
    lost.note("Undoing…")
    menu = lost.menu("Grizzled Mentor")
    menu.locator(".qtyrow").evaluate(
        "(row) => { for (const i of [1, 0]) row.querySelectorAll('.step')[i].click(); }"
    )
    lost.page.keyboard.press("Escape")
    lost.note("Undoing…")
    lost.page.wait_for_function("() => !document.querySelector('.deck-toast').textContent.includes('Saving')")
    lost.note("Undoing…")
    held[0].continue_()
    _quiet_saves(lost)
    assert "Undoing" not in lost.said()


def test_the_undo_button_of_a_message_works_again_after_keep_them(lost: Lost) -> None:
    _add(lost, f"12 {NAME}", False)
    button = lost.page.locator(".deck-toast").get_by_role("button", name="Undo", exact=True)
    button.click()
    lost.page.get_by_role("button", name="Keep them").click()
    _quiet_saves(lost)
    expect(button).to_be_enabled()


def test_two_refusals_leave_only_the_words_that_are_still_true(lost: Lost) -> None:
    _add(lost, f"2 {NAME}", False)
    refuse = [True]

    def take(route: Any) -> None:
        if refuse and '"refresh"' not in (route.request.post_data or ""):
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _plus(lost, RING)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    _press(lost, "Undo")
    lost.note("Undo not saved")
    _quiet_saves(lost)
    refuse.clear()
    _press(lost, "Undo")
    lost.note("Undone.")
    assert "Quantity not saved" in lost.said() and "Undo not saved" not in lost.said()


def test_what_a_redo_in_part_has_to_say_stays_beside_a_waiting_plus(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    _add_picked(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    _press(lost, "Undo")
    _ends(lost, NAME, (1, ["Ramp"]))
    _quiet_saves(lost)
    sent: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        sent.append(route)
        if len(sent) == 2:
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        elif len(sent) > 2:
            route.continue_()

    lost.page.route(EDIT, take)
    _press(lost, "Redo")
    poll(lost.page, lambda: bool(sent))
    _plus(lost, "Forest")
    sent[0].continue_()
    _ends(lost, NAME, (2, ["Ramp"]))
    lost.note("Saved.")
    _quiet_saves(lost)
    assert "Redone in part. Change to Cultivate not saved: No." in lost.said(), lost.said()


def test_the_redo_button_of_a_message_works_again_after_a_big_removal_is_kept(lost: Lost) -> None:
    _all_picked(lost)
    _bulk(lost, "remove")
    lost.note("Snapshot kept")
    _quiet_saves(lost)
    _press(lost, "Undo")
    lost.note("Undone.")
    _quiet_saves(lost)
    redo = lost.page.locator(".deck-toast").get_by_role("button", name="Redo", exact=True)
    redo.click()
    lost.page.locator("button:visible", has_text="Keep them").last.click()
    expect(redo).to_be_enabled()


NO_FOIL = "No foil of Swamp exists; it was added as Normal."


def _warned_list_beside_a_refusal(lost: Lost, count: int) -> None:
    held: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or len(held) > 1:
            route.continue_()
            return
        held.append(route)
        if len(held) > 1:
            answer = route.fetch()
            route.fulfill(status=answer.status, json={**answer.json(), "warnings": [NO_FOIL]})

    lost.page.route(EDIT, take)
    _plus(lost, "Forest")
    poll(lost.page, lambda: bool(held))
    _checked(lost, f"{count} {NAME}").locator("button.primary", has_text="Add ").click()
    held[0].fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
    lost.note(NO_FOIL)
    _quiet_saves(lost)


def test_the_words_of_a_list_stay_when_a_later_plus_is_undone(lost: Lost) -> None:
    _warned_list_beside_a_refusal(lost, 2)
    _plus(lost, RING)
    lost.note("Saved")
    _quiet_saves(lost)
    _press(lost, "Undo")
    lost.note("Undone.")
    assert NO_FOIL in lost.said(), lost.said()
    _press(lost, "Undo")
    expect(lost.page.locator(".deck-toast")).not_to_contain_text(NO_FOIL)


def test_the_words_of_a_list_stay_when_its_undo_is_refused(lost: Lost) -> None:
    _warned_list_beside_a_refusal(lost, 2)
    lost.page.route(
        EDIT,
        lambda route: route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."}),
    )
    _press(lost, "Undo")
    lost.note("Undo not saved")
    assert NO_FOIL in lost.said(), lost.said()


def test_the_words_of_a_list_stay_when_its_cards_are_kept(lost: Lost) -> None:
    _warned_list_beside_a_refusal(lost, 12)
    _press(lost, "Undo")
    lost.page.locator("button:visible", has_text="Keep them").last.click()
    _plus(lost, RING)
    lost.note("Saved")
    _quiet_saves(lost)
    assert NO_FOIL in lost.said(), lost.said()


def test_a_plus_beside_kept_words_offers_its_undo(lost: Lost) -> None:
    _add(lost, f"2 {NAME}", False)
    _refused_undo_beside(lost, "Forest")
    toast = lost.page.locator(".deck-toast")
    expect(toast.get_by_role("button", name="Undo", exact=True)).to_have_count(1)
    expect(toast.get_by_role("button", name="Redo", exact=True)).to_have_count(0)


def test_an_undo_pressed_in_the_message_keeps_the_words_of_a_refusal(lost: Lost) -> None:
    refused: list[bool] = []

    def refuse(route: Any) -> None:
        if refused and refused[-1]:
            route.fallback()
        elif '"refresh"' in (route.request.post_data or ""):
            route.continue_()
        else:
            refused.append(True)
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})

    lost.page.route(EDIT, refuse)
    _plus(lost, "Swamp" if lost.rows("Swamp") else RING)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    _plus(lost, "Forest")
    lost.note("Saved")
    _quiet_saves(lost)
    toast = lost.page.locator(".deck-toast")
    undo = toast.get_by_role("button", name="Undo", exact=True)
    refused.append(False)
    undo.click()
    lost.note("Undo not saved")
    assert "Quantity not saved" in lost.said(), lost.said()
    expect(undo).to_be_enabled()
    undo.click()
    lost.note("Undone.")
    assert "Quantity not saved" in lost.said() and "Undo not saved" not in lost.said()
    expect(toast.get_by_role("button", name="Try again")).to_have_count(1)
    toast.get_by_role("button", name="Redo", exact=True).click()
    lost.note("Redone.")
    assert "Quantity not saved" in lost.said() and "Undone." not in lost.said()


def test_what_an_undo_left_stays_when_the_next_undo_is_refused(lost: Lost) -> None:
    _add(lost, f"3 {NAME}\n1 {RING} *F*", False)
    lost.rows(NAME)[0]["quantity"] = 5
    held = _slow_reads(lost)
    _press(lost, "Undo")
    poll(lost.page, lambda: bool(held))
    _plus(lost, "Forest")
    held[0].continue_()
    lost.note("stayed: that change")
    lost.note("Saved")
    _quiet_saves(lost)
    lost.page.route(
        EDIT,
        lambda route: route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."}),
    )
    _press(lost, "Undo")
    lost.note("Undo not saved")
    assert "stayed: that change" in lost.said(), lost.said()


def test_undone_in_part_is_said_until_the_rest_is_undone(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    _add_picked(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    _quiet_saves(lost)
    refuse: list[int] = [1]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        refuse[0] -= 1
        if refuse[0] == 0:
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _plus(lost, RING)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    refuse[0] = 2
    _press(lost, "Undo")
    lost.note("Undone in part")
    _quiet_saves(lost)
    _plus(lost, "Forest")
    lost.note("Saved")
    _quiet_saves(lost)
    _press(lost, "Undo")
    lost.note("Undone.")
    assert "Undone in part" in lost.said(), lost.said()
    rest = lost.page.locator(".deck-toast").get_by_role("button", name="Undo the rest")
    refuse[0] = 1
    rest.click()
    expect(lost.page.locator(".deck-toast")).not_to_contain_text("Undone. ")
    assert lost.said().count("Undone in part") == 1, lost.said()
    rest.click()
    _ends(lost, NAME, (1, ["Ramp"]))
    lost.note("Undone.")
    assert "in part" not in lost.said() and "Quantity not saved" in lost.said(), lost.said()


LATER = "(ms) => { const now = Date.now.bind(Date); Date.now = () => now() + ms; }"


@pytest.mark.parametrize("later", [0, 7000])
def test_undone_in_part_stays_with_no_other_refusal_on_screen(lost: Lost, later: int) -> None:
    _open(lost, Cultivate=["Ramp"])
    _add_picked(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    _quiet_saves(lost)
    refuse: list[int] = [2]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        refuse[0] -= 1
        if refuse[0] == 0:
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _press(lost, "Undo")
    lost.note("Undone in part")
    _quiet_saves(lost)
    lost.page.evaluate(LATER, later)
    _plus(lost, "Forest")
    lost.note("Saved")
    _quiet_saves(lost)
    assert lost.said().count("Undone in part") == 1, lost.said()
    _press(lost, "Undo")
    lost.note("Undone.")
    assert lost.said().count("Undone in part") == 1, lost.said()
    refuse[0] = 1
    _plus(lost, "Forest")
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    lost.page.locator(".deck-toast").get_by_role("button", name="Try again").click()
    lost.note("Saved")
    _quiet_saves(lost)
    assert lost.said().count("Undone in part") == 1, lost.said()
    _press(lost, "Undo")
    lost.note("Undone.")
    lost.page.locator(".deck-toast").get_by_role("button", name="Undo the rest").click()
    _ends(lost, NAME, (1, ["Ramp"]))
    expect(lost.page.locator(".deck-toast")).not_to_contain_text("in part")


def test_try_again_while_another_undo_runs_keeps_the_half_finished_one(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    _add_picked(_review(lost, [NAME], "Artifact"))
    _quiet_saves(lost)
    refuse: list[int] = [2]
    held: list[Any] = []
    hold: list[int] = [0]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        refuse[0] -= 1
        if refuse[0] == 0:
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        elif hold[0]:
            hold[0] = 0
            held.append(route)
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _press(lost, "Undo")
    lost.note("Undone in part")
    _quiet_saves(lost)
    _plus(lost, "Forest")
    lost.note("Saved")
    _quiet_saves(lost)
    refuse[0] = 1
    _plus(lost, RING)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    hold[0] = 1
    _press(lost, "Undo")
    poll(lost.page, lambda: bool(held))
    lost.note("Undoing…")
    lost.page.locator(".deck-toast").get_by_role("button", name="Try again").click()
    assert lost.said().count("Undoing…") == lost.said().count("Undone in part") == 1, lost.said()
    held[0].continue_()
    lost.note("Saved")
    _quiet_saves(lost)
    assert "Undoing" not in lost.said() and lost.said().count("Undone in part") == 1, lost.said()


def test_a_refusal_stays_when_undo_is_pressed_in_its_message_much_later(lost: Lost) -> None:
    _open(lost)
    refuse: list[int] = [1]

    def take(route: Any) -> None:
        if refuse[0] and '"refresh"' not in (route.request.post_data or ""):
            refuse[0] -= 1
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _plus(lost, RING)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    _plus(lost, "Forest")
    lost.note("Saved")
    _quiet_saves(lost)
    lost.page.evaluate(LATER, 7000)
    lost.page.locator(".deck-toast").get_by_role("button", name="Undo", exact=True).click()
    lost.note("Undone.")
    assert "Quantity not saved" in lost.said(), lost.said()
    expect(lost.page.locator(".deck-toast").get_by_role("button", name="Try again")).to_be_visible()


def test_undone_in_part_is_said_until_all_parts_of_a_big_change_are_back(lost: Lost) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    before = sum(row["quantity"] for row in cards)
    refuse: list[int] = [0]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        refuse[0] -= 1
        if refuse[0] == 0:
            route.fulfill(status=422, json={"ok": False, "error": "archidekt", "message": "No."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    _all_picked(lost)
    _bulk(lost, "remove")
    lost.note("Snapshot kept")
    _quiet_saves(lost)
    left = lost.server.ark.decks[42]["cards"][0]["card"]["oracleCard"]["name"]
    refuse[0] = 1
    _plus(lost, left)
    lost.note("Quantity not saved")
    _quiet_saves(lost)
    refuse[0] = 2
    _press(lost, "Undo")
    lost.note("Undone in part")
    _quiet_saves(lost)
    refuse[0] = 1
    _press(lost, "Undo")
    poll(lost.page, lambda: refuse[0] <= 0)
    _quiet_saves(lost)
    assert lost.said().count("Undone in part") == 1, lost.said()
    _plus(lost, left)
    lost.note("Saved")
    _quiet_saves(lost)
    _press(lost, "Undo")
    lost.note("Undone.")
    _quiet_saves(lost)
    assert "Undone in part" in lost.said(), lost.said()
    _press(lost, "Undo")
    expect(lost.page.locator(".deck-toast")).not_to_contain_text("in part")
    _quiet_saves(lost)
    assert sum(row["quantity"] for row in lost.server.ark.decks[42]["cards"]) == before
    _press(lost, "Redo")
    lost.page.locator("button.danger:visible", has_text="Remove").last.click()
    lost.note("Redone.")
    _quiet_saves(lost)
    refuse[0] = 1
    _press(lost, "Undo")
    lost.note("Undo not saved")
    assert "in part" not in lost.said(), lost.said()
