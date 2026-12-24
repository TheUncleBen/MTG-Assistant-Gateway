from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import ui
from mtg_gateway.home import HOME_CSS, recent_html

from . import test_kept_theme_8_browser as kit
from .test_kept_theme_8_browser import (
    DESK,
    PHONE,
    SMALL,
    big_text,
    css,
    px,
    rect,
    rects,
    text_size,
)
from .test_text_zoom_browser import ROOT_200

pytest.importorskip("playwright")

browser = kit.browser
show = kit.show


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_a_count_on_a_part_not_chosen_has_a_pill_that_stands_off_the_track(show: Any, scheme: str) -> None:
    page = show(
        "<nav class='hubseg'><a href='#a' aria-current=page>Cards<span class='cn'>3</span></a>"
        "<a href='#b'>Lists<span class='cn'>4</span></a></nav>",
        how={**PHONE, "color_scheme": scheme},
    )
    pill = css(page, ".hubseg a:not([aria-current]) .cn", "background-color")
    assert pill != css(page, ".hubseg", "background-color")
    assert pill == css(page, ".hubseg a[aria-current]", "background-color")


def test_a_row_too_long_for_a_phone_scrolls_and_no_parts_words_take_a_second_line(show: Any) -> None:
    names = ["Waiting changes of yours", "Everything you applied", "Reports from the assistant"]
    links = "".join(f"<a href='#{n}'>{t}</a>" for n, t in enumerate(names))
    page = show(f"<nav class='hubseg'>{links}</nav>", how=SMALL, scripts=("topbar.js",))
    page.wait_for_selector(".hubseg.seg-scroll")
    tall = page.eval_on_selector_all(
        ".hubseg > a",
        "els => els.map(e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; })",
    )
    assert tall == [1, 1, 1]


def test_a_places_switch_with_no_actions_beside_it_sits_in_the_middle(show: Any) -> None:
    page = show(
        "<div class='ui-head hubhead' id='h'><nav class='hubseg'><a href='#a' aria-current=page>Cards</a>"
        "<a href='#b'>Lists</a></nav></div>",
        how=DESK,
    )
    head, seg = rect(page, "#h"), rect(page, "#h .hubseg")
    assert seg["x"] - head["x"] > 100
    assert seg["x"] - head["x"] == pytest.approx(head["right"] - seg["right"], abs=2)


def test_a_short_word_in_a_phones_heading_stays_whole_at_200_percent_text_without_script(
    show: Any,
) -> None:
    page = show(ui.page_head("Notifications"), how=SMALL, script_files=False)
    page.evaluate(ROOT_200)
    tops = page.eval_on_selector(
        ".ui-head h1",
        "e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }",
    )
    assert tops == 1


def test_one_action_keeps_the_titles_row_and_the_title_wraps_its_words_first(show: Any) -> None:
    action = ui.button_link("New custom card", "#n")
    page = show(ui.page_head("My lists of cards to buy", actions_html=action))
    title, acts = rect(page, ".ui-head h1"), rect(page, ".ui-head .acts")
    assert title["height"] > 1.8 * px(page, ".ui-head h1", "font-size")
    assert acts["y"] < title["bottom"]
    assert acts["x"] >= title["right"] - 1


def test_an_action_that_drops_under_the_title_takes_the_whole_line(show: Any) -> None:
    action = ui.button_link("New list", "#n")
    page = show(ui.page_head("Notifications", actions_html=action), how=SMALL, scripts=("topbar.js",))
    big_text(page)
    page.wait_for_selector(".ui-head.acts-under")
    head, button = rect(page, ".ui-head"), rect(page, ".ui-head .acts > a")
    assert button["y"] >= rect(page, ".ui-head h1")["bottom"] - 1
    assert button["width"] == pytest.approx(head["width"], abs=1)


@pytest.mark.parametrize(
    "label",
    [
        ui.label("Tested on the big green dinosaur stompy deck", "grey", "check", cls="src"),
        ui.label("High when it adds more than ten cards at once", "orange", "alert"),
    ],
    ids=["a-source-label-naming-a-deck", "any-other-long-label"],
)
def test_a_label_longer_than_its_line_wraps_and_stays_inside(show: Any, label: str) -> None:
    page = show(f"<div style='width:180px' id='w'>{label}</div>")
    wrap, lbl = rect(page, "#w"), rect(page, ".ui-lbl")
    assert lbl["right"] <= wrap["right"] + 0.5
    assert page.eval_on_selector(".ui-lbl", "e => e.scrollWidth <= e.clientWidth + 1")
    assert lbl["height"] > 30


def test_a_grey_label_is_muted_words_on_the_same_neutral_fill_as_a_plain_one(show: Any) -> None:
    page = show(
        ui.label("Expired", "grey", "check")
        + ui.label("Net 2", "plain", "check")
        + "<p class='ui-sub'>muted</p>"
    )
    assert css(page, ".ui-lbl.grey", "color") == css(page, ".ui-sub", "color")
    assert css(page, ".ui-lbl.grey", "color") != css(page, ".ui-lbl.plain", "color")
    assert css(page, ".ui-lbl.grey", "background-color") == css(page, ".ui-lbl.plain", "background-color")


