from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode

from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import account_hub, binder_library, page_read, prefs, prices, ui, watch_undo
from .decks import DeckError
from .digits import is_digits
from .pages import _csrf, browser_session, csrf_form_ok, login_redirect_here, read_limited, section_href
from .prices import money, set_line
from .saves import Forms, form_number
from .theme import esc, icon, plural, render, stylesheet_link
from .watch_undo import Receipt
from .watch_undo import keep_note as _keep_note
from .watch_undo import read_note as _read_note
from .watchlist_page import (
    ALERT_FIELDS,
    ALERT_WORDS,
    DEFAULT_FIELDS,
    as_number,
    default_form,
    default_typed,
    defaults_saved_words,
    new_list_html,
    number_text,
    or_new_list_html,
    rename_list_html,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

PATH = "/binder"
SETTINGS = "/binder/settings"
TITLE = "Binder"
TAKE_OUT = "-"
MAX_FORM = 600_000
NO_STORE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
SHOW_WORDS = {"all": "All cards", "owned": "Owned", "want": "Want", "alerts": "Price alerts"}
SORT_WORDS = {"price": "Price", "name": "Name", "added": "Recently added", "move": "Biggest move"}
FINISH_WORDS = {"nonfoil": "", "foil": "Foil", "etched": "Etched"}
OK_WORDS = {
    "alerts": "Price alerts set on {n}.",
    "defaults": "{n} now {use} your defaults.",
    "list": "Moved {n} to {l}.",
    "nolist": "Took {n} out of {their}.",
    "inlist": "{n} {are} in {l} already.",
    "outlist": "{n} {are} not in a list.",
    "watch": "{n} added to your watchlist.",
    "unwatch": "Stopped watching {n}.",
    "undone": "Undone.",
    "undone_part": "{said}",
    "watch_part": "{said}",
    "newlist": "List {l} made.",
    "renamed": "List renamed to {l}.",
    "deleted": "List {l} deleted. Its cards stay in your binder and watchlist.",
}


def _count(raw: str | None, word: str = "card") -> str:
    raw = (raw or "").strip()
    return plural(min(int(raw), 10_000_000), word) if is_digits(raw) else ""


class View:
    def __init__(self, qp: Any) -> None:
        self.show = qp.get("show") if qp.get("show") in binder_library.SHOWS else "all"
        raw_list = qp.get("list")
        self.list = prices.clean_list_name(raw_list) if raw_list else None
        self.q = (qp.get("q") or "").strip()[:80]
        self.tag = (qp.get("tag") or "").strip()[:80]
        self.sort = qp.get("sort") if qp.get("sort") in binder_library.SORTS else "price"
        self.desc = qp.get("dir") != "asc"
        self.picked = any(qp.get(k) for k in ("show", "list", "q", "tag"))
        box = qp.get("box") or ""
        self.box = box if box == "newlist" or (box in ("rename", "delete") and self.list) else ""

    def href(self, **change: Any) -> str:
        v = {
            "show": self.show,
            "list": self.list,
            "q": self.q,
            "tag": self.tag,
            "sort": self.sort,
            "dir": "" if self.desc else "asc",
        }
        v.update(change)
        q = {k: x for k, x in v.items() if x not in (None, "")}
        if q.get("show") == "all" and len(q) > 1 and ("list" in q or "q" in q or "tag" in q):
            q.pop("show")
        if q.get("sort") == "price":
            q.pop("sort")
        return PATH + ("?" + urlencode(q) if q else "")

    def title(self) -> str:
        if self.list is not None:
            return self.list
        if self.q:
            return f"“{self.q}”"
        return SHOW_WORDS[self.show]


def _row_label(
    href: str, icon_name: str, label: str, value: str = "", sub: str = "", on: bool = False
) -> str:
    small = f"<small>{esc(sub)}</small>" if sub else ""
    cur = " aria-current='page'" if on else ""
    return (
        f"<a class='yrow{' on' if on else ''}' href='{esc(href)}'{cur}>{icon(icon_name)}"
        f"<span class='lbl'>{esc(label)}{small}</span>"
        + ui.row_value(value)
        + f"<span class='ch'>{icon('chev')}</span></a>"
    )


def _list_row(name: str, href: str, count: int, sub: str, on: bool) -> str:
    items = "".join(
        f"<a href='{esc(PATH + '?' + urlencode({'list': name, 'box': box}))}' data-icon='{ic}'{extra}>"
        f"{icon(ic)}{text}</a>"
        for text, ic, box, extra in (
            ("Rename list…", "edit", "rename", ""),
            ("Delete list…", "trash", "delete", " class='danger'"),
        )
    )
    cur = " aria-current='page'" if on else ""
    return (
        f"<div class='yrow wlrow{' on' if on else ''}' data-name='{esc(name)}'>"
        f"<a class='lbl' href='{esc(href)}'{cur}>{icon('list')}"
        f"<span>{esc(name)}<small>{esc(sub)}</small></span></a><span class='val'>{count:,}</span>"
        "<details class='dd rowmenu bn-dd'><summary class='kebab' "
        f"aria-label='Menu for the list {esc(name)}' title='Menu' aria-haspopup='menu'>"
        f"{icon('more')}</summary>"
        f"<div class='menu'><div class='head'>{esc(name)}</div>{items}</div></details></div>"
    )


def _shown_count(show: str, n: int, unread: bool) -> str:
    return "…" if unread and show in ("all", "owned") else f"{n:,}"


def library_html(
    view: View,
    counts: dict[str, int],
    lists: list[dict[str, Any]],
    per_list: dict[str, dict[str, int]],
    *,
    decks: int,
    defaults: dict[str, float],
    unread: bool = False,
) -> str:
    def on(show: str) -> bool:
        return view.list is None and not view.q and not view.tag and view.show == show

    cards = "".join(
        _row_label(
            view.href(show=s, list=None, q="", tag=""),
            ic,
            SHOW_WORDS[s],
            _shown_count(s, counts[s], unread),
            sub,
            on(s),
        )
        for s, ic, sub in (
            ("all", "layers", ""),
            ("owned", "collection", "Cards in your binder"),
            ("want", "eye", "Cards you watch for a price"),
            ("alerts", "bell", "Past their alert price now"),
        )
    )
    mine = []
    for wl in lists:
        c = per_list.get(wl["name"], {"want": 0, "owned": 0})
        bits = [f"{c['want']:,} want" if c["want"] else "", f"{c['owned']:,} owned" if c["owned"] else ""]
        mine.append(
            _list_row(
                wl["name"],
                view.href(list=wl["name"], show="all", q="", tag=""),
                wl["count"],
                " · ".join(b for b in bits if b) or "Empty",
                view.list == wl["name"],
            )
        )
    mine.append(
        f"<a class='yrow add' href='{PATH}?box=newlist' {ui.box_open_attr('bn-newlist')}>{icon('plus')}"
        "<span class='lbl'>New list…</span></a>"
    )
    words = _defaults_words(defaults)
    more = (
        _row_label("/collection", "collection", "Archidekt collection", "", "Add cards, condition, language")
        + _row_label(
            "/watchlist?show=decks", "decks", "Decks I watch", f"{decks:,}", "Whole-deck value each day"
        )
        + _row_label(SETTINGS, "settings", "Price alert defaults", "", words)
        + _row_label(
            "/collection/lists",
            "folder",
            "Archidekt lists",
            "",
            "Templates, tags, pinned and custom cards",
        )
    )
    return (
        "<div class='yhub bn-lib'>"
        f"<form class='bn-find' method='get' action='{PATH}' role='search'>"
        f"<label class='sr-only' for='bn-q'>Search your binder</label>"
        + ui.search_field(
            "q",
            value=view.q,
            placeholder="Search your binder|Search|",
            input_id="bn-q",
            attrs=" autocomplete='off' enterkeyhint='search'",
        )
        + "</form>"
        f"<section class='ygrp'><h2 class='ui-group'>Cards</h2><div class='rows'>{cards}</div></section>"
        f"<section class='ygrp'><h2 class='ui-group'>Lists</h2><div class='rows'>{''.join(mine)}</div>"
        "</section>"
        f"<section class='ygrp'><h2 class='ui-group'>More</h2><div class='rows'>{more}</div></section>"
        "</div>"
    )


def _defaults_words(d: dict[str, float], of: str = "") -> str:
    parts = []
    if d.get("drop") is not None:
        parts.append(f"{d['drop']:g}% below")
    if d.get("rise") is not None:
        parts.append(f"{d['rise']:g}% above")
    if parts:
        parts[-1] += of
    if d.get("pct") is not None:
        parts.append(f"a day's move over {d['pct']:g}%")
    return "Alerts: " + (" · ".join(parts) if parts else "none")


def _chips(r: dict[str, Any]) -> str:
    out = []
    if r["own"]:
        out.append(ui.label(f"Own {r['own']:,}", "green", "check"))
    elif r.get("own_any"):
        out.append(ui.label(f"Own {r['own_any']:,} (any printing)", "green", "check"))
    if r["watch_id"]:
        if r["past"]:
            out.append(ui.label("Past its alert", "orange", "bell"))
        else:
            out.append(ui.label("Want", "orange", "eye"))
        band = []
        if r["under"] is not None:
            band.append(f"under {money(r['under'], r['currency'])}")
        if r["over"] is not None:
            band.append(f"over {money(r['over'], r['currency'])}")
        pct = (r.get("alerts") or {}).get("pct")
        if pct is not None:
            band.append(f"a day's move over {pct:g}%")
        if band:
            out.append(f"<span class='band'>Alert {esc(' · '.join(band))}</span>")
    if r["list"]:
        out.append(ui.tag(r["list"]))
    for t in r["tags"][:3]:
        out.append(ui.tag(t, icon_name="tag"))
    return "".join(out)


def _price(r: dict[str, Any]) -> str:
    if r["price"] is None:
        return "<span class='pr none'>No price yet</span>"
    ch = r["change_7d_pct"]
    if ch is None or ch == 0:
        move = "<small class='flat'>Same as last week</small>" if ch == 0 else ""
    else:
        cls = "dn" if ch < 0 else "up"
        move = f"<small class='{cls}'>{'−' if ch < 0 else '+'}{abs(ch):g}% this week</small>"
    return f"<span class='pr'><b>{money(r['price'], r['currency'])}</b>{move}</span>"


def row_html(r: dict[str, Any]) -> str:
    printing = " · ".join(
        p
        for p in (
            "Any printing" if r["any_printing"] else set_line(r["set"], r["cn"]),
            FINISH_WORDS.get(r["finish"], ""),
        )
        if p
    )
    data = {
        "key": r["key"],
        "wid": r["watch_id"] or "",
        "own": str(r["own"]),
        "sid": r["scryfall_id"],
        "finish": r["finish"],
        "card": r["name"],
        "set": " ".join(x for x in (r["set"], r["cn"]) if x),
        "cn": r["cn"],
        "img": r["img"] or "",
        "list": r["list"],
        "uses": "1" if r["uses_defaults"] else "",
        "alerts": json.dumps(r["alerts"], separators=(",", ":")) if r["watch_id"] else "",
    }
    if r["price"] is not None and r["currency"] == "usd":
        data["price"] = str(r["price"])
    attrs = " ".join(f"data-{k}='{esc(v)}'" for k, v in data.items())
    rids = esc(json.dumps(r["rids"], separators=(",", ":"))) if r["rids"] else ""
    pic = (
        f"<img class='pic' src='{esc(r['img'])}' alt='' loading='lazy' decoding='async'>"
        if r["img"]
        else "<span class='pic ph' aria-hidden='true'></span>"
    )
    label = esc(r["name"])
    return (
        f"<li class='bn-row' {attrs}{f' data-rids={chr(39)}{rids}{chr(39)}' if rids else ''}>"
        "<label class='chk'><input type='checkbox' autocomplete='off' class='bn-tick' "
        f"aria-label='Select {label}'></label>"
        f"<button type='button' class='bn-open' aria-label='Open {label}'>{pic}"
        f"<span class='nm'>{label}</span><small class='pt'>{esc(printing)}</small>{_price(r)}</button>"
        f"<div class='meta'>{_chips(r)}</div></li>"
    )


def _with(href: str, **q: Any) -> str:
    return (
        href
        + ("&" if "?" in href else "?")
        + urlencode({("from" if k == "start" else k): v for k, v in q.items()})
    )


MAKE_TAG = "Make one under <a href='/lists/btags'>Archidekt lists, Binder tags</a>."
NO_PRINTING = "Archidekt did not say which printing these cards are, so they can't go into a list."


def num_field(name: str, label: str, unit: str, value: str = "", empty: str = "Off") -> str:
    one = (" sign" if len(unit) == 1 else "") + (" lead" if unit == "$" else "")
    return (
        f"<label class='bn-num'><span>{label}</span><span class='ui-unit has-u{one}'>"
        f"<input name='{name}' inputmode='decimal' value='{esc(value)}' placeholder='{empty}' "
        f"aria-describedby='{name}-u'><span class='unit' id='{name}-u'>{unit}</span></span></label>"
    )


def list_menu_html(view: View) -> str:
    if not view.list:
        return ""
    return (
        f"<details class='dd bn-listmenu' data-name='{esc(view.list)}'>"
        "<summary class='btn' aria-haspopup='menu'>"
        f"{icon('more')}<span>List</span></summary><div class='menu'>"
        f"<a href='{esc(view.href(box='rename'))}' {ui.box_open_attr('bn-rename')}>"
        f"{icon('edit')} Rename list…</a>"
        f"<a href='{esc(view.href(box='delete'))}' class='danger' {ui.box_open_attr('bn-delete')}>"
        f"{icon('trash')} "
        "Delete list…</a></div></details>"
    )


def reading_html(view: View, *, failed: bool) -> str:
    if failed:
        return ui.notice(
            "Your binder could not be read from Archidekt just now. "
            + ui.button_link("Try again", _with(view.href(), read=1), icon_name="refresh"),
            "error",
            html=True,
            role="alert",
        )
    return ui.notice(
        "<span class='ui-spin' aria-hidden='true'></span> Your binder is being read. Its cards appear here "
        "by themselves.",
        "info",
        html=True,
        role="status",
        cls="bn-reading",
    )


def main_html(
    view: View,
    rows: list[dict[str, Any]],
    seg: dict[str, int],
    *,
    total_value: float,
    start: int,
    tags: list[str],
    notice: str,
    csrf: str,
    unread: bool = False,
) -> str:
    segs = "".join(
        f"<a href='{esc(view.href(show=s))}'{' aria-current=page' if view.show == s else ''}>"
        f"{word}<span class='cn'>{_shown_count(s, seg[s], unread)}</span></a>"
        for s, word in (("all", "All"), ("owned", "Owned"), ("want", "Want"))
    )
    page = rows[start : start + binder_library.PAGE]
    items = "".join(row_html(r) for r in page)
    left = len(rows) - start - len(page)
    more = (
        f"<p class='bn-more'><a class='btn' href='{esc(_with(view.href(), start=start + len(page)))}' "
        f"data-from='{start + len(page)}'>Load {min(left, binder_library.PAGE):,} more</a></p>"
        if left > 0
        else ""
    )
    sorts = "".join(
        f"<option value='{k}'{' selected' if k == view.sort else ''}>{w}</option>"
        for k, w in SORT_WORDS.items()
    )
    tag_opts = "".join(
        f"<option value='{esc(t)}'{' selected' if t == view.tag else ''}>{esc(t)}</option>" for t in tags
    )
    empty = ""
    not_all = unread and view.show != "want"
    if not rows and not not_all:
        empty = (
            "<div class='bn-empty'><p>Nothing here yet.</p><p class='ui-hint'>"
            + (
                "Add cards to this list from any other view: Select them, then Add to list."
                if view.list
                else "Watch a card from Card search or a deck, or add cards to your binder."
            )
            + "</p></div>"
        )
    hidden = "".join(
        f"<input type='hidden' name='{k}' value='{esc(v)}'>"
        for k, v in (("show", view.show), ("list", view.list or ""), ("tag", view.tag))
        if v and not (k == "show" and v == "all")
    )
    return (
        "<section class='bn-main' aria-labelledby='bn-title'>"
        + (
            f"<div class='bn-head bn-here'><h2>{esc(view.title())}</h2>{list_menu_html(view)}</div>"
            if view.picked
            else f"<div class='bn-head'><h2 id='bn-title'>{esc(view.title())}</h2></div>"
        )
        + notice
        + f"<nav class='hubseg bn-seg' aria-label='Show'>{segs}</nav>"
        f"<form class='bn-tools' method='get' action='{PATH}'>{hidden}"
        f"<span class='f ui-sort'><label class='sr-only' for='bn-sort'>Sort by</label>"
        f"<select id='bn-sort' name='sort' data-autosubmit>{sorts}</select></span>"
        + (
            f"<label class='sr-only' for='bn-tagged'>Archidekt tag</label><select id='bn-tagged' name='tag' "
            f"data-autosubmit><option value=''>Any tag</option>{tag_opts}</select>"
            if tags
            else ""
        )
        + "<noscript><button class='btn' type='submit'>Show</button></noscript>"
        f"<button type='button' class='btn bn-select' aria-pressed='false'>{icon('check')}Select</button>"
        "</form>"
        + ui.selection_bar(
            "0 selected",
            [
                "<button type='button' class='btn'"
                f" data-bulk='alerts'>{icon('bell')}<span>Price alerts</span></button>",
                f"<button type='button' class='btn' data-bulk='list'>{icon('list')}<span>Add to list</span>"
                "</button>",
                f"<button type='button' class='btn' data-bulk='watch'>{icon('eye')}<span>Watch</span>"
                "</button>",
            ],
            label="Selected cards",
            hidden=True,
            cancel_cls="bn-cancel",
            more=[
                f"<button type='button' data-bulk='unwatch'>{icon('eye-off')} Stop watching</button>",
                f"<button type='button' data-bulk='tag'>{icon('tag')} Tag on Archidekt…</button>",
                "<button type='button' class='danger'"
                f" data-bulk='remove'>{icon('trash')} Remove from binder…</button>",
                "<button type='button' data-bulk='all'>Select all in this view</button>",
            ],
        )
        + (
            ""
            if not_all
            else f"<p class='bn-sum'><b>{plural(len(rows), 'card')}</b>"
            + (f"<span>{money(total_value, 'usd')} today</span>" if total_value else "")
            + "</p>"
        )
        + (f"<ul class='bn-rows' aria-label='Cards'>{items}</ul>" if rows else empty)
        + more
        + "</section>"
    )


def _box_form(action: str, inner: str, csrf: str, back: str, *, post_to: str = PATH) -> str:
    return (
        f"<form id='bn-{action}-f' method='post' action='{post_to}' class='bn-form' data-action='{action}'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>{form_number()}"
        f"<input type='hidden' name='action' value='{action}'>"
        f"<input type='hidden' name='back' value='{esc(back)}'>"
        "<input type='hidden' name='keys' value=''>"
        f"{inner}</form>"
    )


def boxes_html(
    view: View, lists: list[dict[str, Any]], defaults: dict[str, float], csrf: str, tags: list[str]
) -> str:
    back = view.href()
    dwords = _defaults_words(defaults, " the price when added")[len("Alerts: ") :]
    list_opts = (
        "<option value=''>Choose a list</option>"
        + "".join(f"<option value='{esc(x['name'])}'>{esc(x['name'])}</option>" for x in lists)
        + f"<option value='{TAKE_OUT}' data-one='Take out of its list'>Take out of their lists</option>"
    )

    alerts = ui.box(
        "bn-alerts",
        "Price alerts",
        _box_form(
            "alerts",
            "<p class='bn-count ui-hint'></p><fieldset class='bn-choice'>"
            "<legend class='sr-only'>Which alerts</legend>"
            "<label><input type='radio' name='mode' value='defaults' checked><span>Use my defaults"
            f"<small>{esc(dwords)}</small></span></label>"
            "<label><input type='radio' name='mode' value='own'>"
            "<span data-one='Set alerts for this card'>Set alerts for these cards</span>"
            "</label>"
            f"</fieldset><div class='bn-own'>{page_read.field(None)}"
            + "".join(num_field(name, label, unit) for _key, name, label, unit in ALERT_FIELDS)
            + "<p class='ui-hint' data-mixed hidden>These cards have different alerts. A field marked "
            "Different stays as each card has it, unless you fill it in.</p></div>"
            "<p class='bn-example ui-hint' aria-live='polite'></p>",
            csrf,
            back,
        ),
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Apply", kind="primary", form="bn-alerts-f"),
        ],
        label="Price alerts for the selected cards",
    )
    move = ui.box(
        "bn-list",
        "Add to list",
        _box_form(
            "list",
            "<p class='bn-count ui-hint'></p>"
            "<div class='field'><label for='bn-list-pick'>List</label><select id='bn-list-pick'"
            f" name='list' required>{list_opts}</select></div>{or_new_list_html('bn-list')}"
            "<p class='ui-hint'>A card is in one list at a time; adding moves it.</p>",
            csrf,
            back,
        ),
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Add to list", kind="primary", form="bn-list-f"),
        ],
    )
    tag_opts = "".join(f"<option value='{esc(t)}'>{esc(t)}</option>" for t in tags)
    tag = ui.box(
        "bn-tag",
        "Tag on Archidekt",
        (
            "<form id='bn-tag-f' method='post' action='/collection' class='bn-form' data-action='tag'>"
            f"<input type='hidden' name='csrf' value='{esc(csrf)}'><input type='hidden' name='action'"
            " value='bulk'>"
            "<input type='hidden' name='do' value='addtag'><input type='hidden' name='next'"
            f" value='{esc(back)}'>"
            "<input type='hidden' name='sel' value=''><p class='bn-count ui-hint'></p>"
            + (
                "<div class='field'><label for='bn-tag-pick'>Tag</label><select id='bn-tag-pick'"
                f" name='tags'>{tag_opts}</select></div>"
                "<p class='ui-hint'>Added to the cards you own;"
                " their other tags stay. Saved to Archidekt.</p>"
                if tags
                else f"<p>You have no binder tags yet. {MAKE_TAG}</p>"
            )
            + "</form>"
        ),
        actions=[ui.box_button("Cancel" if tags else "Close", cancel=True)]
        + ([ui.box_button("Add tag", kind="primary", form="bn-tag-f")] if tags else []),
    )
    remove = ui.box(
        "bn-remove",
        "Remove from binder",
        (
            "<form id='bn-remove-f' method='post' action='/collection' class='bn-form' data-action='remove'>"
            f"<input type='hidden' name='csrf' value='{esc(csrf)}'><input type='hidden' name='action'"
            " value='bulk'>"
            "<input type='hidden' name='do' value='remove'><input type='hidden' name='next'"
            f" value='{esc(back)}'>"
            "<input type='hidden' name='sel' value=''><p class='bn-count'></p>"
            "<p data-one='It is removed from your binder on Archidekt. Undo puts it back.'>"
            "They are removed from your binder on Archidekt. Undo puts them back.</p>"
            "</form>"
        ),
        actions=[
            ui.box_button("Keep them", cancel=True),
            ui.box_button("Remove", kind="danger-solid", form="bn-remove-f"),
        ],
    )
    newlist = ui.box(
        "bn-newlist",
        "New list",
        _box_form(
            "newlist",
            new_list_html("bn-new-name"),
            csrf,
            back,
        ),
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Create list", kind="primary", form="bn-newlist-f"),
        ],
        open=view.box == "newlist",
        close_href=back,
    )
    extra = ""
    if view.list:
        extra = ui.box(
            "bn-rename",
            "Rename list",
            _box_form(
                "rename",
                f"<input type='hidden' name='name' value='{esc(view.list)}'>"
                f"{rename_list_html('bn-rn', view.list)}",
                csrf,
                back,
            ),
            actions=[
                ui.box_button("Cancel", cancel=True),
                ui.box_button("Rename", kind="primary", form="bn-rename-f"),
            ],
            open=view.box == "rename",
            close_href=back,
        ) + ui.box(
            "bn-delete",
            f"Delete “{view.list}”?",
            _box_form(
                "delete",
                f"<input type='hidden' name='name' value='{esc(view.list)}'>"
                f"<p>Its cards stay in your binder and watchlist, in no list.</p>",
                csrf,
                PATH,
            ),
            actions=[
                ui.box_button("Keep it", cancel=True),
                ui.box_button("Delete list", kind="danger-solid", form="bn-delete-f"),
            ],
            open=view.box == "delete",
            close_href=back,
        )
    return alerts + move + tag + remove + newlist + extra


