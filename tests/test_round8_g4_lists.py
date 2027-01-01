from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decklist import DecklistError, parse_decklist, split_faces, to_text
from mtg_gateway.decks import BROWSER_CLIENT, category_line, current_client

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import Browser, linked_user

stack_options = stack_with(COLLECTION)


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ("1 Army of Allah (arn) 2†", ("Army of Allah", "arn", "2†", "")),
        ("1 Army of Allah (arn) 2† *F*", ("Army of Allah", "arn", "2†", "Foil")),
        ("1 Mox (sum) Φ12", ("Mox", "sum", "Φ12", "")),
        ("1 Opt (inv) 64* *F*", ("Opt", "inv", "64*", "Foil")),
        ("1 Opt (inv) *F*", ("Opt", "inv", "", "Foil")),
        ("1 Hazmat Suit (Used)", ("Hazmat Suit (Used)", "", "", "")),
        ("1 Hazmat Suit (Used) (ust) 57", ("Hazmat Suit (Used)", "ust", "57", "")),
        ("1 B.F.M. (Big Furry Monster) [Ramp]", ("B.F.M. (Big Furry Monster)", "", "", "")),
        ("2x Sol Ring (CMR)", ("Sol Ring", "cmr", "", "")),
    ],
)
def test_a_list_reads_every_number_and_name(line: str, want: tuple[str, ...]) -> None:
    (card,) = parse_decklist(line)
    assert (card.name, card.set_code, card.collector_number, card.finish) == want
    assert parse_decklist(to_text([card])) == [card]


@pytest.mark.parametrize(
    "line", ["1 Sol Ring (Commander Masters) 396", "Mana curve (avg 2.3)", "1 Opt (a) b"]
)
def test_a_line_that_is_not_a_card_is_still_named(line: str) -> None:
    with pytest.raises(DecklistError, match="could not read line"):
        parse_decklist(f"1 Forest\n{line}")


def test_the_front_face_is_found_before_a_starred_number() -> None:
    assert split_faces("1 Fire // Ice (apc) 128*") == ("1 ", "Fire // Ice", " (apc) 128*")
    assert split_faces("1 Fire // Ice (apc) 128 *F*") == ("1 ", "Fire // Ice", " (apc) 128 *F*")


async def again(stack: Stack, ext: str, key: str) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    sub, svc = stack.h.idp.user["sub"], stack.gw.decks
    current_client.set(BROWSER_CLIENT)
    b = Browser(stack.h)
    await b.login()
    text = (await b.http.get(f"/decks/42/export.{ext}")).text
    await b.aclose()
    made = await svc.propose_new_deck(sub, name="Back", deck_format="commander", **{key: text})
    done = await svc.apply(sub, made["proposal_id"], via="browser")
    return stack.ark.decks[int(done["result"]["deck_id"])], made, done


FILES = [("archidekt.txt", "decklist_text"), ("csv", "csv_text"), ("json", "json_text")]


@pytest.mark.parametrize(("ext", "key"), FILES)
@pytest.mark.parametrize("name", ["Top {top}", "Two  spaces", "Plain", "Odd {word}", "{noPrice} first"])
async def test_a_category_comes_back_from_each_file_as_it_was(
    stack: Stack, ext: str, key: str, name: str
) -> None:
    await linked_user(stack)
    deck = stack.ark.decks[42]
    deck["cards"][5]["categories"] = [name]
    own = {"id": 999, "name": name, "isPremier": False, "includedInDeck": False, "includedInPrice": False}
    deck["categories"].append(own)
    new, _made, _done = await again(stack, ext, key)
    clean = " ".join(name.split())
    (got,) = [c for c in new["categories"] if c["name"] == clean]
    assert {k: got[k] for k in own if k not in ("id", "name")} == {
        "isPremier": False,
        "includedInDeck": False,
        "includedInPrice": False,
    }
    counts = [sum(c.quantity for c in parse_deck(d).main_cards) for d in (deck, new)]
    assert counts[0] == counts[1]


@pytest.mark.parametrize(("ext", "key"), FILES)
@pytest.mark.parametrize("change", ["dagger", "brackets"])
async def test_the_gateway_reads_its_own_file_of_a_card_with_an_odd_name_or_number(
    stack: Stack, ext: str, key: str, change: str
) -> None:
    await linked_user(stack)
    cards = stack.ark.decks[42]["cards"]
    row = next(c for c in cards if c["card"]["oracleCard"]["name"] == "Harmonize")
    row["card"] = copy.deepcopy(row["card"])
    if change == "dagger":
        row["card"]["collectorNumber"] = "2†"
    else:
        row["card"]["oracleCard"]["name"] = "Hazmat Suit (Used)"
    stack.ark._known_printings = {}
    new, _made, _done = await again(stack, ext, key)
    want = (
        ("Harmonize", "2†") if change == "dagger" else ("Hazmat Suit (Used)", row["card"]["collectorNumber"])
    )
    got = {(c["card"]["oracleCard"]["name"], c["card"]["collectorNumber"]) for c in new["cards"]}
    assert want in got


