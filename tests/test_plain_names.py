from __future__ import annotations

import json
import re
from pathlib import Path

from mtg_gateway import cardquery, collection, deck_stats, pages, recheck
from mtg_gateway.archidekt import FORMAT_IDS, FORMAT_NAMES, format_label, list_row, parse_deck, printed_types
from mtg_gateway.decks import row_line

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(COLLECTION)
SAMPLE = Path(__file__).parent / "fixtures" / "live" / "archidekt_deck_sample.json"


def test_card_types_stand_in_the_order_they_are_printed() -> None:
    assert printed_types(["Creature", "Artifact"]) == ["Artifact", "Creature"]
    assert printed_types(["Artifact", "Enchantment"]) == ["Enchantment", "Artifact"]
    assert printed_types(["Creature", "Land"]) == ["Land", "Creature"]
    assert printed_types(["Instant", "Kindred"]) == ["Kindred", "Instant"]
    assert printed_types(["Planeswalker"]) == ["Planeswalker"]


def test_a_deck_read_from_archidekt_has_its_type_lines_as_printed() -> None:
    body = json.loads(SAMPLE.read_text())
    sent = [c["card"]["oracleCard"] for c in body["cards"]]
    assert any(o["types"][:2] == ["Creature", "Artifact"] for o in sent)
    sent[0]["faces"] = [{"name": "Front", "superTypes": ["Legendary"], "types": ["Creature", "Artifact"]}]
    deck = parse_deck(body)
    assert [c.type_line for c in deck.cards if "Creature Artifact" in c.type_line] == []
    assert any("Artifact Creature" in c.type_line for c in deck.cards)
    assert deck.cards[0].faces[0]["type_line"] == "Legendary Artifact Creature"


def test_every_list_row_and_the_statistics_name_the_format_as_the_pages_do() -> None:
    assert list_row({"id": 1, "deckFormat": FORMAT_IDS["paupercommander"]})["format_label"] == "Pauper EDH"
    assert list_row({"id": 1, "deckFormat": FORMAT_IDS["historicbrawl"]})["format_label"] == "Brawl"
    assert "format_label" not in list_row({"id": 1})
    body = json.loads(SAMPLE.read_text())
    body["deckFormat"] = FORMAT_IDS["brawl"]
    stats = deck_stats.compute(parse_deck(body))
    assert (stats["format"], stats["format_label"]) == ("brawl", "Standard Brawl")


async def test_the_assistants_answers_carry_the_formats_shown_name_beside_the_raw_word(stack: Stack) -> None:
    raw = FORMAT_NAMES[FORMAT_IDS["paupercommander"]]
    stack.ark.decks[42]["deckFormat"] = FORMAT_IDS["paupercommander"]
    token = await linked_user(stack)
    deck = structured(await call(stack.h, token, "get_deck", {"deck_ref": "42"}))
    mine = structured(await call(stack.h, token, "list_my_decks"))["decks"]
    stats = structured(await call(stack.h, token, "deck_stats", {"deck_ref": "42"}))["stats"]
    pair = structured(await call(stack.h, token, "compare_decks", {"a": "42", "b": "42"}))
    for shown in (deck, stats, pair["a"], pair["b"]):
        assert (shown["format"], shown["format_label"]) == (raw, "Pauper EDH"), shown
    row = next(d for d in mine if str(d["id"]) == "42")
    assert (row["format_name"], row["format_label"]) == ("commander", "Commander"), row


def test_the_reasons_a_deck_is_not_legal_name_its_format_as_the_pages_do() -> None:
    raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
    raw["deckFormat"] = FORMAT_IDS["paupercommander"]
    raw["cards"] = raw["cards"][:3]
    raw["cards"][-1]["card"]["oracleCard"]["legalities"]["paupercommander"] = "not_legal"
    problems = " | ".join(deck_stats.compute(parse_deck(raw))["checks"]["problems"])
    assert "Pauper EDH wants 100" in problems and "not legal in Pauper EDH: " in problems, problems
    assert "paupercommander" not in problems
    assert deck_stats.size_problem("historicbrawl", 3) == "deck has 3 cards; Brawl wants 100"
    raw["deckFormat"] = FORMAT_IDS["brawl"]
    problems = " | ".join(deck_stats.compute(parse_deck(raw))["checks"]["problems"])
    assert "(Standard Brawl wants a creature or planeswalker there)" in problems, problems


def test_a_binder_row_has_its_card_types_as_printed() -> None:
    oracle = {"name": "Solemn Simulacrum", "types": ["Creature", "Artifact"], "subTypes": ["Golem"]}
    row = collection.row_out({"id": 5, "quantity": 1, "card": {"id": 9, "oracleCard": oracle}})
    assert "Artifact Creature — Golem" in row.values(), row


async def test_a_waiting_new_deck_names_its_format_as_the_pages_do(stack: Stack) -> None:
    token = await linked_user(stack)
    args = {"name": "Commons", "deck_format": "paupercommander", "cards": []}
    made = structured(await call(stack.h, token, "propose_new_deck", args))
    row = next(r for r in made["rows"] if r["kind"] == "new_deck")
    assert (row["format"], row["format_label"]) == ("paupercommander", "Pauper EDH"), made
    assert row_line(row) == "New Pauper EDH deck “Commons” (0 cards, private)"
    shown, _counts, _net = pages._change_rows([row], "")
    assert "Pauper EDH, 0 cards" in shown and "paupercommander" not in shown


async def test_a_waiting_change_of_the_format_names_both_as_the_pages_do(stack: Stack) -> None:
    token = await linked_user(stack)
    stack.ark.decks[42]["deckFormat"] = FORMAT_IDS["commander"]
    args = {"deck_id": "42", "details": {"deck_format": "paupercommander"}}
    made = structured(await call(stack.h, token, "propose_deck_details", args))
    row = next(r for r in made["rows"] if r.get("field") == "format")
    assert row_line(row) == "Format: Commander → Pauper EDH", made


def test_a_format_change_stored_with_archidekts_words_still_fits_the_deck() -> None:
    body = json.loads(SAMPLE.read_text())
    body["deckFormat"] = FORMAT_IDS["modern"]
    deck = parse_deck(body)

    def stored(before: str, after: str) -> dict:
        rows = [{"kind": "detail", "field": "format", "before": before, "after": after}]
        changes = {"deck_format": "paupercommander"}
        return {"kind": "details", "changes": changes, "rows": rows, "baseline_fingerprint": "older"}

    assert recheck.check(None, "user-1", stored("modern", "paupercommander"), deck) == ("updated", None)
    assert recheck.check(None, "user-1", stored("Modern", "Pauper EDH"), deck) == ("updated", None)
    state, why = recheck.check(None, "user-1", stored("legacy", "paupercommander"), deck)
    assert state == "needs_look" and why.endswith("Format: Modern → Pauper EDH")


def test_card_search_and_the_viewer_use_the_formats_usual_names() -> None:
    searched = dict(cardquery.FORMATS)
    script = (Path(cardquery.__file__).parent / "static" / "cardview.js").read_text(encoding="utf-8")
    viewed = dict(re.findall(r'"?(\w+)"?: "([^"]+)"', script.split("var FORMATS = {")[1].split("};")[0]))
    own = {"brawl", "historicbrawl", "standardbrawl"}
    for names in (searched, viewed):
        off = {k: v for k, v in names.items() if k not in own and v != format_label(k)}
        assert len(names) > 15 and not off, off
