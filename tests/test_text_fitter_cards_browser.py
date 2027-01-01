from __future__ import annotations

import copy
import json

import pytest

from . import glued_runs as G
from . import ui_cards as C
from . import ui_matrix as M
from .test_scan_browser import _chromium_path
from .test_text_fitter_browser import LINES
from .waits import frame, settled

pytest.importorskip("playwright")


@pytest.mark.parametrize("display", ["phone", "app"])
@pytest.mark.parametrize(
    "name",
    [None, "Sample Commander Deck", "Atraxa Superfriends Planeswalkers"],
    ids=["fixture", "sample", "atraxa"],
)
def test_the_proposal_card_title_keeps_its_words_whole(display: str, name: str | None) -> None:
    from playwright.sync_api import sync_playwright

    where = {d.key: d for d in M.DISPLAYS}[display]
    key, tool, result, ready, routes, _ = [c for c in C.cases() if c[0] == "proposal"][0]
    result = copy.deepcopy(result)
    if name:
        was = json.dumps(result["structuredContent"]["deck_name"])[1:-1]
        result = json.loads(json.dumps(result).replace(was, name))
    kw = where.context()
    kw["viewport"] = {"width": where.width + 16, "height": where.height}
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_context(**kw).new_page()
        card = C._open(page, key, tool, result, routes, where.width, "light")
        card.locator(ready).first.wait_for(timeout=15_000)
        inner = page.frames[1]
        settled(inner)
        inner.evaluate(M.TEXT_SCALE, 2)
        for _ in range(6):
            frame(inner)
        lines = inner.evaluate(LINES, ".head")
        title = inner.evaluate(
            "() => document.querySelector('.head > h1').textContent.replace(/\\u2011/g, '-')"
        )
        broken = inner.evaluate(G.BROKEN)
        browser.close()
    assert broken == []
    words = [w for line in lines for w in line.split()]
    assert all(any(w.startswith(t) for w in words) for t in title.split()), lines
