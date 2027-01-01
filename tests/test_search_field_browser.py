from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .waits import open_page, redrawn

pytest.importorskip("playwright")

FULL = "Cards and decks"
FIELD = """() => {
  const e = document.querySelector('.topbar .topsearch input'), s = getComputedStyle(e);
  const c = document.createElement('canvas').getContext('2d');
  c.font = s.fontStyle + ' ' + s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
  const room = ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
    .reduce((w, k) => w - parseFloat(s[k]), e.offsetWidth);
  const need = c.measureText(e.dataset.phFull).width;
  return {shown: e.getClientRects().length > 0, room, need, hint: e.placeholder}; }"""


def _at(first, key: str, text: float):
    display = {d.key: d for d in M.DISPLAYS}[key]
    ctx = first.context.browser.new_context(**display.context())
    ctx.add_cookies(first.context.cookies())
    page = ctx.new_page()
    open_page(page, first.url, timeout=30_000)
    if text != 1:
        page.evaluate(M.TEXT_SCALE, text)
        redrawn(page)
    return page


@pytest.mark.parametrize("text", [1, 2])
def test_the_top_bar_shows_a_field_and_the_full_hint_wherever_it_fits(pages, text: float) -> None:  # noqa: F811
    first = pages("/decks", 1280)
    wrong = []
    for display in M.DISPLAYS:
        page = _at(first, display.key, text)
        got = page.evaluate(FIELD)
        if display.width < 600:
            assert not got["shown"], display.key
            page.locator(".topbar .searchbtn").click()
            page.wait_for_function("() => document.activeElement === document.querySelector('#site-q')")
            redrawn(page)
            got = page.evaluate(FIELD)
        if not got["shown"] or (got["hint"] == FULL) is not (got["need"] <= got["room"]):
            wrong.append((display.key, got))
        page.context.close()
    assert wrong == []


def test_the_phone_search_shows_its_full_hint_at_large_text(pages) -> None:  # noqa: F811
    page = _at(pages("/decks", 1280), "phone", 2)
    page.locator(".topbar .searchbtn").click()
    redrawn(page)
    page.wait_for_function(
        "h => document.querySelector('#site-q').placeholder === h", arg=FULL, timeout=3_000
    )
