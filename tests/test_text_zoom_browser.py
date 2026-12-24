from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from mtg_gateway import timing

from .test_editor_browser import PNG
from .test_overflow_sweep_browser import FOLDERS, MEASURE, MENUS, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, redrawn, resize, sized

pytest.importorskip("playwright")

WIDTHS = [320, 360, 673, 717]

PAGES = [
    "/",
    "/decks",
    "/decks/42",
    "/decks/42?view=grid",
    "/decks/42?view=table",
    "/decks/50",
    "/decks/42/settings",
    "/decks/new",
    "/decks/42/export",
    "/decks/42/compare",
    f"/decks?folder={FOLDERS[0]}",
    "/collection?view=grid",
    "/collection?view=list",
    "/search",
    "/precons",
    "/users/alice",
    "/history",
    "/history/reports/r1",
    "/activity",
    "/proposals",
    "/account",
    "/guide",
    "/guide/how-signout",
    "/guide/ref-tools",
    "/guide/exp-approvals",
    "/scan",
    "/app",
    "/install",
    "/admin",
    "/collection/lists",
    "/lists/btags",
    "/watchlist",
    "/notifications",
    "/forum",
]

ROOT_200 = sized("() => { document.documentElement.style.setProperty('font-size', '28px', 'important'); }")

TEXT_200 = sized("""
() => {
  const els = [document.documentElement, ...document.querySelectorAll('body, body *')];
  const sizes = els.map(el => parseFloat(getComputedStyle(el).fontSize));
  els.forEach((el, i) => {
    if (sizes[i]) el.style.setProperty('font-size', (sizes[i] * 2) + 'px', 'important');
  });
}
""")


