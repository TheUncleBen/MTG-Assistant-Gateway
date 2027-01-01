from __future__ import annotations

import json
import os
import re
import secrets
import time
from pathlib import Path

import pytest

from . import ui_matrix
from .test_cardsearch_browser import _chromium
from .test_editor_browser import PNG
from .test_overflow_sweep_browser import (
    CARDS,
    FOLDERS,
    LONG64,
    LONG_CATS,
    LONGUSER,
    SHEETS_LOADED,
    UNBROKEN,
    UNBROKEN_2,
    _seed,
    server,  # noqa: F401
)
from .test_suggest_browser import Server
from .waits import STILL_JS, open_page, redrawn, resize

pytest.importorskip("playwright")

PHONE_WIDTHS = [320, 360, 412, 717]
DESKTOP_WIDTHS = [900, 1280, 1440]
ZOOMS = ["none", "root", "browser", "text"]
LAYERS_AT = {320: ["root"], 360: ["none"], 412: ["text"], 1280: ["none"]}
SHARDS = 12
FAMILY_RUN = 8

HOSTILE = [LONGUSER, UNBROKEN, UNBROKEN_2, FOLDERS[1], LONG64, LONG_CATS[0]]

ALLOW_CUT = ["ul.rows .ty", ".row.brew .tx"]
ALLOW_LONG = [".msel-txt", ".uname", ".soc > span", "ul.decklist .info .sub"]
ALLOW_HIDE = [".brand", ".ui-fold.folded:has(+ .ui-fold-more:not([hidden]))"]
ALLOW_FULL = [".msel-txt"]
ALLOW_OVER = [".cardgrid .wbtn"]

GUIDES = (
    "tut-start tut-link tut-connect tut-first-edit tut-first-sim how-new-deck how-add-cards how-organise "
    "how-approve how-restore how-compare how-export how-search how-scan how-collection how-playtest "
    "how-layout how-app how-signout ref-assistant ref-pages ref-approval ref-keys ref-syntax ref-formats "
    "ref-tools exp-approvals exp-fresh exp-assistant exp-privacy exp-playtest"
).split()
DECK_42 = (
    "?view=grid ?view=list ?view=text ?view=table ?view=brewer ?view=stacks ?view=scroll /help /delist "
    "/registration /package /contest /withdraw /lock /report-to-archidekt /settings /delete /export "
    "/goldfish /compare /made"
).split()
PUBLIC = [
    "/install",
    "/install?for=claude",
    "/install?for=claude-code",
    "/install?for=chatgpt",
    "/install?for=codex",
    "/guide",
    "/guide/search?q=deck",
    *[f"/guide/{t}" for t in GUIDES],
]
ADMIN = [
    "/",
    "/decks",
    "/decks?view=list",
    f"/decks?folder={FOLDERS[0]}",
    "/decks/new",
    "/decks/new-package",
    "/decks/42",
    *[f"/decks/42{s}" for s in DECK_42],
    "/decks/44",
    "/decks/44?view=table",
    "/decks/44/goldfish",
    "/decks/44/export",
    "/decks/45?view=grid",
    "/decks/45/goldfish",
    "/decks/46",
    "/decks/46?view=text",
    "/decks/47",
    "/decks/49",
    "/decks/49?view=scroll",
    "/decks/50",
    "/decks/50?view=stacks",
    "/collection",
    "/collection?view=grid",
    "/collection?view=list",
    "/collection/lists",
    "/collection/wants",
    "/lists/templates",
    "/lists/defaults",
    "/lists/tags",
    "/lists/custom",
    "/lists/custom?new=1",
    "/lists/btags",
    "/watchlist",
    "/search",
    f"/search?q={UNBROKEN_2}",
    "/search?q=alice",
    "/cards",
    "/cards?q=sol",
    "/precons",
    "/users/alice",
    "/users/amy",
    f"/users/{LONGUSER}",
    f"/users/{LONG64}",
    "/history",
    "/history/reports/r1",
    "/history/reports/r1/changes",
    "/history/models",
    "/history/running",
    "/activity",
    "/proposals",
    "/notifications",
    "/forum",
    "/forum/thread/700001",
    "/forum/thread/700002",
    "/forum/thread/700003",
    "/forum/Archidekt/General",
    "/forum/Archidekt/Deck%20Help",
    "/account",
    "/account/details",
    "/account/details/archidekt",
    "/account/details/profile",
    "/account/details/profile?picture=1",
    "/account/details/email",
    "/account/details/defaults",
    "/account/details/backups",
    "/account/details/notifications",
    "/account/details/choices",
    "/account/assistants",
    "/account/assistants/default",
    "/scan",
    "/logout",
    "/data-deleted",
    "/admin",
    "/admin/users",
    "/admin/models",
    "/admin/activity",
    "/admin/settings",
    "/admin/metrics",
    *PUBLIC,
]
MEMBER = [
    "/",
    "/decks",
    "/decks/43",
    "/collection",
    "/watchlist",
    "/proposals",
    "/history",
    "/account",
    "/account/details",
]


def _site(pending: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = [(p, "admin") for p in [*ADMIN, f"/proposals/{pending}"]]
    out += [(p, "member") for p in MEMBER]
    out += [(p, "out") for p in [*PUBLIC, "/data-deleted"]]
    return out


def _family(page: tuple[str, str]) -> tuple[str, str]:
    path, state = page
    parts = path.split("?")[0].split("/")
    return state, "/".join(parts[:2] if parts[1] in ("guide", "install") else parts[:3])


def _shards(pending: str, n: int = SHARDS) -> list[list[tuple[str, str]]]:
    runs: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for page in _site(pending):
        runs.setdefault(_family(page), []).append(page)
    chunks = [fam[i : i + FAMILY_RUN] for fam in runs.values() for i in range(0, len(fam), FAMILY_RUN)]

    def cost(chunk: list[tuple[str, str]]) -> float:
        deck = 3 if re.match(r"/decks/\d", chunk[0][0]) else 1
        return deck * (1 + 0.5 * (len(chunk) - 1))

    chunks.sort(key=cost, reverse=True)
    shards: list[list[tuple[str, str]]] = [[] for _ in range(n)]
    work = [0.0] * n
    for chunk in chunks:
        i = min(range(n), key=lambda k: (work[k], k))
        shards[i] += chunk
        work[i] += cost(chunk)
    return shards


def _member(server: Server) -> str:  # noqa: F811
    import httpx

    sid = secrets.token_urlsafe(32)
    server.db.upsert_user("user-2", email="bea@example.test", name="Bea", preferred_username="bea", groups=[])
    server.db.create_browser_session(sid, "user-2", 3600)
    h = httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, timeout=30)
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", h.get("/account/details").text).group(1)
    r = h.post(
        "/account",
        data={
            "csrf": csrf,
            "action": "link",
            "archidekt_login": "amy",
            "archidekt_password": "pw-amy",
            "accept_risk": "1",
        },
    )
    assert r.status_code == 303, r.text
    return sid


OPEN_FOLDS = """() => {
  for (const d of document.querySelectorAll('details:not(.dd):not(.more):not(.pickm)')) d.open = true;
  for (const c of document.querySelectorAll('.glance-tgl')) c.checked = true;
}"""

BOXES = (
    "main, li, .card, .ui-card, .panel, .tile, .ndtile, .wdg, .wcard, details.dd > .menu, .menu.ctxmenu, "
    ".picker, aside, nav, .tabbar, [role=dialog], .mtgbox, .sp-filters, header, footer, .toast, .strip, "
    ".notice, .modal, .sheet, .gf-card, .deckview .c, .home .recent a, .erow > .main, .cc .nm > .name, "
    ".cardc > .tx, .row.brew .bd, .guide .steps li > span"
)

BACK_PENDING = """() => (window.__hist && window.__hist.pushes > window.__hist.pops) ||
  Object.keys(window).filter(k => k.startsWith('Mtg')).some(k => {
    const o = window[k];
    return !!(o && ((o.backPending && o.backPending()) || (o.backLanding && o.backLanding())));
  })"""

