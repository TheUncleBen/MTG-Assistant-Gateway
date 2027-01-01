from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import ui

from .test_kept_theme_5_browser import DESK, PHONE, SMALL, big_text, box, browser, show, sideways, style

__all__ = ["browser", "show"]

pytest.importorskip("playwright")

NARROW_WINDOW = {"viewport": {"width": 390, "height": 800}}
COLS = ("var(--chk-col) minmax(0,1fr) auto",) * 3
PIECES = """e => { const r = document.createRange(); r.selectNodeContents(e);
  return new Set([...r.getClientRects()].filter(q => q.width).map(q => Math.round(q.top))).size; }"""
BEHIND = """e => { for (; e; e = e.parentElement) {
  const c = getComputedStyle(e).backgroundColor; if (c !== 'rgba(0, 0, 0, 0)') return c; } return ''; }"""
HIT = """e => { const r = e.getBoundingClientRect();
  return e.contains(document.elementFromPoint(r.right - 2, r.y + r.height / 2)); }"""


def px(page: Any, selector: str, prop: str, pseudo: str | None = None) -> float:
    return float(style(page, selector, prop, pseudo)[:-2])


def table(*rows: str) -> str:
    return ui.table_open(*COLS, cls="ui-rows") + "".join(rows) + "</div>"


def row(ident: str, title: str, *, word: str = "Snapshot", label: str = "") -> str:
    lbl = ui.label(label, "grey", "stats") if label else ""
    act = ui.row_actions(ui.row_open(f"#{ident}", word), ui.row_menu(f"#m{ident}", ident))
    return (
        f"<div class='tr' id='{ident}'><span></span><span class='title'><span class='t'>{title}</span>"
        f"<span class='sub'>{lbl}</span></span>{act}</div>"
    )


def group(action: str) -> str:
    check = "<label class='chk'><input type='checkbox' aria-label='All'></label>"
    return ui.group_row("<b>Grove</b>", "2 changes", check_html=check, action_html=action)


def test_a_narrow_row_keeps_its_labels_icon_and_its_action_beside_the_menu(show: Any) -> None:
    body = table(row("one", "Grove", label="Snapshot"))
    wide = show(body)
    assert style(wide, "#one .sub .ui-lbl > svg", "display") != "none"
    assert box(wide, "#one .kebab")["y"] < box(wide, "#one .act .btn")["bottom"]
    page = show(body, how=SMALL)
    big_text(page)
    assert style(page, "#one .sub .ui-lbl > svg", "display") != "none"
    assert abs(box(page, "#one .kebab")["y"] - box(page, "#one .act .btn")["y"]) <= 1
    assert box(page, "#one .kebab")["y"] >= box(page, "#one .title .t")["bottom"] - 1


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_capsule_on_a_group_row_is_not_the_rows_own_shade_so_it_stays_visible(
    show: Any, scheme: str
) -> None:
    page = show(table(group(ui.cap_link("Open deck", "#deck"))), how={**DESK, "color_scheme": scheme})
    cap = style(page, ".tr.group .ui-cap", "background-color")
    assert cap != page.eval_on_selector(".tr.group", BEHIND)


def test_a_groups_open_deck_edge_lines_up_with_the_rows_menu_icon(show: Any) -> None:
    rows = table(group(ui.button_link("Open deck", "#deck")), row("one", "Grove"))
    page = show(rows, how=DESK)
    assert abs(box(page, ".tr.group .act .btn")["right"] - box(page, "#one .kebab svg")["right"]) <= 1.5


@pytest.mark.parametrize("how", [DESK, PHONE], ids=["a-narrow-table", "phone"])
def test_on_a_narrow_table_the_main_action_is_a_bare_chevron_so_the_title_keeps_its_line(
    show: Any, how: dict[str, Any]
) -> None:
    page = show(
        f"<div style='width:{'400px' if how is DESK else 'auto'}'>{table(row('one', 'Grove'))}</div>", how=how
    )
    assert style(page, "#one .act .chev", "display") != "none"
    assert px(page, "#one .act > .btn", "border-left-width") == 0
    assert style(page, "#one .act > .btn", "background-color") == "rgba(0, 0, 0, 0)"
    assert box(page, "#one .act > .btn")["width"] <= 44


