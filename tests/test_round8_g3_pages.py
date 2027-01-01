from __future__ import annotations

import re
from dataclasses import replace

import pytest

from mtg_gateway import deckpage
from mtg_gateway.archidekt import CustomDeckCard
from mtg_gateway.deck_extras import CONTEST_WARN
from mtg_gateway.deck_stats import compare, compute, customs_not_played

from .test_deck_stats import card, deck

MAYBE = [{"name": "Maybeboard", "includedInDeck": False, "includedInPrice": False}]
SIDE = "Maybeboard / Sideboard"
GROUPINGS = ("none", "type", "mv", "color", "rarity")


def _custom(name: str = "My Dragon", quantity: int = 1, **over) -> CustomDeckCard:
    base = {"type_line": "Creature - Dragon", "categories": ["Dragons"]}
    return CustomDeckCard(relation_id=1, custom_card_id=7, name=name, quantity=quantity, **{**base, **over})


def _words(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("\u00a0", " ")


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


def _sides():
    return deck(
        [
            card(
                "Sol Ring", 1, types=["Artifact"], cmc=1.0, price=1.0, categories=["Ramp"], rarity="uncommon"
            ),
            card("Bear", 2, types=["Creature"], cmc=2.0, price=1.0, categories=["Beaters"], rarity="common"),
            card("Opt", 3, types=["Instant"], cmc=1.0, price=1.0, categories=["Maybeboard"], rarity="common"),
            card("Mox", 4, types=["Artifact"], cmc=0.0, price=1.0, categories=["Sideboard"], rarity="rare"),
        ],
        categories=MAYBE,
    )


def _heads(page: str) -> list[tuple[str, int, bool]]:
    out = []
    for head in re.findall(r"<div class='stackhead'>.*?(?=<ul|<div class='cards')", page):
        text = _words(head)
        name = re.search(r"title='([^']*)'", head)
        count = re.search(r"(\d+) cards?", text)
        assert name and count
        out.append((name[1], int(count[1]), "Not in deck" in text))
    return out


@pytest.mark.parametrize(("before", "after"), [(4, 1), (1, 4), (10, 20)])
def test_a_changed_count_is_part_of_what_was_taken_out_and_put_in(before: int, after: int) -> None:
    sm = compare({"Bolt": before, "Opt": 1, "Forest": 5}, {"Bolt": after, "Opt": 1, "Forest": 5})["summary"]
    assert sm["cut"] == max(0, before - after) and sm["added"] == max(0, after - before)
    assert sm["cut"] + sm["kept"] == sm["before_size"] - 5
    assert sm["added"] + sm["kept"] == sm["after_size"] - 5
    assert sm["cut_pct"] == round(100 * sm["cut"] / sm["before_size"])
    assert sm["added_pct"] == round(100 * sm["added"] / sm["after_size"])


def test_the_lists_of_the_comparison_add_up_to_their_tiles() -> None:
    page = _compared(
        deck([card("Slime", 4), card("Spell", 1), card("Gone", 2)]),
        deck([card("Slime", 1), card("Spell", 3), card("New", 1)]),
    )
    words = _words(page)
    assert "Taken out 5 cards" in words and "Put in 3 cards" in words
    taken = words[words.index("Taken out of “Other”") : words.index("Put into “t”")]
    put = words[words.index("Put into “t”") : words.index("Changed counts")]
    assert re.match(r"Taken out of “Other” 5 2 Gone 3 Slime", taken), taken
    assert re.match(r"Put into “t” 3 1 New 2 Spell", put), put
    assert "4→1" in words and "1→3" in words


def test_every_tile_of_the_comparison_leaves_basic_lands_aside_in_words() -> None:
    before = deck([card("Forest", 10), card("Swamp", 5), card("Bear", 1)])
    after = deck([card("Forest", 10), card("Bear", 1), card("Opt", 1)])
    words = _words(_compared(before, after))
    assert "0% of “Other”, basic lands aside" in words
    assert "8% of “t”, basic lands aside" in words
    assert "Nothing but basic lands is only in “Other”." in words
    other = _words(_compared(after, before))
    assert "Nothing but basic lands is only in this deck." in other
    same = _words(_compared(before, before))
    assert "Nothing is only in “Other”." in same and "Nothing is only in this deck." in same


def test_only_basic_lands_with_another_count_are_said_so() -> None:
    words = _words(_compared(deck([card("Forest", 10)]), deck([card("Forest", 12)])))
    assert "Only basic lands have a different count." in words and "No other card" not in words


@pytest.mark.parametrize("view", sorted(deckpage.VIEWS))
@pytest.mark.parametrize("group", GROUPINGS)
def test_side_cards_stand_apart_in_every_grouping(view: str, group: str) -> None:
    d = replace(_sides(), custom_cards=[_custom(categories=["Maybeboard"]), _custom("Mine", 2)])
    page = deckpage.cards_html(d, view=view, group=group, sort="name", q="", own=True)
    heads = _heads(page)
    assert heads[-1] == (SIDE, 8, True), heads
    assert [h[0] for h in heads].count(SIDE) == 1
    assert sum(n for _, n, out in heads if not out) == 5
    assert not any(out for _, _, out in heads[:-1])


@pytest.mark.parametrize("view", sorted(deckpage.VIEWS))
def test_both_side_categories_say_not_in_deck_when_grouped_by_category(view: str) -> None:
    page = deckpage.cards_html(_sides(), view=view, group="category", sort="name", q="", own=True)
    assert {name for name, _, out in _heads(page) if out} == {"Maybeboard", "Sideboard"}


def test_a_deck_without_side_cards_has_no_side_group() -> None:
    d = deck([card("Sol Ring", types=["Artifact"])])
    for group in GROUPINGS:
        assert SIDE not in dict(deckpage.group_cards(d, group, "name"))


@pytest.mark.parametrize("quantity", [0, 1, 3])
def test_export_and_goldfish_say_which_custom_cards_they_leave_out(quantity: int) -> None:
    d = deck([card("Bear", 2)])
    if quantity:
        d = replace(d, custom_cards=[_custom(quantity=quantity)])
    export = _words(deckpage.export_box_html(d))
    goldfish = _words(deckpage.goldfish_page_html(d))
    if not quantity:
        assert "custom card" not in export and "custom card" not in goldfish
        assert "custom_cards_left_out" not in compute(d)
        return
    said = "1 custom card is" if quantity == 1 else "3 custom cards are"
    assert f"{said} only in the .json file" in export
    assert f"2 cards {said} not played" in goldfish
    assert compute(d)["custom_cards_left_out"] == quantity
    assert customs_not_played(compute(d)) == f"{said} not played"


def test_custom_cards_outside_the_deck_are_not_called_unplayed() -> None:
    d = replace(deck([card("Bear")], categories=MAYBE), custom_cards=[_custom(categories=["Maybeboard"])])
    assert "custom card" not in _words(deckpage.goldfish_page_html(d))
    assert "custom_cards_left_out" not in compute(d)


@pytest.mark.parametrize("view", ["text", "table", "brewer"])
def test_a_custom_cards_cost_shows_in_every_row_view(view: str) -> None:
    d = deck([card("Bear")])
    row = deckpage.custom_card_row(_custom(mana_cost="{2}{R}"), deck=d, view=view)
    cost = re.search(r"<span class='mc'>(.+?)</span></span>", row)
    assert cost and "mana" in cost[1], row


def test_the_colors_of_the_costs_stand_in_the_games_order() -> None:
    d = deck([card("A", mana_cost="{G}"), card("B", mana_cost="{U}{W}"), card("C", mana_cost="{R}{B}")])
    assert list(compute(d)["color_pips"]) == ["W", "U", "B", "R", "G"]


@pytest.mark.parametrize(("costs", "total"), [((4.0, 2.0), "6"), ((0.5, 2.0), "2.5")])
def test_the_total_mana_value_has_no_empty_decimals(costs: tuple[float, float], total: str) -> None:
    d = deck([card(f"C{i}", cmc=c, types=["Creature"]) for i, c in enumerate(costs)])
    assert f"Total mana value: {total}</span>" in deckpage.stats_panel_html(d, compute(d))


def test_the_comparison_names_its_numbers_like_the_deck_page() -> None:
    words = _words(
        _compared(deck([card("A", price=1.0)]), deck([card("A", price=1.0), card("B", price=1.0)]))
    )
    assert "Different cards +1" in words and "Different cards priced +1" in words
    assert "Distinct" not in words and "Priced cards" not in words


def test_nothing_is_called_legal_in_custom() -> None:
    d = deck([card("Bear")], format_id=7)
    assert d.format == "custom"
    stats = compute(d)
    assert deckpage.legality_panel_html(d, stats) == "" and deckpage.legality_chip_html(d, stats) == ""
    bad = {"checks": {"legal_problems": ["companion Lurrus: too big"]}}
    assert "Lurrus" in deckpage.legality_panel_html(d, bad)


def test_the_export_box_does_not_say_who_makes_the_files() -> None:
    assert "browser" not in _words(deckpage.export_box_html(deck([card("Bear")])))


def test_the_contest_box_does_not_promise_two_columns() -> None:
    assert "side by side" not in CONTEST_WARN and "the old description and the new one" in CONTEST_WARN


def test_two_printings_of_one_card_are_one_priced_card() -> None:
    d = deck([card("Sol Ring", 1, price=1.5), card("Sol Ring", 1, price=2.5), card("Opt", 1, price=None)])
    stats = compute(d)
    assert (stats["priced_cards"], stats["distinct"]) == (1, 2)


@pytest.mark.parametrize(("size", "unit"), [(1, "card"), (2, "cards")])
def test_one_card_of_the_comparison_is_not_called_cards(size: int, unit: str) -> None:
    page = _words(_compared(deck([card("Opt", size)]), deck([card("Bear", size)])))
    for tile in ("Taken out", "Put in"):
        assert re.search(rf"{tile} {size} {unit}\b", page), page


def test_without_scripts_the_comment_form_gives_way_to_a_sentence() -> None:
    page = deckpage.comments_html(deck([card("Opt", 1)]))
    form = re.search(r"<form class='newcomment'[^>]*>", page)
    assert form and "method='post'" in form[0]
    assert "Posting a comment here needs scripts" in page.split("<noscript>")[-1]
