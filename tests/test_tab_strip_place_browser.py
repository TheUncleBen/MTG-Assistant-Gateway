from __future__ import annotations

import pytest

from . import glued_runs as G
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .waits import resize

pytest.importorskip("playwright")

PLACES = """() => [...document.querySelectorAll('.seg-scroll, .hubseg, .ui-seg')]
  .filter(n => n.getClientRects().length && n.scrollWidth > n.clientWidth + 1).map(n => {
    const c = n.querySelector('[aria-current=page], [aria-selected=true], [aria-pressed=true]')
      || n.querySelector('input:checked')?.closest('label');
    if (!c) return null;
    const a = n.getBoundingClientRect(), b = c.getBoundingClientRect(), wide = b.width > a.width + 1;
    return { tab: c.textContent.trim(), before: Math.round(a.left - b.left),
      after: wide ? 0 : Math.round(b.right - a.right), wide }; }).filter(Boolean)"""
WIDEN = """(share) => { const n = [...document.querySelectorAll('.hubseg, .seg-scroll')]
  .find(x => x.querySelector('[aria-current=page]'));
  const c = n.querySelector('[aria-current=page]');
  c.style.minWidth = n.clientWidth * share + 'px'; c.style.flex = 'none'; }"""


def _out(places: list[dict]) -> list[dict]:
    return [p for p in places if p["before"] > 1 or p["after"] > 1]


def test_the_current_tab_of_the_lists_stays_in_view_at_large_text(pages) -> None:  # noqa: F811
    page = pages("/lists/custom", 320, scale=2)
    seen = []
    for width in (320, 321, 320, 344, 360, 320):
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        places = page.evaluate(PLACES)
        seen += [(width, p) for p in _out(places)]
        assert places or width > 320
    assert seen == []


@pytest.mark.parametrize("share", [0.5, 0.8, 0.95, 1.0, 1.2])
def test_a_wide_current_tab_keeps_its_place(pages, share: float) -> None:  # noqa: F811
    page = pages("/lists/custom", 320, scale=2)
    page.evaluate(WIDEN, share)
    seen = []
    for width in (321, 320, 321, 320):
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        places = page.evaluate(PLACES)
        assert places
        seen += [(width, p) for p in _out(places)]
    assert seen == []


PARTS = """() => { const n = [...document.querySelectorAll('.hubseg')].find(x => x.getClientRects().length);
  return [...n.children].filter(k => k.getClientRects().length)
    .map(k => Math.round(k.getBoundingClientRect().width)); }"""


@pytest.mark.parametrize("path", ["/history", "/decks", "/lists/custom"])
def test_a_switch_looks_the_same_after_the_window_got_narrow(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 1280)
    page.evaluate(G.STILL)
    after = {}
    for width in (600, 390, 360, 320):
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        after[width] = page.evaluate(PARTS)
    for width, seen in after.items():
        assert pages(path, width).evaluate(PARTS) == seen, width
