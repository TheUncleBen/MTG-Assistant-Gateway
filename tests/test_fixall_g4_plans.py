from __future__ import annotations

import copy
from typing import Any

import pytest

from mtg_gateway.archidekt import format_label, parse_deck
from mtg_gateway.decks import DeckError, restore_rows

from .conftest import Stack
from .fake_archidekt import FakeArchidekt
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import call, linked_user, structured
from .track_a_helpers import apply_any

SUB = "user-1"
AESI = "Aesi, Tyrant of Gyre Strait"


def _rows(ark: FakeArchidekt, name: str) -> list[dict[str, Any]]:
    return [c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]


def _twin(ark: FakeArchidekt, name: str, **own: Any) -> dict[str, Any]:
    ark.next_rel_id += 1
    row = {**copy.deepcopy(_rows(ark, name)[0]), "id": ark.next_rel_id, **own}
    ark.decks[42]["cards"].append(row)
    return row


def _category(ark: FakeArchidekt, name: str, counts: bool = True) -> None:
    ark.decks[42]["categories"].append(
        {"name": name, "isPremier": False, "includedInDeck": counts, "includedInPrice": counts}
    )


def _made(stack: Stack, finishes: dict[tuple[str, str], list[str]]) -> None:
    async def collection(ids: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[Any]]:
        keys = [(i.get("set"), i.get("collector_number")) for i in ids]
        return [
            {"set": s, "collector_number": n, "name": "x", "finishes": finishes[(s, n)]}
            for s, n in keys
            if (s, n) in finishes
        ], []

    stack.gw.decks.card_collection = collection


