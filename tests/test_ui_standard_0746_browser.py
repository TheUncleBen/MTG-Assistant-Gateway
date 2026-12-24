from __future__ import annotations

import re

import pytest

from .test_editor_browser import PNG
from .test_overflow_sweep_browser import FOLDERS, MEASURE, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .test_text_zoom_browser import TEXT_200
from .waits import expect, open_page, page_ready, redrawn, settled

pytest.importorskip("playwright")

APP_UA = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.46"
)
APP_412 = dict(viewport={"width": 412, "height": 915}, has_touch=True, is_mobile=True, user_agent=APP_UA)
WEB_360 = dict(viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True)

PAGES = [
    "/",
    "/decks",
    "/decks?view=list",
    "/decks/42",
    "/decks/42?view=grid",
    "/decks/42?view=table",
    "/decks/50",
    "/decks/42/settings",
    "/decks/new",
    "/decks/new-package",
    "/decks/42/export",
    "/decks/42/compare",
    "/decks/42/goldfish",
    "/decks/42/package",
    "/decks/42/delete",
    f"/decks?folder={FOLDERS[0]}",
    "/collection?view=grid",
    "/collection?view=list",
    "/collection/lists",
    "/collection/wants",
    "/lists/custom",
    "/lists/custom?new=1",
    "/watchlist",
    "/search",
    "/cards",
    "/precons",
    "/forum",
    "/users/alice",
    "/notifications",
    "/history",
    "/history/reports/r1",
    "/history/models",
    "/reports",
    "/proposals",
    "/activity",
    "/account",
    "/account/details",
    "/account/assistants",
    "/guide",
    "/guide?q=deck",
    "/scan",
    "/install",
    "/admin",
    "/admin/users",
    "/admin/models",
    "/admin/activity",
    "/admin/settings",
    "/admin/metrics",
]

VISIBLE = """
  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return false;
    if (el.closest('[hidden],[aria-hidden=true]')) return false;
    for (let d = el.parentElement && el.parentElement.closest('details:not([open])'); d;
         d = d.parentElement && d.parentElement.closest('details:not([open])')) {
      const sm = d.querySelector(':scope > summary');
      if (!(sm && sm.contains(el))) return false;
    }
    return true;
  };
  const name = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    else if (el.classList.length) s += '.' + [...el.classList].slice(0, 3).join('.');
    const t = (el.getAttribute('aria-label') || el.placeholder || el.innerText || el.value || '')
      .trim().slice(0, 40);
    return t ? s + ' "' + t + '"' : s;
  };
"""

PLACEHOLDERS = (
    "() => {"
    + VISIBLE
    + """
  const out = [];
  const canvas = document.createElement('canvas').getContext('2d');
  for (const el of document.querySelectorAll('input[placeholder]')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    canvas.font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
    const need = canvas.measureText(el.placeholder).width;
    const avail = ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
      .reduce((w, k) => w - parseFloat(cs[k]), el.offsetWidth);
    if (need > avail + 1) out.push(name(el) + ' needs ' + Math.round(need) + 'px, has ' + Math.round(avail));
  }
  return out;
}"""
)

TARGETS = (
    "() => {"
    + VISIBLE
    + """
  const out = [];
  const sel = 'a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], '
    + '[role=tab]';
  const box = (el) => {
    const r = el.getBoundingClientRect();
    let w = r.width, h = r.height;
    const a = getComputedStyle(el, '::after');
    if (a.content !== 'none' && a.position === 'absolute') {
      const t = parseFloat(a.top), b = parseFloat(a.bottom), l = parseFloat(a.left), rr = parseFloat(a.right);
      h = Math.max(h, r.height - (isNaN(t) ? 0 : t) - (isNaN(b) ? 0 : b));
      w = Math.max(w, r.width - (isNaN(l) ? 0 : l) - (isNaN(rr) ? 0 : rr));
    }
    return {w, h};
  };
  for (const el of document.querySelectorAll(sel)) {
    if (!visible(el)) continue;
    if (el.matches('a.skip, .sr-only, textarea.sr-only')) continue;
    if (el.matches('a') && el.closest('p, li') && !el.matches('.btn, [class*=row]') &&
        el.closest('p, li').innerText.trim().length > el.innerText.trim().length + 12) continue;
    let hit = el;
    if (el.matches('input[type=checkbox], input[type=radio], input[type=file]')) {
      const lab = el.closest('label')
        || (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]'));
      if (lab) hit = lab;
    }
    const {w, h} = box(hit);
    if (w < 43.5 || h < 43.5) out.push(name(el) + ' ' + Math.round(w) + 'x' + Math.round(h));
  }
  return out;
}"""
)

