"""The UI matrix: every page of the site drawn on every kind of screen a member uses (a phone in
the browser, the phone app, a folded Fold, an open Fold at 600 to 984 px, a tablet, a laptop and a
wide desktop), in
the light and the dark theme, at 100% and 200% text, and measured against the UI standard.

Two ways in:

* ``tests/test_ui_matrix_browser.py`` runs the checks in CI, on the overflow sweep's hostile data
  (tests/test_overflow_sweep_browser.py), and fails on any finding.
* ``python -m tests.ui_matrix OUT_DIR`` runs the whole matrix locally, saves a screenshot of every
  page on every screen, and writes ``OUT_DIR/index.html``: each page's screenshots side by side,
  with the findings under each, so a person can look at the whole site in one place before a push.
* ``python -m tests.ui_matrix OUT_DIR --recheck OLD_DIR/findings.json`` draws again only the page,
  screen and text size combinations that had findings in that earlier run (the ledger): what
  passed is not looked at again until the next full run.

What is measured, beyond the overflow sweep's sideways scroll, clipping and overlaps:

* ``off-centre``: on a screen 600 px or wider (an open Fold beside its rail too: 0.7.46's
  Assistants hugged the left there), the page's content leans to one side (its left and
  right margins differ by more than 48 px and 8% of the window).
* ``hole``: two panels side by side whose heights differ so much that a large empty block is left
  under the shorter one (a two-column grid where one column holds three rows and the other five).
* ``stranded``: a row of controls that wrapped so that its last control sits alone on a line of its
  own (a proposal's More under the rest of its buttons), a link drawn as a button counted too; or a
  control alone at the far side of a line of its own (Alerts' Settings). Centred is allowed.
* ``link-blue``: a link drawn in the browser's or the site's plain blue link colour: the site's
  links are text, rows or buttons in its own colours.
* ``contrast``: text whose colour against its background is under 4.5:1 (3:1 for large text).
* ``unstyled``: a button or select the browser draws itself (its grey default face), or an opened
  card viewer drawn without its styles (in the page's flow instead of over it).
* ``raw-value``: shown text that leaks a program value: undefined, null, NaN, None, [object …], an
  ISO timestamp, a price with one decimal ($12.5) or a number with four or more decimals; a setting's
  own name (MTG_…); "unknown" as a value in more than one place; an element marked hidden that is
  drawn all the same (0.7.47 polish: "Est unknown", every Binder row's "unknown", env var names).
* ``loose-button``: a button alone on its line, stretched to a width that is neither its own nor
  its column's nor a panel's beside it, or sitting at neither edge nor the middle of its column
  (0.7.46's Sign out: half a two-column grid wide, under the grid's left column).
* ``menu-*`` (the menu pass, ``_menu_pass``): each menu button on the page opened in turn, and
  what opened measured against it: ``menu-clip`` (past an edge of the window), ``menu-covers``
  (over its own button), ``menu-detached`` (more than 12 px away), ``menu-misaligned`` (at neither
  edge of its button, unless held at the window's edge), ``menu-items`` (the items' text starts in
  more than one column), ``menu-none`` (the button opened nothing).
* ``plural``: "1 cards", "1 decks" and the like.
* ``target``: on a touch screen, a control smaller than 44 × 44 px.
* ``mid-word``: a word of 4 to 12 letters drawn across two lines.
* ``tall-chip``: a chip or pill (a painted, rounded box, or one whose class names it a chip, pill,
  badge or tag) much taller than its one line of words, or with its words off its middle (0.7.47's
  Legal in chips on a touch screen).
* ``clipped``: a box that hides part of what it holds behind its own edge, or a scroller squeezed
  to under three lines (0.7.47's card viewer on an open Fold: rules text cut, rows clipped).
* ``payment-autofill``: a text box a phone could take for a payment card field (its name, id,
  label or placeholder says card number, cvc, expiry…) without an autocomplete that rules it out.

The 0.7.48 round-2 review's classes (tests/issue_rules.py IR-14 to IR-30):

* ``no-h1``: a page with no visible ``h1`` (C15); ``h1-look``: a visible title off the standard look.
* ``seg-wrap``: a segmented switch or a row of tabs whose parts sit on two lines, or a part whose
  words wrap (C16; a radio laid over the part is not a line of words).
* ``row-trail``: a settings row whose chevron dropped under its title (C17).
* ``topbar-rows``: the computer's top bar links on more than one row (C18).
* ``android-in-app``: inside the Android app, a link to the app's own download (C1).
* ``cut-short``: a name ending in "…" while its row has room for it (C9).
* ``disabled-no-reason``: a disabled control with no visible reason named by aria-describedby (C6).

The 0.7.48 loop pass 1 classes (IR-34 to IR-46): ``stranded`` widened (either side of a line, the
results bar's switches, inside open boxes); ``chevron-box`` a row's bare chevron in a button box;
``copy-cut`` a read-only value cut by its box; ``squeezed`` empty grid columns beside a clamped name,
or a select showing a few letters; ``icon-touch`` an icon touching its words; ``pinned-box`` a pinned
part over one third of its panel or window (60% until loop pass 2); ``two-line-btn`` a button's words
on two lines though it fits whole;
``lone-tile`` one tile stretched under three; ``badge-cover`` a corner badge over a name's first
letter; ``label-twice`` one label twice in a table row; ``bare-dash`` a dash as a value;
``row-stacked`` a settings row stacked though it fits one line; ``purpose-long`` a phone's purpose
line over two lines.

The 0.7.48 loop pass 2 classes (IR-47 to IR-49, and widened pass-1 kinds): ``row-hole`` a grid of
fields with empty columns beside the fields on a line; ``column-lost`` a table cell folded away
whose words are nowhere else in its row; ``row-mixed`` rows of one settings group drawn two ways;
``uneven-lines`` a wrapped group of buttons in lines of different counts or a filled line of
unequal widths. ``stranded`` measures its 20em in the 100% em and looks at labelled fields too;
``--text`` takes 1.25, 1.5 and 1.75 as well (the answer box failed between 100% and 200%).
"""

# ruff: noqa: E501 - the checks are scripts the browser runs, kept one statement a line
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

