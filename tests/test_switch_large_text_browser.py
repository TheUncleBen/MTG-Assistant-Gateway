from __future__ import annotations

from pathlib import Path

import pytest

from .test_scan_browser import _chromium_path
from .test_social_browser import Server
from .waits import open_page, redrawn

pytest.importorskip("playwright")

PAGES = ["/proposals", "/history", "/reports"]
STATE = """() => {
  const n = document.querySelector('.hubseg'); const cur = n.querySelector('[aria-current=page]');
  const r = n.getBoundingClientRect(), c = cur.getBoundingClientRect();
  return {over: n.scrollWidth > n.clientWidth + 1, inView: c.left >= r.left - 1 && c.right <= r.right + 1,
          start: n.classList.contains('more-start'), end: n.classList.contains('more-end'),
          page: document.documentElement.scrollWidth - document.documentElement.clientWidth};
}"""


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_switch_shows_its_page_and_that_it_scrolls(server: Server, scheme: str) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            ctx = browser.new_context(
                viewport={"width": 390, "height": 844}, color_scheme=scheme, has_touch=True
            )
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            page.add_init_script(
                "document.addEventListener('DOMContentLoaded', () => {"
                " const s = document.createElement('style');"
                " s.textContent = 'html{font-size:200% !important}';"
                " document.head.appendChild(s); });"
            )
            for path in PAGES:
                open_page(page, f"{server.base}{path}")
                redrawn(page)
                st = page.evaluate(STATE)
                assert st["page"] <= 0, (path, st)
                assert st["inView"], (path, st)
                if st["over"]:
                    assert st["start"] or st["end"], (path, st)
        finally:
            browser.close()