def test_a_sideways_strip_of_decks_on_a_phone_fades_at_its_edge_like_the_chips(show: Any) -> None:
    decks = [{"id": str(n), "name": f"Deck {n}"} for n in range(1, 5)]
    chips = ui.chips([ui.Chip(f"By an administrator {n}", n, f"#{n}") for n in range(4)])
    page = show(
        f"<style>{HOME_CSS}</style><div class='home'>{recent_html(decks, {})}</div>{chips}",
        scripts=("topbar.js",),
    )
    page.wait_for_selector(".home .recent.more-end")
    page.wait_for_selector(".ui-chips.more-end")
    assert css(page, ".ui-chips", "mask-image") != "none"
    assert css(page, ".home .recent", "mask-image") == css(page, ".ui-chips", "mask-image")


def test_an_action_beside_a_heading_keeps_its_own_width_while_it_fits(show: Any) -> None:
    link = ui.button_link("All decks", "#a")
    page = show(
        f"<div class='list-head'><h2>Your decks</h2><span>{link}</span></div><p id='own'>{link}</p>",
        how=DESK,
    )
    beside, own = rect(page, ".list-head .btn"), rect(page, "#own .btn")
    assert beside["y"] < rect(page, ".list-head h2")["bottom"]
    assert beside["width"] == pytest.approx(own["width"], abs=2)


def test_a_toolbars_search_box_alone_on_its_row_fills_it_edge_to_edge(show: Any) -> None:
    page = show(ui.toolbar("/x", search_label="Find"), how=DESK)
    assert rect(page, ".ui-tools .search")["width"] == pytest.approx(rect(page, ".ui-tools")["width"], abs=1)


def test_at_200_percent_text_the_room_after_the_magnifier_does_not_grow(show: Any) -> None:
    page = show(ui.search_field("q", placeholder="Find", submit_label="Search"))
    gaps = []
    for size in ("14px", "28px"):
        text_size(page, size)
        glass = rect(page, ".ui-search svg.i")
        field = rect(page, ".ui-search input")
        words = (
            field["x"]
            + px(page, ".ui-search input", "padding-left")
            + px(page, ".ui-search input", "border-left-width")
        )
        gaps.append(words - glass["right"])
    assert gaps[0] > 0
    assert gaps[1] <= gaps[0] + 1


def test_the_submit_magnifier_is_a_44_px_tap_target(show: Any) -> None:
    page = show(ui.search_field("q", submit_label="Search"))
    go = rect(page, ".ui-search button.go")
    assert go["width"] >= 44
    assert go["height"] >= 44


def test_a_sort_and_a_filter_in_a_group_stay_side_by_side(show: Any) -> None:
    pick = (
        "<span class='f'><select><option>A very long choice of order, newest first</option></select></span>"
    )
    group = f"<span class='ui-fgrp'>{pick}{pick}</span>"
    page = show(ui.toolbar("/x", search_label="Find", filters=[group, pick, pick]))
    first, second = rects(page, ".ui-fgrp > .f")
    assert first["y"] == second["y"]
    assert second["x"] >= first["right"]


@pytest.mark.parametrize("count", [3, 4])
def test_at_200_percent_text_on_a_phone_three_or_four_filters_take_a_row_each(show: Any, count: int) -> None:
    pick = "<span class='f'><select><option>All</option></select></span>"
    page = show(ui.toolbar("/x", search_label="Find", filters=[pick] * count))
    big_text(page)
    tools, filters = rect(page, ".ui-tools"), rects(page, ".ui-tools .f")
    assert len({round(f["y"]) for f in filters}) == count
    assert all(f["width"] == pytest.approx(tools["width"], abs=1) for f in filters)


def test_a_table_narrowed_by_large_text_or_room_shows_the_stand_in_for_each_column_it_folds(
    show: Any,
) -> None:
    page = show(
        "<div style='width:600px'>"
        + ui.table_open("2fr 1fr", "1fr", "1fr", label="T")
        + "<div class='tr'><span class='title'><span class='t'>Deck</span>"
        "<span class='sub'>Changed Monday</span></span><span class='md-hide'>Monday</span></div></div></div>",
        how=DESK,
    )
    assert css(page, ".md-hide", "display") == "none"
    assert rect(page, ".ui-table .sub")["height"] > 0


@pytest.mark.parametrize("width", [1280, 750, 390])
def test_a_row_list_keeps_its_action_on_the_entrys_line_at_every_width(show: Any, width: int) -> None:
    page = show(
        ui.table_open("minmax(0,1fr) auto", "minmax(0,1fr)", "minmax(0,1fr)", cls="ui-rows", label="T")
        + "<div class='tr'><span class='title'><span class='t'>A change</span></span>"
        + ui.row_actions(ui.row_open("#r", "Review"), ui.row_menu("#m", "A change"))
        + "</div></div>",
        how={"viewport": {"width": width, "height": 800}},
    )
    title, act = rect(page, ".ui-table .title"), rect(page, ".ui-table .act")
    assert act["x"] >= title["right"] - 1
    assert act["y"] < title["bottom"]


def test_a_group_action_that_wraps_takes_the_whole_width_of_its_row(show: Any) -> None:
    page = show(
        ui.table_open(*(("minmax(0,1fr) auto",) * 3), cls="ui-rows", label="T")
        + ui.group_row("Dinosaurs", "3 changes", action_html=ui.button_link("Undo the group", "#u"))
        + "</div>",
        how=SMALL,
    )
    big_text(page)
    row, act, button = rect(page, ".tr.group"), rect(page, ".group .act"), rect(page, ".group .act .btn")
    assert act["y"] > rect(page, ".group .m")["y"]
    padding = px(page, ".tr.group", "padding-left") + px(page, ".tr.group", "padding-right")
    assert act["width"] >= row["width"] - padding - 8
    assert button["width"] == pytest.approx(act["width"], abs=1)
