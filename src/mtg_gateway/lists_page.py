from __future__ import annotations

import json
import re
import secrets
import time
from types import SimpleNamespace
from typing import Any, NamedTuple
from urllib.parse import parse_qs, quote, urlencode

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import (
    account_hub,
    account_lists,
    collection_tags,
    companion_settings,
    custom_pictures,
    list_undo,
    modes,
    page_read,
    proposals_view,
    theme,
    ui,
)
from .archidekt import no_retry, tag_colour
from .busy import busy_json_response, busy_response, held_html, same_url
from .collection import CollectionError, row_out
from .companion import DECK_CSP
from .deckpage import image_url
from .decks import DeckError, current_client, own_snapshot, reloading
from .digits import is_digits
from .pages import (
    BROWSER_CLIENT_ID,
    TOO_BIG,
    _csrf,
    browser_session,
    limited_form,
    login_redirect_here,
    read_limited,
)
from .saves import Answers, Forms, form_number
from .theme import WIDEST_PHONE_EM, enlarged, esc, icon, stack_css
from .watch_undo import keep_note, read_note

PAGE = "/lists"
HUB = "/collection/lists"
TITLE = "Archidekt lists"
WANTS = "/collection/wants"
WANTS_TITLE = "Binder: Pinned cards"
WANTS_SUB = "Cards you pinned on Archidekt, with a note and the copies you want."
PIN_FROM = "Pin from a card's menu."
HUB_SUB = "The lists that shape your decks on Archidekt."
KEPT_NOTE = "<p class='ui-hint lp-kept'>A copy from before each change is kept under History.</p>"
PURPOSE = {
    "templates": "Categories you can add to any deck in one press. Once added, the deck's copy and the "
    "template are not linked.",
    "defaults": "When you add one of these cards to a deck, it goes into these categories; "
    "★ is the main one.",
    "pins": WANTS_SUB,
    "custom": "Cards you made on Archidekt. Deleting one blanks it in every deck that has it.",
}
MORE = {
    "defaults": "Change or clear them here. Choices come from your category templates.",
    "tags": "A card keeps the name and color it was tagged with, so changes here don't reach cards already "
    "tagged.",
    "btags": "Tick them in a card's Details, and filter your binder by one.",
}
LISTS_CSP = DECK_CSP.replace("img-src 'self'", "img-src 'self' blob:")
PICTURE_BODY_LIMIT = account_lists.PICTURE_MAX_BYTES + 64_000


class Tab(NamedTuple):
    slug: str
    label: str
    kind: str


TABS = (
    Tab("templates", "Category templates", "templates"),
    Tab("defaults", "Default categories", "default_categories"),
    Tab("tags", "Color tags", "color_tags"),
    Tab("pins", "Pinned cards", "pins"),
    Tab("custom", "Custom cards", "custom_cards"),
    Tab("btags", "Binder tags", "collection_tags"),
)
BY_SLUG = {t.slug: t for t in TABS}
PINS = BY_SLUG["pins"]
ACCOUNT_TABS = tuple(t for t in TABS if t is not PINS)
TAB_ICONS = {
    "templates": "layers",
    "defaults": "list",
    "tags": "tag",
    "pins": "bookmark",
    "custom": "image",
    "btags": "tag",
}
FLAGS = (
    ("in_deck", "In deck", "Counts in the deck"),
    ("in_price", "In price", "Counts in the price"),
    ("premier", "Premier", "Premier (commander zone)"),
)
HIST_TAIL = " is kept under History, and the result is read back to check."
NOTICES = {
    "undone": "Undone. The deck is back as it was before that change.",
    "list_undone": "Undone. “{name}” is as it was.",
    "list_part": "Undone for “{name}”.",
    "template_part": "“{name}” exists again, but it is not yet a default category on every card that had it. "
    "Undo puts it on the others.",
    "template_unknown": "“{name}” exists again. Your default categories could not be read before it was "
    "deleted, so the cards that had it don't have it back.",
    "btag_undone": "Undone. “{name}” is back, on every entry of your binder that had it.",
    "btag_part": "“{name}” exists again, but not yet on every entry that had it. Undo puts it on the others.",
    "btag_unknown": "“{name}” exists again. Your binder could not be read before it was deleted, so the "
    "entries that had it don't have it back.",
    "custom_undone": "“{name}” is in your custom cards again. Decks that had it keep the blank card.",
    "custom_undone_picture": "“{name}” is in your custom cards again, without its picture: upload that again."
    " Decks that had it keep the blank card.",
    "template_created": "Template created on Archidekt and read back.",
    "template_saved": "Template saved on Archidekt and read back.",
    "template_deleted": "Deleted “{name}” on Archidekt.",
    "defaults_saved": "Default categories for “{name}” saved on Archidekt and read back.",
    "defaults_cleared": "Cleared on Archidekt.",
    "tag_created": "Color tag created on Archidekt and read back.",
    "tag_saved": "Color tag saved on Archidekt and read back.",
    "tag_deleted": "Deleted “{name}” on Archidekt.",
    "btag_created": "Binder tag created on Archidekt and read back.",
    "btag_saved": "Binder tag saved on Archidekt and read back.",
    "btag_deleted": "Deleted “{name}” on Archidekt. The entries that had it keep everything else.",
    "pin_saved": "Saved on Archidekt.",
    "pinned": "Pinned “{name}” on Archidekt.",
    "pin_removed": "Pin removed on Archidekt.",
    "pins_removed": "All pins removed on Archidekt.",
    "card_created": "Custom card created on Archidekt and read back.",
    "card_saved": "Custom card saved on Archidekt and read back.",
    "card_deleted": "Deleted “{name}” on Archidekt.",
    "card_added": "Added “{name}” to the deck on Archidekt and read back.",
    "template_added": "Added the category “{name}” to the deck on Archidekt and read back.",
    "picture_saved": "Picture saved on Archidekt and read back.",
}
RESTARTED = (
    "The gateway started again after this page was opened, so it is not known whether this was saved "
    "already. Nothing was saved now: look at the list, then send it again."
)
UNCONFIRMED = (
    "Sent to Archidekt, but the read-back didn't confirm every change. "
    "See Technical details on the review page."
)
CUSTOM_FACE_FIELDS = (
    ("Name", "n", "", 200, ""),
    ("Mana cost", "m", "{2}{G}", 200, ""),
    ("Types", "t", "Creature", 200, ""),
    ("Subtypes", "st", "Advisor", 200, ""),
    ("Supertypes", "su", "Legendary", 200, ""),
    ("Power", "p", "", 20, ""),
    ("Toughness", "tg", "", 20, ""),
    ("Loyalty", "l", "", 20, ""),
    ("Artist", "a", "", 200, ""),
)
FACE_KEYS = {
    "n": "Name",
    "m": "ManaCost",
    "t": "Types",
    "st": "SubTypes",
    "su": "SuperTypes",
    "x": "Text",
    "p": "Power",
    "tg": "Toughness",
    "l": "Loyalty",
    "a": "ArtistName",
}
_MANA = re.compile(r"\{([^{}]+)\}")
_ID = re.compile(r"[0-9]{1,12}")


def tab_href(slug: str, **params: Any) -> str:
    q = {k: v for k, v in params.items() if v not in (None, "", 0, False)}
    base = WANTS if slug == "pins" else f"{PAGE}/{slug}"
    return base + (f"?{urlencode(q)}" if q else "")


def post_href(slug: str, query: str = "") -> str:
    return f"{PAGE}/{slug}" + (f"?{urlencode({'q': query})}" if query else "")


def _sent_in(csrf: str) -> str:
    return f"<input type='hidden' name='csrf' value='{esc(csrf)}'>{form_number()}"


UNDO_KEEP = 15 * 60
_UNDOS: dict[str, tuple[str, str, dict[str, Any], str, float]] = {}


def keep_undo(sub: str, slug: str, change: dict[str, Any], name: str) -> str:
    now = time.time()
    for t in [t for t, v in _UNDOS.items() if v[4] <= now]:
        _UNDOS.pop(t, None)
    if len(_UNDOS) > 10_000:
        _UNDOS.clear()
    token = secrets.token_urlsafe(18)
    _UNDOS[token] = (sub, slug, change, name, now + UNDO_KEEP)
    return token


def take_undo(sub: str, slug: str, token: str) -> tuple[dict[str, Any], str] | None:
    kept = _UNDOS.pop(str(token or ""), None)
    if kept is None or kept[0] != sub or kept[1] != slug or kept[4] <= time.time():
        return None
    return kept[2], kept[3]


def keep_undo_again(token: str, sub: str, slug: str, kept: tuple[dict[str, Any], str]) -> None:
    _UNDOS[token] = (sub, slug, kept[0], kept[1], time.time() + UNDO_KEEP)


def _given(before: dict[str, Any]) -> dict[str, Any]:
    fields = list_undo.shown("custom_cards", before)
    return {
        k: v
        for k, v in fields.items()
        if k not in account_lists.PICTURE_FIELDS and not (k == "cmc" and v is None)
    }


def reverse_of(slug: str, op: dict[str, Any], before: dict[str, Any] | None) -> dict[str, Any] | None:
    did, kind = op.get("op"), BY_SLUG[slug].kind
    name = str(op.get("name") or "")
    if did in ("set", "clear"):
        was = {"categories": (before or {}).get("categories") or []}
        made = {"categories": op.get("categories") or []}
        return {
            "op": "back",
            "id": op.get("oracle_id"),
            "was": list_undo.shown(kind, was),
            "made": list_undo.shown(kind, made),
        }
    if did == "edit":
        was = op.get("was") or before or {}
        if slug == "pins" and (
            op.get("set_code")
            or ("card_id" in op and op["card_id"] != was.get("card_id"))
            or (op.get("finish") and op["finish"] != was.get("finish"))
        ):
            return None
        return {
            "op": "back",
            "id": op.get("id"),
            "was": list_undo.shown(kind, was),
            "made": list_undo.sent(kind, op),
        }
    if did == "create":
        return {"op": "delete", "name": name, "made": list_undo.sent(kind, op)}
    if not before:
        return None
    if did == "delete" and slug == "templates":
        flags = {k: bool(before.get(k)) for k, _w, _l in FLAGS}
        return {"op": "create", "name": before["name"], **flags, "item": list_undo.whole(kind, before)}
    if did == "delete" and slug == "btags":
        return {"op": "create", "name": before["name"], "color": before.get("color") or None}
    if did == "delete" and slug == "tags":
        again = {"op": "create", "name": before["name"], "color": before.get("color") or None}
        return {**again, "item": list_undo.whole(kind, before)}
    if did == "delete" and slug == "custom":
        had = {k: before[k] for k in account_lists.PICTURE_FIELDS if before.get(k)}
        again = {"op": "create", "fields": _given(before), "item": list_undo.whole(kind, before)}
        return {**again, **({"pictures": had} if had else {})}
    if did == "unpin":
        out = {"op": "pin", "card": before.get("name") or "", "item": list_undo.whole(kind, before)}
        if before.get("set_code"):
            out["set_code"] = before["set_code"]
            out["collector_number"] = before.get("collector_number") or ""
        if (before.get("finish") or "").lower() in ("foil", "etched"):
            out["finish"] = before["finish"].capitalize()
        if before.get("quantity"):
            out["quantity"] = int(before["quantity"])
        if before.get("notes"):
            out["notes"] = before["notes"]
        return out
    return None


def notice_text(code: str, name: str = "") -> str:
    text = NOTICES.get(code, "")
    return text.replace("{name}", name) if text else ""


def cmc_of(cost: str) -> float:
    total = 0.0
    for sym in _MANA.findall(cost or ""):
        parts = [p.strip().upper() for p in sym.split("/")]
        best = 0.0
        for p in parts:
            if is_digits(p):
                best = max(best, float(p))
            elif p in ("X", "Y", "Z", "P", "S", ""):
                best = max(best, 0.0)
            elif re.fullmatch(r"[0-9]+(\.[0-9]+)?", p):
                best = max(best, float(p))
            else:
                best = max(best, 1.0)
        total += best
    return int(total) if total == int(total) else total


def hist(what: str) -> str:
    return f"<p class='muted small lp-hist'>{icon('history')} {esc(what)}{HIST_TAIL}</p>"


def warn(lead: str, rest: str) -> str:
    return ui.notice(
        f"<b>{esc(lead)}</b> {esc(rest)}" if lead else esc(rest), "warn", html=True, cls="lp-warn"
    )


def counter(for_id: str, n: int, limit: int) -> str:
    return (
        f"<div class='lp-under'><span></span><span class='muted small' id='{esc(for_id)}-c' data-counter"
        f" aria-live='polite'>{ui.counted(n, limit)}</span></div>"
    )


def text_field(
    fid: str,
    name: str,
    label: str,
    value: str = "",
    *,
    limit: int | None = None,
    placeholder: str = "",
    required: bool = False,
    cls: str = "",
) -> str:
    extra = (f" maxlength='{limit}'" if limit else "") + (" required" if required else "")
    ph = f" placeholder='{esc(placeholder)}'" if placeholder else ""
    counted = f" data-count='{esc(fid)}-c'" if limit else ""
    return (
        f"<div class='field{(' ' + cls) if cls else ''}'><label for='{esc(fid)}'>{esc(label)}</label>"
        f"<input id='{esc(fid)}' type='text' name='{esc(name)}' value='{esc(value)}' autocomplete='off'"
        f"{extra}{ph}{counted}></div>" + (counter(fid, len(value), limit) if limit else "")
    )


def switch(name: str, label: str, on: bool, *, fid: str = "") -> str:
    i = f" id='{esc(fid)}'" if fid else ""
    words = f"<span id='{esc(fid)}-l'>{esc(label)}</span>" if fid else esc(label)
    return (
        f"<label class='switch lp-switch'><input{i} type='checkbox' name='{esc(name)}' value='1'"
        f"{' checked' if on else ''}><span class='track' aria-hidden='true'></span>{words}</label>"
    )


def kebab_menu(name: str, items: list[tuple[str, str, str, dict[str, str]] | None]) -> str:
    out = []
    for it in items:
        if it is None:
            out.append("<div class='sep'></div>")
            continue
        text, ic, href, attrs = it
        a = "".join(f" {k}='{esc(v)}'" for k, v in attrs.items())
        out.append(f"<a href='{esc(href)}' data-icon='{esc(ic)}'{a}>{icon(ic)}{esc(text)}</a>")
    return (
        f"<span class='act'><details class='dd rowmenu lp-dd'><summary class='kebab' aria-label='Menu for "
        f"{esc(name)}' title='Menu' aria-haspopup='menu'>{icon('more')}</summary>"
        f"<div class='menu'><div class='head'>{esc(name)}</div>{''.join(out)}</div></details></span>"
    )


FILTER_NOTE = "<p class='sr-only' data-filter-count role='status' aria-live='polite'></p>"


def row_attrs(kind: str, name: str, data: dict[str, Any]) -> str:
    return (
        f"class='tr' data-kind='{esc(kind)}' data-name='{esc(name)}' data-row='{esc(json.dumps(data))}' "
        "tabindex='0'"
    )


