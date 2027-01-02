from __future__ import annotations

from pathlib import Path

import pytest

import mtg_gateway
from mtg_gateway.companion import stats_strip
from mtg_gateway.scan.service import parse_cards, parse_text

from .conftest import Stack
from .test_companion import NAV
from .test_round8_g9_settings import SETTINGS, cat_form, category, main_form, member, words

__all__ = ["member"]

ROOT = Path(mtg_gateway.__file__).parent
CATS = "/decks/42/categories"


async def test_a_page_with_very_many_categories_is_saved(stack: Stack, member) -> None:
    deck = stack.ark.decks[42]
    first = 9_000
    deck["categories"] += [
        {
            "id": first + n,
            "name": f"Group number {n:03d} of the deck",
            "isPremier": False,
            "includedInDeck": True,
            "includedInPrice": True,
        }
        for n in range(115)
    ]
    form = {**await cat_form(member), f"name_{first}": "Renamed group"}
    assert sum(len(k) + len(v) + 2 for k, v in form.items()) > 9_000
    r = await member.http.post(CATS, data=form, headers=NAV)
    assert r.status_code == 303, words(r.text)
    assert category(stack, "Renamed group")["id"] == first


@pytest.mark.parametrize("script", [False, True])
async def test_a_page_that_sends_too_much_is_told_so(stack: Stack, member, script: bool) -> None:
    form = {**await main_form(member), "description": "x" * 110_000}
    before = stack.ark.decks[42].get("description")
    r = await member.http.post(
        SETTINGS, data={**form, "json": "1"} if script else form, headers={} if script else NAV
    )
    assert r.status_code == 413
    said = r.json()["message"] if script else words(r.text)
    assert "This page sent more than the gateway takes at once. Nothing was saved." in said
    assert "expired" not in said and stack.ark.decks[42].get("description") == before


async def test_without_scripts_a_category_can_go_and_its_cards_stay(stack: Stack, member) -> None:
    form = await cat_form(member)
    csrf = form["csrf"]
    ramp = next(
        k.removeprefix("was_name_") for k, v in form.items() if k.startswith("was_name_") and v == "Ramp"
    )
    ask = await member.http.post(CATS, data={"csrf": csrf, "action": "delete", "delete": ramp}, headers=NAV)
    assert "“Ramp” still has 2 cards. Pick where they go." in words(ask.text)
    assert "<option value=' '>Stay, without a category</option>" in ask.text
    assert "Delete category</button>" in ask.text
    cards = sum(c["quantity"] for c in stack.ark.decks[42]["cards"])
    r = await member.http.post(
        CATS,
        data={"csrf": csrf, "action": "delete", "delete": ramp, "move_ok": "1", "move_to": " "},
        headers=NAV,
    )
    assert r.status_code == 303, words(r.text)
    deck = stack.ark.decks[42]
    assert "Ramp" not in [c["name"] for c in deck["categories"]]
    assert all("Ramp" not in (c.get("categories") or []) for c in deck["cards"])
    assert sum(c["quantity"] for c in deck["cards"]) == cards


@pytest.mark.parametrize("line", ["1 Hazmat Suit (Used)", "1 Hazmat Suit (Used) (UST) 57"])
def test_used_in_a_card_name_is_no_set_code(line: str) -> None:
    for read in (parse_text(line), parse_cards([line])):
        assert [c.name for c in read] == ["Hazmat Suit (Used)"]
        assert [c.set_code for c in read] == ["ust" if "UST" in line else ""]


def test_the_statistics_say_average_mana_value() -> None:
    said = stats_strip({"card_count": 100, "average_mana_value": 3.2})
    assert "Average mana value" in said and "Avg" not in said


def test_sentences_of_the_scan_page_use_the_straight_apostrophe() -> None:
    for name in ("scan/static/scan.js", "companion_settings.py", "static/scan.js"):
        path = ROOT / name
        if path.exists():
            assert "’" not in path.read_text(encoding="utf-8"), name
