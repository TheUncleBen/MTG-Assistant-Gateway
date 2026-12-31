from __future__ import annotations

import pytest

from .test_ui_popups_browser import CROSS, LAST, ROWS, WIDE, XCSS, _run

pytest.importorskip("playwright")

SIGN = "position:absolute;right:12px;top:12px;pointer-events:none"
FIELD = (
    "<div style='position:relative;margin-right:{room}'><input aria-label=Price style='box-sizing:border-box;"
    "width:100%;height:44px;font-size:1rem'><span style='" + SIGN + "'>USD</span>{over}</div>"
)
COVER = "<i style='position:absolute;inset:0;background:#eee'></i>"
XBAR = f"<div class=solid style='height:44px'>{CROSS}</div>"


def found(**parts: str) -> list[tuple[str, str]]:
    return [(f["kind"], str(f)) for f in _run({"CSS": ".pop{bottom:80px}", **parts})["found"]]


def test_a_sign_that_lets_the_press_through_to_its_field_is_in_view() -> None:
    assert found(POP=ROWS + FIELD.format(room="0", over="") + LAST) == []


def test_a_sign_that_scrolls_away_under_the_close_bar_is_fine() -> None:
    fields = FIELD.format(room="0", over="") * 8
    got = found(CSS=XCSS + ".pop{bottom:80px}", POP=XBAR + fields + ROWS + LAST)
    assert [f for f in got if "USD" in f[1]] == []


def test_a_sign_with_something_over_it_is_still_found() -> None:
    got = found(POP=ROWS + FIELD.format(room="0", over=COVER) + LAST)
    assert [f for f in got if f[0] == "pop-end" and "USD" in f[1]], got


def test_words_that_take_no_press_under_the_close_button_are_still_found() -> None:
    rows = WIDE.replace("<p>", "<p style='pointer-events:none'>")
    got = found(CSS=XCSS, POP=f"<div class=stay>{CROSS}</div>" + rows + LAST)
    assert [f for f in got if f[0] == "close-covers" and "with words" in f[1]], got