def box_note(error: str) -> str:
    return f"<p class='notice error boxnote' role='alert'>{esc(error)}</p>" if error else ""


COUNTS_API = PAGE + "/api/counts"


def tab_page_of(tab: Tab) -> str:
    return WANTS if tab is PINS else f"{PAGE}/{tab.slug}"


def tabs_html(current: str, counts: dict[str, int]) -> str:
    out = []
    for t in TABS:
        n = counts.get(t.kind)
        cur = " aria-current='page'" if t.slug == current else ""
        num = f"<span class='n'>{n:,}</span>" if n is not None else ""
        out.append(f"<a href='{tab_page_of(t)}'{cur}>{esc(t.label)}{num}</a>")
    missing = any(counts.get(t.kind) is None for t in TABS)
    fill = f" data-counts='{COUNTS_API}'" if missing else ""
    return f"<nav class='hubseg adm-nav lp-tabs' aria-label='Lists'{fill}>{''.join(out)}</nav>"


def crumbs_html(tab: Tab) -> str:
    return (
        f"<nav class='crumbs' aria-label='You are in'>{ui.cap_link('Lists', HUB, icon_name='list')}"
        f"<span aria-hidden='true'>›</span><span>{esc(tab.label)}</span></nav>"
    )


def hub_html(
    counts: dict[str, int],
    *,
    q: str = "",
) -> str:
    needle = q.strip().casefold()
    rows = []
    for t in TABS:
        if needle and needle not in t.label.casefold():
            continue
        n = counts.get(t.kind)
        val = f"<span class='val'>{n:,}</span>" if n is not None else "<span class='val'></span>"
        rows.append(
            f"<a class='yrow' href='{tab_page_of(t)}' data-q='{esc(t.label.casefold())}'>"
            f"{icon(TAB_ICONS[t.slug])}"
            f"<span class='lbl'>{esc(t.label)}"
            f"</span>{val}<span class='ch'>{icon('chev')}</span></a>"
        )
    missing = any(counts.get(t.kind) is None for t in TABS)
    fill = f" data-counts='{COUNTS_API}'" if missing else ""
    tools = ui.toolbar(HUB, search_label="Find a list", placeholder="List name|Name|", q=q)
    tools += "<p class='muted small lp-count' data-filter-count aria-live='polite'></p>"
    arch = (
        f"<section class='ygrp'{' hidden' if not rows else ''}><h2 class='ui-group'>Your Archidekt lists</h2>"
        f"<div class='rows lp-hubrows'{fill}>{''.join(rows)}</div></section>"
    )
    return (
        f"<div class='lp-col'>{tools}<div class='yhub lp-hub'><div class='ycols'><div class='ycol'>{arch}"
        "</div></div></div></div>"
    )


HUB_CSS = """

.lp-col{max-width:none;margin:0}.lp-hub{max-width:none;margin:0}

.lp-hub .ygrp[hidden],.lp-hub .yrow[hidden]{display:none}
.lp-count{margin:-.25rem 0 .5rem}.lp-count:empty{display:none}
.lp-hub .ygrp .yrow .val:empty{display:none}
"""


def name_search(href: str, q: str = "") -> str:
    return ui.toolbar(href, search_label="Search by name", placeholder="Name|", q=q) + FILTER_NOTE


def list_head(title: str, count_html: str, actions_html: str = "") -> str:
    acts = f"<span class='acts'>{actions_html}</span>" if actions_html else ""
    return (
        f"<div class='list-head'><h2>{esc(title)} <span class='ui-sub'>{count_html}</span></h2>{acts}</div>"
    )


def pin_clash(data: dict[str, str], now: dict[str, Any]) -> str:
    if "notes" not in data:
        return (
            f"Copies is {now.get('quantity')} now: an earlier press of yours or a change in another place "
            "was saved. Nothing was saved now."
        )
    note = " ".join(str(now.get("notes") or "").split())
    there = f"“{note[:40]}{'…' if note[40:] else ''}”" if note else "empty"
    return f"The note is now {there}. What you typed is still here: save again to use it."


def count_of(n: int, one: str) -> str:
    return f"{n:,} {one}{'' if n == 1 else 's'}"


def top_html(tab: Tab, count_html: str = "", actions_html: str = "", after: str = "", how: str = "") -> str:
    words = PURPOSE.get(tab.slug) or TAG_WORDS[tab.slug]["purpose"]
    words = f"{words} {how}".strip()
    purpose = f"<p class='ui-sub'>{esc(words)}</p>"
    if not theme.WATCHLISTS:
        return (
            ui.binder_head(HUB, f"Binder: {tab.label}")
            + crumbs_html(tab)
            + after
            + list_head(tab.label, count_html.rpartition(" ")[0], actions_html)
            + purpose
        )
    return (
        ui.back_link(TITLE, HUB)
        + ui.page_head(TITLE, words, actions_html=actions_html, count_html=count_html, cls="bnhead lp-head")
        + after
    )


def thumb(uid: str, name: str) -> str:
    src = image_url(uid, "small") if uid else None
    if src:
        return f"<img class='lp-thumb' src='{esc(src)}' alt='' loading='lazy' width='34' height='47'>"
    return "<span class='lp-thumb' aria-hidden='true'></span>"


def chip(name: str, main: bool) -> str:
    star = "<span class='star' aria-hidden='true'>★</span>" if main else ""
    return f"<span class='lp-chip{' main' if main else ''}'>{star}<span class='nm'>{esc(name)}</span></span>"


def templates_rows(items: list[dict[str, Any]]) -> str:
    out = []
    for t in items:
        name = t["name"]
        on = [w for k, w, _l in FLAGS if t[k]]
        lbls = "".join(
            ui.label(w, "green", "check") if t[k] else ui.label(w, "grey", "x") for k, w, _l in FLAGS
        )
        slug = "templates"
        menu = kebab_menu(
            name,
            [
                ("Edit…", "edit", tab_href(slug, edit=t["id"]), {"data-box": "tpl-box", "data-mode": "edit"}),
                ("Add to a deck…", "plus", tab_href(slug, add=t["id"]), {"data-box": "tpl-deck"}),
                None,
                (
                    "Delete…",
                    "trash",
                    tab_href(slug, delete=t["id"]),
                    {"class": "danger", "data-box": "tpl-del"},
                ),
            ],
        )
        out.append(
            f"<div {row_attrs('template', name, t)} data-q='{esc(name.casefold())}'>"
            f"<span class='title'><span class='t'>{esc(name)}</span>"
            f"<span class='sm-only'>{esc(' · '.join(on) or 'Not in deck or price')}</span></span>"
            + ui.cell("Flags", lbls, cls="sm-hide flags")
            + f"{menu}</div>"
        )
    return "".join(out)


def template_deck_box(csrf: str, st: dict[str, Any]) -> str:
    name = (st.get("values") or {}).get("name", "")
    rows = st.get("decks") or []
    picked = (st.get("values") or {}).get("deck", "")
    opts = "".join(
        f"<option value='{esc(str(d['id']))}'{' selected' if str(d['id']) == picked else ''}>{esc(d['name'])}"
        "</option>"
        for d in rows
    )
    body = (
        box_note(st.get("error", "")) + f"<form id='tpl-deck-f' method='post' action='{PAGE}/templates'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        f"value='add_to_deck'><input type='hidden' name='was_name' value='{esc(name)}'>"
        "<div class='field'><label for='tpl-deck-sel'>Deck</label><span class='sel'>"
        f"<select id='tpl-deck-sel' name='deck' required data-src='/api/decks/mine'>{opts}</select></span>"
        "</div></form>"
        "<p class='muted small'>The deck gets a category with this name and these flags at once, "
        "with Undo, as Deck settings › Categories › Add template does. A Premier or Not in deck "
        "template opens on its review page first, as it changes which cards count.</p>"
    )
    return ui.box(
        "tpl-deck",
        f"Add “{name}” to a deck",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Add category", kind="primary", form="tpl-deck-f", icon_name="plus"),
        ],
        open=bool(st),
        close_href=f"{PAGE}/templates",
        cls="lp-box",
    ).replace("<div class='ui-box", "<div data-t='Add “{name}” to a deck' class='ui-box", 1)


def templates_tab(got: dict[str, Any], csrf: str, box: dict[str, Any], after: str = "") -> str:
    items = got["items"]
    head = top_html(
        BY_SLUG["templates"],
        count_of(len(items), "template"),
        ui.box_opener(
            "New template", tab_href("templates", new=1), "tpl-box", kind="primary", icon_name="plus"
        ),
        after,
    )
    table = (
        ui.table_open(
            "minmax(0,1.6fr) minmax(0,2.4fr) var(--ctl-icon)",
            "minmax(0,1fr) minmax(0,1.6fr) var(--ctl-icon)",
            "minmax(0,1fr) var(--ctl-icon)",
            cls="lp-tbl lp-tpl stk",
            label="Category templates",
        )
        + ui.table_header([ui.Column("Template"), ui.Column("Flags", "sm-hide"), ui.Column("")])
        + templates_rows(items)
        + "</div>"
        if items
        else ui.empty("No category templates yet", "Make one with New template, then add it to any deck.")
    )
    return (
        head
        + (name_search(tab_href("templates")) if items else "")
        + table
        + template_box(csrf, box if box.get("box") == "tpl-box" else {})
        + template_delete_box(csrf, box if box.get("box") == "tpl-del" else {})
        + template_deck_box(csrf, box if box.get("box") == "tpl-deck" else {})
    )


def template_box(csrf: str, st: dict[str, Any]) -> str:
    v = st.get("values") or {}
    editing = st.get("mode") == "edit"
    name = v.get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='tpl-f' method='post' action='{PAGE}/templates'>"
        f"{_sent_in(csrf)}"
        f"<input type='hidden' name='action' value='{'edit' if editing else 'create'}'>"
        f"<input type='hidden' name='was_name' value='{esc(v.get('was_name', ''))}'>"
        f"{page_read.field(v.get('seen'))}"
        + text_field(
            "tpl-n",
            "name",
            "Name",
            name,
            limit=account_lists.TEMPLATE_NAME_MAX,
            placeholder="Ramp",
            required=True,
        )
        + "<div class='lp-switches'>"
        + "".join(
            switch(k, lab, v.get(k, k != "premier") if v else k != "premier", fid=f"tpl-{k}")
            for k, _w, lab in FLAGS
        )
        + "</div>"
        + f"<div data-edit-only{'' if editing else ' hidden'}>"
        + warn(
            "",
            "Cards with this name in their default categories follow the change. Cards already in decks "
            "don't change.",
        )
        + "</div>"
        + "<p class='muted small'>Once a template is added to a deck, the two are not linked: editing one "
        "doesn't change the other.</p>" + hist("A copy of your templates from just before") + "</form>"
    )
    return ui.box(
        "tpl-box",
        f"Edit “{name}”" if editing else "New category template",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Save template" if editing else "Create template",
                kind="primary",
                form="tpl-f",
                icon_name="check",
            ),
        ],
        open=bool(st),
        close_href=f"{PAGE}/templates",
        cls="lp-box",
    ).replace(
        "<div class='ui-box",
        "<div data-t-new='New category template' data-t-edit='Edit “{name}”' data-ok-new='Create template' "
        "data-ok-edit='Save template' class='ui-box",
        1,
    )


def template_delete_box(csrf: str, st: dict[str, Any]) -> str:
    name = (st.get("values") or {}).get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='tpl-del-f' method='post' action='{PAGE}/templates'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='delete'>"
        "<input type='hidden' name='confirmed' value='1'><input type='hidden' name='was_name' "
        f"value='{esc(name)}'></form>"
        + ui.notice(
            f"<b>“<span data-name>{esc(name)}</span>” is also removed from every card's default "
            "categories.</b> Cards already in decks keep their categories.",
            "warn",
            html=True,
            cls="lp-warn",
        )
        + hist("A copy of your templates and default categories from just before")
    )
    return ui.box(
        "tpl-del",
        f"Delete the template “{name}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button(f"Delete “{name}”", kind="danger-solid", form="tpl-del-f", icon_name="trash"),
        ],
        open=bool(st),
        close_href=f"{PAGE}/templates",
        cls="lp-box",
    ).replace(
        "<div class='ui-box",
        "<div data-t='Delete the template “{name}”?' data-ok='Delete “{name}”' class='ui-box",
        1,
    )


def defaults_rows(items: list[dict[str, Any]]) -> str:
    out = []
    for d in items:
        name = d["name"]
        cats = d["categories"]
        chips = "".join(chip(c, i == 0) for i, c in enumerate(cats))
        menu = kebab_menu(
            name,
            [
                (
                    "Change categories…",
                    "edit",
                    tab_href("defaults", edit=d["oracle_id"]),
                    {"data-box": "def-box"},
                ),
                None,
                (
                    "Clear…",
                    "x",
                    tab_href("defaults", clear=d["oracle_id"]),
                    {"class": "danger", "data-box": "def-clear"},
                ),
            ],
        )
        out.append(
            f"<div {row_attrs('default', name, d)} data-q='{esc(name.casefold())}'>"
            f"<span class='title'><span class='t'>{esc(name)}</span><span class='sm-only "
            f"flags'>{chips}</span></span>"
            + ui.cell("Default categories", chips, cls="sm-hide flags")
            + f"{menu}</div>"
        )
    return "".join(out)


def defaults_tab(got: dict[str, Any], csrf: str, box: dict[str, Any], q: str, after: str = "") -> str:
    items = got["items"]
    shown = [d for d in items if not q or q.casefold() in d["name"].casefold()]
    total = got["total"]
    page = got["page"]
    head = top_html(BY_SLUG["defaults"], count_of(total, "card"), "", after)
    rows = defaults_rows(shown)
    if not rows:
        rows = (
            "<div class='tr lp-empty'><span class='muted'>"
            + (
                "No card with default categories matches that name."
                if q
                else "No cards with default categories yet."
            )
            + "</span></div>"
        )
    table = (
        ui.table_open(
            "minmax(0,1.4fr) minmax(0,2.6fr) var(--ctl-icon)",
            "minmax(0,1fr) minmax(0,1.6fr) var(--ctl-icon)",
            "minmax(0,1fr) var(--ctl-icon)",
            cls="lp-tbl lp-def stk",
            label="Default categories",
        )
        + ui.table_header([ui.Column("Card"), ui.Column("Default categories", "sm-hide"), ui.Column("")])
        + rows
        + "</div>"
        if items or q
        else ui.empty(
            "No cards with default categories yet",
            "Set them from a card's menu on a deck, with Lock categories.",
        )
    )
    seen = min(total, page * account_lists.DEFAULT_PAGE_SIZE)
    more = (
        ui.load_more(
            tab_href("defaults", page=page + 1, q=q), text=f"Load more ({seen:,} of {total:,} shown)"
        )
        if got["more"]
        else (ui.load_more("", done=ui.all_shown(total, "")) if total else "")
    )
    return (
        head
        + (name_search(f"{PAGE}/defaults", q) if items or q else "")
        + table
        + more
        + defaults_box(csrf, got.get("templates") or [], box if box.get("box") == "def-box" else {})
        + defaults_clear_box(csrf, box if box.get("box") == "def-clear" else {})
    )


