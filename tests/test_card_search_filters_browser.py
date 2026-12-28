from __future__ import annotations

import copy
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from .test_cardsearch_browser import SIZES, _chromium, _page
from .test_editor_browser import _link
from .test_overflow_sweep_browser import MEASURE
from .test_suggest_browser import Server
from .waits import expect, frame, open_page, page_ready, poll, reload_page, settled

PICK_ORDER = "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }"

pytest.importorskip("playwright")

SHOTS = os.environ.get("MTG_CARD_SEARCH_SHOTS")

CONTROLS = """
(sel) => {
  const vw = document.documentElement.clientWidth, out = [];
  const root = document.querySelector(sel);
  const sel2 = 'button, input:not([type=hidden]), select:not(.msel-native), summary, a';
  for (const c of root.querySelectorAll(sel2)) {
    if (c.checkVisibility && !c.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    if (!c.getClientRects().length) continue;
    c.scrollIntoView({block: 'center', inline: 'nearest'});
    const b = c.getBoundingClientRect();
    if (!(b.width > 0 && b.height > 0)) continue;
    const label = c.id || c.name || c.innerText.slice(0, 20) || c.className;
    if (b.left < -1 || b.right > vw + 1) out.push(label + ' outside the window');
    const x = b.left + b.width / 2, y = b.top + Math.min(b.height / 2, 12);
    const top = document.elementFromPoint(x, y);
    const own = c.closest('label');
    if (top && !(top === c || c.contains(top) || (own && own.contains(top))))
      out.push(label + ' is covered by ' + top.tagName + '.' + top.className);
  }
  window.scrollTo(0, 0);
  return out;
}
"""

CONTRAST = """
(sel) => {
  function rgb(s) { const m = s.match(/[\\d.]+/g); return m ? m.map(Number) : [0, 0, 0, 0]; }
  function lum(c) {
    const v = c.slice(0, 3).map(x => {
      x /= 255;
      return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function bg(el) {
    for (let e = el; e; e = e.parentElement) {
      const c = rgb(getComputedStyle(e).backgroundColor);
      if (c.length < 4 || c[3] > 0.9) return c;
    }
    return rgb(getComputedStyle(document.body).backgroundColor);
  }
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (!el.getBoundingClientRect().width || !el.innerText.trim()) continue;
    const f = lum(rgb(getComputedStyle(el).color)), b = lum(bg(el));
    const ratio = (Math.max(f, b) + 0.05) / (Math.min(f, b) + 0.05);
    if (ratio < 4.5) out.push(el.innerText.trim().slice(0, 24) + ' ' + ratio.toFixed(2));
  }
  return out;
}
"""


def _lands(n: int, base: dict, start: int = 0) -> list[dict]:
    out = []
    for i in range(start, start + n):
        c = copy.deepcopy(base)
        c["id"] = f"00000000-0000-4000-8000-{i:012d}"
        c["name"] = f"Test Land {i:02d}"
        c["collector_number"] = str(100 + i)
        out.append(c)
    return out


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    tower = next(c for c in s.sf.cards if c["name"] == "Command Tower")
    s.sf.extra_cards = _lands(30, tower)
    s.sf.page_size = 12
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _query(url: str) -> dict[str, list[str]]:
    return parse_qs(urlparse(url).query)


def _more_lands(server: Server) -> None:
    tower = next(c for c in server.sf.cards if c["name"] == "Command Tower")
    server.sf.extra_cards.extend(_lands(30, tower, start=30))


def _names(page) -> list[str]:
    return page.locator("#cardgrid .cc .nm > span:first-child, #cardgrid .nmb").all_inner_texts()


def _wait_count(page, text: str) -> None:
    page.wait_for_function(
        "(t) => (document.getElementById('cs-count') || {}).textContent === t", arg=text, timeout=5000
    )


