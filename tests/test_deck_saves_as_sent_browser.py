from __future__ import annotations

import contextlib
import copy
import json
import re
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient

from . import test_lost_answers_browser as lost_answers
from .fake_scryfall import FakeScryfall
from .test_kept_deck_6_browser import pick
from .test_lost_answers_browser import (
    EDIT,
    Lost,
    _again,
    _agree,
    _companion,
    _finish,
    _is_companion,
    _list_of,
    _move,
    _paste_list,
    _quiet_saves,
    _step,
    _undo,
    lost,
    two_rows,
)
from .test_printing_picker_browser import sol_ring_printings
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

__all__ = ["lost", "two_rows"]

NAME = "Cultivate"
MENTOR = "Grizzled Mentor"


class Net:
    def __init__(self, lost: Lost, answers: list[str]):
        self.page, self.answers, self.held, self.sent = lost.page, answers, [], []
        lost.page.route(EDIT, self.take)

    def take(self, route: Any) -> None:
        body = route.request.post_data or ""
        if '"refresh"' in body:
            route.continue_()
            return
        self.sent.append(json.loads(body).get("changes"))
        how = self.answers.pop(0) if self.answers else "ok"
        if how == "hold":
            self.held.append(route)
        else:
            self.end(route, how)

    def end(self, route: Any, how: str) -> None:
        if how == "refuse":
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        elif how == "lose":
            route.fetch()
            route.abort("connectionreset")
        else:
            route.continue_()

    def wait(self) -> None:
        poll(self.page, lambda: bool(self.held))

    def free(self, how: str = "ok") -> None:
        self.end(self.held.pop(0), how)


def _printings(lost: Lost) -> None:
    fake = FakeScryfall()
    fake.extra_cards, fake.page_size = sol_ring_printings(0), 175
    lost.server.app.state.gateway.scan.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=fake.client()
    )


def _print(lost: Lost, label: str, finish: str) -> None:
    pick(lost.menu("Sol Ring"), "Printings")
    lost.page.locator(".printpick.open .pptile", has_text=label).first.click()
    choice = lost.page.locator(".pppreview .ppfinish label", has_text=finish)
    if choice.count():
        choice.click()
    lost.page.locator(".pppreview .ppuse").click()
    lost.page.locator(".printpick.open").wait_for(state="detached")


def _ring(lost: Lost, want: tuple[str, str]) -> None:
    def deck() -> list[tuple[str, str]]:
        return [
            (f"{r['card']['edition']['editioncode']} {r['card']['collectorNumber']}".lower(), r["modifier"])
            for r in lost.rows("Sol Ring")
            if r["categories"] != ["Maybeboard"]
        ]

    def page() -> list[tuple[str, str]]:
        shown = lost.card("Sol Ring").evaluate_all(
            "(all) => all.filter((c) => c.dataset.zone === 'main')"
            ".map((c) => [c.dataset.set, c.dataset.finish])"
        )
        return [(made.lower(), finish or "Normal") for made, finish in shown]

    _quiet_saves(lost)
    with contextlib.suppress(AssertionError):
        poll(lost.page, lambda: deck() == [want] and page() == [want], timeout=6000)
    assert (deck(), page()) == ([want], [want]), lost.said()


def _mana(lost: Lost, value: int) -> None:
    lost.menu(NAME).get_by_role("menuitem", name="Mana value").click()
    lost.page.locator("#mv-input").fill(str(value))
    lost.page.locator("#mv-input").press("Enter")
    lost.page.locator("#mv-input").wait_for(state="detached")


def _worth(lost: Lost) -> list[Any]:
    return [r.get("customCmc") for r in lost.rows(NAME)]


def _select(lost: Lost, *names: str) -> None:
    lost.page.locator(".pickstart").click()
    for name in names:
        lost.card(name).first.click()


def _move_selected(lost: Lost, to: str) -> None:
    lost.page.locator('.bulktools select[aria-label="Move the selected cards to a category"]').select_option(
        to, force=True
    )


