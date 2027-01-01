from __future__ import annotations

import pytest

from .test_card_models import _Store
from .test_cards_browser import DECK, PNG, PRINTINGS, ROWS, _open, _route
from .test_cardsearch_browser import CATALOG
from .test_editor_browser import _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .ui_matrix import TEXT_SCALE
from .waits import expect, frame, open_page, poll, reload_page, settled

pytest.importorskip("playwright")

HOLD = """([sel, type, dx, dy]) => {
  const queued = [], set = window.setTimeout, clear = window.clearTimeout;
  MtgMenu.close(false);
  const el = document.querySelector(sel), r = el.getBoundingClientRect();
  const at = { bubbles: true, pointerType: type, clientX: r.x + 5, clientY: r.y + 5 };
  try {
    window.setTimeout = (f) => { queued.push(f); return -queued.length; };
    window.clearTimeout = (id) => { if (id < 0) queued[-id - 1] = null; else clear(id); };
    el.dispatchEvent(new PointerEvent('pointerdown', at));
    if (dx || dy) el.dispatchEvent(new PointerEvent('pointermove',
      { ...at, clientX: at.clientX + dx, clientY: at.clientY + dy }));
    queued.slice().forEach((f) => f && f());
  } finally { window.setTimeout = set; window.clearTimeout = clear; }
  el.dispatchEvent(new PointerEvent('pointercancel', at));
  const open = MtgMenu.isOpen();
  MtgMenu.close(false);
  return open;
}"""

ROOT = """() => {
  document.getElementById('kroot')?.remove();
  const root = document.createElement('div');
  root.id = 'kroot';
  root.style.cssText = 'position:fixed;left:40px;top:120px;z-index:5;background:white';
  root.innerHTML = '<div data-it tabindex="0" style="width:200px;height:60px">'
    + '<span id="kplain">name</span> <span class="nohold" id="kskip">skip</span></div>';
  document.body.appendChild(root);
  window.seen = [];
  MtgMenu.bind(root, {
    itemOf: (t) => t && t.closest ? t.closest('#kroot [data-it]') : null,
    skip: '.nohold',
    open: (it, x, y, how) => {
      window.seen.push(how);
      const act = MtgMenu.item('Act', 'eye', () => window.seen.push('acted'));
      MtgMenu.open({ head: 'Row', items: [act] }, x, y);
    },
  });
}"""

AT_BUTTON = """([x, y, n]) => {
  MtgMenu.close(false);
  document.getElementById('kb')?.remove();
  const b = document.createElement('button');
  b.id = 'kb';
  b.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:44px;height:44px;z-index:5`;
  document.body.appendChild(b);
  const items = [];
  for (let i = 0; i < n; i++) items.push(MtgMenu.item('Item ' + i, 'eye', () => {}));
  MtgMenu.open({ head: 'Menu', items, anchor: b }, x, y);
  const box = (e) => { const r = e.getBoundingClientRect();
    return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, height: r.height }; };
  return { button: box(b), menu: box(document.querySelector('.ctxmenu')) };
}"""


@pytest.fixture(scope="module")
def chromium():
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    server = Server(tmp_path_factory.mktemp("v03"), watchlists_enabled=True, writes_enabled=True)
    server.sf.catalog = CATALOG + [f"Filler Card {i}" for i in range(50)]
    server.app.state.gateway.scan.names.set_names(server.sf.catalog)
    server.start()
    try:
        yield server, _link(server)
    finally:
        server.stop()


def _context(chromium, site, **kw):
    server, sid = site
    kw.setdefault("viewport", {"width": 1280, "height": 800})
    ctx = chromium.new_context(reduced_motion="reduce", **kw)
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
    return ctx


@pytest.fixture(scope="module")
def cards_page(chromium, site):
    ctx = _context(chromium, site)
    page = ctx.new_page()
    open_page(page, f"{site[0].base}/cards?q=sol")
    yield page
    ctx.close()


