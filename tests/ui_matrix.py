# ruff: noqa: E501
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .waits import open_page, sized

APP_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.47"
)
FOLD_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-F966U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.47"
)
BROWSER_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36"
)
IPAD_UA = (
    "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.0 Mobile/15E148 Safari/604.1"
)


@dataclass(frozen=True)
class Display:
    key: str
    label: str
    width: int
    height: int
    touch: bool
    ua: str | None = None

    def context(self) -> dict:
        kw: dict = {"viewport": {"width": self.width, "height": self.height}}
        if self.touch:
            kw.update(has_touch=True, is_mobile=True)
        if self.ua:
            kw["user_agent"] = self.ua
        return kw

    def picture(self) -> dict:
        return self.context() | ({"device_scale_factor": 2} if self.touch else {})


DISPLAYS = [
    Display("phone", "Phone, browser (360)", 360, 780, True),
    Display("app", "Phone, app (412)", 412, 915, True, APP_UA),
    Display("fold-cover", "Fold folded, app (360)", 360, 764, True, FOLD_UA),
    Display("fold-600", "Fold open, split (600)", 600, 1000, True, FOLD_UA),
    Display("fold-673", "Fold open, split (673)", 673, 1000, True, FOLD_UA),
    Display("fold-720", "Fold open, split (720)", 720, 1000, True, FOLD_UA),
    Display("fold-800", "Fold open, split (800)", 800, 1000, True, FOLD_UA),
    Display("fold-884", "Fold open, app (884)", 884, 1000, True, FOLD_UA),
    Display("fold-open", "Fold open, app (984)", 984, 1016, True, FOLD_UA),
    Display("tablet", "Tablet (834)", 834, 1194, True, IPAD_UA),
    Display("between", "Narrow window (940)", 940, 800, False),
    Display("laptop", "Laptop (1280)", 1280, 800, False),
    Display("desktop", "Wide desktop (1920)", 1920, 1080, False),
]
POP_DISPLAYS = [d for d in DISPLAYS if d.key != "between"]
THEMES = ("light", "dark")
TEXT = (1, 2)


def pct(text: float) -> int:
    return round(text * 100)


def pages(pending: str) -> list[str]:
    from .test_overflow_sweep_browser import FOLDERS, LONGUSER

    return [
        "/",
        "/decks",
        "/decks?view=list",
        "/decks/42",
        "/decks/42?view=grid",
        "/decks/42?view=table",
        "/decks/42?view=stacks",
        "/decks/42?view=scroll",
        "/decks/50",
        "/decks/42/settings",
        "/decks/new",
        "/decks/new-package",
        "/decks/42/export",
        "/decks/42/compare",
        "/decks/42/goldfish",
        "/decks/42/package",
        f"/decks?folder={FOLDERS[0]}",
        "/binder",
        "/binder?show=all",
        "/binder/settings",
        "/collection?view=grid",
        "/collection?view=list",
        "/collection/lists",
        "/collection/wants",
        "/lists/custom",
        "/watchlist",
        "/search",
        "/cards",
        "/precons",
        "/forum",
        "/users/alice",
        f"/users/{LONGUSER}",
        "/notifications",
        "/history",
        "/history/reports/r1",
        "/history/models",
        "/reports",
        "/proposals",
        f"/proposals/{pending}",
        "/activity",
        "/account",
        "/account/details",
        "/account/assistants",
        "/guide",
        "/scan",
        "/skill",
        "/app",
        "/install",
        "/install?for=chatgpt",
        "/admin",
        "/admin/users",
        "/admin/models",
        "/admin/activity",
        "/admin/settings",
        "/admin/metrics",
        *STATE_PAGES,
    ]


ANDROID = "android:"
BROKEN = "broken:"
ANDROID_PAGES = [
    f"{ANDROID}{path}"
    for path in ("/install?for=android", "/install?for=skill", "/install", "/app", "/account")
]
NOT_PAGES = {
    "/decks/42/made": "an answer in JSON for a script",
    "/history/running": "an answer in JSON for a script",
    "/history/reports/r1/changes": "a piece of a page that a script puts in",
}
BROKEN_PAGES = [f"{BROKEN}/collection?view={view}" for view in ("grid", "list")]


def every_page(pending: str) -> list[str]:
    from . import test_site_checks_browser as sites

    more = [
        "/install?for=skill",
        "/decks/42/compare?with=50",
        "/cards?q=s",
        *sites.PUBLIC,
        *sites.ADMIN,
        *ANDROID_PAGES,
    ]
    return [p for p in dict.fromkeys(pages(pending) + more) if p not in NOT_PAGES]


STATES = {
    "viewer": (
        "(() => { const r = document.querySelector('.deckview .row, .deckview .c');"
        " if (!r.getAttribute('data-legal')) r.setAttribute('data-legal', 'commander,duel,legacy,vintage,"
        "oathbreaker,penny,canlander,1v1,historic,historicbrawl,timeless,gladiator,pioneer,modern');"
        " r.click(); })()",
        ".cardview.open, .cardview[open], .cardview",
    ),
    "cardmenu": (
        "(() => { const r = document.querySelector('.deckview .row, .deckview .c');"
        " const b = r.getBoundingClientRect();"
        " r.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true,"
        " clientX: b.left + 20, clientY: b.top + 10})); })()",
        ".ctxmenu, .mtgmenu",
    ),
    "filters": ("document.querySelector('.sp-open').click()", ".spanel.open, .spanel:not(.folded)"),
    "rvcard": (
        "document.querySelector('#rv-g-unmodeled button.cardlink[data-card]').click()",
        ".cardview.open, .cardview[open], .cardview",
    ),
    "pkgbox": (
        "(() => { if (window.MtgDeckExtras) window.MtgDeckExtras.open('package');"
        " else window.MtgBox.openElement('package'); })()",
        "#package[role=dialog] .ui-empty",
    ),
    "comments": (
        "document.querySelector('#comments').scrollIntoView({block: 'center'})",
        "#comments .thread .ui-empty",
        "document.querySelector('#comments').scrollIntoView({block: 'center'})",
    ),
    "topsearch": (
        "(() => { const f = document.querySelector('.topbar .topsearch');"
        " if (!f.checkVisibility()) document.querySelector('.topbar .searchbtn').click(); })()",
        ".topbar .topsearch input",
        "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() => {"
        " const f = document.querySelector('.topbar .topsearch');"
        " if (!f.checkVisibility()) document.querySelector('.topbar .searchbtn').click(); done(); })))",
    ),
    "mmopen": (
        "(() => { const d = document.querySelector('.mm-item details'); d.open = true; })()",
        ".mm-item details[open] .mm-body",
        "document.querySelector('.mm-item details[open]').scrollIntoView({block: 'center'})",
    ),
}
STATE_PAGES = [
    "/#topsearch",
    "/decks/42#comments",
    "/decks/42#viewer",
    "/decks/42#cardmenu",
    "/decks/42#pkgbox",
    "/decks/42?view=grid#viewer",
    "/history/reports/r1#rvcard",
    "/history/models#mmopen",
    "/search#filters",
    "/decks#filters",
    "/collection?view=grid#filters",
]


TEXT_200 = sized("""
() => {
  const els = [document.documentElement, ...document.querySelectorAll('body, body *')];
  const sizes = els.map(el => parseFloat(getComputedStyle(el).fontSize));
  els.forEach((el, i) => {
    if (sizes[i]) el.style.setProperty('font-size', (sizes[i] * 2) + 'px', 'important');
  });
}
""")
TEXT_SCALE = sized("""
(f) => {
  const els = [document.documentElement, ...document.querySelectorAll('body, body *')];
  const sizes = els.map(el => parseFloat(getComputedStyle(el).fontSize));
  els.forEach((el, i) => {
    if (sizes[i]) el.style.setProperty('font-size', (sizes[i] * f) + 'px', 'important');
  });
}
""")

_COMMON = """
  const vw = document.documentElement.clientWidth;
  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return false;
    if (el.closest('[hidden],[aria-hidden=true],.sr-only')) return false;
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
      .trim().replace(/\\s+/g, ' ').slice(0, 40);
    return t ? s + ' "' + t + '"' : s;
  };
  const out = [];
  const add = (kind, el, msg) => out.push({kind, el: el ? name(el) : '', msg});
  const pinned = (el) => {
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const p = getComputedStyle(a).position;
      if (p === 'fixed' || p === 'sticky') return true;
    }
    return false;
  };
  const inScroller = (el) => {
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (/(auto|scroll)/.test(cs.overflowX) && a.scrollWidth > a.clientWidth + 1) return true;
    }
    return false;
  };
  const rgb = (s) => { const m = s.match(/[\\d.]+/g); if (!m) return null; const n = m.map(Number);
    if (/^color\\(srgb/.test(s)) return [n[0] * 255, n[1] * 255, n[2] * 255, ...(n.length > 3 ? [n[3]] : [])];
    if (/^(oklab|oklch|lab|lch|color)\\(/.test(s)) return null;
    return n; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
    return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  const behind = (el) => {
    let layers = [];
    for (let a = el; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;
      const c = rgb(cs.backgroundColor);
      if (c && (c.length < 4 || c[3] > 0)) { layers.push(c); if (c.length < 4 || c[3] >= .99) break; }
    }
    let base = [255, 255, 255];
    const root = rgb(getComputedStyle(document.body).backgroundColor);
    if (root && (root.length < 4 || root[3] > 0)) base = root.slice(0, 3);
    for (let i = layers.length - 1; i >= 0; i--) {
      const c = layers[i], al = c.length < 4 ? 1 : c[3];
      base = [0, 1, 2].map(k => c[k] * al + base[k] * (1 - al));
    }
    return base;
  };
  const drawnSize = (el) => {
    let px = parseFloat(getComputedStyle(el).fontSize) * (el.currentCSSZoom || 1);
    for (let a = el; a && a !== document.documentElement; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.transform !== 'none') { const m = new DOMMatrix(cs.transform); px *= Math.hypot(m.c, m.d); }
      if (cs.scale !== 'none') px *= parseFloat(cs.scale.split(' ').pop());
    }
    return px;
  };
"""

PICTURES = (Path(__file__).parent / "ui_pictures.js").read_text(encoding="utf-8")

GROW_MARK = (
    "() => {"
    + _COMMON
    + PICTURES
    + r"""
  const shownSvg = (e) => { const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 &&
    getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden], .sr-only'); };
  const mark = (el, w, h, kind) => el.setAttribute('data-g0', [w.toFixed(1), h.toFixed(1), kind].join(','));
  const CHART = '.curve, #curve, .chart, [class*=chart], .bars, .colors, #colors, .pic, .cover, .art';
  for (const el of document.querySelectorAll('svg, img')) {
    if (el.closest(CHART) || el.closest('.ph') || (el.parentElement && el.parentElement.closest('svg'))) continue;
    const shown = el instanceof SVGElement ? shownSvg(el) : visible(el);
    if (!shown) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 40 || r.height > 40) continue;
    mark(el, r.width, r.height, 'icon');
  }
  for (const el of document.querySelectorAll('input[type=checkbox], input[type=radio], .avatar, .badge, [class*=avatar], .tabbar .nb, .tabbar .n, header.topbar .n, header.topbar .nb, .switch .track')) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 64) continue;
    mark(el, r.width, r.height, 'icon');
  }
  for (const el of pictures(document.body)) {
    if (el.closest('.home .recent')) continue;
    const r = el.getBoundingClientRect();
    el.setAttribute('data-p0', r.width.toFixed(2) + ',' + r.height.toFixed(2));
  }
  for (const l of document.querySelectorAll('.tabbar .lbl'))
    if (l.getClientRects().length) l.setAttribute('data-l0', drawnSize(l).toFixed(2));
  for (const el of document.querySelectorAll('select, .msel-btn')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.backgroundImage === 'none') continue;
    const bs = cs.backgroundSize.split(' ').map(parseFloat);
    if (!bs[0]) continue;
    mark(el, bs[0], bs[1] || bs[0], 'chev');
  }
  for (const el of document.querySelectorAll('button, a.btn, .btn, .ui-chip, .chip, [role=tab]')) {
    if (!visible(el) || el.hasAttribute('data-g0') || el.closest('.tabbar, .menu, .ctxmenu') ||
        el.matches('[class*=thumb], .gf-card') || el.querySelector('img, .pic, .cover, [class*=thumb]')) continue;
    const r = el.getBoundingClientRect();
    mark(el, r.width, r.height, 'btn');
  }
  const MAIN = /^(open|details|review|open deck|show)\b/i;
  const CHEV = '.ch, .chev, svg.chev, svg.i-chev, [class*=chev]';
  const main = document.querySelector('main') || document.body;
  for (const row of main.querySelectorAll('li, .tr, .yrow, .row, .item, [class*=-row], .grp-head, .ghead')) {
    if (!visible(row)) continue;
    const has = [...row.querySelectorAll('a, button, summary, ' + CHEV)].some(e => {
      const sh = e instanceof SVGElement ? shownSvg(e) : visible(e);
      if (!sh) return false;
      if (e.matches(CHEV)) return true;
      return MAIN.test((e.getAttribute('aria-label') || e.innerText || '').trim());
    });
    if (has) row.setAttribute('data-la0', '');
  }
}"""
)

_STEP_MOST = 400
HOLD_SCROLL = """() => {
  window.__held = new Map([...document.querySelectorAll('body *')].filter((e) => e.scrollLeft || e.scrollTop).map((e) => [e, [e.scrollLeft, e.scrollTop]]));
}"""
SET_THEME = """(theme) => {
  document.documentElement.setAttribute('data-theme', theme);
  const native = document.querySelector('meta[name=color-scheme]');
  if (native) native.content = theme;
  for (const e of document.querySelectorAll('body *')) {
    const [x, y] = window.__held.get(e) || [0, 0];
    if (e.scrollLeft !== x) e.scrollLeft = x;
    if (e.scrollTop !== y) e.scrollTop = y;
  }
}"""
SHEET_STEP = r"""() => {
  const roots = [...document.querySelectorAll('.mtgbox-scrim > .mtgbox, .cardview.open > .box, .printpick.open > *, .spanel.open, .ctxmenu, .mtgmenu')]
    .filter(e => e.getClientRects().length);
  for (const r of roots) for (const e of [r, ...r.querySelectorAll('*')]) {
    const cs = getComputedStyle(e);
    if (!/(auto|scroll)/.test(cs.overflowY) || e.scrollHeight <= e.clientHeight + 1 || !e.checkVisibility()) continue;
    if (e.scrollTop + e.clientHeight >= e.scrollHeight - 1) continue;
    e.setAttribute('data-stepped', '');
    e.scrollTop = Math.min(e.scrollHeight, e.scrollTop + Math.max(40, e.clientHeight * .8));
    e.dispatchEvent(new Event('scroll'));
    return true;
  }
  return false;
}"""
PAGE_FOOT = (
    "async () => {"
    + _COMMON
    + r"""
  const root = document.scrollingElement, was = root.scrollTop;
  if (root.scrollHeight <= innerHeight + 1 || document.querySelector('.mtgbox-scrim, .cardview.open, .printpick.open')) return [];
  const frame = () => new Promise((r) => requestAnimationFrame(() => r()));
  scrollTo({ top: root.scrollHeight, behavior: 'instant' });
  await frame(); await frame(); await frame();
  const drawn = (e) => visible(e) && e.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  const floats = [...document.querySelectorAll('body *')].filter((e) => getComputedStyle(e).position === 'fixed' && drawn(e) &&
    !e.matches('.toast, [role=status], header') && !e.closest('.toast'));
  const over = floats.map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width < innerWidth || r.top > innerHeight / 2);
  const told = new Set();
  const inView = (el, r) => {
    const q = { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const b = p.getBoundingClientRect();
      if (cs.overflowX !== 'visible') { q.left = Math.max(q.left, b.left); q.right = Math.min(q.right, b.right); }
      if (cs.overflowY !== 'visible') { q.top = Math.max(q.top, b.top); q.bottom = Math.min(q.bottom, b.bottom); }
    }
    return { ...q, width: q.right - q.left, height: q.bottom - q.top };
  };
  const test = (el, all) => {
    const rects = all.map((r) => inView(el, r));
    for (const [f, q] of over) {
      if (f.contains(el) || el.contains(f) || told.has(f)) continue;
      const hit = rects.find((r) => r.width > 1 && r.height > 1 && Math.min(r.right, q.right) - Math.max(r.left, q.left) > 1 && Math.min(r.bottom, q.bottom) - Math.max(r.top, q.top) > 1);
      if (!hit) continue;
      told.add(f);
      add('foot-cover', el, 'lies under ' + name(f) + ' at the very end of the page, so it can never be seen whole');
    }
  };
  const main = document.querySelector('main') || document.body;
  for (const el of main.querySelectorAll('a[href], button, input, select, textarea, summary')) if (drawn(el)) test(el, [el.getBoundingClientRect()]);
  const walk = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    if (!n.nodeValue.trim() || !drawn(n.parentElement)) continue;
    const range = document.createRange();
    range.selectNodeContents(n);
    test(n.parentElement, [...range.getClientRects()]);
  }
  scrollTo({ top: was, behavior: 'instant' });
  await frame();
  return out;
}"""
)
SHEET_BACK = r"""() => { for (const e of document.querySelectorAll('[data-stepped]')) { e.scrollTop = 0;
  e.removeAttribute('data-stepped'); e.dispatchEvent(new Event('scroll')); } }"""

SHORT_WORDS: tuple[tuple[str, str, str], ...] = (
    ("^/decks/\\d+$", "Read the thread on Archidekt", "Read on Archidekt"),
    ("^/decks/\\d+$", "Post comment", "Post"),
    ("^/proposals/[^/]+$", "Apply these changes to Archidekt", "Apply changes"),
    ("^/proposals/[^/]+$", "Reject this proposal", "Reject"),
    ("^/install\\?(.*&)?for=chatgpt(&|$)", "Download the ChatGPT plugin (ZIP)", "Download plugin (ZIP)"),
    ("^/install\\?(.*&)?for=chatgpt(&|$)", "Download the icon (PNG)", "Download icon (PNG)"),
    ("^/install\\?(.*&)?for=claude(&|$)", "Download the plugin (ZIP)", "Download plugin (ZIP)"),
    ("^/install\\?(.*&)?for=skill(&|$)", "Download the skill (ZIP)", "Download skill (ZIP)"),
    ("^/forum(/|$)", "New thread on Archidekt", "New thread"),
    ("^/admin/settings$", "Save Archidekt and Scryfall pacing", "Save pacing"),
    ("^/admin/settings$", "Save deck sync", "Save sync"),
    ("^/history/reports/[^/]+$", "Copy a request for your assistant", "Copy request"),
    ("^/history/models$", "Ask your assistant to change it", "Ask your assistant"),
    ("^/history/reports/[^/]+$", "Copy as Markdown", "Copy Markdown"),
    ("^/decks/\\d+/compare$", "Paste a deck list instead", "Paste a list"),
    ("^/collection$", "Make it public…", "Make public…"),
    ("^/reports$", "Test a pasted list", "Test a list"),
    ("^/decks/\\d+$", "Remove from deck", "Remove"),
    ("^/history/reports/[^/]+$", "See its card model", "Card model"),
    ("^/decks/\\d+$", "Review the cards", "Review cards"),
    ("^/history/reports/[^/]+$", "Open the deck", "Open deck"),
    ("^/history/reports/[^/]+$", "See the cards", "See cards"),
    ("^/admin/settings$", "Set in your stack", "In your stack"),
)
CONTEST_HINT = "https://archidekt.com/contest/discussion/\u2026"
FIELD_SHORT_HINTS: tuple[tuple[str, ...], ...] = (
    ("#site-q", "Cards and decks", "Search"),
    ("#mb-typed", "", "Deck name", "Name"),
    ("#mb-typed", "", "Folder name", "Name"),
    ("#typed", "", "Deck name", "Name"),
    ("#cmp-with", "Archidekt link or deck ID", "Link or deck ID", "Link or ID"),
    ("#dx-pk", "Archidekt link or package ID", "Link or ID"),
    ("#dx-ec, #dx-wc", CONTEST_HINT, "Contest link", "Link"),
    ("#p-t", "Creature, Goblin, Equipment\u2026", "Goblin, Equipment\u2026", "Goblin\u2026"),
    ("#bn-q", "Search your binder", "Search", ""),
    ("#quick", "Add a card", "Name"),
    ("#pp-q", "Filter by set name or code", "Set or code"),
    ("#pp-q", "Filter by set name or code", "Set or code"),
    ("#c-q, #col-q, .ui-tools input[name=q]", "Name", ""),
    (".ui-tools input[name=q]", "List name", "Name", ""),
    (".ui-search input[name=q]", "Search", ""),
    (".ui-tools input[name=q]", "Search name", "Name"),
    (".ui-tools input[name=q]", "Search alerts", "Search"),
    (".ui-tools input[name=q]", "Section name", "Name"),
    (".ui-tools input[name=q]", "Deck name", "Deck"),
    ("#mm-q", "Card name", "Name"),
    ("#filter", "Filter by set name or code", "Set or code"),
    ("#p-s", "Set name or code", "Set or code", "Set"),
    ("#f-o", "destroy target", "destroy"),
    ("#p-b", "Block name", "Block"),
    ("#p-is", "Foil, Full Art, Reprint\u2026", "Foil, Reprint\u2026", "Foil\u2026"),
    ("#f-x", "o:draw t:creature", "o:draw"),
    ("#newcat", "e.g. Removal", "Removal"),
    ("#s-name", "Name or link", "Name"),
    ("#listform #q", "Deck name", "Name"),
    ("#listform #q", "Package name", "Name"),
    ("#mb-ref", "Archidekt link or deck ID", "Link or deck ID", "Link or ID"),
)
BOX_RULES = f"  const FIELD_HINTS = {json.dumps(FIELD_SHORT_HINTS)};\n" + (
    Path(__file__).parent / "ui_box_rules.js"
).read_text(encoding="utf-8")

