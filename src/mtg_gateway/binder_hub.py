"""Binder (0.7.47 One Binder, the owner's approved mockup round 1): one page for every card the
member owns or wants, in place of the three-part switch (Cards, Lists, Watchlist).

``/binder`` is a grouped library (All cards, Owned, Want, Price alerts, the member's lists, and
More: Archidekt collection, Decks I watch, Price alert defaults, Archidekt lists) beside one list of
rows. On a phone the library is the page until a row of it is picked (``show`` or ``list`` in
the address); then the list is the page, with "‹ Binder" back. When the page is about 64 em wide
in its own text size (896 px at normal text size), both show side by side (split view).
Every card is one row (binder_library.py): picture, name, printing, price and its move over a
week, and chips for the copies owned, wanted, the alert's prices and the list it is in. A tap opens
the shared card viewer with this page's actions. Select ticks rows for the bar: Price alerts,
Add to list, Watch, Stop watching, Tag on Archidekt and Remove from binder; each change says what
it did and offers Undo (the Archidekt ones through the Binder's own bulk change and its Undo).

``/binder/settings`` (Price alert defaults; the Account row and the Watchlist use the same name)
holds the member's price alert defaults, shown in dollars
for a sample card. Cards that follow the defaults change with them (prices.apply_defaults).

Watching never writes to Archidekt; Tag on Archidekt and Remove from binder post to the Binder's
own form (/collection, action=bulk), which writes to Archidekt as the Cards page does.
"""

from __future__ import annotations

import json
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlencode

from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from . import account_hub, binder_library, prefs, prices, ui
from .decks import DeckError
from .digits import is_digits
from .pages import _csrf, browser_session, csrf_form_ok, login_redirect_here, read_limited, section_href
from .prices import money
from .theme import esc, icon, plural, render, stylesheet_link

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

PATH = "/binder"
SETTINGS = "/binder/settings"
TITLE = "Binder"
UNDO_TTL = 15 * 60  # seconds an Undo of a bulk change stays offered
MAX_FORM = 600_000  # a bulk form names up to prices.MAX_BULK cards
NO_STORE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
SHOW_WORDS = {"all": "All cards", "owned": "Owned", "want": "Want", "alerts": "Price alerts"}
SORT_WORDS = {"price": "Price", "name": "Name", "added": "Recently added", "move": "Biggest move"}
FINISH_WORDS = {"nonfoil": "", "foil": "Foil", "etched": "Etched"}
OK_WORDS = {
    "alerts": "Price alerts set on {n}.",
    "defaults": "{n} now use your defaults.",
    "list": "Moved {n} to {l}.",
    "nolist": "Took {n} out of their lists.",
    "watch": "{n} added to your watchlist.",
    "unwatch": "Stopped watching {n}.",
    "undone": "Undone.",
    "newlist": "List {l} made.",
    "renamed": "List renamed to {l}.",
    "deleted": "List {l} deleted. Its cards stay in your binder and watchlist.",
    "settings": "Price alert defaults saved. {n} follow them.",
}

_undos: dict[str, tuple[str, float, str, Any]] = {}


def _keep_undo(sub: str, kind: str, payload: Any) -> str:
    t = time.time()
    for k in [k for k, (_s, at, _k, _p) in _undos.items() if t - at > UNDO_TTL]:
        _undos.pop(k, None)
    while len(_undos) >= 200:
        _undos.pop(next(iter(_undos)))
    token = secrets.token_urlsafe(16)
    _undos[token] = (sub, t, kind, payload)
    return token


def _take_undo(sub: str, token: str) -> tuple[str, Any] | None:
    hit = _undos.pop(token or "", None)
    if hit is None or hit[0] != sub or time.time() - hit[1] > UNDO_TTL:
        return None
    return hit[2], hit[3]


# What a notice says after a change is kept here, not in the address: the address carries a
# token (``m``) that only the member who made the change can read back (audit AT2, 0.7.47), so a
# link made elsewhere can never put its own words in a notice on the gateway's page. A count
# (``n``) goes in the address as digits only, and the page words it.
_notes: dict[str, tuple[str, float, str]] = {}


def _keep_note(sub: str, text: str) -> str:
    t = time.time()
    for k in [k for k, (_s, at, _x) in _notes.items() if t - at > UNDO_TTL]:
        _notes.pop(k, None)
    while len(_notes) >= 500:
        _notes.pop(next(iter(_notes)))
    token = secrets.token_urlsafe(12)
    _notes[token] = (sub, t, text[:300])
    return token


