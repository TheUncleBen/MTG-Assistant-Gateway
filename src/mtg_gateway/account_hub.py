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

DRAFTS_CLEARED = "Unsent drafts, scan drafts and other unsaved work kept on this device are cleared too."

DETAILS = "/account/details"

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
        return f"<button type='button' class='yrow' data-native='{native}'>{inner}</button>"
    return f"<a class='yrow' href='{href}'>{inner}<span class='ch'>{icon('chev')}</span></a>"


def _choices(action: str, name: str, csrf: str, options: tuple[tuple[str, str], ...], now: str) -> str:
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
                _row("Lists", "list", "/collection/lists", value="Binder"),
                _row("My activity", "activity", "/activity"),
            ],
        ),
        (1, "Look", look),
        (
            2,
            "Assistants and apps",
            [
                _row("Assistants", "proposals", "/account/assistants?from=account"),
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
                    _row("Check for app updates", "download", value=app_version(), native="checkForUpdates"),
                ],
            )
        )
    return out


def back_head(back_href: str, back_text: str, title: str) -> str:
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
.ui-head + .yhub,.ui-head + .acc,.ui-head + .notice{margin-top:.75rem}
.yhub{max-width:44rem;margin:0 auto}
.yhub .yme{display:flex;align-items:center;gap:1rem;padding:.9rem 1rem;margin:0 0 1.25rem;
  border-radius:var(--radius-lg);
  background:var(--group-bg);border:1px solid var(--border-soft);color:var(--text);text-decoration:none}
.yhub .yme img.av{width:56px;height:56px;border-radius:50%;object-fit:cover;flex:none}
.yhub .yme{flex-wrap:wrap}
.yhub .yme .who{display:flex;flex-direction:column;gap:.2rem;min-width:0;flex:1 1 12em}
.yhub .yme b{font-size:1.15rem;overflow-wrap:break-word}
.yhub .yme .sub{color:var(--text-muted);font-size:.9rem;overflow-wrap:break-word}
.ycols{display:grid;grid-template-columns:minmax(0,1fr);gap:0;align-items:start}
.ycol{display:flex;flex-direction:column;min-width:0}
.ygrp{margin:0 0 1.25rem}
.ygrp:not(:has(.yrow:not([hidden]), .ui-empty)){display:none}
.ygrp .rows{background:var(--group-bg);border:1px solid var(--border-soft);border-radius:var(--radius-lg);
  overflow:hidden}
.ygrp .yrow{display:flex;align-items:center;gap:.8rem;width:100%;min-height:max(50px,var(--ctl));margin:0;
  padding:0 1rem;
  border:0;border-radius:0;background:transparent;color:var(--text);text-decoration:none;font:inherit;
  font-weight:400;text-align:left;cursor:pointer;justify-content:flex-start}
.ygrp .rows > * + *{border-top:1px solid var(--border-soft)}
.ygrp .yrow > svg.i,.ygrp summary > svg.i{width:max(20px,1.4em);height:max(20px,1.4em);flex:none;
  color:var(--orange-text)}
.ygrp .yrow .lbl{flex:1 1 auto;overflow-wrap:break-word}
.ygrp .yrow .val{flex:0 1 auto;min-width:0;text-align:right;color:var(--text-muted);
  font-size:.92rem;overflow-wrap:break-word}
.ygrp .yrow .ch{flex:none;margin-left:auto}
.ygrp .ch svg.i{width:max(16px,1.1em);height:max(16px,1.1em);color:var(--text-muted)}
.ygrp div.yrow{cursor:default}
.ygrp .yrow[hidden]{display:none}
.ygrp details.yrow{display:block;padding:0;min-height:0}
.ygrp details.yrow > summary{display:flex;align-items:center;gap:.8rem;min-height:max(50px,var(--ctl));
  padding:0 1rem;
  list-style:none;cursor:pointer}