CHECKS = (
    "(opts) => {"
    + _COMMON
    + BOX_RULES
    + r"""
  const touch = opts.touch;
  const SHORT_OK = """
    + json.dumps(SHORT_WORDS)
    + r""";
  const main = document.querySelector('main') || document.body;
  if (document.documentElement.scrollWidth > vw + 1)
    add('overflow', null, 'page scrolls sideways by ' + (document.documentElement.scrollWidth - vw) + 'px');


  for (const b of main.querySelectorAll('button, a.btn, input[type=submit]')) {
    if (!visible(b) || pinned(b)) continue;
    if (b.closest('.menu,.ctxmenu,[role=dialog],dialog,table,li,nav,header,footer,.cardview,.spanel,summary,.kebab,form.inline,.msel-btn')) continue;
    if (b.parentElement && [...b.parentElement.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    if (b.parentElement && [...b.parentElement.children].some(c => c !== b && (visible(c) && c.matches('button,a.btn,.chip,input,select') ||
        getComputedStyle(c).display === 'contents' && [...c.querySelectorAll('button,a.btn,input:not([type=hidden]),select')].some(visible)))) continue;
    const br = b.getBoundingClientRect();
    let C = b.parentElement;
    while (C && C !== main && C.getBoundingClientRect().width < br.width + 40) C = C.parentElement;
    if (!C) continue;
    let lone = true;
    for (let a = b; a && a !== C && lone; a = a.parentElement) {
      for (const s2 of (a.parentElement ? a.parentElement.children : [])) {
        if (s2 === a || !visible(s2)) continue;
        const r2 = s2.getBoundingClientRect();
        if (Math.min(r2.bottom, br.bottom) - Math.max(r2.top, br.top) > 4) { lone = false; break; }
      }
    }
    if (!lone) continue;
    const cs = getComputedStyle(b), ccs = getComputedStyle(C), cr = C.getBoundingClientRect();
    const cl = cr.left + parseFloat(ccs.paddingLeft) + parseFloat(ccs.borderLeftWidth);
    const crr = cr.right - parseFloat(ccs.paddingRight) - parseFloat(ccs.borderRightWidth);
    const rg = document.createRange();
    rg.selectNodeContents(b);
    const inner = rg.getBoundingClientRect().width;
    const natural = inner + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) + parseFloat(cs.borderLeftWidth) * 2;
    const near = (x, y) => Math.abs(x - y) <= 2;
    if (br.width > natural + 48) {
      if (near(br.left, cl) && near(br.right, crr)) continue;
      let fills = false;
      for (let a = b.parentElement; a && a !== C && !fills; a = a.parentElement) {
        const q = a.getBoundingClientRect(), qs = getComputedStyle(a);
        fills = near(br.left, q.left + parseFloat(qs.paddingLeft) + parseFloat(qs.borderLeftWidth)) &&
          near(br.right, q.right - parseFloat(qs.paddingRight) - parseFloat(qs.borderRightWidth)) &&
          [...a.children].filter(visible).length > 1;
      }
      if (fills) continue;
      let matched = false;
      for (const el of C.querySelectorAll('*')) {
        if (el === b || el.contains(b) || b.contains(el) || !visible(el)) continue;
        const r2 = el.getBoundingClientRect();
        if (near(r2.left, br.left) && near(r2.right, br.right)) { matched = true; break; }
      }
      if (!matched)
        add('loose-button', b, 'alone on its line and stretched to ' + Math.round(br.width) + 'px: neither its own ' +
          Math.round(natural) + 'px nor its column\'s ' + Math.round(crr - cl) + 'px nor a panel\'s');
    } else if (!near(br.left, cl) && !near(br.right, crr) && !near((br.left + br.right) / 2, (cl + crr) / 2)) {
      let atEdge = false;
      for (let a = b.parentElement; a && a !== C && !atEdge; a = a.parentElement) {
        const q = a.getBoundingClientRect(), qs = getComputedStyle(a);
        const ql = q.left + parseFloat(qs.paddingLeft) + parseFloat(qs.borderLeftWidth), qr = q.right - parseFloat(qs.paddingRight) - parseFloat(qs.borderRightWidth);
        atEdge = q.width > innerWidth * .6 && [...a.children].filter(visible).length > 1 && (near(br.left, ql) || near(br.right, qr));
      }
      if (atEdge) continue;
      if (getComputedStyle(b.parentElement).columnWidth !== 'auto' && [...b.parentElement.children].some(s => {
        const q = s.getBoundingClientRect();
        return s !== b && visible(s) && q.width >= br.width - 1 && near((q.left + q.right) / 2, (br.left + br.right) / 2); })) continue;
      add('loose-button', b, 'alone on its line at neither edge nor the middle of its column (' +
        Math.round(br.left - cl) + 'px from its left)');
    }
  }
  if (vw >= 600) {
    let room = 0;
    for (const el of document.querySelectorAll('body > *, body > * > nav')) {
      const cs = getComputedStyle(el);
      if (cs.position !== 'fixed' || !visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.left <= 1 && r.width < vw / 3 && r.height > window.innerHeight / 2) room = Math.max(room, r.right);
    }
    let roomR = vw;
    const inflow = [];
    for (const el of main.querySelectorAll('*')) {
      const cs = getComputedStyle(el);
      if ((cs.position !== 'fixed' && cs.position !== 'sticky') || !visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.right >= vw - 48 && r.left > vw / 2 && r.height > window.innerHeight / 2) roomR = Math.min(roomR, r.left);
      else if (cs.position === 'sticky' && r.height > window.innerHeight / 2) inflow.push(r);
    }
    let L = Infinity, R = -Infinity;
    for (const r of inflow) if (r.right <= roomR) { L = Math.min(L, r.left); R = Math.max(R, r.right); }
    const leaves = main.querySelectorAll('h1,h2,h3,h4,p,li,a,button,input,select,textarea,img,table,'
      + 'summary,label,.row,.ui-empty,section,article,[class*=card],[class*=tile],[class*=list] > *');
    const TEXT = /^(H1|H2|H3|H4|P|LI|LABEL|SUMMARY)$/;
    for (const el of leaves) {
      if (!visible(el) || pinned(el)) continue;
      let r = el.getBoundingClientRect();
      if (TEXT.test(el.tagName)) {
        const rg = document.createRange();
        rg.selectNodeContents(el);
        const t = rg.getBoundingClientRect();
        const l = Math.max(t.left, r.left), rt = Math.min(t.right, r.right);
        if (t.width > 0 && t.height > 0 && rt > l) r = {left: l, right: rt, width: rt - l};
      }
      if (r.right <= 0 || r.left >= roomR || r.width >= roomR - room - 2) continue;
      if (inScroller(el)) continue;
      L = Math.min(L, r.left); R = Math.max(R, r.right);
    }
    if (L < R) {
      const lg = L - room, rg = roomR - R;
      if (Math.abs(lg - rg) > Math.max(48, (roomR - room) * .08))
        add('off-centre', main, 'content spans ' + Math.round(L) + '..' + Math.round(R) + ' of ' + room + '..' +
          vw + 'px: ' + Math.round(lg) + 'px left of it, ' + Math.round(rg) + 'px right');
    }
    for (const box of main.querySelectorAll('*')) {
      const cs = getComputedStyle(box);
      if (!/grid|flex/.test(cs.display) || !visible(box)) continue;
      if (cs.display.includes('flex') && cs.flexDirection.startsWith('column')) continue;
      const cr = box.getBoundingClientRect();
      if (cr.width < 600) continue;
      const kids = [...box.children].filter(visible);
      if (kids.length < 2) continue;
      const rs = kids.map(k => k.getBoundingClientRect());
      if (rs.some(r => r.width < 200)) continue;
      if (kids.every(k => k.matches('button, select, input, textarea, .btn'))) continue;
      if (kids.every(k => k.matches('.pill, .chip, .ui-chip, .tag'))) continue;
      if (!kids.every(k => { const s = getComputedStyle(k);
        return s.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(s.borderTopWidth) > 0; })) continue;
      const l = Math.min(...rs.map(r => r.left)), r = Math.max(...rs.map(r => r.right));
      const el = l - cr.left, er = cr.right - r;
      if (er > cr.width * .2 && el < cr.width * .05 && !box.matches('ul, ol, .cards'))
        { add('off-centre', box, 'its panels fill ' + Math.round(r - l) + ' of ' + Math.round(cr.width) +
            'px and leave ' + Math.round(er) + 'px empty on the right'); break; }
    }
  }

  const tiled = (box, kids) => {
    if (!getComputedStyle(box).display.includes('grid') || kids.length < 3) return false;
    const rs = kids.map(k => k.getBoundingClientRect());
    if (new Set(rs.map(r => Math.round(r.top))).size === rs.length) return false;
    const bottom = Math.max(...rs.map(r => r.bottom)), right = Math.max(...rs.map(r => r.right));
    const cr = box.getBoundingClientRect();
    if (cr.right - right > 4) return false;
    return rs.every(r => { const col = rs.filter(q => q.left < r.right - 1 && q.right > r.left + 1);
      return Math.max(...col.map(q => q.bottom)) >= bottom - 4; }) &&
      rs.some(r => rs.some(q => q !== r && Math.abs(q.left - r.left) < 2 && q.top >= r.bottom - 1));
  };

  for (const box of main.querySelectorAll('*')) {
    const cs = getComputedStyle(box);
    if (!/grid|flex/.test(cs.display) || (cs.display.includes('flex') && cs.flexDirection.startsWith('column')))
      continue;
    if (!visible(box)) continue;
    const kids = [...box.children].filter(visible).filter(k => !/absolute|sticky/.test(getComputedStyle(k).position));
    if (kids.length < 2 || tiled(box, kids)) continue;
    if (box.matches('.ui-row, .ui-table .tr, .cmp-cols')) continue;
    const rows = new Map();
    for (const k of kids) {
      const r = k.getBoundingClientRect(), t = Math.round(r.top / 4);
      if (!rows.has(t)) rows.set(t, []);
      rows.get(t).push(r);
    }
    for (const rs of rows.values()) {
      if (rs.length < 2) continue;
      const hs = rs.map(r => r.height), ws = rs.map(r => r.width);
      const hi = Math.max(...hs), lo = Math.min(...hs);
      if (hi - lo > 80 && lo < hi * .7 && Math.min(...ws) > 200 && Math.min(...ws) > Math.max(...ws) * .6)
        { add('hole', box, 'panels side by side are ' + Math.round(lo) + ' and ' + Math.round(hi) +
            'px tall: ' + Math.round(hi - lo) + 'px of empty space under the shorter'); break; }
    }
  }

  const boxed = (k) => { const c = getComputedStyle(k);
    return c.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(c.borderTopWidth) > 0; };
  for (const box of main.querySelectorAll('*')) {
    if (!visible(box) || !getComputedStyle(box).display.includes('grid')) continue;
    const kids = [...box.children].filter(visible);
    if (kids.length < 2 || kids.length > 8) continue;
    if (!box.matches('.ui-widgets') && !(kids.length >= 3 && kids.every(k => boxed(k) && k.getBoundingClientRect().width >= 200))) continue;
    if (box.matches('.cards, .recent') || kids.some(k => k.querySelector('img, .pic')) || tiled(box, kids)) continue;
    const rs = kids.map(k => k.getBoundingClientRect());
    const tops = [...new Set(rs.map(r => Math.round(r.top)))].sort((a, b) => a - b);
    if (tops.length < 2) continue;
    const cr = box.getBoundingClientRect();
    const lastRight = Math.max(...rs.filter(r => Math.round(r.top) === tops[tops.length - 1]).map(r => r.right));
    if (cr.right - lastRight > cr.width * .2)
      add('hole', box, 'its last row of tiles stops ' + Math.round(cr.right - lastRight) + 'px short of the end');
  }

  const drawnAt = (x, y, up, row) => {
    const el = document.elementFromPoint(x, y);
    if (!el || !up.contains(el) || row.contains(el)) return !el || !up.contains(el);
    if (el === up) return false;
    const inR = (q) => x >= q.left && x <= q.right && y >= q.top && y <= q.bottom;
    const filled = (e) => { const c = getComputedStyle(e);
      return c.backgroundColor !== 'rgba(0, 0, 0, 0)' || c.backgroundImage !== 'none' ||
        parseFloat(c.borderTopWidth) > 0 || parseFloat(c.borderLeftWidth) > 0; };
    for (let e = el; e && e !== up; e = e.parentElement) if (filled(e) && inR(e.getBoundingClientRect())) return true;
    for (const e of el.querySelectorAll('img, svg, input, select, textarea, button, canvas, video, *'))
      if ((e.matches('img, svg, input, select, textarea, button, canvas, video') || filled(e)) &&
          [...e.getClientRects()].some(inR)) return true;
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      if (!t.textContent.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      if ([...rg.getClientRects()].some(inR)) return true;
    }
    return false;
  };
  const besideEmpty = (row) => {
    let rr = row.getBoundingClientRect(), up = row.parentElement;
    while (up && up !== document.body && up.getBoundingClientRect().width < rr.width * 1.18) up = up.parentElement;
    if (!up || up === document.body) return false;
    const sx = scrollX, sy = scrollY;
    if (rr.top < 0 || rr.bottom > innerHeight) { row.scrollIntoView({ block: 'center' }); rr = row.getBoundingClientRect(); }
    try {
    const ur = up.getBoundingClientRect(), ucs = getComputedStyle(up);
    const L = ur.left + parseFloat(ucs.paddingLeft), R = ur.right - parseFloat(ucs.paddingRight);
    const gaps = [[L, rr.left], [rr.right, R]].filter(([a, b]) => b - a >= (R - L) * .2);
    if (!gaps.length) return false;
    const ys = [.25, .5, .75].map(f => rr.top + rr.height * f).filter(y => y > 0 && y < innerHeight);
    return ys.length > 0 && gaps.every(([a, b]) => ys.every(y => [.2, .5, .8].every(f => !drawnAt(a + (b - a) * f, y, up, row))));
    } finally { scrollTo(sx, sy); }
  };
  const ctl = 'button, a.btn, .btn, details.dd, summary, select, [role=button]';
  for (const row of main.querySelectorAll('*')) {
    const cs = getComputedStyle(row);
    if (!(cs.display.includes('flex') && cs.flexWrap === 'wrap' && !cs.flexDirection.startsWith('column'))) continue;
    if (!visible(row)) continue;
    const kids = [...row.children].filter(visible);
    const isCtl = (k) => k.matches(ctl) || !!k.querySelector(':scope > ' + ctl) ||
      (k.matches('a[href], label') && (getComputedStyle(k).backgroundColor !== 'rgba(0, 0, 0, 0)' ||
        parseFloat(getComputedStyle(k).borderTopWidth) > 0));
    if (kids.length < 3 || !kids.every(isCtl)) continue;
    if (kids.every(k => /(^|[-_ ])(tags?|pills?)($|[-_ ])/.test(k.className))) continue;
    const by = [];
    for (const k of kids) {
      const q = k.getBoundingClientRect();
      const ln = by.find(l => { const p = l[0].getBoundingClientRect();
        return Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > Math.min(p.height, q.height) * .5; });
      if (ln) ln.push(k); else by.push([k]);
    }
    if (by.length < 2) continue;
    if (besideEmpty(row)) {
      add('stranded', kids[0], 'a wrapped row of controls in a column beside an empty one');
      continue;
    }
    const w = (ks) => ks.reduce((t, k) => t + k.getBoundingClientRect().width, 0);
    const rw = row.getBoundingClientRect().width;
    const lone = by.find(ks => ks.length === 1 && w(ks) < rw * .6);
    if (lone && by.some(ks => ks.length >= 2))
      add('stranded', lone[0], 'alone on a line of its own beside lines of ' +
        Math.max(...by.map(ks => ks.length)) + ' controls');
    else if (lone && by.every(ks => ks.length === 1))
      add('stranded', lone[0], 'one control a line, each at its own width, the rest of each line empty');
    else if (kids.every(k => k.matches('button, a.btn, .btn, .btn-plain'))) {
      by.sort((a, b) => a[0].getBoundingClientRect().top - b[0].getBoundingClientRect().top);
      const n0 = by[0].length;
      if (by.some((ks, i) => (i < by.length - 1 ? ks.length !== n0 : ks.length > n0)))
        add('uneven-lines', by[0][0], 'lines of ' + by.map(ks => ks.length).join(', ') + ' buttons');
      else {
        const gap = parseFloat(cs.columnGap) || 0;
        const ln = by.find(ks => ks.length > 1 && w(ks) + gap * (ks.length - 1) >= rw * .95 &&
          Math.max(...ks.map(k => k.getBoundingClientRect().width)) - Math.min(...ks.map(k => k.getBoundingClientRect().width)) > 4);
        if (ln) add('uneven-lines', ln[0], 'a filled line of buttons ' + ln.map(k => Math.round(k.getBoundingClientRect().width)).join('/') + ' px wide');
      }
    }
  }
  for (const host of document.querySelectorAll('body > .card, .mtgbox, [role=dialog]')) {
    const bad = visible(host) && boxButton(host, visible);
    if (bad) add('box-button', bad.el, bad.msg);
  }
  const strandRoots = [main, ...document.querySelectorAll('.mtgbox-scrim > .mtgbox')].filter(r => r && visible(r));
  for (const b of strandRoots.flatMap(r => [...r.querySelectorAll('button, a.btn, .btn, details.dd > summary, .segc, .ui-seg, .sizeseg')])) {
    if (b.parentElement && b.parentElement.closest('.segc, .ui-seg, .sizeseg')) continue;
    if (!visible(b) || b.closest('.menu, .ctxmenu, nav, table, .yrow, .ui-row, li, [hidden]')) continue;
    if (b.closest('.wdg .go, .ui-empty')) continue;
    if (b.matches('.gf-card')) continue;
    if (b.matches('.xtabs[role=tablist]')) continue;
    if (b.matches('.backcap, .ui-back, .back-link')) continue;
    const r = b.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    if (['absolute', 'fixed'].includes(getComputedStyle(b).position)) continue;
    const lab = b.previousElementSibling;
    if (lab && lab.matches('label, legend, .lbl, .ui-lbl, h2, h3, h4') && lab.getClientRects().length &&
        lab.getBoundingClientRect().bottom <= r.top + 2) continue;
    const formSave = b.matches('button[type=submit], button:not([type])') && b.form &&
        b.form.querySelector('input:not([type=hidden]), select, textarea');
    let cell = b, up = b.parentElement;
    while (up && up !== main && up.getBoundingClientRect().width < r.width * 1.18) { cell = up; up = up.parentElement; }
    if (cell !== b && [...cell.children].filter(visible).length > 1) continue;
    const pcs = getComputedStyle(b.parentElement.matches('form.inline') ? b.parentElement.parentElement : b.parentElement);
    if (pcs.columnCount !== 'auto' || pcs.columnWidth !== 'auto' || pcs.display.includes('grid')) continue;
    let box = b.parentElement;
    while (box && box !== main && box.getBoundingClientRect().width < r.width * 1.5) box = box.parentElement;
    if (!box) continue;
    const bcs = getComputedStyle(box), b0 = box.getBoundingClientRect();
    const br = { left: b0.left + parseFloat(bcs.paddingLeft), right: b0.right - parseFloat(bcs.paddingRight) };
    br.width = br.right - br.left;
    if (br.width < 20 * parseFloat(bcs.fontSize) / opts.text) continue;
    if (r.width > br.width * .6) continue;
    const atEnd = br.right - r.right <= 12, atStart = r.left - br.left <= 12;
    const atFoot = formSave && ![...b.form.querySelectorAll('input:not([type=hidden]), select, textarea')]
        .some((f) => visible(f) && f.getBoundingClientRect().top >= r.bottom - 2);
    const atHead = opts.app && formSave && !!b.closest('.form-save') && ![...b.form.querySelectorAll('input:not([type=hidden]), select, textarea')]
        .some((f) => visible(f) && f.getBoundingClientRect().bottom <= r.top + 2);
    if (formSave && atEnd && (atFoot || atHead)) continue;
    if (atEnd && b.closest('#catform > .acts')) continue;
    if (atEnd && b.closest('.fm-why, .fm-links.end')) continue;
    if (atEnd && b.matches('.toolbar.compact .controls > .viewbtn') && [...b.parentElement.children].filter(visible).length === 1) continue;
    if (atEnd) {
      const HOSTS = '.card, .mtgbox, [role=dialog], .sio-p';
      let host = b.closest(HOSTS);
      while (host && host.matches('.card') && host.parentElement.closest(HOSTS)) host = host.parentElement.closest(HOSTS);
      if (host && b.closest('.actions, .acts, .ui-actions') && ![...host.querySelectorAll('*')].some(e =>
          !b.parentElement.contains(e) && !e.contains(b) && !(e.closest('.mtgbox > .body') && !b.closest('.mtgbox > .body')) && visible(e) && e.textContent.trim() &&
          e.getBoundingClientRect().top >= r.bottom - 1)) continue;
    }
    const mid = Math.abs((r.left + r.right) / 2 - (br.left + br.right) / 2) <= 12;
    const gfc = b.closest('.gf-c');
    if (mid || (gfc && (() => { const q = gfc.getBoundingClientRect(); return Math.abs((r.left + r.right) / 2 - (q.left + q.right) / 2) <= 2; })())) continue;
    const band = (e) => { const q = e.getBoundingClientRect();
      return q.width > 1 && q.height > 1 && Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > Math.min(q.height, r.height) * .5 &&
        (q.right <= r.left + 1 || q.left >= r.right - 1); };
    const near = [...box.querySelectorAll('*')].some(e => e !== b && !b.contains(e) && !e.contains(b) &&
      (!e.children.length || e.matches('button, a, label, select, input, img, svg, h1, h2, h3') ||
        [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) &&
      (e instanceof SVGElement || visible(e) || (e.closest('[aria-hidden=true]') && !e.closest('[hidden],.sr-only') &&
        getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none')) && band(e));
    const inText = !near && [...b.parentElement.childNodes].some(n => n.nodeType === 3 && n.textContent.trim() &&
      (() => { const rg = document.createRange(); rg.selectNodeContents(n);
        return [...rg.getClientRects()].some(q => q.width > 1 && Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > Math.min(q.height, r.height) * .5); })());
    const ownLab = b.previousElementSibling
      || (b.parentElement && [...b.parentElement.children].filter(visible).length === 1 ? b.parentElement.previousElementSibling : null);
    if (atStart && ownLab && visible(ownLab) && ownLab.matches('.lbl, label') && (() => {
      const q = ownLab.getBoundingClientRect();
      return Math.abs(q.left - r.left) <= 12 && r.top >= q.bottom - 1 &&
        r.top - q.bottom < Math.max(16, parseFloat(getComputedStyle(ownLab).fontSize)); })()) continue;
    if (!near && !inText) add('stranded', b, atEnd ? 'alone at the far side of a line of its own'
      : 'alone at the start of a line of its own, the rest of the line empty');
  }
  const fieldCtl = 'select, input:not([type=hidden]):not([type=checkbox]):not([type=radio]), .msel-btn, .sizeseg, .segc, .ui-seg';
  const seenUnit = new Set();
  for (const c of main.querySelectorAll(fieldCtl)) {
    if (!visible(c) || c.closest('.menu, .ctxmenu, nav, table, .ui-table, .yrow, [hidden], dialog, [role=dialog], .spanel, .sheet')) continue;
    if (c.parentElement && c.parentElement.closest('.sizeseg, .segc, .ui-seg')) continue;
    const unit = c.closest('.field') || (c.previousElementSibling && c.previousElementSibling.matches('label, .lbl, .ui-lbl') ? c.parentElement : null);
    if (!unit || seenUnit.has(unit) || !unit.querySelector('label, .lbl, .ui-lbl, legend')) continue;
    seenUnit.add(unit);
    if (['absolute', 'fixed', 'sticky'].includes(getComputedStyle(unit).position)) continue;
    let item = unit, row = unit.parentElement;
    while (row && row !== main && [...row.children].filter(visible).length < 2) { item = row; row = row.parentElement; }
    if (!row || row === main) continue;
    const rcs = getComputedStyle(row);
    const sideBySide = (rcs.display.includes('flex') && !rcs.flexDirection.startsWith('column')) ||
      (rcs.display.includes('grid') && rcs.gridTemplateColumns.split(' ').filter(x => parseFloat(x) > 0).length > 1);
    if (!sideBySide) continue;
    const ir = item.getBoundingClientRect();
    const beside = [...row.children].some(k => k !== item && visible(k) && (() => { const q = k.getBoundingClientRect();
      return q.width > 1 && Math.min(q.bottom, ir.bottom) - Math.max(q.top, ir.top) > Math.min(q.height, ir.height) * .5; })());
    if (beside) continue;
    let L = Infinity, R = -Infinity;
    for (const k of unit.children) {
      const kcs = getComputedStyle(k);
      if (kcs.display === 'none' || kcs.visibility === 'hidden' || k.matches('.sr-only') || !k.getClientRects().length) continue;
      const q = (k.matches('label, .lbl, .ui-lbl') && !k.querySelector(fieldCtl)) ? (() => { const rg = document.createRange(); rg.selectNodeContents(k); return rg.getBoundingClientRect(); })() : k.getBoundingClientRect();
      if (q.width < 1) continue;
      L = Math.min(L, q.left); R = Math.max(R, q.right);
    }
    if (!(R > L)) continue;
    const r0 = row.getBoundingClientRect();
    const rl = r0.left + parseFloat(rcs.paddingLeft) + parseFloat(rcs.borderLeftWidth);
    const rr = r0.right - parseFloat(rcs.paddingRight) - parseFloat(rcs.borderRightWidth);
    if (rr - rl < 20 * parseFloat(rcs.fontSize) / opts.text) continue;
    const gapL = L - rl, gapR = rr - R;
    if (gapL <= 12 && gapR <= 12) continue;
    if (Math.abs(gapL - gapR) <= 12) continue;
    if (rcs.display.includes('grid') && row.parentElement && [...row.parentElement.children].some(s => s !== row &&
        s.tagName === row.tagName && getComputedStyle(s).gridTemplateColumns === rcs.gridTemplateColumns &&
        [...s.children].some(k => visible(k) && (() => { const q = k.getBoundingClientRect();
          return q.width > 1 && q.left >= R - 1 && q.right <= rr + 1; })()))) continue;
    add('stranded', c, 'a labelled field alone on its line, ' + Math.round((gapL + gapR) / (rr - rl) * 100) + '% of the line empty beside it');
  }
  for (const bar of main.querySelectorAll('.rbar')) {
    if (!visible(bar)) continue;
    const kids = [...bar.children].filter(k => visible(k) && k.getBoundingClientRect().width > 1);
    if (kids.length < 2) continue;
    const rs = kids.map(k => k.getBoundingClientRect());
    const low = rs.reduce((a, q) => (q.top > a.top ? q : a));
    const same = (q) => Math.min(q.bottom, low.bottom) - Math.max(q.top, low.top) > Math.min(q.height, low.height) * .5;
    const onLast = kids.filter((k, i) => same(rs[i]));
    if (onLast.length === kids.length) continue;
    const bw = bar.getBoundingClientRect().width;
    const used = onLast.reduce((t, k) => t + k.getBoundingClientRect().width, 0);
    if (used < bw * .6) add('stranded', onLast[0], 'a line of the bar holding ' + onLast.length + ' control(s), ' + Math.round(100 - used / bw * 100) + '% of it empty');
  }
  const field = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, .msel-btn';
  for (const row of main.querySelectorAll('*')) {
    const cs = getComputedStyle(row);
    if (!(cs.display.includes('flex') && cs.flexWrap === 'wrap' && !cs.flexDirection.startsWith('column'))) continue;
    if (!visible(row)) continue;
    const kids = [...row.children].filter(visible);
    if (kids.length < 3 || !kids.every(k => k.querySelector(field) || k.querySelector('label, legend'))) continue;
    const tops = kids.map(k => Math.round(k.getBoundingClientRect().top));
    const lines = [...new Set(tops)].sort((a, b) => a - b);
    if (lines.length < 2) continue;
    const by = lines.map(t => kids.filter((k, i) => tops[i] === t));
    const last = by[by.length - 1], prev = by[by.length - 2];
    const rw = row.getBoundingClientRect().width;
    if (last.length === 1 && prev.length >= 2 && last[0].getBoundingClientRect().width > rw * .9)
      add('stranded', last[0], 'a field alone on its line, stretched across it, under a line of ' + prev.length);
  }

  const blue = (c) => { const v = rgb(c); return v && v[2] > v[0] + 40 && v[2] > v[1] + 15; };
  let nBlue = 0, firstBlue = null;
  for (const a of document.querySelectorAll('main a[href], .sheet a[href], .menu a[href], main .cardlink')) {
    if (!visible(a)) continue;
    if (blue(getComputedStyle(a).color)) { nBlue++; firstBlue = firstBlue || a; }
  }
  if (nBlue) add('link-blue', firstBlue, nBlue + ' link(s) drawn in blue');

  const seenC = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n, checked = 0;
  while ((n = walker.nextNode()) && checked < 4000) {
    if (!n.nodeValue.trim()) continue;
    const el = n.parentElement;
    if (!el || !visible(el) || el.closest('svg,script,style,noscript,.img-fallback')) continue;
    if (el.closest('button:disabled,[aria-disabled=true],input:disabled')) continue;
    checked++;
    const cs = getComputedStyle(el);
    const fg = rgb(cs.color); if (!fg || (fg.length > 3 && fg[3] < .99 && fg[3] === 0)) continue;
    const bg = behind(el); if (!bg) continue;
    const er = el.getBoundingClientRect();
    const stack = document.elementsFromPoint(er.left + Math.min(er.width / 2, 8), er.top + er.height / 2);
    if (stack.some(x => x.tagName === 'IMG' || x.tagName === 'VIDEO' || x.tagName === 'CANVAS')) continue;
    let f = fg.slice(0, 3);
    if (fg.length > 3) f = [0, 1, 2].map(k => fg[k] * fg[3] + bg[k] * (1 - fg[3]));
    const px = parseFloat(cs.fontSize) / opts.text, bold = parseInt(cs.fontWeight) >= 700;
    const need = (px >= 24 || (bold && px >= 18.66)) ? 3 : 4.5;
    const c = ratio(f, bg);
    if (c < need - .05) {
      const key = name(el).split(' "')[0] + Math.round(c * 10);
      if (!seenC.has(key)) { seenC.add(key);
        add('contrast', el, c.toFixed(2) + ':1 (needs ' + need + ':1), ' + cs.color + ' on rgb(' +
          bg.map(Math.round).join(', ') + ')'); }
    }
  }

  for (const el of document.querySelectorAll('button, select, input[type=button], input[type=submit]')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    if (/^rgb\(2(39|40), 2(39|40), 2(39|40)\)$/.test(cs.backgroundColor) || /outset/.test(cs.borderStyle))
      add('unstyled', el, 'drawn in the browser\'s own style (' + cs.backgroundColor + ')');
  }
  for (const el of document.querySelectorAll('.cardview.open')) {
    if (!visible(el)) continue;
    if (getComputedStyle(el).position !== 'fixed')
      add('unstyled', el, 'an opened card viewer drawn without its styles, in the page instead of over it');
  }

  const whole = document.body.innerText;
  let text = whole;
  for (const sel of document.querySelectorAll('select')) if (!sel.multiple && sel.size < 2 && sel.innerText.trim()) text = text.replace(sel.innerText, [...sel.selectedOptions].map(o => o.text).join(' '));
  const raws = [
    [/\b(undefined|NaN)\b/, 'a program value'], [/\[object \w+\]/, 'a program value'],
    [/(^|[\s:(])(null|None)([\s).,]|$)/m, 'an empty value'],
    [/\b\d{4}-\d\d-\d\dT\d\d:\d\d/, 'an ISO timestamp'],
    [/[$€£]\d[\d,]*\.\d(?!\d)/, 'a price with one decimal'],
    [/\b\d+\.\d{4,}\b/, 'a number with four or more decimals'],
  ];
  for (const [re, what] of raws) { const from = what === 'an empty value' ? text : whole, m = from.match(re);
    if (m) add('raw-value', null, what + ' shown: "' + from.substr(Math.max(0, m.index - 20), 60).replace(/\s+/g, ' ') + '"'); }
  const wEnv = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = wEnv.nextNode(); t; t = wEnv.nextNode()) {
    const envm = t.nodeValue.match(/\bMTG_[A-Z0-9_]{3,}\b/);
    if (envm && t.parentElement && visible(t.parentElement) && !t.parentElement.closest('code, script, style')) {
      add('raw-value', t.parentElement, 'a setting name shown: "' + envm[0] + '"'); break; }
  }
  const unk = [...document.querySelectorAll('main *, .banner *')].filter(e => visible(e) &&
    !e.children.length && /^unknown$/i.test(e.textContent.trim()));
  if (unk.length > 1) add('raw-value', unk[0], '"unknown" shown ' + unk.length + ' times');
  for (const e of document.querySelectorAll('body [hidden]')) {
    if (e.closest('template, [hidden] [hidden]')) continue;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden') {
      add('raw-value', e, 'marked hidden but drawn'); break; }
  }
  const pl = text.match(/(?<![\d.,])1 (cards|decks|proposals|changes|items|games|members|copies|printings|lists|days|hours|minutes|results|reports|rows)\b/);
  if (pl) add('plural', null, '"' + pl[0] + '"');

  {
    const seenT = new Set();
    for (const el of document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [role=tab]')) {
      if (!visible(el) || el.matches('a.skip')) continue;
      if (el.matches('a') && el.closest('p, li') && !el.matches('.btn, [class*=row]') &&
          (el.closest('p, li').innerText.trim().length > el.innerText.trim().length + 12 ||
            /[a-z]{2}\s*$/i.test((el.previousSibling || {}).nodeValue || '') && /^\s*[.,;:)]/.test((el.nextSibling || {}).nodeValue || ''))) continue;
      let hit = el;
      if (el.matches('input[type=checkbox], input[type=radio], input[type=file]')) {
        const lab = el.closest('label') || (el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]'));
        if (lab) hit = lab;
      }
      const r = hit.getBoundingClientRect();
      let w = r.width, h = r.height;
      const af = getComputedStyle(hit, '::after');
      if (af.content !== 'none' && af.position === 'absolute') {
        const t = parseFloat(af.top), b = parseFloat(af.bottom), l = parseFloat(af.left), rr = parseFloat(af.right);
        h = Math.max(h, r.height - (isNaN(t) ? 0 : t) - (isNaN(b) ? 0 : b));
        w = Math.max(w, r.width - (isNaN(l) ? 0 : l) - (isNaN(rr) ? 0 : rr));
      }
      if (w < 43.5 || h < 43.5) { const k = name(el).split(' "')[0];
        if (!seenT.has(k)) { seenT.add(k); add('target', el, Math.round(w) + 'x' + Math.round(h) + 'px'); } }
    }
  }

  const seenP = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || el.children.length > 2 || el.closest('svg')) continue;
    const txt = (el.innerText || '').trim();
    if (!txt || txt.includes('\n')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'inline' || cs.display === 'contents' || cs.clipPath !== 'none') continue;
    const r = el.getBoundingClientRect();
    const named = /(^|[-_ ])(chip|pill|badge|tag)s?($|[-_ ])/i.test(el.className && el.className.baseVal === undefined ? el.className : '');
    const round = parseFloat(cs.borderTopLeftRadius) >= r.height / 4 && parseFloat(cs.borderTopLeftRadius) >= 6;
    const painted = cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(cs.borderTopWidth) > 0;
    if (!(painted && (named || round))) continue;
    const rg = document.createRange(); rg.selectNodeContents(el);
    const lines = [...rg.getClientRects()].filter(x => x.width > 0 && x.height > 0);
    if (!lines.length) continue;
    const top = Math.min(...lines.map(x => x.top)), bottom = Math.max(...lines.map(x => x.bottom));
    if (bottom - top > lines[0].height * 1.5) continue;
    const innerTop = r.top + parseFloat(cs.borderTopWidth) + parseFloat(cs.paddingTop);
    const innerBottom = r.bottom - parseFloat(cs.borderBottomWidth) - parseFloat(cs.paddingBottom);
    const above = top - innerTop, below = innerBottom - bottom;
    const control = !!el.closest('a, button, summary, label, [role=button], [role=tab], input, select');
    const k = name(el).split(' "')[0];
    if (seenP.has(k)) continue;
    if (Math.abs(above - below) > 8) {
      seenP.add(k); add('tall-chip', el, 'its words sit ' + Math.round(above) + 'px from the top and ' + Math.round(below) + 'px from the bottom');
    } else if (!control && r.height > (bottom - top) * 1.9 + 4) {
      seenP.add(k); add('tall-chip', el, Math.round(r.height) + 'px tall for a ' + Math.round(bottom - top) + 'px line of words');
    }
  }

  const seenX = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || el.matches('img, svg, canvas, video, picture, iframe, textarea, select, input, option')) continue;
    const cs = getComputedStyle(el);
    const oy = cs.overflowY;
    if (!/(hidden|clip|auto|scroll)/.test(oy)) continue;
    if (el.scrollHeight - el.clientHeight <= 2 || el.clientHeight === 0) continue;
    if (cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none' && cs.webkitLineClamp) continue;
    if (el.closest('.sr-only') || el === document.body || el === document.documentElement) continue;
    if (el.clientHeight <= 2 || el.clientWidth <= 2 || (cs.clip !== 'auto' && cs.position === 'absolute')) continue;
    if (!(el.innerText || '').trim()) continue;
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
    const k = name(el).split(' "')[0];
    if (seenX.has(k)) continue;
    if (/(hidden|clip)/.test(oy)) {
      if (el.scrollHeight - el.clientHeight <= Math.max(4, lh * 0.5)) continue;
      const edge = el.getBoundingClientRect().top + el.clientTop + el.clientHeight;
      const wT = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let cut = null;
      for (let t = wT.nextNode(); t && !cut; t = wT.nextNode()) {
        if (!t.nodeValue.trim() || !t.parentElement || !visible(t.parentElement)) continue;
        let inner = false;
        for (let q = t.parentElement; q && q !== el; q = q.parentElement)
          if (/(auto|scroll)/.test(getComputedStyle(q).overflowY)) { inner = true; break; }
        if (inner) continue;
        const rg = document.createRange(); rg.selectNodeContents(t);
        for (const q of rg.getClientRects()) if (q.height > 0 && q.top < edge - 2 && q.bottom > edge + 2) { cut = t; break; }
      }
      if (cut) { seenX.add(k); add('clipped', el, 'cuts "' + cut.nodeValue.trim().slice(0, 24) + '" at its bottom edge (shows ' + el.clientHeight + ' of its ' + el.scrollHeight + 'px)'); }
    } else if (el.clientHeight < lh * 3 + 8) {
      seenX.add(k); add('clipped', el, 'a scroller squeezed to ' + el.clientHeight + 'px for ' + el.scrollHeight + 'px of content');
    }
  }

  const cc = /card(?!s\b)|number|cvc|cvv|csc|expir|credit|(?<![a-z])cc(?![a-z])/i;
  for (const el of document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio])')) {
    const hints = [el.name, el.id, el.placeholder, el.getAttribute('aria-label'),
      el.labels && el.labels[0] && el.labels[0].innerText].filter(Boolean).join(' ');
    const ac = (el.getAttribute('autocomplete') || '').toLowerCase();
    if (cc.test(hints) && !/^(off|one-time-code)$/.test(ac))
      add('payment-autofill', el, 'looks like a payment field (' + hints.slice(0, 60) + ')');
    if (/^cc-/.test(ac)) add('payment-autofill', el, 'autocomplete=' + ac);
  }
  if (!document.querySelector('main.no-title')) {
    const h1s = [...document.querySelectorAll('main h1, .banner h1')].filter(visible);
    if (!h1s.length) add('no-h1', main, 'the page has no visible title (h1)');
    for (const h of h1s) {
      if (h.closest('.banner')) continue;
      const px = parseFloat(getComputedStyle(h).fontSize) / opts.text;
      if (Math.abs(px - 28) > 3.5) { add('h1-look', h, 'the title is ' + Math.round(px) + 'px at 100% text, not the standard 28px'); break; }
    }
  }

  const stackFault = (sg, parts) => {
    const rs = parts.map(k => k.getBoundingClientRect()), sr = sg.getBoundingClientRect();
    if (rs.some((r, i) => i && r.top < rs[i - 1].bottom - 1)) return 'a stacked switch with more than one part on a line';
    for (const [i, r] of rs.entries()) {
      if (r.left < sr.left - 1 || r.right > sr.right + 1 || r.top < sr.top - 1 || r.bottom > sr.bottom + 1) return 'part ' + (i + 1) + ' of a stacked switch reaches out of it';
      if (parts[i].scrollWidth > parts[i].clientWidth + 1) return 'part ' + (i + 1) + ' of a stacked switch is cut';
      if (r.left < -1 || r.right > vw + 1) return 'part ' + (i + 1) + ' of a stacked switch is off the screen';
      for (let a = sg.parentElement; a && a !== document.body; a = a.parentElement) {
        const cs = getComputedStyle(a), q = a.getBoundingClientRect();
        if (/(hidden|clip)/.test(cs.overflowY) && (r.bottom > q.bottom + 1 || r.top < q.top - 1) || /(hidden|clip)/.test(cs.overflowX) && (r.right > q.right + 1 || r.left < q.left - 1))
          return 'part ' + (i + 1) + ' of a stacked switch is cut off by ' + name(a).split(' "')[0];
      }
    }
    return '';
  };
  for (const sg of document.querySelectorAll('.hubseg, .ui-seg, .sizeseg, .segc, .budget, [role=tablist]')) {
    if (!visible(sg) || sg.closest('.menu, .ctxmenu') || inScroller(sg.firstElementChild || sg)) continue;
    const parts = [...sg.children].filter(visible);
    if (parts.length < 2) continue;
    const tops = new Set(parts.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size > 1) {
      const why = stacked(sg) ? stackFault(sg, parts) || lineHolds(sg) : parts.length + ' parts on ' + tops.size + ' lines';
      if (why) { add('seg-wrap', sg, why); continue; }
    }
    for (const k of parts) {
      const rs = [], tw = document.createTreeWalker(k, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode()) {
        if (!t.textContent.trim() || !visible(t.parentElement)) continue;
        const rg = document.createRange(); rg.selectNodeContents(t);
        for (const x of rg.getClientRects()) if (x.width > 1) rs.push(x);
      }
      rs.sort((a, b) => a.top - b.top);
      let lines = rs.length ? 1 : 0, low = rs.length ? rs[0].bottom : 0;
      for (const x of rs.slice(1)) {
        if (x.top >= low - 2) { lines++; low = x.bottom; } else low = Math.max(low, x.bottom);
      }
      if (lines > 1) { add('seg-wrap', k, 'a part\'s words on ' + lines + ' lines'); break; }
    }
  }

  for (const r of document.querySelectorAll('.yrow, .ui-row')) {
    if (!visible(r)) continue;
    const ch = r.querySelector(':scope .ch, :scope > summary > .ch'), lb = r.querySelector('.lbl');
    if (!ch || !lb || !visible(ch) || !visible(lb)) continue;
    const cr = ch.getBoundingClientRect(), lr = lb.getBoundingClientRect();
    if (cr.top >= lr.bottom - 2 && cr.left < lr.right) add('row-trail', r, 'its chevron sits under its title, not at its end');
  }

  const nav = document.querySelector('.topbar nav.site');
  if (nav && visible(nav)) {
    const ls = [...nav.children].filter(visible);
    const tops = new Set(ls.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size > 1) add('topbar-rows', nav, 'the top bar\'s links wrap onto ' + tops.size + ' rows');
  }

  if (opts.app) {
    const a = [...document.querySelectorAll('a[href*="for=android"], a[href$="/app"]')].find(visible);
    if (a) add('android-in-app', a, 'the app offers its own download');
  }

  const seenE = new Set();
  for (const el of document.body.querySelectorAll('*')) {
    if (el.children.length || !visible(el)) continue;
    const cs = getComputedStyle(el);
    const lineCut = cs.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1;
    const clampCut = cs.webkitLineClamp !== 'none' && el.scrollHeight > el.clientHeight + 1;
    if (!lineCut && !clampCut) continue;
    const full = (el.textContent || '').trim().replace(/\s+/g, ' ');
    if (!full) continue;
    const titled = el.closest('[title]');
    if (titled && el.closest('.msel-btn, select')) continue;
    const row = el.closest('li, tr, .row, .tile, .ui-card, .panel, a, .stack, section') || el.parentElement;
    const elsewhere = [...row.querySelectorAll('*')].some(o => o !== el && !o.contains(el) && !el.contains(o) && visible(o) &&
      !o.children.length && (o.textContent || '').trim().replace(/\s+/g, ' ') === full && o.scrollWidth <= o.clientWidth + 1);
    if (elsewhere) continue;
    const k = name(el).split(' "')[0];
    if (!seenE.has(k)) { seenE.add(k); add('cut-short', el, '"' + full.slice(0, 30) + '" cut to ' + Math.round(el.clientWidth) + 'px with its whole text shown nowhere in its row'); }
  }

  for (const b of main.querySelectorAll('button:disabled, .btn[aria-disabled=true]')) {
    if (!visible(b) || b.closest('form.guarded, .menu, .ctxmenu, dialog, .sheet')) continue;
    const why = b.getAttribute('aria-describedby');
    if (why && document.getElementById(why) && visible(document.getElementById(why))) continue;
    add('disabled-no-reason', b, 'disabled with no reason shown beside it');
    break;
  }

  function textLines(el) {
    const rs = [];
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      if (!t.textContent.trim() || !visible(t.parentElement)) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      rs.push(...[...rg.getClientRects()].filter(x => x.width > 1 && x.height > 1));
    }
    rs.sort((a, b) => a.top - b.top);
    let n = rs.length ? 1 : 0, low = rs.length ? rs[0].bottom : 0;
    for (const x of rs.slice(1)) {
      if (x.top >= low - x.height * .5) { n++; low = x.bottom; } else low = Math.max(low, x.bottom);
    }
    return n;
  }
  const textWidth = (el) => {
    let w = 0;
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const rg = document.createRange(); rg.selectNodeContents(t);
      for (const x of rg.getClientRects()) w += x.width;
    }
    return w;
  };
  const shownIcon = (el) => { const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const wordsRect = (el) => {
    const rs = [];
    for (const t of el.childNodes) {
      if (t.nodeType === 3 && t.textContent.trim()) { const rg = document.createRange(); rg.selectNodeContents(t); rs.push(...rg.getClientRects()); }
      else if (t.nodeType === 1 && t.tagName !== 'svg' && t.tagName !== 'SVG' && visible(t) && t.innerText && t.innerText.trim()) rs.push(t.getBoundingClientRect());
    }
    return rs.filter(x => x.width > 1);
  };

  for (const a of main.querySelectorAll('.ui-table .act > a.btn, .ui-table .act > button.btn')) {
    const w = a.querySelector('.sm-hide');
    if (!visible(a) || !w || visible(w) || !a.querySelector('.chev, svg')) continue;
    const cs = getComputedStyle(a), bw = parseFloat(cs.borderTopWidth);
    const fill = rgb(cs.backgroundColor), line = rgb(cs.borderTopColor);
    const painted = (fill && fill.length > 3 ? fill[3] > .05 : fill && cs.backgroundColor !== 'transparent') || (bw > 0 && line && (line.length < 4 || line[3] > .05));
    if (painted) { add('chevron-box', a, 'a bare chevron drawn in a button box'); break; }
  }

  for (const f of main.querySelectorAll('input[readonly], textarea[readonly]')) {
    if (!visible(f) || f.type === 'hidden') continue;
    const oneLine = f.tagName === 'INPUT' || f.rows === 1 || f.classList.contains('fit');
    if (oneLine && (f.scrollWidth > f.clientWidth + 1 || (f.tagName === 'TEXTAREA' && f.scrollHeight > f.clientHeight + 2)))
      add('copy-cut', f, 'its value runs past its box (' + f.scrollWidth + ' > ' + f.clientWidth + ' px)');
  }

  for (const g of main.querySelectorAll('ul, ol, div')) {
    const cs = getComputedStyle(g);
    if (cs.display !== 'grid' || !visible(g)) continue;
    const kids = [...g.children].filter(visible);
    if (kids.some(k => k.matches('.deck'))) continue;
    const cols = cs.gridTemplateColumns.split(' ').filter(x => /px$/.test(x) && parseFloat(x) > 0).length;
    if (!kids.length || cols <= kids.length) continue;
    const top = kids[0].getBoundingClientRect().top;
    if (kids.some(k => Math.abs(k.getBoundingClientRect().top - top) > 2)) continue;
    const clamped = kids.flatMap(k => [...k.querySelectorAll('*')]).find(e =>
      visible(e) && !e.children.length && getComputedStyle(e).webkitLineClamp !== 'none' && e.scrollHeight > e.clientHeight + 1);
    if (clamped) add('squeezed', clamped, 'cut while ' + (cols - kids.length) + ' empty column(s) sit beside it');
  }
  const meas = document.createElement('span');
  meas.style.cssText = 'position:absolute;visibility:hidden;white-space:pre;left:-9999px;top:0';
  document.body.appendChild(meas);
  const boxes = 'main, dialog[open], .mtgbox, .dx-box, [role=dialog]';
  for (const sl of document.querySelectorAll(':is(' + boxes + ') :is(select, .msel-btn, input[type=text], input:not([type]), input[type=search])')) {
    if (!visible(sl) || sl.multiple || (sl.tagName === 'SELECT' && sl.selectedIndex < 0)) continue;
    const cs = getComputedStyle(sl);
    const shown = sl.tagName === 'SELECT' ? sl.options[sl.selectedIndex].text
      : (sl.tagName === 'BUTTON' ? sl.textContent.trim() : (sl.value || sl.placeholder || ''));
    if (!shown.trim()) continue;
    meas.style.font = cs.font; meas.textContent = shown;
    const room = sl.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const want = meas.getBoundingClientRect().width, ch = parseFloat(cs.fontSize) * .55;
    if (want > room + 1 && room < ch * 6) add('squeezed', sl, 'shows ' + Math.max(0, Math.floor(room / ch)) + ' letters of "' + meas.textContent.slice(0, 20) + '"');
  }

  for (const f of document.querySelectorAll('input[placeholder], textarea.oneline[placeholder]')) {
    if (!visible(f) || f.value || !f.placeholder.trim()) continue;
    const cs = getComputedStyle(f), ps = getComputedStyle(f, '::placeholder');
    meas.style.font = ps.font || cs.font; meas.textContent = f.placeholder;
    const room = f.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const want = meas.getBoundingClientRect().width;
    if (want > room + 3) add('cut-placeholder', f, 'shows ' + Math.round(room) + ' of ' + Math.round(want) + 'px of "' + f.placeholder.slice(0, 40) + '"');
  }

  {
    const bs = [...document.querySelectorAll('body > .card :is(button, a.link)')].filter(b => visible(b) && b.textContent.trim() &&
      !b.closest('.chips, .sugg, .tile, .picbtn, .menu, .ctxmenu, .tabbar, .curve, .row.group, [role=tablist]') && !b.matches('.bx, .kebab, .tile, .picbtn, .row, [role=tab], .backcap, .disc, .tlink, .ui-cap'));
    const size = (b) => parseFloat(getComputedStyle(b).fontSize);
    const top = Math.max(0, ...bs.map(size));
    for (const b of bs) {
      const cs = getComputedStyle(b);
      if (parseInt(cs.fontWeight, 10) < 700) add('btn-weight', b, 'weight ' + cs.fontWeight + ', not 700');
      else if (size(b) < top - 0.5) add('btn-weight', b, Math.round(size(b)) + 'px beside ' + Math.round(top) + 'px buttons');
    }
  }

  for (const cl of document.querySelectorAll('.copyline')) {
    const box = cl.querySelector(':scope > :is(.copyval, input, textarea)'), btn = cl.querySelector(':scope > .btn');
    if (!box || !btn || !visible(box) || !visible(btn)) continue;
    const a = box.getBoundingClientRect(), b = btn.getBoundingClientRect();
    if (Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) < 4) continue;
    const wide = (() => { const old = box.style.cssText; box.style.cssText += ';flex:none;max-width:none;width:max-content;white-space:nowrap';
      const w = box.getBoundingClientRect().width; box.style.cssText = old; return w; })();
    if (box.matches('.copyval') && textLines(box) > 1 && wide > cl.clientWidth + 1) add('copy-beside', btn, 'Copy beside a value on ' + textLines(box) + ' lines');
    else if (Math.abs(a.height - b.height) > 2) add('copy-beside', btn, 'Copy ' + Math.round(b.height) + 'px tall beside a ' + Math.round(a.height) + 'px box');
  }

  for (const sc of document.querySelectorAll('body *')) {
    if (sc.scrollLeft < 1 || sc.scrollWidth <= sc.clientWidth + 1 || !visible(sc)) continue;
    if (!/(auto|scroll)/.test(getComputedStyle(sc).overflowX) || getComputedStyle(sc).direction === 'rtl') continue;
    const cur = sc.querySelector('[aria-current=page], [aria-current=true], [aria-selected=true], [aria-pressed=true], .on');
    if (cur) { const q = cur.getBoundingClientRect(), r = sc.getBoundingClientRect(); if (q.left >= r.left - 1 && q.right <= r.right + 1) continue; }
    add('opens-scrolled', sc, 'opens ' + Math.round(sc.scrollLeft) + 'px scrolled sideways');
  }

  for (const sc of document.querySelectorAll('body *')) {
    if (sc.scrollWidth <= sc.clientWidth + 1 || !visible(sc) || !/(auto|scroll)/.test(getComputedStyle(sc).overflowX)) continue;
    if (sc.matches('textarea, input, pre, code, table, .tablewrap, .tbl') || sc.closest('pre, code')) continue;
    if (sc.scrollLeft + sc.clientWidth >= sc.scrollWidth - 1) continue;
    let faded = false;
    for (let a = sc, i = 0; a && i < 3 && !faded; a = a.parentElement, i++) {
      const cs = getComputedStyle(a);
      if ((cs.maskImage && cs.maskImage !== 'none') || (cs.webkitMaskImage && cs.webkitMaskImage !== 'none')) faded = true;
      for (const pe of ['::before', '::after']) { const p = getComputedStyle(a, pe); if (p.content !== 'none' && /gradient/.test(p.backgroundImage)) faded = true; }
    }
    if (!faded) add('strip-cut', sc, (sc.scrollWidth - sc.clientWidth - Math.round(sc.scrollLeft)) + 'px out of sight at the end, cut flat');
  }

  for (const t of document.querySelectorAll('.pill, .ui-tag, .badge')) {
    if (!visible(t)) continue;
    const cs = getComputedStyle(t);
    if ((parseFloat(cs.borderTopWidth) > 0 && cs.borderTopStyle !== 'none') || /inset/.test(cs.boxShadow)) continue;
    const fill = cs.backgroundColor;
    if (!fill || /rgba\([^)]*,\s*0\)$/.test(fill) || fill === 'transparent') continue;
    let a = t.parentElement, under = null;
    for (; a; a = a.parentElement) { const b = getComputedStyle(a).backgroundColor; if (b && b !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(b)) { under = b; break; } }
    if (under === fill) add('flat-tag', t, 'its fill ' + fill + ' is the colour under it: "' + t.textContent.trim().slice(0, 30) + '"');
  }

  for (const b of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(b);
    if (!/^inset\(.*round/.test(cs.clipPath) || !(parseFloat(cs.borderTopWidth) > 0) || cs.borderTopStyle === 'none' || !visible(b)) continue;
    add('clip-edge', b, 'its edge is clipped by ' + cs.clipPath);
  }

  for (const cv of document.querySelectorAll('.curve')) {
    if (!visible(cv)) continue;
    const ls = [...cv.querySelectorAll(':scope > span > i')].filter(visible).map(i => { const rg = document.createRange(); rg.selectNodeContents(i); return rg.getBoundingClientRect(); });
    for (let i = 1; i < ls.length; i++) if (ls[i].left - ls[i - 1].right < 8 - 0.5) { add('label-gap', cv, 'labels ' + (i - 1) + ' and ' + i + ' ' + Math.round(ls[i].left - ls[i - 1].right) + 'px apart'); break; }
  }

  for (const b of main.querySelectorAll('button, .btn, summary.btn')) {
    if (!visible(b)) continue;
    const ic = [...b.children].find(k => k.tagName.toLowerCase() === 'svg' && shownIcon(k));
    if (!ic) continue;
    const ws = wordsRect(b);
    if (!ws.length) continue;
    const ir = ic.getBoundingClientRect();
    const w = ws.find(x => x.top < ir.bottom && x.bottom > ir.top);
    if (!w) continue;
    const gap = w.left >= ir.right ? w.left - ir.right : (ir.left >= w.right ? ir.left - w.right : -1);
    if (gap < 3.5) { add('icon-touch', b, 'its icon sits ' + gap.toFixed(1) + ' px from its words'); break; }
  }

  for (const ic of main.querySelectorAll('svg')) {
    if (getComputedStyle(ic).position !== 'absolute' || !shownIcon(ic) || ic.closest('[hidden]')) continue;
    const f = ic.parentElement && ic.parentElement.querySelector(':scope > .msel-btn, :scope > select:not(.msel-native), :scope > input:not([type=hidden]):not([type=checkbox]):not([type=radio])');
    if (!f || !visible(f)) continue;
    const ir = ic.getBoundingClientRect(), fr = f.getBoundingClientRect(), fcs = getComputedStyle(f);
    if (ir.left < fr.left || ir.right > fr.right || ir.top > fr.bottom || ir.bottom < fr.top) continue;
    const start = fr.left + parseFloat(fcs.borderLeftWidth) + parseFloat(fcs.paddingLeft);
    if (start - ir.right < 3.5) { add('icon-touch', f, 'its icon sits ' + (start - ir.right).toFixed(1) + ' px from its words'); break; }
  }

  for (const el of document.querySelectorAll('body *')) {
    const pos = getComputedStyle(el).position;
    if (!visible(el)) continue;
    let room = 0;
    if (pos === 'sticky') {
      let sc = el.parentElement;
      while (sc && sc !== document.body) { const o = getComputedStyle(sc).overflowY; if (/(auto|scroll)/.test(o)) break; sc = sc.parentElement; }
      if (!sc || sc === document.body || sc === document.documentElement) continue;
      if (sc.scrollHeight <= sc.clientHeight + 1) continue;
      room = sc.clientHeight;
    } else if (pos === 'fixed' && el.matches('main .choice')) room = window.innerHeight;
    else continue;
    const h = el.getBoundingClientRect().height;
    if (h > room / 3 + 1) add('pinned-box', el, 'pinned over ' + Math.round(h / room * 100) + '% of ' + (pos === 'fixed' ? 'the window' : 'its panel'));
  }

  const CAPS = '.ui-cap, .fold-btn, .disc';
  for (const b of document.querySelectorAll(':is(a.btn, a.btn-plain, a.btn-primary, button, [role=button], ' + CAPS + ')')) {
    if (!visible(b) || b.closest('.ui-table, .tile, .c, .menu, .ctxmenu, .tabbar, header.topbar, .msel, nav')) continue;
    if (b.querySelector(':scope > .ph')) continue;
    if (!/[\p{L}]{2}/u.test(b.textContent) || b.matches('.msel-btn, .kebab, .x, .close, summary:not(:is(' + CAPS + ')), li, .cardlink, .bn-open, .nmb, .ui-row, .yrow')) continue;
    if (textLines(b) < 2) continue;
    const keep = [b, ...b.children].map(e => e.getAttribute('style'));
    for (const e of [b, ...b.children]) e.style.setProperty('white-space', 'nowrap', 'important');
    Object.assign(b.style, {maxWidth: 'none', width: 'max-content', minWidth: '0', flex: 'none'});
    const need = Math.ceil(b.getBoundingClientRect().width);
    [b, ...b.children].forEach((e, i) => { if (keep[i] === null) e.removeAttribute('style'); else e.setAttribute('style', keep[i]); });
    let par = b.parentElement;
    while (par && /^(inline|contents)/.test(getComputedStyle(par).display)) par = par.parentElement;
    const pcs = getComputedStyle(par);
    const room = par.clientWidth - parseFloat(pcs.paddingLeft) - parseFloat(pcs.paddingRight);
    if (need + 1 < room) add('two-line-btn', b, 'words on two lines though it fits its column whole (' + need + ' <= ' + Math.round(room) + ' px)');
  }

  for (const r of main.querySelectorAll('.ui-widgets, .panel.stats .tiles')) {
    const ks = [...r.children].filter(visible);
    if (ks.length < 3 || tiled(r, ks)) continue;
    const rows = [];
    for (const k of ks) { const t = Math.round(k.getBoundingClientRect().top); const ln = rows.find(x => Math.abs(x.t - t) < 4); if (ln) ln.n++; else rows.push({t, n: 1}); }
    if (rows.length > 1 && rows[rows.length - 1].n === 1 && rows[rows.length - 2].n >= 3) add('lone-tile', ks[ks.length - 1], 'one tile alone under ' + rows[rows.length - 2].n);
  }

  for (const bd of main.querySelectorAll('*')) {
    const cs = getComputedStyle(bd);
    if (cs.position !== 'absolute' || !visible(bd) || !bd.innerText || !bd.innerText.trim()) continue;
    const br = bd.getBoundingClientRect();
    if (br.width > 120 || br.height > 120) continue;
    const box = bd.parentElement;
    const walker = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    let hit = null;
    for (let t = walker.nextNode(); t && !hit; t = walker.nextNode()) {
      if (bd.contains(t) || !t.textContent.trim() || !visible(t.parentElement)) continue;
      const rg = document.createRange(); const i = t.textContent.search(/\S/); rg.setStart(t, i); rg.setEnd(t, i + 1);
      const x = rg.getBoundingClientRect();
      if (x.width && x.left < br.right - 1 && x.right > br.left + 1 && x.top < br.bottom - 1 && x.bottom > br.top + 1) hit = t.parentElement;
    }
    if (hit) {
      const y0 = window.scrollY;
      hit.scrollIntoView({block: 'center'});
      const tw2 = document.createTreeWalker(hit, NodeFilter.SHOW_TEXT);
      let t = tw2.nextNode(); while (t && !t.textContent.trim()) t = tw2.nextNode();
      let over = false;
      if (t) {
        const rg = document.createRange(); const i = t.textContent.search(/\S/); rg.setStart(t, i); rg.setEnd(t, i + 1);
        const x = rg.getBoundingClientRect(), at = document.elementFromPoint(x.left + x.width / 2, x.top + x.height / 2);
        over = !!at && (bd === at || bd.contains(at));
      }
      window.scrollTo(0, y0);
      if (over) { add('badge-cover', hit, 'its first letter is under ' + name(bd)); break; }
    }
  }

  const cellName = (n) => {
    const cel = n.parentElement.closest('.cel'), cl = cel && cel.querySelector(':scope > .cl');
    return cl && !cl.contains(n) && visible(cl) ? cl.textContent.trim().toLowerCase() : '';
  };
  const ownCells = (a, b) => !!cellName(a) && !!cellName(b) && cellName(a) !== cellName(b);
  const ownFact = (tr, n) => {
    const i = [...tr.children].findIndex(c => c.contains(n));
    const box = tr.closest('table, .ui-table'), hd = box.querySelector(':scope > .th, :scope > .tr.th, :scope > thead > tr') || box.querySelector('tr');
    const head = hd && hd.children.length === tr.children.length ? hd.children[i] : null;
    return i > 0 && !!head && visible(head) && !!head.textContent.trim() && tr.children[i].textContent.trim() !== n.textContent.trim();
  };
  for (const tr of main.querySelectorAll('.ui-table .tr, table tr')) {
    if (!visible(tr)) continue;
    const seen = new Map();
    let dup = null;
    const tw = document.createTreeWalker(tr, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      const t = n.textContent.trim();
      if (t.length < 3 || /^[\d.,$%:\s\/-]+$/.test(t) || !visible(n.parentElement)) continue;
      const variant = !!n.parentElement.closest('.sub, .sm-only, .md-hide, .sm-hide, .lg-only, .md-only');
      if (seen.has(t) && variant && seen.get(t)[0] && !ownFact(tr, n) && !ownCells(n, seen.get(t)[1])) { dup = n.parentElement; break; }
      if (!seen.has(t)) seen.set(t, [variant, n]);
    }
    if (dup) { add('label-twice', dup, 'the same label twice in one row'); break; }
  }

  for (const e of main.querySelectorAll('td, dd, span, div, b, strong, p')) {
    if (e.children.length || !visible(e)) continue;
    if (e.matches('[role=img][aria-label][title]')) continue;
    if (/^[—–-]$/.test((e.textContent || '').trim())) { add('bare-dash', e, 'a bare dash as a value'); break; }
  }

  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  const rowFit = new Map();
  for (const r of main.querySelectorAll('.ygrp .rows > .yrow')) {
    const row = r.matches('details') ? r.querySelector(':scope > summary') : r;
    const lb = row && row.querySelector(':scope > .lbl'), v = row && row.querySelector(':scope > .val');
    if (!visible(r) || !lb || !v || !visible(lb) || !visible(v) || !v.textContent.trim()) continue;
    const lr = lb.getBoundingClientRect(), vr = v.getBoundingClientRect();
    if (vr.top < lr.bottom - 2) { rowFit.set(r, [true, '']); continue; }
    if (textLines(lb) !== 1) { rowFit.set(r, [false, '']); continue; }
    const ks = [...row.children].filter(k => visible(k) || (k.tagName.toLowerCase() === 'svg' && shownIcon(k)));
    const width = (k) => (k === lb || k === v) ? textWidth(k) : k.getBoundingClientRect().width;
    const need = ks.reduce((t, k) => t + width(k), 0) + .8 * rem * (ks.length - 1) + 2 * rem;
    const fits = need < row.clientWidth - Math.max(16, row.clientWidth * .04);
    rowFit.set(r, [fits, fits ? 'stacked though it needs ' + Math.round(need) + ' of ' + Math.round(row.clientWidth) + ' px' : '']);
  }
  for (const [r, [, msg]] of rowFit) {
    if (!msg) continue;
    const mates = [...rowFit.keys()];
    if (mates.every(k => rowFit.get(k)[0])) add('row-stacked', r, msg);
  }

  for (const g of main.querySelectorAll('*')) {
    const cs = getComputedStyle(g);
    if (cs.display !== 'grid' || !visible(g)) continue;
    const tracks = cs.gridTemplateColumns.split(' ').map(parseFloat).filter(x => !isNaN(x));
    if (tracks.length < 2) continue;
    const kids = [...g.children].filter(k => visible(k) && k.getBoundingClientRect().width > 1);
    if (kids.length < 2 || !kids.every(k => k.matches(fieldCtl) || k.querySelector(fieldCtl))) continue;
    const g0 = g.getBoundingClientRect();
    const x0 = g0.left + parseFloat(cs.paddingLeft) + parseFloat(cs.borderLeftWidth);
    const gap = parseFloat(cs.columnGap) || 0;
    const edges = [];
    let x = x0;
    for (const t of tracks) { edges.push([x, x + t]); x += t + gap; }
    const lines = [];
    for (const k of kids) {
      const q = k.getBoundingClientRect();
      const ln = lines.find(l => Math.min(l.b, q.bottom) - Math.max(l.t, q.top) > Math.min(l.b - l.t, q.height) * .5);
      if (ln) ln.ks.push(k); else lines.push({t: q.top, b: q.bottom, ks: [k]});
    }
    lines.sort((a, b) => a.t - b.t);
    lines.forEach((ln, i) => {
      const placed = ln.ks.some(k => getComputedStyle(k).gridColumnStart !== 'auto');
      if (i === lines.length - 1 && !placed && lines.length > 1) return;
      const empty = edges.filter(([a, b]) => b - a > 1 && !ln.ks.some(k => { const q = k.getBoundingClientRect(); return q.left < b - 1 && q.right > a + 1; }));
      if (empty.length) add('row-hole', ln.ks[0], 'line ' + (i + 1) + ' of the grid leaves ' + empty.length + ' of ' + tracks.length + ' columns empty (' + Math.round(empty.reduce((t, [a, b]) => t + b - a, 0)) + ' px)');
    });
  }

  for (const tr of main.querySelectorAll('.ui-table .tr:not(.th)')) {
    if (!visible(tr)) continue;
    const names = [...tr.querySelectorAll('.cel > .cl')].map((e) => [e, e.style.display]);
    for (const [e] of names) e.style.setProperty('display', 'none', 'important');
    const shown = tr.innerText.replace(/\s+/g, ' ').toLowerCase();
    for (const [e, was] of names) { e.style.removeProperty('display'); e.style.display = was; }
    for (const cell of tr.querySelectorAll(':scope > .sm-hide, :scope > .md-hide')) {
      if (visible(cell)) continue;
      const words = [];
      const tw = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode()) if (!t.parentElement.closest('.cel > .cl')) words.push(...t.textContent.replace(/\s+/g, ' ').trim().toLowerCase().split(' ').filter(w => /[a-z0-9]/.test(w)));
      const gone = words.filter(w => !shown.includes(w.replace(/[.,;:]$/, '')) && !(w === 'none' && /\bno\b/.test(shown)) &&
        !(w === 'never' && /\bnot changed\b/.test(shown)));
      if (gone.length) { add('column-lost', cell, 'its "' + words.join(' ').slice(0, 40) + '" is shown nowhere else in the row'); break; }
    }
  }

  const rowOf = (r) => r.matches('details') ? r.querySelector(':scope > summary') : r;
  for (const grp of main.querySelectorAll('.ygrp .rows')) {
    if (!visible(grp)) continue;
    const rows = [...grp.children].filter(r => r.matches('.yrow') && visible(r));
    if (rows.length < 2) continue;
    const info = rows.map(r => {
      const row = rowOf(r);
      const ic = row && [...row.children].find(k => k.matches('svg.i') && shownIcon(k));
      const lb = row && row.querySelector(':scope > .lbl'), v = row && row.querySelector(':scope > .val');
      const ch = row && row.querySelector(':scope > .ch');
      const lr = lb && visible(lb) ? lb.getBoundingClientRect() : null;
      const vr = v && visible(v) && v.textContent.trim() ? v.getBoundingClientRect() : null;
      let tl = null;
      if (lb) { const tw = document.createTreeWalker(lb, NodeFilter.SHOW_TEXT);
        for (let t = tw.nextNode(); t && tl === null; t = tw.nextNode()) { if (!t.textContent.trim() || !visible(t.parentElement)) continue;
          const rg = document.createRange(); rg.selectNodeContents(t); const q = [...rg.getClientRects()].find(x => x.width > 1); if (q) tl = q.left; } }
      const icIn = !ic && lb && [...lb.querySelectorAll('svg.i')].find(shownIcon);
      return {r, row, ic: ic ? ic.getBoundingClientRect() : (icIn ? icIn.getBoundingClientRect() : null), lb, lr, tl, v, vr,
        ch: ch && shownIcon(ch.querySelector('svg') || ch) ? (ch.querySelector('svg') || ch).getBoundingClientRect() : null,
        trail: !!(lr && vr && vr.top < lr.bottom - 2), count: !!(v && /^\d[\d,]*$/.test(v.textContent.trim()))};
    });
    const differ = (xs, f, tol) => { const vs = xs.map(f); return Math.max(...vs) - Math.min(...vs) > tol; };
    const withIc = info.filter(i => i.ic && i.tl !== null);
    if (withIc.length > 1 && differ(withIc, i => i.ic.width, 1.5)) { add('row-mixed', grp, 'icons of ' + [...new Set(withIc.map(i => Math.round(i.ic.width)))].join(' and ') + ' px in one group'); continue; }
    if (withIc.length > 1 && differ(withIc, i => i.tl, 1.5)) { add('row-mixed', grp, 'labels start at ' + [...new Set(withIc.map(i => Math.round(i.tl)))].join(' and ') + ' px in one group'); continue; }
    const withCh = info.filter(i => i.ch);
    if (withCh.length > 1 && differ(withCh, i => i.ch.right, 1.5)) { add('row-mixed', grp, 'chevrons end at ' + [...new Set(withCh.map(i => Math.round(i.ch.right)))].join(' and ') + ' px in one group'); continue; }
    const vals = info.filter(i => i.vr);
    const stackedCount = vals.find(i => !i.trail && i.count);
    if (stackedCount) { add('row-mixed', stackedCount.v, 'a count on a line of its own under its label'); continue; }
    if (vals.some(i => i.trail && !i.count) && vals.some(i => !i.trail)) {
      const fitsBeside = vals.find(i => !i.trail && textLines(i.lb) === 1 && (() => {
        const ks = [...i.row.children].filter(k => visible(k) || (k.tagName.toLowerCase() === 'svg' && shownIcon(k)));
        const wd = (k) => (k === i.lb || k === i.v) ? textWidth(k) : k.getBoundingClientRect().width;
        return ks.reduce((t, k) => t + wd(k), 0) + .8 * rem * (ks.length - 1) + 2 * rem < i.row.clientWidth - Math.max(16, i.row.clientWidth * .04);
      })());
      if (fitsBeside) add('row-mixed', fitsBeside.r, 'stacked beside rows that trail their value, though it fits beside its label');
    }
  }

  if (opts.text === 1 && vw < 600) {
    const h1 = [...document.querySelectorAll('h1')].find(visible);
    const sub = h1 && [...document.querySelectorAll('.ui-sub')].find(e => visible(e) &&
      (h1.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING) &&
      e.getBoundingClientRect().top - h1.getBoundingClientRect().bottom < 160);
    let run = 0;
    for (let e = sub; e && e.matches('.ui-sub'); e = e.nextElementSibling) if (visible(e)) run += textLines(e);
    if (run > 2) add('purpose-long', sub, 'the purpose line runs to ' + run + ' lines');
  }
  const ems = (el) => parseFloat(getComputedStyle(el).fontSize);
  const lineBox = (el) => {
    let b = el;
    while (b && b !== document.body && /^(inline|contents)/.test(getComputedStyle(b).display)) b = b.parentElement;
    let inner = 0;
    if (b) for (const c of b.children) {
      if (c.contains(el) || !c.getClientRects().length || (b === el && c.textContent.trim())) continue;
      const w = c.getBoundingClientRect().width;
      if (w > 0 && w < 48) inner += w + (parseFloat(getComputedStyle(b).columnGap) || 0) + parseFloat(getComputedStyle(c).marginLeft || 0) + parseFloat(getComputedStyle(c).marginRight || 0);
    }
    const rowish = (p) => /(flex|grid)/.test(getComputedStyle(p).display) && (!getComputedStyle(p).flexDirection.startsWith('column') ||
      (p.parentElement && p.parentElement !== document.body && /flex/.test(getComputedStyle(p.parentElement).display) &&
       !getComputedStyle(p.parentElement).flexDirection.startsWith('column') && p.parentElement.children.length > 1));
    while (b && b.parentElement && b.parentElement !== document.body && rowish(b.parentElement)) {
      if (b.parentElement.matches('.deckview.table ul.rows > .row')) break;
      if (b.parentElement.matches('ul.colllist > .tr.row, .lp-tag > .tr') && getComputedStyle(b.parentElement).gridTemplateColumns.split(' ').length >= 3) break;
      const mine = el.getBoundingClientRect(), gap = parseFloat(getComputedStyle(b.parentElement).columnGap) || 0;
      for (const c of b.parentElement.children) {
        const k = c.getBoundingClientRect(), m = getComputedStyle(c), held = b.getBoundingClientRect();
        const side = (at) => (c.computedStyleMap().get(at).toString() === 'auto' ? 0 : parseFloat(m[at.replace('-l', 'L').replace('-r', 'R')]));
        if (c.matches('img, .pic, picture') || c.querySelector('img, .pic, picture') || m.position === 'fixed') continue;
        if (Math.min(k.right, held.right) - Math.max(k.left, held.left) > k.width / 2) continue;
        if (c === b || (c.innerText || '').trim() || !k.width || k.width > 80 || m.position === 'absolute' || Math.min(k.bottom, mine.bottom) <= Math.max(k.top, mine.top)) continue;
        inner += k.width + gap + side('margin-left') + side('margin-right');
      }
      const q = getComputedStyle(b);
      inner += parseFloat(q.paddingLeft) + parseFloat(q.paddingRight) + parseFloat(q.borderLeftWidth) + parseFloat(q.borderRightWidth);
      b = b.parentElement;
    }
    const cs = getComputedStyle(b), r = b.getBoundingClientRect();
    const er = el.getBoundingClientRect();
    const pics = b === el ? 0 : [...b.querySelectorAll('img, .pic, picture')].filter(k => !k.contains(el) && !el.contains(k) &&
        k.getClientRects().length && !(k.parentElement && k.parentElement.closest('img, .pic, picture')) && (() => {
          const q = k.getBoundingClientRect(); return Math.min(q.bottom, er.bottom) - Math.max(q.top, er.top) > 4; })())
      .reduce((t, k) => t + k.getBoundingClientRect().width + (parseFloat(getComputedStyle(k.parentElement).columnGap) || 0), 0);
    return r.width - pics - inner - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth);
  };
  const faded = (b) => { for (let a = b; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if ((cs.maskImage && cs.maskImage !== 'none') || (cs.webkitMaskImage && cs.webkitMaskImage !== 'none')) return true;
      for (const p of ['::after', '::before']) { const ps = getComputedStyle(a, p); if (ps.content !== 'none' && /gradient/.test(ps.backgroundImage)) return true; }
      if (a.matches('[role=dialog], dialog, .sheet, .spanel, .mtgbox')) break; }
    return false; };
  const runWidth = (el, s) => { meas.style.font = getComputedStyle(el).font; meas.style.letterSpacing = getComputedStyle(el).letterSpacing;
    meas.textContent = s; return meas.getBoundingClientRect().width; };

  const ALLOW = new Set(['Superlongunbrokendecknamewithoutanyspaceatall']);
  const HOSTILE = /^(Superlongunbrokendeckname|Rampandlandfallsynergiesunbroken|Thisisanotherveryvery)/;
  const seenM = new Set();
  const HEAD = 'h1, h2, h3, h4, [role=heading], .ui-group, legend, summary, dt, th, label, .lab, .ui-row > :first-child';
  const TECH = 'pre, code, kbd, samp, .copyline, .copyrow, textarea';
  const runs = (t, el, shownAs) => {
    const head = el.closest(HEAD) && !el.closest('p');
    const tech = !!el.closest(TECH) || shownAs.matches('textarea');
    void head;
    const re = /[^\s\u00a0]+/gu;
    let m;
    while ((m = re.exec(t.nodeValue))) {
      if (m[0].length < 2 || ALLOW.has(m[0]) || HOSTILE.test(m[0])) continue;
      if (/[<>]/.test(t.nodeValue.slice(Math.max(0, m.index - 3), m.index + m[0].length + 1))) continue;
      const rg = document.createRange();
      rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
      const rects = [...rg.getClientRects()].filter(x => x.width > 0);
      if (!(rects.length > 1 && Math.abs(rects[0].top - rects[rects.length - 1].top) > 2)) continue;
      const lb = lineBox(el);
      if (Math.max(runWidth(el, m[0]), rects.reduce((w, q) => w + q.width, 0)) > lb - .5) continue;
      if (m[0].includes('-') && Math.max(runWidth(el, m[0]), rects.reduce((w, q) => w + q.width, 0)) > lb - 1.5) continue;
      const er = el.getBoundingClientRect();
      if (er.width >= lb - 1 && rects[0].left - er.left < 1) continue;
      const chip = el.closest('.pill'), hold = chip && getComputedStyle(chip.parentElement);
      if (chip && getComputedStyle(chip).display !== 'inline' && chip.getBoundingClientRect().width >= chip.parentElement.clientWidth -
        parseFloat(hold.paddingLeft) - parseFloat(hold.paddingRight) - 1 &&
        Math.max(runWidth(el, m[0]), rects.reduce((w, q) => w + q.width, 0)) > chip.clientWidth -
          parseFloat(getComputedStyle(chip).paddingLeft) - parseFloat(getComputedStyle(chip).paddingRight) - .5) continue;
      const k = name(shownAs).split(' "')[0] + (tech ? '' : m[0]);
      if (seenM.has(k)) continue;
      seenM.add(k);
      add('mid-word', shownAs, '"' + m[0] + '" broken across two lines' + (m[0].includes('-') ? ' at its hyphen' : '') +
        (tech ? ' inside a technical value' : ' though it fits its ' + Math.round(lb) + 'px line'));
    }
  };
  const wm = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = wm.nextNode(); t; t = wm.nextNode()) {
    const el = t.parentElement;
    if (!el || !visible(el) || el.closest('textarea,script,style,.sr-only') || !t.nodeValue.trim()) continue;
    if (/onerror=|Superlongunbrokendecknamewithoutanyspaceatall/.test(t.nodeValue)) continue;
    runs(t, el, el);
  }
  for (const ta of document.querySelectorAll('textarea')) {
    if (!visible(ta) || !ta.value.trim()) continue;
    const cs = getComputedStyle(ta), r = ta.getBoundingClientRect();
    const cp = document.createElement('div');
    for (const k of ['font', 'letterSpacing', 'wordSpacing', 'lineHeight', 'whiteSpace', 'overflowWrap', 'wordBreak', 'hyphens',
                     'paddingLeft', 'paddingRight', 'paddingTop', 'borderLeftWidth', 'borderRightWidth', 'borderStyle', 'boxSizing', 'tabSize'])
      cp.style[k] = cs[k];
    if (cs.whiteSpace === 'normal') cp.style.whiteSpace = 'pre-wrap';
    cp.style.position = 'absolute'; cp.style.left = (r.left + scrollX) + 'px'; cp.style.top = (r.top + scrollY) + 'px';
    cp.style.width = r.width + 'px'; cp.style.visibility = 'hidden'; cp.style.pointerEvents = 'none';
    cp.textContent = ta.value;
    document.body.appendChild(cp);
    cp.style.visibility = 'visible'; cp.style.opacity = '0';
    runs(cp.firstChild, cp, ta);
    cp.remove();
  }

  {
    const LONE = 'p, li, dd, dt, figcaption, blockquote, .ui-sub, .hint, h1, h2, h3, h4, label, summary, td, th, legend, button, a.btn, .ui-cap';
    const seenL = new Set();
    for (const el of document.querySelectorAll(LONE)) {
      if (!visible(el) || el.closest('pre, code, textarea, .sr-only, .ui-chips, .hubseg, .ui-seg, .copyline, .copyrow')) continue;
      if ([...el.children].some(c => /^(block|flex|grid|table|list-item|flow-root)$/.test(getComputedStyle(c).display) && visible(c))) continue;
      const words = [];
      const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let tight = false;
      for (let t = tw.nextNode(); t; t = tw.nextNode()) {
        if (!t.parentElement || t.parentElement.closest('.sr-only') || !visible(t.parentElement)) continue;
        const re = /\S+/g; let m;
        while ((m = re.exec(t.nodeValue))) {
          const rg = document.createRange(); rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
          const rs = [...rg.getClientRects()].filter(x => x.width > 0);
          if (!rs.length) continue;
          const tops = new Set(rs.map(x => Math.round(x.top)));
          const prev = words[words.length - 1];
          if (tight && m.index === 0 && prev) {
            prev.s += m[0];
            if (Math.round(rs[0].top) !== Math.round(prev.r.top)) prev.n += tops.size; else prev.n += tops.size - 1;
            prev.r = rs[rs.length - 1];
          } else words.push({s: m[0], r: rs[rs.length - 1], first: rs[0], n: tops.size});
        }
        tight = t.nodeValue.length > 0 && !/\s$/.test(t.nodeValue);
      }
      if (words.length < 3) continue;
      const lines = [[words[0]]];
      for (let i = 1; i < words.length; i++) {
        const prev = lines[lines.length - 1][lines[lines.length - 1].length - 1].r, w = words[i];
        if (w.first.top >= prev.bottom - 2 || w.first.left < prev.left - 1) lines.push([w]); else lines[lines.length - 1].push(w);
      }
      if (lines.length < 2 || lines[lines.length - 1].length !== 1) continue;
      if (lines.every(l => l.length === 1)) continue;
      const last = lines[lines.length - 1][0];
      const beside = el.nextElementSibling, nx = beside && beside.matches('.badges') ? beside.firstElementChild : beside;
      if (nx && el.matches('body > .card > .head > h1') && visible(nx) && Math.min(nx.getBoundingClientRect().bottom, last.r.bottom) - Math.max(nx.getBoundingClientRect().top, last.r.top) > 2) continue;
      if (last.n > 1) continue;
      if (words.length === 3 && words[0].n === 1 && words[0].r.width <= last.r.width) continue;
      if (HOSTILE.test(last.s) || ALLOW.has(last.s) || /onerror=/.test(last.s)) continue;
      const ecs = getComputedStyle(el), above = lines[lines.length - 2];
      const lb = /flex|grid/.test(ecs.display)
        ? Math.max(...lines.map(l => l[l.length - 1].r.right - l[0].first.left))
        : el.getBoundingClientRect().width - parseFloat(ecs.paddingLeft) - parseFloat(ecs.paddingRight);
      const corner = getComputedStyle(el.parentElement, '::before'), taken = corner.cssFloat === 'right' ? parseFloat(corner.width) || 0 : 0;
      if (above[above.length - 1].r.width + ems(el) * .3 + last.r.width > lb - taken) continue;
      const k = name(el) + last.s;
      if (seenL.has(k)) continue;
      seenL.add(k);
      add('lone-word', el, '"' + last.s + '" alone on the last of ' + lines.length + ' lines');
    }
  }

  {
    const ROWS = 'nav, .crumbs, .ui-caps, .ways, .tr, .row, .hrow, table, .list-head, .ui-actions, .acts, .ui-dots, .menu, .ctxmenu, [role=dialog] .acts';
    const BLOCK = 'p, li, dd, .ui-sub, .ui-hint, .ui-note, .hint, figcaption, blockquote, .muted, .small';
    for (const c of document.querySelectorAll('.ui-cap:not(.ui-back)')) {
      if (!visible(c) || c.closest(ROWS)) continue;
      const blk = c.parentElement && c.parentElement.closest(BLOCK);
      if (!blk) continue;
      let words = '';
      const tw = document.createTreeWalker(blk, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode())
        if (!t.parentElement.closest('.ui-cap, .btn, button, svg, .sr-only')) words += t.nodeValue;
      if (/[\p{L}\p{N}]/u.test(words)) add('cap-in-text', c, 'a capsule inside a sentence: "' + words.trim().slice(0, 40) + '"');
    }
    const filled = (e) => { const b = getComputedStyle(e).backgroundColor; return b && b !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(b); };
    for (const a of document.querySelectorAll('a:not(.ui-cap):not(.btn):not([class*=btn])')) {
      if (!visible(a) || a.closest(ROWS) || a.closest('pre, button')) continue;
      if (/(flex|grid)$/.test(getComputedStyle(a.parentElement).display) || !/^inline/.test(getComputedStyle(a).display)) continue;
      let blk = a.parentElement;
      while (blk && blk !== document.body && /^(inline|contents)/.test(getComputedStyle(blk).display)) blk = blk.parentElement;
      if (!blk || blk === document.body) continue;
      const fill = [a, ...a.querySelectorAll('code, kbd, span')].find(filled);
      const lined = [a, ...a.querySelectorAll('*')].some(e => /underline/.test(getComputedStyle(e).textDecorationLine));
      if (!fill && lined) continue;
      let words = '';
      const tw = document.createTreeWalker(blk, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode()) {
        if (a.contains(t) || t.parentElement.closest('a, .btn, button, svg, .sr-only') || !visible(t.parentElement)) continue;
        let o = t.parentElement;
        while (o !== blk && /^(inline|contents)/.test(getComputedStyle(o).display)) o = o.parentElement;
        if (o === blk) words += t.nodeValue;
      }
      if (!/[\p{L}\p{N}]/u.test(words)) continue;
      if (fill) add('cap-in-text', a, 'a link on a fill inside a sentence: "' + a.textContent.trim().slice(0, 40) + '"');
      else add('cap-in-text', a, 'a link inside a sentence has no underline: "' + a.textContent.trim().slice(0, 40) + '"');
    }
  }

  for (const b of main.querySelectorAll('button[type=submit], button:not([type])')) {
    const submits = b.type === 'submit' && b.form && !/^\s*Save\b/.test(b.textContent) && [...b.form.querySelectorAll('textarea:not(.oneline)')].some(visible);
    if (!visible(b) || !(/^\s*Save\b/.test(b.textContent) || submits) || b.closest('[role=dialog], dialog, .mtgbox, .menu, .ctxmenu, .tr, li, td, .topbar, .spanel, .toolbar, .addrow'))
      continue;
    const row = b.parentElement, rr = row.getBoundingClientRect(), br = b.getBoundingClientRect();
    const rcs = getComputedStyle(row);
    const right = rr.right - parseFloat(rcs.paddingRight) - parseFloat(rcs.borderRightWidth);
    if (br.right < right - 4) add('save-left', b, 'Save ends ' + Math.round(right - br.right) + 'px short of its row\'s right end');
    if (opts.app && b.form && !submits) {
      const f = [...b.form.querySelectorAll('input:not([type=hidden]), select, textarea')].find(visible);
      if (f && f.getBoundingClientRect().top < br.top) add('save-left', b, 'in the app Save sits under the form, not at its top right');
    }
  }
  if (vw >= 600) for (const acts of document.querySelectorAll('.mtgbox .acts')) {
    if (!visible(acts)) continue;
    const kids = [...acts.children].filter(visible);
    if (!kids.length) continue;
    const ar = acts.getBoundingClientRect(), last = kids[kids.length - 1].getBoundingClientRect();
    if (last.right < ar.right - 4) add('save-left', acts, 'the box\'s buttons end ' + Math.round(ar.right - last.right) + 'px short of its right');
  }

  for (const acts of document.querySelectorAll('.mtgbox .acts, [role=dialog] .acts, dialog .acts, .ctxmenu .acts, .spanel .sp-sheet-foot')) {
    const kids = [...acts.querySelectorAll('button, a.btn, .btn')].filter(b => visible(b) && b.textContent.trim());
    const lead = kids.find(b => b.matches('.primary, .btn-primary, .danger, .btn-danger'));
    if (!lead || kids.length < 2) continue;
    const lr = lead.getBoundingClientRect();
    const after = kids.find(b => { if (b === lead || b.matches('.primary, .btn-primary, .danger, .btn-danger')) return false; const q = b.getBoundingClientRect();
      return q.bottom > lr.top + 1 && q.top < lr.bottom - 1 && q.left >= lr.right - 1; });
    const over = kids.find(b => b !== lead && !b.matches('.primary, .btn-primary, .danger, .btn-danger') && b.getBoundingClientRect().bottom <= lr.top + 1);
    if (over) add('save-left', lead, 'the box\'s main button is not on top of its stack: "' + over.textContent.trim().slice(0, 30) + '" above "' + lead.textContent.trim().slice(0, 30) + '"');
    const under = kids.find(b => b !== lead && b.getBoundingClientRect().top >= lr.bottom - 1);
    if (under && vw >= 600 && opts.text === 1) {
      const keep = kids.map(b => b.style.cssText), box = getComputedStyle(acts);
      const wide = Math.max(...kids.map(b => { b.style.cssText += ';flex:none!important;width:max-content!important;min-width:0!important;max-width:none!important;white-space:nowrap'; return b.getBoundingClientRect().width; }));
      kids.forEach((b, i) => { b.style.cssText = keep[i]; });
      const row = kids.length * wide + (kids.length - 1) * (parseFloat(box.columnGap) || 0);
      if (row <= acts.clientWidth - parseFloat(box.paddingLeft) - parseFloat(box.paddingRight) - 1) add('save-left', lead, 'the box\'s buttons are stacked though a row of them fits (' + Math.round(row) + 'px)');
    }
    if (after) add('save-left', lead, 'the box\'s main button is not last: "' + lead.textContent.trim().slice(0, 30) + '" before "' + after.textContent.trim().slice(0, 30) + '"');
  }

  {
    const worded = (b) => visible(b) && b.textContent.trim() && !b.matches('.bx, .kebab, .tile, .picbtn, .backcap, [role=tab], .chips *, .sugg *');
    const rows = new Set([...document.querySelectorAll('body > .card :is(button, a.link)')].filter(worded).map(b => b.parentElement));
    for (const row of rows) {
      if (row.closest('.chips, .sugg, .row.group, .head, .toolbar')) continue;
      const kids = [...row.children].filter(b => b.matches('button, a.link') && worded(b));
      const rr = row.getBoundingClientRect(), rcs = getComputedStyle(row);
      const right = rr.right - parseFloat(rcs.paddingRight) - parseFloat(rcs.borderRightWidth);
      if (kids.length === 1) {
        const b = kids[0], br = b.getBoundingClientRect(), rg = document.createRange(); rg.selectNodeContents(b);
        const tw = rg.getBoundingClientRect().width;
        if (vw >= 600 && br.width > Math.max(480, tw * 3)) add('save-left', b, 'one button stretched ' + Math.round(br.width) + 'px across the card');
        continue;
      }
      if (kids.length < 2) continue;
      const line = kids.filter(b => Math.abs(b.getBoundingClientRect().top - kids[0].getBoundingClientRect().top) < 4);
      if (line.length < 2) continue;
      const byX = line.slice().sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left);
      const main = byX.find(b => b.matches('.primary'));
      if (main && main !== byX[byX.length - 1]) add('save-left', main, 'the main button is not last: "' + main.textContent.trim().slice(0, 30) + '" before "' + byX[byX.length - 1].textContent.trim().slice(0, 30) + '"');
      if (vw >= 600 && byX[byX.length - 1].getBoundingClientRect().right < right - 4) add('save-left', row, 'the buttons end ' + Math.round(right - byX[byX.length - 1].getBoundingClientRect().right) + 'px short of the right');
    }
  }

  for (const g of document.querySelectorAll('main *, .mtgbox *, .printpick *')) {
    const gs = getComputedStyle(g);
    if (!/^(grid|flex)$/.test(gs.display) || (gs.display === 'flex' && gs.flexWrap !== 'wrap') || !visible(g)) continue;
    const tiles = [...g.children].filter((e) => visible(e) && !/absolute|fixed/.test(getComputedStyle(e).position));
    if (!tiles.length || !tiles.every((e) => e.matches('.gf-c, .gf-card, .gf-empty, [data-card], .pptile') || e.querySelector('.pic, .ph, .cover, .thumb img'))) continue;
    const from = g.getBoundingClientRect().left + parseFloat(gs.borderLeftWidth) + parseFloat(gs.paddingLeft);
    const gap = Math.min(...tiles.map((e) => e.getBoundingClientRect().left)) - from;
    if (gap > 1) { add('grid-left', g, 'its first tile stands ' + Math.round(gap) + 'px right of the left edge'); break; }
  }

  {
    const seenK = new Set();
    const blend = (c, bg) => c.length > 3 ? [0, 1, 2].map(k => c[k] * c[3] + bg[k] * (1 - c[3])) : c.slice(0, 3);
    const flag = (el, msg) => { const k = name(el).split(' "')[0];
      if (!seenK.has(k)) { seenK.add(k); add('ctl-contrast', el, msg); } };
    for (const el of document.querySelectorAll('input[type=checkbox], input[type=radio]')) {
      if (el.disabled || el.closest('.switch') || !visible(el)) continue;
      const cs = getComputedStyle(el);
      if (parseFloat(cs.opacity) < .05) continue;
      const bg = behind(el.parentElement); if (!bg) continue;
      if (cs.appearance === 'auto') { flag(el, 'drawn by the browser: its edge can be neither set nor measured'); continue; }
      const edge = parseFloat(cs.borderTopWidth) > 0 ? rgb(cs.borderTopColor) : null;
      const parts = [edge, rgb(cs.backgroundColor)].filter(c => c && (c.length < 4 || c[3] > 0))
        .map(c => ratio(blend(c, bg), bg));
      const best = Math.max(0, ...parts);
      if (best < 2.95) flag(el, (el.checked ? 'on' : 'off') + ' ' + best.toFixed(2) + ':1 on rgb(' +
        bg.map(Math.round).join(', ') + ') (needs 3:1)');
    }
    for (const tr of document.querySelectorAll('.switch .track')) {
      const inp = tr.parentElement.querySelector('input');
      if (!inp || inp.disabled || !visible(tr)) continue;
      const bg = behind(tr.parentElement); if (!bg) continue;
      const t = rgb(getComputedStyle(tr).backgroundColor); if (!t) continue;
      const track = blend(t, bg);
      const th = rgb(getComputedStyle(tr, '::after').backgroundColor);
      const thumb = th ? ratio(blend(th, track), track) : 0, edge = ratio(track, bg);
      if (Math.max(thumb, edge) < 2.95) flag(tr, (inp.checked ? 'on' : 'off') + ': track ' + edge.toFixed(2) +
        ':1 on the page, thumb ' + thumb.toFixed(2) + ':1 on the track (needs 3:1)');
    }
    for (const el of document.querySelectorAll(':is(.ui-seg,.sizeseg,.budget,.segc,.hubseg) > :is([aria-pressed=true],[aria-selected=true],[aria-current=page],label:has(input:checked))')) {
      if (!visible(el) || el.matches(':disabled')) continue;
      const tc = rgb(getComputedStyle(el.parentElement).backgroundColor); const bg = behind(el.parentElement.parentElement);
      if (!tc || !bg) continue;
      const track = blend(tc, bg), cs = getComputedStyle(el);
      const ring = (cs.boxShadow.match(/rgba?\([^)]*\)[^,]*inset|inset[^,]*rgba?\([^)]*\)/) || [''])[0];
      const cols = [rgb(cs.backgroundColor), ring ? rgb(ring.match(/rgba?\([^)]*\)/)[0]) : null,
        parseFloat(cs.borderTopWidth) > 0 && !/transparent|rgba\(0, 0, 0, 0\)/.test(cs.borderTopColor) ? rgb(cs.borderTopColor) : null]
        .filter(c => c && (c.length < 4 || c[3] > 0)).map(c => ratio(blend(c, track), track));
      const best = Math.max(0, ...cols);
      if (best < 2.95) flag(el, 'chosen part ' + best.toFixed(2) + ':1 on its track rgb(' + track.map(Math.round).join(', ') + ') (needs 3:1)');
    }
    const EDGED = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]):not([type=color]), textarea, select, .msel-btn, details.drop'
      + (opts.card ? ', button, a.btn, a.link, .chip' : '');
    for (const el of document.querySelectorAll(EDGED)) {
      if (!visible(el) || el.matches(':disabled, [aria-disabled=true], .msel-native') || el.closest('.video, .scanner')) continue;
      const cs = getComputedStyle(el);
      const bg = behind(el.parentElement); if (!bg) continue;
      const bordered = parseFloat(cs.borderTopWidth) > 0 || parseFloat(cs.borderBottomWidth) > 0;
      const edge = parseFloat(cs.borderTopWidth) > 0 ? rgb(cs.borderTopColor) : parseFloat(cs.borderBottomWidth) > 0 ? rgb(cs.borderBottomColor) : null;
      const fill = rgb(cs.backgroundColor), solid = [edge, fill].filter((c) => c && (c.length < 4 || c[3] > 0));
      if (el.matches('button, a, .chip') && (!bordered || !solid.length || el.matches('.primary, .danger, .back, #back') || el.querySelector('img, .pic, .ph'))) continue;
      const best = Math.max(0, ...solid.map((c) => ratio(blend(c, bg), bg)));
      if (best < 2.95) flag(el, 'its edge ' + best.toFixed(2) + ':1 on rgb(' + bg.map(Math.round).join(', ') + ') (needs 3:1)');
    }
  }

  if (opts.text >= 1.5) {
    const need = 1 + (opts.text - 1) * 0.3;
    const seenG = new Set();
    for (const el of document.querySelectorAll('[data-g0]')) {
      const [w0, h0, kind] = el.getAttribute('data-g0').split(',');
      const shown = el instanceof SVGElement ? (() => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; })() : visible(el);
      if (!shown) continue;
      let w, h;
      if (kind === 'chev') { const bs = getComputedStyle(el).backgroundSize.split(' ').map(parseFloat); w = bs[0] || 0; h = bs[1] || bs[0] || 0; }
      else { const r = el.getBoundingClientRect(); w = r.width; h = r.height; }
      const grew = kind === 'btn' ? h >= +h0 * need - 1 || h >= el.scrollHeight - 1 && (() => { const cs = getComputedStyle(el);
          return parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) >= 8 * opts.text - 1; })()
        : Math.max(w / +w0, h / +h0) >= need - .02;
      if (grew) continue;
      const k = kind + el.tagName + '.' + [...el.classList].slice(0, 2).join('.') + '<' + (el.parentElement ? [...el.parentElement.classList].slice(0, 1).join('') : '');
      if (seenG.has(k)) continue;
      seenG.add(k);
      add('no-grow', el, (kind === 'chev' ? 'its chevron' : kind === 'btn' ? 'its height' : 'it') + ' stays ' + Math.round(kind === 'btn' ? h : Math.max(w, h)) + 'px at ' + Math.round(opts.text * 100) + '% text (' + Math.round(kind === 'btn' ? +h0 : Math.max(+w0, +h0)) + 'px at 100%)');
    }
  }

  if (opts.text >= 1.5) {
    for (const el of document.querySelectorAll('.tabbar .nb, .tabbar .n, header.topbar .n, header.topbar .nb')) {
      const cq = el.getBoundingClientRect();
      if (getComputedStyle(el).display === 'none' || !(cq.width > 0) || el.hasAttribute('data-g0')) continue;
      const tf = getComputedStyle(el).transform, m = /matrix\(([^,]+),/.exec(tf);
      if (m && parseFloat(m[1]) < 0.95) add('no-grow', el, 'a count scaled to ' + Math.round(parseFloat(m[1]) * 100) + '% of its size at ' + Math.round(opts.text * 100) + '% text');
    }
  }

  const MAIN = /^(open|details|review|open deck|show)\b/i;
  const hasMain = (row) => [...row.querySelectorAll('a, button, summary, .ch, .chev, svg.chev, svg.i-chev, [class*=chev]')].some(e => {
    const shown = e instanceof SVGElement ? (() => { const q = e.getBoundingClientRect(); return q.width > 0 && getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden]') && getComputedStyle(e.closest('a,button,summary') || e).display !== 'none'; })() : visible(e);
    if (!shown) return false;
    if (e.matches('.ch, .chev, svg.chev, svg.i-chev, [class*=chev]')) return true;
    return MAIN.test((e.getAttribute('aria-label') || e.innerText || '').trim());
  });
  const seenL = new Set();
  for (const row of document.querySelectorAll('[data-la0]')) {
    if (!visible(row) || hasMain(row)) continue;
    const k = name(row).split(' "')[0];
    if (seenL.has(k)) continue;
    seenL.add(k); add('lost-action', row, 'had its main action at 100% text, has none at ' + Math.round(opts.text * 100) + '%');
  }
  for (const row of main.querySelectorAll('li, .tr, .yrow, .row, .item, [class*=-row], .grp-head, .ghead')) {
    if (!visible(row) || row.hasAttribute('data-la0') || hasMain(row)) continue;
    const hidden = [...row.querySelectorAll('a, button')].find(e => !visible(e) && MAIN.test((e.getAttribute('aria-label') || e.textContent || '').trim()) &&
      !e.closest('.menu, .ctxmenu, details:not([open]) > :not(summary), [hidden]'));
    if (!hidden) continue;
    const k = name(row).split(' "')[0];
    if (seenL.has(k)) continue;
    seenL.add(k); add('lost-action', row, 'its "' + hidden.textContent.trim().slice(0, 20) + '" is hidden and no chevron stands for it');
  }

  const besideLong = (k, width) => {
    const seen = [], long = [];
    let words = 0;
    const tw = document.createTreeWalker(k, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      if (!t.nodeValue.trim() || !visible(t.parentElement)) continue;
      for (const m of t.nodeValue.matchAll(/\S+/g)) {
        const rg = document.createRange(); rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
        const rs = [...rg.getClientRects()].filter(q => q.width > 1);
        if (!rs.length) continue;
        if (rs.reduce((w, q) => w + q.width, 0) > width * .9 && m[0].length > 16) { long.push(...rs); continue; }
        words++;
        seen.push(rs[0]);
      }
    }
    const tops = [];
    const sameLine = (q) => (o) => Math.abs((o.top + o.bottom) - (q.top + q.bottom)) < Math.max(o.height, q.height);
    for (const q of seen) if (!tops.some(sameLine(q)) && !long.some(sameLine(q))) tops.push(q);
    return {words, lines: tops.length};
  };
  {
    const seenW = new Set();
    for (const k of document.querySelectorAll('main *, [role=dialog] *, .mtgbox *, body > .card *')) {
      if (!visible(k) || k.closest('button, .btn, select, .menu, .ctxmenu, svg, .tabbar, header.topbar, .sr-only')) continue;
      const own = [...k.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').trim();
      if (own.length < 12) continue;
      if (/onerror=/.test(k.textContent) && k.matches('.name')) continue;
      if ([...k.children].some(c => /^(block|flex|grid|list-item|table)/.test(getComputedStyle(c).display) && c.textContent.trim())) continue;
      const kr = k.getBoundingClientRect();
      const {words, lines} = besideLong(k, kr.width);
      if (lines < 3 || words / lines > 2) continue;
      if (words === 1) continue;
      if (k.matches('.wcard') && [...(k.closest('.tr') || k).querySelectorAll('.act > *')].filter(visible).length === 2 && kr.width >= 8 * ems(k)) continue;
      let a = k, hit = null, rowW = 0;
      for (let up = 0; up < 4 && a.parentElement; up++, a = a.parentElement) {
        const P = a.parentElement;
        const pcs0 = getComputedStyle(P);
        const PIC = 'img, .pic, .thumb, .cover, .art, .ph, .home .recent > .rd:not(:has(.cover))';
        if ((pcs0.display.includes('grid') || /(auto|scroll)/.test(pcs0.overflowX)) && [...P.children].every(o => o.tagName === a.tagName && (o.matches(PIC) || o.querySelector(PIC)))) continue;
        const h = [...P.children].find(o => o !== a && (o instanceof SVGElement ? o.getClientRects().length > 0 : visible(o)) && !/(absolute|fixed)/.test(getComputedStyle(o).position) && (() => {
          const q = o.getBoundingClientRect();
          return q.width > 8 && Math.min(q.bottom, kr.bottom) - Math.max(q.top, kr.top) > 8 && (q.right <= kr.left + 1 || q.left >= kr.right - 1); })());
        if (h) { hit = h; const pcs = getComputedStyle(P); rowW = Math.max(rowW, P.getBoundingClientRect().width - parseFloat(pcs.paddingLeft) - parseFloat(pcs.paddingRight)); }
      }
      if (!hit) continue;
      if (Math.ceil(lines * kr.width / rowW - 0.05) >= lines || hit.matches('.guide > .gside')) continue;
      const key = name(k).split(' "')[0] + kr.width.toFixed(0);
      if (seenW.has(key)) continue;
      seenW.add(key);
      add('word-column', k, words + ' words on ' + lines + ' lines in ' + Math.round(kr.width) + 'px beside ' + name(hit).slice(0, 40));
    }
  }

  const seenQ = new Set();
  for (const k of main.querySelectorAll('*')) {
    if (!visible(k) || k.closest('button, a.btn, .btn, select, label.btn, .menu, .ctxmenu, svg')) continue;
    if (![...k.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 3)) continue;
    const em = ems(k) / opts.text, kr = k.getBoundingClientRect();
    if (kr.width >= 8 * em || textLines(k) < 3) continue;
    if (k.closest('[title]') && getComputedStyle(k).webkitLineClamp !== 'none') continue;
    if (/Superlongunbrokendeckname|Thisisanotherveryvery|Rampandlandfallsynergiesunbroken/.test(k.textContent)) continue;
    let a = k;
    for (let up = 0; up < 5 && a.parentElement && a !== main; up++, a = a.parentElement) {
      const P = a.parentElement, cs = getComputedStyle(P);
      if (!/(flex|grid)/.test(cs.display) || (cs.display.includes('flex') && cs.flexDirection.startsWith('column'))) continue;
      if (a.matches('.c, .deck')) break;
      const ar = a.getBoundingClientRect();
      const line = [...P.children].filter(o => visible(o) && !/(absolute|fixed)/.test(getComputedStyle(o).position) && (() => { const q = o.getBoundingClientRect();
        return Math.min(q.bottom, ar.bottom) - Math.max(q.top, ar.top) > 4; })());
      const pr = P.getBoundingClientRect();
      const inner = pr.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      const used = line.reduce((t, o) => { const q = o.getBoundingClientRect(); if (o === a) return t + q.width;
        const rg = document.createRange(); rg.selectNodeContents(o); const cw = rg.getBoundingClientRect().width;
        const ocs = getComputedStyle(o);
        return t + Math.min(q.width, cw + parseFloat(ocs.paddingLeft) + parseFloat(ocs.paddingRight) + parseFloat(ocs.borderLeftWidth) + parseFloat(ocs.borderRightWidth)); }, 0);
      const gap = (parseFloat(cs.columnGap) || 0) * Math.max(line.length - 1, 0);
      const empty = inner - used - gap;
      if (empty >= 8 * em) {
        const key = name(k).split(' "')[0];
        if (!seenQ.has(key)) { seenQ.add(key); add('squeezed-text', k, 'its words in a ' + Math.round(kr.width) + 'px column (' + textLines(k) + ' lines) while its row leaves ' + Math.round(empty) + 'px empty'); }
        break;
      }
    }
  }

  for (const ch of document.querySelectorAll('.curve, #curve, .chart, [class*=chart], .bars, .colors, #colors, .colours, svg.ch, .rv-chart, .mc, .histo')) {
    if (!visible(ch) || ch.parentElement.closest('.curve, #curve, .chart, [class*=chart], .bars, .colours')) continue;
    let clip = null;
    for (let a = ch; a && a !== document.documentElement; a = a.parentElement) {
      const ox = getComputedStyle(a).overflowX;
      if (/(hidden|clip|auto|scroll)/.test(ox)) { clip = a; break; }
    }
    const edge = clip ? (() => { const q = clip.getBoundingClientRect(); return {l: q.left + clip.clientLeft, r: q.left + clip.clientLeft + clip.clientWidth, scroll: /(auto|scroll)/.test(getComputedStyle(clip).overflowX) && clip.scrollWidth > clip.clientWidth + 1}; })()
      : {l: 0, r: vw, scroll: false};
    if (edge.scroll && faded(clip)) continue;
    if (edge.scroll) { add('chart-cut', ch, 'the chart scrolls sideways, ' + (clip.scrollWidth - clip.clientWidth) + 'px of it out of sight with no fade at the edge'); continue; }
    const inScroller = (e) => { for (let a = e.parentElement; a && a !== ch; a = a.parentElement) {
      if (/(auto|scroll)/.test(getComputedStyle(a).overflowX) && a.scrollWidth > a.clientWidth + 1 && faded(a)) return true; }
      return false; };
    const out = [...ch.querySelectorAll('*')].find(e => { if (!(e instanceof SVGElement) && !visible(e)) return false;
      if (inScroller(e)) return false;
      const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 && (q.right > edge.r + 1 || q.left < edge.l - 1); })
      || [...ch.querySelectorAll('*')].find(e => !(e instanceof SVGElement) && visible(e) && e.scrollWidth > e.clientWidth + 1 && /(hidden|clip)/.test(getComputedStyle(e).overflowX) && (e.innerText || '').trim());
    if (out) add('chart-cut', ch, 'a part of the chart (' + name(out).slice(0, 40) + ') is cut at its box\'s edge');
    const bars = [...ch.querySelectorAll('.bar, .b, rect, [class*=bar]')].filter(e => { const q = e.getBoundingClientRect(); return q.height > 4 && q.width > 0; });
    const thin = bars.find(e => e.getBoundingClientRect().width < 4 && bars.some(o => o.getBoundingClientRect().width >= 8));
    if (thin) add('chart-cut', ch, 'a bar squeezed to ' + Math.round(thin.getBoundingClientRect().width) + 'px');
    const track = [...ch.querySelectorAll('.track')].find(e => { const q = e.getBoundingClientRect(); return q.height > 0 && q.width < 3 * ems(ch) / opts.text; });
    if (track) add('chart-cut', track, 'a bar track squeezed to ' + Math.round(track.getBoundingClientRect().width) + 'px');
  }

  for (const dlg of document.querySelectorAll('[role=dialog], dialog[open], .sheet, .spanel.open, .mtgbox')) {
    if (!visible(dlg)) continue;
    for (const b of [dlg, ...dlg.querySelectorAll('*')]) {
      const cs = getComputedStyle(b);
      if (!/(auto|scroll)/.test(cs.overflowY) || b.scrollHeight <= b.clientHeight + 2 || !visible(b)) continue;
      if (b.matches('textarea, pre')) continue;
      const f = b.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea, .msel-btn');
      const lab = f && (f.labels && f.labels[0]);
      const fs = f && getComputedStyle(f), tall = f ? f.getBoundingClientRect().height : 0;
      const first = f && f.matches('textarea') ? Math.min(tall, 5 * (parseFloat(fs.lineHeight) || parseFloat(fs.fontSize) * 1.45)) : tall;
      const whole = f ? first + (lab ? lab.getBoundingClientRect().height : 0) : 2 * parseFloat(cs.lineHeight || 20);
      const held = dlg.matches('.mtgbox') && opts.text === 2;
      const need = held ? Math.min(whole, 3 * (parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.45)) : whole;
      if (b.clientHeight < need) { add('sheet-body', b, 'its body shows ' + b.clientHeight + 'px, less than one field and its label (' + Math.round(need) + 'px)'); break; }
      let pane = dlg;
      const dr = dlg.getBoundingClientRect();
      if (dr.height >= innerHeight - 1 && dr.width >= vw - 1) for (let a = b; a && a !== dlg; a = a.parentElement) pane = a;
      const pinnedH = Math.min(pane.getBoundingClientRect().height, innerHeight) - b.clientHeight;
      if (!held && b !== dlg && pinnedH > innerHeight / 3 + 1 && b.clientHeight < innerHeight / 3) { add('sheet-body', b, 'the pinned title and footer take ' + Math.round(pinnedH) + 'px of a ' + innerHeight + 'px window, leaving the body ' + b.clientHeight + 'px'); break; }
      const bot = b.getBoundingClientRect().top + b.clientTop + b.clientHeight;
      const cut = [...b.querySelectorAll('input:not([type=hidden]), select, textarea, .msel-btn, label, button')].find(e => { if (!visible(e)) return false;
        const q = e.getBoundingClientRect(); return q.top < bot - 2 && q.bottom > bot + 2; });
      if (cut && !faded(b)) { add('sheet-body', cut, 'cut by its sheet body\'s bottom edge with no fade'); break; }
    }
  }

  for (const pic of document.querySelectorAll('svg.i')) {
    if (visible(pic.parentElement) && pic.getClientRects().length) {
      const drawn = [...pic.children].some(e => e.tagName !== 'path' || (e.getAttribute('d') || '').trim());
      if (!drawn) add('no-pic', pic.parentElement, 'an empty picture');
      else if (pic.nextElementSibling && pic.nextElementSibling.matches('svg.i') && pic.nextElementSibling.innerHTML === pic.innerHTML && pic.closest('button, a')) add('no-pic', pic.parentElement, 'the same picture twice');
    }
  }

  const rail = document.querySelector('.tabbar');
  if (rail && visible(rail) && getComputedStyle(rail).flexDirection === 'column') {
    const act = rail.querySelector(':scope > a[aria-current=page]');
    if (act && visible(act)) {
      const ar = act.getBoundingClientRect(), ps = getComputedStyle(act, '::before');
      const top = ar.top + parseFloat(ps.top), h = parseFloat(ps.height), w = parseFloat(ps.width);
      const pill = {top, bottom: top + h, left: ar.left + ar.width / 2 - w / 2, right: ar.left + ar.width / 2 + w / 2};
      const ic = act.querySelector('svg'), lb = act.querySelector('.lbl');
      const icr = ic && ic.getBoundingClientRect();
      if (icr && (icr.top < pill.top - 1 || icr.bottom > pill.bottom + 1 || icr.left < pill.left - 1 || icr.right > pill.right + 1))
        add('rail-pill', act, 'its icon (' + Math.round(icr.top) + '..' + Math.round(icr.bottom) + ') is not inside the active pill (' + Math.round(pill.top) + '..' + Math.round(pill.bottom) + ')');
      if (lb && visible(lb)) { const lr = lb.getBoundingClientRect();
        if (lr.top < pill.bottom - 1 && lr.bottom > pill.bottom + 1) add('rail-pill', lb, 'the label crosses the active pill\'s lower edge'); }
    }
    const items = [...rail.querySelectorAll(':scope > a')].filter(visible).map(a => a.getBoundingClientRect());
    for (let i = 1; i < items.length; i++) if (items[i].top < items[i - 1].bottom - 1) { add('rail-pill', rail, 'two items overlap'); break; }
  }

  const navb = document.querySelector('.tabbar');
  if (navb && visible(navb)) {
    const tabs = [...navb.querySelectorAll(':scope > a, :scope > details.more > summary')].filter(visible);
    const gone = tabs.filter(t => { const l = t.querySelector('.lbl'); if (!l) return true;
      const q = l.getBoundingClientRect(); return q.width <= 1 || q.height <= 1 || getComputedStyle(l).clip !== 'auto' || getComputedStyle(l).visibility === 'hidden'; });
    const bottom = getComputedStyle(navb).flexDirection !== 'column';
    const named = tabs.filter(t => !gone.includes(t)).map(t => [t, t.querySelector('.lbl')]);
    const full = named.some(([t, l]) => l.getBoundingClientRect().width >= t.getBoundingClientRect().width * .9 - 2);
    for (const [t, l] of named) {
      const px = drawnSize(l), own = parseFloat(getComputedStyle(t).fontSize), was = +l.getAttribute('data-l0') || 0;
      if (opts.text > 1 && was && px < was * .99) { add('nav-label', l, 'its name is ' + px.toFixed(1) + 'px at ' + Math.round(opts.text * 100) + '% text and ' + was.toFixed(1) + 'px at 100%'); break; }
      if (px < own * .97 && !(bottom && full && opts.text > 1)) { add('nav-label', l, 'its name is ' + px.toFixed(1) + 'px where its tab has room for more (' + own.toFixed(1) + 'px)'); break; }
      if (Math.abs(px - drawnSize(named[0][1])) > .3) { add('nav-label', l, 'names of two sizes in one bar: ' + px.toFixed(1) + ' and ' + drawnSize(named[0][1]).toFixed(1) + 'px'); break; }
    }
    if (gone.length) add('nav-label', navb, gone.length + ' of ' + tabs.length + ' places show no name (' + (getComputedStyle(navb).flexDirection === 'column' ? 'rail' : 'bottom bar') + ')');
  }

  if (navb && visible(navb) && getComputedStyle(navb).flexDirection !== 'column') {
    const tabs = [...navb.querySelectorAll(':scope > a, :scope > details.more > summary')].filter(visible);
    const cx = tabs.map(t => { const i = t.querySelector('svg'); const q = (i || t).getBoundingClientRect(); return q.left + q.width / 2; });
    const gaps = cx.slice(1).map((x, i) => x - cx[i]);
    if (gaps.length && Math.max(...gaps) - Math.min(...gaps) > 2) add('nav-even', navb, 'icon centres ' + gaps.map(Math.round).join(', ') + ' px apart');
    const lr = tabs.map(t => { const l = t.querySelector('.lbl'); return l ? [l, l.getBoundingClientRect(), t.getBoundingClientRect()] : null; }).filter(Boolean);
    lr.forEach(([l, q, tb], i) => {
      const lh = parseFloat(getComputedStyle(l).lineHeight) || parseFloat(getComputedStyle(l).fontSize) * 1.2;
      const z = parseFloat(getComputedStyle(l).zoom) || 1;
      if (l.scrollWidth > l.clientWidth + 1 || q.left < tb.left - 1 || q.right > tb.right + 1) add('nav-even', l, '"' + l.textContent.trim() + '" cut: ' + Math.round(q.width) + ' px in a ' + Math.round(tb.width) + ' px tab');
      else if (q.height > lh * z * 1.5) add('nav-even', l, '"' + l.textContent.trim() + '" on two lines');
      if (i && q.left < lr[i - 1][1].right - 0.5) add('nav-even', l, '"' + l.textContent.trim() + '" overlaps its neighbour');
    });
  }

  {
    const path = location.pathname, here = location.pathname + location.search;
    for (const el of document.querySelectorAll('.sw-s')) {
      const host = el.parentElement, f = el.nextElementSibling;
      const full = f && f.classList.contains('sr-only') ? f.textContent : '';
      const ok = SHORT_OK.some(([re, a, b]) => new RegExp(re).test(re.includes('\\?') ? here : path) && a === full && b === el.textContent);
      if (!ok) add('short-word', host, '"' + el.textContent + '" for "' + full + '" is not an approved pair here');
      else if (!(+host.getAttribute('data-sw') > 1)) add('short-word', host, '"' + el.textContent + '" shows where "' + full + '" holds one line');
      if (el.getAttribute('aria-hidden') !== 'true') add('short-word', host, 'the short text is read out beside the full one');
    }
    for (const fld of document.querySelectorAll('input[data-full-ph], input[data-ph-full]')) {
      const fault = visible(fld) && hintFault(fld, '');
      if (fault) add('short-word', fld, 'hint "' + fld.placeholder + '" ' + fault);
    }
  }

  const tbar = document.querySelector('header.topbar');
  if (tbar && visible(tbar)) {
    const b = tbar.getBoundingClientRect(), seenB = new Set();
    for (const e of tbar.querySelectorAll('a, button, input, img, svg, summary, .avatar, [class*=avatar], .brand')) {
      if (!visible(e) || (e instanceof SVGElement && e.parentElement && e.parentElement.closest('svg'))) continue;
      if (e.closest('.menu, .ctxmenu, .suggest, [role=listbox]')) continue;
      const q = e.getBoundingClientRect();
      if (q.width < 4 || q.height < 4) continue;
      const over = Math.max(b.top - q.top, q.bottom - b.bottom);
      if (over <= 1) continue;
      const k = e.tagName + '.' + String(e.className.baseVal ?? e.className).split(' ')[0];
      if (seenB.has(k)) continue;
      seenB.add(k);
      add('bar-overflow', e, Math.round(over) + 'px past the top bar\'s edge (bar ' + Math.round(b.height) + 'px tall, it ' + Math.round(q.height) + 'px)');
    }
    const pieces = [...tbar.querySelectorAll('a, button, summary, input:not([type=hidden]), [role=button]')]
      .filter(e => visible(e) && !e.closest('.menu, .ctxmenu, .suggest, [role=listbox], [role=dialog]'))
      .map(e => e.closest('.ui-search, [role=search]') || e)
      .filter((e, i, all) => all.indexOf(e) === i && !all.some(o => o !== e && o.contains(e)))
      .map(e => [e, e.getBoundingClientRect()]).filter(([, q]) => q.width > 1 && q.height > 1)
      .sort((x, y) => x[1].left - y[1].left);
    for (let i = 0; i < pieces.length; i++) for (let j = i + 1; j < pieces.length; j++) {
      const [e, p] = pieces[i], [o, q] = pieces[j];
      if (Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) <= 2) { add('bar-overflow', o, 'the top bar stands on two rows: it is not beside ' + name(e)); i = pieces.length; break; }
      const gap = q.left - p.right;
      if (gap < -.5) add('bar-overflow', o, 'overlaps ' + name(e) + ' by ' + (-gap).toFixed(1) + 'px in the top bar');
      else if (j === i + 1 && gap < 7.95) add('bar-overflow', o, 'its tap box is ' + gap.toFixed(1) + 'px from ' + name(e) + ', not 8px');
    }
  }

  if (opts.text > 1) {
    const seenP = new Set();
    for (const el of document.querySelectorAll('[data-p0]')) {
      if (!visible(el)) continue;
      const [w0, h0] = el.getAttribute('data-p0').split(',').map(Number), r = el.getBoundingClientRect();
      if (Math.abs(r.width - w0) <= Math.max(1, w0 * 0.02) && Math.abs(r.height - h0) <= Math.max(1, h0 * 0.02)) continue;
      const k = el.tagName + '.' + [...el.classList].slice(0, 2).join('.') + '<' + (el.parentElement ? [...el.parentElement.classList].slice(0, 1).join('') : '');
      if (seenP.has(k)) continue;
      seenP.add(k);
      add('pic-grow', el, 'a card picture ' + Math.round(r.width) + 'x' + Math.round(r.height) + 'px at ' + Math.round(opts.text * 100) + '% text (' + Math.round(w0) + 'x' + Math.round(h0) + 'px at 100%)');
    }
  }

  { const twI = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); let tI; const seenI = new Set();
    while ((tI = twI.nextNode())) {
      const pe = tI.parentElement;
      if (!pe || !visible(pe) || pe.closest('pre, textarea, .sr-only')) continue;
      const re = /[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+/g; let m;
      while ((m = re.exec(tI.nodeValue))) {
        const rg = document.createRange(); rg.setStart(tI, m.index); rg.setEnd(tI, m.index + m[0].length);
        const rs = [...rg.getClientRects()].filter(q => q.width > 0);
        if (rs.length < 2 || Math.abs(rs[0].top - rs[rs.length - 1].top) <= 2) continue;
        const whole = rs.reduce((a, q) => a + q.width, 0);
        let box = pe; while (box && getComputedStyle(box).display === 'inline') box = box.parentElement;
        const cs = getComputedStyle(box), room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (whole > room + 1 || seenI.has(m[0])) continue;
        seenI.add(m[0]);
        add('id-break', pe, '"' + m[0] + '" (' + Math.round(whole) + ' of ' + Math.round(room) + 'px) drawn across two lines');
      }
    }
    for (const el of document.querySelectorAll(':has(> wbr)')) {
      if (!visible(el) || el.closest('textarea, .sr-only')) continue;
      const word = el.textContent.trim();
      if (!word || /\s/.test(word) || seenI.has(word)) continue;
      const rg = document.createRange(); rg.selectNodeContents(el);
      const rs = [...rg.getClientRects()].filter(q => q.width > 0);
      if (rs.length < 2 || Math.abs(rs[0].top - rs[rs.length - 1].top) <= 2) continue;
      const whole = rs.reduce((a, q) => a + q.width, 0);
      let box = el; while (box && /^(inline|contents)/.test(getComputedStyle(box).display) && box !== el.closest('.brk')) box = box.parentElement;
      if (box && box.matches('.brk')) { box = box.parentElement; while (box && /^(inline|contents)/.test(getComputedStyle(box).display)) box = box.parentElement; }
      const cs = getComputedStyle(box), room = box.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (whole > room - .5) continue;
      seenI.add(word);
      add('id-break', el, '"' + word + '" (' + Math.round(whole) + ' of ' + Math.round(room) + 'px) drawn across two lines at its break chances');
    } }

  {
    const tb = document.querySelector('header.topbar'), nav = document.querySelector('.tabbar');
    const tr = tb && visible(tb) ? tb.getBoundingClientRect() : null;
    const nr = nav && visible(nav) ? nav.getBoundingClientRect() : null;
    const bottomBar = nr && nr.top > innerHeight / 2 ? nr : null;
    for (const b of document.querySelectorAll('.mtgbox-scrim > .mtgbox, .cardview.open > .box, .printpick.open > *')) {
      if (!visible(b)) continue;
      const r = b.getBoundingClientRect();
      if (tr && r.top < tr.bottom - 1 && r.bottom > tr.top + 1) add('sheet-edge', b, 'its top ' + Math.round(r.top) + 'px crosses the top bar (ends ' + Math.round(tr.bottom) + 'px)');
      if (bottomBar && r.bottom > bottomBar.top + 1) add('sheet-edge', b, 'it runs ' + Math.round(r.bottom - bottomBar.top) + 'px under the bottom bar');
      const p = b.parentElement, m = getComputedStyle(b);
      const masked = (m.maskImage && m.maskImage !== 'none') || (m.webkitMaskImage && m.webkitMaskImage !== 'none');
      const pbg = rgb(getComputedStyle(p).backgroundColor);
      if (masked && !p.classList.contains('under') && !(pbg && (pbg.length < 4 || pbg[3] > .99)))
        add('sheet-edge', b, 'its faded end shows what is behind it');
      for (const c of b.querySelectorAll('button, a[href], input:not([type=hidden]), select, [role=button]')) {
        if (!visible(c) || inScroller(c)) continue;
        const cr = c.getBoundingClientRect();
        if (cr.right > r.right - b.clientLeft + .5 || cr.left < r.left + b.clientLeft - .5) {
          add('sheet-edge', c, 'cut at the box\'s side edge (' + Math.round(cr.left) + '-' + Math.round(cr.right) + ' in ' + Math.round(r.left) + '-' + Math.round(r.right) + ')'); break; }
      }
    }
  }

  for (const c of document.querySelectorAll(':is(h1, h2, h3) .cn')) {
    const wk = document.createTreeWalker(c.closest('h1, h2, h3'), NodeFilter.SHOW_TEXT);
    wk.currentNode = c;
    let t = wk.previousNode();
    while (t && (!t.nodeValue.trim() || !visible(t.parentElement) || t.parentElement.closest('.sr-only'))) t = wk.previousNode();
    if (!visible(c) || !t) continue;
    const rg = document.createRange(), v = t.nodeValue.replace(/\s+$/, '');
    const k = Math.max(v.lastIndexOf(' '), v.lastIndexOf('\u00a0')) + 1;
    rg.setStart(t, k); rg.setEnd(t, v.length);
    const cg = document.createRange(); cg.selectNodeContents(c);
    const w = rg.getBoundingClientRect(), cr = cg.getBoundingClientRect();
    if (cr.top < w.bottom - 2) continue;
    const h = c.closest('h1, h2, h3'), hs = getComputedStyle(h), hr = h.getBoundingClientRect();
    const line = hr.width - parseFloat(hs.paddingLeft) - parseFloat(hs.paddingRight);
    if (w.width + cr.width + 6 <= line) add('head-count', c, 'the count stands alone under "' + v.slice(k) + '" (' + Math.round(w.width + cr.width) + 'px of ' + Math.round(line) + 'px)');
  }

  for (const c of document.querySelectorAll('body > .card > .head > h1 + :is(.badge, .badges)')) {
    if (!visible(c)) continue;
    const h1 = c.previousElementSibling, tw = document.createTreeWalker(h1, NodeFilter.SHOW_TEXT);
    let t = null; for (let n = tw.nextNode(); n; n = tw.nextNode()) if (n.nodeValue.trim()) t = n;
    if (!t) continue;
    const rg = document.createRange(), v = t.nodeValue.replace(/\s+$/, '');
    const k = Math.max(v.lastIndexOf(' '), v.lastIndexOf('\u00a0')) + 1;
    rg.selectNodeContents(h1);
    const all = [...rg.getClientRects()], low = Math.max(...all.map(q => q.bottom)), last = all.filter(q => q.bottom > low - 3);
    const w = { width: Math.max(...last.map(q => q.right)) - Math.min(...last.map(q => q.left)), bottom: low }, cr = c.getBoundingClientRect();
    if (cr.top < w.bottom - 2) continue;
    const h = c.parentElement, hs = getComputedStyle(h), hr = h.getBoundingClientRect();
    const line = hr.width - parseFloat(hs.paddingLeft) - parseFloat(hs.paddingRight);
    if (w.width + cr.width + Math.max(10, parseFloat(getComputedStyle(c).fontSize) / 2 + 1) <= line) add('head-count', c, 'the count stands alone under "' + v.slice(k) + '" (' + Math.round(w.width + cr.width) + 'px of ' + Math.round(line) + 'px)');
  }

  for (const sm of document.querySelectorAll('summary:has(> :is(h2, h3)), .panel-head')) {
    if (!visible(sm) || sm.closest('.meta-below')) continue;
    const kids = [...sm.querySelectorAll(':scope > :not(h2, h3):not(:has(.n, .disc, .cn, [data-count])), :scope > * > :is(.n, .disc, .cn, [data-count])')]
      .filter(k => visible(k) && !k.matches(':is(h2, h3)'));
    const hd = sm.querySelector(':scope > :is(h2, h3)'); if (!hd) continue;
    for (const k of kids) {
      const r = k.getBoundingClientRect();
      const mates = [hd, ...kids].filter(o => { if (o === k) return false; const q = o.getBoundingClientRect();
        return Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > 2; });
      if (!mates.length && r.top > hd.getBoundingClientRect().top + 2) { add('head-count', k, 'alone on a line of its own under its heading'); break; }
    }
  }

  {
    const seenC = new Set();
    const tw = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const el = t.parentElement;
      if (!t.nodeValue.trim() || !el || seenC.has(el) || !visible(el) || inScroller(el) || el.closest('.sr-only, svg, select, option, textarea, .ph, .pic')) continue;
      seenC.add(el);
      { const er = el.getBoundingClientRect(); if (er.width <= 2 || er.height <= 2) continue; }
      const rg = document.createRange();
      const rr = [...el.childNodes].filter(n => n.nodeType === 3 && n.nodeValue.trim()).flatMap(n => { rg.selectNodeContents(n); return [...rg.getClientRects()]; }).filter(q => q.width > 0); if (!rr.length) continue;
      const right = Math.max(...rr.map(q => q.right)), left = Math.min(...rr.map(q => q.left));
      for (let a = el, i = 0; a && a !== document.body && i < 8; a = a.parentElement, i++) {
        const cs = getComputedStyle(a);
        if (!/(hidden|clip)/.test(cs.overflowX)) continue;
        if (a === el && (cs.display === 'inline' || cs.textOverflow === 'ellipsis')) continue;
        const ar = a.getBoundingClientRect();
        if (ar.width <= 2 && ar.height <= 2) break;
        if ((right > ar.right + 1 || left < ar.left - 1) && !faded(a)) { add('cut-text', el, 'words cut at the edge of ' + name(a).split(' "')[0] + ' (' + Math.round(right - ar.right) + 'px past)'); }
        break;
      }
    }
  }

  {
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const seenD = new Set();
    const wordsBefore = (t) => {
      let b = t.parentElement, flow = null;
      const inl = (e) => /^(inline|contents)/.test(getComputedStyle(e).display);
      while (b && b !== document.body) {
        flow = b;
        const up = b.parentElement, ucs = getComputedStyle(up);
        if (!inl(b) && !(ucs.display.includes('flex') && !ucs.flexDirection.startsWith('column'))) break;
        b = up;
      }
      const wk = document.createTreeWalker(flow, NodeFilter.SHOW_TEXT);
      wk.currentNode = t;
      for (let n = wk.previousNode(); n; n = wk.previousNode()) {
        if (!n.nodeValue.trim() || !visible(n.parentElement) || n.parentElement.closest('.sr-only')) continue;
        const rg = document.createRange(); rg.selectNodeContents(n);
        return [...rg.getClientRects()].filter(q => q.width > 1).pop() || null;
      }
      return null;
    };
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const v = t.nodeValue, el = t.parentElement;
      if (!el || v.indexOf('·') < 0 || seenD.has(el) || !visible(el) || el.closest('.sr-only, option, select')) continue;
      for (let i = v.indexOf('·'); i >= 0; i = v.indexOf('·', i + 1)) {
        const rg = document.createRange(); rg.setStart(t, i); rg.setEnd(t, i + 1);
        const r = rg.getBoundingClientRect(); if (!r.width) continue;
        const pr = document.createRange(); pr.setStart(t, 0); pr.setEnd(t, i);
        const prevLine = [...pr.getClientRects()].filter(q => q.width > 0).pop() || wordsBefore(t);
        if (!prevLine) continue;
        if (prevLine.bottom <= r.top + 2) { seenD.add(el); add('dot-start', el, 'a "·" starts a line: "' + v.slice(i, i + 24).trim() + '"'); break; }
      }
    }
  }

  {
    const st = { beside: [], under: [] };
    for (const r of document.querySelectorAll('.ygrp .rows > .yrow')) {
      const row = r.matches('details') ? r.querySelector(':scope > summary') : r;
      const v = row && row.querySelector(':scope > .val'), l = row && row.querySelector(':scope > .lbl');
      if (!v || !l || !visible(v) || !visible(l) || !v.textContent.trim() || /^\d[\d,]*$/.test(v.textContent.trim())) continue;
      const vr = v.getBoundingClientRect(), lr = l.getBoundingClientRect();
      (vr.top >= lr.bottom - 2 ? st.under : st.beside).push(r);
    }
    if (st.beside.length && st.under.length) add('row-mix', st.under[0], st.under.length + ' row(s) with the value under the label, ' + st.beside.length + ' beside it');
  }

  {
    const bar = document.querySelector('header.topbar .wrap'), m = document.querySelector('header.topbar .brand .mark');
    if (bar && m && visible(bar)) {
      const br = bar.getBoundingClientRect(), mr = m.getBoundingClientRect(), bc = m.closest('.brand').getBoundingClientRect();
      const inside = mr.width > 4 && mr.top >= br.top - 1 && mr.bottom <= br.bottom + 1 && mr.left >= bc.left - 1 && mr.right <= bc.right + 1;
      if (!inside) add('brand-mark', m, 'the logo is not drawn in the top bar (' + Math.round(mr.top - br.top) + 'px from its top)');
      else if (Math.abs((mr.top + mr.bottom) / 2 - (br.top + br.bottom) / 2) > 4) add('brand-mark', m, 'the logo sits ' + Math.round(mr.top - br.top) + 'px from the bar\'s top, off its middle');
    }
  }

  for (const k of document.querySelectorAll('.kebab')) {
    if (!visible(k) || k.closest('.menu, .ctxmenu, [hidden]')) continue;
    if (['absolute', 'fixed'].includes(getComputedStyle(k).position)) continue;
    const kr = k.getBoundingClientRect(); if (kr.width < 8) continue;
    let box = k.parentElement;
    while (box && box.parentElement && box !== document.body && box.getBoundingClientRect().width < kr.width * 3) box = box.parentElement;
    const over = (q) => q.width >= 2 && q.height >= 2 && Math.min(q.bottom, kr.bottom) - Math.max(q.top, kr.top) > Math.min(q.height, kr.height) * .5;
    let beside = false;
    const tw = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t && !beside; t = tw.nextNode()) {
      if (!t.nodeValue.trim() || k.contains(t) || !visible(t.parentElement) || t.parentElement.closest('.sr-only')) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      beside = [...rg.getClientRects()].some(over);
    }
    if (!beside) beside = [...box.querySelectorAll('button, a, input, select, img, svg, label, .pill')].some(e => {
      if (e === k || k.contains(e) || e.contains(k)) return false;
      if (!(e instanceof SVGElement) && !visible(e)) return false;
      const q = e.getBoundingClientRect();
      return q.height <= kr.height * 3 && over(q);
    });
    for (const c of [k.parentElement, box]) { const bb = c.getBoundingClientRect();
      if (!beside && bb.width >= kr.width && Math.abs((kr.left + kr.right) / 2 - (bb.left + bb.right) / 2) <= 12) beside = true; }
    if (!beside) add('lone-kebab', k, 'alone on a line of its own, nothing beside it');
  }

  for (const g of document.querySelectorAll('.glue, .hyw, .brk')) {
    if (g.matches('.rbar > .brk') || !g.textContent.trim()) continue;
    const d = getComputedStyle(g).display, want = g.classList.contains('glue') ? 'inline' : 'inline-block';
    if (d === 'none' && g.textContent.trim()) { add('glue-inline', g.parentElement || g, 'a word hidden: "' + g.textContent.slice(0, 24) + '"'); continue; }
    if (!visible(g)) continue;
    if (d !== want) add('glue-inline', g, 'a kept-together run drawn as ' + d + ': "' + g.textContent.slice(0, 24) + '"');
  }

  const cellDrawn = (e) => {
    if (e && getComputedStyle(e).display === 'contents') return [...e.children].some(cellDrawn);
    if (e && !e.checkVisibility({ opacityProperty: true })) return false;
    if (!e || !e.getClientRects().length || getComputedStyle(e).visibility === 'hidden' || e.getBoundingClientRect().width <= 1) return false;
    if ([...e.querySelectorAll('svg, img, input:not([type=hidden])')].some(visible)) return true;
    const wk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), rg = document.createRange();
    for (let t = wk.nextNode(); t; t = wk.nextNode()) {
      if (!t.nodeValue.trim() || getComputedStyle(t.parentElement).visibility === 'hidden') continue;
      rg.selectNodeContents(t);
      if (rg.getBoundingClientRect().height > 1 && rg.getBoundingClientRect().width > 1) return true;
    }
    return false;
  };
  const namedCells = (hd, rows, deck) => {
    const heads = [...hd.children].filter((h) => h.textContent.trim() && !h.matches('.sr-only') && !h.querySelector(':scope > .sr-only:only-child'));
    const own = (h, i) => (deck ? [...h.classList][0] || (i === 1 ? 'n' : '') : '');
    return rows.filter(visible).every((r) => heads.every((h, n) => {
      const at = [...hd.children].indexOf(h), key = own(h, at), c = deck && key ? r.querySelector('.' + key) : r.children[at];
      if (!c || !cellDrawn(c)) return true;
      const cel = c.matches('.cel') ? c : c.closest('.cel') || c.querySelector(':scope > .cel'), cl = cel && cel.querySelector(':scope > .cl');
      if (!cel) return deck ? key === 'n' : n === 0;
      return !!cl && cellDrawn(cl) && cl.textContent.trim().toLowerCase() === h.textContent.trim().toLowerCase();
    }));
  };
  for (const box of document.querySelectorAll('.ui-table.stk:not(.act-table)')) {
    const hd = box.querySelector(':scope > .th, :scope > .tr.th');
    if (!visible(box) || !hd || cellDrawn(hd)) continue;
    if (!namedCells(hd, [...box.querySelectorAll(':scope > .tr, :scope > * > .tr')].filter((r) => r !== hd && !r.matches('.th')), false)) add('table-cols', box, 'the column header is hidden and a value has no name of its own');
  }
  const seeThrough = (c) => c === 'transparent' || /^rgba\(.*, 0\)$/.test(c) || /\/ 0\)$/.test(c);
  const labelSeen = (t) => {
    const q = t.getBoundingClientRect();
    if (!t.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || q.width < 1 || q.height < 1) return false;
    const cs = getComputedStyle(t);
    const filled = parseFloat(cs.fillOpacity) > 0 && !seeThrough(cs.fill) && cs.fill !== 'none';
    const outlined = parseFloat(cs.strokeOpacity) > 0 && parseFloat(cs.strokeWidth) > 0 && !seeThrough(cs.stroke) && cs.stroke !== 'none';
    return parseFloat(cs.fontSize) > 0 && (filled || outlined);
  };
  for (const svg of document.querySelectorAll('.chart svg')) {
    if (!svg.getClientRects().length) continue;
    const gone = [...svg.querySelectorAll('text')].filter((t) => t.textContent.trim() && !labelSeen(t));
    if (gone.length) add('chart-label', svg, gone.length + ' of its labels are hidden: ' + gone.map((t) => t.textContent.trim()).slice(0, 6).join(', '));
  }
  const bare = (t, side) => {
    const said = t.replace(/\s+/g, ' ').trim();
    return /^[(\[]?(none|nothing|empty)[)\].]?( ?0)?$/i.test(said) || side && /^(n\/a|0|-|–|—)( ?0)?$/i.test(said);
  };
  for (const t of main.querySelectorAll('.ui-table, table, [role=list], ul, ol, .cmp-col p, .cmp-col .ui-empty')) {
    if (!visible(t) || t.matches('p') && t.closest('.ui-table, table, ul, ol, .ui-empty')) continue;
    const said = [...t.querySelectorAll('.tr, tr, li')].filter((r) => !r.matches('.th') && !r.querySelector('th') && visible(r) && r.innerText.trim());
    const all = said.length ? said.map((r) => r.innerText).join(' ') : t.innerText;
    if (bare(all, !!t.closest('.cmp-col'))) add('empty-side', t, 'an empty list says only "' + all.replace(/\s+/g, ' ').trim() + '", not in words what is empty');
  }

  for (const dv of document.querySelectorAll('.deckview.table')) {
    if (!visible(dv)) continue;
    const ths = [...dv.querySelectorAll('ul.rows > .th')], mvs = [...dv.querySelectorAll('ul.rows > .row .mv')];
    const drawn = (e) => e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden';
    if (ths.length && !ths.some(drawn) && !ths.every((th) => namedCells(th, [...th.parentElement.querySelectorAll(':scope > .row')], true))) add('table-cols', dv, 'the column header is hidden');
    if (mvs.length && !mvs.some(drawn)) add('table-cols', dv, 'the MV column is hidden');
  }
  const cellAt = (row, at) => {
    let i = 0;
    for (const c of row.children) { if (at < i + (c.colSpan || 1)) return i === at && (c.colSpan || 1) === 1 ? c : null; i += c.colSpan || 1; }
    return null;
  };
  const HEADS = '.deckview.table ul.rows > .th, .ui-table > .th, .ui-table > .tr.th, table tr:has(> th[scope=col]), table thead > tr, table tr:has(> th + th):not(:has(> td))';
  for (const hd of new Set(document.querySelectorAll(HEADS))) {
    if (!hd.getClientRects().length) continue;
    const heads = [...hd.children].filter(h => h.textContent.trim() && !h.classList.contains('sr-only') && !h.querySelector(':scope > .sr-only:only-child'));
    if (!heads.some(cellDrawn)) continue;
    const box = hd.closest('table, .ui-table, ul.rows');
    const rows = [...box.querySelectorAll('tr, .tr, .row')].filter(r => r !== hd && !r.matches('.th') && !r.querySelector(':scope > th[scope=col], :scope > th + th') && r.closest('table, .ui-table, ul.rows') === box && visible(r));
    const deck = hd.matches('.deckview.table ul.rows > .th');
    for (const h of heads) {
      const key = deck && [...h.classList][0], i = [...hd.children].slice(0, [...hd.children].indexOf(h)).reduce((n, c) => n + (c.colSpan || 1), 0);
      if ((deck && !key) || h.colSpan > 1) continue;
      const cells = rows.map(r => key ? r.querySelector('.' + key) : cellAt(r, i)).filter(c => c && (c.textContent.trim() || c.querySelector('svg, img, input:not([type=hidden])')));
      if (!cells.length || cells.some(cellDrawn) === cellDrawn(h)) continue;
      const title = h.textContent.trim().toLowerCase();
      if (!cellDrawn(h) && cells.filter(cellDrawn).every((c) => {
        const own = c.matches('.cel') && c.querySelector(':scope > .cl');
        return own && cellDrawn(own) && own.textContent.trim().toLowerCase() === title;
      })) continue;
      add('table-cols', h, 'the column "' + h.textContent.trim() + '" ' + (cellDrawn(h) ? 'has its header and hides its values' : 'shows its values and hides its header'));
    }
  }

  const inked = (e) => { const c = getComputedStyle(e); return cellDrawn(e) && parseFloat(c.opacity) > .5 && !seeThrough(c.color); };
  const wordsBox = (e) => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); };
  for (const ul of document.querySelectorAll('.deckview.table ul.rows')) {
    const th = ul.querySelector(':scope > .th');
    if (!visible(ul) || !th) continue;
    const told = new Set(), tell = (el, msg) => { if (!told.has(msg)) { told.add(msg); add('table-cols', el, msg); } };
    for (const h of [...th.children].filter(inked)) {
      const word = h.textContent.trim(), key = [...h.classList][0] || (h === th.children[1] ? 'n' : ''), hb = wordsBox(h), tb = th.getBoundingClientRect(), own = h.getBoundingClientRect();
      const clips = getComputedStyle(h).overflowX !== 'visible' && (hb.right > own.right + 1 || hb.left < own.left - 1);
      if (!word) continue;
      if (hb.top < tb.top - 1 || hb.bottom > tb.bottom + 1 || hb.right > innerWidth + 1 || clips) tell(h, 'the label "' + word + '" is cut');
      if (!key) continue;
      for (const v of ul.querySelectorAll(':scope > .row > .' + key)) {
        if (!inked(v)) continue;
        const a = h.getBoundingClientRect(), b = v.getBoundingClientRect();
        if (Math.abs(a.left - b.left) > 1 && Math.abs(a.right - b.right) > 1) { tell(v, 'the value of "' + word + '" is not under its label'); break; }
      }
    }
    for (const line of ul.querySelectorAll(':scope > .th, :scope > .row')) {
      const parts = [...line.children].filter(e => inked(e) && e.textContent.trim() && getComputedStyle(e).position !== 'absolute').map(e => [e, wordsBox(e)]);
      parts.forEach(([x, a], i) => parts.slice(i + 1).forEach(([y, b]) => {
        if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 2 && b.top < a.bottom - 2)
          tell(x, 'its ' + (x.classList[0] || 'name') + ' lies over its ' + (y.classList[0] || 'name'));
      }));
    }
  }

  for (const row of document.querySelectorAll(':has(> .kebab)')) {
    const dots = row.querySelector(':scope > .kebab'), dr = dots.getBoundingClientRect();
    if (!visible(dots)) continue;
    const chev = [...row.querySelectorAll('.chev')].find(e => { const q = e.getBoundingClientRect();
      return q.width > 1 && getComputedStyle(e).visibility !== 'hidden' && !dots.contains(e) && e.closest(':has(> .kebab)') === row && q.right <= dr.left + 2 && (row.matches('.mm-item') || dr.left - q.right < 48) && q.bottom > dr.top - 48 && q.top < dr.bottom + 48; });
    if (!chev) continue;
    const mid = (e) => { const q = e.getBoundingClientRect(); return (q.top + q.bottom) / 2; }, off = mid(chev) - mid(dots);
    if (Math.abs(off) > 1) add('row-end', dots, 'the arrow and the menu button at the end of its row are ' + Math.abs(off).toFixed(1) + 'px off one line');
  }

  for (const b of document.querySelectorAll('.set-row .set-badge')) {
    const n = b.closest('.set-row').querySelector('.set-label');
    if (n && visible(b) && visible(n) && b.getBoundingClientRect().top < n.getBoundingClientRect().bottom - 1) { add('badge-beside', b, 'its badge stands beside the name, not under it'); break; }
  }

  const edged = (e) => {
    const c = getComputedStyle(e);
    if (!visible(e) || seeThrough(c.backgroundColor)) return false;
    const sides = ['Top', 'Right', 'Bottom', 'Left'].filter(x => parseFloat(c['border' + x + 'Width']) > 0 && c['border' + x + 'Style'] !== 'none' && !seeThrough(c['border' + x + 'Color']));
    return sides.length > 2 || (c.outlineStyle !== 'none' && parseFloat(c.outlineWidth) > 0 && !seeThrough(c.outlineColor)) || (c.boxShadow !== 'none' && !/^rgba\(\d+, \d+, \d+, 0\)/.test(c.boxShadow));
  };
  const CONTROL = 'button, a, input, select, textarea, summary, label, [role=button], [role=tablist], [role=group]';
  for (const p of document.querySelectorAll('.panel, .card, .ui-card')) {
    if (!edged(p)) continue;
    const inner = [...p.querySelectorAll('div, section, article, aside, ul, ol, details, fieldset, table')]
      .find(e => !e.closest(CONTROL) && e.children.length && edged(e));
    if (inner) { add('panel-in-panel', inner, 'a box with an edge inside ' + name(p)); break; }
  }

  for (const e of document.querySelectorAll('[class*=empty]:not(.ui-empty):not(:has(*))')) {
    if (!visible(e) || !e.textContent.trim() || e.closest('.ui-empty, .ctxmenu, .mtgmenu, select')) continue;
    add('bare-empty', e, 'an empty state drawn as a bare line: "' + e.textContent.trim().slice(0, 40) + '"');
  }

  for (const h of document.querySelectorAll('.ui-head')) {
    const t = h.querySelector(':scope > h1'), sub = h.querySelector(':scope > .ui-sub'),
      a = h.querySelector(':scope > .acts, :scope > .al-acts');
    if (!t || !sub || !a || !visible(a) || !visible(sub)) continue;
    const tr = t.getBoundingClientRect(), ar = a.getBoundingClientRect(), sr = sub.getBoundingClientRect();
    if (ar.top >= tr.bottom - 2 && sr.top >= ar.bottom - 2) add('head-order', sub, 'the purpose line sits under the actions, which have a line of their own');
  }

  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('.tabbar, header.topbar, nav, .ctxmenu, .mtgmenu, details.dd, select, textarea, pre, .ui-table')) continue;
    const cs = getComputedStyle(e);
    if (!/(auto|scroll)/.test(cs.overflowY) || e.scrollHeight <= e.clientHeight + 8 || e.clientHeight < 40) continue;
    if (e === document.scrollingElement || !visible(e)) continue;
    if (e.matches('.mtgbox-scrim, .cardview, .printpick')) continue;
    const more = e.scrollTop + e.clientHeight < e.scrollHeight - 1;
    if (more && !faded(e) && !e.classList.contains('more-end'))
      add('scroll-cue', e, 'scrolls inside ' + e.clientHeight + 'px with ' + (e.scrollHeight - e.clientHeight - Math.round(e.scrollTop)) + 'px more below and no fade');
  }

  for (const t of document.querySelectorAll('textarea:not(.oneline)')) {
    if (!visible(t) || t.scrollHeight <= t.clientHeight + 8) continue;
    if (t.scrollTop + t.clientHeight >= t.scrollHeight - 1) continue;
    const w = t.parentElement;
    if (w && w.classList.contains('more-end') && /gradient/.test(getComputedStyle(w, '::after').backgroundImage)) continue;
    add('scroll-cue', t, 'a text box scrolls inside ' + t.clientHeight + 'px with ' + (t.scrollHeight - t.clientHeight - Math.round(t.scrollTop)) + 'px more below and no fade');
  }

  for (const f of document.querySelectorAll('input:is([type=text], [type=email], [type=url], :not([type])):not([readonly])')) {
    if (!visible(f) || !f.value || f.matches('[type=search], [role=combobox]') || f.closest('.sr-only')) continue;
    if (f.scrollWidth > f.clientWidth + 1) add('value-cut', f, 'shows ' + f.clientWidth + ' of its value\'s ' + f.scrollWidth + ' px');
  }

  for (const f of document.querySelectorAll('textarea.oneline')) {
    if (!visible(f) || !f.value || f.closest('.sr-only')) continue;
    if (f.scrollWidth > f.clientWidth + 1 || f.scrollHeight > f.clientHeight + 2)
      add('value-cut', f, 'shows ' + f.clientWidth + 'x' + f.clientHeight + ' of its value\'s ' + f.scrollWidth + 'x' + f.scrollHeight + ' px');
  }

  const more = document.querySelector('.topbar nav.site .navmore');
  if (more && visible(more) && !document.body.classList.contains('navrail') && vw >= 1280)
    add('topbar-more', more, 'the top bar folds places into More ▾ instead of handing them to the rail');

  for (const row of document.querySelectorAll('.ui-chips, .chips, .chiprow, .chip-row')) {
    if (!visible(row) || row.closest('.menu, .ctxmenu')) continue;
    const kids = [...row.children].filter(visible);
    if (kids.length < 2) continue;
    if (!kids.some(k => k.matches('button, a, label, input, [role=button]') || k.querySelector('button, a, input'))) continue;
    if (kids.some(k => k.matches('.ui-seg, .sizeseg, .budget, .segc'))) continue;
    const tops = new Set(kids.map(k => Math.round(k.getBoundingClientRect().top / 6)));
    if (tops.size > 1) { add('chip-wrap', row, kids.length + ' chips on ' + tops.size + ' lines'); continue; }
    if (row.scrollWidth > row.clientWidth) {
      const ox = getComputedStyle(row).overflowX;
      if (!/(auto|scroll)/.test(ox)) add('chip-wrap', row, 'chips cut at the row\'s edge: the row does not scroll');
      else if (!faded(row) && !row.classList.contains('more-end') && !row.classList.contains('more-start')) add('chip-wrap', row, 'a scrolling chip row with no fade at its end');
    }
  }

  const segs = [...document.querySelectorAll('.ui-seg, .sizeseg, .budget, .segc')].filter(s => visible(s) && !s.parentElement.closest('.ui-seg, .sizeseg, .budget, .segc'));
  for (const sg of segs) {
    const parts = [...sg.children].filter(visible);
    if (parts.length < 2) continue;
    const sr = sg.getBoundingClientRect();
    const own = parts.reduce((t, p) => { const cs = getComputedStyle(p), rg = document.createRange(); rg.selectNodeContents(p);
      const iw = Math.max(rg.getBoundingClientRect().width, ...[...p.querySelectorAll('svg')].map(s => s.getBoundingClientRect().width));
      return t + Math.max(iw + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight), parseFloat(cs.minWidth) || 0, 44); }, 0);
    if (vw >= 600 && !sg.matches('.hubseg') && sr.width > own + 24 * parts.length + 16) add('seg-width', sg, 'stretched to ' + Math.round(sr.width) + 'px for parts ' + Math.round(own) + 'px wide');
    if (sr.height < 43.5 * Math.min(1, opts.text) - 1) add('seg-width', sg, Math.round(sr.height) + 'px tall, under the control height');
    if (sg.scrollWidth > sg.clientWidth + 1) add('seg-width', sg, 'its parts cut at its edge (' + Math.round(sg.scrollWidth) + 'px of parts in ' + Math.round(sg.clientWidth) + 'px)');
    else for (const p of parts) { const pr = p.getBoundingClientRect();
      if (pr.left < sr.left - 1 || pr.right > sr.right + 1) { add('seg-width', sg, 'a part reaches past its edge'); break; } }
  }
  for (const sg of [...document.querySelectorAll('.hubseg[role=tablist], .ui-chips:has(> :is(.ui-seg,.sizeseg,.budget,.segc))')].filter(e => visible(e) && !e.matches('.scan .hubseg.tabs:not(.segc)'))) {
    if (sg.scrollWidth > sg.clientWidth + 1) add('seg-width', sg, 'its parts cut at its edge (' + Math.round(sg.scrollWidth) + 'px of parts in ' + Math.round(sg.clientWidth) + 'px)');
  }
  for (let i = 0; i < segs.length; i++) for (let j = i + 1; j < segs.length; j++) {
    const lay = (e) => e.closest('dialog, [role=dialog], .mtgbox') || main;
    if (lay(segs[i]) !== lay(segs[j])) continue;
    const a = segs[i].getBoundingClientRect(), b = segs[j].getBoundingClientRect();
    if (Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > Math.min(a.height, b.height) * .5 && Math.abs(a.height - b.height) > 2)
      { add('seg-width', segs[j], 'beside a switch ' + Math.round(a.height) + 'px tall it is ' + Math.round(b.height) + 'px'); i = segs.length; break; }
  }

  for (const g of main.querySelectorAll('*')) {
    const cs = getComputedStyle(g);
    if (!cs.display.includes('flex') || cs.flexDirection.startsWith('column') || !visible(g) || pinned(g) && !g.matches('.sticky, [class*=bar]')) continue;
    const kids = [...g.children].filter(visible);
    if (kids.length < 2 || !kids.every(k => k.matches('button, a.btn, .btn, label.btn, [role=button]'))) continue;
    const rs = kids.map(k => k.getBoundingClientRect());
    if (new Set(rs.map(r => Math.round(r.top / 6))).size > 1) continue;
    let box = g;
    const L = Math.min(...rs.map(r => r.left)), R = Math.max(...rs.map(r => r.right));
    while (box && box !== main && box.getBoundingClientRect().width < (R - L) * 1.3) box = box.parentElement;
    if (!box) continue;
    let atL = false, atR = false, mid = false, bl = 0, br = 0;
    let scrolls = false;
    for (let c = g; c; c = c.parentElement) {
      const ox = getComputedStyle(c).overflowX;
      if ((ox === 'auto' || ox === 'scroll') && c.scrollWidth > c.clientWidth + 1) scrolls = true;
      const sib = [c.previousElementSibling, c.nextElementSibling];
      const band = (e) => { if (!e || !visible(e)) return null; const q = e.getBoundingClientRect();
        return Math.min(q.bottom, rs[0].bottom) - Math.max(q.top, rs[0].top) > 4 ? q : null; };
      const p = band(sib[0]), n = band(sib[1]);
      if (p && L - p.right >= -1 && L - p.right <= 24) atL = true;
      if (n && n.left - R >= -1 && n.left - R <= 24) atR = true;
      if (c === box) break;
    }
    if (scrolls) continue;
    for (let a = box === g ? g : g.parentElement; a; a = a.parentElement) {
      const acs = getComputedStyle(a), a0 = a.getBoundingClientRect();
      bl = a0.left + parseFloat(acs.paddingLeft) + parseFloat(acs.borderLeftWidth);
      br = a0.right - parseFloat(acs.paddingRight) - parseFloat(acs.borderRightWidth);
      atL = atL || Math.abs(L - bl) <= 12; atR = atR || Math.abs(br - R) <= 12;
      mid = mid || Math.abs((L + R) / 2 - (bl + br) / 2) <= 12;
      if (a === box) break;
    }
    if (!atL && !atR && !mid) add('off-centre-group', kids[0], 'a group of ' + kids.length + ' controls ' + Math.round(L - bl) + 'px from the left and ' + Math.round(br - R) + 'px from the right of its box');
  }

  meas.remove();
  return out;
}"""
)


