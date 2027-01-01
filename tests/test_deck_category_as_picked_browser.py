from __future__ import annotations

import contextlib
import copy
from typing import Any

import pytest

from .test_deck_saves_as_sent_browser import NAME, Net
from .test_lost_answers_browser import Lost, _list_of, _move, _quiet_saves, _step, _undo, lost
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

__all__ = ["lost"]

RING = "Sol Ring"


def _cats(lost: Lost, name: str) -> list[tuple[int, list[str]]]:
    return [(r["quantity"], r["categories"] or []) for r in lost.rows(name)]


def _ends(lost: Lost, name: str, *want: tuple[int, list[str]]) -> None:
    _quiet_saves(lost)
    with contextlib.suppress(AssertionError):
        poll(lost.page, lambda: _cats(lost, name) == list(want), timeout=6000)
    _quiet_saves(lost)
    assert _cats(lost, name) == list(want), lost.said()
    heads = lost.card(name).evaluate_all("(all) => all.map((c) => c.dataset.cat || '')")
    assert heads == [cats[0] if cats else "" for _, cats in want]


def _open(lost: Lost, **cats: list[str]) -> None:
    for name, now in cats.items():
        for row in lost.rows(name.replace("_", " ")):
            row["categories"] = list(now)
        made = lost.server.ark.decks[42]["categories"]
        for cat in now:
            if cat not in [c["name"] for c in made]:
                made.append(
                    {"name": cat, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
                )
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)


def _review(lost: Lost, names: list[str], *picks: str) -> Any:
    lost.page.route("**/scan/api/resolve", _list_of(names))
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("1 Swamp")
    box.locator("button", has_text="Check the list").click()
    for i, pick in enumerate(picks):
        box.locator(f"#batch-cat-{i}").select_option(pick)
    return box


def _add(box: Any) -> None:
    box.locator("button.primary", has_text="Add ").click()


def _rename(lost: Lost, old: str, new: str) -> None:
    kebab = lost.page.locator(f'.stack[data-group="{old}"] .stackhead .kebab')
    kebab.scroll_into_view_if_needed()
    kebab.click()
    lost.page.locator(".ctxmenu [role=menuitem]", has_text="Rename…").click()
    field = lost.page.locator("input#catname")
    field.fill(new)
    field.press("Enter")


def _named(lost: Lost, name: str) -> None:
    poll(lost.page, lambda: name in [c["name"] for c in lost.server.ark.decks[42]["categories"]])
    lost.note(f"to “{name}”")


