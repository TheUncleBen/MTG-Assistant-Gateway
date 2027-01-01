from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Any

from . import ui
from .mana import pip_html
from .theme import card_size_control, esc, icon

COLORS = ("W", "U", "B", "R", "G", "C")
COLOR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green", "C": "Colorless"}
DIRECTIONS = (("auto", "Automatic"), ("asc", "Ascending"), ("desc", "Descending"))
DECK_COLOUR_MODES = (("incl", "Including these"), ("exact", "Exactly these"), ("atmost", "At most these"))
Option = tuple[str, str]
SHOW_BUTTON = re.compile(r"(<button [^>]*sp-show[^>]*>)([^<]+)</button>")
AUTO_DOWN = frozenset({"released", "rarity", "usd", "eur", "tix", "updated", "created"})


def colour_match(colors: dict[str, Any] | None, chosen: str, mode: str) -> bool:
    deck = {k for k, v in (colors or {}).items() if k in "WUBRG" and v}
    want = {c for c in chosen.upper() if c in "WUBRG"}
    if mode == "exact":
        return deck == want
    if mode == "atmost":
        return deck <= want
    if not want and "C" in chosen.upper():
        return not deck
    return want <= deck


def options_html(options: Iterable[Option], chosen: str) -> str:
    return "".join(
        f"<option value='{esc(v)}'{' selected' if v == chosen else ''}>{esc(t)}</option>" for v, t in options
    )


def name_row(
    *,
    label: str,
    name: str,
    value: str,
    placeholder: str,
    input_id: str,
    search_label: str,
    cross_html: str = "",
    under_html: str = "",
    attrs: str = "",
    filters_button: bool = True,
    fold: bool | None = None,
    filters_word: str = "Filters",
) -> str:
    expanded = "true" if fold else "false"
    fic = icon("eye" if filters_word == "View" else "filter")
    fbtn = (
        f"<button type='button' class='btn sp-open fbtn{' fold' if fold is not None else ''}' "
        f"aria-controls='sp-filters' aria-expanded='{expanded}'>"
        f"{fic} {esc(filters_word)} <span class='n'></span></button>"
        if filters_button
        else ""
    )
    return (
        f"<div class='srow'><div class='sp-name'><label for='{esc(input_id)}'>{esc(label)}</label>"
        + ui.search_field(
            name,
            value=value,
            placeholder=placeholder,
            input_id=input_id,
            submit_label=search_label,
            attrs=f" autocomplete='off' enterkeyhint='search'{attrs}",
            cls="search",
        )
        + f"<div class='under'><div class='uh'>{under_html}</div>{cross_html}</div></div>{fbtn}</div>"
    )


def cross_link(text: str, href: str, icon_name: str) -> str:
    return f"<a class='btn btn-plain xlink' href='{esc(href)}'>{icon(icon_name)} {esc(text)}</a>"


def open_hint_html(deck_id: str, href: str) -> str:
    return (
        f"<div class='openhint'><span>Archidekt deck {esc(deck_id)}</span>"
        f"<a class='btn btn-primary' href='{esc(href)}'>{icon('external')} Open this deck</a></div>"
    )


def filter_grid(groups: Iterable[str]) -> str:
    return f"<div class='fgrid'>{''.join(groups)}</div>"


def group(label: str, control_html: str, *, cls: str = "", for_id: str = "", hint: str = "") -> str:
    extra = f" {esc(cls)}" if cls else ""
    tip = f" <span class='hint'>{esc(hint)}</span>" if hint else ""
    lab = (
        f"<label class='l' for='{esc(for_id)}'>{esc(label)}{tip}</label>"
        if for_id
        else f"<span class='l'>{esc(label)}{tip}</span>"
    )
    return f"<div class='fg{extra}'>{lab}{control_html}</div>"


def colour_toggle(name: str, value: str, checked: bool) -> str:
    return (
        f"<label class='tog'><input type='checkbox' name='{esc(name)}' value='{esc(value)}'"
        f"{' checked' if checked else ''}>{pip_html(value)}<span>{esc(COLOR_NAMES[value])}</span></label>"
    )


def colours_group(
    *,
    label: str,
    name: str,
    chosen: Sequence[str],
    mode_name: str,
    mode_options: Iterable[Option],
    mode_value: str,
    hint: str = "",
) -> str:
    pills = "".join(colour_toggle(name, c, c in chosen) for c in COLORS)
    tip = f" <span class='hint'>{esc(hint)}</span>" if hint else ""
    return (
        f"<fieldset class='fg colors'><legend class='l'>{esc(label)}{tip}</legend><div class='in'>"
        f"<div class='pills ui-chips'>{pills}</div>"
        f"<span class='slot'><select name='{esc(mode_name)}' aria-label='How the {esc(label.lower())} match'>"
        f"{options_html(mode_options, mode_value)}</select></span></div></fieldset>"
    )