MENU_FIND = (
    "() => {"
    + _COMMON
    + r"""
  document.querySelectorAll('[data-um-t]').forEach(e => e.removeAttribute('data-um-t'));
  const POPS = '.ctxmenu,.menu,[role=menu],[role=listbox],[role=dialog],dialog[open],.sheet';
  document.querySelectorAll(POPS).forEach(e => { if (visible(e)) e.setAttribute('data-um-pre', ''); });
  const sel = 'details.dd > summary, .kebab, [aria-haspopup]:not([aria-haspopup=false]):not(input):not([role=combobox])';
  const seen = {}, ids = [];
  const modal = [...document.querySelectorAll('[aria-modal=true],dialog[open],.mtgbox')].find(visible);
  let n = 0;
  for (const t of document.querySelectorAll(sel)) {
    if (!visible(t) || t.disabled || t.closest(POPS)) continue;
    if (modal && !modal.contains(t)) continue;
    if (t.tagName === 'SUMMARY' && t.parentElement.open) continue;
    const up = t.parentElement && t.parentElement.closest('[class]');
    const sig = t.tagName + '.' + [...t.classList].sort().join('.') + '|' + (t.getAttribute('aria-haspopup') || '')
      + '|' + (up ? [...up.classList].sort().join('.') : '');
    if ((seen[sig] = (seen[sig] || 0) + 1) > 2) continue;
    t.setAttribute('data-um-t', String(n));
    ids.push(n++);
    if (n >= 16) break;
  }
  return ids;
}"""
)

