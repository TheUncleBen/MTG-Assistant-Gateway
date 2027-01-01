from __future__ import annotations

import re
from pathlib import Path

from mtg_gateway import theme, ui

SRC = Path(theme.__file__).parent
STANDARD = (SRC.parents[1] / "docs" / "UI-STANDARD.md").read_text(encoding="utf-8")
CSS = theme.CSS + theme.UI_CSS


def _rule(selector: str, css: str = CSS) -> str:
    m = re.search(r"(?:^|[}\s])" + re.escape(selector) + r"\{([^}]*)\}", css)
    assert m, selector
    return m.group(1)


def test_a_head_with_actions_writes_its_purpose_line_right_after_the_title() -> None:
    head = ui.page_head("Cards", "What the page holds.", actions_html="<a class='btn'>Add</a>")
    assert re.search(r"<h1>Cards</h1><p class='ui-sub'>What the page holds\.</p><span class='acts'>", head)
    assert head.endswith("</span></div>")
    assert ui.page_head("Cards", "What the page holds.") == (
        "<div class='ui-head'><h1>Cards</h1></div><p class='ui-sub'>What the page holds.</p>"
    )
    assert "@media (min-width:600px){ .ui-head > .ui-sub{order:1" in CSS


def test_a_chip_row_is_one_scrolling_row_on_every_screen() -> None:
    assert "flex-wrap:nowrap" in _rule(".ui-chips") and "overflow-x:auto" in _rule(".ui-chips")
    assert ".ui-chips{flex-wrap:wrap" not in CSS
    assert ".ui-chips > .ui-chip{max-width:100%;white-space:normal}" not in CSS


def test_a_pick_lists_value_shows_in_full() -> None:
    txt = _rule(".msel-btn .msel-txt")
    assert "white-space:normal" in txt and "overflow-wrap:break-word" in txt
    assert "text-overflow:ellipsis" not in txt and "overflow:hidden" not in txt
    f = _rule(".ui-tools .f")
    assert "flex:1 1 auto" in f and "min-width:min(100%,9rem)" in f
    assert ".ui-tools.n3 .f{flex:1 1 calc(33.333%" not in CSS


def test_a_tag_wraps_whole_words_at_every_width() -> None:
    tag = _rule(".ui-tag,.pill")
    for decl in ("max-width:100%", "white-space:normal", "overflow-wrap:break-word", "border-radius:12px"):
        assert decl in tag, decl
    assert "nowrap" not in tag
    assert (
        "text-overflow:ellipsis"
        not in CSS.split(tag, 1)[1].split("@media (min-width:600px){", 1)[1].split("}", 1)[0]
    )
    got = ui.tag("landfall & ramp", icon_name="tag")
    assert got.startswith("<span class='ui-tag' title='landfall &amp; ramp'>") and "<svg" in got
    assert got.endswith("landfall &amp; ramp</span>")
    for path in sorted(SRC.glob("*.py")):
        if path.name in ("deckpage.py", "companion_tools.py", "pages.py"):
            continue
        for m in re.finditer(
            r"<span class='(?:ui-tag|pill)[^']*'([^>]*)>\{", path.read_text(encoding="utf-8")
        ):
            assert "title=" in m.group(1), (path.name, m.group(0))
    js = (SRC / "static" / "collection.js").read_text(encoding="utf-8")
    made = re.findall(r'className = "pill[^"]*";[^\n]*', js)
    assert len(made) >= 2
    for line in made:
        var = re.search(r"(\w+)\.className = \"pill", js[js.index(line) - 40 : js.index(line) + 20]).group(1)
        near = js[js.index(line) : js.index(line) + 700]
        assert f"{var}.title = " in near, line


def test_a_tiles_label_wraps_beside_its_icon() -> None:
    tile = ui.widget("Played with their effect", "stats", 3)
    assert re.search(
        r"<span class='lab'><svg[^>]*>.*?</svg><span class='t'>Played with their effect</span></span>", tile
    )
    assert "flex:none" in _rule(".wdg .lab svg.i")
    words = _rule(".wdg .lab > .t")
    assert "flex:1 1 0" in words and "min-width:min-content" in words


def test_a_list_heads_side_is_a_centred_row() -> None:
    side = _rule(".list-head > .ui-sub")
    assert "display:flex" in side and "align-items:center" in side and "gap:.5rem" in side
    assert "align-items:center" in _rule(".list-head")


def test_a_one_row_switch_has_equal_parts_on_a_phone() -> None:
    assert ".hubseg.seg-row.seg-eq > *{flex:1 1 0!important;min-width:var(--seg-part,max-content)}" in CSS


def test_alerts_asks_for_the_narrow_column() -> None:
    src = (SRC / "alerts_page.py").read_text(encoding="utf-8")
    assert 'current="/notifications",\n            heading=False,\n            main_class="ui-narrow",' in src


def test_the_empty_state_is_a_panel_with_a_bold_line_a_muted_line_and_an_optional_button() -> None:
    got = ui.empty("No pinned cards yet", "Pin one from any card's menu.")
    assert got == (
        "<div class='ui-empty panel'><p class='t'>No pinned cards yet</p>"
        "<p class='d'>Pin one from any card&#x27;s menu.</p></div>"
    )
    go = ui.button_link("Guided setup", "/install")
    with_go = ui.empty("No assistant yet", "Connect one.", action=go)
    assert with_go.endswith(f"<p class='d'>Connect one.</p><p class='go'>{go}</p></div>")
    assert "font-weight:700" in _rule(".ui-empty > .t") and "color:var(--text-muted)" in _rule(
        ".ui-empty > .d"
    )
    assert "`ui.empty" in STANDARD and ".ui-empty" in STANDARD


def test_the_pages_empty_lists_use_the_empty_state() -> None:
    from mtg_gateway import assistants, cardsearch, lists_page

    assert cardsearch.START_HTML.startswith("<div class='ui-empty panel'><p class='t'>Find a card</p>")
    assert cardsearch.NO_MATCH_HTML.startswith("<div class='ui-empty panel'><p class='t'>No card matches")
    for tab in (
        lists_page.templates_tab({"items": []}, "c", {}),
        lists_page.tags_tab({"items": []}, "c", {}, "tags"),
        lists_page.tags_tab({"items": []}, "c", {}, "btags"),
        lists_page.pins_tab({"items": [], "total": 0}, "c", {}),
        lists_page.custom_tab({"items": [], "total": 0, "page": 1, "more": False}, "c", {}, ""),
        lists_page.defaults_tab({"items": [], "total": 0, "page": 1, "more": False}, "c", {}, ""),
    ):
        assert "<div class='ui-empty panel'>" in tab and "ui-table" not in tab and "lp-empty" not in tab
    miss = lists_page.custom_tab({"items": [], "total": 0, "page": 1, "more": False}, "c", {}, "zzz")
    assert "ui-table" in miss and "No custom card matches that name." in miss
    src = (SRC / "assistants.py").read_text(encoding="utf-8")
    assert "ui.empty(" in src and "yempty" not in src and assistants.NONE_YET
