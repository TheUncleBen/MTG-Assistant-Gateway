from __future__ import annotations

import pytest

from .test_kept_theme_2_browser import _box, _lines, _menu, _put, _style, chromium, desk, live, narrow, server
from .waits import redrawn

pytest.importorskip("playwright")

__all__ = ["chromium", "desk", "live", "narrow", "server"]


def test_a_picture_that_failed_stays_hidden_under_its_rows_own_picture_rule(live) -> None:
    _put(
        live,
        "<style>.vc-row img{display:inline-flex}</style><div class='vc-row' style='width:200px;height:200px'>"
        "<img src='/static/no-such.png' alt='Sol Ring'></div>",
    )
    live.wait_for_selector(".vc-row .img-fallback")
    assert _style(live, ".vc-row img", "display")["display"] == "none"


def test_a_thumbnail_too_small_for_a_name_shows_the_plain_tile_only(live) -> None:
    pic = "<div id='{}' style='width:{}px;height:{}px'><img src='/static/no-{}.png' alt='Sol Ring'></div>"
    _put(live, pic.format("small", 40, 56, "a") + pic.format("big", 200, 200, "b"))
    live.wait_for_selector("#small .img-fallback")
    live.wait_for_selector("#big .img-fallback")
    ink = """(sel) => { const r = document.createRange(); r.selectNodeContents(document.querySelector(sel));
      return Math.max(0, ...[...r.getClientRects()].map(q => q.height)); }"""
    assert live.evaluate(ink, "#big .img-fallback") > 8
    assert live.evaluate(ink, "#small .img-fallback") < 1


def test_a_word_wider_than_a_picture_stand_in_breaks_inside_it(desk) -> None:
    _put(
        desk,
        "<div style='width:60px;height:120px'><span class='img-fallback'>unavailable</span></div>",
        big=True,
    )
    spill = desk.evaluate(
        """() => { const s = document.querySelector('.img-fallback'), r = document.createRange();
          r.selectNodeContents(s); const b = s.getBoundingClientRect();
          return Math.max(...[...r.getClientRects()]
            .map(q => Math.max(q.right - b.right, b.left - q.left))); }"""
    )
    assert spill <= 0.5 and _box(desk, ".img-fallback")["width"] <= 60.5, spill


@pytest.mark.parametrize(
    "html",
    [
        pytest.param("<button>{icon}Create</button>", id="button"),
        pytest.param("<a class='btn' href='/x'>{icon}Create</a>", id="link-button"),
        pytest.param("<details><summary>{icon}Ten entries</summary></details>", id="fold-summary"),
        pytest.param("<label>{icon}Search</label>", id="label"),
    ],
)
def test_a_controls_icon_grows_with_its_words_though_a_page_fixes_its_size(desk, html: str) -> None:
    icon = "<svg class='i'></svg>"
    _put(desk, "<style>main svg.i{width:18px;height:18px}</style>" + html.format(icon=icon), big=True)
    words = float(
        desk.evaluate("() => getComputedStyle(document.querySelector('main svg').parentElement).fontSize")[
            :-2
        ]
    )
    got = _box(desk, "main svg")
    assert words > 22 and min(got["width"], got["height"]) >= words * 0.8, (words, got)


def test_a_heads_actions_in_lines_take_the_whole_line_under_the_title(desk) -> None:
    for kind in ("fill-lines", "even-rows"):
        _put(
            desk,
            f"<div class='ui-head phead'><h1>Decks</h1><div class='acts {kind}'>"
            "<button>New</button><button>Import</button></div></div>",
        )
        head, acts, title = (_box(desk, s) for s in (".phead", ".acts", ".phead h1"))
        assert acts["width"] >= head["width"] - 1 and acts["top"] >= title["bottom"] - 1, (kind, acts)


def test_a_buttons_words_stay_on_one_line_in_even_rows(desk) -> None:
    _put(
        desk,
        "<div class='even-rows' style='width:200px'><button>Download every card</button>"
        "<button>Share it</button></div>",
    )
    assert _lines(desk, ".even-rows button") == 1


def test_a_short_menu_item_stays_on_one_line_at_large_text(desk) -> None:
    _put(desk, _menu("<button id='i'>Change printing</button>"), big=True)
    assert _lines(desk, "#i") == 1


def test_a_long_category_name_of_several_words_wraps_inside_the_menu_and_the_window(narrow) -> None:
    name = "Graveyard recursion and reanimation targets for the late game"
    _put(narrow, _menu(f"<button id='i'>{name}</button>"))
    menu = _box(narrow, ".menu")
    assert menu["left"] >= 0 and menu["right"] <= 360, menu
    assert (
        narrow.evaluate(
            "() => { const b = document.querySelector('#i'); return b.scrollWidth - b.clientWidth; }"
        )
        <= 1
    )
    assert _lines(narrow, "#i") > 1