def pick_group(
    *, label: str, name: str, options: Iterable[Option], chosen: Sequence[str], none_text: str
) -> str:
    opts = list(options)
    picked = [t for v, t in opts if v in chosen]
    boxes = "".join(
        f"<label><input type='checkbox' name='{esc(name)}' value='{esc(v)}'"
        f"{' checked' if v in chosen else ''}><span>{esc(t)}</span></label>"
        for v, t in opts
    )
    return (
        f"<div class='fg'><span class='l' id='pl-{esc(name)}'>{esc(label)}</span>"
        f"<details class='pickm' data-none='{esc(none_text)}'>"
        f"<summary class='pickm-btn' aria-labelledby='pl-{esc(name)} pv-{esc(name)}'>"
        f"<span class='v' id='pv-{esc(name)}'>{esc(', '.join(picked) if picked else none_text)}</span>"
        f"</summary><div class='pickm-pop' role='group' aria-labelledby='pl-{esc(name)}'>"
        f"{boxes}</div></details></div>"
    )


def select_group(
    *, label: str, name: str, options: Iterable[Option], value: str, input_id: str, cls: str = ""
) -> str:
    sel = f"<select id='{esc(input_id)}' name='{esc(name)}'>{options_html(options, value)}</select>"
    return group(label, sel, for_id=input_id, cls=cls)


def text_group(
    *, label: str, name: str, value: str, input_id: str, placeholder: str = "", attrs: str = "", cls: str = ""
) -> str:
    box = (
        f"<input id='{esc(input_id)}' type='text' name='{esc(name)}' value='{esc(value)}' "
        f"{ui.hint_attrs(placeholder)} autocomplete='off'{attrs}>"
    )
    return group(label, box, for_id=input_id, cls=cls)


def filters_sheet(
    inner_html: str,
    *,
    show_html: str,
    clear_html: str,
    size: bool = True,
    folded: bool | None = None,
    pref: str = "",
    title: str = "Filters",
) -> str:
    size_html = (
        "<div class='sheet-size'>"
        + card_size_control().replace("class='field cardsize'", "class='cardsize'")
        + "</div>"
        if size
        else ""
    )
    cls = (" folded" if folded else "") + ("" if inner_html else " lite")
    data = f" data-pref='{esc(pref)}'" if pref else ""
    noscript = (
        "<noscript><style>.spanel .sp-filters,.spanel .sp-filters.folded{display:contents;position:static;"
        "overflow:visible}"
        ".spanel .fbtn.sp-open,.spanel .sp-sheet-head,.spanel .sp-sheet-foot{display:none}</style></noscript>"
    )
    show_html = SHOW_BUTTON.sub(
        lambda m: f"{m.group(1)}{icon('eye')}<span>{m.group(2)}</span></button>", show_html
    )
    return (
        f"<div id='sp-filters' class='sp-filters{cls}'{data} aria-labelledby='sp-filters-title'>"
        f"<div class='sp-sheet-head'><h2 id='sp-filters-title'>{esc(title)}</h2>"
        f"<button type='button' class='close' aria-label='Close {esc(title.lower())}'>{icon('x')}</button>"
        "</div>"
        f"{inner_html}{size_html}<div class='sp-sheet-foot'>{clear_html}{show_html}</div></div>{noscript}"
    )


def sort_group(
    *,
    order_name: str,
    orders: Iterable[Option],
    order: str,
    order_id: str,
    dir_name: str = "",
    dirs: Iterable[Option] = DIRECTIONS,
    direction: str = "auto",
) -> str:
    orders = list(orders)
    down = " ".join(v for v, _ in orders if v.startswith("-") or v in AUTO_DOWN)
    out = (
        f"<span class='g sort'><label class='lbl' for='{esc(order_id)}'>Sort by</label>"
        f"<span class='sortw'><select class='sortf' id='{esc(order_id)}' name='{esc(order_name)}' "
        f"data-down='{esc(down)}'>"
        f"{options_html(orders, order)}</select></span>"
    )
    if dir_name:
        out += (
            f"<span class='dirw'><select class='dir' name='{esc(dir_name)}' aria-label='Direction'>"
            f"{options_html(dirs, direction)}</select></span>"
        )
    return out + "</span>"


def view_group(view: str, *, name: str = "view") -> str:
    return (
        "<span class='segc view' role='radiogroup' aria-label='View'>"
        + "".join(
            f"<label title='{label}'><input type='radio' name='{esc(name)}' value='{v}'"
            f"{' checked' if v == view else ''}>{icon(v)}<span class='tx'>{label}</span></label>"
            for v, label in (("grid", "Grid"), ("list", "List"))
        )
        + "</span>"
    )


def results_bar(
    *, count_html: str, sort_html: str, view_html: str, clear_html: str, more_html: str = "", cls: str = ""
) -> str:
    extra = f" {esc(cls)}" if cls else ""
    size = card_size_control().replace("class='field cardsize'", "class='g size cardsize'")
    return (
        f"<div class='rbar{extra}'>{more_html}{count_html}<span class='brka'></span>{sort_html}"
        f"<span class='brk'></span>{view_html}{size}{clear_html}</div>"
    )


def count_html(text: str, *, count_id: str) -> str:
    return f"<h2 class='cnt' id='{esc(count_id)}' aria-live='polite'>{esc(text)}</h2>"