MENU_CHECK = (
    "(i) => {"
    + _COMMON
    + r"""
  const t = document.querySelector('[data-um-t="' + i + '"]');
  if (!t) return {gone: true};
  const vh = window.innerHeight;
  const POPS = '.ctxmenu,.menu,[role=menu],[role=listbox],[role=dialog],dialog[open],.sheet';
  let pop = null;
  if (t.tagName === 'SUMMARY' && t.parentElement.open) {
    pop = [...t.parentElement.children].find(c => c !== t && visible(c)) || null;
  } else {
    let best = 0;
    for (const e of document.querySelectorAll(POPS)) {
      if (e.hasAttribute('data-um-pre') || e.contains(t) || !visible(e)) continue;
      if (e.parentElement && e.parentElement.closest(POPS) && !e.parentElement.closest('[data-um-pre]')) continue;
      const r = e.getBoundingClientRect(), a = r.width * r.height;
      if (a > best) { best = a; pop = e; }
    }
  }
  if (!pop) return null;
  const tr = t.getBoundingClientRect(), pr = pop.getBoundingClientRect();
  const fixed = pinned(pop);
  const r = (v) => Math.round(v);
  const sheet = pr.width >= vw - 34;
  const dialog = !sheet && (pop.getAttribute('role') === 'dialog' || pop.tagName === 'DIALOG');
  if (pr.left < -1 || pr.right > vw + 1)
    add('menu-clip', t, 'its panel runs off the ' + (pr.left < -1 ? 'left' : 'right') + ' edge by '
      + r(pr.left < -1 ? -pr.left : pr.right - vw) + 'px');
  if (fixed ? pr.bottom > vh + 1 : pr.bottom + scrollY > document.documentElement.scrollHeight + 1)
    add('menu-clip', t, 'its panel runs off the bottom by ' + r(fixed ? pr.bottom - vh : pr.bottom + scrollY - document.documentElement.scrollHeight) + 'px');
  if (fixed && pr.top < -1) add('menu-clip', t, 'its panel runs off the top by ' + r(-pr.top) + 'px');
  if (!sheet && !dialog) {
    const below = pr.top >= tr.bottom - 1, above = pr.bottom <= tr.top + 1;
    const xOver = Math.min(pr.right, tr.right) - Math.max(pr.left, tr.left);
    const head = (document.querySelector('.topbar') || t).getBoundingClientRect().height;
    const fits = pr.height <= Math.max(tr.top - head, vh - tr.bottom) - 13;
    if (!below && !above && xOver > 2 && (fits || !fixed))
      add('menu-covers', t, 'its panel covers its own button (' + [pr.height, tr.top, vh - tr.bottom].map(r) + ')');
    const gap = below ? pr.top - tr.bottom : above ? tr.top - pr.bottom : 0;
    if (gap > 12) add('menu-detached', t, 'its panel opens ' + r(gap) + 'px away from the button');
    const dl = Math.abs(pr.left - tr.left), dr = Math.abs(pr.right - tr.right);
    const edge = pr.left <= 17 || pr.right >= vw - 17;
    if (Math.min(dl, dr) > 2 && !(edge && xOver > 0))
      add('menu-misaligned', t, 'its panel lines up with neither edge of the button ('
        + r(pr.left - tr.left) + 'px left, ' + r(pr.right - tr.right) + 'px right)');
  }
  const items = [...pop.querySelectorAll('[role=menuitem],[role=option],[role=menuitemradio],[role=menuitemcheckbox],:scope > a,:scope > button,:scope > form > button,:scope > .item')]
    .filter(e => visible(e) && e.getBoundingClientRect().width >= pr.width * .6);
  const starts = [];
  for (const it of items) {
    const w = document.createTreeWalker(it, NodeFilter.SHOW_TEXT, {acceptNode: (n) => n.data.trim() && visible(n.parentElement) ? 1 : 3});
    const n = w.nextNode();
    if (!n) continue;
    const rg = document.createRange();
    rg.setStart(n, n.data.length - n.data.trimStart().length);
    rg.setEnd(n, n.data.length);
    const rr = rg.getClientRects()[0];
    if (rr) starts.push(r(rr.left));
  }
  if (starts.length >= 2) {
    const lo = Math.min(...starts), hi = Math.max(...starts);
    if (hi - lo > 2) add('menu-items', t, "its items' text starts at " + new Set(starts).size + ' places (' + lo + '-' + hi + 'px)');
  }
  const u = {l: Math.min(tr.left, pr.left), t: Math.min(tr.top, pr.top), r: Math.max(tr.right, pr.right), b: Math.max(tr.bottom, pr.bottom)};
  return {out, box: u, fixed};
}"""
)