async def _plan(stack: Stack, token: str, changes: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    args = {"deck_id": "42", "changes": changes, **more}
    return structured(await call(stack.h, token, "propose_deck_changes", args))


def _change(action: str, name: str, **more: Any) -> dict[str, Any]:
    return {"action": action, "card_name": name, **more}


@pytest.mark.parametrize("field", ["categories", "modifier", "label"])
def test_a_restore_of_more_than_75_rows_writes_each_row_once(field: str) -> None:
    body = FakeArchidekt().decks[42]
    body["cards"] += [
        {**copy.deepcopy(c), "id": 5000 + i, "card": {**copy.deepcopy(c["card"]), "id": 60000 + i}}
        for i, c in enumerate(body["cards"])
    ]
    now = copy.deepcopy(body)
    for c in now["cards"]:
        c[field] = {"categories": ["Moved"], "modifier": "Etched", "label": "Lend,#112233"}[field]
    assert len(now["cards"]) == 144
    payload, _lines = restore_rows(parse_deck(body), parse_deck(now))
    assert len(payload) == 144
    assert len({e["deckRelationId"] for e in payload}) == 144


async def test_a_deck_restored_after_every_card_moved_is_not_refused(stack: Stack) -> None:
    ark = stack.ark
    deck = ark.decks[42]
    deck["cards"] += [
        {**copy.deepcopy(c), "id": 5000 + i, "modifier": "Etched"} for i, c in enumerate(deck["cards"][:20])
    ]
    await linked_user(stack)
    before = copy.deepcopy(deck["cards"])
    decks = stack.gw.decks
    p = await decks.propose(SUB, "42", [_change("set_quantity", "Forest", quantity=14)])
    done = await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    for c in deck["cards"]:
        c["categories"] = ["Moved"]
    ark.bump(42)
    back = await decks.propose_restore(SUB, done["result"]["snapshot_id"])
    await decks.apply(SUB, back["proposal_id"], via="browser", version=1)

    def shape(cards: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        return sorted(
            (c["card"]["id"], c["quantity"], c["modifier"], str(c["categories"] or [])) for c in cards
        )

    assert shape(deck["cards"]) == shape(before)


def test_each_format_of_archidekt_has_a_name_of_its_own() -> None:
    from mtg_gateway.archidekt import FORMAT_NAMES, format_id_label

    names = [format_id_label(i) for i in FORMAT_NAMES]
    assert len(names) == len(set(names))
    assert format_id_label(15) == "Pioneer"
    assert format_id_label(19) == "Pioneer (Prev. Explorer)"
    assert format_id_label(3) == format_label("commander")


@pytest.mark.parametrize("change", ["set_label", "add"])
async def test_a_tag_without_a_color_keeps_its_own_color_in_a_joined_change(
    stack: Stack, change: str
) -> None:
    token = await linked_user(stack)
    stack.ark.account.tags["alice"] = [{"id": 5, "name": "Buy", "color": "#ff0000"}]
    first = await _plan(stack, token, [_change("set_label", "Forest", label="Buy")])
    name = "Sol Ring" if change == "set_label" else "Swamp"
    joined = await _plan(stack, token, [_change(change, name, label="buy")])
    assert joined["added_to"] == first["proposal_id"], joined
    assert joined["diff"].count("Buy (#ff0000)") == 2, joined["diff"]
    alone = await _plan(stack, token, [_change(change, name, label="Buy")], separate=True)
    assert "Buy (#ff0000)" in alone["diff"], alone["diff"]


@pytest.mark.parametrize(
    ("moves", "then"),
    [
        (("Misc", "Misc"), ["Misc", "Kept"]),
        (("Misc", "Other"), ["Misc", "Other", "Kept"]),
        ((None, "Misc"), ["Misc", "Kept"]),
        ((None, None), ["Kept"]),
    ],
)
async def test_two_deleted_categories_that_share_a_card_both_go(
    stack: Stack, moves: tuple[str | None, str | None], then: list[str]
) -> None:
    ark = stack.ark
    await linked_user(stack)
    for n in ("Ramp", "Rocks", "Misc", "Other", "Kept"):
        _category(ark, n)
    _rows(ark, "Sol Ring")[0]["categories"] = ["Ramp", "Rocks", "Kept"]
    _rows(ark, "Forest")[0]["categories"] = ["Rocks"]
    _rows(ark, "Island")[0]["categories"] = ["Ramp"]
    changes = [
        {"action": "delete", "category": c, **({"move_cards_to": to} if to else {"no_category": True})}
        for c, to in zip(("Ramp", "Rocks"), moves, strict=True)
    ]
    decks = stack.gw.decks
    p = await decks.propose_categories(SUB, "42", changes)
    done = await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert done["state"] == "applied" and done["result"]["verified"] is True, done
    assert _rows(ark, "Sol Ring")[0]["categories"] == then
    assert (_rows(ark, "Island")[0]["categories"] or []) == [x for x in moves[:1] if x]
    assert (_rows(ark, "Forest")[0]["categories"] or []) == [x for x in moves[1:] if x]
    assert not {"Ramp", "Rocks"} & {c["name"] for c in ark.decks[42]["categories"]}


async def test_a_second_delete_into_the_commander_zone_still_counts_as_a_commander_change(
    stack: Stack,
) -> None:
    ark = stack.ark
    token = await linked_user(stack)
    for n in ("Ramp", "Rocks", "Misc"):
        _category(ark, n)
    _rows(ark, "Sol Ring")[0]["categories"] = ["Ramp", "Rocks"]
    changes = [
        {"action": "delete", "category": "Ramp", "move_cards_to": "Misc"},
        {"action": "delete", "category": "Rocks", "move_cards_to": "Commander"},
    ]
    args = {"deck_id": "42", "changes": changes}
    p = structured(await call(stack.h, token, "propose_deck_categories", args))
    assert [bool(r.get("commander")) for r in p["rows"]] == [False, True], p["rows"]


NOT_FOIL = "CMR 427 (Harmonize) is not made in Foil; it comes in Normal."


@pytest.mark.parametrize("joined", [False, True])
async def test_a_finish_the_cards_own_printing_is_not_made_in_is_named_in_the_plan(
    stack: Stack, joined: bool
) -> None:
    token = await linked_user(stack)
    _made(stack, {("cmr", "427"): ["nonfoil"], ("cmr", "472"): ["nonfoil", "foil"]})
    if joined:
        await _plan(stack, token, [_change("set_finish", "Sol Ring", finish="foil")])
    p = await _plan(stack, token, [_change("set_finish", "Harmonize", finish="foil")])
    assert p["ok"] and p.get("finish_not_made") == [NOT_FOIL], p
    assert NOT_FOIL in p["warnings"]
    (line,) = [x for x in p["diff"].splitlines() if x.startswith("Harmonize")]
    assert line == f"Harmonize: finish Normal -> Foil ({NOT_FOIL})"
    assert "added_to" in p if joined else "added_to" not in p
    fine = await _plan(stack, token, [_change("set_finish", "Sol Ring", finish="foil")], separate=True)
    assert "finish_not_made" not in fine


async def test_a_warned_finish_can_still_be_applied_and_checked_again(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    _made(stack, {("cmr", "427"): ["nonfoil"]})
    p = await _plan(stack, token, [_change("set_finish", "Harmonize", finish="foil")])
    _rows(ark, "Forest")[0]["quantity"] = 14
    ark.bump(42)
    done = await apply_any(h, token, p["proposal_id"])
    assert done["ok"] and done["state"] == "applied", done
    assert _rows(ark, "Harmonize")[0]["modifier"] == "Foil"


async def test_a_new_printing_that_lacks_the_rows_finish_is_named_in_the_plan(stack: Stack) -> None:
    token = await linked_user(stack)
    _rows(stack.ark, "Sol Ring")[0]["modifier"] = "Foil"
    _made(stack, {("sld", "1074"): ["etched"]})
    change = _change("set_printing", "Sol Ring", set_code="sld", collector_number="1074")
    p = await _plan(stack, token, [change])
    said = "SLD 1074 (Sol Ring) is not made in Foil; it comes in Etched."
    assert p.get("finish_not_made") == [said] and said in p["diff"], p


FIRST = {
    "label": _change("set_label", "Sol Ring", label="Lend", color="#112233"),
    "printing": _change("set_printing", "Sol Ring", set_code="sld", collector_number="1075"),
    "mana": _change("set_mana_value", "Sol Ring", mana_value=3),
}


@pytest.mark.parametrize("first", FIRST)
async def test_a_second_kind_of_change_to_a_card_keeps_the_first(stack: Stack, first: str) -> None:
    token = await linked_user(stack)
    one = await _plan(stack, token, [FIRST[first], _change("set_quantity", "Forest", quantity=9)])
    two = await _plan(stack, token, [_change("set_finish", "Sol Ring", finish="foil")])
    assert two["ok"] and "added_to" not in two, two
    assert "“Sol Ring”" in two["note"] and "one kind of change per proposal" in two["note"]
    kept = structured(await call(stack.h, token, "get_proposal", {"proposal_id": one["proposal_id"]}))
    assert kept["state"] == "pending" and kept["diff"] == one["diff"]
    assert two["diff"] == "Sol Ring: finish Normal -> Foil"


async def test_a_removal_and_an_add_of_one_card_both_stay(stack: Stack) -> None:
    token = await linked_user(stack)
    await _plan(stack, token, [_change("remove", "Forest", quantity=3)])
    two = await _plan(stack, token, [_change("add", "Forest", quantity=1)])
    assert two.get("added_to") and "Remove 2 Forest (15 -> 13)" in two["diff"], two


async def test_a_replaced_change_of_the_same_kind_is_named(stack: Stack) -> None:
    token = await linked_user(stack)
    await _plan(stack, token, [_change("set_label", "Sol Ring", label="Lend", color="#112233")])
    two = await _plan(stack, token, [_change("set_label", "Sol Ring", label="Sell", color="#445566")])
    assert two["added_to"] and "Lend" not in two["diff"], two
    assert "replaces the earlier change to “Sol Ring”" in two["note"], two["note"]


async def test_the_later_of_two_commander_requests_replaces_the_earlier(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _plan(stack, token, [_change("set_commander", "Fathom Mage")])
    two = await _plan(
        stack, token, [_change("set_commander", "Meloku the Clouded Mirror"), _change("add", "Opt")]
    )
    assert two["added_to"] and "Commander: " + AESI + " -> Meloku the Clouded Mirror" in two["diff"], two
    assert "“Fathom Mage” is no longer made the commander" in two["note"]
    assert "both in one call" in two["note"]
    done = await apply_any(h, token, two["proposal_id"])
    assert done["ok"], done
    leads = {
        c["card"]["oracleCard"]["name"]
        for c in ark.decks[42]["cards"]
        if "Commander" in (c["categories"] or [])
    }
    assert leads == {"Meloku the Clouded Mirror"}


async def test_two_commanders_named_in_one_call_both_lead(stack: Stack) -> None:
    token = await linked_user(stack)
    await _plan(stack, token, [_change("add", "Opt")])
    names = ("Fathom Mage", "Meloku the Clouded Mirror")
    p = await _plan(stack, token, [_change("set_commander", n) for n in names])
    assert p["added_to"] and f"-> {', '.join(names)}" in p["diff"], p


async def test_the_rest_of_a_new_commander_names_the_row_still_to_move(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    _twin(ark, AESI, categories=["Creatures"], modifier="Normal")
    p = await _plan(stack, token, [_change("set_commander", AESI)])
    assert p["ok"], p
    assert f"{AESI}: category Creatures -> Commander, Creatures" in p["diff"], p["diff"]
    done = await apply_any(h, token, p["proposal_id"])
    assert done["ok"], done
    assert [c["categories"] for c in _rows(ark, AESI)] == [["Commander"], ["Commander", "Creatures"]]


def _package(ark: FakeArchidekt, *rows: tuple[str, int, str, str, str, list[str]]) -> None:
    deck = copy.deepcopy(ark.decks[43])
    deck.update(id=44, name="Rocks", cardPackage={"id": 9, "keywords": "rocks", "budget": None})
    deck["cards"] = [
        {
            "id": 7000 + i,
            "quantity": 1,
            "categories": None,
            "modifier": finish,
            "card": {
                "id": cid,
                "collectorNumber": number,
                "edition": {"editioncode": code},
                "options": options,
                "oracleCard": {"name": name},
            },
        }
        for i, (name, cid, code, number, finish, options) in enumerate(rows)
    ]
    ark.decks[44] = deck


async def test_a_package_names_every_card_in_a_finish_archidekt_does_not_list(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    _package(
        ark,
        ("Sol Ring", 91043, "cmr", "472", "Foil", ["Normal"]),
        ("Swamp", 87176, "m21", "267", "Etched", ["Normal", "Foil"]),
        ("Opt", 9007, "xln", "65", "Normal", ["Normal"]),
    )
    ark.know_printing(9007, "Opt", "xln", "65")
    decks = stack.gw.decks
    p = await decks.propose_package(SUB, "42", "44", skip_existing=False)
    said = [
        "CMR 472 (Sol Ring) is not made in Foil; it comes in Normal.",
        "M21 267 (Swamp) is not made in Etched; it comes in Normal, Foil.",
    ]
    assert p.get("finish_not_made") == said and set(said) <= set(p["warnings"]), p.get("warnings")
    assert all(s in p["diff"] for s in said), p["diff"]
    with pytest.raises(DeckError) as no:
        await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert "Sol Ring (CMR 472) does not come in Foil" in str(no.value)
    assert "Swamp (M21 267) does not come in Etched" in str(no.value)
    assert ark.patches == []


async def test_an_add_to_the_commander_zone_counts_there(stack: Stack) -> None:
    ark = stack.ark
    _rows(ark, AESI)[0]["card"]["options"] = ["Normal", "Foil", "Etched"]
    _twin(ark, AESI, categories=["Creatures"], modifier="Normal")
    await linked_user(stack)
    decks = stack.gw.decks
    p = await decks.propose(SUB, "42", [_change("add", AESI, finish="etched", category="Commander")])
    said = "stays in the commander zone, now with 2 copies. Its other rows in the deck hold 1 copy."
    assert said in p["diff"], p["diff"]
    await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    held = sum(c["quantity"] for c in _rows(ark, AESI) if "Commander" in c["categories"])
    assert held == 2


@pytest.mark.parametrize("have", [None, "Sideboard", "Maybeboard"])
@pytest.mark.parametrize("finish", [None, "foil"])
async def test_two_adds_to_two_side_categories_each_go_to_their_own(
    stack: Stack, have: str | None, finish: str | None
) -> None:
    ark = stack.ark
    _category(ark, "Maybeboard", counts=False)
    _category(ark, "Sideboard", counts=False)
    if have:
        ark.add_side_row(42, "Arcane Signet", category=have)
    await linked_user(stack)
    decks = stack.gw.decks
    more = {"finish": finish} if finish else {}
    changes = [
        _change("add", "Arcane Signet", quantity=2, zone="side", category="Sideboard"),
        _change("add", "Arcane Signet", quantity=3, zone="side", category="Maybeboard", **more),
    ]
    p = await decks.propose(SUB, "42", changes)
    assert "in Sideboard" in p["diff"] and "in Maybeboard" in p["diff"], p["diff"]
    done = await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert done["result"]["verified"] is True, done
    held: dict[str, int] = {}
    for c in ark.decks[42]["cards"]:
        cats = c["categories"] or [""]
        if c["card"]["oracleCard"]["name"] == "Arcane Signet" and cats[0] in ("Maybeboard", "Sideboard"):
            held[cats[0]] = held.get(cats[0], 0) + c["quantity"]
    want = {"Sideboard": 2, "Maybeboard": 3}
    if have:
        want[have] += 1
    assert held == want


async def test_an_add_in_the_side_goes_to_the_category_it_names(stack: Stack) -> None:
    ark = stack.ark
    _category(ark, "Maybeboard", counts=False)
    _category(ark, "Sideboard", counts=False)
    ark.add_side_row(42, "Arcane Signet", category="Maybeboard")
    await linked_user(stack)
    decks = stack.gw.decks
    change = _change("add", "Arcane Signet", zone="side", category="Sideboard")
    p = await decks.propose(SUB, "42", [change])
    assert "in Sideboard" in p["diff"], p["diff"]
    await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert sorted(
        (c["categories"][0], c["quantity"])
        for c in _rows(ark, "Arcane Signet")
        if (c["categories"] or [""])[0] in ("Maybeboard", "Sideboard")
    ) == [("Maybeboard", 1), ("Sideboard", 1)]
