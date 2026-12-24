from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PIL import Image

from .test_kept_deckpage_6_browser import BOX, chromium, opener, seed
from .test_printing_picker_browser import Server

pytest.importorskip("playwright")

__all__ = ["chromium"]


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = Server(tmp_path_factory.mktemp("vd04c"))
    seed(s)
    s.start()
    try:
        yield opener(chromium, s, s.sign_in_and_link())
    finally:
        s.stop()


TILES = "ul.decklist > li.deck"


def tiles(page: Any) -> list[dict[str, dict[str, float] | None]]:
    page.locator(TILES).first.wait_for()
    parts = {"a": "a", "thumb": ".thumb", "info": ".info", "tags": ".tags", "kebab": ".kebab"}
    out = []
    for i in range(page.locator(TILES).count()):
        tile = page.locator(TILES).nth(i)
        out.append(
            {
                k: tile.locator(sel).evaluate(BOX) if tile.locator(sel).count() else None
                for k, sel in parts.items()
            }
        )
    return out


@pytest.mark.parametrize(("width", "zoom"), [(320, 100), (320, 200), (1366, 100)])
def test_a_long_deck_name_never_widens_its_tile_and_scrolls_the_page_sideways(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/decks?view=grid", width, zoom=zoom) as page:
        grid = page.locator("ul.decklist").evaluate(BOX)
        seen = tiles(page)
        assert len(seen) == 2
        assert all(t["a"]["x"] >= grid["x"] - 1 and t["a"]["r"] <= grid["r"] + 1 for t in seen), (grid, seen)
        assert page.evaluate(
            "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"
        )


INITIAL = """e => { const g = document.createRange(); g.selectNodeContents(e);
  const c = document.createElement('canvas').getContext('2d'), s = getComputedStyle(e);
  c.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
  const r = g.getBoundingClientRect(), m = c.measureText(e.textContent);
  const base = r.top + (r.height - m.fontBoundingBoxAscent - m.fontBoundingBoxDescent) / 2
    + m.fontBoundingBoxAscent;
  const t = e.closest('.thumb').getBoundingClientRect();
  return {x: r.left - t.left, w: r.width, top: base - m.actualBoundingBoxAscent - t.top,
    base: base - t.top}; }"""


def luminance(pixel: tuple[int, ...]) -> float:
    def channel(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(pixel[0]) + 0.7152 * channel(pixel[1]) + 0.0722 * channel(pixel[2])


def shot(thumb: Any) -> Any:
    return Image.open(io.BytesIO(thumb.screenshot(animations="disabled"))).convert("RGB")


@pytest.mark.parametrize("view", ["grid", "list"])
def test_in_the_light_theme_a_tile_without_art_keeps_its_initial_readable_down_to_its_foot(
    at: Callable[..., Any], view: str
) -> None:
    with at(f"/decks?view={view}", 1366) as page:
        page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
        thumb = page.locator(f"{TILES} .thumb.noart").first
        thumb.scroll_into_view_if_needed()
        ink = thumb.locator(".ini").evaluate(INITIAL)
        drawn = shot(thumb)
        thumb.locator(".ini").evaluate("e => { e.style.visibility = 'hidden'; }")
        behind = shot(thumb)
        rows = []
        for y in range(int(ink["top"]) + 2, int(ink["base"]) - 1):
            pairs = [
                (drawn.getpixel((x, y)), behind.getpixel((x, y)))
                for x in range(int(ink["x"]), int(ink["x"] + ink["w"]))
            ]
            marked = [(luminance(a) + 0.05) / (luminance(b) + 0.05) for a, b in pairs if sum(a) - sum(b) > 60]
            if marked:
                rows.append(max(marked))
        assert len(rows) > 8 and min(rows) >= 3.0, rows


@pytest.mark.parametrize(("width", "zoom"), [(320, 100), (600, 200), (1366, 100)])
def test_a_deck_name_shows_whole_however_long(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/decks?view=grid", width, zoom=zoom) as page:
        name = page.locator(f"{TILES} .name", has_text="Copy of")
        assert name.evaluate(
            "e => e.scrollHeight <= e.clientHeight + 1 && e.scrollWidth <= e.clientWidth + 1"
        )


LOOK = "e => [getComputedStyle(e).color, getComputedStyle(e).backgroundColor]"


@pytest.mark.parametrize("width", [600, 720, 1366])
def test_the_decks_menu_button_keeps_one_look_and_stays_off_the_picture_in_a_narrow_tile(
    at: Callable[..., Any], width: int
) -> None:
    with at("/decks?view=grid", 1366) as page:
        usual = page.locator(f"{TILES} > .kebab").first.evaluate(LOOK)
    with at("/decks?view=grid", width, zoom=200) as page:
        for tile in tiles(page):
            assert tile["kebab"]["y"] >= tile["thumb"]["b"] - 1, tile
        assert page.locator(f"{TILES} > .kebab").first.evaluate(LOOK) == usual


def test_in_the_list_at_large_text_a_decks_words_go_under_its_picture(at: Callable[..., Any]) -> None:
    with at("/decks?view=list", 390, zoom=200) as page:
        for tile in tiles(page):
            assert tile["info"]["y"] >= tile["thumb"]["b"] - 1, tile
            assert abs(tile["info"]["x"] - tile["thumb"]["x"]) <= 1, tile


@pytest.mark.parametrize(("width", "under"), [(700, True), (900, True), (1366, False)])
def test_in_the_list_tags_go_under_the_name_the_whole_row_wide_where_the_row_is_narrow(
    at: Callable[..., Any], width: int, under: bool
) -> None:
    with at("/decks?view=list", width) as page:
        tile = next(t for t in tiles(page) if t["tags"] and t["tags"]["h"])
        tags, info, row = tile["tags"], tile["info"], tile["a"]
        assert (tags["y"] >= info["b"] - 1) is under, tile
        assert (tags["w"] >= row["w"] * 0.9) is under, tile