def test_a_pasted_card_that_is_in_the_deck_goes_to_the_picked_category(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp", "Value"])
    box = _review(lost, ["Swamp", NAME, NAME], "Artifact", "Artifact", "Artifact")
    expect(box.locator("li", has_text=NAME).first).to_contain_text(
        "Already in the deck (Ramp). All its copies move to Artifact."
    )
    expect(box.locator("li", has_text="Swamp")).not_to_contain_text("Already in the deck")
    _add(box)
    lost.note("moved Cultivate to Artifact")
    lost.note("outside the commander's color identity: Swamp (B)")
    _ends(lost, NAME, (3, ["Artifact"]))
    _undo(lost)
    lost.note("Undone.")
    _ends(lost, NAME, (1, ["Ramp", "Value"]))
    _ends(lost, "Swamp")
    _undo(lost, "Redo")
    _ends(lost, NAME, (3, ["Artifact"]))
    _ends(lost, "Swamp", (1, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (1, ["Ramp", "Value"]))
    _ends(lost, "Swamp")


@pytest.mark.parametrize("at", [2, 3])
def test_an_undo_of_a_pasted_list_that_stops_partway_can_go_on(lost: Lost, at: int) -> None:
    _open(lost, Cultivate=["Ramp"])
    Net(lost, ["ok", "ok", *["ok"] * (at - 2), "refuse"])
    _add(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (2, ["Ramp"] if at == 3 else ["Artifact"]))
    lost.note("Undone in part" if at == 3 else "Undo not saved")
    _undo(lost)
    _ends(lost, NAME, (1, ["Ramp"]))


def test_undo_of_a_pasted_list_leaves_a_card_that_was_moved_elsewhere(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"], Explore=["Removal"])
    _add(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    lost.rows(NAME)[0]["categories"] = ["Removal"]
    lost.server.app.state.gateway.decks._forget_page_decks()
    _undo(lost)
    lost.note("Undone in part")
    assert _cats(lost, NAME) == [(1, ["Removal"])], lost.said()


def test_a_redo_of_a_pasted_list_that_stops_partway_says_so(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    Net(lost, ["ok", "ok", "ok", "ok", "ok", "refuse"])
    _add(_review(lost, [NAME], "Artifact"))
    _ends(lost, NAME, (2, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (1, ["Ramp"]))
    _undo(lost, "Redo")
    lost.note("Redone in part. Change to Cultivate not saved: Resting.")
    _ends(lost, NAME, (2, ["Ramp"]))
    _undo(lost)
    _ends(lost, NAME, (1, ["Ramp"]))


def test_a_move_tried_again_after_another_change_says_what_undo_takes_back(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    Net(lost, ["ok", "refuse"])
    _add(_review(lost, [NAME], "Artifact"))
    lost.note("Cultivate is added, and still in Ramp.")
    _step(lost, "Explore", 1)
    _ends(lost, "Explore", (2, []))
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Cultivate is moved to Artifact. Undo takes back only the move.")
    _undo(lost)
    _ends(lost, NAME, (2, ["Ramp"]))


def test_a_new_card_at_both_ends_of_a_long_list_keeps_both_categories(lost: Lost) -> None:
    _open(lost, Explore=["Removal"])
    box = _review(lost, ["Swamp"] + [NAME] * 40 + ["Swamp"])
    box.locator("#batch-cat-0").select_option("Artifact")
    box.locator("#batch-cat-41").select_option("Removal")
    _add(box)
    _quiet_saves(lost)
    poll(lost.page, lambda: _cats(lost, NAME) == [(41, [])])
    _quiet_saves(lost)
    assert sorted(_cats(lost, "Swamp")) == [(1, ["Artifact"]), (1, ["Removal"])], lost.said()


@pytest.mark.parametrize("answers", [["ok", "refuse"], ["lose"], ["refuse"]], ids="-".join)
def test_a_pasted_card_reaches_the_picked_category_after_a_failed_save(lost: Lost, answers: list) -> None:
    _open(lost, Cultivate=["Ramp"])
    Net(lost, list(answers))
    _add(_review(lost, ["Swamp", NAME], "Artifact", "Artifact"))
    if "refuse" in answers:
        again = lost.page.locator(".deck-toast button", has_text="Try again")
        again.wait_for()
        if len(answers) == 2:
            assert "Cultivate is added, and still in Ramp." in lost.said(), lost.said()
            assert "color identity: Swamp (B)" in lost.said(), lost.said()
        assert _cats(lost, NAME) == ([(2, ["Ramp"])] if len(answers) == 2 else [(1, ["Ramp"])])
        again.click()
    _ends(lost, NAME, (2, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (1, ["Ramp"]))
    _ends(lost, "Swamp")


def test_a_pasted_card_without_a_picked_category_joins_the_copies_in_the_deck(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    box = _review(lost, [NAME], "")
    expect(box.locator("li", has_text=NAME)).to_contain_text(
        "Already in the deck (Ramp). The copies join it there."
    )
    _add(box)
    _ends(lost, NAME, (2, ["Ramp"]))


def test_a_pasted_card_that_is_shown_in_the_picked_category_is_not_moved(lost: Lost) -> None:
    net = Net(lost, [])
    box = _review(lost, [RING], "Artifact")
    expect(box.locator("li", has_text=RING)).not_to_contain_text("Already in the deck")
    _add(box)
    _quiet_saves(lost)
    poll(lost.page, lambda: sum(n for n, _ in _cats(lost, RING)) == 3)
    _quiet_saves(lost)
    assert len(net.sent) == 1


def test_one_card_pasted_to_two_categories_is_asked_about_before_it_is_added(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    net = Net(lost, [])
    box = _review(lost, [NAME, NAME], "Artifact", "Ramp")
    _add(box)
    expect(box).to_contain_text("its copies share one category")
    assert net.sent == [] and _cats(lost, NAME) == [(1, ["Ramp"])]
    box.locator("#batch-cat-1").select_option("Artifact")
    _add(box)
    _ends(lost, NAME, (3, ["Artifact"]))


@pytest.mark.parametrize("answer", ["ok", "lose"])
def test_a_new_card_pasted_to_two_categories_stays_in_both(lost: Lost, answer: str) -> None:
    _open(lost, Explore=["Removal"])
    Net(lost, [answer])
    _add(_review(lost, ["Swamp", "Swamp"], "Artifact", "Removal"))
    _quiet_saves(lost)
    poll(lost.page, lambda: len(lost.rows("Swamp")) == 2)
    _quiet_saves(lost)
    assert sorted(_cats(lost, "Swamp")) == [(1, ["Artifact"]), (1, ["Removal"])], lost.said()


def test_a_card_moved_by_hand_while_the_list_is_added_stays_where_it_was_put(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"], Explore=["Removal"])
    net = Net(lost, ["hold"])
    _add(_review(lost, ["Swamp", NAME], "Artifact", "Artifact"))
    net.wait()
    _move(lost, NAME, "Removal")
    net.free()
    _ends(lost, NAME, (2, ["Removal"]))


def test_a_move_that_waits_for_a_save_follows_a_renamed_category(lost: Lost) -> None:
    _open(lost, Cultivate=["Removal"], Sol_Ring=["Ramp"])
    net = Net(lost, ["hold"])
    lost.remove("Explore")
    net.wait()
    _move(lost, NAME, "Ramp")
    _rename(lost, "Ramp", "Mana")
    net.free()
    _named(lost, "Mana")
    _ends(lost, NAME, (1, ["Mana"]))
    _ends(lost, RING, *[(1, ["Mana"])] * 2)


def test_undo_and_redo_after_a_rename_use_the_new_name(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp", "Value"], Sol_Ring=["Ramp"], Explore=["Artifact"])
    _move(lost, NAME, "Artifact")
    _ends(lost, NAME, (1, ["Artifact"]))
    _rename(lost, "Ramp", "Mana")
    _named(lost, "Mana")
    _ends(lost, RING, *[(1, ["Mana"])] * 2)
    _undo(lost)
    _ends(lost, NAME, (1, ["Mana", "Value"]))
    _rename(lost, "Artifact", "Rocks")
    _named(lost, "Rocks")
    _undo(lost, "Redo")
    _ends(lost, NAME, (1, ["Rocks"]))


def test_cards_that_wait_to_be_added_follow_a_renamed_category(lost: Lost) -> None:
    _open(lost, Cultivate=["Removal"], Sol_Ring=["Ramp"])
    net = Net(lost, ["hold"])
    _add(_review(lost, ["Swamp"] * 41, *["Ramp"] * 41))
    net.wait()
    _rename(lost, "Ramp", "Mana")
    net.free()
    _named(lost, "Mana")
    _quiet_saves(lost)
    poll(lost.page, lambda: sum(n for n, _ in _cats(lost, "Swamp")) == 41)
    assert {cat for _, cats in _cats(lost, "Swamp") for cat in cats} == {"Mana"}, lost.said()
    assert "Ramp" not in [c["name"] for c in lost.server.ark.decks[42]["categories"]]


def test_undo_of_a_pasted_card_tried_again_after_a_rename_uses_the_new_name(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"], Sol_Ring=["Ramp"])
    Net(lost, ["ok", "refuse"])
    _add(_review(lost, [NAME], "Artifact"))
    lost.note("Resting")
    _rename(lost, "Ramp", "Mana")
    poll(lost.page, lambda: _cats(lost, RING) == [(1, ["Mana"])] * 2)
    _quiet_saves(lost)
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    _ends(lost, NAME, (2, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (1, ["Mana"]))


def test_try_again_after_a_rename_uses_the_new_name(lost: Lost) -> None:
    _open(lost, Cultivate=["Removal"], Sol_Ring=["Ramp"])
    Net(lost, ["refuse"])
    _move(lost, NAME, "Ramp")
    lost.note("is back in")
    _rename(lost, "Ramp", "Mana")
    poll(lost.page, lambda: _cats(lost, RING) == [(1, ["Mana"])] * 2)
    _quiet_saves(lost)
    again = lost.page.locator(".deck-toast button", has_text="Try again")
    if again.count():
        again.click()
        _ends(lost, NAME, (1, ["Mana"]))
    else:
        _ends(lost, NAME, (1, ["Removal"]))
    assert "Ramp" not in [c["name"] for c in lost.server.ark.decks[42]["categories"]]


@pytest.mark.parametrize("before", [[], ["Ramp"]])
def test_undo_of_a_move_puts_back_what_the_card_had(lost: Lost, before: list[str]) -> None:
    own = copy.deepcopy(before)
    _open(lost, Cultivate=own)
    where = "(all) => all.map((c) => c.closest('.stack').dataset.group)"
    stack = lost.card(NAME).evaluate_all(where)
    _move(lost, NAME, "Artifact")
    _ends(lost, NAME, (1, ["Artifact"]))
    _undo(lost)
    _ends(lost, NAME, (1, own))
    assert lost.card(NAME).evaluate_all(where) == stack
    _undo(lost, "Redo")
    _ends(lost, NAME, (1, ["Artifact"]))
