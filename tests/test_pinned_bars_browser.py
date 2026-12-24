from __future__ import annotations

from pathlib import Path

import pytest

from .test_proposal_review_browser import _proposals
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

END = """(sel) => { scrollTo(0, 1e6); const bar = document.querySelector(sel).getBoundingClientRect();
  const last = [...document.querySelectorAll('main.wrap *')].filter(e => {
    if (e.closest(sel) || !e.checkVisibility()) return false;
    return [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()); });
  const pinned = getComputedStyle(document.querySelector(sel)).position === 'fixed';
  return {pinned, top: bar.top,
    under: last.filter(e => pinned && e.getBoundingClientRect().bottom > bar.top + 0.5)
      .map(e => [e.textContent.trim().slice(0, 40), e.getBoundingClientRect().bottom])}; }"""


@pytest.mark.parametrize(("width", "height"), [(390, 800), (412, 915), (360, 740), (320, 568), (390, 1200)])
@pytest.mark.parametrize("large", [False, True])
def test_nothing_at_the_end_of_a_page_stays_under_a_pinned_bar(
    tmp_path: Path, width: int, height: int, large: bool
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    s = Server(tmp_path, writes_enabled=True)
    s.start()
    pw = None
    try:
        sid, edit, details = _proposals(s)
        pw = sync_playwright().start()
        browser = pw.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": width, "height": height}, is_mobile=True, has_touch=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        page = ctx.new_page()
        bad = {}
        for path, sel in (
            (f"/proposals/{edit}", ".apply form.guarded .choice"),
            (f"/proposals/{details}", ".apply form.guarded .choice"),
        ):
            open_page(page, f"{s.base}{path}")
            if large:
                page.evaluate(ROOT_200)
                redrawn(page)
            if not page.locator(sel).count():
                bad[path] = "no bar"
                continue
            got = page.evaluate(END, sel)
            print(path, width, large, got)
            if got["under"]:
                bad[path] = got
        assert not bad, bad
    finally:
        if pw is not None:
            pw.stop()
        s.stop()
