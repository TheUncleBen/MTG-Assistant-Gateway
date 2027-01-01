from __future__ import annotations

import re

import pytest

from mtg_gateway import binder_prices, collection, db, modes, notify, reports
from mtg_gateway.config import MANAGED_SETTINGS, Settings

from .test_fixall_g8_guide import _all, _doc, _guide

DAY = 86400
SETTINGS = Settings.__dataclass_fields__


def _text(name: str) -> str:
    return (_all(_guide()) if name == "guide" else _doc(name)).replace("**", "")


@pytest.mark.parametrize(
    ("where", "words", "owned"),
    [
        ("USING.md", r"up to ([\d,]+) rows at a time", collection.MAX_IMPORT_ROWS),
        ("USING.md", r"keeps your newest ([\d,]+) alerts", notify.KEPT_ALERTS),
        ("USING.md", r"dismissed ones for (\d+) days", db.DISMISSED_DAYS),
        ("USING.md", r"(\d+) games per report by default", SETTINGS["forge_games"].default),
        ("USING.md", r"up to (\d+) games a report", MANAGED_SETTINGS["forge_games"].hi),
        (
            "USING.md",
            r"and up to (\d+) decks and how long",
            SETTINGS["watch_max_decks"].default,
        ),
        ("USING.md", r"open it at least every (\d+) days", binder_prices.PRICED_FOR_DAYS),
        ("OPERATIONS.md", r"usage counters for (\d+) days", db.METRICS_RETENTION_SECONDS // DAY),
        ("OPERATIONS.md", r"remembered deck covers for (\d+) days", db.DECK_COVER_RETENTION_SECONDS // DAY),
        ("OPERATIONS.md", r"go (\d+) days after they were made", db.CLOSED_PROPOSAL_RETENTION_SECONDS // DAY),
        ("OPERATIONS.md", r"your binder: at most (\d+) card rows", modes.DEFAULT_MAX_ROWS),
        ("OPERATIONS.md", r"adding more than (\d+) cards from a card package", modes.PACKAGE_LOW_CARDS),
        ("OPERATIONS.md", r"Decks one member may watch \((\d+)\)", SETTINGS["watch_max_decks"].default),
        ("OPERATIONS.md", r"Days of prices kept \(default (\d+)\)", db.PRICE_RETENTION_DAYS),
        ("USING.md", r"solo test \((\d+) games", reports.DEFAULT_GAMES),
        ("guide", r"the solo test \((\d+) games", reports.DEFAULT_GAMES),
        ("guide", r"open it at least every (\d+) days", binder_prices.PRICED_FOR_DAYS),
    ],
)
def test_a_number_in_the_texts_is_the_number_in_the_code(where: str, words: str, owned: float) -> None:
    said = {int(n.replace(",", "")) for n in re.findall(words, _text(where))}
    assert said == {owned}, (where, words)