def test_a_copy_the_browser_did_itself_counts_even_when_the_async_clipboard_refuses(cards_page) -> None:
    page = cards_page
    said = {}
    for did in (True, False):
        page.evaluate(
            """(did) => {
              document.execCommand = () => did;
              Object.defineProperty(navigator, 'clipboard',
                { configurable: true, value: { writeText: () => Promise.reject(new Error('no')) } });
              MtgMenu.dismissToast();
              const b = document.createElement('button');
              b.dataset.copyText = 'x';
              document.body.appendChild(b);
              b.click();
              b.remove();
            }""",
            did,
        )
        toast = page.locator(".toast.cards-toast")
        toast.wait_for(timeout=3000)
        said[did] = toast.get_attribute("role")
    assert said == {True: "status", False: "alert"}


def test_pin_card_from_a_menu_pins_exactly_one_copy_of_the_card(cards_page, site) -> None:
    server, _ = site
    server.ark.account.pins.clear()
    assert cards_page.evaluate("() => MtgMenu.pin('Sol Ring')") is True
    pins = server.ark.account.pins["alice"]
    assert [(p["card"]["oracleCard"]["name"], p["quantity"]) for p in pins] == [("Sol Ring", 1)]


@pytest.mark.parametrize(
    "selector,moved,opens",
    [
        pytest.param("#kplain", (0, 0), True, id="a-hold-on-the-row-opens"),
        pytest.param("#kskip", (0, 0), False, id="a-hold-never-starts-on-what-the-caller-skips"),
        pytest.param("#kplain", (7, -7), True, id="a-finger-that-jitters-still-holds"),
        pytest.param("#kplain", (12, 0), False, id="a-finger-that-slides-away-does-not-hold"),
    ],
)
def test_press_and_hold(cards_page, selector: str, moved: tuple[int, int], opens: bool) -> None:
    cards_page.evaluate(ROOT)
    assert cards_page.evaluate(HOLD, [selector, "touch", *moved]) is opens


def test_a_link_tile_never_starts_a_drag_under_a_finger_but_does_under_a_mouse(cards_page) -> None:
    cards_page.evaluate(ROOT)
    refused = cards_page.evaluate(
        """() => ['touch', 'mouse'].map((type) => {
          const el = document.getElementById('kplain');
          el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, pointerType: type }));
          const drag = new DragEvent('dragstart', { bubbles: true, cancelable: true });
          el.dispatchEvent(drag);
          el.dispatchEvent(new PointerEvent('pointercancel', { bubbles: true, pointerType: type }));
          return drag.defaultPrevented;
        })"""
    )
    assert refused == [True, False]


@pytest.mark.parametrize(
    "key",
    [
        pytest.param({"key": "F10", "shiftKey": True}, id="shift-f10"),
        pytest.param({"key": "ContextMenu"}, id="the-menu-key"),
    ],
)
def test_the_keyboard_opens_a_rows_menu(cards_page, key: dict) -> None:
    cards_page.evaluate(ROOT)
    cards_page.locator("#kroot [data-it]").dispatch_event("keydown", key)
    assert cards_page.evaluate("() => window.seen") == ["key"]
    cards_page.evaluate("() => MtgMenu.close(false)")


def test_the_lift_that_ends_a_hold_never_presses_an_item_of_a_menu_outside_the_bound_part(cards_page) -> None:
    cards_page.evaluate(ROOT)
    seen = cards_page.evaluate(
        """() => {
          const set = window.setTimeout, queued = [];
          const el = document.getElementById('kplain');
          const at = { bubbles: true, pointerType: 'touch', clientX: 50, clientY: 130 };
          try {
            window.setTimeout = (f, ms) => ms === 450 ? queued.push(f) : set(f, ms);
            el.dispatchEvent(new PointerEvent('pointerdown', at));
            queued.forEach((f) => f());
          } finally { window.setTimeout = set; }
          el.dispatchEvent(new PointerEvent('pointerup', at));
          const item = () => document.querySelector('.ctxmenu [role=menuitem]');
          item().click();
          const afterLift = window.seen.slice();
          item().dispatchEvent(new PointerEvent('pointerdown', at));
          item().click();
          return [afterLift, window.seen];
        }"""
    )
    assert seen == [["hold"], ["hold", "acted"]]


