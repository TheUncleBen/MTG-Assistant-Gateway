"""Shared HTML shell and stylesheet for the gateway's browser pages.

The look follows Archidekt's visual theme one to one where its public pages show it: the
same palette (dark, light), the Lato type stack at a 14px root, 5px radii, flat 39px bordered
buttons and inputs, bordered 3px panels, a flat 50px near-black toolbar whose links turn orange,
a bottom icon toolbar on phones, and a Light / Dark / System theme choice. Only the look is
reproduced: no Archidekt assets, icons, logos or fonts are loaded, every icon is our own inline
SVG, and the page's Content-Security-Policy forbids every external request.

Colour tokens were read from archidekt.com's compiled CSS (2026-10-04 and 2026-10-05: the
``body`` / ``body.dark-mode`` custom properties, phatButton, phatInput, phatDropdown,
globalToolbar, floatingToolbar, footer and panel rules). The theme is chosen with the
``mtg_theme`` cookie (``light``, ``dark`` or unset = system); the cookie is read by
:class:`ThemeMiddleware` so every page can render it without passing the request around.
"""

from __future__ import annotations

import functools
import hashlib
import html
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.responses import HTMLResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__, localday, update_check
from .mana import SPRITE
from .menus import MENUS_CSS

THEME_COOKIE = "mtg_theme"
# "auto" (unset) follows the window width; "desktop" asks a phone or the app for the computer layout.
LAYOUT_COOKIE = "mtg_layout"
LAYOUTS = ("auto", "desktop")
FEEDBACK_SCRIPT = "/static/feedback.js"
# The Content-Security-Policy of every page render() builds (some pages replace it with their own,
# which keeps the same frame-ancestors and base-uri). form-action is last so sources can follow it.
# img-src 'self' is for the gateway's own files only (the select arrow, /static/chevron.svg); pages
# that show card images add cards.scryfall.io in their own policy. style-src 'self' is for the
# shared stylesheets (/static/site.css, /static/deck.css); every policy that replaces this one keeps it.
DEFAULT_CSP = (
    # The top bar's search box is on every page: connect-src 'self' lets it ask the gateway for
    # suggestions, and cards.scryfall.io is the small card picture each suggestion shows.
    "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "manifest-src 'self'; worker-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self' https://cards.scryfall.io; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
# The site icon's art as a data: URL, for documents that cannot load /favicon.ico (the offline
# page, a downloaded report).
ICON_DATA_URL = "data:image/svg+xml," + quote(
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 108 108'>"
    "<rect width='108' height='108' rx='24' fill='#1c1f26'/><g transform='rotate(-8 54 54)'>"
    "<path d='M36 26h36a4 4 0 0 1 4 4v48a4 4 0 0 1-4 4H36a4 4 0 0 1-4-4V30a4 4 0 0 1 4-4z' "
    "fill='#232323' stroke='#fa890d' stroke-width='3'/>"
    "<path d='M54 40l10 14-10 14-10-14z' fill='#fa890d'/>"
    "<path d='M40 70h28v4H40z' fill='#e3e3e3'/></g></svg>",
    safe="",
)

THEMES = ("system", "light", "dark")
_theme: ContextVar[str] = ContextVar("mtg_theme", default="system")
_layout: ContextVar[str] = ContextVar("mtg_layout", default="auto")
_path: ContextVar[str] = ContextVar("mtg_path", default="/")
# True while rendering for the Android app's WebView (its user agent carries "MTGAssistant/"):
# pages then use the phone layout at every width. (No page has a footer.)
_app: ContextVar[bool] = ContextVar("mtg_app", default=False)
APP_UA_MARK = "MTGAssistant/"
# True while rendering for an Android phone's or tablet's browser (its user agent says Android and
# is not the app's): the only visitor a page offers the Android app to (offer_android).
_android: ContextVar[bool] = ContextVar("mtg_android", default=False)

# A computer's top bar lists the rail's pages (theme.rail_extra: Scan, Precons, Forum)
# as links and drops More ▾ once the bar is this wide (0.7.46 redesign, screen 1; a container
# query in the bar's own em, so a narrower window or 200% text brings More ▾ back, with every page
# still in it). None: More ▾ at every width, as before. Open for the owner.
TOPBAR_FULL_FROM: str | None = "70em"
# The app's version follows the mark ("MTGAssistant/0.7.22"); the Account page shows it.
_APP_VERSION_RE = re.compile(r"MTGAssistant/(\d{1,3}\.\d{1,3}\.\d{1,3})(?![\w.])")
_app_version: ContextVar[str] = ContextVar("mtg_app_version", default="")
# The signed-in member's card sizes (prefs.py) by pref name, and the page drawn, set by
# pages.browser_session for this request.
_card_size: ContextVar[tuple[str, dict[str, Any]]] = ContextVar("mtg_card_size", default=("deck", {}))

# Archidekt's light set (body custom properties). Emitted twice: under prefers-color-scheme for
# "system" and under [data-theme=light] for an explicit choice.
_LIGHT = """
    --bg:#f9fafb; --surface:#fafafa; --surface-2:#dedede; --surface-3:#c1c1c1;
    --group-bg:#ffffff; /* an inset grouped list's card (iOS style), white on the page */
    --seg-track:var(--surface-3); --seg-on:var(--surface); /* a switch's track and its chosen part */
    /* the chosen part's ring: 3.7:1 on the track (WCAG 2.2 1.4.11; owner's pass-4 answer Q13; loop
       pass 5, P17: the pill alone was 1.7:1 on its track) */
    --seg-ring:#5c5c5c;
    --seg-muted:#4c4c4c; /* a softer word on the track (a tab's count): 4.8:1 on --surface-3 */
    --border:#bababa; --border-soft:#d4d4d4; --card-border:#5b5b5b;
    /* links are the text colour, underlined in running text (no blue links: the owner, 0.7.46 checklist) */
    --text:#383838; --link:#383838;
    /* 4.8:1 on --surface-2 and 6.2:1 on --bg; Archidekt's #727272 is 3.6:1 on --surface-2 */
    --text-muted:#5e5e5e;
    --menu-head:#595959; /* 5.2:1 on --surface-2 */
    --toolbar-bg:#dcdcdc; --toolbar-text:#383838;
    --navbar-bg:#313131; --navbar-text:#ffffff; --navbar-muted:#d6d6d6;
    /* the deck banner's shade: dark enough over --surface-2 or a light blurred art for its
       #d6d6d6 text (deckpage.py .banner .row) to read at 4.5:1 across the whole gradient */
    --banner-a:rgba(40,40,40,.86); --banner-b:rgba(40,40,40,.76);
    /* coloured text: at least 4.5:1 on --bg, --surface, --surface-2 and on its own tint */
    --orange-text:#944b00; --green-text:#0d6639; --red-text:#b3262e; --blue-text:#1d55b3;
    --orange-ctl:#c45f00; /* a checked box or radio: 3.1:1 on --surface-2, 4:1 on --surface */
    --orange-tint:rgba(250,137,13,.16); --green-tint:rgba(30,187,108,.16);
    --red-tint:rgba(255,85,91,.16); --blue-tint:rgba(66,134,244,.14);
    --danger-text:#b3262e; --toolbar-active:#8a4600; /* dark values: #ff8086 and #fa890d */
    /* the focus ring and the edges of inputs and selects: at least 3:1 (WCAG 1.4.11) on the page;
       the dark bars (top bar, deck banner) switch the ring back to orange below */
    --focus:#944b00; --control-border:#7a7a7a;
    --shadow:0 3px 6px rgba(0,0,0,.25); --scrim:rgba(0,0,0,.4);
    --shadow-box:0 18px 48px rgba(0,0,0,.22),0 2px 8px rgba(0,0,0,.1);
"""

# Tiles, sparklines, charts and the filter-bar select: shared by the deck, report and history
# pages and copied into a report's self-contained HTML export.
VIZ_CSS = """
/* summary tiles, sparklines and the small script-free charts (deck page, reports, history trends) */
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,6.5rem),1fr));gap:.5rem;
  margin:0 0 .75rem}
.tile{background:var(--surface-2);border:1px solid var(--border-soft);border-radius:3px;padding:.5rem .6rem;
  display:flex;flex-direction:column;gap:.1rem;min-width:0}
.tile b{font-size:1.25rem;font-variant-numeric:tabular-nums;overflow-wrap:break-word}
.tile span{color:var(--text-muted);font-size:.8rem;overflow-wrap:break-word}
/* inside a panel a tile is a grey field with no edge of its own: no panel inside a panel's border
   (UI-STANDARD Panels; loop pass 4, A38: Deck stats' tiles) */
.panel .tile{border-color:transparent}
.tiles.wide{grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:.75rem;--cell-min:10rem}
.tiles.wide .tile{padding:.7rem .8rem;gap:.2rem} .tiles.wide .tile b{font-size:1.5rem}
/* a confidence interval under a tile's number: a track with the interval filled in */
.tile .ci{position:relative;display:block;height:6px;margin:.3rem 0 .1rem;border-radius:3px;
  background:var(--surface-3);overflow:hidden}
.tile .ci i{position:absolute;top:0;bottom:0;background:var(--orange);border-radius:3px}
.bars{display:flex;align-items:flex-end;gap:.4rem;height:8rem;padding:.25rem 0;
  border-bottom:1px solid var(--border)}
.bars .bar{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;
  min-width:0;font-size:.75rem}
.bars .bar span{display:block;width:70%;background:var(--orange);border-radius:2px 2px 0 0}
/* a bar's count and label are numbers ("7+"): never broken over two lines, even in a bar narrower
   than them at 200% text on a phone */
.bars .bar b{font-variant-numeric:tabular-nums;margin-bottom:.15rem;white-space:nowrap}
.bars .bar em{font-style:normal;font-weight:700;margin-top:.3rem;white-space:nowrap;text-align:center}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr));gap:1rem}
.twocol h3{margin-top:0}
.pips li{display:flex;align-items:center;gap:.5rem;padding:.25rem 0;flex-wrap:wrap}
.pips li span:nth-child(2){flex:1 1 5rem} .pips b{font-variant-numeric:tabular-nums}
.pips i{font-style:normal;color:var(--text-muted);font-size:.86rem}
/* SVG charts drawn on the server: lines and columns take their colours from the theme */
.chart{min-width:0} .chart h3{margin:0 0 .4rem}
/* the labels (the axes' "0%" and "T1", the values over the columns) grow with the text size as the
   words around the chart do (confirmation AD1: 11 px at every size): static/topbar.js gives them
   the chart's words' size on screen, in the chart's own units, making room for them (NC2, AF2), and
   thins a column chart's values and turns where they have no room side by side: the chart fits
   its box, never scrolls sideways (loop pass 4 A3); without scripts they are .chart svg's
   font-size in the chart's units, scaled with it */
.chart svg{display:block;width:100%;height:auto;color:var(--text-muted);font-size:.786rem;overflow:visible}
.chart text{fill:currentColor} .chart .grid{stroke:var(--border-soft);stroke-width:1}
.chart .axis{stroke:var(--border)} .chart .col{fill:var(--orange)}
.chart .s1{stroke:var(--orange)} .chart .s2{stroke:var(--blue)} .chart .s3{stroke:var(--green)}
.chart .s4{stroke:var(--purple)} .chart polyline{fill:none;stroke-width:2.5;stroke-linejoin:round;
  stroke-linecap:round} .chart circle.s1{fill:var(--orange)} .chart circle.s2{fill:var(--blue)}
.chart circle.s3{fill:var(--green)} .chart circle.s4{fill:var(--purple)}
.legend{display:flex;flex-wrap:wrap;gap:.3rem 1rem;margin:.4rem 0 0;padding:0;list-style:none;
  font-size:.86rem}
.legend li{display:inline-flex;align-items:center;gap:.4rem}
.legend i{display:inline-block;width:14px;height:4px;border-radius:2px;background:var(--orange)}
.legend .s2{background:var(--blue)} .legend .s3{background:var(--green)} .legend .s4{background:var(--purple)}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:1rem 1.5rem;
  margin:.5rem 0 0}
/* a select with a leading icon (filter bars) */
.sel{position:relative;display:block}
.sel > svg{position:absolute;left:.75rem;top:50%;transform:translateY(-50%);color:var(--orange);
  pointer-events:none}
.sel > svg ~ select,.sel > svg ~ .msel-btn{padding-left:calc(.75rem + max(20px, 1.5em))}
"""

CSS = (
    """
:root{
  /* Archidekt dark-mode set (body.dark-mode) */
  --bg:#181818; --surface:#232323; --surface-2:#383838; --surface-3:#4b4b4b; --group-bg:#232323;
  /* a switch's chosen part is lighter than its track, raised as on iOS: #e3e3e3 on it 5.4:1 */
  --seg-track:#2f2f2f; --seg-on:#5a5a5a; --seg-muted:#a8a8a8; /* 5.6:1 on the track */
  --seg-ring:#8c8c8c; /* the chosen part's ring: 4:1 on the track (the pill alone 1.9:1; P17) */
  --border:#5f5f5f; --border-soft:#323232; --card-border:#525252;
  --text:#e3e3e3; --text-muted:#a8a8a8; --link:#e3e3e3;
  --menu-head:#b0b0b0; /* 5.4:1 on --surface-2 */
  --toolbar-bg:#2e2d2d; --toolbar-text:#f5f5f5;
  --navbar-bg:#111111; --navbar-text:#ffffff; --navbar-muted:#e3e3e3;
  --banner-a:rgba(14,14,14,.82); --banner-b:rgba(14,14,14,.5);
  --orange:#fa890d; --green:#1ebb6c; --red:#ff555b; --blue:#4286f4; --purple:#6435c9; --pink:#e03997;
  /* --red-text: Archidekt's #ff555b is 3.7:1 on --surface-2 */
  --orange-text:#fa890d; --green-text:#1ebb6c; --red-text:#ff7a7f; --blue-text:#7fb0ff;
  --orange-ctl:#fa890d;
  --danger-text:#ff8086; --toolbar-active:#fa890d;
  --control-border:#868686; /* input and select edges: 3.2:1 on --surface-2, 4:1 on --surface */
  --on-color:#ffffff;
  /* Text on the orange and green fills, and the red used as a fill: WCAG AA (4.5:1) for bold 16px
     labels. White on Archidekt's orange is 2.4:1 and on its red 3.1:1, so those labels were hard to read. */
  --on-orange:#111111; --on-green:#111111; --danger-fill:#c0182b;
  --orange-tint:rgba(250,137,13,.14); --green-tint:rgba(30,187,108,.14);
  --red-tint:rgba(255,85,91,.14); --blue-tint:rgba(66,134,244,.14);
  --orange-select:rgba(250,137,13,.3);
  --focus:#fa890d; --radius:5px; --radius-panel:3px; --radius-lg:8px; --radius-sheet:12px;
  --shadow:0 3px 6px rgba(0,0,0,.5); --scrim:rgba(0,0,0,.4);
  /* boxes (dialogs): rounder than the panels, with a soft lifted shadow, so a pop-up feels native */
  --radius-box:14px; --shadow-box:0 18px 48px rgba(0,0,0,.5),0 2px 8px rgba(0,0,0,.35);
  /* an icon-only button (a kebab, a row chevron, a Close X) is as tall as a control and as wide as
     its icon needs: 44 px, and 50 px at 200% text where a 70 px square left a heading no room */
  --ctl-icon:max(44px,calc(1.2857rem + 14px));
  --ctl:max(44px,2.5rem);
  /* a tick box's column: 32 px, and wider with the text so the box (1.4286em) and its tap area
     never reach the title beside it (loop pass 4: 8 px over a group's title at 200% text) */
  --chk-col:max(32px,calc(1.4286rem + 4px));
    /* grows with the text (the root size) from 2.5 rem = 35 px, so 44 px until 125% text;
    phatButton / phatInput / phatDropdown height: 44 px with a finger and a mouse alike */
}
/* Every control is 44 px each way, with a finger and with a mouse (the owner, 2026-11-02: the 44 px
   rule holds on every pointer); the rules below were for touch screens only until then. */
@media (prefers-color-scheme: light){ :root:not([data-theme=dark]){"""
    + _LIGHT
    + """} }
:root[data-theme=light]{"""
    + _LIGHT
    + """}
*{box-sizing:border-box}
/* --bar-room is the top bar's height plus 10 px (static/topbar.js). Without scripts: 60 px over the
   one-row bar (50 px), and 9.5rem where the bar's links wrap, which covers it at every text size
   from 100% to 200% (measured from 600 to 1920 px: at most 191 px at 200%
   text, and at most about 8.7rem, 183 px, at 920 px and 150%). The links wrap when the bar is
   narrower than 42.5em (600 to 899 px with a mouse) or 58em (900 px and wider; the container
   queries below); the bar's em is the root's, so the test is in rem, with 20 px for a scroll bar.
   At 600 to 899 px the links can also wrap within the one row a little above 42.5em (an admin's
   eight links up to 625 px at the normal size), so there the large room lasts to 45rem.
   clamp((T - 100vw) * 1000) is 0 above T and 9.5rem below it (9.5rem everywhere would leave
   133 px over the one-row bar).
   --foot-room is what stays at the foot of the window plus 10 px (the phone's tab bar, the waiting
   changes' Apply bar, the Guide's Back to top; static/topbar.js). Without scripts: 120 px, or 9rem
   once that is more, so the room grows with the text. */
html{font-size:14px;scroll-padding:var(--bar-room,60px) 0 var(--foot-room,max(120px,9rem));
  -webkit-text-size-adjust:100%;min-width:320px;font-family:Lato,"Helvetica Neue",Arial,Helvetica,sans-serif;
  line-height:1.15}
@media (min-width:600px) and (max-width:899.98px) and (not ((pointer:coarse) or (hover:none))){
  html{scroll-padding-top:var(--bar-room,max(60px,clamp(0px,(45rem + 20px - 100vw) * 1000,9.5rem)))} }
@media (width >= 900px){
  html{scroll-padding-top:var(--bar-room,max(60px,clamp(0px,(58rem + 20px - 100vw) * 1000,9.5rem)))} }
/* Until the page is in (html.preload, lifted by static/topbar.js) nothing transitions: a browser that
   worked out a style before this stylesheet arrived would otherwise fade the buttons, fields and the
   body in from its own grey and canvas. Without scripts the page simply never fades. */
html.preload *,html.preload *::before,html.preload *::after{transition:none !important}
body{margin:0;min-height:100vh;display:flex;flex-direction:column;background:var(--bg);color:var(--text);
  font:inherit;font-size:1rem;line-height:1.35;transition:background-color .25s ease-in}
a{color:var(--link)} a:hover{color:var(--orange-text)}
/* no word alone on a text's last line (owner's pass-4 answer Q5): the browser balances the last
   lines where it can (tests/ui_matrix.py lone-word holds it) */
body{text-wrap:pretty}
/* a button's or a capsule's words that take two lines share them evenly, never one word alone under
   the rest (loop pass 5, P5 and P18; owner's pass-4 answer Q5: "Save watchlists and / prices") */
:is(button,.btn,.ui-cap){text-wrap:balance}
/* a one-line text that wraps (textarea.oneline, static/topbar.js): a text box's look and height,
   growing with its words so the whole value shows (loop pass 5, P6; owner's pass-4 answer Q3) */
textarea.oneline{field-sizing:content;resize:none;overflow:hidden;min-height:var(--ctl,44px);
  box-sizing:border-box;white-space:pre-wrap;overflow-wrap:break-word;line-height:1.35;
  padding-top:max(.5rem,calc((var(--ctl,44px) - 1.35em) / 2 - 1px));
  padding-bottom:max(.5rem,calc((var(--ctl,44px) - 1.35em) / 2 - 1px))}
/* ... and a button whose words do not fit beside its neighbours takes its own line at the row's
   full width before they wrap (pass-4 A14, loop pass 5, P5; static/topbar.js marks it) */
.has-btn-row{flex-wrap:wrap}
.btn-row{flex:1 0 100% !important;grid-column:1 / -1;width:100% !important;max-width:100%;
  box-sizing:border-box}
/* a link inside a sentence (ui.text_link): plain underlined text, never a capsule (owner's pass-4
   answer Q6) */
a.tlink,button.tlink{color:var(--link);text-decoration:underline;text-underline-offset:.15em}
button.tlink{display:inline;background:none;border:0;padding:0;margin:0;min-height:0;width:auto;font:inherit;
  cursor:pointer;box-shadow:none}
button.tlink:hover{color:var(--orange-text);background:none}
/* a pair kept on one line (static/topbar.js, owner's pass-4 answer Q4): "60 cards", "Core (2)", a link
   and its full stop */
.glue{white-space:nowrap}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
/* the dark bars keep the orange ring in the light theme too (the light ring is made for pale panels) */
.topbar,.banner{--focus:#fa890d}
/* a text box of technical values (an export list): its lines are copied as they are, never broken
   (inside a name, at a card name's hyphen, in "[Maybeboard{noDeck}]"); it scrolls both ways and
   fades at an edge with more beyond it, as every scrolling body does (static/topbar.js more-end and
   more-right on the wrapper; loop pass 5, P24: the 7th line "1x Arcane Denial" cut flat at 200% on
   a Fold's cover; owner's Q4: only a break inside a word is an error) */
.ui-tafade{position:relative}
.ui-tafade > textarea{white-space:pre;overflow-wrap:normal;overflow-x:auto}
.ui-tafade.more-end::after{content:"";position:absolute;left:1px;right:1px;bottom:1px;height:2.5rem;
  pointer-events:none;border-radius:0 0 var(--radius) var(--radius);
  background:linear-gradient(to bottom,transparent,var(--ta-bg,var(--surface)))}
.ui-tafade.more-right::before{content:"";position:absolute;top:1px;right:1px;bottom:1px;width:2.5rem;
  z-index:1;pointer-events:none;border-radius:0 var(--radius) var(--radius) 0;
  background:linear-gradient(to right,transparent,var(--ta-bg,var(--surface)))}
.sr-only{position:absolute;width:1px;height:1px;min-height:0;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);
  white-space:nowrap;border:0}
/* skip link: the first thing Tab reaches; hidden until it has focus, then over the top bar */
a.skip{position:absolute;left:.5rem;top:-100px;z-index:50;padding:.6rem 1rem;border-radius:var(--radius);
  background:var(--orange);color:var(--on-orange);font-weight:700;text-decoration:none;
  display:inline-flex;align-items:center;min-height:var(--ctl)}
a.skip:focus-visible{top:.5rem;outline-color:var(--on-orange)}
main:focus{outline:none}
/* an image that failed to load (feedback.js marks it): hide it, show the name in its place */
/* (!important: a row's own img rule, such as .erow .thumb's inline-flex, must not show it again) */
img.img-broken{display:none !important}
.img-fallback{display:flex;align-items:center;justify-content:center;width:100%;height:100%;min-height:2rem;
  padding:.5rem;text-align:center;font-size:.8rem;font-weight:700;color:var(--text);
  background:linear-gradient(160deg,var(--surface-3),var(--surface-2));overflow-wrap:break-word}
/* its words in one column as wide as the box: a word wider than a picture that keeps its size at
   200% text ("unavailable" in a printing's tile) breaks inside the box, never cut at its edge */
.img-fallback{display:grid;grid-template-columns:minmax(0,1fr);align-content:center;box-sizing:border-box}
/* (the page's text colour, not the muted one: muted was 3.6:1 on the gradient's surface-3 end) */
/* too small for the name (a row's thumbnail): the plain tile a row without a picture shows */
.img-fallback.img-fallback-mini{font-size:0;padding:0;min-height:0;overflow:hidden}
svg.i{width:1em;height:1em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;
  stroke-linejoin:round;vertical-align:-.15em;flex:none}
/* a control's icon grows with its words whatever fixed size a page gives it (AE2: the "+" of
   "Create deck" stayed 18 px beside 28 px words; AD2: the lock of a locked Apply): a button, a tab,
   a fold's summary, or a label that works one (the Binder's "10 entries · …" fold, a search box's
   magnifier) */
:is(button, .btn, [role=tab], [role=button], summary, label) > svg.i{min-width:.85em;min-height:.85em}
/* a drop-down's item icons: one size, link or button (see .ctxmenu .i) */
.menu :is(a, button, .item) > svg.i{width:max(18px,1.2857em);height:max(18px,1.2857em);
  min-width:0;min-height:0;
  flex:none}
/* an on/off row's tick at the row's end while it is on (its own icon leads the row) */
:is(.menu,.ctxmenu) :is(a,button,.item) > svg.on-mark{margin-left:auto;color:var(--orange-text)}
@media (prefers-reduced-motion: reduce){ *{transition:none !important;animation:none !important} }

/* global toolbar (navbar): flat, 50px, links bold white turning orange */
.topbar{background:var(--navbar-bg);color:var(--navbar-text);position:sticky;top:0;z-index:7}
/* the bar grows with what it holds (loop pass 5, P9: at 200% its 70 px buttons ran 10 px past a
   50 px bar); --bar-room follows its drawn height (static/topbar.js) */
.topbar .wrap{display:flex;align-items:center;justify-content:space-between;gap:1rem;min-height:50px;
  max-width:none;padding:0 2rem}
.topbar .left,.topbar .right{display:flex;align-items:center;gap:.25rem;min-width:0}
.brand{display:inline-flex;align-items:center;gap:.5rem;color:var(--navbar-text);text-decoration:none;
  font-weight:900;font-size:1.15rem;letter-spacing:.01em;white-space:nowrap;margin-right:.75rem}
.brand:hover{color:var(--orange)}
/* the brand mark is the site icon's art (static/gateway-icon.svg): an orange card on a dark tile */
.brand .mark{width:max(25px,1.7857rem);height:max(25px,1.7857rem);border-radius:5px;background:#1c1f26;
  display:inline-flex;
  align-items:center;justify-content:center;color:var(--orange);flex:none;
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.18)}
.brand .mark svg{width:100%;height:100%;stroke-width:2.4}
.topbar nav{display:flex;align-items:center;gap:.25rem}
.topbar nav a,.topbar nav summary,.topbar nav button{display:inline-flex;align-items:center;gap:.4rem;
  height:40px;padding:0 .7rem;margin:0;color:var(--navbar-text);background:transparent;border:0;
  border-radius:var(--radius);text-decoration:none;font:inherit;font-weight:700;font-size:1rem;
  cursor:pointer;white-space:nowrap;transition:color .2s ease}
.topbar nav a:hover,.topbar nav a:focus-visible,.topbar nav summary:hover,.topbar nav button:hover{
  color:var(--orange);background:transparent}
.topbar nav a[aria-current=page]{color:var(--orange)}
.topbar nav form{display:inline;margin:0}
/* the top bar's picture, logo and counts grow with the text, as the bell does (UI-STANDARD Icons;
   loop pass 4, A13: the avatar, the logo and the "15" stayed their 100% size at 200%) */
.topbar .icon-btn{width:max(40px,min(2.8571rem,6.25vw));min-width:40px;padding:0;justify-content:center;
  font-size:1.2rem}
.topbar .icon-btn img.av{width:max(28px,2rem);height:max(28px,2rem);border-radius:50%;object-fit:cover;
  display:block}
/* the Account button holds its picture with 4 px each side, so the grown picture never runs out
   of it onto the bell (loop pass 5, P9: at 200% the 56 px picture touched the bell) */
.topbar .icon-btn.acct:has(> img.av){min-width:calc(max(28px,2rem) + 8px)}
/* the bell with Archidekt's unseen count (static/bell.js), between the search and the picture */
.topbar .bell{position:relative;border-radius:50%}
.topbar .bell svg.i{width:max(22px,1.5714em);height:max(22px,1.5714em)}
.topbar .bell .n{position:absolute;top:1px;right:0;min-width:max(18px,1.2857rem);height:max(18px,1.2857rem);
  border-radius:999px;
  background:var(--orange);color:var(--on-orange);font-size:.72rem;font-weight:900;line-height:max(18px,1.2857rem);
  text-align:center;padding:0 4px;font-style:normal;box-sizing:border-box}
.topbar .bell .n[hidden]{display:none}

/* dropdown menus (details/summary, no script): phatDropdown trigger + menu panel. The panel
   styling is the shared .menu class, so a script-made menu (the deck page's card menu) looks the
   same; details.dd only adds where its panel sits. */
/* a row of buttons that would leave one alone on its last line, as an even grid (static/feedback.js) */
.even-rows{display:grid!important;grid-template-columns:repeat(var(--even-cols,2),minmax(0,1fr))}
.even-rows .even-span{grid-column:1 / -1}
/* a page head's actions laid out in lines take the line under the title whole, as they did while
   they wrapped (static/feedback.js counts their columns in that line) */
.ui-head.phead > .acts:is(.even-rows,.fill-lines){flex:1 1 100%}
/* a row whose controls each sit on a line of their own: each takes the line (static/feedback.js) */
.fill-lines > :not(.sr-only){flex:1 1 100%!important;max-width:100%!important}
/* wrapped buttons too wide for an even grid: each line's buttons grow to fill it, whole words */
.grow-lines > :not(.sr-only){flex:1 1 auto!important;max-width:100%}
.grow-lines > :is(a,button,.btn):not(.sr-only){justify-content:center}
.fill-lines > :is(a,button,.btn):not(.sr-only){justify-content:center}
/* (a span holding one button; never a switch's parts, each its own width: a chart's Bar / Pie in a
   row of filled lines stacked its two short parts, loop pass 5, P19) */
.fill-lines > :is(span,form):not(.sr-only,.ui-seg,.sizeseg,.budget,.segc) > :is(.btn,button){width:100%;
  justify-content:center}
/* a switch given its line shares it out among its parts, as the bottom bar's tabs do */
.fill-lines > :is(.ui-seg,.sizeseg,.budget,.segc):not(.seg-col) > :is(button,label){flex:1 1 0;
  min-width:max-content}
/* (a button's words stay on one line, UI-STD Buttons: where they do not fit a cell the row keeps its
   wrapped layout, static/feedback.js; loop pass 1, P6.1) */
.even-rows > :is(a,button,summary,details,.btn):not(.sr-only),.even-rows > form > :is(button,.btn){width:100%;
  min-width:0;margin:0;justify-content:center;white-space:nowrap}
details.dd{position:relative;margin:0}
details.dd > summary{list-style:none;cursor:pointer;user-select:none}
details.dd > summary::-webkit-details-marker{display:none}
/* A closed drop-down's panel takes no room: Chromium lays out a closed details' content (hidden
   from view), so a fixed More sheet off to the side widened a phone's page */
details.dd:not([open]) > .menu{display:none}
.menu{z-index:30;min-width:200px;
  background:var(--surface-2);border-radius:var(--radius-panel);box-shadow:var(--shadow);padding:.25rem 0;
  display:flex;flex-direction:column}
/* An absolute panel hanging from a small button would shrink to its min-width and wrap even short
   items ("Change printing"): it takes its content's width instead, capped so a long item still
   wraps inside a phone's window (and a desktop menu never runs half the screen wide). */
details.dd .menu{position:absolute;top:calc(100% + .25rem);right:0;width:max-content;
  max-width:min(30rem,calc(100vw - 16px))}
details.dd .menu.left{left:0;right:auto}
/* the account menu ends above a phone's bottom tab bar, and scrolls on a short screen */
details.dd .menu.acct{max-height:calc(100vh - var(--bar-room,60px) - var(--tab-room,0px));
  max-height:calc(100dvh - var(--bar-room,60px) - var(--tab-room,0px));overflow-y:auto;
  overscroll-behavior:contain}
/* Each item rule is written twice, plain and under details.dd: inside the top bar the plain
   .menu rule would lose to .topbar nav a (the bar's white text, 40px, bold) and the account
   menu's links would be white on the light theme's menu. */
.menu a,.menu button,.menu .item,details.dd .menu a,details.dd .menu button,details.dd .menu .item{
  display:flex;align-items:center;gap:.6rem;
  min-height:35px;padding:0 1rem;margin:0;width:100%;background:transparent;border:0;border-radius:0;
  color:var(--text);text-decoration:none;font:inherit;font-weight:400;font-size:1rem;cursor:pointer;
  text-align:left;white-space:nowrap;justify-content:flex-start;height:auto}
/* An item carrying a member's text (a category name) wraps inside the panel instead of widening
   it past the window (a 51-character unbroken category name at 320 px, for one). */
details.dd .menu a,details.dd .menu button{white-space:normal;overflow-wrap:break-word;min-width:0}
.menu a:hover,.menu button:hover,.menu a:focus-visible,.menu button:focus-visible,
details.dd .menu a:hover,details.dd .menu button:hover,details.dd .menu a:focus-visible,
details.dd .menu button:focus-visible{background:var(--border);color:var(--text)}
.menu button:disabled,details.dd .menu button:disabled{color:var(--text-muted);cursor:default;
  background:transparent}
.menu .sep{height:1px;background:var(--border);margin:.25rem 0}
.menu a.danger,.menu button.danger,details.dd .menu a.danger,details.dd .menu button.danger{
  color:var(--danger-text);background:transparent;border:0}
.menu button.danger:hover,.menu button.danger:focus-visible,details.dd .menu button.danger:hover,
details.dd .menu button.danger:focus-visible{background:var(--border);color:var(--danger-text)}
.menu .head{padding:.4rem 1rem .2rem;font-size:.8rem;font-weight:700;color:var(--menu-head);
  text-transform:uppercase;letter-spacing:.04em;overflow-wrap:break-word}
.menu .head.who{text-transform:none;letter-spacing:0;font-weight:400;font-size:.86rem;
  padding:.5rem 1rem .4rem;border-bottom:1px solid var(--border);margin-bottom:.25rem;
  overflow-wrap:break-word;max-width:18rem}
.menu .head.who b{color:var(--text)}
/* F10: the signed-out Sign in is plain (the page's own button is the one orange), 44 px on touch */
.topbar .signin{height:34px;min-height:34px;padding:0 .9rem;background:var(--surface);
  border-color:var(--border);color:var(--text);white-space:nowrap}
.topbar .signin:hover{background:var(--surface-2);color:var(--text)}
.topbar .signin{height:var(--ctl);min-height:var(--ctl)}
/* its side padding gives way on a narrow phone at large text, so the brand's mark (which grows with
   the text, loop pass 5, P9) keeps its room beside it (320 px at 200%: the mark ran 10 px under it) */
.topbar .signin{padding-inline:max(8px, min(.9rem, 4vw))}
.menu form{margin:0;display:contents}
/* the chosen theme: --orange-text would be 4.0:1 on the light menu */
.menu .on,details.dd .menu .on{color:var(--toolbar-active);font-weight:700}
/* a dropdown trigger styled like phatDropdown: bordered, 39px, orange chevron, label floating above */
.field{position:relative;display:flex;flex-direction:column;gap:.3rem;min-width:0}
.field > label,.field > .lbl{font-weight:700;margin:0;font-size:1rem}
.dd-trigger,details.dd > summary.dd-trigger{display:flex;align-items:center;justify-content:space-between;
  gap:.5rem;height:var(--ctl);min-width:140px;padding:0 .75rem 0 1rem;border-radius:var(--radius);
  border:1px solid var(--control-border);background:var(--surface);color:var(--text);font-weight:400;
  transition:background-color .2s ease-in-out}
.dd-trigger:hover,details.dd > summary.dd-trigger:hover{background:var(--surface-2)}
.dd-trigger .chev{color:var(--orange);font-size:.8rem}
.dd-trigger .ic{color:var(--orange);margin-right:.25rem}
details.dd[open] > summary.dd-trigger{border-color:var(--orange)}

/* the side gutters (1rem, 14 px) stop at 16 px when the text is enlarged: at 200% text on a 360 px
   phone a 12-letter word of a heading needs the 4 px a gutter of 28 px took (re-audit N02); a
   full-bleed element spans them with var(--gutter) */
:root{--gutter:min(1rem,16px)}
/* an element marked hidden is never drawn, whatever display its own rules give it (0.7.47 polish:
   the deck banner's hidden "Est unknown" showed, its span's inline-block beating [hidden]) */
[hidden]{display:none!important}
/* a heading's or a label's hyphenated word as one piece on its line (static/topbar.js, loop pass 4,
   A1): it breaks at its hyphen only when it alone is wider than the line. A line may break on
   either side of its box whatever the space there is, so where the word beside it would be left
   alone on the last line the script takes that word into the box (pass-4 answer Q5) */
.hyw{display:inline-block;max-width:100%}
.wrap{width:100%;max-width:52rem;margin:0 auto;padding:0 var(--gutter)}
main.wrap{flex:1;padding:var(--main-top,1rem) var(--gutter) 3rem;container-type:inline-size}
/* a word breaks inside only when it alone is wider than its whole line: "break-word" everywhere,
   never "anywhere" (loop pass 4, A1: anywhere lets a flex or grid box squeeze a word that fits its
   row to a letter a line, "Sampl / e", "Cultiv / ating"). A box that may be narrower than its
   longest word sets min-width:0 (or a minmax(0,..) track), so it still never pushes the page wider
   than the screen (re-audit N02) */
/* a heading follows the viewport at large text (10vw: 2rem at 14px up from 280px wide), so a
   word such as "Preconstructed" stays whole on a phone at 200% text instead of breaking inside.
   Never hyphens:auto: a browser's line breaker is greedy and hyphenates a word that would have
   fitted the next line whole ("snap-shots", "ad-mins" at 100% on a 320 px phone; sweep P-1), so
   the only break inside a word is the bare one of a word wider than its whole line */
/* The type roles (docs/UI-STANDARD.md): one page title, one section heading, one sub-heading, on
   every page. A page never sizes these itself; tests/ui_cohesion.py counts the looks. */
h1{font-size:min(2rem,10vw);font-weight:700;line-height:1.2;margin:0 0 .75rem;overflow-wrap:break-word}
h2{font-size:min(1.2rem,6vw);font-weight:700;line-height:1.3;margin:0 0 .5rem;overflow-wrap:break-word}
h2:not(:first-child){margin-top:1.5rem}
h3{font-size:1.05rem;font-weight:700;margin:.5rem 0 .4rem;overflow-wrap:break-word}
/* a group label over an inset grouped list (Account, Binder, Install): small capitals */
h2.ui-group,.ui-group{margin:0 0 .4rem .9rem;font-size:.8rem;font-weight:700;line-height:1.3;
  text-transform:uppercase;letter-spacing:.04em;color:var(--menu-head)}
h4{font-size:1rem;font-weight:700;margin:0}
p{margin:.5rem 0}
details.identity{margin:.6rem 0}details.identity dd{overflow-wrap:break-word}
.muted{color:var(--text-muted)} .small{font-size:.86rem} .b{font-weight:700} .orange{color:var(--orange-text)}
ul.plain{list-style:none;margin:0;padding:0}

/* panels (Archidekt: 3px radius, 1px border, light-background, no shadow) */
.card,.panel{background:var(--surface);border:1px solid var(--card-border);border-radius:var(--radius-panel);
  padding:1rem var(--gutter);margin:0 0 1rem}  /* the sides as the page's gutters, see .wrap */
.card > :first-child,.panel > :first-child{margin-top:0}
.card > :last-child,.panel > :last-child{margin-bottom:0}
.panel h2,.card h2{font-size:min(1.2rem,6vw)}
/* the install page's QR code: dark on white in both themes; not on a phone, which is already there */
.qr-code svg{display:block;background:#fff;border-radius:var(--radius)}
@media (hover:none) and (pointer:coarse){.qr-desk{display:none}}
code,pre{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace}
code{font-size:.92em;background:var(--surface-2);padding:.1rem .4rem;border-radius:3px;
  overflow-wrap:break-word}
/* a link inside a sentence is plain underlined text, also where its words are an address in code
   (owner's pass-4 answer Q6, loop pass 5, P42: Guided setup's install.md address on a grey capsule,
   its underline running under the capsule's sides): the code's monospace stays, its capsule goes */
:is(p,li,dd,td,.hint,.ui-sub) a > code{background:none;padding:0;border-radius:0}
pre{font-size:.86rem;line-height:1.5;background:var(--bg);border:1px solid var(--border-soft);
  border-radius:var(--radius);padding:.75rem .9rem;margin:.5rem 0;overflow:auto;white-space:pre-wrap;
  overflow-wrap:break-word}

/* forms: phatInput / phatButton */
label{display:block;margin:.9rem 0 .3rem;font-weight:700}
input:not([type]),input[type=text],input[type=password],input[type=email],input[type=search],input[type=number],
/* height:auto from 44 px: the box grows with its text (at 200% a fixed 44 px box left the words
   touching its edges, confirmation AD3) */
/* the sides give way on a very narrow box (320 px with the browser's text doubled), so a hint
   fits: 1rem at every usual size */
input[type=url],select{width:100%;height:auto;min-height:var(--ctl);padding:.3em min(1rem,4vw);font:inherit;
  border-radius:var(--radius);
  border:1px solid var(--control-border);background:var(--surface);color:var(--text);
  transition:background-color .2s ease-in-out}
/* a field inside a <label> keeps its normal weight: only the label's own text is bold */
label input,label textarea,label select,label .msel-btn{font-weight:400}
select{appearance:none;-webkit-appearance:none;padding-right:2rem;cursor:pointer;
  background-image:url(/static/chevron.svg);
  background-repeat:no-repeat;background-position:right .75rem center;
    background-size:max(10px,.7143em) max(6px,.4286em)}
input[type=number]{padding-right:.5rem}
textarea{width:100%;min-height:8rem;padding:.5rem .75rem;font:inherit;font-size:.95rem;line-height:1.45;
  border-radius:var(--radius);border:1px solid var(--control-border);background:var(--surface);
  color:var(--text);resize:vertical}
input:focus,textarea:focus,select:focus{outline:2px solid var(--focus);outline-offset:1px;
  border-color:var(--orange)}
/* themed dropdown lists (static/select.js): the native select is kept for the form and for scripts
   but sits off-screen; the button in its place looks like the closed select, and the open list is
   the shared .menu panel (a bottom sheet under 600px or with a coarse pointer). The .menu button
   rules would restyle a trigger inside a menu panel (the collection's row details), hence the
   doubled selector. */
select.msel-native{position:absolute!important;width:1px!important;height:1px!important;
  min-height:0!important;margin:-1px!important;padding:0!important;border:0;overflow:hidden;clip:rect(0,0,0,0);opacity:0;pointer-events:none;
  flex:none!important}
.msel-btn,.menu button.msel-btn,details.dd .menu button.msel-btn{display:flex;align-items:center;
  justify-content:flex-start;gap:0;width:100%;
  height:auto;min-height:var(--ctl);margin:0;padding:.3em calc(.75rem + max(18px,1.2857em)) .3em 1rem;
    font:inherit;
  font-size:1rem;font-weight:400;
  text-align:left;white-space:nowrap;border-radius:var(--radius);border:1px solid var(--control-border);
  color:var(--text);cursor:pointer;background-color:var(--surface);background-image:url(/static/chevron.svg);
  background-repeat:no-repeat;background-position:right .75rem center;
    background-size:max(10px,.7143em) max(6px,.4286em);
  transition:background-color .2s ease-in-out}
.msel-btn:hover,.menu button.msel-btn:hover,details.dd .menu button.msel-btn:hover{
  background-color:var(--surface-2);background-image:url(/static/chevron.svg);color:var(--text);
  /* button:hover's shorthand would reset these: the chevron stays one, at the right */
  background-repeat:no-repeat;background-position:right .75rem center;
    background-size:max(10px,.7143em) max(6px,.4286em)}
.msel-btn:focus-visible,.menu button.msel-btn:focus-visible,details.dd .menu button.msel-btn:focus-visible{
  outline:2px solid var(--focus);outline-offset:1px;
  border-color:var(--orange);background-color:var(--surface)}
.msel-btn[aria-expanded=true]{border-color:var(--orange)}
/* A form inside a dropdown (a collection row's Details) keeps its primary Save button: the menu
   item rule above would otherwise strip its colour, border and radius. */
details.dd .menu .actions button.primary{background:var(--orange);border:1px solid var(--orange);
  color:var(--on-orange);border-radius:var(--radius);justify-content:center;height:var(--ctl);
  min-height:var(--ctl);font-weight:600}
details.dd .menu .actions button.primary:hover,details.dd .menu .actions button.primary:focus-visible{
  background:var(--orange);color:var(--on-orange);filter:brightness(1.08)}
.msel-btn:active:not(:disabled){transform:none;filter:none}
/* the chosen value shows in full: where the box is narrower it wraps between words, never cut
   behind "…" (the owner's pass-4 answer Q3: no ellipsis hiding content; a row of selects wraps
   whole controls first, loop round #11) */
.msel-btn .msel-txt{flex:1 1 auto;min-width:0;white-space:normal;overflow-wrap:break-word;line-height:1.25}
/* above every panel or dialog a list can open from (the card search Filters panel is 80, the add
   sheet 90): the sheet's dim background must cover the panel, or a tap above the sheet reaches it */
.msel-list{position:fixed;z-index:200;max-width:calc(100vw - 1rem);overflow:auto;overscroll-behavior:contain;
  border:1px solid var(--border)}
.msel-list [role=option]{min-height:40px;white-space:normal;overflow-wrap:break-word;padding:.3rem 1rem}
/* the current option: its orange words (--toolbar-active) need the softer fill for 4.5:1 in both
   themes (on --border they were 3.7:1 light, 2.6:1 dark); the 3 px orange bar says "current" on
   its own, so a row the mouse hovers (the menu's --border) never reads as a second current row */
.msel-list [role=option][aria-selected=true]{background:var(--border-soft);
  box-shadow:inset 3px 0 0 var(--orange)}
.msel-list .head.title{padding:.6rem 1rem .4rem;font-size:.9rem}
.msel-scrim{position:fixed;inset:0;z-index:199;background:var(--scrim)}
.msel-list.sheet{left:0;right:0;bottom:0;top:auto;width:auto;max-width:none;max-height:min(70vh,70dvh);
  min-width:0;border-radius:var(--radius-sheet) var(--radius-sheet) 0 0;border-bottom:0;
  padding:.5rem 0 calc(.5rem + env(safe-area-inset-bottom));animation:mselup .15s ease-out}
.msel-list.sheet [role=option]{min-height:var(--ctl)}
@keyframes mselup{from{transform:translateY(12px)}to{transform:none}}
@media (prefers-reduced-motion:reduce){ .msel-list.sheet{animation:none} }
/* file pickers (static/filepick.js): a themed Choose a file button and the chosen name; the input is
   off-screen but keeps the keyboard (Tab reaches it, Enter or Space opens the system's picker) */
.filepick{display:flex;flex-direction:row;flex-wrap:wrap;align-items:center;justify-content:flex-start;
  gap:.4rem .75rem}
.filepick > .lbl{flex:0 0 100%}
.filepick > label.filebtn{display:inline-flex;margin:0;font-weight:400;cursor:pointer}
.filepick .filebtn input{position:absolute;width:1px;height:1px;min-height:0;margin:-1px;padding:0;border:0;
  overflow:hidden;clip:rect(0,0,0,0)}
.filepick .filebtn input:focus-visible + .btn{outline:2px solid var(--focus);outline-offset:1px;
  border-color:var(--orange)}
.filepick .fname{color:var(--text-muted);min-width:0;overflow-wrap:break-word}
input::placeholder,textarea::placeholder{color:var(--text-muted);opacity:1}
.check{display:flex;align-items:center;gap:.6rem;margin:.5rem 0;font-weight:400;min-height:2rem;
  cursor:pointer}
/* every tick box is themed (never the browser's blue): a bordered square, orange with our own
   check when on (static/check.svg, so the page's image policy stays 'self') */
input[type=checkbox]{appearance:none;-webkit-appearance:none;width:1.15rem;height:1.15rem;margin:0;flex:none;
  border:1px solid var(--control-border);border-radius:3px;background:var(--surface) center/80% no-repeat;
  cursor:pointer;vertical-align:-.2em;display:inline-block;transition:background-color .15s}
input[type=checkbox]:checked{background-color:var(--orange-ctl);border-color:var(--orange-ctl);
  background-image:url(/static/check.svg)}
input[type=checkbox]:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
input[type=checkbox]:disabled{opacity:.5;cursor:default}
label:has(> input[type=checkbox]){display:inline-flex;align-items:center;gap:.5rem;font-weight:400;
  cursor:pointer}
.check input{width:1.15rem;height:1.15rem;margin:0}
input[type=radio]{appearance:none;-webkit-appearance:none;width:1.15rem;height:1.15rem;margin:0;flex:none;
  border:1px solid var(--control-border);border-radius:50%;background:var(--surface);cursor:pointer;
  display:inline-block;vertical-align:-.2em}
input[type=radio]:checked{border:.35rem solid var(--orange-ctl);background:var(--surface)}
input[type=radio]:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
/* a choice with a description under its label: the dot sits level with the label's first line */
.check.mode{align-items:flex-start}
.check.mode input{margin-top:.15rem}
/* Disclosure controls (the owner, 10-25: never bare blue text): a Details drop-down or a Show all is a
   grey capsule with its words and a chevron that turns when open, 36px inside a 44px tap area.
   summary.fold-btn is the capsule as a fold's own summary; .disc is the same capsule inside a
   summary that holds more (a heading, a count); .disc.round is its icon-only form for a tight row. */
.disc,details > summary.fold-btn{list-style:none;cursor:pointer;display:inline-flex;align-items:center;
  gap:8px;box-sizing:border-box;max-width:100%;min-height:var(--ctl);margin:0;padding:6px 14px;
  border:4px solid transparent;border-radius:22px;background:var(--surface-2) padding-box;
  color:var(--text);font-weight:600;font-size:.9rem;line-height:1.2;text-align:left;
  -webkit-user-select:none;user-select:none}
details > summary.fold-btn{margin-inline-start:-4px} /* the capsule's edge lines up with the text */
/* a heading as the capsule's words keeps its longest word whole: the capsule grows to it */
details > summary.fold-btn > h2{overflow-wrap:break-word;min-width:0}
details > summary.fold-btn::-webkit-details-marker{display:none}
/* the chevron grows with the words (polish AG1: 6 px beside 29 px words at 200% text): 6 px and
   a 2 px line up to about 100% text */
.disc::after,details > summary.fold-btn::after{content:"";flex:none;width:max(6px, .36em);
  height:max(6px, .36em);margin-left:auto;border:solid currentColor;
  border-width:0 max(2px, .12em) max(2px, .12em) 0;
  transform:translateY(min(-2px, -.15em)) rotate(45deg);transition:transform .15s}
[open] > summary .disc::after,details[open] > summary.fold-btn::after{
  transform:translateY(max(2px, .15em)) rotate(-135deg)}
.disc{gap:6px;padding:6px 10px} /* beside a count: a little narrower, so it stays on the line */
.disc.round{width:var(--ctl);padding:0;justify-content:center}
.disc.round::after{margin:0}
summary:hover .disc,details > summary.fold-btn:hover{background:var(--surface-3) padding-box}
summary:focus-visible .disc,details > summary.fold-btn:focus-visible{outline:2px solid var(--focus);
  outline-offset:-2px}
details > summary.fold-btn svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none}
/* at large text the capsule's sides give way to its words (its icon and chevron grow with them,
   AE2, AG1): 14 px up to 100% text, 8 px from about 200%, so a long word ("archidekt.com:") keeps
   its line at 320 px */
details > summary.fold-btn{padding-inline:min(14px, max(8px, calc(22px - .5em)))}
/* Account › Approval mode: a tight list, one row per mode (radio and name) with the same fixed
   padding, its meaning in a fold opened by the chevron at the row's end. The radio, the name and
   the chevron share the first line at any text size; the fold's text lines up with the name. */
.mode-list{border:1px solid var(--card-border);border-radius:var(--radius-panel);margin:.75rem 0}
.mode-opt{position:relative;border-top:1px solid var(--border);background-clip:padding-box}
.mode-opt:first-child{border-top:0}
.mode-opt:has(input:checked){background-color:var(--orange-tint)}
.mode-pick{display:flex;align-items:flex-start;gap:10px;margin:0;padding:12px 48px 12px 14px;
  min-height:var(--ctl);font-weight:700;line-height:1.35;cursor:pointer}
.mode-pick input[type=radio]{font-size:inherit;margin-top:calc((1.35em - 1.15rem) / 2)}
.mode-opt.off .mode-pick{color:var(--text-muted);cursor:default}
details.mode-info > summary{position:absolute;right:2px;top:max(0px,calc(12px + .675em - 22px));
  width:var(--ctl);height:var(--ctl);display:grid;place-items:center;list-style:none;cursor:pointer;
  color:var(--text);border-radius:var(--radius)}
details.mode-info > summary::-webkit-details-marker{display:none}
details.mode-info > summary:focus-visible{outline:0}
.mode-body{margin:-4px 0 0;padding:0 16px 14px 46px;line-height:1.45;font-size:.95rem;color:var(--text)}
.mode-body p{margin:0 0 .45rem}
.mode-body ul{margin:-.2rem 0 .55rem;padding-left:1.1rem}
.mode-body li{margin:.15rem 0}
.mode-body > :last-child{margin-bottom:0}
.mode-body p.warn{margin-top:.6rem;padding:8px 12px;border-left:3px solid var(--orange);
  background:var(--surface);border-radius:var(--radius)}
/* On a phone the list runs to the card's edges and the gutters round the name are tighter, so a
   mode's name keeps its one row at 344px (a folded Fold) as well as at 390px with the chevron's
   full 44px. The row stays a 44px tap target, and at 200% text the name may wrap — nothing
   scrolls sideways. */
@media (max-width:599.98px){
  .mode-list{margin-inline:calc(-1 * var(--gutter));border-left:0;border-right:0;border-radius:0}
  .mode-pick{gap:8px;padding:13px 44px 13px 12px;font-size:.84rem}
  details.mode-info > summary{right:0;width:var(--ctl);top:max(0px,calc(13px + .6em - 22px))}
  .mode-body{padding:0 12px 14px 30px;font-size:.9rem}
}
/* toggle switch 40x20, orange when on */
.switch{position:relative;display:flex;align-items:center;gap:.6rem;cursor:pointer;font-weight:400;
  margin:.5rem 0;min-height:2rem}
.switch input{position:absolute;opacity:0;width:0;height:0}
/* off, the track takes the control edge colour and on the checked-control orange, so the white
   thumb stands out from the track at 3:1 or more in light and dark (owner's pass-4 answer Q13,
   WCAG 2.2 1.4.11; --surface-3 measured 1.7:1 and the light orange 2.4:1) */
/* the track and its thumb grow with the text, 40 x 20 px at 100% (loop pass 5, P2; UI-STANDARD
   Icons: max(Npx, N/14 em)) */
.switch .track{--tw:max(40px,2.8571em);--th:max(20px,1.4286em);width:var(--tw);height:var(--th);
  border-radius:var(--th);background:var(--control-border);position:relative;
  flex:none;transition:background-color .2s ease-in-out}
.switch .track::after{content:'';position:absolute;top:1px;left:1px;width:calc(var(--th) - 2px);
  height:calc(var(--th) - 2px);border-radius:50%;
  background:#fff;transition:transform .2s ease-in-out}
.switch input:checked + .track{background:var(--orange-ctl)}
.switch input:checked + .track::after{transform:translateX(calc(var(--tw) - var(--th)))}
.switch input:focus-visible + .track{outline:2px solid var(--focus);outline-offset:2px}
ol,ul:not([class]){padding-left:1.4rem} ol li,ul:not([class]) li{margin:.25rem 0}
/* a list numbered to 10 or more: its widest number ("10.") keeps inside the list's own room,
   never on the panel's edge (loop pass 4, settled item 41: the ChatGPT setup's steps 10-12) */
ol:has(> li:nth-child(10)){padding-left:2em}
button,.btn{display:inline-flex;align-items:center;justify-content:center;gap:.5rem;min-height:var(--ctl);
  margin:0;padding:.35rem 1rem;font:inherit;font-size:1rem;font-weight:700;text-align:center;cursor:pointer;
  -webkit-tap-highlight-color:transparent;touch-action:manipulation;
  border-radius:var(--radius);border:1px solid var(--control-border);background:var(--surface);
  color:var(--text);text-decoration:none;transition:background-color .2s ease-in-out,filter .2s ease-in-out}
/* a button a script hides stays hidden (inline-flex above would beat the browser's own rule) */
button[hidden],.btn[hidden]{display:none}
/* a label that wraps beside an icon keeps its lines against the icon, so the icon reads as part
   of the label and not as a mark apart from a centred block of words (final polish P-13) */
button:has(> svg),.btn:has(> svg){text-align:start}
button:hover,.btn:hover{background:var(--surface-2);color:var(--text)}
button:disabled,.btn[aria-disabled=true]{opacity:.5;cursor:default}
/* Every press shows at once: pressed look on touch, and a busy state while a form submits
   (static/feedback.js sets aria-busy on the button that sent it). */
button:active:not(:disabled),.btn:active{transform:translateY(1px);filter:brightness(.9)}
button[aria-busy=true],.btn[aria-busy=true]{cursor:progress;opacity:.75}
/* a list being filtered as you type dims at once (static/decks.js, static/precons.js) and the
   answer undims it; the dim never hides the list that is there */
#decks-list[aria-busy=true]:not(:empty),main[aria-busy=true] .pre-grp{opacity:.6;transition:opacity .15s}
button[aria-busy=true]::after,.btn[aria-busy=true]::after{content:'';width:.9em;height:.9em;flex:none}
/* The one progress spinner (ui.spinner, a busy button, a box that is loading): a Material-style arc
   that grows and shrinks as it turns, in CSS alone. It is drawn only while the run or load is going
   (the live status puts it there and takes it away), never on a timer. Under reduced motion the
   ring stays whole and pulses instead. */
.ui-spin,button[aria-busy=true]::after,.btn[aria-busy=true]::after,
.mtgbox .loading::before,.mtgbox .progress::before{box-sizing:border-box;display:inline-block;
  border-radius:50%;border:2px solid currentColor;
  animation:ui-spin-arc .8s infinite linear alternate,ui-spin-turn 1.6s infinite linear}
.ui-spin{width:1em;height:1em;flex:none;vertical-align:-.15em}
@keyframes ui-spin-arc{
  0%{clip-path:polygon(50% 50%,0 0,50% 0,50% 0,50% 0,50% 0,50% 0)}
  12.5%{clip-path:polygon(50% 50%,0 0,50% 0,100% 0,100% 0,100% 0,100% 0)}
  25%{clip-path:polygon(50% 50%,0 0,50% 0,100% 0,100% 100%,100% 100%,100% 100%)}
  50%{clip-path:polygon(50% 50%,0 0,50% 0,100% 0,100% 100%,50% 100%,0 100%)}
  62.5%{clip-path:polygon(50% 50%,100% 0,100% 0,100% 0,100% 100%,50% 100%,0 100%)}
  75%{clip-path:polygon(50% 50%,100% 100%,100% 100%,100% 100%,100% 100%,50% 100%,0 100%)}
  100%{clip-path:polygon(50% 50%,50% 100%,50% 100%,50% 100%,50% 100%,50% 100%,0 100%)}}
@keyframes ui-spin-turn{
  0%{transform:scaleY(1) rotate(0deg)}
  49.99%{transform:scaleY(1) rotate(135deg)}
  50%{transform:scaleY(-1) rotate(0deg)}
  100%{transform:scaleY(-1) rotate(-135deg)}}
@keyframes ui-spin-pulse{from{opacity:1}to{opacity:.3}}
@media (prefers-reduced-motion:reduce){
  /* the spinner pulses in place: no turning, no growing arc (over the page-wide animation:none) */
  .ui-spin,button[aria-busy=true]::after,.btn[aria-busy=true]::after,
  .mtgbox .loading::before,.mtgbox .progress::before{clip-path:none;transform:none;
    animation:ui-spin-pulse 1s infinite ease-in-out alternate !important}}
.btn-primary,button.primary{background:var(--orange);border-color:var(--orange);color:var(--on-orange)}
.btn-primary:hover,button.primary:hover{background:var(--orange);color:var(--on-orange);
  filter:brightness(1.1)}
button.danger,.btn-danger{background:var(--danger-fill);border-color:var(--danger-fill);color:#fff}
button.danger:hover,.btn-danger:hover{background:var(--danger-fill);color:#fff;filter:brightness(1.1)}
button.secondary,.btn-ghost{background:transparent;border-color:transparent}
/* A Show all or Show more button is the disclosure capsule (.disc) too (the owner, 10-25); its chevron
   turns once the list is open (aria-expanded). */
button.disc{min-height:var(--ctl);border:4px solid transparent;background:var(--surface-2) padding-box;
  color:var(--text);font-weight:600;font-size:.9rem;border-radius:22px}
button.disc:hover{background:var(--surface-3) padding-box;color:var(--text)}
button.disc[aria-expanded=true]::after{transform:translateY(2px) rotate(-135deg)}
button.disc:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
/* A row's ⋮ moved to the end of the line under its name (static/topbar.js wide-word: a deck tile,
   a Collection tile, a category heading; loop pass 5, P19): over that line's end, which keeps its
   room */
.ww-trail{position:absolute !important;top:var(--ww-t,0px) !important;right:var(--ww-r,0px) !important;
  left:auto !important;bottom:auto !important;margin:0 !important;transform:none !important;z-index:1}
.ww-room{padding-right:calc(var(--ctl-icon,44px) + .25rem) !important;box-sizing:border-box}
/* placed from its own row, so it moves with the row when the layout around it changes (a Stacks
   column count, a card model's list): placed from the page, it stayed behind over the cards */
:has(> .ww-trail){position:relative}
/* A long text folded to its first lines (.ui-fold, static/topbar.js: a deck's description; owner's
   pass-4 answer Q12): the last of them fade into the page, Show more under it opens the rest */
.ui-fold.folded{max-height:calc(var(--fold-lines,8) * 1.5em);overflow:hidden;
  -webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent)}
.ui-fold > :last-child{margin-bottom:0}
button.ui-fold-more{margin:.75rem 0 0}
button.ui-fold-more[hidden]{display:none}
button.secondary:hover,.btn-ghost:hover{background:var(--surface-2)}
.btn-lg,button.btn-lg{height:48px;padding:0 1.4rem;font-size:1.1rem}
button.mini{width:2.25rem;min-width:2.25rem;height:2.25rem;padding:0;font-size:1.1rem;line-height:1}
button.icon-only{width:var(--ctl);padding:0}
button.close.icon-only{line-height:1}
form{margin:0}
form > button,form .btn{margin-top:1rem}
button.thumbbtn{all:unset;display:block;cursor:pointer;line-height:0;border-radius:3px}
.exportblock .head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem;
  margin-top:1.25rem}
.exportblock .head h2{margin:0;min-width:0;flex:1 1 12em;overflow-wrap:break-word}
.exportblock textarea{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;
  font-size:.85rem}
button.thumbbtn:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.choice{display:flex;flex-direction:column;gap:.6rem;margin-top:1rem}
/* The three choices (Apply…, Reject…, Not now) sit in one row only from 800px: narrower than
   that the row would wrap and leave "Not now" alone on a second line, so they stack full width. */
.choice button,.choice .btn{margin-top:0;width:100%}
@media (min-width:800px){ .choice{flex-direction:row;align-items:center;flex-wrap:wrap}
  .choice button,.choice .btn{width:auto} }
.actions{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:1rem;align-items:center}
.actions .btn,.actions button,.actions form > button{margin-top:0}
.actions form{display:contents}
@media (max-width:600px){ main form > button:not(.mini):not(.inline){width:100%} }
@media (max-width:799.98px){ main .choice .btn{width:100%} }
/* one row of equal-height buttons at the end of a form; on phones they stack full width */
.form-actions{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-top:1rem}
.form-actions[hidden]{display:none}
.form-actions > button,.form-actions > .btn,.form-actions form > button{margin:0}
.form-actions form{display:contents}
.form-actions .status{margin:0 0 0 auto;color:var(--text-muted);font-size:.9rem}
@media (max-width:600px){ .form-actions > button:not(.mini),.form-actions > .btn,
  .form-actions form > button{width:100%} }

/* mana and rules-text symbols: own glyphs on Archidekt-coloured discs (sprite from mana.py) */
.mana{display:inline-flex;gap:2px;align-items:center;white-space:nowrap;vertical-align:middle}
.mana .sep{color:var(--text-muted);font-size:.8em;margin:0 .15em}
.pip{--pip:max(16px,1.15em);display:inline-flex;align-items:center;justify-content:center;
  width:var(--pip);height:var(--pip);border-radius:50%;
  color:#111;background:#cbc2bf;box-shadow:-1px 1px 0 rgba(0,0,0,.55);flex:none;vertical-align:-.2em;
  font-style:normal;line-height:1}
.pip svg{width:70%;height:70%;fill:currentColor;display:block}
/* the glyph is a share of its circle, so it grows with the text as the circle does */
.pip b{font-size:calc(var(--pip) * .625);font-weight:900;line-height:1.25}
.pip.big b{font-size:calc(var(--pip) * .5)}
.pip.sm{--pip:max(14px,1em);margin:0 1px}
.pip.sm b{font-size:calc(var(--pip) * .643)}
.pip-W{background:#f8f6d8} .pip-U{background:#c1d7e9} .pip-B{background:#bab1ab} .pip-R{background:#e49977}
.pip-G{background:#a3c095} .pip-C{background:#cbc2bf} .pip-g{background:#cbc2bf}
.pip-T,.pip-Q,.pip-E,.pip-P{background:#cbc2bf} .pip-S{background:#dfe8ee}
.pip.hy{background:linear-gradient(135deg,var(--h1) 50%,var(--h2) 50%)}
.pip-W.hy{--h1:#f8f6d8} .pip-U.hy{--h1:#c1d7e9} .pip-B.hy{--h1:#bab1ab} .pip-R.hy{--h1:#e49977}
.pip-G.hy{--h1:#a3c095}
.pip.hy[data-b=W]{--h2:#f8f6d8} .pip.hy[data-b=U]{--h2:#c1d7e9} .pip.hy[data-b=B]{--h2:#bab1ab}
.pip.hy[data-b=R]{--h2:#e49977} .pip.hy[data-b=G]{--h2:#a3c095}

/* typed suggestions (static/suggest.js): a listbox under the box, themed like the dropdown menus */
.suggest{position:relative;display:block;min-width:0}
.suggest > input{width:100%}
.suggest-list{position:absolute;top:calc(100% + 3px);left:0;right:0;z-index:70;margin:0;
  padding:.3rem 0;list-style:none;max-height:min(19rem,55vh);overflow:auto;overscroll-behavior:contain;
  background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);
  box-shadow:var(--shadow)}
.suggest-list li{display:block;padding:.55rem 1rem;cursor:pointer;line-height:1.3;overflow-wrap:break-word;
  font-weight:400}
.suggest-list li[aria-selected=true],.suggest-list li:hover{background:var(--surface-2)}
.suggest-list li[aria-selected=true]{box-shadow:inset 3px 0 0 var(--orange)}
.suggest-list li.none{color:var(--text-muted);cursor:default}
.suggest-list .rich{display:flex;align-items:center;gap:.6rem;min-width:0}
.suggest-list .rich .thumb{width:28px;height:39px;border-radius:2px;object-fit:cover;flex:none;
  background:var(--surface-2)}
.suggest-list .rich .txt{display:flex;flex-direction:column;min-width:0;gap:.1rem}
.suggest-list .rich .nm{display:flex;align-items:center;gap:.4rem;flex-wrap:wrap}
.suggest-list .rich .ty{font-size:.82rem;color:var(--text-muted);overflow-wrap:break-word}
.suggest-list mark{background:none;color:inherit;font-weight:700;text-decoration:underline;
  text-decoration-color:var(--orange);text-underline-offset:.15em}
/* the picker over a short list (static/suggest.js, data-suggest="list") reads as one: the select
   chevron in the box, finger-sized rows (44 px; roomier on a touch screen) */
.suggest > input[data-suggest=list]{padding-right:2.25rem;background-image:url(/static/chevron.svg);
  background-repeat:no-repeat;background-position:right .9rem center;
    background-size:max(10px,.7143em) max(6px,.4286em)}
.suggest-list.picklist li:not(.head){min-height:var(--ctl);padding-top:max(.55rem,calc((44px - 1.3em) / 2));
  padding-bottom:max(.55rem,calc((44px - 1.3em) / 2))}
.suggest-list.picklist li:not(.head){padding-top:.75rem;padding-bottom:.75rem}

/* badges, pills and notices */
.badge{display:inline-block;vertical-align:middle;padding:.125rem .5rem;border-radius:5px;font-size:.86rem;
  font-weight:700;line-height:1.4;background:#6b6b6b;color:#fff;max-width:100%;overflow-wrap:break-word}
.badge.ok{background:var(--green);color:var(--on-green)}
.badge.warn{background:var(--orange);color:var(--on-orange)}
.badge.danger{background:var(--danger-fill)}
.badge.info{background:#2a66c9}
/* A tag (a deck's or a card's tag, a list's word on a row): one look on every page
   (docs/UI-STANDARD.md). .pill is an older name for it. A component's own .chip (the card
   viewer's Legal in formats, the scan printing picker's finishes) is not a tag: it has its own
   look in its own sheet, and this rule does not reach it. */
/* A tag is never cut to "…" on any screen (owner's pass-4 answer Q3: names in full, wrapped): a
   tag longer than its row wraps at its spaces and stays a pill (the 12 px corner is the one-line
   pill's half height, so one line looks as before and two lines are a rounded box, not a blob).
   A word wider than the whole row breaks. */
.ui-tag,.pill{display:inline-block;min-height:24px;
  max-width:100%;padding:.15rem .55rem;border-radius:12px;border:0;background:var(--surface-2);
  color:var(--text);font-size:.82rem;font-weight:600;line-height:max(1.25em,calc(24px - .3rem));
  vertical-align:middle;white-space:normal;overflow-wrap:break-word}
.ui-tag > svg.i,.pill > svg.i{vertical-align:-.15em;margin-right:.25rem}
/* a review's summary is a sentence in a tag ("3 changes to your Archidekt account"): it wraps */
.summary-pills :is(.ui-tag,.pill){white-space:normal;overflow-wrap:break-word;line-height:1.25}
/* ... and a deck tile's tag wraps at its spaces as every tag does (deckpage.py's own sheet would
   break inside a word) */
ul.decklist .tags .pill.pill{overflow-wrap:break-word}
 /* a notice (F8): a tinted strip with a coloured left edge and no border of its own; info (the
   neutral grey: no blue on anything that is not a link, issue rule IR-15), ok (green), warn
   (orange) and error (red), the words in the strip's colour where that reads */
.notice{border:0;border-left:4px solid var(--text-muted);background:var(--surface-2);color:var(--text);
  border-radius:0 var(--radius) var(--radius) 0;padding:.7rem .9rem;margin:0 0 1rem;font-weight:700;
  overflow-wrap:break-word}
/* a notice laid out as a flex row with a button of its own (the held strips in the Binder's
   #col-notes) wraps, so the words keep the row and the button drops under them (audit B1). Only
   those: with wrap on every notice, the Binder's × strips (× first, then the words, as one flex
   item each) put the × alone on a row above the words (audit C1) */
.notice:has(> .btn){flex-wrap:wrap}
.notice.error{border-left-color:var(--red);background:var(--red-tint);color:var(--red-text)}
.notice.ok{border-left-color:var(--green);background:var(--green-tint);color:var(--green-text)}
.notice.warn{border-left-color:var(--orange);background:var(--orange-tint);color:var(--orange-text)}
.notice.info{border-left-color:var(--text-muted);background:var(--surface-2);color:var(--text)}
/* a draft put back (static/draft.js): the words and Discard on one line where they fit */
.notice.draft-note{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem;grid-column:1/-1}
.notice.draft-note .btn{margin:0;min-height:var(--ctl)}
/* why a page can't be read yet (busy.busy_body), under its strip, with the area's own page */
.busy-why{color:var(--text-muted);display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem}
.busy-why .btn{margin:0}
/* a link in a notice reads as one; a button in one (Try again on a held page, Show the changes on
   the deck check strip) keeps the button's own look (polish re-check P1) */
.notice a:not(.btn){color:inherit;text-decoration:underline}
/* a button in a notice never breaks a word (the notice's overflow-wrap:break-word broke "Try again"
   into "Try / agai / n" on a 412 px held Binder, polish re-check Q1) and goes under the words when
   they leave it no room on their line (the flex-wrap above), instead of the words being squeezed
   into a column beside a button that would not give (audit B1: 73 px at 360 px with 200% text).
   A label wider than the strip wraps at its spaces inside the strip, never out of it: nowrap put
   "Stop here and show what went in" 508 px wide at 200% text and the Binder scrolled sideways
   (audit C2); a short label such as Try again is narrower than any strip, so it stays one line */
.notice .btn{flex:none;max-width:100%;white-space:normal;overflow-wrap:normal}
/* a run still going (a deck's test): the spinner, the words and the capsule to its report in one row */
.notice.testing{border-left-color:var(--orange);display:flex;flex-wrap:wrap;align-items:center;
  gap:.35rem .6rem}
.notice.testing a.ui-cap{text-decoration:none}
.notice.strong{display:grid;grid-template-columns:auto 1fr;gap:.25rem .75rem;align-items:start;
  border-left:6px solid var(--orange);background:var(--orange-tint);padding:.9rem 1rem;font-size:1.02rem;
  font-weight:400;color:var(--text)}
.notice.strong::before{content:'!';grid-row:span 2;width:2rem;height:2rem;border-radius:50%;
  display:inline-flex;align-items:center;justify-content:center;font-weight:900;font-size:1.3rem;
  background:var(--orange);color:var(--on-orange)}
.notice.strong .lead{font-weight:900;color:var(--orange-text);font-size:1.1rem;margin:0}
.notice.strong p{margin:0}
.notice.disclosure{font-weight:400;color:var(--text);border-left-color:var(--orange);background:var(--surface)}
.disclosure h3{font-size:1rem;margin:.9rem 0 .3rem}
.disclosure ul{margin:0 0 .4rem;padding-left:1.25rem}
/* a long path such as /decks/{deck_id} breaks rather than widen the page (200% text on a phone) */
.disclosure li{margin:.2rem 0;line-height:1.45;overflow-wrap:break-word}
.disclosure p{margin:0 0 .4rem;overflow-wrap:break-word}
details.disclosure{margin:.75rem 0 0;border-top:1px solid var(--border);padding-top:.6rem}
/* the folded full detail inside the link-form disclosure (link_disclosure.form_html) */
details.disclosure-detail{margin:.6rem 0 0;border-top:1px solid var(--border);padding-top:.4rem}
.toast{position:fixed;right:2rem;bottom:2rem;z-index:20;width:350px;max-width:calc(100% - 2rem);
  border:1px solid var(--border);border-radius:var(--radius-sheet);background:var(--surface);padding:1rem;
  box-shadow:var(--shadow)}
.toast.error{border-color:var(--red)}
/* a toast stays above the phone's bottom tab bar (as .ui-bar does), and on a phone it spans the
   width so its Undo sits where the thumb is (0.7.46 audit QG-09) */
.has-tabbar .toast{bottom:calc(var(--tab-room,0px) + .75rem)}
@media (max-width:599.98px){
  .toast{right:.5rem;left:.5rem;width:auto;max-width:none}
  .has-tabbar .toast{bottom:calc(var(--tab-room,calc(max(56px,
  4rem) + env(safe-area-inset-bottom))) + .5rem)} }
/* a toast's × keeps the top right corner at every width: out of the flow, so a message with
   buttons (Undo, History) wraps under the text instead of pushing the × onto a line of its own
   (0.7.43: it wrapped at 810 px); the toast keeps the corner clear for it, 44 px wide on touch
   (in px: a phone's rem is 14 px) */
.toast:has(> .close){padding-right:calc(1rem + var(--ctl-icon))}
.toast > .close{position:absolute;top:.75rem;right:.75rem;margin:0}

/* key/value meta rows */
.meta{display:grid;grid-template-columns:max-content 1fr;gap:.3rem 1rem;margin:0 0 1rem;font-size:.93rem}
.meta dt{color:var(--text-muted);font-weight:700;margin:0} .meta dd{margin:0;overflow-wrap:break-word}
@media (max-width:420px){ .meta{grid-template-columns:1fr;gap:.1rem} .meta dd{margin-bottom:.4rem} }

/* row lists (proposals, history, activity, connected apps) */
.plist li{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap;min-height:var(--ctl);padding:.6rem 0;
  border-top:1px solid var(--surface-2)}
.plist li:first-child{border-top:0}
.plist .name{font-weight:700;flex:1 1 12rem;overflow-wrap:break-word}
.plist .when{color:var(--text-muted);font-size:.86rem}
.plist form{margin:0;display:inline}
.plist form button{margin:0;height:35px;padding:0 .7rem;width:auto}
/* Admin > Card models: the name and who added it on the left, every Remove button in one column,
   44 px tall; a long name breaks between words.
   Where the text has too little room (a phone at 200% text) Remove moves under it.
   The text's basis is in em, so it grows with the text. */
.plist.models li{flex-wrap:wrap}
.plist.models .model{display:flex;flex-direction:column;gap:.15rem;flex:1 1 12em;min-width:0}
.plist.models .name{flex:none;overflow-wrap:break-word}
.plist.models .model .small{overflow-wrap:break-word}
.plist.models form{flex:none;margin-left:auto}
.plist.models form button{height:auto;min-height:var(--ctl)}
/* Play more games under the Forge card: a 44px target, its words wrapping at 200% text */
.more-games button{height:auto;min-height:var(--ctl);max-width:100%;white-space:normal}
.more-games p{margin:.5rem 0 0}

"""
    + VIZ_CSS
    + """/* change list: the heart of the review page */
.summary{display:flex;flex-wrap:wrap;gap:.5rem;margin:0 0 .75rem}
.summary span{display:inline-block;padding:.25rem .65rem;border-radius:var(--radius);font-weight:700;
  font-size:.9rem;background:var(--surface-2);border:1px solid var(--border-soft)}
.summary .add{color:var(--green-text);border-color:var(--green);background:var(--green-tint)}
.summary .del{color:var(--red-text);border-color:var(--red);background:var(--red-tint)}
.summary .chg{color:var(--orange-text);border-color:var(--orange);background:var(--orange-tint)}
/* the labels share one column as wide as the longest (two words such as Commander bracket stay on
   one line beside the change), at least 6.8rem; each row takes it as a subgrid */
ul.changes{list-style:none;margin:0 0 .75rem;padding:0;border:1px solid var(--border);
  border-radius:var(--radius-panel);overflow:hidden;container-type:inline-size;display:grid;
  grid-template-columns:minmax(6.8rem,max-content) minmax(0,1fr) auto}
.changes li{display:grid;grid-column:1/-1;grid-template-columns:subgrid;align-items:center;gap:.6rem;
  padding:.5rem .75rem;border-bottom:1px solid var(--border-soft);border-left:5px solid var(--border)}
.changes li:last-child{border-bottom:0}
/* the label reads as written ("Add", "Remove", "Change"), at every width: the phone undid an
   uppercase transform here, so the case changed with the screen (polish batch 3 N5) */
.changes .act{font-size:.78rem;font-weight:900;text-align:center;padding:.2rem .3rem;border-radius:3px;
  border:1px solid;min-width:0;overflow-wrap:break-word}
.changes .name{font-weight:700;font-size:1.05rem;overflow-wrap:break-word}
/* long text there (a new deck's or package's settings) wraps in its own column, never wider
   than about half the row: the name beside it keeps its width */
.changes .qty{font-weight:700;text-align:right;font-variant-numeric:tabular-nums;max-width:45cqi;
  overflow-wrap:break-word}
.changes .qty .was{color:var(--text-muted);font-weight:400;text-decoration:line-through}
.changes li.add{border-left-color:var(--green);background:var(--green-tint)}
.changes li.add .act,.changes li.add .qty{color:var(--green-text);border-color:var(--green)}
.changes li.del{border-left-color:var(--red);background:var(--red-tint)}
.changes li.del .act,.changes li.del .qty{color:var(--red-text);border-color:var(--red)}
.changes li.del .name{text-decoration:line-through;text-decoration-thickness:2px;
  text-decoration-color:var(--red)}
.changes li.del.qtychg .name{text-decoration:none}
.changes li.chg{border-left-color:var(--orange);background:var(--orange-tint)}
.changes li.chg .act,.changes li.chg .qty{color:var(--orange-text);border-color:var(--orange)}
.changes li.action .name{text-decoration:none;font-weight:700;display:flex;flex-direction:column;gap:.25rem}
.changes li.action .qty{white-space:normal;max-width:9rem}
.changes blockquote.said{margin:0;padding:.4rem .6rem;border-left:3px solid var(--border);
  background:var(--surface);color:var(--text);font-weight:400;white-space:pre-wrap;overflow-wrap:break-word}
@media (max-width:420px){
  ul.changes{grid-template-columns:minmax(6.8rem,max-content) minmax(0,1fr)}
  .changes li{gap:.35rem .6rem}
  .changes .qty{grid-column:2;text-align:left}
  /* an add or remove count (+1, -1) is short: it stays on the card's line, one line a row */
  .changes li.add,.changes li.del:not(.action){
    grid-template-columns:minmax(6.8rem,max-content) minmax(0,1fr) auto}
  .changes li.add .qty,.changes li.del:not(.action) .qty{grid-column:auto;text-align:right}
}
/* a list too narrow for the label beside the change (a small phone, or large text): the label goes
   above it, and the change has the whole row */
@container (max-width:22em){
  .changes li,.changes li.add,.changes li.del:not(.action){grid-template-columns:minmax(0,1fr) auto}
  .changes .act{grid-column:1/-1;justify-self:start}
  .changes .name{grid-column:1}
  .changes .qty{grid-column:2;text-align:right}
  .changes li.action .qty,.changes li.chg .qty{grid-column:1/-1;text-align:left}
}
details.raw{margin:.5rem 0 0}
.apply{margin-top:1rem;padding:1rem;border:2px solid var(--orange);border-radius:var(--radius-panel);
  background:var(--orange-tint)}
.apply h2{margin:0 0 .4rem;font-size:1.25rem;font-weight:900} .apply p{margin:0 0 .25rem}
.apply .choice{margin-top:.9rem}
/* on a phone Apply and Reject are a bar at the foot of the screen, above the tab bar, so they are
   on the first screen whatever the proposal's length (0.7.46 audit QG-13); the page's last lines
   can still scroll above it */
@media (max-width:599.98px){
  .apply form.guarded .choice{position:fixed;left:.5rem;right:.5rem;z-index:20;
    bottom:calc(var(--tab-room,calc(max(56px,4rem) + env(safe-area-inset-bottom))) + .5rem);
    margin:0;padding:.6rem .5rem;background:var(--surface);
    border:1px solid var(--card-border);border-radius:var(--radius-lg);box-shadow:var(--shadow)}
  body:not(.has-tabbar) .apply form.guarded .choice{bottom:calc(.5rem + env(safe-area-inset-bottom))}
  /* Not now stays in the bar, as at every other width (loop pass 4, A36: hidden at 360/412) */
  /* very large text: the bar would cover a third of the screen and the proposal with it, so it
     sits in the page instead (static/clickguard.js marks the form) */
  .apply form.guarded.tall .choice{position:static;margin:.9rem 0 0;padding:0;background:none;border:0;
    box-shadow:none}
  .apply form.guarded.tall .choice .btn-plain{display:inline-flex}
  /* the page's last lines scroll above the bar (its line over the buttons, A31, is the 1.75rem) */
  main.wrap:has(.apply form.guarded:not(.tall)){
    padding-bottom:calc(7.25rem + 5rem + env(safe-area-inset-bottom))}
  .has-tabbar main.wrap:has(.apply form.guarded:not(.tall)){
    padding-bottom:calc(7.25rem + 9rem + env(safe-area-inset-bottom))} }
/* Locked (until the click guard unlocks them), Apply and Reject keep their own look: the orange
   and the red, not faded, not outlined (a dashed outline read as disabled, re-audit N16); the lock
   is said beside them (.guard-hint, with the lock icon) until it opens. */
.apply form.guarded button[data-guard]:disabled{opacity:1;cursor:wait}
/* a locked button wears a small lock (final audit F09, polish A7): it goes the moment the guard
   opens, so the member sees that the next tap counts; the unlocking tap looks pressed meanwhile */
form.guarded button[data-guard] .lk{display:inline-flex;align-items:center;margin-right:.1rem}
/* the lock grows with its button's words (polish AD2: 14 px beside 32 px words at 200% text) */
form.guarded button[data-guard] .lk svg.i{width:max(14px, .9em);height:max(14px, .9em);flex:none}
form.guarded button[data-guard]:not(:disabled):not([aria-disabled=true]) .lk{display:none}
form.guarded.unlocking button[data-guard]{transform:scale(.97);filter:brightness(.9)}
/* the hint says what opens the lock on this kind of screen: a tap, or the mouse */
@media (hover:hover) and (pointer:fine){ .guard-hint .on-touch{display:none} }
@media not ((hover:hover) and (pointer:fine)){ .guard-hint .on-mouse{display:none} }
/* the lock icon, then the whole sentence as one text (clickguard.py wraps it in a span: as two
   flex items the words split into columns on a phone, polish R1); the icon centres on the first
   line, where the sentence starts */
/* what the buttons do opens their box, so a pinned box never covers it (loop pass 4, A31) */
form.guarded .choice .choice-lead{flex-basis:100%;width:100%;margin:0 0 calc(2px - .5rem);line-height:1.25}
form.guarded .choice .guard-hint{line-height:1.25}
form.guarded .choice .guard-hint{display:flex;align-items:flex-start;gap:.35rem;flex-basis:100%;width:100%;
  margin:0 0 .2rem}
form.guarded .choice .guard-hint[hidden]{display:none}
form.guarded .choice .guard-hint svg.i{width:max(16px, 1.15em);height:max(16px, 1.15em);flex:none;
  color:var(--orange-text);
  margin-top:calc((1lh - 16px) / 2)}
form.guarded .choice .guard-hint .t{min-width:0}
/* A tap on a locked button lands on its row instead (a disabled button takes no events, so the
   browser would move focus to the nearest focusable ancestor, <main tabindex=-1>, and scroll the
   page to it); static/clickguard.js then keeps focus where it was. */
form.guarded button[data-guard]:disabled{pointer-events:none}

/* consent page: who is asking, and where you end up */
.consent .ask{font-size:1.1rem;margin:0 0 .75rem}
.consent .who{display:flex;flex-direction:column;gap:.15rem;padding:.9rem 1rem;margin:0 0 1rem;
  border:1px solid var(--border);border-left:5px solid var(--orange);border-radius:var(--radius-panel);
  background:var(--surface-2)}
.consent .who .app{font-size:1.5rem;font-weight:900;line-height:1.2;overflow-wrap:break-word}
.consent .who .host{color:var(--text-muted);font-size:.93rem;overflow-wrap:break-word}
.consent .meta{font-size:1rem} .consent .meta code{font-size:1em}

/* companion layout: wide pages */
.wide .wrap{max-width:2300px}
/* One page column (docs/UI-STANDARD.md, loop round #1): a wide page's content is the same centred
   1200 px column as a list page's (main.wrap.ui-wide), so its title, toolbar and lists start
   where every other page's do and nothing shifts sideways from page to page. */
.wide main.wrap{max-width:1200px;padding-left:var(--gutter);padding-right:var(--gutter)}
/* Nothing grows past the column (C2 of the 0.7.48 round-2 review: a grid that reached out to a
   1920 px screen's edges started at its left edge with three tiles, and the deck page's card
   columns ran past its banner): on every screen the title, the toolbar and every list and grid sit
   in the one centred column, their edges in line. */

/* below 1024 px the links sit closer and a little smaller, so the search box keeps room for its
   whole placeholder beside an admin's eight links, in wide fonts too */
@media (max-width:1023.98px){ .topbar nav.site a{padding:0 .4rem;font-size:.93rem}
  .brand{margin-right:.25rem} }
/* and with large text (a raised font size, a text zoom) from 1024 px, while the bar is narrower
   than 68em: a font about 15% wider than Lato (DejaVu Sans, a monospace font) needs up to 65em
   for an admin's one row with the full-size links, and at most 57.5em with these, so the row
   fits until the links wrap at 58em (below; the wrapped rows keep the full size). At the normal
   size the bar is 91.4em at 1280 px, where the full-size links of an admin with a watchlist
   (nine) cut the brand's word, so the closer links stay until 100em (1400 px). */
@media (width >= 1024px){ @container topbar (58em <= width < 100em){
  body:not(.app) .topbar nav.site a{padding:0 .4rem;font-size:.93rem}
  body:not(.app) .topbar .brand{margin-right:.25rem} } }
/* The deck banner's Comments link matches its Like and Bookmark buttons: the control height. */
.banner .social a.soc,.banner .social button.soc{height:auto;min-height:var(--ctl)}
/* A control that carries text a member typed (a username in Follow, a folder's name) shrinks and
   ellipsises inside its row, with the whole text in its title, instead of widening the page (a
   40-character username, for one). A chip (a deck's category in the editor's chips) shows its
   whole name on more lines instead (polish, check on c246456a). */
.soc,.btn.soc,.addbox button.tchip,.chips button{max-width:100%;min-width:0}
.soc > span{min-width:0;overflow-wrap:break-word}
.addbox button.tchip{min-width:0;white-space:normal;overflow-wrap:break-word}
.social .confirm{max-width:100%;flex-wrap:wrap;min-width:0}
.social .confirm > span{min-width:0;overflow-wrap:break-word}
/* Touch screens: every control at least 44 px tall (the release's rule), including the small
   ones a mouse never minds: the editor's add-to chips, the deck page's category
   button and odds form, folded Details, the brand mark, list links, crumbs. */
  .addbox button.tchip,.popular a{min-height:var(--ctl)}
  .switch{min-height:var(--ctl);min-width:var(--ctl)}
  .odds form.oddsform select,.odds form.oddsform input,.odds form.oddsform button{min-height:var(--ctl);
    height:auto}
  /* kept a list item (a flex summary loses its native fold-out marker in Chromium); the padding
     and the minimum make the 44 px */
  details > summary{min-height:var(--ctl);padding:.6rem 0}
  .tabbar details.more > summary{padding:0}  /* the More tab has its own 56 px; padding would grow the bar */
  details.dd > summary.icon-only{min-height:var(--ctl);min-width:var(--ctl)}
  .topbar nav a,.topbar nav summary,.topbar nav button{height:var(--ctl)}
  /* the top bar's buttons grow with the text but share the window's width: never past a sixteenth
     of it (loop pass 4, root text at 200%: at 320 px five 70 px buttons ran over each other; at
     717 px in the app an 80 px Account button pushed the search field over the name) */
  .topbar{--ctl-bar:max(44px,min(var(--ctl),6.25vw))}
  .topbar .icon-btn{width:var(--ctl-bar)}
  .msel-list [role=option]{min-height:var(--ctl)}
  .check,.addbox form.addcard .go .foil{min-height:var(--ctl)}
  .reports-page a.rp-deck,.coll-totals a.ext{display:inline-flex;align-items:center;min-height:var(--ctl)}
  .guide .anchor{display:inline-flex;align-items:center;justify-content:center;min-width:var(--ctl);
    min-height:var(--ctl);
    margin-top:-.6rem;margin-bottom:-.6rem}
  /* (its line as tall as the control height, which grows with the text: a 44 px line in a 70 px
     brand at 200% held the mark at the bar's top edge; loop pass 5, P37) */
  .brand{min-height:var(--ctl);--brand-line:max(var(--ctl),1.35em)}
  /* on a phone the brand is its 25 px mark alone: the link Home stays 44 px wide (review F12);
     .topbar raises it over the later .brand{min-width:0} */
  /* (never narrower than its mark, which grows with the text: at 200% on a tablet the 50 px mark
     wrapped out of a 44 px brand and the logo was gone, on a Fold it stayed; loop pass 5, P37) */
  .topbar .brand{min-width:max(var(--ctl-bar),25px,1.7857rem);--brand-min:max(44px,1.7857rem)}
  .hrow a.kind,.hrow a.name,.proposals a.name,.report .crumbs a:not(.ui-cap),li > a.name{display:inline-block;
    padding:.6rem 0;min-height:var(--ctl);box-sizing:border-box}
  .banner .social a.soc,.banner .social button.soc{height:auto;min-height:var(--ctl)}
  /* :not(._) only raises specificity: the pages' own rules (same selectors, loaded later) set
     2rem and 30px and would otherwise win */
  .hrow details > summary:not(.fold-btn),.report details summary:not(.fold-btn){min-height:var(--ctl);
    display:flex;align-items:center}
  ul.rows .row:not(._){--rowh:44px}
/* A narrow window with a mouse (600 to 800 px, a half-width desktop window or an open Fold):
   the bar keeps its text links and drops the brand's word, so nothing runs under the account
   button and the page needs no sideways scroll. The word returns above 800 px. */
@media (min-width:600px) and (max-width:799.98px) and (hover:hover) and (pointer:fine){
  .topbar .brand .word{display:none} }
/* Where the bar has no text links (a phone, the app): the brand takes the room the account side
   leaves, and a long gateway name shortens the brand's word (an ellipsis). */
.topbar .left{flex:1 1 0}
.topbar nav.site{flex:none}
/* More ▾ on a computer: its groups (Find, Your cards) under the four places */
.topbar nav.site .navmore > summary.on{color:var(--orange)}
.topbar nav.site .navmore > summary span{font-size:.8em}
.topbar nav.site .navmore .menu{left:0;right:auto;min-width:14rem}
/* the rail's pages as links of their own, from TOPBAR_FULL_FROM (the query below) */
.topbar nav.site a.xtra{display:none;min-width:var(--ctl);justify-content:center}
/* the count of proposals waiting (Assistant), in the bell's orange */
.nb{display:inline-grid;place-items:center;min-width:max(18px,1.2857rem);min-height:max(18px,1.2857rem);height:auto;border-radius:999px;
  padding:0 5px;
  background:var(--orange);color:var(--on-orange);font-size:.72rem;font-weight:900;line-height:1;
  font-style:normal;box-sizing:border-box}
.topbar nav.site .nb{margin-left:.1rem}
.topbar .right{flex:0 1 auto}
.brand{min-width:0}
/* Where it has them (600 px and wider, not the app): the brand, the links and the account side
   are the bar's own flex items (.left only groups the brand and the links in the markup). The
   links never shrink. When the row is short, the brand's word gives way first (an ellipsis), then
   the search box, down to its 9rem; before even that is not enough, the links wrap (the container
   queries below). With .left{flex:1 1 0} the left side could shrink below its links, which then
   ran under the search box, so a click on History or Admin landed in the box. */
@media (min-width:600px){
  body:not(.app) .topbar .wrap{gap:.25rem}
  body:not(.app) .topbar .left{display:contents}
  body:not(.app) .topbar .brand{flex:0 1000 auto;min-width:var(--brand-min,max(25px,1.7857rem))}
  body:not(.app) .topbar .right{min-width:auto;margin-left:auto;padding-left:.75rem} }
/* The brand's word shows whole or not at all (final polish AC6: "MTG…" looked broken): it
   never shrinks, and where the row has no room for it, it wraps onto a second line inside the
   brand, 100px below the first, which the brand clips. The brand keeps its one line's height
   (--brand-line; 44px on a touch screen), and the empty ::before holds the first line at that
   height, so the mark stays in the middle with the word gone too. */
.brand .word{flex:0 0 auto;white-space:nowrap}
.topbar .brand{flex-wrap:wrap;row-gap:100px;overflow:hidden;height:var(--brand-line,max(25px,1.35em))}
.topbar .brand::before{content:"";width:0;margin-right:-.5rem;height:var(--brand-line,max(25px,1.35em))}
/* A font about 15% wider than Lato (DejaVu Sans) needs up to about 45em for an admin's links on
   one row at 600 to 899 px, so a bar wider than 42.5em (where they wrap, below) could still be
   too short for them. There the links wrap within the row (the bar grows) instead of running past
   the window, but only as the last resort: when the row is short, the brand's word gives way
   first, then the bar's right padding (the ::after, 2rem, as before, when the account button
   could sit nearer the edge), and only then do the links. Any shrink of the links at all would
   wrap them, so the brand's and the padding's shrink factors are large enough that the links'
   share stays under a pixel's 1/64 while either can still give way. */
@media (min-width:600px) and (max-width:899.98px) and (not ((pointer:coarse) or (hover:none))){
  body:not(.app) .topbar .wrap{height:auto;min-height:50px;padding-right:0}
  body:not(.app) .topbar .wrap::after{content:"";flex:0 1000000 2rem;min-width:0;margin-left:-.25rem}
  body:not(.app) .topbar .brand{flex-shrink:100000000}
  body:not(.app) .topbar nav.site{flex:0 1 auto;flex-wrap:wrap;min-width:0} }
/* Large text with a mouse (a raised font size, a text-only zoom, 200% text): when the bar's text
   links no longer fit on one row beside the brand and the account button, they wrap onto more
   rows between them (_NAV_ROW_RULES), so the page never scrolls sideways and nothing runs under
   the search box or the account button. The bar is a size container, so the test is in the bar's own em
   (its text size): 42.5em is just under a 600 px window at the normal size, where the eight links
   of an admin still fit on one row; with the search box (900 px and wider) one row needs 58em.
   The rail and the phone layout (touch, the app) hide these links, so they are left as they are. */
.topbar{container:topbar / inline-size}
@media (min-width:600px) and (max-width:899.98px) and (not ((pointer:coarse) or (hover:none))){
  @container topbar (width < 42.5em){ __NAVROW__ } }
@media (width >= 900px){ @container topbar (width < 58em){ __NAVROW__ } }
/* home dashboard: section tiles (Archidekt's landing cards) */
.home .hero{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:.5rem 1rem;
  margin:0 0 1rem}
/* the one action rides on the title's row, on a phone too (UI-STD "Rows of controls"); a long
   greeting wraps beside it at the title's own size (never drawn smaller: the 0.7.48 loop round's
   fault). Where the greeting and the button can't share the row (a long name, large text), the
   button takes the whole line under the title, never alone at its start, and the greeting wraps
   between its words (loop pass 1, P1.2): the title starts from nothing and takes the room the
   button leaves, down to its longest word (break-word, not anywhere: anywhere makes that one
   letter wide). The purpose line goes under both */
.home .hero h1{margin:0;flex:1000 1 0%;overflow-wrap:break-word}
.home .hero > .btn{flex:1 1 auto;margin:0;justify-content:center}
.home .hero.acts-under h1{flex-basis:100%}
.home .hero .ui-sub{margin:.1rem 0 0;flex:0 0 100%}
.home .tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,14rem),1fr));gap:1rem;
  margin:0 0 1rem}
.home .tile{display:flex;flex-direction:column;gap:.35rem;padding:1rem;background:var(--surface);
  border:1px solid var(--border);border-radius:var(--radius-panel);color:var(--text);text-decoration:none;
  min-height:7.5rem;transition:border-color .2s ease}
.home .tile:hover{border-color:var(--orange)}
.home .tile .ti{display:flex;align-items:center;gap:.5rem;font-weight:900;font-size:1.1rem}
.home .tile .ti svg{color:var(--orange)}
.home .tile .n{font-size:1.6rem;font-weight:900;font-variant-numeric:tabular-nums;line-height:1}
.home .tile .d{color:var(--text-muted);font-size:.9rem}
.home .tile.cta{border-color:var(--orange);background:var(--orange-tint)}
.home .searchbox{display:flex;gap:.5rem;align-items:end;flex-wrap:wrap}
.home .searchbox .field{flex:1 1 14rem;margin:0}
.home .searchbox button{margin:0}
.home .recent{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,10rem),1fr));gap:.75rem}
/* two a row down to 320 px (the Fold's cover screen): one a row made each tile a screen's third */
@media (max-width:419.98px){ .home .recent{grid-template-columns:repeat(2,minmax(0,1fr))} }
.home .recent a{display:block;position:relative;aspect-ratio:16/9;border-radius:var(--radius);overflow:hidden;
  background:linear-gradient(135deg,#3a3a3a,#1f1f1f) center/cover no-repeat;color:#fff;text-decoration:none;
  font-weight:700}
.home .recent a[style]{background-color:var(--surface-3)}
/* the name's bottom room is a clear border, not padding: a name cut at two lines showed the top
   of its third in the padding (overflow clips at the padding's edge, not the content's) */
.home .recent a span{position:absolute;left:0;right:0;bottom:0;padding:.4rem .5rem 0;
  border-bottom:.4rem solid transparent;
  background:linear-gradient(to top,rgba(0,0,0,.85),rgba(0,0,0,0)) border-box;
  font-size:.9rem;line-height:1.25;
  overflow-wrap:break-word}  /* the whole name (Q3) */
/* the keyboard shortcuts box (static/sitesearch.js) */
/* one row a key (each dt and its dd in a div of their own: in one wrapping row for the whole
   list, a key followed the previous key's words where they left room, confirmation NA2) */
.mtgbox dl.keys{display:flex;flex-direction:column;gap:.4rem;margin:0}
.mtgbox dl.keys > div{display:flex;flex-wrap:wrap;align-items:baseline;gap:.2rem 1rem}
/* the key column is 6em wide (every key fits); the words take the rest of the row, or, when
   less than 12em is left beside the key (200% text on a phone), the row under it whole
   (final polish P-7: an 89 px column broke every word) */
.mtgbox dl.keys dt{margin:0;flex:0 0 auto;min-width:6em}
.mtgbox dl.keys dd{margin:0;flex:1 1 12em;min-width:0}
.mtgbox dl.keys kbd{font-family:inherit;font-size:.9rem;padding:.1rem .4rem;
  border:1px solid var(--border-soft);
  border-radius:4px;background:var(--surface-2);white-space:nowrap}
/* the deck list couldn't be read: the /decks notice inside the panel, over any covers read */
.home .decks-unreadable p{margin:0}
.home .decks-unreadable .actions{margin-top:.75rem}
.home .decks-unreadable .actions .btn{min-height:var(--ctl)}
.home .decks-unreadable + .recent{margin-top:1rem}
/* placeholders while a deck list is still being read (decks.js swaps the real list in) */
.skeleton>*{display:block;background:var(--surface-2);border:1px solid var(--border);
  border-radius:var(--radius);animation:skeleton 1.4s ease-in-out infinite}
.home .recent.skeleton>span{aspect-ratio:16/9}
ul.decklist.skeleton>li{height:230px;list-style:none}
@keyframes skeleton{50%{opacity:.55}}
.late-skel>span{height:3.5rem;margin:.5rem 0}
.late-skel>span:first-child{height:6rem}
@media (prefers-reduced-motion:reduce){ .skeleton>*{animation:none} }
/* Adaptive navigation after Android's window size classes. Compact (under 600px, any device): a
   bottom tab bar (Archidekt's floatingToolbar). Medium (600 to 1279px) on a touch screen, such as
   an unfolded foldable or a tablet in a browser, and the Android app at every width from 600px:
   a navigation rail down the left edge. Wider touch browsers, a browser whose "Desktop site"
   switch widens the viewport past 1280px, and a fine pointer at every width: the desktop top
   bar. Media queries track the live viewport, so
   folding, rotating, split screen and pop-up windows re-flow at once; see _MOBILE_RULES and
   _RAIL_RULES below. */
.tabbar{display:none}
.topbar .searchbtn{display:none}
.tabbar details.more{position:relative}
/* An open top-bar suggestion list or phone More sheet sits above the editor's save bar
   (z-index 20), so a tap on a row can never land on Save changes underneath. */
.topbar:focus-within{z-index:25}
body .tabbar:has(details.more[open]){z-index:25}
/* static/topbar.js: a box 1em square in the labels' font, which tells the bar a text size change */
.tabbar > .lbl-em{position:absolute;width:1em;height:1em;font-size:var(--tab-label);visibility:hidden;
  pointer-events:none;top:0;left:0}
/* ... and one in the top bar's own font, which tells the bar's links to try one row again */
.topbar .wrap > .lbl-em{position:absolute;width:1em;height:1em;visibility:hidden;pointer-events:none;
  top:0;left:0}
.tabbar details.more summary{list-style:none;cursor:pointer}
.tabbar details.more summary::-webkit-details-marker{display:none}
/* the More sheet rises from its own tab, the bar's last, held at the window's right edge (0.7.47:
   centred on the window, it floated beside the tab it came from), a fixed small gap above it (at
   175% text .5rem was 12.25 px, past the menus' 12 px limit) */
.tabbar details.more .menu.sheet{position:fixed;left:auto;right:calc(.5rem + env(safe-area-inset-right));
  transform:none;top:auto;
  bottom:calc(56px + env(safe-area-inset-bottom) + min(.5rem, 8px));width:min(18rem,calc(100vw - 2rem));
  z-index:30;border-radius:16px;padding:.5rem}
.tabbar details.more .menu.sheet a{min-height:var(--ctl);padding:0 1rem}
.tabbar details.more .menu.sheet a svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em)}
.tabbar details.more .menu.sheet .head{padding:.6rem 1rem .2rem}
/* the counts on the tabs (proposals waiting, the bell's unseen) sit on the icon's top right */
.tabbar > a .nb,.tabbar > a.bell .n{position:absolute;top:4px;left:calc(50% + 5px);z-index:2}
.tabbar > a.bell .n{min-width:18px;height:18px;border-radius:9px;background:var(--orange);
  color:var(--on-orange);font-size:.72rem;font-weight:900;line-height:18px;text-align:center;padding:0 4px;
  font-style:normal;box-sizing:border-box}
.tabbar > a.bell .n[hidden]{display:none}
/* the bar's counts are sized in px like its icons (22 px) and labels (capped at 15 px): in rem
   alone, at 200% text the Assistant count grew over its icon while its 18 px box stayed (final
   polish W2); .72rem is 10 px at the pages' 14 px root, so the cap changes nothing at 100%. The
   box follows its digits' own line from 18 px up: under a text-only zoom (Android's font scale
   doubles px text too) a 20 px count makes it about 23 px tall and it still holds its words (a
   fixed 18 px box, or a line of 1, left the glyphs' area pushing out of it), and sitting 4 px
   from the tab's top and 5 px right of its middle it covers the icon's top-right corner only,
   never its centre; the bell's count is laid out the same way */
/* the count grows with the text; its padding and its gap to the top give way as it grows (4 px at
   14 px text, 1 px and 0 at 200%), so a two-digit count stays inside its tab and off the icon's
   centre (W2) */
/* the count grows with the text like the icon it sits on (loop pass 5, P2: a 12 px cap, kept from
   confirmation NA5, shrank it to 16 x 14 px at 200% beside a 44 px icon); each tab is as wide as
   its label now, so "99+" stays inside it (the .w3 rule below) */
.tabbar > a .nb,.tabbar > a.bell .n{font-size:.72rem;display:inline-grid;place-items:center;
  line-height:normal;height:auto;min-height:18px;min-width:18px;top:max(3px, calc(14px - .72rem));
  left:calc(50% + 5px);
  padding-left:max(2px, calc(14px - .72rem));padding-right:max(2px, calc(14px - .72rem))}
/* 3 px at the least under the bar's top edge (polish AD2: it touched it at 200% text) */
__MOBILE__
/* search / filter rows */
.search{display:flex;gap:0;margin:0 0 .75rem}
.search input{flex:1;border-radius:var(--radius) 0 0 var(--radius);border-right:0}
.search button{margin:0;width:auto;border-radius:0 var(--radius) var(--radius) 0;align-self:stretch}
.openform button{margin-top:.6rem}

/* Windows High Contrast and other forced palettes: the fills that carry state become borders */
@media (forced-colors: active){
  .switch .track{border:1px solid ButtonText} .switch input:checked + .track{border-color:Highlight}
  .switch .track::after{background:ButtonText}
  .tabbar > a[aria-current=page],.topbar nav a[aria-current=page]{text-decoration:underline}
  .tabbar > a[aria-current=page]::before{background:Highlight}
  .home .tile,.card,.panel,.tile,.menu,.toast{border:1px solid CanvasText}
  :focus-visible,input:focus,select:focus,textarea:focus{outline:2px solid Highlight}
  input[type=checkbox]:checked{border-color:Highlight;background-color:Highlight}
  .btn-primary,button.primary,.badge,.pill{forced-color-adjust:none}
}
/* print: the page's own content on white, without the bars and menus */
@media print{
  html{scroll-padding:0} body{background:#fff;color:#000;display:block}
  .topbar,.tabbar,a.skip,.editbar,.toast,.msel-list,.msel-scrim,.suggest-list,
  details.dd .menu,.cardview,.picker,button[type=submit],.form-actions,.actions{display:none !important}
  body.has-tabbar{padding-left:0} main.wrap{padding:0;max-width:none}
  .card,.panel{border:1px solid #999;break-inside:avoid;box-shadow:none}
  a{color:inherit;text-decoration:underline}
}
"""
)

# The tab bar's and the rail's labels: 11 px at the usual text size, growing with the page's text
# size (rem) up to 15 px, so a larger default font reads larger without pushing a label out of its tab.
CSS += ":root{--tab-label:.786rem}\n"

# The compact layout (bottom tab bar), written once and applied under each condition (a media
# query cannot see a body class, so the rules are emitted per condition). {b} prefixes selectors
# on <body>.
_MOBILE_RULES = """
  body{b} .topbar nav.site{display:none}
  body{b} .topbar .wrap{padding:0 1rem;gap:.5rem;padding-left:max(1rem,env(safe-area-inset-left));
    padding-right:max(1rem,env(safe-area-inset-right))}
  body{b} .topbar .searchbtn{display:inline-flex}
  body{b} .tabbar > .railonly{display:none}
  body{b}.has-tabbar main.wrap{padding-bottom:calc(5.5rem + env(safe-area-inset-bottom))}
  /* every tab the same width, so the icons sit at equal distances at every width and text size
     (the owner, 12-23: "Assistant" always in full and the icons evenly spaced); static/topbar.js zooms
     the labels down together where the longest no longer fits its tab */
  body{b} .tabbar{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);position:fixed;
    left:0;right:0;bottom:0;z-index:8;background:var(--toolbar-bg);color:var(--toolbar-text);
    border-top:1px solid var(--border);
    padding-bottom:env(safe-area-inset-bottom);box-shadow:0 -2px 10px rgba(0,0,0,.08)}
  body{b} .tabbar > a{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.2rem;
    height:56px;color:var(--toolbar-text);text-decoration:none;font-weight:700;font-size:var(--tab-label);
    transition:color .2s ease;-webkit-tap-highlight-color:transparent}
  /* the icons grow with the text (UI-STANDARD Icons; loop pass 4, A10: 22 px at 200%) */
  body{b} .tabbar > a svg{width:max(22px,1.5714rem);height:max(22px,1.5714rem);flex:none;
    transition:transform .15s ease}
  body{b} .tabbar > a:active svg{transform:scale(.92)}
  body{b} .tabbar > a:hover,body{b} .tabbar > a:focus-visible,
  body{b} .tabbar > a[aria-current=page]{color:var(--toolbar-active)}
  body{b} .tabbar > a[aria-current=page]::before{content:'';position:absolute;top:0;width:2.5rem;height:3px;
    background:var(--orange);border-radius:0 0 3px 3px}
  body{b} .tabbar > a{position:relative}
  body{b} .tabbar details.more summary{display:flex;flex-direction:column;align-items:center;
    justify-content:center;gap:.2rem;height:56px;color:var(--toolbar-text);font-weight:700;font-size:var(--tab-label);
    position:relative;-webkit-tap-highlight-color:transparent}
  body{b} .tabbar details.more summary svg{width:max(22px,1.5714rem);height:max(22px,1.5714rem);flex:none}
  /* large text (a phone's font scale): a label wraps inside its tab and the bar grows */
  body{b} .tabbar > a,body{b} .tabbar details.more,body{b} .tabbar details.more summary{min-width:0;
    height:auto;min-height:56px;text-align:center;line-height:1.15}
  /* the label always shows, on one line (each is one word); where the five no longer fit side by
     side, static/topbar.js zooms them down together to the size where they fit (loop pass 5, P1:
     at 200% the bar showed its icons alone) */
  body{b} .tabbar > a > .lbl,body{b} .tabbar details.more summary .lbl{white-space:nowrap;
    line-height:1.1;padding:0 2px}
  body{b} .tabbar details.more summary.on,
  body{b} .tabbar details.more[open] summary{color:var(--toolbar-active)}
  body{b} details.dd .menu{min-width:min(14rem,calc(100vw - 16px))}
"""
# The medium layout: the same tabs as a navigation rail (80px wide, icon in a pill with the label
# under it, as Material's rail draws it) fixed to the left edge; the top bar keeps the brand, the
# search box and the account menu and loses its text links and its bell. The rail lists the tab
# bar's four places, a thin line, More's pages (rail_extra) and Alerts (the bell) at its foot;
# the phone's More is hidden, since nothing is left for it. Nine tabs fit a 700 px tall open Fold
# at their 64 px; the tabs give up a little height (down to 52 px) when the screen is shorter
# than all of them, and on a shorter one still the rail scrolls. The body is padded by the rail's
# width so every page re-centres in the remaining space.
_RAIL_RULES = """
  body{b} .topbar nav.site{display:none}
  body{b} .topbar a.bell{display:none}
  /* the rail grows with the text (80 px at 100%), its icons and their pills with it (loop pass 1,
     P4.1: at 200% the icons stayed 24 px beside doubled labels), up to 12% of the window, so the
     page beside it keeps its room (a 600 px window at 200% scrolled sideways by 47 px, and the app's
     search box ran into its name at 717 px); and never narrower than its longest label word plus
     8 px each side (--rail-fit, static/topbar.js), so every label shows in full (loop pass 5, P1:
     at 200% the rail showed its icons alone); its tabs keep their height and the rail scrolls */
  body{b}{--rail-w:max(clamp(80px,5.7143rem,12vw),var(--rail-fit,0px))}
  body{b}.has-tabbar{padding-left:calc(var(--rail-w) + env(safe-area-inset-left))}
  body{b} .topbar .wrap{padding:0 1.25rem;padding-right:max(1.25rem,env(safe-area-inset-right));
    min-height:56px}
  html:has(> body{b}){scroll-padding-top:var(--bar-room,66px)}  /* the rail's 56 px bar; the app's only */
  body{b} .tabbar{display:flex;flex-direction:column;align-items:stretch;gap:.25rem;position:fixed;left:0;
    top:0;bottom:0;width:calc(var(--rail-w) + env(safe-area-inset-left));z-index:9;
    background:var(--toolbar-bg);
    color:var(--toolbar-text);border-right:1px solid var(--border);overflow-y:auto;scrollbar-width:none;
    padding:calc(.75rem + env(safe-area-inset-top)) 0 calc(.5rem + env(safe-area-inset-bottom))
      env(safe-area-inset-left)}
  /* the active pill holds its item's icon, the label wholly under it (loop pass 4, A9: at 200% the
     icon sat above the pill's top and the label across its foot): the icon sits 4 px inside the
     pill's top, the pill 8 px taller than the icon, the label under the pill's foot */
  body{b}{--rail-ico:min(max(24px,1.7143rem),calc(var(--rail-w) - 32px));
    --rail-pill:calc(var(--rail-ico) + 8px)}
  body{b} .tabbar > a{position:relative;display:flex;flex-direction:column;align-items:center;
    justify-content:flex-start;padding-top:11px;gap:max(.3rem,6px);height:auto;min-height:64px;flex:none;
    color:var(--toolbar-text);
    text-decoration:none;
    font-weight:700;font-size:var(--tab-label);-webkit-tap-highlight-color:transparent}
  body{b} .tabbar > a svg{width:var(--rail-ico);height:var(--rail-ico);flex:none;position:relative;z-index:1}
  body{b} .tabbar > a > .lbl{max-width:100%;white-space:normal;overflow-wrap:normal;line-height:1.1;
    text-align:center;padding:0 2px}  /* "Card models" takes two lines */
  body{b} .tabbar > a::before{content:'';position:absolute;top:7px;left:50%;
    width:min(max(56px,4rem),calc(var(--rail-w) - 16px));height:var(--rail-pill);
    margin-left:calc(min(max(56px,4rem),calc(var(--rail-w) - 16px)) / -2);border-radius:16px;
    background:transparent;transition:background .15s ease}
  body{b} .tabbar > a:hover::before,
  body{b} .tabbar > a:focus-visible::before{background:rgba(127,127,127,.18)}
  body{b} .tabbar > a[aria-current=page]{color:var(--toolbar-active)}
  body{b} .tabbar > a[aria-current=page]::before{background:rgba(255,111,0,.22)}
  body{b} .tabbar details.more{display:none}
  /* the thin line between the four places and the rest; Alerts at the foot */
  body{b} .tabbar > .rail-sep{display:block;height:1px;flex:none;margin:.4rem 20px;background:var(--border)}
  body{b} .tabbar > a.foot{margin-top:auto}
  /* where the rail scrolls (200% text on a short window: its labels stay, loop pass 5, P1), its
     ends fade into its own colour where there is more (static/topbar.js more-start / more-end, the
     shared fade's marks; loop pass 5, P10: a part that scrolls shows a cue) - an overlay, never a
     mask, which would show the page behind the rail through it. Its margins take back its height
     and the gap, so the tabs never move as it comes and goes */
  body{b} .tabbar.more-start::before,body{b} .tabbar.more-end::after{content:"";flex:none;
    position:sticky;height:2.5rem;pointer-events:none;z-index:1}
  body{b} .tabbar.more-start::before{top:0;margin-bottom:calc(-2.5rem - .25rem);
    background:linear-gradient(to top,transparent,var(--toolbar-bg))}
  body{b} .tabbar.more-end::after{bottom:0;margin-top:calc(-2.5rem - .25rem);
    background:linear-gradient(to bottom,transparent,var(--toolbar-bg))}
  body{b} details.dd .menu{min-width:min(14rem,calc(100vw - 16px))}
"""
CSS = CSS.replace(
    "__MOBILE__",
    "@media (max-width:599.98px){ .topbar .brand .word{display:none} "
    + _MOBILE_RULES.replace("{b}", "")
    + "}\n@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){"
    + _RAIL_RULES.replace("{b}", "")
    + "}\n@media (min-width:600px){"
    + _RAIL_RULES.replace("{b}", ".app")
    + "}\n"
    + "body.app .topbar{padding-top:env(safe-area-inset-top)}\n"
    # the app shows its name beside the mark from 600 px; on a phone only the mark, as the website
    + "@media (min-width:600px){ body.app .topbar .brand .word{display:inline} }\n"
    # A computer's top bar whose links no longer fit one row (200% text, a raised font size: C18 of
    # the 0.7.48 round 2) becomes the rail, as a tablet's does (static/topbar.js sets .navrail when
    # the links would wrap); the wrapped rows (_NAV_ROW_RULES) stay only for a browser without scripts
    + "@media (min-width:600px){"
    + _RAIL_RULES.replace("{b}", ".navrail")
    + "}\n",
)
# The top bar's second row for large text with a mouse (the container queries above): the brand
# mark and the account side share the first row, the text links wrap in the row under them.
# The links wrap between the brand and the search box and account button, which sit at the foot of
# the links' last row, so the bar reads, and Tab goes, brand, links, search, account at every text
# size (with the links on a row of their own under the account side, Tab
# went from the links' row back up to search and account).
_NAV_ROW_RULES = (
    "body:not(.app) .topbar .wrap{flex-wrap:wrap;height:auto;row-gap:0;column-gap:1rem;padding-bottom:.35rem;"
    "padding-right:2rem}"
    "body:not(.app) .topbar .wrap::after{display:none}"
    "body:not(.app) .topbar .left{display:contents}"
    "body:not(.app) .topbar .brand{min-height:50px;align-self:flex-start}"
    "body:not(.app) .topbar .brand .word{display:none}"
    "body:not(.app) .topbar nav.site{flex:1 1 12em;flex-wrap:wrap;min-width:0}"
    "body:not(.app) .topbar .right{margin-left:auto;padding-left:0;min-height:50px;align-self:flex-end}"
)
CSS = CSS.replace("__NAVROW__", _NAV_ROW_RULES)
# Where a row's main action is drawn as its chevron (a phone, or a table under 38em of its own text),
# the chevron has no button box on any list (loop pass 1, P2.3: Watchlist's was boxed on an open
# Fold while History's and the phone's were plain): one rule here, no page's own
_ROW_CHEV_RULES = (
    ".ui-table .tr .act > a.btn:has(> .chev){padding:0;border:0;background:none;"
    "min-width:var(--ctl);justify-content:center;box-shadow:none}"
    ".ui-table .tr .act > a.btn:has(> .chev):hover{background:var(--surface-2)}"
)
# A computer's bar wide enough for every page (TOPBAR_FULL_FROM, screen 1 of the 0.7.46 redesign):
# the rail's pages as links and no More ▾. The query is in the bar's own em, so 200% text or a
# narrower window folds them back into More ▾.
if TOPBAR_FULL_FROM:
    CSS += (
        f"@media (width >= 600px){{ @container topbar (width >= {TOPBAR_FULL_FROM}){{"
        " body:not(.app) .topbar nav.site a.xtra{display:inline-flex}"
        " body:not(.app) .topbar nav.site .navmore{display:none} } }\n"
    )

# Card size S / M / L (0.7.29): M is exactly the size each
# page had before; S is about 75% and L about 135% of its width. On a phone the deck page shows
# 3, 2 or 1 cards across; on a wide screen My decks shows 6, 5 or 4 decks across. The choice
# follows the account (prefs.py) and sits on <html data-card-size>, set when the page is drawn
# (no flash) and by static/prefs.js when the S / M / L switch is pressed. Each page keeps its own
# (the owner, 2026-10-28): the account's card.size.<page>, else the one size chosen for every page before
# (card.size), else M. The printings dialog has its own too, on <html data-card-size-printings>
# and on the dialog itself.
CARD_SIZES = ("s", "m", "l")
CARD_SIZE = "card.size"
CARD_SIZE_PAGES = (
    "deck", "editor", "goldfish", "decks", "search", "collection", "watchlist", "scan", "printings"
)  # fmt: skip
CSS += """
/* The compact segmented switch (.ui-seg: Grid / List, S / M / L, a chart's range, a package's
   budget): one look with the place switch (.hubseg, docs/UI-STANDARD.md): a grey track with the
   chosen part as a raised pill, at the control height. A part is 44 px for a finger inside a 44 px
   track: its pill is the part's padding box, inside a clear edge (3 px to the track's edge, as
   .hubseg's padding; 1 px to a neighbour, so pills sit 2 px apart as .hubseg's do and no part
   lies over another).
   It keeps its own width wherever it sits: a toolbar row ends with it, nothing stretches it. */
/* its parts keep their words whole on one row (C16 of the 0.7.48 round 2: a switch never wraps);
   where they cannot share the row (a 320 px phone at 200% text) the track scrolls sideways as the
   place switch's scrollable tabs do, its edge faded and the chosen part scrolled into view
   (static/topbar.js) */
.ui-seg,.sizeseg,.spanel .segc,.budget{display:inline-flex;flex:none;flex-wrap:nowrap;gap:0;padding:0;
  border:0;border-radius:12px;background:var(--seg-track);vertical-align:middle;width:fit-content;
  max-width:100%;overflow-x:auto;overflow-y:hidden;scrollbar-width:none;overscroll-behavior-x:contain}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget)::-webkit-scrollbar{display:none}
/* .3em above and below, as a text box: at 200% text the letters grew to the box's edges (polish AL2) */
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label){position:relative;display:inline-flex;
  align-items:center;justify-content:center;flex:none;max-width:100%;
  gap:.35rem;margin:0;min-width:var(--ctl);min-height:var(--ctl);height:auto;padding:.3em .7rem;
  border:solid transparent;border-width:3px 1px;border-radius:10px / 12px;
  background:transparent padding-box;color:var(--text);
  font:inherit;font-weight:700;line-height:1.2;box-shadow:none;cursor:pointer;filter:none}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label):first-child{border-left-width:3px;
  border-top-left-radius:12px;border-bottom-left-radius:12px}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label):last-child{border-right-width:3px;
  border-top-right-radius:12px;border-bottom-right-radius:12px}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label):hover{
  background:var(--surface-2) padding-box;color:var(--text);
  border-color:transparent}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button[aria-pressed=true],label:has(input:checked)){
  background:var(--seg-on) padding-box;box-shadow:inset 0 0 0 2px var(--seg-ring);
  filter:drop-shadow(0 1px 1.5px rgba(0,0,0,.18));z-index:1}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > button:focus-visible,
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > label:has(input:focus-visible){
  outline:2px solid var(--focus);
  outline-offset:-2px}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label) svg.i{width:max(16px,1.1429em);
  height:max(16px,1.1429em);flex:none}
.field.cardsize .sizeseg{display:flex;width:max-content}
/* on the Fold and a computer nothing stretches a compact switch: it keeps its own width (its parts'
   words) and, where its row has no room, takes a line of its own at that width (UI-STANDARD
   Switches; loop pass 4, A19: S/M/L and Grid/List were drawn 170-458 px wide by the toolbar and
   results-bar rules that fill a phone's line). The page rules that fill a line stay for phones. */
@media (min-width:600px){
  :is(.ui-seg,.sizeseg,.spanel .segc,.budget){flex:none !important;width:max-content !important;
    display:inline-flex !important}
  :is(.ui-seg,.sizeseg,.spanel .segc,.budget) > :is(button,label){flex:none !important} }
/* a switch wider than its own line (static/topbar.js seg-col: a 360 px phone at 200% text) shows
   its parts one under another, each its words on one line at full size, the chosen one marked as
   in the row; none is hidden under a fade (loop pass 5, P7/P16) */
:is(.ui-seg,.sizeseg,.spanel .segc,.budget,.hubseg).seg-col{display:flex !important;flex-direction:column;
  flex-wrap:nowrap;align-items:stretch;width:100% !important;max-width:100%;overflow:visible;
  -webkit-mask-image:none;mask-image:none}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget).seg-col > :is(button,label){flex:none !important;
  justify-content:flex-start;border-width:1px 3px !important;border-radius:10px !important}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget).seg-col > :is(button,label):first-child{
  border-top-width:3px !important}
:is(.ui-seg,.sizeseg,.spanel .segc,.budget).seg-col > :is(button,label):last-child{
  border-bottom-width:3px !important}
.hubseg.seg-col > *{flex:none !important;justify-content:flex-start !important;white-space:nowrap}
@media (min-width:1000.02px){
  .listbar .controls:has(.cardsize){
    grid-template-columns:1fr minmax(140px,auto) auto minmax(140px,auto) auto} }
/* a card's picture keeps its size at any text size; only the words grow (loop pass 5, P3; owner's
   answer Q10, UI-STANDARD Cards): every picture grid's columns are in px, from the card size's
   width to a tenth wider, never stretched to fill (a column dropped at 200% left the others twice
   as wide); the spare room is shared at both sides */
:is(.cardgrid,ul.decklist.grid,.deckview.grid .cards,.printpick .ppgrid,.gf-row){justify-content:center}
/* as many tiles of the card size as fit (S 160, M 220, L 300 px at least for decks); a tile is at
   most a tenth wider than that (--tile-max), in the middle of its column, so a picture never
   stretches and no column is dropped for the tenth */
:is(.cardgrid,ul.decklist.grid,.deckview.grid .cards,.printpick .ppgrid) > *{
  max-width:var(--tile-max,none);width:100%;justify-self:center}
/* a stack's pictures keep that width; the stack (its heading) and its column grow past it only as far
   as the heading's widest word needs, measured as --head-w (static/topbar.js), and a stack never
   runs past its column into the next one */
.deckview.stacks > *{max-width:min(100%, max(calc(var(--stack-w,170px) * 1.1), var(--head-w,0px)));
  margin-inline:auto}
.deckview.stacks .cards{max-width:calc(var(--stack-w,170px) * 1.1);margin-inline:auto}
html[data-card-size=s] .deckview.stacks{--stack-w:140px} html[data-card-size=l] .deckview.stacks{
  --stack-w:240px}
/* the deck page: stacks, grid and scroll */
html[data-card-size=s] .deckview.stacks{columns:max(140px, var(--head-w,0px))}
html[data-card-size=l] .deckview.stacks{columns:max(240px, var(--head-w,0px))}
html[data-card-size=s] .deckview.grid .cards{--tile-max:141px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,128px),1fr))}
html[data-card-size=l] .deckview.grid .cards{--tile-max:253px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr))}
html[data-card-size=s] .deckview.scroll .c{flex-basis:clamp(105px,16.5vw,150px)}
/* at S a stack's name gets its own line under the grip and menu, so a narrow stack still shows it
   whole (a tile without a picture keeps its text clear of the corners at every size: deckpage.py) */
html[data-card-size=s] .deckview.stacks .stackhead h2{flex-wrap:wrap;row-gap:0}
html[data-card-size=s] .deckview.stacks .stackhead .title{
  order:2;flex:1 0 100%;white-space:normal;overflow-wrap:break-word}
html[data-card-size=l] .deckview.scroll .c{flex-basis:clamp(190px,30vw,270px)}
/* My decks and the folders in it: as many deck tiles as fit (S 160, M 220, L 300 px at least) */
html[data-card-size=s] ul.decklist.grid{--tile-max:176px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,160px),1fr))}
html[data-card-size=l] ul.decklist.grid{--tile-max:330px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr))}
html[data-card-size=s] ul.decklist{--deck-thumb:140px}
html[data-card-size=l] ul.decklist{--deck-thumb:220px}
html[data-card-size=s] ul.folderlist.grid{
  grid-template-columns:repeat(auto-fill,minmax(min(100%,11.25rem),1fr))}
html[data-card-size=l] ul.folderlist.grid{
  grid-template-columns:repeat(auto-fill,minmax(min(100%,20.25rem),1fr))}
/* card search, the collection and the printing picker */
html[data-card-size=s] .cardgrid{--tile-max:139px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,126px),1fr))}
html[data-card-size=l] .cardgrid{--tile-max:250px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,227px),1fr))}
html[data-card-size=s] ul.collgrid{--tile-max:141px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,128px),1fr))}
html[data-card-size=l] ul.collgrid{--tile-max:253px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr))}
.printpick[data-card-size=s] .ppgrid{--tile-max:123px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,112px),1fr))}
.printpick[data-card-size=l] .ppgrid{--tile-max:223px;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,203px),1fr))}
/* list views (R-175): the row pictures follow the same choice through --thumb-scale (S 0.75, L 1.35);
   a page's own list thumbnail multiplies its width and height by it (ui.thumb_size_css). The scale
   is set on the thumbnails themselves, never on <html>: a custom property changed on the root is
   inherited by every element, so the switch would restyle the whole page instead of the pictures */
html{--thumb-scale:1}
html[data-card-size=s] :is(ul.decklist.list .thumb,.cardlist .pic,ul.colllist .thumb,
  .watch-page .w-t .thumb,.erow .thumb,ul.colllist .qc,
  .scan ul.items img,.scan ul.items .thumb,.scan ul.items .img-fallback){--thumb-scale:.75}
html[data-card-size=l] :is(ul.decklist.list .thumb,.cardlist .pic,ul.colllist .thumb,
  .watch-page .w-t .thumb,.erow .thumb,ul.colllist .qc,
  .scan ul.items img,.scan ul.items .thumb,.scan ul.items .img-fallback){--thumb-scale:1.35}
html[data-card-size=s] ul.decklist.list .thumb,html[data-card-size=l] ul.decklist.list .thumb{
  width:calc(90px * var(--thumb-scale));height:calc(60px * var(--thumb-scale))}
html[data-card-size=s] .cardlist .pic,html[data-card-size=l] .cardlist .pic{
  width:calc(3rem * var(--thumb-scale))}
html[data-card-size=s] ul.colllist .thumb,html[data-card-size=l] ul.colllist .thumb{
  width:calc(34px * var(--thumb-scale));height:calc(48px * var(--thumb-scale))}
html[data-card-size=s] .watch-page .w-t .thumb,html[data-card-size=l] .watch-page .w-t .thumb{
  width:calc(48px * var(--thumb-scale));height:calc(67px * var(--thumb-scale))}
html[data-card-size=s] .erow .thumb,html[data-card-size=l] .erow .thumb{
  width:calc(40px * var(--thumb-scale));height:calc(56px * var(--thumb-scale))}
@media (max-width:1500px){
  html[data-card-size=s] ul.decklist.grid{grid-template-columns:repeat(5,minmax(0,1fr))}
  html[data-card-size=l] ul.decklist.grid{grid-template-columns:repeat(3,minmax(0,1fr))} }
@media (max-width:1200px){
  html[data-card-size=s] ul.decklist.grid{grid-template-columns:repeat(4,minmax(0,1fr))}
  html[data-card-size=l] ul.decklist.grid{grid-template-columns:repeat(2,minmax(0,1fr))} }
@media (max-width:1000px){
  html[data-card-size=s] ul.decklist.grid{grid-template-columns:repeat(3,minmax(0,1fr))}
  html[data-card-size=l] ul.decklist.grid{grid-template-columns:minmax(0,1fr)} }
@media (max-width:700px){
  .printpick[data-card-size=s] .ppgrid{--tile-max:114px;
    grid-template-columns:repeat(auto-fill,minmax(min(100%,104px),1fr))}
  .printpick[data-card-size=l] .ppgrid{--tile-max:205px;
    grid-template-columns:repeat(auto-fill,minmax(min(100%,186px),1fr))} }
@media (max-width:600px){
  html[data-card-size=s] .deckview.grid .cards{grid-template-columns:repeat(3,minmax(0,1fr))}
  html[data-card-size=s] .deckview.stacks{columns:max(72px, var(--head-w,0px)) 3}
  html[data-card-size=l] .deckview.grid .cards{grid-template-columns:minmax(0,1fr)}
  html[data-card-size=l] .deckview.stacks{columns:1}
  html[data-card-size=s] ul.decklist.grid{grid-template-columns:repeat(2,minmax(0,1fr))} }
"""

# The shared pieces of the dashboard and list pages,
# drawn by ui.py. Theme tokens only. Names that the theme or a page already uses for something
# else carry a ui- prefix (ui-lbl, ui-app, ui-when, ui-chip, ui-chg, ui-locked); the rest keep the
# approved mockup's names. It comes before the top bar's search rules: the desktop (900 px)
# layout never keys off a touch screen (tests/test_social_layout.py).
UI_CSS = """
/* width: lists and tables are wide, up to 1200 px (render(main_class='ui-wide')) */
main.wrap.ui-wide{max-width:1200px}
/* forms, settings, grouped lists and reading pages: one narrow centred column (docs/UI-STANDARD.md) */
main.wrap.ui-narrow{max-width:calc(44rem + 2 * var(--gutter))}
/* The way back a level (ui.back_link): one look on every page, the grey capsule with the back
   arrow in a line of its own at the page's top left, above the title (docs/UI-STANDARD.md) */
.ui-back-line{margin:0 0 .25rem}
.ui-back-line + .ui-head h1 .cn{font-size:.55em;font-weight:600;color:var(--text-muted);vertical-align:middle}
/* A place's switch (theme.hub_switch): a segmented control, as iOS draws one; it names the page.
   Alone, it sits in the middle; beside a page's buttons it starts the row. Full width on a phone. */
/* its parts never shrink under their words: when they are wider than the screen (large text on a
   Fold's inner screen beside the rail), the switch scrolls sideways inside, never the page */
/* position:relative: a part's count words for screen readers (.sr-only, absolutely placed) stay
   inside the switch's scroller; placed against the page, they widened it on a phone at 200% text */
.hubseg{display:inline-flex;flex-wrap:nowrap;gap:2px;padding:3px;border-radius:12px;background:var(--seg-track);
  max-width:100%;position:relative;border:0;margin:0;overflow-x:auto;scrollbar-width:none}
.hubseg::-webkit-scrollbar{display:none}
/* the same switch as a row of tabs (role=tablist: the Export box, New deck's Cards, the Binder's
   Add cards box, the custom card's faces, the Scan page) and as the admin pages' tabs: one tab
   style everywhere (audit D11); a part that doesn't fit takes the next row whole, never a part
   cut off at the edge (final polish P-9) */
.hubseg > button{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;flex:1 1 auto;
  min-height:38px;height:auto;margin:0;padding:0 1.1rem;border:0;border-radius:9px;background:transparent;
  color:var(--text);font:inherit;font-weight:700;white-space:nowrap;cursor:pointer;line-height:1.2}
.hubseg > button:hover{background:var(--surface-2);color:var(--text)}
.hubseg > button[aria-selected=true],.hubseg > button[aria-pressed=true]{background:var(--seg-on);
  box-shadow:inset 0 0 0 2px var(--seg-ring),0 1px 3px rgba(0,0,0,.18)}
.hubseg > button:disabled{opacity:.5;cursor:default;background:transparent}
.hubseg > button:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
.hubseg > button svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none}
.hubseg > a,.hubseg > button{overflow-wrap:normal}
/* more parts that way (static/topbar.js): the edge fades out */
:is(.hubseg,.ui-seg,.sizeseg,.spanel .segc,.budget).more-end{
  -webkit-mask-image:linear-gradient(to right,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to right,#000 calc(100% - 2.5rem),transparent)}
:is(.hubseg,.ui-seg,.sizeseg,.spanel .segc,.budget).more-start{
  -webkit-mask-image:linear-gradient(to left,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to left,#000 calc(100% - 2.5rem),transparent)}
:is(.hubseg,.ui-seg,.sizeseg,.spanel .segc,.budget).more-start.more-end{
  -webkit-mask-image:linear-gradient(to right,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to right,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent)}
.hubseg a{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;flex:1 1 auto;
  min-height:38px;
  padding:0 1.1rem;border-radius:9px;color:var(--text);text-decoration:none;font-weight:700}
/* a tab keeps to one line while the bar has room for it whole; one wider than the bar on its own
   (large text) wraps its words instead of running out of the window */
.hubseg a{white-space:nowrap;text-align:center;min-width:0}
.hubseg a:hover{background:var(--surface-2)}
.hubseg a[aria-current=page]{background:var(--seg-on);box-shadow:inset 0 0 0 2px var(--seg-ring),
  0 1px 3px rgba(0,0,0,.18)}
/* a part's count (Binder: Cards 18, Watchlist 3; mockup screen 8): a quiet grey pill */
.hubseg a .cn{display:inline-grid;place-items:center;min-width:20px;min-height:20px;height:auto;padding:0 6px;
  border-radius:10px;background:var(--surface-3);color:var(--text);font-size:.78rem;font-weight:700}
/* ... a pill on every part: on a part not chosen, which sits on the grey track, the pill is the
   chosen part's fill, so it never melts into the track there and shows as a pill only on the
   chosen part (loop pass 4, settled item 49) */
.hubseg a:not([aria-current=page]) .cn{background:var(--seg-on)}
.hubseg a,.hubseg > button{min-height:var(--ctl)}
/* static/topbar.js: one row always (C16, HIG segmented controls, M3 segmented buttons and tabs):
   the parts equal where they fit at the widest one's width (seg-eq), as wide as their words with
   the room shared out where only that fits (seg-row), and scrollable tabs where even that does
   not (seg-scroll: the row scrolls sideways, its edge faded by .more-end). A part's words never
   take a second line. seg-measure is the one-row layout the script measures in */
.hubseg.seg-row{flex-wrap:nowrap}
.hubseg.seg-row > *{flex:1 1 auto!important;white-space:nowrap}
.hubseg.seg-row.seg-eq > *{flex:1 1 0!important;min-width:var(--seg-part,max-content)}
.hubseg.seg-scroll{display:flex!important;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;
  overscroll-behavior-x:contain;justify-content:flex-start;min-height:fit-content;overflow-y:hidden}
.hubseg.seg-scroll > *{flex:none!important;white-space:nowrap!important}
.hubseg.seg-measure{display:flex!important;flex-wrap:nowrap!important}
.hubseg.seg-measure > *{flex:none!important;white-space:nowrap!important;min-width:auto!important}
.hubbar{display:flex;justify-content:center;margin:0 0 14px}
/* a place's switch with no actions beside it sits in the middle, as the Assistant's does (the owner's UI
   principles: a switch is centred or full width, never leaving empty space to one side) */
.ui-head.hubhead:not(:has(> .acts)){justify-content:center}
/* a page of grouped lists (Account, Account details, Assistants, Binder › Lists) is one centred
   column; its heading and switch line up with the column instead of the wider page (the owner, 0.7.46
   checklist: everything shifted to the left on a desktop) */
main.wrap:has(> .yhub, > .acc, > .lp-col, > .ui-split > .lp-col),
.wide main.wrap:has(> .yhub, > .acc, > .lp-col){max-width:calc(44rem + 2 * var(--gutter))}
@media (max-width:599.98px){ .hubseg{display:flex;width:100%}
  .hubbar{display:block}
  /* a narrow phone: tighter sides, a part's name on one line (the row scrolls before it wraps) */
  .hubseg a,.hubseg > button{text-align:center;padding:.3rem .6rem;line-height:1.15;white-space:nowrap} }
.ui-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:.25rem 1rem;margin:0 0 .25rem}
.ui-head h1{margin:0;min-width:0}
/* enlarged text on a phone: the heading shrinks with the screen so a short word stays whole
   (overflow-wrap still breaks a word too long for any screen) */
@media (max-width:599.98px){.ui-head h1{font-size:min(2rem,10vw)}}
.ui-sub{color:var(--text-muted);margin:.1rem 0 1rem;font-size:.93rem}
/* a head with actions holds its purpose line (ui.page_head, ui.binder_head): right under the
   title in the markup, so on a phone it comes before the actions (loop round #2); from 600 px the
   actions sit beside the title and the line takes the row under both */
.ui-head > .ui-sub{flex:0 0 100%;margin:0 0 .15rem}
@media (min-width:600px){ .ui-head > .ui-sub{order:1;margin-top:.4rem}
  /* actions on a line of their own: the line stays right under the title (static/topbar.js) */
  .ui-head.acts-under > .ui-sub{order:0;margin-top:0} }
/* one action beside the title keeps the title's row at every width: the title wraps its words
   first (loop pass 4, A22: Home's New deck and Lists' New custom card dropped under the title) */
.ui-head.phead:has(> .acts > :only-child) > h1{flex:1 1 0;min-width:auto}
.ui-head.phead:has(> .acts > :only-child) > .acts{flex:none;margin-left:auto}
/* ... down to its longest word: past that the action takes the line under the title, whole, rather
   than sit alone at its right end (static/topbar.js marks the head acts-under; UI-STANDARD Rows of
   controls) */
.ui-head.phead.acts-under:has(> .acts > :only-child) > .acts{flex:1 1 100%;margin-left:0;display:flex}
.ui-head.phead.acts-under:has(> .acts > :only-child) > .acts > *{flex:1 1 auto;justify-content:center}
.ui-head.phead.acts-under:has(> .acts > :only-child) > .ui-sub{order:0;margin-top:0}
/* one action beside the title rides on the title's row on a phone too, as a top app bar's trailing
   action does (iOS, Material); the purpose line goes under both. On a row of its own under the line
   it stood alone at the right (C4 of the 0.7.48 round 2: Alerts' Settings) */
@media (max-width:599.98px){
  .ui-head.phead:has(> .acts > :only-child) > .ui-sub,
  .al-head:not(:has(.al-acts button:not(:disabled))) > .ui-sub{order:1;margin-top:.4rem} }
/* Alerts' tools on a line of their own (static/topbar.js acts-under): the purpose line right under
   the title, the tools after it, as every page head (loop pass 5, P33) */
.ui-head.al-head.acts-under > .ui-sub{order:0 !important;margin-top:0}

/* labels: a word, a colour and an icon */
.ui-lbl{display:inline-flex;align-items:center;gap:.3rem;min-height:24px;height:auto;
  padding:.1em .55rem .1em .45rem;
  border-radius:999px;font-size:.82rem;font-weight:700;line-height:1;white-space:nowrap;
  border:1px solid transparent;background:var(--surface-2);color:var(--text);vertical-align:middle}
/* a source label (what a test ran on) names a deck: it wraps instead of running out of the page */
.ui-lbl.src{white-space:normal;height:auto;min-height:24px;max-width:100%;overflow-wrap:break-word;
  line-height:1.2;padding-top:.15rem;padding-bottom:.15rem}
/* a review page's summary is a sentence ("1 Archidekt action; no cards change"): it wraps too; and so
   does any label longer than its line (pass-4 answer Q3: never cut; "High when it adds more than 10
   cards." ran 165 px out of the package box's paragraph at 200%) */
.ui-lbl{max-width:100%}
.ui-lbl:not(.src){white-space:normal;overflow-wrap:break-word;line-height:1.2}
.summary-pills .ui-lbl{white-space:normal;height:auto;min-height:24px;max-width:100%;
  overflow-wrap:break-word;line-height:1.2;padding-top:.15rem;padding-bottom:.15rem}
.ui-lbl svg.i{width:max(15px,1.0714em);height:max(15px,1.0714em);stroke-width:2.2;vertical-align:0}
.ui-lbl .ui-spin{width:14px;height:14px;vertical-align:0}
.ui-lbl.orange{background:var(--orange-tint);color:var(--orange-text)}
.ui-lbl.green{background:var(--green-tint);color:var(--green-text)}
.ui-lbl.red{background:var(--red-tint);color:var(--red-text)}
/* every label is a filled pill (one look, C12): grey is the muted words on the neutral fill, plain
   the text colour on it; there is no blue label (IR-15) */
.ui-lbl.grey{background:var(--surface-2);color:var(--text-muted)}
.ui-lbl.plain{background:var(--surface-2);color:var(--text)}
/* the app a row came from: its full name beside its own mark (Claude, ChatGPT, Codex: the official
   files, unmodified, static/logos/) or one neutral "connected app" icon; a dash when none is recorded.
   OpenAI's mark is black on the light theme and white on the dark one: two images, the theme shows one */
.ui-app{display:inline-flex;align-items:center;gap:.35rem;color:var(--text);font-size:.9rem;
  white-space:nowrap}
.ui-app svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);color:var(--text-muted);stroke-width:2}
.ui-app img.logo{width:16px;height:16px;flex:none;display:inline-block;object-fit:contain}
.ui-app img.on-light{display:none}
/* OpenAI's file keeps its clear space inside the picture (the blossom fills its middle half): drawn
   at twice the size in the same 16 px slot, the mark itself is as big as Claude's (T-201). The
   pictures sit out of the flow over their slot, so the row is no taller than Claude's (review F7) */
.ui-app .logo-box{position:relative;flex:none;width:16px;height:16px}
.ui-app img.on-light,.ui-app img.on-dark{position:absolute;left:-8px;top:-8px;width:32px;height:32px;
  pointer-events:none}
@media (prefers-color-scheme: dark){ :root:not([data-theme=light]) .ui-app img.on-light{display:none}
  :root:not([data-theme=light]) .ui-app img.on-dark{display:inline-block} }
@media (prefers-color-scheme: light){ :root:not([data-theme=dark]) .ui-app img.on-light{display:inline-block}
  :root:not([data-theme=dark]) .ui-app img.on-dark{display:none} }
:root[data-theme=dark] .ui-app img.on-light{display:none}
:root[data-theme=dark] .ui-app img.on-dark{display:inline-block}
:root[data-theme=light] .ui-app img.on-light{display:inline-block}
:root[data-theme=light] .ui-app img.on-dark{display:none}
.ui-app.none{color:var(--text-muted)}
.ui-app.unnamed .nm{color:var(--text-muted)}
/* a dash where a row has no risk label */
.ui-none{color:var(--text-muted)}
/* dates: relative within 7 days, then the date; the full date and time in the tooltip */
.ui-when{color:var(--text-muted);font-size:.9rem;white-space:nowrap;font-variant-numeric:tabular-nums}

/* tabs with counts */
.ui-tabs{display:flex;gap:.25rem;border-bottom:1px solid var(--card-border);margin:0 0 .75rem;overflow-x:auto}
.ui-tabs a{display:inline-flex;align-items:center;gap:.45rem;min-height:var(--ctl);padding:0 1rem;
  color:var(--text-muted);font-weight:700;text-decoration:none;border-bottom:3px solid transparent;
  margin-bottom:-1px;white-space:nowrap}
.ui-tabs a[aria-current]{color:var(--text);border-bottom-color:var(--orange)}
.ui-tabs .n{display:inline-grid;place-items:center;min-width:22px;min-height:22px;padding:0 6px;
  border-radius:999px;
  background:var(--surface-2);color:var(--text);font-size:.8rem}

/* quick-filter chips with counts: one row that scrolls sideways when it runs out of room, as a
   phone's filter strips do, never a ragged second row (the owner, 2026-10-25) */
.ui-chips{display:flex;flex-wrap:nowrap;gap:.4rem;margin:0 0 .6rem;overflow-x:auto;scrollbar-width:none;
  overscroll-behavior-x:contain;-webkit-overflow-scrolling:touch;scroll-padding:0 1rem;padding:1px 0}
.ui-chips::-webkit-scrollbar{display:none}
/* on every screen (C4 of the 0.7.48 round 2: from 600 px the chips wrapped and left "All 60" or
   "By an administrator 0" alone on a second row): one row, scrolling sideways with the fade where
   it runs out of room, as Material's filter chip rows do; every chip keeps its words on one line */
/* more chips that way (static/topbar.js): the edge fades out instead of cutting a chip (N12) */
/* (and a sideways strip of cards or covers: Home's decks on a phone, the deck's Scroll view rows;
   loop pass 5, P35: the second cover and its ⋮ cut flat at the panel's edge) */
:is(.ui-chips,.strip-fade).more-end{-webkit-mask-image:linear-gradient(to right,#000 calc(100% - 2.5rem),
  transparent);
  mask-image:linear-gradient(to right,#000 calc(100% - 2.5rem),transparent)}
:is(.ui-chips,.strip-fade).more-start{-webkit-mask-image:linear-gradient(to left,#000 calc(100% - 2.5rem),
  transparent);
  mask-image:linear-gradient(to left,#000 calc(100% - 2.5rem),transparent)}
:is(.ui-chips,.strip-fade).more-start.more-end{
  -webkit-mask-image:linear-gradient(to right,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to right,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent)}
.spanel .sp-clear[hidden]{display:none}
.ui-chip{flex:none;white-space:nowrap}
.ui-chip{display:inline-flex;align-items:center;gap:.35rem;min-height:var(--ctl);padding:0 .8rem;
  border-radius:999px;
  border:1px solid var(--control-border);color:var(--text);font-weight:700;font-size:.9rem;
  text-decoration:none;
  background:transparent}
.ui-chip:hover{color:var(--text);background:var(--surface-2)}
.ui-chip[aria-pressed=true],.ui-chip[aria-current]{background:var(--orange-tint);
  border-color:var(--orange-text);
  color:var(--orange-text)}
.ui-chip .n{color:var(--text-muted);font-weight:700}
.ui-chip[aria-pressed=true] .n,.ui-chip[aria-current] .n{color:inherit}
.ui-chip svg.i{width:max(15px,1.0714em);height:max(15px,1.0714em)}
.list-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.25rem 1rem;
  min-height:36px;margin:0 0 .5rem}
/* One rule for one action beside a heading (a list's heading, Alerts' title, Goldfish's guide): it
   rides on the heading's line at its own width while it fits there, and where it does not (large
   text on a phone) it takes its own line's full width, never alone at the line's start (UI-STD
   Rows of controls; loop pass 2, Q1: Home's All decks, Alerts' Settings, Hide the guide). The
   heading takes the line's spare room; the action's box grows only once it is on a line of its own */
:is(.list-head,.al-head,.gf-guide-head) > :is(h1,h2){flex-grow:1000}
:is(.list-head,.gf-guide-head) > :not(h1,h2):has(> :is(.btn,button):only-child),
.gf-guide-head > .gf-guide-btns,
.al-head > .al-acts:not(:has(button:not(:disabled))){display:flex;flex:1 1 auto;justify-content:flex-end}
:is(.list-head,.gf-guide-head) > :not(h1,h2):has(> :is(.btn,button):only-child) > :is(.btn,button),
.gf-guide-head > .gf-guide-btns > :is(.btn,button),
.al-head > .al-acts:not(:has(button:not(:disabled))) > :is(.btn,button,form){
  flex:1 1 auto;justify-content:center}
.list-head h2{margin:0;font-size:1.2rem}
.list-head h2 .ui-sub{font-size:1rem;margin:0;white-space:nowrap}
/* the note at the row's end, with or without a capsule in it (Reports: "Newest first" and "Show
   oldest first"), is level with the heading, and every list's head is the capsule's drawn height,
   so a head with one is no taller than a head without (loop round #18) */
.list-head > .ui-sub{margin:0;display:flex;align-items:center;gap:.5rem;min-width:0}
.list-head > .ui-sub .ui-dots.balanced > *{vertical-align:middle}
.list-head > .ui-sub .ui-cap{margin-block:-4px}

/* toolbar: one search box, then the filters; every piece grows, so each row is filled edge to edge
   and a filter that wraps never sits alone beside empty space */
.ui-tools{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:0 0 .75rem;
  container-type:inline-size}
.ui-tools > *{min-width:0}
.ui-tools .search{flex:2 1 20rem;min-width:0;align-self:stretch}
/* The one search field (ui.search_field, docs/UI-STANDARD.md): the magnifier inside the field at
   its left, on every page. Where the field's form submits, the magnifier is that form's submit
   button (.go: a whole 44 px tap target over the field's left end) and Enter submits too; a list's
   filter has the plain magnifier. The magnifier starts where a field's words would (its side
   padding, which gives way on a very narrow box as every field's does). */
/* (the side padding and the gap after the magnifier stay their 100% size at large text: the magnifier
   grows with the text since the 0.7.48 round 2, and the room it takes comes out of them, so a short
   hint ("Find", "Search") stays whole in a narrow box) */
.ui-search{--glass:min(1rem,4vw,14px);position:relative;display:flex;align-items:center;min-width:0;margin:0;
  font-weight:400}
.ui-search > input,.ui-search > input[type=search]{flex:1 1 auto;width:100%;min-width:0;margin:0;
  font-weight:400;padding-left:calc(var(--glass) + max(16px, 1.1429em) + min(.55rem, 8px));
  padding-right:min(1rem,14px);
  border:1px solid var(--control-border);border-radius:var(--radius)}
.ui-search > svg.i,.ui-search > .go > svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none;
  color:var(--text-muted)}
.ui-search > svg.i{position:absolute;left:var(--glass);top:50%;transform:translateY(-50%);
  pointer-events:none}
.ui-search > button.go{position:absolute;left:0;top:0;bottom:0;z-index:1;display:inline-flex;
  align-items:center;justify-content:flex-start;width:var(--ctl);min-width:var(--ctl);height:auto;min-height:0;
  margin:0;padding:0 0 0 var(--glass);border:0;border-radius:var(--radius) 0 0 var(--radius);
  background:transparent;box-shadow:none;cursor:pointer}
.ui-search > button.go:hover{background:transparent;filter:none}
.ui-search > button.go:hover > svg.i,.ui-search > button.go:focus-visible > svg.i{color:var(--text)}
.ui-search > button.go:focus-visible{outline:2px solid var(--focus);outline-offset:-3px}
/* the filters share a row with level tops: a wrapped value makes its box taller, not lower */
/* a filter is as wide as its chosen value needs (9rem at least), so a row that runs out of room
   wraps a whole control onto the next row before any value is cut (loop round #11) */
.ui-tools .f{flex:1 1 auto;min-width:min(100%,9rem);display:flex;align-items:center;align-self:stretch}
.ui-tools .f > :not(.msel-native){width:100%}  /* the hidden native select keeps its own size */
/* filter boxes that go together (a sort and a filter): they wrap as one piece and share its line,
   so one is never left alone on a row of its own (loop pass 1, P1.4) */
/* The group is one piece: its boxes side by side on one line, the group wrapping whole onto a
   line of its own where the row has no room for both (loop pass 2, Q1: at 884 px the finish wrapped
   under the sort inside the group, both floating between the row's two lines). Only a row too
   narrow for the two side by side (under 20em, the rule below) stacks them, each the whole line */
.ui-tools .ui-fgrp{display:flex;flex-wrap:nowrap;gap:.5rem;flex:1 1 auto;min-width:min(100%,18.5rem);
  align-self:stretch}
.ui-tools .ui-fgrp > .f{flex:1 1 9rem}
.ui-tools select{margin:0}
/* a phone: two a row. Three share one row (audit D31: never two and the third alone under them),
   each as wide as its value needs, with tighter sides so three values fit a 360 px phone whole;
   a value too long for that takes the next row whole, it is never cut or wrapped in its box */
@media (max-width:599.98px){ .ui-tools .f{flex:1 1 calc(50% - .5rem)}
  .ui-tools.n3 .f{flex:1 1 auto;min-width:0}
  .ui-tools.n3 .f :is(.msel-btn,select){padding-left:.6rem;padding-right:calc(.45rem + 14px);
    background-position:right .45rem center} }
/* Balanced rows, by the toolbar's own width (an open side panel narrows it as a Fold does,
   polish R5; C-FINDINGS F13): while the search (20em) and all the filters (9.5em each, .5em
   between) do not share one row, the search takes a row of its own and the filters the next;
   while even the filters do not fit one row, they go two a row. .nN says how many filters. */
@container (max-width:60em){ .ui-tools.n4 .search{flex-basis:100%} }
@container (max-width:50em){ .ui-tools.n3 .search{flex-basis:100%} }
@container (max-width:40em){ .ui-tools.n2 .search{flex-basis:100%} }
@container (max-width:39.5em){ .ui-tools.n4 .f{flex-basis:calc(50% - .25rem)} }
/* large text on a phone (the row under 20 em of its own text): one filter a row, so no choice is
   cut to "All…" (0.7.46 audit D31); it names .n3 and .n4 too, so the rules above for so many
   filters never keep two a row here */
@container (max-width:20em){ .ui-tools .f,.ui-tools.n3 .f,.ui-tools.n4 .f,.ui-tools .search{flex-basis:100%;
  grid-column:1 / -1}
  .ui-tools .ui-fgrp{flex-wrap:wrap} }
/* three filters that do not fit one row (3 × 9.5em and the gaps) would fall two and one, the last
   stretched alone across the row (audit N10: History at 717 px with 200% text): one a row instead.
   From 600 px only, since a phone keeps three a row at a third each (the media rule above) */
@media (min-width:600px){ @container (max-width:29.5em){ .ui-tools.n3 .f{flex-basis:100%} } }
.ui-note{color:var(--text-muted);font-size:.88rem;margin:.25rem 0 .75rem}
/* the empty state (ui.empty): a panel with a bold line, a muted line and at most one standard
   button; it stands in for the whole list or table (loop round #17) */
.ui-empty{padding:1rem;margin:0 0 1rem}
.ui-empty > p{margin:0;overflow-wrap:break-word}
.ui-empty > .t{font-weight:700;font-size:1rem;color:var(--text)}
.ui-empty > .d{margin-top:.25rem;color:var(--text-muted)}
.ui-empty > .go{margin-top:.75rem}
.ui-empty > .go .btn{margin:0}

/* the table: lined-up columns from 900 px (--cols); 600-899 px the low-priority columns
   (.md-hide) fold into a second line (.sub) under the title (--cols-md); below 600 px two-line rows
   (--cols-sm) with the status label beside the title (.stin) */
.ui-table{border:1px solid var(--card-border);border-radius:var(--radius-panel);background:var(--surface);
  margin:0 0 1rem}
.ui-table .tr{display:grid;grid-template-columns:var(--cols);align-items:center;gap:0 10px;
  min-height:var(--ctl);
  padding:.45rem 10px;border-top:1px solid var(--border-soft)}
.ui-table .tr:first-child{border-top:0}
.ui-table .th{font-size:.8rem;font-weight:700;color:var(--text-muted);text-transform:uppercase;
  letter-spacing:.03em;background:var(--surface-2);min-height:36px}
.ui-table .th button{all:unset;cursor:pointer;display:inline-flex;align-items:center;gap:.2rem}
.ui-table .th button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.ui-table .group{background:var(--surface-2);font-weight:700;grid-template-columns:var(--chk-col) 1fr auto}
.ui-table .group a{font-weight:700}
.ui-table .group .meta{color:var(--text-muted);font-weight:400;font-size:.88rem;white-space:nowrap}
.ui-table .tr.sel{background:var(--orange-tint)}
.ui-table .tr.open{box-shadow:inset 3px 0 0 var(--orange)}
.ui-table .title{min-width:0}
.ui-table .title .t{display:block;overflow-wrap:break-word}
.ui-table .title .no{color:var(--text-muted);font-weight:700;margin-right:.35rem;
  font-variant-numeric:tabular-nums}
.ui-table .title .deck{display:block;color:var(--text-muted);font-size:.86rem}
.ui-table .sub{display:none;margin-top:.3rem;gap:.35rem .6rem;flex-wrap:wrap;align-items:center}
.ui-table .stin{display:none}
.ui-table .chk{display:grid;place-items:center;width:32px;height:var(--ctl);margin:-.45rem 0;cursor:pointer}
.ui-table .chk input{width:max(20px,1.4286em);height:max(20px,1.4286em);margin:0;
  accent-color:var(--orange-ctl)}
.ui-table .act{justify-self:end}
.ui-table .act .acts{display:inline-flex;gap:.4rem}
.ui-table .act .btn,.ui-table .act button{white-space:nowrap;display:inline-flex;align-items:center;
  gap:.35rem}
.ui-table .act .chev{display:none}
.ui-table .flag{display:block;color:var(--text-muted);font-size:.84rem;margin-top:.15rem}
.ui-table .flag b{color:var(--red-text)}
.ui-table .sm-only{display:none}
.daygroup,.ui-table .tr.daygroup{background:transparent;color:var(--text-muted);font-weight:700;
  font-size:.85rem;
  grid-template-columns:1fr;min-height:32px}
  /* the tick box's cell is the 44 px target; it overhangs its 32 px column into the padding */
  .ui-table .chk{width:var(--ctl);margin:-.45rem calc((var(--chk-col) - var(--ctl)) / 2)}
  .ui-table .th button,.ui-table .group a{display:inline-flex;align-items:center;min-height:var(--ctl)}
@media (max-width:899.98px){
  .ui-table .tr{grid-template-columns:var(--cols-md)}
  .ui-table .md-hide{display:none}
  .ui-table .sub{display:flex}
}
@media (max-width:599.98px){
  .ui-table .tr{grid-template-columns:var(--cols-sm);padding:.55rem 8px}
  .ui-table .th{display:none}
  .ui-table .sm-hide,.ui-table .act .sm-hide{display:none}
  .ui-table .stin{display:inline-flex;margin-left:.35rem;vertical-align:middle}
  .ui-table .group{grid-template-columns:var(--chk-col) 1fr}
  .ui-table .group .meta{grid-column:2;white-space:normal}
  .ui-table .sm-only{display:inline;color:var(--text-muted);font-size:.84rem;flex-basis:100%}
  .ui-table .act .chev{display:inline-grid;place-items:center;width:var(--ctl-icon);height:var(--ctl);
    font-size:1.7rem;
    line-height:1;color:var(--text);flex-basis:auto}
  .ui-table .act:is(.ui-cap,.btn){padding:0;border:0;background:none}
  __ROWCHEV__
}
/* the same two folds by the table's own width in em (large text): a table narrower than 46em of
   its text folds its low-priority columns, one narrower than 38em takes the two-line rows. At 100%
   a table in a 52rem page has 49em and more, so neither fires; on a 600 px window beside the rail
   a table has about 35em, so the two-line rows do (loop pass 2, Q4: the comment said 38.4em). The
   first fold stays off the phone media rules, which already fold further. Each fold shows the
   stand-in of what it hides (.sub for md-hide, .sm-only for sm-hide) in the same rule, and no page
   may hide a stand-in again (tests/test_round2_pages.py, IR-48) */
.ui-table{container-type:inline-size}
@media (min-width:600px){ @container (max-width:46em){
  .ui-table .tr{grid-template-columns:var(--cols-md)}
  .ui-table .md-hide{display:none}
  .ui-table .sub{display:flex}
} }
@container (max-width:38em){
  .ui-table .tr{grid-template-columns:var(--cols-sm);padding:.55rem 8px}
  .ui-table .th{display:none}
  .ui-table .sm-hide,.ui-table .act .sm-hide{display:none}
  .ui-table .stin{display:inline-flex;margin-left:.35rem;vertical-align:middle}
  .ui-table .group{grid-template-columns:var(--chk-col) 1fr}
  .ui-table .group .meta{grid-column:2;white-space:normal}
  .ui-table .sm-only{display:inline;color:var(--text-muted);font-size:.84rem;flex-basis:100%}
  .ui-table .act .chev{display:inline-grid;place-items:center;width:var(--ctl-icon);height:var(--ctl);
    font-size:1.7rem;
    line-height:1;color:var(--text);flex-basis:auto}
  .ui-table .act:is(.ui-cap,.btn){padding:0;border:0;background:none}
  __ROWCHEV__
  /* a row list's main action is its chevron here too, as on a phone */
  .ui-table.ui-rows .tr:not(.group) .act > .btn{padding:0;border:0;background:none}
}
/* A row list (Proposals, History, Reports; the 0.7.46 redesign, screen 6): one line per entry at
   every width. A tick box where the list has one, the title with its facts line (.sub) under it,
   then the row's one main action as a capsule and its ⋮ together at the end, never on a line of
   their own. The columns a wide table lined up are the facts line here, so there is no header to
   fold away (the waiting list keeps its check-every row). */
/* the gaps and side padding in px: larger text widens the words, not the space between them.
   --row-pad is the row's side padding; --row-edge is where the row's marks sit in from its edge:
   the ⋮ icon (a 44 px box, 12 px of air, pulled 8 px into the padding) and the tick box (its 44 px
   cell overhangs the padding by 6 px) */
.ui-table.ui-rows .tr{--row-pad:10px;--row-edge:14px;grid-template-columns:var(--cols);gap:0 8px;
  padding:.5rem var(--row-pad)}
.ui-table.ui-rows .tr.th{grid-template-columns:var(--cols)}
.ui-table.ui-rows .title .t{font-weight:600}
.ui-table.ui-rows .title .t a{font-weight:600}
.ui-table.ui-rows .sub{display:flex;margin-top:.25rem}
.ui-table.ui-rows .flag{margin-top:.2rem}
.ui-table.ui-rows .tr .act{display:flex;align-items:center;justify-content:flex-end;gap:.15rem;
  justify-self:end;margin-right:-8px}
/* the actions sit on the title's line, whatever the lines under it (a History entry has three):
   their 44 px boxes centre on the first line, at any text size */
.ui-table.ui-rows .tr:not(.group) .act{align-self:start;margin-top:calc(.675em - 22px)}
/* from 600 px the main action is a standard button (docs/UI-STANDARD.md: an action that opens a page
   or a panel), 44 px tall with an edge: it and the ⋮ start level with the title's line, inside the
   row's padding */
@media (min-width:600px){ .ui-table.ui-rows .tr:not(.group) .act{margin-top:0} }
.ui-table.ui-rows .act :is(.ui-cap,.btn){margin:0;white-space:nowrap}
.ui-table.ui-rows .act .kebab{flex:none}
/* large text on a narrow phone (the list under about 20 em of its own text: 200% at 375 px): a row
   keeps its main action (UI-STANDARD Buttons: on a phone a row's main action is its 44 px chevron;
   loop pass 4 A5: the chevron, and a group's Open deck, had gone at 200%). A group row's action
   wraps under the deck's name instead, so the name keeps room for whole words */
.ui-table.ui-rows{container-type:inline-size}
@container (max-width:20em){
  .ui-table.ui-rows .tr.group{display:flex;flex-wrap:wrap;gap:.25rem 8px}
  .ui-table.ui-rows .tr.group > :first-child{flex:none}
  .ui-table.ui-rows .tr.group .m{flex:1 1 min(8em,calc(100% - 52px))}
  /* ... the whole width under it, never alone at the line's far end (loop pass 4, A20) */
  .ui-table.ui-rows .tr.group .act:is(.act){flex:1 1 100%;display:flex;margin:0}
  .ui-table.ui-rows .tr.group .act > :is(.btn,.ui-cap){flex:1 1 auto;justify-content:center}
  /* a label in a row's facts line leaves its icon out, so its word keeps inside the label beside
     the row's action (loop pass 4: "Snapshot" ran past its grey label at 200% on a 320 px phone;
     the hide-the-icon pattern of the folder lists) */
  .ui-table.ui-rows .tr .sub .ui-lbl > svg{display:none}
  /* ... and a row's main action and its ⋮ stand one over the other at its end, so the title and its
     facts keep the width of one control more ("Snapshot" with the browser's font doubled) */
  .ui-table.ui-rows .tr:not(.group) .act:has(> .kebab){flex-direction:column;align-items:flex-end;gap:0}
  .ui-table.ui-rows .tr:not(.group) .act > .kebab{align-self:flex-end} }  /* (menus.py centres it) */
.ui-table.ui-rows .act .acts[hidden]{display:none}
/* a deck's group row: the name with its count under it, Open deck at the end */
.ui-table.ui-rows .tr.group{grid-template-columns:var(--chk-col) minmax(0,1fr) auto;min-height:52px}
.ui-table.ui-rows .tr.group.nochk{grid-template-columns:minmax(0,1fr) auto}
.ui-table.ui-rows .group .m{display:flex;flex-direction:column;min-width:0}
.ui-table.ui-rows .group .m small{font-weight:400;color:var(--text-muted);font-size:.86rem}
.ui-table.ui-rows .group .m a{font-weight:700}
.ui-table.ui-rows .group .meta{white-space:normal}
/* a capsule on the group row's darker ground stays visible */
.ui-table.ui-rows .tr.group .ui-cap{background:var(--surface-3) padding-box}
/* the group's Open deck has no ⋮ beside it: its drawn edge (inside the capsule's transparent
   border) sits at --row-edge, where the ⋮ icon and the tick box do, not pulled into the padding
   as the actions cell is for the ⋮ (polish R4) */
.ui-table.ui-rows .tr.group .act{margin-right:calc(var(--row-edge) - var(--row-pad))}
@media (max-width:599.98px){
  .ui-table.ui-rows .tr{--row-pad:8px}
  .ui-table.ui-rows .tr .act{margin-right:-6px}
  /* the main action is its chevron: the title keeps its line at any text size */
  .ui-table.ui-rows .act > :is(.ui-cap,.btn){padding:0;margin:0;border:0;background:none}
  .ui-table.ui-rows .act > :is(.ui-cap,.btn):hover{background:var(--surface-2)}
  .ui-table.ui-rows .tr.group{grid-template-columns:var(--chk-col) minmax(0,1fr) auto}
  .ui-table.ui-rows .tr.group.nochk{grid-template-columns:minmax(0,1fr) auto}
  /* the group's Open deck keeps its capsule inside the row (audit D10), its edge at --row-edge
     (the capsule has no transparent border here) */
  .ui-table.ui-rows .tr.group .act{margin-right:calc(var(--row-edge) - var(--row-pad))}
  .ui-table.ui-rows .tr.group .act > :is(.ui-cap,.btn){display:inline-flex;align-items:center;padding:0 .6rem;
    min-height:var(--ctl);margin:0}
  .ui-table.ui-rows .tr.group .act > .btn{border:1px solid var(--control-border);background:var(--surface)}
  /* a title's own link (a History deck name, a report's) is a finger-sized target: its tap area
     grows above and below the words without moving the lines around it (F14) */
  .ui-table.ui-rows .title .t a,.ui-table.ui-rows .title a.t{display:inline-block;padding:13px 0;
    margin:-13px 0;max-width:100%}
}
/* a link inside a line of text (a row's title, a deck named in a panel, a widget or a report's
   facts line, the Install page's address): on a touch screen its tap area grows above and below
   the words to 44 px without moving the lines around it (the padding makes the box, the negative
   margins keep the line box as it is) */
  .ui-table .title .t a,.ui-table .title a.t,.ui-table .tr.group > span a:not(.ui-cap,.btn),.ui-meta dd a,
  .wdg .det a:not(.ui-cap,.btn),
  .rv-meta a,.inst a.mdaddr,a.tap{display:inline-block;padding:14px 0;margin:-14px 0;min-width:var(--ctl);
    /* a box drawn whole is as wide as its longest word (overflow-wrap:break-word does not narrow it):
       at most its line, so a member's 22-letter name breaks inside the line (loop pass 4: 361 px
       in a 344 px window at 200%) */
    max-width:100%}

/* buttons: one orange main button; Reject, Delete and Remove as a red outline; the rest plain */
.btn-outline-danger,button.btn-outline-danger{background:transparent;color:var(--danger-text);
  border:1px solid var(--danger-text);font-weight:700}
.btn-outline-danger:hover,button.btn-outline-danger:hover{background:var(--red-tint);color:var(--danger-text)}
/* plain is the same look as every other button: one secondary look (docs/UI-STANDARD.md) */
.btn-plain,button.btn-plain{background:var(--surface);border:1px solid var(--control-border);
  color:var(--text);font-weight:700}
.linkbtn{display:inline-flex;align-items:center;min-height:var(--ctl);padding:0 .4rem;font-weight:700}
@media (pointer:fine){.linkbtn{min-height:32px}}
/* No bare blue text for an action or a way to go (0.7.46). A small one inside a line or a row (Why,
   Group by deck, Open as a full page, Undo, a row's Open) is a grey capsule like .disc, without the
   chevron: 36px drawn inside a 44px tap area. */
.ui-cap{--hang:4px;display:inline-flex;align-items:center;gap:6px;box-sizing:border-box;
  /* the transparent border hangs over the capsule's sides (the negative margins), so the width it
     may take is its cell's plus that hang: 100% alone squeezed a capsule whose cell was sized to
     it (the Watchlist's Price alert defaults wrapped inside its pill, polish R3) */
  max-width:calc(100% + 2 * var(--hang));
  min-height:var(--ctl);margin:0 calc(-1 * var(--hang));padding:4px 12px;border:var(--hang) solid transparent;
  border-radius:22px;
  background:var(--surface-2) padding-box;color:var(--text);font:inherit;font-weight:600;
  font-size:.86rem;line-height:1.2;text-decoration:none;vertical-align:middle;cursor:pointer}
.ui-cap:hover{background:var(--surface-3) padding-box;color:var(--text)}
.ui-cap:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
/* the icon grows with the words (200% text) */
.ui-cap svg.i{width:max(16px,1.3em);height:max(16px,1.3em);flex:none}
/* a row of capsules (Your Archidekt lists on Account details): they wrap, with room between */
.ui-caps{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;margin-left:4px}
/* a title that opens its row or group, or a deck named in a panel or a widget: the text colour,
   bold, underlined on hover and focus, so the page carries no blue text */
.ui-table .title .t a,.ui-table .title a.t,.ui-table .tr.group > span a:not(.ui-cap,.btn),.ui-meta dd a,
.wdg .det a:not(.ui-cap,.btn),
.trend .tdata th a{color:var(--text);font-weight:700;text-decoration:none}
.ui-table .title .t a:hover,.ui-table .title a.t:hover,.ui-table .tr.group > span a:hover,
.ui-meta dd a:hover,.wdg .det a:not(.ui-cap,.btn):hover,.trend .tdata th a:hover,
.ui-table .title .t a:focus-visible,.ui-table .title a.t:focus-visible,
.ui-table .tr.group > span a:focus-visible,.ui-meta dd a:focus-visible,
.wdg .det a:not(.ui-cap,.btn):focus-visible,
.trend .tdata th a:focus-visible{
  color:var(--text);text-decoration:underline}

/* a line of short facts with a dot between them ("Last check today · Prices from Scryfall"): the
   dot is drawn before each item but the line's first, in the gap, and a wrapped line's first item
   loses its dot at the clipped edge, so no dot is ever left dangling at a line end (polish C1).
   Only the left edge is clipped: a capsule's transparent hang (.ui-cap's --hang, part of its tap
   area) may reach past the other edges, where overflow:hidden cut it off */
/* ui.breakable: a long value breaks at its marks (its <wbr>), inside a piece only when the piece
   alone is wider than the line; under a box's overflow-wrap:break-word its narrowest size was one
   letter, so it broke anywhere (confirmation P-14: "alice@example.tes/t") */
/* ... and the word is a box of its own (ui.whole_tokens), so where it fits the next line it moves
   there whole rather than break at a mark (loop pass 5, P4: "MTG_" / "WATCHLISTS_ENABLED") */
.brk{display:inline-block;max-width:100%;vertical-align:bottom;overflow-wrap:break-word;word-break:normal}
/* a count against its limit ("12 / 5000", ui.counted) keeps its own width beside the help line */
[data-counter]{flex:none;white-space:nowrap}
.ui-dots{display:flex;flex-wrap:wrap;align-items:center;gap:.15rem .85rem;clip-path:inset(-8px -8px -8px 0)}
.ui-dots > *{position:relative;min-width:0}
.ui-dots > * + *::before{content:"·";position:absolute;left:-.55rem;top:0;color:var(--text-muted)}
/* no dot before a chip, a label or a button (or the item that wraps one): drawn at the top of a
   taller item, the dot floated above the words' line (polish batch 3 N2); the gap alone sets it off */
.ui-dots > * + :is(.ui-cap,.ui-chip,.ui-lbl,.btn,.btn-plain,
  :has(> .ui-cap,> .ui-chip,> .ui-lbl,> .btn,> .btn-plain))::before{content:none}
/* .balanced: the same facts as running text, so the browser balances the lines (no fact left
   alone under a full line: polish C1). Each fact carries the gap before it as a margin; the line
   starts that far early and clips the strip, so a line's first fact sits on the edge and the dot
   drawn before it falls in the clipped strip. A fact is a block in the line (inline-block): whole
   where it fits, and only one wider than the line itself (a long fact in a phone's half-width tile,
   or at 200% text) wraps inside instead of being cut off at the edge (re-check S5). */
.ui-dots-w{display:block;min-width:0;overflow-x:clip;overflow-clip-margin:0}
.ui-dots.balanced{display:block;text-wrap:balance;margin-left:-.85rem;clip-path:inset(0 0 0 .85rem)}
.ui-dots.balanced > *{display:inline-block;margin-left:.85rem;white-space:normal;vertical-align:top}
/* the sticky action bar while a list has a selection */
.ui-bar{position:sticky;bottom:.75rem;z-index:20;display:flex;flex-wrap:wrap;
  align-items:center;gap:.5rem;padding:.6rem .75rem;margin:.5rem 0 1rem;background:var(--surface);
  border:1px solid var(--card-border);border-radius:var(--radius-lg);box-shadow:var(--shadow)}
.ui-bar[hidden]{display:none}
.ui-bar .count{font-weight:700;margin-right:auto}
.ui-bar button,.ui-bar .btn{margin:0}
/* the slim bar (final audit F01): × Cancel at the left, the count, Select all, a ⋯ menu with the
   rest, then the one red action: one row on a phone. Its menu opens upward, above the bar. */
.ui-bar.slim{gap:.3rem;padding:.35rem .5rem;container-type:inline-size}
.ui-bar.slim .count{min-width:0;overflow-wrap:break-word;font-size:.95rem}
.ui-bar.slim > .btn,.ui-bar.slim > button{flex:0 0 auto;display:inline-flex;align-items:center;gap:.35rem;
  padding:.35rem .6rem}
.ui-bar.slim > .icon-only,.ui-bar.slim summary.icon-only{width:var(--ctl);min-width:var(--ctl);padding:0;
  justify-content:center;gap:0}
.ui-bar.slim details.dd .menu{top:auto;bottom:calc(100% + .25rem);right:0;min-width:12rem}
.ui-bar.slim details.dd .menu a,.ui-bar.slim details.dd .menu button{min-height:var(--ctl)}
.ui-bar.slim > .btn{min-width:var(--ctl)}
/* a narrow bar (a phone, or large text) keeps the red action's icon and drops its word; the
   narrowest (a 360 px phone) keeps the count's number and leaves its word to screen readers
   (a 1 px clipped box in the line, as .sr-only draws one but inline, so "1 selected" still reads
   as one phrase; a zero font size kept it too but read as text that does not grow with the text
   size). The sizes are the bar's content box. */
@container (max-width:29em){ .ui-bar.slim > .btn .lbl{display:none} }
@container (max-width:23.5em){ .ui-bar.slim .count .lbl{display:inline-block;width:1px;height:1px;
  padding:0;margin:-1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap;border:0;vertical-align:top} }
/* it stays above the phone's bottom tab bar (--tab-room: its real height, static/topbar.js; 4rem
   without scripts covers it at 200% text) */
.has-tabbar .ui-bar{bottom:calc(var(--tab-room,0px) + .75rem)}
@media (max-width:599.98px){
  .has-tabbar .ui-bar{bottom:calc(var(--tab-room,calc(max(56px,
  4rem) + env(safe-area-inset-bottom))) + .5rem)} }

/* paging: "1-25 of 51", Newer and Older */
.ui-pager{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem;
  margin:.5rem 0 1rem}
.ui-pager .info{color:var(--text-muted)}
.ui-pager .btns{display:flex;flex-wrap:wrap;gap:.5rem}
.ui-pager .btns .btn,.ui-pager .btns button{margin:0}
.ui-pager button[disabled],.ui-pager .btn[aria-disabled=true]{opacity:.55}

/* opening one item: from 1100 px a side panel beside the list (a split, not an overlay: the
   list folds to its 600-899 layout and stays in view); narrower, the item is its own page */
.ui-split{position:relative}
.ui-drawer{display:none}
@media (min-width:1100px){
  main.wrap.ui-wide:has(.ui-split.with-panel){max-width:1200px}
  /* 440 px, or 36% of the page where that is less; with larger text it grows with the text (22em,
     less than either at 100%), up to half the page: at 200% a 440 px panel wrapped Apply onto three
     lines and its answer covered its own notice (0.7.48 round 2) */
  .ui-split.with-panel{display:grid;grid-template-columns:minmax(0,1fr) min(max(min(440px, 36%), 22em), 50%);
    gap:1rem;
    align-items:start}
  .ui-split.with-panel .ui-drawer{display:block;position:sticky;top:var(--bar-room,60px);
    max-height:calc(100vh - var(--bar-room,60px) - 12px);overflow:auto;background:var(--surface);
    border:1px solid var(--card-border);border-radius:var(--radius-panel);padding:1rem 1.25rem 1.5rem;
    box-shadow:var(--shadow)}
  .ui-split.with-panel .page-only{display:none}
  .with-panel .ui-table .tr{grid-template-columns:var(--cols-md)}
  .with-panel .ui-table .md-hide{display:none}
  .with-panel .ui-table .sub{display:flex}
  /* the tiles beside the open panel go two a row: four narrow columns wrapped every label
     (loop round #19) */
  .with-panel .ui-widgets{--wdg-min:calc(50% - .375rem)}
  /* ... and the panel's answer: as the phone's bar does, only the buttons (.choice: the lock's note, Apply,
     Reject and Not now) stay at the panel's foot while the proposal scrolls above them, in the answer's
     orange frame and tint (pass 1) over the panel's surface, so the proposal does not show through. The
     heading "Apply to Archidekt?" and what applying does flow in the panel after the proposal (loop pass 2,
     Q5: the whole block pinned took 59% of a laptop's panel at 125% text and covered Expires, Version and
     "What will change"). The block and its form give their box to the panel (display:contents), so the
     buttons pin to the panel's foot rather than to the foot of the block they sit in */
  .ui-split.with-panel .ui-drawer .apply,.ui-split.with-panel .ui-drawer .apply > form.guarded{
    display:contents}
  .ui-split.with-panel .ui-drawer .apply > :first-child{margin-top:1rem}
  .ui-split.with-panel .ui-drawer .apply form.guarded .choice{position:sticky;z-index:2;
    /* at the panel's very foot, over its bottom padding: 1.5rem more of the proposal in view */
    bottom:-1.5rem;
    margin:.75rem 0 0;padding:.3rem .5rem .5rem;border:2px solid var(--orange);
    border-radius:var(--radius-panel);
    background:linear-gradient(var(--orange-tint),var(--orange-tint)),var(--surface)}
  /* taller than a third of the panel (very large text), the buttons sit in the panel's flow after
     the proposal, as the phone's bar does past a third of the screen (static/clickguard.js marks
     the form .tall) */
  .ui-split.with-panel .ui-drawer .apply form.guarded.tall .choice{position:static}
  /* more of the proposal below (static/topbar.js marks the panel more-end): the panel fades at its
     foot, just above its pinned buttons, or at its own foot where nothing is pinned (loop pass 5) */
  .ui-split.with-panel .ui-drawer.more-end .apply form.guarded:not(.tall) .choice::before{content:"";
    position:absolute;left:-2px;right:-2px;bottom:calc(100% + 2px);height:2.5rem;pointer-events:none;
    background:linear-gradient(to bottom,transparent,var(--surface))}
  .ui-split.with-panel .ui-drawer.more-end:not(:has(.apply form.guarded:not(.tall) .choice)){
    -webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent);
    mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent)}
}
@media (max-width:1099.98px){
  .ui-split.with-panel .list-only{display:none}
  .ui-split.with-panel .ui-drawer{display:block;max-width:44rem;margin:0 auto}
  .ui-split.with-panel .panel-only{display:none}
}
/* a panel's buttons fill their rows: when they wrap, no button is left alone at one side */
.ui-drawer .ui-actions form{display:flex;flex:1 1 auto;margin:0}
.ui-drawer .ui-actions .btn,.ui-drawer .ui-actions button{flex:1 1 auto;margin:0}
/* a drawer narrow in its own text (under 20em: 200% text on a phone) puts each fact under its
   key: "Proposed by" and "An assistant" do not fit side by side at 320 px (batch 10, AB6) */
.ui-drawer{container-type:inline-size}
@container (max-width:20em){ .ui-drawer .ui-meta{grid-template-columns:minmax(0,1fr)} }
.ui-drawer .dh{display:flex;align-items:flex-start;gap:.5rem;margin:0 0 .5rem}
.ui-drawer .dh h2{margin:0;flex:1;overflow-wrap:break-word}
/* the item as its own page: its page title (side_panel's page_title) under the way back */
.ui-drawer h1.page-only{margin:0}
.ui-drawer h1 + .dh{margin-top:.5rem}
.ui-drawer .close{min-width:var(--ctl-icon);min-height:var(--ctl);display:inline-grid;place-items:center;
  background:transparent;
  border:1px solid var(--control-border);padding:0;color:var(--text);text-decoration:none}
.ui-drawer .pills{display:flex;flex-wrap:wrap;gap:.4rem;margin:0 0 .75rem}
/* the value column may shrink (minmax(0,…)): at large text on a narrow screen a value such as an
   app's name wraps instead of pushing the list, and the page, past the window's edge. The label
   column takes at most half the width (its words wrap past that), so a value kept on one line,
   such as a time, still has room beside it */
.ui-meta{display:grid;grid-template-columns:fit-content(40%) minmax(0,1fr);gap:.35rem 1rem;margin:0 0 1rem;
  font-size:.95rem}
.ui-meta dt{color:var(--text-muted)} .ui-meta dd{margin:0;overflow-wrap:break-word}
/* the app's name goes under its icon when it has no room beside it (200% text on a phone) */
.ui-meta dd .ui-app{white-space:normal;flex-wrap:wrap}
.ui-why{color:var(--text-muted);font-size:.88rem}
/* a proposal's changes: ADD / REMOVE / QTY, the card and the count */
ul.ui-chg{padding:0;border:1px solid var(--card-border);border-radius:var(--radius-panel);
  margin:.5rem 0 .75rem}
.ui-chg li{display:grid;grid-template-columns:5.5rem 1fr auto;align-items:center;gap:.6rem;min-height:40px;
  padding:.3rem .6rem;border-top:1px solid var(--border-soft);list-style:none;margin:0}
.ui-chg li:first-child{border-top:0}
.ui-chg .k{font-size:.75rem;font-weight:900;text-align:center;border-radius:3px;padding:.15rem 0;
  letter-spacing:.04em}
.ui-chg .add .k{color:var(--green-text);border:1px solid var(--green-text)}
.ui-chg .rm .k{color:var(--red-text);border:1px solid var(--red-text)}
.ui-chg .qty .k{color:var(--orange-text);border:1px solid var(--orange-text)}
.ui-chg .rm .n{text-decoration:line-through}
.ui-chg .d{font-weight:900;font-variant-numeric:tabular-nums}
.ui-chg .add .d{color:var(--green-text)} .ui-chg .rm .d{color:var(--red-text)}
.ui-actions{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.75rem 0 .25rem}
/* a full-page form's Save: at the right end of its row (owner's pass-4 answer Q14, as Material
   places a form's confirming action); full width on a phone; in the Android app at the top right
   of its form, where Android puts a full-screen form's Save */
.ui-actions.form-save{justify-content:flex-end}
/* a card's one action under its sentence (owner's pass-4 answer Q6): in the middle of its row, never
   alone at one side (UI-STANDARD Rows of controls) */
.ui-actions.center{justify-content:center}
@media (max-width:599.98px){ .ui-actions.form-save > :is(button,.btn){flex:1 1 100%} }
html body.app form:has(> :is(.form-save,.set-save,.bn-save,.ds-save)){display:flex;flex-direction:column}
html body.app form > :is(.form-save,.set-save,.bn-save,.ds-save){order:-1;justify-content:flex-end;
  border-top:0;margin:0 0 .75rem;padding-top:0}
html body.app form > :is(.form-save,.set-save,.bn-save,.ds-save) > :is(button,.btn,.primary){flex:0 0 auto}
/* ... on its heading's row (static/topbar.js; loop pass 5, P32): the heading takes the room, the Save
   row its own width; a heading too long for both lines up over a Save row that fills the line */
.save-head{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;margin:0 0 .5rem}
html body.app .save-head > :is(h2,h3,.gh){flex:1000 1 12em;min-width:0;margin:0}
html body.app .save-head > :is(.form-save,.set-save,.bn-save,.ds-save){flex:1 1 auto;min-width:0;order:0;
  margin:0;
  padding:0;border:0;display:flex;justify-content:flex-end}
html body.app .save-head > :is(.form-save,.set-save,.bn-save,.ds-save) > :is(button,.btn,.primary){
  flex:1 1 auto;
  min-width:0;max-width:100%;white-space:normal}
/* an empty "unsaved" note takes no gap beside the Save */
html body.app .save-head > .set-save{column-gap:0}
html body.app .save-head > .set-save > .ui-hint:not(:empty){margin-right:1rem}
.ui-actions button,.ui-actions .btn,.ui-actions form > button{margin:0}
.ui-actions form{display:contents}
.ui-hint{color:var(--text-muted);font-size:.84rem;margin:.25rem 0 0}
.ui-section{margin:1.25rem 0 .4rem;font-size:1.05rem}
.ui-next{margin:0 0 .75rem;padding:.5rem .75rem;border-left:3px solid var(--text-muted);
  background:var(--surface-2)}

/* forms (Account, Settings): rows that line up, one panel per topic, in the 52rem column */
.ui-form{max-width:52rem}
.ui-card{border:1px solid var(--card-border);border-radius:var(--radius-panel);background:var(--surface);
  padding:1rem;margin:0 0 1rem}
/* 6vw: "Collaborators" whole at 200% text */
.ui-card > h2{margin:0 0 .25rem}
.ui-card > .ui-sub{margin:0 0 .75rem}
.ui-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,min(16rem,100% - 9em));gap:.25rem 1rem;
  align-items:center;
  padding:.6rem 0;border-top:1px solid var(--border-soft)}
.ui-row:first-of-type{border-top:0}
.ui-row .lab{font-weight:700;margin:0} .ui-row .help{grid-column:1;color:var(--text-muted);font-size:.86rem}
.ui-row .ctl{grid-column:2;grid-row:1 / span 2;min-width:0}
@media (max-width:599.98px){.ui-row{grid-template-columns:1fr}.ui-row .ctl{grid-column:1;grid-row:auto}}
/* a switch ends its label's row at every width (the settings-list style, final polish P-10): its
   column is its own width, so the label and its help take the rest of the row (loop pass 2, Q7.2:
   in the pick lists' 16rem column the switch sat mid-row, the words squeezed into a third of it) */
.ui-row:has(> .ctl > .switch){grid-template-columns:minmax(0,1fr) auto}
.ui-row:has(> .ctl > .switch) .ctl{grid-column:2;grid-row:1 / span 2;justify-self:end}
/* a row in a card too narrow, in its own text, for a pick list's words beside the label (a tablet
   at 200% text): the control goes under its label, the row's width, as on a phone; a switch stays at
   the end of its label's row (C17 of the 0.7.48 round 2: "Automatic (Archidekt picks)" cut short) */
@container (max-width:30em){ .ui-row:not(:has(> .ctl > .switch)){grid-template-columns:1fr}
  .ui-row:not(:has(> .ctl > .switch)) .ctl{grid-column:1;grid-row:auto} }
/* a card too narrow for the label's words and its help beside the switch (320 px at 200% text): the
   switch stays at the end of the label's line and the help takes the row under both (loop pass 5,
   P32: under the label it sat alone at the right of its own line; loop pass 2, Q7.2) */
.mtgbox .body{container-type:inline-size}
@container (max-width:11em){
  .ui-row:has(> .ctl > .switch) .ctl{grid-row:1;align-self:start}
  .ui-row:has(> .ctl > .switch) .help{grid-column:1 / -1}}
/* a setting's name with a word wider than the room beside its switch (320 px at 200% text:
   "Theorycrafted"): the name takes the row, and the switch starts the line under it with the help
   beside it (static/topbar.js wide-word), so the word stays whole and the switch is never alone */
.ui-row.wide-word:has(> .ctl > .switch){grid-template-columns:auto minmax(0,1fr)}
.ui-row.wide-word:has(> .ctl > .switch) > .lab{grid-column:1 / -1;grid-row:1}
.ui-row.wide-word:has(> .ctl > .switch) > .ctl{grid-column:1;grid-row:2;align-self:start;justify-self:start}
.ui-row.wide-word:has(> .ctl > .switch) > .help{grid-column:2;grid-row:2}
/* (narrower still, a 320 px phone with the browser's text doubled: the help's words take the row
   under the switch, which starts its own line under the name, as a form's control under its label) */
@container (max-width:8.5em){ .ui-row.wide-word:has(> .ctl > .switch) > .help{grid-column:1 / -1;grid-row:3} }
.ui-checks{display:flex;flex-direction:column;gap:.25rem}
.ui-checks label{display:flex;align-items:center;gap:.6rem;min-height:var(--ctl);margin:0;font-weight:400}
.ui-checks input{width:max(20px,1.4286em);height:max(20px,1.4286em);margin:0;accent-color:var(--orange-ctl)}
.ui-locked{display:inline-flex;align-items:center;gap:.3rem;color:var(--text-muted);font-size:.84rem}
/* the admin pages' tabs and the lists' tabs: the site's one switch (.hubseg), full width */
.adm-nav{display:flex;width:100%;margin:0 0 .75rem}

/* dashboard pages: a row of widgets (quick starts), then the full list */
/* the fold on phones (ui.widgets): the tick box is read by screen readers and the keyboard, its
   label is the one line shown; from 600 px both are gone and the widgets show whole */
.glance-tgl{position:absolute;width:var(--ctl);height:var(--ctl);margin:0;opacity:0;pointer-events:none}
.glance-lbl{display:none}
@media (min-width:600px){.glance-tgl{display:none}}  /* no fold: nothing for the keyboard to reach */
@media (max-width:599.98px){
  .glance-lbl{display:flex;align-items:center;gap:.5rem;min-height:var(--ctl);margin:0 0 .75rem;
    padding:0 .75rem;
    border:1px solid var(--card-border);border-radius:var(--radius-panel);background:var(--surface);
    font-weight:700;cursor:pointer}
  .glance-lbl > span{flex:1 1 auto;min-width:0;overflow-wrap:break-word}
  /* narrow in its own text (200% on a phone): the bar's words get the icon's room, so "10 entries ·
     10 added this week" takes two lines, not three squeezed beside the icon (loop pass 4, settled
     item 50, as the hide-icon rule of the other narrow rows) */
  .glance-lbl{container-type:inline-size}
  @container (max-width:16em){ .glance-lbl > svg.i:first-child{display:none} }
  .glance-lbl svg.i{width:max(18px,1.2857em);height:max(18px,1.2857em);flex:none}
  .glance-lbl svg.i:last-child{transition:transform .15s}
  .glance-tgl:focus-visible + .glance-lbl{outline:2px solid var(--focus);outline-offset:2px}
  .glance-tgl:checked + .glance-lbl{border-bottom-left-radius:0;border-bottom-right-radius:0;margin-bottom:0}
  .glance-tgl:checked + .glance-lbl svg.i:last-child{transform:rotate(180deg)}
  .glance-tgl:not(:checked) + .glance-lbl + .ui-widgets{display:none}
  /* the fold's padding stops at its 100% size (11 px): larger text widens the words, not the
     frame, so a 320 px phone keeps "Gateway" whole in a tile at 200% (audit 71911eba M1) */
  .glance-tgl:checked + .glance-lbl + .ui-widgets{padding:min(.75rem,11px);margin-bottom:1rem;
    border:1px solid var(--card-border);
    border-top:0;border-radius:0 0 var(--radius-panel) var(--radius-panel);background:var(--surface-2)} }
.ui-widgets{display:flex;flex-wrap:wrap;gap:.75rem;margin:0 0 1.25rem}
/* (0.7.47 polish) a row of tiles that wraps: each tile at least --wdg-min wide, and the tiles of a
   last row that is not full share its width, so five tiles never leave a hole at the bottom right
   as a grid's columns did; a page asks for N a row with --wdg-min: calc(100% / N - the gaps) */
.ui-widgets > *{flex:1 1 min(100%,var(--wdg-min,13rem));min-width:0}
.wdg{display:flex;flex-direction:column;gap:.35rem;min-width:0;padding:.85rem 1rem;background:var(--surface);
  border:1px solid var(--card-border);border-radius:var(--radius-panel)}
/* the label wraps at its spaces beside its icon, and a word too wide for the room beside the icon
   goes whole under it (audit 71911eba M1: "ASSISTAN/TS" on a 320 px phone at 200% text) */
.wdg .lab{display:flex;flex-wrap:wrap;align-items:flex-start;gap:.4rem;color:var(--text-muted);
  font-size:.85rem;font-weight:700;text-transform:uppercase;letter-spacing:.03em;line-height:1.3}
.wdg .lab svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none;
  margin-top:max(0px,calc(.65em - 8px))}
/* the words (.t) take the room beside the icon and wrap there, so the icon is never left alone on
   a line above them (loop round #13); they need their longest word's width, so only a word wider
   than that room takes the next line whole */
.wdg .lab > .t{flex:1 1 0;min-width:min-content}
/* the big value: a row of flex items, the number and its unit beside it or, where the two do not
   share the line, the unit whole on the next. The words wrap at their spaces only, never inside
   a word: a number ("$310.00", "1,234", "0.7.46") has no space and so is never broken ("$310./00"
   at 200% text, final polish Z5), a unit wraps only when wider than the tile ("100 / cards"), and
   a value made of words ("Gateway only", "Too few games to tell yet") wraps between them. No
   nowrap: it clipped "Gateway only" at 200% text (audit 71911eba M1) */
.wdg .big{font-size:2rem;font-weight:900;line-height:1.1;font-variant-numeric:tabular-nums;min-width:0;
  display:flex;flex-wrap:wrap;align-items:baseline;column-gap:.35rem;overflow-wrap:normal}
.wdg .big small{font-size:.95rem;font-weight:700;color:var(--text-muted)}
/* a price nobody knows, wherever one shows (the Binder's Value tile and Price column, the
   Watchlist's change cells, the card search, the deck banner): the words "Not priced yet", muted, in
   normal weight, never louder than a real price, whatever its parent's weight (audit N7, polish
   batch 3 N3); the banner gives it its own colour (deckpage.py) */
.unpriced{font-weight:400}
.wdg .big .unpriced{font-size:1.25rem}
/* ... and as a tile's value (UNPRICED_TILE_HTML, Q9): the dash at the tile's value size, the
   caption on its own line under it, muted */
.unpriced-big{display:block;line-height:1.1}
.unpriced-cap{display:block;font-size:.82rem;font-weight:400;color:var(--text-muted);line-height:1.3}
.wdg .big:has(> .unpriced-big){flex-direction:column;align-items:flex-start}
.wdg .det{color:var(--text-muted);font-size:.88rem;display:flex;flex-wrap:wrap;gap:.3rem .5rem;
  align-items:center}
.wdg .det .tx{display:inline}
.wdg .det .tx.ui-dots{display:flex}
.wdg .det .tx.ui-dots.balanced{display:block}
.wdg .det a:not(.ui-cap,.btn){font-weight:700}
.wdg .go{margin-top:auto;padding-top:.35rem;display:flex;flex-wrap:wrap;gap:.4rem}
.wdg .go .btn,.wdg .go button,.wdg .go a.btn-plain{min-height:var(--ctl);padding:0 1rem;margin:0}
.wdg .go form{display:contents}
.wdg.accent{border-top:3px solid var(--orange)}
.wdg.alert{border-top:3px solid var(--red-text)}
.bar-split{display:flex;height:8px;border-radius:4px;overflow:hidden;background:var(--surface-2)}
.bar-split i{display:block;height:100%}
@media (min-width:600px) and (max-width:899.98px){
  .ui-widgets{--wdg-min:calc(50% - .375rem)}
  .ui-widgets > .wdg.wide-sm{flex-basis:100%}
}
/* the row measured in its own em (final polish Z5): two a row at 600-899 px gave a tile 12 em at
   200% text on a 720 px window, where a price and its unit no longer fit a line; below 25.75 em
   (two tiles of 12.5 em and the gap) each tile takes the row. At 100% the row has 40 em at 600 px */
.ui-widgets{container-type:inline-size}
/* four tiles go four a row, or two and two: never three and one stretched under them (loop pass 1,
   P6.2); measured in the row's own em (4 x 13em and three .75rem gaps). Under 25.75em two do not
   fit either: the rules below give each tile the row */
@container (min-width:25.75em) and (max-width:54.25em){
  .ui-widgets:has(> .wdg:nth-child(4):last-child) > .wdg{flex-basis:calc(50% - .375rem)} }
/* five tiles (or nine) the same from 900 px (under it they go two a row): three a row, never four
   and one stretched under them (the admin Users and Activity tiles at 984 px), up to where five
   fit one row (5 x 13em and four gaps) */
@media (min-width:900px){ @container (min-width:40.5em) and (max-width:68em){
  .ui-widgets:is(:has(> .wdg:nth-child(5):last-child),:has(> .wdg:nth-child(9):last-child)) > .wdg{
    flex-basis:calc((100% - 1.5rem) / 3)}
  /* three a row whose last row has two: that row keeps the columns above it, its first tile
     spanning two of them (loop pass 4, settled item 40: a report's second row of tiles off the
     first row's columns). Pages with their own three a row (Admin, a report) do the same */
  .ui-widgets:is(:has(> .wdg:nth-child(5):last-child)) > .wdg:nth-child(4){
    flex-basis:calc((100% - 1.5rem) * 2 / 3 + .75rem)} } }
@media (min-width:600px) and (max-width:899.98px){
  @container (max-width:25.75em){ .ui-widgets > .wdg{flex-basis:100%} } }
@media (max-width:599.98px){
  /* two a row, or one a row when enlarged text leaves a half too narrow for 8.5rem */
  .ui-widgets{--wdg-min:max(8.5rem,calc(50% - .25rem));
    gap:.5rem}
  .wdg{padding:.6rem min(.7rem,10px)}  /* the side padding stops at its 100% size, as the fold's */
  .wdg .big{font-size:1.5rem}
  .wdg .det{font-size:.82rem}
  .wdg .go .btn,.wdg .go button,.wdg .go a.btn-plain{width:100%;justify-content:center}
  .ui-widgets > .wdg.wide-sm{flex-basis:100%}
}
@media (min-width:600px){.wdg .go .btn,.wdg .go button{width:auto}}
/* a fold-out under a row or a section (a report's details, a watched card's history) */


/* the Activity pages (admin Activity, My activity): a search on its own line on narrow screens,
   and each event as a short label then its name as plain text that wraps. Each page sets its own
   .act-tools and .act-table columns. */
.act-tools .f{min-width:0}
.act-table .c-ev,.act-table .c-det{min-width:0}
.act-table .none,.act-table .gone{color:var(--text-muted)}
.act-table .gone{font-style:italic}
.act-table .evt{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .45rem;min-width:0}
.act-table .evt .ui-lbl{flex:none}
/* break-word, not anywhere: the name's longest word is its column's least width (its min-content),
   so a layout never squeezes "Archidekt" into one letter a line (batch 10, AB1) */
.act-table .evt .en{display:inline-flex;align-items:flex-start;gap:.35rem;font-weight:700;font-size:.92rem;
  line-height:1.3;overflow-wrap:break-word;min-width:0}
.act-table .evt .en svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);margin-top:.1rem;
  color:var(--text-muted)}
"""
UI_CSS = UI_CSS.replace("__ROWCHEV__", _ROW_CHEV_RULES)
CSS += UI_CSS


# The card menu and the Watch button (static/cardmenu.js): Card search's results, the deck page,
# the deck editor's add box and the top bar's suggestions. The deck page adds its own items'
# styles in deck.css. Kept before the first 900 px rule (test_social_layout).
CARD_MENU_CSS = """
/* the card menu: the shared .menu panel, fixed where the pointer or finger was; a bottom sheet
   over a dimmed page on a phone (.cs-menu). Its icons take --orange-text: the bright orange was
   1.8:1 on the light menu, under the 3:1 an icon needs */
.ctxmenu{position:fixed;z-index:58;min-width:220px;max-width:min(20rem,calc(100vw - 1rem));overflow:auto;
  overscroll-behavior:contain;border:1px solid var(--border)}
/* a menu that scrolls fades at an end with more beyond it (static/cardmenu.js) */
.ctxmenu.more-end{-webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent)}
.ctxmenu.more-start.more-end{
  -webkit-mask-image:linear-gradient(to bottom,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),
    transparent);
  mask-image:linear-gradient(to bottom,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent)}
.ctxmenu.more-start:not(.more-end){-webkit-mask-image:linear-gradient(to bottom,transparent,#000 2.5rem);
  mask-image:linear-gradient(to bottom,transparent,#000 2.5rem)}
.ctxmenu .head{text-transform:none;letter-spacing:0;font-size:.9rem;color:var(--text);white-space:normal;
  overflow-wrap:break-word;padding-bottom:.35rem;border-bottom:1px solid var(--border);margin-bottom:.25rem}
.ctxmenu .ghead{padding:.55rem 1rem .15rem;font-size:.75rem;font-weight:700;text-transform:uppercase;
  letter-spacing:.04em;color:var(--menu-head)}
/* one size for every item's icon, link or button (a button's icon grew with large text and a link's
   did not: the items' text then started in two columns, 0.7.47) */
.ctxmenu .ic,.ctxmenu .i{width:max(18px,1.2857em);height:max(18px,1.2857em);
  min-width:0;min-height:0;flex:none;
  color:var(--orange-text);fill:none;
  stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.ctxmenu a,.ctxmenu button,.ctxmenu .item{white-space:normal;min-height:38px}
/* The menu scrolls as a whole when the window is short; its items never shrink to make room (a
   "Move to" list opened near the bottom of the window was squeezed to 2 px and could not be used) */
.ctxmenu > *{flex-shrink:0}
.ctxmenu.cs-menu{display:flex;flex-direction:column;max-height:calc(100vh - 16px)}
.cs-scrim{display:none}
@media (max-width:599.98px){
  .cs-scrim{display:block;position:fixed;inset:0;z-index:57;background:var(--scrim)}
  .ctxmenu.cs-menu{left:0!important;right:0;top:auto!important;bottom:0;width:auto;min-width:0;
    max-width:none;max-height:85vh;border-radius:var(--radius-sheet) var(--radius-sheet) 0 0;
    padding-bottom:calc(.75rem + env(safe-area-inset-bottom))}
}
/* Watch: a pill, a check and "On your watchlist" when the card is watched; .icon is the icon alone */
.wbtn{display:inline-flex;align-items:center;gap:.3rem;
  margin:0;height:32px;min-height:32px;padding:0 .55rem;border-radius:999px;border:1px solid
  var(--control-border);background:var(--surface);color:var(--text);font-size:.8rem;font-weight:700;
  line-height:1.25;box-shadow:var(--shadow);cursor:pointer}
.wbtn svg{width:max(15px, 1.0714em);height:max(15px, 1.0714em);fill:none;stroke:currentColor;stroke-width:2.2;
  flex:none}
.wbtn:hover{border-color:var(--text-muted)}
.wbtn.on{color:var(--green-text);border-color:var(--green-text);
  box-shadow:inset 0 0 0 99px var(--green-tint),var(--shadow)}
.wbtn[aria-busy=true]{opacity:.6}
.wbtn.icon span{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.wbtn.icon{padding:0;justify-content:center;width:32px}
/* a press and hold on a card row opens its menu: no text selection or image callout under it */
.suggest-list li[role=option][data-name]{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
/* the deck editor's suggestions: the Watch button at the row's end */
.suggest-list li.watchable{position:relative;padding-right:3.25rem}
.suggest-list li.watchable > .wbtn{position:absolute;right:.5rem;top:50%;transform:translateY(-50%);
  box-shadow:none}
.suggest-list li.watchable > .wbtn.on{box-shadow:inset 0 0 0 99px var(--green-tint)}
  .wbtn{height:var(--ctl);min-height:var(--ctl);min-width:var(--ctl)}
  .wbtn.icon{width:var(--ctl)}
  .suggest-list li.watchable{padding-right:4rem}
  .ctxmenu a,.ctxmenu button,.ctxmenu .item{min-height:var(--ctl)}
  /* every menu's items (the top bar's, a row's ⋮, More, the sort menus): finger-sized */
  .menu a,.menu button,.menu .item,details.dd .menu a,details.dd .menu button,details.dd .menu .item{
    min-height:var(--ctl)}
/* a row without an icon keeps an empty slot the icon's width, so every row's text lines up */
.ctxmenu .ic-slot{display:inline-block;width:max(18px,1.2857em);height:max(18px,1.2857em);flex:none}
/* the toast after a watch (and after an add on Card search) */
.toast.cards-toast{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem;z-index:95}
.toast.cards-toast .msg{flex:1 1 12rem;min-width:0;overflow-wrap:break-word}
.toast.cards-toast .btn,.toast.cards-toast button{margin:0}
.toast.cards-toast .close{width:2rem;min-height:2rem;height:2rem;padding:0;border-radius:50%;font-size:1.2rem}
/* finger-sized on touch, in the corner the toast keeps clear for it (.toast > .close above) */
.toast.cards-toast .close{width:var(--ctl-icon);height:var(--ctl);min-height:var(--ctl)}
/* its action (Open Wants, Open the watchlist) is a button, finger-sized on a phone or the Fold */
.toast.cards-toast a.btn{text-decoration:none}
.toast.cards-toast .btn{min-height:var(--ctl)}
/* the check mark sits in the message's first line, the text's size (final polish AA2) */
.toast.cards-toast .ok{width:1.15em;height:1.15em;vertical-align:-.2em;margin-right:.35em;fill:none;
  stroke:var(--green-text);stroke-width:2.4}
"""
CSS += CARD_MENU_CSS
# the deck, folder and row menus and the boxes (static/menus.js)
CSS += MENUS_CSS

# The box (dialog) every pop-up shares (static/box.js, ui.box): a rounded card with a soft lifted
# shadow, centred over a dimmed page; a sheet from the bottom on a phone, with the safe area kept
# clear; a header with the title and a 44 px ×; a calm open and close (the page's reduced-motion
# rule turns the transitions off); long content scrolls inside; light and dark; 200% text.
BOX_CSS = """
/* what a box hides (a note, a field) stays hidden whatever display rule the page gives it */
.mtgbox [hidden]{display:none!important}
html.mtgbox-open,html.mtgbox-open body{overflow:hidden}
.mtgbox-scrim{position:fixed;inset:0;z-index:95;background:var(--scrim);display:flex;align-items:center;
  justify-content:center;padding:1rem;opacity:0;transition:opacity .18s ease-out}
.mtgbox-scrim.in{opacity:1}
.mtgbox-scrim.out{pointer-events:none}
.mtgbox{display:flex;flex-direction:column;width:min(100%,30rem);max-height:calc(100vh - 2rem);
  max-height:calc(100dvh - 2rem);padding:.75rem min(1.25rem,18px) 1.25rem;background:var(--surface);
  color:var(--text);
  border:1px solid var(--border-soft);border-radius:var(--radius-box);box-shadow:var(--shadow-box)}
.mtgbox-scrim > .mtgbox{transform:translateY(10px) scale(.98);
  transition:transform .22s cubic-bezier(.2,.8,.3,1)}
.mtgbox-scrim.in > .mtgbox{transform:none}
.mtgbox.wide{width:min(100%,56rem)}
/* the header: the title, and the × at its top right on every box (44 px, round). The title's
   first line leaves the ×'s room (a float in the title) and a second line takes the whole width,
   so a long name moves down whole instead of breaking inside beside the × (a 31-letter card name
   in "Price alert: …" on a 360 px phone) */
/* flex:none: in the box's column a header of two lines and more held its full height only while
   the box fitted the screen; in a taller box it shrank to its 44 px minimum and the content was
   drawn over the title's lower lines (confirmation NA1) */
.mtgbox .bh{--th:1.25rem;--tp:max(.45rem, calc((44px - 1.3 * var(--th)) / 2));position:relative;
  min-height:var(--ctl);margin:0 -.5rem .5rem 0;flex:none}
.mtgbox .bh h2{margin:0;font-size:var(--th);line-height:1.3;overflow-wrap:break-word;
  padding:var(--tp) 0 .45rem}
.mtgbox .bh h2::before{content:"";float:right;width:calc(var(--ctl-icon) + .5rem);height:1.3em}
/* the × centred on the title's first line, however large the text */
.mtgbox .bh > .bx{position:absolute;top:max(0px, calc(var(--tp) + .65 * var(--th) - 22px));right:0}
.mtgbox .bx,.mtgbox a.bx{display:inline-flex;align-items:center;justify-content:center;flex:none;
  width:var(--ctl-icon);
  height:var(--ctl);min-height:var(--ctl);min-width:var(--ctl);padding:0;margin:0;border:0;border-radius:50%;
  background:transparent;color:var(--text-muted);box-shadow:none;cursor:pointer;text-decoration:none}
.mtgbox .bx:hover,.mtgbox .bx:focus-visible{background:var(--surface-2);color:var(--text)}
.mtgbox .bx svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);fill:none;stroke:currentColor;
  stroke-width:2;stroke-linecap:round}
.mtgbox[data-locked=true] .bx{display:none}
/* a delete box (ui.box cls="dangerbox"): the title in red, its final button the solid red one */
.mtgbox.dangerbox .bh h2{color:var(--danger-text)}
.mtgbox > h2{margin:0 0 .75rem;font-size:1.25rem}
/* overflow-wrap: a long name with no spaces (a category's, a deck's) wraps inside the box instead of
   running off its right edge, as the title above it already does */
.mtgbox .body{flex:1 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain;overflow-wrap:break-word}
/* a body that scrolls shows it: a soft shadow at an edge with more beyond it, gone at the end (the
   scroll-shadow pattern; 0.7.48 round 2: at 200% Add a package's last fields sat cut at the
   footer with nothing saying the box scrolls) */
.mtgbox .body{background:
  linear-gradient(var(--box-bg,var(--surface)) 30%,transparent) center top/100% 28px no-repeat local,
  linear-gradient(transparent,var(--box-bg,var(--surface)) 70%) center bottom/100% 28px no-repeat local,
  radial-gradient(farthest-side at 50% 0,rgba(0,0,0,.22),transparent) center top/100% 12px no-repeat scroll,
  radial-gradient(farthest-side at 50% 100%,rgba(0,0,0,.22),transparent) center bottom/100% 12px
    no-repeat scroll}
/* the scrolling part fades at an end with more beyond it, on every width (static/box.js sets
   more-start / more-end; loop pass 4 A4: the soft shadow alone read as a flat cut); the card
   viewer's too (static/topbar.js: its Remove from deck and Price history were cut flat). Both ends
   fade the same 2.5rem (A4.2 "the same fade"; loop pass 5, P22: the 1.5rem top fade left the
   package box's first fields reading as cut under its head) */
.mtgbox .body.more-end,.mtgbox.flow.more-end,.cardview :is(.box,.info).more-end,.qtyscroll.more-end{
  -webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent);
  mask-image:linear-gradient(to bottom,#000 calc(100% - 2.5rem),transparent)}
.mtgbox .body.more-start:not(.more-end),
.mtgbox.flow.more-start:not(.more-end),.cardview :is(.box,.info).more-start:not(.more-end),
.qtyscroll.more-start:not(.more-end){
  -webkit-mask-image:linear-gradient(to bottom,transparent,#000 2.5rem);
  mask-image:linear-gradient(to bottom,transparent,#000 2.5rem)}
.mtgbox .body.more-start.more-end,.mtgbox.flow.more-start.more-end,
.cardview :is(.box,.info).more-start.more-end,.qtyscroll.more-start.more-end{
  -webkit-mask-image:linear-gradient(to bottom,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),
    transparent);
  mask-image:linear-gradient(to bottom,transparent,#000 2.5rem,#000 calc(100% - 2.5rem),transparent)}
/* under a box that scrolls as one, a layer of its own colour in its place (static/topbar.js sets
   --ux/--uy/--uw/--uh): its faded ends show the box's colour, never the page, the bottom bar or the
   top bar behind it (loop pass 5, P8/P13/P14). z-index -1: above the scrim's own colour, under the
   box. */
.mtgbox-scrim::before,.cardview::before{content:"";position:absolute;z-index:-1;display:none;
  pointer-events:none;left:var(--ux,0);top:var(--uy,0);width:var(--uw,0);height:var(--uh,0);
  border-radius:var(--ur,0);background:var(--ubg,var(--surface))}
.mtgbox-scrim.under::before,.cardview.under::before{display:block}
/* the title and the footer together over a third of the window (large text on a phone): the box
   scrolls as one and nothing is pinned (static/box.js "flow") */
.mtgbox.flow{overflow-y:auto;overscroll-behavior:contain}
.mtgbox.flow .body{flex:none;overflow:visible;background:none}
/* a text area in a box leaves room for the box's other parts, so one part scrolls, not two (the
   Export box at 200%: the box and its text area both scrolled and the text area lost its edge) */
.mtgbox .body textarea{max-height:min(50vh,50dvh)}
.mtgbox .body > .stack{display:flex;flex-direction:column;gap:.75rem}
.mtgbox .body p{margin:0}
.mtgbox .body p + p{margin-top:.5rem}
.mtgbox .body ul{margin:0;padding-left:1.25rem}
.mtgbox .body ul li{margin:.2rem 0}
.mtgbox .body .field{margin:0}
.mtgbox .body label.reason{display:flex;flex-direction:column;gap:.3rem;margin:.75rem 0 0;font-weight:700}
.mtgbox .body label.reason textarea{width:100%;margin:0;font-weight:400;resize:vertical}
.mtgbox .body .field + .field{margin-top:.75rem}
.mtgbox .body p + .field{margin-top:.75rem}  /* a sentence, then "Move them to" (audit D02) */
.mtgbox .body textarea{width:100%;min-height:min(16rem,40vh);resize:vertical;
  font-family:ui-monospace,SFMono-Regular,
  Menlo,Consolas,monospace;font-size:.9rem;line-height:1.4}
.mtgbox .body .files{display:flex;flex-wrap:wrap;gap:.5rem;margin:0}
.mtgbox .body .files .btn{margin:0}
/* the shared switch (.hubseg): a tab keeps its words on one line and takes the next row whole
   when the row is full (P-2: "Fi/les" in the deck list's Export box) */
.mtgbox .body .segc{display:flex;flex-wrap:nowrap;margin:0 0 .5rem}
.mtgbox .body .segc > [role=tab]{flex:1 1 auto;white-space:nowrap;overflow-wrap:normal}
.mtgbox .body .check{display:flex;gap:.6rem;align-items:center;min-height:var(--ctl)}
.mtgbox .body .check input{width:max(20px,1.4286em);height:max(20px,1.4286em);min-height:0;margin:0;
  accent-color:var(--orange-ctl);
  flex:none}
.mtgbox .tree{display:flex;flex-direction:column;gap:.1rem;max-height:50vh;overflow:auto}
/* flex:none: a folder's name on two lines (200% text) keeps its row's full height; the column
   would otherwise squeeze every row to share the tree's height */
.mtgbox .tree label{display:flex;align-items:center;gap:.5rem;min-height:var(--ctl);padding:0 .5rem;flex:none;
  border-radius:var(--radius);cursor:pointer;overflow-wrap:break-word}
.mtgbox .tree label:hover{background:var(--surface-2)}
.mtgbox .tree label > .nm{min-width:0;overflow-wrap:break-word}
/* a list too narrow for a folder's words beside its icon (a 320 px phone at 200% text: the icon
   grows with the text since the 0.7.48 round 2) leaves the icons out, so no name's word breaks */
.mtgbox .tree{container-type:inline-size}
@container (max-width:12em){ .mtgbox .tree label > svg{display:none} }
.mtgbox .tree input{margin:0;flex:none}
.mtgbox .tree svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);flex:none;color:var(--orange-text);
  fill:none;stroke:currentColor;
  stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.mtgbox .boxnote{margin:.75rem 0 0}
.mtgbox .acts{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:.5rem;margin-top:1rem}
.mtgbox .acts:empty{display:none}
.mtgbox .acts button,.mtgbox .acts .btn{margin:0}
.mtgbox .acts svg.i{width:max(18px,1.2857em);height:max(18px,1.2857em);fill:none;stroke:currentColor;
  stroke-width:2}
.mtgbox .loading,.mtgbox .progress{display:flex;align-items:center;gap:.6rem}
/* the spinner itself is the theme's one spinner (CSS, "The one progress spinner") */
.mtgbox .loading::before,.mtgbox .progress::before{content:'';width:1rem;height:1rem;flex:none}
@media (prefers-reduced-motion:reduce){
  .mtgbox-scrim,.mtgbox-scrim > .mtgbox{transition:none}}
/* a box the page holds (ui.box) before a script opens it: hidden; drawn open without scripts (the
   old address), it is a plain panel at the top of the page and its Cancel buttons are not shown */
.ui-box[hidden]{display:none}
.ui-box:not(.in-scrim){margin:0 0 1rem;border:1px solid var(--card-border);border-radius:var(--radius-panel);
  box-shadow:none;width:auto;max-height:none}
.ui-box:not(.in-scrim) [data-cancel]{display:none}
/* a box starts below the top bar, at every text size (loop pass 4 A12: at 200% a tall box's top sat
   in the bar, over its places and the search field); --bar-room is the bar's height and 10 px */
@media (min-width:600px){
  .mtgbox-scrim{padding-top:var(--bar-room,60px)}
  .mtgbox{max-height:calc(100vh - var(--bar-room,60px) - 1rem);
    max-height:calc(100dvh - var(--bar-room,60px) - 1rem)} }
@media (max-width:599.98px){
  /* a sheet sits between the top bar and the bottom bar: its last buttons end above the bar,
     never drawn under it, and its top never crosses the top bar (loop pass 5, P13; pass 4 A12
     "Dialogs start below the top bar at every text size") */
  .mtgbox-scrim{align-items:flex-end;padding:0 0 var(--tab-room,0px)}
  .mtgbox,.mtgbox.wide{width:100%;max-height:calc(100vh - var(--tab-room,0px) - var(--bar-room,60px));
    max-height:calc(100dvh - var(--tab-room,0px) - var(--bar-room,60px));border:0;
    border-radius:var(--radius-box) var(--radius-box) 0 0;
    padding-bottom:calc(1.25rem + env(safe-area-inset-bottom))}
  .mtgbox-scrim > .mtgbox{transform:translateY(100%)}
  .mtgbox-scrim.in > .mtgbox{transform:none}
  .mtgbox.wide{height:calc(100vh - var(--tab-room,0px) - var(--bar-room,60px));
    height:calc(100dvh - var(--tab-room,0px) - var(--bar-room,60px))}
  /* a form that ends well above the window's foot (New deck and New package with no list yet) is
     a sheet its own height, not a full screen with a band of empty room above its buttons (pass 4,
     item 31: ~180 px on a 412 px phone); it grows when a list is pasted, up to the full height */
  #newdeck.mtgbox.wide,#newpkg.mtgbox.wide{height:auto;border-radius:var(--radius-box) var(--radius-box) 0 0}
  .mtgbox .acts{justify-content:stretch}
  .mtgbox .acts button,.mtgbox .acts .btn{flex:1 1 auto}
  /* a full-width button's focus ring is drawn inside it: outside, the sheet's edge cut it off */
  .mtgbox .acts :is(button,.btn):focus-visible{outline-offset:-4px}
}
"""
CSS += BOX_CSS

# The Alerts page and the bell's box (alerts_page.py, static/bell.js): one row an alert, its type's
# icon and colour, its type and time on a small line, the title in bold and its words; unread rows
# carry a dot before the type word, an orange edge and a light tint; each kept row ends with its ⋮
# (Mark read or unread, Dismiss).
BELL_CSS = """
/* While a box is open, a menu opened from it sits over it: a row's ⋮ in the bell's box opened its
   menu behind the box (0.7.48). Only then: the deck page layers its own toasts around the menu's
   usual place (deckpage.py). The box says what was done, and its Undo, in its own note. Only a
   menu added after the box's scrim: a page's menu still open when one of its items asks a
   question (the deck page's Remove from deck) stays under the box and never covers its buttons. */
.mtgbox-scrim ~ .ctxmenu{z-index:97}
.mtgbox-scrim ~ .cs-scrim{z-index:96}
.al-list{list-style:none;margin:0;padding:0}
.al-row{position:relative;display:flex;align-items:stretch;gap:.25rem;
  border-top:1px solid var(--border-soft);-webkit-touch-callout:none}
.al-list > .al-row:first-child{border-top:0}
/* unread: an orange edge and a light tint (the full --orange-tint made a page of unread rows one
   heavy brown block, 0.7.48) */
.al-row.unread{background:color-mix(in srgb,var(--orange) 4%,transparent);
  box-shadow:inset 3px 0 0 var(--orange)}
.al-main{flex:1 1 auto;min-width:0;display:flex;gap:.75rem;align-items:flex-start;
  padding:.7rem .5rem .7rem .75rem;color:var(--text);text-decoration:none;min-height:var(--ctl)}
.al-main:hover .al-title{text-decoration:underline}
/* the tint circle grows with its icon (loop pass 4, A33: the icon outgrew it at 200%) */
.al-ic{flex:none;width:max(36px,2.5714em);height:max(36px,2.5714em);border-radius:50%;display:grid;place-items:center;
  background:var(--surface-2);color:var(--text)}
.al-ic svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em)}
.al-ic.k-waiting{background:var(--orange-tint);color:var(--orange-text)}
.al-ic.k-price{background:var(--green-tint);color:var(--green-text)}
.al-ic.k-report{background:var(--surface-2);color:var(--text)}
.al-ic.k-account{background:var(--red-tint);color:var(--red-text)}
.al-body{flex:1 1 auto;min-width:0;display:flex;flex-direction:column;gap:.1rem;overflow-wrap:break-word}
.al-meta{display:flex;flex-wrap:wrap;align-items:center;column-gap:.6rem;font-size:.86rem;color:var(--text-muted)}
.al-type{font-weight:700;color:var(--text)}
.al-title{font-weight:700;line-height:1.3}
.al-row:not(.unread) .al-title{font-weight:600}
.al-text{color:var(--text-muted);line-height:1.4}
.al-dot{flex:none;width:max(8px,.5em);height:max(8px,.5em);border-radius:50%;background:var(--orange);margin-right:-.3rem}
.al-row details.al-menu,.al-row .al-kebab{flex:none;position:relative;align-self:center;margin-right:.25rem}
.al-row details.al-menu > summary{list-style:none}
.al-row details.al-menu > summary::-webkit-details-marker{display:none}
.al-row details.al-menu .menu{position:absolute;right:0;top:calc(100% + .25rem);width:max-content;
  max-width:min(20rem,calc(100vw - 16px))}
.al-row details.al-menu .menu form{margin:0}
.al-row details.al-menu .menu button{display:flex;align-items:center;gap:.6rem;width:100%;
  min-height:var(--ctl);
  padding:0 1rem;border:0;border-radius:0;background:transparent;color:var(--text);box-shadow:none;
  text-align:left;font-weight:400}
.al-row details.al-menu .menu button:hover{background:var(--surface-3)}
.al-empty{text-align:center;padding:1.5rem 1rem}
.al-empty > svg.i{width:max(32px,2.2857em);height:max(32px,2.2857em);color:var(--green-text)}
.al-empty p{margin:.35rem 0}
.al-card{padding:0;overflow:hidden}
.al-card > .notice{margin:.75rem}
.al-head{flex-wrap:wrap;gap:.5rem 1rem}
/* the actions sit in one row or one above the other, never two and one alone (0.7.47 audit).
   Mark all read and Clear all are not drawn while they have nothing to act on (0.7.48 loop
   round: two grey buttons under "1 unread"); Settings alone keeps its own width beside the
   title. With one of them shown the row needs --al-row (three equal shares, each wide enough for
   "Mark all read" with its icon on one line), so 200% text stacks them sooner. A phone says
   "Read all" and leaves the icons out, so the three fit one row down to 320 px */
/* the title takes the line's room, so the actions sit at its end beside it and at the start of a
   line of their own when they wrap (C4 of the 0.7.48 round 2: Settings alone at the right at 200%) */
.al-acts{flex:0 1 auto;min-width:0;display:flex;flex-wrap:wrap;gap:.5rem}
.al-acts form:has(> button:disabled){display:none}
.al-acts:has(button:not(:disabled)){--al-row:33em;width:min(100%,var(--al-row))}
.al-acts:has(button:not(:disabled)) > *{flex:1 1 calc((var(--al-row) - 100%) * 999)}
.al-acts form{margin:0;display:flex}
.al-acts .btn,.al-acts button{margin:0;min-height:var(--ctl);display:inline-flex;align-items:center;gap:.4rem;
  width:100%;justify-content:center;text-align:center}
.al-acts .al-short{display:none}
@media (max-width:599.98px){
  .al-acts:has(button:not(:disabled)){--al-row:19.5em;width:100%}
  .al-acts:has(button:not(:disabled)) :is(.btn,button){white-space:nowrap}
  .al-acts:has(button:not(:disabled)) svg.i{display:none}
  .al-acts .al-long{display:none}
  .al-acts .al-short{display:inline}
}
.al-linknote{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;margin:0 0 .75rem}
.al-linknote p{margin:0}
/* "3 unread" beside the title is a count: the tag look (UI-STANDARD Chips and tags; loop pass 4,
   A17: it was a solid orange blob with no icon, read as a status) */
.bell-badge{display:inline-block;min-height:24px;border-radius:12px;white-space:nowrap;border:0;
  background:var(--surface-2);color:var(--text);font-size:.82rem;font-weight:600;padding:.15rem .55rem;
  vertical-align:middle;margin-left:.3rem;line-height:max(1.25em,calc(24px - .3rem))}
.bell-foot{margin:.75rem 0 0}
.al-foot{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;margin:.75rem 0 0}
.al-foot > .bell-foot{flex:1000 1 18em;margin:0;min-width:0}
.al-foot > .btn{flex:1 1 auto;min-width:0;margin:0;justify-content:center;white-space:normal;
  text-align:center;height:auto}
/* the bell's box: Mark all read and Clear all over a framed list; each row's words two lines at
   most (the page shows them whole). The box's own list indent (.mtgbox .body ul) and the old
   negative margin pushed the rows out of the box's left side, where they were cut. */
.al-boxacts{display:flex;flex-wrap:wrap;gap:.5rem;margin:0 0 .6rem}
.al-boxacts button{flex:1 1 auto;margin:0;min-height:var(--ctl);display:inline-flex;align-items:center;
  justify-content:center;gap:.4rem;text-align:center}
.al-boxlist{border:1px solid var(--border-soft);border-radius:var(--radius-lg,12px);overflow:hidden}
.al-boxlist > .notice{margin:.6rem}
.mtgbox .body .al-list{margin:0;padding:0}
.mtgbox .body .al-list > li{margin:0}
.al-boxlist .al-text{overflow-wrap:break-word}  /* the whole alert (Q3) */
.mtgbox .body .bell-foot{margin-top:.75rem}
/* the update strip's × (assistants.dismiss_form) */
.notice.upd{position:relative;padding-right:calc(1rem + var(--ctl-icon))}
.notice.upd form.nx{position:absolute;top:50%;right:.25rem;transform:translateY(-50%);margin:0}
.notice.upd form.nx .close,.notice.once .close{width:var(--ctl-icon);height:var(--ctl);
  min-height:var(--ctl);padding:0;border:0;
  border-radius:50%;background:transparent;color:inherit;font-size:1.4rem;line-height:1;box-shadow:none}
/* a one-time notice (a saved form's result): its × takes it away (static/feedback.js) */
.notice.once{position:relative;padding-right:calc(1rem + 44px)}
.notice.once > .close{position:absolute;top:50%;right:.25rem;transform:translateY(-50%);margin:0}
.notice.once > .close::before{content:"×"}
"""
CSS += BELL_CSS


# The top bar's search box (cards and decks, static/suggest.js in its site mode): in the bar from
# 900 px and on the touch rail (600 to 1279 px); under 600 px folded behind the magnifier
# (static/sitesearch.js opens it under the bar). A narrow window with a mouse (600 to 899 px)
# keeps its text links and has no room for the box: it is folded behind the magnifier there too.
# The box's rules address the input through .box, not the .suggest wrapper the script puts around
# it, so the room for the magnifier is there before the script runs and without it (0.7.43: the
# icon sat on "Search").
_TOPSEARCH_CSS = """
/* its least width a share of the window too: 9rem is 252 px at 200% root text, which ran the field
   over the name at 717 px (loop pass 4) */
.topbar .topsearch{display:none;margin:0;flex:0 1 20rem;min-width:min(9rem,30vw)}
/* The box's own width, which the bar starts from before it grows or gives way: 20rem, not the
   input's width, which follows the browser's fonts (on CI's fonts it was 16rem, and a long
   gateway name then kept its whole word while the box stayed under 20rem). A grid column of
   minmax(9rem,20rem) gives the box 20rem as its widest own width and 9rem as its narrowest, so
   it still gives way down to 9rem on a narrow screen at large text; the auto column takes the
   rest when the box grows. */
.topbar .topsearch .box{position:relative;display:grid;
  grid-template-columns:minmax(min(9rem,30vw),20rem) auto}
.topbar .topsearch .box > input{grid-column:1 / -1}
/* the wrapper static/suggest.js puts around the input spans the box too: in the first column only,
   the input (and under 600 px its suggestion list) stopped 20rem in, short of the box's end */
.topbar .topsearch .box > .suggest{grid-column:1 / -1}
.topbar .topsearch .box > svg.i{position:absolute;left:min(.75rem,11px);top:50%;transform:translateY(-50%);
  z-index:1;width:max(16px,1.1429em);height:max(16px,1.1429em);
  color:var(--navbar-muted);pointer-events:none}
/* the sides stop at their 100% size: at large text they ate the room the hint needs ("Search" cut
   at 717 px with the root at 200%) */
/* the left side makes room for the magnifier at its size: it grows with the text (C13), and a fixed
   side left it touching the words at 200% (C14 of the 0.7.48 round 2: "QCards and decks") */
.topbar .topsearch .box input{height:36px;
  padding:0 min(.9rem,13px) 0 calc(min(.75rem,11px) + max(16px, 1.1429em) + 6px);border-radius:18px;
  background:rgba(255,255,255,.1);border-color:rgba(255,255,255,.2);color:var(--navbar-text)}
.topbar .topsearch .box input{height:auto;min-height:var(--ctl);padding-top:.3em;padding-bottom:.3em;
  border-radius:22px}
.topbar .topsearch .box input::placeholder{color:var(--navbar-muted)}
.topbar .topsearch .box input:focus{background:var(--surface);color:var(--text);
  border-color:var(--orange);outline-offset:1px}
.topbar .topsearch .box input:focus::placeholder{color:var(--text-muted)}
.topbar .topsearch .box:focus-within > svg.i{color:var(--orange)}
/* the list keeps the page's text colour and weight, not the bar's white bold */
.topbar .topsearch .suggest-list{left:auto;right:0;width:min(27rem,calc(100vw - 2rem));
  max-height:min(26rem,70vh);color:var(--text);font-weight:400;text-align:left}
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .topbar .topsearch{display:block} }
@media (min-width:600px){ body.app .topbar .topsearch{display:block} }
@media (min-width:900px){ .topbar .topsearch{display:block} .topbar .searchbtn{display:none} }
/* Fill (the owner, 2026-10-25): where the box shows, it grows into the room between the brand (and a
   computer's links) and the icons, up to 40rem, instead of a fixed 20rem with a gap before it */
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .topbar .right{flex:1 1 auto;justify-content:flex-end} .topbar .left{flex:0 1 auto}
  .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto} }
@media (min-width:600px){
  body.app .topbar .right{flex:1 1 auto;justify-content:flex-end} body.app .topbar .left{flex:0 1 auto}
  body.app .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto} }
@media (min-width:900px){
  body:not(.app) .topbar .right{flex:1 1 auto;justify-content:flex-end}
  body:not(.app) .topbar .topsearch{flex:1 1 auto;max-width:40rem;margin:0 auto 0 1rem} }
@media (max-width:599.98px){
  body.search-open .topbar .topsearch{display:block;position:absolute;left:0;right:0;top:100%;
    padding:.5rem max(1rem,env(safe-area-inset-right)) .6rem max(1rem,env(safe-area-inset-left));
    background:var(--navbar-bg);box-shadow:var(--shadow);flex:none;min-width:0}
  body.search-open .topbar .topsearch .suggest-list{left:0;right:0;width:auto}
  body.search-open .topbar .searchbtn{color:var(--orange)} }
/* A narrow window with a mouse (600 to 899 px) has no room for the box beside its text links: the
   magnifier shows, and opens the box under the bar as on a phone (it had no search at all) */
@media (min-width:600px) and (max-width:899.98px) and (hover:hover) and (pointer:fine){
  body:not(.app) .topbar .searchbtn{display:inline-flex}
  body:not(.app).search-open .topbar .topsearch{display:block;position:absolute;left:0;right:0;top:100%;
    padding:.5rem 1.25rem .6rem;background:var(--navbar-bg);box-shadow:var(--shadow);flex:none;min-width:0;
    max-width:none;margin:0}
  body:not(.app).search-open .topbar .topsearch .suggest-list{left:0;right:0;width:auto}
  body:not(.app).search-open .topbar .searchbtn{color:var(--orange)} }
/* A box in the bar too narrow for its whole hint folds behind the magnifier, as on a phone, and
   opens under the bar (static/sitesearch.js search-fold; loop pass 5, P30) */
body.search-fold .topbar .topsearch{display:none}
body.search-fold .topbar .searchbtn{display:inline-flex}
body.search-fold.search-open .topbar .topsearch{display:block;position:absolute;left:0;right:0;top:100%;
  padding:.5rem 1.25rem .6rem;background:var(--navbar-bg);box-shadow:var(--shadow);flex:none;min-width:0;
  max-width:none;margin:0}
body.search-fold.search-open .topbar .topsearch .suggest-list{left:0;right:0;width:auto}
body.search-fold.search-open .topbar .searchbtn{color:var(--orange)}
/* the site search's groups in the suggestion list */
.suggest-list li.head{padding:.5rem 1rem .2rem;font-size:.78rem;font-weight:700;text-transform:uppercase;
  letter-spacing:.04em;color:var(--menu-head);cursor:default}
.suggest-list li.head:hover{background:none}
.suggest-list li.head:not(:first-child){border-top:1px solid var(--border-soft);margin-top:.25rem;
  padding-top:.6rem}
.suggest-list li.go{display:flex;align-items:center;gap:.6rem}
.suggest-list li.go svg.i{color:var(--orange-text);flex:none}
"""
CSS += _TOPSEARCH_CSS

# The search panel card search, deck search and My decks share (searchpanel.py): the name row,
# the filter groups in a fluid wrapping row, and the results bar at the panel's foot. The groups
# never wrap apart: whole groups move to the next row (8 px inside a group, 12 to 16 px between).
# The panel and its Colours group are size containers, so the rules measure the group, not the
# window: the colour mode goes under the buttons when the group is narrower than buttons and
# drop-down together, and the buttons sit three and three narrower still (phones).
SEARCH_PANEL_CSS = """
.spanel{container:sp/inline-size;padding:14px;display:flex;flex-direction:column;gap:14px;margin:0 0 14px}
/* the panel's form is no box of its own, so the panel's gap parts the name row, the filter grid
   and the results bar (14 px) on every search page */
.spanel > form{display:contents}
.spanel .srow{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end}
/* a panel too narrow for its words (a phone at large text: under 18 of its own em) stacks its
   controls, each taking the row's width, so none is left alone at one side of a line (C4 of the
   0.7.48 round 2: Filters, Select and the view switch each alone on a row at 200%) */
@container sp (max-width:18em){
  .spanel .srow > :is(.btn,button),.spanel .rbar > :is(.btn,button,.g,.cnt){flex:1 1 100%;margin:0}
  .spanel .rbar > :is(.btn,button){justify-content:center}
  .spanel .rbar > .segc{flex:1 1 100%;display:flex}
  .spanel .rbar > .segc > label{flex:1 1 0;justify-content:center}
  .spanel .rbar > .g > :is(.segc,.sizeseg,.ui-seg){flex:1 1 auto}
  /* the card size fills the row as the view switch does (a later .rbar .g rule sets flex:none,
     hence the extra class) */
  .spanel .rbar > .g.cardsize{display:flex;flex:1 1 100%}
  .spanel .rbar > .g.cardsize > .sizeseg{display:flex;flex:1 1 auto}
  .spanel .rbar > .g.cardsize > .sizeseg > button{flex:1 1 0;justify-content:center} }
.spanel .sp-name{flex:1 1 16rem;min-width:0}
.spanel .sp-name > label{display:block;font-weight:700;margin:0 0 .35rem}
/* the name box is the one search field (.ui-search): its magnifier, inside the field, submits */
.spanel .sp-name .search{margin:0}
/* 320 px at the browser's largest text: the box's side room gives way to its hint; 1rem otherwise */
.spanel .sp-name .search > input{padding-right:min(1rem,4vw)}
.spanel .sp-name .under:empty, .spanel .sp-name .under .uh:empty{display:none}
.spanel .openhint{display:flex;align-items:center;gap:.6rem;margin-top:.5rem;padding:.35rem .35rem
  .35rem .7rem;
  border-radius:var(--radius);background:var(--orange-tint)}
.spanel .openhint span{flex:1;min-width:0;overflow-wrap:break-word}
.spanel .openhint .btn{margin:0;flex:none}
.spanel .xlink{margin:0;min-height:var(--ctl);display:inline-flex;align-items:center;gap:.4rem;
  font-weight:600}
.spanel .fbtn{display:none;margin:0;flex:none;height:var(--ctl);white-space:nowrap;gap:.4rem}
.spanel .fbtn .n{display:inline-flex;align-items:center;justify-content:center;min-width:1.4rem;height:1.4rem;
  padding:0 .35rem;border-radius:.7rem;background:var(--orange);color:var(--on-orange);font-size:.8rem;
  font-weight:700}
.spanel .fbtn .n:empty{display:none}
/* card search on a Fold or desktop (mockup screen 5): the filter groups fold in place behind the
   same Filters button, so the first result starts near the top; the last state follows the
   account (searchpanel.filters_sheet, static/searchpanel.js) */
.spanel .fbtn.fold{display:inline-flex}
@media (min-width:600px){ .spanel .sp-filters.folded{display:none} }
/* the filter groups: whole groups in a fluid row, each at least --gw wide, growing to fill its row */
.spanel .fgrid{display:flex;flex-wrap:wrap;gap:12px 16px;align-items:flex-start}
.spanel .fgrid > *{flex:1 1 var(--gw,10.714em);min-width:0;margin:0}
/* four groups or more: the colours take a line of their own and the rest share the next, rather
   than the last group wrapping alone across the whole width (0.7.47 polish: Search decks' Owner) */
.spanel .fgrid:has(> :nth-child(4)) > .fg.colors{flex-basis:100%}
/* ... and when the rest cannot share one line either (large text), one a line, never two and one */
@container (max-width:44em){.spanel .fgrid:has(> :nth-child(4)) > .fg{flex-basis:100%}}
.spanel fieldset.fg{border:0;padding:0;margin:0;min-width:0;min-inline-size:0}
.spanel .fg .l{display:block;font-weight:700;margin:0 0 .35rem;padding:0}
.spanel .fg .l .hint{display:inline;font-weight:400;color:var(--text-muted);font-size:.86rem;margin:0}
.spanel .fg input,.spanel .fg select{margin:0}
.spanel .range{display:flex;gap:8px;align-items:center}
.spanel .range span{color:var(--text-muted)}
/* each box at least as wide as its hint ("From", "To") with its padding; at large text on a phone
   the second goes under the first (P-5: "From" was cut in a 53 px box) */
.spanel .range{flex-wrap:wrap}
.spanel .range input{flex:1 1 0;min-width:calc(3.2em + 2rem);width:auto}
/* the Colours group: today's colour buttons (a pill with the mana symbol and the colour name), then
   the match drop-down 10 px after them, taking a little of the group's spare width */
.spanel .colors{container:colors/inline-size;--gw:var(--cw,50em)}
.spanel .colors .in{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start}
/* the six colour pills are one row of filter chips (.ui-chips), scrolling sideways with its end
   faded where they do not fit (UI-STANDARD Chips and tags; loop pass 4, A18: three and three on a
   phone, one a row at 200%); a filter chip's words are .9rem 700 (A17) */
.spanel .pills{gap:8px;flex:0 1 auto;min-width:0;max-width:100%;margin:0}
.spanel .pills > .tog{flex:none}
.spanel .tog{margin:0;position:relative;display:inline-flex;align-items:center;gap:.4rem;
  min-height:var(--ctl);
  padding:.25rem .65rem .25rem .4rem;border:1px solid var(--control-border);
    border-radius:calc(var(--ctl) / 2);
  background:var(--surface);cursor:pointer;font-size:.9rem;font-weight:700;user-select:none;white-space:nowrap}
.spanel .tog input{position:absolute;opacity:0;inset:0;width:100%;height:100%;margin:0;cursor:pointer}
.spanel .tog > span{min-width:0}
.spanel .tog .pip{width:1.5rem;height:1.5rem}
.spanel .tog:has(input:checked){border-color:var(--orange-ctl);background:var(--orange-tint);font-weight:700}
.spanel .tog:has(input:focus-visible){outline:2px solid var(--focus);outline-offset:2px}
.spanel .tog:hover{border-color:var(--text-muted)}
/* the match drop-down holds its longest choice ("Including these" and its chevron, 12em) beside
   the pills, or goes under them: never cut to an ellipsis beside them (125% on an open Fold) */
.spanel .colors .slot{flex:1 1 12em;min-width:min(100%,12em);max-width:20em;position:relative;display:block}
@container colors (max-width:689.98px){
  .spanel .colors .in{flex-direction:column;flex-wrap:nowrap;align-items:stretch}
  .spanel .colors .slot{flex:none;width:100%;max-width:none} }
/* a pick-several list: a drop-down that opens a checkbox list and shows what is picked; the search
   panels' filters and a package's Intended formats (loop pass 1, P6.3) */
.pickm{position:relative}
/* it grows with its text from 44 px, as a drop-down does (polish AL2: it stayed 44 px at 200%) */
.pickm-btn{display:flex;align-items:center;gap:.4rem;width:100%;height:auto;min-height:var(--ctl);
  padding:.3em .6rem .3em 1rem;
  border:1px solid var(--control-border);border-radius:var(--radius);background:var(--surface);
    color:var(--text);
  cursor:pointer;list-style:none;font-weight:400;box-sizing:border-box}
.pickm-btn::-webkit-details-marker{display:none}
.pickm-btn .v{flex:1 1 auto;min-width:0;overflow-wrap:break-word}  /* what is picked, whole */
/* its arrow in the orange of every drop-down's arrow (chevron.svg) */
.pickm-btn svg{transition:transform .15s;color:var(--orange)}
.pickm[open] > .pickm-btn{border-color:var(--orange)}
.pickm[open] > .pickm-btn svg{transform:rotate(180deg)}
.pickm-btn:hover{background:var(--surface-2)}
.pickm-pop{position:absolute;left:0;top:calc(100% + 4px);z-index:25;min-width:100%;
  background:var(--surface-2);
  border:1px solid var(--border);border-radius:var(--radius-panel);box-shadow:var(--shadow);padding:4px 0}
.pickm-pop label{display:flex;align-items:center;gap:.6rem;min-height:40px;padding:0 .9rem;margin:0;
  white-space:nowrap;cursor:pointer;font-weight:400}
.pickm-pop label:hover{background:var(--border)}
.pickm-pop label{min-height:var(--ctl)}
.pickm-scrim{position:fixed;inset:0;z-index:199;background:var(--scrim)}
.pickm.sheet .pickm-pop{position:fixed;left:0;right:0;top:auto;bottom:0;z-index:200;min-width:0;
  max-height:min(70vh,70dvh);overflow:auto;overscroll-behavior:contain;border-bottom:0;
  border-radius:var(--radius-sheet) var(--radius-sheet) 0 0;padding:.5rem 0 calc(.5rem +
    env(safe-area-inset-bottom))}
.pickm.sheet .pickm-pop label{min-height:var(--ctl)}
/* in a box or a settings row the list opens in place under its button, inside the box's own scroll */
:is(.mtgbox,.ds) .pickm-pop{position:static;margin-top:4px;max-height:16rem;overflow:auto;box-shadow:none}
/* the results bar at the panel's foot: the count at the left, the control groups at the right, each
   group one piece; the bar breaks after Sort when it is narrow, so no group is ever alone on a row */
.spanel .rbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:8px 12px;
  border-top:1px solid var(--border-soft);padding-top:12px}
/* the count is the list's heading: the standard h2, level with the bar's controls */
.spanel .rbar .cnt{margin:0 auto 0 0;min-width:0}
.spanel .rbar .g{display:inline-flex;align-items:center;gap:8px;flex:none;margin:0}
.spanel .rbar .cnt + .btn{margin:0}  /* Select beside the count, level with it (not a form's button) */
.spanel .rbar .lbl{font-weight:400;color:var(--text-muted);margin:0;white-space:nowrap}
.spanel .rbar .sortw,.spanel .rbar .dirw,.spanel .rbar .sortcw{position:relative;display:block;min-width:0}
.spanel .rbar .sortw select,.spanel .rbar .dirw select,.spanel .rbar .sortcw select,
.spanel .rbar .sortw .msel-btn,.spanel .rbar .dirw .msel-btn,.spanel .rbar .sortcw .msel-btn{width:auto;
  max-width:100%;margin:0}
.spanel .rbar .sortw .msel-btn{min-width:8rem} .spanel .rbar .dirw .msel-btn{min-width:7rem}
.spanel .rbar .brk,.spanel .rbar .brka{display:none;flex-basis:100%;height:0;margin-top:-8px}
/* the card search's bar: the count heads a row of its own, the controls under it, as Search decks
   lays out (final polish AC8). A phone keeps the count, Sort and the view on one row */
@media (min-width:600px){
  .spanel .rbar.cards .cnt{order:-1;flex-basis:100%} }
/* A narrower panel (an open Fold) keeps the count, Sort, the view and the card size on one row:
   "Sort by" is read out but not shown (the box says what it sorts by), and the bar breaks only
   when even that row can't fit (the owner, 2026-10-25: no empty corner under the row) */
/* (the panel's widths are in its own em: at large text it lays out as a narrower panel does, so the
   card size never ends alone on a row of its own; 0.7.48 round 2) */
@container sp (max-width:57.141em){ .spanel .rbar{column-gap:8px}
  .spanel .rbar .sort > .lbl{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);
    white-space:nowrap} }
@container sp (max-width:47.141em){ .spanel .rbar .brk{display:block} }
/* a bar in two rows (an open Fold beside the rail): the row under the count is filled from edge
   to edge, its controls sharing the width, so no corner of the panel is left empty (the owner's
   filter panel rule). The count's row keeps its controls at the right, the count at the left */
@media (min-width:600px){ @container sp (max-width:47.141em){
  .spanel .rbar > .g.sort{flex:1 1 auto}
  .spanel .rbar > .g.sort > span{flex:1 1 auto}
  .spanel .rbar > .g.sort .msel-btn,.spanel .rbar > .g.sort select{width:100%} } }
/* (loop round #6) the view and card size switches are never part of that sharing: they keep
   their own width and end the row, on the Fold as on a computer */
/* a bar with Select beside its count (My decks) has one piece more: on a wider open Fold the
   card size would wrap alone under the row's end, so that bar breaks after Sort up to the width
   where all of it fits one row, the second row filled the same way */
@media (min-width:600px){ @container sp (min-width:47.143em) and (max-width:59.284em){
  .spanel .rbar:has(> .cnt + .btn) .brk{display:block} } }
/* (the card search bar no longer breaks after Sort: More filters, which led that row, is under Filters) */
@container sp (max-width:35.713em){ .spanel .rbar.cards .brk{display:none} .spanel .rbar.cards
  .brka{display:block} }
/* One sort control on every list and every screen (C5 of the 0.7.48 round 2: "Sort by" beside
   the box on a computer, nothing on a phone, the sort named inside Watchlist's box, an unlabelled
   "Automatic" beside it): the sort icon, then one box holding the order and its direction
   (static/searchpanel.js builds it from the two the form sends); "Sort by" is its name for screen
   readers. Watchlist's toolbar sort is the same piece (.ui-sort). */
.spanel .rbar .g.sort > .lbl{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);
  white-space:nowrap}
.spanel .rbar .sort:has(.sortcw) :is(.sortw,.dirw){display:none}
:is(.spanel .rbar .g.sort,.ui-sort){display:inline-flex;align-items:center;gap:.4rem}
:is(.spanel .rbar .g.sort,.ui-sort)::before{content:"";flex:none;width:max(18px,1.25em);
  height:max(18px,1.25em);
  background:var(--text-muted);-webkit-mask:url(/static/sort.svg) center/contain no-repeat;
  mask:url(/static/sort.svg) center/contain no-repeat}
/* More filters is the disclosure capsule (button.disc): only its place in the row is set here,
   its drawn edge on the panel's own (the capsule's clear 4 px edge hangs out) */
.spanel .rbar .more{margin:0 0 0 -4px}
.spanel .rbar .more[hidden]{display:none}
.spanel .rbar .clr{margin:0;white-space:nowrap}
/* Grid / List: the compact segmented switch (.ui-seg's look, above), its radios under the parts */
.spanel .segc input{position:absolute;opacity:0;inset:0;margin:0;width:100%;height:100%;cursor:pointer}
.spanel .rbar .cardsize{display:inline-flex;align-items:center;gap:.5rem}
.spanel .rbar .cardsize .lbl{display:none}
/* R-175: the size switch stays whatever the view; in a list it sizes the row pictures (--thumb-scale) */
@media (max-width:1279.98px){ .spanel .rbar .view .tx{display:none}
  .spanel .rbar .view label{width:var(--ctl);padding:0} }
/* phones: the filter groups wait in a full-screen sheet behind the Filters button; the name row
   stays; the bar keeps the count, one Sort drop-down and the view */
.spanel .sp-sheet-head,.spanel .sp-sheet-foot,.spanel .sheet-size{display:none}
.spanel .sp-filters{display:contents}
@media (max-width:599.98px){
  .spanel .fbtn{display:inline-flex}
  /* the name box beside Filters (a 344 px phone leaves the panel 286 px: 10em and the button
     fit); at large text Filters goes under it rather than over it */
  .spanel .sp-name{flex:1 1 10em}
  .spanel .xlink,.spanel .rbar .more,.spanel .rbar .size,
  .spanel .rbar .clr,.spanel .rbar .brk,.spanel .rbar .brka,.spanel .rbar.cards .brka{display:none}
  /* the card size is the Filters sheet's on a phone at every text size: the large-text rule that
     fills a row with it (.rbar > .g.cardsize) showed it in the bar at 200% only (pass 4, item 29) */
  .spanel .rbar > .g.size.cardsize{display:none}
  /* one order at every size: the view switch, then Sort (pass 4, item 30) */
  .spanel .rbar > :is(.segc,.g.view){order:4} .spanel .rbar > .g.sort{order:5} .spanel .rbar > .clr{order:6}
  /* the count, Sort and the view share one row (the sort fills what the count and the view
     leave), so no group is ever alone on a row */
  .spanel .rbar .sortcw{display:block;flex:1 1 7em;min-width:0}
  .spanel .rbar .g.sort{flex:1 1 7em;min-width:7em}
  /* Precons' count ("123 decks in 45 sets") is long: it takes the first row and Sort and the
     view the next, where the sort has 12 em, so the chosen order ("Set release ↓") stays on one
     line instead of wrapping beside the count (re-audit D12) */
  .precons .spanel .rbar .cnt{flex:1 1 100%}
  .precons .spanel .rbar .sortcw,.precons .spanel .rbar .g.sort{flex:1 1 12em}
  /* a bar with Select beside its count (My decks, the Binder): four pieces never fit a phone's
     row, so the count and Select share the first row at its two ends and Sort and the view the
     next, with nothing alone on a row */
  .spanel .rbar .cnt + .btn + .brka{display:block}
  /* at large text the count, Sort and the view no longer share the row: Sort takes a row of its
     own, so the chosen order shows whole (audit D12); Clear filters stays last */
  @container sp (max-width:20em){
    .spanel .rbar .g.sort{flex:1 1 100%;min-width:0;order:5}
    .spanel .rbar .clr{order:6}
    /* ... and the view switch grows to fill what its line leaves (beside the count, or a line of
       its own under the count and Select), never alone at the line's end (loop pass 2: My decks
       at 125% text on a 412 px phone and at 200% on a 580 px window) */
    .spanel .rbar > .segc{flex:1 1 auto;display:flex}
    .spanel .rbar > .segc > label{flex:1 1 0;justify-content:center}
  }
  /* a narrow phone (360 px) where Sort still shares its row with the view: the sort icon steps
     aside, as the other pieces' icons do when space runs out, so the chosen order ("Set release,
     newest first") stays on one line */
  @container sp (min-width:20.001em) and (max-width:23em){
    .spanel .rbar .g.sort{gap:0}
    .spanel .rbar .g.sort::before{display:none}
  }
  .spanel .rbar .sortw,.spanel .rbar .sortw select,.spanel .rbar .sortw .msel-btn,
  .spanel .rbar .sortcw select,.spanel .rbar .sortcw .msel-btn{width:100%;flex:1 1 auto}
  .spanel .rbar .sortcw .msel-btn{padding:.4rem 1.6rem .4rem .6rem;background-position:right .5rem center;
    height:auto;min-height:var(--ctl);white-space:normal}
  /* at large text the chosen order wraps onto a second line, whole, instead of being cut */
  .spanel .rbar .sortcw .msel-btn .msel-txt{white-space:normal;overflow:visible;text-overflow:clip}
  .spanel .sp-filters{display:none;position:fixed;inset:0;z-index:80;margin:0;background:var(--bg);
    overflow:auto;
    overscroll-behavior:contain;
    padding:0 1rem calc(var(--sp-foot,5.5rem) + 1rem + env(safe-area-inset-bottom))}
  .spanel .sp-filters.open{display:block}
  /* a sheet holding only the card size (the Binder with no tags: "View") is a bottom sheet the
     height of its content over a scrim, not a full screen; its foot sits in it (polish re-check Q5) */
  .spanel .sp-filters.lite{top:auto;max-height:80vh;border-radius:var(--radius) var(--radius) 0 0;
    padding-bottom:0}
  /* the backdrop static/searchpanel.js puts under an open sheet: a tap on it closes the sheet and
     reaches nothing under it (audit B2: a box-shadow scrim let a tap through to Add cards) */
  .sp-scrim{position:fixed;inset:0;z-index:79;background:var(--scrim)}
  .spanel .sp-filters.lite .sp-sheet-foot{position:sticky;left:auto;right:auto;margin:1rem -1rem 0}
  .spanel .sp-filters .fgrid{display:flex;flex-direction:column;flex-wrap:nowrap;align-items:stretch}
  .spanel .sp-filters .fgrid > *{flex:none}
  .spanel .sp-sheet-head{display:flex;align-items:center;justify-content:space-between;gap:.75rem;
    position:sticky;
    top:0;z-index:2;background:var(--bg);padding:.75rem 0;border-bottom:1px solid var(--border);margin:0
      0 .75rem}
  .spanel .sp-sheet-head h2{margin:0}
  /* the sheet's Close is the box's (theme BOX_CSS .bx): a round icon button whose glyph lines up
     with the sheet's right edge (loop pass 4, settled item 38: a 14 px glyph sat ~15 px inside) */
  .spanel .sp-sheet-head .close{margin:0 calc((var(--ctl) - max(20px,1.4286em)) / -2) 0 0;
    width:var(--ctl-icon);min-height:var(--ctl);height:var(--ctl);min-width:var(--ctl);
    padding:0;
    border-radius:50%;display:inline-flex;align-items:center;justify-content:center}
  .spanel .sp-sheet-head .close svg{width:max(20px,1.4286em);height:max(20px,1.4286em)}
  .spanel .sp-filters[tabindex='-1']:focus{outline:none}
  .spanel .sheet-size{display:block;margin:14px 0 0}
  .spanel .sheet-size .cardsize{display:flex;flex-direction:column;align-items:flex-start;gap:.35rem}
  .spanel .sheet-size .cardsize .lbl{font-weight:700}
  /* the two buttons share a row while they fit, and go one a row when they don't (200% text) */
  .spanel .sp-sheet-foot{display:flex;flex-wrap:wrap;gap:.5rem;position:fixed;left:0;right:0;bottom:0;
    z-index:3;
    background:var(--bg);
    border-top:1px solid var(--border);padding:.75rem 1rem calc(.75rem + env(safe-area-inset-bottom))}
  /* the foot's buttons are phone tap targets: 44 px, not 2.9rem (40.6 px) */
  .spanel .sp-sheet-foot button,.spanel .sp-sheet-foot .btn{margin:0;flex:1 1 auto;min-height:var(--ctl);
    display:inline-flex;align-items:center;justify-content:center}
  .spanel .sp-sheet-foot .btn-primary{flex:2 1 auto}
  /* more filters below: the sheet fades into its pinned foot (static/topbar.js more-end; loop pass
     5, P10: the sheet scrolled at 200% with nothing saying so) */
  .spanel .sp-filters.more-end .sp-sheet-foot::before{content:"";position:absolute;left:0;right:0;
    bottom:100%;height:2.5rem;background:linear-gradient(to bottom,transparent,var(--bg));pointer-events:none}
  /* Clear filters stays hidden while nothing is set, in the sheet too: the rule above gave every
     button of the foot inline-flex, which beat .sp-clear[hidden] (polish C4, audit N11) */
  .spanel .sp-sheet-foot .sp-clear[hidden]{display:none}
  .spanel .fmtrow .in button .tx{display:none}
  .spanel .fmtrow .in button{width:var(--ctl);padding:0} }
/* the narrowest phones (a 344 px screen leaves the panel 286 px; a 390 px one 332): a long count
   ("About 16 decks") gets its own line, Sort and the view under it */
@container sp (max-width:21.427em){ .spanel .rbar.pub .brka{display:block} }
/* From 600 px the results bar is laid out by static/topbar.js (loop pass 1, P1), after the rules
   above have given each piece its look: one row (rb-one) when the count, Select, Sort and the two
   switches fit side by side at their own widths, otherwise two (rb-two), the count and Select on
   the first, Sort on the second grown to fill what the switches leave, the switches ending it.
   The switches keep their own width and are never alone on a line that is mostly empty. Without
   the script the breaks above stay */
@media (min-width:600px){
  /* one order on every line and at every width: the count and Select, the switches, then Sort and
     Clear filters (pass 4, item 30: Sort moved before or after the switches between neighbouring
     Fold widths at 200%) */
  .spanel .rbar.rb > :is(.segc,.g.view,.g.size,.g.cardsize){order:4}
  .spanel .rbar.rb > .g.sort{order:5} .spanel .rbar.rb > .clr{order:6}
  .spanel .rbar.rb.rb-one :is(.brk,.brka),.spanel .rbar.rb.rb-two .brk:is(.brk){display:none}
  .spanel .rbar.rb.rb-two .brka:is(.brka){display:block}
  .spanel .rbar.rb.cards:is(.rb-one,.rb-two) .cnt{order:0;flex-basis:auto}
  .spanel .rbar.rb.rb-one > .g.sort,.spanel .rbar.rb.rb-one > .g.sort > span{flex:none}
  .spanel .rbar.rb.rb-one > .g.sort :is(.msel-btn,select){width:auto}
  .spanel .rbar.rb.rb-two > .g.sort,.spanel .rbar.rb.rb-two > .g.sort > span{flex:1 1 auto}
  .spanel .rbar.rb.rb-two > .g.sort :is(.msel-btn,select){width:100%}
  /* (rb-three: Sort and the switches do not fit one line; the switches end the count's line and
     Sort, with Clear filters, takes the next one whole. rb-four: not even beside the count and
     Select; Select goes down to Sort's line, the count and the switches keep the first) */
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) .brk:is(.brk){display:none}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) .brka:is(.brka){display:block;order:4}
  .spanel .rbar.rb.cards:is(.rb-three,.rb-four,.rb-five,.rb-six) .cnt{order:0;flex-basis:auto}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > :is(.g.sort,.clr){order:5}
  .spanel .rbar.rb.rb-four > .cnt + .btn{order:5}
  /* (rb-five: not even that; the count takes its line, Select and the switches the next, Select
     grown to fill it, and Sort the last, whole: Decks at 200% on a 673 px Fold) */
  .spanel .rbar.rb.rb-five > .cnt:is(.cnt){flex-basis:100%}
  .spanel .rbar.rb.rb-five > .cnt + .btn{flex:1 1 auto;justify-content:center}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort,
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort > span{flex:1 1 auto}
  .spanel .rbar.rb:is(.rb-three,.rb-four,.rb-five,.rb-six) > .g.sort :is(.msel-btn,select){width:100%}
  /* (rb-six: not even that; the count and Select keep the first line, Sort the next whole, the
     two switches together the last: Decks at 200% on a 600-673 px Fold, loop pass 4) */
  .spanel .rbar.rb.rb-six > .g.sort{flex:1 1 100%}
  /* the switches come before Sort, as in rb-three to rb-five and on a phone: one order at every
     width (pass 4, item 30: Sort moved above the switches from 673 px down at 200%) */
  .spanel .rbar.rb.rb-six > :is(.segc,.g.view,.g.size,.g.cardsize){order:4}
  /* (rb-fill: the switches have a line with nothing else on it: they keep their own widths (loop
     pass 4, A19) and share the line, the first at its start and the last at its end; one switch
     alone sits in its middle (UI-STANDARD Rows of controls). static/topbar.js, loop pass 2, Q1) */
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize){flex:none;margin-inline:auto}
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize):has(
    ~ :is(.segc,.g.view,.g.size,.g.cardsize)){margin-left:0;margin-right:auto}
  .spanel .rbar.rb.rb-fill > :is(.segc,.g.view,.g.size,.g.cardsize)
    ~ :is(.segc,.g.view,.g.size,.g.cardsize){margin-left:auto;margin-right:0} }
html.sp-sheet-open,html.sp-sheet-open body{overflow:hidden}
/* Load more under a list: the button, and a line saying when there is no more to load */
.loadmore{display:flex;flex-direction:column;align-items:center;gap:.5rem;margin:.5rem 0 1.5rem}
.loadmore[hidden],.loadmore [hidden]{display:none}
.loadmore .muted{font-size:.9rem;margin:0}
.loadmore button{margin:0;min-width:min(12rem,calc(100vw - 2rem));max-width:100%;white-space:normal;
  height:auto;min-height:var(--ctl)}
"""
CSS += SEARCH_PANEL_CSS

# The navigation bar (static/feedback.js): a thin line along the top of the window from the tap on
# a link to another page until that page replaces this one, so a slow answer never looks like a
# missed tap. It creeps towards the end and never finishes on its own.
CSS += """
.navprogress{position:fixed;top:0;left:0;right:0;height:3px;z-index:1000;pointer-events:none;
  background:var(--orange);transform-origin:0 50%;transform:scaleX(0);opacity:0}
html.navigating .navprogress{opacity:1;animation:navprogress 8s cubic-bezier(.1,.7,.3,1) forwards}
@keyframes navprogress{from{transform:scaleX(.08)}to{transform:scaleX(.92)}}
@media (prefers-reduced-motion:reduce){html.navigating .navprogress{animation:none;transform:scaleX(.6)}}
/* enlarged text on a phone: a heading shrinks with the screen, so a long word ("Winterbourne-",
   "Preconstructed") stays whole at 200% text on a 320 px phone instead of breaking letter by
   letter (last, after the headings' own sizes above; the same bounds as the headings' own, so a
   412 px phone at 200% keeps "Preconstructed" whole too, batch 10 AB5) */
@media (max-width:599.98px){h1{font-size:min(2rem,10vw)} h2{font-size:min(1.2rem,6vw)}
  /* a 31-letter card name in a box title (Price alert on the Watchlist) came within a pixel of the
     box's width at 200% text on a 320 px and a 412 px phone with CI's fonts: 8vw, not 9, and the
     header reaches across the box's side padding to its edge (the ×'s 44 px circle with it; its
     drawn icon keeps 11 px from the edge) */
  .mtgbox .bh{--th:min(1.25rem,8vw);margin-right:calc(-1 * min(1.25rem, 18px))}}
"""


# Own inline icons (simple 24-unit strokes). None is an Archidekt or Font Awesome path.
ICONS = {
    "decks": "<path d='M4 7h16v13H4z'/><path d='M7 4h13v13'/>",
    "scan": "<path d='M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3"
    "M8 20H5a1 1 0 0 1-1-1v-3'/><path d='M4 12h16'/>",
    "proposals": "<path d='M9 11l3 3 8-8'/>"
    "<path d='M20 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9'/>",
    "history": "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/>",
    "more": "<circle cx='12' cy='5' r='1.5' fill='currentColor'/><circle cx='12' cy='12' r='1.5' "
    "fill='currentColor'/><circle cx='12' cy='19' r='1.5' fill='currentColor'/>",
    "account": "<circle cx='12' cy='8' r='4'/><path d='M4 21a8 8 0 0 1 16 0'/>",
    "moon": "<path d='M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z'/>",
    "sun": "<circle cx='12' cy='12' r='4'/><path d='M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4"
    "M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4'/>",
    "search": "<circle cx='11' cy='11' r='7'/><path d='M20 20l-4-4'/>",
    "edit": "<path d='M4 20h4l11-11-4-4L4 16z'/><path d='M13 7l4 4'/>",
    "clone": "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    "eye": "<path d='M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12z'/><circle cx='12' cy='12' r='3'/>",
    "eye-off": "<path d='M3 3l18 18'/><path d='M10.6 6.2A10 10 0 0 1 12 6c6.5 0 10 6 10 6a16 16 0 0 1-3.1 3.7"
    "M6.6 6.6A16 16 0 0 0 2 12s3.5 6 10 6a9.7 9.7 0 0 0 4-.8'/>",
    "layers": "<path d='M12 3l9 5-9 5-9-5z'/><path d='M3 13l9 5 9-5'/>",
    "grid": "<path d='M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z'/>",
    "list": "<path d='M8 6h12M8 12h12M8 18h12'/><circle cx='4' cy='6' r='1' fill='currentColor'/>"
    "<circle cx='4' cy='12' r='1' fill='currentColor'/><circle cx='4' cy='18' r='1' fill='currentColor'/>",
    "sort": "<path d='M4 6h10M4 12h7M4 18h4'/><path d='M17 8v10M14 15l3 3 3-3'/>",
    "tag": "<path d='M3 12V4h8l9 9-8 8z'/><circle cx='7' cy='8' r='1.2' fill='currentColor'/>",
    "trash": "<path d='M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13'/><path d='M10 11v6M14 11v6'/>",
    "folder": "<path d='M3 6h6l2 2h10v11H3z'/>",
    "lock": "<rect x='5' y='11' width='14' height='10' rx='2'/><path d='M8 11V8a4 4 0 0 1 8 0v3'/>",
    "flag": "<path d='M5 21V4h12l-2 4 2 4H5'/>",
    "package": "<path d='M12 3l8 4.5v9L12 21l-8-4.5v-9z'/><path d='M4 7.5l8 4.5 8-4.5M12 12v9'/>",
    "trophy": (
        "<path d='M7 4h10v5a5 5 0 0 1-10 0z'/>"
        "<path d='M7 6H4a3 3 0 0 0 3 3M17 6h3a3 3 0 0 1-3 3M12 14v4M8 21h8'/>"
    ),
    "pdf": "<path d='M6 3h8l4 4v14H6z'/><path d='M14 3v4h4'/><path d='M9 13h6M9 17h6'/>",
    "image": "<path d='M4 5h16v14H4z'/><circle cx='9' cy='10' r='1.5'/><path d='M4 17l5-5 4 4 3-3 4 4'/>",
    "box": "<path d='M3 8l9-5 9 5-9 5z'/><path d='M3 8v8l9 5 9-5V8'/><path d='M12 13v8'/>",
    "play": "<circle cx='12' cy='12' r='9'/><path d='M10 8l6 4-6 4z' fill='currentColor'/>",
    "plus": "<path d='M12 5v14M5 12h14'/>",
    "minus": "<path d='M5 12h14'/>",
    "check": "<path d='M5 12l4 4L19 6'/>",
    "x": "<path d='M6 6l12 12M18 6L6 18'/>",
    "ban": "<circle cx='12' cy='12' r='9'/><path d='M5.7 5.7l12.6 12.6'/>",
    "undo": "<path d='M9 14L4 9l5-5'/><path d='M4 9h10a6 6 0 0 1 0 12h-3'/>",
    "redo": "<path d='M15 14l5-5-5-5'/><path d='M20 9H10a6 6 0 0 0 0 12h3'/>",
    "settings": "<circle cx='12' cy='12' r='3'/><path d='M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1"
    "M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1'/>",
    "download": "<path d='M12 4v11M7 10l5 5 5-5'/><path d='M4 20h16'/>",
    "external": "<path d='M14 4h6v6M20 4l-9 9'/>"
    "<path d='M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5'/>",
    "menu": "<path d='M4 7h16M4 12h16M4 17h16'/>",
    "filter": "<path d='M3 5h18l-7 8v6l-4-2v-4z'/>",
    "stats": "<path d='M4 20V10M10 20V4M16 20v-7M22 20H2'/>",
    "report": "<path d='M6 3h9l5 5v13H6z'/><path d='M14 3v6h6M9 14h6M9 17h6'/>",
    "camera": "<path d='M4 8h4l2-3h4l2 3h4v11H4z'/><circle cx='12' cy='13' r='3'/>",
    "copy": "<path d='M9 9h11v11H9z'/><path d='M4 15V4h11'/>",
    "user": "<circle cx='12' cy='8' r='4'/><path d='M4 21a8 8 0 0 1 16 0'/>",
    "heart": "<path d='M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z'/>",
    "bookmark": "<path d='M6 3h12v18l-6-4-6 4z'/>",
    "pin": "<path d='M9 3h6l-1 6 4 4H6l4-4z'/><path d='M12 13v8'/>",
    "comment": "<path d='M4 5h16v11H9l-5 4z'/>",
    "follow": "<circle cx='10' cy='8' r='4'/><path d='M2 21a8 8 0 0 1 16 0'/><path d='M19 8v6M16 11h6'/>",
    "thumb": "<path d='M7 11v9H3v-9zM7 11l4-8a2 2 0 0 1 2 2v4h5a2 2 0 0 1 2 2l-1.5 7a2 2 0 0 1-2 2H7'/>",
    "chev": "<path d='M6 9l6 6 6-6'/>",
    "swap": "<path d='M4 7h13l-3-3M20 17H7l3 3'/>",
    "collection": "<path d='M4 6h12v14H4z'/><path d='M8 6V3h12v14h-3'/><path d='M7 11h6M7 15h6'/>",
    "home": "<path d='M3 11l9-7 9 7'/><path d='M5 10v10h14V10'/><path d='M10 20v-6h4v6'/>",
    "guide": "<path d='M4 5a2 2 0 0 1 2-2h5v17H6a2 2 0 0 0-2 2z'/>"
    "<path d='M20 5a2 2 0 0 0-2-2h-5v17h5a2 2 0 0 1 2 2z'/>",
    "refresh": "<path d='M20 12a8 8 0 1 1-2.3-5.7'/><path d='M20 4v5h-5'/>",
    "link": "<path d='M10 14a4 4 0 0 1 0-5.7l3-3a4 4 0 0 1 5.7 5.7l-1.5 1.5'/>"
    "<path d='M14 10a4 4 0 0 1 0 5.7l-3 3a4 4 0 0 1-5.7-5.7L6.8 11.5'/>",
    # the site icon's art (static/gateway-icon.svg) for the top bar's brand mark
    "brand": "<g transform='rotate(-8 12 12)'><rect x='7' y='5.5' width='10' height='13.5' rx='1.2' "
    "fill='#232323' stroke='#fa890d' stroke-width='1.1'/><path d='M12 8.6l2.4 3.4-2.4 3.4-2.4-3.4z' "
    "fill='#fa890d' stroke='none'/><path d='M8.9 16.3h6.2' stroke='#e3e3e3' stroke-width='1'/></g>",
    "activity": "<path d='M3 12h4l3-7 4 14 3-7h4'/>",
    "login": "<path d='M10 17l5-5-5-5'/><path d='M15 12H3'/>"
    "<path d='M12 4h7a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1h-7'/>",
    "drag": "<circle cx='9' cy='6' r='1.3' fill='currentColor'/>"
    "<circle cx='15' cy='6' r='1.3' fill='currentColor'/><circle cx='9' cy='12' r='1.3' fill='currentColor'/>"
    "<circle cx='15' cy='12' r='1.3' fill='currentColor'/>"
    "<circle cx='9' cy='18' r='1.3' fill='currentColor'/>"
    "<circle cx='15' cy='18' r='1.3' fill='currentColor'/>",
    # Status labels, widgets and actions (ui.py)
    "clock": "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/>",
    "alert": "<circle cx='12' cy='12' r='9'/><path d='M12 7v6M12 16.5v.5'/>",
    "pause": "<path d='M9 6v12M15 6v12'/>",
    "hourglass": "<path d='M7 3h10M7 21h10M8 3c0 5 8 6 8 9s-8 4-8 9M16 3c0 5-8 6-8 9'/>",
    "shield": "<path d='M12 3l7 3v6c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z'/>",
    "triangle": "<path d='M12 4l9 16H3z'/><path d='M12 10v4M12 17v.5'/>",
    "hand": "<path d='M8 13V6a1.5 1.5 0 0 1 3 0v5M11 11V4.5a1.5 1.5 0 0 1 3 0V11M14 11V6a1.5 1.5 0 0 1 3 0v7"
    "c0 4-2.5 7-6 7-2.5 0-4-1.5-5.5-3.5L4 13.5a1.5 1.5 0 0 1 2.3-1.9L8 13'/>",
    "spinner": "<path d='M12 3a9 9 0 1 0 9 9'/>",
    "arrows": "<path d='M4 8h13l-3-3M20 16H7l3 3'/>",
    "back": "<path d='M9 14L4 9l5-5'/><path d='M4 9h10a6 6 0 0 1 0 12h-3'/>",
    "bell": "<path d='M6 16V11a6 6 0 0 1 12 0v5l2 2H4z'/><path d='M10 21h4'/>",
    "send": "<path d='M4 12l16-8-6 16-2-7z'/>",
    # the forum reply box's text style buttons (static/social.js)
    "bold": "<path d='M7 4h6a3.5 3.5 0 0 1 0 7H7zM7 11h7a3.5 3.5 0 0 1 0 7H7z'/>",
    "italic": "<path d='M10 4h8M6 20h8M14 4l-4 16'/>",
    # the one neutral "connected app" mark (ui.app_chip): a plug, never a company's logo
    "app": "<path d='M9 2v5M15 2v5'/><path d='M6 7h12v3a6 6 0 0 1-12 0z'/><path d='M12 16v6'/>",
    # an assistant that runs on the member's own computer (localhost, such as Claude Code)
    "terminal": "<rect x='3' y='4' width='18' height='16' rx='2'/><path d='M7 9l3 3-3 3M12 15h5'/>",
}


def esc(value: Any) -> str:
    """HTML-escape a value for page text or a quoted attribute; None is empty."""
    return html.escape("" if value is None else str(value), quote=True)


def display_name(user: dict | None) -> str:
    """The name the account menu shows for a member: their username, else their name or email."""
    u = user or {}
    return str(u.get("preferred_username") or u.get("name") or u.get("email") or "")


def time_text(ts: int | float | None) -> str:
    """A timestamp as plain text in UTC (``2027-01-15 08:00 UTC``), for file names, Markdown and
    anything that is escaped after; pages use time_html."""
    if not ts:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(int(ts)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def time_html(ts: int | float | None, *, day: bool = True) -> str:
    """A timestamp as ``<time datetime>``: the page shows it in UTC, and static/feedback.js
    rewrites it in the viewer's own time zone and locale (``day=False``: the time only)."""
    if not ts:
        return ""
    try:
        t = time.gmtime(int(ts))
    except (TypeError, ValueError, OverflowError, OSError):
        return ""
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", t)
    shown = time.strftime("%Y-%m-%d %H:%M UTC" if day else "%H:%M UTC", t)
    return f"<time datetime='{iso}'{'' if day else ' data-fmt=time'}>{shown}</time>"


_NUMBERS = re.compile(r"([0-9]+)")  # plain digits only: "²" and "٣" sort as text


@functools.lru_cache(maxsize=16384)
def natural_key(text: str | None) -> tuple[str | int, ...]:
    """A sort key for names: the numbers in them sort as numbers ("Card 2" before "Card 10"),
    the rest without regard to case. Every key alternates text and numbers from the first
    character, so any two compare. Kept for the last names asked about: a Watchlist at the cap
    sorts 5,000 names on every view."""
    # split() with one group alternates text, number, text ...: the place decides, so two keys always
    # hold the same kind at the same place. Python converts at most 4300 digits.
    return tuple(int(p[:4000]) if i % 2 else p.casefold() for i, p in enumerate(_NUMBERS.split(text or "")))


def plural(n: int | float, word: str, plural_word: str | None = None) -> str:
    """'1 card', '2 cards': a real plural instead of 'card(s)'. ``plural_word`` for irregular
    nouns (``plural(2, "copy", "copies")``)."""
    try:
        one = float(n) == 1
    except (TypeError, ValueError):
        one = False
    count = f"{int(n):,}" if isinstance(n, int) or float(n).is_integer() else f"{n:g}"
    return f"{count} {word if one else (plural_word or word + 's')}"


# The one progress spinner (styled in CSS above); ui.label draws it for the "spinner" icon.
SPINNER = "<span class='ui-spin' aria-hidden='true'></span>"

# A price nobody knows, wherever one shows (the Binder, the Watchlist, the card search; the deck
# banner adds its tooltip): the word, muted, in normal weight (.unpriced in the CSS above). A bare
# dash read as a broken value (audit N7, polish batch 3 N3); "unknown" read as a program's value
# (C14 of the 0.7.48 round 2): "Not priced yet", the words the deck page says.
UNPRICED_HTML = "<span class='muted unpriced'>Not priced yet</span>"
# A tile's value nobody knows (owner's pass-4 answer Q9): a big dash where its siblings show big
# values, the caption "Not priced yet" under it (what a screen reader reads; the dash is not read)
UNPRICED_TILE_HTML = (
    "<span class='unpriced-big' aria-hidden='true'>&mdash;</span>"
    "<span class='unpriced-cap'>Not priced yet</span>"
)


def icon(name: str, *, cls: str = "i") -> str:
    """One of our own inline SVG icons (``aria-hidden``; pair it with visible or sr-only text)."""
    return f"<svg class='{cls}' viewBox='0 0 24 24' aria-hidden='true'>{ICONS[name]}</svg>"


def current_theme() -> str:
    return _theme.get()


def current_path() -> str:
    """Path of the request being rendered (for the theme form's return address; no query string)."""
    return _path.get()


def in_app() -> bool:
    """True when the page is rendered for the Android app (see :data:`APP_UA_MARK`)."""
    return _app.get()


def offer_android() -> bool:
    """Whether a page may offer the Android app (a link to its download or set-up steps): only to
    an Android browser. Never inside the app itself, and never to an iPhone, an iPad or a computer,
    which cannot install it (issue rule IR-14)."""
    return _android.get() and not _app.get()


def app_version() -> str:
    """The Android app's version from its user agent (MAJOR.MINOR.PATCH), or "" if not shown."""
    return _app_version.get()


def theme_from_cookie(value: str | None) -> str:
    return value if value in THEMES else "system"


def layout_from_cookie(value: str | None) -> str:
    return value if value in LAYOUTS else "auto"


# "View as" on the deck page, the deck list, card search and the collection follows the account
# from 0.7.29 (prefs.py). Before that it was a cookie per browser with these names; prefs.py
# copies a cookie's value to the account once and removes the cookie.
VIEW_COOKIE = "mtg_view_"
VIEW_KINDS = ("deck", "decks", "collection", "cards", "search")


def current_layout() -> str:
    return _layout.get()


def card_size_page(path: str) -> str:
    """Which page's card size (CARD_SIZE_PAGES) the page at ``path`` uses. A page not named here
    (Home, the site search, a profile) shows deck tiles: it shares My decks' size."""
    parts = [p for p in path.split("/") if p]
    head = parts[0] if parts else ""
    if head == "decks" and len(parts) >= 2 and parts[1] not in ("new", "new-package", "open"):
        return {"goldfish": "goldfish", "edit": "editor"}.get(parts[2] if len(parts) > 2 else "", "deck")
    return {"cards": "search", "collection": "collection", "watchlist": "watchlist", "scan": "scan"}.get(
        head, "decks"
    )


def set_card_size(sizes: object, page: str | None = None) -> None:
    """The card sizes this request's page is drawn with: the account's choices by pref name
    (prefs.py; a plain size is the one for every page), and the page (card_size_page of the
    request's path when not given)."""
    if isinstance(sizes, str):
        sizes = {CARD_SIZE: sizes}
    _card_size.set((page or card_size_page(current_path()), dict(sizes) if isinstance(sizes, dict) else {}))


def _stored_card_size(page: str) -> str | None:
    sizes = _card_size.get()[1]
    for name in (f"{CARD_SIZE}.{page}", CARD_SIZE):
        if sizes.get(name) in CARD_SIZES:
            return sizes[name]
    return None


def current_card_size(page: str | None = None) -> str:
    """The card size of ``page`` (this request's page when not given): its own, else the one size
    chosen before for every page, else M."""
    return _stored_card_size(page or _card_size.get()[0]) or "m"


def card_size_attrs() -> str:
    """``<html>``'s card size attributes: the page's size and name, ``data-card-size-unset`` when
    the account has no size for it (static/prefs.js may then use this device's copy), and the
    printings dialog's size."""
    page, sizes = _card_size.get()
    unset = _stored_card_size(page) is None and sizes.get("prefs.forgotten") is not True
    return (
        f" data-card-size={current_card_size(page)} data-card-size-page={page}"
        + (" data-card-size-unset" if unset else "")
        + f" data-card-size-printings={current_card_size('printings')}"
    )


def card_size_control(*, cls: str = "field cardsize") -> str:
    """The one S / M / L card size switch (R-175): put it in the toolbar of every view that shows card
    pictures, list rows included. static/prefs.js presses it, applies it at once on
    ``<html data-card-size>`` and keeps the choice on the account as this page's own
    (card.size.<page>, prefs.py), so it follows the member to this page on every device and leaves
    the other pages as they are. ``cls`` is the wrapper's class (keep ``cardsize`` in it)."""
    page = _card_size.get()[0]
    size = current_card_size(page)
    buttons = "".join(
        f"<button type='button' data-card-size-set='{k}' aria-pressed='{'true' if k == size else 'false'}' "
        f"aria-label='{label} cards' title='{label} cards'>{k.upper()}</button>"
        for k, label in (("s", "Small"), ("m", "Medium"), ("l", "Large"))
    )
    return (
        f"<div class='{esc(cls)}' data-card-size-page='{page}'>"
        "<span class='lbl' aria-hidden='true'>Card size</span>"
        f"<span class='sizeseg' role='group' aria-label='Card size'>{buttons}</span></div>"
    )


# The site navigation (the owner, 2026-10-25): four places and More, the same on every screen. The top bar
# on a computer, the bottom tab bar on a phone and the rail (an unfolded Fold, a tablet, the app from
# 600 px) list these; the rail adds More's pages and Alerts (the bell) instead of More. Assistant is the
# assistant's own pages, Proposals, History and Reports, behind one switch (ASSISTANT_PAGES), with
# the count of proposals waiting for the member. Binder is the member's cards, behind one switch too
# (BINDER_PAGES): Cards (the Archidekt collection), Lists (the Archidekt lists that shape decks, the
# pinned cards among them, and the watchlist's own lists) and Watchlist, the want list (decision C8
# and mockup screen 8, 0.7.46).
NAV_LINKS = [
    ("/", "Home", "home"),
    ("/decks", "Decks", "decks"),
    ("/binder", "Binder", "collection"),
    ("/proposals", "Assistant", "proposals"),
]
# The pages one nav place stands for: Assistant's switch (Proposals, History, Reports)
ASSISTANT_PAGES = (
    ("/proposals", "Proposals", "proposals"),
    ("/history", "History", "history"),
    ("/reports", "Reports", "report"),
)
# Binder's switch (Cards, Lists, Watchlist); Watchlist only while watchlists are on (binder_pages)
BINDER_PAGES = (
    ("/collection", "Cards", "collection"),
    ("/collection/lists", "Lists", "list"),
    ("/watchlist", "Watchlist", "stats"),
)
NAV_PLACE = {
    "/history": "/proposals",
    "/reports": "/proposals",
    "/collection": "/binder",
    "/collection/lists": "/binder",
    "/collection/wants": "/binder",
    "/watchlist": "/binder",
    "/binder/settings": "/binder",
}
# The pages that light the picture (the Account place). Card models live on the Account page
# (the owner, 2026-11-23: moved from the rail and More), so their page lights it too.
ACCOUNT_PAGES = ("/account", "/account/details", "/history/models")
# More, in groups: the phone's sheet. Account, Guide and Admin live on the Account page your
# picture opens; the lists and the Watchlist live in Binder.
MORE_GROUPS = [
    ("Find", [("/search", "Search decks and cards", "search"), ("/precons", "Precons", "box")]),
    ("Your cards", [("/scan", "Scan", "scan")]),
    ("Community", [("/forum", "Forum", "comment")]),
]
# The rail without More (0.7.46 redesign, screen 1): an open Fold's rail has room for every page,
# so More only hid them. The rail is the four places, a thin line, then More's pages in order of
# use (Search stays in the top bar's box), and Alerts (the bell) at the foot, where the eye looks
# for its badge. The mockup's rail also listed Watchlist and My lists, which 0.7.46 had already
# given homes (Binder's switch and the Account page): the rail follows the code. Forum was on the
# rail but not in the mockup: it closes the second group, as Community closes More. The phone
# keeps its tab bar and More sheet. Each choice still open for the owner is one constant here.
RAIL_PAGES = ("/scan", "/precons", "/forum")
RAIL_ALERTS_AT_FOOT = True  # No: Alerts sits inside the second group, under Forum
RAIL_GROUP_LINE = True  # the thin line between the four places and the rest
# A computer's top bar lists the rail's pages too, and drops More ▾, once the bar is wide enough:
# TOPBAR_FULL_FROM, beside the stylesheet above.


def binder_pages() -> list[tuple[str, str, str]]:
    """Binder's switch, without Watchlist while watchlists are off."""
    return [p for p in BINDER_PAGES if p[0] != "/watchlist" or WATCHLISTS]


def more_groups() -> list[tuple[str, list[tuple[str, str, str]]]]:
    """More's groups. Card models are not among them: their row is on the Account page
    (account_hub.groups)."""
    return [(head, list(links)) for head, links in MORE_GROUPS]


def rail_extra() -> list[tuple[str, str, str]]:
    """The rail's second group, and the computer's extra links: More's pages (as more_groups lists
    them now, so a page switched off leaves both) in RAIL_PAGES order. Search is not among them:
    the top bar's box is its place on the rail and on a computer."""
    links = {href: (href, label, ic) for _g, group in more_groups() for href, label, ic in group}
    return [links[href] for href in RAIL_PAGES if href in links]


def hub_switch(label: str, items: list[tuple[str, str, str]], current: str, *, badge: int = 0) -> str:
    """A place's own switch at the top of its pages (Decks: My decks or Packages; Assistant:
    Proposals, History or Reports), drawn as a segmented control. The switch names the page, so the
    page shows no heading of its own under it (one for screen readers only). ``items``: (href,
    label, key); ``badge``: the count on the first item (proposals waiting)."""
    links = "".join(
        f"<a href='{html.escape(href)}'{' aria-current=page' if key == current else ''}>"
        + html.escape(text)
        + (f"<span class='nb'>{badge if badge < 100 else '99+'}</span>" if i == 0 and badge else "")
        + "</a>"
        for i, (href, text, key) in enumerate(items)
    )
    return f"<nav class='hubseg' aria-label='{html.escape(label)}'>{links}</nav>"


# The proposals waiting for a member (db.count_pending_proposals), set by create_app: the Assistant
# place's badge. None (tests, pages without a database): no badge.
WAITING_COUNT: Callable[[str], int] | None = None


# The site's public origin (MTG_PUBLIC_URL), set by create_app: link previews need an absolute image.
PUBLIC_URL = ""
# Whether watchlists are on (MTG_WATCHLISTS_ENABLED), set by create_app: off, no page links to
# /watchlist and the card viewer offers no price history (static/cardview.js reads data-watchlist).
WATCHLISTS = False

STATIC_DIR = Path(__file__).parent / "static"


def _deck_css() -> str:
    from .deckpage import DECK_CSS  # deckpage imports this module

    return DECK_CSS


# Stylesheets the pages share, served from memory at /static/<name> (companion_shell.py's static route)
# instead of inline in every page: the browser keeps them, so a page brings only its own markup.
def _site_css() -> str:
    # the inset grouped list (account_hub.HUB_CSS: .ygrp, .yrow) is a shared piece, so every page
    # has it: a pick list drawn as list rows (Compare's decks and snapshots, C11 of the 0.7.48
    # round 2) needs no copy of its own
    from .account_hub import HUB_CSS  # account_hub imports this module

    return CSS + HUB_CSS


STYLESHEETS: dict[str, Callable[[], str]] = {"site.css": _site_css, "deck.css": _deck_css}


def stylesheet_link(name: str) -> str:
    return f"<link rel='stylesheet' href='/static/{name}'>"


@functools.cache
def static_version(name: str) -> str | None:
    """A short digest of a /static file (or shared stylesheet), None for one that doesn't exist.
    The files only change with a new image, so each is read once."""
    if name in STYLESHEETS:
        data = STYLESHEETS[name]().encode()
    else:
        try:
            data = (STATIC_DIR / name).read_bytes()
        except OSError:
            return None
    return hashlib.sha256(data).hexdigest()[:12]


_STATIC_REF = re.compile(r"((?:src|href)=')/static/((?:logos/)?[A-Za-z0-9_.-]{1,80})'")


def versioned_static(doc: str) -> str:
    """Every ``src='/static/x'`` and ``href='/static/x'`` in a page gets ``?v=<digest>``: the
    static route lets the browser keep a file asked for by its current digest for a year without
    asking again, and a new release changes the address of every file it changes."""

    def add(m: re.Match[str]) -> str:
        v = static_version(m.group(2))
        return f"{m.group(1)}/static/{m.group(2)}?v={v}'" if v else m.group(0)

    return _STATIC_REF.sub(add, doc)


def render(
    title: str,
    body: str,
    *,
    site: str,
    status: int = 200,
    signed_in: bool = False,
    csrf: str | None = None,
    form_action: tuple[str, ...] = (),
    admin: bool = False,
    wide: bool = False,
    current: str | None = None,
    heading: bool = True,
    head_extra: str = "",
    body_class: str = "",
    main_class: str = "",
    sub: str | None = None,
    signin_link: bool = True,
) -> HTMLResponse:
    """Render a page. ``form_action`` adds exact origins a form on this page may submit or be
    redirected to (browsers apply form-action to the redirect that follows a POST too).
    Scripts load only from the gateway's own origin (``script-src 'self'``; inline script stays
    forbidden). ``current`` names the nav link to mark as the current page (its path);
    ``heading=False`` leaves the <h1> to the body (deck banner). ``sub`` is the signed-in
    member, for the Assistant place's count of waiting proposals. ``main_class`` adds classes to
    <main> (``ui-wide`` for the UI standard's 1200 px list pages). ``signin_link`` False leaves
    the signed-out top bar's Sign in out (a page that says the person is signed in elsewhere)."""
    theme = current_theme()
    app = in_app()
    # "Use desktop layout": a wide fixed viewport, as a browser's "Desktop site" switch
    # would give, so the width-based media queries pick the computer layout and the device zooms out;
    # the app's forced rail is dropped too.
    desktop = current_layout() == "desktop"
    nav = ""
    tabbar = ""
    cur = current or ""
    if signed_in:
        place = NAV_PLACE.get(cur, cur)  # History and Reports light up Assistant
        waiting = WAITING_COUNT(sub) if WAITING_COUNT is not None and sub else 0
        groups = more_groups()
        more_open = cur in {href for _h, links in groups for href, _l, _i in links}

        def badge(n: int, label: str) -> str:
            # the count in the bell's orange; read out with the place's name ("99+" is .w3, wider)
            cls = "nb" if n < 100 else "nb w3"
            return (
                f"<span class='{cls}' aria-hidden='true'>{n if n < 100 else '99+'}</span>"
                f"<span class='sr-only'>, {n} {label}</span>"
                if n
                else ""
            )

        def a(href: str, label: str) -> str:
            aria = " aria-current='page'" if place == href else ""
            extra = badge(waiting, "waiting") if href == "/proposals" else ""
            return f"<a href='{href}'{aria}>{label}{extra}</a>"

        more_menu = "".join(
            f"<div class='head'>{head}</div>"
            + "".join(
                f"<a href='{href}'{' aria-current=page' if cur == href else ''}>{icon(ic)}{label}</a>"
                for href, label, ic in links
            )
            for head, links in groups
        )
        # Your picture opens the Account page (account settings, the look, guides and apps, sign out).
        # data-who: who is signed in, as a hash of the member's id, so a note this browser keeps
        # for one member (static/cardmenu.js, the deck page's owed reject) is never sent for another
        who = f" data-who='{hashlib.sha256(sub.encode()).hexdigest()[:16]}'" if sub else ""
        account_link = (
            f"<a class='icon-btn acct' href='/account' aria-label='Account' title='Account'{who}"
            f"{' aria-current=page' if cur in ACCOUNT_PAGES else ''}>"
            # The member's own picture (their provider's, else their initials: /account/avatar).
            "<img class='av' src='/account/avatar' alt='' width='28' height='28'></a>"
        )
        # The rail's pages as links of their own (xtra: shown once the bar is TOPBAR_FULL_FROM wide,
        # where More ▾ goes; the stylesheet decides, so a narrower window keeps More ▾)
        extra_links = (
            "".join(a(href, label).replace("<a ", "<a class='xtra' ", 1) for href, label, _ic in rail_extra())
            if TOPBAR_FULL_FROM
            else ""
        )
        nav = (
            "<nav class='site' aria-label='Site'>"
            + "".join(a(href, label) for href, label, _ic in NAV_LINKS)
            + extra_links
            + "<details class='dd navmore'><summary"
            + (" class='on'" if more_open else "")
            + ">More<span aria-hidden='true'>▾</span></summary>"
            f"<div class='menu'>{more_menu}</div></details></nav>"
        )
        search_btn = (
            f"<a class='icon-btn searchbtn' href='/search' aria-label='Search cards and decks'"
            " title='Search cards and decks'"
            f"{' aria-current=page' if cur == '/search' else ''}>{icon('search')}</a>"
        )
        # The site search (cards and decks; cardsearch.py, static/suggest.js): Enter on plain text
        # is the deck search, Enter on a card's exact name (its row shown) or a card row opens
        # /cards for it, and a right-click or a press and hold
        # on one opens the card menu (static/cardmenu.js). It fills the bar between the brand and
        # the icons; folded behind the magnifier on phones.
        search_form = (
            "<form class='topsearch' id='topsearch' role='search' method='get' action='/search'>"
            "<label for='site-q' class='sr-only'>Search cards and decks</label>"
            f"<span class='box'>{icon('search')}<input id='site-q' type='search' name='q' maxlength='100' "
            "placeholder='Cards and decks' data-ph='Search' data-suggest='cards' "
            "data-suggest-site='/cards?q=' "
            "data-suggest-menu autocomplete='off' enterkeyhint='search'></span></form>"
        )
        # The bell (parity release 2): Archidekt's unseen count, read after the page has loaded
        # (static/bell.js asks /notifications/count), and the list as a box; a link to the
        # /notifications page without scripts. Beside the picture on a phone and a computer; the
        # rail has it as Alerts instead.
        bell = (
            "<a class='icon-btn bell' href='/notifications' aria-label='Alerts' title='Alerts' "
            f"data-bell{' aria-current=page' if cur == '/notifications' else ''}>{icon('bell')}"
            "<span class='n' hidden aria-hidden='true'></span></a>"
        )
        right = f"{search_form}<nav class='user' aria-label='Account'>{search_btn}{bell}{account_link}</nav>"

        def tab(href: str, label: str, ic: str, cls: str = "", extra: str = "", attrs: str = "") -> str:
            cls_attr = f" class='{cls}'" if cls else ""
            return (
                f"<a href='{href}'{cls_attr}{attrs}"
                f"{' aria-current=page' if place == href else ''}>{icon(ic)}{extra}"
                f"<span class='lbl'>{label}</span></a>"
            )

        tabbar = (
            "<nav class='tabbar' aria-label='Sections'>"
            + "".join(
                tab(href, label, ic, extra=badge(waiting, "waiting") if href == "/proposals" else "")
                for href, label, ic in NAV_LINKS
            )
            # The rail's second group after a thin line, then Alerts at the foot (railonly: the
            # phone bar keeps the bell in the top bar and these pages in its More sheet)
            + ("<span class='rail-sep railonly' aria-hidden='true'></span>" if RAIL_GROUP_LINE else "")
            + "".join(tab(href, label, ic, "railonly") for href, label, ic in rail_extra())
            + tab(
                "/notifications",
                "Alerts",
                "bell",
                "railonly bell" + (" foot" if RAIL_ALERTS_AT_FOOT else ""),
                "<span class='n' hidden aria-hidden='true'></span>",
                " data-bell data-bell-label='Alerts'",
            )
            # More: the phone's sheet (the rail lists its pages, so the rail hides it)
            + "<details class='dd more'><summary"
            + (" class='on'" if more_open else "")
            + f" aria-label='More sections'>{icon('more')}<span class='lbl'>More</span></summary>"
            f"<div class='menu sheet'>{more_menu}</div></details></nav>"
        )
    else:
        # Signed out: the way in sits where the account menu would be.
        right = (
            "<nav class='user' aria-label='Account'>"
            f"<a class='btn signin' href='/login'>{icon('login')} Sign in</a></nav>"
            if signin_link
            else ""
        )
    h1 = f"<h1>{html.escape(title)}</h1>" if heading else ""
    # Admins hear about a newer gateway release on every page (update_check.py); the admin overview
    # carries the steps, so it shows its own card instead of this line.
    found = update_check.newer() if signed_in and admin else None
    if (
        found
        and sub
        and update_check.dismissed_for is not None
        and update_check.dismissed_for(sub) == found["version"]
    ):
        found = None  # its × was pressed for this release (home.py /home/dismiss); Alerts keeps it
    if found and "id='updates'" not in body:
        from .assistants import dismiss_form

        close = dismiss_form(csrf or "", "update", found["version"], "Dismiss the update notice")
        h1 = (
            f"<div class='notice warn upd' role='status' data-dismissable>Gateway "
            f"{html.escape(found['version'])} is available (this one runs {html.escape(__version__)}). "
            f"<a href='/admin#updates'>How to update</a>{close}</div>"
        ) + h1
    classes = " ".join(
        c
        for c in (
            "wide" if wide else "",
            "has-tabbar" if tabbar else "",
            "app" if app and not desktop else "",
            "desktop" if desktop else "",
            body_class,
        )
        if c
    )
    # Desktop layout: a viewport past the touch rail's range (600 to 1279 px), as a browser's Desktop
    # site switch would give, so the width queries pick the top bar
    viewport = "width=1280" if desktop else "width=device-width, initial-scale=1, viewport-fit=cover"
    # a page with its own web app (the scanner) names its own manifest; a second one would win
    manifest = "" if "rel='manifest'" in head_extra else "<link rel='manifest' href='/app.webmanifest'>"
    # The browser's own chrome follows the top bar: the light bar is #313131, the dark one #111111.
    theme_color = (
        "<meta name='theme-color' media='(prefers-color-scheme: light)' content='#313131'>"
        "<meta name='theme-color' media='(prefers-color-scheme: dark)' content='#111111'>"
        if theme == "system"
        else f"<meta name='theme-color' content='{'#313131' if theme == 'light' else '#111111'}'>"
    )
    description = f"{site}: a private gateway to your Magic: The Gathering decks on Archidekt."
    doc = (
        # class preload: no transitions until the stylesheet is in (static/topbar.js lifts it)
        f"<!doctype html><html lang='en'{f' data-theme={theme}' if theme != 'system' else ''}"
        f"{card_size_attrs() if signed_in else ''} class='preload'>"
        "<head><meta charset='utf-8'>"
        f"<meta name='viewport' content='{viewport}'>"
        "<meta name='referrer' content='no-referrer'>"
        f"<meta name='color-scheme' content='{'dark light' if theme == 'system' else theme}'>"
        f"{theme_color}"
        # Nothing here is for search engines (robots.txt says the same); the description and the
        # Open Graph fields give a pasted link a name and an icon, and never a member's data.
        "<meta name='robots' content='noindex, nofollow'>"
        f"<meta name='description' content='{html.escape(description)}'>"
        f"<meta property='og:site_name' content='{html.escape(site)}'>"
        f"<meta property='og:title' content='{html.escape(title)} · {html.escape(site)}'>"
        f"<meta property='og:description' content='{html.escape(description)}'>"
        f"<meta property='og:image' content='{html.escape(PUBLIC_URL)}/static/gateway-icon-512.png'>"
        f"{manifest}"
        "<link rel='icon' href='/favicon.ico' sizes='32x32'>"
        "<link rel='icon' href='/static/gateway-icon.svg' type='image/svg+xml'>"
        "<link rel='apple-touch-icon' href='/apple-touch-icon.png'>"
        f"<title>{html.escape(title)} · {html.escape(site)}</title>"
        f"{stylesheet_link('site.css')}"
        # static/prefs.js: the choices that follow the account (prefs.py), ready before any page
        # script that reads them (deferred scripts run in document order; pages add theirs in
        # head_extra)
        + ("<script src='/static/prefs.js' defer></script>" if signed_in else "")
        # static/fetchjson.js: how every page script talks to the gateway, and the one wording
        # for a signed-out or lost-connection answer; before the scripts that send
        + ("<script src='/static/fetchjson.js' defer></script>" if signed_in else "")
        # static/draft.js: what is typed into a form marked data-draft is kept and put back
        + ("<script src='/static/draft.js' defer></script>" if signed_in else "")
        # static/topbar.js: the scroll room above a focused element follows the bar's height
        + "<script src='/static/topbar.js' defer></script>"
        # static/layers.js: the history and the Back key every layer over a page shares (the
        # boxes, menus, sheets, the card viewer), on every page, before any script that opens one
        + "<script src='/static/layers.js' defer></script>"
        # static/box.js: the box (dialog) every pop-up shares, on every page, before the menus
        # and the page scripts that open one
        + "<script src='/static/box.js' defer></script>"
        # static/cardmenu.js: the card menu and Watch button the pages and the top bar share,
        # before the page scripts that use it
        + ("<script src='/static/cardmenu.js' defer></script>" if signed_in else "")
        # static/menus.js: the deck, folder, card and row menus and their boxes, on top of it
        + ("<script src='/static/menus.js' defer></script>" if signed_in else "")
        + f"{head_extra}</head>"
        f"<body class='{classes}'{' data-watchlist' if WATCHLISTS else ''}>"
        f"<a class='skip' href='#main'>Skip to content</a>{SPRITE}"
        "<header class='topbar'>"
        # The page's form token, the first on the page: the scripts read the first csrf input
        # (cardmenu.js, deck.js and the rest); the old account menu's forms carried it
        + (f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>" if signed_in and csrf else "")
        + "<div class='wrap'><div class='left'>"
        f"<a class='brand' href='/'{' aria-current=page' if cur == '/' else ''} title='{html.escape(site)}'>"
        f"<span class='mark'>{icon('brand')}</span>"
        f"<span class='word'>{html.escape(site)}</span></a>{nav}</div>"
        f"<div class='right'>{right}</div></div></header>"
        f"<main class='{html.escape(' '.join(('wrap', main_class)).strip())}' id='main' tabindex='-1'>"
        f"{h1}{body}</main>"
        # no footer on any page, website or app (owner's pass-4 answer Q1): the Fan Content
        # notice and the credits are on the Guide's contents page (guide.contents_body)
         + f"{tabbar}<script src='{FEEDBACK_SCRIPT}' defer></script>"
        "<script src='/static/mana.js' defer></script><script src='/static/suggest.js' defer></script>"
        "<script src='/static/select.js' defer></script>"
        + ("<script src='/static/sitesearch.js' defer></script>" if signed_in else "")
        + ("<script src='/static/bell.js' defer></script>" if signed_in else "")
        + "</body></html>"
    )
    return HTMLResponse(
        versioned_static(doc),
        status_code=status,
        headers={
            "Cache-Control": page_cache_control(current_path(), status),
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            # Scripts only from the gateway's own origin, never inline: every page loads
            # static/feedback.js (button feedback, the offline page), and some pages more. No page
            # may be framed (frame-ancestors, with X-Frame-Options for old browsers) or change
            # its base URL (base-uri). form-action stays last: callers append sources to it.
            "Content-Security-Policy": DEFAULT_CSP + "".join(f" {src}" for src in form_action),
        },
    )


# Ordinary pages may be kept by the member's own browser, always asked again before use, so Back
# shows the page at once from the back/forward cache (owner decision, 0.7.46). Pages under these
# addresses stay no-store: sign-in and sign-out, the Account pages (the Archidekt link, connected
# apps), Admin, the assistant connection consent, the app's install pages; and any page that is
# not a plain 200 (an error, a busy page).
PAGE_CACHE = "private, no-cache"
NO_STORE_PREFIXES = (
    "/account",
    "/admin",
    "/login",
    "/logout",
    "/signed-out",
    "/data-deleted",
    "/auth",
    "/install",
    "/app",
    "/authorize",
)


def page_cache_control(path: str, status: int) -> str:
    """The Cache-Control of a page rendered for ``path`` with ``status``."""
    if status != 200 or path.startswith(NO_STORE_PREFIXES):
        return "no-store"
    return PAGE_CACHE


class ThemeMiddleware:
    """Read the ``mtg_theme`` cookie into a context variable for :func:`render`."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        value = None
        layout = None
        tz = None
        zone = None
        app = False
        android = False
        app_ver = ""
        for k, v in scope.get("headers", []):
            if k == b"cookie":
                for part in v.decode("latin-1").split(";"):
                    name, _, val = part.strip().partition("=")
                    if name == THEME_COOKIE:
                        value = val.strip()
                    elif name == LAYOUT_COOKIE:
                        layout = val.strip()
                    elif name == localday.TZ_COOKIE:
                        tz = val
                    elif name == localday.ZONE_COOKIE:
                        zone = val
            elif k == b"user-agent":
                ua = v.decode("latin-1", "replace")
                android = "Android" in ua
                if APP_UA_MARK in ua:
                    app = True
                    m = _APP_VERSION_RE.search(ua)
                    app_ver = m.group(1) if m else ""
        token = _theme.set(theme_from_cookie(value))
        ltoken = _layout.set(layout_from_cookie(layout))
        path = scope.get("path") or "/"
        ptoken = _path.set(path)
        atoken = _app.set(app)
        dtoken = _android.set(android)
        vtoken = _app_version.set(app_ver)
        ctoken = _card_size.set((card_size_page(path), {}))
        ztoken = localday.set_offset(localday.offset_from_cookie(tz))
        nztoken = localday.set_zone(localday.zone_from_cookie(zone))
        try:
            await self.app(scope, receive, send)
        finally:
            localday.reset_zone(nztoken)
            localday.reset_offset(ztoken)
            _card_size.reset(ctoken)
            _theme.reset(token)
            _layout.reset(ltoken)
            _path.reset(ptoken)
            _app.reset(atoken)
            _android.reset(dtoken)
            _app_version.reset(vtoken)


# One year, the value browsers' preload lists expect. No includeSubDomains: the gateway is usually
# one host under a domain that also serves other things (a home lab, a router, plain-http
# devices), and HSTS on the parent would force https on all of them. Add it at the proxy if every
# subdomain is https. Sent only when MTG_PUBLIC_URL is https.
HSTS_VALUE = "max-age=31536000"


class NoSniffMiddleware:
    """Add ``X-Content-Type-Options: nosniff`` to every HTTP response that lacks it, so no
    browser guesses a script or page out of JSON, text or a download; with ``hsts`` (the public
    URL is https) add ``Strict-Transport-Security`` too, so a browser that has been here once
    never makes a plain-http first request that an attacker on the network could answer."""

    def __init__(self, app: ASGIApp, hsts: bool = False):
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {k.lower() for k, _ in headers}
                if b"x-content-type-options" not in names:
                    headers.append((b"x-content-type-options", b"nosniff"))
                if self.hsts and b"strict-transport-security" not in names:
                    headers.append((b"strict-transport-security", HSTS_VALUE.encode()))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)
