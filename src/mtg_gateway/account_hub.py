"""The Account page your picture opens (the owner, 2026-10-25): a settings list in groups, as a phone's
Settings app draws it, balanced into two columns on a wide screen. Each row opens a page, or (Theme,
Layout) folds open its choices in place. The account's own cards (approval mode, Archidekt, apps,
notifications, your data) are one row in, under Account details (/account/details)."""

from __future__ import annotations

import html
from typing import Any

from . import card_models, modes, ui
from .theme import (
    app_version,
    current_layout,
    current_path,
    current_theme,
    display_name,
    icon,
    in_app,
    offer_android,
)

# what a sign-out clears on the device (Clear-Site-Data "storage", pages.logout_post): said on
# the sign-out page and under this page's Sign out alike (audit F-14)
DRAFTS_CLEARED = "Unsent drafts, scan drafts and other unsaved work kept on this device are cleared too."

DETAILS = "/account/details"

# What a row is: (label, icon, href or "" for a fold, the value shown at its end, the fold's body,
# the app method a button row calls, and for a line the app fills in: (its answer, the words) pairs).
Row = tuple[str, str, str, str, str, str, tuple[tuple[str, str], ...]]


def _row(
    label: str,
    ic: str,
    href: str = "",
    value: str = "",
    fold: str = "",
    native: str = "",
    states: tuple[tuple[str, str], ...] = (),
) -> Row:
    return (label, ic, href, value, fold, native, states)


def _row_html(r: Row) -> str:
    label, ic, href, value, fold, native, states = r
    val = ui.row_value(value)
    inner = f"{icon(ic)}<span class='lbl'>{html.escape(label)}</span>{val}"
    if states:
        # a line the app's ``native`` method words (feedback.js): hidden until the app answers, so
        # an app without that method shows no empty row
        vals = "".join(
            f"<span class='val' data-native-show='{k}'>{html.escape(words)}</span>" for k, words in states
        )
        return f"<div class='yrow' data-native-state='{native}' data-native-row hidden>{inner}{vals}</div>"
    if fold:
        return (
            f"<details class='yrow'><summary>{inner}<span class='ch'>{icon('chev')}</span></summary>"
            f"<div class='yfold'>{fold}</div></details>"
        )
    if native:
        # the app's own actions (feedback.js calls window.MtgNative; hidden in an app without it)
        return f"<button type='button' class='yrow' data-native='{native}'>{inner}</button>"
    return f"<a class='yrow' href='{href}'>{inner}<span class='ch'>{icon('chev')}</span></a>"


def _choices(action: str, name: str, csrf: str, options: tuple[tuple[str, str], ...], now: str) -> str:
    """Theme's or Layout's choices: one button each, the current one ticked."""
    buttons = "".join(
        f"<button name='{name}' value='{v}' aria-pressed='{'true' if v == now else 'false'}'"
        f"{' class=on' if v == now else ''}>"
        f"{icon('check') if v == now else '<span class=i></span>'}{html.escape(label)}</button>"
        for v, label in options
    )
    return (
        f"<form method='post' action='{action}'>"
        f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
        f"<input type='hidden' name='next' value='{html.escape(current_path())}'>{buttons}</form>"
    )


THEMES = (("light", "Light"), ("dark", "Dark"), ("system", "System"))
LAYOUTS = (("auto", "Fit the screen"), ("desktop", "Desktop layout"))


def groups(csrf: str, *, admin: bool, app: bool) -> list[tuple[int, str, list[Row]]]:
    """The groups in their order (their place, title, rows): the website shows Android app and no
    This app; the app the other way round. Admin only for admins."""
    theme, layout = current_theme(), current_layout()
    look = [
        _row(
            "Theme",
            "moon" if theme == "dark" else "sun",
            value=dict(THEMES)[theme],
            fold=_choices("/theme", "theme", csrf, THEMES, theme),
        ),
        _row(
            "Layout",
            "grid",
            value=dict(LAYOUTS)[layout],
            fold=_choices("/layout", "layout", csrf, LAYOUTS, layout),
        ),
    ]
    out = [
        (
            0,
            "Your account",
            [
                _row("Account details", "account", DETAILS),
                # the lists live in Binder (mockup screen 8); the row is the way there from here
                _row("Lists", "list", "/collection/lists", value="Binder"),
                _row("My activity", "activity", "/activity"),
            ],
        ),
        (1, "Look", look),
        (
            2,
            "Assistants and apps",
            [
                # each assistant's own approval mode, three taps from any page (0.7.46 re-audit
                # QG-14): avatar › Assistants › the assistant
                _row("Assistants", "proposals", "/account/assistants?from=account"),
                # the notes your assistant writes so the solo test plays a card it can't read; on
                # this page since the owner's 2026-11-23 ask (they were on the rail and in More)
                *([_row("Card models", "layers", "/history/models")] if card_models.SWITCHED_ON else []),
                _row("Guide", "guide", "/guide"),
                _row("Assistant skill", "report", "/install?for=skill"),
                *([_row("Android app", "download", "/install?for=android")] if offer_android() else []),
                *([_row("Admin", "shield", "/admin")] if admin else []),
            ],
        ),
    ]
    if app:
        out.append(
            (
                3,
                "This app",
                [
                    _row("Scan cards", "camera", native="openCamera"),
                    _row("Reload", "refresh", native="reload"),
                    _row("Open a copied link", "link", native="openCopiedLink"),
                    _row("Change gateway", "swap", native="changeGateway"),
                    # No Sign-in line (the owner, 2026-11-23): whoever sees this page is signed in,
                    # and a line that only said how the browser sign-in comes back did nothing.
                    # The app's signInReturn method stays for older pages; nothing calls it.
                    # the installed version, from the app's user agent
                    _row("Check for app updates", "download", value=app_version(), native="checkForUpdates"),
                ],
            )
        )
    return out