def test_a_menu_from_a_kebab_ends_where_the_button_ends_also_after_it_widens(cards_page) -> None:
    page = cards_page
    got = page.evaluate(AT_BUTTON, [600, 100, 3])
    assert abs(got["menu"]["right"] - got["button"]["right"]) <= 1
    width = page.evaluate("() => document.querySelector('.ctxmenu').offsetWidth")
    page.evaluate(
        "() => document.querySelector('.ctxmenu [role=menuitem]').append("
        "' and a good many more words that widen it')"
    )
    page.wait_for_function("(w) => document.querySelector('.ctxmenu').offsetWidth > w", arg=width)
    frame(page)
    frame(page)
    right = page.evaluate("() => document.querySelector('.ctxmenu').getBoundingClientRect().right")
    assert abs(right - got["button"]["right"]) <= 1
    page.evaluate("() => MtgMenu.close(false)")


@pytest.mark.parametrize(
    "y,items,above",
    [
        pytest.param(100, 4, False, id="below-near-the-top"),
        pytest.param(720, 6, True, id="above-near-the-foot"),
        pytest.param(500, 30, True, id="a-tall-menu-takes-the-larger-side"),
    ],
)
def test_a_kebab_menu_never_covers_its_button(cards_page, y: int, items: int, above: bool) -> None:
    got = cards_page.evaluate(AT_BUTTON, [600, y, items])
    menu, button = got["menu"], got["button"]
    if above:
        assert menu["bottom"] <= button["top"] and menu["height"] > 200, got
    else:
        assert menu["top"] >= button["bottom"], got
    cards_page.evaluate("() => MtgMenu.close(false)")


def test_a_menu_that_scrolls_fades_the_end_where_more_items_lie(cards_page) -> None:
    page = cards_page
    mask = (
        "() => { const m = document.querySelector('.ctxmenu');"
        " return ['::before', '::after'].map(k => getComputedStyle(m, k).content !== 'none'); }"
    )
    page.evaluate(AT_BUTTON, [600, 100, 3])
    assert page.evaluate(mask) == [False, False]
    page.evaluate(AT_BUTTON, [600, 100, 40])
    assert page.evaluate(mask) == [False, True]
    page.evaluate("() => { const m = document.querySelector('.ctxmenu'); m.scrollTop = m.scrollHeight; }")
    frame(page)
    assert page.evaluate(mask) == [True, False]
    page.evaluate("() => MtgMenu.close(false)")


def test_scrolling_inside_the_menu_keeps_it_open_and_scrolling_the_page_closes_it(cards_page) -> None:
    page = cards_page
    page.evaluate(
        "() => { const d = document.createElement('div'); d.id = 'ktall'; d.style.height = '3000px';"
        " document.body.appendChild(d); scrollTo(0, 0); }"
    )
    try:
        frame(page)
        page.evaluate(AT_BUTTON, [600, 100, 40])
        page.evaluate("() => { document.querySelector('.ctxmenu').scrollTop = 120; }")
        frame(page)
        frame(page)
        assert page.evaluate("() => MtgMenu.isOpen()")
        page.evaluate("() => scrollTo(0, 300)")
        poll(page, lambda: not page.evaluate("() => MtgMenu.isOpen()"))
    finally:
        page.evaluate("() => { document.getElementById('ktall').remove(); scrollTo(0, 0); }")


def test_a_watch_button_in_a_suggestion_row_leaves_focus_in_the_box_and_picks_nothing(cards_page) -> None:
    page = cards_page
    page.evaluate(
        """() => {
          const d = document.createElement('div');
          d.className = 'suggest';
          d.id = 'ksug';
          d.style.cssText = 'position:fixed;left:40px;top:300px;z-index:5;background:white';
          d.innerHTML = '<input data-suggest-watch="[]" id="kq"><ul class="suggest-list">'
            + '<li role="option" data-name="Sol Ring">Sol Ring</li></ul>';
          document.body.appendChild(d);
          window.picked = 0;
          d.querySelector('li').addEventListener('click', () => { window.picked++; });
          MtgMenu.dismissToast();
          d.querySelector('input').dispatchEvent(new CustomEvent('suggest:rows', { bubbles: true }));
          d.querySelector('input').focus();
        }"""
    )
    try:
        page.keyboard.press("Tab")
        assert not page.evaluate("() => !!document.activeElement.closest('#ksug .wbtn')")
        page.locator("#ksug .wbtn").click()
        page.locator(".toast.cards-toast", has_text="Sol Ring").wait_for(timeout=5000)
        assert page.evaluate("() => window.picked") == 0
        page.locator("#ksug li").click(position={"x": 3, "y": 3})
        assert page.evaluate("() => window.picked") == 1
    finally:
        page.evaluate("() => document.getElementById('ksug').remove()")