CHECKS = r"""async ([o]) => {
  const q = (s, r) => [...(r || document).querySelectorAll(s)];
  const frame = () => new Promise(r => requestAnimationFrame(r));
  const tick = () =>
    new Promise(r => requestAnimationFrame(() => setTimeout(() => requestAnimationFrame(r), 0)));
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  if (!window.__hist) {
    const h = { pushes: 0, pops: 0 }, orig = history.pushState.bind(history);
    history.pushState = function (...a) { h.pushes++; return orig(...a); };
    window.addEventListener('popstate', () => { h.pops++; });
    window.__hist = h;
  }
  const backPending = (BACK_PENDING_JS);
  const shared = (() => { BOX_RULES_JS
    return { titleOf, atTitleLimit, placeNameFault, keepsOwnSize }; })();
  const quiet = async () => {
    let i = 0;
    for (; i < 150 && backPending(); i++) await sleep(20);
    if (i === 150) window.__hist.pops = window.__hist.pushes;
    await tick();
  };
  const T = {}, timed = (k, t0) => { T[k] = (T[k] || 0) + performance.now() - t0; };
  const SKIP = 'code,pre,kbd,script,style,noscript,textarea,option,svg,.sr-only,[hidden],[aria-hidden=true]';
  const INTER = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],' +
    '[role=menuitem]';
  const BADGE = '.ui-lbl,.cn,.views,.badge,.pill,.chip,.avatar,.count,.cnt,.tag,kbd';
  const FIELD = 'input:not([type]),input[type=text],input[type=search],input[type=email],' +
    'input[type=number],input[type=url],input[type=password],select';
  const PILL = '.ui-lbl,.pill,.chip,.badge';
  const CLOSE = '.bx,.close,[aria-label="Close"],[aria-label="Close menu"]';
  const OVERLAY = '.mtgbox-scrim,details.dd[open] > .menu,.menu.ctxmenu,.sp-filters.open,.toast,.cardview,' +
    '[popover]';
  const nm = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    else if (typeof el.className === 'string' && el.className.trim())
      s += '.' + el.className.trim().split(/\s+/).slice(0, 2).join('.');
    return s;
  };
  const txt = (el) => ((el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ')).slice(0, 30);
  const rect = (el) => el.getBoundingClientRect();
  const shown = (el) => {
    const r = rect(el);
    return r.width > 0 && r.height > 0 && (!el.checkVisibility || el.checkVisibility());
  };
  const styles = new WeakMap();
  const cs = (el) => {
    let st = styles.get(el);
    if (!st) { st = getComputedStyle(el); styles.set(el, st); }
    return st;
  };
  const visRect = (el) => {
    let { left, top, right, bottom } = rect(el);
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const as = cs(a);
      if (as.overflowX === 'visible' && as.overflowY === 'visible') continue;
      const ar = rect(a);
      if (as.overflowX !== 'visible') { left = Math.max(left, ar.left); right = Math.min(right, ar.right); }
      if (as.overflowY !== 'visible') { top = Math.max(top, ar.top); bottom = Math.min(bottom, ar.bottom); }
    }
    return { left, top, right, bottom, width: Math.max(0, right - left), height: Math.max(0, bottom - top) };
  };
  const px = (v) => parseFloat(v) || 0;
  const inProse = (a) => {
    if (cs(a).display !== 'inline') return false;
    let p = a.parentElement;
    while (p && cs(p).display === 'inline') p = p.parentElement;
    if (!p) return false;
    const own = (a.textContent || '').trim().length, all = (p.textContent || '').trim().length;
    return all > own + 3;
  };
  const scrollsX = (el) => /auto|scroll/.test(cs(el).overflowX);
  const layerOf = (el) => el.closest(OVERLAY);
  const fixedOf = (el) => {
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const p = cs(e).position; if (p === 'fixed' || p === 'sticky') return e;
    }
    return null;
  };
  const sizes = new WeakMap();
  const hostile = new Set(o.hostile);

  const measure = (root, v) => {
    const out = [], seen = new Set();
    const add = (kind, key, msg) => {
      const k = kind + '|' + key; if (!seen.has(k)) { seen.add(k); out.push(msg); }
    };
    const vw = document.documentElement.clientWidth;
    const body = px(cs(document.body).fontSize);
    const rootFs = px(cs(document.documentElement).fontSize);
    const texts = [];
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      const p = n.parentElement;
      if (p && root === document.body && v.zoom === 'none' && !sizes.has(p)) sizes.set(p, px(cs(p).fontSize));
      if (!p || !n.textContent.trim() || !p.getClientRects().length || p.closest(SKIP)) continue;
      const ps = cs(p);
      if (ps.visibility === 'hidden' || px(ps.opacity) === 0) continue;
      if (ps.clip !== 'auto' || cs(p.parentElement).clip !== 'auto') continue;
      texts.push([n, p, ps]);
    }
    let t0 = performance.now();
    const rooms = new Map();
    for (const [n, p, ps] of texts) {
      let br = rooms.get(p);
      if (!br) {
        const bx = p.closest(o.boxSel) || document.body;
        const bs = cs(bx);
        let rm = Math.min(bx.clientWidth, bx.getBoundingClientRect().width - px(bs.borderLeftWidth) -
          px(bs.borderRightWidth)) - px(bs.paddingLeft) - px(bs.paddingRight);
        for (let e = p; e && e !== bx; e = e.parentElement) {
          const es = cs(e);
          rm -= px(es.paddingLeft) + px(es.paddingRight) + px(es.borderLeftWidth) + px(es.borderRightWidth) +
            px(es.marginLeft) + px(es.marginRight);
        }
        br = [bx, rm];
        rooms.set(p, br);
      }
      const [box, room] = br;
      const font = px(ps.fontSize);
      const scale = v.zoom !== 'text' && p.closest('h1,h2,h3,.ui-head') && font > body ? body / font : 1;
      const re = /[^\s\-–—\/}]+/g; let m;
      while ((m = re.exec(n.textContent))) {
        if (m[0].length < 2 || hostile.has(m[0].replace(/^[“"(\[]+|[”"?!.,:;)\]]+$/g, ''))) continue;
        const rg = document.createRange(); rg.setStart(n, m.index); rg.setEnd(n, m.index + m[0].length);
        const rs = [...rg.getClientRects()].filter(r => r.width > 0);
        if (rs.length < 2 || Math.abs(rs[0].top - rs[rs.length - 1].top) <= 2) continue;
        const whole = rs.reduce((t, r) => t + r.width, 0);
        if (whole * scale > room) continue;
        add('word', nm(p) + '|' + m[0], 'word "' + m[0] + '" (' + Math.round(whole) + ' of ' +
          Math.round(room) + 'px) breaks in ' + nm(p) + ' (box ' + nm(box) + ')');
      }
    }
    timed('words', t0); t0 = performance.now();
    if (root === document.body) {
      for (const [n, p, ps] of texts) {
        const fs = px(ps.fontSize);
        if (p.closest('.pip, .thumb .ini')) continue;
        if (v.zoom === 'none') {
          for (const e of [p, p.closest('h2, h3'), shared.titleOf(p)])
             if (e && !sizes.has(e)) sizes.set(e, px(cs(e).fontSize));
          continue;
        }
        if (v.zoom === 'text' || !sizes.has(p)) continue;
        const was = sizes.get(p), grew = fs / was, want = rootFs / o.rootNone;
        const bar = p.closest('.tabbar') && grew > 1.1;
        const count = p.closest('.cn');
        const head = p.closest('h2, h3, .mm-sum .nm') ||
          (count && count.parentElement.querySelector(':scope > h2'));
        const headPx = head ? px(getComputedStyle(head).fontSize) : 0;
        const headWas = (head && sizes.get(head)) || 1.2 * o.rootNone;
        const own = head && Math.abs(fs - headPx) < 0.5;
        const floor = Math.max(rootFs, innerWidth * 0.06);
        const least = Math.max(headPx / headWas, innerWidth * 0.06 / (1.2 * o.rootNone)) - 0.03;
        const top = shared.titleOf(p);
        const title = !!shared.atTitleLimit(p, grew, top && sizes.get(top)) ||
          shared.placeNameFault(p, grew, want) === '' || shared.keepsOwnSize(p, grew);
        const full = title || head && headPx >= floor - 0.6 && (own || grew >= least);
        if (grew < want * 0.99 && !bar && !full)
          add('small', nm(p), 'text stays ' + Math.round(was) + ' to ' + Math.round(fs) + 'px at a ' +
            Math.round(rootFs) + 'px root in ' + nm(p) + ' "' + txt(p) + '"');
      }
    }
    timed('small', t0); t0 = performance.now();
    for (const [n, p, ps] of texts) {
      const rg = document.createRange(); rg.selectNodeContents(n);
      const lines = [...rg.getClientRects()].filter(r => r.width > 0 && r.height > 0);
      if (!lines.length) continue;
      let e = p;
      while (e && e !== root && cs(e).display === 'inline') e = e.parentElement;
      if (!e || e === root) continue;
      const es = cs(e);
      if (es.overflow !== 'visible' && es.overflowX !== 'visible') continue;
      if (es.textBoxTrim && es.textBoxTrim !== 'none') continue;
      const er = rect(e);
      const tol = Math.max(2, px(ps.fontSize) * (/pre-wrap|break-spaces/.test(ps.whiteSpace) ? 0.5 : 0.1));
      const t = Math.min(...lines.map(r => r.top)), b = Math.max(...lines.map(r => r.bottom));
      const l = Math.min(...lines.map(r => r.left)), rt = Math.max(...lines.map(r => r.right));
      if (t < er.top - tol || b > er.bottom + tol || l < er.left - tol || rt > er.right + tol)
        add('spill', nm(e), 'text "' + txt(p) + '" spills out of ' + nm(e) + ' (' + Math.round(rt - l) + 'x' +
          Math.round(b - t) + ' in ' + Math.round(er.width) + 'x' + Math.round(er.height) + ')');
    }
    timed('spill', t0); t0 = performance.now();
    for (const e of q('*', root)) {
      if (e === root || e.closest(SKIP) || !shown(e)) continue;
      const es = cs(e);
      const clipX = /hidden|clip/.test(es.overflowX), clipY = /hidden|clip/.test(es.overflowY);
      if (!clipX && !clipY) continue;
      const moreX = clipX && e.scrollWidth > e.clientWidth + 1;
      const moreY = clipY && e.scrollHeight > e.clientHeight + 1;
      if (!moreX && !moreY) continue;
      const t = txt(e);
      if (!t || (e.clientWidth <= 8 && e.clientHeight <= 8) || es.clip !== 'auto') continue;
      if (o.allowCut.some(s => e.matches(s))) continue;
      if (o.allowFull.some(s => e.matches(s))) {
        const b = e.closest('button,.pill') || e, box = b.parentElement && b.parentElement.closest(o.boxSel);
        if (box) {
          const bs = cs(box), room = box.clientWidth - px(bs.paddingLeft) - px(bs.paddingRight);
          if (rect(b).width >= room - 2) continue;
        }
      }
      if (o.allowHide.some(s => e.matches(s))) {
        const er = rect(e);
        let part = false;
        const tw = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        for (let n = tw.nextNode(); n && !part; n = tw.nextNode()) {
          if (!n.textContent.trim()) continue;
          const rg = document.createRange(); rg.selectNodeContents(n);
          for (const r of rg.getClientRects()) {
            if (r.width === 0) continue;
            const inside = r.left >= er.left - 1 && r.right <= er.right + 1 && r.top >= er.top - 1 &&
              r.bottom <= er.bottom + 1;
            const outside = r.right <= er.left + 1 || r.left >= er.right - 1 || r.bottom <= er.top + 1 ||
              r.top >= er.bottom - 1;
            if (!inside && !outside) { part = true; break; }
          }
        }
        if (!part) continue;
      }
      const full = (e.textContent || '').trim();
      if (o.hostile.some(h => full.startsWith(h))) continue;
      if (full.length >= 24 && o.allowLong.some(s => e.matches(s))) continue;
      if (e.title && e.title.trim() === full) continue;
      const pick = e.matches('.msel-txt') && e.closest('.msel-btn');
      if (pick && pick.title.trim() === full) continue;
      const how = es.textOverflow === 'ellipsis' && moreX ? 'cut with an ellipsis' : 'clipped';
      add('cut', nm(e) + '|' + t, '"' + t + '" ' + how + ' in ' + nm(e) + ' (' + Math.round(e.scrollWidth) +
        'x' + Math.round(e.scrollHeight) + ' in ' + Math.round(e.clientWidth) + 'x' +
        Math.round(e.clientHeight) + ')');
    }
    timed('cut', t0); t0 = performance.now();
    const cands = q(INTER + ',' + BADGE, root).filter(e => shown(e) && !e.closest(SKIP) &&
      px(cs(e).opacity) > 0 && cs(e).visibility !== 'hidden');
    const hitRect = (e) => {
      const s = cs(e), r = visRect(e);
      if ([s.marginTop, s.marginBottom, s.marginLeft, s.marginRight].every(m => px(m) >= 0)) return r;
      const left = r.left + px(s.paddingLeft), right = r.right - px(s.paddingRight);
      const top = r.top + px(s.paddingTop), bottom = r.bottom - px(s.paddingBottom);
      return { left, right, top, bottom, width: right - left, height: bottom - top };
    };
    const boxes = cands.map(e => ({ e, r: hitRect(e), layer: layerOf(e), fixed: fixedOf(e) }))
      .filter(b => b.r.width > 0 && b.r.height > 0);
    boxes.sort((a, b) => a.r.top - b.r.top);
    const within = (a, b) => a.left <= b.left + 1 && a.right >= b.right - 1 && a.top <= b.top + 1 &&
      a.bottom >= b.bottom - 1;
    for (let i = 0; i < boxes.length; i++) {
      const a = boxes[i];
      for (let j = i + 1; j < boxes.length && boxes[j].r.top < a.r.bottom - 3; j++) {
        const b = boxes[j];
        if (a.e.contains(b.e) || b.e.contains(a.e) || a.layer !== b.layer || a.fixed !== b.fixed) continue;
        if (a.e.tagName === 'LABEL' && a.e.control === b.e) continue;
        if (b.e.tagName === 'LABEL' && b.e.control === a.e) continue;
        if (a.e.tagName === 'A' && within(a.r, b.r) || b.e.tagName === 'A' && within(b.r, a.r)) continue;
        if (a.e.closest('.stack') && a.e.closest('.stack') === b.e.closest('.stack')) continue;
        if (a.e.parentElement === b.e.parentElement && a.e.parentElement.matches('.ui-search')) continue;
        if (o.allowOver.some(s => a.e.matches(s) || b.e.matches(s))) continue;
        const inl = (el) => cs(el).display === 'inline';
        if (inl(a.e) || inl(b.e)) {
          const ra = inl(a.e) ? [...a.e.getClientRects()] : [a.r];
          const rb = inl(b.e) ? [...b.e.getClientRects()] : [b.r];
          const hit = ra.some(p => rb.some(q => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 3 &&
            Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 3));
          if (!hit) continue;
        }
        const x = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
        const y = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        if (x > 3 && y > 3)
          add('overlap', nm(a.e) + '|' + nm(b.e), nm(a.e) + ' "' + txt(a.e) + '" overlaps ' + nm(b.e) +
            ' "' + txt(b.e) + '" by ' + Math.round(x) + 'x' + Math.round(y));
      }
    }
    timed('overlap', t0); t0 = performance.now();
    if (o.touch) {
      for (const e of q(INTER, root)) {
        if (!shown(e) || e.closest(SKIP)) continue;
        const es = cs(e);
        if (px(es.opacity) === 0 || es.visibility === 'hidden') continue;
        let target = e;
        if (e.tagName === 'INPUT' && /checkbox|radio/.test(e.type)) {
          const lab = e.closest('label') || (e.labels && e.labels[0]);
          if (lab) target = lab;
        }
        if (e.tagName === 'A' && inProse(e)) continue;
        const r = {}, over = getComputedStyle(target, '::after');
        for (const k of ['left', 'right', 'top', 'bottom', 'width', 'height']) r[k] = rect(target)[k];
        if (e.matches('.owner-sm') && over.content !== 'none' && over.position === 'absolute') {
          r.width = Math.max(r.width, px(over.width));
          r.height = Math.max(r.height, px(over.height));
        }
        if (r.right <= 0) continue;
        if (r.width < 43.5 || r.height < 43.5)
          add('tap', nm(e) + '|' + txt(e), nm(e) + ' "' + (txt(e) || e.getAttribute('aria-label') || '') +
            '" is ' + (r.height < 43.5 ? Math.round(r.height * 10) / 10 + 'px tall' :
              Math.round(r.width * 10) / 10 + 'px wide'));
      }
    }
    timed('tap', t0); t0 = performance.now();
    for (const x of q(CLOSE, root)) {
      if (!shown(x)) continue;
      const prev = x.previousElementSibling;
      if (!prev || !shown(prev)) continue;
      const xr = rect(x), pr = rect(prev);
      if (xr.top >= pr.bottom - 1)
        add('x', nm(x.parentElement), 'the close x sits alone under "' + txt(prev) + '" in ' +
          nm(x.parentElement));
    }
    timed('x', t0); t0 = performance.now();
    if (root === document.body) {
      const sw = document.documentElement.scrollWidth;
      if (sw > vw) add('wide', '', 'the page scrolls sideways by ' + (sw - vw) + 'px');
    }
    for (const e of q('*', root)) {
      if (!shown(e) || e.closest(SKIP)) continue;
      const r = rect(e);
      if (r.right <= vw + 1 && r.left >= -1) continue;
      if (r.right <= 0) continue;
      let clipped = false;
      for (let a = e.parentElement; a && a !== document.body; a = a.parentElement)
        if (cs(a).overflowX !== 'visible') { clipped = true; break; }
      if (clipped) continue;
      add('edge', nm(e), nm(e) + ' "' + txt(e) + '" runs past the window (' + Math.round(r.left) + '..' +
        Math.round(r.right) + ' of ' + vw + ')');
    }
    timed('edge', t0); t0 = performance.now();
    const blockOf = (el) => {
      while (el && el !== root && cs(el).display.startsWith('inline')) el = el.parentElement;
      return el || root;
    };
    const dotted = new Set(), textOf = new Set(texts.map(([n]) => n));
    const CONTROL = 'button,select,[role=button],.msel-btn';
    for (const [n, p] of texts) {
      if (!/·| \/ /.test(n.textContent) || p.closest(CONTROL)) continue;
      const block = blockOf(p);
      if (dotted.has(block)) continue;
      dotted.add(block);
      const chars = [], bw = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
      for (let m = bw.nextNode(); m; m = bw.nextNode()) {
        if (!textOf.has(m) || blockOf(m.parentElement) !== block) continue;
        for (let i = 0; i < m.textContent.length; i++) chars.push([m, i, m.textContent[i]]);
      }
      const at = (k) => {
        const r = document.createRange(); r.setStart(chars[k][0], chars[k][1]);
        r.setEnd(chars[k][0], chars[k][1] + 1);
        return [...r.getClientRects()].find(x => x.width > 0 || x.height > 0) || null;
      };
      for (let k = 0; k < chars.length; k++) {
        const c = chars[k][2];
        const slash = c === '/' && k > 0 && k < chars.length - 1 && /\s/.test(chars[k - 1][2]) &&
          /\s/.test(chars[k + 1][2]);
        if (c !== '·' && !slash) continue;
        const me = at(k);
        if (!me) continue;
        let a = k - 1, b = k + 1;
        while (a >= 0 && /\s/.test(chars[a][2])) a--;
        while (b < chars.length && /\s/.test(chars[b][2])) b++;
        const ra = a >= 0 ? at(a) : null, rb = b < chars.length ? at(b) : null;
        const around = chars.slice(Math.max(0, k - 14), k + 14).map(x => x[2]).join('').replace(/\s+/g, ' ')
          .trim();
        let a0 = a, b1 = b;
        while (a0 > 0 && !/\s/.test(chars[a0 - 1][2])) a0--;
        while (b1 < chars.length - 1 && !/\s/.test(chars[b1 + 1][2])) b1++;
        const split = (i, j) => { const x = at(i), y = at(j);
          return x && y && Math.abs(x.top - y.top) > me.height / 2; };
        if ((a >= 0 && split(a0, a)) || (b < chars.length && split(b, b1))) continue;
        let r0 = k, r1 = k;
        while (r0 > 0 && !/[ \t\n\r\f]/.test(chars[r0 - 1][2])) r0--;
        while (r1 < chars.length - 1 && !/[ \t\n\r\f]/.test(chars[r1 + 1][2])) r1++;
        if (split(r0, r1)) continue;
        const where = !ra ? '' : Math.abs(ra.top - me.top) > me.height / 2 ? 'starts' :
          slash && rb && Math.abs(rb.top - me.top) > me.height / 2 ? 'ends' : '';
        if (where) add('dot', nm(block) + '|' + c, '"' + c + '" ' + where + ' a line in ' + nm(block) + ' "' +
          around + '"');
      }
    }
    timed('dot', t0); t0 = performance.now();
    const canvas = document.createElement('canvas').getContext('2d');
    for (const el of q(FIELD, root)) {
      if (!shown(el) || el.closest(SKIP) || el.classList.contains('msel-native')) continue;
      const es = cs(el);
      if (px(es.opacity) === 0 || es.visibility === 'hidden') continue;
      const fs = px(es.fontSize);
      if (el.clientHeight < fs * 1.5 - 1)
        add('field', nm(el), nm(el) + ' "' + (el.name || el.placeholder) + '" is ' + el.clientHeight +
          'px inside for its ' + Math.round(fs) + 'px text');
      if (!el.placeholder || el.value) continue;
      canvas.font = es.fontStyle + ' ' + es.fontWeight + ' ' + es.fontSize + ' ' + es.fontFamily;
      const need = canvas.measureText(el.placeholder).width;
      const avail = el.offsetWidth - px(es.borderLeftWidth) - px(es.borderRightWidth) -
        px(es.paddingLeft) - px(es.paddingRight);
      if (need > avail + 1)
        add('hint', nm(el) + '|' + el.placeholder, 'the hint "' + el.placeholder + '" of ' + nm(el) +
          ' is cut (' + Math.round(need) + ' of ' + Math.round(avail) + 'px)');
    }
    timed('field', t0); t0 = performance.now();
    if (v.zoom === 'none') {
      for (const e of q(PILL, root)) {
        if (!shown(e) || e.closest(SKIP) || e.parentElement.closest(PILL)) continue;
        const tops = [];
        const tw = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
        for (let n = tw.nextNode(); n; n = tw.nextNode()) {
          if (!n.textContent.trim() || n.parentElement.closest(SKIP)) continue;
          const rg = document.createRange(); rg.selectNodeContents(n);
          for (const r of rg.getClientRects()) if (r.width > 0 && !tops.some(t => Math.abs(t - r.top) < 4))
            tops.push(r.top);
        }
        const pe = e.parentElement, ps = cs(pe);
        const line = pe.clientWidth - px(ps.paddingLeft) - px(ps.paddingRight);
        const probe = e.cloneNode(true);
        probe.style.cssText = 'position:absolute;visibility:hidden;left:0;top:0;white-space:nowrap;' +
          'width:max-content;max-width:none;min-width:0';
        for (const c of probe.querySelectorAll('*')) {
          c.style.whiteSpace = 'nowrap'; c.style.maxWidth = 'none';
        }
        pe.appendChild(probe);
        const oneLine = probe.getBoundingClientRect().width;
        probe.remove();
        const box = e.closest('li, [role=row], .tr, .card, article, .mtgbox, section') || document.body;
        const fitted = e.style.width;
        e.style.width = '';
        const free = rect(e).width;
        e.style.width = fitted;
        const whole = (tops.length < 2) || (free >= line - 2 && oneLine > line - .5 &&
          line >= rect(box).width / 3);
        if (!whole)
          add('pill', nm(e) + '|' + txt(e), nm(e) + ' "' + txt(e) + '" takes ' + tops.length +
            ' lines at 100% text');
      }
    }
    timed('pill', t0); t0 = performance.now();
    for (const s of q('.hubseg', root)) {
      if (!shown(s)) continue;
      const kids = [...s.children].filter(k => k.getClientRects().length && cs(k).position !== 'absolute');
      if (kids.length < 2) continue;
      const sr = rect(s), rows = [];
      const name = 'the switch ' + (s.getAttribute('aria-label') || nm(s)) + ' (' + kids.map(txt).join('|') +
        ')';
      const scrolls = s.classList.contains('seg-scroll');
      for (const k of kids) {
        const r = rect(k);
        if (!scrolls && (r.left < sr.left - 1 || r.right > sr.right + 1)) add('seg', name + '|cut', name +
          ': "' + txt(k) + '" is cut off');
        const row = rows.find(x => Math.abs(x.top - r.top) < 3);
        if (row) row.n++; else rows.push({ top: r.top, n: 1 });
      }
      if (!scrolls && s.scrollWidth > s.clientWidth + 1)
        add('seg', name + '|scroll', name + ' scrolls sideways');
      const counts = rows.map(r => r.n), most = Math.max(...counts);
      if (most - Math.min(...counts) > 1 || (most > 1 && counts[counts.length - 1] === 1))
        add('seg', name + '|rows', name + ' has rows of ' + counts.join('+'));
      const ps = cs(s.parentElement);
      const room = Math.min(s.parentElement.clientWidth - px(ps.paddingLeft) - px(ps.paddingRight),
        document.documentElement.clientWidth) - px(cs(s).paddingLeft) - px(cs(s).paddingRight) -
        px(cs(s).borderLeftWidth) - px(cs(s).borderRightWidth);
      const c = s.cloneNode(true), gap = px(cs(s).columnGap);
      c.classList.remove('seg-grid', 'seg-row', 'more-start', 'more-end');
      c.style.cssText = 'position:absolute;visibility:hidden;display:flex;flex-wrap:nowrap;left:0;top:0;' +
        'width:auto;max-width:none';
      for (const k of c.children)
        k.style.cssText += ';flex:none!important;white-space:nowrap!important;min-width:auto!important';
      s.parentElement.appendChild(c);
      let sum = 0, widest = 0, n = 0;
      for (const k of c.children) {
        const w = k.getBoundingClientRect().width;
        if (w && getComputedStyle(k).position !== 'absolute') { sum += w; widest = Math.max(widest, w); n++; }
      }
      c.remove();
      if (rows.length > 1 && sum + gap * (n - 1) <= room)
        add('seg', name + '|stack', name + ' takes ' + rows.length + ' rows where its parts fit one');
      if (scrolls && sum + gap * (n - 1) <= room + 0.5)
        add('seg', name + '|scrolls', name + ' scrolls where its parts fit one row');
      if (scrolls) continue;
      const ws = kids.map(k => rect(k).width);
      const equalFit = n * widest + gap * (n - 1) <= room + 0.5;
      if (Math.max(...ws) - Math.min(...ws) > 2 && (rows.length > 1 || equalFit))
        add('seg', name + '|widths', name + ' has parts of ' + ws.map(Math.round).join('/') + 'px');
    }
    timed('seg', t0); t0 = performance.now();
    if (root === document.body) {
      const bar = document.querySelector('.topbar'), head = document.querySelector('main .banner');
      if (bar && head && shown(head) && scrollY === 0) {
        const gap = rect(head).top - rect(bar).bottom;
        if (Math.abs(gap) > 1) add('band', '', 'a ' + Math.round(gap) + 'px band between the top bar and ' +
          nm(head));
      }
    }
    for (const [n, p] of texts) {
      if (!/^\(?Default\)?\.?$/.test(n.textContent.trim()) || p.closest(CONTROL)) continue;
      const block = blockOf(p);
      if (block !== root && /^\(?Default\)?\.?$/.test((block.textContent || '').trim()))
        add('default', nm(block), 'a line saying only "' + n.textContent.trim() + '" in ' + nm(block));
    }
    timed('band', t0); t0 = performance.now();
    for (const b of root.matches('.mtgbox') ? [root] : q('.mtgbox', root)) {
      const bh = b.querySelector(':scope > .bh'), h = bh && bh.querySelector('h2');
      if (!h || !shown(h)) continue;
      let next = bh.nextElementSibling;
      while (next && !next.getClientRects().length) next = next.nextElementSibling;
      if (next && rect(h).bottom > rect(next).top + 1)
        add('title', nm(b), 'the box title "' + txt(h) + '" runs ' +
          Math.round(rect(h).bottom - rect(next).top) + 'px under ' + nm(next));
    }
    for (const dl of q('dl.keys', root)) {
      if (!shown(dl)) continue;
      const dts = q('dt', dl), em = px(cs(dl).fontSize);
      dts.forEach((dt, i) => {
        const dd = dt.nextElementSibling, key = txt(dt);
        if (!dd || dd.tagName !== 'DD') return;
        const k = rect(dt), d = rect(dd);
        const beside = Math.abs(k.top - d.top) < 0.6 * em && d.left >= k.right - 1;
        const under = d.top >= k.bottom - 1 && d.left <= k.left + 1;
        if (!beside && !under) add('keys', key, 'the key "' + key + '" is not beside or above its words');
        if (beside && d.width < 12 * em - 1) add('keys', key + '|w', 'the words of the key "' + key +
          '" are squeezed to ' + Math.round(d.width) + 'px');
        const nx = dts[i + 1];
        if (nx && rect(nx).top < Math.max(k.bottom, d.bottom) - 1)
          add('keys', key + '|next', 'the key "' + txt(nx) + '" sits beside the words of "' + key + '"');
      });
    }
    timed('title', t0); t0 = performance.now();
    const meet = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
      Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
    for (const sv of q('.chart svg', root)) {
      if (!shown(sv)) continue;
      const ch = sv.closest('.chart'), sr = rect(sv), body = px(cs(ch).fontSize);
      const box = sv.closest('.chart-scroll'), slides = box && ['auto', 'scroll'].includes(cs(box).overflowX);
      const from = slides ? rect(box).left - box.scrollLeft : 0;
      const cr = slides ? {left: from, right: from + box.scrollWidth} : rect(ch);
      const title = txt(ch.querySelector('h3') || ch);
      const ts = q('text', sv).filter(t => getComputedStyle(t).display !== 'none' &&
        t.getClientRects().length);
      const rs = ts.map(rect), axis = sv.querySelector('line.axis'), ar = axis && rect(axis);
      ts.forEach((t, i) => {
        const r = rs[i], name = 'the chart "' + title + '": "' + t.textContent + '"';
        for (let j = i + 1; j < ts.length; j++)
          if (meet(r, rs[j])) add('chart', title + '|' + t.textContent + '|' + ts[j].textContent,
            name + ' runs into "' + ts[j].textContent + '"');
        if (r.left < sr.left - 1 || r.right > sr.right + 1 || r.top < sr.top - 1 ||
          r.bottom > sr.bottom + 1 || r.left < cr.left - 1 || r.right > cr.right + 1)
          add('chart', title + '|' + t.textContent + '|out', name + ' is cut at its edge');
        const size = px(getComputedStyle(t).fontSize) * t.getScreenCTM().a;
        if (size > body + 0.5) add('chart', title + '|' + t.textContent + '|size', name + ' is ' +
          Math.round(size) + 'px beside ' + body + 'px words');
        if (size < body - 0.5) add('chart', title + '|' + t.textContent + '|small', name + ' is ' +
          size.toFixed(1) + 'px beside ' + body + 'px words');
        if (ar && t.classList.contains('x') && r.top < ar.bottom + 1)
          add('chart', title + '|' + t.textContent + '|axis', name + ' sits on the axis line');
      });
      if (sv.querySelector('rect.col'))
        for (const t of q('text.v', sv))
          if (getComputedStyle(t).display === 'none')
            add('chart', title + '|' + t.textContent + '|gone', 'the chart "' + title + '": the column ' +
              'value "' + t.textContent + '" is left out');
    }
    for (const b of q('button, .btn', root)) {
      const sv = b.querySelector(':scope > svg');
      if (!sv || !rect(sv).width || !shown(b) || b.closest('[hidden]')) continue;
      const bj = cs(b).display.includes('flex') ? cs(b).justifyContent : cs(b).textAlign;
      if (!/center/.test(bj)) continue;
      const tops = new Set(), rights = [], lefts = [];
      for (const n of b.childNodes) {
        const span = n.nodeType === 1 && n.tagName === 'SPAN' && !n.classList.contains('sr-only');
        if (n.nodeType !== 3 && !span) continue;
        const texts = n.nodeType === 3 ? [n] : [];
        if (span) {
          const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT);
          for (let t; (t = w.nextNode());) if (!t.parentElement.closest('.sr-only')) texts.push(t);
        }
        for (const t of texts) {
          const rg = document.createRange(); rg.selectNodeContents(t);
          for (const x of rg.getClientRects())
            if (x.width > 0) { tops.add(Math.round(x.top)); rights.push(x.right); lefts.push(x.left); }
        }
      }
      if (tops.size < 2) continue;
      const br = rect(b), bs = cs(b);
      const l = Math.min(rect(sv).left, ...lefts) - br.left - px(bs.borderLeftWidth);
      const r = br.right - px(bs.borderRightWidth) - Math.max(rect(sv).right, ...rights);
      if (Math.abs(l - r) > 6) add('centre', txt(b), 'the button "' + txt(b) + '" sits ' + Math.round(l) +
        'px from its left and ' + Math.round(r) + 'px from its right');
    }
    for (const b of q('button, .btn, [role=tab], [role=button], summary, label', root)) {
      if (!shown(b) || b.closest('[hidden]') || !txt(b)) continue;
      const fs = px(cs(b).fontSize);
      for (const sv of b.querySelectorAll(':scope > svg, :scope > .lk > svg')) {
        const ih = rect(sv).height;
        if (ih > 0 && ih < fs * 0.6 - 0.5) add('icon', txt(b), 'the control "' + txt(b) + '" has a ' +
          Math.round(ih) + 'px icon beside ' + fs + 'px words');
      }
    }
    for (const el of q('summary, .disc', root)) {
      if (!shown(el) || el.closest('[hidden]')) continue;
      const a = getComputedStyle(el, '::after');
      if (a.content === 'none' || a.display === 'none' || a.borderRightStyle !== 'solid') continue;
      const w = px(a.width), fs = px(cs(el).fontSize);
      if (w > 0 && w < fs * 0.3 - 0.5) add('chevron', txt(el), 'the fold "' + txt(el) + '" has a ' +
        Math.round(w) + 'px chevron beside ' + fs + 'px words');
    }
    for (const inp of q('input', root)) {
      if (!/^(text|search|email|number|url|password|tel)$/.test(inp.type) || rect(inp).height < 20) continue;
      const b = inp.nextElementSibling;
      if (!b || !b.matches('button, .btn') || !shown(inp) || !shown(b)) continue;
      const ir = rect(inp), br = rect(b);
      if (Math.abs(br.left - ir.right) > 1.5 || br.bottom < ir.top || br.top > ir.bottom) continue;
      if (Math.abs(ir.height - br.height) > 2) add('pair', nm(inp), 'the box ' + nm(inp) + ' is ' +
        Math.round(ir.height) + 'px tall beside its ' + Math.round(br.height) + 'px button');
    }
    for (const el of q('.ui-dots.balanced', root)) {
      if (!shown(el)) continue;
      if (cs(el).display !== 'block')
        add('dots', nm(el) + '|' + txt(el), 'the facts line "' + txt(el) + '" is laid out as ' +
          cs(el).display);
    }
    for (const el of q('*', root)) {
      const st = cs(el), n = parseInt(st.webkitLineClamp, 10);
      if (!(n > 0) || !shown(el) || el.scrollHeight <= el.clientHeight + 1) continue;
      const lh = parseFloat(st.lineHeight);
      if (!(lh > 0)) continue;
      const room = el.clientHeight - parseFloat(st.paddingTop);
      if (room > n * lh + 1.5)
        add('clamp', nm(el) + '|' + txt(el), nm(el) + ' "' + txt(el) + '" is cut at ' + n + ' lines in ' +
          Math.round(room) + 'px: the next line shows below them');
    }
    timed('chart', t0);
    return out;
  };

  const box = () => document.querySelector('.mtgbox-scrim .mtgbox');
  const settle = async () => {
    await tick();
    for (let i = 0; i < 10 && document.querySelector('.mtgbox .loading'); i++) await sleep(50);
    const drawn = () => [...document.querySelectorAll('.mtgbox h1, .mtgbox h2, .mtgbox h3')]
      .map(h => h.textContent + h.getBoundingClientRect().height).join('|');
    let was = drawn();
    for (let i = 0, still = 0; i < 60 && still < 6; i++) {
      await new Promise(requestAnimationFrame);
      const now = drawn();
      still = now === was ? still + 1 : 0;
      was = now;
    }
  };
  const closeBox = async () => {
    if (window.MtgBox && window.MtgBox.isOpen()) window.MtgBox.close();
    for (let i = 0; i < 20 && box(); i++) await sleep(20);
    await quiet();
  };
  const dots = (el) => el.tagName === 'BUTTON' && el.type === 'button' &&
    /…\s*$/.test((el.textContent || '').trim());
  const labels = (menu) => q('a,button', menu).map(txt).join('|');
  const layerSeen = new Set(o.layerSeen || []), layerNew = [];
  const hash = (str) => {
    let h = 0x811c9dc5;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h.toString(36) + '.' + str.length.toString(36);
  };
  const pageSig = (v) => [o.state, o.touch, innerWidth, innerHeight, v.zoom, v.theme, v.app,
    [...document.documentElement.attributes].map(a => a.name + '=' + a.value).join(' '),
    document.body.className, (document.querySelector('.mtgbox-scrim .mtgbox') || {}).id,
    q('link[rel=stylesheet],script[src]').map(e => e.href || e.src).join(' ')]
    .join('|');
  const untokened = (html) => html
    .replace(/(<input[^>]*name="(?:csrf|shown)"[^>]*value=")[^"]*/g, '$1')
    .replace(/(<input[^>]*value=")[^"]*("[^>]*name="(?:csrf|shown)")/g, '$1$2');
  const layerKey = (v, what) => hash(pageSig(v) + '|' + untokened(what));
  const measuredBefore = (key, kind) => {
    const hit = layerSeen.has(key);
    T[(hit ? 'hit-' : 'new-') + kind] = (T[(hit ? 'hit-' : 'new-') + kind] || 0) + 1000;
    if (hit) return true;
    layerSeen.add(key); layerNew.push(key);
    return false;
  };
  const layers = async (v) => {
    const out = [], kinds = new Set();
    const mark = (s) => { window.name = 'opening ' + s; };
    const tag = (label, f) => out.push(f + ' [' + label + ']');
    const t0 = performance.now();
    for (const d of q('details.dd')) {
      const sm = d.querySelector(':scope > summary'), panel = d.querySelector(':scope > .menu');
      if (!sm || !panel || !shown(sm)) continue;
      const dr = rect(sm), at = [dr.x, dr.y, dr.width, dr.height].map(Math.round).join(',');
      if (measuredBefore(layerKey(v, 'dd|' + d.outerHTML + '|' + at), 'dd')) continue;
      const label = 'menu ' + (sm.getAttribute('aria-label') || txt(sm) || d.className).slice(0, 24);
      mark(label); sm.click(); await tick();
      if (!d.open) d.open = true;
      const kind = 'dd|' + labels(panel);
      if (!kinds.has(kind)) {
        kinds.add(kind);
        for (const f of measure(panel, v)) tag(label, f);
        const done = new Set();
        for (;;) {
          const it = q('button', panel).filter(dots).find(b => !done.has(b));
          if (!it) break;
          done.add(it);
          if (!d.open) { sm.click(); await tick(); if (!d.open) d.open = true; }
          mark(label + ' › ' + txt(it)); it.click(); await settle();
          const b = box();
          if (b) { for (const f of measure(b, v)) tag(label + ' › ' + txt(it), f); await closeBox(); }
        }
      }
      if (d.open) { sm.click(); await tick(); }
      if (d.open) d.removeAttribute('open');
      await quiet();
    }
    let tl = performance.now(); timed('L-dd', t0);
    for (const k of q('button[aria-haspopup=menu]')) {
      if (!shown(k) || k.closest('details.dd') || k.type !== 'button') continue;
      const kr = rect(k);
      const at = [kr.x, kr.y, kr.width, kr.height].map(Math.round).join(',');
      if (measuredBefore(layerKey(v, 'ctx|' + k.outerHTML + '|' + at), 'ctx')) continue;
      const label = 'menu ' + (k.getAttribute('aria-label') || txt(k) || nm(k)).slice(0, 30);
      mark(label); k.click(); await tick();
      const m = document.querySelector('.menu.ctxmenu');
      if (!m) continue;
      const kind = 'ctx|' + labels(m);
      if (kinds.has(kind)) { if (window.MtgMenu) window.MtgMenu.close(false); await quiet(); continue; }
      kinds.add(kind);
      for (const f of measure(m, v)) tag(label, f);
      const done = new Set();
      for (;;) {
        if (!document.querySelector('.menu.ctxmenu')) { k.click(); await tick(); }
        const menu = document.querySelector('.menu.ctxmenu');
        if (!menu) break;
        const it = q('button', menu).filter(dots).find(b => !done.has(txt(b)));
        if (!it) break;
        done.add(txt(it));
        mark(label + ' › ' + txt(it)); it.click(); await settle();
        const b = box();
        if (b) { for (const f of measure(b, v)) tag(label + ' › ' + txt(it), f); await closeBox(); }
        if (document.querySelector('.menu.ctxmenu') && window.MtgMenu) {
          window.MtgMenu.close(false); await quiet();
        }
      }
      if (window.MtgMenu && window.MtgMenu.isOpen()) { window.MtgMenu.close(false); await quiet(); }
    }
    timed('L-ctx', tl); tl = performance.now();
    for (const el of q('.ui-box')) {
      if (!window.MtgBox) break;
      if (measuredBefore(layerKey(v, 'box|' + el.outerHTML), 'box')) continue;
      mark('box #' + el.id); window.MtgBox.openElement(el.id); await settle();
      const b = box();
      if (b) {
        for (const f of measure(b, v)) tag('box ' + txt(b.querySelector('h2') || b), f);
        await closeBox();
      }
    }
    timed('L-box', tl); tl = performance.now();
    for (const bt of q('button').filter(dots)) {
      if (!shown(bt) || bt.closest('details.dd, .menu, .mtgbox, .sp-filters')) continue;
      if (kinds.has('btn|' + txt(bt))) continue;
      kinds.add('btn|' + txt(bt));
      if (measuredBefore(layerKey(v, 'btn|' + bt.outerHTML), 'btn')) continue;
      mark('button ' + txt(bt)); bt.click(); await settle();
      const b = box();
      if (b) { for (const f of measure(b, v)) tag('box ' + txt(bt), f); await closeBox(); }
    }
    timed('L-btn', tl); tl = performance.now();
    mark('the shortcuts box');
    document.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true, cancelable: true }));
    await settle();
    if (box()) { for (const f of measure(box(), v)) tag('shortcuts box', f); await closeBox(); }
    timed('L-keys', tl); tl = performance.now();
    const open = document.querySelector('.sp-open');
    if (open && shown(open)) {
      mark('the filter sheet'); open.click(); await tick();
      const sheet = document.querySelector('.sp-filters.open');
      if (sheet) {
        for (const f of measure(sheet, v)) tag('filter sheet', f);
        for (const d of q('details.pickm', sheet)) {
          d.open = true; await tick();
          for (const f of measure(d, v)) tag('filter sheet › ' + txt(d.querySelector('summary')), f);
          d.open = false; await tick();
        }
        if (window.MtgSearchPanel) window.MtgSearchPanel.closeSheet(); else sheet.classList.remove('open');
        await quiet();
      }
    }
    await quiet();
    window.name = '';
    timed('L-sheet', tl);
    timed('layers', t0);
    return out;
  };

  const html = document.documentElement;
  const rootInline = [html.style.getPropertyValue('font-size'), html.style.getPropertyPriority('font-size')];
  const restoreRoot = () => rootInline[0] ?
    html.style.setProperty('font-size', rootInline[0], rootInline[1]) :
    html.style.removeProperty('font-size');
  const zoomOn = (zoom) => {
    if (zoom === 'root') { html.style.setProperty('font-size', '28px', 'important'); return restoreRoot; }
    if (zoom === 'browser') { html.style.setProperty('font-size', '200%', 'important'); return restoreRoot; }
    if (zoom === 'text') {
      const els = [html, ...q('body, body *')];
      const saved = els.map(el => [el, el.style.getPropertyValue('font-size'),
        el.style.getPropertyPriority('font-size')]);
      const fs = els.map(el => px(cs(el).fontSize));
      els.forEach((el, i) => {
        if (fs[i]) el.style.setProperty('font-size', fs[i] * 2 + 'px', 'important');
      });
      return () => saved.forEach(([el, val, pr]) => val ? el.style.setProperty('font-size', val, pr) :
        el.style.removeProperty('font-size'));
    }
    return () => {};
  };
  const fingerprint = () => q('body *').map(el => {
    const r = rect(el); return (r.x | 0) + ',' + (r.y | 0) + ',' + (r.width | 0) + ',' + (r.height | 0);
  }).join(';');
  const theme0 = html.getAttribute('data-theme');
  const all = [];
  let undo = () => {};
  for (const zoom of o.zooms) {
    let t0 = performance.now();
    undo();
    undo = zoomOn(zoom);
    const v = { zoom, theme: 'light', app: false };
    html.setAttribute('data-theme', 'light'); window.dispatchEvent(new Event('resize')); await (STILL_JS)();
    timed('zoom', t0); t0 = performance.now();
    const fp = fingerprint();
    timed('fp', t0);
    let found = measure(document.body, v);
    if (o.layers.includes(zoom)) found.push(...await layers(v));
    all.push(...found.map(f => zoom + ' light: ' + f));
    t0 = performance.now();
    html.setAttribute('data-theme', 'dark');
    let dark = fingerprint() !== fp;
    if (dark) { await tick(); dark = fingerprint() !== fp; }
    timed('fp', t0);
    if (dark) all.push(...measure(document.body, { ...v, theme: 'dark' }).map(f => zoom + ' dark: ' + f));
    if (o.app) {
      t0 = performance.now();
      document.body.classList.add('app'); await tick();
      const app = fingerprint() !== fp;
      timed('fp', t0);
      if (app) all.push(...measure(document.body, { ...v, app: true }).map(f => zoom + ' app: ' + f));
      document.body.classList.remove('app');
    }
  }
  {
    const t0 = performance.now();
    if (theme0 === null) html.removeAttribute('data-theme'); else html.setAttribute('data-theme', theme0);
    undo(); window.dispatchEvent(new Event('resize')); await tick();
    timed('zoom', t0);
  }
  all.push(...layerNew.map(k => 'layer: ' + k));
  if (o.profile) {
    const ms = Object.fromEntries(Object.entries(T).map(([k, t]) => [k, Math.round(t)]));
    all.push('time: ' + JSON.stringify(ms));
  }
  return all;
}"""
CHECKS = CHECKS.replace("BACK_PENDING_JS", BACK_PENDING).replace("STILL_JS", STILL_JS)


