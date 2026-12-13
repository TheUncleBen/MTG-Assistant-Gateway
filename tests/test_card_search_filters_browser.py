"""The card search's filters in headless Chromium: typing a name updates the tiles in place (no
page load) and the address follows; a type picked from the list becomes a chip that narrows the
results and flips between IS and NOT; the grid's next page comes on the Load more button; the
list view and the sort are part of the search; Clear filters empties everything. On a phone the
filters open as a full-screen panel that "Show cards" closes. At 360, 720 (Fold) and 1280 px,
light and dark: nothing scrolls sideways, every control is uncovered, and the picker's text and
the chips keep a 4.5:1 contrast. Set MTG_CARD_SEARCH_SHOTS=<dir> to also save screenshots.
Skipped without a Chromium build."""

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
from .waits import expect, frame, poll, settled

# the one sort box (C5 of the 0.7.48 round 2) sets the hidden order box and tells the form, as
# static/searchpanel.js does
PICK_ORDER = "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }"

pytest.importorskip("playwright")

SHOTS = os.environ.get("MTG_CARD_SEARCH_SHOTS")

# Every visible control inside the form (or the open panel) inside the window and uncovered.
CONTROLS = """
(sel) => {
  const vw = document.documentElement.clientWidth, out = [];
  const root = document.querySelector(sel);
  const sel2 = 'button, input:not([type=hidden]), select:not(.msel-native), summary, a';
  for (const c of root.querySelectorAll(sel2)) {
    if (c.checkVisibility && !c.checkVisibility({visibilityProperty: true, opacityProperty: true})) continue;
    if (!c.getClientRects().length) continue;
    // a control is under a sticky head or foot only while scrolled there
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

# Contrast of text against the nearest background with a colour, by WCAG's formula.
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
    """Thirty more lands (60 in all): on a desktop the filters wait folded, so the first screen
    takes more tiles than the fixture's 30 leave for Load more."""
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
        page.goto(f"{server.base}/cards", wait_until="networkidle")
        page.evaluate("window.__same = 1")
        assert "Find a card" in page.locator("#cs-results").inner_text()
        page.locator("#c-q").press_sequentially("sol", delay=20)
        _wait_count(page, "2 cards")
        names = _names(page)
        assert names == ["Sol Ring", "Sol Talisman"], names
        assert page.evaluate("window.__same") == 1  # the tiles changed, the page did not load again
        assert _query(page.url) == {"q": ["sol"]}, page.url
        # one search for the whole word, not one per letter (the 400 ms pause)
        sol = [s for s in server.sf.searches if s.get("q", "").startswith("so")]
        assert len(sol) == 1, sol
        # a name nothing matches says so, and the old tiles go
        page.locator("#c-q").fill("zzzz")
        page.wait_for_function(
            "() => /No card matches/.test(document.getElementById('cs-results').innerText)"
        )
        assert page.locator("#cardgrid .cc").count() == 0
        # the address restores the search on reload
        page.locator("#c-q").fill("sol r")
        _wait_count(page, "1 card")
        page.reload(wait_until="networkidle")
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
        page.goto(f"{server.base}/cards?q=mountain", wait_until="networkidle")
        _wait_count(page, "2 cards")
        page.locator(".sp-open").click()  # the filters wait folded on a desktop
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
        # IS becomes NOT: every Mountain that is not a creature
        chip.locator(".pol").click()
        assert chip.locator(".pol").inner_text() == "NOT"
        # the count stays "1 card", so wait for the tile itself to change
        page.wait_for_function(
            "() => [...document.querySelectorAll('#cardgrid .cc .nm > span:first-child')]"
            ".map(e => e.textContent).join('|') === 'Mountain'",
            timeout=5000,
        )
        assert _names(page) == ["Mountain"]
        assert _query(page.url)["t"] == ["-creature"], page.url
        # a word the list does not have is offered as typed
        box.click()
        box.press_sequentially("goat", delay=20)
        page.locator("#o-t li.opt", has_text="Use “goat”").wait_for(timeout=3000)
        box.press("Escape")
        box.fill("")
        # Clear filters empties the chips, the name and the results
        page.locator(".rbar .sp-clear").click()
        assert page.locator("[data-picker=t] .chips li").count() == 0
        assert page.locator("#c-q").input_value() == ""
        page.wait_for_function("() => /Find a card/.test(document.getElementById('cs-results').innerText)")
        assert urlparse(page.url).path == "/cards" and not urlparse(page.url).query, page.url
        assert errors == [], errors
        browser.close()