APP_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.47"
)
FOLD_UA = (
    "Mozilla/5.0 (Linux; Android 15; SM-F966U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.47"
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


# Screen sizes are Playwright's own device descriptors where one exists (Galaxy S24, Galaxy Z Fold 7
# and its cover screen, iPad Pro 11); the laptop and the desktop are the two most common windows.
DISPLAYS = [
    Display("phone", "Phone, browser (360)", 360, 780, True),
    Display("app", "Phone, app (412)", 412, 915, True, APP_UA),
    Display("fold-cover", "Fold folded, app (360)", 360, 764, True, FOLD_UA),
    # an open Fold beside the app's rail, in split screen, and small tablets: 600 to 900 px wide
    # (audit AU2: the matrix had nothing between 412 and 834)
    Display("fold-600", "Fold open, split (600)", 600, 1000, True, FOLD_UA),
    Display("fold-673", "Fold open, split (673)", 673, 1000, True, FOLD_UA),
    Display("fold-720", "Fold open, split (720)", 720, 1000, True, FOLD_UA),
    Display("fold-800", "Fold open, split (800)", 800, 1000, True, FOLD_UA),
    Display("fold-884", "Fold open, app (884)", 884, 1000, True, FOLD_UA),
    Display("fold-open", "Fold open, app (984)", 984, 1016, True, FOLD_UA),
    Display("tablet", "Tablet (834)", 834, 1194, True, IPAD_UA),
    Display("laptop", "Laptop (1280)", 1280, 800, False),
    Display("desktop", "Wide desktop (1920)", 1920, 1080, False),
]
THEMES = ("light", "dark")
TEXT = (1, 2)  # 100% and 200% text


def pct(text: float) -> int:
    """A text size as its percentage (1.25 -> 125)."""
    return round(text * 100)


def pages(pending: str) -> list[str]:
    """Every page a member or an admin reaches, on the overflow sweep's data."""
    from .test_overflow_sweep_browser import FOLDERS, LONGUSER

    return [
        "/",
        "/decks",
        "/decks?view=list",
        "/decks/42",
        "/decks/42?view=grid",
        "/decks/42?view=table",
        # the Stacks and Scroll views (loop pass 2: neither was drawn, so "+ Add category" on two
        # lines and the toolbar's hole there went unseen)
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


# States reached from a page, swept like pages: "path#state" opens the path, then runs the state's
# script (a tap on a card, a hold's menu, a filter sheet) and waits for what it opens.
STATES = {
    # the sample card is given the formats of a card legal almost everywhere, so the viewer's Legal
    # in chips are drawn and measured (0.7.47's were 44 px tall pills on a touch screen)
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
    # a report's card name (0.7.46 opened an unstyled card panel under the page: the owner, Fold open)
    "rvcard": (
        "document.querySelector('#rv-g-unmodeled button.cardlink[data-card]').click()",
        ".cardview.open, .cardview[open], .cardview",
    ),
    # the deck page's Add a package box (C round 2, also-found 2: at 200% its selects ran under the
    # footer; dialogs were never drawn at 200%)
    "pkgbox": (
        "(() => { if (window.MtgDeckExtras) window.MtgDeckExtras.open('package');"
        " else window.MtgBox.openElement('package'); })()",
        "#package[role=dialog]",
    ),
    # a saved card model opened to what is saved (the Card models page)
    "mmopen": (
        "(() => { const d = document.querySelector('.mm-item details'); d.open = true; })()",
        ".mm-item details[open] .mm-body",
        # scrolled into view once the text is at its size, so the screenshot shows the opened row
        # (loop pass 2: scrolled before the text doubled, the row was out of the shot at 200%)
        "document.querySelector('.mm-item details[open]').scrollIntoView({block: 'center'})",
    ),
}
STATE_PAGES = [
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


# Doubles every element's font size, as Android's and the browsers' text scaling do (the same
# script as tests/test_text_zoom_browser.py's TEXT_200).
TEXT_200 = """
() => {
  const els = [document.documentElement, ...document.querySelectorAll('body, body *')];
  const sizes = els.map(el => parseFloat(getComputedStyle(el).fontSize));
  els.forEach((el, i) => {
    if (sizes[i]) el.style.setProperty('font-size', (sizes[i] * 2) + 'px', 'important');
  });
}
"""
# The same at any size (loop pass 2: the answer box failed at 125% and 175%, between the two sizes
# the matrix drew): 1.25, 1.5, 1.75 and 2 times every element's font size.
TEXT_SCALE = """
(f) => {
  const els = [document.documentElement, ...document.querySelectorAll('body, body *')];
  const sizes = els.map(el => parseFloat(getComputedStyle(el).fontSize));
  els.forEach((el, i) => {
    if (sizes[i]) el.style.setProperty('font-size', (sizes[i] * f) + 'px', 'important');
  });
}
"""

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
  const rgb = (s) => { const m = s.match(/[\\d.]+/g); return m ? m.map(Number) : null; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
    return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  // the colour drawn behind an element: the first ancestor with an opaque enough fill, blended
  const behind = (el) => {
    let layers = [];
    for (let a = el; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.backgroundImage && cs.backgroundImage !== 'none') return null;  // a picture or a scrim: by eye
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
"""

# All the checks of one layout, as a list of {kind, el, msg}. ``touch``: the screen is a touch screen.
CHECKS = (
    "(opts) => {"
    + _COMMON
    + r"""
  const touch = opts.touch;
  const main = document.querySelector('main') || document.body;
  if (document.documentElement.scrollWidth > vw + 1)
    add('overflow', null, 'page scrolls sideways by ' + (document.documentElement.scrollWidth - vw) + 'px');


  // --- loose-button: a button alone on its line, stretched to no width around it or placed at
  // neither edge nor the middle of its column
  for (const b of main.querySelectorAll('button, a.btn, input[type=submit]')) {
    if (!visible(b) || pinned(b)) continue;
    if (b.closest('.menu,.ctxmenu,[role=dialog],dialog,table,li,nav,header,footer,.cardview,.spanel,summary,.kebab,form.inline,.msel-btn')) continue;
    // a button inside a sentence ("… delete them. How it works") is part of its line of text
    if (b.parentElement && [...b.parentElement.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    // one of a row of controls that wrapped: the stranded check's
    if (b.parentElement && [...b.parentElement.children].some(c => c !== b && visible(c) && c.matches('button,a.btn,.chip,input,select'))) continue;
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
      // as wide as a panel above or below it in the same column (a grid's column)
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
      add('loose-button', b, 'alone on its line at neither edge nor the middle of its column (' +
        Math.round(br.left - cl) + 'px from its left)');
    }
  }
  // --- off-centre: the content's union box against the room beside the side rail, on wide screens,
  // at every text size (a column held at the left is as wrong at 200% text: audit AW1)
  if (vw >= 600) {
    let room = 0;  // the right edge of a rail pinned to the left
    for (const el of document.querySelectorAll('body > *, body > * > nav')) {
      const cs = getComputedStyle(el);
      if (cs.position !== 'fixed' || !visible(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.left <= 1 && r.width < vw / 3 && r.height > window.innerHeight / 2) room = Math.max(room, r.right);
    }
    // a panel pinned to the right edge (a proposal open beside the list) takes its room the same way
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
    // a sticky panel inside the page's width (the proposal beside the list on a wide screen) is content
    for (const r of inflow) if (r.right <= roomR) { L = Math.min(L, r.left); R = Math.max(R, r.right); }
    const leaves = main.querySelectorAll('h1,h2,h3,h4,p,li,a,button,input,select,textarea,img,table,'
      + 'summary,label,.row,section,article,[class*=card],[class*=tile],[class*=list] > *');
    const TEXT = /^(H1|H2|H3|H4|P|LI|LABEL|SUMMARY)$/;
    for (const el of leaves) {
      if (!visible(el) || pinned(el)) continue;
      // a heading or a paragraph is a block as wide as its parent: its words' own extent is what
      // the eye sees (0.7.46's Assistants: a full-width h1 over a 40rem column at the left read as
      // centred, audit AU1)
      let r = el.getBoundingClientRect();
      if (TEXT.test(el.tagName)) {
        const rg = document.createRange();
        rg.selectNodeContents(el);
        const t = rg.getBoundingClientRect();
        // within the element's own box: words cut off by an ellipsis or a hidden overflow
        // reach past it in the range, not on the screen
        const l = Math.max(t.left, r.left), rt = Math.min(t.right, r.right);
        if (t.width > 0 && t.height > 0 && rt > l) r = {left: l, right: rt, width: rt - l};
      }
      if (r.right <= 0 || r.left >= roomR || r.width >= roomR - room - 2) continue;
      if (inScroller(el)) continue;  // a chip row that scrolls sideways reaches past the edge by design
      L = Math.min(L, r.left); R = Math.max(R, r.right);
    }
    if (L < R) {
      const lg = L - room, rg = roomR - R;
      if (Math.abs(lg - rg) > Math.max(48, (roomR - room) * .08))
        add('off-centre', main, 'content spans ' + Math.round(L) + '..' + Math.round(R) + ' of ' + room + '..' +
          vw + 'px: ' + Math.round(lg) + 'px left of it, ' + Math.round(rg) + 'px right');
    }
    // lopsided: a wide row of two or more panels that fills one side and leaves the other empty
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
      // a row of controls only (a picker and its button, a field and Add) starts at the left like
      // any form row; its buttons have a face but are not panels (deck settings at 200% text, AW1).
      // A row of panels that also holds a button is still panels (re-audit AX2)
      if (kids.every(k => k.matches('button, select, input, textarea, .btn'))) continue;
      // panels are boxes (a face or a border); a form's row of controls starts at the left by design
      if (!kids.every(k => { const s = getComputedStyle(k);
        return s.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(s.borderTopWidth) > 0; })) continue;
      const l = Math.min(...rs.map(r => r.left)), r = Math.max(...rs.map(r => r.right));
      const el = l - cr.left, er = cr.right - r;
      if (er > cr.width * .2 && el < cr.width * .05 && !box.matches('ul, ol, .cards'))
        { add('off-centre', box, 'its panels fill ' + Math.round(r - l) + ' of ' + Math.round(cr.width) +
            'px and leave ' + Math.round(er) + 'px empty on the right'); break; }
    }
  }

  // --- hole: side-by-side boxes in one grid/flex row with very different heights
  for (const box of main.querySelectorAll('*')) {
    const cs = getComputedStyle(box);
    if (!/grid|flex/.test(cs.display) || (cs.display.includes('flex') && cs.flexDirection.startsWith('column')))
      continue;
    if (!visible(box)) continue;
    // a sticky side panel (Proposals' open change) follows the scroll: no space is left under it
    const kids = [...box.children].filter(visible).filter(k => !/absolute|sticky/.test(getComputedStyle(k).position));
    if (kids.length < 2) continue;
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
      // a narrow side column (a sidebar, a nav) beside the main one is meant to be shorter
      if (hi - lo > 80 && lo < hi * .7 && Math.min(...ws) > 200 && Math.min(...ws) > Math.max(...ws) * .6)
        { add('hole', box, 'panels side by side are ' + Math.round(lo) + ' and ' + Math.round(hi) +
            'px tall: ' + Math.round(hi - lo) + 'px of empty space under the shorter'); break; }
    }
  }

  // --- a few panels or tiles in a grid whose last line stops short and leaves a gap at its end
  // (the key numbers' five tiles three a row, the guide's four parts three a row: 0.7.47 polish);
  // a long gallery of covers ends where it ends
  const boxed = (k) => { const c = getComputedStyle(k);
    return c.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(c.borderTopWidth) > 0; };
  for (const box of main.querySelectorAll('*')) {
    if (!visible(box) || !getComputedStyle(box).display.includes('grid')) continue;
    const kids = [...box.children].filter(visible);
    if (kids.length < 2 || kids.length > 8) continue;
    if (!box.matches('.ui-widgets') && !(kids.length >= 3 && kids.every(k => boxed(k) && k.getBoundingClientRect().width >= 200))) continue;
    // pictures (cards, covers): a gallery ends where it ends
    if (box.matches('.cards, .recent') || kids.some(k => k.querySelector('img, .pic'))) continue;
    const rs = kids.map(k => k.getBoundingClientRect());
    const tops = [...new Set(rs.map(r => Math.round(r.top)))].sort((a, b) => a - b);
    if (tops.length < 2) continue;
    const cr = box.getBoundingClientRect();
    const lastRight = Math.max(...rs.filter(r => Math.round(r.top) === tops[tops.length - 1]).map(r => r.right));
    if (cr.right - lastRight > cr.width * .2)
      add('hole', box, 'its last row of tiles stops ' + Math.round(cr.right - lastRight) + 'px short of the end');
  }

  // --- stranded: a wrapped row of controls whose last line holds a lone control
  const ctl = 'button, a.btn, .btn, details.dd, summary, select, [role=button]';
  for (const row of main.querySelectorAll('*')) {
    const cs = getComputedStyle(row);
    if (!(cs.display.includes('flex') && cs.flexWrap === 'wrap' && !cs.flexDirection.startsWith('column'))) continue;
    if (!visible(row)) continue;
    const kids = [...row.children].filter(visible);
    // a control: a button, a select, a fold's summary, or a link drawn as one (a face or an edge:
    // the deck banner's Proposals pill, a chip); C4 of the 0.7.48 round 2: links drawn as buttons
    // were not counted, so the banner's lone Proposals pill and Alerts' lone Settings were missed
    const isCtl = (k) => k.matches(ctl) || !!k.querySelector(':scope > ' + ctl) ||
      (k.matches('a[href], label') && (getComputedStyle(k).backgroundColor !== 'rgba(0, 0, 0, 0)' ||
        parseFloat(getComputedStyle(k).borderTopWidth) > 0));
    if (kids.length < 3 || !kids.every(isCtl)) continue;
    // a cloud of tags or of name pills (a report's card names) wraps as it may: content, not controls
    if (kids.every(k => /(^|[-_ ])(tags?|pills?)($|[-_ ])/.test(k.className))) continue;
    // lines by overlap: controls of one line can differ in height, so their tops differ (the deck
    // toolbar's View and ⋮ on a phone at 200% text)
    const by = [];
    for (const k of kids) {
      const q = k.getBoundingClientRect();
      const ln = by.find(l => { const p = l[0].getBoundingClientRect();
        return Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > Math.min(p.height, q.height) * .5; });
      if (ln) ln.push(k); else by.push([k]);
    }
    if (by.length < 2) continue;
    const w = (ks) => ks.reduce((t, k) => t + k.getBoundingClientRect().width, 0);
    const rw = row.getBoundingClientRect().width;
    const lone = by.find(ks => ks.length === 1 && w(ks) < rw * .6);
    if (lone && by.some(ks => ks.length >= 2))
      add('stranded', lone[0], 'alone on a line of its own beside lines of ' +
        Math.max(...by.map(ks => ks.length)) + ' controls');
    // ... or one a line, each at its own width (pass 1, P1: the deck banner's three buttons and the
    // report's six at 200% text on an open Fold): a wrapped row's lines are filled
    else if (lone && by.every(ks => ks.length === 1))
      add('stranded', lone[0], 'one control a line, each at its own width, the rest of each line empty');
    // ... a wrapped group of buttons whose lines hold different numbers of buttons (the last may
    // hold fewer), or whose filled line shares its width unequally (loop pass 2, Q6.2: the report's
    // buttons in lines of 1, 2, 1, 2, and three lines of two at 294/269 px)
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
  // ... and a control alone on its line with the rest of the line empty, at either side (C4 of the
  // 0.7.48 round 2: Alerts' "Settings" alone at the right of a row of its own; pass 1, P1: round 2
  // moved such controls to the left, where they were still alone, and this looked at the right only)
  for (const b of main.querySelectorAll('button, a.btn, .btn, details.dd > summary, .segc, .ui-seg, .sizeseg')) {
    if (b.parentElement && b.parentElement.closest('.segc, .ui-seg, .sizeseg')) continue;  // a part of a switch
    // menus are lists, not rows; an open dialog's rows are checked like the page's (P1 item 4)
    if (!visible(b) || b.closest('.menu, .ctxmenu, nav, table, .yrow, .ui-row, li, [hidden]')) continue;
    // a tile's own action at its foot (UI-STANDARD §3a) and an empty state's next step are those
    // pieces' places, not a row of controls
    if (b.closest('.wdg .go, .ui-empty')) continue;
    const r = b.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    // a control laid over a corner (a deck tile's menu) is not on a line at all
    if (['absolute', 'fixed'].includes(getComputedStyle(b).position)) continue;
    // a labelled field (its label on the line above it, the sheet's Card size): a field, not a row
    // of controls (UI-STANDARD Fields; the compact switch keeps its own width)
    const lab = b.previousElementSibling;
    if (lab && lab.matches('label, legend, .lbl, .ui-lbl, h2, h3, h4') && lab.getClientRects().length &&
        lab.getBoundingClientRect().bottom <= r.top + 2) continue;
    // a form's Save starts its row (UI-STANDARD, Fields)
    if (b.matches('button[type=submit], button:not([type])') && b.form &&
        b.form.querySelector('input:not([type=hidden]), select, textarea')) continue;
    // one that takes its own column's whole width, under that column's content, is not alone at a
    // side (a deck column's Add category)
    let cell = b, up = b.parentElement;
    while (up && up !== main && up.getBoundingClientRect().width < r.width * 1.18) { cell = up; up = up.parentElement; }
    if (cell !== b && [...cell.children].filter(visible).length > 1) continue;
    // ... nor one laid out by its parent's columns or grid tracks (the deck's columns)
    const pcs = getComputedStyle(b.parentElement);
    if (pcs.columnCount !== 'auto' || pcs.columnWidth !== 'auto' || pcs.display.includes('grid')) continue;
    // its row: the nearest box half again as wide as it, measured inside its padding
    let box = b.parentElement;
    while (box && box !== main && box.getBoundingClientRect().width < r.width * 1.5) box = box.parentElement;
    if (!box) continue;
    const bcs = getComputedStyle(box), b0 = box.getBoundingClientRect();
    const br = { left: b0.left + parseFloat(bcs.paddingLeft), right: b0.right - parseFloat(bcs.paddingRight) };
    br.width = br.right - br.left;
    // a narrow box (under 20em of its text at 100%) may hold one control a line; measured in the
    // 100% em, not the enlarged one (loop pass 2, Q1: at 200% every phone box was under 20em of
    // its doubled text, so every lone control there passed)
    if (br.width < 20 * parseFloat(bcs.fontSize) / opts.text) continue;
    // the rest of the line more than 40% empty
    if (r.width > br.width * .6) continue;
    const atEnd = br.right - r.right <= 12, atStart = r.left - br.left <= 12;
    // centred is the owner's other allowed place for a lone control
    if (!atEnd && !atStart) continue;
    const band = (e) => { const q = e.getBoundingClientRect();
      return q.width > 1 && q.height > 1 && Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > Math.min(q.height, r.height) * .5 &&
        (q.right <= r.left + 1 || q.left >= r.right - 1); };
    const near = [...box.querySelectorAll('*')].some(e => e !== b && !b.contains(e) && !e.contains(b) &&
      (!e.children.length || e.matches('button, a, label, select, input, img, svg, h1, h2, h3') ||
        [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) &&
      // (drawn, whether or not it is read out: a switch's own label is aria-hidden beside it; loop
      // pass 2, Goldfish's "Card size" beside its switch read as an empty line)
      (e instanceof SVGElement || visible(e) || (e.closest('[aria-hidden=true]') && !e.closest('[hidden],.sr-only') &&
        getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none')) && band(e));
    // a control set in a sentence (Scan's "… until you delete them. How scanning works") has the
    // sentence's words beside it on its line: words of its own parent, not of a child box
    const inText = !near && [...b.parentElement.childNodes].some(n => n.nodeType === 3 && n.textContent.trim() &&
      (() => { const rg = document.createRange(); rg.selectNodeContents(n);
        return [...rg.getClientRects()].some(q => q.width > 1 && Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > Math.min(q.height, r.height) * .5); })());
    if (!near && !inText) add('stranded', b, atEnd ? 'alone at the far side of a line of its own'
      : 'alone at the start of a line of its own, the rest of the line empty');
  }
  // ... and a labelled field alone on a line of a row of controls that it does not fill (loop pass
  // 2, Q1: Goldfish's Card size at the start of its own line, Card models' Card name filter at 80%
  // of its line; the check above skips labelled fields). The field is its label and its box; the
  // row is the first box above it holding other pieces, laid out side by side (a flex row or a
  // grid of two or more columns), so a form's fields one under another are not rows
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
    // what is drawn: the label's words and the field's box (a .field may be wider than both)
    let L = Infinity, R = -Infinity;
    for (const k of unit.children) {
      // (drawn, whether or not it is read out: a switch's label is aria-hidden beside its own name)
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
    if (gapL <= 12 && gapR <= 12) continue;  // fills its line
    if (Math.abs(gapL - gapR) <= 12) continue;  // centred
    // a column the row's neighbours fill (a list of rows on one grid: the Delete slot a row
    // without Delete keeps, so every name box ends in line) is the list's column, not a hole
    if (rcs.display.includes('grid') && row.parentElement && [...row.parentElement.children].some(s => s !== row &&
        s.tagName === row.tagName && getComputedStyle(s).gridTemplateColumns === rcs.gridTemplateColumns &&
        [...s.children].some(k => visible(k) && (() => { const q = k.getBoundingClientRect();
          return q.width > 1 && q.left >= R - 1 && q.right <= rr + 1; })()))) continue;
    add('stranded', c, 'a labelled field alone on its line, ' + Math.round((gapL + gapR) / (rr - rl) * 100) + '% of the line empty beside it');
  }
  // ... and a results bar whose last line is mostly empty (pass 1, P1.1: Grid/List and S/M/L alone
  // on a right-aligned row)
  for (const bar of main.querySelectorAll('.rbar')) {
    if (!visible(bar)) continue;
    const kids = [...bar.children].filter(k => visible(k) && k.getBoundingClientRect().width > 1);
    if (kids.length < 2) continue;
    // lines by overlap, not by top: the pieces are centred on their line, so their tops differ
    const rs = kids.map(k => k.getBoundingClientRect());
    const low = rs.reduce((a, q) => (q.top > a.top ? q : a));
    const same = (q) => Math.min(q.bottom, low.bottom) - Math.max(q.top, low.top) > Math.min(q.height, low.height) * .5;
    const onLast = kids.filter((k, i) => same(rs[i]));
    if (onLast.length === kids.length) continue;
    const bw = bar.getBoundingClientRect().width;
    const used = onLast.reduce((t, k) => t + k.getBoundingClientRect().width, 0);
    // (the count's line may be short; a later line of controls leaving 40% empty is not: the
    // switches alone, or Cards' controls right-aligned under its heading with the left half empty)
    if (used < bw * .6) add('stranded', onLast[0], 'a line of the bar holding ' + onLast.length + ' control(s), ' + Math.round(100 - used / bw * 100) + '% of it empty');
  }
  // ... and a row of labelled fields whose last field wrapped alone and stretched across the whole
  // line while the line above holds two or more (0.7.47 polish: Search decks' Owner under Format
  // and Commander)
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

  // --- link-blue: a link drawn in a blue (the browser's default or any blue text colour)
  const blue = (c) => { const v = rgb(c); return v && v[2] > v[0] + 40 && v[2] > v[1] + 15; };
  let nBlue = 0, firstBlue = null;
  for (const a of document.querySelectorAll('main a[href], .sheet a[href], .menu a[href], main .cardlink')) {
    if (!visible(a)) continue;
    if (blue(getComputedStyle(a).color)) { nBlue++; firstBlue = firstBlue || a; }
  }
  if (nBlue) add('link-blue', firstBlue, nBlue + ' link(s) drawn in blue');

  // --- contrast, on every shown text run (one finding per class of element)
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
    // text drawn over a picture (a deck tile's name on its art) is measured by eye, not here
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

  // --- unstyled: buttons and selects in the browser's own grey face
  for (const el of document.querySelectorAll('button, select, input[type=button], input[type=submit]')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    if (/^rgb\(2(39|40), 2(39|40), 2(39|40)\)$/.test(cs.backgroundColor) || /outset/.test(cs.borderStyle))
      add('unstyled', el, 'drawn in the browser\'s own style (' + cs.backgroundColor + ')');
  }
  // ... and a panel or sheet drawn without its page's styles: an opened card viewer that is not
  // laid over the page (0.7.46's report page never loaded deck.css: the card opened as bare text)
  for (const el of document.querySelectorAll('.cardview.open')) {
    if (!visible(el)) continue;
    if (getComputedStyle(el).position !== 'fixed')
      add('unstyled', el, 'an opened card viewer drawn without its styles, in the page instead of over it');
  }

  // --- raw values and plural slips in shown text
  const text = document.body.innerText;
  const raws = [
    [/\b(undefined|NaN)\b/, 'a program value'], [/\[object \w+\]/, 'a program value'],
    [/(^|[\s:(])(null|None)([\s).,]|$)/m, 'an empty value'],
    [/\b\d{4}-\d\d-\d\dT\d\d:\d\d/, 'an ISO timestamp'],
    [/[$€£]\d[\d,]*\.\d(?!\d)/, 'a price with one decimal'],
    [/\b\d+\.\d{4,}\b/, 'a number with four or more decimals'],
  ];
  for (const [re, what] of raws) { const m = text.match(re);
    if (m) add('raw-value', null, what + ' shown: "' + text.substr(Math.max(0, m.index - 20), 60).replace(/\s+/g, ' ') + '"'); }
  // a setting's own name (an environment variable) in the page: members and admins read plain words
  // (a <code> is an instruction for the operator's stack, as a locked setting's "set in your stack")
  const wEnv = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = wEnv.nextNode(); t; t = wEnv.nextNode()) {
    const envm = t.nodeValue.match(/\bMTG_[A-Z0-9_]{3,}\b/);
    if (envm && t.parentElement && visible(t.parentElement) && !t.parentElement.closest('code, script, style')) {
      add('raw-value', t.parentElement, 'a setting name shown: "' + envm[0] + '"'); break; }
  }
  // "unknown" as a value in more than one place: a placeholder repeated down a list or across a
  // header (say it once, in a summary, or leave the value out)
  const unk = [...document.querySelectorAll('main *, .banner *')].filter(e => visible(e) &&
    !e.children.length && /^unknown$/i.test(e.textContent.trim()));
  if (unk.length > 1) add('raw-value', unk[0], '"unknown" shown ' + unk.length + ' times');
  // an element marked hidden that is drawn all the same (its own display rule beat [hidden])
  for (const e of document.querySelectorAll('body [hidden]')) {
    if (e.closest('template, [hidden] [hidden]')) continue;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden') {
      add('raw-value', e, 'marked hidden but drawn'); break; }
  }
  const pl = text.match(/(?<![\d.,])1 (cards|decks|proposals|changes|items|games|members|copies|printings|lists|days|hours|minutes|results|reports|rows)\b/);
  if (pl) add('plural', null, '"' + pl[0] + '"');

  // --- 44 px targets on touch screens
  if (touch) {
    const seenT = new Set();
    for (const el of document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [role=tab]')) {
      if (!visible(el) || el.matches('a.skip')) continue;
      // a link inside running text is not a control on its own
      if (el.matches('a') && el.closest('p, li') && !el.matches('.btn, [class*=row]') &&
          el.closest('p, li').innerText.trim().length > el.innerText.trim().length + 12) continue;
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

  // --- a word drawn across two lines
  const seenW = new Set();
  const w2 = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while ((n = w2.nextNode())) {
    const el = n.parentElement;
    if (!el || !visible(el) || el.closest('textarea,script,style,pre,code')) continue;
    const re = /(?<![A-Za-z])[A-Za-z][A-Za-z'’]{3,11}(?![A-Za-z])/g;
    let m;
    while ((m = re.exec(n.nodeValue))) {
      const rg = document.createRange();
      rg.setStart(n, m.index); rg.setEnd(n, m.index + m[0].length);
      const rects = [...rg.getClientRects()].filter(x => x.width > 0);
      if (rects.length > 1 && Math.abs(rects[0].top - rects[rects.length - 1].top) > 2) {
        const k = name(el) + m[0];
        if (!seenW.has(k)) { seenW.add(k); add('mid-word', el, '"' + m[0] + '" broken across two lines'); }
      }
    }
  }

  // --- a chip or pill much taller than its one line of words, or its words stuck at its top
  // (0.7.47's Legal in chips: a 44 px touch rule on words that are not a control, so each format
  // sat at the top of an empty pill). Pill-shaped: rounded by a quarter of its height or more, or
  // a class that names it a chip, pill, badge or tag.
  const seenP = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || el.children.length > 2 || el.closest('svg')) continue;
    const txt = (el.innerText || '').trim();
    if (!txt || txt.includes('\n')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'inline' || cs.display === 'contents' || cs.clipPath !== 'none') continue;  // a shaped corner badge
    const r = el.getBoundingClientRect();
    const named = /(^|[-_ ])(chip|pill|badge|tag)s?($|[-_ ])/i.test(el.className && el.className.baseVal === undefined ? el.className : '');
    const round = parseFloat(cs.borderTopLeftRadius) >= r.height / 4 && parseFloat(cs.borderTopLeftRadius) >= 6;
    const painted = cs.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(cs.borderTopWidth) > 0;
    if (!(painted && (named || round))) continue;
    const rg = document.createRange(); rg.selectNodeContents(el);
    const lines = [...rg.getClientRects()].filter(x => x.width > 0 && x.height > 0);
    if (!lines.length) continue;
    const top = Math.min(...lines.map(x => x.top)), bottom = Math.max(...lines.map(x => x.bottom));
    if (bottom - top > lines[0].height * 1.5) continue;  // more than one line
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

  // --- content cut off: a box that hides part of what is in it, or a scroller squeezed to a sliver
  // (0.7.47's card viewer on an open Fold: the rules text cut to one line, Add to binder and EDHREC
  // clipped at the bottom of their groups). An ellipsis, a line clamp and a picture are meant.
  const seenX = new Set();
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el) || el.matches('img, svg, canvas, video, picture, iframe, textarea, select, input, option')) continue;
    const cs = getComputedStyle(el);
    const oy = cs.overflowY;
    if (!/(hidden|clip|auto|scroll)/.test(oy)) continue;
    if (el.scrollHeight - el.clientHeight <= 2 || el.clientHeight === 0) continue;
    if (cs.textOverflow === 'ellipsis' || cs.webkitLineClamp !== 'none' && cs.webkitLineClamp) continue;
    if (el.closest('.sr-only') || el === document.body || el === document.documentElement) continue;
    // a label kept for screen readers only (shrunk to a pixel, or clipped away on purpose)
    if (el.clientHeight <= 2 || el.clientWidth <= 2 || (cs.clip !== 'auto' && cs.position === 'absolute')) continue;
    // what hides only an empty or decorative overhang (a picture's corner, a focus ring) is fine
    if (!(el.innerText || '').trim()) continue;
    const lh = parseFloat(cs.lineHeight) || parseFloat(cs.fontSize) * 1.4;
    const k = name(el).split(' "')[0];
    if (seenX.has(k)) continue;
    if (/(hidden|clip)/.test(oy)) {
      // a panel that cuts a line of its words in two at its bottom edge (a closed fold-out is height
      // 0 and skipped; a whole item moved out of sight on purpose, as the brand's word wrapping to
      // a hidden second line, is not cut)
      if (el.scrollHeight - el.clientHeight <= Math.max(4, lh * 0.5)) continue;
      const edge = el.getBoundingClientRect().top + el.clientTop + el.clientHeight;
      const wT = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      let cut = null;
      for (let t = wT.nextNode(); t && !cut; t = wT.nextNode()) {
        if (!t.nodeValue.trim() || !t.parentElement || !visible(t.parentElement)) continue;
        let inner = false;  // inside a scroller of its own within the box: scrolled to, not cut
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

  // --- a text box a phone could fill with a payment card
  const cc = /card(?!s\b)|number|cvc|cvv|csc|expir|credit|(?<![a-z])cc(?![a-z])/i;  // tests/test_autofill_fields.py
  for (const el of document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio])')) {
    const hints = [el.name, el.id, el.placeholder, el.getAttribute('aria-label'),
      el.labels && el.labels[0] && el.labels[0].innerText].filter(Boolean).join(' ');
    const ac = (el.getAttribute('autocomplete') || '').toLowerCase();
    if (cc.test(hints) && !/^(off|one-time-code)$/.test(ac))
      add('payment-autofill', el, 'looks like a payment field (' + hints.slice(0, 60) + ')');
    if (/^cc-/.test(ac)) add('payment-autofill', el, 'autocomplete=' + ac);
  }
  // --- no-h1 (C15): every page opens with its one visible title (ui.page_head's h1, or the deck
  // banner's on the art); a page whose head is a switch or bold body text has none
  if (!document.querySelector('main.no-title')) {
    const h1s = [...document.querySelectorAll('main h1, .banner h1')].filter(visible);
    if (!h1s.length) add('no-h1', main, 'the page has no visible title (h1)');
    // ... and the one look: an h1 outside the deck banner is the standard's size at this text size
    for (const h of h1s) {
      if (h.closest('.banner')) continue;
      const px = parseFloat(getComputedStyle(h).fontSize) / opts.text;
      if (Math.abs(px - 28) > 3.5) { add('h1-look', h, 'the title is ' + Math.round(px) + 'px at 100% text, not the standard 28px'); break; }
    }
  }

  // --- seg-wrap (C16): a segmented switch or a row of tabs whose parts sit on more than one line,
  // or a part whose words break onto two lines
  for (const sg of document.querySelectorAll('.hubseg, .ui-seg, .sizeseg, .segc, [role=tablist]')) {
    if (!visible(sg) || sg.closest('.menu, .ctxmenu') || inScroller(sg.firstElementChild || sg)) continue;
    const parts = [...sg.children].filter(visible);
    if (parts.length < 2) continue;
    const tops = new Set(parts.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size > 1) { add('seg-wrap', sg, parts.length + ' parts on ' + tops.size + ' lines'); continue; }
    for (const k of parts) {
      // the lines of its words only (a radio laid over the part, or its icon, is no line of text)
      // (a smaller count beside the words sits a little lower on the same line: a new line starts
      // only below the one before it)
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

  // --- row-trail (C17): a list row's chevron dropped under its title (the value wrapped beside it)
  for (const r of document.querySelectorAll('.yrow, .ui-row')) {
    if (!visible(r)) continue;
    const ch = r.querySelector(':scope .ch, :scope > summary > .ch'), lb = r.querySelector('.lbl');
    if (!ch || !lb || !visible(ch) || !visible(lb)) continue;
    const cr = ch.getBoundingClientRect(), lr = lb.getBoundingClientRect();
    // (centred on a stacked row it may sit lower than a one-line title: it is still at the row's end)
    if (cr.top >= lr.bottom - 2 && cr.left < lr.right) add('row-trail', r, 'its chevron sits under its title, not at its end');
  }

  // --- topbar-rows (C18): the computer's top bar keeps its links on one row at any text size
  const nav = document.querySelector('.topbar nav.site');
  if (nav && visible(nav)) {
    const ls = [...nav.children].filter(visible);
    const tops = new Set(ls.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size > 1) add('topbar-rows', nav, 'the top bar\'s links wrap onto ' + tops.size + ' rows');
  }

  // --- android-in-app (C1): inside the app no page offers the Android app's download
  if (opts.app) {
    const a = [...document.querySelectorAll('a[href*="for=android"], a[href$="/app"]')].find(visible);
    if (a) add('android-in-app', a, 'the app offers its own download');
  }

  // --- cut-short (C9): a name ended in "…" while its row has room for much more
  const seenE = new Set();
  for (const el of main.querySelectorAll('*')) {
    if (el.children.length || !visible(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.textOverflow !== 'ellipsis' || el.scrollWidth <= el.clientWidth + 1) continue;
    // (a table cell's row is its table row: the Probability of draw table in a column of the
    // stats panel, loop pass 2, Q7.3, where the brief asks for the "…")
    const row = el.closest('li, tr, .row, a, .tile, .ui-card, .panel') || el.parentElement;
    const room = row.getBoundingClientRect().width;
    if (el.getBoundingClientRect().width < room * .5 && room - el.getBoundingClientRect().width > 120) {
      const k = name(el).split(' "')[0];
      if (!seenE.has(k)) { seenE.add(k); add('cut-short', el, 'cut to ' + Math.round(el.clientWidth) + 'px in a ' + Math.round(room) + 'px row'); }
    }
  }

  // --- disabled-no-reason (C6): a disabled control whose reason is only a hover title
  for (const b of main.querySelectorAll('button:disabled, .btn[aria-disabled=true]')) {
    if (!visible(b) || b.closest('form.guarded, .menu, .ctxmenu, dialog, .sheet')) continue;
    const why = b.getAttribute('aria-describedby');
    if (why && document.getElementById(why) && visible(document.getElementById(why))) continue;
    add('disabled-no-reason', b, 'disabled with no reason shown beside it');
    break;
  }

  // ---- the 0.7.48 loop pass 1 classes (tests/issue_rules.py IR-34 to IR-46) ----
  // lines of an element's own words: its text's rectangles grouped by overlap
  const textLines = (el) => {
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
  };
  const textWidth = (el) => {
    let w = 0;
    const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const rg = document.createRange(); rg.selectNodeContents(t);
      for (const x of rg.getClientRects()) w += x.width;
    }
    return w;
  };
  // an icon is aria-hidden: visible() leaves it out, so its own test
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

  // --- chevron-box (P2.3, IR-38): a row's main action shown as a bare chevron still drawn in a box
  for (const a of main.querySelectorAll('.ui-table .act > a.btn, .ui-table .act > button.btn')) {
    const w = a.querySelector('.sm-hide');
    if (!visible(a) || !w || visible(w) || !a.querySelector('.chev, svg')) continue;
    const cs = getComputedStyle(a), bw = parseFloat(cs.borderTopWidth);
    const fill = rgb(cs.backgroundColor), line = rgb(cs.borderTopColor);
    const painted = (fill && fill.length > 3 ? fill[3] > .05 : fill && cs.backgroundColor !== 'transparent') || (bw > 0 && line && (line.length < 4 || line[3] > .05));
    if (painted) { add('chevron-box', a, 'a bare chevron drawn in a button box'); break; }
  }

  // --- copy-cut (P3.2, IR-39): a read-only value cut by its box with no "…"
  for (const f of main.querySelectorAll('input[readonly], textarea[readonly]')) {
    if (!visible(f) || f.type === 'hidden') continue;
    // (a text area of several rows scrolls on purpose: only a one-line copy box must show it whole)
    const oneLine = f.tagName === 'INPUT' || f.rows === 1 || f.classList.contains('fit');
    if (oneLine && (f.scrollWidth > f.clientWidth + 1 || (f.tagName === 'TEXTAREA' && f.scrollHeight > f.clientHeight + 2)))
      add('copy-cut', f, 'its value runs past its box (' + f.scrollWidth + ' > ' + f.clientWidth + ' px)');
  }

  // --- squeezed (P3.1/P3.3, IR-39): a grid that leaves empty tracks beside a clamped name; a select
  // squeezed to a few letters of its choice
  for (const g of main.querySelectorAll('ul, ol, div')) {
    const cs = getComputedStyle(g);
    if (cs.display !== 'grid' || !visible(g)) continue;
    const kids = [...g.children].filter(visible);
    // (deck tiles keep one tile's width in a fixed grid on purpose: the fix brief's "must not
    // change"; their whole name is in the tile's title)
    if (kids.some(k => k.matches('.deck'))) continue;
    // (auto-fit folds its empty tracks to 0px: those are not empty columns on the screen)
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
    const room = sl.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const want = meas.getBoundingClientRect().width, ch = parseFloat(cs.fontSize) * .55;
    if (want > room + 1 && room < ch * 6) add('squeezed', sl, 'shows ' + Math.max(0, Math.floor(room / ch)) + ' letters of "' + meas.textContent.slice(0, 20) + '"');
  }

  // --- icon-touch (P4.3, IR-40): a button's icon touching its words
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

  // ... and a field's leading icon laid over its box (the deck toolbar's selects)
  for (const ic of main.querySelectorAll('svg')) {
    if (getComputedStyle(ic).position !== 'absolute' || !shownIcon(ic) || ic.closest('[hidden]')) continue;
    // (a themed select's own box is its .msel-btn; the native select under it is hidden)
    const f = ic.parentElement && ic.parentElement.querySelector(':scope > .msel-btn, :scope > select:not(.msel-native), :scope > input:not([type=hidden])');
    if (!f || !visible(f)) continue;
    const ir = ic.getBoundingClientRect(), fr = f.getBoundingClientRect(), fcs = getComputedStyle(f);
    if (ir.left < fr.left || ir.right > fr.right || ir.top > fr.bottom || ir.bottom < fr.top) continue;
    const start = fr.left + parseFloat(fcs.borderLeftWidth) + parseFloat(fcs.paddingLeft);
    if (start - ir.right < 3.5) { add('icon-touch', f, 'its icon sits ' + (start - ir.right).toFixed(1) + ' px from its words'); break; }
  }

  // --- pinned-box (P5, IR-41): a pinned answer taller than one third of what it is pinned in: the
  // panel it scrolls in (a sticky box) or the window (the phone's fixed bar). Loop pass 2, Q5: the
  // pass-1 limit of 60% let the box cover the proposal at 125% and 175% text; only the buttons are
  // pinned now, at most a third, at every text size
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

  // --- two-line-btn (P6.1, IR-42): a button's words on two lines though the whole button fits its row
  for (const b of main.querySelectorAll(':is(a, button):is(.btn, .btn-plain, .btn-primary)')) {
    if (!visible(b) || b.closest('.ui-table, .tile, .c, .card, .menu, .ctxmenu')) continue;
    if (textLines(b) < 2) continue;
    // its own width on one line: max-content, not grown by its row (loop pass 2, Q6.1: a button
    // in a flex row grew to the row's width when measured, so "Copy as Markdown" on two lines at
    // 360 px measured as needing the whole row and passed)
    const keep = [b, ...b.children].map(e => e.getAttribute('style'));
    for (const e of [b, ...b.children]) e.style.setProperty('white-space', 'nowrap', 'important');
    Object.assign(b.style, {maxWidth: 'none', width: 'max-content', minWidth: '0', flex: 'none'});
    const need = Math.ceil(b.getBoundingClientRect().width);
    [b, ...b.children].forEach((e, i) => { if (keep[i] === null) e.removeAttribute('style'); else e.setAttribute('style', keep[i]); });
    const par = b.parentElement, pcs = getComputedStyle(par);
    const room = par.clientWidth - parseFloat(pcs.paddingLeft) - parseFloat(pcs.paddingRight);
    if (need + 1 < room) { add('two-line-btn', b, 'words on two lines though it fits its row whole (' + need + ' <= ' + Math.round(room) + ' px)'); break; }
  }

  // --- lone-tile (P6.2, IR-42): a row of tiles ending in one tile stretched under three or more
  for (const r of main.querySelectorAll('.ui-widgets, .panel.stats .tiles')) {
    const ks = [...r.children].filter(visible);
    if (ks.length < 3) continue;
    const rows = [];
    for (const k of ks) { const t = Math.round(k.getBoundingClientRect().top); const ln = rows.find(x => Math.abs(x.t - t) < 4); if (ln) ln.n++; else rows.push({t, n: 1}); }
    if (rows.length > 1 && rows[rows.length - 1].n === 1 && rows[rows.length - 2].n >= 3) add('lone-tile', ks[ks.length - 1], 'one tile alone under ' + rows[rows.length - 2].n);
  }

  // --- badge-cover (P7.1, IR-43): a small corner badge drawn over the first letters of a name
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
    // the badge drawn there (a clipped corner covers only its triangle): what is hit at the letter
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

  // --- label-twice (P7.3, IR-43): a table row showing the same label twice: two screen sizes' own
  // copies of it (.sub, .sm-only, .md-hide...) drawn at once (two facts that happen to read alike,
  // a member's name and Archidekt account, are not this)
  for (const tr of main.querySelectorAll('.ui-table .tr, table tr')) {
    if (!visible(tr)) continue;
    const seen = new Map();
    let dup = null;
    const tw = document.createTreeWalker(tr, NodeFilter.SHOW_TEXT);
    for (let n = tw.nextNode(); n; n = tw.nextNode()) {
      const t = n.textContent.trim();
      if (t.length < 3 || /^[\d.,$%:\s\/-]+$/.test(t) || !visible(n.parentElement)) continue;
      const variant = !!n.parentElement.closest('.sub, .sm-only, .md-hide, .sm-hide, .lg-only, .md-only');
      if (seen.has(t) && variant && seen.get(t)) { dup = n.parentElement; break; }
      if (!seen.has(t)) seen.set(t, variant);
    }
    if (dup) { add('label-twice', dup, 'the same label twice in one row'); break; }
  }

  // --- bare-dash (P8.2, IR-44): a dash standing in for a value
  for (const e of main.querySelectorAll('td, dd, span, div, b, strong, p')) {
    if (e.children.length || !visible(e)) continue;
    if (/^[—–-]$/.test((e.textContent || '').trim())) { add('bare-dash', e, 'a bare dash as a value'); break; }
  }

  // --- row-stacked (P9.1, IR-45): a settings row stacked though its label, its whole value and its
  // chevron fit one line at the row's own side-by-side spacing (the gaps and sides of .ygrp .yrow)
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
  // (since loop pass 2, Q3.2, a group trails or stacks its values together: a row is stacked on
  // purpose where another row of its group does not fit, and row-mixed checks the group as one;
  // so a row is held to fit here only where every row of its group with a value fits)
  const rowFit = new Map();  // row -> [fits or trails, its finding]
  for (const r of main.querySelectorAll('.ygrp .rows > .yrow')) {
    const row = r.matches('details') ? r.querySelector(':scope > summary') : r;
    const lb = row && row.querySelector(':scope > .lbl'), v = row && row.querySelector(':scope > .val');
    if (!visible(r) || !lb || !v || !visible(lb) || !visible(v) || !v.textContent.trim()) continue;
    const lr = lb.getBoundingClientRect(), vr = v.getBoundingClientRect();
    if (vr.top < lr.bottom - 2) { rowFit.set(r, [true, '']); continue; }
    if (textLines(lb) !== 1) { rowFit.set(r, [false, '']); continue; }
    // (a row's icon is aria-hidden: counted by its box)
    const ks = [...row.children].filter(k => visible(k) || (k.tagName.toLowerCase() === 'svg' && shownIcon(k)));
    const width = (k) => (k === lb || k === v) ? textWidth(k) : k.getBoundingClientRect().width;
    const need = ks.reduce((t, k) => t + width(k), 0) + .8 * rem * (ks.length - 1) + 2 * rem;
    // (a margin for the sub-pixel widths the row's own script measures: it alone decides the rows
    // that fit by a hair)
    const fits = need < row.clientWidth - Math.max(16, row.clientWidth * .04);
    rowFit.set(r, [fits, fits ? 'stacked though it needs ' + Math.round(need) + ' of ' + Math.round(row.clientWidth) + ' px' : '']);
  }
  for (const [r, [, msg]] of rowFit) {
    if (!msg) continue;
    const mates = [...r.parentElement.children].filter(k => rowFit.has(k));
    if (mates.every(k => rowFit.get(k)[0])) add('row-stacked', r, msg);
  }

  // ---- the 0.7.48 loop pass 2 classes (tests/issue_rules.py IR-47 to IR-49) ----
  // --- row-hole (Q2, IR-47): a grid of fields (a toolbar) with empty tracks beside the fields placed
  // on a line: the deck toolbar's first row ended at 742 of 1,211 px with the filter alone on the
  // next. Every line but the last is looked at, and the last too where a field on it is placed in
  // its columns by the page (an auto-placed last line may be shorter)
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

  // --- column-lost (Q4, IR-48): a table cell folded away (sm-hide, md-hide) whose words are
  // nowhere else in its row: Admin metrics lost Count and Share, Users "Last seen", Card models
  // "Changed" between 600 px and the table's own fold
  for (const tr of main.querySelectorAll('.ui-table .tr:not(.th)')) {
    if (!visible(tr)) continue;
    const shown = tr.innerText.replace(/\s+/g, ' ').toLowerCase();
    for (const cell of tr.querySelectorAll(':scope > .sm-hide, :scope > .md-hide')) {
      if (visible(cell)) continue;
      // (word by word from its text nodes: pills side by side have no space between their words)
      const words = [];
      const tw = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode()) words.push(...t.textContent.replace(/\s+/g, ' ').trim().toLowerCase().split(' ').filter(w => /[a-z0-9]/.test(w)));
      // (an empty cell's "none" is said in the folded line with its subject: "No apps")
      // (a name with its short form in brackets, "Near Mint (NM)", is kept by the short form)
      const abbr = [...cell.textContent.matchAll(/\(([A-Za-z0-9]{1,6})\)/g)].map(m => m[1].toLowerCase());
      // (facts side by side, their dots drawn, run together in innerText: "NormalNMEnglish")
      if (abbr.length && abbr.every(a => shown.includes(a))) continue;
      const gone = words.filter(w => !shown.includes(w.replace(/[.,;:]$/, '')) && !(w === 'none' && /\bno\b/.test(shown)));
      if (gone.length) { add('column-lost', cell, 'its "' + words.join(' ').slice(0, 40) + '" is shown nowhere else in the row'); break; }
    }
  }

  // --- row-mixed (Q3, IR-49): rows of one settings group drawn two ways: the labels' left edges,
  // the icons' sizes or the chevrons' right edges differ, or the group mixes trailing and stacked
  // values where a stacked one fits beside its label (Account's "Lists · Binder" row set in and its
  // icon larger at 200%; Binder's counts trailing in some rows and under the words in others)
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
      // where the label's words start (an icon inside the label, a watch list's row, counts as
      // the row's icon)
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
    // a stacked row whose value fits one line beside its one-line label, in a group where other
    // rows trail theirs (the same measure as row-stacked)
    if (vals.some(i => i.trail && !i.count) && vals.some(i => !i.trail)) {
      const fitsBeside = vals.find(i => !i.trail && textLines(i.lb) === 1 && (() => {
        const ks = [...i.row.children].filter(k => visible(k) || (k.tagName.toLowerCase() === 'svg' && shownIcon(k)));
        const wd = (k) => (k === i.lb || k === i.v) ? textWidth(k) : k.getBoundingClientRect().width;
        return ks.reduce((t, k) => t + wd(k), 0) + .8 * rem * (ks.length - 1) + 2 * rem < i.row.clientWidth - Math.max(16, i.row.clientWidth * .04);
      })());
      if (fitsBeside) add('row-mixed', fitsBeside.r, 'stacked beside rows that trail their value, though it fits beside its label');
    }
  }

  // --- purpose-long (P10, IR-46): a page's purpose line over two lines on a phone at 100% text
  if (opts.text === 1 && vw < 600) {
    const h1 = [...document.querySelectorAll('h1')].find(visible);
    // the purpose line: the first .ui-sub after the title, in its head or just under it
    const sub = h1 && [...document.querySelectorAll('.ui-sub')].find(e => visible(e) &&
      (h1.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING) &&
      e.getBoundingClientRect().top - h1.getBoundingClientRect().bottom < 160);
    if (sub && visible(sub) && textLines(sub) > 2) add('purpose-long', sub, 'the purpose line runs to ' + textLines(sub) + ' lines');
  }
  meas.remove();
  return out;
}"""
)


# -- the menu pass: every menu, drop-down and themed list opened from its own button ----------------
# Marks the page's menu buttons (data-um-t), at most two of each kind and 16 in all, and the pop-ups
# already shown (data-um-pre), and returns the buttons' numbers.
MENU_FIND = (
    "() => {"
    + _COMMON
    + r"""
  document.querySelectorAll('[data-um-t]').forEach(e => e.removeAttribute('data-um-t'));
  const POPS = '.ctxmenu,.menu,[role=menu],[role=listbox],[role=dialog],dialog[open],.sheet';
  document.querySelectorAll(POPS).forEach(e => { if (visible(e)) e.setAttribute('data-um-pre', ''); });
  // a box one types into opens its list on typing, not on a tap: not a menu button here
  const sel = 'details.dd > summary, .kebab, [aria-haspopup]:not([aria-haspopup=false]):not(input):not([role=combobox])';
  const seen = {}, ids = [];
  // a box open over the page (New deck, Package): only its own buttons can be reached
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

# What opened from button ``i``, measured against the button: [{kind, el, msg}], and the box to
# shoot around both; null when nothing opened (yet).
MENU_CHECK = (
    "(i) => {"
    + _COMMON
    + r"""
  const t = document.querySelector('[data-um-t="' + i + '"]');
  if (!t) return {gone: true};
  const vh = window.innerHeight;
  const POPS = '.ctxmenu,.menu,[role=menu],[role=listbox],[role=dialog],dialog[open],.sheet';
  let pop = null;
  if (t.tagName === 'SUMMARY') {
    if (!t.parentElement.open) return null;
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
  // a sheet spans the window's width (over a phone's tab bar too)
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
    if (!below && !above && xOver > 2)
      add('menu-covers', t, 'its panel covers its own button');
    const gap = below ? pr.top - tr.bottom : above ? tr.top - pr.bottom : 0;
    if (gap > 12) add('menu-detached', t, 'its panel opens ' + r(gap) + 'px away from the button');
    const dl = Math.abs(pr.left - tr.left), dr = Math.abs(pr.right - tr.right);
    const edge = pr.left <= 17 || pr.right >= vw - 17;
    if (Math.min(dl, dr) > 2 && !(edge && xOver > 0))
      add('menu-misaligned', t, 'its panel lines up with neither edge of the button ('
        + r(pr.left - tr.left) + 'px left, ' + r(pr.right - tr.right) + 'px right)');
  }
  // the items' text starts in one column
  const items = [...pop.querySelectorAll('[role=menuitem],[role=option],[role=menuitemradio],[role=menuitemcheckbox],:scope > a,:scope > button,:scope > form > button,:scope > .item')]
    .filter(e => visible(e) && e.getBoundingClientRect().width >= pr.width * .6);  // rows, not a row's − and +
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

# Closes whatever a menu button opened.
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
    shot: str = ""  # a close-up of a menu finding (the menu pass)

    def line(self) -> str:
        return f"{self.page} [{self.display} {self.theme} {pct(self.text)}%] {self.kind}: {self.el} {self.msg}".strip()


@dataclass
class Sweep:
    findings: list[Finding] = field(default_factory=list)
    shots: dict[tuple[str, str, str, int], str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    # each probe's answer: (path, display, theme, text, answer)
    probes: list[tuple[str, str, str, int, object]] = field(default_factory=list)


def _slug(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", path).strip("_")[:60] or "home"


def sweep(
    server,  # noqa: ANN001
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
) -> Sweep:
    """Draws every path on every display, theme and text size and runs CHECKS on each; with
    ``shots_dir``, saves a full-page screenshot of each. ``kinds`` keeps only those findings."""
    from playwright.sync_api import sync_playwright

    from .test_editor_browser import PNG
    from .test_scan_browser import _chromium_path
    from .waits import redrawn, settled

    res = Sweep()
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for d in displays:
            ctx = browser.new_context(**d.context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
            )
            ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())
            page = ctx.new_page()
            page.on("pageerror", lambda e, d=d: res.errors.append(f"{d.key}: {e}"))
            for path in paths:
                for theme in themes:
                    for text in texts:
                        if only is not None and (path, d.key, text) not in only:
                            continue  # passed in the ledger's run: not looked at again
                        ctx.add_cookies([{"name": "mtg_theme", "value": theme, "url": server.base}])
                        server.db.delete_prefs("user-1", prefixes=("view.",))
                        url, _, state = path.partition("#")
                        try:
                            r = page.goto(f"{server.base}{url}", wait_until="networkidle", timeout=30_000)
                        except Exception as exc:  # noqa: BLE001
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
                            except Exception as exc:  # noqa: BLE001
                                res.errors.append(f"{path} {d.key}: the state did not open ({exc})")
                                continue
                            settled(page)
                        if text > 1:
                            page.evaluate(TEXT_SCALE, text)
                        if state and len(STATES[state]) > 2:
                            page.evaluate(STATES[state][2])
                        redrawn(page)
                        if probe:  # a developer's question about the layout: printed, not checked
                            ans = page.evaluate(probe)
                            res.probes.append((path, d.key, theme, text, ans))
                            print(path, d.key, theme, text, ans, flush=True)
                        for f in page.evaluate(
                            CHECKS,
                            {"touch": d.touch, "text": text, "app": bool(d.ua and "MTGAssistant/" in d.ua)},
                        ):
                            if kinds is None or f["kind"] in kinds:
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
                        # the menus' places don't change with the theme: once, in the first one
                        if menus and not state and theme == themes[0]:
                            _menu_pass(page, path, d, theme, text, res, kinds, shots_dir)
            ctx.close()
        browser.close()
    return res


def _screens_shot(page, out: Path, most: int = 8) -> None:  # noqa: ANN001
    """A touch screen's page as its member sees it, screen by screen: Playwright's full-page shot
    on a phone or a Fold lays the page out again in one window as tall as the page, so the media
    queries see a tall window (the computer's top bar appeared), the tab bar is drawn mid-page and a
    dialog is cut (review-tool gap 1 of the 0.7.48 round 2). Instead the window scrolls a screen at
    a time (at most ``most``) and the screens are stacked, a grey line between them; each screen's
    fixed bars are where they are on the phone."""
    import io

    from PIL import Image

    h = page.evaluate("() => window.innerHeight")
    total = page.evaluate("() => document.documentElement.scrollHeight")
    tops = list(range(0, max(total - h, 0) + 1, h))[:most]
    if tops and tops[-1] < total - h and len(tops) < most:
        tops.append(total - h)
    shots = []
    for y in tops or [0]:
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


def _menu_pass(page, path: str, d: Display, theme: str, text: float, res: Sweep, kinds, shots_dir) -> None:  # noqa: ANN001
    """Opens each menu button on the page in turn (MENU_FIND) and measures what opened against it
    (MENU_CHECK): ``menu-clip``, ``menu-covers``, ``menu-detached``, ``menu-misaligned``,
    ``menu-items`` and ``menu-none`` (a menu button that opened nothing)."""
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
            continue  # the page drew that part again (a live list): its mark went with it
        try:
            page.locator(f'[data-um-t="{i}"]').first.click(timeout=2_000)
        except Exception as exc:  # noqa: BLE001
            res.errors.append(
                f"{path} {d.key} {pct(text)}%: menu button {label} not clickable ({type(exc).__name__})"
            )
            continue
        # what opened slides or fades in, and a drop-down's own script moves it inside the
        # window on its toggle event: measured where it comes to rest
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        page.evaluate(
            "() => Promise.race([Promise.all(document.getAnimations().filter(a => a.playState === 'running'"
            " && isFinite(a.effect && a.effect.getComputedTiming().endTime)).map(a => a.finished.catch(() => 0))),"
            " new Promise(r => setTimeout(r, 800))])"
        )
        try:  # a menu built after a fetch opens a moment later
            got = page.wait_for_function(f"(i) => ({MENU_CHECK})(i)", arg=i, timeout=750).json_value()
        except Exception:  # noqa: BLE001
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
            # gone, and its Back (static/layers.js) landed: no menu, scrim or open drop-down left
            page.wait_for_function(
                "() => !document.querySelector('.ctxmenu, .cs-scrim, .msel-scrim, details.dd[open]')"
                " && !(window.MtgLayers && (window.MtgLayers.backPending() || window.MtgLayers.isOpen()))",
                timeout=1_000,
            )
        except Exception:  # noqa: BLE001
            pass
        if page.url.split("#")[0] != url.split("#")[0]:
            # a button that went to another page: back to this one, and on with the next button
            page.goto(url, wait_until="networkidle", timeout=30_000)
            if text > 1:
                page.evaluate(TEXT_SCALE, text)
            ids = [j for j in page.evaluate(MENU_FIND) if j not in done]


def report(res: Sweep, out: Path, paths: list[str], displays: list[Display] = DISPLAYS) -> None:
    """``out/index.html``: one section per page, its screenshots in a row per theme and text size,
    each with its findings; ``out/findings.json`` and a count per kind at the top."""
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
    """``python -m tests.ui_matrix OUT_DIR [--pages /a,/b] [--displays app,laptop] [--no-shots]``"""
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

    from . import conftest  # noqa: F401  (the offline guards)
    from . import test_overflow_sweep_browser as OS

    tmp = Path(tempfile.mkdtemp(prefix="uimatrix"))
    fx = OS.server
    gen = (fx._get_wrapped_function() if hasattr(fx, "_get_wrapped_function") else fx.__wrapped__)(tmp)
    s = next(gen)
    try:
        sid, pending = OS._seed(s)
        s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        # PENDING in --pages stands for the seeded waiting proposal's id, which each run makes anew
        paths = [p.replace("PENDING", pending) for p in a.pages.split(",")] if a.pages else pages(pending)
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