def _goto(page, url: str):
    from playwright.sync_api import Error as PlaywrightError

    try:
        page.wait_for_function(f"() => !({BACK_PENDING})()", timeout=5_000)
    except PlaywrightError:
        pass
    for attempt in range(5):
        r = open_page(page, url)
        if r is not None and r.status in (429, 503) and attempt < 4:
            page.wait_for_timeout(1500)
            continue
        return r
    return r


CHECKS = CHECKS.replace("BOX_RULES_JS", ui_matrix.BOX_RULES)


def test_the_shards_hold_every_page_once() -> None:
    every = sorted(_site("p01"))
    held = sorted(page for shard in _shards("p01") for page in shard)
    assert held == every and len(set(every)) == len(every)


@pytest.mark.parametrize("shard", range(SHARDS))
def test_every_page_holds_its_text_and_controls_at_every_size(server: Server, shard: int) -> None:  # noqa: F811
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid, pending = _seed(server)
    with server.db.tx() as c:
        for i, name in enumerate(CARDS[-2:]):
            c.execute(
                "INSERT INTO binder_records (sub, rid, scryfall_id, name, finish, quantity, row_json) "
                "VALUES ('user-1', ?, '', ?, 'nonfoil', 3, '{}')",
                (900 + i, name),
            )
    sids = {"admin": sid, "member": _member(server), "out": ""}
    pacer = server.app.state.gateway.archidekt.pacer
    pacer.max_per_minute = 0
    pacer.page_reserve = 0
    server.app.state.gateway.decks.archidekt_budget.per_window = 10**6
    pages = _shards(pending)[shard]
    if os.environ.get("CRAWL_PAGES"):
        pages = [(path, state) for path, state in pages if re.search(os.environ["CRAWL_PAGES"], path)]
    problems: list[str] = []
    errors: list[str] = []
    profile = bool(os.environ.get("CRAWL_PROFILE"))
    spent: dict[str, float] = {}
    layer_seen: set[str] = set()
    walls: list[tuple[str, str, float, float]] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        contexts: dict[tuple[str, bool], object] = {}

        def page_for(state: str, touch: bool):
            key = (state, touch)
            if key not in contexts:
                widths = PHONE_WIDTHS if touch else DESKTOP_WIDTHS
                ctx = browser.new_context(
                    viewport={"width": widths[0], "height": 860}, has_touch=touch, reduced_motion="reduce"
                )
                if sids[state]:
                    ctx.add_cookies([{"name": "mtg_session", "value": sids[state], "url": server.base}])
                ctx.route(
                    re.compile(r"https://cards\.scryfall\.io/.*"),
                    lambda r: r.fulfill(content_type="image/png", body=PNG),
                )
                ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda r: r.abort())
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: errors.append(str(e)))
                contexts[key] = pg
            return contexts[key]

        for path, state in pages:
            for touch, widths in ((True, PHONE_WIDTHS), (False, DESKTOP_WIDTHS)):
                page = page_for(state, touch)
                server.db.delete_prefs("user-1", prefixes=("view.",))
                started = time.perf_counter()
                r = _goto(page, f"{server.base}{path}")
                assert r is not None and r.status == 200, (path, state, r and r.status)
                page.wait_for_function(SHEETS_LOADED, timeout=10_000)
                root_none = page.evaluate(
                    "() => parseFloat(getComputedStyle(document.documentElement).fontSize)"
                )
                page.evaluate(OPEN_FOLDS)
                loaded = time.perf_counter()
                seen: dict[str, int] = {}
                for w in widths:
                    resize(page, {"width": w, "height": 860})
                    redrawn(page)
                    opts = {
                        "touch": touch,
                        "app": touch,
                        "boxSel": BOXES,
                        "hostile": HOSTILE,
                        "allowCut": ALLOW_CUT,
                        "allowLong": ALLOW_LONG,
                        "allowHide": ALLOW_HIDE,
                        "allowFull": ALLOW_FULL,
                        "allowOver": ALLOW_OVER,
                        "zooms": ZOOMS,
                        "layers": LAYERS_AT.get(w, []),
                        "rootNone": root_none,
                        "state": state,
                        "layerSeen": sorted(layer_seen),
                        "profile": profile,
                    }
                    try:
                        found = page.evaluate(CHECKS, [opts])
                    except PlaywrightError as exc:
                        try:
                            what = page.evaluate("window.name") or "?"
                            page.evaluate("window.name = ''")
                        except PlaywrightError:
                            what = "?"
                        problems.append(
                            f"{path} [{state}] @{w}px: {what} left the page for {page.url} ({exc})"
                        )
                        open_page(page, f"{server.base}{path}")
                        continue
                    for f in found:
                        if f.startswith("layer: "):
                            layer_seen.add(f[7:])
                            continue
                        if f.startswith("time: "):
                            for k, ms in json.loads(f[6:]).items():
                                spent[k] = spent.get(k, 0) + ms
                            continue
                        variant, _, what = f.partition(": ")
                        key = re.sub(r"\d+(\.\d+)?", "#", what)
                        if key in seen:
                            seen[key] += 1
                            continue
                        seen[key] = 1
                        problems.append(f"{path} [{state}] @{w}px {variant}: {what}")
                walls.append(
                    (path, "phone" if touch else "computer", loaded - started, time.perf_counter() - loaded)
                )
        browser.close()
    if os.environ.get("SWEEP_OUT"):
        Path(f"{os.environ['SWEEP_OUT']}-{shard}.txt").write_text("\n".join(problems))
        if profile:
            Path(f"{os.environ['SWEEP_OUT']}-{shard}.json").write_text(
                json.dumps({"checks": spent, "pages": walls})
            )
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 80 else ""
    assert problems == [], "\n".join(problems[:80]) + more


