from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway import report_view as rv
from mtg_gateway import theme
from mtg_gateway.companion import stats_strip

from .test_cardsearch_browser import CATALOG
from .test_editor_browser import _link
from .test_history_page import store_report
from .test_report_view import VALIDATION_ISSUES, report
from .test_reports_browser import FORGE_DONE
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, poll, sized

pytest.importorskip("playwright")

TILES = """(sel) => [...document.querySelectorAll(sel)].map(t => {
  const label = t.querySelector(':scope > span'), number = t.querySelector(':scope > b');
  const box = e => e.getBoundingClientRect();
  const l = box(label), n = box(number);
  const others = [...t.children].filter(e => e !== label && e !== number && e.getClientRects().length);
  return {name: label.textContent.trim(), beside: n.top < l.bottom && n.bottom > l.top,
    width: l.width, em: parseFloat(getComputedStyle(label).fontSize),
    under: others.every(e => box(e).top >= Math.max(l.bottom, n.bottom) - 1), others: others.length,
    x: Math.round(box(t).left)};
})"""


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    tmp: Path = tmp_path_factory.mktemp("report")
    server = Server(tmp)
    server.sf.catalog = CATALOG
    server.app.state.gateway.scan.names.set_names(CATALOG)
    server.start()
    try:
        sid = _link(server)
        store_report(server.db, "user-1", "rep_kept")
        yield server, sid
    finally:
        server.stop()


@contextmanager
def report_page(chromium: Any, site: tuple[Server, str], width: int, scripts: bool = True) -> Iterator[Any]:
    server, sid = site
    ctx = chromium.new_context(viewport={"width": width, "height": 900}, java_script_enabled=scripts)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    try:
        url = f"{server.base}/history/reports/rep_kept"
        open_page(page, url)
        yield page
    finally:
        ctx.close()


def big_text(page: Any, px: int = 28) -> None:
    page.evaluate(sized(f"document.documentElement.style.setProperty('font-size', '{px}px', 'important')"))


def one_column_tiles(page: Any) -> list[dict[str, Any]]:
    poll(
        page,
        lambda: page.evaluate("document.querySelector('.rv-page .tiles.rv-stats').dataset.cols === '1'"),
    )
    return page.evaluate(TILES, ".rv-page .tiles.rv-stats > .tile")


def test_in_one_column_the_number_moves_under_a_long_label_and_the_interval_stays_below(
    chromium: Any, site: tuple[Server, str]
) -> None:
    with report_page(chromium, site, 320) as page:
        big_text(page)
        tiles = one_column_tiles(page)
    commander = next(t for t in tiles if t["name"].startswith("Commander"))
    assert not commander["beside"], commander
    assert any(t["others"] for t in tiles)
    assert [t for t in tiles if not t["under"]] == [], tiles


def test_a_number_shares_a_line_with_its_label_only_when_the_label_keeps_eight_em(
    chromium: Any, site: tuple[Server, str]
) -> None:
    seen: list[dict[str, Any]] = []
    for width in (320, 390):
        with report_page(chromium, site, width) as page:
            big_text(page)
            seen += one_column_tiles(page)
    beside = [t for t in seen if t["beside"]]
    assert beside and len(beside) < len(seen), seen
    assert [t for t in beside if t["width"] < 8 * t["em"] - 1] == [], beside


def test_a_strip_narrow_in_its_own_text_shows_one_statistic_a_row_without_scripts(
    chromium: Any, site: tuple[Server, str]
) -> None:
    def columns(width: int, px: int) -> int:
        with report_page(chromium, site, width, scripts=False) as page:
            big_text(page, px)
            tiles = page.evaluate(TILES, ".rv-page .rv-dstats .tile")
        assert len(tiles) >= 4, tiles
        return len({t["x"] for t in tiles})

    assert columns(480, 14) == 2
    assert columns(360, 14) == 1
    assert columns(360, 28) == 1


def exported() -> str:
    r = report(validation=VALIDATION_ISSUES, forge=json.loads(json.dumps(FORGE_DONE)), status="complete")
    return rv.report_export_html(r, stats_html=stats_strip(r.get("stats")), theme_css=theme.VIZ_CSS)


@contextmanager
def saved_file(chromium: Any, width: int, px: int = 14) -> Iterator[Any]:
    ctx = chromium.new_context(viewport={"width": width, "height": 900})
    page = ctx.new_page()
    try:
        page.set_content(exported())
        page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
        big_text(page, px)
        yield page
    finally:
        ctx.close()


