from __future__ import annotations

import pytest

from mtg_gateway.archidekt import format_label
from mtg_gateway.decks import parse_changes

from .conftest import Stack
from .test_account_actions import _browser_apply
from .test_deck_extras import _member, _pid, _post, stack_options
from .test_packages import _new_package

__all__ = ["stack_options"]


async def test_the_cards_of_a_package_are_sent_in_one_change(stack: Stack) -> None:
    ark = stack.ark
    b, token = await _member(stack)
    try:
        text = "1 Arcane Signet\n1 Sol Ring\n1 Cultivate"
        made = await _browser_apply(
            stack.h, (await _new_package(stack, token, decklist_text=text))["proposal_id"]
        )
        before = sum(c["quantity"] for c in ark.decks[42]["cards"])
        ark.patches.clear()
        r = await _post(b, "/decks/42/package", package=str(made["result"]["deck_id"]), categories="default")
        done = await _browser_apply(stack.h, _pid(r))
        assert done["state"] == "applied", done
        assert sum(c["quantity"] for c in ark.decks[42]["cards"]) == before + 3
        assert [len(p["cards"]) for p in ark.patches] == [3]
    finally:
        await b.aclose()


async def test_a_deck_without_a_format_has_one_name_on_every_page(stack: Stack) -> None:
    stack.ark.decks[42]["deckFormat"] = None
    b, _token = await _member(stack)
    try:
        assert format_label(None) == "No format set"
        assert "No format set" in (await b.http.get("/decks/42")).text
        assert "No format set" in (await b.http.get("/decks/42/settings")).text
    finally:
        await b.aclose()


@pytest.mark.parametrize("item", [{"label": "Have", "back": True}])
def test_a_tag_without_a_color_goes_back_without_one(item: dict) -> None:
    ch = parse_changes([{"action": "set_label", "card_name": "Sol Ring", **item}], row_flags=True)[0]
    assert ch.label == "Have"