def settings_html(d: dict[str, float], split: tuple[int, int], csrf: str, notice: str) -> str:
    follow, own = split
    shown = {**default_form(d), "floor": f"{d['floor']:.2f}" if d.get("floor") else ""}
    ex = []
    for added in (10.0, 2.0):
        under, over = prices.alert_band(added, d.get("drop"), d.get("rise"), d.get("floor"))
        unders, overs = [x for x in (under, d.get("below")) if x], [x for x in (over, d.get("above")) if x]
        under, over = max(unders, default=None), min(overs, default=None)
        bits = [
            f"under&nbsp;<b>{money(under)}</b>" if under is not None else "",
            f"over&nbsp;<b>{money(over)}</b>" if over is not None else "",
        ]
        said = " or ".join(b for b in bits if b)
        if said or not d.get("pct"):
            ex.append(
                f"A card added at <b>{money(added)}</b>: " + (f"alert {said}." if said else "no alert.")
            )
    return (
        "<div class='yhub bn-set'>"
        + ui.back_link("Binder", PATH)
        + ui.page_head("Price alert defaults")
        + notice
        + f"<form method='post' action='{SETTINGS}'><input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"{form_number()}{page_read.field(default_form(d))}"
        "<section class='ygrp bn-keep'>"
        "<div class='rows bn-fields'>"
        "<p class='ui-hint'>Every card you watch gets these, unless you give it its own.</p>"
        + "".join(
            num_field(name, label, unit, shown[key], "0.00" if key == "floor" else "Off")
            for key, name, label, unit in DEFAULT_FIELDS
        )
        + (f"<p class='bn-example'>{'<br>'.join(ex)}</p>" if ex else "")
        + f"<p class='ui-hint'>{plural(follow, 'card')} {'uses' if follow == 1 else 'use'} these. "
        + (
            f"{plural(own, 'card')} "
            f"{'has its own alerts and keeps' if own == 1 else 'have their own alerts and keep'} them."
            if own
            else ""
        )
        + "</p></div></section>"
        "<section class='ygrp'><h2 class='ui-group'>Alerts</h2><div class='rows'>"
        + _row_label(
            section_href("notifications"),
            "bell",
            "Price alerts on your phone",
            "",
            "Set in Account › Push notifications",
        )
        + "</div></section>"
        "<div class='bn-save'><button class='btn primary' type='submit'>Save</button></div></form></div>"
    )


