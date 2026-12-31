from __future__ import annotations

import pytest

from mtg_gateway import theme
from mtg_gateway.account_hub import HUB_CSS

from .test_kept_topbar_4_browser import LINES, browser, frames, small

pytest.importorskip("playwright")

__all__ = ["browser", "small"]


def group(ident: str, value: str) -> str:
    return (
        "<div class='ygrp' style='width:300px'><div class='rows'>"
        f"<div class='yrow' id='{ident}'><span class='lbl'>Name</span><span class='val'>{value}</span>"
        "</div></div></div>"
    )


BESIDE = """r => r.querySelector('.val').getBoundingClientRect().left
  >= r.querySelector('.lbl').getBoundingClientRect().right - 1"""


@pytest.mark.parametrize(
    ("other", "beside"),
    [("Off", True), ("a value far too long to sit beside the name of its row in a box this narrow", False)],
    ids=["all-fit-so-all-sit-beside", "one-group-stacks-so-every-group-stacks"],
)
def test_the_groups_on_a_page_choose_one_look_together(small, other: str, beside: bool) -> None:
    page = small(group("first", "On") + group("second", other), theme.CSS + HUB_CSS)
    assert page.locator("#first").evaluate(BESIDE) is beside


def test_in_the_app_a_forms_save_sits_at_the_end_of_its_headings_row(small) -> None:
    body = (
        "<div class='ui-head'><h1>Alerts</h1></div><form><input name='price'><p>Some help text</p>"
        "<div class='form-save'><button style='width:auto'>Save</button></div></form>"
    )
    page = small(body, theme.CSS, cls="app")
    title = page.locator("h1").bounding_box()
    save = page.get_by_role("button", name="Save").bounding_box()
    head = page.locator(".ui-head").bounding_box()
    assert save["x"] >= title["x"] + title["width"]
    assert save["y"] < title["y"] + title["height"] and title["y"] < save["y"] + save["height"]
    assert save["x"] + save["width"] >= head["x"] + head["width"] - 4


TITLE = "Winter Castle Marble Garden Harbor"
HEADS = {
    "home": (
        "<div class='home'><div class='hero' id='h'>"
        f"<h1>{TITLE}</h1><button class='btn' style='width:auto'>New deck</button></div></div>"
    ),
    "page": (
        f"<div class='ui-head phead' id='h'><h1>{TITLE}</h1>"
        "<div class='acts'><button style='width:auto'>Save it now</button></div></div>"
    ),
}

PLACED = """h => {
  const t = h.querySelector('h1').getBoundingClientRect();
  const b = h.querySelector('button').getBoundingClientRect();
  return {under: b.top >= t.bottom - 2, title: t.width, head: h.getBoundingClientRect().width};
}"""


@pytest.mark.parametrize("head", HEADS, ids=["home-greeting-and-new-deck", "a-page-head"])
def test_a_squeezed_title_gets_its_whole_row_and_takes_the_action_back_when_wide(small, head: str) -> None:
    page = small(
        f"<div id='w' style='width:300px'>{HEADS[head]}</div>",
        theme.CSS + "h1{font:32px/1.2 monospace !important}",
        width=1000,
    )
    narrow = page.locator("#h").evaluate(PLACED)
    assert narrow["under"] and narrow["title"] == pytest.approx(narrow["head"], abs=1), narrow
    page.locator("#w").evaluate("w => { w.style.width = '950px'; }")
    frames(page)
    assert not page.locator("#h").evaluate(PLACED)["under"]


ROW = (
    ".nm{display:flex;font:16px/20px monospace}.nm > span:first-child{flex:1 1 0;min-width:0}"
    ".nm > .mana{flex:none}.nm > .kebab{flex:none;width:40px;height:20px;padding:0}"
    ".nm.wide-word{flex-wrap:wrap}.nm.wide-word > span:first-child{flex:0 0 100%}"
)
WORD = "Asmoranomardicadaistina"
ANYWHERE = ".nm > span:first-child{overflow-wrap:anywhere}"


def card(name: str, row: int, mana: int, ident: str = "r", extra: str = "") -> str:
    return (
        f"<div class='nm' id='{ident}' style='width:{row}px'><span>{name}</span>"
        f"<span class='mana' style='width:{mana}px'>m</span>{extra}</div>"
    )


def grid(*rows: str) -> str:
    return f"<div class='cardgrid'>{''.join(rows)}</div>"


def own_line(page, ident: str = "r") -> bool:
    return page.locator(f"#{ident}").evaluate(
        "r => r.children[1].getBoundingClientRect().top >= r.children[0].getBoundingClientRect().bottom - 1"
    )


@pytest.mark.parametrize(
    ("name", "row", "mana", "css", "moves"),
    [
        (WORD, 300, 150, ANYWHERE, True),
        (WORD, 180, 50, ANYWHERE, False),
        ("Theorycrafted", 250, 150, "", True),
        ("ab", 130, 100, ".nm > span:first-child{flex:0 0 80px}", True),
        ("aaaa bbbb cccc dddd eeee ffff", 250, 170, "", True),
    ],
    ids=[
        "a-word-the-row-can-hold-is-not-broken",
        "a-word-longer-than-the-row-stays-beside",
        "a-word-running-out-of-its-box",
        "pieces-that-cannot-fit-beside-each-other",
        "a-name-squeezed-to-a-word-a-line",
    ],
)
def test_a_name_takes_its_own_line_only_when_that_helps(
    small, name: str, row: int, mana: int, css: str, moves: bool
) -> None:
    page = small(grid(card(name, row, mana)), ROW + css)
    assert own_line(page) is moves
    if moves and " " in name:
        assert page.locator("#r > span").first.evaluate(LINES) <= 2


