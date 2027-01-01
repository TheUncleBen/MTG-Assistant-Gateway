from __future__ import annotations

import re

import pytest

from mtg_gateway import deckpage, forum, forum_page
from mtg_gateway.archidekt import CustomDeckCard
from mtg_gateway.deck_stats import compute

from .test_deck_stats import card, deck
from .test_fixall_g3_pages import _compared
from .test_forum_page import member

__all__ = ["member"]


def _words(markup: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", markup)).strip()


def _stats(d) -> str:
    return deckpage.stats_panel_html(d, compute(d))


def _threads(count: int, q: str = "") -> str:
    rows = [
        {"id": i, "title": f"Thread {i}", "owner": "amy", "updated_at": "", "url": "", "reply_count": 0}
        for i in range(count)
    ]
    got = {"group": "Archidekt", "section": "General", "count": count, "threads": rows}
    got |= {"order": "recent", "search": q, "page": 1, "pages": 1}
    return forum_page.threads_html(got)


@pytest.mark.parametrize(("q", "tools"), [("", False), ("signet", True)])
def test_a_section_without_threads_has_no_search(q: str, tools: bool) -> None:
    page = _threads(0, q)
    assert ("type='search'" in page) is tools
    assert "threads" in page


async def test_a_thread_read_before_the_section_list_keeps_its_trail(member) -> None:
    forum._LISTED.clear()
    forum._IN_SECTION.clear()
    assert (await member.http.get("/forum/Archidekt/General")).status_code == 200
    page = (await member.http.get("/forum/thread/700002")).text
    trail = re.search(r"<nav class='crumbs'.*?</nav>", page).group(0)
    assert re.findall(r"<a [^>]*>([^<]+)</a>", trail) == ["Forum", "Archidekt", "General"]


def test_a_pasted_deck_list_has_one_name() -> None:
    d = deck([card("Bear")])
    for page in (deckpage.compare_box_html(d), _compared(d, d)):
        assert "Paste a deck list instead" in page and "ecklist" not in _words(page)
        assert "aria-label='Paste a deck list'" in page


def test_compare_counts_read_like_the_deck_page() -> None:
    page = _words(_compared(deck([card("Bear", 2)]), deck([card("Wolf", 3)])))
    assert "2x" not in page and "3x" not in page


def test_compare_lists_the_members_decks_by_name() -> None:
    mine = [
        {"id": 1, "name": "Zoo", "updated_at": "2026-03-01"},
        {"id": 2, "name": "elves", "updated_at": "2026-01-01"},
        {"id": 3, "name": "Burn", "updated_at": "2026-02-01"},
    ]
    page = _words(deckpage.compare_mine_html("9", mine, other_ref=""))
    assert page.index("Burn") < page.index("elves") < page.index("Zoo")


def test_an_unknown_value_in_the_table_is_a_dash() -> None:
    bare = card("Mystery")
    row = deckpage.card_row(bare, deck=deck([bare]), view="table")
    assert row.count("aria-label='Not known'") == 3
    land = card("Forest", types=["Land"], cmc=0.0)
    row = deckpage.card_row(land, deck=deck([land]), view="table")
    assert "Not known" not in row


def test_a_custom_card_in_the_table_shows_its_cost_or_a_dash() -> None:
    made = [
        CustomDeckCard(1, 1, "Mine", 1, [], type_line="Creature — Bear", custom_cmc=2, mana_cost="{1}{G}"),
        CustomDeckCard(2, 2, "Plain", 1, []),
    ]
    known, bare = (deckpage.custom_card_row(c, deck=deck([card("Bear")]), view="table") for c in made)
    assert "Not known" not in known and "pip" in known
    assert bare.count("aria-label='Not known'") == 3 and deckpage.NO_PRICE in bare


def test_the_dash_of_a_type_stays_with_the_word_after_it() -> None:
    made = CustomDeckCard(1, 1, "Mine", 1, [], type_line="Creature — Bear")
    assert "Creature —\u00a0Bear" in deckpage.custom_image_card(made, deck=deck([card("Bear")]))


def test_a_category_without_a_price_says_so() -> None:
    d = deck([card("Bear", types=["Creature"]), card("Wolf", types=["Instant"], price=2.0)])
    page = deckpage.cards_html(d, view="text", group="type", sort="name", q="", own=False)
    metas = [_words(m) for m in re.findall(r"<div class='meta'>(.*?)</div>", page)]
    assert sorted(m.replace("\u00a0", " ") for m in metas) == ["1 card · $2.00", "1 card · not priced"]


def test_the_odds_read_as_one_sentence() -> None:
    page = _stats(deck([card("Bear", 40, categories=["Ramp"])]))
    form = re.search(r"<form class='oddsform'.*?</form>", page, re.S).group(0)
    say = _words(re.sub(r"<option.*?</option>|<select[^>]*>", "", form.split("class='say'")[1]))
    assert "card of each group in the first" in say and say.endswith("cards")
    assert re.search(r"<label for='odds-by'>Group by</label>", form)
    assert "having drawn" not in form


@pytest.mark.parametrize("fmt", [None, 3])
def test_a_deck_size_without_a_rule_has_no_mark(fmt: int | None) -> None:
    d = deck([card("Bear", 12)], format_id=fmt)
    page = deckpage.checks_panel_html(d, compute(d))
    line = re.search(r"<li[^>]*>(?:(?!<li).)*<b>Deck size</b>", page, re.S).group(0)
    assert ("<svg" in line) is (fmt == 3)


def test_the_identity_check_shows_mana_symbols_beside_its_words() -> None:
    lead = card(
        "Chief", categories=["Commander"], types=["Creature"], color_identity=["Blue"], colors=["Blue"]
    )
    for other in (card("Fish", mana_cost="{U}"), card("Bear", mana_cost="{G}")):
        d = deck([lead, other])
        d.format = "commander"
        line = re.search(r"<p class='ooi.*?</p>", _stats(d), re.S).group(0)
        joined = re.search(r"<span class='as-one'>(.*?)</span>(?:</span>| on )", line, re.S)
        assert joined and "color identity" in _words(joined.group(0)), line
        assert "class='pip pip-U'></i>" not in line and "mana" in joined.group(0)


def test_the_priced_tile_names_what_it_counts() -> None:
    page = _words(_stats(deck([card("Bear", 4, price=1.0), card("Wolf", 2)])))
    assert "1 of 2 Different cards priced" in page


@pytest.mark.parametrize("own", [True, False])
def test_a_deck_without_a_description_has_two_lines(own: bool) -> None:
    page = deckpage.description_html(deck([card("Bear")]), own=own)
    lines = [_words(p) for p in re.findall(r"<p class='[td]'>.*?</p>", page)]
    assert lines == [
        "No description yet",
        "Add one in Deck settings." if own else "Its owner has not written one.",
    ]


def test_a_members_own_page_does_not_repeat_the_member() -> None:
    d = {"id": 7, "name": "Elves", "owner": "Amy", "folder": "Old", "views": 5}
    tile = _words(deckpage.deck_list_html([{**d, "owner_page": True}], show_owner=True))
    assert "by" not in tile.split() and "Old" not in tile and "5 views" in tile
    other = _words(deckpage.deck_list_html([d], show_owner=True))
    assert "by" in other.split()


def test_the_goldfish_knows_which_cards_the_member_owns() -> None:
    mine = card("Bear")
    mine.owned = 2
    got = {c["name"]: c for c in deckpage.goldfish_data(deck([mine, card("Wolf")]))["library"]}
    assert got["Bear"].get("owned") is True and "owned" not in got["Wolf"]
    got = {c["name"]: c for c in deckpage.goldfish_data(deck([mine, card("Wolf")]), {"wolf": 1})["library"]}
    assert got["Wolf"].get("owned") is True and "owned" not in got["Bear"]


def test_the_test_double_counts_a_deck_as_archidekt_does() -> None:
    from .fake_archidekt import FakeArchidekt

    fake = FakeArchidekt()
    deck_ = fake.decks[42]
    before = fake._listing_row(deck_)["size"]
    row = next(c for c in deck_["cards"] if (c.get("categories") or [""])[0] != "Maybeboard")
    deck_["categories"].append({"id": 999, "name": "Aside", "includedInDeck": False})
    row["categories"] = ["Aside"]
    assert fake._listing_row(deck_)["size"] == before - row["quantity"]
    in_deck = {c["name"] for c in deck_["categories"] if c.get("includedInDeck") is not False}
    want = sum(c["quantity"] for c in deck_["cards"] if (c.get("categories") or [""])[0] in in_deck | {""})
    assert fake._listing_row(deck_)["size"] == want
