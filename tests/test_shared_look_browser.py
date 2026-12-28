from __future__ import annotations

import pytest

from .test_look_points_browser import site, visit
from .waits import redrawn

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

ROOT = "(t) => { document.documentElement.style.fontSize = 14 * t + 'px'; }"
TICKS = """() => [...document.querySelectorAll('input[type=checkbox], input[type=radio], .radio')]
  .filter((e) => getComputedStyle(e).opacity !== '0').map((e) => e.getBoundingClientRect()).filter((r) => r.width > 8).map((r) => [r.width, r.height])"""
TICKED = [
    ("/watchlist", ""),
    ("/proposals", ""),
    ("/admin/settings", ""),
    ("/account/assistants/default", ""),
    ("/collection?view=list", "Select"),
    ("/collection?view=list", "Add cards"),
    ("/decks?view=list", "Select"),
]


@pytest.mark.parametrize(("path", "press"), TICKED)
def test_every_tick_box_is_20_px_and_doubles_with_the_text(visit, path: str, press: str) -> None:
    page = visit(path, 1280, touch=False)
    if press:
        page.locator(f"main :is(button, a, summary):visible:has-text('{press}')").first.click()
        redrawn(page)
    small = page.evaluate(TICKS)
    assert small and all(size == [20, 20] for size in small), small
    page.evaluate(ROOT, 2)
    redrawn(page)
    large = page.evaluate(TICKS)
    assert large and all(size == [40, 40] for size in large), large


MODES = """() => [...document.querySelectorAll('.mode-opt')].filter((o) => o.checkVisibility()).map((o) => {
  const s = o.querySelector('details.mode-info > summary'), a = o.getBoundingClientRect();
  if (!s || s.parentElement.open) return 0;
  return Math.round(s.getBoundingClientRect().bottom - a.bottom); })"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [360, 1280])
def test_a_modes_info_button_stays_inside_its_row(visit, width: int, text: int) -> None:
    page = visit("/account/assistants/default", width, text)
    over = page.evaluate(MODES)
    assert over and max(over) <= 0, over