MENU_CLOSE = r"""(i) => {
  const t = document.querySelector('[data-um-t="' + i + '"]');
  if (t && t.tagName === 'SUMMARY') t.parentElement.open = false;
  if (window.MtgMenu && window.MtgMenu.isOpen && window.MtgMenu.isOpen()) window.MtgMenu.close(false);
  document.querySelectorAll('dialog[open]').forEach(d => { if (!d.hasAttribute('data-um-pre')) d.close(); });
}"""


@dataclass
class Finding:
    page: str
    display: str
    theme: str
    text: float
    kind: str
    el: str
    msg: str
    shot: str = ""

    def line(self) -> str:
        return f"{self.page} [{self.display} {self.theme} {pct(self.text)}%] {self.kind}: {self.el} {self.msg}".strip()


@dataclass
class Sweep:
    findings: list[Finding] = field(default_factory=list)
    shots: dict[tuple[str, str, str, int], str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    probes: list[tuple[str, str, str, int, object]] = field(default_factory=list)

    def grouped(self) -> list[str]:
        same: dict[tuple, list[Finding]] = {}
        for f in self.findings:
            same.setdefault((f.kind, f.el, f.msg, f.text), []).append(f)
        out = []
        for fs in same.values():
            more = len({f.page for f in fs}) - 1
            out.append(fs[0].line() + (f" (and on {more} more pages)" if more else ""))
        return out


def _slug(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")[:60] or "home"


def _tab(browser, server, sid: str, d: Display, variant: str, res: Sweep):
    from .test_editor_browser import PNG

    ctx = browser.new_context(**d.picture() | ({"user_agent": BROWSER_UA} if variant == ANDROID else {}))
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    picture = (
        {"status": 404} if variant == BROKEN else {"status": 200, "content_type": "image/png", "body": PNG}
    )
    ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.fulfill(**picture))
    ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())
    page = ctx.new_page()
    page.on("pageerror", lambda e: res.errors.append(f"{d.key}: {e}"))
    return page