def test_load_more_reads_to_the_end_and_the_list_view_and_sort_stay_in_the_search(server: Server) -> None:
    """The first answer fills the screen and a few rows by itself (0.7.39); after that the next
    page comes on the Load more button only, never by scrolling (UI overhaul 2026-10-21)."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    _more_lands(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        page.goto(f"{server.base}/cards?q=test+land", wait_until="networkidle")
        _wait_count(page, "60 cards")
        page.wait_for_function(MORE_SETTLED, timeout=5000)  # the screen's fill has ended
        page.wait_for_load_state("networkidle")
        first = page.locator("#cardgrid .cc").count()
        assert 0 < first < 60
        page.mouse.wheel(0, 8000)
        # fixed wait: a negative check: scrolling loads nothing within 700 ms
        page.wait_for_timeout(700)
        assert page.locator("#cardgrid .cc").count() == first  # scrolling loads nothing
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
        # the list view: rows, chosen in the results head, kept in a cookie for the next visit
        page.locator(".segc label[title=List]").click()
        page.wait_for_selector("#cardgrid.cardlist", timeout=5000)
        assert page.evaluate(MEASURE) == []
        page.goto(f"{server.base}/cards?q=sol", wait_until="networkidle")
        assert page.locator("#cardgrid").get_attribute("class") == "cardlist"
        # a sort change runs the search again with that order
        before = len(server.sf.searches)
        page.locator("#f-order").evaluate(PICK_ORDER, "cmc")
        page.wait_for_function("() => location.search.includes('order=cmc')", timeout=5000)
        # the search itself, as the fake Scryfall saw it (a wait for the network to go quiet
        # returned at once on CI: the page had gone quiet already, before the new search began)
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
        page.goto(f"{server.base}/cards?q=sol&r=r&t=artifact", wait_until="networkidle")
        _wait_count(page, "1 card")
        assert page.evaluate(MEASURE) == []
        if width < 600:
            # the filters wait behind a button that counts the ones in use
            assert page.locator("#sp-filters").is_hidden() or not page.locator("#p-t").is_visible()
            assert page.locator(".sp-open .n").inner_text().strip() == "2"
            page.locator(".sp-open").click()
            panel = page.locator("#sp-filters.open")
            panel.wait_for(timeout=3000)
            settled(page)  # its opening (a slide, a fold) ends before anything is measured
            box = panel.bounding_box()
            assert box and box["width"] >= width - 1 and box["x"] <= 1, box
            assert page.evaluate(CONTROLS, "#sp-filters.open") == []
            assert page.evaluate(MEASURE) == []
            if SHOTS:
                page.screenshot(path=str(Path(SHOTS) / f"filters-panel-{width}-{theme}.png"))
            # the panel's button names the count and closes it
            page.locator(".sp-show").click()
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
            assert page.evaluate("document.activeElement.classList.contains('sp-open')")
            # Escape closes it too
            page.locator(".sp-open").click()
            panel.wait_for(timeout=3000)
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        else:
            # on a Fold or desktop the groups wait folded behind the same button, and unfold in place
            assert not page.locator("#p-t").is_visible()
            page.locator(".sp-open").click()
            page.locator("#p-t").wait_for(state="visible", timeout=3000)
            settled(page)
            assert page.evaluate(CONTROLS, "#cs-form") == []
        # the open More filters fits as well
        if width < 600:
            page.locator(".sp-open").click()
        page.locator(".cs-more summary:visible, [data-more-filters]:visible").first.click()
        page.locator("#f-o").wait_for(state="visible", timeout=3000)
        settled(page)
        assert page.evaluate(MEASURE) == []
        texts = ".cs .chips li .nm, .cs label, .cs legend, .cs .hint, .cs summary"
        assert page.evaluate(CONTRAST, texts) == []
        # the type list's options are readable in both themes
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
        page.goto(f"{server.base}/cards?q=sol+ring&prints=1", wait_until="networkidle")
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
    """An error answer lets Search or Enter ask the same search again (the form is unchanged), and
    the tiles of the earlier search are not left under the error. The same holds when the page's
    own first search failed."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        page.goto(f"{server.base}/cards?q=sol", wait_until="networkidle")
        _wait_count(page, "2 cards")
        server.sf.fail_with = 503
        page.locator("#c-q").fill("sol r")
        page.wait_for_function(
            "() => /can't be reached right now/.test(document.getElementById('cs-status').innerText)",
            timeout=5000,
        )
        assert page.locator("#cardgrid .cc").count() == 0  # the "sol" tiles are not this search's
        assert page.locator("#cs-count").text_content() == "Cards"
        server.sf.fail_with = None
        before = len(server.sf.searches)
        page.locator("#c-q").press("Enter")  # the same search again
        _wait_count(page, "1 card")
        assert len(server.sf.searches) - before == 1, server.sf.searches[before:]
        assert _names(page) == ["Sol Ring"]
        assert page.locator("#cs-status").inner_text() == ""
        # the page's own first search failed: Enter asks it again
        server.sf.fail_with = 503
        page.goto(f"{server.base}/cards?q=sol+t", wait_until="networkidle")
        assert "Scryfall can't be reached right now." in page.locator("#cs-status").inner_text()
        server.sf.fail_with = None
        page.locator("#c-q").press("Enter")
        _wait_count(page, "1 card")
        assert _names(page) == ["Sol Talisman"]
        assert errors == [], errors
        browser.close()