KEPT_KEY = "Object.keys(sessionStorage).find(k => k.startsWith('mtg-watched'))"


def _names_page(chromium, site, init: str):
    ctx = _context(chromium, site)
    ctx.add_init_script(init)
    page = ctx.new_page()
    asked: list[str] = []
    errors: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/watchlist/api/names" in r.url else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    return ctx, page, asked, errors


@pytest.mark.parametrize(
    "age_s,asks",
    [pytest.param(5, False, id="just-kept"), pytest.param(75, True, id="over-a-minute-old")],
)
def test_the_watched_names_a_tab_keeps_are_asked_for_again_after_a_minute(
    chromium, site, age_s: int, asks: bool
) -> None:
    ctx, page, asked, _ = _names_page(chromium, site, "")
    open_page(page, f"{site[0].base}/cards?q=sol")
    page.wait_for_function(f"() => {KEPT_KEY}")
    asked.clear()
    page.evaluate(
        f"(s) => sessionStorage.setItem({KEPT_KEY},"
        " JSON.stringify({at: Date.now() - s * 1000, names: []}))",
        age_s,
    )
    reload_page(page)
    settled(page)
    assert bool(asked) is asks
    ctx.close()


def test_a_watch_still_completes_when_the_tabs_storage_refuses_writes(chromium, site) -> None:
    ctx, page, _, errors = _names_page(chromium, site, "")
    open_page(page, f"{site[0].base}/cards?q=sol")
    page.wait_for_function(f"() => {KEPT_KEY}")
    page.evaluate(
        "() => { Storage.prototype.setItem ="
        " function () { throw new DOMException('full', 'QuotaExceededError'); }; }"
    )
    done = page.evaluate(
        "() => MtgCardMenu.watch({name: 'Sol Ring'}).then(() => 'watched', (e) => String(e))"
    )
    assert done == "watched" and errors == []
    ctx.close()


def test_a_failed_names_request_is_no_error_and_the_menu_still_offers_watch(chromium, site) -> None:
    ctx, page, asked, errors = _names_page(chromium, site, "")
    page.route("**/watchlist/api/names", lambda r: r.abort())
    open_page(page, f"{site[0].base}/cards?q=sol")
    page.locator(".cc .pic").nth(1).click(button="right")
    expect(page.locator(".ctxmenu [role=menuitem]", has_text="Watch this card")).to_be_visible()
    frame(page)
    assert asked and errors == []
    ctx.close()


def test_asking_about_a_kept_model_opens_its_row_so_that_copied_is_seen(
    chromium, site, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _ = site
    store = _Store()
    gw = server.app.state.gateway
    monkeypatch.setattr(gw.reports, "models", type(gw.reports.models)(store))
    store.put_card_model("opt", "Opt", "{}", "user-1", 1_700_000_000)
    ctx = _context(chromium, site, permissions=["clipboard-read", "clipboard-write"])
    page = ctx.new_page()
    open_page(page, f"{server.base}/history/models")
    page.locator("li.mm-item .kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Ask your assistant").click()
    expect(page.locator("li.mm-item .copybtn")).to_be_visible()
    expect(page.locator("li.mm-item .copybtn")).to_contain_text("Copied")
    ctx.close()


@pytest.fixture
def card(chromium):
    pages = []

    def open_card(name: str, result: dict, width: int = 600, text: float = 1, hold=None, **routes):
        page = chromium.new_page(viewport={"width": width + 16, "height": 900})
        pages.append(page)
        _route(page, **routes)
        if hold:
            page.route("https://api.scryfall.com/**", hold)
        fl = _open(page, name, result, width=width, theme="light")
        fl.locator(".row, .tile").first.wait_for(state="attached")
        inner = page.frames[1]
        if text != 1:
            inner.evaluate(TEXT_SCALE, text)
        frame(inner)
        settled(inner)
        return page, fl, inner

    yield open_card
    for page in pages:
        page.close()


DECK_RESULT = {
    "structuredContent": {"ok": True, "name": "Sample Deck"},
    "_meta": {"mtg/card": {"deck": DECK}},
}
PICKER_RESULT = {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"rows": ROWS}}}
PRINT_RESULT = {
    "structuredContent": {"ok": True, "name": "Sol Ring", "total_cards": 3},
    "_meta": {"mtg/card": {"link": "https://mtg.test/cards/data/tok-1", "name": "Sol Ring"}},
}