.ygrp details.yrow > summary::-webkit-details-marker{display:none}
.ygrp a.yrow .ch svg.i{transform:rotate(-90deg)}
.ygrp details.yrow[open] > summary .ch svg.i{transform:rotate(180deg)}
.ygrp .yfold form{display:flex;flex-direction:column;margin:0;padding:0 0 .4rem 2.8rem}
.ygrp .yfold button{display:flex;align-items:center;gap:.6rem;min-height:var(--ctl);margin:0;
  padding:0 1rem 0 0;
  border:0;background:transparent;color:var(--text);font:inherit;justify-content:flex-start;text-align:left}
.ygrp .yfold button svg.i,.ygrp .yfold button .i{width:max(18px, 1.2857em);height:max(18px, 1.2857em);
  flex:none;
  color:var(--orange-text)}
.ygrp .yfold button.on{font-weight:700}
.ygrp .rows{container-type:inline-size}
@container (max-width:28em){
  .ygrp .rows > .yrow:not(details),.ygrp .rows > details.yrow > summary{
    display:grid;
    grid-template-columns:auto minmax(0,1fr) auto auto;column-gap:0;row-gap:.1rem;align-items:center;
    padding:.45rem .4rem .45rem .5rem}
  .ygrp .rows > .yrow > svg.i,.ygrp .rows > details.yrow > summary > svg.i,
  .ygrp .rows > .yrow > .alogo,.ygrp .rows > .yrow > .radio{grid-column:1;grid-row:1 / span 2;
    margin-right:.45rem}
  .ygrp .rows .yrow .lbl{grid-column:2;grid-row:1}
  .ygrp .rows .yrow:not(details):not(:has(> .val:not(:empty))) .lbl,
  .ygrp .rows details.yrow > summary:not(:has(> .val:not(:empty))) .lbl{grid-row:1 / span 2}
  .ygrp .rows .yrow .val{grid-column:2;grid-row:2;justify-self:start;
    text-align:left;margin:0;max-width:100%;white-space:normal}
  .ygrp .rows .yrow.app:not(.fits) .val{max-width:100%}
  .ygrp .rows .yrow.fits .lbl{grid-row:1 / span 2}
  .ygrp .rows .yrow.fits .val{grid-column:3;grid-row:1 / span 2;justify-self:end;text-align:right;
    margin-left:.45rem;white-space:nowrap}
  .ygrp .rows .yrow.fits:not(.app) .val{max-width:none}
  .ygrp .rows .yrow .ch,.ygrp .rows .yrow > details.dd{grid-column:4;grid-row:1 / span 2;
    margin-left:.45rem}
  .ygrp .rows .yrow .ch{margin-right:-.2rem}
  .ygrp .rows .ch svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em)}
  .ygrp .rows .yrow > .lbl:has(> svg.i:first-child){gap:.45rem}
  .ygrp .rows .yrow > .lbl > svg.i:first-child{width:max(20px,1.4em);height:max(20px,1.4em)}
}
@container (max-width:11.2em) and (min-width:155px){
  .ygrp .rows > .yrow:not(details) .lbl.lbl.lbl.lbl,.ygrp .rows > details.yrow > summary .lbl.lbl.lbl.lbl{
    grid-column:1 / -1;grid-row:3}
  .ygrp .rows > .yrow:not(.fits) .val.val{grid-column:1 / -1;grid-row:4}
  .ygrp .rows > .yrow.fits .val.val{grid-column:2 / 4;white-space:normal}
}
@container (max-width:11em) and (max-width:154.9px){
  .ygrp .rows > .yrow:not(details) > svg.i,.ygrp .rows > details.yrow > summary > svg.i,
  .ygrp .rows > a.yrow > .ch{display:none}
  .ygrp .rows > .yrow:not(details),.ygrp .rows > details.yrow > summary{padding-inline:6px}
}
@media (hover:hover) and (pointer:fine){
  .ygrp .yrow{min-height:var(--ctl)} .ygrp details.yrow > summary{min-height:var(--ctl)}
  .ygrp a.yrow:hover,.ygrp button.yrow:hover,.ygrp details.yrow > summary:hover,
  .ygrp .yfold button:hover{background:var(--surface-2)} }
.ysignout{display:flex;flex-direction:column;align-items:stretch;gap:.5rem;margin:.5rem 0 1rem}
.ysignout > p{margin:0 .9rem;max-width:100%}
.ysignout .btn{display:flex;width:100%;margin:0}
"""
