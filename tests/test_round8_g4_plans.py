from __future__ import annotations

import copy
from typing import Any

import pytest

from mtg_gateway import modes
from mtg_gateway.decks import DeckError, merge_changes

from .conftest import COLLECTION, Stack, stack_with
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import call, linked_user, structured
from .test_round8_g4_rows import FOIL, PLAIN, TAG, apply, own_rows, propose, second_row, stop_after

stack_options = stack_with(COLLECTION)
SOL = {"action": "add", "name": "Sol Ring"}


def categories(stack: Stack) -> list[str]:
    return sorted(c["name"] for c in stack.ark.decks[42]["categories"])


async def change_categories(stack: Stack, *changes: dict[str, Any]) -> dict[str, Any]:
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_categories(sub, "42", list(changes))
    return await decks.apply(sub, made["proposal_id"], via="browser")


async def test_a_renamed_maybeboard_gets_its_name_back_three_times(stack: Stack) -> None:
    await linked_user(stack)
    await change_categories(stack, {"action": "create", "category": "Maybeboard", "not_in_deck": True})
    for _ in range(3):
        await change_categories(stack, {"category": "Maybeboard", "rename_to": "Later"})
        assert "Later" in categories(stack) and "Maybeboard" not in categories(stack)
        await change_categories(stack, {"category": "Later", "rename_to": "Maybeboard"})
        assert "Maybeboard" in categories(stack) and "Later" not in categories(stack)


async def test_undo_gives_a_renamed_maybeboard_its_name_back(stack: Stack) -> None:
    await linked_user(stack)
    sub = stack.h.idp.user["sub"]
    out = {"isPremier": False, "includedInDeck": False, "includedInPrice": False}
    stack.ark.decks[42]["categories"].append({"name": "Maybeboard", **out})
    done = await change_categories(stack, {"category": "Maybeboard", "rename_to": "Later"})
    for _ in range(3):
        done = await stack.gw.decks.undo(sub, done["snapshot_id"])
    assert "Maybeboard" in categories(stack) and "Later" not in categories(stack)


async def test_a_name_that_holds_cards_stays_taken(stack: Stack) -> None:
    await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Maybeboard"]
    held = {c["name"] for c in stack.ark.decks[42]["categories"]}
    assert "Maybeboard" not in held
    await change_categories(stack, {"action": "create", "category": "Later", "not_in_deck": True})
    with pytest.raises(DeckError, match="already has a category named “Maybeboard”"):
        await change_categories(stack, {"category": "Later", "rename_to": "Maybeboard"})


@pytest.mark.parametrize(
    "more",
    [
        {"label": "Buy", "color": "#ff0000"},
        {"set_code": "sld", "collector_number": "1075"},
        {"set_code": "sld", "collector_number": "1075", "finish": "foil"},
        {"label": "Buy", "categories": ["Brand New", "Draw"]},
    ],
)
async def test_the_plan_names_the_new_category_of_a_new_row(stack: Stack, more: dict[str, Any]) -> None:
    token = await linked_user(stack)
    wanted = more.get("categories") or ["Brand New"]
    made = await propose(stack, token, [{**SOL, "category": wanted[0], **more}])
    assert f"to a new row in {', '.join(wanted)}" in made["diff"], made["diff"]
    await apply(stack, made["proposal_id"])
    assert [c["categories"] for c in own_rows(stack)][1:] == [wanted]


async def test_the_plan_stays_short_when_the_category_is_there_already(stack: Stack) -> None:
    token = await linked_user(stack)
    there = "Ramp"
    own_rows(stack)[0]["categories"] = [there]
    made = await propose(stack, token, [{**SOL, "category": there}])
    assert "new row" not in made["diff"], made["diff"]


def test_a_later_add_replaces_an_add_that_named_another_commander() -> None:
    first = {"action": "add", "card_name": "Opt", "quantity": 1, "category": "Commander"}
    lead = {"action": "set_commander", "card_name": "Fathom Mage"}
    again = {"action": "add", "card_name": "Opt", "quantity": 2}
    merged = merge_changes([first], [lead, again])
    assert merged.changes == [lead, again] and merged.replaced == ("Opt",)
    alone = merge_changes([first], [lead])
    assert alone.changes == [{"action": "add", "card_name": "Opt", "quantity": 1}, lead]


async def test_a_finish_the_cards_printing_lacks_is_said_in_the_plan(stack: Stack) -> None:
    token = await linked_user(stack)
    made = await propose(stack, token, [{"action": "add", "name": "Harmonize", "finish": "foil"}])
    assert "does not come in Foil" in str(made.get("finish_not_made")), made
    row = own_rows(stack)[0]
    row["card"].update(id=124027, collectorNumber="1075")
    row["card"]["edition"]["editioncode"] = "sld"
    fine = await propose(stack, token, [{**SOL, "finish": "foil"}], separate=True)
    assert "finish_not_made" not in fine, fine


