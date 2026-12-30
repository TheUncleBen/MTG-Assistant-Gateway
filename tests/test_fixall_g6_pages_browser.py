from __future__ import annotations

import pytest

from .test_look_points_browser import site, visit
from .waits import expect, redrawn, settled

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

RECT = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"


@pytest.mark.parametrize("width", [673, 884, 1280])
def test_clear_filters_shares_the_row_of_the_sort_box_without_a_match(visit, width: int) -> None:
    rows_ = {}
    for name in ("sample&owner=alice", "zzzznone"):
        page = visit(f"/search?name={name}", width, 2, touch=width < 1200)
        sort = page.locator(".rbar .g.sort").evaluate(RECT)
        clear = page.locator(".rbar .clr").evaluate(RECT)
        bar = page.locator(".rbar").evaluate(RECT)
        rows_[name] = abs(sort[1] - clear[1]) <= 1 and sort[2] <= clear[0]
        assert clear[2] <= bar[2] + 1 and sort[0] >= bar[0] - 1
    assert all(rows_.values()), rows_


TILES = """() => [...document.querySelectorAll('ul.folderlist .folder a')]
  .filter(a => a.offsetWidth).map(a => { const first = a.querySelector('svg, .ico') || a.firstElementChild;
  return [Math.round(a.getBoundingClientRect().top), first.getBoundingClientRect().top]; })"""


TOPS = """() => [...document.querySelectorAll('ul.folderlist .folder a')].filter(a => a.offsetWidth).map(a =>
  [a.matches(".wide-word"),
  a.getBoundingClientRect().top, a.querySelector('.ic').getBoundingClientRect().top])"""


@pytest.mark.parametrize("width", [560, 600, 640])
def test_folder_tiles_of_one_row_start_at_one_height(visit, width: int) -> None:
    page = visit("/decks", width)
    page.evaluate(
        """() => { const a = document.querySelectorAll('ul.folderlist .folder a .name');
          a[0].textContent = 'Archiveddecksnolongerplayedbutkeptforreference';
          a[1].textContent = a[0].textContent + ' and one more line of words here'; }"""
    )
    redrawn(page)
    first, second = page.evaluate(TOPS)[:2]
    assert first[0] and second[0] and first[1] == second[1], (first, second)
    assert abs(first[2] - second[2]) <= 1, (first, second)


@pytest.mark.parametrize("text", [1, 2])
def test_search_all_decks_fills_its_row_in_the_precons_sheet(visit, text: int) -> None:
    page = visit("/precons", 412, text)
    page.locator(".spanel .sp-open:visible").first.click()
    settled(page)
    line = page.locator(".sp-xlink-sm")
    button, room = line.locator(".btn").evaluate(RECT), line.evaluate(RECT)
    assert button[0] - room[0] <= 1 and room[2] - button[2] <= 1, (button, room)


def test_the_open_this_deck_hint_comes_back_for_the_same_number(visit) -> None:
    page = visit("/search", 1280, touch=False)
    field, hint = page.locator("#s-name"), page.locator(".openhint")
    for _ in range(3):
        field.fill("42")
        expect(hint).to_contain_text("Archidekt deck 42")
        field.fill("")
        expect(hint).to_have_count(0)