@pytest.mark.parametrize("how", [PHONE, NARROW_WINDOW], ids=["touch", "a-narrow-window"])
def test_a_rows_title_link_is_a_44px_target_that_does_not_move_the_lines(
    show: Any, how: dict[str, Any]
) -> None:
    page = show(
        table(
            row("a", "<a href='#x'>Grove</a>"),
            row("b", "Grove"),
        )
        + table("<div class='tr'><span class='title'><a class='t' href='#y'>Grove</a></span></div>"),
        how=how,
    )
    for link in ("#a .title .t a", ".title a.t"):
        assert box(page, link)["height"] >= 44, link
    assert abs(box(page, "#a")["height"] - box(page, "#b")["height"]) <= 1


LINKS = (
    "<dl class='ui-meta'><dt>Deck</dt><dd id='linked'><a href='#d'>Grove</a></dd>"
    "<dt>Deck</dt><dd id='plain'>Grove</dd></dl>"
    "<div class='wdg'><span class='det'><a href='#w'>Grove</a></span></div>"
    "<p><a class='tap' href='#t'>Grove</a></p>"
)


def test_a_link_in_a_line_of_text_is_a_44px_target_in_the_text_colour_without_moving_lines(
    show: Any,
) -> None:
    page = show(LINKS + table(row("a", "<a href='#x'>Grove</a>")), how=DESK)
    text = style(page, "body", "color")
    for link in ("#linked a", ".wdg .det a", "a.tap"):
        assert box(page, link)["height"] >= 44, link
    for link in ("#linked a", ".wdg .det a", "#a .title a"):
        assert style(page, link, "color") == text, link
    assert abs(box(page, "#linked")["height"] - box(page, "#plain")["height"]) <= 1


def test_a_link_box_with_a_members_22_letter_name_breaks_inside_its_line(show: Any) -> None:
    name = "Quillonmarrowfennickad"
    page = show(f"<dl class='ui-meta'><dt>Owner</dt><dd><a href='#m'>{name}</a></dd></dl>", how=SMALL)
    big_text(page)
    assert box(page, "dd a")["right"] <= box(page, "dd")["right"] + 1
    assert sideways(page) <= 0


def test_a_row_capsule_draws_36px_inside_its_44px_tap_area(show: Any) -> None:
    page = show("<p><a class='ui-cap' href='#why'>Why</a></p>", how=DESK)
    edges = sum(px(page, ".ui-cap", f"border-{s}-width") for s in ("top", "bottom"))
    assert box(page, ".ui-cap")["height"] == 44
    assert edges == 8
    assert style(page, ".ui-cap", "background-clip") == "padding-box"


def test_a_long_value_moves_whole_to_the_next_line_where_it_fits(show: Any) -> None:
    text = "Set the value of MTG_WATCHLISTS_ENABLED"
    page = show(f"<p style='width:19rem;font-family:monospace'>{ui.breakable(text)}</p>", how=DESK)
    assert page.eval_on_selector(".brk", PIECES) == 1
    assert box(page, ".brk")["y"] >= box(page, "main p")["y"] + 10


def test_a_capsules_hanging_tap_area_at_the_end_of_a_dotted_line_is_not_clipped(show: Any) -> None:
    page = show(
        "<div style='display:flex'><div class='ui-dots'><span>Today</span>"
        "<a class='ui-cap' href='#why'>Why</a></div></div>",
        how=DESK,
    )
    assert box(page, ".ui-cap")["right"] >= box(page, ".ui-dots")["right"] + 3
    assert page.eval_on_selector(".ui-cap", HIT)


def test_the_narrowest_bar_still_reads_the_counts_word_to_a_screen_reader(show: Any) -> None:
    page = show(
        "<div class='ui-bar slim'><span class='count'>1 <span class='lbl'>selected</span></span></div>",
        how=SMALL,
    )
    assert box(page, ".count .lbl")["width"] <= 1
    assert "selected" in page.locator(".ui-bar .count").aria_snapshot()


def test_on_a_phone_the_sticky_bar_stays_above_the_bottom_tab_bar(show: Any) -> None:
    page = show(
        "<div style='height:1500px'></div><div class='ui-bar'><button type='button'>Delete</button></div>"
    )
    big_text(page)
    tabs = box(page, ".tabbar")
    assert tabs["width"] > tabs["height"] > 0
    assert box(page, ".ui-bar")["bottom"] <= tabs["y"]
