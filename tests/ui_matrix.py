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
* ``save-left``: a full-page form's Save not at its row's right end, or not at the top right in the
  app; a box's buttons not at its bottom right (owner's pass-4 answer Q14).
* ``cap-in-text``: a grey capsule inside a sentence (owner's pass-4 answer Q6).
* ``head-count``: a heading's count alone on a line where it fits beside the title's last word
  (loop pass 5, P11/P33).
* ``cut-text``: words drawn past the edge of a box that hides its overflow (loop pass 5).
* ``row-mix``: settings rows on one page, some with the value beside the label and some under it
  (loop pass 5, P37).
* ``brand-mark``: the top bar's logo missing, cut or off the bar's middle (loop pass 5, P37).
* ``word-column``: words two or fewer a line over three lines or more beside a box that keeps its
  width (loop pass 5, P20/P25; pass 4 A6).
* ``lone-kebab``: a row's or a tile's ⋮ on a line of its own with nothing beside it (loop pass 5,
  P19; pass 4 A24).
* ``glue-inline``: a kept-together run of text (.glue, .hyw, .brk) that a page's own span rule
  draws as a block, a word alone on its own line (loop pass 5, P4 follow-up).
* ``dot-start``: a "·" between two facts that starts a line (owner's Q4; loop pass 5, P21).
* ``table-cols``: the deck's table view without its header or MV column (P34).
* ``bare-empty``: an empty list or zone drawn as a bare line instead of ui.empty (P38).
* ``head-order``: a page head's purpose line under actions that have a line of their own (P33).
* ``scroll-cue``: a block that scrolls inside the page or a box with more below and no fade at
  that end (loop pass 5, P10).
* ``sheet-edge``: an open box, sheet or card viewer over the top bar or under the phone's bottom
  bar, its faded end showing the page through it, or a control cut at its side (loop pass 5,
  P8/P13/P14/P15). Every scroller in an open box is stepped to its end and checked at each step
  (P12).
* ``ctl-contrast``: a tick box's or radio's edge or fill, or a switch's state (its thumb on the track
  or the track on the page), under 3:1 (WCAG 2.2 1.4.11; owner's pass-4 answer Q13); a tick box
  the browser draws itself is named, since its edge can be neither set nor measured.
* ``lone-word``: one word alone on the last line of a run of text (owner's pass-4 answer Q5).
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
* ``copy-beside``: Copy beside a wrapped value, or not as tall as its box (P26).
* ``opens-scrolled``: a sideways scroller that opens scrolled away from its start (P35).
* ``strip-cut``: a sideways scroller cut flat at its end, no fade (P35).
* ``btn-weight``: a worded button lighter or smaller than the others (P27).
* ``flat-tag``: a tag or pill filled with the colour under it, no edge (P28).
* ``clip-edge``: a framed box whose rounded clip path cuts its own edge's corners (P36).
* ``label-gap``: a chart's axis labels under 8 px apart (P23).
* ``short-word``: a short label or hint that is not one of the owner's approved pairs for its page, or shows where the full text fits (12-23).
* ``nav-even``: the bottom bar's icons at unequal distances, or a label cut, wrapped or overlapping (the owner, 12-23).
* ``cut-placeholder``: an empty field's placeholder wider than the field, so it shows cut (P30).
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

from .waits import open_page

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
  // a colour as [r, g, b(, a)] in 0-255; color-mix() computes to color(srgb r g b / a) in 0-1
  // (loop pass 4: the cards' grey capsules read as near-black, a false contrast finding)
  const rgb = (s) => { const m = s.match(/[\\d.]+/g); if (!m) return null; const n = m.map(Number);
    if (/^color\\(srgb/.test(s)) return [n[0] * 255, n[1] * 255, n[2] * 255, ...(n.length > 3 ? [n[3]] : [])];
    if (/^(oklab|oklch|lab|lch|color)\\(/.test(s)) return null;
    return n; };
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

# Measures, before the text grows, what ``no-grow`` and ``lost-action`` compare against at the
# larger size (loop pass 4, IR-56/61/64/66): each icon's, chevron's, checkbox's, avatar's, badge's,
# button's and chip's 100% size as ``data-g0="w,h,kind"``, and each list row that shows its main
# action (a chevron, or Open, Details, Review, Open deck) as ``data-la0``.
GROW_MARK = (
    "() => {"
    + _COMMON
    + r"""
  const shownSvg = (e) => { const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 &&
    getComputedStyle(e).visibility !== 'hidden' && !e.closest('[hidden], .sr-only'); };
  const mark = (el, w, h, kind) => el.setAttribute('data-g0', [w.toFixed(1), h.toFixed(1), kind].join(','));
  const CHART = '.curve, #curve, .chart, [class*=chart], .bars, .colors, #colors, .pic, .cover, .art';
  for (const el of document.querySelectorAll('svg, img')) {
    if (el.closest(CHART) || (el.parentElement && el.parentElement.closest('svg'))) continue;
    const shown = el instanceof SVGElement ? shownSvg(el) : visible(el);
    if (!shown) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 40 || r.height > 40) continue;  // a picture, not an icon
    mark(el, r.width, r.height, 'icon');
  }
  // (the tab bar's and the top bar's counts, a switch's track: loop pass 5, A13)
  for (const el of document.querySelectorAll('input[type=checkbox], input[type=radio], .avatar, .badge, [class*=avatar], .tabbar .nb, .tabbar .n, header.topbar .n, header.topbar .nb, .switch .track')) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    if (r.width > 64) continue;
    mark(el, r.width, r.height, 'icon');
  }
  // a card's picture (Q10 B: it keeps its size when the text grows), measured at 100% as data-p0
  for (const el of document.querySelectorAll('.pic, .ph, .thumb, picture, img.card, .gf-card img, .cardimg, [class*=thumb] img')) {
    if (!visible(el) || el.closest('header, .tabbar, .avatar, [class*=avatar], .menu, .ctxmenu')) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 30 || r.height < 30) continue;
    el.setAttribute('data-p0', r.width.toFixed(1));
  }
  // a select's chevron (and the themed list's button that stands in for it) is a background picture
  for (const el of document.querySelectorAll('select, .msel-btn')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.backgroundImage === 'none') continue;
    const bs = cs.backgroundSize.split(' ').map(parseFloat);
    if (!bs[0]) continue;
    mark(el, bs[0], bs[1] || bs[0], 'chev');
  }
  for (const el of document.querySelectorAll('button, a.btn, .btn, .ui-chip, .chip, [role=tab]')) {
    // (a picture tile or a picture's button is as tall as its picture, not a control's height)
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

# All the checks of one layout, as a list of {kind, el, msg}. ``touch``: the screen is a touch screen.
# A box's, a sheet's or the viewer's own scrollers (loop pass 5, P12: no step of the matrix
# scrolled them, so what sat at their end, under the bottom bar, was never measured): each step
# moves the first one not yet at its end by 80% of its height; false once all are at their ends.
_STEP_MOST = 12
SHEET_STEP = r"""() => {
  const roots = [...document.querySelectorAll('.mtgbox-scrim > .mtgbox, .cardview.open > .box, .printpick.open > *, .spanel.open, .ctxmenu, .mtgmenu')]
    .filter(e => e.getClientRects().length);
  for (const r of roots) for (const e of [r, ...r.querySelectorAll('*')]) {
    const cs = getComputedStyle(e);
    if (!/(auto|scroll)/.test(cs.overflowY) || e.scrollHeight <= e.clientHeight + 1) continue;
    if (e.scrollTop + e.clientHeight >= e.scrollHeight - 1) continue;
    e.setAttribute('data-stepped', '');
    e.scrollTop = Math.min(e.scrollHeight, e.scrollTop + Math.max(40, e.clientHeight * .8));
    e.dispatchEvent(new Event('scroll'));
    return true;
  }
  return false;
}"""
SHEET_BACK = r"""() => { for (const e of document.querySelectorAll('[data-stepped]')) { e.scrollTop = 0;
  e.removeAttribute('data-stepped'); e.dispatchEvent(new Event('scroll')); } }"""

# The owner's approved short words (12-23, standing): the only labels that may show a short text,
# each on its own page, and only where its full text would take a second line (a field hint: where it
# does not fit its field). "Keep the package's categories" stays full: no package is named beside it.
SHORT_WORDS: tuple[tuple[str, str, str], ...] = (
    ("^/decks/\\d+$", "Read the thread on Archidekt", "Read on Archidekt"),
    ("^/decks/\\d+$", "Post comment", "Post"),
    ("^/proposals/[^/]+$", "Apply these changes to Archidekt", "Apply changes"),
    ("^/proposals/[^/]+$", "Reject this proposal", "Reject"),
    ("^/install\\?(.*&)?for=chatgpt(&|$)", "Download the ChatGPT plugin (ZIP)", "Download plugin (ZIP)"),
    ("^/install\\?(.*&)?for=chatgpt(&|$)", "Download the icon (PNG)", "Download icon (PNG)"),
    ("^/install\\?(.*&)?for=skill(&|$)", "Download the skill (ZIP)", "Download skill (ZIP)"),
    ("^/forum(/|$)", "New thread on Archidekt", "New thread"),
    ("^/admin/settings$", "Save Archidekt and Scryfall pacing", "Save pacing"),
    ("^/admin/settings$", "Save deck sync", "Save sync"),
    ("^/history/reports/[^/]+$", "Copy a request for your assistant", "Copy request"),
    ("^/history/models$", "Ask your assistant to change it", "Ask your assistant"),
    ("^/history/reports/[^/]+$", "Copy as Markdown", "Copy Markdown"),
    ("^/decks/\\d+/compare$", "Paste a decklist instead", "Paste a list"),
    ("^/collection$", "Make it public…", "Make public…"),
    ("^/reports$", "Test a pasted list", "Test a list"),
    ("^/decks/\\d+$", "Remove from deck", "Remove"),
    ("^/history/reports/[^/]+$", "See its card model", "Card model"),
    ("^/decks/\\d+$", "Review the cards", "Review cards"),
    ("^/history/reports/[^/]+$", "Open the deck", "Open deck"),
    ("^/history/reports/[^/]+$", "See the cards", "See cards"),
    ("^/admin/settings$", "Set in your stack", "In your stack"),
)
HINT_SHORT_WORDS: tuple[tuple[str, str], ...] = (("Filter by set name or code", "Set or code"),)

CHECKS = (
    "(opts) => {"
    + _COMMON
    + r"""
  const touch = opts.touch;
  const SHORT_OK = """
    + json.dumps(SHORT_WORDS)
    + r""", PH_OK = """
    + json.dumps(HINT_SHORT_WORDS)
    + r""";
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
    // (a form that gives its box to the row, display:contents, holds its button in the row too)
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
      // as wide as its own row inside the row's padding (a list row's action that wrapped under the
      // name takes the row's width: loop pass 4, A20)
      let fills = false;
      for (let a = b.parentElement; a && a !== C && !fills; a = a.parentElement) {
        const q = a.getBoundingClientRect(), qs = getComputedStyle(a);
        fills = near(br.left, q.left + parseFloat(qs.paddingLeft) + parseFloat(qs.borderLeftWidth)) &&
          near(br.right, q.right - parseFloat(qs.paddingRight) - parseFloat(qs.borderRightWidth)) &&
          [...a.children].filter(visible).length > 1;
      }
      if (fills) continue;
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
      // a row of chips flows from the start as words do, also when a long tag takes a line of its
      // own (loop pass 4: a collection row's 629 px tag at 175 % text)
      if (kids.every(k => k.matches('.pill, .chip, .ui-chip, .tag'))) continue;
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

  // a grid whose cells stack in columns (a short tile over another beside a tall one spanning
  // both rows, Reports' four tiles, settled item 42) leaves no hole: every column of cells reaches
  // the grid's bottom and its right edge is reached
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

  // --- hole: side-by-side boxes in one grid/flex row with very different heights
  for (const box of main.querySelectorAll('*')) {
    const cs = getComputedStyle(box);
    if (!/grid|flex/.test(cs.display) || (cs.display.includes('flex') && cs.flexDirection.startsWith('column')))
      continue;
    if (!visible(box)) continue;
    // a sticky side panel (Proposals' open change) follows the scroll: no space is left under it
    const kids = [...box.children].filter(visible).filter(k => !/absolute|sticky/.test(getComputedStyle(k).position));
    if (kids.length < 2 || tiled(box, kids)) continue;
    // a settings row is a label with its help beside its control, the control at the top of the row
    // (UI-STANDARD rows), not two panels (loop pass 4: Gateway name at 175 % text on a laptop, its
    // help three lines beside one field)
    if (box.matches('.ui-row')) continue;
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
    if (box.matches('.cards, .recent') || kids.some(k => k.querySelector('img, .pic')) || tiled(box, kids)) continue;
    const rs = kids.map(k => k.getBoundingClientRect());
    const tops = [...new Set(rs.map(r => Math.round(r.top)))].sort((a, b) => a - b);
    if (tops.length < 2) continue;
    const cr = box.getBoundingClientRect();
    const lastRight = Math.max(...rs.filter(r => Math.round(r.top) === tops[tops.length - 1]).map(r => r.right));
    if (cr.right - lastRight > cr.width * .2)
      add('hole', box, 'its last row of tiles stops ' + Math.round(cr.right - lastRight) + 'px short of the end');
  }

  // something drawn at a point of `up` outside `row`: text, a picture or a control, or a box with a
  // fill or an edge (not `up` itself); a point covered by something outside `up` (a fixed bar)
  // counts as drawn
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
    // ... nor wrap inside a column beside an empty one: the room beside the column, at the row's
    // height, holds nothing drawn (loop pass 5, P32: the deck banner's buttons one a line, each
    // filling its column, beside the owner's column empty under the picture, 200% on the Fold)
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
  // (an open box's rows too: the Export box's Copy alone on its line, loop pass 5, P32)
  const strandRoots = [main, ...document.querySelectorAll('.mtgbox-scrim > .mtgbox')].filter(r => r && visible(r));
  for (const b of strandRoots.flatMap(r => [...r.querySelectorAll('button, a.btn, .btn, details.dd > summary, .segc, .ui-seg, .sizeseg')])) {
    if (b.parentElement && b.parentElement.closest('.segc, .ui-seg, .sizeseg')) continue;  // a part of a switch
    // menus are lists, not rows; an open dialog's rows are checked like the page's (P1 item 4)
    if (!visible(b) || b.closest('.menu, .ctxmenu, nav, table, .yrow, .ui-row, li, [hidden]')) continue;
    // a tile's own action at its foot (UI-STANDARD §3a) and an empty state's next step are those
    // pieces' places, not a row of controls
    if (b.closest('.wdg .go, .ui-empty')) continue;
    // a card's picture on the table (Goldfish's zones) is a card laid down, not a row's control
    if (b.matches('.gf-card')) continue;
    // a back link above the title (ui.back_link; a card's back capsule) leads the page, not a row
    if (b.matches('.backcap, .ui-back, .back-link')) continue;
    const r = b.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) continue;
    // a control laid over a corner (a deck tile's menu) is not on a line at all
    if (['absolute', 'fixed'].includes(getComputedStyle(b).position)) continue;
    // a labelled field (its label on the line above it, the sheet's Card size): a field, not a row
    // of controls (UI-STANDARD Fields; the compact switch keeps its own width)
    const lab = b.previousElementSibling;
    if (lab && lab.matches('label, legend, .lbl, .ui-lbl, h2, h3, h4') && lab.getClientRects().length &&
        lab.getBoundingClientRect().bottom <= r.top + 2) continue;
    // a form's Save ends its row (UI-STANDARD, Fields; owner's pass-4 answer Q14): at the row's
    // right end only (loop pass 5, P32: "Create category", "Set cover", "Add tag" alone at the left
    // of their rows passed as a form's submit)
    const formSave = b.matches('button[type=submit], button:not([type])') && b.form &&
        b.form.querySelector('input:not([type=hidden]), select, textarea');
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
    // ... and at the form's foot: a Save over the fields it saves, alone on a line under the page's
    // title, is a lone control (loop pass 5, P32: Price alert defaults in the app)
    const atFoot = formSave && ![...b.form.querySelectorAll('input:not([type=hidden]), select, textarea')]
        .some((f) => visible(f) && f.getBoundingClientRect().top >= r.bottom - 2);
    if (formSave && atEnd && atFoot) continue;
    // ... nor a box's or a card's buttons at its foot, at the right (owner's Q14 "pop-up/dialog
    // buttons at the bottom right (main one last)", pass-5 brief P29): one main button there is the
    // standard dialog foot, nothing drawn under it in its box
    if (atEnd) {
      const host = b.closest('body > .card, .mtgbox, [role=dialog]');
      if (host && b.closest('.actions, .acts, .ui-actions') && ![...host.querySelectorAll('*')].some(e =>
          !b.parentElement.contains(e) && !e.contains(b) && visible(e) && e.textContent.trim() &&
          e.getBoundingClientRect().top >= r.bottom - 1)) continue;
    }
    // centred is the owner's other allowed place for a lone control: within 12 px of the middle
    // (loop pass 4, A20: a control 30 px off the middle passed as "centred")
    const mid = Math.abs((r.left + r.right) / 2 - (br.left + br.right) / 2) <= 12;
    if (mid) continue;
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
    // (a row's ⋮ at the end of its first line when the row stacks has that line's words beside
    // it: near. A ⋮ alone on a line of its own under the name is the fault itself, loop pass 5,
    // P19, pass 4 A24 "A row's trailing control (kebab, chevron) wraps alone": no longer let pass)
    // a control right under its own label, at the label's start, is a field (UI-STANDARD Fields:
    // the label above its control; loop pass 4, settled item 16: a chart's "Mana curve by" above
    // its compact switch, which keeps its own width, A19)
    // (or of the one-control row it sits in: the switch inside its scrolling chip row)
    const ownLab = b.previousElementSibling
      || (b.parentElement && [...b.parentElement.children].filter(visible).length === 1 ? b.parentElement.previousElementSibling : null);
    if (atStart && ownLab && visible(ownLab) && ownLab.matches('.lbl, label') && (() => {
      const q = ownLab.getBoundingClientRect();
      return Math.abs(q.left - r.left) <= 12 && r.top >= q.bottom - 1 &&
        r.top - q.bottom < Math.max(16, parseFloat(getComputedStyle(ownLab).fontSize)); })()) continue;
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

  // --- 44 px targets, on every screen (loop pass 4, IR-80: the check ran on touch screens only, so
  // the card viewer's 44 x 36 Copies stepper on a laptop passed)
  {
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
    // (a switch wider than its own line shows its parts one under another, each whole: pass-5 brief
    // P16 "where even its own line is too narrow, its parts are all in view: the choice is never
    // hidden"; seg-col, static/topbar.js. Its parts' words still may not wrap, measured below)
    const tops = new Set(parts.map(k => Math.round(k.getBoundingClientRect().top / 4)));
    if (tops.size > 1 && !sg.classList.contains('seg-col')) { add('seg-wrap', sg, parts.length + ' parts on ' + tops.size + ' lines'); continue; }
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

  // --- cut-short (C9, widened in loop pass 4, IR-53): a name ended in "…" whose whole text cannot
  // be read anywhere in its row: not on a second line, not elsewhere in the row. A hover title is
  // no reading on a touch screen, so it stands in only for a tag from 600 px (A2). Loop pass 4: the
  // check asked only whether the row had room, so Stacks' names cut to six letters in a full
  // column passed.
  // Owner's pass-4 answer Q3: names and reading text are never cut, on any screen and in any box
  // (the tags' and the tiles' two-line names' hover titles no longer stand in); only a select's
  // chosen value, a control's value, keeps its "…"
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
    // a select's value is one line with "…", its whole text in its title (A25, IR-76)
    if (titled && el.closest('.msel-btn, select')) continue;
    // the row: a table row, a list item, a tile, a link row, a panel
    const row = el.closest('li, tr, .row, .tile, .ui-card, .panel, a, .stack, section') || el.parentElement;
    const elsewhere = [...row.querySelectorAll('*')].some(o => o !== el && !o.contains(el) && !el.contains(o) && visible(o) &&
      !o.children.length && (o.textContent || '').trim().replace(/\s+/g, ' ') === full && o.scrollWidth <= o.clientWidth + 1);
    if (elsewhere) continue;
    const k = name(el).split(' "')[0];
    if (!seenE.has(k)) { seenE.add(k); add('cut-short', el, '"' + full.slice(0, 30) + '" cut to ' + Math.round(el.clientWidth) + 'px with its whole text shown nowhere in its row'); }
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
  // a declaration, so the checks above it (cut-short) can call it too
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

  // --- cut-placeholder (loop pass 5, P30; owner's pass-4 answer Q3 "reading text and names are
  // never cut"): an empty field's placeholder wider than the field's room for text, so it shows cut
  // ("Find a" for "Find a card", "Filter by set name or coc"), on a page or an in-chat card
  for (const f of document.querySelectorAll('input[placeholder], textarea.oneline[placeholder]')) {
    if (!visible(f) || f.value || !f.placeholder.trim()) continue;
    const cs = getComputedStyle(f), ps = getComputedStyle(f, '::placeholder');
    meas.style.font = ps.font || cs.font; meas.textContent = f.placeholder;
    const room = f.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const want = meas.getBoundingClientRect().width;
    if (want > room + 3) add('cut-placeholder', f, 'shows ' + Math.round(room) + ' of ' + Math.round(want) + 'px of "' + f.placeholder.slice(0, 40) + '"');
  }

  // --- btn-weight (loop pass 5, P27; UI-STANDARD Buttons "1rem (14 px), 700" for every button):
  // a worded button drawn lighter or smaller than the other worded buttons on the card or page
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

  // --- copy-beside (loop pass 5, P26; pass 4 A21 "Copy moves under its box when the box would be
  // squeezed", A15 "a button as tall as the field beside it"): Copy beside a value that wraps, or
  // shorter than the box beside it
  for (const cl of document.querySelectorAll('.copyline')) {
    const box = cl.querySelector(':scope > :is(.copyval, input, textarea)'), btn = cl.querySelector(':scope > .btn');
    if (!box || !btn || !visible(box) || !visible(btn)) continue;
    const a = box.getBoundingClientRect(), b = btn.getBoundingClientRect();
    if (Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) < 4) continue;  // Copy under the box
    if (box.matches('.copyval') && textLines(box) > 1) add('copy-beside', btn, 'Copy beside a value on ' + textLines(box) + ' lines');
    else if (Math.abs(a.height - b.height) > 2) add('copy-beside', btn, 'Copy ' + Math.round(b.height) + 'px tall beside a ' + Math.round(a.height) + 'px box');
  }

  // --- opens-scrolled (loop pass 5, P35; pass 4 A30 "card rows cut at an edge, opened scrolled
  // sideways"): a sideways scroller that opens scrolled away from its start
  for (const sc of document.querySelectorAll('body *')) {
    if (sc.scrollLeft < 1 || sc.scrollWidth <= sc.clientWidth + 1 || !visible(sc)) continue;
    if (!/(auto|scroll)/.test(getComputedStyle(sc).overflowX) || getComputedStyle(sc).direction === 'rtl') continue;
    // (a switch or tab row scrolled to show the part naming this page: static/topbar.js "The part
    // naming this page is scrolled into full view, and a faded edge shows that more parts lie that
    // way" (round 2, C16), as M3 scrollable tabs do)
    const cur = sc.querySelector('[aria-current=page], [aria-current=true], [aria-selected=true], [aria-pressed=true], .on');
    if (cur) { const q = cur.getBoundingClientRect(), r = sc.getBoundingClientRect(); if (q.left >= r.left - 1 && q.right <= r.right + 1) continue; }
    add('opens-scrolled', sc, 'opens ' + Math.round(sc.scrollLeft) + 'px scrolled sideways');
  }

  // --- strip-cut (loop pass 5, P35; pass 4 A39 / A4.2 "a cut edge has the standard fade"): a
  // sideways scroller with more beyond its edge and no fade there (a mask, or a gradient laid over
  // it), so the last card is cut flat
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

  // --- flat-tag (loop pass 5, P28; UI-STANDARD Chips "a tag is a pill with a fill"): a tag or pill
  // whose fill is the same colour as what it sits on, with no edge, so it reads as plain text (the
  // deck card's Maybeboard "Not in deck" on the category band)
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

  // --- clip-edge (loop pass 5, P36; pass 4 A34 "frames aligned"): a framed box clipped by a rounded
  // clip path, which cuts the outer half of its own edge's corners, so they do not join
  for (const b of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(b);
    if (!/^inset\(.*round/.test(cs.clipPath) || !(parseFloat(cs.borderTopWidth) > 0) || cs.borderTopStyle === 'none' || !visible(b)) continue;
    add('clip-edge', b, 'its edge is clipped by ' + cs.clipPath);
  }

  // --- label-gap (loop pass 5, P23; pass 4 A33 "a minimum 8 px gap"): a chart's axis labels closer
  // than 8 px to each other, or past its box's edge (the deck card's mana curve "01234567+")
  for (const cv of document.querySelectorAll('.curve')) {
    if (!visible(cv)) continue;
    const ls = [...cv.querySelectorAll(':scope > span > i')].filter(visible).map(i => { const rg = document.createRange(); rg.selectNodeContents(i); return rg.getBoundingClientRect(); });
    for (let i = 1; i < ls.length; i++) if (ls[i].left - ls[i - 1].right < 8 - 0.5) { add('label-gap', cv, 'labels ' + (i - 1) + ' and ' + i + ' ' + Math.round(ls[i].left - ls[i - 1].right) + 'px apart'); break; }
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
    // (a themed select's own box is its .msel-btn; the native select under it is hidden; a drawn
    // tick box's tick is its mark, not a leading icon: loop pass 4, Q13)
    const f = ic.parentElement && ic.parentElement.querySelector(':scope > .msel-btn, :scope > select:not(.msel-native), :scope > input:not([type=hidden]):not([type=checkbox]):not([type=radio])');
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
  // (loop pass 5, P5 and P18, check 11: every button with words, in the page and in its sheets and
  // boxes, measured against the column it sits in, not its own row: "A button whose words do not
  // fit on one line moves to its own line at full width before its words wrap", pass-4 A14. The
  // check reached only .btn buttons in main outside cards, so the settings forms' Save, the
  // package sheet and the install pages' downloads passed)
  for (const b of document.querySelectorAll(':is(a.btn, a.btn-plain, a.btn-primary, button, [role=button])')) {
    if (!visible(b) || b.closest('.ui-table, .tile, .c, .menu, .ctxmenu, .tabbar, header.topbar, .msel, nav')) continue;
    // (a card drawn as its stand-in face holds its name and its type line, two lines by design:
    // Goldfish's cards with no picture; a picture, owner's Q10 B)
    if (b.querySelector(':scope > .ph')) continue;
    // (a row or a name drawn as a button is reading text: it wraps like text)
    if (!/[\p{L}]{2}/u.test(b.textContent) || b.matches('.msel-btn, .kebab, .x, .close, summary, li, .cardlink, .bn-open, .nmb, .ui-row, .yrow')) continue;
    if (textLines(b) < 2) continue;
    // its own width on one line: max-content, not grown by its row (loop pass 2, Q6.1: a button
    // in a flex row grew to the row's width when measured, so "Copy as Markdown" on two lines at
    // 360 px measured as needing the whole row and passed)
    const keep = [b, ...b.children].map(e => e.getAttribute('style'));
    for (const e of [b, ...b.children]) e.style.setProperty('white-space', 'nowrap', 'important');
    Object.assign(b.style, {maxWidth: 'none', width: 'max-content', minWidth: '0', flex: 'none'});
    const need = Math.ceil(b.getBoundingClientRect().width);
    [b, ...b.children].forEach((e, i) => { if (keep[i] === null) e.removeAttribute('style'); else e.setAttribute('style', keep[i]); });
    // (its row: the box it sits in, where a button that does not fit beside the rest takes a line of
    // its own at the row's width)
    let par = b.parentElement;
    while (par && /^(inline|contents)/.test(getComputedStyle(par).display)) par = par.parentElement;
    const pcs = getComputedStyle(par);
    const room = par.clientWidth - parseFloat(pcs.paddingLeft) - parseFloat(pcs.paddingRight);
    if (need + 1 < room) add('two-line-btn', b, 'words on two lines though it fits its column whole (' + need + ' <= ' + Math.round(room) + ' px)');
  }

  // --- lone-tile (P6.2, IR-42): a row of tiles ending in one tile stretched under three or more
  for (const r of main.querySelectorAll('.ui-widgets, .panel.stats .tiles')) {
    const ks = [...r.children].filter(visible);
    if (ks.length < 3 || tiled(r, ks)) continue;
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
    // (the page's groups decide together since loop pass 5, P37 "one look per page": a row is held
    // to fit only where every row of the page with a value fits)
    const mates = [...rowFit.keys()];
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
      // (facts side by side, their dots drawn, run together in innerText: "NormalNear MintEnglish",
      // so a word is looked for anywhere in the row's text)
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
  // ---- the 0.7.48 loop pass 4 classes (tests/issue_rules.py IR-52 to IR-96) ----
  const ems = (el) => parseFloat(getComputedStyle(el).fontSize);
  // the box an element's text lays out in: its nearest block ancestor's content width
  // (a flex or grid item's line is its row's: a title squeezed by a pill beside it has the room the
  // row would give it, loop pass 4: "Sampl / e" in the deck card's head beside its count pill)
  const lineBox = (el) => {
    let b = el;
    while (b && b !== document.body && /^(inline|contents)/.test(getComputedStyle(b).display)) b = b.parentElement;
    // the sides of each box between the text's own block and the row it may widen to: a tag pill's
    // padding is room the text never has (loop pass 5: "synergies" in a 131 px row of 103 px pills)
    let inner = 0;
    // (... and a small mark beside the text in its own box, a tag pill's colour dot or an icon:
    // room the text never has either; loop pass 5)
    if (b && b !== el) for (const c of b.children) {
      if (c.contains(el) || !c.getClientRects().length) continue;
      const w = c.getBoundingClientRect().width;
      if (w > 0 && w < 48) inner += w + (parseFloat(getComputedStyle(b).columnGap) || 0) + parseFloat(getComputedStyle(c).marginLeft || 0) + parseFloat(getComputedStyle(c).marginRight || 0);
    }
    // (loop pass 5, P19/P25: a column of words inside a row (a deck tile's name, format and date
    // beside its ⋮) may widen to the row too: climbed through, its sides counted)
    const rowish = (p) => /(flex|grid)/.test(getComputedStyle(p).display) && (!getComputedStyle(p).flexDirection.startsWith('column') ||
      (p.parentElement && p.parentElement !== document.body && /flex/.test(getComputedStyle(p.parentElement).display) &&
       !getComputedStyle(p.parentElement).flexDirection.startsWith('column') && p.parentElement.children.length > 1));
    while (b && b.parentElement && b.parentElement !== document.body && rowish(b.parentElement)) {
      // a table's cell is its line: the table view's rows keep their columns (loop pass 5, P34)
      if (b.parentElement.matches('.deckview.table ul.rows > .row')) break;
      // ... and Collection's List laid out as its table (three columns or more: the card's cell,
      // the counts, the price): its card cell is the line (loop pass 5)
      if (b.parentElement.matches('ul.colllist > .tr.row') && getComputedStyle(b.parentElement).gridTemplateColumns.split(' ').length >= 3) break;
      const q = getComputedStyle(b);
      inner += parseFloat(q.paddingLeft) + parseFloat(q.paddingRight) + parseFloat(q.borderLeftWidth) + parseFloat(q.borderRightWidth);
      b = b.parentElement;
    }
    const cs = getComputedStyle(b), r = b.getBoundingClientRect();
    // a card's picture beside the name is the row's own column, not room the name could take
    // (loop pass 4: a Binder row's 2.6rem picture)
    const er = el.getBoundingClientRect();
    const pics = b === el ? 0 : [...b.querySelectorAll('img, .pic, picture')].filter(k => !k.contains(el) && !el.contains(k) &&
        k.getClientRects().length && !(k.parentElement && k.parentElement.closest('img, .pic, picture')) && (() => {
          const q = k.getBoundingClientRect(); return Math.min(q.bottom, er.bottom) - Math.max(q.top, er.top) > 4; })())
      .reduce((t, k) => t + k.getBoundingClientRect().width + (parseFloat(getComputedStyle(k.parentElement).columnGap) || 0), 0);
    return r.width - pics - inner - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth);
  };
  // more lies beyond a scroller's edge: a mask or a gradient drawn over its end
  const faded = (b) => { for (let a = b; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if ((cs.maskImage && cs.maskImage !== 'none') || (cs.webkitMaskImage && cs.webkitMaskImage !== 'none')) return true;
      for (const p of ['::after', '::before']) { const ps = getComputedStyle(a, p); if (ps.content !== 'none' && /gradient/.test(ps.backgroundImage)) return true; }
      if (a.matches('[role=dialog], dialog, .sheet, .spanel, .mtgbox')) break; }
    return false; };
  // a run's width drawn on one line, in its own element's font
  const runWidth = (el, s) => { meas.style.font = getComputedStyle(el).font; meas.style.letterSpacing = getComputedStyle(el).letterSpacing;
    meas.textContent = s; return meas.getBoundingClientRect().width; };

  // --- mid-word widened (A1, IR-52): any run of letters or digits, of any length, in pre and code
  // too, drawn across two lines although it fits whole on one line of its box (a run longer than
  // its line may break where nothing else fits: UI-STANDARD, A1.1); and a heading broken at a
  // hyphen of a word that fits on its line. Loop pass 4: the check saw only words of 4 to 12
  // letters outside pre and code, so URLs, identifiers, "Sampl / e" in the cards' 3-letter breaks
  // and "before- / upgrade" passed.
  // the hostile test name (tests/page_checks.py HOSTILE; FINDINGS artefact 3) may break
  const ALLOW = new Set(['Superlongunbrokendecknamewithoutanyspaceatall']);
  // ... and the seed's other unbroken test names, whole or as the part a page shows
  const HOSTILE = /^(Superlongunbrokendeckname|Rampandlandfallsynergiesunbroken|Thisisanotherveryvery)/;
  const seenM = new Set();
  // a label names what is beside it as a heading names its section: "Newest before- / upgrade copy"
  // (the admin row's label) breaks at its hyphen as a heading would
  const HEAD = 'h1, h2, h3, h4, [role=heading], .ui-group, legend, summary, dt, th, label, .lab, .ui-row > :first-child';
  const TECH = 'pre, code, kbd, samp, .copyline, .copyrow, textarea';
  const runs = (t, el, shownAs) => {
    // (a paragraph under a row's label is its help, prose that breaks at a hyphen as text may)
    const head = el.closest(HEAD) && !el.closest('p');
    const tech = !!el.closest(TECH) || shownAs.matches('textarea');
    // a date, a time or a number in parts ("2023-08-04", "1.5", "12:30") is one run outside a
    // technical value (loop pass 4: "2023-08- / 04" on the printings card); a heading's or a label's
    // hyphenated word is one run too
    // loop pass 5, P4: the whole token between spaces is the run, in a technical value and in text
    // alike ("claude.ai", "MTG_WATCHLISTS_ENABLED", "mtg-gateway", "Deep-Fiend,"): it breaks
    // only where it is longer than its whole line (UI-STANDARD Text; owner's pass-4 answer Q4). The
    // pass-4 brief's A1.2 "break at / _ . :" was a reviewer's error (pass-5 brief, P4)
    void head;
    const re = /[^\s\u00a0]+/gu;
    let m;
    while ((m = re.exec(t.nodeValue))) {
      if (m[0].length < 2 || ALLOW.has(m[0]) || HOSTILE.test(m[0])) continue;
      // a run inside tag-like text ("<b>not markup</b>", the seed's escaping test) is not a word
      // a reader meets: the browser breaks "markup</b>" as one piece with its brackets
      if (/[<>]/.test(t.nodeValue.slice(Math.max(0, m.index - 3), m.index + m[0].length + 1))) continue;
      const rg = document.createRange();
      rg.setStart(t, m.index); rg.setEnd(t, m.index + m[0].length);
      const rects = [...rg.getClientRects()].filter(x => x.width > 0);
      if (!(rects.length > 1 && Math.abs(rects[0].top - rects[rects.length - 1].top) > 2)) continue;
      const lb = lineBox(el);
      // a run wider than its whole line has to break somewhere (A1.1), except in a technical value:
      // a code block, a copy row or a read-only box keeps an identifier whole and scrolls (A1.2)
      // (its width as drawn, the pieces summed, where that is wider than a copy measured apart: a
      // name 1 px wider than its tile drew 133 px against the copy's 132)
      if (Math.max(runWidth(el, m[0]), rects.reduce((w, q) => w + q.width, 0)) > lb + .5) continue;
      // ... and a hyphenated word within 1.5 px of its line breaks at its hyphen, the one place it
      // may (Q4): measured apart it fits by a fraction, drawn whole it does not ("Maro-Sorcerer"
      // 114 px apart, 115 px drawn whole in a 114 px picture box at 150%; loop pass 5)
      if (m[0].includes('-') && Math.max(runWidth(el, m[0]), rects.reduce((w, q) => w + q.width, 0)) > lb - 1.5) continue;
      // ... and a run that already starts a line holding the whole of that width broke because it is
      // longer, by less than the half pixel allowed above (loop pass 4: a 300.3 px card name in
      // its 300 px row at 125 % text, drawn 293 + 7)
      const er = el.getBoundingClientRect();
      if (er.width >= lb - 1 && rects[0].left - er.left < 1) continue;
      // one finding a box (the skill box broke forty of its words)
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
    // the tests' hostile names (markup shown as text, tests/page_checks.py HOSTILE: artefact 3)
    if (/onerror=|Superlongunbrokendecknamewithoutanyspaceatall/.test(t.nodeValue)) continue;
    runs(t, el, el);
  }
  // a text box's words are not in the page's text: drawn again in a copy laid over it, with its
  // own width, font and wrapping (loop pass 4: the skill box and the Connector URL box split
  // "47361" and "signed-in" and no check saw them)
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

  // --- lone-word (owner's pass-4 answer Q5, IR-97): no word alone on the last line of a run of
  // text (a sentence, a hint, a heading, a label): "cards" under the Probability sentence, "box.",
  // "(2)" of "Core (2)". Not counted: a box whose lines all hold one word (a column too narrow for
  // two), a last word that the line above's last word could not join on one line,
  // technical values, switches and chip rows.
  {
    // (loop pass 5, P5 and P18: a button's words too: "Save watchlists and / prices", "Review the /
    // cards" passed)
    const LONE = 'p, li, dd, dt, figcaption, blockquote, .ui-sub, .hint, h1, h2, h3, h4, label, summary, td, th, legend, button, a.btn, .ui-cap';
    const seenL = new Set();
    for (const el of document.querySelectorAll(LONE)) {
      if (!visible(el) || el.closest('pre, code, textarea, .sr-only, .ui-chips, .hubseg, .ui-seg, .copyline, .copyrow')) continue;
      // its own words only: one holding a block of its own is measured at that block
      if ([...el.children].some(c => /^(block|flex|grid|table|list-item|flow-root)$/.test(getComputedStyle(c).display) && visible(c))) continue;
      const words = [];
      const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      // a word split over text nodes with no space between ("Planeswalker_<wbr>Archivist_", a link
      // and its glued period) is one word: its pieces are joined, and it counts as drawn across lines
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
      // (a card head's title with its count or state pill after its last word on that line: the word
      // is not alone there; loop pass 5, P31)
      const nx = el.nextElementSibling;
      if (nx && el.matches('body > .card > .head > h1') && visible(nx) && Math.min(nx.getBoundingClientRect().bottom, last.r.bottom) - Math.max(nx.getBoundingClientRect().top, last.r.top) > 2) continue;
      // a word wider than its line, drawn across lines at its hyphen, has a line of its own anyway
      if (last.n > 1) continue;
      if (HOSTILE.test(last.s) || ALLOW.has(last.s) || /onerror=/.test(last.s)) continue;
      // nothing can join it: the line above's last word and it are wider together than the line
      // (the text's own box: a title squeezed beside its actions has only its own width; text
      // laid out beside a flex or grid box's other items has the width its widest line takes)
      const ecs = getComputedStyle(el), above = lines[lines.length - 2];
      const lb = /flex|grid/.test(ecs.display)
        ? Math.max(...lines.map(l => l[l.length - 1].r.right - l[0].first.left))
        : el.getBoundingClientRect().width - parseFloat(ecs.paddingLeft) - parseFloat(ecs.paddingRight);
      if (above[above.length - 1].r.width + ems(el) * .3 + last.r.width > lb) continue;
      const k = name(el) + last.s;
      if (seenL.has(k)) continue;
      seenL.add(k);
      add('lone-word', el, '"' + last.s + '" alone on the last of ' + lines.length + ' lines');
    }
  }

  // --- cap-in-text (owner's pass-4 answer Q6, IR-98): a grey capsule inside a sentence. A link in
  // running text is plain underlined text (ui.text_link); capsules are for rows of actions only.
  {
    const ROWS = 'nav, .crumbs, .ui-caps, .ways, .tr, .row, .hrow, table, .list-head, .ui-actions, .acts, .ui-dots, .menu, .ctxmenu, [role=dialog] .acts';
    const BLOCK = 'p, li, dd, .ui-sub, .ui-hint, .ui-note, .hint, figcaption, blockquote, .muted, .small';
    for (const c of document.querySelectorAll('.ui-cap:not(.ui-back)')) {
      if (!visible(c) || c.closest(ROWS)) continue;
      const blk = c.parentElement && c.parentElement.closest(BLOCK);
      if (!blk) continue;
      // the block's words outside its capsules, buttons and icons
      let words = '';
      const tw = document.createTreeWalker(blk, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode())
        if (!t.parentElement.closest('.ui-cap, .btn, button, svg, .sr-only')) words += t.nodeValue;
      if (/[\p{L}\p{N}]/u.test(words)) add('cap-in-text', c, 'a capsule inside a sentence: "' + words.trim().slice(0, 40) + '"');
    }
    // ... and a plain link drawn on a fill of its own or of the code inside it (loop pass 5, P42:
    // Guided setup's install.md address on a grey code capsule inside its sentence)
    const filled = (e) => { const b = getComputedStyle(e).backgroundColor; return b && b !== 'transparent' && !/rgba\([^)]*,\s*0\)$/.test(b); };
    for (const a of document.querySelectorAll('a:not(.ui-cap):not(.btn):not([class*=btn])')) {
      if (!visible(a) || a.closest(ROWS) || a.closest('pre, button')) continue;
      // a link that is an item of a flex or grid row (an in-chat card's Review beside Apply and
      // Reject) sits in a row of actions, not in a sentence (owner's Q6: "capsules only in rows")
      if (/(flex|grid)$/.test(getComputedStyle(a.parentElement).display)) continue;
      const blk = a.parentElement && a.parentElement.closest(BLOCK);
      if (!blk) continue;
      const fill = [a, ...a.querySelectorAll('code, kbd, span')].find(filled);
      if (!fill) continue;
      let words = '';
      const tw = document.createTreeWalker(blk, NodeFilter.SHOW_TEXT);
      for (let t = tw.nextNode(); t; t = tw.nextNode()) if (!a.contains(t) && !t.parentElement.closest('.btn, button, svg, .sr-only')) words += t.nodeValue;
      if (/[\p{L}\p{N}]/u.test(words)) add('cap-in-text', a, 'a link on a fill inside a sentence: "' + a.textContent.trim().slice(0, 40) + '"');
    }
  }

  // --- save-left (owner's pass-4 answer Q14, IR-99): a full-page form's Save sits at the right end
  // of its row (Material); in the Android app at the top right of its form. A dialog's buttons sit
  // at its bottom right from 600 px.
  for (const b of main.querySelectorAll('button[type=submit], button:not([type])')) {
    // (a form's own submit too: "Post comment" at the comment box's left, loop pass 5, P29/P32)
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

  // (and an in-chat card's buttons, loop pass 5, P29, the owner's Q14: a row of buttons ends at its box's
  // right with the main one last; under 600 px they may share the row edge to edge, the main one on
  // the right; one button is never stretched across a wide card)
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

  // --- ctl-contrast (owner's pass-4 answer Q13, IR-100, WCAG 2.2 1.4.11): a control's edge or
  // fill against what is around it, and a switch's state (its thumb on its track, or the track on
  // the page), at 3:1; disabled controls are exempt
  {
    const seenK = new Set();
    const blend = (c, bg) => c.length > 3 ? [0, 1, 2].map(k => c[k] * c[3] + bg[k] * (1 - c[3])) : c.slice(0, 3);
    const flag = (el, msg) => { const k = name(el).split(' "')[0];
      if (!seenK.has(k)) { seenK.add(k); add('ctl-contrast', el, msg); } };
    for (const el of document.querySelectorAll('input[type=checkbox], input[type=radio]')) {
      if (el.disabled || el.closest('.switch') || !visible(el)) continue;
      const cs = getComputedStyle(el);
      if (parseFloat(cs.opacity) < .05) continue;  // a hidden input drawn by its label (a chip)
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
    // a switch's chosen part against its track: its fill, its ring (an inset box-shadow) or its edge
    // (loop pass 5, P17: the S / M / L and Budget pill 1.7:1 light, 1.9:1 dark; this check missed it)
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
  }

  // --- no-grow (A10, A13, A15, IR-61/64/66): at larger text an icon, a select's chevron, a
  // checkbox, an avatar, a badge, and a button or a chip whose box is fixed in px grow with it
  // (UI-STANDARD Icons: max(Npx, N/14 em)). GROW_MARK measured each at 100% before the text grew.
  if (opts.text >= 1.5) {
    const need = 1 + (opts.text - 1) * 0.3;  // 1.3 at 200%: a max(Npx, N/14em) icon doubles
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

  // a count badge drawn after the 100% measure (the tab bar's proposals count comes with a fetch)
  // is measured by itself: one scaled back to a fixed size while its text grew (loop pass 5, A13)
  if (opts.text >= 1.5) {
    for (const el of document.querySelectorAll('.tabbar .nb, .tabbar .n, header.topbar .n, header.topbar .nb')) {
      // (the count is aria-hidden, its words read by the tab's name: drawn all the same)
      const cq = el.getBoundingClientRect();
      if (getComputedStyle(el).display === 'none' || !(cq.width > 0) || el.hasAttribute('data-g0')) continue;
      const tf = getComputedStyle(el).transform, m = /matrix\(([^,]+),/.exec(tf);
      if (m && parseFloat(m[1]) < 0.95) add('no-grow', el, 'a count scaled to ' + Math.round(parseFloat(m[1]) * 100) + '% of its size at ' + Math.round(opts.text * 100) + '% text');
    }
  }

  // --- lost-action (A5, IR-56): a list row that has a main action at 100% text keeps one (the
  // 44 px chevron on a phone, the named button where it fits); a row whose markup holds its Open,
  // Details or Review but shows neither it nor a chevron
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

  // --- word-column (loop pass 5, P20/P25; pass 4 A6 "A text column squeezed to a word or two a
  // line by neighbours that keep their width"): words two or fewer a line over three lines or
  // more, beside a box on their line (a chevron and a ⋮, a picture, a value), up to four boxes up
  {
    const seenW = new Set();
    // (an in-chat card has no main: its root is .card; loop pass 5, P25 deck card rows)
    for (const k of document.querySelectorAll('main *, [role=dialog] *, .mtgbox *, body > .card *')) {
      if (!visible(k) || k.closest('button, .btn, select, .menu, .ctxmenu, svg, .tabbar, header.topbar, .sr-only')) continue;
      const own = [...k.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').trim();
      if (own.length < 12) continue;
      if (/Superlongunbrokendeckname|Thisisanotherveryvery|Rampandlandfallsynergiesunbroken|Asmoranomardicadaistinaculdacar|x{30,}/.test(k.textContent)) continue;
      // (the seed's script-injection names hold a token wider than a phone's column at 200%,
      // "onerror=alert(1)>": the same exemption as lone-word's HOSTILE names)
      if (/onerror=/.test(k.textContent) && k.matches('.name')) continue;
      // (a name over its line of detail is two runs of words, each measured on its own: Binder's
      // "Price alerts" over "Past their alert price now")
      if ([...k.children].some(c => /^(block|flex|grid|list-item|table)/.test(getComputedStyle(c).display) && c.textContent.trim())) continue;
      const words = k.textContent.trim().split(/\s+/).length, lines = textLines(k);
      if (lines < 3 || words / lines > 2) continue;
      // (one word longer than its line breaks where it must: UI-STANDARD Text "a word breaks inside
      // itself only when it is longer than its whole line"; mid-word measures that break)
      if (words === 1) continue;
      // a box beside it on one of its lines, in the row it sits in (up to three boxes up)
      const kr = k.getBoundingClientRect();
      let a = k, hit = null, rowW = 0;
      for (let up = 0; up < 4 && a.parentElement; up++, a = a.parentElement) {
        const P = a.parentElement;
        // (a neighbouring tile of a grid of tiles keeps the width the grid gives every tile, not one
        // the text gives way to: at 200% a tile keeps its picture's size and only its words grow,
        // owner's pass-4 answer Q10 B; loop pass 5, P20)
        // (... nor is a tile of a strip of tiles that scrolls sideways, Home's decks or a Scroll
        // view row: tiles that hold a card's or a deck's picture)
        const pcs0 = getComputedStyle(P);
        // (Home's strip: each .rd is a deck's cover, its art a background)
        const PIC = 'img, .pic, .thumb, .cover, .art, .ph, .home .recent > .rd';
        if ((pcs0.display.includes('grid') || /(auto|scroll)/.test(pcs0.overflowX)) && [...P.children].every(o => o.tagName === a.tagName && (o.matches(PIC) || o.querySelector(PIC)))) continue;
        const h = [...P.children].find(o => o !== a && (o instanceof SVGElement ? o.getClientRects().length > 0 : visible(o)) && !/(absolute|fixed)/.test(getComputedStyle(o).position) && (() => {
          const q = o.getBoundingClientRect();
          return q.width > 8 && Math.min(q.bottom, kr.bottom) - Math.max(q.top, kr.top) > 8 && (q.right <= kr.left + 1 || q.left >= kr.right - 1); })());
        // (the widest row with a box beside it on the line: the ⋮ beside a chevron's row)
        if (h) { hit = h; const pcs = getComputedStyle(P); rowW = Math.max(rowW, P.getBoundingClientRect().width - parseFloat(pcs.paddingLeft) - parseFloat(pcs.paddingRight)); }
      }
      if (!hit) continue;
      // squeezed: given its row's whole width, its words would take a line fewer at least (an icon
      // beside a label of long words takes too little to count)
      if (Math.ceil(lines * kr.width / rowW - 0.05) >= lines) continue;
      const key = name(k).split(' "')[0] + kr.width.toFixed(0);
      if (seenW.has(key)) continue;
      seenW.add(key);
      add('word-column', k, words + ' words on ' + lines + ' lines in ' + Math.round(kr.width) + 'px beside ' + name(hit).slice(0, 40));
    }
  }

  // --- squeezed-text (A6, IR-57): a column of words under 8em of its text at 100% (so three or
  // more lines) while the line of boxes it sits on leaves 8em empty: measured on the nearest flex or
  // grid row up from the words (admin_activity's event title sat in a 121 px box beside 200 px of
  // nothing, two levels up)
  const seenQ = new Set();
  for (const k of main.querySelectorAll('*')) {
    if (!visible(k) || k.closest('button, a.btn, .btn, select, label.btn, .menu, .ctxmenu, svg')) continue;
    if (![...k.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 3)) continue;
    const em = ems(k) / opts.text, kr = k.getBoundingClientRect();
    if (kr.width >= 8 * em || textLines(k) < 3) continue;
    // (a name clamped to two lines with its whole text in its title shows two, not the six it holds: A2.1)
    if (k.closest('[title]') && getComputedStyle(k).webkitLineClamp !== 'none') continue;
    // (the seed's unbroken test names are longer than any column: they break wherever they sit)
    if (/Superlongunbrokendeckname|Thisisanotherveryvery|Rampandlandfallsynergiesunbroken/.test(k.textContent)) continue;
    let a = k;
    for (let up = 0; up < 5 && a.parentElement && a !== main; up++, a = a.parentElement) {
      const P = a.parentElement, cs = getComputedStyle(P);
      if (!/(flex|grid)/.test(cs.display) || (cs.display.includes('flex') && cs.flexDirection.startsWith('column'))) continue;
      // (a card tile keeps its size in the cards' grid or scrolling row, as a deck tile does
      // (squeezed, above): the room beside a stack's one card is not room its name could take; loop
      // pass 4, a commander's name beside its cost at 125 % text in Grid and Scroll)
      if (a.matches('.c, .deck')) break;
      const ar = a.getBoundingClientRect();
      // (a box placed absolutely sits in the row's padding, not on its line)
      const line = [...P.children].filter(o => visible(o) && !/(absolute|fixed)/.test(getComputedStyle(o).position) && (() => { const q = o.getBoundingClientRect();
        return Math.min(q.bottom, ar.bottom) - Math.max(q.top, ar.top) > 4; })());
      const pr = P.getBoundingClientRect();
      const inner = pr.width - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      // what each box on the line needs: its own words' width (a box stretched by its track
      // counts at its words), never more than it takes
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

  // --- chart-cut (A3, IR-54): a chart's bar, value or label outside the box that shows it, with no
  // way to scroll to it. ``clipped`` looked only at a box's bottom edge and the overflow sweep only
  // at the page's own width, so a chart cut at its right edge inside an overflow-hidden panel passed
  for (const ch of document.querySelectorAll('.curve, #curve, .chart, [class*=chart], .bars, .colors, #colors, .colours, svg.ch, .rv-chart, .mc, .histo')) {
    if (!visible(ch) || ch.parentElement.closest('.curve, #curve, .chart, [class*=chart], .bars, .colours')) continue;
    let clip = null;
    for (let a = ch; a && a !== document.documentElement; a = a.parentElement) {
      const ox = getComputedStyle(a).overflowX;
      if (/(hidden|clip|auto|scroll)/.test(ox)) { clip = a; break; }
    }
    const edge = clip ? (() => { const q = clip.getBoundingClientRect(); return {l: q.left + clip.clientLeft, r: q.left + clip.clientLeft + clip.clientWidth, scroll: /(auto|scroll)/.test(getComputedStyle(clip).overflowX) && clip.scrollWidth > clip.clientWidth + 1}; })()
      : {l: 0, r: vw, scroll: false};
    // a scroller whose end is faded shows that more lies beyond; one cut flat hides its last bars
    // (loop pass 4: the phone's curve scrolled, its 7+ bar out of sight with nothing to say so)
    if (edge.scroll && faded(clip)) continue;
    if (edge.scroll) { add('chart-cut', ch, 'the chart scrolls sideways, ' + (clip.scrollWidth - clip.clientWidth) + 'px of it out of sight with no fade at the edge'); continue; }
    // a part inside a row of the chart's own that scrolls with a faded end is in reach (loop pass 4:
    // the Colors filter's chips are one scrolling row by A18, not a chart cut at its edge)
    const inScroller = (e) => { for (let a = e.parentElement; a && a !== ch; a = a.parentElement) {
      if (/(auto|scroll)/.test(getComputedStyle(a).overflowX) && a.scrollWidth > a.clientWidth + 1 && faded(a)) return true; }
      return false; };
    const out = [...ch.querySelectorAll('*')].find(e => { if (!(e instanceof SVGElement) && !visible(e)) return false;
      if (inScroller(e)) return false;
      const q = e.getBoundingClientRect(); return q.width > 0 && q.height > 0 && (q.right > edge.r + 1 || q.left < edge.l - 1); })
      || [...ch.querySelectorAll('*')].find(e => !(e instanceof SVGElement) && visible(e) && e.scrollWidth > e.clientWidth + 1 && /(hidden|clip)/.test(getComputedStyle(e).overflowX) && (e.innerText || '').trim());
    if (out) add('chart-cut', ch, 'a part of the chart (' + name(out).slice(0, 40) + ') is cut at its box\'s edge');
    // a bar drawn too narrow to read (a 1-3 px sliver)
    const bars = [...ch.querySelectorAll('.bar, .b, rect, [class*=bar]')].filter(e => { const q = e.getBoundingClientRect(); return q.height > 4 && q.width > 0; });
    const thin = bars.find(e => e.getBoundingClientRect().width < 4 && bars.some(o => o.getBoundingClientRect().width >= 8));
    if (thin) add('chart-cut', ch, 'a bar squeezed to ' + Math.round(thin.getBoundingClientRect().width) + 'px');
    // a row's bar track squeezed by its words (the stats card's Colors rows at 200%: 1-2 px)
    const track = [...ch.querySelectorAll('.track')].find(e => { const q = e.getBoundingClientRect(); return q.height > 0 && q.width < 3 * ems(ch) / opts.text; });
    if (track) add('chart-cut', track, 'a bar track squeezed to ' + Math.round(track.getBoundingClientRect().width) + 'px');
  }

  // --- sheet-body (A4, IR-55): a dialog's or sheet's scrolling body shorter than one field and its
  // label, or a field cut by the body's edge where no fade shows that more lies beyond
  for (const dlg of document.querySelectorAll('[role=dialog], dialog[open], .sheet, .spanel.open, .mtgbox')) {
    if (!visible(dlg)) continue;
    for (const b of [dlg, ...dlg.querySelectorAll('*')]) {
      const cs = getComputedStyle(b);
      if (!/(auto|scroll)/.test(cs.overflowY) || b.scrollHeight <= b.clientHeight + 2 || !visible(b)) continue;
      // a text box scrolling its own words is a field, not the sheet's body (loop pass 4: Export's)
      if (b.matches('textarea, pre')) continue;
      const f = b.querySelector('input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea, .msel-btn');
      const lab = f && (f.labels && f.labels[0]);
      const need = f ? f.getBoundingClientRect().height + (lab ? lab.getBoundingClientRect().height : 0) : 2 * parseFloat(cs.lineHeight || 20);
      if (b.clientHeight < need) { add('sheet-body', b, 'its body shows ' + b.clientHeight + 'px, less than one field and its label (' + Math.round(need) + 'px)'); break; }
      // the pinned title and footer together over a third of the window while the body scrolls
      // between them (A4.1, the pass-2 Q5 rule for pinned parts)
      // (measured in the drawn box: a layer over the whole window, the card viewer's dimmed ground,
      // is not part of the box; its padding was counted as pinned)
      let pane = dlg;
      const dr = dlg.getBoundingClientRect();
      if (dr.height >= innerHeight - 1 && dr.width >= vw - 1) for (let a = b; a && a !== dlg; a = a.parentElement) pane = a;
      const pinnedH = Math.min(pane.getBoundingClientRect().height, innerHeight) - b.clientHeight;
      if (b !== dlg && pinnedH > innerHeight / 3 + 1) { add('sheet-body', b, 'the pinned title and footer take ' + Math.round(pinnedH) + 'px of a ' + innerHeight + 'px window, leaving the body ' + b.clientHeight + 'px'); break; }
      const bot = b.getBoundingClientRect().top + b.clientTop + b.clientHeight;
      const cut = [...b.querySelectorAll('input:not([type=hidden]), select, textarea, .msel-btn, label, button')].find(e => { if (!visible(e)) return false;
        const q = e.getBoundingClientRect(); return q.top < bot - 2 && q.bottom > bot + 2; });
      if (cut && !faded(b)) { add('sheet-body', cut, 'cut by its sheet body\'s bottom edge with no fade'); break; }
    }
  }

  // --- rail-pill (A9, IR-60): the rail's active pill holds its item's icon, and its label sits
  // wholly under the pill or inside it, never across its edge; the items keep a gap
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

  // --- nav-label (A9, A10, IR-60/61; brief: labels stay, "shortened or two lines if needed,
  // never dropped"; the rail "always holds its item's icon and label"): every place in the bottom
  // bar and the rail shows its name at every text size, on every screen
  const navb = document.querySelector('.tabbar');
  if (navb && visible(navb)) {
    const tabs = [...navb.querySelectorAll(':scope > a, :scope > details.more > summary')].filter(visible);
    const gone = tabs.filter(t => { const l = t.querySelector('.lbl'); if (!l) return true;
      const q = l.getBoundingClientRect(); return q.width <= 1 || q.height <= 1 || getComputedStyle(l).clip !== 'auto' || getComputedStyle(l).visibility === 'hidden'; });
    if (gone.length) add('nav-label', navb, gone.length + ' of ' + tabs.length + ' places show no name (' + (getComputedStyle(navb).flexDirection === 'column' ? 'rail' : 'bottom bar') + ')');
  }

  // --- nav-even (the owner, 12-23: the bottom menu shows "Assistant" in full and its icons sit at equal
  // distances at every width and text size; no label cut, wrapped or overlapping): the distances
  // between the bottom bar's icon centres differ by more than 2 px, or a label is wider than its
  // tab, on two lines, or over its neighbour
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

  // --- short-word (the owner's approved short words, 12-23): a label showing short text that is
  // not an approved pair for this page, or shows it where its full text holds one line, or whose
  // full text is not its accessible name; a field hint shortened outside the approved pair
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
    for (const fld of document.querySelectorAll('input[data-full-ph]')) {
      const whole = fld.getAttribute('data-full-ph');
      if (fld.placeholder === whole) continue;
      if (!PH_OK.some(([a, b]) => a === whole && b === fld.placeholder)) { add('short-word', fld, 'hint "' + fld.placeholder + '" for "' + whole + '" is not an approved pair'); continue; }
      const cs = getComputedStyle(fld), ps = getComputedStyle(fld, '::placeholder');
      meas.style.font = ps.font || cs.font; meas.textContent = whole;
      const room = fld.getBoundingClientRect().width - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
      if (meas.getBoundingClientRect().width <= room) add('short-word', fld, 'hint "' + fld.placeholder + '" shows where "' + whole + '" fits');
    }
  }

  // --- bar-overflow (A33, A13, IR-84/64): a piece of the top bar (the logo, the search box, the
  // bell, the avatar) drawn past the bar's own top or bottom edge, cut by the window or hanging
  // below the bar
  const tbar = document.querySelector('header.topbar');
  if (tbar && visible(tbar)) {
    const b = tbar.getBoundingClientRect(), seenB = new Set();
    for (const e of tbar.querySelectorAll('a, button, input, img, svg, summary, .avatar, [class*=avatar], .brand')) {
      if (!visible(e) || (e instanceof SVGElement && e.parentElement && e.parentElement.closest('svg'))) continue;
      if (e.closest('.menu, .ctxmenu, .suggest, [role=listbox]')) continue;  // a drop-down hangs from the bar by design
      const q = e.getBoundingClientRect();
      if (q.width < 4 || q.height < 4) continue;
      const over = Math.max(b.top - q.top, q.bottom - b.bottom);
      if (over <= 1) continue;
      const k = e.tagName + '.' + String(e.className.baseVal ?? e.className).split(' ')[0];
      if (seenB.has(k)) continue;
      seenB.add(k);
      add('bar-overflow', e, Math.round(over) + 'px past the top bar\'s edge (bar ' + Math.round(b.height) + 'px tall, it ' + Math.round(q.height) + 'px)');
    }
  }

  // --- pic-grow (Q10 B, IR-58: "at 200% card pictures keep their size, only the text grows"): a
  // card picture wider at the larger text than at 100% (GROW_MARK measured it as data-p0)
  if (opts.text > 1) {
    const seenP = new Set();
    for (const el of document.querySelectorAll('[data-p0]')) {
      if (!visible(el)) continue;
      const w0 = +el.getAttribute('data-p0'), w = el.getBoundingClientRect().width;
      if (w <= w0 * 1.1 + 2) continue;
      // (a picture that did not load shows its card's name in words, .ph / .img-fallback: words,
      // which grow with the text, Q10 B "only the text grows"; loop pass 5)
      const stand = el.querySelector(':scope > .ph, :scope > .img-fallback, :scope > picture > .ph');
      const shown = [...el.querySelectorAll('img')].some(i =>
        visible(i) && i.complete && i.naturalWidth > 0 && !i.classList.contains('img-broken'));
      if (el.matches('.ph, .img-fallback') || (stand && stand.getBoundingClientRect().width > 0 && !shown)) continue;
      const k = el.tagName + '.' + [...el.classList].slice(0, 2).join('.') + '<' + (el.parentElement ? [...el.parentElement.classList].slice(0, 1).join('') : '');
      if (seenP.has(k)) continue;
      seenP.add(k);
      add('pic-grow', el, 'a card picture ' + Math.round(w) + 'px wide at ' + Math.round(opts.text * 100) + '% text (' + Math.round(w0) + 'px at 100%)');
    }
  }

  // --- id-break (A1, IR-52; Q4: words break only at spaces; nothing splits "the_"): a name with
  // underscores (a setting's MTG_… name, a user name) drawn across two lines though it fits its box
  // on one line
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
    // ... and a word cut into pieces by break chances (<wbr>), each piece a text of its own, which
    // the walk above sees one piece at a time (pass-5 brief P4 check 6: "MTG_" / "WATCHLISTS_",
    // "claude." / "ai"): the whole word is measured against its line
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
      if (whole > room - .5) continue;  // (wider than its line by any amount: it has to break)
      seenI.add(word);
      add('id-break', el, '"' + word + '" (' + Math.round(whole) + ' of ' + Math.round(room) + 'px) drawn across two lines at its break chances');
    } }

  // --- sheet-edge (loop pass 5, P8/P13/P14/P15; pass 4 A12 "Dialogs start below the top bar at
  // every text size"; REVIEW WORKFLOW v2 "no overlapping elements"): an open box, sheet or viewer
  // starts below the top bar and ends above the phone's bottom bar; its faded ends never show the
  // page through it; nothing it holds is cut at its side edge (the Copies "+")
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

  // --- head-count (loop pass 5, P11/P33; owner's pass-4 answer Q5, pass 4 A23 "count on the
  // h2's line"): a heading's count alone on a line under the title's last word while the word and
  // the count together fit the heading's line
  for (const c of document.querySelectorAll(':is(h1, h2, h3) > .cn')) {
    const t = c.previousSibling;
    if (!visible(c) || !t || t.nodeType !== 3 || !t.nodeValue.trim()) continue;
    const rg = document.createRange(), v = t.nodeValue.replace(/\s+$/, '');
    const k = Math.max(v.lastIndexOf(' '), v.lastIndexOf('\u00a0')) + 1;
    rg.setStart(t, k); rg.setEnd(t, v.length);
    const w = rg.getBoundingClientRect(), cr = c.getBoundingClientRect();
    if (cr.top < w.bottom - 2) continue;
    const h = c.parentElement, hs = getComputedStyle(h), hr = h.getBoundingClientRect();
    const line = hr.width - parseFloat(hs.paddingLeft) - parseFloat(hs.paddingRight);
    if (w.width + cr.width + 6 <= line) add('head-count', c, 'the count stands alone under "' + v.slice(k) + '" (' + Math.round(w.width + cr.width) + 'px of ' + Math.round(line) + 'px)');
  }

  // (an in-chat card's head: the count or state pill after its title, alone on a line under the
  // title's last word while the two fit one line: "Deck / comparison" over "96 kept" at 200% on a
  // Fold's cover; loop pass 5, P31)
  for (const c of document.querySelectorAll('body > .card > .head > h1 + :is(.badge, .badges)')) {
    if (!visible(c)) continue;
    const h1 = c.previousElementSibling, tw = document.createTreeWalker(h1, NodeFilter.SHOW_TEXT);
    let t = null; for (let n = tw.nextNode(); n; n = tw.nextNode()) if (n.nodeValue.trim()) t = n;
    if (!t) continue;
    const rg = document.createRange(), v = t.nodeValue.replace(/\s+$/, '');
    const k = Math.max(v.lastIndexOf(' '), v.lastIndexOf('\u00a0')) + 1;
    rg.setStart(t, k); rg.setEnd(t, v.length);
    const w = rg.getBoundingClientRect(), cr = c.getBoundingClientRect();
    if (cr.top < w.bottom - 2) continue;
    const h = c.parentElement, hs = getComputedStyle(h), hr = h.getBoundingClientRect();
    const line = hr.width - parseFloat(hs.paddingLeft) - parseFloat(hs.paddingRight);
    if (w.width + cr.width + 10 <= line) add('head-count', c, 'the count stands alone under "' + v.slice(k) + '" (' + Math.round(w.width + cr.width) + 'px of ' + Math.round(line) + 'px)');
  }

  // (and a heading's Details capsule or trailing count alone on a line of its own under it: P33)
  for (const sm of document.querySelectorAll('summary:has(> :is(h2, h3)), .panel-head')) {
    if (!visible(sm)) continue;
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

  // --- cut-text (loop pass 5: a hyphenated tag kept whole ran past a deck tile's edge, cut flat,
  // and no check saw it; REVIEW WORKFLOW v2 "no ellipsis/clipping that hides needed text"): words
  // drawn past the edge of a box that hides its overflow, outside a scroller and its fade
  {
    const seenC = new Set();
    const tw = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const el = t.parentElement;
      if (!t.nodeValue.trim() || !el || seenC.has(el) || !visible(el) || inScroller(el) || el.closest('.sr-only, svg, select, option, textarea, .ph, .pic')) continue;
      seenC.add(el);
      // (a name kept for screen readers in a 1 px box, as .sr-only draws it, is not shown words)
      { const er = el.getBoundingClientRect(); if (er.width <= 2 || er.height <= 2) continue; }
      const rg = document.createRange(); rg.selectNodeContents(t);
      const rr = [...rg.getClientRects()].filter(q => q.width > 0); if (!rr.length) continue;
      const right = Math.max(...rr.map(q => q.right)), left = Math.min(...rr.map(q => q.left));
      for (let a = el.parentElement, i = 0; a && a !== document.body && i < 8; a = a.parentElement, i++) {
        const cs = getComputedStyle(a);
        if (!/(hidden|clip)/.test(cs.overflowX)) continue;
        const ar = a.getBoundingClientRect();
        if ((right > ar.right + 1 || left < ar.left - 1) && !faded(a)) { add('cut-text', el, 'words cut at the edge of ' + name(a).split(' "')[0] + ' (' + Math.round(right - ar.right) + 'px past)'); }
        break;
      }
    }
  }

  // --- dot-start (owner's pass-4 answer Q4; loop pass 5, P21/P31): a "·" between two facts that
  // starts a line (drawn left of every other piece of its line's text)
  {
    const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const seenD = new Set();
    for (let t = tw.nextNode(); t; t = tw.nextNode()) {
      const v = t.nodeValue, el = t.parentElement;
      if (!el || v.indexOf('·') < 0 || seenD.has(el) || !visible(el) || el.closest('.sr-only, option, select')) continue;
      for (let i = v.indexOf('·'); i >= 0; i = v.indexOf('·', i + 1)) {
        const rg = document.createRange(); rg.setStart(t, i); rg.setEnd(t, i + 1);
        const r = rg.getBoundingClientRect(); if (!r.width) continue;
        // the text before it in the same element: on a line above?
        if (i === 0) continue;
        const pr = document.createRange(); pr.setStart(t, 0); pr.setEnd(t, i);
        const rs = [...pr.getClientRects()].filter(q => q.width > 0); if (!rs.length) continue;
        const prevLine = rs[rs.length - 1];
        if (prevLine.bottom <= r.top + 2) { seenD.add(el); add('dot-start', el, 'a "·" starts a line: "' + v.slice(i, i + 24).trim() + '"'); break; }
      }
    }
  }

  // --- row-mix (loop pass 5, P37; UI-STD Settings row, loop pass 2 Q3 "a list never mixes the
  // two"): settings rows on one page with some values beside their labels and others under them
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

  // --- brand-mark (loop pass 5, P37: the logo dropped at tablet 200% but kept, at the bar's top
  // edge, on the Folds): the top bar's mark is drawn whole inside the bar, in its middle
  {
    const bar = document.querySelector('header.topbar .wrap'), m = document.querySelector('header.topbar .brand .mark');
    if (bar && m && visible(bar)) {
      const br = bar.getBoundingClientRect(), mr = m.getBoundingClientRect(), bc = m.closest('.brand').getBoundingClientRect();
      const inside = mr.width > 4 && mr.top >= br.top - 1 && mr.bottom <= br.bottom + 1 && mr.left >= bc.left - 1 && mr.right <= bc.right + 1;
      if (!inside) add('brand-mark', m, 'the logo is not drawn in the top bar (' + Math.round(mr.top - br.top) + 'px from its top)');
      else if (Math.abs((mr.top + mr.bottom) / 2 - (br.top + br.bottom) / 2) > 4) add('brand-mark', m, 'the logo sits ' + Math.round(mr.top - br.top) + 'px from the bar\'s top, off its middle');
    }
  }

  // --- lone-kebab (loop pass 5, P19; pass 4 A24 "A row's trailing control (kebab, chevron) wraps
  // alone"): a ⋮ on a line of its own in its tile or row, nothing beside it (the Collection grid's
  // ⋮ under every name at fold-600; the row check skips lists and narrow boxes, so it never saw
  // a tile's)
  for (const k of document.querySelectorAll('.kebab')) {
    if (!visible(k) || k.closest('.menu, .ctxmenu, [hidden]')) continue;
    if (['absolute', 'fixed'].includes(getComputedStyle(k).position)) continue;
    const kr = k.getBoundingClientRect(); if (kr.width < 8) continue;
    // its row: the nearest box at least three ⋮ wide (a column of a row's actions, a chevron over
    // the ⋮, is not the row)
    let box = k.parentElement;
    while (box && box.parentElement && box !== document.body && box.getBoundingClientRect().width < kr.width * 3) box = box.parentElement;
    const over = (q) => q.width >= 2 && q.height >= 2 && Math.min(q.bottom, kr.bottom) - Math.max(q.top, kr.top) > Math.min(q.height, kr.height) * .5;
    // words on its line (each line of a text, not its whole block: a title of five lines beside it)
    let beside = false;
    const tw = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    for (let t = tw.nextNode(); t && !beside; t = tw.nextNode()) {
      if (!t.nodeValue.trim() || k.contains(t) || !visible(t.parentElement) || t.parentElement.closest('.sr-only')) continue;
      const rg = document.createRange(); rg.selectNodeContents(t);
      beside = [...rg.getClientRects()].some(over);
    }
    // ... or a control or a picture of its own size on it
    if (!beside) beside = [...box.querySelectorAll('button, a, input, select, img, svg, label, .pill')].some(e => {
      if (e === k || k.contains(e) || e.contains(k)) return false;
      if (!(e instanceof SVGElement) && !visible(e)) return false;
      const q = e.getBoundingClientRect();
      return q.height <= kr.height * 3 && over(q);
    });
    // centred under its picture or its row is the standard's other place (UI-STANDARD Rows of
    // controls: "or sits in the middle"; Goldfish's card cell, its ⋮ under the card)
    for (const c of [k.parentElement, box]) { const bb = c.getBoundingClientRect();
      if (!beside && bb.width >= kr.width && Math.abs((kr.left + kr.right) / 2 - (bb.left + bb.right) / 2) <= 12) beside = true; }
    if (!beside) add('lone-kebab', k, 'alone on a line of its own, nothing beside it');
  }

  // --- glue-inline (loop pass 5, P4 follow-up): the spans the targeted glue and the whole-word
  // breaks add (.glue, .hyw, .brk, static/topbar.js and ui.whole_tokens) stay inline runs of their
  // text; a page rule for its own spans ("label span{display:block}") that also reaches them puts
  // a word on a line of its own ("EDHPlay's / 15-card / limit")
  // (.glue is an inline run; .hyw and .brk an inline box, theme.py; the results bar's own empty
  // .brk is its row break, searchpanel.py, not a word)
  for (const g of document.querySelectorAll('.glue, .hyw, .brk')) {
    if (g.matches('.rbar > .brk') || !g.textContent.trim()) continue;
    const d = getComputedStyle(g).display, want = g.classList.contains('glue') ? 'inline' : 'inline-block';
    if (d === 'none' && g.textContent.trim()) { add('glue-inline', g.parentElement || g, 'a word hidden: "' + g.textContent.slice(0, 24) + '"'); continue; }
    if (!visible(g)) continue;
    if (d !== want) add('glue-inline', g, 'a kept-together run drawn as ' + d + ': "' + g.textContent.slice(0, 24) + '"');
  }

  // --- table-cols (loop pass 5, P34; pass 4 A28): the deck's table view keeps its header and
  // every shown column's value at every size
  for (const dv of document.querySelectorAll('.deckview.table')) {
    if (!visible(dv)) continue;
    const ths = [...dv.querySelectorAll('ul.rows > .th')], mvs = [...dv.querySelectorAll('ul.rows > .row .mv')];
    // (the header is aria-hidden: the row's own words name each value; measured as drawn)
    const drawn = (e) => e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden';
    if (ths.length && !ths.some(drawn)) add('table-cols', dv, 'the column header is hidden');
    if (mvs.length && !mvs.some(drawn)) add('table-cols', dv, 'the MV column is hidden');
  }

  // --- bare-empty (loop pass 5, P38; pass 4 A37): an empty list or zone drawn as a bare muted
  // line, not the standard empty state (ui.empty: a bold line saying what is missing)
  for (const e of document.querySelectorAll('[class*=empty]:not(.ui-empty):not(:has(*))')) {
    if (!visible(e) || !e.textContent.trim() || e.closest('.ui-empty, .ctxmenu, .mtgmenu, select')) continue;
    add('bare-empty', e, 'an empty state drawn as a bare line: "' + e.textContent.trim().slice(0, 40) + '"');
  }

  // --- head-order (loop pass 5, P33; UI-STANDARD Type: title, purpose line, then actions): where
  // a head's actions take a line of their own, its purpose line is not under them
  for (const h of document.querySelectorAll('.ui-head')) {
    const t = h.querySelector(':scope > h1'), sub = h.querySelector(':scope > .ui-sub'),
      a = h.querySelector(':scope > .acts, :scope > .al-acts');
    if (!t || !sub || !a || !visible(a) || !visible(sub)) continue;
    const tr = t.getBoundingClientRect(), ar = a.getBoundingClientRect(), sr = sub.getBoundingClientRect();
    if (ar.top >= tr.bottom - 2 && sr.top >= ar.bottom - 2) add('head-order', sub, 'the purpose line sits under the actions, which have a line of their own');
  }

  // --- scroll-cue (loop pass 5, P10; pass 4 A2 / A4.2 "every scrolling body ends in the same
  // fade"): a block that scrolls up and down inside the page or a box, with more beyond an end,
  // shows the fade at that end (the Draw odds list scrolled inside 16rem with nothing saying so)
  for (const e of document.querySelectorAll('body *')) {
    if (e.closest('.tabbar, header.topbar, nav, .ctxmenu, .mtgmenu, details.dd, select, textarea, pre, .ui-table')) continue;
    const cs = getComputedStyle(e);
    if (!/(auto|scroll)/.test(cs.overflowY) || e.scrollHeight <= e.clientHeight + 8 || e.clientHeight < 40) continue;
    if (e === document.scrollingElement || !visible(e)) continue;
    if (e.matches('.mtgbox-scrim, .cardview, .printpick')) continue;  // the overlay itself; its box is measured
    const more = e.scrollTop + e.clientHeight < e.scrollHeight - 1;
    if (more && !faded(e) && !e.classList.contains('more-end'))
      add('scroll-cue', e, 'scrolls inside ' + e.clientHeight + 'px with ' + (e.scrollHeight - e.clientHeight - Math.round(e.scrollTop)) + 'px more below and no fade');
  }

  // (and a text box of several lines that scrolls, its last line cut flat: the export box's list at
  // 200% on a Fold's cover; loop pass 5, P24. Its fade is drawn over it by its wrapper)
  for (const t of document.querySelectorAll('textarea:not(.oneline)')) {
    if (!visible(t) || t.scrollHeight <= t.clientHeight + 8) continue;
    if (t.scrollTop + t.clientHeight >= t.scrollHeight - 1) continue;
    const w = t.parentElement;
    if (w && w.classList.contains('more-end') && /gradient/.test(getComputedStyle(w, '::after').backgroundImage)) continue;
    add('scroll-cue', t, 'a text box scrolls inside ' + t.clientHeight + 'px with ' + (t.scrollHeight - t.clientHeight - Math.round(t.scrollTop)) + 'px more below and no fade');
  }

  // --- value-cut (loop pass 5, P6; owner's pass-4 answer Q3 "reading text and names always full +
  // wrap"): a text box whose value is wider than the box, so part of it is hidden (a value the
  // reader typed or the page filled in: "MTG Gateway Backups" in a 287 px box at 200%). A search or
  // a field being typed in scrolls as it must; a filled-in value shows whole.
  for (const f of document.querySelectorAll('input:is([type=text], [type=email], [type=url], :not([type])):not([readonly])')) {
    if (!visible(f) || !f.value || f.matches('[type=search], [role=combobox]') || f.closest('.sr-only')) continue;
    if (f.scrollWidth > f.clientWidth + 1) add('value-cut', f, 'shows ' + f.clientWidth + ' of its value\'s ' + f.scrollWidth + ' px');
  }

  // --- topbar-more (A11, IR-62): a computer's top bar folding places into More ▾ where the side
  // rail should take their place (UI-STANDARD Top bar); a narrower mouse window keeps More ▾
  // (static/topbar.js, 0.7.46 redesign)
  const more = document.querySelector('.topbar nav.site .navmore');
  if (more && visible(more) && !document.body.classList.contains('navrail') && vw >= 1280)
    add('topbar-more', more, 'the top bar folds places into More ▾ instead of handing them to the rail');

  // --- chip-wrap (A18, A39, IR-69): a row of filter chips on more than one line
  for (const row of document.querySelectorAll('.ui-chips, .chips, .chiprow, .chip-row')) {
    if (!visible(row) || row.closest('.menu, .ctxmenu')) continue;
    const kids = [...row.children].filter(visible);
    if (kids.length < 2) continue;
    // filter chips are pressed: a list of words drawn as tags (the card viewer's "Legal in") wraps
    if (!kids.some(k => k.matches('button, a, label, input, [role=button]') || k.querySelector('button, a, input'))) continue;
    // (a row holding a switch: the switch that does not fit beside the chip takes its own line,
    // pass-4 A19 "a switch that does not fit its column moves to its own line"; Deck stats' Bar /
    // Pie and Lands only, loop pass 5, P39)
    if (kids.some(k => k.matches('.ui-seg, .sizeseg, .budget, .segc'))) continue;
    const tops = new Set(kids.map(k => Math.round(k.getBoundingClientRect().top / 6)));
    if (tops.size > 1) { add('chip-wrap', row, kids.length + ' chips on ' + tops.size + ' lines'); continue; }
    // one row that runs past its box, by a pixel too: it scrolls, its end faded (loop pass 4, A39:
    // a row 1 px short cut "Category"'s edge flat)
    if (row.scrollWidth > row.clientWidth) {
      const ox = getComputedStyle(row).overflowX;
      if (!/(auto|scroll)/.test(ox)) add('chip-wrap', row, 'chips cut at the row\'s edge: the row does not scroll');
      else if (!faded(row) && !row.classList.contains('more-end') && !row.classList.contains('more-start')) add('chip-wrap', row, 'a scrolling chip row with no fade at its end');
    }
  }

  // --- seg-width (A19, IR-70): a compact switch keeps its own width (its parts' words plus their
  // padding) and the control height; switches beside each other share one height. Every switch on
  // the screen, in a box too (New deck's Cards is in a box outside <main>: loop pass 5, P16)
  const segs = [...document.querySelectorAll('.ui-seg, .sizeseg, .budget, .segc')].filter(s => visible(s) && !s.parentElement.closest('.ui-seg, .sizeseg, .budget, .segc'));
  for (const sg of segs) {
    const parts = [...sg.children].filter(visible);
    if (parts.length < 2) continue;
    const sr = sg.getBoundingClientRect();
    const own = parts.reduce((t, p) => { const cs = getComputedStyle(p), rg = document.createRange(); rg.selectNodeContents(p);
      const iw = Math.max(rg.getBoundingClientRect().width, ...[...p.querySelectorAll('svg')].map(s => s.getBoundingClientRect().width));
      return t + Math.max(iw + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight), parseFloat(cs.minWidth) || 0, 44); }, 0);
    // (the rule names the Fold and a computer: on a phone the switch may fill its own line; A19 note)
    // (a row of tabs, .hubseg, shares the place switch's look and fills its box: UI-STANDARD "one tab
    // style everywhere", audit D11; it is measured for its parts cut, not for its width)
    if (vw >= 600 && !sg.matches('.hubseg') && sr.width > own + 24 * parts.length + 16) add('seg-width', sg, 'stretched to ' + Math.round(sr.width) + 'px for parts ' + Math.round(own) + 'px wide');
    if (sr.height < 43.5 * Math.min(1, opts.text) - 1) add('seg-width', sg, Math.round(sr.height) + 'px tall, under the control height');
    // a compact switch that scrolls hides a choice under its fade: its parts are all in view at every
    // size (loop pass 5, P7/P16: "where even its own line is too narrow, its parts are all in view:
    // the choice is never hidden"; before, a switch with overflow-x auto passed with a word cut)
    if (sg.scrollWidth > sg.clientWidth + 1) add('seg-width', sg, 'its parts cut at its edge (' + Math.round(sg.scrollWidth) + 'px of parts in ' + Math.round(sg.clientWidth) + 'px)');
    else for (const p of parts) { const pr = p.getBoundingClientRect();
      if (pr.left < sr.left - 1 || pr.right > sr.right + 1) { add('seg-width', sg, 'a part reaches past its edge'); break; } }
  }
  // the same for the tabs inside a box (a .hubseg role=tablist: New deck's Cards, Export) and for a
  // control row that holds a switch (Deck stats' Bar / Pie + Lands only, P39): none of it hidden
  // (not the scanner's own tabs: stacked, they pushed the camera's view past the screen's foot at
  // 200% on a 344-412 px phone; the owner, 11-10: the scanner's UI minimal, its camera view never covered.
  // They scroll with a fade at their end; known limit in FIX-LOG, loop pass 5)
  for (const sg of [...document.querySelectorAll('.hubseg[role=tablist], .ui-chips:has(> :is(.ui-seg,.sizeseg,.budget,.segc))')].filter(e => visible(e) && !e.matches('.scan .hubseg.tabs:not(.segc)'))) {
    if (sg.scrollWidth > sg.clientWidth + 1) add('seg-width', sg, 'its parts cut at its edge (' + Math.round(sg.scrollWidth) + 'px of parts in ' + Math.round(sg.clientWidth) + 'px)');
  }
  for (let i = 0; i < segs.length; i++) for (let j = i + 1; j < segs.length; j++) {
    // switches on one layer only: a box's switch is not beside the page's behind it (P16 widened the
    // check to boxes), and a stacked switch (seg-col) has its own line
    const lay = (e) => e.closest('dialog, [role=dialog], .mtgbox') || main;
    if (lay(segs[i]) !== lay(segs[j]) || segs[i].matches('.seg-col') || segs[j].matches('.seg-col')) continue;
    const a = segs[i].getBoundingClientRect(), b = segs[j].getBoundingClientRect();
    if (Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > Math.min(a.height, b.height) * .5 && Math.abs(a.height - b.height) > 2)
      { add('seg-width', segs[j], 'beside a switch ' + Math.round(a.height) + 'px tall it is ' + Math.round(b.height) + 'px'); i = segs.length; break; }
  }

  // --- off-centre-group (A20, IR-71): a group of two or more controls on one line that sits at
  // neither edge of its box nor in its middle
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
    // at an edge or in the middle of any box between the group and that one (a card's own padding
    // inside the page's: the chips at the card's edge are 14 px in from the body's)
    let atL = false, atR = false, mid = false, bl = 0, br = 0;
    // right after a piece on its line (a search field, then the chips) is the line's flow, not a gap
    // (a group as wide as its own box is measured against itself and its own neighbours; loop
    // pass 4: the deck stats "All cards" chips measured against the page's root)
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
    // a row that scrolls sideways (the Scroll view's card rows) starts where it is scrolled to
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
                            r = open_page(page, f"{server.base}{url}", timeout=30_000)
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
                        page.evaluate(GROW_MARK)
                        if text > 1:
                            page.evaluate(TEXT_SCALE, text)
                        if state and len(STATES[state]) > 2:
                            page.evaluate(STATES[state][2])
                        redrawn(page)
                        if probe:  # a developer's question about the layout: printed, not checked
                            ans = page.evaluate(probe)
                            res.probes.append((path, d.key, theme, text, ans))
                            print(path, d.key, theme, text, ans, flush=True)
                        copts = {
                            "touch": d.touch,
                            "text": text,
                            "app": bool(d.ua and "MTGAssistant/" in d.ua),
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
                            if step and shots_dir is not None:  # each step shot too (P12)
                                page.screenshot(
                                    path=str(
                                        shots_dir
                                        / f"{_slug(path)}__{d.key}__{theme}__{pct(text)}__s{step:02d}.png"
                                    )
                                )
                            # every scroller in an open box, sheet or viewer, a screen at a time
                            # to its end, checked at each step (loop pass 5, P12)
                            if not page.evaluate(SHEET_STEP):
                                break
                            redrawn(page)
                        page.evaluate(SHEET_BACK)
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


def screen_tops(h: int, total: int, most: int = 400) -> list[int]:
    """Where each screen of a page ``total`` px tall starts in a window ``h`` px tall: one screen
    after another down to the page's end, the last one ending at the end. Loop pass 4 (IR-95): the
    shots stopped after 8 screens, so the bottom of every long page on a touch screen was never in
    any review. A page that would take more than ``most`` screens fails loudly rather than being
    cut."""
    tops = list(range(0, max(total - h, 0) + 1, max(h, 1)))
    if tops and tops[-1] < total - h:
        tops.append(total - h)
    if len(tops) > most:
        raise ValueError(f"a page {total}px tall takes {len(tops)} screens of {h}px: more than {most}")
    return tops or [0]


def _screens_shot(page, out: Path, most: int = 400) -> None:  # noqa: ANN001
    """A touch screen's page as its member sees it, screen by screen: Playwright's full-page shot
    on a phone or a Fold lays the page out again in one window as tall as the page, so the media
    queries see a tall window (the computer's top bar appeared), the tab bar is drawn mid-page and a
    dialog is cut (review-tool gap 1 of the 0.7.48 round 2). Instead the window scrolls a screen at
    a time, to the page's end (``screen_tops``), and the screens are stacked, a grey line between
    them; each screen's fixed bars are where they are on the phone."""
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
            open_page(page, url, timeout=30_000)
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