def defaults_box(csrf: str, templates: list[str], st: dict[str, Any]) -> str:
    v = st.get("values") or {}
    name = v.get("name", "")
    picked = list(v.get("categories") or [])
    rows = []
    for t in templates:
        on = t in picked
        main = bool(picked) and picked[0] == t
        rows.append(
            f"<label><input type='checkbox' name='cat' value='{esc(t)}'{' checked' if on else ''} "
            f"aria-label='{esc(t)}'>"
            f"<span>{esc(t)}</span><span class='main'><input type='radio' name='main' value='{esc(t)}'"
            f"{' checked' if main else ''} aria-label='Main category {esc(t)}'>"
            "<span class='star' aria-hidden='true'>★</span> Main</span></label>"
        )
    body = (
        box_note(st.get("error", "")) + f"<form id='def-f' method='post' action='{PAGE}/defaults'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='set'>"
        f"<input type='hidden' name='card' value='{esc(name)}'>{page_read.field(v.get('seen'))}"
        "<p class='muted small'>When you add this card to a deck, it goes into these categories. The main "
        "one (★) is listed first. Choices come from your category templates.</p>"
        "<div class='lp-defpick' role='group' aria-label='Categories'>"
        + ("".join(rows) or f"<p class=muted>{companion_settings.TEMPLATES_NONE}</p>")
        + "</div>"
        + (hist("A copy of your default categories from just before") if rows else "")
        + "</form>"
    )
    return ui.box(
        "def-box",
        f"Default categories for “{name}”",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Save", kind="primary", form="def-f", icon_name="check"),
        ]
        if rows
        else [ui.box_button("Close", cancel=True)],
        open=bool(st),
        close_href=f"{PAGE}/defaults",
        cls="lp-box",
    ).replace("<div class='ui-box", "<div data-t='Default categories for “{name}”' class='ui-box", 1)


def defaults_clear_box(csrf: str, st: dict[str, Any]) -> str:
    name = (st.get("values") or {}).get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='def-clear-f' method='post' action='{PAGE}/defaults'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='clear'>"
        "<input type='hidden' name='confirmed' value='1'><input type='hidden' name='card' "
        f"value='{esc(name)}'></form>"
        "<p>It will be added to decks with no preset category, as a card without defaults. A copy from just "
        "before is kept under History.</p>"
    )
    return ui.box(
        "def-clear",
        f"Clear the default categories of “{name}”?",
        body,
        actions=[
            ui.box_button("Keep them", cancel=True),
            ui.box_button(f"Clear “{name}”", kind="danger-solid", form="def-clear-f", icon_name="x"),
        ],
        open=bool(st),
        close_href=f"{PAGE}/defaults",
        cls="lp-box",
    ).replace(
        "<div class='ui-box",
        "<div data-t='Clear the default categories of “{name}”?' data-ok='Clear “{name}”' class='ui-box",
        1,
    )


def swatch(color: str) -> str:
    return f"<span class='lp-swatch' style='background:{tag_colour(color)}' aria-hidden='true'></span>"


TAG_WORDS = {
    "tags": {
        "title": "Color tags",
        "one": "color tag",
        "empty": ("No color tags yet", "Make one with New color tag, then tag cards with it in a deck."),
        "purpose": "Tags you can put on cards in any deck.",
        "edit_warn": "Cards already tagged keep their old name and color. Archidekt doesn't link a card's "
        "tag to this list.",
        "delete": "Cards already tagged keep their color and name; the tag only leaves this list and the "
        "deck's tag picker. A copy of the list from just before is kept under History.",
        "placeholder": "Cut",
    },
    "btags": {
        "title": "Binder tags",
        "one": "binder tag",
        "empty": (
            "No binder tags yet",
            "Make one here, then tick it in a card's Details in your binder.",
        ),
        "purpose": "Tags on the cards in your binder, as Archidekt's collection has them.",
        "edit_warn": "Every entry with this tag shows the new name and color.",
        "delete": "Every entry in your binder with this tag loses it; the entries themselves stay. A copy "
        "of the list from just before is kept under History.",
        "placeholder": "For trade",
    },
}


def tags_rows(items: list[dict[str, Any]], slug: str = "tags") -> str:
    out = []
    for t in items:
        name, color = t["name"], t["color"]
        menu = kebab_menu(
            name,
            [
                (
                    "Rename or recolor…",
                    "edit",
                    tab_href(slug, edit=t["id"]),
                    {"data-box": "tag-box", "data-mode": "edit"},
                ),
                None,
                (
                    "Delete…",
                    "trash",
                    tab_href(slug, delete=t["id"]),
                    {"class": "danger", "data-box": "tag-del"},
                ),
            ],
        )
        out.append(
            f"<div {row_attrs('tag', name, t)} data-q='{esc(name.casefold())}'>"
            f"<span class='title lp-tagc'>{swatch(color)}<span class='t'>{esc(name)}</span>"
            f"<span class='sm-only'><span class='cl'>Color</span><code>{esc(color)}</code></span></span>"
            + ui.cell("Color", f"<code>{esc(color)}</code>", cls="sm-hide")
            + f"{menu}</div>"
        )
    return "".join(out)


def tags_tab(got: dict[str, Any], csrf: str, box: dict[str, Any], slug: str = "tags", after: str = "") -> str:
    items = got["items"]
    w = TAG_WORDS[slug]
    head = top_html(
        BY_SLUG[slug],
        count_of(len(items), "tag"),
        ui.box_opener(f"New {w['one']}", tab_href(slug, new=1), "tag-box", kind="primary", icon_name="plus"),
        after,
    )
    table = (
        ui.table_open(
            "minmax(0,2fr) 7rem var(--ctl-icon)",
            "minmax(0,1fr) 7rem var(--ctl-icon)",
            "minmax(0,1fr) var(--ctl-icon)",
            cls="lp-tbl lp-tag stk",
            label=w["title"],
        )
        + ui.table_header([ui.Column("Tag"), ui.Column("Color", "sm-hide"), ui.Column("")])
        + tags_rows(items, slug)
        + "</div>"
        if items
        else ui.empty(*w["empty"])
    )
    return (
        head
        + (name_search(tab_href(slug)) if items else "")
        + table
        + tag_box(csrf, box if box.get("box") == "tag-box" else {}, slug)
        + tag_delete_box(csrf, box if box.get("box") == "tag-del" else {}, slug)
    )


def tag_box(csrf: str, st: dict[str, Any], slug: str = "tags") -> str:
    w = TAG_WORDS[slug]
    v = st.get("values") or {}
    editing = st.get("mode") == "edit"
    name = v.get("name", "")
    color = v.get("color") or account_lists.DEFAULT_TAG_COLOR
    body = (
        box_note(st.get("error", "")) + f"<form id='tag-f' method='post' action='{PAGE}/{slug}'>"
        f"{_sent_in(csrf)}"
        f"<input type='hidden' name='action' value='{'edit' if editing else 'create'}'>"
        f"<input type='hidden' name='was_name' value='{esc(v.get('was_name', ''))}'>"
        f"{page_read.field(v.get('seen'))}"
        + text_field(
            "tag-n",
            "name",
            "Name",
            name,
            limit=account_lists.TAG_NAME_MAX,
            placeholder=w["placeholder"],
            required=True,
        )
        + "<div class='field'><label for='tag-c'>Color</label><div class='lp-tagpv'>"
        f"<input type='color' id='tag-c' value='{esc(color)}' aria-label='Pick a color' "
        "data-color-for='tag-h'>"
        f"<input type='text' class='hex' id='tag-h' name='color' value='{esc(color)}' aria-label='Color as "
        f"hex' maxlength='7' pattern='#[0-9a-fA-F]{{6}}' autocomplete='off' required>"
        "<span class='lp-chip' id='tag-pv' "
        f"style='border-color:{tag_colour(color)}'>{swatch(color)}<span "
        f"class='nm'>{esc(name or 'Preview')}</span></span>"
        "</div></div>"
        + f"<div data-edit-only{'' if editing else ' hidden'}>"
        + warn("", w["edit_warn"])
        + "</div>"
        + hist(f"A copy of your {w['title'].lower()} from just before")
        + "</form>"
    )
    return ui.box(
        "tag-box",
        f"Rename or recolor “{name}”" if editing else f"New {w['one']}",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Save tag" if editing else "Create tag", kind="primary", form="tag-f", icon_name="check"
            ),
        ],
        open=bool(st),
        close_href=f"{PAGE}/{slug}",
        cls="lp-box",
    ).replace(
        "<div class='ui-box",
        f"<div data-t-new='New {w['one']}' data-t-edit='Rename or recolor “{{name}}”' "
        "data-ok-new='Create tag' "
        "data-ok-edit='Save tag' data-default-color='" + account_lists.DEFAULT_TAG_COLOR + "' class='ui-box",
        1,
    )


def tag_delete_box(csrf: str, st: dict[str, Any], slug: str = "tags") -> str:
    name = (st.get("values") or {}).get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='tag-del-f' method='post' action='{PAGE}/{slug}'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='delete'>"
        "<input type='hidden' name='confirmed' value='1'><input type='hidden' name='was_name' "
        f"value='{esc(name)}'></form>"
        f"<p>{esc(TAG_WORDS[slug]['delete'])}</p>"
    )
    return ui.box(
        "tag-del",
        f"Delete the tag “{name}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button(f"Delete “{name}”", kind="danger-solid", form="tag-del-f", icon_name="trash"),
        ],
        open=bool(st),
        close_href=f"{PAGE}/{slug}",
        cls="lp-box",
    ).replace(
        "<div class='ui-box",
        "<div data-t='Delete the tag “{name}”?' data-ok='Delete “{name}”' class='ui-box",
        1,
    )


def printing_text(p: dict[str, Any]) -> str:
    where = p.get("set_name") or ""
    code = p.get("set_code") or ""
    num = p.get("collector_number") or ""
    parts = []
    if where and code:
        parts.append(f"{where} ({code}) {num}".strip())
    elif code or num:
        parts.append(f"{code} {num}".strip())
    if p.get("finish") and p["finish"] != "Normal":
        parts.append(p["finish"])
    return " · ".join(parts)


def pin_row(p: dict[str, Any], csrf: str) -> str:
    name, pid, q = p["name"], p["id"], int(p["quantity"])
    notes = p.get("notes") or ""
    csrf_in = f"{_sent_in(csrf)}"
    fewer_title = "Below 1 removes the pin" if q <= 1 else "One fewer"
    stepper = (
        f"<form method='post' action='{PAGE}/pins' class='lp-step ui-step' role='group' "
        f"aria-label='Copies of {esc(name)}'>"
        f"{csrf_in}<input type='hidden' name='action' value='edit'><input type='hidden' name='pin_id' "
        f"value='{pid}'>{page_read.field({'quantity': q})}"
        f"<button type='submit' name='quantity' value='{q - 1}' aria-label='One fewer' title='{fewer_title}'"
        f"{' data-removes' if q <= 1 else ''}>{icon('minus')}</button><b class='n' aria-live='polite'>{q}</b>"
        f"<button type='submit' name='quantity' value='{q + 1}' aria-label='One more' title='One more'"
        f"{' disabled' if q >= account_lists.PIN_MAX_COPIES else ''}>{icon('plus')}</button></form>"
    )
    note = (
        f"<form method='post' action='{PAGE}/pins' class='lp-note' data-draft='pin-note:{pid}'>{csrf_in}"
        f"<input type='hidden' name='action' value='edit'><input type='hidden' name='pin_id' value='{pid}'>"
        f"{page_read.field({'notes': notes})}"
        f"<textarea name='notes' class='short' rows='1' maxlength='{account_lists.PIN_NOTES_MAX}' "
        "placeholder='Add a note'"
        f" aria-label='Note on {esc(name)}' data-count='pn-{pid}-c' data-saves>"
        f"{esc(p.get('typed', notes))}</textarea>"
        "<span class='lp-under'><noscript><button type='submit' class='btn-plain small'>Save "
        "note</button></noscript>"
        f"<span class='muted small c' id='pn-{pid}-c' data-counter>"
        f"{ui.counted(len(notes), account_lists.PIN_NOTES_MAX)}</span></span></form>"
    )
    menu = kebab_menu(
        name,
        [
            ("Open card", "eye", f"/cards?q={quote(name)}", {}),
            ("Printings…", "image", f"/cards?q={quote(name)}", {"data-printing": "1"}),
            ("Add to deck…", "plus", f"/cards?q={quote(name)}", {}),
            None,
            ("Remove pin", "trash", tab_href("pins", remove=pid), {"class": "danger", "data-box": "pin-rm"}),
        ],
    )
    return (
        f"<div {row_attrs('pin', name, p)} data-q='{esc(name.casefold())}'>"
        f"<span class='title'><span class='cardc'>{thumb(p.get('uid') or '', name)}<span class='tx'>"
        f"<span class='t'>{esc(name)}</span><span "
        f"class='s'>{esc(printing_text(p))}</span></span></span></span>"
        + ui.cell("Copies", stepper, cls="lp-copies")
        + ui.cell("Notes", note, cls="lp-notes")
        + f"{menu}</div>"
    )


def remove_pins_opener(items: list[dict[str, Any]]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        href = tab_href("pins", remove=items[0]["id"])
        opener = ui.box_opener("Remove pin", href, "pin-rm", kind="danger", icon_name="trash")
        return opener.replace("<a ", "<a data-only-row ", 1)
    href = tab_href("pins", remove_all=1)
    return ui.box_opener("Remove all…", href, "pin-all", kind="danger", icon_name="trash")


def pins_tab(got: dict[str, Any], csrf: str, box: dict[str, Any], after: str = "") -> str:
    items = got["items"]
    n = len(items)
    head = top_html(
        PINS,
        f"{ui.counted(n, account_lists.MAX_PINS)} pinned",
        remove_pins_opener(items),
        after,
        PIN_FROM if items else "",
    )
    table = (
        ui.table_open(
            "minmax(0,1.6fr) 9rem minmax(0,2fr) var(--ctl-icon)",
            "minmax(0,1fr) 9rem var(--ctl-icon)",
            "minmax(0,1fr) var(--ctl-icon)",
            cls="lp-tbl lp-pin stk",
            label="Pinned cards",
        )
        + ui.table_header(
            [ui.Column("Card"), ui.Column("Copies"), ui.Column("Notes", "lp-notes-h"), ui.Column("")]
        )
        + "".join(pin_row(p, csrf) for p in items)
        + "</div>"
        if items
        else ui.empty("No pinned cards yet", "Pin one from any card's menu.")
    )
    return (
        head
        + ("<p class='ui-hint lp-hint'>Notes save when you leave the box.</p>" if items else "")
        + (name_search(tab_href("pins")) if items else "")
        + table
        + pin_remove_box(csrf, box if box.get("box") == "pin-rm" else {})
        + pins_remove_all_box(
            csrf,
            n,
            box if box.get("box") == "pin-all" else {},
            str(items[0].get("name") or "") if items else "",
        )
    )


def pin_remove_box(csrf: str, st: dict[str, Any]) -> str:
    v = st.get("values") or {}
    name = v.get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='pin-rm-f' method='post' action='{PAGE}/pins'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='unpin'>"
        "<input type='hidden' name='confirmed' value='1'><input type='hidden' name='pin_id' "
        f"value='{esc(str(v.get('id', '')))}'></form>"
        "<p>Its note goes with it. A copy of your pinned cards from just before is kept under History.</p>"
    )
    return ui.box(
        "pin-rm",
        f"Remove the pin on “{name}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Remove pin", kind="danger-solid", form="pin-rm-f", icon_name="trash"),
        ],
        open=bool(st),
        close_href=WANTS,
        cls="lp-box",
    ).replace("<div class='ui-box", "<div data-t='Remove the pin on “{name}”?' class='ui-box", 1)


