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


LAYER = (
    "<div style='position:absolute;left:0;top:0;width:100%;height:2000px;background:#eee;"
    "pointer-events:none;opacity:0;z-index:1'></div>"
)


@pytest.mark.parametrize("over", ["", LAYER])
def test_words_that_take_no_press_under_the_close_button_are_still_found(over: str) -> None:
    rows = WIDE.replace("<p>", "<p style='pointer-events:none'>")
    got = found(CSS=XCSS, POP=f"<div class=stay>{CROSS}</div>" + rows + over + LAST)
    assert [f for f in got if f[0] == "close-covers" and "with words" in f[1]], got


DARK = "<svg width=30 height=30><rect width=30 height=30 /></svg>"
AT = "style='position:absolute;right:8px;top:8px'"


@pytest.mark.parametrize(
    "over",
    [
        COVER,
        COVER.replace("#eee", "#eee;pointer-events:none"),
        f"<b {AT}>99999</b>",
        f"<b {AT}>{DARK}</b>",
    ],
)
def test_a_sign_is_covered_by_whatever_is_drawn_over_it(over: str) -> None:
    got = found(POP=ROWS + FIELD.format(room="0", over=over) + LAST)
    assert [f for f in got if f[0] == "pop-end" and "USD" in f[1]], got


def test_a_faded_out_layer_covers_nothing() -> None:
    over = COVER.replace("#eee", "#eee;pointer-events:none;opacity:0")
    assert found(POP=ROWS + FIELD.format(room="0", over=over) + LAST) == []


def test_a_close_button_that_takes_no_press_is_still_found() -> None:
    clear = f"<div class=clear>{WIDE}</div>"
    got = found(CSS=XCSS + " .bx{pointer-events:none}", POP=f"<div class=stay>{CROSS}</div>" + clear + LAST)
    assert {"close-away", "pop-end"} <= {f[0] for f in got}, got


def test_a_button_over_a_field_that_takes_no_press_is_still_found() -> None:
    field = FIELD.format(room="0", over="").replace("<span", "<button").replace("</span", "</button")
    got = found(POP=ROWS + field + LAST)
    assert [f for f in got if f[0] == "pop-end" and "USD" in f[1]], got


def test_reading_a_pop_up_leaves_the_page_as_it_was() -> None:
    own = FIELD.format(room="0", over="").replace("pointer-events:none", "pointer-events:none!important")
    styled = "<style>.free{pointer-events:none}</style><p class=free>Words</p>"
    ask = """async (o) => {
      const presses = (e) => [e.style.pointerEvents, e.style.getPropertyPriority("pointer-events"),
        getComputedStyle(e).pointerEvents].join();
      const seen = () => [document.head.innerHTML, ...[...document.querySelectorAll("#pop *")].map(presses)];
      const was = seen();
      await window.__pp.run(o);
      return { was, is: seen() };
    }"""
    got = _run({"CSS": ".pop{bottom:80px}", "POP": ROWS + own + styled + LAST}, ask=ask)
    assert got["was"] == got["is"]
