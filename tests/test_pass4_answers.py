from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

from mtg_gateway import pages


def test_a_review_row_reads_add_or_remove_with_its_count_first():
    from mtg_gateway.decks import row_line

    rows = [
        {"kind": "add", "name": "Arcane Signet", "qty": 1},
        {"kind": "remove", "name": "Forest", "qty": 2},
        {"kind": "add", "name": "Swamp", "qty": 1, "zone": "side"},
        {"kind": "change", "name": "Sol Ring", "before": 1, "after": 2},
        {"kind": "change", "name": "Island", "before": 30, "after": 28, "zone": "side"},
        {"kind": "remove", "name": "Lurrus", "qty": 1, "companion_card": True},
        {"kind": "change", "name": "Kozilek", "before": 15, "after": 14, "companion_card": True},
        {"kind": "change", "name": "Jegantha", "before": 1, "after": 1, "companion_card": True},
        {"kind": "change", "name": "Yorion", "before": 2, "after": 2, "zone": "side"},
    ]
    for r in rows:
        out, _counts, _net = pages._change_rows([r], "")
        read = re.sub(r"<span class='sr-only'>.*?</span>", "", out).replace("</span><span", "</span> <span")
        read = " ".join(html.unescape(re.sub(r"<[^>]+>", "", read)).split())
        want = re.sub(r"\((\d+) -> (\d+)\)", r"\1 → \2", row_line(r)).replace(" -> ", " → ")
        assert read == want, out
    out, counts, net = pages._change_rows(rows, "")
    assert ">Change</span>" not in out and "+1" not in out and "-2" not in out, out
    assert counts["add"] == 2 and counts["del"] == 2 and counts["chg"] == 3 and net == -2
    from mtg_gateway.approve import rows_summary

    groups = rows_summary(rows)
    assert groups["groups"]["same"] == 2 and groups["groups"]["change"] == 3 and groups["others"] == 3
    same = {"kind": "edit", "rows": rows[-1:], "diff": ""}
    assert pages.card_summary(same) == "0 changes"
    assert pages._proposal_parts(same)[1] == [("plain", "0 changes"), ("plain", "Net 0 cards")]


def test_the_chat_card_reads_add_or_remove_for_a_count_change():
    src = (Path(pages.__file__).parent / "static/cards/proposal-card.html").read_text()
    assert 'case "change": return ["Change"' not in src
    assert 'countRow(dq > 0 ? "Add" : "Remove", Math.abs(dq), r, arrow(r.before, r.after))' in src
    assert '"+" + r.qty' not in src and '"−" + r.qty' not in src


def test_an_unpriced_tile_shows_a_big_dash_with_its_caption():
    from mtg_gateway import deckpage, theme

    tile = deckpage.est_cost_html({"priced_cards": 0}, tile=True)
    assert tile == theme.UNPRICED_TILE_HTML
    assert "<span class='unpriced-big' aria-hidden='true'>&mdash;</span>" in tile
    assert "<span class='unpriced-cap'>Not priced yet</span>" in tile
    assert "unpriced-big" not in deckpage.est_cost_html({"priced_cards": 0})


def test_the_maybeboard_heading_looks_like_every_category_with_its_not_in_deck_tag():
    from mtg_gateway import deckpage

    assert ".stackhead .title.out{" not in deckpage.DECK_CSS
    card = (Path(pages.__file__).parent / "static/cards/deck-card.html").read_text()
    assert "not in the deck" not in card
    assert card.count('el("span", "pill", "Not in deck")') == 2
    assert "text-overflow:ellipsis" not in card.split(".gh{", 1)[1].split("}", 1)[0]


def test_the_owned_dot_and_the_foil_letter_are_named_and_explained_in_the_viewer():
    from mtg_gateway import deckpage

    assert deckpage.OWNED_DOT == (
        "<span class='owned' role='img' aria-label='You own a copy' title='You own a copy'></span>"
    )
    card = type("C", (), {"modifier": "Foil"})()
    assert deckpage._finish_badge(card) == (
        "<span class='finish' role='img' aria-label='Foil' title='Foil'>"
        "<span aria-hidden='true'>F</span></span>"
    )
    assert ".owned{display:inline-block;width:max(9px,.643rem)" in deckpage.DECK_CSS
    view = (Path(pages.__file__).parent / "static/cardview.js").read_text()
    assert 'marks.push(["owned", "", "You own a copy"])' in view
    assert "side.appendChild(marksBlock(card));" in view


def test_chat_cards_fill_the_chat_width():
    cards = Path(pages.__file__).parent / "static/cards"
    base = (cards / "_base.css").read_text()
    assert "max-width:760px" not in base and ".card p{max-width:75ch}" in base
    assert "repeat(auto-fill,minmax(min(100%,120px),1fr))" in base and "aspect-ratio:5/7" in base
    assert ".card{max-width:720px}" not in (cards / "proposal-card.html").read_text()


def test_the_watchlist_shows_its_pictures_with_the_name_as_text():
    from mtg_gateway import watchlist_page

    wl = Path(watchlist_page.__file__).read_text()
    assert ".watch-page .w-t .tr > .thumb{display:none}" not in wl


def test_a_deck_tiles_folder_line_shows_in_full():
    import re

    from mtg_gateway import deckpage

    rule = re.search(r"ul\.decklist \.info \.fmt,ul\.decklist \.info \.sub\{[^}]*\}", deckpage.DECK_CSS)
    assert rule and "nowrap" not in rule.group(0) and "ellipsis" not in rule.group(0), rule