# The page asks for page 2 by itself while the first tiles don't fill the screen; "Load more" is busy
# until it answers.
# the button is ready, or gone because every card is on screen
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
    """A next page asked for before the name changed is not added under the new search's tiles,
    and "Load more" asks for the next page of the search on screen, not of newer typed text.
    ``handler_delay`` forces the timing that made it flaky in CI: the page has already asked for
    page 2 (the button is busy) while the test's list of held requests is still empty."""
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
        # click only a ready button: a busy one means page 2 is already on its way to `hold`
        for _ in range(100):
            if held:
                break
            if page.evaluate(MORE_READY):
                page.locator("#cs-more [data-more]").click()
                break
            page.wait_for_timeout(50)  # fixed wait: poll interval of a loop with a deadline
        for _ in range(100):  # the request reaches `hold` (late on purpose with handler_delay)
            if held:
                break
            page.wait_for_timeout(50)  # fixed wait: poll interval of a loop with a deadline
        assert held, "no page-2 request was made"
        assert _query(held[0].request.url)["q"] == ["test land"]
        page.locator("#c-q").fill("sol")
        _wait_count(page, "2 cards")
        try:
            held[0].continue_()  # the old page's answer arrives late (or was already called off)
        except Exception:  # noqa: BLE001 - an aborted request cannot be continued, which is the point
            pass
        # fixed wait: a negative check: the old page's late answer changes nothing within 800 ms
        page.wait_for_timeout(800)
        assert _names(page) == ["Sol Ring", "Sol Talisman"], _names(page)
        assert page.locator("#cs-count").text_content() == "2 cards"
        assert page.locator("#cs-more [data-more]").is_hidden()
        # "Load more" within the typing pause asks for the next page of the tiles on screen
        page.unroute("**/cards/api/search?*page=2*")
        page.goto(f"{server.base}/cards?q=test+land", wait_until="networkidle")
        _wait_count(page, "60 cards")
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "page=" in r.url else None)
        page.locator("#c-q").press_sequentially("x", delay=10)  # the search waits 400 ms
        page.evaluate("document.querySelector('#cs-more [data-more]').click()")
        page.wait_for_load_state("networkidle")
        # fixed wait: a negative check over the search's 400 ms debounce: no request for the new
        # words' page goes out within 600 ms
        page.wait_for_timeout(600)
        assert asked and all(_query(u)["q"] == ["test land"] for u in asked), asked
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width,theme", SIZES)
def test_a_search_too_long_for_scryfall_says_so_at_every_size(server: Server, width: int, theme: str) -> None:
    """A search over Scryfall's length is refused whole, not cut: the page's notice
    says so, fits the window and keeps a 4.5:1 contrast."""
    from urllib.parse import urlencode

    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    words = "This search is too long. Remove some filters or words."
    query = urlencode([("t", f"{'abcdefghij' * 3}{i:02d}") for i in range(40)])
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        page.goto(f"{server.base}/cards?{query}", wait_until="networkidle")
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
    """On a phone a dropdown in the Filters panel opens as a sheet over a dim
    background. A tap on the dimmed part (here on the first colour, above the sheet) closes the
    sheet and nothing else: the colour stays off."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 360, "light", exe)
        page.goto(f"{server.base}/cards?q=sol", wait_until="networkidle")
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
        assert top is not None and box["y"] + box["height"] < top["y"], (box, top)  # it's above the sheet
        page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(page.locator(".msel-list")).to_have_count(0)
        frame(page)  # the tap's click has landed too
        assert page.locator(".msel-list").count() == 0
        assert not colour.is_checked()
        assert errors == [], errors
        browser.close()


def test_one_escape_closes_the_dropdown_sheet_and_not_the_filters_panel(server: Server) -> None:
    """On a phone, Escape on an open dropdown sheet in the Filters panel closes the
    sheet only; the next Escape closes the panel."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 360, "light", exe)
        page.goto(f"{server.base}/cards?q=sol", wait_until="networkidle")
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
    """Mockup screen 5 (0.7.46, owner 11-01): on a Fold and on desktop the filter groups sit
    folded behind the same Filters button phones have, so the first result starts near the top;
    the button counts the filters in use, opens them in place (no full-screen sheet at these
    widths), works from the keyboard, is 44 px tall, and its last state follows the account."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "dark", exe)
        page.goto(f"{server.base}/cards?q=sol&r=r&t=artifact", wait_until="networkidle")
        _wait_count(page, "1 card")
        btn = page.locator(".sp-open")
        assert btn.is_visible() and btn.get_attribute("aria-expanded") == "false"
        assert page.locator(".sp-open .n").inner_text().strip() == "2"
        assert not page.locator("#p-t").is_visible()  # the type picker waits behind the button
        assert page.locator(".sp-sheet-head").is_hidden() and page.locator(".sp-sheet-foot").is_hidden()
        box = btn.bounding_box()
        assert box and box["height"] >= (44 if width < 900 else 39), box  # 44 px on a touch screen
        folded_top = page.locator("#cs-results").bounding_box()["y"]
        assert page.evaluate(MEASURE) == []
        btn.click()
        page.locator("#p-t").wait_for(state="visible", timeout=3000)
        settled(page)
        assert btn.get_attribute("aria-expanded") == "true"
        assert page.locator(".sp-sheet-head").is_hidden()  # in place, not a sheet
        assert page.evaluate(CONTROLS, "#cs-form") == []
        assert page.evaluate(MEASURE) == []
        assert page.locator("#cs-results").bounding_box()["y"] > folded_top + 100
        # the choice follows the account: the page comes back open, with no flash of a closed panel
        page.reload(wait_until="networkidle")
        _wait_count(page, "1 card")
        assert page.locator("#p-t").is_visible()
        assert page.locator(".sp-open").get_attribute("aria-expanded") == "true"
        assert server.db.get_pref("user-1", "cards.filters") == "open"
        # Escape leaves an in-place panel alone; the keyboard folds it from the button
        page.keyboard.press("Escape")
        assert page.locator("#p-t").is_visible()
        page.locator(".sp-open").focus()
        page.keyboard.press("Enter")
        page.locator("#p-t").wait_for(state="hidden", timeout=3000)
        assert page.locator(".sp-open").get_attribute("aria-expanded") == "false"
        assert page.evaluate("document.activeElement.classList.contains('sp-open')")
        page.reload(wait_until="networkidle")
        _wait_count(page, "1 card")
        assert not page.locator("#p-t").is_visible()
        assert server.db.get_pref("user-1", "cards.filters") == "closed"
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", [360, 840])
def test_without_scripts_the_filters_show_at_every_width(server: Server, width: int) -> None:
    """Without scripts nothing can open the phone sheet or unfold the groups on a Fold, so the
    filters show as the plain form they are, with no Filters button (before, a phone without
    scripts had the button and no way to the filters)."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": width, "height": 860}, java_script_enabled=False)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        page.goto(f"{server.base}/cards?q=sol", wait_until="networkidle")
        assert page.locator("#p-t").is_visible()
        assert page.locator(".sp-open").is_hidden()
        assert page.locator(".sp-sheet-head").is_hidden()
        assert page.evaluate(MEASURE) == []
        browser.close()
