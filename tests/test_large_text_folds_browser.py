from __future__ import annotations

import math
import re

import pytest

from .test_cardsearch_browser import _chromium
from .test_editor_browser import PNG
from .test_overflow_sweep_browser import MEASURE, _seed, server  # noqa: F401
from .test_suggest_browser import Server
from .test_text_zoom_browser import BROWSER_200, ROOT_200, TEXT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

WIDTHS = [320, 360, 412, 600, 720, 900, 1024, 1280, 1440]
ZOOMS = ["none", "root", "text", "browser"]

BROKEN = """([sel, roomSel]) => {
  const off = document.createElement('style');
  off.textContent = '* { hyphens: manual !important; -webkit-hyphens: manual !important; }';
  document.head.appendChild(off);
  const content = (el) => {
    const cs = getComputedStyle(el);
    if (el.matches('input')) return ['borderLeftWidth', 'borderRightWidth', 'paddingLeft', 'paddingRight']
      .reduce((w, k) => w - parseFloat(cs[k]), el.offsetWidth);
    return el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  };
  const out = [];
  for (const root of document.querySelectorAll(sel)) {
    const rr = root.getBoundingClientRect();
    if (!(rr.width > 0 && rr.height > 0) || root.closest('[hidden],[aria-hidden=true]')) continue;
    const col = root.closest(roomSel);
    if (!col) continue;
    const room = content(col);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (!n.textContent.trim() || !n.parentElement.getClientRects().length) continue;
      if (n.parentElement.closest('.sr-only')) continue;
      const re = /[^\\s-]+/g; let m;
      while ((m = re.exec(n.textContent))) {
        const q = document.createRange(); q.setStart(n, m.index); q.setEnd(n, m.index + m[0].length);
        const rs = [...q.getClientRects()].filter(r => r.width > 0);
        if (rs.length < 2 || Math.abs(rs[0].top - rs[rs.length - 1].top) <= 2) continue;
        const whole = rs.reduce((t, r) => t + r.width, 0);
        if (whole <= room)
          out.push(m[0] + ' (' + Math.round(whole) + ' of ' + Math.round(room) + 'px)');
      }
    }
  }
  off.remove();
  return out;
}"""

SHORT = """(sel) => [...document.querySelectorAll(sel)]
  .filter(e => e.getClientRects().length && !e.closest('[hidden],[aria-hidden=true]') && e.type !== 'hidden')
  .filter(e => !e.matches('select[aria-hidden=true], .msel-native'))
  .filter(e => { const cs = getComputedStyle(e); return cs.visibility !== 'hidden' && cs.opacity !== '0'; })
  .filter(e => e.getBoundingClientRect().height < 44)
  .map(e => (e.getAttribute('aria-label') || e.innerText || e.value || e.tagName).trim().slice(0, 30)
    + ' ' + Math.round(e.getBoundingClientRect().height) + 'px')"""


def _zoom(page, zoom: str) -> None:
    if zoom != "none":
        page.evaluate({"root": ROOT_200, "text": TEXT_200, "browser": BROWSER_200}[zoom])
        redrawn(page)


def _contexts(p, srv: Server, sid: str, theme: str, exe: str | None):
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    errors: list[str] = []

    def open_at(width: int):
        ctx = browser.new_context(viewport={"width": width, "height": 860}, has_touch=width < 900)
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda r: r.fulfill(content_type="image/png", body=PNG),
        )
        ctx.add_cookies(
            [
                {"name": "mtg_session", "value": sid, "url": srv.base},
                {"name": "mtg_theme", "value": theme, "url": srv.base},
            ]
        )
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        return ctx, page

    return browser, errors, open_at


NEW_DECK = """() => {
  const box = document.getElementById('newdeck');
  const name = box.querySelector('#name');
  const lines = (el) => { const q = document.createRange(); q.selectNodeContents(el);
    return new Set([...q.getClientRects()].filter(r => r.width > 0).map(r => Math.round(r.top))).size; };
  return {hidden: box.hidden, name: Math.round(name.getBoundingClientRect().width),
    font: parseFloat(getComputedStyle(name).fontSize), count: lines(box.querySelector('.nd-cnt')),
    fields: Math.round(box.querySelector('.nd-fields').getBoundingClientRect().width)};
}"""


