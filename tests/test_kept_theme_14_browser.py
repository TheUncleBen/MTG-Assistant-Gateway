from __future__ import annotations

import pytest

from .input_room import INPUT_ROOM
from .test_kept_theme_13_browser import SPLIT_WORDS, Site, rect, rects, site, style

pytest.importorskip("playwright")

__all__ = ["site"]


def panel(inner: str, width: int) -> str:
    return f"<div style='width:{width}px'><section class='panel spanel'>{inner}</section></div>"


def groups(count: int) -> str:
    colours = "<fieldset class='fg colors'><legend class='l'>Colours</legend></fieldset>"
    other = "<div class='fg'><span class='l'>Format</span><input></div>"
    return f"<div class='fgrid'>{colours}{other * (count - 1)}</div>"


def test_the_panels_gap_parts_the_sections_inside_its_form(site: Site) -> None:
    page = site(
        panel(
            "<form><div class='srow'>Name</div><div class='fgrid'><div class='fg'>One</div></div>"
            "<div class='rbar'>Count</div></form>",
            600,
        )
    )
    name, grid, bar = rects(page, "main .spanel form > div")
    assert grid["top"] - name["bottom"] == pytest.approx(14, abs=0.5)
    assert bar["top"] - grid["bottom"] == pytest.approx(14, abs=0.5)


def test_a_panel_too_narrow_for_its_words_gives_each_control_the_whole_row(site: Site) -> None:
    page = site(
        panel(
            "<div class='srow'><button class='btn'>Filters</button></div><div class='rbar'>"
            "<span class='cnt'>7 decks</span><button class='btn'>Select</button></div>",
            230,
        )
    )
    for row, controls in (("srow", "*"), ("rbar", ".btn")):
        room = rect(page, f"main .spanel .{row}")["width"]
        for control in rects(page, f"main .spanel .{row} > {controls}"):
            assert control["width"] == pytest.approx(room, abs=1), row


def test_the_card_size_group_fills_its_row_in_a_narrow_panel(site: Site) -> None:
    page = site(
        panel(
            "<div class='rbar'><span class='g cardsize'><span class='sizeseg'>"
            "<button>S</button><button>L</button></span></span></div>",
            230,
        )
    )
    assert rect(page, "main .cardsize")["width"] == pytest.approx(
        rect(page, "main .spanel .rbar")["width"], abs=1
    )


def test_with_four_groups_the_colours_take_a_line_of_their_own(site: Site) -> None:
    page = site(panel(groups(4), 900))
    colours, *rest = rects(page, "main .fgrid > .fg")
    assert colours["width"] == pytest.approx(rect(page, "main .fgrid")["width"], abs=1)
    assert len({round(r["top"]) for r in rest}) == 1 and rest[0]["top"] >= colours["bottom"]


@pytest.mark.parametrize("width", [380, 450])
def test_groups_that_cannot_share_one_line_take_one_each_never_two_and_one(site: Site, width: int) -> None:
    page = site(panel(groups(4), width))
    tops = [round(g["top"]) for g in rects(page, "main .fgrid > .fg")]
    assert len(set(tops)) == 4, tops


@pytest.mark.parametrize("width", [520, 640, 900])
def test_three_short_groups_share_one_line_where_they_fit(site: Site, width: int) -> None:
    page = site(panel(groups(4), width))
    colours, *rest = rects(page, "main .fgrid > .fg")
    assert len({round(r["top"]) for r in rest}) == 1 and rest[0]["top"] >= colours["bottom"]


def test_a_range_box_stays_as_wide_as_its_hint_at_large_text_on_a_phone(site: Site) -> None:
    page = site(
        panel(
            "<div style='width:150px'><div class='range'><input type='number' placeholder='From'>"
            "<span>to</span><input type='number' placeholder='To'></div></div>",
            320,
        ),
        size=(360, 700),
        root=28,
        kind="phone",
    )
    short = page.eval_on_selector_all(
        "main .range input",
        "els => els.filter(e => { const s = getComputedStyle(e), c = document.createElement('canvas')"
        ".getContext('2d'); c.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;"
        " return " + INPUT_ROOM + "(e)"
        " < c.measureText(e.placeholder).width; }).map(e => e.placeholder)",
    )
    assert short == []


@pytest.mark.parametrize("width", [720, 760, 820])
def test_the_match_drop_down_holds_its_longest_choice_beside_the_pills_or_goes_under(
    site: Site, width: int
) -> None:
    pill = "<label class='tog'><input type='checkbox'><span>Colourless</span></label>"
    page = site(
        panel(
            "<div class='fgrid'><fieldset class='fg colors'><div class='in'>"
            f"<div class='pills' style='display:flex;flex-wrap:wrap'>{pill * 6}</div>"
            "<span class='slot'><select style='width:100%'><option>Including these</option></select></span>"
            "</div></fieldset></div>",
            width,
        )
    )
    size = float(style(page, "main .slot", "font-size")[:-2])
    assert rect(page, "main .slot")["width"] >= 12 * size - 0.5
    assert page.eval_on_selector("main .colors .in", SPLIT_WORDS) == []