MID_WORD = (
    "(sel) => {"
    + VISIBLE
    + """
  const out = [], seen = new Set();
  for (const root of document.querySelectorAll(sel)) {
    if (!visible(root)) continue;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      const re = /(?<![A-Za-z])[A-Za-z][A-Za-z'’]{3,11}(?![A-Za-z])/g;
      let m;
      while ((m = re.exec(n.nodeValue))) {
        const rg = document.createRange();
        rg.setStart(n, m.index); rg.setEnd(n, m.index + m[0].length);
        const rects = [...rg.getClientRects()].filter(x => x.width > 0);
        if (rects.length > 1 && Math.abs(rects[0].top - rects[rects.length - 1].top) > 2) {
          const key = name(root) + m[0];
          if (!seen.has(key)) { seen.add(key); out.push(name(root) + ': "' + m[0] + '"'); }
        }
      }
    }
  }
  return out;
}"""
)

ROWS = (
    "(sel) => {"
    + VISIBLE
    + """
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (!visible(el)) continue;
    const kids = [...el.children].filter(k => visible(k) && getComputedStyle(k).position !== 'absolute');
    const tops = new Set(kids.map(k => Math.round(k.getBoundingClientRect().top)));
    if (tops.size > 1) out.push(name(el) + ' on ' + tops.size + ' rows');
  }
  return out;
}"""
)

TABBAR = """
() => {
  const bar = document.querySelector('.tabbar');
  if (!bar) return null;
  const tabs = [...bar.querySelectorAll(':scope > a, :scope > details > summary')];
  return {
    icons: bar.classList.contains('icons'),
    names: tabs.map(t => (t.querySelector('.lbl') || t).textContent.trim()),
    cut: tabs.filter(t => { const l = t.querySelector('.lbl'); const cs = l && getComputedStyle(l);
      return l && l.scrollWidth > l.clientWidth + 1 && cs.position !== 'absolute'
        && cs.whiteSpace === 'nowrap'; }).map(t => t.textContent.trim()),
    hidden: tabs.filter(t => { const l = t.querySelector('.lbl');
      return l && getComputedStyle(l).position === 'absolute'
        && l.getBoundingClientRect().width <= 1; }).length,
  };
}
"""


def _open(server: Server, ctx, sid: str):  # noqa: F811
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return page, errors


def _goto(server: Server, page, path: str, zoom: str | None = None) -> None:  # noqa: F811
    from playwright.sync_api import Error as PlaywrightError

    server.db.delete_prefs("user-1", prefixes=("view.",))
    try:
        r = open_page(page, f"{server.base}{path}")
    except PlaywrightError as exc:
        if "ERR_ABORTED" not in str(exc):
            raise
        page_ready(page, idle=True)
        r = open_page(page, f"{server.base}{path}")
    assert r is not None and r.status == 200, (path, r and r.status)
    if zoom:
        page.evaluate(zoom)
    redrawn(page)


@pytest.fixture
def walk(server: Server):  # noqa: F811
    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    return exe, sid, [*PAGES, f"/proposals/{pending}"]


def test_every_placeholder_fits_its_box(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, pages = walk
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, kw, zoom in (
            ("app 412", APP_412, None),
            ("web 360", WEB_360, None),
            ("200% 360", WEB_360, TEXT_200),
        ):
            ctx = browser.new_context(**kw)
            page, errors = _open(server, ctx, sid)
            for path in pages:
                _goto(server, page, path, zoom)
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(PLACEHOLDERS)]
            ctx.close()
            assert errors == []
        browser.close()
    assert problems == [], "\n".join(problems)