STYLE = "(e, p) => getComputedStyle(e)[p]"
BOX = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom, r.width]; }"


def test_a_two_line_heading_is_balanced_over_its_lines(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=420, deck=DECK)
    fl.locator(".row.cardrow").first.click()
    fl.locator("#dtext").wait_for()
    widths = inner.evaluate(
        """() => {
          const h = document.createElement('h2');
          h.textContent = 'alpha bravo delta gamma kappa sigma omega theta lambda me';
          h.style.cssText = 'width:max-content;font-size:14px;margin:0';
          document.getElementById('detail').appendChild(h);
          h.style.width = 0.75 * h.getBoundingClientRect().width + 'px';
          const r = document.createRange(); r.selectNodeContents(h);
          return [...r.getClientRects()].map((x) => x.width);
        }"""
    )
    assert len(widths) == 2 and min(widths) > 0.75 * max(widths), widths


def test_the_count_pill_follows_the_last_word_of_a_two_line_title(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=360, deck=DECK)
    inner.evaluate(
        "() => { document.getElementById('title').textContent = 'A rather long deck name that needs two'; }"
    )
    for _ in range(3):
        frame(inner)
    lines, pill = inner.evaluate(
        """() => {
          const h = document.getElementById('title');
          const r = document.createRange(); r.selectNodeContents(h);
          const c = document.getElementById('count').getBoundingClientRect();
          return [[...r.getClientRects()].map((x) => [x.top, x.bottom, x.right]), [c.top, c.bottom, c.left]];
        }"""
    )
    top, bottom, right = lines[-1]
    assert len(lines) == 2 and top < (pill[0] + pill[1]) / 2 < bottom and pill[2] >= right, (lines, pill)


FIT_PILL = """([words, spare]) => {
  const h = document.getElementById('title'), b = document.querySelector('.head .badge');
  const head = h.parentElement;
  head.style.width = '2000px';
  h.textContent = words;
  const r = document.createRange(); r.selectNodeContents(h);
  head.style.width = Math.ceil(r.getClientRects()[0].width + spare) + 'px';
  h.textContent = words;
}"""

LAST_LINE = """() => {
  const h = document.getElementById('title'), t = h.firstChild;
  const word = document.createRange();
  word.setStart(t, t.length - 4); word.setEnd(t, t.length);
  const b = document.querySelector('.head .badge').getBoundingClientRect();
  const w = word.getBoundingClientRect();
  return { wordTop: w.top, wordBottom: w.bottom, pill: (b.top + b.bottom) / 2,
    firstTop: h.getClientRects()[0].top };
}"""


def test_a_title_stays_whole_and_a_pill_that_does_not_fit_goes_to_its_own_line(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=600, deck=DECK)
    inner.evaluate(
        """() => {
          const b = document.getElementById('count');
          const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
          s.setAttribute('class', 'i');
          b.replaceChildren(s, document.createTextNode('waiting here'));
          b.style.marginLeft = '0';
        }"""
    )
    inner.evaluate(FIT_PILL, ["some deck name ends", 14])
    got = inner.evaluate(LAST_LINE)
    assert abs(got["wordTop"] - got["firstTop"]) <= 1 and got["pill"] > got["wordBottom"], got


def test_a_second_pill_may_move_down_while_the_first_stays_with_the_title(chromium) -> None:
    from mtg_gateway.approve import APPROVAL_META_KEY

    from .test_card_browser import PROPOSAL
    from .test_card_browser import _open as open_proposal

    page = chromium.new_page()
    open_proposal(page, {"structuredContent": PROPOSAL, "_meta": {APPROVAL_META_KEY: "c"}})
    page.frame_locator("#f").locator("#state").wait_for()
    inner = page.frames[1]
    settled(inner)
    first, second, title = inner.evaluate(
        """() => {
          const h = document.getElementById('title'), s = document.getElementById('state');
          const k = document.getElementById('risk');
          k.className = 'badge risk'; k.textContent = 'a second pill of its own'.replaceAll(' ', '\\u00a0');
          h.textContent = 'Change to it';
          const head = h.parentElement;
          head.style.width = (h.getBoundingClientRect().width + s.getBoundingClientRect().width + 30) + 'px';
          return [s, k, h].map((e) => e.getBoundingClientRect().top);
        }"""
    )
    page.close()
    assert abs(first - title) < 10 and second > title + 15, (first, second, title)