def pins_remove_all_box(csrf: str, n: int, st: dict[str, Any], name: str = "") -> str:
    body = (
        box_note(st.get("error", "")) + f"<form id='pin-all-f' method='post' action='{PAGE}/pins'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='remove_all'>"
        "<input type='hidden' name='confirmed' value='1'></form>"
        "<p>"
        + ("The pin and its note are" if n == 1 else "Every pin and its note is")
        + " removed from Archidekt. A copy of the list from just before is kept under History.</p>"
    )
    return ui.box(
        "pin-all",
        f"Remove the pin on “{name}”?" if n == 1 else f"Remove all {n} pinned cards?",
        body,
        actions=[
            ui.box_button("Keep it" if n == 1 else "Keep them", cancel=True),
            ui.box_button(
                "Remove pin" if n == 1 else f"Remove all {n}",
                kind="danger-solid",
                form="pin-all-f",
                icon_name="trash",
            ),
        ],
        open=bool(st),
        close_href=WANTS,
        cls="lp-box",
    )


def type_line(c: dict[str, Any], face: str = "front") -> str:
    sup = str(c.get(f"{face}SuperTypes") or "").strip()
    typ = str(c.get(f"{face}Types") or "").strip()
    sub = str(c.get(f"{face}SubTypes") or "").strip()
    line = " ".join(x for x in (sup, typ) if x)
    if sub:
        line = f"{line} — {sub}" if line else sub
    return line


def pt_text(c: dict[str, Any], face: str = "front") -> str:
    p, t, loyalty = (str(c.get(f"{face}{k}") or "").strip() for k in ("Power", "Toughness", "Loyalty"))
    if p or t:
        return f"{p}/{t}"
    return loyalty


def custom_picture_url(card: dict[str, Any], face: str = "front") -> str:
    if not card.get(f"{face}ImageUrl") or not isinstance(card.get("id"), int):
        return ""
    return f"/lists/api/custom_picture/{card['id']}?face={face}"


def custom_thumb(card: dict[str, Any]) -> str:
    src = custom_picture_url(card)
    if src:
        return f"<img class='lp-thumb custom' src='{esc(src)}' alt='' loading='lazy' width='34' height='47'>"
    return "<span class='lp-thumb' aria-hidden='true'></span>"


def custom_rows(items: list[dict[str, Any]]) -> str:
    out = []
    for c in items:
        name = c["name"]
        tl, pt = type_line(c), pt_text(c)
        setnum = " · ".join(
            x for x in (str(c.get("setCode") or "").upper(), str(c.get("collectorNumber") or "")) if x
        )
        sm = " · ".join(x for x in (tl + (f" {pt}" if pt else ""), setnum) if x)
        menu = kebab_menu(
            name,
            [
                (
                    "Edit…",
                    "edit",
                    tab_href("custom", edit=c["id"]),
                    {"data-box": "cc-box", "data-mode": "edit"},
                ),
                (
                    "Add to deck…",
                    "plus",
                    tab_href("custom", add=c["id"]),
                    {"data-box": "cc-add"},
                ),
                None,
                (
                    "Delete…",
                    "trash",
                    tab_href("custom", delete=c["id"]),
                    {"class": "danger", "data-box": "cc-del"},
                ),
            ],
        )
        out.append(
            f"<div {row_attrs('custom', name, c)}>"
            f"<span class='title'><span class='cardc'>{custom_thumb(c)}<span class='tx'>"
            f"<span class='t'>{esc(name)}</span><span class='sm-only'>{esc(sm)}</span></span></span></span>"
            + ui.cell(
                "Type",
                f"<span>{esc(tl)}{(' <span class=muted>' + esc(pt) + '</span>') if pt else ''}</span>",
                cls="sm-hide",
            )
            + ui.cell("Set · number", esc(setnum), cls="sm-hide lp-setnum")
            + f"{menu}</div>"
        )
    return "".join(out)


def custom_tab(got: dict[str, Any], csrf: str, box: dict[str, Any], q: str, after: str = "") -> str:
    items = got["items"]
    total = got["total"]
    page = got["page"]
    head = top_html(
        BY_SLUG["custom"],
        count_of(total, "card"),
        ui.box_opener(
            "New custom card", tab_href("custom", new=1), "cc-box", kind="primary", icon_name="plus"
        ),
        after,
    )
    rows = custom_rows(items) or (
        "<div class='tr lp-empty'><span class='muted'>"
        + ("No custom card matches that name." if q else "No custom cards yet.")
        + "</span></div>"
    )
    table = (
        ui.table_open(
            "minmax(0,2fr) minmax(0,1.6fr) 7rem var(--ctl-icon)",
            "minmax(0,1fr) minmax(0,1fr) var(--ctl-icon)",
            "minmax(0,1fr) var(--ctl-icon)",
            cls="lp-tbl lp-cc stk",
            label="Custom cards",
        )
        + ui.table_header(
            [
                ui.Column("Card"),
                ui.Column("Type", "sm-hide"),
                ui.Column("Set · number", "sm-hide lp-setnum"),
                ui.Column(""),
            ]
        )
        + rows
        + "</div>"
        if items or q
        else ui.empty("No custom cards yet", "Make one with New custom card. It is kept on Archidekt.")
    )
    shown = len(items) + (page - 1) * 50
    more = (
        ui.load_more(tab_href("custom", page=page + 1, q=q), text=f"Load more ({shown:,} of {total:,} shown)")
        if got["more"]
        else (ui.load_more("", done=ui.all_shown(total, "")) if total else "")
    )
    return (
        head
        + (name_search(f"{PAGE}/custom", q) if items or q else "")
        + (f"<p class='small'>{esc(got['note'])}</p>" if got.get("note") else "")
        + table
        + more
        + custom_box(csrf, box if box.get("box") == "cc-box" else {})
        + custom_delete_box(csrf, box if box.get("box") == "cc-del" else {})
        + custom_add_box(csrf, box if box.get("box") == "cc-add" else {})
    )


ADD_DEFAULT_CATEGORY = "The deck's default"
ADD_CUSTOM_NOTE = (
    "The card goes in by its custom card ID, as Archidekt's deck page adds it. With the deck's default, "
    "Archidekt chooses the category. The deck is read back to check."
)


def custom_add_box(csrf: str, st: dict[str, Any]) -> str:
    v = st.get("values") or {}
    name = v.get("name", "")
    rows = st.get("decks") or []
    picked = str(v.get("deck", ""))
    opts = "".join(
        f"<option value='{esc(str(d['id']))}'{' selected' if str(d['id']) == picked else ''}>{esc(d['name'])}"
        "</option>"
        for d in rows
    )
    qty = str(v.get("quantity") or "1")
    cat = str(v.get("category") or "")
    cat_opt = f"<option value='{esc(cat)}' selected>{esc(cat)}</option>" if cat else ""
    body = (
        box_note(st.get("error", ""))
        + f"<form id='cc-add-f' method='post' action='{PAGE}/custom' class='stack' novalidate>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        f"value='add_to_deck'><input type='hidden' name='custom_id' value='{esc(str(v.get('id', '')))}'>"
        f"<input type='hidden' name='was_name' value='{esc(name)}'>"
        "<div class='field'><label for='cu-add-deck'>Deck</label><span class='sel'>"
        f"<select id='cu-add-deck' name='deck' required data-src='/api/decks/mine'>{opts}</select></span>"
        "</div>"
        "<div class='lp-two lp-copies'>"
        "<div class='field'><label for='cu-add-qty'>Copies</label>"
        f"<input id='cu-add-qty' name='quantity' type='number' min='1' max='99' step='1' "
        f"inputmode='numeric' value='{esc(qty)}' required></div>"
        "<div class='field'><label for='cu-add-cat'>Category</label><span class='sel'>"
        "<select id='cu-add-cat' name='category' data-src='/api/v1/decks/{id}?cards=0'>"
        f"<option value=''>{esc(ADD_DEFAULT_CATEGORY)}</option>{cat_opt}</select></span></div>"
        "</div></form>"
        f"<p class='muted small'>{esc(ADD_CUSTOM_NOTE)}</p>"
    )
    return ui.box(
        "cc-add",
        f"Add “{name}” to a deck",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Add to deck", kind="primary", form="cc-add-f", icon_name="plus"),
        ],
        open=bool(st),
        close_href=f"{PAGE}/custom",
        cls="lp-box",
    ).replace("<div class='ui-box", "<div data-t='Add “{name}” to a deck' class='ui-box", 1)


def face_fields(face: str, v: dict[str, Any], *, editing: bool, has_picture: bool) -> str:
    p = "f" if face == "front" else "b"
    req = face == "front"
    cur = custom_picture_url(v, face) if editing and has_picture else ""
    current = f"<img class='lp-cur' src='{esc(cur)}' alt=''>" if cur else ""

    def fld(label: str, key: str, placeholder: str = "", limit: int = 200) -> str:
        return text_field(
            f"{p}-{key}",
            f"{p}_{key}",
            label,
            str(v.get(f"{face}{FACE_KEYS[key]}") or ""),
            placeholder=placeholder,
            limit=None,
            cls="lp-f",
        )

    name_label = "Name (required)" if req else "Name"
    types_label = "Types (1 or more)" if req else "Types"
    text = str(v.get(f"{face}Text") or "")
    return (
        f"<div class='lp-face' id='cc-face-{p}' data-pane='{p}'{'' if req else ' hidden'}>"
        f"<noscript><h3>{'Front' if req else 'Back'}</h3></noscript>"
        f"<div class='lp-two'>{fld(name_label, 'n')}{fld('Mana cost', 'm', '{2}{G}')}</div>"
        f"<div class='lp-three lp-types'>{fld(types_label, 't', 'Creature')}"
        f"{fld('Subtypes', 'st', 'Advisor')}{fld('Supertypes', 'su', 'Legendary')}</div>"
        f"<div class='field'><label for='{p}-x'>Rules text</label><textarea id='{p}-x' name='{p}_x' rows='3' "
        f"maxlength='{account_lists.CUSTOM_TEXT_MAX}'>{esc(text)}</textarea></div>"
        f"<div class='lp-three'>{fld('Power', 'p')}{fld('Toughness', 'tg')}{fld('Loyalty', 'l')}</div>"
        "<div class='lp-img'><div class='lp-crop' "
        f"data-crop='{p}'{' data-has=1' if has_picture else ''}>"
        f"{'Picture set' if has_picture else 'No picture yet'}{current}</div><div>"
        f"<p class='lbl'><strong>Picture</strong></p>"
        + (
            f"<input type='file' id='{p}-file' name='picture' form='cc-pic-f' "
            f"accept='image/jpeg,image/png,image/webp' class='lp-file' data-face='{face}'>"
            f"<button type='button' class='btn-plain lp-pick' data-for='{p}-file'>{icon('image')} Choose a "
            "picture…</button>"
            f"<noscript><button type='submit' form='cc-pic-f' name='face' value='{face}' "
            "class='btn-plain'>Upload picture</button></noscript>"
            if editing
            else f"<button type='button' class='btn-plain lp-pick' disabled aria-describedby='{p}-first' "
            f"title='Create the card first'>{icon('image')} Choose a picture…</button>"
        )
        + "<p class='muted small lp-pichelp'>JPEG, PNG or WebP up to 1.5 MB. You crop it, and it is saved as "
        "a 500\u00a0×\u00a0700\u00a0PNG.</p>"
        + (
            ""
            if editing
            else f"<p class='muted small' id='{p}-first'>Create the card first, then choose its picture.</p>"
        )
        + f"{fld('Artist', 'a')}</div></div></div>"
    )


def custom_box(csrf: str, st: dict[str, Any]) -> str:
    v = st.get("values") or {}
    editing = st.get("mode") == "edit"
    name = str(v.get("frontName") or "")
    has_back = bool(v.get("hasBack"))
    body = (
        box_note(st.get("error", "")) + f"<form id='cc-f' method='post' action='{PAGE}/custom'>"
        f"{_sent_in(csrf)}"
        f"<input type='hidden' name='action' value='{'edit' if editing else 'create'}'>"
        f"<input type='hidden' name='was_name' value='{esc(v.get('was_name', ''))}'>"
        f"{page_read.field(v.get('seen'))}"
        "<div class='hubseg segc lp-faces' role='tablist' aria-label='Face'>"
        "<button type='button' role='tab' data-face='f' aria-selected='true' id='cc-tab-f' "
        "aria-controls='cc-face-f'>Front</button>"
        "<button type='button' role='tab' data-face='b' aria-selected='false' id='cc-tab-b' "
        "aria-controls='cc-face-b' aria-describedby='cc-back-l'"
        f"{'' if has_back else ' disabled'}>Back</button></div>"
        + switch("has_back", "Has a back face", has_back, fid="cc-back")
        + face_fields("front", v, editing=editing, has_picture=bool(v.get("frontImageUrl")))
        + face_fields("back", v, editing=editing, has_picture=bool(v.get("backImageUrl")))
        + "<div class='lp-two'>"
        + text_field("cu-set", "set_code", "Set code", str(v.get("setCode") or ""), limit=None, cls="lp-f")
        + text_field(
            "cu-cn",
            "cn",
            "Collector number",
            str(v.get("collectorNumber") or ""),
            limit=None,
            cls="lp-f",
        )
        + "</div>"
        + "<p class='notice error' id='cc-err' role='alert' hidden></p>"
        + hist("A copy of your custom cards from just before")
        + "</form>"
        + (
            f"<form id='cc-pic-f' method='post' action='{PAGE}/custom/picture' enctype='multipart/form-data' "
            "hidden>"
            f"{_sent_in(csrf)}<input type='hidden' name='name' "
            f"value='{esc(v.get('was_name', ''))}'>"
            "<input type='hidden' name='face' value='front'><input type='hidden' name='crop' value=''></form>"
            if editing
            else ""
        )
        + ui.all_panes_without_scripts("cc-box")
    )
    return ui.box(
        "cc-box",
        f"Edit “{name}”" if editing else "New custom card",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Save card" if editing else "Create card", kind="primary", form="cc-f", icon_name="check"
            ),
        ],
        wide=True,
        open=bool(st),
        close_href=f"{PAGE}/custom",
        cls="lp-box lp-ccbox",
    ).replace(
        "<div class='ui-box",
        "<div data-t-new='New custom card' data-t-edit='Edit “{name}”' data-ok-new='Create card' "
        "data-ok-edit='Save card' class='ui-box",
        1,
    )


