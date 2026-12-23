from __future__ import annotations

from pathlib import Path

import pytest

from .test_printing_picker_browser import Server, _chromium, _page
from .test_text_zoom_browser import TEXT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

ROWS = """() => { const t = document.querySelector('.toolbar'), q = t.querySelector('form.quick');
  const top = t.getBoundingClientRect().top;
  return {h: Math.round(t.getBoundingClientRect().height),
          quick: Math.round(q.getBoundingClientRect().top - top),
          sw: document.documentElement.scrollWidth,
          at: Object.fromEntries([...t.querySelectorAll('form.views > .field:not(.cardsize)')]
            .map(f => [f.querySelector('label') ? f.querySelector('label').textContent.trim() : f.className,
                       Math.round(f.getBoundingClientRect().left) + ',' +
                       Math.round(f.getBoundingClientRect().top - top)]))}; }"""


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize("width", [600, 673, 884, 1280, 1920])
def test_the_toolbar_keeps_its_rows_when_the_view_changes(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        for zoom in (False, True):
            got = {}
            for view in ("list", "text", "grid", "stacks"):
                open_page(page, f"{server.base}/decks/42?view={view}")
                if zoom:
                    page.evaluate(TEXT_200)
                    redrawn(page)
                got[view] = page.evaluate(ROWS)
                assert got[view]["sw"] <= width, (width, zoom, view, got[view])
            assert len({(g["h"], g["quick"]) for g in got.values()}) == 1, (width, zoom, got)
            places = {v: g["at"] for v, g in got.items()}
            assert len({tuple(sorted(a.items())) for a in places.values()}) == 1, (width, zoom, places)
        browser.close()
    assert errors == []
