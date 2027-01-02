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


@pytest.mark.parametrize("width", [800, 840, 880])
def test_folder_tiles_of_one_row_start_at_one_height(visit, width: int) -> None:
    page = visit("/decks", width)
    page.evaluate(
        """() => { document.documentElement.dataset.cardSize = 's';
          const a = document.querySelectorAll('ul.folderlist .folder a .name');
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


def _order(page) -> list[list[str]]:
    return page.evaluate(
        """() => { const rows = {}, b = document.querySelector('.rbar');
        for (const [n, s] of [['count', '.cnt'], ['view', '.segc'], ['size', '.size'], ['sort', '.g.sort']]) {
          const e = b.querySelector(':scope > ' + s); if (!e || !e.offsetWidth) continue;
          const r = e.getBoundingClientRect(), y = Math.round((r.top + r.height / 2) / 12);
          (rows[y] = rows[y] || []).push([r.left, n]); }
        return Object.keys(rows).sort((a, b) => a - b)
          .map(y => rows[y].sort((a, b) => a[0] - b[0]).map(p => p[1])); }"""
    )


@pytest.mark.parametrize("width", [412, 600, 673, 1280])
def test_a_members_decks_have_their_controls_in_the_order_of_search(visit, width: int) -> None:
    search, member = (visit(p, width, touch=width < 1200) for p in ("/search?owner=alice", "/users/alice"))
    assert _order(search) == _order(member)


@pytest.mark.parametrize("width", [884, 940, 984, 1024])
def test_how_the_colors_match_ends_where_the_other_rows_end(visit, width: int) -> None:
    page = visit("/search", width)
    mode = page.locator(".fg.colors .slot").evaluate(RECT)
    assert abs(mode[2] - page.locator("#s-owner").evaluate(RECT)[2]) <= 1


def test_search_all_decks_has_the_decks_picture(visit) -> None:
    page = visit("/precons", 1280, touch=False)
    drawn = page.evaluate("() => window.MtgMenu.icon('decks').innerHTML.match(/ d=[^>/]+/g).length")
    here = page.evaluate(
        "() => [...document.querySelectorAll('.xlink, .sp-xlink-sm .btn')]"
        ".map(a => a.querySelectorAll('path').length)"
    )
    assert drawn == 2 and here == [2, 2]


FOLLOW = """() => { const b = document.createElement('button');
  const s = document.querySelector('.profile .social');
  b.type = 'button'; b.className = 'btn soc';
  b.innerHTML = '<svg width="16" height="16"></svg><span>Follow</span>';
  s.prepend(b); }"""


ONE_ROW = {(412, 1), (600, 1), (673, 1), (884, 1), (1280, 1), (884, 2)}


@pytest.mark.parametrize(
    ("width", "text"), sorted(ONE_ROW | {(320, 1), (320, 2), (412, 2), (673, 2), (720, 2)})
)
def test_follow_and_the_archidekt_profile_are_equally_wide(visit, width: int, text: int) -> None:
    page = visit("/users/alice", width, text)
    page.evaluate(FOLLOW)
    redrawn(page)
    parts = page.locator(".profile .social > :is(.btn, .soc)")
    first, second = parts.evaluate_all(f"es => es.map({RECT})")
    assert abs((first[2] - first[0]) - (second[2] - second[0])) <= 1, (first, second)
    assert (abs(first[1] - second[1]) <= 1) == ((width, text) in ONE_ROW), (first, second)
    assert max(first[2], second[2]) <= page.locator(".profile").evaluate(RECT)[2] + 1
    page.evaluate(
        """() => { const p = document.createElement('p'); p.className = 'note';
          p.textContent = 'You follow this member on Archidekt now, and the list was updated.';
          document.querySelector('.profile .social').append(p); }"""
    )
    redrawn(page)
    again = parts.evaluate_all(f"es => es.map({RECT})")
    assert [round(p[2] - p[0]) for p in again] == [round(p[2] - p[0]) for p in (first, second)]
