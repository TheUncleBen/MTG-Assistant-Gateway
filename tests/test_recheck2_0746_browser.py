from __future__ import annotations

import asyncio

import pytest

from .test_card_search_filters_browser import CONTRAST
from .test_cardsearch_browser import _chromium, _page
from .test_overflow_sweep_browser import MEASURE, _seed, server, unpriced  # noqa: F401
from .test_recheck_0746_browser import TOOL_ROWS, _balanced_facts
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .waits import expect, open_page, redrawn

pytest.importorskip("playwright")

UNPRICED = """sel => [...document.querySelectorAll(sel)].map(e => {
  const cs = getComputedStyle(e), ps = getComputedStyle(e.parentElement);
  return {where: e.parentElement.className, text: e.textContent.trim(), weight: cs.fontWeight,
    size: parseFloat(cs.fontSize), around: parseFloat(ps.fontSize), color: cs.color};
})"""


def _one_treatment(page, sel: str, *, at_most: float | None = None) -> list[dict]:
    got = page.evaluate(UNPRICED, sel)
    assert got, sel
    for g in got:
        assert g["text"] == "Not priced yet", (sel, g)
        assert g["weight"] == "400", (sel, g)
        assert g["size"] <= (at_most or g["around"]) + 0.01, (sel, g)
    assert page.evaluate(CONTRAST, sel) == [], sel
    return got


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark"), (412, "dark"), (720, "light")])
def test_the_reports_deck_tile_facts_never_break_inside_a_fact(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/history/reports/r1")
        fold = page.locator("label.glance-lbl").first
        if fold.count() and fold.is_visible():
            fold.click()
        tile = page.locator(".ui-widgets .wdg", has=page.locator(".lab", has_text="Deck"))
        tile.scroll_into_view_if_needed()
        facts = tile.locator(".det .ui-dots.balanced")
        assert facts.count() == 1
        words = [t.strip() for t in facts.locator("> *").all_text_contents()]
        assert words[:3] == ["34 lands", "Average mana value 3.2", "0 game changers"], words
        _balanced_facts(page, ".ui-widgets .wdg .det .ui-dots.balanced")
        page.evaluate(TEXT_200)
        redrawn(page)
        _balanced_facts(page, ".ui-widgets .wdg .det .ui-dots.balanced")
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


DOTS = """() => [...document.querySelectorAll('.ui-dots')].flatMap(p =>
  [...p.children].slice(1).map(c => {
    const w = c.previousElementSibling, b = getComputedStyle(w, '::after'), r = w.getBoundingClientRect();
    const line = parseFloat(getComputedStyle(w).lineHeight) || parseFloat(getComputedStyle(w).fontSize) * 1.4;
    const CHIP = '.ui-cap, .ui-chip, .ui-lbl, .btn, .btn-plain';
    return {text: c.textContent.trim().slice(0, 30),
      chip: c.matches(CHIP) || [...c.children].some(k => k.matches(CHIP)),
      dot: b.content.includes('·'), taller: r.height > line + 4};
  }))"""


@pytest.mark.parametrize("width,theme", [(720, "light"), (720, "dark"), (1280, "light"), (1280, "dark")])
def test_no_dot_floats_before_a_chip_in_a_facts_line(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/watchlist")
        got = page.evaluate(DOTS)
        chips = [g for g in got if g["chip"]]
        assert any("Price alert defaults" in g["text"] for g in chips), got
        for g in got:
            assert g["dot"] == (not g["chip"]), (g, got)
            assert not (g["dot"] and g["taller"]), (g, got)
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


@pytest.mark.parametrize("width,theme", [(360, "dark"), (720, "light"), (1280, "light"), (1280, "dark")])
def test_a_price_nobody_knows_reads_the_same_way_everywhere(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/collection?view=list")
        expect(page.locator("[data-value-reading]")).to_have_count(0)
        fold = page.locator("label.glance-lbl").first
        if fold.count() and fold.is_visible():
            fold.click()
        big = page.locator(".wdg", has_text="Value").locator(".big")
        big_size = big.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        _one_treatment(page, ".wdg .big .unpriced-cap", at_most=big_size - 1)
        assert page.locator(".ui-table .prc .unpriced, .ui-table .pr .unpriced").count() == 0
        assert page.evaluate(MEASURE) == []
        open_page(page, f"{server.base}/watchlist")
        dashes = page.evaluate(
            "() => [...document.querySelectorAll('.w-t .chgs *, .w-t .px, .w-t .sub .px')]"
            ".filter(e => !e.children.length && e.textContent.trim() === '–').length"
        )
        assert dashes == 0
        assert page.locator(".w-t .unpriced").count() == 0
        assert page.evaluate(MEASURE) == []
        unpriced(server)
        open_page(page, f"{server.base}/decks/42")
        assert page.locator(".banner .cost").is_hidden()
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


def _edit_proposal(srv: Server) -> str:
    decks = srv.app.state.gateway.decks

    async def make() -> str:
        made = await decks.propose(
            "user-1",
            "42",
            [
                {"action": "add", "card_name": "Arcane Signet"},
                {"action": "remove", "card_name": "Counterspell"},
                {"action": "set_quantity", "card_name": "Forest", "quantity": 13},
            ],
        )
        return str(made["proposal_id"])

    return asyncio.run(make())


@pytest.mark.parametrize("width,theme", [(360, "light"), (720, "dark"), (1280, "light"), (1280, "dark")])
def test_a_changes_label_is_sentence_case_at_every_width(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    pid = _edit_proposal(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        for path in (f"/proposals/{pid}",):
            open_page(page, f"{server.base}{path}")
            labels = page.locator("ul.changes .act, .pending .changes .act")
            assert labels.count() >= 1, path
            got = labels.evaluate_all(
                "els => els.map(e => ({text: e.innerText.trim(), tr: getComputedStyle(e).textTransform,"
                " spacing: getComputedStyle(e).letterSpacing}))"
            )
            assert all(g["text"][:1].isupper() and g["text"][1:] == g["text"][1:].lower() for g in got), (
                path,
                got,
            )
            assert all(g["tr"] == "none" for g in got), (path, got)
            assert page.evaluate(CONTRAST, "ul.changes .act") == [], path
            assert page.evaluate(MEASURE) == [], path
        assert errors == []
        browser.close()


SHEET_PAGES = ["/collection", "/search", "/precons"]


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark"), (412, "light")])
def test_the_filters_sheets_clear_filters_hides_until_a_filter_is_set(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        for path in SHEET_PAGES:
            for query, shown in (("", False), ("?q=Sol", True)):
                open_page(page, f"{server.base}{path}{query}")
                page.locator(".spanel .sp-open").click()
                page.locator("#sp-filters.open").wait_for()
                clear = page.locator("#sp-filters .sp-sheet-foot .sp-clear")
                assert clear.count() == 1, path
                assert clear.is_visible() == shown, (path, query)
                display = clear.evaluate("e => getComputedStyle(e).display")
                assert (display != "none") == shown, (path, query, display)
                page.locator("#sp-filters .sp-sheet-head .close").click()
                page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
            assert page.evaluate(MEASURE) == [], path
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width,theme", [(360, "dark"), (720, "light"), (1280, "light")])
def test_the_binders_grid_and_phone_lines_and_the_picker_say_unknown_too(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    from .test_printing_picker_browser import _open_picker

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/collection?view=grid")
        assert page.locator("#cards .cc").count() >= 1
        assert page.locator("#cards .cc .unpriced").count() == 0
        if width < 900:
            open_page(page, f"{server.base}/collection?view=list")
            assert page.locator("#cards .tr .sub").count() >= 1
            assert page.locator("#cards .tr .sub .unpriced").count() == 0
        assert page.evaluate(MEASURE) == []
        if width >= 720:
            open_page(page, f"{server.base}/decks/42?view=text")
            _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
            tiles = page.locator(".printpick .pptile .ppprice")
            assert tiles.count() >= 1
            assert "No price" not in page.locator(".printpick").inner_text()
            if page.locator(".printpick .pptile .ppprice.none").count():
                _one_treatment(page, ".printpick .pptile .ppprice.none .unpriced-cap")
        assert errors == []
        browser.close()


BALANCED = "no row holds one filter alone while another holds more"


def _rows_balanced(rows: list[list[str]]) -> bool:
    counts = [r.count("filter") for r in rows if "filter" in r]
    return not counts or not (min(counts) == 1 and max(counts) > 1)


@pytest.mark.parametrize("width,zoom", [(1280, "root"), (720, "root"), (1280, "none"), (360, "none")])
def test_the_activity_toolbars_wrap_as_every_list_does(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        for path in ("/admin/activity", "/activity"):
            open_page(page, f"{server.base}{path}")
            if zoom == "root":
                page.evaluate(ROOT_200)
                redrawn(page)
            assert page.evaluate(MEASURE) == [], (path, width, zoom)
            tools = page.evaluate(TOOL_ROWS)
            search = page.locator(".ui-tools .search input").bounding_box()
            assert search and search["width"] >= 200, (path, search)
            assert _rows_balanced(tools["rows"]), (path, BALANCED, tools)
            if width == 360 and path == "/activity":
                assert tools["rows"][-1] == ["filter"] * 3, tools
        assert errors == []
        browser.close()


@pytest.mark.parametrize(
    "width,zoom", [(717, "root"), (737, "root"), (720, "none"), (1280, "root"), (412, "none")]
)
def test_historys_three_filters_never_leave_one_stretched_alone(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "dark", exe)
        open_page(page, f"{server.base}/history")
        if zoom == "root":
            page.evaluate(ROOT_200)
            redrawn(page)
        tools = page.evaluate(TOOL_ROWS)
        assert _rows_balanced(tools["rows"]), (BALANCED, tools)
        if zoom == "none":
            assert tools["rows"][-1] == ["filter"] * 3, tools
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


ACT_CELLS = """() => {
  const page = document.documentElement.clientWidth;
  return [...document.querySelectorAll('.act-table .tr.ev')].flatMap(row => {
    const r = row.getBoundingClientRect();
    return [...row.children].filter(c => !c.hidden && c.getClientRects().length).map(c => {
      const b = c.getBoundingClientRect();
      return {cell: c.className, right: Math.round(b.right), page, row: Math.round(r.right),
        inside: b.right <= page + 1 && b.right <= r.right + 1 && b.left >= r.left - 1};
    });
  });
}"""


@pytest.mark.parametrize("width", [900, 1024, 1280])
def test_the_activity_tables_fold_their_columns_at_200_percent_text(
    server: Server,  # noqa: F811
    width: int,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        for path in ("/admin/activity", "/activity"):
            open_page(page, f"{server.base}{path}")
            page.evaluate(ROOT_200)
            redrawn(page)
            assert page.locator(".act-table .tr.ev").count() >= 1, path
            assert page.evaluate(MEASURE) == [], (path, width)
            width_now = page.evaluate("() => document.documentElement.scrollWidth")
            assert width_now <= width, (path, width_now)
            cells = page.evaluate(ACT_CELLS)
            spilt = [c for c in cells if not c["inside"]]
            assert cells and not spilt, (path, width, spilt)
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark"), (1280, "light"), (1280, "dark")])
def test_try_again_in_the_held_strip_is_a_button_not_an_underlined_link(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/collection")
        server.ark.fail_collection_reads = True
        try:
            open_page(page, f"{server.base}/collection")
            again = page.locator(".notice.held a.btn", has_text="Try again")
            assert again.count() == 1
            got = again.evaluate(
                "e => { const cs = getComputedStyle(e); const probe = document.createElement('a');"
                " probe.className = 'btn'; probe.textContent = 'x'; document.body.appendChild(probe);"
                " const own = getComputedStyle(probe); const out = {deco: cs.textDecorationLine,"
                " color: cs.color, own: own.color, strip: getComputedStyle(e.parentElement).color,"
                " height: e.getBoundingClientRect().height}; probe.remove(); return out; }"
            )
            assert got["deco"] == "none", got
            assert got["color"] == got["own"] and got["color"] != got["strip"], got
            assert got["height"] >= 44, got
            assert page.evaluate(CONTRAST, ".notice.held, .notice.held a.btn") == []
            assert page.evaluate(MEASURE) == []
            plain = page.evaluate(
                "() => { const n = document.querySelector('.notice.held');"
                " const a = document.createElement('a'); a.href = '/'; a.textContent = 'x'; n.appendChild(a);"
                " const cs = getComputedStyle(a); const out = {deco: cs.textDecorationLine, color: cs.color,"
                " strip: getComputedStyle(n).color}; a.remove(); return out; }"
            )
            assert plain["deco"] == "underline" and plain["color"] == plain["strip"], plain
        finally:
            server.ark.fail_collection_reads = False
        assert errors == []
        browser.close()


def _icon_path(name: str) -> str:
    import re

    from mtg_gateway.theme import ICONS

    return re.search(r"d='([^']+)'", ICONS[name]).group(1)


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark")])
def test_the_binders_phone_sheet_is_titled_by_what_it_holds(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        for tags, word in ((False, "View"), (True, "Filters")):
            server.ark.collection_tag_lists["alice"] = (
                {21: {"id": 21, "name": "trade binder page 12", "color": "#d33"}} if tags else {}
            )
            open_page(page, f"{server.base}/collection")
            opener = page.locator(".spanel .sp-open")
            assert opener.inner_text().strip() == word, (tags, opener.inner_text())
            drawn = opener.locator("svg path").first.get_attribute("d")
            assert drawn == _icon_path("eye" if word == "View" else "filter"), (word, drawn)
            opener.click()
            page.locator("#sp-filters.open").wait_for()
            assert page.locator("#sp-filters .sp-sheet-head h2").inner_text() == word
            close = page.locator("#sp-filters .sp-sheet-head .close").bounding_box()
            assert close["width"] >= 44 and close["height"] >= 44, close
            assert page.locator("#sp-filters .sp-sheet-head .close").get_attribute("aria-label") == (
                f"Close {word.lower()}"
            )
            assert (page.locator("#sp-filters select[name=tag]").count() == 1) == tags
            assert page.locator("#sp-filters .sheet-size").count() == 1
            sheet, tall = page.locator("#sp-filters").bounding_box(), page.evaluate("innerHeight")
            foot = page.locator("#sp-filters .sp-sheet-foot").bounding_box()
            show = page.locator("#sp-filters .sp-sheet-foot .sp-show")
            assert show.is_visible() and show.bounding_box()["height"] >= 44
            assert abs(sheet["y"] + sheet["height"] - tall) <= 1, (sheet, tall)
            if tags:
                assert sheet["y"] <= 1 and sheet["height"] >= tall - 1, (sheet, tall)
            else:
                assert sheet["height"] <= tall * 0.5, (sheet, tall)
                assert foot["y"] + foot["height"] <= sheet["y"] + sheet["height"] + 1, (foot, sheet)
                assert page.locator("#sp-filters").evaluate("e => e.scrollHeight <= e.clientHeight + 1")
            assert page.evaluate(CONTRAST, "#sp-filters .sp-sheet-head h2") == []
            assert page.evaluate(MEASURE) == []
            page.locator("#sp-filters .sp-sheet-head .close").click()
            page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark"), (1280, "light"), (1280, "dark")])
def test_a_price_nobody_knows_reads_unknown_on_the_report_and_in_the_card_viewer(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    from .test_history_page import store_report

    exe = _chromium()
    sid, _pending = _seed(server)
    store_report(
        server.db, "user-1", "r2", deck_name="Nothing priced", stats={"price_total": 0.0, "priced_cards": 0}
    )
    with server.db.tx() as c:
        c.execute(
            "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
            "alert_pct, created_at) VALUES ('w9', 'user-1', 'Sol Ring', 'cmm', '1234', 'nonfoil', 'id-9', "
            "12.5, 0)"
        )
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/history/reports/r2")
        deck = page.locator(".rv-page .wdg", has_text="Deck").first
        assert "Not priced yet" in deck.inner_text() and "$0" not in deck.inner_text(), deck.inner_text()
        _one_treatment(page, ".rv-page .wdg .ui-dots .unpriced")
        tile = page.locator(".rv-dstats .tile", has_text="Price")
        assert tile.inner_text().split() == ["Not", "priced", "yet", "PRICE"], tile.inner_text()
        _one_treatment(page, ".rv-dstats .tile .unpriced")
        assert "No price" not in page.content() and "$0.00" not in page.content()
        assert page.evaluate(MEASURE) == []
        open_page(page, f"{server.base}/cards?q=Sol Ring")
        page.locator(".cardgrid .pic[data-card='Sol Ring']").first.click()
        page.wait_for_selector(".cardview.open", timeout=3000)
        page.get_by_role("button", name="Price history").click()
        box = page.locator("#cardview-prices")
        line = box.locator("p", has_text="Nonfoil: Not priced yet")
        line.wait_for(timeout=5000)
        assert line.inner_text().replace("\xa0", " ") == (
            "CMM #1234 \u00b7 Nonfoil: Not priced yet. The price comes with the next daily check."
        )
        assert "muted" in (line.get_attribute("class") or "").split()
        assert line.evaluate("e => getComputedStyle(e).color") == line.evaluate(
            "e => getComputedStyle(e.querySelector('.unpriced')).color"
        )
        _one_treatment(page, "#cardview-prices .unpriced")
        assert page.evaluate(CONTRAST, "#cardview-prices p") == []
        said = box.inner_text()
        assert "No price yet" not in said and "no price" not in said.lower(), said
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


NOTICE_BUTTONS = """sel => [...document.querySelectorAll(sel)].map(b => {
  const r = document.createRange(); r.selectNodeContents(b);
  const n = b.closest('.notice'), nb = n.getBoundingClientRect(), bb = b.getBoundingClientRect();
  const words = [...n.childNodes].filter(x => x.nodeType === 3 && x.textContent.trim()).flatMap(t => {
    const q = document.createRange(); q.selectNodeContents(t); return [...q.getClientRects()]; });
  const meets = words.some(t => Math.min(t.right, bb.right) - Math.max(t.left, bb.left) > 0
    && Math.min(t.bottom, bb.bottom) - Math.max(t.top, bb.top) > 0);
  return {text: b.textContent.trim(), lines: r.getClientRects().length, height: bb.height, meets,
    inside: bb.left >= nb.left - 1 && bb.right <= nb.right + 1};
})"""


@pytest.mark.parametrize("width,zoom", [(360, "none"), (412, "none"), (360, "text"), (412, "text")])
def test_a_button_in_a_notice_stays_whole_and_goes_under_the_words(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    decks = server.app.state.gateway.decks
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        open_page(page, f"{server.base}/collection")
        open_page(page, f"{server.base}/decks/42")
        server.ark.fail_collection_reads = True
        server.ark.fail_deck_reads = True
        decks._page_decks = {k: (v[0] - 7 * 3600, v[1]) for k, v in decks._page_decks.items()}
        try:
            for path in ("/collection", "/decks/42"):
                open_page(page, f"{server.base}{path}")
                if zoom == "text":
                    page.evaluate(TEXT_200)
                    redrawn(page)
                got = page.evaluate(NOTICE_BUTTONS, ".notice.held .btn")
                assert [g["text"] for g in got] == ["Try again"], (path, got)
                for g in got:
                    assert g["lines"] == 1 and g["inside"] and not g["meets"], (path, width, zoom, g)
                    assert g["height"] >= 44, (path, g)
                assert page.evaluate(MEASURE) == [], (path, width, zoom)
        finally:
            server.ark.fail_collection_reads = False
            server.ark.fail_deck_reads = False
        assert errors == []
        browser.close()


NOTICE_ROOM = """sel => [...document.querySelectorAll(sel)].map(n => {
  const cs = getComputedStyle(n), nb = n.getBoundingClientRect();
  const content = n.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  const tw = document.createTreeWalker(n, NodeFilter.SHOW_TEXT), lines = [];
  for (let t = tw.nextNode(); t; t = tw.nextNode()) {
    if (!t.textContent.trim() || t.parentElement.closest('.btn')) continue;
    const q = document.createRange(); q.selectNodeContents(t);
    for (const r of q.getClientRects()) {
      if (r.width < 1) continue;
      const l = lines.find(w => Math.abs(w[2] - r.top) < 3);
      if (l) {
        l[0] = Math.min(l[0], r.left); l[1] = Math.max(l[1], r.right); l[3] = Math.max(l[3], r.bottom);
      }
      else lines.push([r.left, r.right, r.top, r.bottom]);
    }
  }
  const words = lines.sort((a, c) => a[2] - c[2]).map(w => w.map(Math.round));
  const b = n.querySelector('.btn'), bb = b.getBoundingClientRect();
  const r = document.createRange(); r.selectNodeContents(b);
  return {content: Math.round(content), words, height: Math.round(nb.height),
    btn: {left: Math.round(bb.left), right: Math.round(bb.right), top: Math.round(bb.top),
      bottom: Math.round(bb.bottom), lines: r.getClientRects().length}};
})"""


def _room_kept(got: list[dict]) -> None:
    for n in got:
        assert n["words"] and n["btn"]["lines"] == 1, n
        block = max(w[1] for w in n["words"]) - min(w[0] for w in n["words"])
        assert block >= 0.6 * n["content"], n
        narrow = [w for w in n["words"][:-1] if w[1] - w[0] < 0.4 * n["content"]]
        assert len(narrow) <= 1, n
        beside = [w for w in n["words"] if min(w[3], n["btn"]["bottom"]) - max(w[2], n["btn"]["top"]) > 0]
        for w in beside:
            assert w[1] <= n["btn"]["left"] + 1, n
        if not beside:
            assert n["btn"]["top"] >= max(w[3] for w in n["words"]) - 1, n


@pytest.mark.parametrize(
    "width,zoom", [(320, "none"), (360, "none"), (412, "none"), (320, "root"), (360, "root"), (412, "root")]
)
def test_a_notices_words_keep_their_room_beside_or_above_its_button(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    decks = server.app.state.gateway.decks
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)

        def strips(path: str) -> list[dict]:
            open_page(page, f"{server.base}{path}")
            if zoom == "root":
                page.evaluate(ROOT_200)
                redrawn(page)
            got = page.evaluate(NOTICE_ROOM, ".notice.held")
            assert len(got) == 1, (path, got)
            assert page.evaluate(MEASURE) == [], (path, width, zoom)
            return got

        try:
            server.ark.fail_collection_reads = True
            busy = strips("/collection")
            server.ark.fail_collection_reads = False
            open_page(page, f"{server.base}/collection")
            open_page(page, f"{server.base}/decks/42")
            server.ark.fail_collection_reads = True
            server.ark.fail_deck_reads = True
            decks._page_decks = {k: (v[0] - 7 * 3600, v[1]) for k, v in decks._page_decks.items()}
            held = strips("/collection") + strips("/decks/42")
        finally:
            server.ark.fail_collection_reads = False
            server.ark.fail_deck_reads = False
        _room_kept(busy + held)
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width,theme", [(360, "light"), (360, "dark")])
def test_a_tap_on_the_sheets_backdrop_closes_it_and_reaches_nothing_under_it(
    server: Server,  # noqa: F811
    width: int,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    server.ark.collection_tag_lists["alice"] = {}
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/collection")
        url = page.url
        add = page.locator("a.btn-primary, .btn-primary", has_text="Add cards").first
        target = add.bounding_box()
        opener = page.locator(".spanel .sp-open")
        opener.click()
        page.locator("#sp-filters.open").wait_for()
        scrim = page.locator(".sp-scrim")
        assert scrim.count() == 1 and scrim.is_visible()
        assert (
            page.evaluate(CONTRAST, "#sp-filters .sp-sheet-head h2, #sp-filters .sp-sheet-foot .sp-show")
            == []
        )
        page.mouse.click(target["x"] + target["width"] / 2, target["y"] + target["height"] / 2)
        page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
        page.wait_for_timeout(300)
        assert page.url == url, page.url
        assert page.locator(".mtgbox[role=dialog]:not([hidden])").count() == 0
        assert page.locator(".sp-scrim").count() == 0
        assert page.evaluate(
            "() => document.activeElement && document.activeElement.className"
        ) and opener.evaluate("e => e === document.activeElement")
        opener.click()
        page.locator("#sp-filters.open").wait_for()
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
        assert page.locator(".sp-scrim").count() == 0 and opener.evaluate("e => e === document.activeElement")
        assert page.evaluate(MEASURE) == [] and errors == []
        browser.close()


TILE_FACTS = """() => [...document.querySelectorAll('.wdg .det')].map((d) => {
  const own = [...d.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join('');
  const line = d.querySelector('.tx.ui-dots.balanced');
  const box = (line || d).getBoundingClientRect();
  return {tile: d.parentElement.querySelector('.lab').textContent.trim(), own, text: d.textContent.trim(),
    facts: line ? [...line.children].map((c) => {
      const r = c.getBoundingClientRect(), b = getComputedStyle(c, '::after');
      return {text: c.textContent.trim(), left: Math.round(r.left), right: Math.round(r.right),
        lines: c.getClientRects().length, dot: b.content.includes('·')};
    }) : null,
    left: Math.round(box.left), right: Math.round(box.right)};
})"""

DOTTED_TILES = [
    ("/admin/activity", "Last 24 hours"),
    ("/activity", "Last 7 days"),
    ("/proposals", "Waiting for you"),
    ("/proposals", "Last 7 days"),
    ("/history", "Snapshots kept"),
    ("/admin", "Members"),
]


@pytest.mark.parametrize("width,zoom", [(1280, "none"), (360, "none"), (360, "root")])
def test_a_tiles_facts_never_leave_a_dot_at_the_end_of_a_line(
    server: Server,  # noqa: F811
    width: int,
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    from .test_recheck_0746_browser import _balanced_facts

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        for path, tile in DOTTED_TILES:
            open_page(page, f"{server.base}{path}")
            fold = page.locator("label.glance-lbl").first
            if fold.count() and fold.is_visible():
                fold.click()
            if zoom == "root":
                page.evaluate(ROOT_200)
                redrawn(page)
            dets = page.evaluate(TILE_FACTS)
            assert all(d["right"] > d["left"] for d in dets), (path, dets)
            assert all("·" not in d["own"] for d in dets), (path, [d for d in dets if "·" in d["own"]])
            mine = [d for d in dets if d["tile"].replace("\xa0", " ") == tile]
            assert len(mine) == 1 and mine[0]["facts"] and len(mine[0]["facts"]) >= 2, (path, tile, dets)
            got = mine[0]
            assert not got["facts"][-1]["dot"] and all(f["dot"] for f in got["facts"][:-1]), got
            for f in got["facts"]:
                assert f["left"] >= got["left"] - 1 and f["right"] <= got["right"] + 1, (path, f, got)
                if f["lines"] > 1:
                    assert f["right"] - f["left"] >= got["right"] - got["left"] - 2, (path, f, got)
            if width == 1280:
                i = [d["tile"].replace("\xa0", " ") for d in dets].index(tile)
                _balanced_facts(page, f".wdg .det >> nth={i} >> .tx.ui-dots.balanced")
        assert errors == []
        browser.close()