@pytest.mark.parametrize("zoom", ZOOMS)
def test_the_new_deck_box_stacks_its_fields_when_the_text_is_large(server: Server, zoom: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, "light", exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}/decks/new")
            _zoom(page, zoom)
            got = page.evaluate(NEW_DECK)
            where = (width, zoom, got)
            assert not got["hidden"], where
            assert got["name"] >= 8 * got["font"], where
            assert got["count"] == 1, where
            broken = page.evaluate(
                BROKEN, ["#newdeck .nd-form label, #newdeck .nd-cnt, #newdeck .nd-cards > .lbl", ".nd-fields"]
            )
            assert broken == [], (width, zoom, broken)
            short = page.evaluate(
                SHORT, "#newdeck input:not([type=checkbox]), #newdeck select, #newdeck button"
            )
            assert short == [], (width, zoom, short)
            assert page.evaluate(MEASURE) == [], (width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


USERS_TABLE = """() => {
  const t = document.querySelector('.au .ui-table');
  const heads = [];
  for (const th of t.querySelectorAll('.tr.th')) {
    const cells = [...th.children].filter(c => c.getClientRects().length && c.textContent.trim())
      .map(c => ({t: c.textContent.trim().slice(0, 20), r: c.getBoundingClientRect()}))
      .sort((a, b) => a.r.left - b.r.left);
    for (let i = 1; i < cells.length; i++)
      if (cells[i].r.left < cells[i - 1].r.right - 1) heads.push(cells[i - 1].t + ' / ' + cells[i].t);
  }
  return {heads, rows: t.querySelectorAll('.tr.mem').length,
    emails: [...t.querySelectorAll('.tr.mem .title .deck')].map(e => e.textContent.trim())};
}"""


@pytest.mark.parametrize("zoom", ZOOMS)
def test_the_users_table_folds_to_rows_when_the_text_is_large(server: Server, zoom: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, "light", exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}/admin/users")
            _zoom(page, zoom)
            got = page.evaluate(USERS_TABLE)
            assert got["rows"] >= 1 and "alice@example.test" in got["emails"], (width, zoom, got)
            assert got["heads"] == [], (width, zoom, got["heads"])
            broken = page.evaluate(BROKEN, [".au .ui-table .tr > span", ".ui-table"])
            assert broken == [], (width, zoom, broken)
            short = page.evaluate(SHORT, ".au .ui-table .kebab")
            assert short == [], (width, zoom, short)
            assert page.evaluate(MEASURE) == [], (width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


SETTING_ROWS = """() => [...document.querySelectorAll('.set-row')].filter(r => r.getClientRects().length)
  .filter(r => !r.closest('details:not([open])'))
  .map(row => {
    const lab = row.querySelector('.set-label'), ctl = row.querySelector('.set-ctl');
    const text = row.querySelector('.set-text');
    lab.scrollIntoView({block: 'center', behavior: 'instant'});
    const lr = lab.getBoundingClientRect(), cr = ctl.getBoundingClientRect();
    const q = document.createRange(); q.selectNodeContents(lab);
    const over = [...q.getClientRects()].filter(x => x.width > 0).some(x =>
      Math.min(x.right, cr.right) - Math.max(x.left, cr.left) > 1 &&
      Math.min(x.bottom, cr.bottom) - Math.max(x.top, cr.top) > 1);
    const hit = document.elementFromPoint(lr.left + Math.min(lr.width, 20), lr.top + lr.height / 2);
    const line = row.querySelector('.sl');
    const name = line && getComputedStyle(line).display === 'contents' ? lab : line;
    const nr = name && name.getBoundingClientRect();
    const px = parseFloat(getComputedStyle(row).paddingLeft) + parseFloat(getComputedStyle(row).paddingRight);
    const c = lab.cloneNode(true); c.style.cssText = 'position:absolute;white-space:nowrap;width:max-content';
    lab.parentElement.append(c); const whole = c.getBoundingClientRect().width; c.remove();
    const gap = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const beside = nr && cr.top < lr.bottom - 1 && cr.bottom > lr.top + 1;
    const inner = row.clientWidth - px, room = inner - (beside ? cr.width + gap : 0);
    return {label: lab.textContent.trim(), overlap: over, sw: row.matches('.sw'), beside, whole, room, inner,
      long: row.matches('.wide-word'),
      name: nr ? nr.width : null, ctl: cr.width + gap,
      covered: !(hit && text.contains(hit)),
      ems: (getComputedStyle(text).display === 'contents'
        ? Math.min(...[...text.children].filter(e => !e.matches('.sl, .sr-only') && e.offsetWidth)
          .map(e => e.getBoundingClientRect().width))
        : text.getBoundingClientRect().width) /
        parseFloat(getComputedStyle(text).fontSize),
      rowEms: row.getBoundingClientRect().width / parseFloat(getComputedStyle(text).fontSize)};
  })"""


@pytest.mark.parametrize("zoom", ZOOMS)
def test_the_settings_rows_stack_the_label_over_the_control_when_the_text_is_large(
    server: Server,  # noqa: F811
    zoom: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, "light", exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}/admin/settings")
            _zoom(page, zoom)
            rows = page.evaluate(SETTING_ROWS)
            assert any(r["label"] == "Approval mode for new members" for r in rows), (width, zoom)
            for r in rows:
                assert not r["overlap"] and not r["covered"], (width, zoom, r)
                assert math.isfinite(r["ems"]) and r["ems"] >= min(12, r["rowEms"] - 0.5), (width, zoom, r)
                if r["sw"]:
                    even = r["whole"] > r["room"] and 2 * r["name"] >= r["whole"] - 10
                    assert even or r["name"] >= min(r["whole"], r["room"]) - 1, (width, zoom, r)
                    apart = r["whole"] + r["ctl"] > r["inner"] and (r["long"] or width < 600)
                    assert r["beside"] or apart, (width, zoom, r)
            broken = page.evaluate(
                BROKEN,
                [".set-row .set-label, .set-row .set-help, .set-choices label, .set-sw", ".set-row"],
            )
            assert broken == [], (width, zoom, broken)
            short = page.evaluate(
                SHORT,
                ".set-choices label, .set-sw, .set-ctl input:not([type=radio]):not([type=checkbox]), "
                ".set-ctl select, .set-ctl .msel-btn, .set-save button",
            )
            assert short == [], (width, zoom, short)
            assert page.evaluate(MEASURE) == [], (width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


DOWNLOAD = """() => {
  const a = [...document.querySelectorAll('.inst .actions .btn')]
    .find(b => /Download the skill/.test(b.textContent));
  if (!a) return null;
  const li = a.closest('li'), r = a.getBoundingClientRect(), lr = li.getBoundingClientRect();
  const q = document.createRange(); q.selectNodeContents(a);
  const lines = new Set([...q.getClientRects()].filter(x => x.width > 0).map(x => Math.round(x.top))).size;
  const full = a.querySelector('.sr-only');
  return {text: (full || a).textContent.trim(), height: Math.round(r.height), lines,
    inside: r.left >= lr.left - 1 && r.right <= lr.right + 1};
}"""


@pytest.mark.parametrize("zoom", ZOOMS)
def test_the_skill_download_button_wraps_at_spaces_only(server: Server, zoom: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, "light", exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}/skill")
            _zoom(page, zoom)
            got = page.evaluate(DOWNLOAD)
            assert got and got["text"] == "Download the skill (ZIP)", (width, zoom, got)
            assert got["inside"] and got["height"] >= 44, (width, zoom, got)
            broken = page.evaluate(BROKEN, [".inst .actions .btn", "li"])
            assert broken == [], (width, zoom, broken)
            assert page.evaluate(MEASURE) == [], (width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


KEY_NUMBERS = """() => {
  const row = document.querySelector('.rv-page .rv-w');
  const rw = row.getBoundingClientRect().width;
  const lines = (q) =>
    new Set([...q.getClientRects()].filter(r => r.width > 0).map(r => Math.round(r.top))).size;
  return [...row.querySelectorAll('.wdg')].map(w => {
    const big = w.querySelector('.big'), small = big.querySelector('small');
    const q = document.createRange(); q.selectNodeContents(big);
    if (small) q.setEndBefore(small);
    const wr = w.getBoundingClientRect(), br = big.getBoundingClientRect();
    const sq = document.createRange(); if (small) sq.selectNodeContents(small);
    const cs = getComputedStyle(w);
    const inner = w.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    let whole = 0;
    if (small) { small.style.whiteSpace = 'nowrap'; whole = sq.getBoundingClientRect().width;
      small.style.whiteSpace = ''; }
    return {label: w.querySelector('.lab').textContent.trim(), share: wr.width / rw,
      number: q.toString().trim(), numberLines: lines(q),
      unit: small ? small.textContent.trim() : '', unitLines: small ? lines(sq) : 1,
      unitFits: whole <= inner + 1,
      fits: big.scrollWidth <= big.clientWidth + 1 && br.right <= wr.right + 1 && br.left >= wr.left - 1};
  });
}"""


@pytest.mark.parametrize(
    "zoom,theme",
    [("none", "light"), ("root", "light"), ("text", "light"), ("browser", "light"), ("text", "dark")],
)
def test_the_reports_deck_tile_keeps_its_value_and_unit_whole(
    server: Server,  # noqa: F811
    zoom: str,
    theme: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, theme, exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}/history/reports/r1")
            _zoom(page, zoom)
            tiles = page.evaluate(KEY_NUMBERS)
            deck = next((t for t in tiles if t["label"] == "Deck"), None)
            assert deck and deck["number"] == "$310.00" and deck["unit"] == "100 cards", (width, zoom, tiles)
            for t in tiles:
                assert t["numberLines"] <= 1 and t["fits"], (width, zoom, t)
                if t["unitFits"]:
                    assert t["unitLines"] <= 1, (width, zoom, t)
                if zoom != "none" and 720 <= width <= 1024:
                    assert t["share"] > (0.99 if width < 900 else 0.48), (width, zoom, t)
            broken = page.evaluate(BROKEN, [".rv-page .rv-w .wdg .big", ".wdg"])
            assert broken == [], (width, zoom, broken)
            assert page.evaluate(MEASURE) == [], (width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


WIDGET_PAGES = [
    "/admin",
    "/admin/users",
    "/admin/metrics",
    "/admin/activity",
    "/activity",
    "/collection?view=list",
    "/history",
    "/decks/42/compare",
    "/proposals",
    "/history/reports/r1",
    "/reports",
]

TILES = """() => {
  document.querySelectorAll('.glance-tgl').forEach(i => { i.checked = true; });
  const lines = (root, unit) => {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), tops = [];
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (unit && (unit.contains(n) || unit.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING))
        break;
      if (!n.textContent.trim()) continue;
      const q = document.createRange(); q.selectNodeContents(n);
      tops.push(...[...q.getClientRects()].filter(r => r.width > 0).map(r => r.top));
    }
    tops.sort((a, b) => a - b);
    return tops.reduce((n, t, i) => n + (i === 0 || t - tops[i - 1] > 2 ? 1 : 0), 0);
  };
  return [...document.querySelectorAll('.wdg')].filter(w => w.getClientRects().length).map(w => {
    const big = w.querySelector('.big'), small = big.querySelector('small');
    const q = document.createRange(); q.selectNodeContents(big);
    if (small) q.setEndBefore(small);
    const wr = w.getBoundingClientRect();
    const rects = [...big.getClientRects(), ...(small ? small.getClientRects() : [])];
    return {label: w.querySelector('.lab').textContent.trim(), value: big.textContent.trim(),
      numberLines: lines(big, small), number: q.toString().trim(),
      clipped: big.scrollWidth > big.clientWidth + 1
        || rects.some(r => r.right > wr.right + 1 || r.left < wr.left - 1)};
  });
}"""

VALUE_TILE = """() => { const w = [...document.querySelectorAll('.wdg')]
  .find(x => /^Value/.test(x.querySelector('.lab').textContent.trim()));
  return !w || w.querySelector('.big').textContent.trim() !== ''; }"""


@pytest.mark.parametrize("page_path", WIDGET_PAGES)
@pytest.mark.parametrize("zoom", ZOOMS)
def test_every_widget_tile_keeps_its_value_whole_and_unclipped(
    server: Server,  # noqa: F811
    zoom: str,
    page_path: str,
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, server, sid, "light", exe)
        for width in WIDTHS:
            ctx, page = open_at(width)
            open_page(page, f"{server.base}{page_path}")
            page.wait_for_function(VALUE_TILE, timeout=10_000)
            _zoom(page, zoom)
            tiles = page.evaluate(TILES)
            if page_path != "/decks/42/compare":
                assert tiles, (page_path, width, zoom)
            if page_path == "/admin":
                assert any(t["label"] == "System" and t["number"] == "1" for t in tiles), tiles
            for t in tiles:
                assert not t["clipped"], (page_path, width, zoom, t)
                if " " not in t["number"]:
                    assert t["numberLines"] <= 1, (page_path, width, zoom, t)
            broken = page.evaluate(BROKEN, [".wdg .lab, .wdg .big", ".wdg"])
            assert broken == [], (page_path, width, zoom, broken)
            assert page.evaluate(MEASURE) == [], (page_path, width, zoom)
            ctx.close()
        assert errors == []
        browser.close()


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("zoom", ZOOMS)
def test_updates_tile_holds_its_longest_version(
    zoom: str,
    theme: str,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    srv: Server = request.getfixturevalue("server")
    from playwright.sync_api import sync_playwright

    from mtg_gateway import __version__, update_check

    exe = _chromium()
    sid, _pending = _seed(srv)
    with sync_playwright() as p:
        browser, errors, open_at = _contexts(p, srv, sid, theme, exe)
        for latest in (f"{__version__}.99", f"{int(__version__[:4]) + 1}.01.05"):
            monkeypatch.setitem(update_check.last, "enabled", True)
            monkeypatch.setitem(update_check.last, "ok", True)
            monkeypatch.setitem(update_check.last, "latest", latest)
            for width in (320, 360, 768, 1280):
                ctx, page = open_at(width)
                open_page(page, f"{srv.base}/admin")
                page.wait_for_function(VALUE_TILE, timeout=10_000)
                _zoom(page, zoom)
                tiles = [t for t in page.evaluate(TILES) if t["label"].startswith("Updates")]
                assert [t["value"] for t in tiles] == [f"{latest}available"], (width, zoom, tiles)
                assert not tiles[0]["clipped"], (latest, width, zoom, theme, tiles)
                assert tiles[0]["numberLines"] == 1, (latest, width, zoom, theme, tiles)
                assert page.evaluate(MEASURE) == [], (latest, width, zoom, theme)
                ctx.close()
        assert errors == []
        browser.close()