@pytest.mark.parametrize("by", ["add", "list"])
def test_try_again_of_two_presses_keeps_the_copies_added_between_them(lost: Lost, by: str) -> None:
    net = Net(lost, ["hold"])
    _step(lost, NAME, 1)
    net.wait()
    if by == "add":
        lost.add(f"5 {NAME}")
    else:
        lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] + [NAME] * 5))
        _paste_list(lost, "1 Swamp", "Add 6 cards")
    _step(lost, NAME, 1)
    net.free("refuse")
    _agree(lost, NAME, [(6, "Sorcery", "Normal")])
    assert "is back to" not in lost.said(), lost.said()
    _again(lost).click()
    _agree(lost, NAME, [(8, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(6, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


@pytest.mark.parametrize("then", ["remove", "move"])
@pytest.mark.parametrize("by", ["add", "list"])
def test_undo_of_an_add_that_waited_keeps_the_copies_that_were_there(lost: Lost, by: str, then: str) -> None:
    net = Net(lost, ["hold"])
    lost.remove("Explore")
    net.wait()
    if by == "add":
        lost.add(f"3 {NAME}")
    else:
        lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] + [NAME] * 3))
        _paste_list(lost, "1 Swamp", "Add 4 cards")
    if then == "remove":
        lost.remove(NAME)
    else:
        _move(lost, NAME, "Maybeboard")
    net.free()
    _agree(lost, NAME, [] if then == "remove" else [(4, "Maybeboard", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(4, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def test_try_again_of_companion_is_drawn_and_can_be_taken_back(lost: Lost) -> None:
    Net(lost, ["refuse"])
    _companion(lost)
    lost.note("Companion not saved")
    _again(lost).click()
    lost.note("Saved.")
    _is_companion(lost, True)
    _companion(lost)
    _is_companion(lost, False)
    _undo(lost)
    _is_companion(lost, True)


@pytest.mark.parametrize(
    "picks",
    [
        [("SLD #1074", "Etched"), ("SLD #1075", "")],
        [("SLD #1075", "Etched"), ("SLD #1074", "")],
        [("SLD #1074", "Etched"), ("SLD #1075", ""), ("SLD #1074", ""), ("SLD #1075", "")],
    ],
    ids=["second in all finishes", "second only etched", "four picks"],
)
def test_try_again_of_quick_printings_keeps_the_finish_that_was_picked(
    lost: Lost, picks: list[tuple[str, str]]
) -> None:
    _printings(lost)
    before = lost.card("Sol Ring").first.evaluate(
        "(c) => [c.dataset.set.toLowerCase(), c.dataset.finish || 'Normal']"
    )
    net = Net(lost, ["hold"])
    for label, finish in picks:
        _print(lost, label, finish or "Etched")
        net.wait()
    net.free("refuse")
    _ring(lost, tuple(before))
    _again(lost).click()
    _ring(lost, (picks[-1][0].replace("#", "").lower(), "Etched"))
    _undo(lost)
    _ring(lost, tuple(before))


@pytest.mark.parametrize("last", ["finish", "printing"])
def test_a_printing_between_two_refused_changes_shows_the_finish_the_deck_has(lost: Lost, last: str) -> None:
    _printings(lost)
    net = Net(lost, ["hold", "hold", "refuse"])
    _finish(lost, "Sol Ring", "Foil")
    net.wait()
    _print(lost, "SLD #1075", "Foil")
    net.free("refuse")
    net.wait()
    if last == "finish":
        _finish(lost, "Sol Ring", "Etched")
    else:
        _print(lost, "SLD #1074", "Etched")
    net.free()
    _ring(lost, ("sld 1075", "Normal"))
    assert "is foil again" not in lost.said(), lost.said()


@pytest.mark.parametrize("change", ["count", "mana value"])
def test_undo_of_a_second_try_of_a_removal_brings_the_change_before_it_back(lost: Lost, change: str) -> None:
    net = Net(lost, ["hold", "refuse"])
    if change == "count":
        _step(lost, NAME, 1)
    else:
        _mana(lost, 5)
    net.wait()
    lost.remove(NAME)
    net.free("refuse")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    _again(lost).click()
    _agree(lost, NAME, [])
    _undo(lost)
    _agree(lost, NAME, [(2 if change == "count" else 1, "Sorcery", "Normal")])
    if change == "mana value":
        assert _worth(lost) == [5]


@pytest.mark.parametrize("then", ["undo", "redo", "selected cards"])
@pytest.mark.parametrize("what", ["count", "list"])
def test_a_refused_undo_or_selection_brings_the_older_try_again_back(
    lost: Lost, what: str, then: str
) -> None:
    first = ["ok", "ok", "refuse", "refuse"] if then == "redo" else ["ok", "refuse", "refuse"]
    net = Net(lost, first)
    if what == "count":
        _step(lost, NAME, 1)
    else:
        _finish(lost, NAME, "Foil")
    lost.note("Saved.")
    if then == "redo":
        _undo(lost)
        lost.note("Undone.")
    had = lost.count(NAME)
    if what == "count":
        _step(lost, NAME, 1)
        lost.note("Quantity not saved: Resting.")
    else:
        lost.page.route("**/scan/api/resolve", _list_of(["Swamp", NAME]))
        _paste_list(lost, "1 Swamp", "Add 2 cards")
        lost.note("2 cards weren't added.")
    if then == "selected cards":
        _select(lost, NAME, "Explore")
        _move_selected(lost, "Artifact")
        expect(lost.page.locator(".bulkbar .status")).to_have_text("Could not save: Resting.")
    else:
        _undo(lost, then.capitalize())
        lost.note(f"{then.capitalize()} not saved: Resting.")
    assert net.answers == [], net.sent
    lost.note("Quantity not saved: Resting." if what == "count" else "2 cards weren't added.")
    _again(lost).click()
    _quiet_saves(lost)
    poll(lost.page, lambda: lost.count(NAME) == had + 1)
    expect(_again(lost)).to_have_count(0)


def test_a_new_finish_of_one_of_two_rows_can_be_undone(two_rows: None, lost: Lost) -> None:
    _step(lost, "Explore", 1)
    lost.note("Saved.")
    lost.page.locator(f'.deckview .row[data-card="{NAME}"][data-finish="Foil"]').click(button="right")
    menu = lost.page.locator(".ctxmenu[role=menu]")
    menu.get_by_role("menuitem", name="Finish").click()
    menu.locator(".finsub button", has_text="Etched").first.click()
    lost.note("is etched now")
    _undo(lost)
    poll(lost.page, lambda: sorted(r["modifier"] for r in lost.rows(NAME)) == ["Foil", "Normal"])
    expect(lost.card(NAME).and_(lost.page.locator('[data-finish="Etched"]'))).to_have_count(0)
    _undo(lost)
    _agree(lost, "Explore", [(1, "Sorcery", "Normal")])


def _two_removed(lost: Lost) -> None:
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    leave = lost.page.locator(".bulktools button", has_text="Cancel")
    if leave.is_visible():
        leave.click()


def test_an_undo_that_stops_half_way_says_so_and_can_be_finished(both_finishes: Lost) -> None:
    lost = both_finishes
    _two_removed(lost)
    net = Net(lost, ["ok", "refuse"])
    _undo(lost)
    lost.note(f"Undone in part. Change to {NAME} not saved: Resting.")
    assert len(_two(lost)) == 1 and net.answers == []
    expect(lost.page.locator(".histtools button", has_text="Redo")).to_be_hidden()
    lost.page.locator(".deck-toast button", has_text="Undo the rest").click()
    lost.note("Undone.")
    assert len(_two(lost)) == 2
    _undo(lost, "Redo")
    _agree(lost, NAME, [])
    _undo(lost)
    _page_is_the_deck(lost)
    assert len(_two(lost)) == 2


def test_undo_the_rest_never_undoes_a_later_change(both_finishes: Lost) -> None:
    lost = both_finishes
    _two_removed(lost)
    net = Net(lost, ["refuse", "ok", "refuse"])
    _step(lost, "Sol Ring", 1)
    lost.note("Quantity not saved")
    _undo(lost)
    lost.note("Undone in part.")
    _step(lost, "Explore", 1)
    poll(lost.page, lambda: lost.count("Explore") == 2)
    _quiet_saves(lost)
    lost.page.locator(".deck-toast button", has_text="Undo the rest").click()
    lost.note("Undo the changes made after it first.")
    assert lost.count("Explore") == 2 and net.answers == []
    _undo(lost)
    _undo(lost)
    assert lost.count("Explore") == 1 and len(_two(lost)) == 2
    _undo(lost, "Redo")
    _agree(lost, NAME, [])
    _undo(lost, "Redo")
    assert lost.count("Explore") == 2


def test_undo_and_redo_of_a_count_leave_copies_that_came_from_elsewhere(lost: Lost) -> None:
    _step(lost, NAME, 1)
    lost.note("Saved.")
    _finish(lost, NAME, "Foil")
    lost.note("is foil now")
    lost.rows(NAME)[0]["quantity"] = 5
    _undo(lost)
    _agree(lost, NAME, [(5, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(4, "Sorcery", "Normal")])
    _undo(lost, "Redo")
    _agree(lost, NAME, [(5, "Sorcery", "Normal")])


def _press_undo(lost: Lost) -> None:
    lost.page.locator(".histtools button", has_text="Undo").click()


@pytest.mark.parametrize("ends", ["ok", "refuse"])
def test_a_mana_value_set_during_an_undo_starts_from_what_the_undo_saved(lost: Lost, ends: str) -> None:
    _mana(lost, 5)
    lost.note("Saved.")
    net = Net(lost, ["hold", ends])
    _press_undo(lost)
    net.wait()
    _mana(lost, 6)
    net.free()
    _quiet_saves(lost)
    if ends == "ok":
        poll(lost.page, lambda: _worth(lost) == [6])
        _undo(lost)
    poll(lost.page, lambda: _worth(lost) == [None])
    assert lost.card(NAME).get_attribute("data-mv") is None, lost.said()


@pytest.mark.parametrize("ends", ["ok", "refuse"])
def test_a_printing_picked_during_a_second_try_starts_from_what_that_saved(lost: Lost, ends: str) -> None:
    _printings(lost)
    net = Net(lost, ["refuse", "hold", ends])
    _print(lost, "SLD #1075", "Foil")
    lost.note("Printing not saved")
    _again(lost).click()
    net.wait()
    _print(lost, "SLD #1074", "Etched")
    net.free()
    if ends == "ok":
        _ring(lost, ("sld 1074", "Etched"))
        _undo(lost)
    _ring(lost, ("sld 1075", "Foil"))
    _undo(lost)
    _ring(lost, ("cmr 472", "Normal"))


@pytest.mark.parametrize("how", ["one card", "selected cards"])
def test_undo_of_a_move_works_for_a_card_without_a_category(lost: Lost, how: str) -> None:
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&group=color", idle=False)
    if how == "one card":
        _move(lost, NAME, "Maybeboard")
    else:
        _select(lost, NAME)
        _move_selected(lost, "Maybeboard")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Maybeboard"])
    _undo(lost)
    lost.note("Undone.")
    assert lost.rows(NAME)[0]["categories"] == ["Sorcery"]


def test_an_undo_that_is_already_so_does_not_block_the_older_ones(lost: Lost) -> None:
    _step(lost, "Explore", 1)
    lost.note("Saved.")
    _finish(lost, NAME, "Foil")
    lost.note("is foil now")
    lost.rows(NAME)[0]["modifier"] = "Normal"
    _undo(lost)
    lost.note("Undone.")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, "Explore", [(1, "Sorcery", "Normal")])


def test_an_undo_the_deck_can_not_take_is_said_and_makes_way(lost: Lost) -> None:
    _step(lost, "Explore", 1)
    lost.note("Saved.")
    _finish(lost, NAME, "Foil")
    lost.note("is foil now")
    refusal = {"ok": False, "error": "invalid", "message": "Cultivate does not come in Normal."}
    refused: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or refused:
            route.continue_()
            return
        refused.append(True)
        route.fulfill(status=400, json=refusal)

    lost.page.route(EDIT, take)
    _undo(lost)
    lost.note("Undo not saved: Cultivate does not come in Normal. Undo goes on with the change before it.")
    _undo(lost)
    _agree(lost, "Explore", [(1, "Sorcery", "Normal")])


def test_a_refused_removal_says_that_the_count_before_it_was_not_sent(lost: Lost) -> None:
    net = Net(lost, ["hold", "refuse"])
    _step(lost, "Explore", 1)
    net.wait()
    _step(lost, NAME, 1)
    lost.remove(NAME)
    net.free()
    lost.note("Your change of its copies before that was not sent.")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


@pytest.mark.parametrize("by", ["add", "list", "long list"])
def test_minus_during_an_add_takes_one_copy_off(lost: Lost, by: str) -> None:
    net = Net(lost, ["hold", "hold"] if by == "long list" else ["hold"])
    if by == "add":
        lost.add(f"3 {NAME}")
    else:
        names = (["Swamp"] * 40 if by == "long list" else []) + [NAME] * 3
        lost.page.route("**/scan/api/resolve", _list_of(names))
        _paste_list(lost, "1 Swamp", f"Add {len(names)} cards")
    net.wait()
    menu = lost.menu(NAME)
    minus = menu.locator(".qtyrow .step").first
    expect(minus).to_have_attribute("aria-label", f"One fewer {NAME}: 3")
    minus.click()
    lost.page.keyboard.press("Escape")
    lost.note(f"Saving {NAME}: 3")
    expect(lost.card(NAME)).to_have_count(1)
    net.free()
    if by == "long list":
        net.wait()
        net.free()
    _agree(lost, NAME, [(3, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, NAME, [(4, "Sorcery", "Normal")])


def test_minus_for_every_copy_during_an_add_removes_the_card(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    lost.add(NAME)
    net.wait()
    _step(lost, NAME, 0)
    _step(lost, NAME, 0)
    net.free()
    _agree(lost, NAME, [])


def test_minus_during_a_refused_add_keeps_the_card_and_can_be_sent_again(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    lost.add(f"3 {NAME}")
    net.wait()
    _step(lost, NAME, 0)
    net.free("refuse")
    lost.note("Quantity not saved: it would take 1\u00a0copy off, and only 1 is known to be in the deck.")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    _again(lost).click()
    _agree(lost, NAME, [(3, "Sorcery", "Normal")])
    expect(_again(lost)).to_have_count(0)


def test_minus_during_an_add_of_another_card_removes_the_last_copy(lost: Lost) -> None:
    net = Net(lost, ["ok", "hold"])
    _step(lost, "Explore", 1)
    lost.note("Saved.")
    lost.add("2 Swamp")
    net.wait()
    _step(lost, NAME, 0)
    net.free()
    _agree(lost, NAME, [])


def test_undo_of_a_printing_of_one_of_two_rows_follows_the_row(lost: Lost) -> None:
    _printings(lost)
    side = lost.page.locator('.deckview .row[data-card="Sol Ring"][data-zone="side"]')
    side.click(button="right")
    menu = lost.page.locator(".ctxmenu[role=menu]")
    menu.get_by_role("menuitem", name="Move to").click()
    menu.locator(".sub button", has_text="Creature").first.click()
    expect(side).to_have_count(0)
    _quiet_saves(lost)

    def made() -> list[str]:
        rows = lost.rows("Sol Ring")
        return sorted(f"{r['card']['edition']['editioncode']} {r['modifier']}".lower() for r in rows)

    before = made()
    _print(lost, "SLD #1075", "Foil")
    lost.note("is now SLD #1075")
    assert "sld foil" in made()
    _undo(lost)
    lost.note("Undone.")
    assert made() == before
    _undo(lost, "Redo")
    lost.note("Redone.")
    assert "sld foil" in made()


def test_a_plus_on_a_card_whose_removal_is_saving_never_brings_it_back(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    _select(lost, NAME)
    lost.page.locator(".bulktools button", has_text="Remove").click()
    net.wait()
    lost.page.locator(".bulktools button", has_text="Cancel").click()
    _step(lost, NAME, 1)
    net.free()
    lost.note(f"Change to {NAME} not saved: it is no longer in the deck.")
    _agree(lost, NAME, [])
    expect(_again(lost)).to_have_count(0)
    _undo(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def test_a_move_beside_another_row_of_the_card_can_be_undone(lost: Lost) -> None:
    lost.menu("Sol Ring").get_by_role("menuitem", name="Move to").click()
    lost.page.locator(".ctxmenu[role=menu] .sub button", has_text="Maybeboard").first.click()

    def places() -> list[Any]:
        return sorted((r["categories"] or [""])[0] for r in lost.rows("Sol Ring"))

    poll(lost.page, lambda: places() == ["Maybeboard", "Maybeboard"])
    _undo(lost)
    lost.note("Undone.")
    assert places() == ["Artifact", "Maybeboard"], places()


def test_a_card_added_again_does_not_keep_the_companion_mark_of_the_removed_one(lost: Lost) -> None:
    _companion(lost)
    _is_companion(lost, True)
    lost.remove(NAME)
    _agree(lost, NAME, [])
    lost.add(NAME)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    _is_companion(lost, False)
    _undo(lost)
    _undo(lost)
    _is_companion(lost, True)


def test_a_refused_change_to_selected_cards_is_said_after_cancel(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    _select(lost, NAME, "Explore")
    _move_selected(lost, "Artifact")
    net.wait()
    lost.page.locator(".bulktools button", has_text="Cancel").click()
    net.free("refuse")
    lost.note("Change to 2 cards not saved: Resting.")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def _row_menu(lost: Lost, finish: str) -> Any:
    lost.page.locator(f'.deckview .row[data-card="{NAME}"][data-finish="{finish}"]').click(button="right")
    menu = lost.page.locator(".ctxmenu[role=menu]")
    menu.wait_for()
    return menu


def _row_remove(lost: Lost, finish: str) -> None:
    _row_menu(lost, finish).get_by_role("menuitem", name="Remove from deck").click()
    _quiet_saves(lost)


def _two(lost: Lost) -> dict[str, Any]:
    return {r["modifier"]: (r["quantity"], (r["categories"] or ["Sorcery"])[0]) for r in lost.rows(NAME)}


@pytest.fixture
def both_finishes(two_rows: None, lost: Lost) -> Lost:
    for card in lost.server.ark._deck_printings():
        if card["oracleCard"]["name"] == NAME:
            card["options"] = ["Normal", "Foil"]
    return lost


@pytest.mark.parametrize("first", ["Normal", "Foil"])
def test_redo_removes_the_row_that_was_removed_first(both_finishes: Lost, first: str) -> None:
    lost = both_finishes
    second = "Foil" if first == "Normal" else "Normal"
    _row_remove(lost, first)
    _row_remove(lost, second)
    assert _two(lost) == {}
    _undo(lost)
    assert _two(lost) == {second: (1, "Sorcery")}
    _undo(lost)
    _undo(lost, "Redo")
    assert _two(lost) == {second: (1, "Sorcery")}, lost.said()
    _undo(lost, "Redo")
    assert _two(lost) == {}


@pytest.mark.parametrize("change", ["count", "move"])
def test_undo_after_two_rows_were_removed_changes_the_right_row(both_finishes: Lost, change: str) -> None:
    lost = both_finishes
    menu = _row_menu(lost, "Normal")
    if change == "count":
        menu.locator(".qtyrow .step").nth(1).click()
        lost.page.keyboard.press("Escape")
    else:
        menu.get_by_role("menuitem", name="Move to").click()
        menu.locator(".sub button", has_text="Artifact").first.click()
    lost.note("Saved.")
    _row_remove(lost, "Normal")
    _row_remove(lost, "Foil")
    for _ in range(3):
        _undo(lost)
        lost.note("Undone.")
    assert _two(lost) == {"Normal": (1, "Sorcery"), "Foil": (1, "Sorcery")}


@pytest.mark.parametrize("change", ["finish", "mana value"])
def test_minus_during_a_refused_add_is_said_when_another_save_stands_between(lost: Lost, change: str) -> None:
    net = Net(lost, ["hold"])
    lost.add(f"3 {NAME}")
    net.wait()
    if change == "finish":
        _finish(lost, NAME, "Foil")
    else:
        _mana(lost, 5)
    _step(lost, NAME, 0)
    net.free("refuse")
    lost.note("it would take 1\u00a0copy off")
    _quiet_saves(lost)
    _again(lost).click()
    _quiet_saves(lost)
    poll(lost.page, lambda: lost.count(NAME) == 3)


@pytest.mark.parametrize("way", ["redo of an add", "second try of a plus"])
def test_minus_takes_one_copy_off_while_copies_come_back(lost: Lost, way: str) -> None:
    net = Net(lost, ["ok", "ok", "hold"] if way == "redo of an add" else ["refuse", "hold"])
    if way == "redo of an add":
        lost.add(f"3 {NAME}")
        lost.note("Added")
        _undo(lost)
        lost.page.locator(".histtools button", has_text="Redo").click()
    else:
        _step(lost, NAME, 1)
        lost.note("Quantity not saved")
        _again(lost).click()
    net.wait()
    _step(lost, NAME, 0)
    net.free()
    _agree(lost, NAME, [(3 if way == "redo of an add" else 1, "Sorcery", "Normal")])


def test_an_undo_whose_question_was_answered_too_late_stays(lost: Lost) -> None:
    lost.add(f"30 {NAME}")
    lost.note("Added")
    late = {
        "ok": False,
        "error": "invalid",
        "message": "That proposal is expired, not waiting for an answer.",
    }
    done: list[bool] = []

    def take(route: Any) -> None:
        if '"proposal_id"' in (route.request.post_data or "") and not done:
            done.append(True)
            route.fulfill(status=400, json=late)
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    for _ in range(2):
        _press_undo(lost)
        lost.page.locator(".mtgbox button", has_text="Remove 30 cards").click()
        _quiet_saves(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def test_the_count_that_is_said_during_an_add_goes_up_and_down_by_one(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    lost.add(f"3 {NAME}")
    net.wait()
    steps = lost.menu(NAME).locator(".qtyrow .step")
    for way, now in [(0, 3), (0, 2), (0, 1), (1, 2), (1, 3), (1, 4), (1, 5)]:
        steps.nth(way).click()
        lost.note(f"Saving {NAME}: {now}")
        expect(steps.nth(1)).to_have_attribute("aria-label", f"One more {NAME}: {now + 1}")
    lost.page.keyboard.press("Escape")
    net.free()
    _agree(lost, NAME, [(5, "Sorcery", "Normal")])


def test_minus_on_the_other_row_during_an_add_is_named_for_what_it_does(both_finishes: Lost) -> None:
    lost = both_finishes
    net = Net(lost, ["hold"])
    lost.add(NAME)
    net.wait()
    minus = _row_menu(lost, "Foil").locator(".qtyrow .step").first
    expect(minus).to_have_attribute("aria-label", f"Remove the last copy of {NAME}")
    lost.page.keyboard.press("Escape")
    net.free()
    _quiet_saves(lost)


def test_a_new_selection_stays_when_the_change_to_the_last_one_is_saved(lost: Lost) -> None:
    net = Net(lost, ["hold"])
    _select(lost, NAME)
    _move_selected(lost, "Artifact")
    net.wait()
    lost.page.locator(".bulktools button", has_text="Cancel").click()
    _select(lost, "Explore")
    net.free()
    _agree(lost, NAME, [(1, "Artifact", "Normal")])
    expect(lost.page.locator(".deckview .picked")).to_have_count(1)
    expect(lost.page.locator(".bulktools button", has_text="Remove")).to_be_enabled()


def test_a_finish_for_a_selected_row_leaves_the_other_row_and_can_be_undone(both_finishes: Lost) -> None:
    lost = both_finishes
    lost.server.ark.decks[42]["cards"][-1]["modifier"] = "Etched"
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    lost.page.locator(".pickstart").click()
    lost.page.locator(f'.deckview .row[data-card="{NAME}"][data-finish="Normal"]').click()
    lost.page.locator('.bulktools select[aria-label^="Set the finish"]').select_option("foil", force=True)
    poll(lost.page, lambda: sorted(_two(lost)) == ["Etched", "Foil"])
    _undo(lost)
    lost.note("Undone.")
    assert sorted(_two(lost)) == ["Etched", "Normal"]


@pytest.mark.parametrize("rows", [["Normal"], ["Normal", "Foil"]], ids=["one row", "both rows"])
def test_removed_selected_rows_of_a_card_with_two_rows_come_back(
    both_finishes: Lost, rows: list[str]
) -> None:
    lost = both_finishes
    lost.page.locator(".pickstart").click()
    for finish in rows:
        lost.page.locator(f'.deckview .row[data-card="{NAME}"][data-finish="{finish}"]').click()
    lost.page.locator(".bulktools button", has_text="Remove").click()
    poll(lost.page, lambda: len(_two(lost)) == 2 - len(rows))
    _undo(lost)
    lost.note("Undone.")
    assert _two(lost) == {"Normal": (1, "Sorcery"), "Foil": (1, "Sorcery")}
    expect(lost.card(NAME)).to_have_count(2)
    _undo(lost, "Redo")
    lost.note("Redone.")
    assert len(_two(lost)) == 2 - len(rows)


@pytest.mark.parametrize("stays", [True, False], ids=["both rows stay", "one is removed elsewhere"])
def test_changes_of_the_other_row_during_an_add_keep_to_that_row(both_finishes: Lost, stays: bool) -> None:
    lost = both_finishes
    net = Net(lost, ["hold"])
    lost.add(NAME)
    net.wait()
    menu = _row_menu(lost, "Foil")
    menu.locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    menu = _row_menu(lost, "Foil")
    menu.locator("[role^=menuitem]", has_text="Companion").first.click()
    cards = lost.server.ark.decks[42]["cards"]
    if not stays:
        cards.remove(next(r for r in lost.rows(NAME) if r["modifier"] == "Foil"))
    net.free()
    if not stays:
        lost.note(f"Change to {NAME} not saved: that row of it is no longer in the deck.")
    _quiet_saves(lost)
    assert "is back to" not in lost.said(), lost.said()
    rows = [(r["modifier"], r["quantity"], bool(r.get("companion"))) for r in lost.rows(NAME)]
    assert rows == [("Normal", 2, False), ("Foil", 2, True)][: 1 + stays]
    _page_is_the_deck(lost)


def _made(
    lost: Lost, first: dict[str, Any], second: dict[str, Any], side: dict[str, Any] | None = None
) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    own = next(r for r in cards if r["card"]["oracleCard"]["name"] == NAME)
    other = next(r for r in cards if r is not own and r["card"]["oracleCard"]["name"] == NAME)
    own.update(first)
    other.update(second)
    if side is not None:
        cards.append({**copy.deepcopy(own), "id": 6001, "categories": ["Maybeboard"], "label": None, **side})
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)


def _whole_rows(lost: Lost) -> list[tuple[Any, ...]]:
    return sorted(
        (
            r["quantity"],
            (r["categories"] or ["Sorcery"])[0],
            r["modifier"],
            "" if r.get("label") == ",#656565" else r.get("label") or "",
            float(r.get("customCmc") or 0),
            bool(r.get("companion")),
        )
        for r in lost.rows(NAME)
    )


SHOWN_ROWS = """(name) => [...document.querySelectorAll('.deckview .row')]
  .filter((c) => c.dataset.card === name)
  .map((c) => [Number(c.dataset.qty), c.dataset.cat || 'Sorcery', c.dataset.finish || 'Normal',
    c.dataset.label || '', Number(c.dataset.mv || 0), c.hasAttribute('data-companion')])"""


def _page_is_the_deck(lost: Lost) -> None:
    _quiet_saves(lost)
    poll(
        lost.page,
        lambda: sorted(tuple(r) for r in lost.page.evaluate(SHOWN_ROWS, NAME)) == _whole_rows(lost),
    )


def _pick_rows(lost: Lost, *ids: int) -> None:
    lost.page.locator(".pickstart").click()
    for rel in ids:
        lost.page.locator(f'.deckview .row[data-rel="{rel}"]').click()


def _rows_there(lost: Lost) -> list[int]:
    return [r["id"] for r in lost.rows(NAME)]


def _bulk_remove(lost: Lost, left: int) -> None:
    lost.page.locator(".bulktools button", has_text="Remove").click()
    poll(lost.page, lambda: len(lost.rows(NAME)) == left)
    _page_is_the_deck(lost)


def _and_back(lost: Lost, states: list[list[tuple[Any, ...]]]) -> None:
    for want in reversed(states[:-1]):
        _undo(lost)
        _page_is_the_deck(lost)
        assert _whole_rows(lost) == want, lost.said()
    for want in states[1:]:
        _undo(lost, "Redo")
        _page_is_the_deck(lost)
        assert _whole_rows(lost) == want, lost.said()


@pytest.mark.parametrize("change", ["moves", "a count"])
def test_undo_leaves_a_maybeboard_row_that_looks_the_same(both_finishes: Lost, change: str) -> None:
    lost = both_finishes
    _made(lost, {}, {}, {"quantity": 3})
    states = [_whole_rows(lost)]
    own = _rows_there(lost)[0]
    if change == "moves":
        for to in ("Maybeboard", "Artifact"):
            lost.page.locator(f'.deckview .row[data-rel="{own}"]').click(button="right")
            menu = lost.page.locator(".ctxmenu[role=menu]")
            menu.get_by_role("menuitem", name="Move to").click()
            menu.locator(".sub button", has_text=to).first.click()
            _page_is_the_deck(lost)
            states.append(_whole_rows(lost))
    else:
        lost.page.locator(f'.deckview .row[data-rel="{own}"]').click(button="right")
        lost.page.locator(".ctxmenu[role=menu] .qtyrow .step").nth(1).click()
        lost.page.keyboard.press("Escape")
        _page_is_the_deck(lost)
        states.append(_whole_rows(lost))
    _pick_rows(lost, own, 6001)
    _bulk_remove(lost, 1)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


LOOKS = [
    ({"label": "Alpha,#37d67a", "customCmc": 5}, {"label": "Beta,#ff0000", "customCmc": 7}),
    ({"label": "Alpha,#37d67a", "customCmc": 5}, {}),
    ({}, {"label": "Beta,#ff0000", "customCmc": 7}),
]


@pytest.mark.parametrize("looks", LOOKS, ids=["both", "first", "second"])
@pytest.mark.parametrize("which", ["both", "first", "second", "single"])
def test_undo_of_a_removal_leaves_the_other_rows_tag_and_mana_value(
    both_finishes: Lost, looks: tuple[dict[str, Any], dict[str, Any]], which: str
) -> None:
    lost = both_finishes
    _made(lost, *looks)
    states = [_whole_rows(lost)]
    first, second = _rows_there(lost)
    if which == "single":
        _row_remove(lost, "Normal")
        _page_is_the_deck(lost)
    else:
        _pick_rows(lost, *{"both": [first, second], "first": [first], "second": [second]}[which])
        _bulk_remove(lost, 0 if which == "both" else 1)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


@pytest.mark.parametrize("what", ["mana value", "tag", "Companion"])
def test_a_change_of_one_of_two_rows_leaves_the_other_and_can_be_undone(
    both_finishes: Lost, what: str
) -> None:
    lost = both_finishes
    _made(lost, *LOOKS[0])
    states = [_whole_rows(lost)]
    if what == "tag":
        _pick_rows(lost, _rows_there(lost)[0])
        lost.page.locator(".bulktools button", has_text="Color tag").click()
        lost.page.locator(".tagform input[type=text]").fill("Gamma")
        lost.page.locator(".tagform button", has_text="Apply").click()
        poll(lost.page, lambda: any("Gamma" in r[3] for r in _whole_rows(lost)))
    elif what == "mana value":
        _row_menu(lost, "Normal").get_by_role("menuitem", name="Mana value").click()
        lost.page.locator("#mv-input").fill("9")
        lost.page.locator("#mv-input").press("Enter")
    else:
        _row_menu(lost, "Normal").locator("[role^=menuitem]", has_text="Companion").first.click()
    _page_is_the_deck(lost)
    states.append(_whole_rows(lost))
    assert len(set(states[0]) - set(states[1])) == 1, lost.said()
    assert [r for r in states[1] if r[2] == "Foil"] == [r for r in states[0] if r[2] == "Foil"]
    _and_back(lost, states)


def test_minus_during_the_undo_of_an_add_is_said(lost: Lost) -> None:
    lost.add(f"3 {NAME}")
    lost.note("Added")
    _quiet_saves(lost)
    net = Net(lost, ["hold"])
    lost.page.locator(".histtools button", has_text="Undo").click()
    net.wait()
    lost.menu(NAME).locator(".qtyrow .step").first.click()
    lost.page.keyboard.press("Escape")
    net.free()
    _quiet_saves(lost)
    lost.note("it would take")
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def test_undo_brings_two_rows_back_that_could_be_one(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {}, {"modifier": "Normal", "quantity": 2, "categories": ["Artifact"]})
    before = _whole_rows(lost)
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    _undo(lost)
    lost.note("Undone.")
    _page_is_the_deck(lost)
    assert _whole_rows(lost) == before


def test_undo_says_when_the_deck_could_not_be_read_after_it(lost: Lost) -> None:
    _finish(lost, NAME, "Foil")
    lost.note("Saved.")
    _quiet_saves(lost)
    lost.rows(NAME)[0]["modifier"] = "Normal"
    lost.page.route(
        EDIT,
        lambda route: (
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
            if '"refresh"' in (route.request.post_data or "")
            else route.continue_()
        ),
    )
    _press_undo(lost)
    lost.note("Undone. The deck could not be read again; reload the page to see it.")


def test_undo_keeps_the_part_before_a_refused_one(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, *LOOKS[0])
    states = _whole_rows(lost)
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    seen: list[str] = []

    def second_refused(route: Any) -> None:
        body = route.request.post_data or ""
        if '"action":"add"' in body.replace(" ", ""):
            seen.append(body)
            if len(seen) == 2:
                route.fulfill(status=400, json={"ok": False, "error": "invalid", "message": "No good."})
                return
        route.continue_()

    lost.page.route(EDIT, second_refused)
    _press_undo(lost)
    lost.note("Undone in part.")
    expect(lost.page.locator(".deck-toast button", has_text="Undo the rest")).to_have_count(0)
    _page_is_the_deck(lost)
    left = _whole_rows(lost)
    assert len(left) == 1 and left[0] in states, left


def test_plus_never_takes_a_card_off(lost: Lost) -> None:
    lost.add(f"3 {NAME}")
    lost.note("Added")
    _quiet_saves(lost)
    net = Net(lost, ["hold", "hold"])
    _press_undo(lost)
    net.wait()
    menu = lost.menu("Explore")
    menu.get_by_role("menuitem", name="Move to").click()
    menu.locator(".sub button", has_text="Artifact").first.click()
    menu = lost.menu(NAME)
    for _ in range(2):
        menu.locator(".qtyrow .step").first.click()
    lost.page.keyboard.press("Escape")
    net.free()
    net.wait()
    menu = lost.menu(NAME)
    expect(menu.locator(".qtyrow .step").nth(1)).to_have_attribute("aria-label", f"One more {NAME}: 1")
    menu.locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    net.free()
    _quiet_saves(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


def test_a_removed_row_comes_back_with_its_value_when_the_other_row_is_gone(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, *LOOKS[0])
    _row_menu(lost, "Normal").get_by_role("menuitem", name="Mana value").click()
    lost.page.locator("#mv-input").fill("9")
    lost.page.locator("#mv-input").press("Enter")
    _page_is_the_deck(lost)
    _row_remove(lost, "Normal")
    _page_is_the_deck(lost)
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r["id"] != lost.rows(NAME)[0]["id"]]
    for value in (9, 5):
        _undo(lost)
        lost.note("Undone. Snapshots are under History.")
        _page_is_the_deck(lost)
        assert _whole_rows(lost) == [(1, "Sorcery", "Normal", "Alpha,#37d67a", value, False)]


def test_a_removed_card_comes_back_with_its_value_when_the_answer_is_lost(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, LOOKS[0][0], {})
    _row_remove(lost, "Foil")
    _page_is_the_deck(lost)
    _row_remove(lost, "Normal")
    _page_is_the_deck(lost)
    Net(lost, ["lose"])
    lost.page.route(
        EDIT,
        lambda route: (
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
            if '"refresh"' in (route.request.post_data or "")
            else route.fallback()
        ),
    )
    _press_undo(lost)
    poll(lost.page, lambda: len(lost.rows(NAME)) == 1, timeout=20000)
    _quiet_saves(lost)
    assert _whole_rows(lost) == [(1, "Sorcery", "Normal", "Alpha,#37d67a", 5, False)]


@pytest.mark.parametrize("name", ["Ramp, fast", "x" * 45], ids=["comma", "long"])
def test_a_removed_card_comes_back_with_a_tag_the_page_could_not_give(both_finishes: Lost, name: str) -> None:
    lost = both_finishes
    _made(lost, {"label": f"{name},#ff0000"}, {})
    before = _whole_rows(lost)
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    _undo(lost)
    lost.note("Undone.")
    _page_is_the_deck(lost)
    assert _whole_rows(lost) == before


def test_undo_offers_the_rest_when_its_first_part_is_refused(both_finishes: Lost) -> None:
    lost = both_finishes
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    seen: list[str] = []

    def first_refused(route: Any) -> None:
        body = route.request.post_data or ""
        if '"action":"add"' in body.replace(" ", "") and not seen:
            seen.append(body)
            route.fulfill(status=400, json={"ok": False, "error": "invalid", "message": "No good."})
        else:
            route.continue_()

    lost.page.route(EDIT, first_refused)
    _press_undo(lost)
    lost.note(f"Undo not saved. Change to {NAME} not saved: No good.")
    lost.page.locator(".deck-toast button", has_text="Undo the rest").click()
    _page_is_the_deck(lost)
    assert len(_whole_rows(lost)) == 1


TWO_ZONES = [
    ({"customCmc": 5}, {"customCmc": 7}),
    ({"customCmc": 5}, {}),
    ({"label": "Alpha,#37d67a"}, {"label": "Beta,#ff0000"}),
]


@pytest.mark.parametrize("looks", TWO_ZONES, ids=["values", "one value", "tags"])
@pytest.mark.parametrize("how", ["remove", "move"])
def test_undo_for_a_card_selected_in_the_deck_and_the_maybeboard(
    both_finishes: Lost, looks: tuple[dict[str, Any], dict[str, Any]], how: str
) -> None:
    lost = both_finishes
    _made(lost, looks[0], {"modifier": "Foil"}, {"customCmc": None, **looks[1]})
    first, second = _rows_there(lost)[:2]
    states = [_whole_rows(lost)]
    if how == "remove":
        _pick_rows(lost, first, second, 6001)
        _bulk_remove(lost, 0)
    else:
        _pick_rows(lost, second)
        _bulk_remove(lost, 2)
        states.append(_whole_rows(lost))
        _pick_rows(lost, first, 6001)
        _move_selected(lost, "Artifact")
        poll(lost.page, lambda: [r[1] for r in _whole_rows(lost)] == ["Artifact"] * 2)
        _page_is_the_deck(lost)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


def test_undo_of_a_removal_with_a_tag_of_emoji_leaves_the_other_tag(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {"label": "\U0001f525" * 25 + ",#ff0000"}, {"label": "Beta,#37d67a"})
    states = [_whole_rows(lost)]
    _row_remove(lost, "Normal")
    _page_is_the_deck(lost)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


def test_undo_and_redo_with_two_rows_that_look_alike_outside_the_deck(both_finishes: Lost) -> None:
    lost = both_finishes
    deck = lost.server.ark.decks[42]
    if not any(c["name"] == "Sideboard" for c in deck["categories"]):
        side = next(c for c in deck["categories"] if c["name"] == "Maybeboard")
        deck["categories"].append({**side, "id": 99123, "name": "Sideboard"})
    _made(
        lost,
        {"categories": ["Maybeboard"], "customCmc": 5},
        {"categories": ["Sideboard"], "customCmc": 7, "modifier": "Normal"},
    )
    first, second = _rows_there(lost)
    states = [_whole_rows(lost)]
    for rel, value in ((first, 9), (second, 11)):
        lost.page.locator(f'.deckview .row[data-rel="{rel}"]').click(button="right")
        lost.page.locator(".ctxmenu[role=menu]").get_by_role("menuitem", name="Mana value").click()
        lost.page.locator("#mv-input").fill(str(value))
        lost.page.locator("#mv-input").press("Enter")
        _page_is_the_deck(lost)
        states.append(_whole_rows(lost))
    _pick_rows(lost, first, second)
    _bulk_remove(lost, 0)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


def test_a_removed_card_comes_back_with_a_value_the_page_could_not_give(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {"customCmc": 16}, {})
    before = _whole_rows(lost)
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    _undo(lost)
    lost.note("Undone.")
    _page_is_the_deck(lost)
    assert _whole_rows(lost) == before


def test_redo_after_two_equal_rows_came_back(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {"customCmc": 5}, {"modifier": "Normal", "customCmc": 7, "categories": ["Artifact"]})
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    for label, rows in (("Undo", 2), ("Redo", 0), ("Undo", 2)):
        _undo(lost, label)
        lost.note("Undone." if rows else "Redone.")
        _page_is_the_deck(lost)
        assert len(lost.rows(NAME)) == rows


def test_undo_leaves_an_equal_row_from_elsewhere(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {"customCmc": 5}, {})
    before = _whole_rows(lost)
    keep = copy.deepcopy(lost.rows(NAME)[0])
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    lost.server.ark.decks[42]["cards"].append({**keep, "id": 8001, "customCmc": None})
    _undo(lost)
    _page_is_the_deck(lost)
    lost.note("Undone.")
    assert _whole_rows(lost) == sorted([*before, (1, "Sorcery", "Normal", "", 0, False)])


@pytest.mark.parametrize("change", ["move", "finish"])
def test_an_older_change_is_undone_for_its_own_row_after_a_removal(both_finishes: Lost, change: str) -> None:
    lost = both_finishes
    move = change == "move"
    _made(lost, {}, {"categories": ["Maybeboard"], "modifier": "Normal"} if move else {"quantity": 2})
    states, (first, second) = [_whole_rows(lost)], _rows_there(lost)
    lost.page.locator(f'.deckview .row[data-rel="{second}"]').click(button="right")
    menu = lost.page.locator(".ctxmenu[role=menu]")
    menu.get_by_role("menuitem", name="Move to" if move else "Finish").click()
    menu.locator(
        ".sub button" if move else ".finsub button", has_text="Creature" if move else "Normal"
    ).first.click()
    poll(lost.page, lambda: lost.rows(NAME)[1]["categories" if move else "modifier"] != ["Maybeboard"])
    _page_is_the_deck(lost)
    states.append(_whole_rows(lost))
    _pick_rows(lost, first, second)
    _bulk_remove(lost, 0)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


def test_an_undo_leaves_the_tag_of_a_row_from_elsewhere(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {"label": "\U0001f525" * 25 + ",#ff0000"}, {})
    keep = copy.deepcopy(lost.rows(NAME)[0])
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    lost.server.ark.decks[42]["cards"].append({**keep, "id": 8001, "label": "Beta,#37d67a"})
    _press_undo(lost)
    lost.note("Undone.")
    _page_is_the_deck(lost)
    assert next(r for r in lost.rows(NAME) if r["id"] == 8001)["label"] == "Beta,#37d67a"
    assert len(lost.rows(NAME)) == 3


def _outside(lost: Lost) -> None:
    keep = copy.deepcopy(lost.rows(NAME)[0])
    lost.server.ark.decks[42]["cards"].append({**keep, "id": 8001, "modifier": "Foil", "quantity": 3})


ACTS = ["undo a move", "plus", "remove", "move", "finish", "mana value", "Companion"]


@pytest.mark.parametrize("act", ACTS)
def test_a_change_leaves_a_row_that_was_added_outside_the_page(lost: Lost, act: str) -> None:
    if act == "undo a move":
        menu = lost.menu(NAME)
        menu.get_by_role("menuitem", name="Move to").click()
        menu.locator(".sub button", has_text="Creature").first.click()
        lost.note("Saved.")
        _quiet_saves(lost)
    _outside(lost)
    own, other = copy.deepcopy(lost.rows(NAME))
    if act == "undo a move":
        _undo(lost)
    elif act == "plus":
        _step(lost, NAME, 1)
    elif act == "remove":
        lost.remove(NAME)
    elif act == "move":
        menu = lost.menu(NAME)
        menu.get_by_role("menuitem", name="Move to").click()
        menu.locator(".sub button", has_text="Creature").first.click()
    elif act == "finish":
        _finish(lost, NAME, "Etched")
    elif act == "mana value":
        _mana(lost, 5)
    else:
        _companion(lost)
    poll(lost.page, lambda: lost.rows(NAME)[0] != own)
    _quiet_saves(lost)
    now = next(r for r in lost.rows(NAME) if r["id"] == 8001)
    for field in ("quantity", "categories", "modifier", "customCmc", "companion"):
        assert now.get(field) == other.get(field), (field, lost.said())


def _renumber(lost: Lost, name: str) -> None:
    lost.rows(name)[0]["id"] += 9000


@pytest.mark.parametrize("act", ["undo", "plus", "move", "finish", "remove", "selected"])
def test_a_card_whose_row_got_another_number_outside_the_page_is_saved_at_once(lost: Lost, act: str) -> None:
    _step(lost, "Explore", 1)
    lost.note("Saved.")
    if act == "undo":
        _step(lost, NAME, 1)
        poll(lost.page, lambda: lost.count(NAME) == 2)
        _quiet_saves(lost)
    _renumber(lost, NAME)
    if act == "undo":
        _undo(lost)
        lost.note("Undone.")
        _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    elif act == "plus":
        _step(lost, NAME, 1)
        _agree(lost, NAME, [(2, "Sorcery", "Normal")])
    elif act == "move":
        _move(lost, NAME, "Artifact")
        _agree(lost, NAME, [(1, "Artifact", "Normal")])
    elif act == "finish":
        _finish(lost, NAME, "Foil")
        _agree(lost, NAME, [(1, "Sorcery", "Foil")])
    elif act == "remove":
        lost.remove(NAME)
        _agree(lost, NAME, [])
    else:
        _select(lost, NAME)
        lost.page.locator(".bulktools button", has_text="Remove").click()
        _agree(lost, NAME, [])
    assert "no longer" not in lost.said(), lost.said()
    if act != "undo":
        _undo(lost)
        _agree(lost, NAME, [(1, "Sorcery", "Normal")])
    _undo(lost)
    _agree(lost, "Explore", [(1, "Sorcery", "Normal")])


@pytest.mark.parametrize("cards", [["Sol Ring"], ["Sol Ring", "Explore"]], ids=["one", "two selected"])
def test_redo_of_a_removal_works_for_a_card_that_got_another_number(lost: Lost, cards: list[str]) -> None:
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.count(NAME) == 2)
    _quiet_saves(lost)
    own = [next(r for r in lost.rows(name) if r["categories"] != ["Maybeboard"]) for name in cards]
    for row in own:
        row["id"] += 9000
    lost.page.locator(".pickstart").click()
    for name in cards:
        lost.page.locator(f'.deckview .row[data-card="{name}"][data-zone="main"]').click()
    before = [len(lost.rows(name)) for name in cards]
    lost.page.locator(".bulktools button", has_text="Remove").click()
    poll(lost.page, lambda: [len(lost.rows(name)) for name in cards] == [n - 1 for n in before])
    _quiet_saves(lost)
    for label, gone in (("Undo", 0), ("Redo", 1), ("Undo", 0)):
        _undo(lost, label)
        _quiet_saves(lost)
        assert [len(lost.rows(name)) for name in cards] == [n - gone for n in before], lost.said()
    _undo(lost)
    _agree(lost, NAME, [(1, "Sorcery", "Normal")])


OTHER = {
    "finish": {"modifier": "Foil"},
    "category": {"categories": ["Enchantment"]},
    "tag": {"label": "Mine,#ff0000"},
    "value": {"customCmc": 4},
}


@pytest.mark.parametrize("act", ["plus", "remove"])
@pytest.mark.parametrize("differs", OTHER)
def test_a_row_that_replaced_the_cards_own_outside_the_page_is_left_alone(
    both_finishes: Lost, differs: str, act: str
) -> None:
    lost = both_finishes
    _made(lost, {}, {"categories": ["Artifact"]})
    deck = lost.server.ark.decks[42]
    own = lost.rows(NAME)[0]
    deck["cards"] = [r for r in deck["cards"] if r is not own]
    deck["cards"].append({**copy.deepcopy(own), "id": 9999, **OTHER[differs]})
    before = _whole_rows(lost)
    if act == "remove":
        _row_remove(lost, "Normal")
    else:
        _row_menu(lost, "Normal").locator(".qtyrow .step").nth(1).click()
        lost.page.keyboard.press("Escape")
    lost.note("is no longer in the deck")
    _page_is_the_deck(lost)
    assert _whole_rows(lost) == before


ELSEWHERE = "was changed somewhere else and has {} in the deck now; nothing was changed."


@pytest.mark.parametrize("way", ["plus", "minus", "undo"])
def test_a_count_on_a_page_that_is_out_of_date_keeps_copies_from_elsewhere(lost: Lost, way: str) -> None:
    _step(lost, NAME, 1)
    lost.note("Saved. ")
    _quiet_saves(lost)
    lost.rows(NAME)[0]["quantity"] = 5
    if way == "undo":
        _undo(lost)
    else:
        _step(lost, NAME, 1 if way == "plus" else 0)
    lost.note(ELSEWHERE.format(5))
    _quiet_saves(lost)
    assert lost.count(NAME) == 5
    _page_is_the_deck(lost)
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.count(NAME) == 6)
    _quiet_saves(lost)
    _undo(lost)
    _agree(lost, NAME, [(5, "Sorcery", "Normal")])


@pytest.mark.parametrize("way", ["minus", "remove", "redo", "custom", "selected"])
def test_a_removal_on_a_page_that_is_out_of_date_keeps_copies_from_elsewhere(lost: Lost, way: str) -> None:
    name = MENTOR if way == "custom" else NAME
    if way == "redo":
        lost.remove(NAME)
        poll(lost.page, lambda: not lost.rows(NAME))
        _undo(lost)
        poll(lost.page, lambda: bool(lost.rows(NAME)))
        _quiet_saves(lost)
    row = lost.server.ark.decks[42]["customCards"][0] if way == "custom" else lost.rows(NAME)[0]
    row["quantity"] = 5
    if way == "redo":
        _undo(lost, "Redo")
        poll(lost.page, lambda: lost.count(NAME) == 4)
        _quiet_saves(lost)
        _page_is_the_deck(lost)
        return
    if way == "minus":
        _step(lost, NAME, 0)
    elif way == "selected":
        _pick_rows(lost, *_rows_there(lost))
        lost.page.locator(".bulktools button", has_text="Remove").click()
    else:
        lost.remove(name)
    if way == "selected":
        expect(lost.page.locator(".bulkbar .status")).to_contain_text(ELSEWHERE.format(5))
        lost.page.locator(".bulktools button", has_text="Cancel").click()
    else:
        lost.note(ELSEWHERE.format(5))
    _quiet_saves(lost)
    if way == "custom":
        assert lost.server.ark.decks[42]["customCards"][0]["quantity"] == 5
        poll(lost.page, lambda: lost.card(MENTOR).get_attribute("data-qty") == "5")
        return
    assert lost.count(NAME) == 5
    _page_is_the_deck(lost)
    lost.remove(NAME)
    _agree(lost, NAME, [])


@pytest.mark.parametrize("way", ["plus", "minus"])
def test_a_custom_cards_count_keeps_copies_from_elsewhere(lost: Lost, way: str) -> None:
    row = lost.server.ark.decks[42]["customCards"][0]
    for _ in range(2):
        _step(lost, MENTOR, 1)
    poll(lost.page, lambda: row["quantity"] == 3)
    _quiet_saves(lost)
    row["quantity"] = 6
    _step(lost, MENTOR, 1 if way == "plus" else 0)
    lost.note(ELSEWHERE.format(6))
    _quiet_saves(lost)
    assert row["quantity"] == 6
    poll(lost.page, lambda: lost.card(MENTOR).get_attribute("data-qty") == "6")


@pytest.mark.parametrize("way", ["plus", "remove"])
def test_undo_leaves_what_someone_else_had_already_done(lost: Lost, way: str) -> None:
    _finish(lost, "Sol Ring", "Foil")
    lost.note("is foil now")
    _quiet_saves(lost)
    if way == "plus":
        lost.rows(NAME)[0]["quantity"] = 2
        _step(lost, NAME, 1)
    else:
        deck = lost.server.ark.decks[42]
        deck["cards"] = [r for r in deck["cards"] if r not in lost.rows(NAME)]
        lost.remove(NAME)
    said = f"The deck shows 2\u00a0copies of {NAME} already; nothing was sent." if way == "plus" else "Saved."
    expect(lost.page.locator(".deck-toast .msg")).to_have_text(said)
    _quiet_saves(lost)
    before = _whole_rows(lost)
    _page_is_the_deck(lost)
    _undo(lost)
    poll(lost.page, lambda: "Foil" not in [r["modifier"] for r in lost.rows("Sol Ring")])
    assert _whole_rows(lost) == before
    _page_is_the_deck(lost)


@pytest.mark.parametrize("way", ["add", "undo"])
def test_undo_of_an_add_leaves_a_row_from_elsewhere_with_the_same_count(lost: Lost, way: str) -> None:
    deck, own = lost.server.ark.decks[42], copy.deepcopy(lost.rows(NAME)[0])
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _quiet_saves(lost)
    deck["cards"] = [r for r in deck["cards"] if r not in lost.rows(NAME)]
    deck["cards"] += [{**own, "id": 8001, "label": "Mine,#ff0000"}, {**own, "id": 8002}]
    if way == "add":
        lost.add(NAME)
        lost.note("Added")
    else:
        _undo(lost)
    _quiet_saves(lost)
    assert lost.count(NAME) == (3 if way == "add" else 2), lost.said()
    undo = lost.page.locator(".histtools button", has_text="Undo" if way == "add" else "Redo")
    if undo.is_visible():
        _undo(lost, "Undo" if way == "add" else "Redo")
    assert {8001, 8002} <= {r["id"] for r in lost.rows(NAME)}, lost.said()
    assert lost.count(NAME) >= 2
    _page_is_the_deck(lost)


@contextlib.contextmanager
def _lands_late(lost: Lost) -> Any:
    ark = lost.server.ark
    before = len(ark.patches)
    ark.timeout_card_writes = ark.fail_patch_silently = True
    yield
    lost.page.locator(".deck-toast .msg", has_text=re.compile("not saved|the deck shows now")).wait_for()
    _quiet_saves(lost)
    ark.timeout_card_writes = ark.fail_patch_silently = False
    deck, sent = ark.decks[42], [e for p in ark.patches[before:] for e in p["cards"]]
    ark.apply_custom_patch(deck, [e for e in sent if e.get("customCardId") is not None], "owner")
    ark.apply_patch(deck, [e for e in sent if e.get("customCardId") is None])


LATE: dict[str, tuple[list[str], str]] = {
    "plus": ([], "plus"),
    "minus": (["plus", "plus"], "minus"),
    "add of a card that is there": ([], "add"),
    "add of a new card": (["remove"], "add"),
    "undo of plus": (["plus", "plus"], "undo"),
    "undo of an add": (["plus", "add"], "undo"),
    "undo of a removal": (["remove"], "undo"),
    "redo of plus": (["plus", "undo"], "redo"),
    "redo of an add": (["add", "undo"], "redo"),
    "redo of a removal": (["remove", "undo"], "redo"),
}


@pytest.mark.parametrize("way", LATE)
def test_a_change_that_lands_after_its_answer_was_lost_counts_once(lost: Lost, way: str) -> None:
    acts = {
        "plus": lambda: _step(lost, NAME, 1),
        "minus": lambda: _step(lost, NAME, 0),
        "add": lambda: lost.add(NAME),
        "remove": lambda: lost.remove(NAME),
        "undo": lambda: _undo(lost),
        "redo": lambda: _undo(lost, "Redo"),
    }
    first, last = LATE[way]
    for act in first:
        before = _whole_rows(lost)
        acts[act]()
        poll(lost.page, lambda before=before: _whole_rows(lost) != before)
        _quiet_saves(lost)
    before = _whole_rows(lost)
    with _lands_late(lost):
        acts[last]()
    once = _whole_rows(lost)
    assert once != before
    if last in ("undo", "redo"):
        _undo(lost, last.capitalize())
    else:
        _again(lost).click()
    _quiet_saves(lost)
    expect(lost.page.locator(".deck-toast.error")).to_have_count(0)
    _quiet_saves(lost)
    assert _whole_rows(lost) == once, lost.said()
    _page_is_the_deck(lost)


@pytest.mark.parametrize("way", ["finish", "companion"])
def test_try_again_of_an_add_after_the_card_was_drawn_with_its_new_count_adds_nothing(
    lost: Lost, way: str
) -> None:
    with _lands_late(lost):
        lost.add(NAME)
    assert lost.count(NAME) == 2
    if way == "finish":
        _finish(lost, NAME, "Foil")
        poll(lost.page, lambda: lost.rows(NAME)[0]["modifier"] == "Foil")
    else:
        _companion(lost)
        _is_companion(lost, True)
    _quiet_saves(lost)
    _again(lost).click()
    lost.note(f"{NAME} was changed after the add was sent; nothing was added.")
    _quiet_saves(lost)
    assert lost.count(NAME) == 2
    _page_is_the_deck(lost)
    lost.add(NAME)
    poll(lost.page, lambda: lost.count(NAME) == 3)


def test_try_again_of_an_add_knows_the_pages_own_changes_of_that_card(lost: Lost) -> None:
    with _lands_late(lost):
        lost.add(NAME)
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.card(NAME).get_attribute("data-qty") == "2")
    _quiet_saves(lost)
    _again(lost).click()
    poll(lost.page, lambda: lost.count(NAME) == 3)
    _page_is_the_deck(lost)


@pytest.mark.parametrize("names", [[NAME, "Swamp"], ["Swamp", NAME], ["Swamp", NAME, NAME]])
def test_a_list_whose_first_card_landed_late_shows_every_card(lost: Lost, names: list[str]) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(names))
    had = lost.count("Swamp")
    with _lands_late(lost):
        _paste_list(lost, "1 Swamp", f"Add {len(names)} cards")
    assert (lost.count(NAME), lost.count("Swamp")) == (len(names), had)
    _again(lost).click()
    poll(lost.page, lambda: lost.count("Swamp") == had + 1)
    _quiet_saves(lost)
    assert lost.count(NAME) == len(names)
    _page_is_the_deck(lost)


def test_a_custom_cards_plus_that_landed_late_counts_once(lost: Lost) -> None:
    row = lost.server.ark.decks[42]["customCards"][0]
    before = row["quantity"]
    with _lands_late(lost):
        _step(lost, MENTOR, 1)
    _quiet_saves(lost)
    _step(lost, MENTOR, 1)
    lost.note(f"Saved {MENTOR}: {before + 1}")
    _quiet_saves(lost)
    assert lost.server.ark.decks[42]["customCards"][0]["quantity"] == before + 1
    poll(lost.page, lambda: lost.card(MENTOR).get_attribute("data-qty") == str(before + 1))


def test_a_minus_that_the_deck_can_not_take_any_more_shows_the_deck(lost: Lost) -> None:
    for _ in range(3):
        _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.count(NAME) == 4)
    _quiet_saves(lost)
    lost.rows(NAME)[0]["quantity"] = 1
    _step(lost, NAME, 0)
    lost.note("has 1 in the deck now; nothing was changed. This is what the deck shows now.")
    _quiet_saves(lost)
    _page_is_the_deck(lost)
    assert lost.count(NAME) == 1


def test_an_add_leaves_the_cards_other_row(both_finishes: Lost) -> None:
    lost = both_finishes
    rows = _rows_there(lost)
    lost.add(NAME)
    lost.note("Added")
    _quiet_saves(lost)
    assert _rows_there(lost) == rows
    assert [r["quantity"] for r in lost.rows(NAME)] == [2, 1]
    _page_is_the_deck(lost)


def _swapped_outside(lost: Lost) -> list[Any]:
    deck = lost.server.ark.decks[42]
    own = lost.rows(NAME)[0]
    deck["cards"] = [r for r in deck["cards"] if r is not own]
    other = {"quantity": 4, "categories": ["Enchantment"], "modifier": "Foil", "label": "Mine,#ff0000"}
    deck["cards"].append({**copy.deepcopy(own), "id": 9999, **other})
    return _whole_rows(lost)


@pytest.mark.parametrize("before", ["add", "plus", "finish", "remove"])
def test_undo_after_a_refusal_leaves_the_row_that_came_from_elsewhere(lost: Lost, before: str) -> None:
    if before in ("add", "remove"):
        lost.remove(NAME)
        _agree(lost, NAME, [])
    if before == "add":
        lost.add(NAME)
        lost.note("Added")
    elif before == "remove":
        _undo(lost)
        lost.note("Undone.")
    elif before == "plus":
        _step(lost, NAME, 1)
        poll(lost.page, lambda: lost.count(NAME) == 2)
    else:
        _finish(lost, NAME, "Foil")
        poll(lost.page, lambda: lost.rows(NAME)[0]["modifier"] == "Foil")
    _quiet_saves(lost)
    other = _swapped_outside(lost)
    _mana(lost, 5)
    lost.note("is no longer in the deck")
    _quiet_saves(lost)
    _undo(lost, "Redo" if before == "remove" else "Undo")
    _quiet_saves(lost)
    assert _whole_rows(lost) == other, lost.said()
    lost.note("no longer in the deck")
    _page_is_the_deck(lost)


def _without_it(lost: Lost, beside: bool = False) -> dict[str, Any]:
    deck = lost.server.ark.decks[42]
    own = lost.rows(NAME)[0]
    deck["cards"] = [r for r in deck["cards"] if r is not own]
    if beside:
        deck["cards"].append({**copy.deepcopy(own), "id": 6001, "categories": ["Maybeboard"]})
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    return dict(own)


def _back_and_forth(lost: Lost, *labels: str) -> None:
    for label in labels:
        _undo(lost, label)
        lost.note({"Undo": "Undone.", "Redo": "Redone."}[label])
        _quiet_saves(lost)


def test_undo_after_redo_of_an_add_leaves_copies_that_someone_else_added(lost: Lost) -> None:
    own = _without_it(lost)
    lost.add(NAME)
    lost.note("Added")
    _back_and_forth(lost, "Undo")
    lost.server.ark.decks[42]["cards"].append({**own, "id": 9999, "quantity": 3, "modifier": "Normal"})
    _undo(lost, "Redo")
    lost.note(f"“{NAME}” was changed somewhere else and has 3 in the deck now; nothing was changed.")
    assert lost.count(NAME) == 3
    assert lost.page.locator(".histtools button", has_text="Undo").is_hidden()


def test_undo_and_redo_of_an_add_work_beside_a_maybeboard_row(lost: Lost) -> None:
    _without_it(lost, beside=True)
    lost.add(NAME)
    lost.note("Added")
    _back_and_forth(lost, "Undo", "Redo", "Undo", "Redo")
    assert lost.count(NAME) == 2
    _page_is_the_deck(lost)


@pytest.mark.parametrize("what", ["add", "remove"])
def test_undo_of_an_add_keeps_copies_that_someone_else_put_in_its_row(lost: Lost, what: str) -> None:
    if what == "add":
        _without_it(lost)
        lost.add(NAME)
        lost.note("Added")
    else:
        lost.remove(NAME)
        _agree(lost, NAME, [])
        _back_and_forth(lost, "Undo")
    lost.rows(NAME)[0]["quantity"] += 2
    _back_and_forth(lost, "Undo" if what == "add" else "Redo")
    assert lost.count(NAME) == 2
    _page_is_the_deck(lost)


def test_undo_leaves_a_row_that_was_swapped_right_after_a_stale_answer(lost: Lost) -> None:
    swapped: list[Any] = []

    def take(route: Any) -> None:
        if swapped or '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        answer = route.fetch()
        old = answer.json()
        old["stale"] = True
        old["rows"][0]["qty"] = 1
        swapped.extend(_swapped_outside(lost))
        route.fulfill(status=answer.status, json=old)

    lost.page.route(EDIT, take)
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.card(NAME).first.get_attribute("data-rel") == "9999")
    _quiet_saves(lost)
    _undo(lost)
    lost.note("no longer in the deck")
    _quiet_saves(lost)
    assert _whole_rows(lost) == swapped


@pytest.mark.parametrize("second", ["remove", "minus", "plus", "finish", "value"])
def test_a_waiting_change_is_not_given_to_a_row_from_elsewhere(lost: Lost, second: str) -> None:
    other = _swapped_outside(lost)
    net = Net(lost, ["hold"])
    _move(lost, NAME, "Creature")
    net.wait()
    if second == "remove":
        lost.remove(NAME)
    elif second in ("minus", "plus"):
        _step(lost, NAME, 0 if second == "minus" else 1)
    elif second == "finish":
        _finish(lost, NAME, "Foil")
    else:
        _mana(lost, 5)
    net.free()
    lost.note("no longer in the deck")
    _quiet_saves(lost)
    assert _whole_rows(lost) == other, lost.said()
    _page_is_the_deck(lost)


def test_a_count_that_changed_outside_with_the_number_is_not_overwritten(lost: Lost) -> None:
    _renumber(lost, NAME)
    lost.rows(NAME)[0]["quantity"] = 4
    _step(lost, NAME, 1)
    lost.note("is no longer in the deck")
    _agree(lost, NAME, [(4, "Sorcery", "Normal")])


@pytest.mark.parametrize("when", ["before", "after"])
def test_undo_of_an_add_leaves_a_row_that_was_added_outside_the_page(lost: Lost, when: str) -> None:
    keep = copy.deepcopy(lost.rows(NAME)[0])
    lost.remove(NAME)
    _agree(lost, NAME, [])
    outside = {**keep, "id": 8001, "modifier": "Foil", "quantity": 3, "categories": ["Artifact"]}
    if when == "before":
        lost.server.ark.decks[42]["cards"].append(outside)
    lost.add(NAME)
    lost.note("Added")
    _quiet_saves(lost)
    if when == "after":
        lost.server.ark.decks[42]["cards"].append(outside)
    button = lost.page.locator(".histtools button", has_text="Undo")
    if when == "before" and button.is_hidden():
        assert next(r for r in lost.rows(NAME) if r["id"] == 8001)["quantity"] >= 3
        return
    _undo(lost)
    _quiet_saves(lost)
    assert [(r["id"], r["quantity"]) for r in lost.rows(NAME)] == [(8001, 3)], lost.said()


@pytest.fixture
def held_as(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> str:
    class Holds(lost_answers.Server):
        def __init__(self, *args: Any, **more: Any):
            super().__init__(*args, **more)
            rows = self.ark.decks[42]["cards"]
            row = next(r for r in rows if r["card"]["oracleCard"]["name"] == NAME)
            row["modifier"] = request.param
            row["card"]["options"] = ["Normal", "Foil"]

    monkeypatch.setattr(lost_answers, "Server", Holds)
    return request.param


@pytest.mark.parametrize(("held_as", "picked"), [("Normal", "foil"), ("Foil", "")], indirect=["held_as"])
def test_the_add_box_saves_the_finish_it_shows(held_as: str, lost: Lost, picked: str) -> None:
    lost.page.locator("#quick").fill(NAME)
    lost.page.locator("#quick").press("Enter")
    lost.page.locator("#ap-finish").evaluate(
        "(e, v) => { e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); }", picked
    )
    lost.page.locator(".addbox-preview button[type=submit]").click(timeout=8000)
    lost.note("Added")
    want = sorted([(1, held_as), (1, picked.capitalize() or "Normal")])
    assert sorted((r["quantity"], r["modifier"]) for r in lost.rows(NAME)) == want
    expect(lost.page.locator(f'.deckview .row[data-card="{NAME}"]')).to_have_count(2)


def _elsewhere(lost: Lost) -> None:
    lost.rows(NAME)[0]["quantity"] += 1


@pytest.mark.parametrize("answer", ["refuse", "never sent"])
def test_try_again_of_a_refused_add_adds_beside_a_copy_from_elsewhere(lost: Lost, answer: str) -> None:
    net = Net(lost, ["refuse" if answer == "refuse" else "hold"])
    lost.add(NAME)
    if answer == "never sent":
        net.wait()
        net.held.pop(0).abort("connectionreset")
    lost.note("Add not saved")
    _quiet_saves(lost)
    _elsewhere(lost)
    _again(lost).click()
    poll(lost.page, lambda: lost.count(NAME) == 3)
    lost.note("Added")
    _page_is_the_deck(lost)


@pytest.mark.parametrize("by", ["try again", "undo", "redo"])
def test_a_second_add_that_may_be_there_already_is_never_called_saved(lost: Lost, by: str) -> None:
    ark, own = lost.server.ark, copy.deepcopy(lost.rows(NAME)[0])
    if by == "undo":
        lost.add(f"2 {NAME}")
        lost.note("Added")
        _quiet_saves(lost)
        lost.remove(NAME)
        poll(lost.page, lambda: not lost.rows(NAME))
    elif by == "redo":
        lost.add(NAME)
        lost.note("Added")
        _undo(lost)
    _quiet_saves(lost)
    before = lost.count(NAME)
    ark.timeout_card_writes = ark.fail_patch_silently = True
    if by == "try again":
        lost.add(NAME)
    else:
        _undo(lost, by.capitalize())
    lost.note("not saved")
    _quiet_saves(lost)
    ark.timeout_card_writes = ark.fail_patch_silently = False
    if by == "undo":
        ark.decks[42]["cards"].append({**own, "id": 8001, "quantity": 3})
    else:
        _elsewhere(lost)
    if by == "try again":
        _again(lost).click()
        lost.note("Yours may be among them")
    else:
        _undo(lost, by.capitalize())
        lost.note("maybe from the first try")
    _quiet_saves(lost)
    assert lost.count(NAME) == (3 if by == "undo" else before + 1)
    assert "Saved." not in lost.said() and "Undone." not in lost.said() and "Redone." not in lost.said()
    _page_is_the_deck(lost)


@pytest.mark.parametrize("then", ["", "add", "refused", "its own part on the way"])
def test_a_card_removed_while_a_long_list_is_added_stays_out(lost: Lost, then: str) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME] * 3 + ["Sol Ring"]))
    rings = lost.count("Sol Ring")
    net = Net(lost, ["hold", "refuse"] if then == "refused" else ["hold"])
    _paste_list(lost, "1 Swamp", "Add 44 cards")
    net.wait()
    if then == "its own part on the way":
        net.free()
        net.answers[:] = ["hold"]
    lost.remove(NAME)
    if then == "add":
        lost.add(NAME)
    if net.held:
        net.free()
    poll(lost.page, lambda: lost.count("Sol Ring") == rings + 1)
    _quiet_saves(lost)
    if then == "refused":
        assert lost.count(NAME) == 4
    else:
        assert lost.count(NAME) == (1 if then == "add" else 0), lost.said()
    if then in ("", "add"):
        lost.note(f"{NAME} was taken out of the deck meanwhile, so the list's other copies weren't added.")
    _page_is_the_deck(lost)


def test_a_list_with_nothing_left_after_a_removal_says_so(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME] * 3))
    net = Net(lost, ["hold"])
    _paste_list(lost, "1 Swamp", "Add 43 cards")
    net.wait()
    lost.remove(NAME)
    net.free()
    lost.note(f"{NAME} was taken out of the deck meanwhile")
    _quiet_saves(lost)
    assert lost.count(NAME) == 0
    _page_is_the_deck(lost)


EXACT: dict[str, dict[str, Any]] = {
    "a finish": {"modifier": "Etched"},
    "a long tag": {"label": "A tag that somebody gave on Archidekt itself, long,#ff0000"},
    "only a color": {"label": ",#ff0000"},
    "a high value": {"customCmc": 16},
    "a value between": {"customCmc": 2.5},
    "equal to the other": {"modifier": "Normal"},
    "outside": {"categories": ["Maybeboard"], "label": "Mine,#ff0000", "customCmc": 20},
}


@pytest.mark.parametrize("way", EXACT)
def test_undo_of_a_removal_brings_the_row_back_as_it_was(both_finishes: Lost, way: str) -> None:
    lost = both_finishes
    _made(lost, {}, EXACT[way])
    before = _whole_rows(lost)
    other = _rows_there(lost)[1]
    lost.page.locator(f'.deckview .row[data-rel="{other}"]').click(button="right")
    lost.page.locator(".ctxmenu [role=menuitem]", has_text="Remove from").click()
    poll(lost.page, lambda: len(lost.rows(NAME)) == 1)
    _quiet_saves(lost)
    after = _whole_rows(lost)
    for label, want in (("Undo", before), ("Redo", after), ("Undo", before)):
        _undo(lost, label)
        assert _whole_rows(lost) == want, lost.said()
        assert "in one row now" not in lost.said() and "in part" not in lost.said()
        _page_is_the_deck(lost)


def test_an_add_in_a_finish_the_printing_does_not_have_is_refused(lost: Lost) -> None:
    before = _whole_rows(lost)
    lost.page.locator("#quick").fill(NAME)
    lost.page.locator("#quick").press("Enter")
    box = lost.page.locator(".addbox-preview")
    box.locator("button[type=submit]").wait_for()
    lost.page.evaluate("""() => {
      const pick = [...document.querySelectorAll('.mtgbox select')].find((s) => /foil/i.test(s.innerHTML));
      pick.add(new Option('Etched', 'etched'));
      pick.value = 'etched';
      pick.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    box.locator("button[type=submit]").click()
    lost.note("does not come in Etched")
    _quiet_saves(lost)
    assert _whole_rows(lost) == before


@pytest.mark.parametrize("answer", ["Keep it", "Change anyway"])
def test_a_new_printing_asks_first_when_the_card_has_a_note(lost: Lost, answer: str) -> None:
    lost.rows("Sol Ring")[0]["notes"] = "from the trade"
    _printings(lost)
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    before = copy.deepcopy(lost.rows("Sol Ring"))
    _print(lost, "SLD #1075", "Foil")
    ask = lost.page.get_by_role("dialog", name="Change the printing and lose the note?")
    expect(ask).to_contain_text("“Sol Ring” has a card note on Archidekt.")
    expect(ask).to_contain_text("Undo brings the old printing back without it")
    ask.get_by_role("button", name=answer).click()
    _quiet_saves(lost)
    if answer == "Keep it":
        assert lost.rows("Sol Ring") == before
    else:
        poll(lost.page, lambda: lost.rows("Sol Ring") != before)
        _quiet_saves(lost)
    assert (lost.card("Sol Ring").first.get_attribute("data-notes") or "") == (
        "from the trade" if answer == "Keep it" else ""
    )


CHANGED: dict[str, dict[str, Any]] = {
    "category": {"categories": ["Artifact"]},
    "tag": {"label": "Theirs,#ff0000"},
    "finish": {"modifier": "Etched"},
    "mana value": {"customCmc": 9},
}


@pytest.mark.parametrize("lose", [False, True], ids=["answered", "answer lost"])
@pytest.mark.parametrize("what", CHANGED)
def test_undo_of_a_removal_uses_the_row_the_deck_had(both_finishes: Lost, what: str, lose: bool) -> None:
    lost = both_finishes
    _made(lost, {}, {})
    for row in lost.rows(NAME):
        row.update(copy.deepcopy(CHANGED[what]))
    before = _whole_rows(lost)
    if lose:
        Net(lost, ["lose"])
    _pick_rows(lost, *_rows_there(lost))
    _bulk_remove(lost, 0)
    _undo(lost)
    assert _whole_rows(lost) == before, lost.said()
    _page_is_the_deck(lost)
    for row in lost.rows(NAME):
        row.update(label="Later,#ff0000", companion=True)
    before = _whole_rows(lost)
    _undo(lost, "Redo")
    assert _whole_rows(lost) == [], lost.said()
    _undo(lost)
    assert _whole_rows(lost) == before, lost.said()
    _page_is_the_deck(lost)


def _changes_wait(lost: Lost) -> Net:
    net = Net(lost, ["hold"])
    lost.remove(NAME)
    net.wait()
    lost.remove(MENTOR)
    return net


@pytest.mark.parametrize("then", ["Stay", "Leave anyway"])
def test_a_link_asks_while_changes_wait_to_be_saved(lost: Lost, then: str) -> None:
    net = _changes_wait(lost)
    link = lost.page.locator("nav a[href='/binder']:visible").first
    link.click()
    ask = lost.page.get_by_role("dialog", name="Leave before the changes are saved?")
    ask.get_by_role("button", name=then).click()
    if then == "Leave anyway":
        lost.page.wait_for_url("**/binder**")
        return
    net.free()
    poll(lost.page, lambda: not lost.rows(NAME) and not lost.rows(MENTOR))
    _quiet_saves(lost)
    link.click()
    lost.page.wait_for_url("**/binder**")


def test_the_browser_asks_when_the_page_is_closed_while_changes_wait(lost: Lost) -> None:
    net = _changes_wait(lost)
    asked: list[str] = []
    lost.page.on("dialog", lambda d: (asked.append(d.type), d.dismiss()))
    lost.page.close(run_before_unload=True)
    poll(lost.page, lambda: asked == ["beforeunload"])
    net.free()
    poll(lost.page, lambda: not lost.rows(NAME) and not lost.rows(MENTOR))


@pytest.mark.parametrize("typed", ["150 Sol Ring", "0 Sol Ring", "-3 Sol Ring", "1.5 Sol Ring"])
def test_a_number_of_copies_that_cannot_be_added_is_refused(lost: Lost, typed: str) -> None:
    lost.page.locator("#quick").fill(typed)
    lost.page.locator("#quick").press("Enter")
    lost.note("Copies must be a whole number from 1 to 99.")
    expect(lost.page.locator(".addbox-preview")).to_have_count(0)
    lost.page.locator("#quick").fill("3 Sol Ring")
    lost.page.locator("#quick").press("Enter")
    expect(lost.page.locator("#ap-qty")).to_have_text("3")


def test_a_card_whose_name_starts_with_a_number_is_one_copy(lost: Lost) -> None:
    name = "50 Feet of Rope"
    lost.page.route(
        "**/scan/api/peek**", lambda route: route.fulfill(json={"ok": True, "cards": [{"name": name}]})
    )
    lost.page.locator("#quick").fill(name)
    lost.page.locator("#quick").press("Enter")
    expect(lost.page.locator("#ap-qty")).to_have_text("1")


def test_a_removed_row_does_not_take_the_tag_of_the_row_beside_it(both_finishes: Lost) -> None:
    lost = both_finishes
    have = {"quantity": 2, "label": "Have,#ff0000", "customCmc": 3}
    _made(lost, have, {"quantity": 3, "label": "Buy,#37d67a", "modifier": "Normal"})
    states = [_whole_rows(lost)]
    _pick_rows(lost, _rows_there(lost)[1])
    _bulk_remove(lost, 1)
    states.append(_whole_rows(lost))
    _and_back(lost, states)


def _resolved(lost: Lost, status: int | None = None) -> list[Any]:
    asked: list[Any] = []

    def answer(route: Any) -> None:
        lines = json.loads(route.request.post_data or "{}")["cards"]
        asked.append(lines)
        cards, changes = [], []
        for line in lines:
            m = re.match(r"(?:SB: )?(\d+) (.+?)(?: \((\w+)\) (\w+))?( \*F\*)?$", line)
            assert m, line
            card = {"name": m[2], "type_line": "Sorcery"}
            change = {"action": "add", "card_name": m[2], "quantity": int(m[1])}
            item = {"quantity": int(m[1]), "input": {"name": m[2], "raw": line}, "card": card, "note": ""}
            if m[4] == "999":
                item |= {"note": f"{m[3]} 999 is no printing of {m[2]}", "printing_not_found": True}
            elif m[3]:
                change |= {"set_code": m[3].lower(), "collector_number": m[4], "foil": bool(m[5])}
            cards.append(item)
            changes.append(change)
        route.fulfill(json={"ok": True, "changes": changes, "cards": cards})

    lost.page.route("**/scan/api/resolve", answer)
    return asked


def _batch(lost: Lost) -> Any:
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    return lost.page.locator(".mtgbox.batchbox")


def test_a_refused_list_is_kept_with_printing_finish_and_category(lost: Lost) -> None:
    asked = _resolved(lost)
    net = Net(lost, ["refuse"])
    text = f"4 Sol Ring (SLD) 1075 *F*\n1 {NAME}\nSideboard\n2 Swamp"
    _paste_list(lost, text, "Add 7 cards")
    lost.note("7 cards weren't added.")
    _quiet_saves(lost)
    box = _batch(lost)
    assert box.locator("textarea").input_value() == (
        f"4 Sol Ring (SLD) 1075 *F*\n1 {NAME}\nSideboard\n2 Swamp\nDeck\n"
    )
    box.locator("button", has_text="Add 7 cards").click()
    poll(lost.page, lambda: len(net.sent) == 2)
    assert net.sent[0] == net.sent[1]
    assert net.sent[1][-1]["zone"] == "side" and net.sent[1][-1]["category"] == "Sideboard"
    assert net.sent[1][0]["foil"] is True and net.sent[1][0]["set_code"] == "sld"
    assert len(asked) == 4


@pytest.mark.parametrize("head", ["Sideboard", "# Sideboard", "SIDEBOARD:", "Maybeboard", "SB: "])
def test_cards_below_a_side_heading_stay_out_of_the_main_deck(lost: Lost, head: str) -> None:
    _resolved(lost)
    lost.server.ark.decks[42]["cards"][:] = [
        r for r in lost.server.ark.decks[42]["cards"] if r not in lost.rows("Swamp")
    ]
    side = f"{head}1 Swamp" if head == "SB: " else f"{head}\n1 Swamp"
    had = lost.count(NAME)
    _paste_list(lost, f"Deck\n1 {NAME}\n{side}", "Add 2 cards")
    poll(lost.page, lambda: len(lost.rows("Swamp")) == 1)
    _quiet_saves(lost)
    want = "Maybeboard" if head == "Maybeboard" else "Sideboard"
    assert lost.rows("Swamp")[0]["categories"] == [want]
    assert lost.count(NAME) == had + 1


def test_a_printing_that_is_not_found_is_named_before_the_add(lost: Lost) -> None:
    _resolved(lost)
    box = _batch(lost)
    box.locator("textarea").fill("1 Swamp (C21) 999")
    box.locator("button", has_text="Check the list").click()
    expect(box.locator(".batchlist li").first).to_contain_text("C21 999 is no printing of Swamp.")


GIZMO = "Grizzled Mentor"


def _customs(lost: Lost) -> list[dict[str, Any]]:
    return lost.server.ark.decks[42]["customCards"]


@pytest.mark.parametrize("label", ["A tag, with a comma,#ff0000", ",#ff0000"])
@pytest.mark.parametrize("elsewhere", [False, True])
def test_a_removed_custom_card_comes_back_whole(lost: Lost, elsewhere: bool, label: str) -> None:
    look = {"categories": ["Creature", "Ramp"], "label": label, "customCmc": 16}
    decks = lost.server.app.state.gateway.decks
    if not elsewhere:
        _customs(lost)[0].update(copy.deepcopy(look))
        decks._forget_page_decks()
        open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    else:
        _customs(lost)[0].update(copy.deepcopy(look))
    keys = ("quantity", "categories", "label", "customCmc")
    before = [{k: r.get(k) for k in keys} for r in _customs(lost)]
    lost.remove(GIZMO)
    poll(lost.page, lambda: not _customs(lost))
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    poll(lost.page, lambda: bool(_customs(lost)))
    assert [{k: r.get(k) for k in keys} for r in _customs(lost)] == before


@pytest.mark.parametrize("name", [NAME, GIZMO])
def test_undo_goes_back_to_the_count_that_was_shown(lost: Lost, name: str) -> None:
    menu = lost.menu(name)
    menu.locator(".qtyrow .step").nth(1).click()
    menu.locator(".qtyrow .step").nth(1).click()
    assert lost.card(name).first.get_attribute("data-qty") == "3"
    menu.get_by_role("menuitem", name=re.compile("^Remove from")).click()
    rows = (lambda: _customs(lost)) if name == GIZMO else (lambda: lost.rows(NAME))
    poll(lost.page, lambda: not rows())
    _quiet_saves(lost)
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    poll(lost.page, lambda: [r["quantity"] for r in rows()] == [3])
    _quiet_saves(lost)
    if name == NAME:
        for label, want in (("Redo", []), ("Undo", [3])):
            _undo(lost, label)
            assert [r["quantity"] for r in rows()] == want, lost.said()


@pytest.mark.parametrize("answer", ["refuse", "lands not"])
def test_try_again_on_a_filtered_page_adds_the_card(lost: Lost, answer: str) -> None:
    ark = lost.server.ark
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q=Sol", idle=False)
    had = lost.count(NAME)
    if answer == "refuse":
        Net(lost, ["refuse"])
    else:
        ark.timeout_card_writes = ark.fail_patch_silently = True
    lost.add(NAME)
    lost.note("not saved")
    _quiet_saves(lost)
    ark.timeout_card_writes = ark.fail_patch_silently = False
    _again(lost).click()
    poll(lost.page, lambda: lost.count(NAME) == had + 1)
    lost.note("Added")
    _quiet_saves(lost)
    lost.add(NAME)
    poll(lost.page, lambda: lost.count(NAME) == had + 2)
    _quiet_saves(lost)


def _foil_first(lost: Lost, normal: int) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    own = lost.rows(NAME)[0]
    own["quantity"] = normal
    cards.insert(cards.index(own), {**copy.deepcopy(own), "id": 8001, "modifier": "Foil", "quantity": 1})


@pytest.mark.parametrize("lose", [False, True], ids=["answered", "answer lost"])
@pytest.mark.parametrize("normal", [1, 2])
def test_undo_of_an_add_takes_the_copy_off_the_row_it_went_to(lost: Lost, normal: int, lose: bool) -> None:
    _foil_first(lost, normal)
    before = _whole_rows(lost)
    if lose:
        Net(lost, ["lose"])
    lost.add(NAME)
    poll(lost.page, lambda: lost.count(NAME) == normal + 2)
    _quiet_saves(lost)
    after = _whole_rows(lost)
    for label, want in (("Undo", before), ("Redo", after), ("Undo", before)):
        _undo(lost, label)
        assert _whole_rows(lost) == want, lost.said()
        _page_is_the_deck(lost)


def test_undo_adds_nothing_when_the_card_is_back_already(lost: Lost) -> None:
    keep = copy.deepcopy(lost.rows(NAME)[0])
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _quiet_saves(lost)
    lost.server.ark.decks[42]["cards"].append({**keep, "id": 8001})
    _undo(lost)
    lost.note(f"{NAME} is already back in the deck; nothing was changed.")
    assert lost.count(NAME) == 1
    _page_is_the_deck(lost)


def test_redo_of_an_add_adds_nothing_when_the_card_is_back_already(lost: Lost) -> None:
    lost.add(NAME)
    lost.note("Added")
    _undo(lost)
    _elsewhere(lost)
    _undo(lost, "Redo")
    lost.note(f"{NAME} is already back in the deck; nothing was changed.")
    assert lost.count(NAME) == 2
    _page_is_the_deck(lost)


THEIRS: dict[str, tuple[Any, dict[str, Any]]] = {
    "finish": (lambda lost: _finish(lost, NAME, "Foil"), {"modifier": "Etched"}),
    "mana value": (lambda lost: _mana(lost, 8), {"customCmc": 4}),
    "move": (lambda lost: _move(lost, NAME, "Artifact"), {"categories": ["Land"]}),
    "tag": (lambda lost: _tag(lost, "Want"), {"label": "Theirs,#ff0000"}),
    "tag color": (lambda lost: _tag(lost, "Want"), {"label": "Want,#ff0000"}),
}


def _tag(lost: Lost, name: str) -> None:
    lost.menu(NAME).get_by_role("menuitem", name="Color tag").click()
    field = lost.page.locator(".tagform input[type=text]")
    field.fill(name)
    lost.page.locator(".tagform button", has_text="Apply").click()


@pytest.mark.parametrize("by", ["Undo", "Redo"])
@pytest.mark.parametrize("what", THEIRS)
def test_undo_and_redo_leave_what_somebody_else_set(lost: Lost, what: str, by: str) -> None:
    act, theirs = THEIRS[what]
    first = _whole_rows(lost)
    act(lost)
    poll(lost.page, lambda: _whole_rows(lost) != first)
    _quiet_saves(lost)
    mine = _whole_rows(lost)
    for label, want in (("Undo", first), ("Redo", mine)):
        _undo(lost, label)
        assert _whole_rows(lost) == want, lost.said()
    if by == "Redo":
        _undo(lost)
    lost.rows(NAME)[0].update(copy.deepcopy(theirs))
    before = _whole_rows(lost)
    _undo(lost, by)
    lost.note(f"“{NAME}” was changed somewhere else; nothing was changed.")
    assert _whole_rows(lost) == before
    _page_is_the_deck(lost)


@pytest.mark.parametrize("lose", [False, True], ids=["answered", "answer lost"])
def test_undo_brings_a_row_back_beside_a_copy_that_somebody_else_added(
    both_finishes: Lost, lose: bool
) -> None:
    lost = both_finishes
    _made(lost, {}, {})
    normal, foil = _rows_there(lost)
    if lose:
        Net(lost, ["lose", "lose"])
    _pick_rows(lost, foil)
    _bulk_remove(lost, 1)
    _elsewhere(lost)
    _undo(lost)
    assert "already back" not in lost.said()
    assert [(r[0], r[2]) for r in _whole_rows(lost)] == [(1, "Foil"), (2, "Normal")], lost.said()
    _page_is_the_deck(lost)


def test_undo_of_two_cards_names_the_one_that_was_back_already(lost: Lost) -> None:
    keep = copy.deepcopy(lost.rows(NAME)[0])
    _pick_rows(lost, keep["id"])
    other = lost.card("Acidic Slime").first.get_attribute("data-rel")
    lost.page.locator(f'.deckview [data-rel="{other}"]').click()
    lost.page.locator(".bulktools button", has_text="Remove").click()
    poll(lost.page, lambda: not lost.rows(NAME) and not lost.rows("Acidic Slime"))
    _quiet_saves(lost)
    lost.server.ark.decks[42]["cards"].append({**keep, "id": 8001})
    _undo(lost)
    lost.note(f"Undone in part. {NAME} is already back in the deck, so nothing was added there.")
    assert lost.count(NAME) == 1 and lost.count("Acidic Slime") == 1
    _page_is_the_deck(lost)


@pytest.mark.parametrize("when", ["before it is sent", "while it saves"])
def test_a_link_asks_while_a_custom_card_waits_to_be_saved(lost: Lost, when: str) -> None:
    kept: list[Any] = []
    lost.page.route("**/custom_cards", kept.append)
    lost.menu(GIZMO).locator(".qtyrow .step").nth(1).click()
    if when == "while it saves":
        poll(lost.page, lambda: bool(kept))
    lost.page.evaluate("() => document.querySelector('nav a[href=\"/binder\"]').click()")
    ask = lost.page.get_by_role("dialog", name="Leave before the changes are saved?")
    ask.get_by_role("button", name="Stay").click()
    poll(lost.page, lambda: bool(kept))
    kept.pop().continue_()
    poll(lost.page, lambda: _customs(lost)[0]["quantity"] == 2)


def test_a_kept_list_keeps_the_same_card_in_both_places(lost: Lost) -> None:
    _resolved(lost)
    net = Net(lost, ["refuse"])
    _paste_list(lost, f"2 Swamp\nSideboard\n1 {NAME}\n1 Swamp", "Add 4 cards")
    lost.note("4 cards weren't added.")
    _quiet_saves(lost)
    _batch(lost).locator("button", has_text="Add 4 cards").click()
    poll(lost.page, lambda: len(net.sent) == 2)
    assert net.sent[0] == net.sent[1]
    assert "zone" not in net.sent[1][0]


@pytest.mark.parametrize("cat", ["Sideboard", "Ramp"])
def test_a_new_list_takes_nothing_from_the_one_that_failed(lost: Lost, cat: str) -> None:
    _resolved(lost)
    net = Net(lost, ["refuse"])
    box = _batch(lost)
    box.locator("textarea").fill("Sideboard\n1 Swamp" if cat == "Sideboard" else "1 Swamp")
    box.locator("button", has_text="Check the list").click()
    if cat == "Ramp":
        box.locator("select").nth(1).evaluate(
            "(s) => { s.add(new Option('Ramp', 'Ramp')); s.value = 'Ramp';"
            " s.dispatchEvent(new Event('change', { bubbles: true })); }"
        )
    box.locator("button", has_text="Add 1 card").click()
    lost.note("not saved")
    _quiet_saves(lost)
    assert net.sent[0][0]["category"] == cat
    box = _batch(lost)
    box.locator("textarea").fill("3 Swamp")
    box.locator("button", has_text="Check the list").click()
    box.locator("button", has_text="Add 3 cards").click()
    poll(lost.page, lambda: len(net.sent) == 2)
    assert net.sent[1] == [{"action": "add", "card_name": "Swamp", "quantity": 3}]


@pytest.mark.parametrize("counts", [(2, 1), (1, 1), (1, 2)])
def test_a_list_with_one_card_in_two_finishes_goes_back_and_forth(
    lost: Lost, counts: tuple[int, int]
) -> None:
    def stored() -> list[tuple[int, str]]:
        return sorted((r["quantity"], r["modifier"]) for r in lost.rows("Swamp"))

    _resolved(lost)
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows("Swamp")]
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    normal, foil = counts
    text = f"{normal} Swamp (M21) 267\n{foil} Swamp (M21) 267 *F*"
    _paste_list(lost, text, f"Add {normal + foil} cards")
    poll(lost.page, lambda: len(lost.rows("Swamp")) == 2)
    full = stored()
    for _ in range(3):
        _undo(lost)
        assert stored() == [], lost.said()
        _undo(lost, "Redo")
        assert stored() == full, lost.said()


SENT_BEFORE = "These lines were sent to the deck before, so some may be in it already."


def test_a_long_list_left_halfway_keeps_only_the_lines_not_saved(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME, "Sol Ring"]))
    before = lost.count("Swamp")
    net = Net(lost, ["ok", "hold"])
    _paste_list(lost, "1 Swamp", "Add 42 cards")
    net.wait()
    assert lost.count("Swamp") == before + 40
    lost.page.unroute("**/scan/api/resolve")
    _resolved(lost)
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    box = _batch(lost)
    box.locator("button", has_text="Add 2 cards").wait_for()
    assert box.locator("textarea").input_value() == f"1 {NAME}\n1 Sol Ring\n"
    box.get_by_text(SENT_BEFORE).wait_for()


KEPT = "() => sessionStorage.getItem('mtg-paste-42')"
KEPT_SENT = "() => sessionStorage.getItem('mtg-paste-42-sent')"


def test_lines_typed_while_a_long_list_is_saved_stay_alone(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME, "Sol Ring"]))
    net = Net(lost, ["hold", "hold"])
    _paste_list(lost, "1 Swamp", "Add 42 cards")
    net.wait()
    area = _batch(lost).locator("textarea")
    assert area.input_value() == ""
    area.fill("3 Forest")
    assert lost.page.evaluate(KEPT) == "1 Swamp\n3 Forest"
    net.free()
    net.wait()
    assert lost.page.evaluate(KEPT) == f"1 {NAME}\n1 Sol Ring\n3 Forest"
    net.free()
    poll(lost.page, lambda: lost.page.evaluate(KEPT) == "3 Forest")
    assert lost.page.evaluate(KEPT_SENT) is None
    assert area.input_value() == "3 Forest"


@pytest.mark.parametrize("ends", ["saved", "first refused", "second refused"])
def test_a_second_list_added_while_the_first_saves_is_kept_on_its_own(lost: Lost, ends: str) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME, "Sol Ring"]))
    rings, own = lost.count("Sol Ring"), lost.count(NAME)
    order = {"saved": [], "first refused": ["ok", "refuse"], "second refused": ["refuse"]}
    net = Net(lost, ["hold", *order[ends]])
    _paste_list(lost, "1 Swamp", "Add 42 cards")
    net.wait()
    lost.page.unroute("**/scan/api/resolve")
    _resolved(lost)
    _paste_list(lost, "2 Sol Ring", "Add 2 cards")
    net.free()
    poll(lost.page, lambda: len(net.sent) == 3)
    _quiet_saves(lost)
    first, second = ends != "first refused", ends != "second refused"
    assert lost.count("Sol Ring") == rings + first + 2 * second
    assert lost.count(NAME) == own + first
    want = "" if first and second else "2 Sol Ring\n" if first else f"1 {NAME}\n1 Sol Ring\n"
    assert _batch(lost).locator("textarea").input_value() == want
    assert (lost.page.evaluate(KEPT) or "") == want
    assert lost.page.evaluate(KEPT_SENT) is None


def test_the_open_box_gets_the_lines_that_were_refused(lost: Lost) -> None:
    _resolved(lost)
    net = Net(lost, ["hold"])
    _paste_list(lost, f"2 Swamp\nSideboard\n1 {NAME}", "Add 3 cards")
    net.wait()
    area = _batch(lost).locator("textarea")
    area.fill("3 Forest")
    net.free("refuse")
    want = f"2 Swamp\nSideboard\n1 {NAME}\nDeck\n3 Forest"
    poll(lost.page, lambda: area.input_value() == want)
    assert lost.page.evaluate(KEPT) == want


def test_try_again_takes_its_lines_out_of_the_box(lost: Lost) -> None:
    _resolved(lost)
    had = lost.count("Swamp")
    net = Net(lost, ["refuse", "refuse", "ok"])
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    lost.note("not saved")
    _quiet_saves(lost)
    for sent in (2, 3):
        assert lost.page.evaluate(KEPT) == "2 Swamp\n"
        _again(lost).click()
        poll(lost.page, lambda n=sent: len(net.sent) == n)
        _quiet_saves(lost)
    assert lost.count("Swamp") == had + 2
    assert lost.page.evaluate(KEPT) is None
    assert _batch(lost).locator("textarea").input_value() == ""


@pytest.mark.parametrize("name", ["Mine", ""])
def test_undo_of_a_tag_brings_back_one_that_was_only_a_color(lost: Lost, name: str) -> None:
    lost.rows(NAME)[0]["label"] = ",#ff0000"
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    before = _whole_rows(lost)
    if name:
        _tag(lost, name)
    else:
        lost.menu(NAME).get_by_role("menuitem", name="Color tag").click()
        lost.page.locator(".tagform button", has_text="Take tag off").click()
    poll(lost.page, lambda: _whole_rows(lost) != before)
    _quiet_saves(lost)
    after = _whole_rows(lost)
    for label, want in (("Undo", before), ("Redo", after), ("Undo", before)):
        _undo(lost, label)
        assert _whole_rows(lost) == want, lost.said()
        _page_is_the_deck(lost)


@pytest.mark.parametrize("name", ["Buy, soon", "t" * 60, "Theirs"])
def test_undo_of_a_tag_brings_back_a_name_the_page_can_not_give(lost: Lost, name: str) -> None:
    lost.rows(NAME)[0]["label"] = name + ",#ff0000"
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    before = _whole_rows(lost)
    _tag(lost, "Mine")
    poll(lost.page, lambda: _whole_rows(lost) != before)
    _quiet_saves(lost)
    _undo(lost)
    assert _whole_rows(lost) == before, lost.said()


@pytest.mark.parametrize("answer", ["Don't save", "Save anyway"])
def test_a_note_written_after_the_page_was_loaded_is_asked_about(lost: Lost, answer: str) -> None:
    before = lost.count("Sol Ring")
    lost.rows("Sol Ring")[0]["notes"] = "from the trade"
    lost.server.app.state.gateway.decks._forget_page_decks()
    assert not lost.card("Sol Ring").first.get_attribute("data-notes")
    lost.menu("Sol Ring").get_by_role("menuitem", name="Remove from deck").click()
    ask = lost.page.get_by_role("dialog").filter(has_text="“Sol Ring” has a card note on Archidekt.")
    expect(ask).to_contain_text("Undo doesn't bring a note back")
    ask.get_by_role("button", name=answer).click()
    _quiet_saves(lost)
    if answer == "Don't save":
        assert lost.count("Sol Ring") == before and lost.rows("Sol Ring")[0]["notes"] == "from the trade"
    else:
        poll(lost.page, lambda: lost.count("Sol Ring") < before)


def test_a_refused_list_is_not_called_sent_before(lost: Lost) -> None:
    _resolved(lost)
    Net(lost, ["refuse"])
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    lost.note("not saved")
    _quiet_saves(lost)
    box = _batch(lost)
    box.locator("button", has_text="Add 2 cards").wait_for()
    assert box.get_by_text(SENT_BEFORE).count() == 0


def test_undo_brings_back_a_row_beside_a_like_one_with_another_count(both_finishes: Lost) -> None:
    lost = both_finishes
    _made(lost, {}, {"quantity": 4, "modifier": "Foil"})
    foil = _rows_there(lost)[1]
    own = copy.deepcopy(lost.rows(NAME)[1])
    _pick_rows(lost, foil)
    _bulk_remove(lost, 1)
    lost.server.ark.decks[42]["cards"].append({**own, "id": 8001, "quantity": 1})
    _undo(lost)
    assert [(r[0], r[2]) for r in _whole_rows(lost)] == [(1, "Foil"), (1, "Normal"), (4, "Foil")], lost.said()
    _page_is_the_deck(lost)


@pytest.mark.parametrize("ends", ["ok", "refuse", "lose"])
@pytest.mark.parametrize("behind", ["another list", "another card"])
def test_a_list_that_waits_for_its_second_try_is_not_in_the_box(lost: Lost, behind: str, ends: str) -> None:
    _resolved(lost)
    rings, swamps = lost.count("Sol Ring"), lost.count("Swamp")
    lists = behind == "another list"
    net = Net(lost, ["hold", "refuse", "hold", ends] if lists else ["refuse", "hold", ends])
    if lists:
        _paste_list(lost, "2 Swamp", "Add 2 cards")
        net.wait()
    _paste_list(lost, "3 Sol Ring", "Add 3 cards")
    if lists:
        net.free("refuse")
        poll(lost.page, lambda: len(net.sent) == 2)
    lost.note("not saved")
    _quiet_saves(lost)
    area = _batch(lost).locator("textarea")
    assert area.input_value() == ("2 Swamp\n3 Sol Ring\n" if lists else "3 Sol Ring\n")
    lost.page.keyboard.press("Escape")
    if not lists:
        lost.add("Swamp")
        net.wait()
    _again(lost).click()
    net.wait()
    area = _batch(lost).locator("textarea")
    assert area.input_value() == ""
    assert "3 Sol Ring" in lost.page.evaluate(KEPT)
    net.free()
    poll(lost.page, lambda: len(net.sent) == (4 if lists else 3))
    _quiet_saves(lost)
    assert lost.count("Swamp") == swamps + (2 if lists else 1)
    assert lost.count("Sol Ring") == rings + (0 if ends == "refuse" else 3), lost.said()
    want = "3 Sol Ring\n" if ends == "refuse" else ""
    poll(lost.page, lambda: area.input_value() == want)
    assert lost.page.evaluate(KEPT_SENT) is None


@pytest.mark.parametrize("together", [False, True], ids=["one by one", "together"])
def test_one_copy_from_elsewhere_stands_for_one_of_two_rows(both_finishes: Lost, together: bool) -> None:
    lost = both_finishes
    _made(lost, {}, {"modifier": "Normal"})
    own = copy.deepcopy(lost.rows(NAME)[0])
    first, second = _rows_there(lost)
    if together:
        _pick_rows(lost, first, second)
        _bulk_remove(lost, 0)
    else:
        for left, rel in ((1, second), (0, first)):
            _pick_rows(lost, rel)
            _bulk_remove(lost, left)
    lost.server.ark.decks[42]["cards"].append({**own, "id": 8001})
    for _ in range(1 if together else 2):
        _undo(lost)
        _page_is_the_deck(lost)
    assert [r["quantity"] for r in lost.rows(NAME)] == [1, 1], lost.said()


def test_undo_beside_a_like_card_without_a_category(lost: Lost) -> None:
    own = copy.deepcopy(lost.rows(NAME)[0])
    lost.rows(NAME)[0]["categories"] = ["Artifact"]
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _quiet_saves(lost)
    lost.server.ark.decks[42]["cards"].append({**own, "id": 8001, "categories": []})
    _undo(lost)
    lost.note("Undone.")
    assert sorted(r["categories"] for r in lost.rows(NAME)) == [[], ["Artifact"]]
    _page_is_the_deck(lost)