def sweep(
    server,
    sid: str,
    paths: list[str],
    *,
    displays: list[Display] = DISPLAYS,
    themes: tuple[str, ...] = THEMES,
    texts: tuple[float, ...] = TEXT,
    kinds: set[str] | None = None,
    shots_dir: Path | None = None,
    probe: str = "",
    menus: bool = True,
    only: set[tuple[str, str, int]] | None = None,
    patience: float = 300,
) -> Sweep:
    from . import stuck_browser

    res = Sweep()
    how = (displays, themes, texts, kinds, shots_dir, probe, menus, only)
    stuck_browser.with_a_new_browser(
        lambda watch, skip: _sweep(server, sid, paths, *how, res, watch, skip), res.errors, patience
    )
    return res


def _sweep(
    server, sid, paths, displays, themes, texts, kinds, shots_dir, probe, menus, only, res, watch, skip
) -> None:
    from playwright.sync_api import sync_playwright

    from .test_scan_browser import _chromium_path
    from .waits import redrawn, settled

    turn = -1
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for d in displays:
            tabs: dict[str, object] = {}
            for path in paths:
                turn += 1
                if turn < skip:
                    continue
                watch.page(turn, f"{path} {d.key}", res.findings, res.errors, res.probes)
                variant = next((v for v in (ANDROID, BROKEN) if path.startswith(v)), "")
                if variant == ANDROID and not d.touch:
                    continue
                if variant not in tabs:
                    tabs[variant] = _tab(browser, server, sid, d, variant, res)
                page = tabs[variant]
                ctx = page.context
                for text in texts:
                    if only is not None and (path, d.key, text) not in only:
                        continue
                    ctx.add_cookies([{"name": "mtg_theme", "value": themes[0], "url": server.base}])
                    server.db.delete_prefs("user-1", prefixes=("view.",))
                    url, _, state = path.removeprefix(variant).partition("#")
                    try:
                        r = open_page(page, f"{server.base}{url}", timeout=30_000)
                    except Exception as exc:
                        if watch.hit:
                            raise
                        res.errors.append(f"{path} {d.key}: {exc}")
                        continue
                    if r is None or r.status != 200:
                        res.errors.append(f"{path} {d.key}: status {r and r.status}")
                        continue
                    if state:
                        js, opened = STATES[state][:2]
                        try:
                            page.evaluate(js)
                            page.wait_for_selector(opened, state="visible", timeout=5_000)
                        except Exception as exc:
                            res.errors.append(f"{path} {d.key}: the state did not open ({exc})")
                            continue
                        settled(page)
                    page.evaluate(GROW_MARK)
                    if text > 1:
                        page.evaluate(TEXT_SCALE, text)
                    if state and len(STATES[state]) > 2:
                        page.evaluate(STATES[state][2])
                    redrawn(page)
                    page.evaluate(HOLD_SCROLL)
                    for theme in themes:
                        if theme != themes[0]:
                            page.evaluate(SET_THEME, theme)
                            redrawn(page)
                        if probe:
                            ans = page.evaluate(probe)
                            res.probes.append((path, d.key, theme, text, ans))
                            print(path, d.key, theme, text, ans, flush=True)
                        copts = {
                            "touch": d.touch,
                            "text": text,
                            "app": variant != ANDROID and bool(d.ua and "MTGAssistant/" in d.ua),
                        }
                        seen_f: set[tuple[str, str, str]] = set()
                        for step in range(_STEP_MOST + 1):
                            for f in page.evaluate(CHECKS, copts):
                                key = (f["kind"], f["el"], f["msg"])
                                if (kinds is None or f["kind"] in kinds) and key not in seen_f:
                                    seen_f.add(key)
                                    res.findings.append(
                                        Finding(
                                            path,
                                            d.key,
                                            theme,
                                            text,
                                            f["kind"],
                                            f["el"],
                                            f["msg"] + (f" (scrolled, step {step})" if step else ""),
                                        )
                                    )
                            if step and shots_dir is not None:
                                page.screenshot(
                                    path=str(
                                        shots_dir
                                        / f"{_slug(path)}__{d.key}__{theme}__{pct(text)}__s{step:02d}.png"
                                    )
                                )
                            if not page.evaluate(SHEET_STEP):
                                break
                            redrawn(page)
                        else:
                            res.errors.append(f"{path} {d.key}: a pop-up never came to its end")
                        page.evaluate(SHEET_BACK)
                        if not state and theme == themes[0] and (kinds is None or "foot-cover" in kinds):
                            for f in page.evaluate(PAGE_FOOT):
                                res.findings.append(
                                    Finding(path, d.key, theme, text, f["kind"], f["el"], f["msg"])
                                )
                        if shots_dir is not None:
                            name = f"{_slug(path)}__{d.key}__{theme}__{pct(text)}.png"
                            if d.touch and not state:
                                _screens_shot(page, shots_dir / name)
                            else:
                                page.screenshot(path=str(shots_dir / name), full_page=not state)
                            res.shots[(path, d.key, theme, text)] = name
                    if menus and not state:
                        page.evaluate(SET_THEME, themes[0])
                        _menu_pass(page, path, d, themes[0], text, res, kinds, shots_dir)
            for tab in tabs.values():
                tab.context.close()
        browser.close()


