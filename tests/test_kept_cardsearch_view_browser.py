from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .input_room import INPUT_ROOM
from .test_cardsearch_browser import CATALOG
from .test_kept_binder_hub_browser import box, boxes, build, chromium, opener, serving, sign_in
from .waits import expect, frame, settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

LONG_COST = "{W}{U}{B}{R}{G}{C}{X}{2}{W}{U}{B}{R}{G}{C}"
STAND_IN = (
    "Zed Asmoranomardicadaistinaculdacar, Keeper of the Underworld Cookbook "
    "and of Every Unfinished Banquet Beyond the Western Marches"
)
CARDS = {
    "Zed Plain": ("", False),
    "Zed Many Pips": (LONG_COST, False),
    "Zed Talisman of Unity": ("{G}{G}{U}{G}{G}{U}", False),
    STAND_IN: ("{1}{B}", True),
}


def _add_cards(s: Any) -> None:
    tower = next(c for c in s.sf.cards if c["name"] == "Command Tower")
    for i, (name, (cost, no_picture)) in enumerate(CARDS.items()):
        card = copy.deepcopy(tower)
        card.update(
            id=f"00000000-0000-4000-9000-{i:012d}",
            oracle_id=f"00000000-0000-4000-9100-{i:012d}",
            name=name,
            collector_number=str(500 + i),
            mana_cost=cost,
        )
        if no_picture:
            card.pop("image_uris", None)
            card.pop("card_faces", None)
        s.sf.extra_cards.append(card)


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("vd00c"))
    s.sf.catalog = CATALOG
    _add_cards(s)
    with serving(s):
        yield opener(chromium, s, sign_in(s))


def _filters(page: Any) -> None:
    if not page.locator("#cs-more-filters").is_visible():
        page.locator(".spanel .fbtn.sp-open").click()
    settled(page)


def _more_filters(page: Any) -> None:
    _filters(page)
    page.locator("#cs-more-filters > summary").click()
    settled(page)
    frame(page)


def _tile(name: str) -> str:
    return f'#cardgrid .cc:has(.pic[aria-label^="{name}:"])'


HINTS = (
    """() => [...document.querySelectorAll('.cs-panel .fg.mv .range input')].map(i => {
  const s = getComputedStyle(i), c = document.createElement('canvas').getContext('2d');
  c.font = `${s.fontStyle} ${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  const room = """
    + INPUT_ROOM
    + """(i);
  return [i.placeholder, Math.round(c.measureText(i.placeholder).width), Math.round(room)];
})"""
)