async def test_a_second_category_is_not_dropped_as_no_change(stack: Stack) -> None:
    token = await linked_user(stack)
    row = own_rows(stack)[0]
    row["categories"] = ["Ramp"]
    swap = [{"action": "remove", "name": "Sol Ring"}, {**SOL, "categories": ["Ramp", "Draw"]}]
    made = await propose(stack, token, swap)
    assert "Ramp -> Ramp, Draw" in made["diff"], made
    await apply(stack, made["proposal_id"])
    assert [c["categories"] for c in own_rows(stack)] == [["Ramp", "Draw"]]


async def test_a_change_of_two_rows_counts_as_two(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    second_row(stack)
    for change in (
        {"action": "set_label", "name": "Sol Ring", "label": "Buy"},
        {"action": "set_category", "name": "Sol Ring", "category": "Rocks"},
        {"action": "remove", "name": "Sol Ring"},
    ):
        made = await propose(stack, token, [change], separate=True)
        level, why = modes.risk_of("edit", made["rows"], max_rows=1)
        assert (level, why) == ("high", "changes 2 rows, more than the 1 a low-risk edit may have"), change
        assert "changes 2 rows" in str(modes.auto_waits("edit", made["rows"], big_rows=1))
    tagged = await propose(
        stack, token, [{"action": "set_label", "name": "Sol Ring", "label": "Buy"}], separate=True
    )
    done = await call(stack.h, token, "apply_proposal", {"proposal_id": tagged["proposal_id"]})
    assert structured(done).get("state") == "applied", done
    assert stack.h.db.assistant_applied_rows(stack.h.idp.user["sub"], "42", 0) == 2


async def test_a_tag_change_that_does_nothing_is_named_beside_an_add(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["label"] = "Mine,#0000ff"
    tag = {"action": "set_label", "name": "Sol Ring", "label": "Mine"}
    made = await propose(stack, token, [tag, {**SOL, "zone": "side"}])
    assert made["unchanged"] == [{"action": "set_label", "name": "Sol Ring"}], made
    assert "its set_label changes nothing" in str(made["warnings"])


async def test_an_assistants_tag_takes_the_decks_spelling(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["label"] = "Buy,#ff0000"
    for change in ({"action": "set_label", "name": "Forest"}, {"action": "add", "name": "Opt"}):
        made = await propose(stack, token, [{**change, "label": "buy"}], separate=True)
        await apply(stack, made["proposal_id"])
    labels = {c.get("label") for c in stack.ark.decks[42]["cards"] if c.get("label")}
    assert {x for x in labels if "buy" in x.casefold()} == {"Buy,#ff0000"}


async def test_a_finish_is_called_normal(stack: Stack) -> None:
    await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    row = own_rows(stack)[0]
    row["modifier"] = "Foil"
    row["card"].update(options=["Foil"])
    made = await decks.propose(
        sub, "42", [{"action": "set_finish", "card_name": "Sol Ring", "finish": "normal"}]
    )
    assert "is not made in Normal; it comes in Foil." in str(made["finish_not_made"]), made
    assert "nonfoil" not in str(made)


async def test_a_package_names_what_it_leaves_out(stack: Stack) -> None:
    await linked_user(stack)
    decks, sub, ark = stack.gw.decks, stack.h.idp.user["sub"], stack.ark
    deck = ark.decks[42]
    parcel = copy.deepcopy(deck)
    pool = [c for c in parcel["cards"] if (c.get("categories") or [""])[0] != "Commander"][:3]
    for i, (card, name) in enumerate(zip(pool, ("Opt", "Duress", "Shock"), strict=True)):
        card["id"] = 70000 + i
        card["card"]["oracleCard"]["name"] = name
        card["card"]["oracleCard"]["superTypes"] = []
    many, maybe, side = pool
    many["quantity"], maybe["categories"], side["categories"] = 3, ["Maybeboard"], ["Sideboard"]
    out = {"isPremier": False, "includedInDeck": False, "includedInPrice": False}
    parcel.update(
        id=777,
        name="Parcel",
        cards=pool,
        cardPackage={"id": 9, "keywords": "x", "budget": None, "intendedFormats": [], "importCount": 0},
        categories=[{"id": 5 + i, "name": n, **out} for i, n in enumerate(("Maybeboard", "Sideboard"))],
    )
    ark.decks[777] = parcel
    made = await decks.propose_package(sub, "42", "777", skip_outside_identity=False, singleton=True)
    said = made["diff"]
    assert "left out, outside the package's deck: Duress, Shock" in said, said
    assert "left out, one copy of each card: 2 of Opt" in said, said


async def test_the_rest_says_which_copies_get_a_row_of_their_own(stack: Stack) -> None:
    token = await linked_user(stack)
    cards = stack.ark.decks[42]["cards"]
    cards[:] = [c for c in cards if c["card"]["oracleCard"]["name"] != "Sol Ring"]
    made = await propose(stack, token, [TAG, FOIL, PLAIN])
    usual = stop_after(stack, 1)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    line = next(x for x in rest["diff"].splitlines() if "Sol Ring" in x)
    assert "(1 -> 3)" in line and "2 to a new row" in line, rest["diff"]


async def test_the_assistant_hears_which_input_is_missing(stack: Stack) -> None:
    token = await linked_user(stack)
    said = await call(stack.h, token, "list_snapshots", {"archidekt": True})
    assert "with archidekt=true" in str(structured(said)), said
