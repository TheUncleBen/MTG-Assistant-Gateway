from __future__ import annotations

import contextlib
from typing import Any

import pytest

from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decklist import flags_of, marked_category, parse_decklist
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import call, linked_user, structured
from .test_round8_g4_rows import apply, own_rows, propose, second_row, stop_after

stack_options = stack_with(COLLECTION)
BUY = {"action": "add", "name": "Sol Ring", "quantity": 1, "label": "Buy", "color": "#ff0000"}
LATER = {**BUY, "label": "Later", "color": "#00ff00"}
SET = {"action": "set_quantity", "name": "Sol Ring", "quantity": 3}


def tagged(stack: Stack) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in own_rows(stack):
        name = str(c.get("label") or "").partition(",")[0]
        out[name] = out.get(name, 0) + c["quantity"]
    return out


@pytest.mark.parametrize("sent", [1, 2])
@pytest.mark.parametrize("two_rows", [False, True])
@pytest.mark.parametrize("more", [[BUY], [BUY, LATER]], ids=["one tag", "two tags"])
@pytest.mark.parametrize("set_first", [True, False])
async def test_the_rest_ends_as_the_whole_plan(
    stack: Stack, more: list[dict[str, Any]], two_rows: bool, sent: int, set_first: bool
) -> None:
    token = await linked_user(stack)
    if two_rows:
        second_row(stack)
    want = tagged(stack)
    want[""] += 2 if not two_rows else 1
    for change in more:
        want[change["label"]] = 1
    made = await propose(
        stack, token, [SET, *more] if set_first else [*more, {**SET, "quantity": 3 + len(more)}]
    )
    usual = stop_after(stack, sent)
    stopped = False
    try:
        await apply(stack, made["proposal_id"])
    except DeckError:
        stopped = True
    stack.ark.transport.handler = usual
    if stopped:
        rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
        done = await apply(stack, rest["proposal_id"])
        assert done["state"] == "applied"
    assert tagged(stack) == want


async def test_a_set_and_a_tagged_add_count_as_two_rows(stack: Stack) -> None:
    token = await linked_user(stack)
    made = await propose(stack, token, [SET, BUY])
    (line,) = stack.h.db.get_proposal(made["proposal_id"], stack.h.idp.user["sub"])["rows"]
    assert line["deck_rows"] == 2
    assert "2 to the row" in made["diff"] and "1 to a new row" in made["diff"], made["diff"]


@pytest.mark.parametrize("combine", [False, True])
async def test_the_rest_of_an_add_stays_in_the_sideboard(stack: Stack, combine: bool) -> None:
    await linked_user(stack)
    ark, decks, sub = stack.ark, stack.gw.decks, stack.h.idp.user["sub"]
    current_client.set(BROWSER_CLIENT)
    own_rows(stack)[0]["categories"] = ["Sideboard"]
    buy = {"action": "add", "card_name": "Sol Ring", "zone": "side", "label": "Buy", "color": "#ff0000"}
    made = await decks.propose(sub, "42", [{"action": "add", "card_name": "Opt"}, buy], row_flags=True)
    usual = stop_after(stack, 1)
    with contextlib.suppress(DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    ark.transport.handler = usual
    rest = await decks.propose_rest(sub, made["proposal_id"])
    if combine:
        other = await decks.propose(sub, "42", [{"action": "add", "card_name": "Island"}], row_flags=True)
        rest = await decks.combine(sub, [rest["proposal_id"], other["proposal_id"]])
    await decks.apply(sub, rest["proposal_id"], via="browser")
    assert [c["categories"] for c in own_rows(stack)] == [["Sideboard"], ["Sideboard"]]


async def test_a_category_that_counts_is_not_renamed_to_sideboard(stack: Stack) -> None:
    await linked_user(stack)
    deck = stack.ark.decks[42]
    deck["categories"] = [
        c for c in deck["categories"] if c["name"] not in ("Sideboard", "Maybeboard", "Ramp")
    ]
    deck["categories"].append({"id": 1, "name": "Ramp", "isPremier": False, "includedInDeck": True})
    own_rows(stack)[0]["categories"] = ["Ramp"]
    with pytest.raises(DeckError):
        await stack.gw.decks.propose_categories(
            stack.h.idp.user["sub"], "42", [{"category": "Ramp", "rename_to": "Sideboard"}]
        )


@pytest.mark.parametrize("recorded", [True, False])
async def test_a_delete_says_leaves_only_when_the_cards_leave(stack: Stack, recorded: bool) -> None:
    await linked_user(stack)
    sub, deck = stack.h.idp.user["sub"], stack.ark.decks[42]
    deck["categories"] = [c for c in deck["categories"] if c["name"] not in ("Maybeboard", "Ramp")]
    deck["categories"].append({"id": 1, "name": "Ramp", "isPremier": False, "includedInDeck": True})
    if recorded:
        deck["categories"].append(
            {"id": 2, "name": "Maybeboard", "isPremier": False, "includedInDeck": False}
        )
    for c in deck["cards"]:
        if "Ramp" in (c.get("categories") or []):
            c["categories"] = ["Draw"]
    own_rows(stack)[0]["categories"] = ["Ramp", "Maybeboard"]
    before = sum(c.quantity for c in parse_deck(deck).main_cards)
    made = await stack.gw.decks.propose_categories(
        sub, "42", [{"action": "delete", "category": "Ramp", "no_category": True}]
    )
    await stack.gw.decks.apply(sub, made["proposal_id"], via="browser")
    left = before - sum(c.quantity for c in parse_deck(deck).main_cards)
    assert (left > 0) is ("leaves the deck" in made["diff"]) is recorded, made["diff"]


@pytest.mark.parametrize(
    "name", ["A {top} b", "A { top } b", "A { _top } b", "{noDeck}{ noPrice }", "{ top}"]
)
def test_a_category_name_with_a_mark_in_it_comes_back(name: str) -> None:
    assert flags_of(marked_category(name, None)) == (name, set())


def test_a_name_with_used_in_brackets_needs_no_number() -> None:
    assert [(c.quantity, c.name) for c in parse_decklist("Hazmat Suit (Used)")] == [(1, "Hazmat Suit (Used)")]


async def test_the_rest_names_each_row_and_keeps_every_copy_in_its_place(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Ramp"]
    buy = {**BUY, "categories": ["New one"]}
    made = await propose(stack, token, [SET, buy, LATER])
    usual = stop_after(stack, 1)
    with contextlib.suppress(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    await apply(stack, rest["proposal_id"])
    assert tagged(stack) == {"": 3, "Buy": 1, "Later": 1}
    assert next(c for c in own_rows(stack) if "Buy" in c["label"])["categories"] == ["New one"]


async def test_the_rest_grows_the_row_the_plan_grew(stack: Stack) -> None:
    token = await linked_user(stack)
    second_row(stack)
    own_rows(stack)[0]["categories"] = ["Ramp"]
    asked = [
        {"action": "set_quantity", "name": "Sol Ring", "quantity": 4},
        {"action": "add", "name": "Sol Ring", "category": "Draw"},
        {"action": "add", "name": "Opt"},
    ]
    made = await propose(stack, token, asked)
    usual = stop_after(stack, 1)
    with contextlib.suppress(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    await apply(stack, rest["proposal_id"])
    assert sum(c["quantity"] for c in own_rows(stack)) == 5
