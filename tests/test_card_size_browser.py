from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from .test_card_search_filters_browser import CONTRAST
from .test_cardsearch_browser import SIZES
from .test_overflow_sweep_browser import MEASURE
from .test_printing_picker_browser import Server, _chromium, _open_picker, _page
from .waits import open_page, page_ready, reload_page

pytest.importorskip("playwright")

SHOTS = os.environ.get("MTG_SIZE_SHOTS", "")
SAVED = "**/api/v1/prefs"
COLS = "s => getComputedStyle(document.querySelector(s)).gridTemplateColumns.split(' ').length"
STACK_COLS = (
    "s => new Set([...document.querySelectorAll(s + ' > .stack')].filter(e => e.offsetParent)"
    ".map(e => Math.round(e.getBoundingClientRect().left))).size"
)
STACK_W = "s => document.querySelector(s + ' > .stack').getBoundingClientRect().width"


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / name), full_page=False)


def _size(server: Server, size: str | None) -> None:
    from mtg_gateway.prefs import CARD_SIZE_NAMES

    for name in CARD_SIZE_NAMES:
        server.db.delete_pref("user-1", name)
    if size is not None:
        server.db.set_pref("user-1", "card.size", size)


def test_deck_page_columns_on_a_phone_and_my_decks_on_a_wide_screen(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 360)
        for size, across in (("s", 3), (None, 2), ("m", 2), ("l", 1)):
            _size(server, size)
            open_page(page, f"{server.base}/decks/42?view=grid")
            assert page.evaluate(COLS, ".deckview.grid .cards") == across, size
            open_page(page, f"{server.base}/decks/42?view=stacks")
            assert page.evaluate(STACK_COLS, ".deckview.stacks") == across, size
            assert (size, page.evaluate(MEASURE)) == (size, [])
        browser.close()
        browser, page, errors2 = _page(p, server, sid, 1600)
        for size, least in (("s", 160), ("m", 220), ("l", 300)):
            _size(server, size)
            open_page(page, f"{server.base}/decks?view=grid")
            widths = page.evaluate(
                "s => getComputedStyle(document.querySelector(s)).gridTemplateColumns.split(' ')"
                ".map(parseFloat)",
                "ul.decklist.grid",
            )
            assert all(w >= least for w in widths) and len(widths) >= 1172 // (least + 25) - 1, (size, widths)
        browser.close()
    assert errors == [] and errors2 == []


@pytest.mark.parametrize("width,theme", SIZES)
def test_the_switch_applies_at_once_and_follows_the_account(server: Server, width: int, theme: str) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme=theme)
        open_page(page, f"{server.base}/decks/42?view=stacks")
        phone = width < 600
        sw = page.locator(".toolbar .sizeseg")
        assert sw.is_visible() is not phone
        assert page.get_attribute("html", "data-card-size") == "m"
        assert page.get_attribute(".toolbar [data-card-size-set=m]", "aria-pressed") == "true"
        url = page.url
        before = page.evaluate(STACK_W, ".deckview.stacks")
        if phone:
            page.locator(".toolbar .viewbtn").click()
            sheet = page.locator(".mtgbox[role=dialog]:not([hidden]) .viewsheet")
            sheet.wait_for(timeout=3000)
            mirror = sheet.locator(".sizeseg button")
            assert mirror.all_inner_texts() == ["S", "M", "L"], mirror.all_inner_texts()
            assert mirror.nth(1).get_attribute("aria-pressed") == "true"
            for i in range(3):
                box = mirror.nth(i).bounding_box()
                assert box["height"] >= 44 and box["width"] >= 44, box
            pick = mirror.nth(0)
        else:
            pick = page.locator(".toolbar [data-card-size-set=s]")
        with page.expect_response(SAVED) as saved:
            pick.click()
        assert saved.value.ok
        assert page.get_attribute("html", "data-card-size") == "s" and page.url == url
        assert page.get_attribute(".toolbar [data-card-size-set=s]", "aria-pressed") == "true"
        if phone:
            assert pick.get_attribute("aria-pressed") == "true"
            page.keyboard.press("Escape")
            page.locator(".mtgbox-scrim").wait_for(state="detached")
        page.wait_for_function(f"() => ({STACK_W})('.deckview.stacks') < {before - 10}", timeout=3000)
        assert server.db.get_pref("user-1", "card.size.deck") == "s"
        if not phone:
            height = page.evaluate(
                "() => document.querySelector('.toolbar .sizeseg').getBoundingClientRect().height"
            )
            select = page.evaluate(
                "() => document.querySelector('.toolbar .msel-btn').getBoundingClientRect().height"
            )
            assert height >= 38.5 and abs(height - select) <= 1 or height >= 44, (height, select)
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, ".sizeseg button, .field.cardsize .lbl") == []
        _shot(page, f"deck-stacks-small-{width}-{theme}.png")
        open_page(page, f"{server.base}/decks/42?view=text")
        assert page.locator(".toolbar .sizeseg").count() == 0
        other = browser.new_context(viewport={"width": width, "height": 900})
        other.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page2 = other.new_page()
        open_page(page2, f"{server.base}/decks/42?view=grid")
        assert page2.get_attribute("html", "data-card-size") == "s"
        other.close()
        browser.close()
    assert errors == []


