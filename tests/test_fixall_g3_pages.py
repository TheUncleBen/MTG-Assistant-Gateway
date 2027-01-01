from __future__ import annotations

import html
import json
import re

import pytest

from mtg_gateway import deckpage, forum_page
from mtg_gateway.archidekt import format_label
from mtg_gateway.deck_stats import compare, compute

from .test_deck_stats import card, deck


def _compared(before, after) -> str:
    return deckpage.compare_page_html(
        after,
        other=before,
        other_name="Other",
        other_ref="43",
        paste="",
        result=compare(before, after),
        precons={},
        csrf="t",
        forge_on=False,
    )


@pytest.mark.parametrize(("cost", "average"), [(4.0, "4.00"), (3.725, "3.73"), (0.5, "0.50")])
def test_the_stats_give_the_average_mana_value_two_decimals(cost: float, average: str) -> None:
    d = deck([card("Bear", cmc=cost, types=["Creature"])])
    stats = {**compute(d), "average_mana_value": cost + 0.0001}
    text = re.sub(r"<[^>]+>", " ", deckpage.stats_panel_html(d, stats))
    assert f"Average mana value: {average}" in text
    assert "Total mana value: " in text and "Mana Value" not in text


def test_the_stats_of_a_deck_without_costs_show_a_dash() -> None:
    d = deck([card("Forest", types=["Land"])])
    assert "Average mana value: –" in deckpage.stats_panel_html(d, compute(d))


def test_a_changed_basic_land_stands_once_on_the_compare_page() -> None:
    before = deck([card("Forest", 10, types=["Land"]), card("Bear", 1)])
    after = deck([card("Forest", 12, types=["Land"]), card("Bear", 2)])
    page = _compared(before, after)
    assert page.count("10→12") == 1 and page.count("1→2") == 1
    section = page[page.index("Changed counts") : page.index("Basic lands</h3>")]
    assert "Bear" in section and "Forest" not in section
    assert re.search(r"\b1\b", re.sub(r"<[^>]+>", " ", section).split("Bear")[0])


def test_a_deck_that_only_changes_basic_lands_has_no_other_changed_count() -> None:
    page = _compared(deck([card("Forest", 10)]), deck([card("Forest", 12)]))
    assert "Only basic lands have a different count." in page and page.count("10→12") == 1


@pytest.mark.parametrize("main_first", [True, False])
@pytest.mark.parametrize("which", ["deck", "other"])
def test_compare_describes_a_card_by_the_copy_that_is_in_the_deck(which: str, main_first: bool) -> None:
    maybe = [{"name": "Maybeboard", "includedInDeck": False, "includedInPrice": False}]
    both = [
        card("Sol Ring", categories=["Artifact"], types=["Artifact"], set_code="cmr"),
        card("Sol Ring", categories=["Maybeboard"], set_code="zzz"),
    ]
    rows = both if main_first else both[::-1]
    with_ring = deck(rows, categories=maybe)
    side_only = deck([card("Bear"), both[1]], categories=maybe)
    page = _compared(side_only, with_ring) if which == "deck" else _compared(with_ring, side_only)
    assert "zzz" not in page.lower() and "Artifact" in page


def test_a_new_comment_and_a_reply_share_one_form() -> None:
    d = deck([card("Bear")])
    forms = [
        html.unescape(deckpage.comments_html(d, me_name="alice")),
        html.unescape(forum_page.reply_form_html("t", "alice", "5")),
    ]
    shapes = []
    for form in forms:
        row = re.search(r"<div class='racts'>.*?</form>", form, re.S)
        assert row, form
        shapes.append(re.sub(r"\b(comment|reply)\b", "X", row.group(0)))
    assert shapes[0] == shapes[1]
    assert "Public under “alice”. An assistant's comment always waits for you to confirm." in forms[0]
    assert "class='btn btn-primary'" in forms[0]


def test_a_new_comment_without_a_known_name_says_your_archidekt_name() -> None:
    form = html.unescape(deckpage.comments_html(deck([card("Bear")])))
    assert "Public under your Archidekt name. An assistant's comment always waits" in form


def test_a_deck_tile_without_a_format_uses_the_shared_name() -> None:
    old = deckpage.format_label
    try:
        deckpage.format_label = lambda slug: old(slug) if slug else "No format named"
        tile = deckpage.deck_card_html({"id": 7, "name": "x"}, cover=None, selected=False)
    finally:
        deckpage.format_label = old
    assert "No format named" in tile
    assert format_label(None) in deckpage.deck_card_html({"id": 7}, cover=None, selected=False)


def test_the_box_that_copies_a_deck_sends_one_number_per_form() -> None:
    d = deck([card("Bear")])
    numbers = [
        re.findall(r"name='save_id' value='(\w+)'", deckpage.clone_box_html(d, "t", None)) for _ in range(2)
    ]
    assert [len(n) for n in numbers] == [1, 1] and numbers[0] != numbers[1]


def _odds_data(d) -> dict | None:
    found = re.search(
        r"<script type='application/json' id='odds-data'>(.*?)</script>",
        deckpage.stats_panel_html(d, compute(d)),
    )
    return json.loads(found.group(1)) if found else None


def _led_deck(fmt: str, *leaders: str):
    cards = [card(n, types=["Creature"], categories=["Commander"]) for n in leaders]
    cards += [
        card("Bear", types=["Creature"], categories=["Ramp"]),
        card("Forest", 97, types=["Land"], categories=["Land"]),
    ]
    d = deck(cards)
    d.format = fmt
    return d


@pytest.mark.parametrize("fmt", ["commander", "brawl", "oathbreaker", "paupercommander"])
@pytest.mark.parametrize("leaders", [("Chief",), ("Chief", "Partner")])
def test_the_odds_leave_out_the_commander_of_a_commander_deck(fmt: str, leaders: tuple[str, ...]) -> None:
    d = _led_deck(fmt, *leaders)
    odds = _odds_data(d)
    assert odds["size"] == 98
    assert "Commander" not in odds["groups"]["Categories"]
    assert odds["groups"]["Card name"] == {"Forest": 97, "Bear": 1}
    assert odds["groups"]["Types"] == {"Land": 97, "Creature": 1}
    assert "max='98'" in deckpage.stats_panel_html(d, compute(d))


def test_the_odds_of_a_deck_without_a_command_zone_count_every_card() -> None:
    odds = _odds_data(_led_deck("modern", "Chief"))
    assert odds["size"] == 99
    assert odds["groups"]["Card name"]["Chief"] == 1


def test_a_deck_of_only_a_commander_shows_no_odds() -> None:
    d = deck([card("Chief", types=["Creature"], categories=["Commander"])])
    d.format = "commander"
    assert _odds_data(d) is None