def back_head(back_href: str, back_text: str, title: str) -> str:
    """The head of a page one level in (Account details, Assistants, a section's page): the way
    back a level (ui.back_link, the one look every page uses), then the page title in the shared
    page head (ui.page_head's .ui-head). ``title`` is plain text. Render with heading=False."""
    return ui.back_link(back_text, back_href) + ui.page_head(title)


def _group_html(g: tuple[int, str, list[Row]]) -> str:
    return (
        f"<section class='ygrp'><h2 class='ui-group'>{html.escape(g[1])}</h2>"
        f"<div class='rows'>{''.join(_row_html(r) for r in g[2])}</div></section>"
    )


def hub_html(state: Any, sub: str, csrf: str, *, admin: bool) -> str:
    user = state.db.get_user(sub) or {}
    info = state.decks.status(sub)
    linked = (
        f"Archidekt: {html.escape(info.get('archidekt_username') or 'linked')}"
        if info.get("linked")
        else "Archidekt not linked"
    )
    mode = html.escape(modes.MODE_LABELS.get(state.decks.mode_of(sub), ""))
    app = in_app()
    sub_line = ui.facts([linked, f"Default approval: {mode}" if mode else ""], html=True)
    # one centred column of grouped lists on every screen, as iOS Settings draws them: two columns
    # side by side left a hole under the shorter one on a desktop (the owner, 0.7.46 checklist)
    gs = sorted(groups(csrf, admin=admin, app=app))
    return (
        ui.page_head("Account") + "<div class='yhub'>"
        "<div class='yme'><img class='av' src='/account/avatar' alt='' width='56' height='56'>"
        f"<span class='who'><b>{html.escape(display_name(user) or 'You')}</b>"
        f"<span class='sub'>{sub_line}</span></span></div>"
        "<div class='ycols'><div class='ycol'>"
        + "".join(_group_html(g) for g in gs)
        + "</div></div>"
        + "<form class='ysignout' method='post' action='/logout'>"
        f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
        "<button type='submit' class='btn' data-busy-text='Signing out…'>"
        f"{icon('x')}<span>Sign out</span></button>"
        f"<p class='muted small'>{html.escape(DRAFTS_CLEARED)}</p>"
        "</form></div>"
    )