LATE_FIRST_SAVE = """
(() => {
  const real = window.fetch; let first = true;
  window.fetch = function (url, opts) {
    if (String(url).indexOf('/api/v1/prefs') !== -1 && opts && opts.method === 'POST' && first) {
      first = false;
      return new Promise(r => setTimeout(r, 1200)).then(() => real.call(this, url, opts));
    }
    return real.apply(this, arguments);
  };
})();
"""


def test_quick_size_changes_keep_the_last_one(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        page.add_init_script(LATE_FIRST_SAVE)
        open_page(page, f"{server.base}/decks/42?view=grid")
        answered = []
        page.on("response", lambda r: answered.append(r) if "/api/v1/prefs" in r.url else None)
        page.locator(".toolbar [data-card-size-set=l]").click()
        page.locator(".toolbar [data-card-size-set=s]").click()
        assert page.get_attribute("html", "data-card-size") == "s"
        for _ in range(100):
            if len(answered) >= 2:
                break
            page.wait_for_timeout(50)
        assert len(answered) == 2 and all(r.ok for r in answered)
        assert server.db.get_pref("user-1", "card.size.deck") == "s"
        browser.close()
    assert errors == []


def test_a_save_with_an_unreadable_answer_does_not_stop_the_next_ones(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        sent: list[str] = []

        def cut_first(route) -> None:
            if route.request.method != "POST":
                route.continue_()
                return
            sent.append(route.request.post_data or "")
            if len(sent) == 1:
                route.fulfill(status=200, content_type="application/json", body='{"ok": tr')
            else:
                route.continue_()

        page.route("**/api/v1/prefs", cut_first)
        open_page(page, f"{server.base}/decks/42?view=grid")
        for size in ("l", "m", "s"):
            page.locator(f".toolbar [data-card-size-set={size}]").click()
        for _ in range(100):
            if len(sent) >= 3 and server.db.get_pref("user-1", "card.size.deck") == "s":
                break
            page.wait_for_timeout(50)
        assert len(sent) == 3, sent
        assert server.db.get_pref("user-1", "card.size.deck") == "s"
        browser.close()
    assert errors == []


def test_the_printing_picker_has_the_same_switch(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    with sync_playwright() as p:
        for width in (360, 1280):
            browser, page, errors = _page(p, server, sid, width)
            open_page(page, f"{server.base}/decks/42?view=text")
            _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
            sw = page.locator(".printpick .sizeseg")
            assert sw.is_visible()
            before = page.evaluate(COLS, ".printpick .ppgrid")
            with page.expect_response(SAVED) as saved:
                page.locator(".printpick [data-card-size-set=l]").click()
            assert saved.value.ok
            assert page.evaluate(COLS, ".printpick .ppgrid") < before
            assert page.get_attribute(".printpick [data-card-size-set=l]", "aria-pressed") == "true"
            assert page.get_attribute(".printpick [data-card-size-set=m]", "aria-pressed") == "false"
            assert page.evaluate(MEASURE) == []
            _shot(page, f"picker-large-{width}.png")
            with page.expect_response(SAVED) as saved:
                page.locator(".printpick [data-card-size-set=m]").click()
            assert saved.value.ok
            assert server.db.get_pref("user-1", "card.size.printings") == "m"
            browser.close()
            assert errors == []


def test_the_printing_pickers_size_leaves_the_deck_pages_as_it_is(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=grid")
        deck_cols = page.evaluate(COLS, ".deckview.grid .cards")
        open_page(page, f"{server.base}/decks/42?view=text")
        sol = ".deckview .row[data-card='Sol Ring'][data-zone='main']"
        _open_picker(page, page.locator(sol))
        before = page.evaluate(COLS, ".printpick .ppgrid")
        with page.expect_response(SAVED) as saved:
            page.locator(".printpick [data-card-size-set=l]").click()
        assert saved.value.ok
        assert page.evaluate(COLS, ".printpick .ppgrid") < before
        assert page.get_attribute("html", "data-card-size") == "m"
        assert server.db.get_pref("user-1", "card.size.printings") == "l"
        assert server.db.get_pref("user-1", "card.size.deck") is None
        page.keyboard.press("Escape")
        open_page(page, f"{server.base}/decks/42?view=grid")
        assert page.get_attribute("html", "data-card-size") == "m"
        assert page.get_attribute(".toolbar [data-card-size-set=m]", "aria-pressed") == "true"
        assert page.evaluate(COLS, ".deckview.grid .cards") == deck_cols
        open_page(page, f"{server.base}/decks/42?view=text")
        _open_picker(page, page.locator(sol))
        assert page.get_attribute(".printpick", "data-card-size") == "l"
        assert page.get_attribute(".printpick [data-card-size-set=l]", "aria-pressed") == "true"
        page.keyboard.press("Escape")
        open_page(page, f"{server.base}/decks/42?view=grid")
        with page.expect_response(SAVED) as saved:
            page.locator(".toolbar [data-card-size-set=s]").click()
        assert saved.value.ok and page.get_attribute("html", "data-card-size-printings") == "l"
        open_page(page, f"{server.base}/cards?q=sol&view=grid")
        assert page.get_attribute("html", "data-card-size") == "m"
        browser.close()
    assert errors == []
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks?view=grid")
        page.evaluate("() => localStorage.setItem('mtg.card.size.collection', 'l')")
        with page.expect_response(SAVED) as saved:
            page.goto(f"{server.base}/collection?view=grid", wait_until="domcontentloaded")
        assert saved.value.ok
        assert page.get_attribute("html", "data-card-size") == "l"
        assert server.db.get_pref("user-1", "card.size.collection") == "l"
        browser.close()
    assert errors == []


@pytest.mark.parametrize("width,theme", SIZES)
def test_collection_my_decks_and_card_search_show_the_switch_in_every_view(
    server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, "l")
    ark = server.ark
    ark.collections.setdefault("alice", {})[5001] = ark._collection_row(
        5001, ark.printing(9003), {"quantity": 1}
    )
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme=theme)
        for path, bar in (
            ("/decks?view=grid", ".rbar"),
            ("/collection?view=grid", ".spanel .rbar"),
            ("/cards?q=sol&view=grid", ".rbar.cards"),
        ):
            open_page(page, f"{server.base}{path}")
            sheet = width < 600 and ".rbar" in bar
            if sheet:
                page.locator(".sp-open").click()
                page.locator("#sp-filters.open").wait_for(timeout=3000)
                bar = "#sp-filters .sheet-size"
            assert page.locator(f"{bar} .sizeseg").is_visible(), path
            assert page.get_attribute(f"{bar} [data-card-size-set=l]", "aria-pressed") == "true"
            assert (path, page.evaluate(MEASURE)) == (path, [])
            assert page.evaluate(CONTRAST, f"{bar} .sizeseg button, {bar} .cardsize .lbl") == []
            _shot(page, f"{path[1:].split('?')[0]}-{width}-{theme}.png")
            if sheet:
                page.locator(".sp-show").click()
                page.locator("#sp-filters.open").wait_for(state="detached", timeout=5000)
                page_ready(page, idle=True)
        if width >= 600:
            open_page(page, f"{server.base}/decks?view=list")
            assert page.locator(".rbar .sizeseg").is_visible()
            open_page(page, f"{server.base}/cards?q=sol&view=grid")
            page.locator(".rbar.cards .segc label", has_text="List").click()
            page.wait_for_function("() => document.querySelector('.cardlist')")
            assert page.locator(".rbar.cards .cardsize").is_visible()
            large = page.evaluate(
                "() => document.querySelector('.cardlist .pic').getBoundingClientRect().width"
            )
            with page.expect_response(SAVED) as saved:
                page.locator(".rbar.cards [data-card-size-set=s]").click()
            assert saved.value.ok
            small = page.evaluate(
                "() => document.querySelector('.cardlist .pic').getBoundingClientRect().width"
            )
            assert small < large, (small, large)
        browser.close()
    assert errors == []


STACK_NAMES = """
() => [...document.querySelectorAll('.deckview.stacks .stackhead .title')]
  .filter(t => t.scrollWidth > t.clientWidth + 1 || t.clientWidth < 40)
  .map(t => t.textContent + ' ' + t.clientWidth + '/' + t.scrollWidth)
"""

UNDER_CORNER = """
() => [...document.querySelectorAll('.deckview .c')].filter(c => c.querySelector('.ph .nm')).map(c => {
  const nm = c.querySelector('.ph .nm'), q = c.querySelector('.qty').getBoundingClientRect();
  const r = document.createRange();
  r.setStart(nm.firstChild, 0); r.setEnd(nm.firstChild, 1);
  const a = r.getBoundingClientRect();
  return (a.left - q.left) + (a.top - q.top) < q.width ? nm.textContent : null;
}).filter(Boolean)
"""


@pytest.mark.parametrize("width", [344, 360, 673, 1280])
def test_small_cards_keep_stack_names_and_card_names_readable(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, "s")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        open_page(page, f"{server.base}/decks/42?view=stacks")
        assert page.locator(".deckview.stacks .stackhead .title").count() >= 3
        assert page.evaluate(STACK_NAMES) == []
        assert page.evaluate(MEASURE) == []
        for view in ("stacks", "grid", "scroll"):
            open_page(page, f"{server.base}/decks/42?view={view}")
            assert page.locator(".deckview .c .ph .nm").count() > 0, view
            assert page.evaluate(UNDER_CORNER) == [], view
        _shot(page, f"small-names-{width}.png")
        browser.close()
    assert errors == []


KEBAB = """
() => [...document.querySelectorAll('ul.decklist.grid li.deck')].map(li => {
  const k = li.querySelector(':scope > .kebab').getBoundingClientRect();
  const t = li.querySelector('.thumb').getBoundingClientRect();
  const i = li.querySelector('.info').getBoundingClientRect();
  return {gap: k.top - t.bottom, below: i.bottom - k.bottom};
})
"""


@pytest.mark.parametrize("width", [375, 1280])
def test_the_deck_tiles_menu_button_sits_below_the_colour_bar_at_every_size(
    server: Server, width: int
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width)
        for size in ("s", "m", "l"):
            _size(server, size)
            open_page(page, f"{server.base}/decks?view=grid")
            tiles = page.evaluate(KEBAB)
            assert tiles, size
            for tile in tiles:
                assert tile["gap"] >= 0, (size, tile)
                assert tile["below"] >= 0, (size, tile)
        browser.close()
    assert errors == []


def test_a_save_still_waiting_when_the_page_is_left_reaches_the_account(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    server.db.set_pref("user-1", "card.size.deck", "m")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        posts: list[str] = []
        held = []

        def hold_first(route) -> None:
            if route.request.method != "POST":
                route.continue_()
                return
            posts.append(route.request.post_data or "")
            held.append(route)

        page.route(SAVED, hold_first, times=1)
        open_page(page, f"{server.base}/decks/42?view=grid")
        page.locator(".toolbar [data-card-size-set=l]").click()
        page.locator(".toolbar [data-card-size-set=s]").click()
        assert page.get_attribute("html", "data-card-size") == "s"
        assert len(posts) == 1 and len(held) == 1, posts
        reload_page(page, idle=False)
        for _ in range(100):
            if server.db.get_pref("user-1", "card.size.deck") == "s":
                break
            page.wait_for_timeout(50)
        assert server.db.get_pref("user-1", "card.size.deck") == "s"
        reload_page(page, idle=False)
        assert page.get_attribute("html", "data-card-size") == "s"
        sent = [{k: v for k, v in json.loads(b).items() if k != "page"} for b in posts]
        assert sent == [{"seq": 1, "set": {"card.size.deck": "l"}}], posts
        for route in held:
            try:
                route.abort()
            except Exception:
                pass
        browser.close()
    assert errors == []


HIDE_AND_SHOW = """
(() => {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true, get: () => (window.__mtgHidden ? 'hidden' : 'visible')
  });
})();
"""
TURN = "h => { window.__mtgHidden = h; document.dispatchEvent(new Event('visibilitychange')); }"


def test_two_flushes_with_a_slow_first_one_end_on_the_newest_value(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _size(server, None)
    server.db.set_pref("user-1", "card.size.deck", "m")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        posts: list[dict] = []
        held: list = []

        def slow_l_and_m(route) -> None:
            if route.request.method != "POST":
                route.continue_()
                return
            body = json.loads(route.request.post_data or "{}")
            posts.append(body)
            if (body.get("set") or {}).get("card.size.deck") in ("l", "m"):
                held.append(route)
            else:
                route.continue_()

        answered: list = []
        page.on("response", lambda r: answered.append(r) if "/api/v1/prefs" in r.url else None)
        page.add_init_script(HIDE_AND_SHOW)
        page.route(SAVED, slow_l_and_m)
        open_page(page, f"{server.base}/decks/42?view=grid")
        page.locator(".toolbar [data-card-size-set=l]").click()
        page.locator(".toolbar [data-card-size-set=m]").click()
        page.evaluate(TURN, True)
        page.evaluate(TURN, False)
        page.locator(".toolbar [data-card-size-set=s]").click()
        assert page.get_attribute("html", "data-card-size") == "s"
        page.evaluate(TURN, True)
        for _ in range(100):
            if server.db.get_pref("user-1", "card.size.deck") == "s" and len(held) == 2:
                break
            page.wait_for_timeout(50)
        assert server.db.get_pref("user-1", "card.size.deck") == "s", posts
        assert len(held) == 2, posts
        for route in held:
            try:
                route.continue_()
            except Exception:
                pass
            route.request.response()
        for _ in range(100):
            if len(answered) >= 3:
                break
            page.wait_for_timeout(50)
        assert server.db.get_pref("user-1", "card.size.deck") == "s", posts
        sizes = [(b.get("set") or {}).get("card.size.deck") for b in posts]
        assert sizes == ["l", "m", "s"], posts
        assert len({b.get("page") for b in posts}) == 1 and [b.get("seq") for b in posts] == [1, 2, 3], posts
        browser.close()
    assert errors == []
