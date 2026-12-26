from __future__ import annotations

from pathlib import Path

import pytest

from .test_card_search_filters_browser import MORE_SETTLED
from .test_cardsearch_browser import CATALOG, _chromium
from .test_deck_menu_browser import PNG
from .test_suggest_browser import Server
from .waits import open_page, page_ready, redrawn

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, watchlists_enabled=True)
    s.sf.catalog = CATALOG + [f"Filler Card {i}" for i in range(50)]
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _page(p, server: Server, width: int, exe: str | None):
    sid = server.sign_in()
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": width, "height": 860}, has_touch=width < 900)
    ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


ROWS_JS = """
() => {
  const r = e => e.getBoundingClientRect();
  const rows = {};
  for (const li of document.querySelectorAll('#cardgrid .cc')) {
    const top = Math.round(r(li).top);
    (rows[top] = rows[top] || []).push({h: Math.round(r(li).height),
      add: Math.round(r(li.querySelector('.add')).bottom), bottom: Math.round(r(li).bottom)});
  }
  return Object.keys(rows).map(Number).sort((a, b) => a - b).map(k => rows[k]);
}
"""


ADDS_JS = """
() => [...document.querySelectorAll('#cardgrid .cc')].map(li => {
  const b = li.querySelector('.add').getBoundingClientRect();
  return [Math.round(b.top + scrollY), Math.round(b.left)];
})
"""


def _lands(server: Server, n: int) -> None:
    import copy

    tower = next(c for c in server.sf.cards if c["name"] == "Command Tower")
    for i in range(n):
        c = copy.deepcopy(tower)
        c["id"] = f"00000000-0000-4000-8000-{i:012d}"
        c["name"] = f"Test Land {i:02d}" + (" with a much longer name than the others" if i % 9 == 8 else "")
        c["collector_number"] = str(100 + i)
        if i in (10, 25):
            c["type_line"] = "Legendary Land Creature — Elemental Spirit Wizard Horror Beast Dragon"
            c["mana_cost"] = "{W}{U}{B}{R}{G}{C}{X}{2}{W}{U}"
        server.sf.extra_cards.append(c)


def test_add_to_deck_buttons_share_a_row_bottom_edge_on_a_computer(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _lands(server, 80)
    server.sf.page_size = 12
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, 1280, exe)
        open_page(page, f"{server.base}/cards?q=test+land")
        page.wait_for_function(MORE_SETTLED, timeout=5000)
        before = page.evaluate(ADDS_JS)
        assert len(before) % 7
        page.locator("#cs-more [data-more]").click()
        page.wait_for_function(f"() => document.querySelectorAll('#cardgrid .cc').length > {len(before)}")
        after = page.evaluate(ADDS_JS)
        assert after[: len(before)] == before
        page.wait_for_function(
            f"() => document.querySelectorAll('#cardgrid .cc .kebab').length === {len(after)}"
        )
        rows = page.evaluate(ROWS_JS)
        for row in rows:
            assert len({c["h"] for c in row}) == 1, row
            assert len({c["add"] for c in row}) == 1, row
            assert all(abs(c["add"] - c["bottom"]) <= 1 for c in row), row
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_card_search_fills_the_screen_then_waits_for_load_more(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _lands(server, 120)
    server.sf.page_size = 6
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, width, exe)
        open_page(page, f"{server.base}/cards?q=test+land")
        page.wait_for_function(MORE_SETTLED, timeout=5000)
        shown = page.locator("#cardgrid .cc").count()
        assert shown > 6
        more = page.locator("#cs-more [data-more]")
        assert more.is_visible()
        assert page.evaluate("document.querySelector('#cs-more').getBoundingClientRect().top") > 860
        for _ in range(6):
            page.mouse.wheel(0, 5000)
            page.wait_for_timeout(250)
        page_ready(page, idle=True)
        assert page.locator("#cardgrid .cc").count() == shown
        more.click()
        page.wait_for_function(f"() => document.querySelectorAll('#cardgrid .cc').length === {shown + 6}")
        page.wait_for_timeout(600)
        assert page.locator("#cardgrid .cc").count() == shown + 6
        assert errors == []
        browser.close()