async def test_a_new_deck_from_json_names_the_custom_cards_it_leaves_out(stack: Stack) -> None:
    await linked_user(stack)
    card = {"id": 5, "name": "My Dragon", "frontName": "My Dragon", "frontTypes": "Creature", "cmc": 4}
    row = {"id": 9001, "quantity": 3, "categories": None, "modifier": "Normal", "label": ",#656565"}
    stack.ark.decks[42]["customCards"] = [{**row, "card": card}]
    _new, made, done = await again(stack, "json", "json_text")
    assert "My Dragon: this custom card is left out." in made["diff"]
    assert "My Dragon" in json.dumps(done)


@pytest.mark.parametrize("text", [None, "", "[]", "{", '{"custom_cards": 5}', '{"custom_cards": [1, {}]}'])
def test_a_file_without_custom_cards_names_none(text: str | None) -> None:
    assert decks_mod.customs_named(text) == []


PLACES = {
    "Draw": ("its 1 card stays in the deck without this category", 0),
    "Maybeboard": ("its 1 card leaves the deck without this category", -1),
    "Later": ("its 1 card leaves the deck without this category", -1),
}


def deck_with_categories(stack: Stack, filed: list[list[str]]) -> dict[str, Any]:
    deck = stack.ark.decks[42]
    names = (("Ramp", True), ("Draw", True), ("Maybeboard", False), ("Later", False))
    for i, (name, on) in enumerate(names):
        deck["categories"] = [c for c in deck["categories"] if c["name"] != name]
        own = {"name": name, "isPremier": False, "includedInDeck": on, "includedInPrice": on, "id": 80001 + i}
        deck["categories"].append(own)
    for c in deck["cards"]:
        c["categories"] = [x for x in c["categories"] or [] if x != "Ramp"]
    ones = [c for c in deck["cards"] if c["quantity"] == 1 and c["categories"] != ["Commander"]]
    for c, cats in zip(ones, filed, strict=False):
        c["categories"] = cats
    return deck


@pytest.mark.parametrize(
    ("filed", "ask", "words", "moved"),
    [
        *(([["Ramp", second]], {"no_category": True}, *PLACES[second]) for second in PLACES),
        (
            [["Ramp"], ["Ramp", "Later"], ["Later", "Ramp"]],
            {"no_category": True},
            "its 3 cards lose this category; 1 stays in the deck, 1 stays out of the deck, 1 leaves the deck",
            -1,
        ),
        ([["Ramp"]], {"move_cards_to": "Later"}, "its 1 card moves to “Later” first and leaves the deck", -1),
        ([["Ramp"]], {"move_cards_to": "Draw"}, "its 1 card moves to “Draw” first", 0),
        (
            [["Ramp"], ["Draw", "Ramp"]],
            {"move_cards_to": "Later"},
            "its 2 cards move to “Later” first; 1 card leaves the deck",
            -1,
        ),
    ],
)
async def test_deleting_a_category_says_which_cards_leave_the_deck(
    stack: Stack, filed: list[list[str]], ask: dict[str, Any], words: str, moved: int
) -> None:
    await linked_user(stack)
    svc, sub = stack.gw.decks, stack.h.idp.user["sub"]
    current_client.set(BROWSER_CLIENT)
    deck = deck_with_categories(stack, filed)
    was = sum(c.quantity for c in parse_deck(deck).main_cards)
    asked = [{"action": "delete", "category": "Ramp", **ask}]
    made = await svc.propose_categories(sub, "42", asked)
    assert f"Delete category “Ramp”: {words}." in made["diff"]
    assert not moved or made["risk_reason"] == "changes which cards count in the deck"
    assert (await svc.apply(sub, made["proposal_id"], via="browser"))["state"] == "applied"
    assert sum(c.quantity for c in parse_deck(deck).main_cards) - was == moved


def test_a_stored_line_of_an_older_version_reads_as_before() -> None:
    row = {"kind": "deck_category", "name": "M", "delete": True, "cards": 2, "joins_deck": True}
    lines = [category_line({**row, **own}) for own in ({"no_category": True}, {"move_to": "X"})]
    assert lines[0].endswith("its 2 cards join the deck without this category.")
    assert lines[1].endswith("its 2 cards move to “X” first and join the deck.")
