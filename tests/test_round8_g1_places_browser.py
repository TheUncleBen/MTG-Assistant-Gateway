from __future__ import annotations

from typing import Any

import pytest

from . import ui_matrix as M
from .test_look_points_browser import site, visit
from .waits import open_page, redrawn, settled

__all__ = ["site", "visit"]

KIT = """(() => {
const q = s => document.querySelector(s);
const all = s => [...document.querySelectorAll(s)].filter(e => e.getClientRects().length);
const B = e => e.getBoundingClientRect(), C = e => getComputedStyle(e);
const T = e => { const g = document.createRange(); g.selectNodeContents(e);
  return g.getBoundingClientRect(); };
const mid = r => (r.top + r.bottom) / 2;
const has = (s, w) => all(s).find(e => e.textContent.replace(/\\u00a0/g, ' ').includes(w));
const near = (a, b, d = 1) => Math.abs(a - b) <= d;
const say = (ok, ...seen) => ok ? "" : "seen: " + JSON.stringify(seen);
return { q, all, B, C, T, mid, has, near, say }; })()"""

PLACES: dict[str, tuple[str, int, float, bool, str]] = {
    "the two buttons of the playtest guide share their row evenly": (
        "/decks/42/goldfish",
        360,
        1,
        True,
        """({ all, B, near, say }) => {
        const b = all('.gf-guide-btns > button').map(B);
        return say(b.length === 2 && near(b[0].width, b[1].width), b.map(r => r.width)); }""",
    ),
    "a deck name is as large as the other values of its settings": (
        "/decks/42/settings",
        1280,
        1,
        False,
        """({ q, C, near, say }) => {
        const s = parseFloat(C(q('textarea.oneline')).fontSize);
        return say(near(s, 14, .1), s); }""",
    ),
    "a text field leaves no empty line under itself": (
        "/decks/42/settings",
        1280,
        1,
        False,
        """({ q, B, near, say }) => {
        const t = q('textarea.oneline'), c = t.closest('.ctl');
        return say(near(B(t).bottom, B(c).bottom), B(t).bottom, B(c).bottom); }""",
    ),
    "the words of a settings row stand in the middle of their row": (
        "/decks/42/settings",
        1280,
        1,
        False,
        """({ all, C, say }) => {
        const l = all('.ui-row label:not(.switch)');
        return say(l.length > 3 && l.every(e => C(e).marginTop === '0px'), l.map(e => C(e).marginTop)); }""",
    ),
    "a switch stands level with its name on a phone": (
        "/decks/42/settings",
        360,
        2,
        True,
        """({ all, B, T, mid, say }) => {
        const r = all('.ui-row').filter(e => e.querySelector('.switch') && e.querySelector('.help'));
        const d = r.map(e => mid(B(e.querySelector('.switch .track'))) - mid(T(e.querySelector('label'))));
        return say(d.length > 1 && d.every(x => Math.abs(x) < 4), d); }""",
    ),
    "the switch of a settings row without help stands level with its name": (
        "/account/details/email",
        1280,
        1,
        False,
        """({ all, B, C, mid, say }) => {
        const r = all('.ui-row').filter(e => e.querySelector('.switch'));
        const d = r.map(e => mid(B(e.querySelector('.switch .track'))) - mid(B(e)));
        const m = r.map(e => C(e.querySelector('label:not(.switch)') || e.querySelector('.lbl')).marginTop);
        return say(r.length > 1 && m.every(x => x === '0px'), d, m); }""",
    ),
    "a red button keeps clear of its sentence on a phone": (
        "/decks/42/settings",
        360,
        1,
        True,
        """({ B, T, has, say }) => {
        const b = has('.ui-row .ctl button, .ui-row .ctl .btn', 'Delete deck'), r = b.closest('.ui-row');
        const h = r.querySelector('.help, .lab, label');
        return say(B(b).top - T(h).bottom >= 9, B(b).top - T(h).bottom); }""",
    ),
    "a hint keeps clear of the field under it on a phone": (
        "/account/details/defaults",
        360,
        1,
        True,
        """({ all, B, T, say }) => {
        const r = all('.ui-row').filter(e => e.querySelector('.help + .ctl') 
          && !e.querySelector('.switch'));
        const d = r.map(e => B(e.querySelector('.ctl')).top - T(e.querySelector('.help')).bottom);
        return say(d.length > 0 && d.every(x => x >= 5), d); }""",
    ),
    "the fade of a long text stays inside the field's frame": (
        "/decks/42/settings",
        1280,
        1,
        False,
        """({ q, B, C, near, say }) => {
        const t = q('.ui-tafade > textarea'), w = t.parentElement;
        return say(C(t).display === 'block' && near(B(w).bottom, B(t).bottom), C(t).display,
          B(w).bottom, B(t).bottom); }""",
    ),
    "no hole between a category's count and its note": (
        "/decks/42",
        1280,
        2,
        False,
        """({ all, B, say }) => {
        const m = all('.stackhead .meta').find(e => e.nextElementSibling
          && e.nextElementSibling.matches('.outtag'));
        if (!m) return say(false, 'no count');
        const g = m.nextElementSibling, over = B(g).top - B(m).bottom,
          under = B(m.closest('.stackhead').nextElementSibling).top - B(g).bottom;
        return say(over <= under + 1, over, under); }""",
    ),
    "the arrow of a capsule keeps clear of its words at large text": (
        "/decks/42",
        1280,
        2,
        False,
        """({ all, C, say }) => {
        const d = all('summary.fold-btn, .disc').map(e => parseFloat(C(e).columnGap));
        return say(d.length && d.every(x => x > 12), d); }""",
    ),
    "a capsule stays a full pill at large text": (
        "/activity",
        1280,
        2,
        False,
        """({ all, B, C, say }) => {
        const d = all('.ui-cap').map(e => [B(e).height - 2 * parseFloat(C(e).borderTopWidth),
          parseFloat(C(e).borderTopLeftRadius)]);
        return say(d.length && d.every(x => x[1] >= x[0] / 2), d); }""",
    ),
    "two capsules under each other have one size of words": (
        "/proposals/p01",
        1280,
        1,
        False,
        """({ all, C, say }) => {
        const d = all('.ui-drawer summary.fold-btn, .ui-drawer .ui-cap').map(e => [C(e).fontSize,
          C(e).paddingLeft]);
        return say(d.length > 1 && new Set(d.map(String)).size === 1, d); }""",
    ),
    "a capsule that fills its line ends in line with its neighbours": (
        "/account/details/archidekt",
        360,
        2,
        True,
        """({ B, has, near, say }) => {
        const s = has('summary.fold-btn', 'What linking gives'), p = s.parentElement;
        return say(near(B(s).right - 4, B(p).right) && near(B(s).left + 4, B(p).left), B(s).right,
          B(p).right); }""",
    ),
    "the last panel of a report starts in line with the others": (
        "/history/reports/r1",
        1280,
        1,
        False,
        """({ all, B, C, has, near, say }) => {
        const s = has('details.raw > summary', 'Raw output'),
          h = all('.rv-page .panel h2, .rv-page .ui-card h2')[0];
            const p = s.closest('.panel, .ui-card'), x = B(s).left + 4 - B(p).left;
              return say(near(x, parseFloat(C(p).paddingLeft) + 1), x, C(p).paddingLeft); }""",
    ),
    "the type lines of a row of cards are level": (
        "/decks/42?view=grid",
        720,
        2,
        True,
        """({ all, B, say }) => {
        const rows = {}; all('.deckview .c > .ph').forEach(p => { const c = Math.round(B(p).top);
          (rows[c] = rows[c] || []).push(Math.round(B(p.querySelector('.ty')).bottom)); });
            const d = Object.values(rows).filter(r =>
              r.length > 1).map(r => Math.max(...r) - Math.min(...r));
                return say(d.length > 2 && Math.max(...d) <= 2, d); }""",
    ),
    "the owned mark of a stacked card starts at its name on a narrow phone": (
        "/decks/42?view=stacks",
        360,
        2,
        True,
        """({ all, B, T, say }) => {
        const d = all('.deckview.stacks .c:not(:has(> .qty:not([hidden]))) > .owned').map(o =>
          { const n = o.parentElement.querySelector('.ph .nm'); return n && B(o).left - T(n).left;
            }).filter(x => x !== null); return say(d.length && d.every(x => Math.abs(x) < 8), d); }""",
    ),
    "the first title of Home keeps its distance from the button above": (
        "/",
        1280,
        2,
        False,
        """({ B, T, has, say }) => {
        const b = has('.ui-head.phead .btn, .ui-head.phead a', 'New deck'), h = has('h2', 'Needs you');
          return say(T(h).top - B(b).bottom > 34, T(h).top - B(b).bottom); }""",
    ),
    "the panel of decks on Home has the same room as its neighbours": (
        "/",
        1280,
        2,
        False,
        """({ all, C, say }) => {
        const d = all('.home .panel, .home .ui-card').map(e => C(e).paddingLeft);
          return say(new Set(all('.home .home-decks > .panel').map(e => C(e).paddingLeft)).has('28px'),
            d); }""",
    ),
    "a tile's picture fills the tile where only a strip would be left": (
        "/decks",
        884,
        1,
        True,
        """({ all, B, say }) => {
        const d = all('ul.decklist.grid .thumb').map(t => B(t.parentElement).width - B(t).width);
        return say(d.length && d.every(x => x < 2.5), d); }""",
    ),
    "one long deck name does not move the menus of other tiles": (
        "/users/alice",
        834,
        1,
        True,
        """({ all, say }) => {
        const d = all('ul.decklist.grid .deck'), w = d.map(e => e.classList.contains('wide-word'));
        return say(d.length > 2 && w.filter(x => x).length <= 2,
          d.map(e => e.querySelector('.name').textContent.slice(0, 20)), w); }""",
    ),
    "the two buttons of a tile are not stretched over a wide panel": (
        "/",
        940,
        1,
        False,
        """({ B, has, say }) => {
        const b = has('.home .connect .go .btn, .home .connect .go button', 'Guided setup');
        return say(b && B(b).width < 220, b && B(b).width); }""",
    ),
    "the two buttons of a tile are equally wide": (
        "/",
        720,
        2,
        True,
        """({ all, B, near, say }) => {
        const b = all('.home .connect .go > *').map(e => B(e).width);
        return say(b.length > 1 && near(b[0], b[1]), b); }""",
    ),
    "the count of a result list stands beside the switches": (
        "/cards?q=s",
        800,
        2,
        True,
        """({ q, all, B, mid, say }) => {
        const c = q('.spanel .rbar'), n = all('.spanel .rbar > *').map(e => [e.className, mid(B(e))]);
        const rows = [...new Set(n.map(x => Math.round(x[1] / 20)))];
        const alone = n.filter(x => n.filter(y => Math.abs(y[1] - x[1]) < 20).length === 1 
          && /^cnt/.test(x[0]));
        return say(alone.length === 0, c.className, n); }""",
    ),
    "a button of two lines has room above and below its words": (
        "/collection",
        940,
        2,
        False,
        """({ C, has, say }) => {
        const b = has('.wdg .go a, .wdg .go button', 'Open on Archidekt');
        return say(b && parseFloat(C(b).paddingTop) >= 7, b && C(b).paddingTop); }""",
    ),
    "two buttons stand side by side where they fit": (
        "/collection",
        720,
        2,
        True,
        """({ B, has, near, say }) => {
        const a = has('.wdg .go a', 'Scan cards'), b = has('.wdg .go a', 'Import a list');
        return say(near(B(a).top, B(b).top), B(a).top, B(b).top); }""",
    ),
    "a row of one line is as low on a narrow screen as on a wide one": (
        "/collection/lists",
        720,
        2,
        True,
        """({ all, B, say }) => {
        const d = all('.ygrp .yrow').map(e => B(e).height);
          return say(d.length > 2 && Math.min(...d) < 76, d); }""",
    ),
    "a row of the watchlist says Details from a 600 px window on": (
        "/watchlist",
        600,
        1,
        True,
        """({ all, say }) => {
        const b = all('.ui-table .act .btn').map(e => e.innerText.trim());
          return say(b.length && b.every(x => /Details|Close|Open/.test(x)), b); }""",
    ),
    "the labels of a stacked row stand on one line": (
        "/watchlist",
        1280,
        2,
        False,
        """({ C, has, say }) => {
        const l = has('.ui-table .tr:not(.th) :is(.cl, .lb, .cel > span)', '30 days');
          return say(l && C(l.closest('.cel')).alignSelf !== 'auto',
            l && C(l.closest('.cel')).alignSelf); }""",
    ),
    "the arrow of a row stands level with its menu dots": (
        "/watchlist",
        360,
        2,
        True,
        """({ all, C, say }) => {
        const c = all('.ui-table .act .btn > .chev').map(e => parseFloat(C(e).paddingBottom));
          return say(c.length && c.every(x => x > 4), c); }""",
    ),
    "Open and Details are equally wide in one column": (
        "/history",
        1280,
        1,
        False,
        """({ all, B, say }) => {
        const d = all('.ui-table .tr:not(.group) .act > .btn').map(e => Math.round(B(e).width));
          return say(d.length > 1 && new Set(d).size === 1, d); }""",
    ),
    "the dot at the end of a line stays inside its tile": (
        "/proposals",
        1280,
        1,
        False,
        """({ all, B, C, T, say }) => {
        const d = all('.wdg .ui-dots.balanced').map(e => { const t = e.closest('.wdg');
          return B(t).right - Math.max(...[...e.children].map(c =>
            T(c).right)) - parseFloat(C(t).paddingRight); });
              return say(d.length && d.every(x => x > -1.5) && all('.ui-dots.balanced').every(e =>
                parseFloat(C(e).paddingRight) > 5), d); }""",
    ),
    "the time in a row of the activity list has the size of its neighbours": (
        "/activity",
        1280,
        1,
        False,
        """({ all, C, near, say }) => {
        const t = all('.act-table .tr:not(.th) .ui-when')[0],
          c = t.closest('.tr').querySelector('.cel, .c-app, .ui-app');
            return say(near(parseFloat(C(t).fontSize), 12.6, .2), C(t).fontSize); }""",
    ),
    "three short filters do not take three lines": (
        "/activity",
        940,
        2,
        False,
        """({ all, B, say }) => {
        const d = all('.ui-tools .f').map(e => Math.round(B(e).top));
          return say(d.length === 3 && new Set(d).size < 3, d); }""",
    ),
    "the number on the side menu has room at its sides": (
        "/",
        1280,
        2,
        False,
        """({ all, C, say }) => {
        const n = all('.tabbar a .nb')[0];
          return say(n && parseFloat(C(n).paddingLeft) >= 5 && C(n).boxShadow !== 'none',
            n && C(n).paddingLeft, n && C(n).boxShadow); }""",
    ),
    "the lock of the apply box stands level with its line": (
        "/proposals/p01",
        834,
        2,
        True,
        """({ all, B, C, mid, say }) => {
        const h = all('.guard-hint')[0], s = h.querySelector('svg'), lh = parseFloat(C(h).lineHeight);
          return say(Math.abs(mid(B(s)) - (B(h).top + lh / 2)) < 2, mid(B(s)) - B(h).top, lh / 2); }""",
    ),
    "the names of the approval modes are as large on a phone as elsewhere": (
        "/account/assistants/default",
        360,
        1,
        True,
        """({ all, C, say }) => {
        const d = all('.mode-pick').map(e => C(e).fontSize);
          return say(d.length === 3 && d.every(x => x === '14px'), d); }""",
    ),
    "the arrow of a mode stands level with its words at large text": (
        "/account/assistants/default",
        834,
        2,
        True,
        """({ all, B, T, mid, say }) => {
        const d = all('.mode-list > *').map(e =>
          { const a = e.querySelector('details.mode-info > summary'), w = e.querySelector('.mode-pick');
            return a && w && mid(B(a)) - mid(T(w)); }).filter(x => x !== null);
              return say(d.length === 3 && d.every(x => Math.abs(x) < 3), d); }""",
    ),
    "a value keeps the same room at the right as on wide screens": (
        "/account/details",
        360,
        1,
        True,
        """({ B, T, has, say }) => {
        const v = has('.yrow .val', 'MTG Assistant Gateway'), g = v.closest('.rows');
          return say(B(g).right - T(v).right >= 10, B(g).right - T(v).right); }""",
    ),
    "a group's label starts in line with its rows": (
        "/install",
        360,
        1,
        True,
        """({ q, T, has, near, say }) => {
        const l = has('.ui-group', 'Which app'), r 
          = l.parentElement.querySelector('.yrow .lbl') || q('.ygrp .yrow .lbl');
        return say(near(T(l).left, T(r).left, 1.5), T(l).left, T(r).left); }""",
    ),
    "tiles with an orange top have their words level with the others": (
        "/history/reports/r1",
        1280,
        1,
        False,
        """({ all, B, T, near, say }) => {
        const a = all('.wdg:is(.accent,.alert)')[0], o 
          = all('.wdg:not(.accent,.alert)').find(e => near(B(e).top, B(a).top));
        return say(a && o && near(T(a).top, T(o).top, .6), a && T(a).top, o && T(o).top); }""",
    ),
    "the two pick lists of Alerts are equally wide": (
        "/notifications",
        600,
        1,
        True,
        """({ all, B, near, say }) => {
        const d = all('.ui-tools .f').map(e => B(e).width);
        return say(d.length === 2 && near(d[0], d[1]), d); }""",
    ),
    "two pick lists share a row where they fit": (
        "/notifications",
        673,
        2,
        True,
        """({ all, B, near, say }) => {
        const d = all('.ui-tools .f').map(e => B(e).top);
        return say(d.length === 2 && near(d[0], d[1]), d); }""",
    ),
    "a grey label stays a pill in the open row": (
        "/proposals/p01",
        1280,
        1,
        False,
        """({ q, C, say }) => {
        const r = q('.ui-table .tr.open'); const s = document.createElement('span');
        s.className = 'ui-lbl grey'; s.textContent = 'Expired'; r.appendChild(s);
        return say(C(s).backgroundColor !== C(r).backgroundColor, C(s).backgroundColor,
          C(r).backgroundColor); }""",
    ),
    "a date may stand under the arrow and the dots of its row": (
        "/proposals",
        360,
        1,
        True,
        """({ all, C, say }) => {
        const s = all('.ui-table.ui-rows .tr .title > .t ~ .sub')[0];
        return say(s && parseFloat(C(s).marginRight) < -40, s && C(s).marginRight); }""",
    ),
    "the small line of a grouped row stands at its name": (
        "/account/details",
        673,
        2,
        True,
        """({ B, T, has, say }) => {
        const v = has('.yrow .val', 'linked'), r = v.closest('.yrow'), l = r.querySelector('.lbl');
        return say(B(r).height < 125, B(r).height, T(v).top - T(l).bottom); }""",
    ),
    "the switches of one list stand at one kind of place": (
        "/account/details/email",
        412,
        2,
        True,
        """({ all, say }) => {
        const d = all('.ui-row').filter(e => e.querySelector('.switch')).map(e =>
          e.classList.contains('wide-word'));
        return say(d.length > 1 && new Set(d).size === 1 && !d[0], d); }""",
    ),
    "no switch of the settings falls under its name": (
        "/admin/settings",
        360,
        2,
        True,
        """({ all, say }) => {
        const d = all('.set-row.sw').filter(e =>
          e.classList.contains('wide-word')).map(e => e.textContent.trim().slice(0, 30));
        return say(all('.set-row.sw').length > 3 && !d.length, d); }""",
    ),
    "the order of a list stands at the right on every screen": (
        "/admin/activity",
        600,
        2,
        True,
        """({ all, B, T, say }) => {
        const d = all('.list-head > .ui-sub').map(e => [B(e.parentElement).right,
          Math.max(...[...e.children].map(c => B(c).right), T(e).right)]);
        return say(d.length && d.every(x => x[0] - x[1] < 8), d); }""",
    ),
    "the labels of a stacked table stand on one line": (
        "/admin/users",
        1280,
        2,
        False,
        """({ all, C, say }) => {
        const d = all('.ui-table .tr.mem:not(.th) > .cel').map(e => C(e).alignSelf);
        return say(d.length > 2 && d.filter(x => x === 'baseline').length > 2, d); }""",
    ),
    "a label of two lines hugs its words": (
        "/history/reports/r1",
        360,
        2,
        True,
        """({ B, has, say }) => {
        const e = has('.ui-lbl', 'Results may look');
        return say(e && B(e).width < 230, e && B(e).width); }""",
    ),
    "the app in a report's head has the size of its line": (
        "/history/reports/r1",
        1280,
        2,
        False,
        """({ q, C, say }) => {
        const a = q('.rv-meta .ui-app');
        return say(a && C(a).fontSize === C(a.parentElement).fontSize, a && C(a).fontSize,
          C(a.parentElement).fontSize); }""",
    ),
    "two capsules on two lines keep a gap": (
        "/proposals/p01?show=applied",
        1280,
        2,
        False,
        """({ all, B, say }) => {
        const d = all('.list-head .ui-cap').map(B);
        return say(d.length === 2 && d[1].top - d[0].bottom >= 0 && d[1].top > d[0].top,
          d.map(r => [r.top, r.bottom])); }""",
    ),
    "a name stands beside its value where both fit": (
        "/proposals/p01",
        673,
        2,
        True,
        """({ q, B, near, say }) => {
        const t = q('.ui-meta dt'), v = t.nextElementSibling;
        return say(near(B(t).top, B(v).top, 6), B(t).top, B(v).top); }""",
    ),
    "the steps of the guide stand as far apart as those of the setup": (
        "/guide/how-approve",
        1280,
        1,
        False,
        """({ all, C, near, say }) => {
        const d = all('.gmain .ui-steps > li + li').map(e => C(e).marginTop);
        return say(d.length > 1 && d.every(x => near(parseFloat(x), 9.8, .2)), d); }""",
    ),
    "a row of a menu that wraps has room above and below": (
        "/decks/42",
        360,
        2,
        True,
        """({ q, C, say }) => {
        const m = document.createElement('div'); m.className = 'menu'; m.innerHTML 
          = '<button>Playtest on Archidekt</button>';
        const d = document.createElement('details'); d.className = 'dd'; d.open 
          = true; d.appendChild(m); q('main').prepend(d);
        const p = parseFloat(C(m.firstChild).paddingTop);
        return say(p > 8, p); }""",
    ),
    "a message under a pick list keeps clear of its frame": (
        "/decks",
        1280,
        1,
        False,
        """({ q, C, say }) => {
        const d = document.createElement('div'), s = document.createElement('button'), e 
          = document.createElement('p'); e.className = 'field-err'; e.textContent = 'Pick a deck first.';
        s.className = 'msel-btn'; d.append(s,
          e); q('main').append(d); return say(parseFloat(C(e).marginTop) > 5, C(e).marginTop); }""",
    ),
    "the logo starts in line with the panel under it": (
        "/data-deleted",
        940,
        2,
        False,
        """({ q, C, say }) => {
        const p = parseFloat(C(q('.topbar .wrap')).paddingLeft);
        return say(p <= 28.5, p); }""",
    ),
    "a title without buttons stands close to its line": (
        "/collection/lists",
        1280,
        1,
        False,
        """({ q, all, B, T, say }) => {
        const h = q('main h1'), n = all('main .ui-sub, main .lead, main p').find(e =>
          B(e).top > B(h).top); return say(T(n).top - T(h).bottom < 12, T(n).top - T(h).bottom); }""",
    ),
    "the summary's tags have their words in the middle": (
        "/collection",
        1280,
        1,
        False,
        """({ q, B, T, mid, near, say }) => {
        const d = document.createElement('div'); d.className = 'pills summary-pills';
        d.innerHTML = '<span class="ui-tag">12 new</span>'; q('main').prepend(d);
        const t = d.firstChild; return say(near(mid(T(t)), mid(B(t)), .8), mid(T(t)), mid(B(t))); }""",
    ),
}