def _read_note(sub: str, token: str) -> str | None:
    """The words kept under ``token`` for this member (a reload shows them again), or None."""
    hit = _notes.get(token or "")
    if hit is None or hit[0] != sub or time.time() - hit[1] > UNDO_TTL:
        return None
    return hit[2]


def _count(raw: str | None, word: str = "card") -> str:
    """``n`` from the address, worded here: digits only, anything else says nothing."""
    raw = (raw or "").strip()
    return plural(min(int(raw), 10_000_000), word) if is_digits(raw) else ""


class View:
    """A Binder address: what the list shows (``show``, ``list``), its filters and order."""

    def __init__(self, qp: Any) -> None:
        self.show = qp.get("show") if qp.get("show") in binder_library.SHOWS else "all"
        raw_list = qp.get("list")
        self.list = prices.clean_list_name(raw_list) if raw_list else None
        self.q = (qp.get("q") or "").strip()[:80]
        self.tag = (qp.get("tag") or "").strip()[:80]
        self.sort = qp.get("sort") if qp.get("sort") in binder_library.SORTS else "price"
        self.desc = qp.get("dir") != "asc"
        # the phone shows the list once the member picked something from the library
        self.picked = any(qp.get(k) for k in ("show", "list", "q", "tag"))
        # a box drawn open (a list row's menu without scripts, or an old link): New list, and Rename
        # or Delete for the list shown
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


# -- drawing ------------------------------------------------------------------------------------------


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
    """A list in the library: the row opens it; its ⋮, a right-click or a press and hold
    (static/menus.js, the same menu as Binder › Lists had, R-228) offer Rename list… and Delete
    list…, which open the list with that box (real links without scripts)."""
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


def library_html(
    view: View,
    counts: dict[str, int],
    lists: list[dict[str, Any]],
    per_list: dict[str, dict[str, int]],
    *,
    decks: int,
    defaults: dict[str, float],
) -> str:
    def on(show: str) -> bool:
        return view.list is None and not view.q and not view.tag and view.show == show

    cards = "".join(
        _row_label(
            view.href(show=s, list=None, q="", tag=""), ic, SHOW_WORDS[s], f"{counts[s]:,}", sub, on(s)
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
            "Category templates, color tags, pinned and custom cards, binder tags",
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


def _defaults_words(d: dict[str, float]) -> str:
    parts = []
    if d.get("drop") is not None:
        parts.append(f"{d['drop']:g}% under")
    if d.get("rise") is not None:
        parts.append(f"{d['rise']:g}% over")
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
            "Any printing" if r["any_printing"] else " ".join(x for x in (r["set"], r["cn"]) if x),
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
    }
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
        f"<label class='tick'><input type='checkbox' class='bn-tick' aria-label='Select {label}'></label>"
        f"<button type='button' class='bn-open' aria-label='Open {label}'>{pic}"
        f"<span class='nm'>{label}<small>{esc(printing)}</small></span>{_price(r)}</button>"
        f"<div class='meta'>{_chips(r)}</div></li>"
    )


def _with(href: str, **q: Any) -> str:
    return (
        href
        + ("&" if "?" in href else "?")
        + urlencode({("from" if k == "start" else k): v for k, v in q.items()})
    )


