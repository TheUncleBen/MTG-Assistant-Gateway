from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import _seed, server
from .test_scan_browser import _chromium_path
from .test_text_zoom_browser import BROWSER_200, ROOT_200
from .waits import open_page, redrawn, resize

pytest.importorskip("playwright")
__all__ = ["server"]

ROWS = """() => [...document.querySelectorAll('.fits .val, .yrow.fits > .val')].map(v => {
  const l = v.parentElement.querySelector('.lbl');
  if (!l || !v.innerText.trim() || !v.getClientRects().length) return null;
  const a = l.getBoundingClientRect(), b = v.getBoundingClientRect();
  return [l.innerText.trim(), Math.abs(a.top + a.bottom - b.top - b.bottom) / 2];
}).filter(Boolean)"""
FACTS = """() => {
  const at = (e) => {
    const s = document.createElement('span');
    s.style.cssText = 'display:inline-block;width:0;height:0';
    e.append(s);
    const y = s.getBoundingClientRect().bottom;
    s.remove();
    return y;
  };
  const name = document.querySelector('.rv-meta .ui-app .nm');
  return at(name) - at(name.closest('.ui-app').parentElement.querySelector('.k'));
}"""

SMALL = """(q) => {
  document.documentElement.dataset.cardSize = 's';
  dispatchEvent(new Event('resize'));
  return [...document.querySelectorAll(q)].filter(e => e.getClientRects().length)
    .map(e => Math.round(e.getBoundingClientRect().width));
}"""


@pytest.fixture
def page(server):
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _ = _seed(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 412, "height": 915}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        yield ctx.new_page()
        browser.close()


def test_a_rows_name_and_its_value_share_one_middle(page, server) -> None:
    open_page(page, server.base + "/account")
    got = page.evaluate(ROWS)
    assert len(got) >= 3
    assert [r for r in got if r[1] > 1] == []


@pytest.mark.parametrize("zoom", [None, ROOT_200], ids=["100", "200"])
def test_the_name_of_an_app_stands_on_the_line_of_the_words_before_it(page, server, zoom) -> None:
    open_page(page, server.base + "/history/reports/r1")
    if zoom:
        page.evaluate(zoom)
        redrawn(page)
    assert abs(page.evaluate(FACTS)) < 0.6


@pytest.mark.parametrize(
    "path,box,width",
    [
        ("/decks/42?view=grid", ".deckview .c", 600),
        ("/decks/42?view=stacks", ".deckview .c", 600),
    ],
)
def test_a_small_picture_keeps_its_width_at_large_text(page, server, path, box, width) -> None:
    resize(page, {"width": width, "height": 900})
    open_page(page, server.base + path)
    page.evaluate(SMALL, box)
    redrawn(page)
    before = set(page.evaluate(SMALL, box))
    page.evaluate(ROOT_200)
    redrawn(page)
    page.evaluate(SMALL, box)
    redrawn(page)
    assert before and set(page.evaluate(SMALL, box)) == before


FILL = """() => [...document.querySelectorAll('ul.decklist.grid .thumb')]
  .filter(e => e.getClientRects().length).map(e => {
    const tile = e.closest('.deck'), s = getComputedStyle(tile);
    return [e.getBoundingClientRect().width, tile.clientWidth
      - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)];
  })"""


@pytest.mark.parametrize("width", [673, 834, 1280])
def test_a_small_deck_picture_fills_its_tile_or_keeps_its_width_at_large_text(page, server, width) -> None:
    resize(page, {"width": width, "height": 900})
    open_page(page, server.base + "/users/alice")
    for text in (1, 2):
        if text == 2:
            page.evaluate(ROOT_200)
            redrawn(page)
        page.evaluate(SMALL, "ul.decklist.grid .thumb")
        redrawn(page)
        seen = page.evaluate(FILL)
        assert seen, text
        for wide, tile in seen:
            assert wide <= 176 + 40 and (abs(wide - tile) <= 2.5 or abs(wide - 174) <= 2), (text, wide, tile)


def test_the_details_of_an_activity_stay_on_a_small_phone_at_large_text(page, server) -> None:
    resize(page, {"width": 320, "height": 800})
    open_page(page, server.base + "/admin/activity")
    page.evaluate(BROWSER_200)
    redrawn(page)
    page.evaluate(
        "() => document.querySelectorAll('main a.c-more[aria-expanded=false]').forEach(a => a.click())"
    )
    redrawn(page)
    assert page.locator("main .more-body code").first.is_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 320


def test_two_stacks_a_row_fill_a_narrow_window(page, server) -> None:
    resize(page, {"width": 590, "height": 900})
    open_page(page, server.base + "/decks/42?view=stacks")
    redrawn(page)
    got = page.evaluate(
        "() => { const d = document.querySelector('.deckview.stacks'), c = d.querySelector('.c');"
        " return [d, d.parentElement, c].map(e => e.getBoundingClientRect().width); }"
    )
    assert got[0] > got[1] * 0.9 and got[2] > 170, got