@pytest.mark.parametrize("name", PLACES, ids=lambda n: n.replace(" ", "-"))
def test_every_piece_stands_in_its_place(visit: Any, name: str) -> None:
    path, width, text, touch, look = PLACES[name]
    page = visit(path, width, text, touch=touch)
    assert page.evaluate(f"({look})({KIT})") == ""


def test_the_decision_bar_of_a_pane_covers_what_would_show_under_it(visit: Any) -> None:
    page = visit("/proposals/p01", 1280, touch=False)
    page.set_viewport_size({"width": 1280, "height": 800})
    redrawn(page)
    settled(page)
    look = """({ q, B, say }) => {
        const d = q('.ui-drawer'), c = d.querySelector('.choice'), s = getComputedStyle(c, '::after');
      return say(s.content !== 'none' && B(d).bottom - B(c).bottom - parseFloat(s.height) < 4.5,
        s.content, B(d).bottom - B(c).bottom, s.height); }"""
    assert page.evaluate(f"({look})({KIT})") == ""


def test_two_columns_of_printings_fill_a_phone(visit: Any) -> None:
    page = visit("/cards?q=s", 412)
    look = """({ B, say }) => {
        const d = document.createElement('div'); d.className = 'printpick open';
      d.innerHTML = '<div class="ppbox"><div class="ppscroll"><ul class="ppgrid">' +
        '<li class="pptile"><button><span class="ppimg"></span>A</button></li>' +
        '<li class="pptile"><button><span class="ppimg"></span>B</button></li></ul></div></div>';
      document.body.append(d); const b = [...d.querySelectorAll('.pptile')].map(B);
      return say(b[0].width > 100 && b[1].left - b[0].right < 16, b.map(r => [r.left, r.right])); }"""
    assert page.evaluate(f"({look})({KIT})") == ""


@pytest.mark.parametrize("path", ["/account/assistants/default", "/account/details/notifications"])
def test_in_the_app_save_stands_beside_the_heading(site: Any, path: str) -> None:
    server, sid, browser = site
    context = browser.new_context(**next(d for d in M.DISPLAYS if d.key == "app").context())
    context.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = context.new_page()
    open_page(page, server.base + path)
    settled(page)
    look = """({ all, B, near, mid, say }) => {
        const h = all('.save-head > :is(h2, h3, .gh)')[0], b = all('.save-head button, .save-head .btn')[0];
      return say(h && b && near(mid(B(h)), mid(B(b)), 4) && B(b).left > B(h).left,
        h && B(h).toJSON(), b && B(b).toJSON()); }"""
    got = page.evaluate(f"({look})({KIT})")
    context.close()
    assert got == ""