def custom_delete_box(csrf: str, st: dict[str, Any]) -> str:
    name = (st.get("values") or {}).get("name", "")
    body = (
        box_note(st.get("error", "")) + f"<form id='cc-del-f' method='post' action='{PAGE}/custom'>"
        f"{_sent_in(csrf)}<input type='hidden' name='action' "
        "value='delete'>"
        "<input type='hidden' name='confirmed' value='1'><input type='hidden' name='was_name' "
        f"value='{esc(name)}'>"
        + ui.notice(
            "<b>In every deck that has it, the card becomes a blank.</b> It can't be edited again, and the "
            "blank record stays on Archidekt. Archidekt has no undo for this.",
            "warn",
            html=True,
            cls="lp-warn",
        )
        + "<label class='check lp-check'><input type='checkbox' name='understood' value='1' required "
        "data-gate='cc-del'>"
        "<span>I understand it stays as a blank card in those decks</span></label></form>"
        + hist("A copy of your custom cards from just before")
    )
    return ui.box(
        "cc-del",
        f"Delete “{name}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button(
                "Delete this custom card",
                kind="danger-solid",
                form="cc-del-f",
                icon_name="trash",
                attrs="data-gated",
            ),
        ],
        open=bool(st),
        close_href=f"{PAGE}/custom",
        cls="lp-box",
    ).replace("<div class='ui-box", "<div data-t='Delete “{name}”?' class='ui-box", 1)


CSS = """
.lp .list-head{margin-top:.25rem}
.lp .lp-head .acts{display:flex;gap:8px;flex-wrap:wrap}
.lp .lp-head .acts .btn{margin:0}
.lp .lp-hint{margin:0 0 .75rem}
.lp .lp-kept{margin:.75rem 0 0}
.lp .list-head .acts{display:flex;gap:8px;flex-wrap:wrap}
.lp .list-head .acts .btn{margin:0}
.lp-tabs{margin:0 0 1rem}
.lp-tabs a .n{font-weight:400;color:var(--seg-muted);margin-left:.1rem}
.lp-tabs a[aria-current] .n{color:inherit}
.lp .ui-table .tr.lp-empty{display:block}
.lp .title{min-width:0}
.lp .title .t{display:block;font-weight:700;overflow-wrap:break-word}
.lp .title .s{display:block;font-weight:400;color:var(--text-muted);font-size:.86rem}
.lp .flags:not(.cel),.lp .flags > .cv{display:flex;flex-wrap:wrap;gap:.3rem}
.lp .cardc{display:flex;align-items:center;gap:.6rem;min-width:0}
.lp .cardc > .tx{min-width:0;flex:1}
.lp-thumb{display:block;width:34px;height:47px;border-radius:3px;border:1px solid var(--border);flex:none;
  object-fit:cover;background:linear-gradient(160deg,var(--surface-3),var(--surface-2))}
.lp-thumb-none{display:grid;place-items:center;background:var(--surface-2);border-color:var(--border-soft);
  color:var(--text-muted)}
.lp-thumb-none svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);fill:none;stroke:currentColor;
  stroke-width:1.8}
.lp-chip{display:inline-flex;align-items:center;gap:.25rem;min-height:24px;max-width:100%;
  padding:.15rem .55rem;border:0;border-radius:999px;background:var(--surface-2);color:var(--text);
  font-size:.82rem;font-weight:600;
  line-height:1.25;white-space:normal;overflow-wrap:break-word}
.lp-chip .nm{min-width:0}
.lp-chip.main{color:var(--orange-text);background:var(--orange-tint)}
.lp-chip svg.i{width:max(14px,1em);height:max(14px,1em);fill:currentColor;stroke:currentColor}
.lp-head h1 .cn{white-space:nowrap}
.lp-swatch{display:inline-block; width:max(22px,1.5714rem);
  height:max(22px,1.5714rem); border-radius:50%; border:1px solid rgba(0,0,0,.35);
  box-shadow:0 0 0 1px var(--dot-ring,transparent);flex:none;
  vertical-align:middle}
.lp-tagc{display:flex;align-items:center;gap:.6rem;flex-wrap:wrap}
.lp .ui-table .lp-tagc .sm-only > .cl{display:inline;margin-right:.4em}
.lp-tagc .t{display:inline;max-width:calc(100% - max(22px,1.5714rem) - .6rem)}
.lp .ui-table code{font-size:.9rem}
.lp .act{justify-self:end;align-self:center}
.lp .ui-table .sm-only.flags{display:none}
.lp-under{display:flex; justify-content:space-between; align-items:center; gap:.5rem; margin-top:.2rem;
  min-height:1.2rem}
.lp-under .c{margin-left:auto}
.lp-hist{margin:.5rem 0 0}
.lp-hist svg.i,.lp-chip svg.i{vertical-align:-2px}
.lp-hist svg.i{width:max(15px,1.0714em);height:max(15px,1.0714em);fill:none;stroke:currentColor;
  stroke-width:2}
.lp-box .field{margin:0 0 .25rem}
.lp-box .lp-warn{margin:.75rem 0}
.lp-box .body p.muted{margin:.6rem 0 0}
.lp-box .notice.boxnote{margin-top:.75rem}
.lp-box .body > .notice.boxnote{margin:0 0 .75rem}
.lp-box .body.body > form:first-child:not(:has(> :not([type=hidden]))) + *,
.lp-box .body.body > :first-child,
.lp-box .body.body > form:first-child > :nth-child(1 of :not([type=hidden])){margin-top:0}
.lp-switches{display:grid;margin:.5rem 0 0}
.lp-switches .lp-switch{margin:0;padding:.4rem 0;min-height:var(--ctl);
  border-top:1px solid var(--border-soft)}
.lp-switches .lp-switch:first-child{border-top:0}
.lp-defpick label,.lp-defpick label:has(> input[type=checkbox]){display:grid;
  grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:.6rem;
  min-height:var(--ctl);
  margin:0;padding:0 .3rem;border-top:1px solid var(--border-soft);font-weight:400}
.lp-defpick label:first-child{border-top:0}
.lp-defpick .main{display:inline-flex; align-items:center; gap:.3rem; font-size:.86rem;
  color:var(--text-muted); min-height:var(--ctl); cursor:pointer}
.lp-defpick .main svg.i{width:max(14px,1em);height:max(14px,1em);fill:none;stroke:currentColor}
.lp-defpick p{margin:0;padding:.5rem 0}
.lp-tagpv{display:flex;align-items:center;gap:.6rem;flex-wrap:wrap}
.lp-tagpv input[type=color]{width:max(56px,4rem); height:var(--ctl); padding:2px;
  border:1px solid var(--control-border);
  border-radius:var(--radius);background:var(--surface);cursor:pointer}
.lp-tagpv .hex{flex:0 0 8rem;width:8rem;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
.lp-tagpv .lp-chip{flex:0 1 auto;max-width:100%;border:1px solid var(--border)}
.lp-tagpv .lp-chip .nm{white-space:normal;overflow-wrap:break-word;min-width:0}
.lp-note{margin:0;display:grid;gap:.1rem;width:100%}
.lp-note .lp-under{margin:0;justify-content:flex-end}
.lp-note .c{font-size:.78rem}
.lp-copies,.lp-notes{min-width:0}
.lp-pin .tr{align-items:center}
.lp-cc .lp-setnum{white-space:nowrap}
.lp-faces{display:flex}
.lp-faces [role=tab]{flex:1 1 auto}
.lp-box .body .segc.lp-faces{margin:0 0 .75rem}
.lp-face{display:grid;grid-template-columns:minmax(0,1fr);gap:.5rem}
.lp-two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:.5rem 12px}
.lp-three{display:flex;flex-wrap:wrap;gap:.5rem 12px}
.lp-three > *{flex:1 1 calc((15em + 24px - 100%) * 999);min-width:0}
.lp-three.lp-types > *{flex-basis:calc((30em + 24px - 100%) * 999)}
.mtgbox .body .lp-two .field + .field,.mtgbox .body .lp-three .field + .field{margin-top:0}
.lp-two .field,.lp-three .field{margin-bottom:.5rem}
.lp-two.lp-copies{display:flex;flex-wrap:wrap}
.lp-two.lp-copies > .field{flex:0 1 max(7rem,(20rem - 100%) * 999);min-width:0}
.lp-two.lp-copies > .field + .field{flex:1 1 10rem}
.lp-img{display:grid; grid-template-columns:fit-content(12rem) minmax(0,1fr); gap:12px; align-items:start;
  margin:.25rem 0 .5rem}
.lp-face{container-type:inline-size}
@container (max-width:18.3em){ .lp-img{grid-template-columns:minmax(0,1fr)} }
.lp-img > .lp-cropper:not([hidden]) + div{grid-column:1 / -1}
.lp-img p.lbl.lbl{margin:0 0 .3rem}
.lp-img .lp-pichelp{margin:.35rem 0 .5rem}
.mtgbox .body .lp-img .field,.lp-img .field{margin-top:.75rem}
.lp-three{align-items:flex-end}
.lp-crop .lp-nm{display:block;font-weight:700;color:var(--text)}
.lp-crop .lp-ty,.lp-crop .lp-why{display:block}
.lp-crop .lp-why{margin-top:.5rem}
.lp-crop{aspect-ratio:5/7; width:min(168px,100cqi); border:2px dashed var(--control-border);
  border-radius:4.5%/3.2%;
  display:grid;place-items:center;text-align:center;color:var(--text-muted);font-size:.86rem;padding:7px;
  background:linear-gradient(160deg,var(--surface-3),var(--surface-2));overflow:clip;overflow-wrap:anywhere;
  position:relative}
.lp-crop img{position:absolute; left:0; top:0; max-width:none; user-select:none; -webkit-user-drag:none;
  touch-action:none}
.lp-crop.has{border-style:solid;cursor:grab}
.lp-crop img.lp-cur{inset:0;width:100%;height:100%;max-width:100%;object-fit:cover;border-radius:inherit}
.lp-cropper{display:grid;gap:.5rem;margin:.25rem 0 .5rem}
.lp-cropper .lp-zoom{display:flex;align-items:center;gap:.5rem;margin:0}
.lp-cropper .lp-zoom input{flex:1;margin:0;min-height:var(--ctl)}
.lp-cropper .acts{display:flex;gap:.5rem;flex-wrap:wrap}
.lp-file{position:absolute;width:1px;height:1px;opacity:0;overflow:hidden}
.lp-check{margin:.75rem 0 0}
.lp-switch{margin:.5rem 0 .25rem;min-height:var(--ctl);display:flex;align-items:center}
.lp-faces + .lp-switch{margin-top:0}
.lp-ccbox .mtgbox .body,.lp-ccbox .body{overflow-x:hidden}
@media (min-width:600px) and (max-width:899.98px){
  .lp-pin .tr:not(.th){grid-template-columns:var(--cols-md);
    grid-template-areas:"card copies menu" "notes notes notes"}
  .lp-pin .tr:not(.th) > .title{grid-area:card} .lp-pin .tr:not(.th) > .lp-copies{grid-area:copies}
  .lp-pin .tr:not(.th) > .lp-notes{grid-area:notes; margin-top:.4rem}
    .lp-pin .tr:not(.th) > .act{grid-area:menu}
  .lp-pin .th .lp-notes-h{display:none}
  .lp-cc .tr{grid-template-columns:var(--cols-md)} .lp-cc .lp-setnum{display:none}
}
@media (max-width:599.98px){
  .lp .ui-table .sm-hide{display:none}
  .lp .ui-table .sm-only.flags{display:flex; gap:.3rem; flex-wrap:wrap; margin-top:.3rem; font-size:inherit;
    color:inherit; flex-basis:auto}
  .lp .ui-table .sm-only{display:block;color:var(--text-muted);font-size:.86rem;font-weight:400}
  .lp .ui-table .sm-only code{font-size:.84rem}
  .lp-tagc .sm-only{flex-basis:100%}
  .lp-pin .tr:not(.th){grid-template-columns:minmax(0,1fr) var(--ctl-icon);
    grid-template-areas:"card menu" "copies copies" "notes notes"}
  .lp-pin .tr:not(.th) > .title{grid-area:card} .lp-pin .tr:not(.th) > .lp-copies{grid-area:copies;
    margin:.4rem 0 0 calc(34px + .6rem)}
  .lp-pin .tr:not(.th) > .lp-notes{grid-area:notes; margin:.4rem 0 0 calc(34px + .6rem)}
    .lp-pin .tr:not(.th) > .act{grid-area:menu}
  .lp .list-head .acts{flex:1 1 auto;justify-content:flex-end}
  .lp-img{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:599.98px){.lp-tag.stk.stk.stk.stk:has(> .tr.wide-word)
    > .tr:not(.th) > .title{grid-area:1 / 1 / auto / -1}
  .lp-tag.stk.stk.stk.stk:has(> .tr.wide-word)
    > .tr:not(.th) > .act{grid-area:1 / 2;align-self:end}
  .lp.lp .ui-table.lp-tag:has(> .tr.wide-word)
    > .tr:not(.th) .sm-only{display:flex;align-items:center;min-height:var(--ctl)}}
.lp-defpick .main{min-height:var(--ctl)} .lp-tagpv input[type=color]{height:var(--ctl)}
@media (min-width:600px){ @container (max-width:46em){
  .lp-pin .tr:not(.th){grid-template-columns:var(--cols-md);
    grid-template-areas:"card copies menu" "notes notes notes"}
  .lp-pin .tr:not(.th) > .title{grid-area:card} .lp-pin .tr:not(.th) > .lp-copies{grid-area:copies}
  .lp-pin .tr:not(.th) > .lp-notes{grid-area:notes; margin-top:.4rem}
  .lp-pin .tr:not(.th) > .act{grid-area:menu}
  .lp-pin .th .lp-notes-h{display:none}
  .lp-cc .tr{grid-template-columns:var(--cols-md)} .lp-cc .lp-setnum{display:none}
} }
@container (max-width:38em){
  .lp .ui-table .sm-hide{display:none}
  .lp .ui-table .sm-only.flags{display:flex; gap:.3rem; flex-wrap:wrap; margin-top:.3rem; font-size:inherit;
    color:inherit; flex-basis:auto}
  .lp .ui-table .sm-only{display:block;color:var(--text-muted);font-size:.86rem;font-weight:400}
  .lp .ui-table .sm-only code{font-size:.84rem}
  .lp-tagc .sm-only{flex-basis:100%}
  .lp-cc .tr{grid-template-columns:var(--cols-sm)}
  .lp-pin .tr:not(.th){grid-template-columns:minmax(0,1fr) var(--ctl-icon);
    grid-template-areas:"card menu" "copies copies" "notes notes"}
  .lp-pin .tr:not(.th) > .title{grid-area:card} .lp-pin .tr:not(.th) > .lp-copies{grid-area:copies;
    margin:.4rem 0 0 calc(34px + .6rem)}
  .lp-pin .tr:not(.th) > .lp-notes{grid-area:notes; margin:.4rem 0 0 calc(34px + .6rem)}
  .lp-pin .tr:not(.th) > .act{grid-area:menu}
}
"""
CSS += stack_css(
    ".lp-tag",
    46,
    38,
    extra="""
  .lp-tag.stk.stk.stk.stk > .tr:not(.th){display:grid;grid-template-columns:minmax(0,1fr) var(--ctl-icon)}
  .lp-tag.stk.stk.stk.stk > .tr:not(.th)::before{display:none}
  .lp-tag.stk.stk.stk.stk > .tr:not(.th) > :is(.title,.cel){grid-column:1}
  .lp-tag.stk.stk.stk.stk > .tr:not(.th) > .act{grid-area:1 / 2 / span 2;align-self:center}""",
)
CSS += f"""@container {enlarged(46, 38, WIDEST_PHONE_EM)}{{
  .lp-pin.stk.stk > .tr:not(.th) > .cel{{margin:0;flex:0 0 auto}}
  .lp-pin.stk.stk > .tr:not(.th) > .lp-notes{{flex:1 1 20em}}
  .lp-pin.stk.stk > .tr:not(.th) > .lp-notes > .cv{{flex:1 1 0}}
}}
"""