def test_typing_updates_the_tiles_in_place_and_the_address_follows(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/cards")
        page.evaluate("window.__same = 1")
        assert "Find a card" in page.locator("#cs-results").inner_text()
        page.locator("#c-q").press_sequentially("sol", delay=20)
        _wait_count(page, "2 cards")
        names = _names(page)
        assert names == ["Sol Ring", "Sol Talisman"], names
        assert page.evaluate("window.__same") == 1
        assert _query(page.url) == {"q": ["sol"]}, page.url
        sol = [s for s in server.sf.searches if s.get("q", "").startswith("so")]
        assert len(sol) == 1, sol
        page.locator("#c-q").fill("zzzz")
        page.wait_for_function(
            "() => /No card matches/.test(document.getElementById('cs-results').innerText)"
        )
        assert page.locator("#cardgrid .cc").count() == 0
        page.locator("#c-q").fill("sol r")
        _wait_count(page, "1 card")
        reload_page(page)
        assert page.locator("#c-q").input_value() == "sol r"
        assert _names(page) == ["Sol Ring"]
        assert errors == [], errors
        browser.close()


def test_a_type_chip_narrows_and_flips_to_not_and_clear_empties_everything(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "dark", exe)
        open_page(page, f"{server.base}/cards?q=mountain")
        _wait_count(page, "2 cards")
        page.locator(".sp-open").click()
        box = page.locator("#p-t")
        box.wait_for(state="visible", timeout=3000)
        box.click()
        box.press_sequentially("crea", delay=20)
        opt = page.locator("#o-t li.opt", has_text="Creature").first
        opt.wait_for(timeout=5000)
        opt.click()
        chip = page.locator("[data-picker=t] .chips li")
        assert chip.count() == 1 and "Creature" in chip.inner_text()
        _wait_count(page, "1 card")
        assert _names(page) == ["Mountain Goat"]
        assert _query(page.url)["t"] == ["creature"], page.url
        chip.locator(".pol").click()
        assert chip.locator(".pol").inner_text() == "NOT"
        page.wait_for_function(
            "() => [...document.querySelectorAll('#cardgrid .cc .nm > span:first-child')]"
            ".map(e => e.textContent).join('|') === 'Mountain'",
            timeout=5000,
        )
        assert _names(page) == ["Mountain"]
        assert _query(page.url)["t"] == ["-creature"], page.url
        box.click()
        box.press_sequentially("goat", delay=20)
        page.locator("#o-t li.opt", has_text="Use “goat”").wait_for(timeout=3000)
        box.press("Escape")
        box.fill("")
        page.locator(".rbar .sp-clear").click()
        assert page.locator("[data-picker=t] .chips li").count() == 0
        assert page.locator("#c-q").input_value() == ""
        page.wait_for_function("() => /Find a card/.test(document.getElementById('cs-results').innerText)")
        assert urlparse(page.url).path == "/cards" and not urlparse(page.url).query, page.url
        assert errors == [], errors
        browser.close()


def test_load_more_reads_to_the_end_and_the_list_view_and_sort_stay_in_the_search(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    _more_lands(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/cards?q=test+land")
        _wait_count(page, "60 cards")
        page.wait_for_function(MORE_SETTLED, timeout=5000)
        page_ready(page, idle=True)
        first = page.locator("#cardgrid .cc").count()
        assert 0 < first < 60
        page.mouse.wheel(0, 8000)
        page.wait_for_timeout(700)
        assert page.locator("#cardgrid .cc").count() == first
        for _ in range(12):
            n = page.locator("#cardgrid .cc").count()
            if n >= 60:
                break
            page.wait_for_function(MORE_READY, timeout=5000)
            page.locator("#cs-more [data-more]").click()
            page.wait_for_function(f"() => document.querySelectorAll('#cardgrid .cc').length > {n}")
        names = _names(page)
        assert names == [f"Test Land {i:02d}" for i in range(60)], names
        assert page.locator("#cs-more [data-more]").is_hidden()
        page.locator(".segc label[title=List]").click()
        page.wait_for_selector("#cardgrid.cardlist", timeout=5000)
        assert page.evaluate(MEASURE) == []
        open_page(page, f"{server.base}/cards?q=sol")
        assert "cardlist" in (page.locator("#cardgrid").get_attribute("class") or "").split()
        before = len(server.sf.searches)
        page.locator("#f-order").evaluate(PICK_ORDER, "cmc")
        page.wait_for_function("() => location.search.includes('order=cmc')", timeout=5000)
        poll(page, lambda: any(s.get("order") == "cmc" for s in server.sf.searches[before:]))
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width,theme", SIZES)
def test_the_filters_fit_every_width_and_the_phone_panel_opens_and_closes(
    server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/cards?q=sol&r=r&t=artifact")
        _wait_count(page, "1 card")
        assert page.evaluate(MEASURE) == []
        if width < 600:
            assert page.locator("#sp-filters").is_hidden() or not page.locator("#p-t").is_visible()
            assert page.locator(".sp-open .n").inner_text().strip() == "2"
            page.locator(".sp-open").click()
            panel = page.locator("#sp-filters.open")
            panel.wait_for(timeout=3000)
            settled(page)
            box = panel.bounding_box()
            assert box and box["width"] >= width - 1 and box["x"] <= 1, box
            assert page.evaluate(CONTROLS, "#sp-filters.open") == []
            assert page.evaluate(MEASURE) == []
            if SHOTS:
                page.screenshot(path=str(Path(SHOTS) / f"filters-panel-{width}-{theme}.png"))
            page.locator(".sp-show").click()
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
            assert page.evaluate("document.activeElement.classList.contains('sp-open')")
            page.locator(".sp-open").click()
            panel.wait_for(timeout=3000)
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        else:
            assert not page.locator("#p-t").is_visible()
            page.locator(".sp-open").click()
            page.locator("#p-t").wait_for(state="visible", timeout=3000)
            settled(page)
            assert page.evaluate(CONTROLS, "#cs-form") == []
        if width < 600:
            page.locator(".sp-open").click()
        page.locator(".cs-more summary:visible, [data-more-filters]:visible").first.click()
        page.locator("#f-o").wait_for(state="visible", timeout=3000)
        settled(page)
        assert page.evaluate(MEASURE) == []
        texts = ".cs .chips li .nm, .cs label, .cs legend, .cs .hint, .cs summary"
        assert page.evaluate(CONTRAST, texts) == []
        page.locator("#p-t").click()
        page.locator("#o-t li.opt").first.wait_for(timeout=5000)
        settled(page)
        assert page.evaluate(CONTRAST, "#o-t li.opt span") == []
        assert page.evaluate(MEASURE) == []
        if SHOTS:
            page.screenshot(path=str(Path(SHOTS) / f"filters-{width}-{theme}.png"), full_page=width >= 600)
        page.keyboard.press("Escape")
        if width < 600:
            page.keyboard.press("Escape")
        if SHOTS:
            page.locator("#cs-results").scroll_into_view_if_needed()
            page.screenshot(path=str(Path(SHOTS) / f"results-{width}-{theme}.png"))
        assert errors == [], errors
        browser.close()


def test_a_printing_tile_adds_that_printing(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/cards?q=sol+ring&prints=1")
        page.wait_for_selector("#cardgrid[data-printing]", timeout=5000)
        first = page.locator("#cardgrid button[data-add]").first
        code, number = first.get_attribute("data-set-code"), first.get_attribute("data-number")
        assert code and number
        first.click()
        sheet = page.locator(".addsheet.open")
        sheet.wait_for(timeout=3000)
        note = sheet.locator(".note").inner_text()
        assert f"This printing: {code.upper()} #{number}." in note, note
        assert errors == [], errors
        browser.close()


def test_a_search_that_failed_can_be_asked_again_and_old_tiles_go(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/cards?q=sol")
        _wait_count(page, "2 cards")
        server.sf.fail_with = 503
        page.locator("#c-q").fill("sol r")
        page.wait_for_function(
            "() => /can't be reached right now/.test(document.getElementById('cs-status').innerText)",
            timeout=5000,
        )
        assert page.locator("#cardgrid .cc").count() == 0
        assert page.locator("#cs-count").text_content() == "Cards"
        server.sf.fail_with = None
        before = len(server.sf.searches)
        page.locator("#c-q").press("Enter")
        _wait_count(page, "1 card")
        assert len(server.sf.searches) - before == 1, server.sf.searches[before:]
        assert _names(page) == ["Sol Ring"]
        assert page.locator("#cs-status").inner_text() == ""
        server.sf.fail_with = 503
        open_page(page, f"{server.base}/cards?q=sol+t")
        assert "Scryfall can't be reached right now." in page.locator("#cs-status").inner_text()
        server.sf.fail_with = None
        page.locator("#c-q").press("Enter")
        _wait_count(page, "1 card")
        assert _names(page) == ["Sol Talisman"]
        assert errors == [], errors
        browser.close()


MORE_SETTLED = """
() => { const b = document.querySelector('#cs-more [data-more]');
  return !b || b.offsetParent === null || (!b.disabled && b.getAttribute('aria-busy') !== 'true'); }
"""
MORE_READY = """
() => { const b = document.querySelector('#cs-more [data-more]');
  return !!b && !b.disabled && b.getAttribute('aria-busy') !== 'true' && b.offsetParent !== null; }
"""


@pytest.mark.parametrize("handler_delay", [0.0, 0.6])
def test_a_late_next_page_is_not_added_to_a_newer_search(server: Server, handler_delay: float) -> None:
    import threading

    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    _more_lands(server)
    held: list = []

    def hold(route) -> None:
        if handler_delay:
            threading.Timer(handler_delay, held.append, (route,)).start()
        else:
            held.append(route)

    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        page.route("**/cards/api/search?*page=2*", hold)
        page.goto(f"{server.base}/cards?q=test+land", wait_until="domcontentloaded")
        page.wait_for_function("() => document.querySelectorAll('#cardgrid .cc').length > 0", timeout=5000)
        for _ in range(100):
            if held:
                break
            if page.evaluate(MORE_READY):
                page.locator("#cs-more [data-more]").click()
                break
            page.wait_for_timeout(50)
        for _ in range(100):
            if held:
                break
            page.wait_for_timeout(50)
        assert held, "no page-2 request was made"
        assert _query(held[0].request.url)["q"] == ["test land"]
        page.locator("#c-q").fill("sol")
        _wait_count(page, "2 cards")
        try:
            held[0].continue_()
        except Exception:
            pass
        page.wait_for_timeout(800)
        assert _names(page) == ["Sol Ring", "Sol Talisman"], _names(page)
        assert page.locator("#cs-count").text_content() == "2 cards"
        assert page.locator("#cs-more [data-more]").is_hidden()
        page.unroute("**/cards/api/search?*page=2*")
        open_page(page, f"{server.base}/cards?q=test+land")
        _wait_count(page, "60 cards")
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "page=" in r.url else None)
        page.locator("#c-q").press_sequentially("x", delay=10)
        page.evaluate("document.querySelector('#cs-more [data-more]').click()")
        page_ready(page, idle=True)
        page.wait_for_timeout(600)
        assert asked and all(_query(u)["q"] == ["test land"] for u in asked), asked
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width,theme", SIZES)
def test_a_search_too_long_for_scryfall_says_so_at_every_size(server: Server, width: int, theme: str) -> None:
    from urllib.parse import urlencode

    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    words = "This search is too long. Remove some filters or words."
    query = urlencode([("t", f"{'abcdefghij' * 3}{i:02d}") for i in range(40)])
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/cards?{query}")
        notice = page.locator("#cs-status .notice.error")
        assert notice.inner_text().strip() == words
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, "#cs-status .notice.error") == []
        if SHOTS:
            notice.scroll_into_view_if_needed()
            page.screenshot(path=str(Path(SHOTS) / f"too-long-{width}-{theme}.png"))
        assert errors == [], errors
        browser.close()


def test_a_tap_above_a_dropdown_sheet_in_the_phone_panel_only_closes_it(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 360, "light", exe)
        open_page(page, f"{server.base}/cards?q=sol")
        page.locator(".sp-open").click()
        page.locator("#sp-filters.open").wait_for(timeout=3000)
        settled(page)
        colour = page.locator("#sp-filters input[name=c]").first
        colour.scroll_into_view_if_needed()
        box = colour.bounding_box()
        assert box is not None
        page.locator("#sp-filters .msel-btn[aria-label='Format']").click()
        sheet = page.locator(".msel-list.sheet")
        sheet.wait_for(timeout=3000)
        settled(page)
        top = sheet.bounding_box()
        assert top is not None and box["y"] + box["height"] < top["y"], (box, top)
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(page.locator(".msel-list")).to_have_count(0)
        frame(page)
        assert page.locator(".msel-list").count() == 0
        assert not colour.is_checked()
        assert errors == [], errors
        browser.close()


def test_one_escape_closes_the_dropdown_sheet_and_not_the_filters_panel(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 360, "light", exe)
        open_page(page, f"{server.base}/cards?q=sol")
        page.locator(".sp-open").click()
        panel = page.locator("#sp-filters.open")
        panel.wait_for(timeout=3000)
        page.locator("#sp-filters .msel-btn[aria-label='Format']").click()
        page.locator(".msel-list.sheet").wait_for(timeout=3000)
        page.keyboard.press("Escape")
        assert page.locator(".msel-list").count() == 0
        assert panel.count() == 1, "one Escape closed the Filters panel too"
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", [717, 840, 1280])
def test_on_a_fold_and_desktop_the_filters_wait_behind_a_filters_button_that_remembers(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "dark", exe)
        open_page(page, f"{server.base}/cards?q=sol&r=r&t=artifact")
        _wait_count(page, "1 card")
        btn = page.locator(".sp-open")
        assert btn.is_visible() and btn.get_attribute("aria-expanded") == "false"
        assert page.locator(".sp-open .n").inner_text().strip() == "2"
        assert not page.locator("#p-t").is_visible()
        assert page.locator(".sp-sheet-head").is_hidden() and page.locator(".sp-sheet-foot").is_hidden()
        box = btn.bounding_box()
        assert box and box["height"] >= (44 if width < 900 else 39), box
        folded_top = page.locator("#cs-results").bounding_box()["y"]
        assert page.evaluate(MEASURE) == []
        btn.click()
        page.locator("#p-t").wait_for(state="visible", timeout=3000)
        settled(page)
        assert btn.get_attribute("aria-expanded") == "true"
        assert page.locator(".sp-sheet-head").is_hidden()
        assert page.evaluate(CONTROLS, "#cs-form") == []
        assert page.evaluate(MEASURE) == []
        assert page.locator("#cs-results").bounding_box()["y"] > folded_top + 100
        reload_page(page)
        _wait_count(page, "1 card")
        assert page.locator("#p-t").is_visible()
        assert page.locator(".sp-open").get_attribute("aria-expanded") == "true"
        assert server.db.get_pref("user-1", "cards.filters") == "open"
        page.keyboard.press("Escape")
        assert page.locator("#p-t").is_visible()
        page.locator(".sp-open").focus()
        page.keyboard.press("Enter")
        page.locator("#p-t").wait_for(state="hidden", timeout=3000)
        assert page.locator(".sp-open").get_attribute("aria-expanded") == "false"
        assert page.evaluate("document.activeElement.classList.contains('sp-open')")
        reload_page(page)
        _wait_count(page, "1 card")
        assert not page.locator("#p-t").is_visible()
        assert server.db.get_pref("user-1", "cards.filters") == "closed"
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", [360, 840])
def test_without_scripts_the_filters_show_at_every_width(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": width, "height": 860}, java_script_enabled=False)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}/cards?q=sol")
        assert page.locator("#p-t").is_visible()
        assert page.locator(".sp-open").is_hidden()
        assert page.locator(".sp-sheet-head").is_hidden()
        assert page.evaluate(MEASURE) == []
        browser.close()