def screen_tops(h: int, total: int, most: int = 400) -> list[int]:
    tops = list(range(0, max(total - h, 0) + 1, max(h, 1)))
    if tops and tops[-1] < total - h:
        tops.append(total - h)
    if len(tops) > most:
        raise ValueError(f"a page {total}px tall takes {len(tops)} screens of {h}px: more than {most}")
    return tops or [0]


def _screens_shot(page, out: Path, most: int = 400) -> None:
    import io

    from PIL import Image

    h = page.evaluate("() => window.innerHeight")
    total = page.evaluate("() => document.documentElement.scrollHeight")
    tops = screen_tops(h, total, most)
    shots = []
    for y in tops:
        page.evaluate("(y) => window.scrollTo(0, y)", y)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        shots.append(Image.open(io.BytesIO(page.screenshot())))
    page.evaluate("() => window.scrollTo(0, 0)")
    gap = 6
    w = max(i.width for i in shots)
    sheet = Image.new("RGB", (w, sum(i.height for i in shots) + gap * (len(shots) - 1)), (160, 160, 160))
    y = 0
    for i in shots:
        sheet.paste(i, (0, y))
        y += i.height + gap
    sheet.save(out)


def _menu_pass(page, path: str, d: Display, theme: str, text: float, res: Sweep, kinds, shots_dir) -> None:
    url = page.url
    ids = page.evaluate(MENU_FIND)
    done: set[int] = set()
    while ids:
        i = ids.pop(0)
        if i in done:
            continue
        done.add(i)
        found: list[dict] = []
        label = page.evaluate(
            "(i) => { const t = document.querySelector('[data-um-t=\"' + i + '\"]'); if (!t) return '';"
            " const s = t.tagName.toLowerCase() + (t.classList.length ? '.' + [...t.classList].slice(0, 3).join('.') : '');"
            " const n = (t.getAttribute('aria-label') || t.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 40);"
            " return n ? s + ' \"' + n + '\"' : s; }",
            i,
        )
        if not page.locator(f'[data-um-t="{i}"]').count():
            continue
        try:
            page.locator(f'[data-um-t="{i}"]').first.click(timeout=2_000)
        except Exception as exc:
            res.errors.append(
                f"{path} {d.key} {pct(text)}%: menu button {label} not clickable ({type(exc).__name__})"
            )
            continue
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        page.evaluate(
            "() => Promise.race([Promise.all(document.getAnimations().filter(a => a.playState === 'running'"
            " && isFinite(a.effect && a.effect.getComputedTiming().endTime)).map(a => a.finished.catch(() => 0))),"
            " new Promise(r => setTimeout(r, 800))])"
        )
        try:
            got = page.wait_for_function(f"(i) => ({MENU_CHECK})(i)", arg=i, timeout=750).json_value()
        except Exception:
            got = None
        if got is None:
            found = [{"kind": "menu-none", "el": label, "msg": "opened nothing"}]
        elif not got.get("gone"):
            found = got["out"]
        shot = ""
        if found and got and shots_dir is not None and not got.get("gone"):
            b = got["box"]
            vw, vh = d.width, d.height
            x0, y0 = max(0, b["l"] - 24), max(0, b["t"] - 24)
            x1, y1 = min(vw, b["r"] + 24), min(vh, b["b"] + 24)
            if x1 - x0 > 4 and y1 - y0 > 4:
                shot = f"{_slug(path)}__{d.key}__{pct(text)}__menu{i}.png"
                page.screenshot(
                    path=str(shots_dir / shot), clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}
                )
        for f in found:
            if kinds is None or f["kind"] in kinds:
                res.findings.append(Finding(path, d.key, theme, text, f["kind"], f["el"], f["msg"], shot))
        try:
            page.keyboard.press("Escape")
            page.evaluate(MENU_CLOSE, i)
            page.wait_for_function(
                "() => !document.querySelector('.ctxmenu, .cs-scrim, .msel-scrim, .mtgbox-scrim, details.dd[open]')"
                " && !Object.keys(window).filter(k => k.startsWith('Mtg')).some(k => window[k] && ((window[k].backPending && "
                "window[k].backPending()) || (window[k].backLanding && window[k].backLanding())))"
                " && !(window.MtgLayers && window.MtgLayers.isOpen())",
                timeout=1_000,
            )
        except Exception:
            pass
        if page.url.split("#")[0] != url.split("#")[0]:
            open_page(page, url, timeout=30_000)
            if text > 1:
                page.evaluate(TEXT_SCALE, text)
            ids = [j for j in page.evaluate(MENU_FIND) if j not in done]


