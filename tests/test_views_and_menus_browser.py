"""View as is remembered, and short menu items keep one line, in headless Chromium.

Owner test round 0.7.10: a deck switched to Stacks went back to Text when it was opened again,
and the deck list went back from List to Grid. The choice is now kept per browser (a cookie, as
the theme is), so the page renders the chosen view straight away, with no flash of the default.

Owner backlog: short menu items wrapped (the panel hanging from a small button shrank to its
min-width). Every item that fits on one line within the panel's cap keeps one line, every
panel stays inside the window, and a long item wraps instead of widening the panel past it.

The deck's name is hostile (long, unbroken, right-to-left text and emoji). Skipped without
Chromium."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from mtg_gateway.archidekt_csv import parse_export, to_deck_json

from .page_checks import HOSTILE
from .test_editor_browser import PNG, _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, page_ready, redrawn

pytest.importorskip("playwright")

DECK = 51


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    fixture = Path(__file__).parent / "fixtures" / "sample_deck.csv"
    cards = parse_export(fixture.read_text(encoding="utf-8"))
    s.ark.decks[DECK] = to_deck_json(cards[:14], deck_id=DECK, name=HOSTILE, owner="alice")
    s.ark.users["alice"]["decks"].append(DECK)
    # one card in the collection: an empty one shows no results bar (no Grid or List to pick)
    s.ark.collections.setdefault("alice", {})[5001] = s.ark._collection_row(
        5001, s.ark.printing(9003), {"quantity": 1}
    )
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _start(server: Server, width: int, *, touch: bool = False):
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    p = sync_playwright().start()
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=touch, is_mobile=touch)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return p, browser, page, errors


def _pick(page, select_id: str, label: str) -> None:
    """Choose ``label`` in the themed View as dropdown (the list opens from its button)."""
    page.locator(f".field:has(#{select_id}) .msel-btn").click()
    with page.expect_navigation(wait_until="load"):
        page.locator("[role=listbox] [role=option]", has_text=label).first.click()
    page_ready(page, idle=True)


def _pick_view(page, label: str) -> None:
    """Choose the deck page's view: from View as on a wide screen, from the View sheet's Layout
    on a phone (the redesigned phone toolbar is one row, Quick add, View and ⋮)."""
    if page.locator(".field:has(#f-view) .msel-btn").is_visible():
        _pick(page, "f-view", label)
        return
    page.locator(".toolbar .viewbtn").click()
    layout = page.locator(".viewsheet #vs-view")
    layout.wait_for(timeout=3000)
    with page.expect_navigation(wait_until="load"):
        layout.select_option(label=label)
    page_ready(page, idle=True)


def _to_collection(page) -> None:
    """Binder in the site's own links, then its Archidekt collection row (One Binder, 0.7.47)."""
    _nav(page, "/binder")
    if not page.url.rstrip("/").endswith("/collection"):
        with page.expect_navigation(wait_until="load"):
            page.locator(".bn-lib a.yrow[href='/collection']").click()
        page_ready(page, idle=True)


def _nav(page, href: str) -> None:
    """Follow the site's own link to ``href`` (tab bar on a phone, top bar on a desktop)."""
    link = page.locator(f".tabbar > a[href='{href}']:visible, .topbar nav.site a[href='{href}']:visible")
    link = link.first
    with page.expect_navigation(wait_until="load"):
        link.click()
    page_ready(page, idle=True)


@pytest.mark.parametrize("width,touch", [(360, True), (1366, False)])
def test_view_as_is_remembered_after_leaving_and_coming_back(server: Server, width: int, touch: bool) -> None:
    p, browser, page, errors = _start(server, width, touch=touch)
    try:
        # the deck page: Text by default, Stacks picked, then away to the deck list and back in
        open_page(page, f"{server.base}/decks/{DECK}")
        assert page.locator("#cards.deckview.text").count() == 1
        _pick_view(page, "Stacks")
        assert "view=stacks" in page.url and page.locator("#cards.deckview.stacks").count() == 1
        _nav(page, "/decks")
        with page.expect_navigation(wait_until="load"):
            page.locator(f"a[href='/decks/{DECK}']").first.click()
        page_ready(page, idle=True)
        assert page.url == f"{server.base}/decks/{DECK}", page.url
        assert page.locator("#cards.deckview.stacks").count() == 1, "the deck went back to Text"
        # the View as box says so (hidden on a phone, where the View sheet mirrors it)
        shown = page.locator(".field:has(#f-view) .msel-btn").evaluate("b => b.textContent").strip()
        assert shown == "Stacks", shown
        # rendered so by the gateway: the first paint already has it (no flash of Text)
        first = page.request.get(f"{server.base}/decks/{DECK}").text()
        assert "class='deckview stacks'" in first and "<option value='stacks' selected>" in first

        # the deck list: Grid by default, List picked, then away (Collection) and back (Decks)
        _nav(page, "/decks")
        assert page.locator("ul.decklist.grid").count() == 1
        # My decks' view is the search panel's Grid or List switch, which redraws the list in place
        page.locator("#listform .segc.view label[title=List]").click()
        page.wait_for_selector("ul.decklist.list")
        page_ready(page, idle=True)
        _to_collection(page)
        _nav(page, "/decks")
        assert page.url == f"{server.base}/decks", page.url
        assert page.locator("ul.decklist.list").count() == 1, "the deck list went back to Grid"
        assert "value='list' checked>" in page.request.get(f"{server.base}/decks").text()
        # the deck page keeps its own choice: the two do not share one setting
        open_page(page, f"{server.base}/decks/{DECK}")
        assert page.locator("#cards.deckview.stacks").count() == 1

        # the collection: List picked, away and back
        _to_collection(page)
        with page.expect_navigation(wait_until="load"):
            page.locator(".rbar .segc.view label", has_text="List").click()
        page_ready(page, idle=True)
        _nav(page, "/decks")
        _to_collection(page)
        assert page.url == f"{server.base}/collection"
        assert page.locator(".rbar .segc.view input[value=list]").is_checked()
        assert "value='list' checked>" in page.request.get(f"{server.base}/collection").text()
        # a view named in the address still wins, and becomes the remembered one
        open_page(page, f"{server.base}/decks/{DECK}?view=grid")
        open_page(page, f"{server.base}/decks/{DECK}")
        assert page.locator("#cards.deckview.grid").count() == 1
        # an unknown view in the address is ignored, the remembered one kept
        open_page(page, f"{server.base}/decks/{DECK}?view=bogus")
        assert page.locator("#cards.deckview.grid").count() == 1
        assert page.evaluate("() => document.documentElement.scrollWidth") <= width
        assert errors == []
    finally:
        browser.close()
        p.stop()