def list_menu_html(view: View) -> str:
    """A list's own menu (Rename, Delete), at the end of its page's title."""
    if not view.list:
        return ""
    return (
        "<details class='dd bn-listmenu'><summary class='btn' aria-haspopup='menu'>"
        f"{icon('more')}<span>List</span></summary><div class='menu'>"
        # without scripts the link opens the box for this list, so it carries the list
        f"<a href='{esc(view.href(box='rename'))}' {ui.box_open_attr('bn-rename')}>"
        f"{icon('edit')} Rename list…</a>"
        f"<a href='{esc(view.href(box='delete'))}' class='danger' {ui.box_open_attr('bn-delete')}>"
        f"{icon('trash')} "
        "Delete list…</a></div></details>"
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
) -> str:
    segs = "".join(
        f"<a href='{esc(view.href(show=s))}'{' aria-current=page' if view.show == s else ''}>"
        f"{word}<span class='cn'>{seg[s]:,}</span></a>"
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
    if not rows:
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
        # a picked view's name is the page's title (binder_get); the Binder page itself shows
        # this list beside the library on a wide screen, under its section heading
        + ("" if view.picked else f"<div class='bn-head'><h2 id='bn-title'>{esc(view.title())}</h2></div>")
        + notice
        + f"<nav class='hubseg bn-seg' aria-label='Show'>{segs}</nav>"
        f"<form class='bn-tools' method='get' action='{PATH}'>{hidden}"
        # the site's one sort piece (.ui-sort: the sort icon, then the box), named "Sort by" as on
        # every list (UI-STD Fields; loop pass 1, P2.2)
        f"<span class='f ui-sort'><label class='sr-only' for='bn-sort'>Sort by</label>"
        f"<select id='bn-sort' name='sort' data-autosubmit>{sorts}</select></span>"
        + (
            f"<label class='sr-only' for='bn-tag'>Archidekt tag</label><select id='bn-tag' name='tag' "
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
        + f"<p class='bn-sum'><b>{plural(len(rows), 'card')}</b>"
        + (f"<span>{money(total_value, 'usd')} today</span>" if total_value else "")
        + "</p>"
        + (f"<ul class='bn-rows' aria-label='Cards'>{items}</ul>" if rows else empty)
        + more
        + "</section>"
    )


def _box_form(action: str, inner: str, csrf: str, back: str, *, post_to: str = PATH) -> str:
    return (
        f"<form id='bn-{action}-f' method='post' action='{post_to}' class='bn-form' data-action='{action}'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"<input type='hidden' name='action' value='{action}'>"
        f"<input type='hidden' name='back' value='{esc(back)}'>"
        "<input type='hidden' name='keys' value=''>"
        f"{inner}</form>"
    )


def boxes_html(
    view: View, lists: list[dict[str, Any]], defaults: dict[str, float], csrf: str, tags: list[str]
) -> str:
    back = view.href()
    dwords = _defaults_words(defaults)[len("Alerts: ") :]
    list_opts = "<option value=''>Not in a list</option>" + "".join(
        f"<option value='{esc(x['name'])}'>{esc(x['name'])}</option>" for x in lists
    )

    def num(name: str, label: str, unit: str, value: str = "", hint: str = "") -> str:
        pre, post = ("$", "") if unit == "$" else ("", unit)
        return (
            f"<label class='bn-num'><span>{label}</span><span class='in'><span class='pre'>{pre}</span>"
            f"<input name='{name}' inputmode='decimal' value='{esc(value)}' placeholder='Off' "
            f"aria-describedby='{name}-u'><span id='{name}-u'>{post}</span></span>{hint}</label>"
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
            "<label><input type='radio' name='mode' value='own'><span>Set alerts for these cards</span>"
            "</label>"
            "</fieldset><div class='bn-own'>"
            + num("alert_drop", "Under the price when added by", "%", "10")
            + num("alert_rise", "Over the price when added by", "%", "20")
            + num("alert_pct", "A single day's move of more than", "%")
            + "</div><p class='bn-example ui-hint' aria-live='polite'></p>",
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
            "<label for='bn-list-pick'>List</label><select id='bn-list-pick'"
            f" name='list'>{list_opts}</select>"
            "<label for='bn-list-new'>Or a new list</label>"
            f"<input id='bn-list-new' name='new_list' maxlength='{prices.MAX_LIST_NAME}' autocomplete='off'>"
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
                "<label for='bn-tag-pick'>Tag</label><select id='bn-tag-pick'"
                f" name='tags'>{tag_opts}</select>"
                "<p class='ui-hint'>Added to the cards you own;"
                " their other tags stay. Saved to Archidekt.</p>"
                if tags
                else "<p>You have no binder tags yet. Make one under Archidekt lists › Binder tags.</p>"
            )
            + "</form>"
        ),
        actions=[ui.box_button("Cancel", cancel=True)]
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
            "<p class='ui-hint'>They are removed from your binder on Archidekt. Undo puts them back.</p>"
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
            f"<label for='bn-new-name'>Name</label><input id='bn-new-name' name='name' required "
            f"maxlength='{prices.MAX_LIST_NAME}' autocomplete='off'>",
            csrf,
            back,
        ),
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Make list", kind="primary", form="bn-newlist-f"),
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
                f"<label for='bn-rn'>New name</label><input id='bn-rn' name='new_name' required "
                f"maxlength='{prices.MAX_LIST_NAME}' value='{esc(view.list)}' autocomplete='off'>",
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
            "Delete list",
            _box_form(
                "delete",
                f"<input type='hidden' name='name' value='{esc(view.list)}'>"
                f"<p>Delete “{esc(view.list)}”? Its cards stay in your binder and watchlist, in no list.</p>",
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
    def val(k: str) -> str:
        return f"{d[k]:g}" if d.get(k) is not None else ""

    follow, own = split
    floor_text = "{:.2f}".format(d["floor"]) if d.get("floor") else ""
    ex = []
    for added in (10.0, 2.0):
        under, over = prices.alert_band(added, d.get("drop"), d.get("rise"), d.get("floor"))
        # "under"/"over" keep to their price (a no-break space, Q4's glue of a number with its
        # word), so a price never stands alone on the last line (Q5: "$2.50." at 200% on a phone)
        bits = [
            f"under&nbsp;<b>{money(under)}</b>" if under is not None else "",
            f"over&nbsp;<b>{money(over)}</b>" if over is not None else "",
        ]
        said = " or ".join(b for b in bits if b)
        ex.append(f"A card added at <b>{money(added)}</b>: " + (f"alert {said}." if said else "no alert."))
    return (
        "<div class='yhub bn-set'>"
        + ui.back_link("Binder", PATH)
        + ui.page_head("Price alert defaults")
        + notice
        + f"<form method='post' action='{SETTINGS}'><input type='hidden' name='csrf' value='{esc(csrf)}'>"
        "<section class='ygrp bn-keep'>"
        "<div class='rows bn-fields'>"
        "<p class='ui-hint'>Every card you watch gets these, unless you give it its own.</p>"
        "<label class='bn-num'><span>Under the price when added by</span><span class='in'>"
        "<input name='alert_drop' "
        f"inputmode='decimal' value='{val('drop')}' placeholder='Off'><span>%</span></span></label>"
        "<label class='bn-num'><span>Over the price when added by</span><span class='in'>"
        "<input name='alert_rise' "
        f"inputmode='decimal' value='{val('rise')}' placeholder='Off'><span>%</span></span></label>"
        "<label class='bn-num'><span>A single day's move of more than</span><span class='in'>"
        "<input name='alert_pct' "
        f"inputmode='decimal' value='{val('pct')}' placeholder='Off'><span>%</span></span></label>"
        "<label class='bn-num'><span>Ignore moves smaller than</span>"
        "<span class='in'><span class='pre'>$</span><input name='alert_floor' "
        f"inputmode='decimal' value='{floor_text}' placeholder='0.00'></span></label>"
        f"<p class='bn-example'>{'<br>'.join(ex)}</p>"
        f"<p class='ui-hint'>{plural(follow, 'card')} use these. "
        + (
            f"{plural(own, 'card')} {'has' if own == 1 else 'have'} their own alerts and keep them."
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
/* the search box is the one search field (ui.search_field) */
.bn-find{display:block;margin:0 0 1rem}
.bn .ygrp .yrow small,.bn-set .ygrp .yrow small{display:block;
  color:var(--text-muted);font-size:.82rem;margin-top:.1rem}
.bn .ygrp .yrow .lbl{padding:.5rem 0}
.bn .ygrp .yrow.on{background:var(--orange-tint)}
/* a list's row: the link takes the row, its ⋮ at the end (the menu also opens from a right-click
   or a press and hold, static/menus.js) */
.bn-lib .yrow.wlrow{padding-right:.25rem;gap:.5rem}
.bn-lib .yrow.wlrow a.lbl{display:flex;align-items:center;gap:.8rem;flex:1 1 auto;min-width:0;
  min-height:var(--ctl);
  color:inherit;text-decoration:none;padding:.5rem 0}
.bn-lib .yrow.wlrow a.lbl svg.i{width:max(20px,1.4em);height:max(20px,1.4em);flex:none;
  color:var(--orange-text)}
.bn-lib .yrow.wlrow a.lbl span{min-width:0;overflow-wrap:break-word}
.bn-lib .yrow.wlrow a.lbl small{display:block;color:var(--text-muted);font-size:.82rem;margin-top:.1rem}
.bn-lib .yrow.wlrow a.lbl:hover span{text-decoration:underline}
.bn-lib .yrow.wlrow .bn-dd > summary.kebab{display:inline-grid;place-items:center;width:var(--ctl-icon);
  height:var(--ctl);
  border-radius:10px;list-style:none;cursor:pointer}
.bn-lib .yrow.wlrow .bn-dd > summary.kebab::-webkit-details-marker{display:none}
.bn-lib .yrow.wlrow .bn-dd > summary.kebab:hover{background:var(--surface-2)}
.bn-lib .yrow.wlrow .bn-dd .menu{min-width:12rem;right:0;left:auto}
.bn .ygrp .yrow.add{color:var(--orange-text);font-weight:700}
.bn-head{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap}
.bn-head h2{margin:0;margin-right:auto;overflow-wrap:break-word;min-width:0}
.bn-main{display:flex;flex-direction:column;gap:.75rem;min-width:0}
/* the switch is centred over its list, the list's whole width on a phone (docs/UI-STANDARD.md) */
.bn-seg{display:flex;width:100%;max-width:28rem;align-self:center}
.bn-seg a{flex:1 1 0;justify-content:center}
.bn-tools{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:0}
.bn-tools select,.bn-tools .msel-btn{flex:1 1 9rem;width:auto;min-width:0;max-width:16rem}
.bn-tools > .ui-sort{flex:1 1 calc(9rem + 1.65em);min-width:0;max-width:calc(16rem + 1.65em)}
.bn-tools > .ui-sort :is(select,.msel-btn){flex:1 1 auto;width:100%;max-width:none}
/* Select ends the row beside the order on every screen (a form's button is full width on a
   phone by default, which left it alone on a line of its own) */
main form.bn-tools > button.bn-select:not(.mini):not(.inline){margin:0 0 0 auto;width:auto;flex:none}
/* a row too narrow for the order and Select together (a phone at large text) stacks them, each the
   row's whole width, so Select is never alone at the right of a line (C4 of the 0.7.48 round 2) */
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
/* a narrow list (a phone at large text): the price goes under the name, so a name keeps its words */
.bn-rows{container-type:inline-size}
@container (max-width:22em){
  .bn-open{grid-template-columns:auto minmax(0,1fr)}
  .bn-open .pr{grid-column:2;flex-direction:row;flex-wrap:wrap;align-items:baseline;gap:0 .5rem}
  .bn-rows .bn-row .meta{padding-left:0}
  /* large text on a phone: the row gives its side padding to the name, so a long word stays whole */
  .bn-rows .bn-row{padding-inline:.4rem}
  .bn-rows .bn-open{column-gap:.4rem}
}
.bn-row.sel{background:var(--orange-tint)}
/* a name whose longest word does not fit beside the price: the price goes under it, as in a narrow
   list (static/topbar.js marks the row; loop pass 4, A1) */
.bn-open.wide-word{grid-template-columns:auto minmax(0,1fr)}
.bn-open.wide-word .pr{grid-column:2;order:3;flex-direction:row;flex-wrap:wrap;align-items:baseline;
  gap:0 .5rem}
.bn-row .tick{display:none;align-items:center;justify-content:center;width:var(--ctl);height:var(--ctl);
  margin:-.4rem 0 -.4rem -.6rem;
  grid-row:span 2}
.bn.selecting .bn-row .tick{display:flex}
.bn-row .tick input{width:22px;height:22px;accent-color:var(--orange-ctl)}
.bn:not(.selecting) .bn-row{grid-template-columns:minmax(0,1fr)}
.bn-open{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:.2rem .75rem;align-items:center;
  width:100%;
  min-height:var(--ctl);margin:0;padding:0;border:0;background:none;color:var(--text);font:inherit;text-align:left;cursor:pointer}
.bn-open:focus-visible{outline:2px solid var(--focus);outline-offset:2px;border-radius:6px}
/* a card's picture keeps its size at any text size; only the words grow (owner's pass-4 answer Q10) */
.bn-open .pic{width:36px;aspect-ratio:63/88;height:auto;border-radius:4px;object-fit:cover;
  background:var(--surface-2)}
.bn-open .nm{font-weight:700;min-width:0;overflow-wrap:break-word}
.bn-open .nm small{display:block;font-weight:400;color:var(--text-muted);font-size:.85rem;margin-top:.1rem}
.bn-open .pr{display:flex;flex-direction:column;align-items:flex-end;font-variant-numeric:tabular-nums;
  white-space:nowrap}
.bn-open .pr small{font-size:.8rem;font-weight:700}
.bn-open .pr.none{color:var(--text-muted);font-size:.85rem;white-space:normal;text-align:right}

  .bn-open .dn{color:var(--green-text)} .bn-open .up{color:var(--red-text)}
  .bn-open .flat{color:var(--text-muted);font-weight:400}
/* the labels line up with the name: the picture's fixed 36 px and the row's gap (Q10: the
   picture keeps its size at 200%, where 3.35rem put them 37 px right of the name) */
.bn-row .meta{display:flex;flex-wrap:wrap;gap:.3rem .4rem;align-items:center;
  padding:.5rem 0 0 calc(36px + .75rem);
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
/* one box size and place for every number: a $ before it and a % after it take the same slots
   (C14: the $ box sat offset from the % boxes above it) */
.bn-num .in{display:inline-grid;grid-template-columns:1ch 7rem 1ch;align-items:center;gap:.3rem;
  font-weight:700}
.bn-num .in .pre{grid-column:1}.bn-num .in input{grid-column:2;
  width:100%}.bn-num .in > span:last-child{grid-column:3}
/* a box with no $ before it starts at its own edge: under its label (large text, a phone) it
   lines up with the label, not one empty slot in (loop pass 4, settled item 41); beside its label
   every box still ends at one line, the % after it in the slot the $ box keeps empty */
.bn-num .in:not(:has(> .pre:not(:empty))){grid-template-columns:7rem 1ch}
.bn-num .in > .pre:empty{display:none}
.bn-num .in:not(:has(> .pre:not(:empty))) input{grid-column:1}
.bn-num .in:not(:has(> .pre:not(:empty))) > span:last-child{grid-column:2}
.bn-num input{width:7rem;min-height:var(--ctl);text-align:right}
.bn-choice{border:0;margin:0 0 .5rem;padding:0;display:flex;flex-direction:column;gap:.25rem}
.bn-choice label{display:flex;gap:.6rem;align-items:flex-start;min-height:var(--ctl);padding:.35rem 0}
.bn-choice small{display:block;color:var(--text-muted)}
.bn-own{display:flex;flex-direction:column;gap:.5rem}
.bn-own[hidden]{display:none}
.bn-example{background:var(--surface-2);border-radius:10px;padding:.65rem .85rem;margin:.5rem 0 0;
  font-variant-numeric:tabular-nums}
.bn-example:empty{display:none}
/* settings: the standard's narrow column (render(main_class='ui-narrow')), all of it */
.yhub.bn-set{max-width:none}
.bn-set .ui-head{margin-bottom:1rem}
.bn-set .ygrp.bn-keep{display:block}  /* a group of fields, no rows: the empty-group rule would hide it */
.bn-set .bn-fields{display:flex;flex-direction:column;gap:.75rem;padding:.9rem 1rem}
.bn-set .bn-fields .ui-hint{margin:0}
/* a form's Save at its row's right end, as Admin settings and Deck settings have it (owner's pass-4
   answer Q14; it started the row since C5 of the 0.7.48 round 2) */
.bn-save{display:flex;justify-content:flex-end}
/* a phone: the page's main action takes the row, as every form's does */
@media (max-width:599.98px){ .bn-save .primary{flex:1 1 100%} }
/* the split view needs room for the words, not only pixels: the queries are on the page's width
   in its own text size (.bn-wrap), so 200% text on an open Fold gets the phone's one column */
.bn-wrap{container:bn / inline-size}
/* a phone: the library, or the list once one is picked */
@container bn (max-width:63.99em){
  .bn.picked .bn-lib{display:none}
  .bn:not(.picked) .bn-main{display:none}
  /* one column: the standard's narrow centred column, as the Account page (an open Fold too) */
  .bn-wrap > .bn{max-width:44rem;margin-inline:auto}
}
/* a wide screen: the library beside the list (split view), the list centred in the space left.
   From 64em (896 px): an open Fold (876 px of page) keeps the one narrow column (UI-STANDARD Page
   column; loop pass 4, A42: it was split at 56em) */
@container bn (min-width:64em){
  .bn{grid-template-columns:minmax(0,min(22rem,40%)) minmax(0,1fr);gap:clamp(1rem,3vw,2rem)}
  .bn-top .bn-up{display:none}
  /* "Binder" over both; a picked view's title over its list, the library beside them */
  .bn > .bn-top{grid-column:1 / -1}
  /* the title's row is as tall as the title: the library beside it spans both rows, and its
     height was shared into the first one (0.7.48: a 110 px hole under the title) */
  .bn.picked{grid-template-rows:auto 1fr}
  .bn.picked > .bn-top{grid-column:2;grid-row:1;max-width:60rem}
  .bn.picked > .bn-lib{grid-column:1;grid-row:1 / span 2}
  .bn.picked > .bn-main{grid-column:2;grid-row:2;align-self:start}
  .bn-main{max-width:60rem}
  .bn-row{grid-template-columns:minmax(0,1fr)}
  .bn-row .meta{padding-left:3.35rem}
}
@container bn (min-width:68em){
  .bn-row{grid-template-columns:minmax(0,1fr) minmax(0,.9fr);align-items:center}
  .bn.selecting .bn-row{grid-template-columns:auto minmax(0,1fr) minmax(0,.9fr)}
  .bn-row .tick{grid-row:auto}
  .bn-row .meta{padding:0}
  .bn-open{grid-template-columns:auto minmax(0,1fr) auto}
  .bn-open .pr{order:3}
}
"""


def add_binder_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings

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
            # deck.css carries the card viewer's own styles (the dialog, its bottom sheet on phones)
            head_extra=f"{stylesheet_link('deck.css')}<style>{account_hub.HUB_CSS}{CSS}</style>"
            "<script src='/static/cardview.js' defer></script>"
            "<script src='/static/binder.js' defer></script>",
            sub=sub,
        )

    def notice_of(sub: str, qp: Any, csrf: str, back: str) -> str:
        ok, err = qp.get("ok") or "", qp.get("err") or ""
        # a bulk change the Binder's own form made (Tag on Archidekt, Remove from binder)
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
        if ("{l}" in OK_WORDS[ok] and name is None) or ("{n}" in OK_WORDS[ok] and not n):
            return ""  # words that are no longer kept (or never were): no notice rather than a half one
        text = OK_WORDS[ok].format(n=n, l=f"“{name or ''}”")
        undo = qp.get("undo") or ""
        btn = (
            f" <form method='post' action='{PATH}' class='inline'><input type='hidden' name='csrf'"
            f" value='{esc(csrf)}'>"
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
        if svc is None:  # watchlists off: the Binder is the Archidekt collection page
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
        if qp.get("part") == "rows":  # Load more: the next rows only
            body = "".join(row_html(r) for r in shown[start : start + binder_library.PAGE])
            left = max(0, len(shown) - start - binder_library.PAGE)
            return HTMLResponse(body, headers={**NO_STORE, "X-More": str(left)})
        tags = sorted({t for r in rows for t in r["tags"]}, key=str.casefold)
        lists = svc.lists(sub)
        defaults = svc.defaults_of(sub)
        back = view.href()
        main = main_html(
            view,
            shown,
            seg,
            total_value=binder_library.value(shown),
            start=start,
            tags=tags,
            notice=notice_of(sub, qp, csrf, back),
            csrf=csrf,
        )
        # the page's title, the standard head: "Binder" over the library, or the picked view's
        # name over its list with the way back to the library (a wide screen shows the library
        # beside the list, so the way back is not drawn there)
        head = (
            ui.back_link("Binder", PATH, cls="bn-up")
            + ui.page_head(view.title(), actions_html=list_menu_html(view)).replace(
                "<h1>", "<h1 id='bn-title'>", 1
            )
            if view.picked
            else ui.page_head(TITLE)
        )
        body = (
            f"<div class='bn-wrap'>"
            f"<div class='bn{' picked' if view.picked else ''}' data-csrf='{esc(csrf)}' "
            f"data-floor='{defaults.get('floor') or 0:g}'><div class='bn-top'>{head}</div>"
            + library_html(
                view,
                binder_library.counts(rows),
                lists,
                binder_library.list_counts(rows),
                decks=len(svc.watched_decks(sub)),
                defaults=defaults,
            )
            + main
            + boxes_html(view, lists, defaults, csrf, tags)
            + "</div></div>"
        )
        return page(f"{TITLE}: {view.title()}" if view.picked else TITLE, body, sub=sub, sid=sid)

    def done(
        back: str, ok: str, sub: str, n: int | None = None, name: str = "", undo: str = ""
    ) -> RedirectResponse:
        if not back.startswith(PATH):
            back = PATH
        more = {
            "n": str(n) if n is not None else "",
            "m": _keep_note(sub, name) if name else "",
            "undo": undo,
        }
        q = urlencode({"ok": ok, **{k: v for k, v in more.items() if v}})
        return RedirectResponse(back + ("&" if "?" in back else "?") + q, status_code=303)

    def failed(back: str, message: str, sub: str = "") -> RedirectResponse:
        if not back.startswith(PATH):
            back = PATH
        # signed out or a stale form: the page's own words for a failure, nothing kept
        q = urlencode({"err": "1", **({"m": _keep_note(sub, message)} if sub else {})})
        return RedirectResponse(back + ("&" if "?" in back else "?") + q, status_code=303)

    def picked(data: dict[str, list[str]], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        keys = set((data.get("keys") or [""])[0].split())
        return [r for r in rows if r["key"] in keys]

    @server.custom_route(PATH, methods=["POST"], include_in_schema=False)
    async def binder_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, PATH)
        svc = getattr(state, "prices", None)
        if svc is None:
            return RedirectResponse("/collection", status_code=303)
        raw = await read_limited(request, MAX_FORM)
        fields = parse_qs((raw or b"").decode("utf-8", "replace"))
        data = {k: v[0] for k, v in fields.items()}
        back = (data.get("back") or PATH)[:600]
        if raw is None or not csrf_form_ok(s, sid, data):
            return failed(back, "This form expired. Reload the page and try again.", sub)
        action = data.get("action", "")
        try:
            if action == "undo":
                hit = _take_undo(sub, data.get("token", ""))
                if hit is None:
                    return failed(back, "That Undo is no longer available.", sub)
                kind, payload = hit
                if kind == "state":
                    svc.restore_watch_state(sub, payload["watches"])
                    for name, items in payload.get("owned", {}).items():
                        svc.put_owned_in_list(sub, items, name)
                elif kind == "watch":
                    svc.stop_watching(sub, payload)
                elif kind == "unwatch":
                    svc.rewatch(sub, payload)
                return done(back, "undone", sub)
            if action in ("newlist", "rename", "delete"):
                if action == "newlist":
                    name = svc.create_list(sub, data.get("name", ""))
                    return done(PATH + "?" + urlencode({"list": name}), "newlist", sub, name=name)
                if action == "rename":
                    name = svc.rename_list(sub, data.get("name", ""), data.get("new_name", ""))
                    return done(PATH + "?" + urlencode({"list": name}), "renamed", sub, name=name)
                name = data.get("name", "")
                svc.delete_list(sub, name)
                return done(PATH, "deleted", sub, name=name)
            rows = picked(fields, binder_library.all_rows(svc, sub))
            if not rows:
                return failed(back, "Select at least one card first.", sub)
            watched = [r["watch_id"] for r in rows if r["watch_id"]]
            if action == "alerts":
                if not watched:
                    return failed(back, "None of those cards is watched yet. Watch them first.", sub)
                before = svc.watch_state(sub, watched)
                if data.get("mode") == "own":
                    svc.set_alerts_many(
                        sub,
                        watched,
                        drop=data.get("alert_drop") or None,
                        rise=data.get("alert_rise") or None,
                        pct=data.get("alert_pct") or None,
                    )
                    word = "alerts"
                else:
                    svc.use_defaults_many(sub, watched)
                    word = "defaults"
                token = _keep_undo(sub, "state", {"watches": before})
                return done(back, word, sub, n=len(watched), undo=token)
            if action == "list":
                name = prices.clean_list_name(data.get("new_list") or data.get("list") or "")
                before = svc.watch_state(sub, watched) if watched else []
                owned_only = [r for r in rows if not r["watch_id"] and r["scryfall_id"]]
                was: dict[str, list[dict[str, Any]]] = {}
                for r in owned_only:
                    was.setdefault(r["list"], []).append(
                        {"scryfall_id": r["scryfall_id"], "finish": r["finish"], "name": r["name"]}
                    )
                if watched:
                    svc.move_to_list(sub, watched, name)
                if owned_only:
                    svc.put_owned_in_list(sub, [x for xs in was.values() for x in xs], name)
                token = _keep_undo(sub, "state", {"watches": before, "owned": was})
                n = len(watched) + len(owned_only)
                return done(back, "list" if name else "nolist", sub, n=n, name=name, undo=token)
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
                made = svc.watch_printings(sub, items)
                token = _keep_undo(sub, "watch", made)
                return done(back, "watch", sub, n=len(made), undo=token)
            if action == "unwatch":
                if not watched:
                    return failed(back, "None of those cards is watched.", sub)
                token, gone = svc.stop_watching(sub, watched)
                keep = _keep_undo(sub, "unwatch", token)
                return done(back, "unwatch", sub, n=len(gone), undo=keep)
            return failed(back, "Choose what to do with the selected cards.", sub)
        except DeckError as exc:
            return failed(back, str(exc), sub)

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
            n = _count(qp.get("n"))
            notice = ui.notice(
                OK_WORDS["settings"].format(n=n) if n else "Price alert defaults saved.", "ok", role="status"
            )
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
        data = {k: v[0] for k, v in parse_qs((raw or b"").decode("utf-8", "replace")).items()}
        if raw is None or not csrf_form_ok(s, sid, data):
            return RedirectResponse(SETTINGS + "?err=1", 303)  # the page's own words: not saved
        try:
            values = prices._alerts(
                data.get("alert_pct"), None, None, data.get("alert_drop"), data.get("alert_rise")
            )
            kept = {k: v for k, v in zip(prices.ALERT_KINDS, values, strict=True) if v is not None}
            floor = (data.get("alert_floor") or "").strip().lstrip("$")
            if floor:
                try:
                    f = round(float(floor), 2)
                except ValueError as exc:
                    raise DeckError("invalid", "The smallest move must be an amount, such as 0.50.") from exc
                if not 0 <= f <= 1000:
                    raise DeckError("invalid", "The smallest move must be from 0 to 1,000.")
                if f > 0:
                    kept["floor"] = f
            # the above and below prices are a card's own (they make no sense as one for every card)
            had = svc.defaults_of(sub)
            kept.update({k: had[k] for k in ("above", "below") if had.get(k) is not None})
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
