from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_reaudit_ui_browser import _ctx
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page

SHOWN_SORT = """() => [...document.querySelectorAll('.spanel .rbar .g.sort .msel-btn')]
  .filter(e => e.getClientRects().length).map(btn => {
  const txt = btn.querySelector('.msel-txt');
  const range = document.createRange();
  range.selectNodeContents(txt);
  const lines = new Set([...range.getClientRects()].map(r => Math.round(r.top)));
  return {text: txt.textContent.trim(), lines: lines.size,
          height: Math.round(btn.getBoundingClientRect().height),
          cut: txt.scrollWidth > txt.clientWidth + 1};
})"""


def test_the_sort_button_a_member_sees_shows_its_choice_whole_on_one_line_in_the_app(
    server: Server,  # noqa: F811
) -> None:
    sync_playwright = pytest.importorskip("playwright.sync_api").sync_playwright
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _ = _seed(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = _ctx(browser, server, sid, 412, app=True).new_page()
        for path in ("/precons", "/collection", "/collection?sort=price&dir=desc"):
            open_page(page, f"{server.base}{path}")
            found = page.evaluate(SHOWN_SORT)
            print(path, found)
            assert len(found) == 1, (path, found)
            assert found[0]["lines"] == 1 and not found[0]["cut"] and found[0]["height"] <= 48, (path, found)
        browser.close()