MENU_ITEMS = (
    "() => {"
    + VISIBLE
    + """
  const out = [];
  document.querySelectorAll('details.dd:not([open])').forEach(d => { d.open = true; });
  const items = '.menu a, .menu button, .menu .item, .ctxmenu a, .ctxmenu button';
  for (const el of document.querySelectorAll(items)) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 43.5 || r.height < 43.5)
      out.push('menu item ' + name(el) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  document.querySelectorAll('details.dd[open]').forEach(d => { d.open = false; });
  return out;
}"""
)


MOUSE_1280 = dict(viewport={"width": 1280, "height": 860})


@pytest.mark.parametrize("kw", [APP_412, MOUSE_1280], ids=["app 412", "mouse 1280"])
def test_every_control_is_a_44_px_target(server: Server, walk, kw: dict) -> None:  # noqa: F811
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright

    exe, sid, pages = walk
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(**kw)
        page, errors = _open(server, ctx, sid)
        for path in pages:
            _goto(server, page, path)
            problems += [f"{path}: {f}" for f in page.evaluate(TARGETS)]
            opened: set[str] = set()
            for summary in page.locator("details.dd:not(.more) > summary:visible").all():
                kind = summary.evaluate("s => s.parentElement.className")
                if kind in opened:
                    continue
                opened.add(kind)
                summary.click()
                settled(page)
            kebab = page.locator(".kebab").first
            if kebab.count() and kebab.is_visible() and not page.locator(".mtgbox-scrim.in").count():
                before = page.url
                kebab.click()
                try:
                    page.locator(".ctxmenu[role=menu], details.rowmenu[open] .menu").first.wait_for(
                        timeout=3000
                    )
                except PlaywrightTimeoutError:
                    page_ready(page, idle=True)
                    if page.url == before:
                        problems.append(f"{path}: the first ⋮ opened no menu")
            problems += [f"{path}: {f}" for f in page.evaluate(MENU_ITEMS)]
            page.keyboard.press("Escape")
            page.wait_for_function(
                "() => !document.querySelector('.ctxmenu, details.dd[open]')"
                " && !(window.MtgDropdowns && window.MtgDropdowns.backPending())"
                " && !(window.MtgMenu && window.MtgMenu.backPending && window.MtgMenu.backPending())"
            )
            page_ready(page, idle=True)
        browser.close()
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 60 else ""
    assert problems == [], "\n".join(problems[:60]) + more


def test_the_tab_bar_keeps_its_names_whole_or_shows_icons_alone(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = walk
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(**WEB_360)
        page, errors = _open(server, ctx, sid)
        _goto(server, page, "/decks")
        page.evaluate("() => document.fonts.ready")
        redrawn(page)
        normal = page.evaluate(TABBAR)
        assert normal and not normal["icons"] and normal["cut"] == [], normal
        assert {"Home", "Decks", "Assistant", "Binder"} <= set(normal["names"]), normal
        page.evaluate(TEXT_200)
        page.evaluate("() => window.dispatchEvent(new Event('resize'))")
        redrawn(page)
        large = page.evaluate(TABBAR)
        assert not large["icons"] and large["cut"] == [], large
        assert large["hidden"] == 0, large
        assert large["names"] == normal["names"], large
        page.set_viewport_size({"width": 717, "height": 800})
        redrawn(page)
        back = page.evaluate(TABBAR)
        assert back["cut"] == [], back
        assert not back["icons"] and back["hidden"] == 0 and back["names"] == normal["names"], back
        browser.close()
    assert errors == []


ONE_ROW = ".budget, .toolbar .primary, .spanel .rbar .sort"
SWITCHES = ".hubseg, [role=tablist]"
CUT_PARTS = (
    "(sel) => {"
    + VISIBLE
    + """
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (!visible(el)) continue;
    if (el.classList.contains('seg-scroll')) continue;
    const box = el.getBoundingClientRect();
    if (el.scrollWidth > el.clientWidth + 1) out.push(name(el) + ' scrolls sideways');
    for (const k of [...el.children].filter(visible)) {
      const r = k.getBoundingClientRect();
      if (r.left < box.left - 1 || r.right > box.right + 1) out.push(name(el) + ': a part is cut off');
    }
  }
  return out;
}"""
)


def test_switches_and_tab_rows_stay_on_one_row_in_the_app(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, pages = walk
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, kw in (("app 412", APP_412), ("web 360", WEB_360)):
            ctx = browser.new_context(**kw)
            page, errors = _open(server, ctx, sid)
            for path in pages:
                _goto(server, page, path)
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(ROWS, ONE_ROW)]
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(CUT_PARTS, SWITCHES)]
            ctx.close()
            assert errors == []
        browser.close()
    assert problems == [], "\n".join(problems)