def test_a_hidden_element_is_not_drawn_though_its_own_rule_gives_it_a_display(desk) -> None:
    _put(desk, "<style>main .vc-est{display:inline-block}</style><span class='vc-est' hidden>Est ?</span>")
    assert _style(desk, ".vc-est", "display")["display"] == "none"


def test_a_hyphenated_heading_word_moves_to_the_next_line_in_one_piece(desk) -> None:
    _put(desk, "<h2 style='width:7.5em'>Old snow <span class='hyw'>snap-shots</span></h2>")
    assert _lines(desk, ".hyw") == 1


def test_a_heading_word_that_fits_its_line_is_not_squeezed_to_break_inside(desk) -> None:
    _put(
        desk,
        "<div style='display:flex;width:300px'><h1>Cultivating</h1><div>"
        + "a long line of words that wants all of the room " * 3
        + "</div></div>",
    )
    assert _lines(desk, "main h1") == 1


def test_at_large_text_on_a_phone_a_long_title_word_stays_whole(narrow) -> None:
    _put(narrow, "<h1>Preconstructed</h1>", big=True)
    assert _lines(narrow, "main h1") == 1


def test_at_large_text_on_a_phone_each_side_gives_up_at_most_16px_to_the_gutter(narrow) -> None:
    _put(narrow, "<h1>Decks</h1>", big=True)
    assert _box(narrow, "main h1")["width"] >= 360 - 2 * 16


def test_an_address_in_code_inside_a_sentence_link_has_no_grey_capsule(desk) -> None:
    _put(desk, "<p>Open <a href='/x'><code>example.test/install.md</code></a> then <code>ls</code>.</p>")
    got = _style(desk, "p a code", "background-color", "padding-left", "padding-top")
    assert _style(desk, "p > code", "background-color")["background-color"] != "rgba(0, 0, 0, 0)"
    assert got == {"background-color": "rgba(0, 0, 0, 0)", "padding-left": "0px", "padding-top": "0px"}


@pytest.mark.parametrize("kind", ["text", "password", "email", "search"])
def test_a_text_input_grows_with_the_text(desk, kind: str) -> None:
    heights = []
    for big in (False, True):
        _put(desk, f"<input type='{kind}' value='Fliers'>", big=big)
        heights.append(_box(desk, "main input")["height"])
    assert heights[1] >= heights[0] * 1.5, heights


def test_a_drop_downs_button_inside_a_menu_looks_as_it_does_outside(desk) -> None:
    btn = "<button type='button' class='msel-btn' id='{}'><span class='msel-txt'>Near Mint</span></button>"
    _put(
        desk,
        f"<div style='width:200px'>{btn.format('out')}</div><details class='dd' open><summary>x</summary>"
        f"<div class='menu' style='width:200px'>{btn.format('in')}</div></details>",
    )
    props = ("border-top-width", "border-top-style", "background-color", "padding-left", "padding-right",
             "min-height", "border-top-left-radius")  # fmt: skip
    assert _style(desk, "#in", *props) == _style(desk, "#out", *props)


@pytest.mark.parametrize(
    "where",
    [pytest.param("{}", id="on-a-page"), pytest.param("<div class='menu'>{}</div>", id="in-a-menu")],
)
def test_a_hovered_drop_down_keeps_one_chevron_at_its_right(desk, where: str) -> None:
    btn = "<button type='button' class='msel-btn' style='width:200px'>Any</button>"
    _put(desk, where.format(btn))
    props = ("background-repeat", "background-position", "background-size", "background-image")
    still = _style(desk, ".msel-btn", *props)
    desk.hover(".msel-btn")
    assert desk.evaluate("() => document.querySelector('.msel-btn').matches(':hover')")
    got = _style(desk, ".msel-btn", *props)
    assert got == still and got["background-repeat"] == "no-repeat", (still, got)


@pytest.mark.parametrize("kind", ["ui-seg", "segc"])
def test_a_switch_in_a_row_of_filled_lines_keeps_its_two_parts_side_by_side(live, kind: str) -> None:
    _put(
        live,
        "<div class='fill-lines' style='display:flex;flex-wrap:wrap;width:300px'>"
        f"<span class='{kind}'><button id='bar'>Bar</button><button id='pie'>Pie</button></span>"
        "<button class='btn'>Lands only</button></div>",
    )
    redrawn(live)
    bar, pie = _box(live, "#bar"), _box(live, "#pie")
    assert bar["top"] == pie["top"] and bar["right"] <= pie["left"] and bar["width"] < 150, (bar, pie)
