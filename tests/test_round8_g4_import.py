from __future__ import annotations

from pathlib import Path

from mtg_gateway.archidekt_csv import parse_export
from mtg_gateway.decks import normalise_cards

FIXTURE = Path(__file__).parent / "fixtures" / "sample_deck.csv"


def test_a_csv_from_archidekt_gives_no_card_a_tag_named_default() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    assert text.count(",default,") > 60
    assert {c["label"] for c in normalise_cards(csv_text=text)} == {""}
    assert {c.label for c in parse_export(text)} == {""}


def test_a_tag_named_default_with_a_color_stays() -> None:
    text = "Quantity,Name,Label,Label Color\n1,Opt,Default,#FF0000\n1,Sol Ring,Keep,\n1,Island,DEFAULT,\n"
    assert [c["label"] for c in normalise_cards(csv_text=text)] == ["Default,#ff0000", "Keep,#656565", ""]
