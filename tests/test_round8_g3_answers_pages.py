from __future__ import annotations

import html
import re

from mtg_gateway import deckpage
from mtg_gateway.deck_extras import delist_box_html, lock_box_html, withdraw_box_html
from mtg_gateway.deck_stats import compute

from .test_deck_stats import card, deck
from .test_round8_g3_pages import _compared, _words


def _deck(names: dict[str, int], **over):
    return deck([card(n, q, types=["Creature"], cmc=1.0, price=1.0) for n, q in names.items()], **over)


def _banner(d) -> str:
    return deckpage.banner_html(d, None, own=True, csrf="t", writes_enabled=True)


def test_the_library_leaves_the_commander_out_in_every_format() -> None:
    cards = [
        card("Chief", 1, types=["Creature"], cmc=3.0, price=1.0, categories=["Commander"]),
        card("Bear", 2, types=["Creature"], cmc=2.0, price=1.0),
    ]
    for form in (None, 2, 3):
        d = deck(cards, format_id=form)
        assert [c.name for c in deckpage._library_cards(d)] == ["Bear"], form


def test_a_deck_without_a_format_says_so_quietly_on_the_banner() -> None:
    def fmt(form: int | None) -> str:
        page = _banner(_deck({"Bear": 1}, format_id=form))
        return re.search(r"<span class='(fmt[^']*)'>", page)[1]

    assert fmt(None) == "fmt unset" and fmt(3) == "fmt"
    assert ".banner .rows .fmt:not(.unset)" in deckpage.DECK_CSS


def test_one_long_list_of_a_comparison_has_the_width_for_itself() -> None:
    one = _compared(_deck({"Forest": 3}), _deck({"Forest": 3, "Bear": 1, "Opt": 1}))
    assert "class='cmp-cols one'" in one and one.count("cmp-col cmp-long") == 1
    two = _compared(_deck({"Forest": 3, "Mox": 1}), _deck({"Forest": 3, "Bear": 1}))
    assert "class='cmp-cols'" in two and "cmp-long" not in two


def test_the_list_of_own_decks_names_snapshots_too() -> None:
    d = _deck({"Bear": 1})
    page = deckpage.compare_picker_html(d, [{"id": "2", "name": "Other"}], [], other_ref="", folded=True)
    assert "Compare with another deck or snapshot" in _words(page)


def test_boxes_say_only_what_belongs_to_their_step() -> None:
    d = _deck({"Bear": 1})
    delist = _words(delist_box_html(d, "t"))
    assert "is public on Archidekt under your name." in delist and "can draft it" not in delist
    leave = _words(withdraw_box_html(d, "t"))
    first, field, rest = (leave.index(w) for w in ("Your entry leaves", "Contest", "You can enter again"))
    assert first < leave.index("Contest", first) < rest and field >= 0


def test_the_table_names_its_price_as_the_price_of_one_copy() -> None:
    page = deckpage.cards_html(
        _deck({"Bear": 2}), view="table", group="category", sort="name", q="", own=True
    )
    assert "Price each" in _words(page)


def test_rarities_with_the_same_count_stand_in_the_games_order() -> None:
    cards = [
        card(r, 2, types=["Creature"], cmc=1.0, price=1.0, rarity=r)
        for r in ("mythic", "rare", "uncommon", "common")
    ]
    cards.append(card("x", 5, types=["Creature"], cmc=1.0, price=1.0, rarity="rare"))
    assert list(compute(deck(cards))["rarity_counts"]) == ["rare", "common", "uncommon", "mythic"]


def test_each_export_says_what_it_leaves_out() -> None:
    page = html.unescape(_words(deckpage.export_box_html(_deck({"Bear": 1}))))
    for line in (
        "Without the companion mark, notes, own mana values and chosen back faces.",
        "Names and counts only, without the maybeboard.",
        "Plain .txt and MTGO .dek: names and counts only, without the maybeboard.",
        "Arena .txt: without categories, finishes, tags, notes, "
        "own mana values, chosen back faces and the maybeboard (a companion stays).",
        "Archidekt .txt: without the companion mark, notes, own mana values and chosen back faces.",
    ):
        assert line in page, line


def test_one_category_outside_the_templates_is_one_category() -> None:
    from mtg_gateway.deck_extras import no_template

    assert no_template(["Ramp"]) == "This card's category, “Ramp”, is not one of your category templates"
    assert no_template(["Ramp", "Draw"]).startswith("None of this card's categories (Ramp, Draw)")


def test_one_picture_has_one_meaning_in_the_menu_of_the_deck() -> None:
    d = _deck({"Bear": 1})
    page = _banner(d)
    for words, name in (("Deck stats", "stats"), ("Deck reports", "report"), ("Compare with…", "swap")):
        at = page.index(f"{deckpage.icon(name)} {words}")
        assert at > 0, words
    assert f"{deckpage.icon('layers')}Category templates" in lock_box_html(d, "t")


def test_both_withdraw_boxes_say_that_the_entry_leaves() -> None:
    from mtg_gateway import deck_extras

    assert deck_extras.WITHDRAW_TEXT.startswith(deck_extras.WITHDRAW_FIRST)
    assert "Your entry leaves the contest." in deck_extras.WITHDRAW_TEXT


def test_one_differing_card_keeps_the_whole_width() -> None:
    page = _compared(_deck({"Forest": 3}), _deck({"Forest": 3, "Bear": 1}))
    assert "class='cmp-cols one'" in page and "cmp-col cmp-long" not in page


def test_taking_a_request_off_the_board_has_one_word() -> None:
    from mtg_gateway import deck_extras
    from mtg_gateway.theme import icon

    d = _deck({"Forest": 3})
    box = deck_extras.delist_box_html(d, "t")
    assert "Take it off</button>" in box and "Delist" not in box
    asks = deck_extras.help_box_html(d, "t", None) + deck_extras.contest_box_html(d, "t")
    assert asks.count(icon("proposals")) == 2 and icon("eye") not in asks


def test_nothing_to_lock_names_the_place_without_a_second_link() -> None:
    from mtg_gateway import deck_extras

    page = deck_extras.lock_box_html(_deck({"Forest": 3}), "t", values={"card": "Forest"}, templates=[])
    assert "Make a template first on Archidekt lists, Category templates." in page
    assert page.count("/lists/templates") == 1