def test_status_pills_are_filled_without_an_edge_in_the_words_own_case_and_info_is_not_blue(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, deck=DECK)
    pill = fl.locator("#count")
    assert pill.evaluate(STYLE, "textTransform") == "none"
    assert pill.evaluate(STYLE, "borderTopWidth") == "0px"
    assert pill.evaluate(STYLE, "backgroundColor") != "rgba(0, 0, 0, 0)"
    assert pill.evaluate(STYLE, "color") == fl.locator("#summary").evaluate(STYLE, "color")


@pytest.mark.parametrize(
    "width",
    [
        pytest.param(390, id="on-a-phone-the-buttons-share-the-whole-row"),
        pytest.param(800, id="from-600px-they-keep-their-own-width-at-the-right"),
    ],
)
def test_the_buttons_at_the_foot_of_a_card(card, width: int) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=width, deck=DECK)
    inner.evaluate(
        "() => document.getElementById('actions').replaceChildren(...['Yes', 'No'].map((t) => {"
        " const b = document.createElement('button'); b.textContent = t; return b; }))"
    )
    row = fl.locator("#actions").evaluate(BOX)
    first, last = (fl.locator("#actions button").nth(i).evaluate(BOX) for i in (0, 1))
    assert abs(last[2] - row[2]) <= 1
    if width < 600:
        assert abs(first[0] - row[0]) <= 1 and first[4] + last[4] >= row[4] - 12
    else:
        assert first[4] + last[4] < row[4] / 2


def test_the_main_action_stays_orange_with_dark_words_in_a_hosts_own_colours(chromium) -> None:
    page = chromium.new_page()
    _route(page)
    theirs = {
        "--color-background-inverse": "rgb(10, 20, 200)",
        "--color-text-inverse": "rgb(200, 250, 200)",
    }
    fl = _open(page, "picker-card", PICKER_RESULT, host_extra={"styles": {"variables": theirs}})
    use = fl.locator("#use")
    use.wait_for()
    assert use.evaluate(STYLE, "backgroundColor") == "rgb(250, 137, 13)"
    assert use.evaluate(STYLE, "color") == "rgb(17, 17, 17)"
    page.close()


def test_a_small_button_has_the_text_size_and_weight_of_every_button(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, deck=DECK)
    small = fl.locator("#viewbtn")
    body = fl.locator("body").evaluate(STYLE, "fontSize")
    assert "small" in small.get_attribute("class")
    assert small.evaluate(STYLE, "fontSize") == body
    assert small.evaluate(STYLE, "fontWeight") == "700"


def test_a_thumbnail_keeps_its_box_while_the_picture_is_still_on_its_way(card) -> None:
    held = []
    page, fl, inner = card("deck-card", DECK_RESULT, hold=lambda route: held.append(route), deck=DECK)
    pic = fl.locator(".row.cardrow img.pic").first
    assert pic.evaluate("e => e.naturalWidth") == 0
    left, top, right, bottom, width = pic.evaluate(BOX)
    assert abs((bottom - top) - width * 7 / 5) <= 1 and width == 48, (width, bottom - top)
    for route in held:
        route.abort()


def test_an_empty_picture_slot_is_not_drawn_in_the_rows_own_colour(card) -> None:
    _, fl, inner = card("picker-card", PICKER_RESULT)
    slot = fl.locator(".row span.pic.none").first
    row = fl.locator(".row").first.evaluate(STYLE, "backgroundColor")
    assert slot.evaluate(STYLE, "backgroundColor") != row
    assert slot.bounding_box()["width"] == 48