@pytest.mark.parametrize("zoom", ["root", "text"])
def test_main_pages_hold_together_at_200_percent_text(server: Server, zoom: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    now = time.time()
    for route in ("/history/reports/{rid}/head-to-head", "/decks/api/decks/{deck_id}/delete-info"):
        timing.speed_log.add(timing.PageTime(now, route, 12.5, 12.0, 11.0, 0, 200, 0.4))
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in [*PAGES, f"/proposals/{pending}"]:
            for w in WIDTHS:
                ctx.clear_cookies(name=re.compile(r"^mtg_view_"))
                server.db.delete_prefs("user-1", prefixes=("view.",))
                resize(page, {"width": w, "height": 800})
                r = open_page(page, f"{server.base}{path}")
                assert r is not None and r.status == 200, (path, r and r.status)
                page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
                redrawn(page)
                found = page.evaluate(MEASURE) + page.evaluate(MENUS)
                problems += [f"{path} @{w}px {zoom}: {f}" for f in found]
        browser.close()
    if os.environ.get("SWEEP_OUT"):
        Path(os.environ["SWEEP_OUT"]).write_text("\n".join(problems))
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 80 else ""
    assert problems == [], "\n".join(problems[:80]) + more


BROWSER_200 = sized("() => { document.documentElement.style.setProperty('font-size', '200%', 'important'); }")
NARROWEST = 320
BROWSER_200_PAGES = [
    *PAGES,
    "/install?for=claude",
    "/install?for=claude-code",
    "/install?for=chatgpt",
    "/install?for=codex",
    "/watchlist?show=alert",
    "/admin/settings",
    "/admin/settings?locked=1",
    "/decks/44/settings",
    "/decks?view=list",
]


def test_pages_hold_together_at_320_with_the_browser_font_doubled(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": NARROWEST, "height": 800}, has_touch=True, is_mobile=True
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in [*BROWSER_200_PAGES, f"/proposals/{pending}"]:
            ctx.clear_cookies(name=re.compile(r"^mtg_view_"))
            server.db.delete_prefs("user-1", prefixes=("view.",))
            r = open_page(page, f"{server.base}{path}")
            assert r is not None and r.status == 200, (path, r and r.status)
            page.evaluate(BROWSER_200)
            redrawn(page)
            found = page.evaluate(MEASURE) + page.evaluate(MENUS)
            problems += [f"{path} @{NARROWEST}px browser 200%: {f}" for f in found]
        browser.close()
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 80 else ""
    assert problems == [], "\n".join(problems[:80]) + more


SCAN_PREVIEW = """
() => {
  const panel = document.querySelector('.scan .cam-panel'), cam = panel.querySelector('.camera');
  const guide = cam.querySelector('.guide');
  const out = [];
  for (const result of [false, true]) {
    panel.classList.toggle('has-result', result);
    const c = cam.getBoundingClientRect(), g = guide.getBoundingClientRect();
    out.push({result, cols: getComputedStyle(panel).display, ratio: c.width / c.height,
              inside: g.top >= c.top - 1 && g.bottom <= c.bottom + 1 && g.left >= c.left - 1
                      && g.right <= c.right + 1});
  }
  panel.classList.remove('has-result');
  return out;
}
"""


@pytest.mark.parametrize("touch", [True, False], ids=["touch", "mouse"])
def test_the_scan_preview_keeps_its_shape_and_the_card_guide_inside_it(
    server: Server,  # noqa: F811
    touch: bool,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _ = _seed(server)
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 360, "height": 800}, has_touch=touch, is_mobile=touch)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        for zoom in ("none", "root", "text"):
            for w in (360, 620, 673, 699, 700, 717, 900, 1280):
                resize(page, {"width": w, "height": 800})
                open_page(page, f"{server.base}/scan")
                if zoom != "none":
                    page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
                redrawn(page)
                for m in page.evaluate(SCAN_PREVIEW):
                    where = f"{w}px {zoom} {'with' if m['result'] else 'without'} a result"
                    if m["cols"] == "grid":
                        problems.append(f"{where}: {m['cols']}, expected one column")
                    if abs(m["ratio"] - 0.75) > 0.01:
                        problems.append(f"{where}: preview ratio {m['ratio']:.2f}, not 3:4")
                    if not m["inside"]:
                        problems.append(f"{where}: the card guide runs outside the preview")
        browser.close()
    assert problems == [], "\n".join(problems)


WHOLE_WORDS = (
    "h1, h2, ul.rows .name, ul.decklist .name, ul.colllist .name, ul.collgrid .name, .rv-dstats .tile span, "
    ".wdg .lab, .gnav .part, .ui-head"
)
MID_WORD_IN_COLUMN = """
(sel) => {
  const off = document.createElement('style');
  off.textContent = '* { hyphens: manual !important; -webkit-hyphens: manual !important; }';
  document.head.appendChild(off);
  const inner = (el) => {
    const cs = getComputedStyle(el);
    if (el.matches('input')) return ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
      .reduce((w, k) => w - parseFloat(cs[k]), el.offsetWidth);
    return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  };
  const columnOf = (el) => {
    const box = el.parentElement && el.parentElement.closest(
      'ul.rows, ul.decklist, ul.colllist, ul.collgrid, .tiles, .ui-widgets, .panel, .card, .ui-card, main');
    return inner(box || document.querySelector('main'));
  };
  const out = [], seen = new Set();
  const name = (el) => el.tagName.toLowerCase() + (el.className && typeof el.className === 'string'
    ? '.' + el.className.split(' ').slice(0, 2).join('.') : '');
  for (const root of document.querySelectorAll(sel)) {
    const rr = root.getBoundingClientRect();
    if (!(rr.width > 0 && rr.height > 0)) continue;
    if (root.closest('[hidden],[aria-hidden=true]')) continue;
    const column = columnOf(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    let n;
    while ((n = walker.nextNode())) {
      const p = n.parentElement;
      if (!p || p.closest('code,pre,kbd')) continue;
      const re = /(?<![A-Za-z])[A-Za-z][A-Za-z'’]{3,}(?![A-Za-z])/g;
      let m;
      while ((m = re.exec(n.nodeValue))) {
        const rg = document.createRange();
        rg.setStart(n, m.index); rg.setEnd(n, m.index + m[0].length);
        const rects = [...rg.getClientRects()].filter(x => x.width > 0);
        if (rects.length < 2 || Math.abs(rects[0].top - rects[rects.length - 1].top) <= 2) continue;
        const need = rects.reduce((a, x) => a + x.width, 0);
        if (need > column) continue;
        const key = name(root) + m[0];
        if (seen.has(key)) continue;
        seen.add(key);
        out.push(name(root) + ': "' + m[0] + '" needs ' + Math.round(need) + ' px, the column is ' +
          Math.round(column));
      }
    }
  }
  off.remove();
  return out;
}
"""


def test_names_and_headings_keep_whole_words_at_200_percent_on_narrow_phones(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 360, "height": 800}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in [*PAGES, f"/proposals/{pending}", "/decks/44", "/decks/46"]:
            for w in (320, 360):
                ctx.clear_cookies(name=re.compile(r"^mtg_view_"))
                server.db.delete_prefs("user-1", prefixes=("view.",))
                resize(page, {"width": w, "height": 800})
                r = open_page(page, f"{server.base}{path}")
                assert r is not None and r.status == 200, (path, r and r.status)
                page.evaluate(TEXT_200)
                redrawn(page)
                problems += [f"{path} @{w}px: {f}" for f in page.evaluate(MID_WORD_IN_COLUMN, WHOLE_WORDS)]
        browser.close()
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 80 else ""
    assert problems == [], "\n".join(problems[:80]) + more


def test_the_apply_box_leaves_the_foot_of_a_phone_when_large_text_makes_it_tall(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    box = """() => { const c = document.querySelector('.apply form.guarded .choice');
      const r = c.getBoundingClientRect();
      return {position: getComputedStyle(c).position, share: r.height / innerHeight,
              notNow: getComputedStyle(c.querySelector('.btn-plain')).display}; }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 412, "height": 915}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}/proposals/{pending}")
        normal = page.evaluate(box)
        assert normal["position"] == "fixed" and normal["share"] < 1 / 3 and normal["notNow"] != "none", (
            normal
        )
        page.evaluate(TEXT_200)
        page.wait_for_function(
            "() => getComputedStyle(document.querySelector('.apply form.guarded .choice')).position"
            " === 'static'"
        )
        large = page.evaluate(box)
        assert large["position"] == "static" and large["notNow"] != "none", large
        browser.close()


def test_the_decks_heading_buttons_never_leave_one_alone_at_half_width(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    widths = """() => { const a = document.querySelector('.dkhead .acts');
      const row = a.getBoundingClientRect().width;
      return [...a.children].map(c => { const r = c.getBoundingClientRect();
        return [Math.round(r.top), Math.round(100 * r.width / row)]; }); }"""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 412, "height": 915}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}/decks")
        normal = page.evaluate(widths)
        page.evaluate(TEXT_200)
        redrawn(page)
        large = page.evaluate(widths)
        for got in (normal, large):
            lines: dict[int, list[int]] = {}
            for top, share in got:
                lines.setdefault(top, []).append(share)
            for shares in lines.values():
                assert sum(shares) >= 95, got
        browser.close()
