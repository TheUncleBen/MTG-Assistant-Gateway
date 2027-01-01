from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from mtg_gateway import packages
from mtg_gateway.decks import category_line


def _card(name: str, quantity: int, *supertypes: str) -> Any:
    return SimpleNamespace(
        name=name,
        quantity=quantity,
        supertypes=list(supertypes),
        color_identity=[],
        modifier="Normal",
        set_code="",
        collector_number="",
        categories=[],
    )


def test_one_copy_of_each_leaves_basic_lands_out(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(packages, "block_of", lambda deck: {})
    deck = SimpleNamespace(id=1, format="commander", cards=[], is_commander=lambda c: False)
    package = SimpleNamespace(
        id=2,
        name="Lands",
        in_deck=lambda c: True,
        cards=[_card("Forest", 7, "Basic"), _card("Sol Ring", 2)],
    )
    _, changes, _ = packages.adds(deck, package, singleton=True)
    assert {c["card_name"]: c["quantity"] for c in changes} == {"Forest": 7, "Sol Ring": 1}


def test_a_deleted_category_does_not_say_its_cards_have_none() -> None:
    line = category_line({"name": "Ramp", "delete": True, "cards": 2, "no_category": True})
    assert line == "Delete category “Ramp”: its 2 cards stay in the deck without this category."