@pytest.mark.parametrize(
    ("style", "moves"),
    [("margin-right:-6px", False), ("position:relative;left:6px", True)],
    ids=["set-into-the-edge-on-purpose", "really-past-the-edge"],
)
def test_a_piece_drawn_past_the_edge_by_its_own_negative_margin_still_fits(
    small, style: str, moves: bool
) -> None:
    kebab = f"<button class='kebab' style='{style}'>k</button>"
    page = small(grid(card("ab", 200, 50, extra=kebab)), ROW)
    assert own_line(page) is moves


def test_a_moved_name_leaves_the_other_rows_of_its_list_as_they_are(small) -> None:
    page = small(grid(card(WORD, 300, 150), card("Forest", 300, 150, "short")), ROW + ANYWHERE)
    assert own_line(page) and not own_line(page, "short")


def test_a_tags_hyphenated_name_is_kept_whole_while_the_row_has_room(small) -> None:
    body = (
        "<ul class='colllist'><div class='tr row' data-card='Forest' style='width:400px'><div class='cardc'>"
        "<div class='tagrow'><span class='t'>card-draw-engine</span></div></div></div></ul>"
    )
    css = (
        ".row{font:16px/20px monospace}.cardc{width:100px}.wide-word .cardc{width:auto}"
        ".t{display:inline-block;overflow-wrap:break-word;max-width:100%}"
    )
    page = small(body, css)
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    frames(page)
    frames(page)
    assert page.locator(".t").evaluate(LINES) == 1


def resize(page, width: int) -> None:
    page.locator("#r").evaluate("(r, w) => { r.style.width = w + 'px'; }", width)
    frames(page)
    frames(page)


def test_a_moved_name_stays_moved_until_its_row_widens_by_more_than_16_px(small) -> None:
    page = small(grid(card(WORD, 365, 150)), ROW + ANYWHERE)
    assert own_line(page)
    resize(page, 377)
    assert own_line(page)
    resize(page, 420)
    assert not own_line(page)


def test_a_name_that_keeps_its_row_moved_is_not_undone_by_the_rows_other_name(small) -> None:
    body = (
        "<ul class='colllist'><li class='tr row' id='r' style='width:300px'><div class='cardc'>"
        f"<span class='name'>{WORD}</span><div class='tagrow'><span class='t'>ramp</span></div>"
        "</div></li></ul>"
    )
    css = (
        "li{list-style:none;font:16px/20px monospace}.name{display:block;width:150px;overflow-wrap:anywhere}"
        ".wide-word .name{width:auto}"
    )
    page = small(body, css)
    assert page.locator(".name").evaluate(LINES) == 1
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    frames(page)
    frames(page)
    assert page.locator(".name").evaluate(LINES) == 1


KEBAB = "<button class='kebab'>k</button>"
LAND = grid(
    f"<div class='nm' id='r' style='width:200px'><span>{WORD[:18]}</span>{KEBAB}</div>"
    "<div id='line' style='width:200px;font:16px/20px monospace'>Legendary Land Forest Island</div>"
)
DECK = (
    "<ul class='decklist grid'><li class='deck' id='r' style='width:200px;list-style:none'>"
    f"<div class='info'><div class='name' style='overflow-wrap:anywhere;width:150px'>{WORD}</div>"
    "<div id='line' style='font:16px/20px monospace'>Commander</div></div>"
    f"{KEBAB}</li></ul>"
)
TRAIL_CSS = (
    theme.CSS
    + ROW
    + ANYWHERE
    + ".deck.wide-word .name{width:auto !important}.cardgrid .nm{max-width:none !important}"
)

AT_END = """k => {
  const line = document.getElementById('line'), l = line.getBoundingClientRect();
  const tile = line.closest('.cardgrid') ? document.getElementById('r') : line;
  const edge = tile.getBoundingClientRect().right;
  const q = k.getBoundingClientRect();
  const range = document.createRange(); range.selectNodeContents(line);
  const mid = (q.top + q.bottom) / 2;
  return {first: mid > l.top && mid < l.top + 20, end: Math.abs(q.right - edge) <= 2,
    clear: [...range.getClientRects()].every(r => r.right <= q.left + 1 || r.top >= q.bottom - 1
      || r.bottom <= q.top + 1)};
}"""


@pytest.mark.parametrize("body", [LAND, DECK], ids=["a-land-without-a-mana-cost", "a-deck-tile"])
def test_a_menu_button_under_a_moved_name_ends_the_next_line_and_never_stands_alone(small, body: str) -> None:
    page = small(body, TRAIL_CSS)
    frames(page)
    assert page.locator(".kebab").evaluate(AT_END) == {"first": True, "end": True, "clear": True}


def test_a_widened_row_has_its_menu_button_back_beside_the_name(small) -> None:
    page = small(LAND, TRAIL_CSS)
    kebab = page.locator(".kebab")
    assert kebab.evaluate("k => getComputedStyle(k).position") == "absolute"
    resize(page, 400)
    assert kebab.evaluate("k => getComputedStyle(k).position") != "absolute"
    name, button = page.locator("#r > span").bounding_box(), kebab.bounding_box()
    assert button["x"] >= name["x"] + name["width"] - 1
    assert button["y"] < name["y"] + name["height"]
