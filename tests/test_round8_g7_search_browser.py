from __future__ import annotations

from typing import Any

import pytest

from .test_look_points_browser import site, visit
from .test_round8_g7_pages_browser import BETWEEN, F600, F673, F720, F800, LAPTOP, OPEN, boxes, lines
from .waits import redrawn

pytest.importorskip("playwright")

__all__ = ["site", "visit"]


@pytest.mark.parametrize("width", [F673, F720, F800, OPEN, 1024, LAPTOP, 1920])
def test_a_decks_picture_fills_its_tile(visit: Any, width: int) -> None:
    page = visit("/search?q=a", width, 1, touch=width < LAPTOP)
    tile, picture = (boxes(page, f"ul.decklist.grid > li{s}")[0]["w"] for s in ("", " .thumb"))
    assert tile - picture <= 3, (tile, picture)


@pytest.mark.parametrize("width", [F600, F720, OPEN, LAPTOP])
def test_the_three_sizes_of_a_decks_picture_stay_apart(visit: Any, width: int) -> None:
    seen = [
        boxes(
            visit("/search?q=a", width, 1, touch=width < LAPTOP, size=size),
            "ul.decklist.grid > li .thumb",
        )[0]["w"]
        for size in "sml"
    ]
    assert seen[0] + 20 <= seen[1] and seen[1] + 20 <= seen[2], seen


@pytest.mark.parametrize("count", ["1 deck", "8 decks", "1,204 decks"])
def test_the_count_of_decks_keeps_clear_of_the_switch_on_a_laptop(visit: Any, count: str) -> None:
    page = visit("/search?q=a", LAPTOP, 2, touch=False)
    page.evaluate("(t) => { document.querySelector('.rbar .cnt').textContent = t; }", count)
    redrawn(page)
    number, view = boxes(page, ".rbar .cnt")[0], boxes(page, ".rbar .view")[0]
    assert view["x"] - number["r"] >= 20 or view["y"] >= number["b"] - 1, (number, view)
    assert len(lines(boxes(page, ".rbar > :is(.sort,.view,.size,.clr)"))) <= 2


@pytest.mark.parametrize("width", [BETWEEN, OPEN, LAPTOP, 1920])
def test_the_order_of_an_empty_search_is_as_wide_as_a_filter(visit: Any, width: int) -> None:
    page = visit("/search?name=zzzz-nothing", width, 1, touch=width < LAPTOP)
    order = boxes(page, ".rbar > .g.sort")[0]["w"]
    filters = [f["w"] for f in boxes(page, ".fgrid > .fg") if f["y"] == boxes(page, ".fgrid > .fg")[-1]["y"]]
    assert 120 <= order <= max(filters) + 1, (order, filters)