def report(res: Sweep, out: Path, paths: list[str], displays: list[Display] = DISPLAYS) -> None:
    import html

    out.mkdir(parents=True, exist_ok=True)
    (out / "findings.json").write_text(json.dumps([f.__dict__ for f in res.findings], indent=1))
    by: dict[tuple, list[Finding]] = {}
    for f in res.findings:
        by.setdefault((f.page, f.display, f.theme, f.text), []).append(f)
    kinds: dict[str, int] = {}
    for f in res.findings:
        kinds[f.kind] = kinds.get(f.kind, 0) + 1
    parts = [
        "<!doctype html><meta charset=utf-8><title>UI matrix</title><style>"
        "body{font:14px system-ui;margin:16px;background:#f4f4f4}h2{margin:2rem 0 .5rem}"
        ".row{display:flex;gap:12px;overflow-x:auto;align-items:flex-start;padding-bottom:8px}"
        ".cell{flex:none;width:260px;background:#fff;border:1px solid #ddd;border-radius:8px;padding:6px}"
        ".cell img{width:100%;border:1px solid #eee}.cell.bad{border-color:#d33}"
        ".cell ul{margin:4px 0 0;padding-left:16px;font-size:12px;color:#a00}"
        ".cell b{font-size:12px}</style><h1>UI matrix</h1><p>"
        + ", ".join(f"{html.escape(k)}: {v}" for k, v in sorted(kinds.items()))
        + "</p>"
    ]
    if res.errors:
        parts.append(
            "<h2>Errors</h2><ul>" + "".join(f"<li>{html.escape(e)}</li>" for e in res.errors) + "</ul>"
        )
    themes = sorted({k[2] for k in res.shots} | {f.theme for f in res.findings})
    texts = sorted({k[3] for k in res.shots} | {f.text for f in res.findings})
    for path in paths:
        parts.append(f"<h2 id='{_slug(path)}'>{html.escape(path)}</h2>")
        for theme in themes:
            for text in texts:
                parts.append("<div class=row>")
                for d in displays:
                    fs = by.get((path, d.key, theme, text), [])
                    shot = res.shots.get((path, d.key, theme, text))
                    parts.append(
                        f"<div class='cell{' bad' if fs else ''}'><b>{html.escape(d.label)} · {theme} · "
                        f"{pct(text)}%</b>"
                        + (
                            f"<a href='shots/{shot}'><img loading=lazy src='shots/{shot}'></a>"
                            if shot
                            else ""
                        )
                        + (
                            "<ul>"
                            + "".join(
                                f"<li>{html.escape(f.kind)}: {html.escape(f.el)} {html.escape(f.msg)}"
                                + (f" <a href='shots/{f.shot}'>close-up</a>" if f.shot else "")
                                + "</li>"
                                for f in fs
                            )
                            + "</ul>"
                            if fs
                            else ""
                        )
                        + "</div>"
                    )
                parts.append("</div>")
    (out / "index.html").write_text("".join(parts))


def main(argv: list[str] | None = None) -> int:
    import argparse
    import tempfile

    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument(
        "--pages", default="", help="paths, comma separated; PENDING is the waiting proposal's id"
    )
    ap.add_argument("--displays", default="")
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--text", default="1,2")
    ap.add_argument("--no-shots", action="store_true")
    ap.add_argument("--no-menus", action="store_true", help="skip opening each menu button")
    ap.add_argument(
        "--recheck",
        type=Path,
        default=None,
        help="a previous run's findings.json (the ledger): only the page, screen and text size "
        "combinations that had findings there are drawn again",
    )
    ap.add_argument("--probe", default="", help="a script evaluated on each layout, its answer printed")
    ap.add_argument("--kinds", default="", help="only these kinds of finding, comma separated")
    a = ap.parse_args(argv)

    from . import conftest  # noqa: F401
    from . import test_overflow_sweep_browser as OS

    tmp = Path(tempfile.mkdtemp(prefix="uimatrix"))
    fx = OS.server
    gen = (fx._get_wrapped_function() if hasattr(fx, "_get_wrapped_function") else fx.__wrapped__)(tmp)
    s = next(gen)
    try:
        sid, pending = OS._seed(s)
        s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        paths = (
            [p.replace("PENDING", pending) for p in a.pages.split(",")] if a.pages else every_page(pending)
        )
        only = None
        if a.recheck:
            ledger = json.loads(a.recheck.read_text())
            only = {(f["page"], f["display"], f["text"]) for f in ledger}
            paths = [p for p in paths if any(o[0] == p for o in only)]
        disp = [d for d in DISPLAYS if not a.displays or d.key in a.displays.split(",")]
        shots = None if a.no_shots else a.out / "shots"
        if shots:
            shots.mkdir(parents=True, exist_ok=True)
        res = sweep(
            s,
            sid,
            paths,
            displays=disp,
            themes=tuple(a.themes.split(",")),
            texts=tuple(float(t) if "." in t else int(t) for t in a.text.split(",")),
            shots_dir=shots,
            probe=a.probe,
            menus=not a.no_menus,
            only=only,
            kinds=set(a.kinds.split(",")) if a.kinds else None,
        )
        report(res, a.out, paths, disp)
        print(f"{len(res.findings)} findings, {len(res.errors)} errors -> {a.out / 'index.html'}")
    finally:
        try:
            next(gen)
        except StopIteration:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