@pytest.mark.parametrize(
    "html, found",
    [
        ("<p style='font-size:max(16px,1rem)'>Nearly doubled</p>", True),
        ("<div class=ui-head><p style='font-size:16px'>Fixed words</p></div>", True),
        ("<h3 style='font-size:min(1rem,20px)'>Under a heading</h3>", True),
        ("<h2 style='font-size:1rem;max-width:9rem'><span style='font-size:14px'>Fixed</span></h2>", True),
        (
            "<style>.narrow{display:none} main{container-type:inline-size}"
            " @container (max-width:20rem){.wide{display:none} .narrow{display:block}}</style>"
            "<p class=wide>Price</p><p class=narrow style='font-size:14px'>Price: low</p>",
            True,
        ),
        ("<p style='font-size:1rem'>Doubled</p>", False),
        ("<h2 style='font-size:max(1rem,min(1.2rem,6vw))'>At its written limit</h2>", False),
        ("<h3 style='font-size:max(1rem,min(1.05rem,6vw))'>Sub</h3>", False),
        (
            "<div class=banner><h1 class=deckname style='font-size:min(1.357rem,6vw)'>Below</h1></div>",
            True,
        ),
        ("<h3 style='font-size:min(1.05rem,6vw)'>Below the text</h3>", True),
        ("<h2 style='font-size:min(1.2rem,6vw)'>Below the text</h2>", True),
        ("<h2 style='font-size:max(1rem,min(1.25rem,8vw))'>A box's title over the written limit</h2>", False),
        ("<h2 style='font-size:min(1.25rem,5vw)'>Under the written limit</h2>", True),
        (
            "<h2 style='font-size:22px'>Deck <span class=cn style='font-size:11px'>12 cards</span></h2>",
            True,
        ),
        ("<h1 style='font-size:min(2rem,10vw)'>A title at its written limit</h1>", False),
        ("<h1 style='font-size:min(2rem,10vw)'>Page <span class=cn>9</span></h1>", False),
        (
            "<h1 style='font-size:min(2rem,10vw)'>Page <span class=cn style='font-size:.55em'>9</span></h1>",
            False,
        ),
        (
            "<h1 style='font-size:min(2rem,10vw)'>Page <span class=cn style='font-size:15px'>9</span></h1>",
            True,
        ),
        (
            "<div class=banner><h1 class=deckname style='font-size:max(1rem,min(1.357rem,6vw))'>Deck</h1>"
            "</div>",
            False,
        ),
        ("<div class=banner><h1 class=deckname style='font-size:min(1.357rem,5.5vw)'>Deck</h1></div>", True),
        ("<h1 class=deckname style='font-size:max(1rem,min(1.357rem,6vw))'>Deck</h1>", True),
        ("<h1 style='font-size:min(2rem,8vw)'>A title under its limit</h1>", True),
        (
            "<h1 style='font-size:min(2rem,10vw)'>Page"
            " <span class=cn style='font-size:min(1rem,5vw)'>9</span></h1>",
            False,
        ),
        ("<nav class=tabbar><a style='font-size:min(.8rem,16px)'>Home</a></nav>", False),
    ],
)
def test_text_that_does_not_double_is_found(html: str, found: bool) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 360, "height": 860})
        page.set_content(
            "<!doctype html><style>html{font-size:14px}body{font-size:1rem}</style><main>" + html + "</main>"
        )
        opts = {
            "touch": True,
            "app": False,
            "boxSel": BOXES,
            "hostile": HOSTILE,
            "allowCut": ALLOW_CUT,
            "allowLong": ALLOW_LONG,
            "allowHide": ALLOW_HIDE,
            "allowFull": ALLOW_FULL,
            "allowOver": ALLOW_OVER,
            "zooms": ["none", "root", "browser"],
            "layers": [],
            "rootNone": 14,
            "state": "admin",
            "layerSeen": [],
            "profile": False,
        }
        got = [f for f in page.evaluate(CHECKS, [opts]) if "text stays" in f]
        browser.close()
    assert bool(got) is found, got
