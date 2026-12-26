from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import clickguard, ui

from .test_kept_theme_5_browser import DESK, SMALL, big_text, box, browser, show, sideways

pytest.importorskip("playwright")

__all__ = ["browser", "show"]


def _apply(lead: str = "") -> str:
    form = clickguard.guarded_form(
        hidden={},
        buttons=[("apply", "Apply 3 changes", "primary btn-primary"), ("reject", "Reject this proposal", "")],
        extra="<a class='btn btn-plain' href='/proposals'>Not now</a>",
        lead=lead,
    )
    return f"<div class='apply'><h2>Apply</h2>{form}</div>"


CHOICES = "form.guarded .choice > :is(button, .btn)"


def _choices(page: Any) -> list[dict[str, float]]:
    return page.eval_on_selector_all(
        CHOICES,
        "els => els.map(e => { const r = e.getBoundingClientRect(); return {y: r.y, width: r.width}; })",
    )


@pytest.mark.parametrize(
    ("width", "rows"), [(700, 3), (800, 1)], ids=["stacked-below-800px", "one-row-from-800px"]
)
def test_the_three_choices_never_wrap_and_strand_not_now(show: Any, width: int, rows: int) -> None:
    page = show(_apply(), how={"viewport": {"width": width, "height": 800}})
    choices = _choices(page)
    assert len(choices) == 3
    assert len({c["y"] for c in choices}) == rows
    if rows == 3:
        assert len({c["width"] for c in choices}) == 1


def test_what_the_buttons_do_opens_their_box_above_every_button(show: Any) -> None:
    page = show(_apply("<p class='choice-lead small'>Only you can approve it.</p>"), how=DESK)
    page.mouse.move(200, 200)
    page.mouse.move(260, 240)
    page.wait_for_selector(".guard-hint", state="hidden")
    lead = box(page, ".choice-lead")
    assert lead["bottom"] <= min(c["y"] for c in _choices(page))


def test_a_toast_stays_above_the_phones_bottom_tab_bar(show: Any) -> None:
    page = show("<div class='toast'>Removed. <button type='button'>Undo</button></div>")
    assert box(page, ".toast")["bottom"] <= box(page, ".tabbar")["y"]


def test_on_a_phone_the_toast_spans_the_width_so_undo_is_under_the_thumb(show: Any) -> None:
    page = show(
        "<div class='toast'>Removed. <button type='button'>Undo</button></div>",
        how={"viewport": {"width": 520, "height": 800}, "has_touch": True, "is_mobile": True},
    )
    toast = box(page, ".toast")
    assert toast["x"] <= 12 and toast["right"] >= 508


def _change(kind: str, label: str, name: str, qty: str) -> str:
    return (
        f"<li class='{kind}'><span class='act'>{label}</span><span class='name'>{name}</span>"
        f"<span class='qty'>{qty}</span></li>"
    )


def test_every_change_row_shares_one_label_column_as_wide_as_the_longest(show: Any) -> None:
    rows = _change("add", "Add", "Forest", "+1") + _change("chg", "Commander bracket", "Grove", "3")
    page = show(f"<ul class='changes'>{rows}</ul>", how=DESK)
    lefts = page.eval_on_selector_all(".changes .name", "els => els.map(e => e.getBoundingClientRect().x)")
    assert abs(lefts[0] - lefts[1]) <= 1
    label = box(page, ".changes li.chg .act")
    assert label["height"] < 2 * box(page, ".changes li.add .act")["height"]


def test_long_text_in_the_value_column_wraps_and_the_name_keeps_its_width(show: Any) -> None:
    value = "midrange value engine that outlasts the table " * 4
    page = show(
        f"<ul class='changes'>{_change('chg', 'Plan', 'Play style', value)}</ul>",
        how={"viewport": {"width": 700, "height": 700}},
    )
    row = box(page, ".changes")["width"]
    assert box(page, ".changes .qty")["width"] <= row / 2
    assert box(page, ".changes .name")["width"] >= 80


def test_a_notice_with_its_own_button_wraps_and_one_with_a_close_cross_does_not(show: Any) -> None:
    words = "Forty cards you added since this list was read are not shown on this page yet, held back."
    page = show(
        f"<div class='notice' id='held' style='display:flex'><span>{words}</span>"
        "<a class='btn' href='/x'>Show them</a></div>"
        "<div class='notice' id='cross' style='display:flex'><button type='button' class='nx'>x</button>"
        f"<span>{words}</span></div>",
        how=SMALL,
    )
    assert box(page, "#held .btn")["y"] >= box(page, "#held span")["bottom"]
    assert box(page, "#cross span")["y"] < box(page, "#cross .nx")["bottom"]


def test_a_long_button_label_wraps_inside_the_notice_instead_of_widening_the_page(show: Any) -> None:
    stop = "<button type='button' class='btn'>Stop here and show what went in</button>"
    page = show(ui.notice(f"<span>Stopped.</span>{stop}", "warn", html=True), how=SMALL)
    big_text(page)
    assert box(page, ".notice .btn")["right"] <= box(page, ".notice")["right"]
    assert page.eval_on_selector(".notice .btn", "e => e.scrollWidth <= e.clientWidth")
    assert sideways(page) <= 0
