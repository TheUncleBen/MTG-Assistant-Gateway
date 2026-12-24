from __future__ import annotations

import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .test_cardsearch_browser import CATALOG, _chromium
from .test_editor_browser import _link
from .test_history_page import store_report
from .test_suggest_browser import Server
from .waits import open_page, settled, sideways, sized

pytest.importorskip("playwright")

LONG_NAME = "Asmoranomardicadaistinaculdacarissimusvolumbrellaquintessence"

WIDGETS = """() => [...document.querySelectorAll('.reports-page .ui-widgets > .wdg')].map(w => {
  const r = w.getBoundingClientRect(), row = w.parentElement.getBoundingClientRect();
  return {y: Math.round(r.top), share: r.width / row.width, title: w.querySelector('.lab').textContent};
})"""


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("reports"))
    server.sf.catalog = CATALOG
    server.app.state.gateway.scan.names.set_names(CATALOG)
    server.start()
    try:
        sid = _link(server)
        now = int(time.time())
        store_report(server.db, "user-1", "rep_old", taken_at=now - 3000)
        store_report(server.db, "user-1", "rep_new", deck_id="43", deck_name=LONG_NAME, taken_at=now - 600)
        running = {"state": "running", "job_id": "job1", "games_requested": 10, "result": {"games": 3}}
        with server.db.tx() as c:
            c.execute(
                "UPDATE reports SET forge_json = ?, forge_state = ? WHERE id = ?",
                (json.dumps(running), "running", "rep_new"),
            )
        yield server, sid
    finally:
        server.stop()


@contextmanager
def reports(chromium: Any, site: tuple[Server, str], width: int, px: float = 14) -> Iterator[Any]:
    server, sid = site
    ctx = chromium.new_context(viewport={"width": width, "height": 900}, has_touch=width < 600)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/reports")
        page.evaluate(
            sized(f"document.documentElement.style.setProperty('font-size', '{px}px', 'important')")
        )
        fold = page.locator("label.glance-lbl")
        if fold.is_visible():
            fold.click()
        page.locator(".reports-page .wdg").first.wait_for(state="visible")
        settled(page)
        yield page
    finally:
        ctx.close()


def per_row(widgets: list[dict[str, Any]]) -> list[int]:
    return [sum(1 for o in widgets if o["y"] == y) for y in sorted({w["y"] for w in widgets})]


def test_a_phone_shows_at_most_two_widgets_a_row_and_one_when_half_is_too_narrow_for_the_text(
    chromium: Any, site: tuple[Server, str]
) -> None:
    server, sid = site

    def rows(width: int, px: float) -> list[int]:
        ctx = chromium.new_context(viewport={"width": width, "height": 900}, has_touch=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        try:
            open_page(page, f"{server.base}/history/reports/rep_new")
            page.evaluate(
                sized(f"document.documentElement.style.setProperty('font-size', '{px}px', 'important')")
            )
            settled(page)
            return per_row(page.evaluate(WIDGETS.replace(".reports-page", ".rv-page")))
        finally:
            ctx.close()

    assert max(rows(412, 14)) == 2
    large = rows(360, 17.5)
    assert len(large) >= 3 and max(large) == 1, large


def test_the_four_tiles_stay_one_a_row_while_the_page_is_narrow_in_its_own_text(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with reports(chromium, site, 1280) as page:
        wide = page.evaluate(WIDGETS)
    with reports(chromium, site, 660, 28) as page:
        narrow = page.evaluate(WIDGETS)
    assert max(per_row(wide)) > 1
    assert [w for w in narrow if w["share"] < 0.99] == []


def test_a_status_label_in_a_narrow_table_cell_wraps_inside_it_at_large_text(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with reports(chromium, site, 280, 28) as page:
        past = page.evaluate(
            "[...document.querySelectorAll('.rp-t .ui-lbl')].map(l => {"
            " const words = document.createRange(); words.selectNodeContents(l);"
            " return Math.max(...[...words.getClientRects()].map(x => x.right))"
            " - l.closest('.title').getBoundingClientRect().right; })"
        )
    assert past
    assert [p for p in past if p > 0.5] == []


def test_a_long_unbroken_deck_name_wraps_inside_its_widget_and_never_scrolls_a_phone_sideways(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with reports(chromium, site, 360) as page:
        past = page.evaluate(
            """(name) => [...document.querySelectorAll('.reports-page .wdg a')]
              .filter(a => a.textContent.startsWith(name)).map(a => Math.max(
                ...[...a.getClientRects()].map(r => r.right))
                - a.closest('.wdg').getBoundingClientRect().right)""",
            LONG_NAME,
        )
        scrolls = sideways(page)
    assert len(past) >= 2
    assert [p for p in past if p > 0.5] == []
    assert scrolls == 0


def test_a_decks_name_in_the_tested_decks_list_wraps_and_is_never_cut(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with reports(chromium, site, 360) as page:
        got = page.locator(".kd-trend li span", has_text=LONG_NAME).evaluate(
            "e => { const words = document.createRange(); words.selectNodeContents(e);"
            " return {cut: e.scrollWidth - e.clientWidth, lines: words.getClientRects().length}; }"
        )
    assert got["cut"] <= 0 and got["lines"] > 1, got


def test_the_one_action_above_the_list_sits_in_the_middle(chromium: Any, site: tuple[Server, str]) -> None:
    for width in (360, 1280):
        with reports(chromium, site, width) as page:
            left, right = page.locator(".rp-paste > summary").evaluate(
                "e => { const r = e.getBoundingClientRect(), p = e.parentElement.getBoundingClientRect();"
                " return [r.left - p.left, p.right - r.right]; }"
            )
        assert left > 20 and abs(left - right) <= 1, (width, left, right)
