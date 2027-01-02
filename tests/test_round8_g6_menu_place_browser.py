from __future__ import annotations

from .test_row_menus_browser import BREWS, DECK, browser, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import redrawn, resize

__all__ = ["browser", "rows"]

PLACE = """() => { const m = document.querySelector('.ctxmenu'), r = m.getBoundingClientRect(),
  rows = [...m.querySelectorAll('[role=menuitem]')], bar = document.querySelector('header.topbar');
  return { top: r.top, bottom: r.bottom, more: m.scrollHeight - m.clientHeight, row: rows[0].offsetHeight,
    full: m.scrollHeight, seen: r.height, bar: bar ? Math.max(0, bar.getBoundingClientRect().bottom) : 0,
    end: window.innerHeight, first: document.activeElement === rows[0] }; }"""
MIDDLE = """(e) => { const r = e.getBoundingClientRect();
  document.body.style.paddingBottom = '3000px';
  window.scrollBy(0, (r.top + r.bottom) / 2 - window.innerHeight / 2); }"""


def opened(page, opener) -> dict:
    opener.evaluate(MIDDLE)
    redrawn(page)
    opener.click()
    page.locator(".ctxmenu").wait_for()
    redrawn(page)
    return page.evaluate(PLACE)


def test_a_menu_moves_up_until_it_is_whole_where_the_window_has_the_room(browser, rows) -> None:
    with at(browser, rows, BREWS, 1280, 1000) as page:
        opener = page.locator(f"{DECK} .kebab").first
        full = opened(page, opener)["full"]
        page.keyboard.press("Escape")
        resize(page, {"width": 1280, "height": int(full) + 150})
        got = opened(page, opener)
        assert got["more"] <= 1, got
        assert got["top"] >= got["bar"] and got["bottom"] <= got["end"], got
        assert got["first"], got


def test_the_more_menu_shows_five_rows_or_the_whole_window_at_large_text(browser, rows) -> None:
    with at(browser, rows, "/decks/42", 1280, 800) as page:
        grow(page)
        got = opened(page, page.locator(".banner .controls button", has_text="More").first)
        assert got["more"] <= 1 or got["seen"] >= got["end"] - got["bar"] - 16 - 2 * got["row"], got
        assert got["seen"] >= 5 * got["row"], got
        assert got["top"] >= got["bar"] and got["bottom"] <= got["end"], got


def test_a_menu_that_fits_beside_its_button_leaves_the_button_free(browser, rows) -> None:
    with at(browser, rows, BREWS, 1280, 1700) as page:
        opener = page.locator(f"{DECK} .kebab").first
        got = opened(page, opener)
        button = opener.bounding_box()
        assert got["more"] <= 1, got
        assert got["top"] >= button["y"] + button["height"] or got["bottom"] <= button["y"], got


def test_two_buttons_on_one_row_count_as_one_of_the_five(browser, rows) -> None:
    with at(browser, rows, BREWS, 1280, 720) as page:
        got = page.evaluate(
            """() => { const menu = window.MtgMenu, b = document.createElement('button');
              b.textContent = 'Here'; b.style.cssText = 'position:fixed;left:400px;top:60px;height:40px';
              document.body.append(b);
              const item = (i) => { const e = document.createElement('button');
                e.setAttribute('role', 'menuitem'); e.textContent = 'Row ' + i;
                e.style.cssText = 'height:125px;flex:none'; return e; };
              const pair = document.createElement('div'); pair.style.cssText = 'display:flex;flex:none';
              pair.append(item(1), item(2));
              const m = menu.open({ label: 'Rows', anchor: b,
                items: [pair, item(3), item(4), item(5), item(6), item(7), item(8)] });
              return [m.getBoundingClientRect().top, b.getBoundingClientRect().bottom]; }"""
        )
        assert got[0] < got[1], got
