from __future__ import annotations

import re
from typing import Any

from mtg_gateway.deck_stats import compute

from .conftest import Stack
from .test_deck_stats import card, deck
from .test_decks_and_proxy import Browser, linked_user


def test_a_sideboard_row_is_one_filed_under_sideboard_first() -> None:
    changers = [card(f"c{i}", categories=["Ramp", "Sideboard"], game_changer=True) for i in range(3)]
    assert compute(deck(changers))["bracket_estimate"]["bracket"] == 3


def _commander(name: str, **over: Any) -> Any:
    over.setdefault("supertypes", ["Legendary"])
    return card(name, categories=["Commander"], **over)


ZONE = [{"name": "Commander", "includedInDeck": True, "isPremier": True}]


def test_whtz_turns_commanders_exact_hundred_into_a_minimum() -> None:
    lead = _commander("Whtz, the Bibliophile", types=["Creature"])
    cards = [lead, card("Island", 120, types=["Land"], supertypes=["Basic"])]
    size = compute(deck(cards, categories=ZONE))["checks"]["deck_size"]
    assert size == {"actual": 121, "minimum": 100, "ok": True}


def test_an_oathbreakers_signature_spell_is_held_to_its_colors() -> None:
    breaker = _commander("Walker", types=["Planeswalker"], color_identity=["Blue"])
    spell = _commander("Bolt", types=["Instant"], supertypes=[], color_identity=["Red"])
    cards = [breaker, spell, card("Island", 58, types=["Land"], supertypes=["Basic"])]
    problems = compute(deck(cards, format_id=14, categories=ZONE))["checks"]["problems"]
    assert any("color identity" in p and "Bolt" in p for p in problems), problems


def test_archidekts_custom_format_has_no_companion_or_legality_checks() -> None:
    cards = [card("x", companion=True, legalities={"custom": "banned"})]
    assert compute(deck(cards, format_id=7))["checks"]["problems"] == []


async def test_move_and_visibility_sit_under_the_slim_bars_overflow_menu(stack: Stack) -> None:
    await linked_user(stack)
    browser = Browser(stack.h)
    await browser.login()
    page = (await browser.http.get("/decks")).text
    assert "<details class='dd bar-more'>" in page
    menu = page.split("<details class='dd bar-more'>", 1)[1].split("</details>", 1)[0]
    assert "/decks?bulk=move" in menu and "/decks?bulk=vis" in menu
    await browser.aclose()


async def test_a_refused_new_package_keeps_the_formats_and_the_unticked_private(stack: Stack) -> None:
    await linked_user(stack)
    browser = Browser(stack.h)
    await browser.login()

    def ticked(page: str, field: str) -> list[str]:
        form = page.split("<form id='npf'", 1)[1].split("</form>", 1)[0]
        boxes = re.findall(r"<input[^>]*>", form)
        named = [b for b in boxes if f"name='{field}'" in b and " checked" in b]
        return [(re.search(r"value='([^']*)'", b) or [b, "on"])[1] for b in named]

    fresh = (await browser.http.get("/decks/new-package")).text
    assert ticked(fresh, "private")
    reply = await browser.http.post(
        "/decks/new-package",
        data={
            "csrf": await browser.csrf("/decks"),
            "name": "",
            "keywords": "x",
            "format": ["commander", "pauper"],
        },
    )
    assert reply.status_code == 400
    assert sorted(ticked(reply.text, "format")) == ["commander", "pauper"]
    assert ticked(reply.text, "private") == []
    await browser.aclose()