CSS = """
.bn{display:grid;gap:1.25rem;align-items:start}
.bn .bn-lib{max-width:none;margin:0}
.bn-top{margin-bottom:-.5rem;min-width:0}
.bn-find{display:block;margin:0 0 1rem}
.bn-lib .ygrp .rows{display:grid;grid-template-columns:minmax(0,1fr);grid-auto-rows:minmax(51px,auto)}
.bn-lib .yrow.wlrow{--yrow-end:.25rem;gap:.5rem}
.bn-lib .yrow.wlrow a.lbl{display:flex;align-items:center;gap:.8rem;flex:1 1 auto;min-width:0;
  min-height:var(--ctl);
  color:inherit;text-decoration:none}
@container (max-width:28em){
  .bn-lib .yrow.wlrow > :is(a.lbl,.bn-dd){margin-block:-.45rem}
  .bn-lib .yrow.wlrow > a.lbl > span{padding-block:.45rem} }
.bn-lib .yrow.wlrow a.lbl svg.i{width:max(20px,1.4em);height:max(20px,1.4em);flex:none;
  color:var(--orange-text)}
.bn-lib .yrow.wlrow a.lbl span{min-width:0;overflow-wrap:break-word}
.bn-lib .yrow.wlrow a.lbl:hover span{text-decoration:underline}
.bn-lib .yrow.wlrow .bn-dd .menu{min-width:12rem;right:0;left:auto}
.bn-head{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap}
.bn-head h2{margin:0;margin-right:auto;overflow-wrap:break-word;min-width:0}
.bn-main{display:flex;flex-direction:column;gap:.75rem;min-width:0}
.bn-seg{display:flex;width:100%;max-width:28rem;align-self:center}
.bn-seg a{flex:1 1 0;justify-content:center}
.bn-tools{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:0}
.bn-tools select,.bn-tools .msel-btn{flex:1 1 9rem;width:auto;min-width:0;max-width:16rem}
.bn-tools > .ui-sort{flex:1 1 calc(9rem + 1.65em);min-width:0;max-width:calc(16rem + 1.65em)}
.bn-tools > .ui-sort :is(select,.msel-btn){flex:1 1 auto;width:100%;max-width:none}
main form.bn-tools > button.bn-select:not(.mini):not(.inline){margin:0 0 0 auto;width:auto;flex:none}
.bn-tools{container-type:inline-size}
@container (max-width:24em){ .bn-tools :is(select,.msel-btn),.bn-tools > .ui-sort{flex:1 1 100%;
  max-width:none}
  main form.bn-tools > button.bn-select:not(.mini):not(.inline){flex:1 1 100%;margin:0;
    justify-content:center} }
.bn-tools .bn-select[aria-pressed=true]{background:var(--orange-tint);color:var(--orange-text);
  border-color:var(--orange-text)}
.bn-sum{display:flex;flex-wrap:wrap;justify-content:space-between;gap:.25rem 1rem;margin:0;
  color:var(--text-muted);
  font-size:.92rem}
.bn-sum b{color:var(--text)}
.bn-rows{list-style:none;margin:0;padding:0;background:var(--surface);border:1px solid var(--border-soft);
  border-radius:14px;overflow:hidden}
.bn-row{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 .5rem;padding:.6rem .9rem;
  align-items:center}
.bn-row + .bn-row{border-top:1px solid var(--border-soft)}
.bn-rows{container-type:inline-size}
@container (max-width:22em){
  .bn-rows .bn-open{display:flex;flex-wrap:wrap;align-content:center;align-items:baseline;
    padding-left:calc(36px + .4rem)}
  .bn-rows .bn-open .nm{flex:1 1 100%}
  .bn-rows .bn-open .pt{flex:1 1 auto}
  .bn-rows .bn-open .pr{flex:0 1 auto;flex-direction:row;flex-wrap:wrap;align-items:baseline;gap:0 .5rem}
  .bn-rows .bn-row{padding-inline:.4rem}
  .bn-rows .bn-row .meta{padding-left:calc(36px + .4rem)}
}
.bn-row.sel{background:var(--orange-tint)}
.bn-open.wide-word{display:flex;flex-wrap:wrap;align-content:center;align-items:baseline}
.bn-open.wide-word .nm{flex:1 1 100%}
.bn-open.wide-word .pt{flex:1 1 auto}
.bn-open.wide-word .pr{flex:0 1 auto;flex-direction:row;flex-wrap:wrap;align-items:baseline;gap:0 .5rem}
.bn:not(.selecting) .bn-row .chk{display:none}
.bn-row .chk{margin:-.4rem 0 -.4rem -.6rem;
  grid-row:span 2}
.bn:not(.selecting) .bn-row{grid-template-columns:minmax(0,1fr)}
.bn-open{position:relative;box-sizing:border-box;display:grid;grid-template-columns:minmax(0,1fr) auto;
  gap:.1rem .75rem;align-items:center;align-content:center;
  width:100%;
  min-height:var(--ctl);margin:0;padding:0 0 0 calc(36px + .75rem);border:0;background:none;
  color:var(--text);font:inherit;text-align:left;cursor:pointer}
.bn-open:focus-visible{outline:2px solid var(--focus);outline-offset:2px;border-radius:6px}
.bn-row:has(> .meta:empty) > .bn-open{min-height:max(var(--ctl),calc(36px * 88 / 63))}
.bn-open .pic{position:absolute;left:0;top:0;width:36px;aspect-ratio:63/88;height:auto;border-radius:4px;
  object-fit:cover;
  background:var(--surface-2)}
.bn-open .nm{font-weight:700;min-width:0;overflow-wrap:break-word}
.bn-open .pt{grid-column:1;font-weight:400;color:var(--text-muted);font-size:.85rem;min-width:0;
  overflow-wrap:break-word}
.bn-open .pr{grid-area:1 / 2 / span 2;display:flex;flex-direction:column;align-items:flex-end;
  font-variant-numeric:tabular-nums;
  white-space:nowrap}
.bn-open .pr small{font-size:.8rem;font-weight:700}
.bn-open .pr.none{color:var(--text-muted);font-size:.85rem;white-space:normal;text-align:right}
  .bn-open .dn{color:var(--green-text)} .bn-open .up{color:var(--red-text)}
  .bn-open .flat{color:var(--text-muted);font-weight:400}
.bn-row .meta{display:flex;flex-wrap:wrap;gap:.3rem .4rem;align-items:center;margin:0;
  padding:.3rem 0 0 calc(36px + .75rem);
  font-size:.85rem;color:var(--text-muted)}
.bn-row .meta:empty{display:none}
.bn-row .meta .ui-lbl{white-space:normal;max-width:100%;overflow-wrap:break-word}
.bn-row .ui-tag svg.i{width:max(14px,1em);height:max(14px,1em);flex:none}
.bn-row .band{font-variant-numeric:tabular-nums}
.bn-empty{padding:1.5rem 1rem;text-align:center;border:1px dashed var(--border);border-radius:14px}
.bn-more{display:flex;justify-content:center;margin:.25rem 0 0}
.bn .ui-bar.slim{margin:0}
.bn-num{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .75rem;margin:0}
.bn-num > span:first-child{flex:1 1 11rem;min-width:0}
.bn-num .ui-unit{flex:0 0 auto;width:max(10rem,9.5em);max-width:100%}
.bn-num .ui-unit .unit{font-weight:700}
.bn-num .ui-unit.lead .unit{right:auto;left:.75rem}
.bn-num .ui-unit input{width:100%;margin:0;text-align:right}
.bn-choice{border:0;margin:.5rem 0;padding:0;display:flex;flex-direction:column;gap:.25rem}
.bn-choice label{display:flex;gap:.6rem;align-items:flex-start;min-height:var(--ctl);padding:.35rem 0}
.bn-choice.bn-choice > label{margin:0}
.bn-choice label:has(small){min-height:44px}
.bn-choice:has(+ .bn-own[hidden]){margin-bottom:0}
.bn-choice small{display:block;color:var(--text-muted)}
.bn-own{display:flex;flex-direction:column;gap:.5rem}
.bn-own[hidden]{display:none}
.bn-example{background:var(--surface-2);border-radius:10px;padding:.65rem .85rem;margin:.5rem 0 0;
  font-variant-numeric:tabular-nums}
.bn-form .bn-own:not([hidden]) + .bn-example:not(:empty){margin-top:.75rem}
.bn-form p:empty,.bn-example:empty{position:absolute;margin:0;padding:0}
.yhub.bn-set{max-width:none}
.bn-set .ui-head{margin-bottom:1rem}
.bn-set .ygrp.bn-keep{display:block}
.bn-set .bn-fields{display:flex;flex-direction:column;gap:.75rem;padding:.9rem 1rem}
.bn-set .bn-fields .ui-hint{margin:0}
.bn-set .bn-fields > * + *{padding-top:.75rem}
.bn-save{display:flex;justify-content:flex-end}
@media (max-width:599.98px){ .bn-save .primary{flex:1 1 100%} }
.bn-wrap{container:bn / inline-size}
.bn-one .ui-back-line{display:none}
@container bn ((max-width:63.99em) and (max-width:739.9px)) or
  ((min-width:50em) and (max-width:63.99em) and (max-width:895.9px)){
  .bn.picked .bn-lib{display:none}
  .bn:not(.picked) .bn-main{display:none}
  .bn-one .ui-back-line{display:block}
  .bn .ygrp{--yrow-on:transparent}
}
@container bn (max-width:63.99em){
  .bn.picked > .bn-lib{order:3}
  .bn-both,.bn-here.bn-here{display:none}
  .bn-one .ui-back-line{display:block}
  .bn-wrap > .bn{max-width:44rem;margin-inline:auto}
}
@container bn (min-width:64em){
  .bn{grid-template-columns:minmax(0,min(22rem,40%)) minmax(0,1fr);gap:clamp(1rem,3vw,2rem)}
  .bn-one{display:none}
  .bn > .bn-top{grid-column:1 / -1}
  .bn-main{max-width:60rem}
  .bn-row{grid-template-columns:minmax(0,1fr)}
}
@container bn (min-width:68em){
  .bn-row{grid-template-columns:minmax(0,1fr) minmax(0,.9fr);align-items:center}
  .bn.selecting .bn-row{grid-template-columns:auto minmax(0,1fr) minmax(0,.9fr)}
  .bn-row .chk{grid-row:auto}
  .bn.selecting .bn-row .meta{padding:0}
  .bn-row > .bn-open{min-height:max(var(--ctl),calc(36px * 88 / 63))}
}
"""


