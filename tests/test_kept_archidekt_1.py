from __future__ import annotations

import pytest

from mtg_gateway.archidekt import FORMAT_IDS, list_row, parse_deck

from .fake_archidekt import FakeArchidekt


@pytest.mark.parametrize("format_id", [FORMAT_IDS["pioneer"], 19], ids=["pioneer", "folded-explorer"])
def test_a_deck_in_archidekts_folded_explorer_format_reads_as_pioneer(format_id: int) -> None:
    body = dict(FakeArchidekt().decks[42], deckFormat=format_id)

    assert parse_deck(body).format == "pioneer"
    assert list_row(body)["format_name"] == "pioneer"