FILTERS_JS = """
() => {
  const r = e => { const b = e.getBoundingClientRect(); return {t: Math.round(b.top), l: Math.round(b.left),
    r: Math.round(b.right), b: Math.round(b.bottom)}; };
  const groups = document.querySelectorAll('.spanel .colors');
  const pills = [...groups[0].querySelectorAll('.tog')].map(r);
  const mode = r(groups[0].querySelector('.msel-btn') || groups[0].querySelector('select'));
  const ident = [...groups[1].querySelectorAll('.tog')].map(r);
  const seg = r(document.querySelector('.rbar .segc.view'));
  const sizeEl = document.querySelector('.rbar .cardsize'), size = r(sizeEl);
  const sheetSize = document.querySelector('#sp-filters .sheet-size .cardsize');
  const label = document.querySelector('.rbar .cardsize .lbl');
  const rbar = r(document.querySelector('.rbar')), panel = r(document.querySelector('.spanel'));
  return {pills, mode, ident, seg, size, sizeShown: !!sizeEl.offsetParent,
    sheetSize: !!(sheetSize && sheetSize.offsetParent),
    label: label && getComputedStyle(label).display !== 'none', rbar, panel,
    sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth};
}
"""


@pytest.mark.parametrize("width", [344, 390, 673, 810, 1024, 1280])
def test_filter_controls_keep_their_rows(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, width, exe)
        open_page(page, f"{server.base}/cards?q=s")
        page.locator(".sp-open").click()
        if width < 600:
            page.locator("#sp-filters.open").wait_for(timeout=3000)
        else:
            page.locator("#p-t").wait_for(state="visible", timeout=3000)
        got = page.evaluate(FILTERS_JS)
        assert got["sw"] <= got["vw"], got
        pills, mode = got["pills"], got["mode"]
        assert len(pills) == 6
        if width >= 600:
            assert len({p["t"] for p in pills}) == 1, pills
            assert len({p["t"] for p in got["ident"]}) == 1, got["ident"]
            if width >= 1000:
                assert mode["t"] < pills[5]["b"] and mode["l"] > pills[5]["r"], (pills, mode)
            else:
                assert mode["t"] >= pills[5]["b"], (pills, mode)
            assert got["panel"]["t"] < got["rbar"]["t"] and got["rbar"]["b"] <= got["panel"]["b"], got
            assert abs(got["seg"]["t"] - got["size"]["t"]) <= 1, got
            assert got["sizeShown"], got
        else:
            assert len({p["t"] for p in pills}) == 1, pills
            assert mode["t"] >= pills[5]["b"], (pills, mode)
            assert not got["sizeShown"] and got["sheetSize"], got
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [344, 375, 390, 412])
def test_a_phone_shows_two_cards_a_row_at_the_default_size(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    from .test_text_zoom_browser import TEXT_200

    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, width, exe)
        open_page(page, f"{server.base}/cards?q=Sol")
        page.wait_for_selector("#cardgrid .cc")
        assert page.evaluate("() => document.documentElement.getAttribute('data-card-size')") == "m"
        tops = page.evaluate(
            "() => [...document.querySelectorAll('#cardgrid .cc')].map(e => e.getBoundingClientRect().top)"
        )
        assert len(tops) >= 2 and abs(tops[0] - tops[1]) < 1, tops
        tile = page.locator("#cardgrid .cc").first.bounding_box()
        assert tile and tile["height"] < 600, tile
        pill = page.locator("#cardgrid .wbtn").first
        box = pill.bounding_box()
        assert box and box["width"] <= 48 and box["height"] >= 44, box
        assert pill.get_attribute("aria-label")
        for zoom in (None, TEXT_200):
            if zoom:
                page.evaluate(zoom)
                redrawn(page)
            got = page.evaluate(
                "() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]"
            )
            assert got[0] <= got[1], (zoom, got)
            tile = page.locator("#cardgrid .cc").first.bounding_box()
            box = pill.bounding_box()
            assert box["x"] >= tile["x"] - 1 and box["x"] + box["width"] <= tile["x"] + tile["width"] + 1
        page.locator(".sp-open").click()
        page.locator("#sp-filters.open").wait_for(timeout=3000)
        page.locator("#sp-filters [data-card-size-set=l]").first.dispatch_event("click")
        page.wait_for_function("() => document.documentElement.getAttribute('data-card-size') === 'l'")
        page.locator("#sp-filters .sp-sheet-head .close").click()
        tops = page.evaluate(
            "() => [...document.querySelectorAll('#cardgrid .cc')].map(e => e.getBoundingClientRect().top)"
        )
        assert tops[1] > tops[0] + 100, tops
        assert errors == []
        browser.close()
