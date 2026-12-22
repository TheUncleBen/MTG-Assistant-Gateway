"""The owner's pass-4 answers (0.7.48 loop, 2026-12-16), each pinned by a test that failed before
its fix."""

from __future__ import annotations

import re
from pathlib import Path

from mtg_gateway import pages


def test_a_count_change_reads_add_or_remove_never_change():
    """Q16: a row whose copies go up or down reads "Add 1 X" / "Remove 1 X" in the Add and Remove
    rows' look, never a "Change" pill with +1/-1."""
    rows = [
        {"kind": "change", "name": "Sol Ring", "before": 1, "after": 2},
        {"kind": "change", "name": "Island", "before": 30, "after": 28},
    ]
    out, counts, net = pages._change_rows(rows, "")
    assert ">Change</span>" not in out, out
    assert "<li class='add qtychg'><span class='act'>Add</span><span class='name'>1 Sol Ring</span>" in out
    assert "<li class='del qtychg'><span class='act'>Remove</span><span class='name'>2 Island</span>" in out
    assert "&rarr; 2)" in out and "&rarr; 28)" in out  # the copies before and after stay visible
    assert counts["chg"] == 2 and net == -1  # the summary still counts them as count changes


def test_the_chat_card_reads_add_or_remove_for_a_count_change():
    """Q16 in the chat card: the same words as the review page."""
    src = (Path(pages.__file__).parent / "static/cards/proposal-card.html").read_text()
    assert 'case "change": return ["Change"' not in src
    assert '[dq >= 0 ? "Add" : "Remove", Math.abs(dq) + " " + label(r)' in src


def test_an_unpriced_tile_shows_a_big_dash_with_its_caption():
    """Q9: a tile whose value nobody knows shows a big dash where its siblings show big values, the
    words "Not priced yet" as its caption under it; the dash is not read out, the caption is."""
    from mtg_gateway import deckpage, theme

    tile = deckpage.est_cost_html({"priced_cards": 0}, tile=True)
    assert tile == theme.UNPRICED_TILE_HTML
    assert "<span class='unpriced-big' aria-hidden='true'>&mdash;</span>" in tile
    assert "<span class='unpriced-cap'>Not priced yet</span>" in tile
    # the banner's inline cost keeps its words
    assert "unpriced-big" not in deckpage.est_cost_html({"priced_cards": 0})


def test_the_maybeboard_heading_looks_like_every_category_with_its_not_in_deck_tag():
    """Q7: the Maybeboard's heading is styled as the other categories' (not muted grey), marked by
    its "Not in deck" tag, on the deck page and in the chat's deck card (whose heading said
    "· not in the deck" in capitals, cut at "MAYBEBOARD (NO…")."""
    from mtg_gateway import deckpage

    assert ".stackhead .title.out{" not in deckpage.DECK_CSS
    card = (Path(pages.__file__).parent / "static/cards/deck-card.html").read_text()
    assert "not in the deck" not in card
    assert card.count('el("span", "pill", "Not in deck")') == 2
    assert "text-overflow:ellipsis" not in card.split(".gh{", 1)[1].split("}", 1)[0]


def test_the_owned_dot_and_the_foil_letter_are_named_and_explained_in_the_viewer():
    """Q8: the green dot means you own a copy and F means foil (the one foil mark); both are named
    for a screen reader and on hover, the dot grows with the text, and the card viewer says each
    in words beside its mark."""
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
    """Q15: an in-chat card fills the chat's width (no 760 px cap, no 720 px proposal cap); its grid
    adds columns as it widens, pictures keep their 5:7 shape, and a paragraph keeps a readable
    measure."""
    cards = Path(pages.__file__).parent / "static/cards"
    base = (cards / "_base.css").read_text()
    assert "max-width:760px" not in base and ".card p{max-width:75ch}" in base
    assert "repeat(auto-fill,minmax(min(100%,120px),1fr))" in base and "aspect-ratio:5/7" in base
    assert ".card{max-width:720px}" not in (cards / "proposal-card.html").read_text()


def test_card_pictures_keep_their_size_when_the_text_grows():
    """Q10: at 200% text a card's picture keeps its normal size and only the text grows; the
    Watchlist no longer hides its pictures on a narrow phone at large text, and the name is real
    text beside the picture."""
    from mtg_gateway import binder_hub, cardsearch_view, watchlist_page

    wl = Path(watchlist_page.__file__).read_text()
    assert ".watch-page .w-t .tr > .thumb{display:none}" not in wl
    assert ".bn-open .pic{width:36px;" in Path(binder_hub.__file__).read_text()
    assert ".cardlist .pic{width:42px;" in Path(cardsearch_view.__file__).read_text()


def test_a_deck_tiles_folder_line_shows_in_full():
    """Q3/Q12, FINDINGS item 36: the precon tile's third line ("Commander decks in progress an…")
    is the deck's folder name, reading text, so it wraps in full on every deck tile (the one
    deck_list_html serves Decks, Precons, folders and search) instead of ending in "…"."""
    import re

    from mtg_gateway import deckpage

    rule = re.search(r"ul\.decklist \.info \.fmt,ul\.decklist \.info \.sub\{[^}]*\}", deckpage.DECK_CSS)
    assert rule and "nowrap" not in rule.group(0) and "ellipsis" not in rule.group(0), rule


def test_tick_boxes_and_switches_stand_out_at_three_to_one():
    """Q13 (WCAG 2.2 1.4.11): the in-chat picker's tick box is drawn by the card with a 2 px edge in
    the secondary text colour (the browser's box measured ~1.5:1), and a switch's track takes the
    control edge colour off and the checked-control orange on, so its white thumb reaches 3:1 in
    light and dark. The matrix kind ctl-contrast measures every page and card."""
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
    """Q16 on a proposal stored as diff lines (before rows existed): "+1 Counterspell" reads
    "Add 1 Counterspell", "-2 Opt" reads "Remove 2 Opt"; any other line stays as written."""
    html_rows, counts, net = pages._change_rows(None, "+1 Counterspell\n-2 Opt\nrename: A -> B")
    assert "Add" in html_rows and "1 Counterspell" in html_rows and "+1 Counterspell" not in html_rows
    assert "Remove" in html_rows and "2 Opt" in html_rows and "-2 Opt" not in html_rows
    assert counts["add"] == 1 and counts["del"] == 1 and counts["chg"] == 1 and net == -1


def test_an_open_card_models_chevron_turns_and_keeps_its_size() -> None:
    """A card model's open fold turns its chevron, and the chevron keeps its size: a selector list
    left without its rule ran into the next one, so an open row's chevron took the explanation's
    padding (64 px at 200% on a 320 px phone) and the date beside it ran out of its column."""
    from mtg_gateway import card_models_view

    css = card_models_view.CSS
    assert ".mm-item details[open] .mm-sum .chev{transform:rotate(180deg)}" in css
    # no selector list that ends in a comma before another rule's selector on the next line
    assert not re.search(r",\n\.mm-q p\{", css)