def add_lists_routes(server: Any, state: Any, h: SimpleNamespace) -> None:
    decks = h.decks
    page = h.page
    check_csrf = h.check_csrf
    s = h.s
    forms = Forms()
    answers = Answers()

    def respond(
        body: str,
        sub: str,
        sid: str | None,
        *,
        status: int = 200,
        scripts: tuple[str, ...] = ("lists.js",),
        tab: Tab | None = None,
    ) -> Response:
        title = WANTS_TITLE if tab is PINS else f"Binder: {tab.label}" if tab else TITLE
        return page(
            title,
            body,
            sub=sub,
            sid=sid,
            status=status,
            current=WANTS if tab is PINS else HUB,
            csp=LISTS_CSP,
            heading=False,
            extra_css=CSS,
            extra_scripts=("printpick.js", "undo-box.js", "form-number.js", *scripts),
            main_class="ui-wide",
        )

    def wants_json(request: Request) -> bool:
        return "application/json" in (request.headers.get("accept") or "")

    def undo_button(token: str, query: str, sub: str, csrf: str) -> str:
        kept = _UNDOS.get(token) if re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token) else None
        if kept is None or kept[0] != sub:
            return ""
        return (
            f" <form method='post' action='{esc(post_href(kept[1], query))}' class='inline'>"
            f"{_sent_in(csrf)}"
            "<input type='hidden' name='action' value='undo'>"
            f"<input type='hidden' name='token' value='{esc(token)}'>"
            "<button type='submit' class='btn small'>Undo</button></form>"
        )

    def top_notice(q: Any, sub: str = "", csrf: str = "") -> str:
        ok = q.get("ok") or ""
        if ok == "unconfirmed":
            pid = q.get("p") or ""
            link = (
                f"<a href='/proposals/{esc(pid)}'>review page</a>"
                if re.fullmatch(r"[A-Za-z0-9_-]{4,40}", pid)
                else "review page"
            )
            return ui.notice(esc(UNCONFIRMED).replace("review page", link), "warn", html=True, role="status")
        text = notice_text(ok, (q.get("n") or "")[:200])
        if not text:
            return ""
        button = undo_button((q.get("undo") or "")[:64], q_of(q), sub, csrf)
        note = read_note(sub, q.get("note") or "") if sub else None
        if note:
            text = f"{text} {esc(note)}"
        return ui.notice(text + button, "ok", role="status", html=True) + undo_of(q, sub, csrf)

    def undo_of(q: Any, sub: str, csrf: str) -> str:
        pid = q.get("p") or ""
        if q.get("ok") != "template_added" or not sub or not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", pid):
            return ""
        row = state.db.get_proposal(pid, sub)
        if row is None or row.get("state") != "applied" or row.get("kind") != "categories":
            return ""
        if not row.get("snapshot_id"):
            return ""
        return proposals_view.undo_box_form(csrf, row, back=tab_href("templates"))

    async def read_tab(
        sub: str, tab: Tab, *, page_no: int = 1, q: str = "", fresh: bool = False
    ) -> dict[str, Any]:
        search = q if tab.kind == "custom_cards" else ""
        got, held_at = await decks.short_reads.get_held(
            sub,
            ("list", tab.kind, page_no, search),
            lambda: account_lists.read(decks, sub, tab.kind, page=page_no, search=search),
            fresh=fresh,
        )
        if held_at is not None:
            got = {**got, **held_at}
        if tab.kind == "custom_cards":
            custom_pictures.remember(sub, got["items"])
        return got

    async def read_counts(sub: str) -> None:
        now = time.monotonic()
        resting = account_lists.count_resting(sub, now)
        quiet = no_retry.set(True)
        try:
            for kind in account_lists.KINDS:
                if kind in account_lists.counts(sub) or kind in resting:
                    continue
                try:
                    await account_lists.read(decks, sub, kind)
                except DeckError:
                    account_lists.count_failed(sub, kind, now)
                    return
        finally:
            no_retry.reset(quiet)

    def by_id(items: list[dict[str, Any]], raw: str | None, key: str = "id") -> dict[str, Any] | None:
        if not raw or not _ID.fullmatch(raw):
            return None
        want = int(raw)
        return next((i for i in items if i.get(key) == want), None)

    def box_from_query(tab: Tab, got: dict[str, Any], q: Any) -> dict[str, Any]:
        items = got["items"]
        if tab.slug == "templates":
            if "new" in q:
                return {"box": "tpl-box", "mode": "new", "values": {}}
            if t := by_id(items, q.get("edit")):
                return {"box": "tpl-box", "mode": "edit", "values": {**t, "was_name": t["name"], "seen": t}}
            if t := by_id(items, q.get("delete")):
                return {"box": "tpl-del", "values": t}
            if t := by_id(items, q.get("add")):
                return {"box": "tpl-deck", "values": t}
        elif tab.slug == "defaults":
            if d := by_id(items, q.get("edit"), "oracle_id"):
                return {"box": "def-box", "values": {**d, "seen": d}}
            if d := by_id(items, q.get("clear"), "oracle_id"):
                return {"box": "def-clear", "values": d}
        elif tab.slug in ("tags", "btags"):
            if "new" in q:
                return {"box": "tag-box", "mode": "new", "values": {}}
            if t := by_id(items, q.get("edit")):
                return {"box": "tag-box", "mode": "edit", "values": {**t, "was_name": t["name"], "seen": t}}
            if t := by_id(items, q.get("delete")):
                return {"box": "tag-del", "values": t}
        elif tab.slug == "pins":
            if p := by_id(items, q.get("remove")):
                return {"box": "pin-rm", "values": p}
            if "remove_all" in q and len(items) == 1:
                return {"box": "pin-rm", "values": items[0]}
            if "remove_all" in q and items:
                return {"box": "pin-all", "values": {"n": len(items)}}
        else:
            if "new" in q:
                return {"box": "cc-box", "mode": "new", "values": {}}
            if c := by_id(items, q.get("edit")):
                return {"box": "cc-box", "mode": "edit", "values": {**c, "was_name": c["name"], "seen": c}}
            if c := by_id(items, q.get("delete")):
                return {"box": "cc-del", "values": c}
            if c := by_id(items, q.get("add")):
                return {"box": "cc-add", "values": c}
        return {}

    def tab_body(
        tab: Tab,
        got: dict[str, Any],
        csrf: str,
        box: dict[str, Any],
        q: str,
        counts: dict[str, int],
        notice: str = "",
    ) -> str:
        counts = {**counts, tab.kind: int(got["total"])}
        after = tabs_html(tab.slug, counts) + notice
        if tab.slug == "templates":
            inner = templates_tab(got, csrf, box, after)
        elif tab.slug == "defaults":
            inner = defaults_tab(got, csrf, box, q, after)
        elif tab.slug in ("tags", "btags"):
            inner = tags_tab(got, csrf, box, tab.slug, after)
        elif tab.slug == "pins":
            inner = pins_tab(got, csrf, box, after)
        else:
            inner = custom_tab(got, csrf, box, q, after)
        more = (
            f"<p class='ui-hint lp-kept'>{esc(MORE[tab.slug])}</p>"
            if tab.slug in MORE and (tab.slug != "defaults" or got["items"])
            else ""
        )
        return f"<div class='lp lp-{tab.slug}' data-tab='{tab.slug}'>{inner}{more}{KEPT_NOTE}</div>"

    def page_body(
        tab: Tab, got: dict[str, Any], csrf: str, box: dict[str, Any], q: str, sub: str, notice: str = ""
    ) -> str:
        counts = {**account_lists.counts(sub), tab.kind: int(got["total"])}
        return tab_body(tab, got, csrf, box, q, counts, notice)

    def head_of(tab: Tab, counts: dict[str, int] | None = None) -> str:
        return top_html(tab, after=tabs_html(tab.slug, counts or {}))

    def problem(request: Request, exc: DeckError, sub: str, sid: str | None, tab: Tab) -> Response:
        if busy := busy_response(exc, request, page, sub=sub, sid=sid):
            return busy
        if exc.kind == "not_linked":
            what = "Your pinned cards" if tab is PINS else "Your lists"
            body = (
                f"<div class='card'><h2>Link your Archidekt account</h2><p>{what} appear here once "
                "Archidekt is "
                "linked.</p><div class='actions'>"
                "<a class='btn btn-primary' href='/account/details/archidekt'>Link "
                "Archidekt</a></div></div>"
            )
            return respond(head_of(tab) + body, sub, sid, status=200, tab=tab)
        body = head_of(tab, account_lists.counts(sub)) + ui.notice(str(exc), "error", role="alert")
        return respond(body, sub, sid, status=400 if exc.kind == "invalid" else 502, tab=tab)

    def q_of(q: Any) -> str:
        return (q.get("q") or "").strip()[:100]

    def page_of(q: Any) -> int:
        raw = q.get("page") or "1"
        return int(raw) if is_digits(raw) and 1 <= int(raw) <= 1000 else 1

    @server.custom_route(PAGE, methods=["GET"], include_in_schema=False)
    async def lists_home(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, HUB)
        return RedirectResponse(HUB, status_code=302)

    @server.custom_route(HUB, methods=["GET"], include_in_schema=False)
    async def lists_hub(request: Request) -> Response:
        from .watchlist_page import OK_NOTES

        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, HUB)
        if reloading(("lists-hub", sub)):
            account_lists.read_counts_again(sub)
        badges: dict[str, int] = {}
        q = request.query_params
        ok = q.get("ok") or ""
        notice = ui.notice(OK_NOTES[ok], "ok", role="status") if ok in OK_NOTES else ""
        body = (
            ui.binder_head(HUB, TITLE, HUB_SUB, badges=badges)
            + notice
            + hub_html(
                account_lists.counts(sub),
                q=(q.get("q") or "")[:80],
            )
        )
        return page(
            TITLE,
            body,
            sub=sub,
            sid=sid,
            current=HUB,
            heading=False,
            extra_css=account_hub.HUB_CSS + HUB_CSS + CSS,
            extra_scripts=("lists.js",),
            main_class="ui-narrow",
        )

    @server.custom_route(COUNTS_API, methods=["GET"], include_in_schema=False)
    async def lists_counts(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        headers = {"Cache-Control": "no-store"}
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=headers)
        try:
            await read_counts(sub)
        except DeckError:
            pass
        counts = account_lists.counts(sub)
        by_tab = {t.slug: counts[t.kind] for t in TABS if t.kind in counts}
        if "pins" in by_tab:
            by_tab["wants"] = by_tab["pins"]
        return JSONResponse({"ok": True, "counts": by_tab}, headers=headers)

    @server.custom_route(WANTS, methods=["GET"], include_in_schema=False)
    async def wants_page(request: Request) -> Response:
        return await tab_page(request, PINS)

    @server.custom_route(PAGE + "/{tab}", methods=["GET"], include_in_schema=False)
    async def lists_tab(request: Request) -> Response:
        tab = BY_SLUG.get(request.path_params["tab"])
        if tab is None:
            return RedirectResponse(HUB, status_code=302)
        if tab is PINS:
            q = request.url.query
            return RedirectResponse(WANTS + (f"?{q}" if q else ""), status_code=302)
        return await tab_page(request, tab)

    async def tab_page(request: Request, tab: Tab) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"{PAGE}/{tab.slug}")
        q = request.query_params
        search, page_no = q_of(q), page_of(q)
        opens_box = any(k not in ("page", "q", "ok", "n", "p") for k in q.keys())
        try:
            got = await read_tab(sub, tab, page_no=page_no, q=search, fresh=opens_box)
        except DeckError as exc:
            if wants_json(request):
                return busy_json_response(exc) or JSONResponse(
                    {"ok": False, "message": str(exc)}, status_code=400
                )
            return problem(request, exc, sub, sid, tab)
        held = ""
        if got.get("held_at") is not None:
            held = held_html(got["refused"], got["held_at"], "this list", same_url(request))
        if wants_json(request) and tab.slug in ("defaults", "custom"):
            if tab.slug == "defaults":
                items = [d for d in got["items"] if not search or search.casefold() in d["name"].casefold()]
                html = defaults_rows(items)
                shown = min(got["total"], page_no * account_lists.DEFAULT_PAGE_SIZE)
            else:
                html = custom_rows(got["items"])
                shown = len(got["items"]) + (page_no - 1) * 50
            return JSONResponse(
                {
                    "ok": True,
                    "html": html,
                    "has_more": bool(got["more"]),
                    "next": tab_href(tab.slug, page=page_no + 1, q=search),
                    "shown": shown,
                    "total": got["total"],
                    "label": f"Load more ({shown:,} of {got['total']:,} shown)",
                    "done": f"All {got['total']:,} shown.",
                }
            )
        box = box_from_query(tab, got, q)
        if box.get("box") in ("tpl-deck", "cc-add"):
            box["decks"] = await decks_or_none(sub)
        body = page_body(
            tab, got, _csrf(s, sid) or "", box, search, sub, held + top_notice(q, sub, _csrf(s, sid) or "")
        )
        return respond(body, sub, sid, tab=tab)

    async def decks_or_none(sub: str) -> list[dict[str, Any]]:
        try:
            return sorted(await decks.list_decks(sub), key=lambda d: (d.get("name") or "").casefold())
        except DeckError:
            return []

    async def add_template_to_deck(
        request: Request, sub: str, sid: str | None, data: dict[str, str]
    ) -> Response:
        tab = BY_SLUG["templates"]
        name = (data.get("was_name") or "").strip()
        deck_id = (data.get("deck") or "").strip()
        try:
            if not deck_id:
                raise DeckError("invalid", "Pick a deck first.")
            current_client.set(BROWSER_CLIENT_ID)
            changes = await account_lists.from_templates(
                decks, sub, [{"action": "create", "from_template": name}]
            )
            p = await decks.propose_categories(sub, deck_id, changes)
            pid = p["proposal_id"]
            decks.keep_no_backup(sub, pid)
            out: dict[str, Any] = {}
            if not modes.hand_edit_confirm("categories", p.get("rows")) and s.writes_enabled:
                alone = own_snapshot.set(True)
                try:
                    out = await decks.apply(sub, pid, via="browser")
                finally:
                    own_snapshot.reset(alone)
        except DeckError as exc:
            if wants_json(request):
                return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
            try:
                got = await read_tab(sub, tab)
            except DeckError as again:
                return problem(request, again, sub, sid, tab)
            box = {
                "box": "tpl-deck",
                "values": {"name": name, "deck": deck_id},
                "error": str(exc),
                "decks": await decks_or_none(sub),
            }
            body = page_body(tab, got, _csrf(s, sid) or "", box, "", sub)
            return respond(body, sub, sid, status=400)
        if out.get("state") != "applied":
            where = f"/proposals/{pid}"
            if wants_json(request):
                return JSONResponse({"ok": True, "location": where})
            return RedirectResponse(where, status_code=303)
        return done(request, tab, {"proposal_id": pid, "result": out.get("result")}, "template_added", name)

    async def add_custom_to_deck(
        request: Request, sub: str, sid: str | None, data: dict[str, str]
    ) -> Response:
        tab = BY_SLUG["custom"]
        name = (data.get("was_name") or "").strip()
        deck_id = (data.get("deck") or "").strip()
        raw_id = (data.get("custom_id") or "").strip()
        raw_qty = (data.get("quantity") or "1").strip()
        category = (data.get("category") or "").strip()
        try:
            if not _ID.fullmatch(raw_id):
                raise DeckError(
                    "invalid", "That custom card is not on this page any more. Reload and try again."
                )
            if not deck_id:
                raise DeckError("invalid", "Pick a deck first.")
            if not re.fullmatch(r"[0-9]{1,2}", raw_qty) or int(raw_qty) < 1:
                raise DeckError("invalid", "Copies must be a whole number from 1 to 99.")
            change: dict[str, Any] = {
                "action": "add",
                "custom_card_id": int(raw_id),
                "quantity": int(raw_qty),
            }
            if category:
                change["category"] = category
            current_client.set(BROWSER_CLIENT_ID)
            p = await decks.propose_custom_cards(sub, deck_id, [change])
            pid = p["proposal_id"]
            decks.keep_no_backup(sub, pid)
            why = modes.hand_edit_confirm("custom_cards", p.get("rows"))
            if why or not s.writes_enabled:
                where = f"/proposals/{pid}"
                if wants_json(request):
                    return JSONResponse({"ok": True, "location": where})
                return RedirectResponse(where, status_code=303)
            out = await decks.apply(sub, pid, via="browser", archidekt_backup=False)
        except DeckError as exc:
            if wants_json(request):
                return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
            try:
                got = await read_tab(sub, tab)
            except DeckError as again:
                return problem(request, again, sub, sid, tab)
            box = {
                "box": "cc-add",
                "values": {
                    "name": name,
                    "id": raw_id,
                    "deck": deck_id,
                    "quantity": raw_qty,
                    "category": category,
                },
                "error": str(exc),
                "decks": await decks_or_none(sub),
            }
            body = page_body(tab, got, _csrf(s, sid) or "", box, "", sub)
            return respond(body, sub, sid, status=400)
        if out.get("state") != "applied":
            where = f"/proposals/{pid}"
            if wants_json(request):
                return JSONResponse({"ok": True, "location": where})
            return RedirectResponse(where, status_code=303)
        return done(request, tab, {"proposal_id": pid, "result": out.get("result")}, "card_added", name)

    def flag(data: dict[str, str], key: str) -> bool:
        return data.get(key) == "1"

    def change_of(tab: Tab, data: dict[str, str]) -> tuple[dict[str, Any], str, str]:
        action = data.get("action") or ""
        was = (data.get("was_name") or "").strip()
        name = (data.get("name") or "").strip()
        if tab.slug == "templates":
            flags = {k: flag(data, k) for k, _w, _l in FLAGS}
            if action == "create":
                return {"op": "create", "name": name, **flags}, "template_created", "tpl-box"
            if action == "edit":
                c: dict[str, Any] = {"op": "edit", "name": was, **flags}
                if name and name != was:
                    c["new_name"] = name
                return c, "template_saved", "tpl-box"
            if action == "delete":
                return {"op": "delete", "name": was}, "template_deleted", "tpl-del"
        elif tab.slug == "defaults":
            card = (data.get("card") or "").strip()
            if action == "set":
                picked = [v for v in data.get("cat_list", "").split("\n") if v]
                main = (data.get("main") or "").strip()
                if main and main in picked:
                    picked.remove(main)
                    picked.insert(0, main)
                elif main and not picked:
                    picked = [main]
                if not picked:
                    raise DeckError(
                        "invalid", "Tick at least one category, or use Clear… to remove them all."
                    )
                return {"op": "set", "card": card, "categories": picked}, "defaults_saved", "def-box"
            if action == "clear":
                return {"op": "clear", "card": card}, "defaults_cleared", "def-clear"
        elif tab.slug in ("tags", "btags"):
            color = (data.get("color") or "").strip()
            pre = "b" if tab.slug == "btags" else ""
            if action == "create":
                return {"op": "create", "name": name, "color": color or None}, f"{pre}tag_created", "tag-box"
            if action == "edit":
                c = {"op": "edit", "name": was, "color": color or None}
                if name and name != was:
                    c["new_name"] = name
                return c, f"{pre}tag_saved", "tag-box"
            if action == "delete":
                return {"op": "delete", "name": was}, f"{pre}tag_deleted", "tag-del"
        elif tab.slug == "pins":
            pid = data.get("pin_id") or ""
            pin_id = int(pid) if _ID.fullmatch(pid) else None
            if action == "edit":
                c = {"op": "edit", "pin_id": pin_id}
                if "quantity" in data:
                    qty = data["quantity"]
                    c["quantity"] = int(qty) if re.fullmatch(r"-?[0-9]{1,4}", qty) else qty
                if "notes" in data:
                    c["notes"] = data["notes"]
                if data.get("set_code"):
                    c["set_code"] = data["set_code"].strip()[:10]
                    c["collector_number"] = (data.get("cn") or data.get("collector_number") or "").strip()[
                        :20
                    ]
                if data.get("finish"):
                    c["finish"] = data["finish"]
                return c, "pin_saved", ""
            if action == "pin":
                c = {"op": "pin", "card": (data.get("card") or "").strip()[:200]}
                if data.get("set_code"):
                    c["set_code"] = data["set_code"].strip()[:10]
                    c["collector_number"] = (data.get("cn") or data.get("collector_number") or "").strip()[
                        :20
                    ]
                fin = (data.get("finish") or "").strip().lower()
                if fin in ("foil", "etched"):
                    c["finish"] = fin.capitalize()
                return c, "pinned", ""
            if action == "unpin":
                return {"op": "unpin", "pin_id": pin_id}, "pin_removed", "pin-rm"
            if action == "remove_all":
                return {"op": "remove_all"}, "pins_removed", "pin-all"
        else:
            if action == "delete":
                return {"op": "delete", "name": was}, "card_deleted", "cc-del"
            if action in ("create", "edit"):
                fields = custom_fields_of(data)
                if action == "create":
                    return {"op": "create", "fields": fields}, "card_created", "cc-box"
                return {"op": "edit", "name": was, "fields": fields}, "card_saved", "cc-box"
        raise DeckError("invalid", "That is not something this page can do.")

    def custom_fields_of(data: dict[str, str]) -> dict[str, Any]:
        fields: dict[str, Any] = {}
        has_back = flag(data, "has_back")
        for p, face in (("f", "front"), ("b", "back")):
            for key, suffix in FACE_KEYS.items():
                raw = data.get(f"{p}_{key}", "")
                if p == "b" and not has_back:
                    raw = ""
                fields[f"{face}{suffix}"] = raw.strip() or None
        fields["hasBack"] = has_back
        fields["setCode"] = (data.get("set_code") or "").strip() or None
        fields["collectorNumber"] = (data.get("cn") or data.get("collector_number") or "").strip() or None
        fields["cmc"] = cmc_of(fields.get("frontManaCost") or "")
        return fields

    def posted_box(tab: Tab, box_id: str, data: dict[str, str], error: str) -> dict[str, Any]:
        action = data.get("action") or ""
        mode = "edit" if action in ("edit", "set") else "new"
        v: dict[str, Any] = {k: v for k, v in data.items() if k != "csrf"}
        v["name"] = v.get("name") or v.get("was_name") or v.get("card") or ""
        v["seen"] = page_read.read(data)
        for k, _w, _l in FLAGS:
            v[k] = flag(data, k)
        if box_id == "def-box":
            picked = [x for x in data.get("cat_list", "").split("\n") if x]
            main = data.get("main") or ""
            if main in picked:
                picked.remove(main)
                picked.insert(0, main)
            v["categories"] = picked
        if box_id == "cc-box":
            fields = {}
            for p, face in (("f", "front"), ("b", "back")):
                for key, suffix in FACE_KEYS.items():
                    fields[f"{face}{suffix}"] = data.get(f"{p}_{key}", "")
            v.update(fields)
            v["frontName"] = data.get("f_n", "")
            v["hasBack"] = flag(data, "has_back")
            v["setCode"] = data.get("set_code", "")
            v["collectorNumber"] = data.get("cn") or data.get("collector_number", "")
        if box_id == "pin-rm":
            v["id"] = data.get("pin_id", "")
        return {"box": box_id, "mode": mode, "values": v, "error": error}

    def item_form(tab: Tab, item: dict[str, Any]) -> dict[str, str]:
        if tab.slug == "templates":
            return {k: "1" if item.get(k) else "" for k, _w, _l in FLAGS}
        if tab.slug in ("tags", "btags"):
            return {"color": str(item.get("color") or "")}
        if tab.slug == "defaults":
            names = [str(n) for n in item.get("categories") or []]
            return {"cat_list": "\n".join(sorted(names)), "main": names[0] if names else ""}
        if tab.slug != "custom":
            return {}
        out = {
            f"{p}_{key}": str(item.get(face + suffix) or "")
            for p, face in (("f", "front"), ("b", "back"))
            for key, suffix in FACE_KEYS.items()
        }
        return {
            **out,
            "has_back": "1" if item.get("hasBack") else "",
            "set_code": str(item.get("setCode") or ""),
            "cn": str(item.get("collectorNumber") or ""),
        }

    def put_newer(tab: Tab, data: dict[str, str], now: dict[str, Any]) -> dict[str, str]:
        was, there = item_form(tab, page_read.read(data) or {}), item_form(tab, now)
        typed = dict(data)
        if "cat_list" in typed:
            typed["cat_list"] = "\n".join(sorted(typed["cat_list"].split("\n")))
        untouched = {k: v for k, v in there.items() if page_read.same(typed.get(k), was[k])}
        return {**typed, **untouched, page_read.FIELD: json.dumps(now)}

    async def fail(
        request: Request,
        tab: Tab,
        exc: DeckError,
        sub: str,
        sid: str | None,
        box_id: str,
        data: dict[str, str],
    ) -> Response:
        there = {"now": exc.extra["now"]} if "now" in exc.extra else {}
        said = pin_clash(data, exc.extra["now"]) if there and tab is PINS else str(exc)
        if wants_json(request):
            return JSONResponse({"ok": False, "message": said, **there}, status_code=400)
        if "now" in exc.extra:
            data = put_newer(tab, data, exc.extra["now"])
        try:
            got = await read_tab(sub, tab, q=q_of(request.query_params))
        except DeckError as unread:
            return problem(request, unread, sub, sid, tab)
        if box_id == "pin-rm":
            p = by_id(got["items"], data.get("pin_id"))
            data = {**data, "name": p["name"] if p else ""}
        box = posted_box(tab, box_id, data, said) if box_id else {}
        if tab.slug == "pins" and "now" in exc.extra and "notes" in data:
            pid = exc.extra["now"].get("id")
            rows = [{**p, "typed": data["notes"]} if p["id"] == pid else p for p in got["items"]]
            got = {**got, "items": rows}
        query, csrf = q_of(request.query_params), _csrf(s, sid) or ""
        again = undo_button(data.get("token", ""), query, sub, csrf) if data.get("action") == "undo" else ""
        notice = ui.notice(esc(said) + again, "error", role="alert", html=True) if not box_id else ""
        body = page_body(tab, got, csrf, box, query, sub, notice)
        return respond(body, sub, sid, status=400, tab=tab)

    def done(
        request: Request,
        tab: Tab,
        out: dict[str, Any],
        code: str,
        name: str,
        *,
        q: str = "",
        undo: str = "",
        note: str = "",
        sub: str = "",
    ) -> Response:
        result = out.get("result") if isinstance(out.get("result"), dict) else {}
        params: dict[str, Any] = {"q": q} if q else {}
        if result.get("verified") is False:
            params.update(ok="unconfirmed", p=out.get("proposal_id") or "")
            text = UNCONFIRMED
        else:
            params.update(ok=code, n=name[:200] if "{name}" in NOTICES.get(code, "") else "")
            if code == "template_added":
                params["p"] = out.get("proposal_id") or ""
            text = notice_text(code, name)
        if result.get("verified") is not False:
            if undo:
                params["undo"] = undo
            if note:
                params["note"] = keep_note(sub, note)
                text = f"{text} {note}"
        if wants_json(request):
            return JSONResponse(
                {
                    "ok": True,
                    "notice": text,
                    "verified": result.get("verified"),
                    "proposal_id": out.get("proposal_id"),
                    "undo": undo if result.get("verified") is not False else "",
                    "location": tab_href(tab.slug, **params),
                }
            )
        return RedirectResponse(tab_href(tab.slug, **params), status_code=303)

    @server.custom_route(PAGE + "/{tab}", methods=["POST"], include_in_schema=False)
    async def lists_post(request: Request) -> Response:
        tab = BY_SLUG.get(request.path_params["tab"])
        if tab is None:
            return RedirectResponse(f"{PAGE}/templates", status_code=302)
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"{PAGE}/{tab.slug}")
        raw = await read_limited(request, 64_000)
        request._body = raw or b""
        fields = parse_qs((raw or b"").decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in fields.items()}
        if tab.slug == "defaults":
            data["cat_list"] = "\n".join(c.strip() for c in fields.get("cat") or [] if c.strip())
        if not check_csrf(sid, data):
            if wants_json(request):
                return JSONResponse(
                    {"ok": False, "message": "This form expired. Reload and try again."}, status_code=403
                )
            return page(TITLE, h.EXPIRED, sub=sub, sid=sid, status=403)

        async def work() -> Response:
            return await lists_change(request, tab, sub, sid, data)

        if wants_json(request):
            return await answers.once(sub, request, work)
        made, _before = await forms.once(sub, data, work, went_in)
        if made is None and data.get("action") in ("create", "add_to_deck", "pin"):
            box_id = {"templates": "tpl-deck", "custom": "cc-add"}.get(tab.slug, "")
            if data["action"] != "add_to_deck":
                try:
                    box_id = change_of(tab, data)[2]
                except DeckError:
                    box_id = ""
            return await fail(request, tab, DeckError("changed", RESTARTED), sub, sid, box_id, data)
        return made if made is not None else await work()

    def went_in(response: Response) -> bool:
        to = response.headers.get("location", "")
        return "ok=" in to or to.startswith("/proposals/")

    async def lists_change(
        request: Request, tab: Tab, sub: str, sid: str | None, data: dict[str, str]
    ) -> Response:
        if tab.slug == "templates" and data.get("action") == "add_to_deck":
            return await add_template_to_deck(request, sub, sid, data)
        if tab.slug == "custom" and data.get("action") == "add_to_deck":
            return await add_custom_to_deck(request, sub, sid, data)
        box_id = ""
        if data.get("action") == "undo":
            kept = take_undo(sub, tab.slug, data.get("token", ""))
            if kept is None:
                exc = DeckError("not_found", "That Undo is no longer available.")
                return await fail(request, tab, exc, sub, sid, "", data)
            try:
                current_client.set(BROWSER_CLIENT_ID)
                return await undo_change(request, tab, sub, *kept)
            except DeckError as exc:
                keep_undo_again(data.get("token", ""), sub, tab.slug, kept)
                return await fail(request, tab, exc, sub, sid, "", data)
        try:
            change, code, box_id = change_of(tab, data)
            if tab.slug == "pins" and change.get("op") == "edit" and change.get("quantity") == 0:
                if data.get("confirmed") != "1":
                    return RedirectResponse(tab_href("pins", remove=data.get("pin_id")), status_code=303)
                change = {"op": "unpin", "pin_id": change["pin_id"]}
                code, box_id = "pin_removed", "pin-rm"
            if change["op"] in ("delete", "clear", "unpin", "remove_all") and data.get("confirmed") != "1":
                key = {
                    "templates": "delete",
                    "tags": "delete",
                    "btags": "delete",
                    "custom": "delete",
                    "defaults": "clear",
                    "pins": "remove",
                }[tab.slug]
                ident = data.get("pin_id") or data.get("id") or ""
                if tab.slug == "pins" and change["op"] == "remove_all":
                    return RedirectResponse(tab_href("pins", remove_all=1), status_code=303)
                if not ident:
                    got = await read_tab(
                        sub,
                        tab,
                        q=(data.get("was_name") or data.get("card") or "")[:100]
                        if tab.slug == "custom"
                        else "",
                    )
                    want = (data.get("was_name") or data.get("card") or "").casefold()
                    hit = next((i for i in got["items"] if i["name"].casefold() == want), None)
                    ident = str((hit or {}).get("oracle_id" if tab.slug == "defaults" else "id") or "")
                return RedirectResponse(tab_href(tab.slug, **{key: ident}), status_code=303)
            if tab.slug == "custom" and change["op"] == "delete" and data.get("understood") != "1":
                raise DeckError("invalid", "Tick the box first: the card stays as a blank in those decks.")
            current_client.set(BROWSER_CLIENT_ID)
            seen = page_read.read(data) if change["op"] in ("edit", "set") else None
            out, op, reverse = await carry_out(sub, tab, change, seen=seen)
        except DeckError as exc:
            return await fail(request, tab, exc, sub, sid, box_id, data)
        name = str(
            change.get("new_name")
            or (op.get("name") if op.get("op") == "edit" else "")
            or change.get("name")
            or data.get("card")
            or data.get("was_name")
            or op.get("name")
            or ""
        )
        undo = keep_undo(sub, tab.slug, reverse, name) if reverse else ""
        return done(request, tab, out, code, name, q=q_of(request.query_params), undo=undo)

    async def carry_out(
        sub: str,
        tab: Tab,
        change: dict[str, Any],
        *,
        seen: dict[str, Any] | None = None,
        pictures: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None]:
        before: dict[str, Any] | None = None
        cards: list[dict[str, Any]] | None = None
        tagged: list[tuple[int, str]] | None = None
        if tab.slug == "defaults":
            rows, _whole = await list_undo.all_defaults(decks, sub)
            want = str(change.get("card") or "").casefold()
            before = next((i for i in rows if str(i["name"]).casefold() == want), None)
        elif change["op"] == "delete" and tab.slug == "templates":
            cards = await list_undo.cards_with(decks, sub, str(change["name"]))
        elif change["op"] == "delete" and tab.slug == "btags":
            got = await read_tab(sub, tab)
            want = str(change["name"]).casefold()
            tagged = await entries_with(
                sub, next((t for t in got["items"] if t["name"].casefold() == want), None)
            )
        p = await decks.propose_lists(sub, tab.kind, [change], seen=seen, picture=pictures or None)
        out = await decks.apply(sub, p["proposal_id"], via="browser")
        row = state.db.get_proposal(p["proposal_id"], sub) or {}
        op = ((row.get("changes") or {}).get("ops") or [{}])[0]
        if before is None and op.get("op") in ("delete", "unpin"):
            held = (row.get("result") or {}).get("before") or []
            before = next((i for i in held if i.get("id") == op.get("id")), None)
        reverse = reverse_of(tab.slug, op, before)
        if reverse and op.get("op") == "delete" and tab.slug == "templates":
            reverse["cards"] = cards
        if reverse and op.get("op") == "delete" and tab.slug == "btags":
            reverse["entries"] = tagged
        return out, op, reverse

    async def stored_item(sub: str, tab: Tab, kept: dict[str, Any], name: str) -> dict[str, Any]:
        gone = DeckError("not_found", f"Nothing was put back: “{name}” {list_undo.GONE}")
        if tab.slug == "defaults":
            rows, whole = await list_undo.all_defaults(decks, sub)
            hit = next((i for i in rows if i["oracle_id"] == kept["id"]), None)
            if hit is None and not whole:
                raise DeckError("unavailable", "Your default categories could not be read whole. Try again.")
            return hit or {"name": name, "oracle_id": kept["id"], "categories": []}
        if tab.slug == "custom":
            hit = await account_lists.custom_now(decks, sub, kept.get("id"), name)
        else:
            got = await account_lists.read(decks, sub, tab.kind)
            hit = next((i for i in got["items"] if i["id"] == kept.get("id")), None)
        if hit is None and tab.slug in ("templates", "tags", "btags"):
            hit = next((i for i in got["items"] if i["name"].casefold() == name.casefold()), None)
        if hit is None:
            raise gone
        return hit

    async def undo_change(request: Request, tab: Tab, sub: str, kept: dict[str, Any], name: str) -> Response:
        q = q_of(request.query_params)
        if tab.slug == "btags" and "entries" in kept:
            return await undo_tag_delete(request, tab, sub, kept, name)
        if kept["op"] == "recat":
            return await cards_again(request, tab, sub, {}, kept["cards"], name, None)
        code, note = "list_undone", ""
        if kept["op"] == "back":
            stored = await stored_item(sub, tab, kept, name)
            todo = list_undo.plan(tab.kind, kept["was"], kept["made"], stored)
            said = (list_undo.left_words(todo.left, name), list_undo.copies_words(todo.copies, name))
            note = " ".join(w for w in said if w)
            if todo.change is None and note:
                raise DeckError("changed", f"Nothing was put back. {note}")
            if todo.change is None:
                return done(request, tab, {}, code, name, q=q)
            out, _op, reverse = await carry_out(sub, tab, todo.change, pictures=todo.pictures)
            code = "list_part" if note else code
            name = str(
                todo.change.get("new_name") or (todo.change.get("fields") or {}).get("frontName") or name
            )
        elif kept["op"] == "delete":
            await made_still(sub, tab, kept, name)
            out, _op, reverse = await carry_out(sub, tab, {"op": "delete", "name": kept["name"]})
        else:
            out, reverse = await made_again(sub, tab, kept)
            if tab.slug == "custom":
                code = "custom_undone"
                pictures = kept.get("pictures")
                if pictures and not await pictures_back(sub, kept["fields"]["frontName"], pictures):
                    code = "custom_undone_picture"
            if "cards" in kept:
                return await cards_again(request, tab, sub, out, kept["cards"], name, reverse)
        undo = keep_undo(sub, tab.slug, reverse, name) if reverse else ""
        return done(request, tab, out, code, name, q=q, undo=undo, note=note, sub=sub)

    async def made_again(
        sub: str, tab: Tab, kept: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        change = {k: v for k, v in kept.items() if k not in ("pictures", "cards", "item", "had")}
        item = kept.get("item")
        if item is None:
            out, _op, reverse = await carry_out(sub, tab, change)
            return out, reverse
        there = await list_undo.equals(decks, sub, tab.kind, item)
        had = kept.setdefault("had", 0 if tab.slug in ("templates", "tags") else len(there))
        if len(there) <= had:
            try:
                out, _op, reverse = await carry_out(sub, tab, change)
                return out, reverse
            except DeckError as exc:
                try:
                    there = await list_undo.equals(decks, sub, tab.kind, item)
                except DeckError:
                    raise exc from None
                if len(there) <= had:
                    raise
        if tab.slug == "pins":
            return {}, None
        name = str(item.get("name") or item.get("frontName") or "")
        return {}, {"op": "delete", "name": name, "made": list_undo.shown(tab.kind, there[-1])}

    async def made_still(sub: str, tab: Tab, kept: dict[str, Any], name: str) -> None:
        if tab.slug == "custom":
            hit = await account_lists.custom_now(decks, sub, None, str(kept["name"]))
        else:
            got = await account_lists.read(decks, sub, tab.kind)
            want = str(kept["name"]).casefold()
            hit = next((i for i in got["items"] if str(i["name"]).casefold() == want), None)
        if hit is None:
            raise DeckError("not_found", f"Nothing was undone: “{name}” {list_undo.GONE}")
        now = list_undo.shown(tab.kind, hit)
        same = all(now[k] == v for k, v in kept["made"].items() if k not in account_lists.PICTURE_FIELDS)
        if same and tab.slug == "templates":
            using = await list_undo.cards_with(decks, sub, str(kept["name"])) or []
            same = {c["oracle_id"] for c in using} <= set(kept.get("given") or ())
        if not same:
            raise DeckError("changed", f"Nothing was undone: “{name}” {list_undo.STILL_THERE}")

    async def cards_again(
        request: Request,
        tab: Tab,
        sub: str,
        out: dict[str, Any],
        cards: list[dict[str, Any]] | None,
        name: str,
        reverse: dict[str, Any] | None,
    ) -> Response:
        q = q_of(request.query_params)
        if cards is None:
            undo = keep_undo(sub, tab.slug, reverse, name) if reverse else ""
            return done(request, tab, out, "template_unknown", name, q=q, undo=undo)
        rest, other = await list_undo.give_cards_back(decks, sub, cards)
        note = list_undo.other_words(other)
        if rest:
            undo = keep_undo(sub, tab.slug, {"op": "recat", "cards": rest}, name)
            return done(request, tab, out, "template_part", name, q=q, undo=undo, note=note, sub=sub)
        if reverse:
            reverse["given"] = [c["oracle_id"] for c in cards]
        undo = keep_undo(sub, tab.slug, reverse, name) if reverse else ""
        code = "list_part" if note else "list_undone"
        return done(request, tab, out, code, name, q=q, undo=undo, note=note, sub=sub)

    async def pictures_back(sub: str, name: str, pictures: dict[str, str]) -> bool:
        try:
            p = await decks.propose_lists(
                sub, "custom_cards", [{"op": "edit", "name": name}], picture=pictures
            )
            out = await decks.apply(sub, p["proposal_id"], via="browser")
        except DeckError:
            return False
        return (out.get("result") or {}).get("verified") is not False

    async def entries_with(sub: str, tag: dict[str, Any] | None) -> list[tuple[int, str]] | None:
        try:
            records, _tags, complete = await state.collection.whole(sub)
        except CollectionError:
            return None
        if not tag or not complete:
            return None
        return [
            (int(rec["id"]), str(row_out(rec)["name"]))
            for rec in records
            if int(tag["id"]) in collection_tags.record_tag_ids(rec)
        ]

    async def undo_tag_delete(
        request: Request, tab: Tab, sub: str, change: dict[str, Any], name: str
    ) -> Response:
        out: dict[str, Any] = {}
        if change["op"] == "create":
            create = {k: v for k, v in change.items() if k != "entries"}
            try:
                out = await account_lists.hand_change(decks, sub, tab.kind, create)
            except DeckError:
                have = await read_tab(sub, tab, fresh=True)
                if not any(str(t.get("name") or "").casefold() == name.casefold() for t in have["items"]):
                    raise
        entries = change["entries"]
        q = q_of(request.query_params)
        if entries is None:
            return done(request, tab, out, "btag_unknown", name, q=q)
        left = await state.collection.put_tag_back(sub, change["name"], entries)
        if not left:
            return done(request, tab, out, "btag_undone", name, q=q)
        rest = keep_undo(sub, tab.slug, {"op": "retag", "name": change["name"], "entries": left}, name)
        return done(request, tab, out, "btag_part", name, q=q, undo=rest)

    @server.custom_route(PAGE + "/custom/picture", methods=["POST"], include_in_schema=False)
    async def picture_post(request: Request) -> Response:
        tab = BY_SLUG["custom"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"{PAGE}/custom")
        posted = await limited_form(request, PICTURE_BODY_LIMIT, max_files=1, max_fields=20)
        if posted is TOO_BIG:
            exc = DeckError(
                "invalid", "The picture is larger than 1.5 MB, Archidekt's limit. Choose a smaller one."
            )
            return await fail(request, tab, exc, sub, sid, "", {})
        data: dict[str, str] = {}
        raw = b""
        if posted is not None:
            for k, v in posted.multi_items():
                if hasattr(v, "read"):
                    raw = await v.read()
                    if len(raw) > PICTURE_BODY_LIMIT:
                        raw = raw[: PICTURE_BODY_LIMIT + 1]
                else:
                    data[k] = str(v)
        if not check_csrf(sid, data):
            if wants_json(request):
                return JSONResponse(
                    {"ok": False, "message": "This form expired. Reload and try again."}, status_code=403
                )
            return page(TITLE, h.EXPIRED, sub=sub, sid=sid, status=403)
        name = (data.get("name") or "").strip()
        face = data.get("face") or "front"
        crop = None
        m = re.fullmatch(r"\s*(\d{1,6}),(\d{1,6}),(\d{1,6}),(\d{1,6})\s*", data.get("crop") or "")
        if m:
            crop = tuple(int(x) for x in m.groups())
        try:
            current_client.set(BROWSER_CLIENT_ID)
            out = await account_lists.set_picture(decks, sub, name, face, raw, crop)
        except DeckError as exc:
            return await fail(
                request, tab, exc, sub, sid, "cc-box", {"action": "edit", "was_name": name, "f_n": name}
            )
        return done(request, tab, out, "picture_saved", name)