def add_binder_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings
    forms = Forms()

    def page(
        title: str,
        body: str,
        *,
        sub: str,
        sid: str | None,
        current: str = PATH,
        status: int = 200,
        main_class: str = "ui-wide",
    ) -> Response:
        user = state.db.get_user(sub) or {}
        return render(
            title,
            body,
            site=s.server_name,
            status=status,
            signed_in=True,
            csrf=_csrf(s, sid),
            admin=bool(s.admin_group and s.admin_group in (user.get("groups") or [])),
            current=current,
            heading=False,
            main_class=main_class,
            head_extra=f"{stylesheet_link('deck.css')}<style>{account_hub.HUB_CSS}{CSS}</style>"
            "<script src='/static/cardview.js' defer></script>"
            "<script src='/static/form-number.js' defer></script>"
            "<script src='/static/binder.js' defer></script>",
            sub=sub,
        )

    def notice_of(sub: str, qp: Any, csrf: str, back: str) -> str:
        ok, err = qp.get("ok") or "", qp.get("err") or ""
        coll = getattr(state, "collection_notice", None)
        if ok == "bulk" or err == "bulk":
            return coll("bulk", sub=sub, token=qp.get("t"), csrf=csrf, back=back) if coll else ""
        if err:
            said = _read_note(sub, qp.get("m") or "")
            return ui.notice(said or "That did not work. Try again.", "error", role="alert")
        if ok not in OK_WORDS:
            return ""
        n = _count(qp.get("n"))
        name = _read_note(sub, qp.get("m") or "")
        words = OK_WORDS[ok]
        if (("{l}" in words or "{said}" in words) and not name) or ("{n}" in words and not n):
            return ""
        one = n == "1 card"
        text = words.format(
            n=n,
            l=f"“{name or ''}”",
            said=name,
            use="uses" if one else "use",
            are="is" if one else "are",
            their="its list" if one else "their lists",
        )
        gone = _count(qp.get("gone"))
        if gone:
            text += f" {gone} {'is' if gone == '1 card' else 'are'} no longer here."
        undo = qp.get("undo") or ""
        btn = (
            f" <form method='post' action='{PATH}' class='inline'><input type='hidden' name='csrf'"
            f" value='{esc(csrf)}'>{form_number()}"
            "<input type='hidden' name='action' value='undo'><input type='hidden' name='token'"
            f" value='{esc(undo)}'>"
            f"<input type='hidden' name='back' value='{esc(back)}'><button class='btn small'"
            " type='submit'>Undo</button></form>"
            if undo
            else ""
        )
        return ui.notice(esc(text) + btn, "ok", role="status", html=True)

    @server.custom_route(PATH, methods=["GET"], include_in_schema=False)
    async def binder_get(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, PATH)
        svc = getattr(state, "prices", None)
        if svc is None:
            return RedirectResponse("/collection", status_code=307)
        qp = request.query_params
        view = View(qp)
        csrf = _csrf(s, sid) or ""
        rows = binder_library.all_rows(svc, sub)
        shown, seg = binder_library.view(
            rows,
            show=view.show,
            list_name=view.list,
            q=view.q,
            tag=view.tag,
            sort=view.sort,
            descending=view.desc,
        )
        try:
            start = max(0, min(int(qp.get("from") or 0), 1_000_000))
        except ValueError:
            start = 0
        if qp.get("part") == "reading":
            return JSONResponse({"reading": sub in svc.first_reads}, headers=NO_STORE)
        if qp.get("part") == "rows":
            size = max(0, prices.MAX_BULK - start) if qp.get("rows") == "all" else binder_library.PAGE
            body = "".join(row_html(r) for r in shown[start : start + size])
            left = max(0, len(shown) - start - size)
            return HTMLResponse(body, headers={**NO_STORE, "X-More": str(left)})
        tags = sorted({t for r in rows for t in r["tags"]}, key=str.casefold)
        lists = svc.lists(sub)
        defaults = svc.defaults_of(sub)
        back = view.href()
        unread = state.db.get_link(sub) is not None and svc.binder_unread(sub)
        if unread and (sub not in svc.first_read_failed or qp.get("read") == "1"):
            svc.binder.seen(sub, prices.now())
            svc.start_first_read(sub)
        main = main_html(
            view,
            shown,
            seg,
            total_value=binder_library.value(shown),
            start=start,
            tags=tags,
            notice=notice_of(sub, qp, csrf, back),
            csrf=csrf,
            unread=unread,
        )
        head = (
            "<div class='bn-one'>"
            + ui.back_link("Binder", PATH)
            + ui.page_head(view.title(), actions_html=list_menu_html(view), id="bn-title")
            + f"</div><div class='bn-both'>{ui.page_head(TITLE)}</div>"
            if view.picked
            else ui.page_head(TITLE)
        )
        body = (
            f"<div class='bn-wrap'>"
            f"<div class='bn{' picked' if view.picked else ''}' data-csrf='{esc(csrf)}' "
            f"data-floor='{defaults.get('floor') or 0:g}'><div class='bn-top'>{head}"
            + (reading_html(view, failed=sub in svc.first_read_failed) if unread else "")
            + "</div>"
            + library_html(
                view,
                binder_library.counts(rows),
                lists,
                binder_library.list_counts(rows),
                decks=len(svc.watched_decks(sub)),
                defaults=defaults,
                unread=unread,
            )
            + main
            + boxes_html(view, lists, defaults, csrf, tags)
            + "</div></div>"
        )
        return page(f"{TITLE}: {view.title()}" if view.picked else TITLE, body, sub=sub, sid=sid)

    def done(
        back: str, ok: str, sub: str, n: int | None = None, name: str = "", undo: str = "", gone: int = 0
    ) -> RedirectResponse:
        if not back.startswith(PATH):
            back = PATH
        more = {
            "n": str(n) if n is not None else "",
            "m": _keep_note(sub, name) if name else "",
            "undo": undo,
            "gone": str(gone) if gone else "",
        }
        q = urlencode({"ok": ok, **{k: v for k, v in more.items() if v}})
        return RedirectResponse(back + ("&" if "?" in back else "?") + q, status_code=303)

    def failed(back: str, message: str, sub: str) -> RedirectResponse:
        if not back.startswith(PATH):
            back = PATH
        q = urlencode({"err": "1", "m": _keep_note(sub, message)})
        return RedirectResponse(back + ("&" if "?" in back else "?") + q, status_code=303)

    def picked(keys: str, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
        by_key = {r["key"]: r for r in rows}
        watched = {(r["scryfall_id"], r["finish"]): r for r in rows if r["watch_id"] and r["scryfall_id"]}
        owned = {(r["scryfall_id"], r["finish"]): r for r in rows if not r["watch_id"]}
        found: dict[str, dict[str, Any]] = {}
        wanted = set(keys.split())
        for key in wanted:
            row = by_key.get(key)
            if row is None and key.startswith("o:"):
                sid, _, finish = key[2:].rpartition(":")
                row = watched.get((sid, finish)) or owned.get((sid, finish))
            if row is not None:
                found[row["key"]] = row
        return [r for r in rows if r["key"] in found], len(wanted) - len(found)

    def alerts_typed(data: dict[str, str]) -> tuple[dict[str, str], Any]:
        typed = {k: as_number(data[name]) for k, name, *_rest in ALERT_FIELDS if name in data}
        seen = page_read.read(data)

        def merged(_typed: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
            now = {k: number_text(there[k]) for k in prices.ALERT_KINDS}
            got = page_read.merged(typed, seen, now, ALERT_WORDS, then=page_read.SHOWN_NOW)
            return {k: v or None for k, v in got.items() if v or seen is None or k in seen}

        return typed, merged

    @server.custom_route(PATH, methods=["POST"], include_in_schema=False)
    async def binder_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, PATH)
        svc = getattr(state, "prices", None)
        if svc is None:
            return RedirectResponse("/collection", status_code=303)
        raw = await read_limited(request, MAX_FORM)
        fields = parse_qs((raw or b"").decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in fields.items()}
        back = (data.get("back") or PATH)[:600]
        if raw is None:
            return failed(back, prices.TOO_MANY_PICKED, sub)
        if not csrf_form_ok(s, sid, data):
            return failed(back, "This form expired. Reload the page and try again.", sub)

        async def work() -> Response:
            try:
                return change(svc, sub, data, back)
            except DeckError as exc:
                return failed(back, str(exc), sub)

        made, _before = await forms.once(sub, data, work, lambda r: "err=" not in r.headers["location"])
        return made if made is not None else await work()

    def change(svc: Any, sub: str, data: dict[str, str], back: str) -> Response:
        action = data.get("action", "")
        if action == "undo":
            out = svc.rewatch(sub, data.get("token", ""))
            said = watch_undo.undone_words(out)
            if not out.done:
                return failed(back, said, sub)
            word = "undone" if said == "Undone." else "undone_part"
            return done(back, word, sub, name="" if word == "undone" else said, undo=out.token)
        if action == "newlist":
            name = svc.create_list(sub, data.get("name", ""))
            return done(PATH + "?" + urlencode({"list": name}), "newlist", sub, name=name)
        if action == "rename":
            name = svc.rename_list(sub, data.get("name", ""), data.get("new_name", ""))
            return done(PATH + "?" + urlencode({"list": name}), "renamed", sub, name=name)
        if action == "delete":
            name = data.get("name", "")
            svc.delete_list(sub, name)
            return done(PATH, "deleted", sub, name=name)
        keys = data.get("keys") or ""
        rows, gone = picked(keys, binder_library.all_rows(svc, sub))
        if not rows:
            why = (
                "None of the selected cards is here any more." if gone else "Select at least one card first."
            )
            return failed(back, why, sub)
        if len(rows) > prices.MAX_BULK:
            return failed(back, prices.TOO_MANY_PICKED, sub)
        watched = [r["watch_id"] for r in rows if r["watch_id"]]
        receipt = Receipt()
        if action == "alerts":
            if not watched:
                return failed(back, "None of those cards is watched yet. Watch them first.", sub)
            if data.get("mode") == "own":
                typed, merged = alerts_typed(data)
                n = svc.change_alerts(sub, watched, typed, merged, receipt=receipt)
                word = "alerts"
            else:
                n = svc.use_defaults_many(sub, watched, receipt=receipt)
                word = "defaults"
            return done(back, word, sub, n=n, undo=svc.undos.keep(sub, receipt), gone=gone)
        if action == "list":
            typed_name = prices.clean_list_name(data.get("new_list") or "")
            name = typed_name or prices.clean_list_name(data.get("list") or "")
            if not name:
                return failed(back, "Choose a list first.", sub)
            if name == TAKE_OUT and not typed_name:
                name = prices.NO_LIST
            owned_only = [
                {"scryfall_id": r["scryfall_id"], "finish": r["finish"], "name": r["name"]}
                for r in rows
                if not r["watch_id"] and r["scryfall_id"]
            ]
            if not watched and not owned_only:
                return failed(back, NO_PRINTING, sub)
            more = {"picked": not typed_name, "receipt": receipt}
            if watched:
                svc.move_to_list(sub, watched, name, **more)
            if owned_only:
                svc.put_owned_in_list(sub, owned_only, name, **more)
            token = svc.undos.keep(sub, receipt)
            able = [r for r in rows if r["watch_id"] or r["scryfall_id"]]
            n = sum(r["list"] != name for r in able)
            word = ("list" if name else "nolist") if n else "inlist" if name else "outlist"
            return done(back, word, sub, n=n or len(able), name=name, undo=token, gone=gone)
        if action == "watch":
            items = [
                {
                    "scryfall_id": r["scryfall_id"],
                    "name": r["name"],
                    "set": r["set"],
                    "collector_number": r["cn"],
                    "finish": r["finish"],
                }
                for r in rows
                if not r["watch_id"] and r["scryfall_id"]
            ]
            if not items:
                return failed(back, "Those cards are watched already.", sub)
            try:
                made = svc.watch_printings(sub, items, receipt=receipt)
            except DeckError as exc:
                if not receipt:
                    raise
                token = svc.undos.keep(sub, receipt)
                return done(back, "watch_part", sub, name=str(exc), undo=token)
            if not made:
                return failed(back, "Those cards are watched already.", sub)
            return done(back, "watch", sub, n=len(made), undo=svc.undos.keep(sub, receipt), gone=gone)
        if action == "unwatch":
            if not watched:
                return failed(back, "None of those cards is watched.", sub)
            token, stopped = svc.stop_watching(sub, watched)
            return done(back, "unwatch", sub, n=len(stopped), undo=token, gone=gone)
        return failed(back, "Choose what to do with the selected cards.", sub)

    @server.custom_route(SETTINGS, methods=["GET"], include_in_schema=False)
    async def settings_get(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, SETTINGS)
        svc = getattr(state, "prices", None)
        if svc is None:
            return RedirectResponse("/collection", status_code=307)
        qp = request.query_params
        notice = ""
        if qp.get("ok") == "settings":
            n = qp.get("n") or ""
            follow = int(n) if is_digits(n) else 0
            notice = ui.notice(defaults_saved_words(follow), "ok", role="status")
        elif qp.get("err"):
            said = _read_note(sub, qp.get("m") or "")
            notice = ui.notice(said or "Those settings could not be saved.", "error", role="alert")
        body = settings_html(svc.defaults_of(sub), svc.defaults_split(sub), _csrf(s, sid) or "", notice)
        return page("Price alert defaults", body, sub=sub, sid=sid, main_class="ui-narrow")

    @server.custom_route(SETTINGS, methods=["POST"], include_in_schema=False)
    async def settings_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, SETTINGS)
        svc = getattr(state, "prices", None)
        if svc is None:
            return RedirectResponse("/collection", status_code=303)
        raw = await read_limited(request, 8192)
        fields = parse_qs((raw or b"").decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in fields.items()}
        if raw is None or not csrf_form_ok(s, sid, data):
            return RedirectResponse(SETTINGS + "?err=1", 303)
        try:
            kept = default_typed(data, svc.defaults_of(sub))
            if not prefs.save(state.db, sub, prefs.WATCH_ALERTS, kept):
                raise DeckError("invalid", "Those settings could not be saved.")
            svc.apply_defaults(sub)
            binder_library.forget(sub)
        except DeckError as exc:
            return RedirectResponse(
                SETTINGS + "?" + urlencode({"err": "1", "m": _keep_note(sub, str(exc))}), 303
            )
        follow, _own = svc.defaults_split(sub)
        return RedirectResponse(SETTINGS + "?" + urlencode({"ok": "settings", "n": str(follow)}), 303)