# Every open menu's panel against the window, and each item in it: one line when it fits on one
# line within the panel's cap. Returns the problems found.
MENU_ITEMS = """
() => {
  const out = [];
  const vw = document.documentElement.clientWidth;
  for (const d of document.querySelectorAll('details.dd[open]')) {
    const m = d.querySelector(':scope > .menu');
    if (!m) continue;
    const r = m.getBoundingClientRect();
    if (r.left < 0 || r.right > vw + .5)
      out.push('panel outside the window: ' + Math.round(r.left) + '..' + Math.round(r.right));
    if (m.scrollWidth > m.clientWidth + 1) out.push('panel scrolls sideways');
    const cap = parseFloat(getComputedStyle(m).maxWidth);
    const items = m.querySelectorAll(':scope > a, :scope > button, :scope > form > button, :scope > .item');
    for (const it of items) {
      const h = it.getBoundingClientRect().height;
      if (!h) continue;
      const ws = it.style.whiteSpace;
      it.style.whiteSpace = 'nowrap';
      const oneLine = it.getBoundingClientRect().height, natural = it.scrollWidth;
      it.style.whiteSpace = ws;
      const pad = m.offsetWidth - m.clientWidth;
      if (natural + pad <= cap && h > oneLine + .5)
        out.push('"' + it.textContent.trim().slice(0, 40) + '" wraps (' + Math.round(h) + ' > '
          + Math.round(oneLine) + 'px)');
    }
  }
  return out;
}
"""


@pytest.mark.parametrize("width,touch", [(360, True), (720, True), (1366, False)])
def test_short_menu_items_keep_one_line(server: Server, width: int, touch: bool) -> None:
    p, browser, page, errors = _start(server, width, touch=touch)
    try:
        problems: list[str] = []
        for path in (f"/decks/{DECK}", "/decks", "/collection?view=list"):
            open_page(page, f"{server.base}{path}")
            summaries = page.locator("details.dd > summary")
            for i in range(summaries.count()):
                s = summaries.nth(i)
                if not s.is_visible():
                    continue
                s.scroll_into_view_if_needed()
                s.click()
                redrawn(page)
                label = s.get_attribute("aria-label") or s.inner_text().strip()[:30]
                problems += [f"{path} [{label}]: {m}" for m in page.evaluate(MENU_ITEMS)]
                page.keyboard.press("Escape")
                # closed, and on a phone the menu's history entry given back (feedback.js)
                page.wait_for_function(
                    "() => !document.querySelector('details.dd[open]')"
                    " && !(history.state && history.state.mtglayer)"
                )
        assert problems == [], "\n".join(problems)
        assert errors == []
    finally:
        browser.close()
        p.stop()


def test_tab_out_of_a_drop_down_menu_closes_it(server: Server) -> None:
    """Audit F-13 (eccfa3d9): a drop-down menu (details.dd, static/feedback.js) stayed open when
    Tab left it. It closes the moment the focus leaves it, forwards or backwards."""
    p, browser, page, errors = _start(server, 1280)
    try:
        open_page(page, f"{server.base}/collection?view=list")
        summaries = page.locator("details.dd > summary")
        opened = 0
        for i in range(summaries.count()):
            s = summaries.nth(i)
            if not s.is_visible():
                continue
            s.click()
            page.wait_for_selector("details.dd[open]")
            for _ in range(30):
                page.keyboard.press("Tab")
                inside = page.evaluate(
                    "() => { const d = document.querySelector('details.dd[open]');"
                    " return !!(d && d.contains(document.activeElement)); }"
                )
                if not inside:
                    break
            assert page.locator("details.dd[open]").count() == 0, (i, "Tab left the menu open")
            s.click()
            page.wait_for_selector("details.dd[open]")
            page.keyboard.press("Shift+Tab")
            assert page.locator("details.dd[open]").count() == 0, (i, "Shift+Tab left the menu open")
            opened += 1
        assert opened >= 1
        assert errors == []
    finally:
        browser.close()
        p.stop()
