from __future__ import annotations

import pytest

from mtg_gateway.scan.service import parse_cards, parse_text

from .conftest import Stack
from .test_companion import NAV
from .test_deck_custom_cards import _seed
from .test_deck_custom_cards_page import _in_deck
from .test_round8_g9_settings import SETTINGS, member, words

__all__ = ["member"]


@pytest.mark.parametrize("number", ["2†", "59Φ", "12★", "A-45", "7*"])
def test_the_scan_list_reads_every_collector_number(number: str) -> None:
    for read in (
        parse_text(f"1 Sol Ring (arn) {number}"),
        parse_cards([{"name": "Sol Ring", "set": "arn", "collector_number": number}]),
    ):
        assert [(c.name, c.set_code, c.collector_number) for c in read] == [("Sol Ring", "arn", number)]


def test_the_foil_mark_is_no_part_of_a_collector_number() -> None:
    (read,) = parse_text("1 Sol Ring (cmr) 12 *F*")
    assert read.collector_number == "12" and read.foil


async def test_the_question_before_a_delete_speaks_of_deleting(stack: Stack, member) -> None:
    page = (await member.http.get(SETTINGS, headers=NAV)).text
    also = [p.split("'")[0] for p in page.split("data-also='")[1:]]
    assert any("Deleting it can change" in a for a in also)
    assert not any("Changing it can change" in a for a in also)


@pytest.mark.parametrize("customs", [0, 1])
async def test_the_export_box_names_custom_cards_left_out(stack: Stack, member, customs: int) -> None:
    if customs:
        _seed(stack.ark)
        _in_deck(stack.ark, (3100, 41, "Grizzled Mentor", ["Ramp"]))
    r = await member.http.get("/decks/api/decks/42/export")
    assert r.status_code == 200, words(r.text)
    assert r.json()["custom_note"] == ("1 custom card is only in the .json file" if customs else "")