HUB_CSS = """
/* the title has no purpose line under it on these pages: the list starts a line lower */
.ui-head + .yhub,.ui-head + .acc,.ui-head + .notice{margin-top:.75rem}
.yhub{max-width:44rem;margin:0 auto}
.yhub .yme{display:flex;align-items:center;gap:1rem;padding:.9rem 1rem;margin:0 0 1.25rem;
  border-radius:var(--radius-lg);
  background:var(--group-bg);border:1px solid var(--border-soft);color:var(--text);text-decoration:none}
.yhub .yme img.av{width:56px;height:56px;border-radius:50%;object-fit:cover;flex:none}
/* the words go under the picture when they have less than 12em beside it (200% text on a phone) */
.yhub .yme{flex-wrap:wrap}
.yhub .yme .who{display:flex;flex-direction:column;gap:.2rem;min-width:0;flex:1 1 12em}
.yhub .yme b{font-size:1.15rem;overflow-wrap:break-word}
.yhub .yme .sub{color:var(--text-muted);font-size:.9rem;overflow-wrap:break-word}
.ycols{display:grid;grid-template-columns:minmax(0,1fr);gap:0;align-items:start}
.ycol{display:flex;flex-direction:column;min-width:0}
.ygrp{margin:0 0 1.25rem}
/* a group with no row left (This app in an app without the bridge, or an older one) shows no
   heading over nothing (audit D16); feedback.js hides the rows an app can't answer */
/* ... but a group standing in for its empty list (ui.empty: Assistants' "Connected" with none yet,
   C10 of the 0.7.48 round 2) shows: the empty state is its content */
.ygrp:not(:has(.yrow:not([hidden]), .ui-empty)){display:none}
/* the group's label is the shared h2.ui-group (docs/UI-STANDARD.md); the rows are the inset
   grouped list: --group-bg, --radius-lg, a divider between rows */
.ygrp .rows{background:var(--group-bg);border:1px solid var(--border-soft);border-radius:var(--radius-lg);
  overflow:hidden}
/* a row grows with the text as the control height does (loop pass 4, A36: 50 px rows at 200% on
   an open Fold beside 70 px on a laptop) */
.ygrp .yrow{display:flex;align-items:center;gap:.8rem;width:100%;min-height:max(50px,var(--ctl));margin:0;
  padding:0 1rem;
  border:0;border-radius:0;background:transparent;color:var(--text);text-decoration:none;font:inherit;
  font-weight:400;text-align:left;cursor:pointer;justify-content:flex-start}
.ygrp .rows > * + *{border-top:1px solid var(--border-soft)}
/* a row's icon and chevron grow with its words (200% text) */
.ygrp .yrow > svg.i,.ygrp summary > svg.i{width:max(20px,1.4em);height:max(20px,1.4em);flex:none;
  color:var(--orange-text)}
/* One list row on every page (Account, Account details, Assistants, Binder, Lists; C17 of the
   0.7.48 round 2, HIG and M3 list rows): the label takes the room and wraps between its words;
   the trailing value keeps to one line, ending in "…" only where the row has no more room (its
   whole text in its title); the chevron stays at the row's end. When even that does not fit
   (large text, a narrow phone) the row stacks the label over the value (the container rule below) */
.ygrp .yrow .lbl{flex:1 1 auto;overflow-wrap:break-word}  /* never narrower than its longest word */
.ygrp .yrow .val{flex:0 1 auto;min-width:0;text-align:right;color:var(--text-muted);
  font-size:.92rem;overflow-wrap:break-word}  /* whole, wrapped (owner's pass-4 answer Q3) */
.ygrp .yrow .ch{flex:none;margin-left:auto}
.ygrp .ch svg.i{width:max(16px,1.1em);height:max(16px,1.1em);color:var(--text-muted)}
.ygrp div.yrow{cursor:default}
.ygrp .yrow[hidden]{display:none}
.ygrp details.yrow{display:block;padding:0;min-height:0}
.ygrp details.yrow > summary{display:flex;align-items:center;gap:.8rem;min-height:max(50px,var(--ctl));
  padding:0 1rem;
  list-style:none;cursor:pointer}
.ygrp details.yrow > summary::-webkit-details-marker{display:none}
.ygrp a.yrow .ch svg.i{transform:rotate(-90deg)}  /* opens a page: points on */
.ygrp details.yrow[open] > summary .ch svg.i{transform:rotate(180deg)}  /* folds open in place */
.ygrp .yfold form{display:flex;flex-direction:column;margin:0;padding:0 0 .4rem 2.8rem}
.ygrp .yfold button{display:flex;align-items:center;gap:.6rem;min-height:var(--ctl);margin:0;
  padding:0 1rem 0 0;
  border:0;background:transparent;color:var(--text);font:inherit;justify-content:flex-start;text-align:left}
.ygrp .yfold button svg.i,.ygrp .yfold button .i{width:max(18px, 1.2857em);height:max(18px, 1.2857em);
  flex:none;
  color:var(--orange-text)}
.ygrp .yfold button.on{font-weight:700}
/* large text on a narrow phone (the group under about 20 em of its own text: 200% at 375 px): a
   row is a grid of its icon, its words and its chevron, the value on a line under the label, so
   the icon never sits above the label and the chevron never drops to the left (independent
   review 2, L11; the Assistants and Binder › Lists rows the same) */
.ygrp .rows{container-type:inline-size}
/* (26em: a 360 px phone's rows stack, so a long value shows whole under its label instead of ending
   in "…" beside a label wrapped onto two lines; C9 and C17 of the 0.7.48 round 2. 28em since loop
   pass 1: the open Fold at 200% beside the rail left 26.6em, where "Ask me every time" ended in
   "…") */
/* Every row of a group takes the same grid here, with or without a value, so icons, labels and
   chevrons line up (loop pass 2, Q3: a row kept side by side was drawn in the wide layout, its icon
   larger and set in, its label 17 px further right). A value that fits on one line beside its
   one-line label trails it (.fits); static/topbar.js decides that for the whole group, so one
   list never mixes the two, and a count always trails. The columns: icon, label, trailing value,
   chevron; spacing is each piece's own margin, so a row with no value or no icon keeps its label
   and its chevron where its neighbours have theirs */
@container (max-width:28em){
  .ygrp .rows > .yrow:not(details),.ygrp .rows > details.yrow > summary{
    display:grid;
    grid-template-columns:auto minmax(0,1fr) auto auto;column-gap:0;row-gap:.1rem;align-items:center;
    padding:.45rem .4rem .45rem .5rem}  /* the words get the room the 1 rem sides took */
  .ygrp .rows > .yrow > svg.i,.ygrp .rows > details.yrow > summary > svg.i,
  .ygrp .rows > .yrow > .alogo,.ygrp .rows > .yrow > .radio{grid-column:1;grid-row:1 / span 2;
    margin-right:.45rem}
  .ygrp .rows .yrow .lbl{grid-column:2;grid-row:1}
  /* a row with no value under its label: the label is centred on the icon and the chevron, not
     in the first of two rows with the second empty (loop pass 4, settled item 41: Search's
     browse rows, the words ~3 px above the middle) */
  .ygrp .rows .yrow:not(details):not(:has(> .val:not(:empty))) .lbl,
  .ygrp .rows details.yrow > summary:not(:has(> .val:not(:empty))) .lbl{grid-row:1 / span 2}
  .ygrp .rows .yrow .val{grid-column:2;grid-row:2;justify-self:start;
    text-align:left;margin:0;max-width:none;white-space:normal}
  .ygrp .rows .yrow.fits .val{grid-column:3;grid-row:1 / span 2;justify-self:end;text-align:right;
    margin-left:.45rem;white-space:nowrap}
  .ygrp .rows .yrow .ch,.ygrp .rows .yrow > details.dd{grid-column:4;grid-row:1 / span 2;
    margin-left:.45rem}
  .ygrp .rows .yrow .ch{margin-right:-.2rem}
  /* here the words need the room: the icon grows with them, a little less than their own size
     (at 150% too: loop pass 4, A13), and the chevron keeps its size, so no word of a label is
     broken */
  .ygrp .rows > .yrow > svg.i,.ygrp .rows > details.yrow > summary > svg.i{
    width:max(20px,calc(.75em + 8px));height:max(20px,calc(.75em + 8px))}
  .ygrp .rows .ch svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em)}
  /* a row whose icon is inside its label (a list's row with its own menu: Binder, Lists) draws it
     at the same size and the same distance from the words as its neighbours' */
  .ygrp .rows .yrow > .lbl:has(> svg.i:first-child){gap:.45rem}
  .ygrp .rows .yrow > .lbl > svg.i:first-child{width:max(20px,calc(.75em + 8px));
    height:max(20px,calc(.75em + 8px))}
}
/* narrower still (a 320 px phone at 200% text) the row leaves its icon and its chevron out (the
   whole row is still the link) and keeps its sides to 6 px, so a label's long word
   ("Preconstructed", "notifications") keeps the room and is never broken. 11em since loop pass 2,
   Q3: at 12em a 360 px phone at 200% (11.8em) lost them too, and "the chevron stays at the row's
   end" (UI-STD Settings row) */
@container (max-width:11em){
  .ygrp .rows > .yrow:not(details) > svg.i,.ygrp .rows > details.yrow > summary > svg.i,
  .ygrp .rows > a.yrow > .ch{display:none}
  .ygrp .rows > .yrow:not(details),.ygrp .rows > details.yrow > summary{padding-inline:6px}
}
@media (hover:hover) and (pointer:fine){
  .ygrp .yrow{min-height:var(--ctl)} .ygrp details.yrow > summary{min-height:var(--ctl)}
  .ygrp a.yrow:hover,.ygrp button.yrow:hover,.ygrp details.yrow > summary:hover,
  .ygrp .yfold button:hover{background:var(--surface-2)} }
/* Sign out: a real button at the foot, its icon and words centred together, with the note on what
   it clears on its own line under it (beside the button, the note ran out of a 320 px window) */
.ysignout{display:flex;flex-direction:column;align-items:stretch;gap:.5rem;margin:.5rem 0 1rem}
.ysignout > p{margin:0 .9rem;max-width:100%}
.ysignout .btn{display:flex;width:100%;margin:0}
"""
