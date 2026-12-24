from __future__ import annotations

import pytest

from . import glued_runs as G
from . import ui_cards as C
from . import ui_matrix as M
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import frame, settled

pytest.importorskip("playwright")

COVERED = """(title) => {
  const h = document.querySelector('#dname'), b = document.querySelector('#close').getBoundingClientRect();
  h.textContent = title;
  const r = document.createRange(); r.selectNodeContents(h);
  const rows = [...r.getClientRects()];
  return [new Set(rows.map(q => Math.round(q.top))).size, rows.filter(q => q.right > b.left &&
    q.left < b.right && q.bottom > b.top && q.top < b.bottom).length,
    h.parentElement.getBoundingClientRect().height,
    parseFloat(getComputedStyle(h).lineHeight)]; }"""


@pytest.mark.parametrize("text", [1, 2])
def test_the_close_button_covers_no_line_of_the_title(text: int) -> None:
    from playwright.sync_api import sync_playwright

    key, tool, result, ready, routes, then = next(c for c in C.cases() if c[0] == "deck-detail")
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 376, "height": 780})
        card = C._open(page, key, tool, result, routes, 360, "light")
        card.locator(ready).first.wait_for(timeout=15_000)
        inner = page.frames[1]
        settled(inner)
        then(card)
        settled(inner)
        if text != 1:
            inner.evaluate(M.TEXT_SCALE, text)
        frame(inner)
        name = "Asmoranomardicadaistinaculdacar, the Underworld Cook of the Lower Kitchens"
        long = inner.evaluate(COVERED, name)
        short = inner.evaluate(COVERED, "Forest")
        browser.close()
    assert long[0] > 1 and long[1] == 0
    assert short[0] == 1 and short[1] == 0
    assert short[2] == pytest.approx(short[3], abs=1)


def test_mana_symbols_in_the_saved_data_stay_on_one_line(pages) -> None:  # noqa: F811
    page = pages("/history/models", 320)
    page.evaluate(M.TEXT_SCALE, 2)
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
    page.evaluate(G.STILL)
    seen = page.evaluate("() => [...document.querySelectorAll('.mm-raw pre')].map(e => e.innerText).join('')")
    assert '"{2}{W}{T}"' in seen
    assert [h for h in page.evaluate(G.BROKEN) if "{" in h["text"]] == []