@pytest.mark.parametrize(("width", "zoom"), [(320, 100), (320, 200), (1280, 200)])
def test_each_mana_value_box_holds_its_hint_whole(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/cards?q=zed", width, zoom=zoom) as page:
        _filters(page)
        hints = page.evaluate(HINTS)
        assert [h[0] for h in hints] == ["From", "To"]
        assert all(need <= room for _, need, room in hints), hints


@pytest.mark.parametrize("zoom", [100, 200])
def test_the_rows_of_three_controls_take_the_whole_grid_and_add_no_column(
    at: Callable[..., Any], zoom: int
) -> None:
    with at("/cards?q=zed", 700, zoom=zoom) as page:
        _more_filters(page)
        grid = box(page, "#cs-more-filters > .cs-grid")
        field = box(page, "#cs-more-filters > .cs-grid > .field")
        for row in boxes(page, "#cs-more-filters > .cs-grid > .rowset"):
            assert abs(row["w"] - grid["w"]) <= 1
        if zoom == 200:
            assert abs(field["w"] - grid["w"]) <= 1


def test_add_a_format_wraps_inside_its_column_at_large_text(at: Callable[..., Any]) -> None:
    with at("/cards?q=zed", 320, zoom=200) as page:
        _filters(page)
        column = box(page, ".spanel .fmtrow .body")
        add = box(page, ".spanel .fmtrow .add-row")
        assert add["x"] >= column["x"] - 0.5 and add["r"] <= column["r"] + 0.5
        cut = page.eval_on_selector(".spanel .fmtrow .add-row", "e => e.scrollWidth - e.clientWidth")
        assert cut <= 0


@pytest.mark.parametrize("width", [390, 1280])
def test_every_filter_tick_is_a_44px_row_of_its_own_words(at: Callable[..., Any], width: int) -> None:
    with at("/cards?q=zed", width) as page:
        _more_filters(page)
        ticks = boxes(page, ".cs .checks label")
        assert len(ticks) == 4
        assert all(t["h"] >= 43.5 for t in ticks), ticks


def test_a_long_name_breaks_inside_its_pictures_stand_in(at: Callable[..., Any]) -> None:
    with at("/cards?q=zed", 390) as page:
        tile = _tile(STAND_IN)
        picture = box(page, f"{tile} .pic")
        inside = page.eval_on_selector(
            f"{tile} .ph",
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " return [...r.getClientRects()].map(q => [q.left, q.right]); }",
        )
        assert len(inside) >= 3
        assert all(a >= picture["x"] and b <= picture["r"] for a, b in inside), (inside, picture)


def test_a_stand_in_at_large_text_keeps_the_pictures_size_and_its_words_inside(
    at: Callable[..., Any],
) -> None:
    with at("/cards?q=zed", 1440, zoom=200) as page:
        tile = _tile(STAND_IN)
        picture = box(page, f"{tile} .pic")
        words = page.eval_on_selector(
            f"{tile} .ph",
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " const q = r.getBoundingClientRect(); return [q.top, q.bottom]; }",
        )
        plain = box(page, f"{_tile('Zed Plain')} .pic")
        assert (picture["w"], picture["h"]) == pytest.approx((plain["w"], plain["h"]), abs=1)
        assert words[0] >= picture["y"] and words[1] <= picture["b"], (words, picture)


def test_a_mana_cost_keeps_one_line_so_the_tiles_stay_level(at: Callable[..., Any]) -> None:
    with at("/cards?q=zed+-asmor+-talisman", 1280) as page:
        assert page.locator("#cardgrid .cc").count() == 2
        assert page.locator("#cardgrid .nm.wide-word").count() == 0
        pips = boxes(page, f"{_tile('Zed Many Pips')} .mana > *")
        assert len(pips) >= 8
        assert max(p["y"] for p in pips) - min(p["y"] for p in pips) <= 1
        types = [t["y"] for t in boxes(page, "#cardgrid .ty")]
        assert len(types) == 2 and max(types) - min(types) <= 0.5, types


def _wide(page: Any) -> None:
    expect(page.locator("#cardgrid .nm.wide-word").first).to_be_visible()
    frame(page)
    settled(page)


def test_a_name_too_long_beside_the_menu_takes_the_row_and_its_pips_wrap_uncut(
    at: Callable[..., Any],
) -> None:
    with at("/cards?q=zed", 720, zoom=200) as page:
        _wide(page)
        tile = _tile("Zed Talisman of Unity")
        row = box(page, f"{tile} .nm")
        name = box(page, f"{tile} .nm > span:first-child")
        menu = box(page, f"{tile} .nm .kebab")
        assert abs(name["w"] - row["w"]) <= 1
        words = page.locator(f"{tile} .nm > span:first-child").evaluate(
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " return [...r.getClientRects()].map(q => [q.right, q.bottom]); }"
        )
        assert menu["y"] + menu["h"] / 2 >= name["b"]
        assert all(right <= menu["x"] + 1 or low <= menu["y"] + 1 for right, low in words), (words, menu)
        for card in ("Zed Talisman of Unity", "Zed Many Pips"):
            mana = box(page, f"{_tile(card)} .mana")
            pips = boxes(page, f"{_tile(card)} .mana > *")
            for pip in pips:
                assert pip["r"] <= mana["r"] + 0.5 and pip["b"] <= mana["b"] + 0.5, (card, pip, mana)
            assert len({round(p["y"]) for p in pips}) == (2 if len(pips) > 6 else 1), card


def test_on_a_tile_narrow_for_large_text_add_to_deck_stays_inside_its_button(at: Callable[..., Any]) -> None:
    with at("/cards?q=zed", 1440, zoom=200) as page:
        page.locator(".sizeseg button").filter(has_text=re.compile("^S$")).locator(
            "visible=true"
        ).first.click()
        expect(page.locator("html[data-card-size=s]")).to_have_count(1)
        settled(page)
        labels = page.eval_on_selector_all(
            "#cardgrid .add",
            "l => l.map(b => { const s = b.querySelector('span'), q = s.getBoundingClientRect(),"
            " o = b.getBoundingClientRect();"
            " return [o.width, q.left - o.left, o.right - q.right, s.scrollWidth - s.clientWidth]; })",
        )
        assert len(labels) == 4
        assert all(w < 220 for w, *_ in labels), labels
        assert all(left >= 0 and right >= 0 and cut <= 0 for _, left, right, cut in labels), labels


@pytest.mark.parametrize(("width", "zoom", "stacked"), [(390, 100, False), (390, 200, True)])
def test_a_box_too_narrow_for_count_beside_category_stacks_them(
    at: Callable[..., Any], width: int, zoom: int, stacked: bool
) -> None:
    with at("/cards?q=zed", width, zoom=zoom) as page:
        page.locator(f"{_tile('Zed Plain')} .add").click()
        page.locator(".addsheet.open .two").wait_for(state="visible")
        settled(page)
        count, category = boxes(page, ".addsheet .two > *")[:2]
        assert (category["y"] >= count["b"] - 1) is stacked
        assert (abs(category["x"] - count["x"]) <= 1) is stacked