def test_words_for_screen_readers_take_no_room_in_the_saved_file(chromium: Any) -> None:
    with saved_file(chromium, 390) as page:
        sizes = page.evaluate(
            "[...document.querySelectorAll('.sr-only')].map(e => {"
            " const r = e.getBoundingClientRect(); return [e.textContent.trim(), r.width, r.height]; })"
        )
    assert sizes
    assert [s for s in sizes if s[1] > 2 or s[2] > 2] == []


def test_the_saved_files_headings_shrink_for_large_text_on_a_phone_but_keep_their_order(
    chromium: Any,
) -> None:
    sizes = """() => [...'1234'].map(n => {
      const h = document.querySelector('.report h' + n);
      return h ? parseFloat(getComputedStyle(h).fontSize) : null;
    })"""
    with saved_file(chromium, 1280) as page:
        wide = page.evaluate(sizes)
    with saved_file(chromium, 320, 28) as page:
        narrow = page.evaluate(sizes)
    assert wide[0] == pytest.approx(2 * 14)
    assert narrow[0] < 2 * 28
    assert narrow[0] >= 1.3 * 28 - 0.1 and narrow[1] >= 1.2 * 28 - 0.1
    assert narrow[0] > narrow[1] > narrow[2]


def test_a_lists_indent_in_the_saved_file_does_not_grow_with_the_text_on_a_phone(chromium: Any) -> None:
    indents = (
        "[...document.querySelectorAll('.report ul, .report ol')].filter(e => e.getClientRects().length)"
        ".map(e => parseFloat(getComputedStyle(e).paddingLeft))"
    )
    with saved_file(chromium, 320) as page:
        small = page.evaluate(indents)
    with saved_file(chromium, 320, 28) as page:
        large = page.evaluate(indents)
    assert max(small) > 0
    assert max(large) <= max(small) + 2, (small, large)


def test_a_card_names_share_goes_under_it_where_there_is_no_room_and_words_stay_whole(
    chromium: Any,
) -> None:
    measured = """() => [...document.querySelectorAll('.report .names li')].filter(li =>
      li.querySelector('i')).map(li => {
      const share = li.querySelector('i'), split = [], name = [];
      const walk = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) {
        if (share.contains(n)) continue;
        for (const m of n.nodeValue.matchAll(/[A-Za-z']+/g)) {
          const r = document.createRange();
          r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
          const rects = [...r.getClientRects()];
          name.push(...rects);
          if (new Set(rects.map(x => Math.round(x.top))).size > 1) split.push(m[0]);
        }
      }
      const top = share.getBoundingClientRect().top;
      return {name: li.textContent, split, under: top >= Math.max(...name.map(x => x.bottom)) - 4};
    })"""
    with saved_file(chromium, 900) as page:
        wide = page.evaluate(measured)
    assert any(not n["under"] for n in wide), wide
    with saved_file(chromium, 320, 28) as page:
        narrow = page.evaluate(measured)
    assert len(narrow) > 5
    assert [n for n in narrow if n["split"]] == []
    assert any(n["under"] for n in narrow), narrow


def test_a_stacked_cells_value_follows_its_label_from_the_left_and_stays_in_its_card(
    chromium: Any,
) -> None:
    cells = """() => [...document.querySelectorAll('.forge-results table.stack td')].map(td => {
      const r = document.createRange(); r.selectNodeContents(td);
      const words = [...td.childNodes].flatMap(n => {
        const q = document.createRange(); q.selectNodeContents(n);
        return [...q.getClientRects()].filter(x => x.width > 0);
      });
      const t = td.getBoundingClientRect(), card = td.closest('.card').getBoundingClientRect();
      return {text: td.textContent.trim(), from: Math.min(...words.map(w => w.left)) - t.left,
        width: t.width, past: Math.max(...words.map(w => w.right)) - card.right};
    })"""
    with saved_file(chromium, 560) as page:
        roomy = page.evaluate(cells)
    short = [c for c in roomy if c["text"] and len(c["text"]) <= 4]
    assert short
    assert [c for c in short if c["from"] > c["width"] / 2] == []
    with saved_file(chromium, 320, 28) as page:
        narrow = page.evaluate(cells)
    assert [c for c in narrow if c["past"] > 1] == []
