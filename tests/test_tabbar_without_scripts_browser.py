from __future__ import annotations

from collections import Counter

import pytest

from .test_overflow_sweep_browser import _seed, server
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .test_topbar_browser import _open, _session, chromium
from .ui_matrix import TEXT_SCALE
from .waits import resize

__all__ = ["chromium", "server"]

STICKY = """() => {
  const out = [], top = document.querySelector('.tabbar').getBoundingClientRect().top;
  const bars = [...document.querySelectorAll('main .ui-bar')]
    .filter(e => getComputedStyle(e).position === 'sticky');
  for (let y = 0; y < document.documentElement.scrollHeight; y += 200) {
    scrollTo(0, y);
    for (const e of bars) {
      const b = e.getBoundingClientRect();
      if (b.height && b.top < innerHeight) out.push(top - b.bottom);
    }
  }
  return out;
}"""
BAR = """() => {
  const bar = document.querySelector('.tabbar'), foot = bar.getBoundingClientRect(),
    more = bar.querySelector('details.more');
  const items = [...bar.querySelectorAll('.lbl')].filter(e => e.getClientRects().length)
    .map(e => {
    const words = document.createRange(); words.selectNodeContents(e);
    const w = words.getBoundingClientRect(), box = e.parentElement.getBoundingClientRect();
    return {label: e.textContent,
      left: w.left, right: w.right, row: Math.round(w.top), middle: box.left + box.width / 2};
  });
  const pairs = items.slice(1).map((b, i) => [items[i], b]).filter(([a, b]) => a.row === b.row);
  more.open = true;
  const sheet = more.querySelector('.menu.sheet').getBoundingClientRect();
  more.open = false;
  return {labels: items.map(i => i.label), rows: new Set(items.map(i => i.row)).size,
    row_sizes: [...new Set(items.map(i => i.row))].map(r => items.filter(i => i.row === r).length),
    gap: Math.min(...pairs.map(([a, b]) => b.left - a.right)),
    steps: pairs.map(([a, b]) => b.middle - a.middle),
    left: Math.min(...items.map(i => i.left)), right: innerWidth - Math.max(...items.map(i => i.right)),
    top: foot.top, height: foot.height,
    room: parseFloat(getComputedStyle(document.querySelector('main')).paddingBottom),
    sheet: {top: sheet.top, bottom: sheet.bottom}};
}"""


def _bar(
    chromium,
    server: Server,
    width: int,
    size: str,
    *,
    scripts: bool = False,
    height: int = 780,
    phone: bool = True,
) -> dict:
    sid = server.sign_in()
    with _session(chromium) as browser:
        ctx = browser.new_context(
            viewport={"width": width, "height": height},
            has_touch=phone,
            is_mobile=phone,
            java_script_enabled=scripts,
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        resize(page, {"width": width, "height": height})
        _open(page, f"{server.base}/")
        if size == "page":
            page.evaluate(ROOT_200)
        if size == "text":
            page.evaluate(TEXT_200)
        if size.isdigit():
            page.evaluate(TEXT_SCALE, int(size) / 100)
        return page.evaluate(BAR)


@pytest.mark.parametrize("width", [320, 360, 375, 385, 386, 388, 390])
def test_without_scripts_doubled_labels_that_would_overlap_take_two_rows(
    chromium, server: Server, width: int
) -> None:
    got = _bar(chromium, server, width, "text")
    assert got["labels"] == ["Home", "Decks", "Binder", "Assistant", "More"]
    assert got["gap"] >= 8 and got["left"] >= 0 and got["right"] >= 0, got
    assert got["row_sizes"] == [3, 2] and got["height"] <= got["room"], got
    assert max(got["steps"][:2]) - min(got["steps"][:2]) < 1, got
    assert got["sheet"]["bottom"] <= got["top"] and got["sheet"]["top"] >= 0, got


@pytest.mark.parametrize(("width", "factor"), [(360, 1), (360, 2), (370, 1.92), (385, 2), (390, 2), (391, 2)])
def test_the_buttons_that_stay_in_view_never_cover_the_menu(
    chromium, server: Server, width: int, factor: float
) -> None:
    sid, _ = _seed(server)
    with _session(chromium) as browser:
        ctx = browser.new_context(viewport={"width": width, "height": 780}, java_script_enabled=False)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        _open(page, f"{server.base}/proposals")
        page.evaluate(TEXT_SCALE, factor)
        gaps = page.evaluate(STICKY)
    steady, times = Counter(round(gap, 1) for gap in gaps).most_common(1)[0]
    assert times > 3 and steady >= 4, gaps


@pytest.mark.parametrize(("phone", "rows"), [(True, 1), (False, 2)])
def test_a_very_narrow_window_goes_by_the_width_its_menu_really_has(
    chromium, server: Server, phone: bool, rows: int
) -> None:
    got = _bar(chromium, server, 280, "150", phone=phone)
    assert got["rows"] == rows and got["gap"] > 0, got


def test_the_opened_menu_stays_on_a_short_screen(chromium, server: Server) -> None:
    got = _bar(chromium, server, 320, "text", height=568)
    assert got["sheet"]["top"] >= 0 and got["sheet"]["bottom"] <= got["top"], got


@pytest.mark.parametrize(
    ("width", "size", "scripts"),
    [
        *((w, "", False) for w in (320, 360, 412, 599)),
        *((w, "page", False) for w in (320, 360, 412, 599)),
        *((w, "text", False) for w in (391, 393, 412)),
        (599, "text", False),
        *((w, size, True) for w in (320, 360) for size in ("", "page", "text")),
    ],
)
def test_the_menu_keeps_one_row_everywhere_else(
    chromium, server: Server, width: int, size: str, scripts: bool
) -> None:
    got = _bar(chromium, server, width, size, scripts=scripts)
    assert got["rows"] == 1 and got["gap"] >= 0, got
    assert all(abs(step - width / 5) < 1 for step in got["steps"]), got
    assert abs(780 - got["sheet"]["bottom"] - (64 if size else 63)) < 1.1, got
