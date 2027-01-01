from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, redrawn, sized, styled

pytest.importorskip("playwright")

WORD = "Donaudampfschifffahrtsgesellschaft"

TITLE = r"""() => {
  const h = document.querySelector('h1');
  const lines = new Set();
  const walk = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
  for (let t = walk.nextNode(); t; t = walk.nextNode()) {
    for (const m of t.data.matchAll(/\S+/g)) {
      const r = document.createRange();
      r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
      if (new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size > 1) lines.add(m[0]);
    }
  }
  return { size: parseFloat(getComputedStyle(h).fontSize) * (parseFloat(h.style.zoom) || 1),
           broken: [...lines], wide: document.documentElement.scrollWidth - innerWidth };
}"""


LOWER = r"""() => Math.max(parseFloat(getComputedStyle(document.documentElement).fontSize),
  ...[...document.querySelectorAll('main h2, main h3')].filter((h) => h.checkVisibility())
    .map((h) => parseFloat(getComputedStyle(h).fontSize)))"""


@pytest.fixture
def screen(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def make(key: str):
            shown = next(d for d in M.DISPLAYS if d.key == key)
            ctx = browser.new_context(**shown.context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            return ctx.new_page()

        yield make
        browser.close()


def _title(page, text: int, name: str | None = None) -> dict:
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 14 * text)
    if name:
        page.evaluate(
            "(n) => { document.querySelector('h1.deckname > span').textContent = n;"
            " dispatchEvent(new Event('resize')) }",
            name,
        )
    redrawn(page)
    redrawn(page)
    return page.evaluate(TITLE)


@pytest.mark.parametrize("path", ["/decks", "/decks/42", "/history", "/history/reports/r1", "/account"])
@pytest.mark.parametrize("key", ["phone", "app", "fold-600", "fold-720", "laptop"])
def test_a_title_grows_with_the_text_up_to_its_limit(screen, server, key, path):  # noqa: F811
    page = screen(key)
    open_page(page, server.base + path)
    small, large = _title(page, 1), _title(page, 2)
    wide = page.evaluate("innerWidth")
    share = 0.1 if path != "/decks/42" else 0.06 if wide < 600 else 0.05
    section = min(1.2 * 28, wide * 0.06) if path == "/decks/42" else 0
    limit = min(small["size"] * 2, max(28, section, wide * share))
    assert limit * 0.875 <= large["size"] <= limit * 1.02, (small, large, limit)
    assert not large["broken"] and large["wide"] <= 0, large


@pytest.mark.parametrize("key", ["phone", "app", "fold-600", "fold-673", "fold-884", "laptop"])
def test_a_deck_name_of_one_long_word_splits_only_at_the_smallest_size(screen, server, key):  # noqa: F811
    page = screen(key)
    open_page(page, server.base + "/decks/42")
    small, large = _title(page, 1, WORD), _title(page, 2, WORD)
    least = page.evaluate(LOWER)
    assert large["size"] >= least - 0.6 and small["size"] >= 14, (small, large, least)
    assert not large["broken"] or large["size"] <= least + 0.6, (small, large, least)
    assert not small["broken"] and large["wide"] <= 0, (small, large)


def test_the_title_check_sees_a_planted_fault(screen, server):  # noqa: F811
    page = screen("phone")
    open_page(page, server.base + "/decks")
    styled(page, "h1{font-size:min(2rem,8vw)!important}")
    assert _title(page, 2)["size"] < page.evaluate("innerWidth") / 10 * 0.875
