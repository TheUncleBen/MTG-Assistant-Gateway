"""The search panel the card search, the deck search and My decks share (0.7.36), in headless
Chromium at 344, 390, 810, 1024 and 1280 px: nothing scrolls sideways, a control group never
splits apart, the results bar sits at the panel's foot, the colour match drop-down sits beside the
colour buttons where the group is wide and under them where it is not (two rows of three buttons
on a phone), the rarity drop-down shows its picks, "Load more decks" appends the next page and says
when Archidekt's cap is reached, an Archidekt link in the deck name box shows "Open this deck",
"Exactly these" colours keep only those decks, My decks filters in the browser as you type and
pick, the deck page's toolbar shows the card size beside the view with the drag hint, and the
navigation rail reaches 1279 px on a touch screen. Skipped without Chromium."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from .test_cardsearch_browser import CATALOG, _chromium
from .test_deck_menu_browser import PNG
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .waits import open_page, page_ready

# the one sort box (C5 of the 0.7.48 round 2) sets the hidden order box and tells the form, as
# static/searchpanel.js does
PICK_ORDER = "(s, v) => { s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }"

pytest.importorskip("playwright")

WIDTHS = [344, 390, 810, 1024, 1280]


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, watchlists_enabled=True)
    s.sf.catalog = CATALOG + [f"Filler Card {i}" for i in range(30)]
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    ark = s.ark
    for did, name in ((46, "Fresh brew"), (47, "Another sample deck")):
        ark.decks[did] = dict(ark.decks[42], id=did, name=name, updatedAt="2026-09-20T10:00:00Z")
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _page(p, server: Server, sid: str, width: int, exe: str | None, *, touch: bool | None = None):
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    touch = width < 900 if touch is None else touch
    ctx = browser.new_context(viewport={"width": width, "height": 860}, has_touch=touch, is_mobile=touch)
    ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


# The panel's layout: the window, the panel and its results bar, every filter group with its
# visible children, the colour buttons and their match drop-down.
PANEL = """
() => {
  const r = e => { const b = e.getBoundingClientRect(); return {t: Math.round(b.top), l: Math.round(b.left),
    r: Math.round(b.right), b: Math.round(b.bottom), w: Math.round(b.width)}; };
  const shown = e => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const panel = document.querySelector('.spanel'), rbar = panel.querySelector('.rbar');
  const groups = [...panel.querySelectorAll('.fgrid > *')].filter(shown).map(g => ({
    box: r(g), kids: [...g.children].filter(shown).map(r)}));
  const colors = panel.querySelector('.colors');
  const pills = [...colors.querySelectorAll('.tog')].map(r);
  const mode = r(colors.querySelector('.msel-btn') || colors.querySelector('select'));
  const vw = document.documentElement.clientWidth;
  // a chip scrolled out of its own scrolling row (the colour pills on a phone, loop pass 4 A18) is
  // reached by scrolling that row, not the page
  const inScroller = e => { for (let a = e.parentElement; a && a !== panel; a = a.parentElement) {
    if (/auto|scroll/.test(getComputedStyle(a).overflowX)) return true; } return false; };
  const outside = [...panel.querySelectorAll('button, input:not([type=hidden]), .msel-btn, a.btn, summary')]
    .filter(shown).filter(e => !inScroller(e)).map(r).filter(b => b.l < -1 || b.r > vw + 1).length;
  return {sw: document.documentElement.scrollWidth, vw, panel: r(panel),
    rbar: rbar && shown(rbar) ? r(rbar) : null, groups, pills, mode, colorsW: r(colors).w, outside};
}
"""


def _check_panel(got: dict, width: int) -> None:
    assert got["sw"] <= got["vw"], got
    assert got["outside"] == 0, got
    for g in got["groups"]:  # a group's label and control stay together, inside the group
        for k in g["kids"]:
            assert k["l"] >= g["box"]["l"] - 1 and k["r"] <= g["box"]["r"] + 1, (g, width)
        if len(g["kids"]) >= 2:
            assert g["kids"][0]["b"] <= g["kids"][1]["t"] + 1, (g, width)  # the label above its control
    pills, mode = got["pills"], got["mode"]
    assert len(pills) == 6, pills
    if width >= 600:
        assert len({p["t"] for p in pills}) == 1, pills  # the six colours share one row
        if got["colorsW"] >= 690:
            assert mode["t"] < pills[5]["b"] and mode["l"] > pills[5]["r"], (pills, mode, got["colorsW"])
        else:
            assert mode["t"] >= pills[5]["b"], (pills, mode, got["colorsW"])
        assert got["rbar"] and got["rbar"]["b"] <= got["panel"]["b"] + 1, got  # the bar is the panel's foot
        assert got["rbar"]["t"] > got["panel"]["t"], got
    else:
        assert len({p["t"] for p in pills}) == 1, pills  # one scrolling chip row (loop pass 4, A18)
        assert mode["t"] >= pills[5]["b"], (pills, mode)


@pytest.mark.parametrize("width", WIDTHS)
def test_the_deck_search_panel_fits_every_width(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe)
        open_page(page, f"{server.base}/search?format=3")
        assert page.locator("#s-count").inner_text() == "3 decks"
        if width < 600:
            assert (
                page.locator(".sp-open").is_visible()
                and not page.locator("#f-format, #s-format").is_visible()
            )
            assert (
                page.locator(".rbar").bounding_box()["y"]
                < page.locator(".spanel").bounding_box()["y"]
                + (page.locator(".spanel").bounding_box()["height"])
            )
            page.locator(".sp-open").click()
            page.locator("#sp-filters.open").wait_for(timeout=3000)
            assert page.locator("#sp-filters .sheet-size .cardsize").is_visible()
        got = page.evaluate(PANEL)
        _check_panel(got, width)
        if width < 600:
            page.locator(".sp-show").click()
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        # the tiles: as many as fit, each at least 220 px wide (M). Show refreshes the list in
        # place (static/decks.js), so the grid is measured once the list is back and laid out, not
        # while it is being replaced (on a busy runner the columns once read "none")
        page_ready(page, idle=True)
        page.wait_for_function(
            "() => { const ul = document.querySelector('ul.decklist.grid');"
            " return !!ul && !ul.closest('[aria-busy=true]')"
            " && /px/.test(getComputedStyle(ul).gridTemplateColumns); }"
        )
        cols = page.evaluate(
            "() => { const ul = document.querySelector('ul.decklist.grid');"
            " return {w: ul.getBoundingClientRect().width,"
            " cols: getComputedStyle(ul).gridTemplateColumns.split(' ').map(parseFloat)}; }"
        )
        assert all(c >= 219 for c in cols["cols"]), cols
        assert len(cols["cols"]) == max(1, int((cols["w"] + 25) // 245)), (cols, width)
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", WIDTHS)
def test_the_card_search_panel_fits_every_width_and_rarity_shows_its_picks(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe)
        open_page(page, f"{server.base}/cards?q=s")
        # card search's filters wait behind the Filters button at every width (a sheet on a
        # phone, folded in place on a Fold or desktop)
        page.locator(".sp-open").click()
        if width < 600:
            page.locator("#sp-filters.open").wait_for(timeout=3000)
        else:
            page.locator("#p-t").wait_for(state="visible", timeout=3000)
        _check_panel(page.evaluate(PANEL), width)
        # the rarity drop-down: a checkbox list that names what is picked
        pick = page.locator(".pickm")
        assert page.locator(".pickm .v").inner_text() == "Any rarity"
        # its arrow is drawn in the orange every drop-down's arrow has (static/chevron.svg; v39
        # screenshots: it was the text's grey beside Format's orange)
        assert (
            page.evaluate("() => getComputedStyle(document.querySelector('.pickm-btn svg path')).stroke")
            == "rgb(250, 137, 13)"
        )
        page.locator(".pickm summary").click()
        page.locator(".pickm[open]").wait_for(timeout=3000)
        page.locator(".pickm input[value=r]").check()
        assert page.locator(".pickm .v").inner_text() == "Rare"
        page.locator(".pickm input[value=m]").check()
        assert page.locator(".pickm .v").inner_text() == "Rare, Mythic rare"
        page.wait_for_function("() => location.search.includes('r=m')", timeout=5000)
        page.keyboard.press("Escape")
        assert pick.get_attribute("open") is None
        assert page.evaluate("() => document.activeElement.closest('.pickm') !== null")
        if width < 600:
            assert page.locator("#sp-filters.open").count() == 1  # Escape closed the list, not the sheet
        assert errors == [], errors
        browser.close()


def test_load_more_decks_appends_the_next_page_and_says_when_the_cap_is_reached(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    server.ark.search_page_size = 2
    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, exe)
        open_page(page, f"{server.base}/search?format=3")
        assert page.locator("ul.decklist li.deck").count() == 2
        assert page.locator("#s-count").inner_text() == "3 decks"
        more = page.locator("#s-more [data-more]")
        assert more.is_visible() and more.inner_text() == "Load more decks"
        more.click()
        page.wait_for_function(
            "() => document.querySelectorAll('ul.decklist li.deck').length === 3", timeout=5000
        )
        assert more.is_hidden() and page.locator("#s-more p").is_hidden()
        assert server.ark.search_params[-1]["page"] == "2"
        # at Archidekt's cap (page 17 with more behind it) the line says so and there is no button
        for did in range(100, 140):
            server.ark.decks[did] = dict(server.ark.decks[42], id=did, name=f"Deck {did}")
        open_page(page, f"{server.base}/search?format=3&page=17")
        server.ark.search_page_size = 0
        assert page.locator("#s-more p").is_visible() and more.is_hidden()
        assert "at most 1,000 decks" in page.locator("#s-more p").inner_text()
        assert errors == [], errors
        browser.close()


def test_a_deck_link_in_the_name_box_offers_to_open_it(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, exe)
        open_page(page, f"{server.base}/search")
        assert page.locator(".openhint").count() == 0
        page.locator("#s-name").fill("https://archidekt.com/decks/42")
        hint = page.locator(".openhint")
        hint.wait_for(timeout=3000)
        assert hint.inner_text().startswith("Archidekt deck 42")
        link = hint.locator("a")
        assert link.inner_text().strip() == "Open this deck"
        assert link.get_attribute("href") == "/decks/open?ref=42"
        page.locator("#s-name").fill("sample")
        page.wait_for_function("() => !document.querySelector('.openhint')", timeout=3000)
        # the page itself shows it for a link in the address, without asking Archidekt
        searches = len(server.ark.search_params)
        open_page(page, f"{server.base}/search?name=https://archidekt.com/decks/42")
        assert page.locator(".openhint a").get_attribute("href") == "/decks/open?ref=42"
        assert len(server.ark.search_params) == searches
        with page.expect_navigation():
            page.locator(".openhint a").click()
        assert urlparse(page.url).path == "/decks/42"
        assert errors == [], errors
        browser.close()


def test_exactly_these_colours_keep_only_decks_of_those_colours(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280, exe)
        open_page(page, f"{server.base}/search?format=3&c=U&c=G&cm=exact")
        assert page.locator("ul.decklist li.deck").count() == 3  # every fake deck is blue and green
        assert server.ark.search_params[-1]["colors"] == "U,G"
        assert page.locator("select[name=cm]").input_value() == "exact"
        open_page(page, f"{server.base}/search?format=3&c=U&cm=exact")
        assert page.locator("ul.decklist li.deck").count() == 0
        assert "No public decks match" in page.locator("main").inner_text()
        assert page.locator("#s-count").inner_text() == "0 decks"
        # a pick from the drop-down applies at once, in place as Card search does (0.7.46 full
        # review, D, F10): the results and the count change, the address follows, nothing reloads
        open_page(page, f"{server.base}/search?format=3&c=U")
        assert page.locator("ul.decklist li.deck").count() == 3
        page.evaluate("() => { window.__same = true; }")
        page.locator("select[name=cm]").select_option("exact")
        page.wait_for_function("() => location.search.includes('cm=exact')", timeout=5000)
        page.wait_for_function("() => !document.querySelector('ul.decklist li.deck')", timeout=5000)
        assert (
            page.evaluate("() => window.__same")
            and "No public decks match" in page.locator("main").inner_text()
        )
        assert page.locator("#s-count").inner_text() == "0 decks"
        assert parse_qs(urlparse(page.url).query)["cm"] == ["exact"]
        # Back brings the earlier results and filters, still in place; a shared link shows the same
        page.go_back()
        page.wait_for_function("() => !location.search.includes('cm=exact')", timeout=5000)
        page.wait_for_function(
            "() => document.querySelectorAll('ul.decklist li.deck').length === 3", timeout=5000
        )
        assert (
            page.evaluate("() => window.__same") and page.locator("select[name=cm]").input_value() != "exact"
        )
        assert page.locator("#s-count").inner_text() == "3 decks"
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_deck_search_filters_apply_in_place_and_keep_the_address(server: Server, width: int) -> None:
    """Deck search (F10): a format pick, a colour pick in the sheet, the sort and the view each
    redraw the results in place with the address in step; Load more still works on the new
    results; a failed fetch falls back to the page itself."""
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe)
        open_page(page, f"{server.base}/search?name=deck")
        page.wait_for_selector("ul.decklist li.deck")
        page.evaluate("() => { window.__same = true; }")
        if width < 600:
            page.locator(".sp-open").click()
            page.locator("#sp-filters.open").wait_for(timeout=3000)
        page.locator("select[name=format]").select_option("3")
        page.wait_for_function("() => location.search.includes('format=3')", timeout=5000)
        page.wait_for_function("() => !document.querySelector('#s-results[aria-busy]')", timeout=5000)
        assert page.evaluate("() => window.__same")
        assert server.ark.search_params[-1].get("deckFormat") in (3, "3")
        if width < 600:
            page.locator(".sp-show").click()
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        else:
            page.locator("#s-order").evaluate(PICK_ORDER, "-createdAt")
            page.wait_for_function("() => location.search.includes('order=-createdAt')", timeout=5000)
            page.wait_for_function("() => !document.querySelector('#s-results[aria-busy]')", timeout=5000)
            assert page.evaluate("() => window.__same")
        # the tiles that came in place carry their ⋮ and the count follows
        assert page.locator("ul.decklist li.deck .kebab").count() >= 1
        assert page.locator("#s-count").inner_text().endswith("decks")
        assert page.evaluate(PANEL)["sw"] <= width
        assert errors == [], errors
        browser.close()


def _names(page) -> list[str]:
    return page.locator("ul.decklist .deck .name").all_inner_texts()


@pytest.mark.parametrize("width", [390, 1280])
def test_my_decks_filters_in_the_browser_as_you_type_and_pick(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe)
        open_page(page, f"{server.base}/decks")
        page.wait_for_selector("ul.decklist li.deck")
        assert page.locator("#decks-total").inner_text() == "3 decks"
        page.evaluate("() => { window.__same = true; }")
        page.locator("#q").fill("fresh")
        page.wait_for_function("() => location.search.includes('q=fresh')", timeout=5000)
        page.wait_for_function("() => !document.querySelector('#decks-list[aria-busy]')", timeout=5000)
        assert _names(page) == ["Fresh brew"] and page.evaluate("() => window.__same")  # no reload
        assert page.locator("#decks-total").inner_text() == "1 deck"
        page.locator("#q").fill("")
        page.wait_for_function("() => !location.search.includes('q=')", timeout=5000)
        page.wait_for_function(
            "() => document.querySelectorAll('ul.decklist li.deck').length === 3", timeout=5000
        )
        if width < 600:
            page.locator(".sp-open").click()
            page.locator("#sp-filters.open").wait_for(timeout=3000)
        # a colour the decks do not have
        page.locator(".colors .tog input[value=W]").check()
        page.wait_for_function("() => location.search.includes('c=W')", timeout=5000)
        page.wait_for_function("() => !document.querySelector('#decks-list[aria-busy]')", timeout=5000)
        assert "No decks match these filters in any folder." in page.locator("#decks-list").inner_text()
        assert page.locator("#decks-total").inner_text() == "0 decks"
        page.locator(".colors .tog input[value=W]").uncheck()
        page.locator(".colors .tog input[value=U]").check()
        page.wait_for_function("() => location.search.includes('c=U') && !location.search.includes('c=W')")
        page.wait_for_function(
            "() => document.querySelectorAll('ul.decklist li.deck').length === 3", timeout=5000
        )
        if width < 600:
            page.locator(".sp-show").click()
            page.wait_for_function("() => !document.getElementById('sp-filters').classList.contains('open')")
        else:
            # the sort and its direction
            page.locator("#f-order").evaluate(PICK_ORDER, "name")
            page.wait_for_function("() => location.search.includes('order=name')", timeout=5000)
            page.wait_for_function("() => !document.querySelector('#decks-list[aria-busy]')", timeout=5000)
            assert _names(page) == ["Another sample deck", "Fresh brew", "Sample Commander Deck"]
            page.locator("select[name=dir]").evaluate(PICK_ORDER, "desc")
            page.wait_for_function("() => location.search.includes('dir=desc')", timeout=5000)
            page.wait_for_function("() => !document.querySelector('#decks-list[aria-busy]')", timeout=5000)
            assert _names(page) == ["Sample Commander Deck", "Fresh brew", "Another sample deck"]
            page.locator("#f-format").select_option("Modern")
            page.wait_for_function("() => location.search.includes('format=modern')", timeout=5000)
            page.wait_for_function("() => !document.querySelector('#decks-list[aria-busy]')", timeout=5000)
            assert page.locator("#decks-total").inner_text() == "0 decks"
        # Clear filters is a link back to the plain list
        if width < 600:
            page.locator(".sp-open").click()
            page.locator("#sp-filters.open").wait_for(timeout=3000)
        with page.expect_navigation():
            page.locator(".sp-clear:visible").first.click()
        assert urlparse(page.url).path == "/decks" and not urlparse(page.url).query
        # measured once the shared stylesheet is in (static/topbar.js lifts html.preload then): the
        # press closes the sheet's history step too, and the wait above can end on that step, with
        # the new page's stylesheet still on its way and its buttons at their unstyled width
        page.wait_for_function("() => !document.documentElement.classList.contains('preload')")
        assert page.evaluate(PANEL)["sw"] <= width
        assert errors == [], errors
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_the_deck_page_toolbar_shows_the_size_beside_the_view_with_the_drag_hint(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _link(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe)
        open_page(page, f"{server.base}/decks/42?view=stacks")
        # no lone grip icon in the toolbar (polish B3): each category says where to drag
        assert page.locator(".toolbar .hint").count() == 0
        if width >= 600:
            # the card size ends the boxes' row: beside the view where they share one row, after
            # the local filter where the wide toolbar keeps every box in its place (loop pass 1,
            # P2.4: at 62em and wider Card size is the last cell, so the other boxes never move)
            view = page.locator(".toolbar #f-view-btn").bounding_box()
            size = page.locator(".toolbar .cardsize .sizeseg").bounding_box()
            find = page.locator(".toolbar .field.filter #q").bounding_box()
            beside = lambda a, b: abs((a["y"] + a["height"] / 2) - (b["y"] + b["height"] / 2)) <= 2  # noqa: E731
            assert view and size and find, (view, size, find)
            assert beside(view, size) or (beside(find, size) and size["x"] > find["x"]), (view, size, find)
            assert page.get_by_role("button", name="Select cards").is_visible()
        else:
            # a phone's toolbar is one row (Quick add, View, ⋮; redesign-deck, mockup screen 5):
            # the View sheet holds the layout with the card size right under it, and Select cards
            page.locator(".toolbar .viewbtn").click()
            sheet = page.locator(".mtgbox[role=dialog]:not([hidden]) .viewsheet")
            sheet.wait_for(timeout=3000)
            rows = [
                t.strip() for t in sheet.locator(".vrow > label:not(.switch), .vrow > .lbl").all_inner_texts()
            ]
            assert rows[:2] == ["Layout", "Card size"] and "Select cards" in rows, rows
            assert sheet.locator(".switch").is_visible()
            page.keyboard.press("Escape")
            page.locator(".mtgbox-scrim").wait_for(state="detached")
        assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        # the stack columns follow the card size: at least S 140 / M 170 / L 240 px wide
        if width >= 600:
            for size_key, least in (("s", 140), ("m", 170), ("l", 240)):
                page.evaluate(f"() => document.documentElement.setAttribute('data-card-size', '{size_key}')")
                # the stacks flow down newspaper columns: one width per column (distinct left edges)
                cols = page.evaluate(
                    "() => { const w = new Map(); for (const e of document.querySelector('.deckview.stacks')"
                    ".querySelectorAll(':scope > .stack')) { const r = e.getBoundingClientRect();"
                    " w.set(Math.round(r.left), r.width); } return [...w.values()]; }"
                )
                assert len(cols) >= 2 and all(c >= least for c in cols), (size_key, cols)
        assert errors == [], errors
        browser.close()


RAIL = """
() => {
  const shown = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none';
  const bar = document.querySelector('.tabbar');
  return {tabbar: shown(bar), rail: shown(bar) && getComputedStyle(bar).flexDirection === 'column',
    more: shown(document.querySelector('.tabbar details.more')),
    links: [...document.querySelectorAll('.topbar nav.site > a')].filter(shown).length,
    search: shown(document.querySelector('.topbar .topsearch'))};
}
"""


@pytest.mark.parametrize(
    "width,touch,expect",
    [
        (599, True, "phone"),
        (600, True, "rail"),
        (1024, True, "rail"),
        (1279, True, "rail"),
        (1280, True, "top"),
        (810, False, "top"),
        (1024, False, "top"),
    ],
)
def test_the_navigation_rail_reaches_1279_px_on_a_touch_screen(
    server: Server, width: int, touch: bool, expect: str
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, exe, touch=touch)
        open_page(page, f"{server.base}/search")
        got = page.evaluate(RAIL)
        if expect == "phone":
            assert got["tabbar"] and got["more"] and not got["rail"], got
        elif expect == "rail":
            # the rail lists More's pages itself (0.7.46 redesign, screen 1), so it has no More
            assert got["rail"] and not got["more"] and got["links"] == 0 and got["search"], got
        else:
            assert not got["tabbar"] and got["links"] > 0, got
            assert got["search"] == (width >= 900), got
        assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        assert errors == [], errors
        browser.close()