def test_tick_boxes_and_switches_stand_out_at_three_to_one():
    from mtg_gateway import theme

    cards = Path(pages.__file__).parent / "static/cards"
    base = (cards / "_base.css").read_text()
    assert ".check{appearance:none;" in base and "border:2px solid var(--muted)" in base
    assert "accent-color:var(--btn-bg)" not in base
    assert 'tk.setAttribute("class", "tick")' in (cards / "picker-card.html").read_text()
    assert "background:var(--control-border);position:relative;" in theme.CSS
    assert ".switch input:checked + .track{background:var(--orange-ctl)}" in theme.CSS
    assert "add('ctl-contrast'" in (Path(__file__).parent / "ui_matrix.py").read_text()


def test_a_change_list_written_before_rows_reads_add_or_remove_too():
    html_rows, counts, net = pages._change_rows(None, "+1 Counterspell\n-2 Opt\nrename: A -> B")
    assert "Add" in html_rows and "1 Counterspell" in html_rows and "+1 Counterspell" not in html_rows
    assert "Remove" in html_rows and "2 Opt" in html_rows and "-2 Opt" not in html_rows
    assert counts["add"] == 1 and counts["del"] == 1 and counts["chg"] == 1 and net == -1


def test_an_open_card_models_chevron_turns_and_keeps_its_size() -> None:
    from mtg_gateway import card_models_view

    css = card_models_view.CSS
    assert ".mm-item details[open] .mm-sum .chev{transform:rotate(180deg)}" in css
    assert not re.search(r",\n\.mm-q p\{", css)


SUMMARIES = [
    (
        "edit",
        [{"kind": "add", "name": "A", "qty": 1}, {"kind": "remove", "name": "B", "qty": 1}],
        "2 changes: 1 added, 1 removed",
    ),
    ("edit", [{"kind": "add", "name": "A", "qty": 1}], "1 added"),
    ("edit", [{"kind": "add", "name": "Forest", "qty": 3}], "1 added, net +3 cards"),
    ("edit", [{"kind": "change", "name": "Forest", "before": 4, "after": 3}], "1 count changed, net -1 card"),
    ("edit", [{"kind": "category", "name": "A", "before": "X", "after": "Y"}], "1 category changed"),
    (
        "edit",
        [{"kind": "category", "name": n, "before": "X", "after": "Y"} for n in "AB"],
        "2 changes: 2 categories changed",
    ),
    ("edit", [{"kind": "printing", "name": "A", "before": "X", "after": "Y"}], "1 printing changed"),
    (
        "edit",
        [
            {"kind": "printing", "name": "A", "before": "X", "after": "Y"},
            {"kind": "finish", "name": "A", "before": "Normal", "after": "Foil"},
        ],
        "2 changes: 1 printing changed, 1 finish changed",
    ),
    ("edit", [{"kind": "label", "name": "A", "before": "X", "after": "Y"}], "1 color tag changed"),
    (
        "edit",
        [{"kind": "mana_value", "name": "A", "before": "1", "after": "2"}],
        "1 custom mana value changed",
    ),
    ("edit", [{"kind": "back_face", "name": "A", "before": "x", "after": "y"}], "1 shown face changed"),
    ("edit", [{"kind": "category", "name": "A", "before": "X", "after": "Y", "leaves": 1}], "1 removed"),
    ("collection", [{"kind": "add", "name": "A", "qty": 1}] * 2, "2 changes: 2 added"),
    (
        "details",
        [{"kind": "detail", "field": "name", "before": "A", "after": "B"}],
        "1 deck detail changed; no cards change",
    ),
    ("categories", None, "2 category changes; no cards change"),
    (
        "lists",
        [{"kind": "list", "list": "x", "text": "A"}],
        "1 change to your Archidekt lists; no deck changes",
    ),
    ("action", [{"kind": "action", "label": "Like", "text": "A"}], "1 Archidekt action; no cards change"),
    ("clone", [{"kind": "clone", "name": "A", "source": "B", "cards": 60}], ""),
]


@pytest.mark.parametrize(("kind", "rows", "words"), SUMMARIES)
def test_the_cards_summary_uses_the_review_pages_words(kind: str, rows: list | None, words: str) -> None:
    p = {"kind": kind, "rows": rows, "diff": "one\ntwo", "proposal_id": "p", "state": "expired"}
    p |= {"deck_id": "1", "deck_name": "D", "writes_enabled": True, "expires_at": 1, "created_at": 1}
    assert pages.card_summary(p) == words
    said = re.sub(r"<[^>]+>", "\n", pages._proposal_body(p, None, "")).splitlines()
    for part in re.split(r": |, ", words) if words else []:
        assert part in said or f"N{part[1:]}" in said, part


def test_a_card_that_leaves_the_deck_counts_as_removed_in_the_groups_of_a_long_proposal():
    from mtg_gateway.approve import rows_summary

    rows = [
        {"kind": "remove", "name": "Opt", "qty": 1},
        {"kind": "category", "name": "Ponder", "before": "Draw", "after": "Maybeboard", "leaves": 1},
        {"kind": "category", "name": "Shock", "before": "Draw", "after": "Removal"},
    ]
    assert rows_summary(rows)["groups"] == {"remove": 2, "category": 1}
