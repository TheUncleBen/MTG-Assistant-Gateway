from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, redrawn

pytest.importorskip("playwright")

SCREENS = {d.key: d for d in M.DISPLAYS}

BAR = r"""() => {
  const bar = document.querySelector('.topbar');
  const shown = (e) => e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const parts = [...bar.querySelectorAll('.brand, nav.site > *, .topsearch .box, nav.user > *')].filter(shown)
    .map((e) => e.getBoundingClientRect()).sort((a, b) => a.left - b.left);
  const input = bar.querySelector('.topsearch input');
  const pen = document.createElement('canvas').getContext('2d');
  pen.font = getComputedStyle(input).font;
  const bell = [...document.querySelectorAll('a[href="/notifications"]')].filter(shown)
    .map((e) => e.getBoundingClientRect());
  return {
    high: bar.getBoundingClientRect().height,
    rows: parts.some((p, i) => i && (p.top >= parts[i - 1].bottom || p.bottom <= parts[i - 1].top)) ? 2 : 1,
    gap: Math.min(...parts.slice(1).map((p, i) => p.left - parts[i].right)),
    field: shown(input),
    room: shown(input) ? input.clientWidth : 0,
    hint: pen.measureText('Cards and decks').width,
    asked: input.placeholder,
    button: shown(bar.querySelector('.searchbtn')),
    alerts: bell.some((r) => r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth),
    wide: document.documentElement.scrollWidth - innerWidth,
  };
}"""


@pytest.fixture
def screen(server):  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])

        def make(key: str):
            ctx = browser.new_context(**SCREENS[key].context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            return ctx.new_page()

        yield make
        browser.close()


def _bar(page, base: str, text: int) -> dict:
    open_page(page, base + "/history")
    if text > 1:
        page.evaluate(M.TEXT_SCALE, text)
    redrawn(page)
    return page.evaluate(BAR)


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", ["fold-673", "laptop"])
def test_the_top_bar_is_one_row_with_room_between_its_parts_at_every_width(screen, server, key, text):  # noqa: F811
    page = screen(key)
    bad = []
    for width in range(320, 1001, 20):
        page.set_viewport_size({"width": width, "height": 800})
        got = _bar(page, server.base, text)
        fits = got["high"] <= 72 and got["rows"] == 1 and got["gap"] >= 7.95 and got["wide"] <= 0
        if not (fits and (got["field"] or got["button"]) and got["alerts"]):
            bad.append((width, got))
    assert not bad, "\n".join(map(str, bad[:10]))


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", [k for k, d in SCREENS.items() if d.width >= 600])
def test_the_search_field_shows_its_whole_hint_and_alerts_is_in_view(screen, server, key, text):  # noqa: F811
    got = _bar(screen(key), server.base, text)
    assert got["field"] and got["room"] >= got["hint"] and got["asked"] == "Cards and decks", got
    assert got["alerts"], got


def test_the_bar_check_sees_a_planted_fault(screen, server):  # noqa: F811
    page = screen("fold-720")
    assert _bar(page, server.base, 2)["gap"] >= 7.95
    page.add_style_tag(content=".topbar .topsearch{margin-right:-4px!important}")
    redrawn(page)
    assert page.evaluate(BAR)["gap"] < 7.95
