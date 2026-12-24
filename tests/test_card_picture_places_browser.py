from __future__ import annotations

import base64

import pytest

from . import ui_cards as C
from . import ui_matrix as M
from .test_consent_browser import _launch
from .test_scan_browser import _chromium_path
from .waits import frame, settled

pytest.importorskip("playwright")

PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
PLACE = """() => {
  const e = document.querySelector('.tile .ph'), tile = e.closest('.tile').getBoundingClientRect();
  const text = document.createTreeWalker(e, NodeFilter.SHOW_TEXT).nextNode(), g = document.createRange();
  g.selectNodeContents(e);
  const words = [...g.getClientRects()], box = e.getBoundingClientRect(), lines = [];
  for (const m of text.data.matchAll(/\\S+/g)) {
    const w = document.createRange();
    w.setStart(text, m.index); w.setEnd(text, m.index + m[0].length);
    lines.push(new Set([...w.getClientRects()].map((q) => Math.round(q.top))).size);
  }
  return {
    width: box.width, height: box.height, lines,
    inTile: box.left >= tile.left && box.right <= tile.right,
    inside: words.every((q) => q.left >= box.left && q.right <= box.right &&
      q.top >= box.top && q.bottom <= box.bottom),
    size: parseFloat(getComputedStyle(text.parentElement).fontSize) *
      text.parentElement.getBoundingClientRect().width / text.parentElement.offsetWidth,
  };
}"""


@pytest.fixture(scope="module")
def browser():
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        b = _launch(p, exe)
        yield b
        b.close()


@pytest.mark.parametrize("width", [288, 360, 568, 760])
@pytest.mark.parametrize("card", ["printings", "picker"])
def test_the_words_for_a_missing_picture_stay_inside_the_tile(browser, card, width):
    _, name, result, ready, routes, _ = next(c for c in C.cases() if c[0] == card)
    page = browser.new_page(viewport={"width": width + 16, "height": 900})
    opened = C._open(page, card, name, result, routes, width, "light")
    page.route("https://api.scryfall.com/**", lambda r: r.fulfill(body=PIXEL, content_type="image/png"))
    opened.locator(ready).first.wait_for()
    inner = page.frames[1]
    settled(inner)
    inner.evaluate("() => document.querySelector('.tile img').dispatchEvent(new Event('error'))")
    settled(inner)
    plain = inner.evaluate(PLACE)
    inner.evaluate(M.TEXT_SCALE, 2)
    frame(inner)
    settled(inner)
    large = inner.evaluate(PLACE)
    page.close()
    assert plain["size"] == pytest.approx(12, abs=0.1)
    assert large["size"] > 15
    assert [large["width"], large["height"]] == pytest.approx([plain["width"], plain["height"]], abs=1)
    for place in (plain, large):
        assert place["lines"] == [1, 1], place
        assert place["inTile"] and place["inside"], place
