from __future__ import annotations

import time
from pathlib import Path

import pytest

from mtg_gateway import history_view

from .test_cardsearch_browser import _chromium, _page
from .test_editor_browser import _link
from .test_history_page import store_report
from .test_lists_page import _seed
from .test_suggest_browser import Server
from .waits import open_page, page_ready


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    _seed(s.ark)
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def test_history_loads_once_more_when_the_members_clock_was_unknown(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    store_report(server.app.state.gateway.db, "user-1", "rep_a", taken_at=int(time.time()) - 3600)
    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(timezone_id="Asia/Tokyo")
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        loads: list[str] = []

        def second_load(request) -> bool:
            if request.is_navigation_request():
                loads.append(request.url)
            return len(loads) == 2

        with page.expect_request(second_load, timeout=10000):
            page.goto(f"{server.base}/history", wait_until="commit")
        page_ready(page)
        assert len(loads) == 2, loads
        browser.close()


def test_a_stretched_trend_line_keeps_its_width() -> None:
    from playwright.sync_api import sync_playwright

    now = int(time.time())
    metric = {
        "key": "land_count",
        "label": "Lands",
        "unit": "",
        "latest": 36,
        "first": 34,
        "change": 2,
        "reports": 2,
        "first_at": now - 86400,
        "latest_at": now,
    }
    trend = {
        "reports": 2,
        "metrics": [metric],
        "first_at": now - 86400,
        "latest_at": now,
        "series": [
            {"report_id": "a", "taken_at": now - 86400, "land_count": 34},
            {"report_id": "b", "taken_at": now, "land_count": 36},
        ],
    }
    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page()
        page.set_content(history_view.trend_html(trend))
        effect = page.evaluate("getComputedStyle(document.querySelector('.tspark polyline')).vectorEffect")
        assert effect == "non-scaling-stroke"
        browser.close()


@pytest.mark.parametrize("width", [320, 360])
def test_every_label_of_a_custom_cards_type_row_fits_one_line_on_a_phone(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, width, "light", exe)
        open_page(page, f"{server.base}/lists/custom?new=1")
        lines = page.evaluate(
            "[...document.querySelectorAll('.lp-types label')].filter(l => l.offsetParent).map(l => {"
            " const r = document.createRange(); r.selectNodeContents(l);"
            " return [l.textContent, new Set([...r.getClientRects()].map(x => Math.round(x.top))).size]; })"
        )
        assert lines and all(n == 1 for _text, n in lines), lines
        browser.close()
