from __future__ import annotations

import pytest

from .test_round8_g6_boxes_browser import BREWS, DECK, box, pick
from .test_round8_g6_cards_browser import PHONE
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow, picker, site
from .waits import redrawn, resize, settled, sized, still

__all__ = ["browser", "rows", "site"]

PANEL = ".mtgbox[role=dialog]:not([hidden])"
WHOLE = """(s) => { const p = document.querySelector(s), b = p.getBoundingClientRect();
  const field = [...p.querySelectorAll('textarea')].find((e) => e.offsetWidth);
  const seen = [...p.querySelectorAll('.acts button, .acts .btn')].filter((e) => e.offsetWidth)
    .map((e) => e.getBoundingClientRect()).every((r) => r.top >= b.top && r.bottom <= b.bottom);
  return { whole: p.classList.contains('flow'), hidden: field.scrollHeight - field.clientHeight, seen }; }"""
LAST_LINES = """(s) => { const p = document.querySelector(s);
  p.scrollTop = p.scrollHeight;
  const field = [...p.querySelectorAll('textarea')].find((e) => e.offsetWidth).getBoundingClientRect();
  return p.querySelector('.acts').getBoundingClientRect().top - field.bottom; }"""
TITLE = """(s) => { const p = document.querySelector(s), t = p.querySelector('h2').getBoundingClientRect();
  const b = p.getBoundingClientRect();
  return [p.scrollTop, t.top - b.top, b.bottom - t.bottom]; }"""
ROWS = """() => { const body = document.createElement('div');
  for (let n = 0; n < 40; n++) {
    const p = document.createElement('p');
    p.textContent = 'Row ' + n; p.style.cssText = 'margin:0 0 6px;height:37px';
    body.append(p);
  }
  window.MtgBox.open({ title: 'Rows', body, wide: true,
    actions: [window.MtgBox.button('OK', 'primary')] }); }"""
CUT = """(s) => { const p = document.querySelector(s), b = p.querySelector('.body');
  const end = b.getBoundingClientRect().bottom;
  const part = [...b.querySelectorAll('p')].map((e) => e.getBoundingClientRect())
    .filter((r) => r.top < end - 8 && r.bottom > end + 2).length;
  const foot = p.getBoundingClientRect().bottom - p.querySelector('.acts').getBoundingClientRect().bottom;
  return [part, Math.round(foot)]; }"""
CHOICES = """() => { const pane = document.querySelector('.printpick .pppreview').getBoundingClientRect();
  const acts = document.querySelector('.printpick .ppacts').getBoundingClientRect();
  return [...document.querySelectorAll('.printpick .ppfin')].map((e) => e.getBoundingClientRect())
    .filter((r) => r.top < pane.top || r.bottom > acts.top).length; }"""
BUTTONS = """() => { const pane = document.querySelector('.printpick .pppreview').getBoundingClientRect();
  return [...document.querySelectorAll('.printpick .ppacts > *')].filter((e) => e.offsetWidth)
    .map((e) => [e, e.getBoundingClientRect()])
    .filter(([, r]) => r.top < pane.top || r.bottom > pane.bottom + .5)
    .map(([e]) => e.textContent); }"""


@pytest.mark.parametrize("width,height", [(360, 640), (1280, 480)])
def test_a_field_shows_all_its_text_where_the_whole_box_scrolls(browser, rows, width, height) -> None:
    look = PHONE if width < 600 else {}
    with at(browser, rows, "/decks/42/export", width, height, **look) as page:
        grow(page)
        settled(page)
        still(page)
        for down in (0, 900):
            page.evaluate("([s, n]) => { document.querySelector(s).scrollTop = n; }", [PANEL, down])
            now = page.evaluate(WHOLE, PANEL)
            assert now["whole"] and now["hidden"] <= 2 and now["seen"], (down, now)
        assert page.evaluate(LAST_LINES, PANEL) >= 0


@pytest.mark.parametrize("size", ["32px", "36px"])
def test_the_delete_box_opens_at_its_title_at_very_large_text(browser, rows, size: str) -> None:
    with at(browser, rows, BREWS, 360, 780, **PHONE) as page:
        page.evaluate(sized("(size) => { document.documentElement.style.fontSize = size; }"), size)
        pick(page, DECK, "Delete")
        box(page).locator("#mb-typed").wait_for()
        redrawn(page)
        still(page)
        down, top, left = page.evaluate(TITLE, PANEL)
        assert down == 0 and top >= 0 and left > 0, (down, top, left)


def test_a_list_in_a_box_of_a_fixed_height_shows_a_part_of_the_next_row(browser, rows) -> None:
    with at(browser, rows, "/decks", 412, 700, **PHONE) as page:
        page.evaluate(ROWS)
        redrawn(page)
        seen = []
        for height in range(700, 760, 6):
            resize(page, {"width": 412, "height": height})
            redrawn(page)
            seen.append((height, *page.evaluate(CUT, PANEL)))
        assert all(part == 1 and foot <= 20 for _, part, foot in seen), seen


@pytest.mark.parametrize("width", [900, 1280, 1920])
def test_the_watchlist_buttons_are_in_sight_in_a_low_window(browser, site, width: int) -> None:
    with at(browser, site, "/decks/42", width, 600) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        for n in (1, 2):
            page.locator(".pptile").nth(n).evaluate("(e) => e.click()")
            redrawn(page)
            page.locator(".printpick .ppwatch").click()
            page.locator(".printpick .ppwatched").first.wait_for()
            redrawn(page)
            assert page.evaluate(BUTTONS) == [], n


@pytest.mark.parametrize(
    "width,height", [(900, 768), (1024, 768), (1280, 730), (1280, 800), (1366, 768), (1920, 600)]
)
def test_the_finish_choices_are_in_sight_when_a_printing_opens(browser, site, width, height) -> None:
    with at(browser, site, "/decks/42", width, height) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        grow(page)
        settled(page)
        page.locator(".pptile").nth(2).evaluate("(e) => e.click()")
        redrawn(page)
        assert page.locator(".printpick .ppfin").count() == 3
        assert page.evaluate(CHOICES) == 0 and page.evaluate(BUTTONS) == []
