from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import ui

from .test_kept_theme_5_browser import DESK, SMALL, big_text, box, browser, lines, show, style

__all__ = ["browser", "show"]

pytest.importorskip("playwright")

TABLET = {"viewport": {"width": 800, "height": 1000}, "has_touch": True, "is_mobile": True}


def setting(ident: str, name: str, control: str, help_text: str = "Sends a note when it changes.") -> str:
    return (
        f"<div class='ui-row' id='{ident}'><div class='lab'><label>{name}</label></div>"
        f"<div class='help'>{help_text}</div><div class='ctl'>{control}</div></div>"
    )


SWITCH = "<label class='switch'><input type='checkbox' aria-label='On'><span class='track'></span></label>"
PICK = "<select aria-label='Mode'><option>Automatic (Archidekt picks)</option></select>"


def card(*rows: str) -> str:
    return f"<section class='ui-card'>{''.join(rows)}</section>"


def test_a_switch_takes_only_its_own_width_so_the_words_take_the_rest_of_the_row(show: Any) -> None:
    page = show(card(setting("s", "Quiet", SWITCH)), how=DESK)
    whole, ctl = box(page, "#s"), box(page, "#s .ctl")
    assert ctl["width"] <= box(page, "#s .switch")["width"] + 1
    assert box(page, "#s .help")["width"] >= whole["width"] - ctl["width"] - 20


def test_in_a_narrow_card_a_pick_list_goes_under_its_label_but_a_switch_stays_beside_it(show: Any) -> None:
    page = show(card(setting("s", "Quiet", SWITCH), setting("p", "Mode", PICK)), how=TABLET)
    big_text(page)
    assert box(page, "#p .ctl")["y"] >= box(page, "#p .lab")["bottom"]
    assert box(page, "#s .ctl")["y"] < box(page, "#s .lab")["bottom"]
    assert box(page, "#s .ctl")["x"] >= box(page, "#s .lab")["right"]


def test_very_narrow_the_switch_ends_the_labels_line_and_the_help_takes_the_row_under(show: Any) -> None:
    page = show(card(setting("s", "Quiet", SWITCH)), how=SMALL)
    big_text(page)
    assert box(page, "#s .ctl")["y"] < box(page, "#s .lab")["bottom"]
    assert box(page, "#s .help")["y"] >= box(page, "#s .lab")["bottom"]
    assert box(page, "#s .help")["width"] >= box(page, "#s")["width"] - 1


def test_a_setting_with_a_long_name_gives_it_the_row_and_the_switch_starts_the_next_line(
    show: Any,
) -> None:
    page = show(card(setting("s", "Theorycrafted", SWITCH)), how=SMALL)
    big_text(page)
    page.wait_for_selector("#s.wide-word")
    assert lines(page, "#s .lab", "Theorycrafted") == 1
    assert box(page, "#s .lab")["width"] >= box(page, "#s")["width"] - 1
    assert box(page, "#s .ctl")["y"] >= box(page, "#s .lab")["bottom"]
    assert box(page, "#s .help")["y"] >= box(page, "#s .ctl")["bottom"]


def test_narrower_still_the_help_takes_the_row_under_the_switch(show: Any) -> None:
    inner = setting("s", "Theorycrafted", SWITCH)
    page = show(f"<section class='ui-card' style='container-type:inline-size'>{inner}</section>", how=SMALL)
    big_text(page)
    page.wait_for_selector("#s.wide-word")
    assert box(page, "#s .help")["y"] >= box(page, "#s .ctl")["bottom"]
    assert box(page, "#s .help")["width"] >= box(page, "#s")["width"] - 1


def glance(*tiles: str) -> str:
    return ui.widgets(tiles, line="10 entries · 10 added this week")


def test_the_phones_fold_is_reachable_by_keyboard_and_opens_with_it(show: Any) -> None:
    page = show(glance(ui.widget("Decks", "stats", 3)))
    assert style(page, ".ui-widgets", "display") == "none"
    page.focus(".glance-tgl")
    assert page.evaluate("document.activeElement.className") == "glance-tgl"
    page.keyboard.press("Space")
    assert style(page, ".ui-widgets", "display") != "none"


def test_at_large_text_the_fold_keeps_its_icon_above_the_words_and_its_frame_stays_slim(show: Any) -> None:
    body = glance(ui.widget("Decks", "stats", 3))
    wide = show(body)
    assert style(wide, ".glance-lbl > svg", "display") != "none"
    page = show(body, how=SMALL)
    page.click(".glance-lbl")
    big_text(page)
    assert box(page, ".glance-lbl > span")["y"] >= box(page, ".glance-lbl > svg")["bottom"] - 1
    assert style(page, ".ui-widgets", "padding-left") == "11px"


def test_the_tiles_of_a_part_full_last_row_share_its_width(show: Any) -> None:
    page = show(glance(*[ui.widget(f"Tile {n}", "stats", n) for n in range(7)]), how=DESK)
    right = box(page, ".ui-widgets")["right"]
    got = [e.bounding_box() for e in page.query_selector_all(".ui-widgets > .wdg")]
    rows = {round(b["y"]) for b in got}
    assert len(rows) > 1
    for top in rows:
        assert abs(max(b["x"] + b["width"] for b in got if round(b["y"]) == top) - right) <= 1


def test_a_word_too_wide_beside_a_tiles_icon_goes_whole_under_it(show: Any) -> None:
    page = show(f"<div style='width:190px'>{ui.widget('Assistants', 'stats', 2)}</div>", how=SMALL)
    big_text(page)
    assert box(page, ".wdg .lab > .t")["y"] >= box(page, ".wdg .lab svg")["bottom"] - 1
    assert lines(page, ".wdg .lab > .t", "Assistants") == 1
    assert box(page, ".wdg .lab > .t")["right"] <= box(page, ".wdg")["right"]