def test_a_toolbar_button_alone_on_its_line_takes_the_whole_line(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=240, deck=DECK)
    bar = fl.locator(".toolbar").evaluate(BOX)
    find = fl.locator(".toolbar .srch").evaluate(BOX)
    button = fl.locator("#viewbtn").evaluate(BOX)
    assert button[1] >= find[3], (find, button)
    assert abs(button[4] - bar[4]) <= 1


@pytest.mark.parametrize("width", [320, 360, 420, 480, 600])
def test_the_search_box_always_shows_its_whole_hint_beside_the_chips(card, width: int) -> None:
    _, fl, inner = card("printings-card", PRINT_RESULT, width=width, printings=PRINTINGS)
    got = fl.locator("#filter").evaluate(
        """(f) => {
          const cs = getComputedStyle(f), cx = document.createElement('canvas').getContext('2d');
          cx.font = cs.font;
          return [f.placeholder, cx.measureText(f.getAttribute('data-full-ph')).width,
            f.getBoundingClientRect().width - 2 * parseFloat(cs.borderLeftWidth)
              - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight)];
        }"""
    )
    assert got[0] == "Filter by set name or code" and got[2] >= got[1], got


def test_tiles_are_the_same_height_and_every_caption_takes_two_lines(card) -> None:
    printings = {
        **PRINTINGS,
        "cards": [{**PRINTINGS["cards"][0], "collector_number": str(i)} for i in range(6)]
        + [{**PRINTINGS["cards"][0], "collector_number": "1234567", "lang": "ja"} for _ in range(2)],
    }
    _, fl, inner = card("printings-card", PRINT_RESULT, width=360, printings=printings)
    heights = fl.locator(".tile .cap").evaluate_all("es => es.map(e => e.getBoundingClientRect().height)")
    lines = fl.locator(".tile .cap").evaluate_all(
        "es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e);"
        " return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size; })"
    )
    assert set(lines) == {2}, lines
    assert len(heights) == 8 and max(heights) - min(heights) <= 1, heights


def test_a_long_pill_in_a_narrow_name_column_stays_inside_the_column(card) -> None:
    _, fl, inner = card("picker-card", PICKER_RESULT)
    name, pill = inner.evaluate(
        """() => {
          const n = document.querySelector('.row .name'), p = n.querySelector('.pill');
          n.style.width = (p.offsetWidth + 2) + 'px';
          n.firstChild.textContent = 'A long enough card name ';
          return [n.getBoundingClientRect().right, p.getBoundingClientRect().right];
        }"""
    )
    assert pill <= name + 0.5, (name, pill)


def test_on_a_phone_at_200_percent_text_a_rows_count_stands_at_the_rows_end(card) -> None:
    names = ("Aesi, Tyrant of Gyre Strait", "Sol Ring", "Cultivate", "Island")
    cats = [
        {**c, "cards": [{**r, "name": names[i % 4]} for i, r in enumerate(c["cards"])]}
        for c in DECK["categories"]
    ]
    deck = {**DECK, "categories": cats}
    result = {**DECK_RESULT, "_meta": {"mtg/card": {"deck": deck}}}
    _, fl, inner = card("deck-card", result, width=360, text=2, deck=deck)
    row = fl.locator(".row.cardrow").first
    name = row.locator(".name").evaluate(BOX)
    sub = row.locator(".sub").evaluate(BOX)
    qty = row.locator(".qty").evaluate(BOX)
    whole = row.evaluate(BOX)
    assert qty[3] <= name[1] + 1 and abs(qty[2] - name[2]) <= 1, (name, sub, qty)
    assert sub[1] >= name[3] - 1 and abs(sub[0] - name[0]) <= 1, (name, sub, qty)
    assert sub[2] >= whole[2] - 12, (sub, whole)
    assert name[2] >= whole[2] - 12, (name, whole)


def test_one_word_too_wide_for_its_place_moves_the_counts_of_the_whole_list(card) -> None:
    _, fl, inner = card("deck-card", DECK_RESULT, width=360, text=2, deck=DECK)
    seen = [
        (row.locator(".qty").evaluate(BOX), row.locator(".name").evaluate(BOX), row.evaluate(BOX))
        for row in fl.locator(".row.cardrow").all()
    ]
    assert len(seen) == 4
    assert all(qty[3] <= name[1] + 1 and abs(row[2] - qty[2] - 10) <= 2 for qty, name, row in seen), seen