WORDS_IN = "table.qty, ul.collgrid .name, ul.decklist .name, .rv-page .ig-list, h1, h2, label, .crumbs"


def test_no_word_breaks_in_two_at_200_percent_text(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, pages = walk
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for tag, kw, zoom in (
            ("200% 360", WEB_360, TEXT_200),
            ("200% app 412", APP_412, TEXT_200),
            ("web 390", dict(WEB_360, viewport={"width": 390, "height": 800}), None),
        ):
            ctx = browser.new_context(**kw)
            page, errors = _open(server, ctx, sid)
            for path in pages:
                _goto(server, page, path, zoom)
                problems += [f"{path} @{tag}: {f}" for f in page.evaluate(MID_WORD, WORDS_IN)]
            ctx.close()
            assert errors == []
        browser.close()
    assert problems == [], "\n".join(problems)


def test_the_stats_tables_keep_their_words_whole_on_the_narrowest_phones(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _pages = walk
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for width in (360, 320):
            ctx = browser.new_context(**dict(WEB_360, viewport={"width": width, "height": 800}))
            page, errors = _open(server, ctx, sid)
            for path in ("/decks/42", "/decks/42?view=grid", "/decks/42?view=table"):
                _goto(server, page, path, TEXT_200)
                assert page.locator("#stats table.qty td", has_text="Enchantment").count() >= 1, path
                split = page.evaluate(MID_WORD, "#stats table.qty")
                problems += [f"{path} @200% {width}: {f}" for f in split]
                assert page.evaluate(MEASURE) == [], (path, width)
            ctx.close()
            assert errors == []
        browser.close()
    assert problems == [], "\n".join(problems)


FILTER_ROWS = """
() => [...document.querySelectorAll('.ui-tools')].map(t => {
  const fs = [...t.querySelectorAll('.f')].filter(f => f.getBoundingClientRect().width > 0);
  const w = t.getBoundingClientRect().width;
  return {n: fs.length, rows: new Set(fs.map(f => Math.round(f.getBoundingClientRect().top))).size,
          wide: fs.every(f => f.getBoundingClientRect().width >= w * .9)};
})
"""


def test_filter_rows_stack_to_one_column_at_large_text(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = walk
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(**WEB_360)
        page, errors = _open(server, ctx, sid)
        for path in ("/proposals", "/activity", "/admin/activity"):
            _goto(server, page, path)
            normal = [t for t in page.evaluate(FILTER_ROWS) if t["n"] >= 2]
            assert normal and all(t["rows"] < t["n"] for t in normal), (path, normal)
            page.evaluate(TEXT_200)
            redrawn(page)
            large = [t for t in page.evaluate(FILTER_ROWS) if t["n"] >= 2]
            assert all(t["rows"] == t["n"] and t["wide"] for t in large), (path, large)
        browser.close()
    assert errors == []


def test_a_hold_on_a_binder_tiles_picture_opens_its_menu(server: Server, walk) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe, sid, _ = walk
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(**APP_412)
        page, errors = _open(server, ctx, sid)
        _goto(server, page, "/collection?view=grid")
        pic = page.locator("ul.collgrid li.c button.thumbbtn").first
        pic.scroll_into_view_if_needed()
        box = pic.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        cdp = page.context.new_cdp_session(page)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        page.locator(".ctxmenu[role=menu]").wait_for(timeout=3000)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        menu = page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=3000)
        page.wait_for_timeout(300)
        assert page.locator(".cardview.open").count() == 0, "the lift opened the card view too"
        page.keyboard.press("Escape")
        expect(page.locator(".ctxmenu")).to_have_count(0)
        page.wait_for_timeout(600)
        assert page.locator(".ctxmenu").count() == 0
        cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_selector(".cardview.open", timeout=3000)
        assert page.locator(".ctxmenu").count() == 0
        browser.close()
    assert errors == []
