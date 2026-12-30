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
.ygrp .yrow.full-mark svg.i{transform:scale(1.25)}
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
.ysignout{display:flex;flex-direction:column;align-items:stretch;gap:.5rem;margin:.5rem 0 1rem}
.ysignout > p{margin:0 .9rem;max-width:100%}
.ysignout .btn{display:flex;width:100%;margin:0}
"""
