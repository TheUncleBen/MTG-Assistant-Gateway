from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import ui

from .test_kept_theme_1_browser import APP_UA
from .test_kept_theme_5_browser import DESK, SMALL, big_text, box, browser, lines, show, sideways, style
from .waits import frame, settled, sized

__all__ = ["browser", "show"]

pytest.importorskip("playwright")


def px(page: Any, selector: str, prop: str, pseudo: str | None = None) -> float:
    return float(style(page, selector, prop, pseudo)[:-2])


def panel(inside: str, *, listed: str = "", cls: str = "") -> str:
    return ui.split(listed, f"<aside class='ui-drawer{cls}'>{inside}</aside>")


def choice(extra: str = "") -> str:
    return (
        "<div class='apply'><p>Changes</p><form class='guarded'><div class='choice'>"
        f"<button type='button'>Apply</button>{extra}</div></form></div>"
    )


LONG = "<p>A card goes in and another comes out.</p>" * 60


def test_the_side_panel_grows_with_larger_text_up_to_half_the_page(show: Any) -> None:
    page = show(panel("<p>Proposal</p>", listed="<p>List</p>"), how=DESK)
    small = box(page, ".ui-drawer")["width"]
    assert small <= 441
    big_text(page)
    big = box(page, ".ui-drawer")["width"]
    split = box(page, ".ui-split")["width"]
    assert small < split * 0.49 <= big <= split / 2 + 1


def test_tiles_beside_the_open_panel_go_two_a_row(show: Any) -> None:
    tiles = ui.widgets(ui.widget(f"Tile {n}", "stats", n) for n in range(6))
    page = show(panel("<p>Proposal</p>", listed=tiles), how=DESK)
    page.eval_on_selector("main", "e => e.classList.add('ui-wide')")
    frame(page)
    assert box(page, ".list-only")["width"] > 600
    tops = [round(e.bounding_box()["y"]) for e in page.query_selector_all(".ui-widgets > .wdg")]
    assert len(tops) == 6
    assert sorted(tops.count(t) for t in set(tops)) == [2, 2, 2]


def test_the_panels_pinned_buttons_sit_at_its_very_foot_with_the_fade_above_them(show: Any) -> None:
    page = show(panel(LONG + choice()), how=DESK, scripts=("clickguard.js", "topbar.js"))
    page.wait_for_selector(".ui-drawer.bar-over")
    settled(page)
    assert 0 <= box(page, ".ui-drawer")["bottom"] - box(page, ".choice")["bottom"] <= 2
    assert style(page, ".choice", "content", "::before") != "none"
    assert px(page, ".choice", "bottom", "::before") >= box(page, ".choice")["height"] - 4


def test_buttons_taller_than_a_third_of_the_panel_follow_the_proposal_unpinned(show: Any) -> None:
    page = show(
        panel(LONG + choice("<div style='height:420px'></div>")), how=DESK, scripts=("clickguard.js",)
    )
    page.wait_for_selector("form.guarded.tall")
    settled(page)
    assert style(page, ".choice", "position") == "static"
    assert box(page, ".choice")["y"] > box(page, ".ui-drawer")["bottom"]


def test_wrapped_panel_buttons_fill_their_rows_so_none_is_left_at_one_side(show: Any) -> None:
    words = ["Apply every one of these changes", "Turn all of them down", "Later"]
    buttons = "".join(f"<form><button type='button'>{w}</button></form>" for w in words)
    page = show(panel(f"<div class='ui-actions'>{buttons}</div>"), how=SMALL)
    row = box(page, ".ui-actions")
    got = [e.bounding_box() for e in page.query_selector_all(".ui-actions button")]
    rows = {round(b["y"]) for b in got}
    assert len(rows) > 1
    for top in rows:
        right = max(b["x"] + b["width"] for b in got if round(b["y"]) == top)
        assert abs(right - row["right"]) <= 1


def test_a_narrow_drawer_puts_each_fact_under_its_key(show: Any) -> None:
    body = panel(ui.meta([("Proposed by", "An assistant")]))
    wide = show(body)
    assert box(wide, "dd")["y"] < box(wide, "dt")["bottom"]
    page = show(body, how=SMALL)
    big_text(page)
    assert box(page, "dd")["y"] >= box(page, "dt")["bottom"]


def test_a_long_value_in_a_list_of_facts_wraps_instead_of_widening_the_page(show: Any) -> None:
    page = show(ui.meta([("App", "Quillonmarrowfennickadderbyoakenshield" * 2)]), how=SMALL)
    assert box(page, "dd")["right"] <= 320
    assert sideways(page) <= 0


def test_a_forms_save_ends_its_row_and_a_cards_one_action_is_centred(show: Any) -> None:
    page = show(
        "<div class='ui-actions form-save'><button type='button'>Save</button></div>"
        "<div class='ui-actions center'><button type='button'>Connect</button></div>",
        how=DESK,
    )
    end, mid = box(page, ".form-save"), box(page, ".ui-actions.center")
    assert abs(box(page, ".form-save button")["right"] - end["right"]) <= 1
    got = box(page, ".center button")
    assert abs((got["x"] - mid["x"]) - (mid["right"] - got["right"])) <= 1


def test_in_the_android_app_a_forms_save_is_at_the_top_of_its_form(show: Any) -> None:
    page = show(
        "<form><input aria-label='Name'><div class='ui-actions form-save'>"
        "<button type='button'>Save</button></div></form>",
        agent=APP_UA,
    )
    assert box(page, ".form-save button")["bottom"] <= box(page, "input[aria-label=Name]")["y"]


def test_beside_a_heading_the_save_keeps_its_own_width_and_the_heading_takes_the_room(show: Any) -> None:
    page = show(
        "<div class='save-head'><h2>Name</h2><div class='ui-actions form-save'>"
        "<button type='button'>Save</button></div></div>",
        how=DESK,
        agent=APP_UA,
    )
    head = box(page, ".save-head")
    assert box(page, ".save-head button")["width"] < 120
    assert box(page, ".save-head h2")["width"] > head["width"] * 0.75


@pytest.mark.parametrize("word, whole", [("Acknowledgements", False), ("Description", True)])
def test_a_cards_heading_splits_only_a_word_wider_than_the_card_at_the_texts_size(
    show: Any, word: str, whole: bool
) -> None:
    page = show(f"<section class='ui-card'><h2>{word}</h2></section>", how=SMALL, script_files=False)
    page.evaluate(sized("() => document.documentElement.style.setProperty('font-size', '32px', 'important')"))
    frame(page)
    assert px(page, ".ui-card > h2", "font-size") == 32
    room = page.locator(".ui-card > h2").evaluate("(h) => h.clientWidth")
    wide = page.locator(".ui-card > h2").evaluate(
        "(h) => { const s = document.createElement('span'); s.textContent = h.textContent;"
        " s.style.cssText = 'position:absolute;white-space:nowrap'; h.append(s);"
        " const w = s.getBoundingClientRect().width; s.remove(); return w; }"
    )
    assert (wide <= room) is whole, (wide, room)
    assert (lines(page, ".ui-card > h2", word) == 1) is whole
    assert sideways(page) <= 0
