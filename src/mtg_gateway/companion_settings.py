from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import account_lists, deck_extras, modes, packages, prefs, proposals_view, recheck, refusals, ui
from .actions import COLLABORATOR_NOTE, collaborator_by_hand, collaborator_target, profile_url
from .archidekt import (
    FORMAT_IDS,
    FORMAT_NAMES,
    GAME_IDS,
    GAME_LABELS,
    ArchidektError,
    Deck,
    QuillDoc,
    featured_scryfall_id,
    format_label,
    hand_save,
    parse_deck,
    rich_text,
)
from .busy import busy_response
from .companion import DECK_CSP, FORMAT_CHOICES, INDENT, SETTINGS_OK_MESSAGES
from .companion_folders import MAY_HAVE_GONE_THROUGH, SNAPSHOT_KEPT, may_have_landed, own_words, writes_noted
from .deckpage import (
    SORTS,
    UNNAMED_DECK,
    VIEWS,
    card_image,
    cards_html,
    deck_check_html,
    deck_title,
    delete_box_html,
)
from .decks import (
    CATEGORY_FLAGS,
    MAX_CATEGORY_CHANGES,
    DeckError,
    category_change_rows,
    category_keys,
    category_line,
    current_client,
    deck_categories,
    deletes_categories,
    details_rows,
    one_click,
    parse_category_changes,
    parse_details,
    unused_category_changes,
)
from .digits import is_digits
from .merge import merge, put_back
from .pages import (
    BROWSER_CLIENT_ID,
    _csrf,
    browser_session,
    login_redirect_here,
    read_limited,
)
from .saves import BOOT, FORM_FIELD, Forms, form_number
from .theme import esc as _esc
from .theme import icon

NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

OK_SECTIONS = {
    "categories": "categories",
    "category_created": "categories",
    "category_deleted": "categories",
    "undone": "categories",
    "package_differs": "package",
    "categories_unused": "categories",
    "cover": "cover",
    "cover_auto": "cover",
    "tag_added": "tags",
    "tag_removed": "tags",
    "moved": "folder",
    "collaborator_added": "collaborators",
    "collaborator_removed": "collaborators",
    "package": "package",
    "template_added": "categories",
}
TEMPLATES_NONE_LEFT = "Every template's name is already a category in this deck."
TEMPLATES_NONE = (
    "You have no category templates yet. "
    + ui.text_link("Make one under Archidekt lists, Category templates", "/lists/templates")
    + "."
)

SETTINGS_CSS = """
.ds-wrap{display:grid;grid-template-columns:minmax(0,44rem);justify-content:center;gap:24px}
.ds-nav{display:none}
@media (min-width:1100px){main.wrap:has(> .ds-wrap){max-width:calc(66rem + 48px + 2 * var(--gutter))}}
@container (min-width:calc(66rem + 48px)){.ds-wrap{grid-template-columns:11rem minmax(0,44rem) 11rem}
  .ds-nav{display:block;position:sticky;top:12px;align-self:start;margin-top:118px}}
@media (min-width:1100px){@container (max-width:69.4em){.ds-wrap{gap:0} .ds{display:contents}
  .ds > *{order:2} .ds > :is(.ui-back-line,.ui-head,.ui-sub){order:0}
  .ds-nav{display:block;order:1;margin:0 0 1.25rem}
  .ds-wrap .ds-nav ol{display:grid;grid-template-rows:repeat(3,auto);grid-auto-flow:column;
    grid-auto-columns:minmax(0,1fr);gap:0 1rem;border-left:0}
  .ds-wrap .ds-nav li{margin:0}
  .ds-wrap .ds-nav a:not(:hover,:focus-visible){margin-left:0;border-left-color:var(--border-soft)}
  .ds-wrap .ds-nav a{margin-left:0;height:100%}}}
.ds-nav ol{list-style:none;margin:0;padding:0;border-left:2px solid var(--border-soft)}
.ds-nav a{display:flex;align-items:center;min-height:var(--ctl);padding:0 .75rem;color:var(--text-muted);
  text-decoration:none;font-weight:700;font-size:.92rem;margin-left:-2px;border-left:2px solid transparent}
.ds-nav a:hover,.ds-nav a:focus-visible{color:var(--text);border-left-color:var(--border)}
.ds-nav a.dz{color:var(--danger-text)}
.ds .ui-tafade > textarea{white-space:pre-wrap;overflow-wrap:break-word}
.ds .ds-card{margin:0 0 1rem;container-type:inline-size}
.ds .ds-card h2{display:flex;align-items:center;gap:.5rem}
.ds .ds-card > h2{margin-top:0}
.ds .ds-card.danger{border-color:var(--danger-fill)}
.ds .ds-note{margin:0 0 .75rem}
.ds .ui-row .help{margin:.15rem 0 0}
.ds .ui-row label{font-weight:700}
.ds .ui-row.plain .lab{font-weight:400}
.ds .ui-row.plain .ctl{justify-self:end}
@container (min-width:30.01em){ .ds .ui-row.plain{grid-template-columns:minmax(0,1fr) auto}
  .ds .ui-row.plain:not(:has(.help)){align-items:center}
  .ds .ui-row.plain:not(:has(.help)) .ctl{grid-row:1} }
.ds .ui-row.wctl{grid-template-columns:1fr}
.ds .ui-row.wctl .ctl{grid-column:1;grid-row:auto}
.ds .ui-row.full{grid-template-columns:1fr}
.ds .ui-row.full .ctl{grid-column:1;grid-row:auto}
.ds .ui-row .ctl input:not([type=checkbox]),.ds .ui-row .ctl select:not(.msel-native),
.ds .ui-row .ctl textarea{width:100%;
  margin:0}
.ds .ui-row .ctl textarea{display:block}
.ds .ds-switch{justify-content:flex-end;margin:0}
.ds .acts{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;border-top:1px solid var(--border-soft);
  padding-top:.75rem;margin-top:.75rem}
.ds .acts .btn,.ds .acts button{margin:0;width:auto}
.ds .acts > .ds-save{flex:1000 1 auto;min-width:0}
.ds .ds-save{justify-content:flex-end}
.ds .ds-save > .btn-primary{order:2}
.ds .acts > a.btn{flex:0 1 auto;justify-content:center;min-width:0;margin-left:auto}
.ds .ds-save[hidden]{display:none}
.ds .foot{margin:.5rem 0 0}
.ds ul.ds-list li .nm,.ds ul.ds-list li .who{font-weight:700;flex:1 1 auto;min-width:0}
.ds .collablist .who{display:flex;flex-direction:column;gap:.1rem}
.ds .collablist .when{color:var(--text-muted);font-size:.86rem;font-weight:400}
.ds .ds-list > .none{min-height:0;padding-block:0}
.ds .ds-list:has(> .none){margin-bottom:.75rem}
.ds .collablist form{margin:0}
.ds .collablist form button{margin:0;width:auto}
.ds ul.ds-cats li{display:grid;grid-template-columns:minmax(0,1fr) 4.5em max(var(--ctl),2.65em);
  container-type:inline-size;padding-block:.65rem .05rem}
.ds ul.ds-cats li .nm{grid-column:1;grid-row:1;min-width:0}
.ds .ds-cats .nm input{width:100%;min-width:0}
.ds .ds-cats .ds-sw,.ds form.catnew .ds-sw{display:flex;flex-wrap:wrap;gap:0 1rem;flex:0 1 auto}
.ds .ds-sw .switch{margin:0}
.ds .ds-cats .ds-sw{grid-column:1/-1}
.ds ul.ds-cats li .del{grid-column:3;grid-row:1;margin:0;min-height:var(--ctl);min-width:var(--ctl);
  width:auto;
  padding:0 .6rem}
.ds ul.ds-cats li .fixed{grid-column:3;grid-row:1;align-self:center;text-align:center}
.ds ul.ds-cats li .cnt{grid-column:2;grid-row:1;min-width:4.5em;justify-content:flex-end;
  color:var(--text-muted);font-size:.9rem;min-height:var(--ctl);display:inline-flex;align-items:center}
@container (max-width:16em){
  .ds ul.ds-cats li{grid-template-columns:minmax(0,1fr) max(var(--ctl),2.65em)}
  .ds ul.ds-cats li :is(.del,.fixed){grid-column:2}
  .ds ul.ds-cats li .cnt{grid-column:1;grid-row:2;justify-content:flex-start;min-width:0;min-height:0}
  .ds .ds-cats .ds-sw{grid-row:3} }
.ds .acts.ds-unused{justify-content:flex-end;border-top:0;padding-top:0;margin-top:.5rem}
.ds #catform:has(> .ds-unused):has(.ds-save[hidden]){display:flex;flex-wrap:wrap;gap:.5rem;
  align-items:flex-start}
.ds #catform:has(> .ds-unused):has(.ds-save[hidden]) > ul{flex:1 1 100%;padding-bottom:.75rem;
  margin-bottom:.25rem;border-bottom:1px solid var(--border-soft)}
.ds #catform:has(.ds-save[hidden]):has(> .ds-unused) > .acts{flex:1 1 auto;border-top:0;padding-top:0;
  margin-top:0}
.ds #catform:has(.ds-save[hidden]):has(> .ds-unused) > .acts.ds-unused{flex:0 1 auto;
  margin-left:auto}
@media (min-width:600px){
  .ds #catform:has(> .ds-unused) > .acts > .btn{min-width:16.5em} }
@container (max-width:18em){
  .ds #catform:has(.ds-save[hidden]):has(> .ds-unused) > .acts.acts{flex:1 1 100%}
  .ds #catform:has(> .ds-unused) > .acts > .btn.btn{flex:1 1 100%;min-width:0} }
.ds form.catnew{margin-top:1rem;border-top:1px solid var(--border-soft);padding-top:.75rem}
.ds form.catnew h3{margin:0 0 .4rem}
.ds form.catnew .row{display:flex;flex-wrap:wrap;gap:.4rem .9rem;align-items:center}
.ds form.catnew{container-type:inline-size}
.ds form.catnew .row input[type=text]{flex:1000 1 14rem;margin:0}
.ds form.catnew .row .btn{flex:0 1 auto;width:auto;margin:0 0 0 auto}
.ds form.catnew .row .ds-sw{flex:1 1 100%}
.ds .confirmform label.mv{display:block;font-weight:700;margin:.75rem 0 .25rem}
.ds .ds-cats + .acts{border-top:0;padding-top:.5rem}
@media (max-width:599.98px){.ds .ds-cats .ds-sw{width:100%;gap:0 .75rem}
  .ds form.catnew .ds-sw{width:100%;gap:0 .75rem}
  .ds form.catnew .row .btn{flex:1 1 100%}
  .ds .ds-sw .switch{margin:-6px 0;min-height:var(--ctl)}
  .ds ul.ds-cats li{padding-block:.5rem .3rem}}
@media (max-width:599.98px){ @container (max-width:25.2em){
  .ds .ds-cats .ds-sw,.ds form.catnew .ds-sw{flex-direction:column;align-items:flex-start;gap:0} } }
@media (min-width:600px){ @container (max-width:25.7em){
  .ds .ds-cats .ds-sw,.ds form.catnew .ds-sw{flex-direction:column;align-items:flex-start;gap:0}
  .ds .ds-sw .switch{margin:-6px 0;min-height:var(--ctl)}
  .ds ul.ds-cats li > .ds-sw{margin-bottom:.3rem} } }
.ds form.catnew .row .btn{max-width:100%;white-space:normal}
.ds .ds-cover{display:grid;grid-template-columns:auto minmax(0,1fr);gap:1rem;align-items:center;--pv:126px}
.ds .ds-cover .pv{width:var(--pv);max-width:none;aspect-ratio:4/3;border-radius:var(--radius-panel);
  object-fit:cover;background:var(--surface-2);display:grid;place-items:center;text-align:center;
  padding:0;margin:0}
.ds .ds-cover .pvbox{display:grid;--drop:clamp(0px,calc((1rem - 16px) * 999),calc(var(--pv) * .75))}
.ds .ds-cover .pvbox{justify-content:start}
.ds .ds-cover .pvbox > *{grid-area:1 / 1;align-self:start;justify-self:center}
.ds .ds-cover .pvbox > .small{display:grid;align-content:center;box-sizing:border-box;text-align:center;
  text-wrap:balance;width:max-content;min-width:calc(var(--pv) - var(--drop) * 2);
  max-width:max(var(--pv),6.6rem);
  min-height:calc(var(--pv) * .75 - var(--drop));margin-top:var(--drop);
  padding:8px max(0px,8px - var(--drop))}
.ds .ds-cover .field{margin:0}
.ds form.addtag{display:block}
.ds .ds-inline{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.ds .ds-inline > *{flex:1000 1 12rem;min-width:0}
.ds .ds-inline > .btn,.ds .ds-inline > button{flex:1 0 auto;width:auto;margin:0;max-width:100%;
  white-space:normal}
.ds .ds-inline .msel-btn,.ds .ui-row .ctl .msel-btn{max-width:100%}
.ds .ds-inline > button.msel-btn{flex:1000 1 12rem;width:auto}
.ds .ds-inline input,.ds form.catnew .row input[type=text]{padding-inline:min(1rem,4vw)}
.ds ul.taglist{display:flex;flex-wrap:wrap;gap:.5rem;margin:0 0 .75rem;padding:0}
.ds .follownote{display:flex;flex-direction:column;align-items:flex-start;gap:.5rem;margin:.75rem 0 0}
.ds .follownote p{margin:0;font-weight:400}
.ds .follownote p.lead{font-weight:700}
@container (max-width:30em){ .ds .ds-cover{grid-template-columns:1fr} }
@container (max-width:18em) or ((max-width:30em) and (min-width:432px)){
  .ds .ds-cover .pvbox > *{justify-self:start}
  .ds .ds-cover .pvbox > .small{text-align:left;padding-inline:0} }
@media (max-width:599.98px){
  .ds .ui-row.plain .ctl{justify-self:stretch}
  .ds .ui-row.plain .ctl > .btn{display:flex;width:100%;margin:0;white-space:normal}
  .ds .ds-cover{grid-template-columns:1fr;--pv:168px}
  .ds .ds-inline{flex-wrap:wrap}.ds .ds-inline > *{flex:1 1 100%}
  .ds .ds-inline > .btn,.ds .ds-inline > button{flex:1 1 100%;width:100%}
  .ds .acts .btn,.ds .acts button{flex:1 1 auto;white-space:normal;min-width:0}
  .ds .acts > a.btn{flex:1 1 auto;margin-left:0}
  .ds #catform:has(.ds-save[hidden]):has(> .ds-unused) > .acts.ds-unused{flex:1 1 100%}}
.ds .ds-pkg h2{display:flex;align-items:center;gap:.5rem}
.ds .ds-pkg h2 svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em)}
.mtgbox.ds-tplbox .body .tree ~ p{margin-top:.75rem}
"""


NO_NEW_COVER = "Nothing to save: the deck has that cover already."
NOTHING_TO_SAVE = "Nothing to save: no name or switch was changed."
WITHOUT_CATEGORY = " "
MADE_AS = {"name": "rename_to"}


class ChangedMeanwhile(DeckError):
    pass


CHANGING_NOW = "The deck is being changed in another place. Nothing was saved. Try again."
SEE_BELOW = "It may have gone through: this page shows what Archidekt has now."
FORM_BYTES = 65_536
TOO_BIG_WORDS = "This page sent more than the gateway takes at once. Nothing was saved."
EXPIRED_WORDS = "This form expired. Reload and try again."
STILL_SAVING = "Archidekt is still saving this change; the review page shows how far it got."


def json_refusal(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"ok": False, "message": message}, status_code=status, headers=NO_STORE)


def wants_json(data: dict[str, str]) -> bool:
    return data.get("json") == "1"


COUNTS_TITLE = modes.CATEGORY_CONFIRM_TITLES[modes.CATEGORY_COUNTS_CONFIRM]
DELETE_TITLE = modes.CATEGORY_CONFIRM_TITLES[modes.CATEGORY_DELETE_CONFIRM]


SENT_AWAY_KEPT = 500
KEPT_FORMS = 500
MAIN_WORDS = {
    "name": "Deck name",
    "description": "Description",
    "deck_format": "Format",
    "edh_bracket": "Commander bracket",
    "private": "Private",
    "unlisted": "Unlisted",
    "theorycrafted": "Theorycrafted",
    "game": "Game type",
}
MAIN_SWITCHES = ("private", "unlisted", "theorycrafted")
BRACKETS = {
    "": "No bracket set",
    "1": "Exhibition (1)",
    "2": "Core (2)",
    "3": "Upgraded (3)",
    "4": "Optimized (4)",
    "5": "cEDH (5)",
}
NOTHING_CHANGED = "Nothing to save: nothing on the form was changed."
STAYS = " changed in another place since and stays as it is."
SAVE_AGAIN = "Yours is still here: save again to put it in its place."
PICK_AGAIN = "Change it again if you still want to."


def main_values(deck: Deck) -> dict[str, str]:
    return {
        "name": deck.name,
        "description": _digest(rich_text(deck.description)),
        "deck_format": deck.format or "",
        "edh_bracket": str(deck.edh_bracket or ""),
        "private": "1" if deck.private else "",
        "unlisted": "1" if deck.unlisted else "",
        "theorycrafted": "1" if deck.theorycrafted else "",
        "game": next((k for k, i in GAME_IDS.items() if i == deck.game), "any"),
    }


def _digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").strip().encode()).hexdigest()[:32]


def posted_main_values(data: dict[str, str]) -> dict[str, str]:
    out = {k: "1" if data.get(k) else "" for k in MAIN_SWITCHES}
    if not data.get("theorycrafted_shown"):
        del out["theorycrafted"]
    for k in ("name", "description", "deck_format", "edh_bracket", "game"):
        if k in data:
            out[k] = data[k]
    if "name" in out:
        out["name"] = out["name"].strip()
    if "description" in out:
        out["description"] = _digest(out["description"])
    if not out.get("game", "any"):
        del out["game"]
    return out


def main_detail(key: str, value: str) -> Any:
    if key in MAIN_SWITCHES:
        return bool(value)
    if key == "edh_bracket":
        return int(value) if value else None
    return value


def main_shown(key: str, deck: Deck) -> str:
    value = rich_text(deck.description) if key == "description" else main_values(deck)[key]
    if key in MAIN_SWITCHES:
        return "on" if value else "off"
    if key == "edh_bracket":
        return BRACKETS[value]
    if key == "deck_format":
        return format_label(value) if value else "No format set"
    if key == "game":
        return GAME_LABELS.get(value, "Any")
    return short_text(value)


def cover_of(deck: Deck) -> str:
    return (featured_scryfall_id(deck.featured) or "").lower()


def short_text(value: str) -> str:
    text = " ".join(value.split())
    return f"“{text[:80]}{'…' if text[80:] else ''}”" if text else "empty"


def listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def stays_text(words: list[str]) -> str:
    return f"{listed(words)} {'was' if len(words) == 1 else 'were'}{STAYS}"


PACKAGE_WORDS = {"keywords": "Keywords", "budget": "Budget", "format_list": "Intended formats"}


def package_values(block: dict[str, Any]) -> dict[str, str]:
    return {
        "keywords": str(block.get("keywords") or ""),
        "budget": str(block["budget"]) if block.get("budget") in (1, 2, 3, 4) else "",
        "format_list": "\n".join(FORMAT_NAMES[i] for i in packages.format_ids(block.get("intendedFormats"))),
    }


def package_shown(key: str, stored: dict[str, str]) -> str:
    if key == "budget":
        return f"is now {packages.BUDGETS.get(int(stored[key] or 0) or None)}"
    if key == "format_list":
        names = [format_label(n) for n in stored[key].split("\n") if n]
        return f"are now {', '.join(names) or 'empty'}"
    return f"are now {short_text(stored[key])}"


def undone_text(changed: bool, left: list[str]) -> str:
    if not left:
        return (
            "Undone on Archidekt. A snapshot of the deck as it was before is under History."
            if changed
            else "Nothing to undo: it is already as it was before that change."
        )
    if not changed:
        return f"Nothing was undone: {stays_text(left)}"
    return f"The rest was undone. {stays_text(left)}"


def category_baseline_fields(c: dict[str, Any], key: str | None = None) -> str:
    cid = key or str(int(c["id"]))
    out = f"<input type='hidden' name='was_name_{cid}' value='{_esc(c['name'])}'>"
    for key, _label, _field, _inv in CATEGORY_FLAGS:
        out += f"<input type='hidden' name='was_{key}_{cid}' value='{'1' if c[key] else '0'}'>"
    return out


STALE_PANEL = (
    f"Not saved: {recheck.reason_text(recheck.REASON_CHANGED)} Nothing was sent to Archidekt. "
    "The panel now shows the deck as it is: make your changes again, then save."
)
STALE_PAGE = (
    f"Not saved: {recheck.reason_text(recheck.REASON_CHANGED)} Nothing was sent to Archidekt. "
    "This is what it shows now: do it again if you still want it."
)
CATEGORY_FIELD_WORDS = {"name": "The name", **{key: f"“{label}”" for key, label, _f, _i in CATEGORY_FLAGS}}


def stale_categories_error() -> DeckError:
    return DeckError("stale", STALE_PANEL, fresh=True)


def category_changes_from_form(
    deck: Deck, data: dict[str, str], stays: list[str] | None = None
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    keys = dict(category_keys(deck))
    posted = [m.group(1) for k in data if (m := re.fullmatch(r"name_(d?[0-9]+)", k))]
    for cid in posted:
        known: dict[str, Any] = {"name": data.get(f"was_name_{cid}")}
        typed = " ".join((data.get(f"name_{cid}") or "").split())
        wanted: dict[str, Any] = {"name": typed or known["name"]}
        for key, _label, _field, _inv in CATEGORY_FLAGS:
            known[key] = data.get(f"was_{key}_{cid}") == "1"
            wanted[key] = data.get(f"{key}_{cid}") == "1"
        c = keys.get(cid)
        if c is None or known["name"] is None or (not c["record"] and known["name"] != c["name"]):
            if wanted != known:
                raise stale_categories_error()
            continue
        stored = {key: c["name"] if key == "name" else bool(c[key]) for key in known}
        got = merge(known, wanted, stored)
        if got.clashes:
            if stays is None:
                raise stale_categories_error()
            stays.extend(f"{CATEGORY_FIELD_WORDS[key]} of “{c['name']}”" for key in got.clashes)
        if got.changed:
            entry: dict[str, Any] = {"id": int(cid)} if c["record"] else {"category": c["name"]}
            for key in got.changed:
                entry["rename_to" if key == "name" else key] = got.values[key]
            changes.append(entry)
    return changes


def add_settings_routes(server: MCPServer, state: AppState, h: SimpleNamespace) -> None:
    EXPIRED = h.EXPIRED
    apply_now = h.apply_now
    check_csrf = h.check_csrf
    decks = h.decks
    form = h.form
    page = h.page
    s = h.s

    def row(lab: str, help_html: str, ctl: str, cls: str = "", hint_id: str = "") -> str:
        idp = f" id='{hint_id}'" if hint_id else ""
        help_part = f"<p class='help'{idp}>{help_html}</p>" if help_html else ""
        return (
            f"<div class='ui-row {cls}'><p class='lab'>{lab}</p>{help_part}<div class='ctl'>{ctl}</div></div>"
        )

    def settings_form(
        deck: Deck,
        csrf: str | None,
        values: dict[str, str] | None = None,
        error: str = "",
        *,
        error_in: str = "",
        folders: dict[str, Any] | None = None,
        collaborators: list[dict[str, Any]] | None = None,
        following: list[str] | None = None,
        follow_hint: str = "",
        typed_tag: str = "",
        ok: str = "",
        cat_values: dict[str, str] | None = None,
        pkg_values: dict[str, str] | None = None,
        templates: list[dict[str, Any]] | None = None,
        template_error: str = "",
        undo: str = "",
    ) -> str:
        v = values or {}

        def note(section: str) -> str:
            if error and error_in == section:
                return ui.notice(error, "error", role="alert", cls="ds-note", id=f"{section}-msg")
            if not error and ok in SETTINGS_OK_MESSAGES and OK_SECTIONS.get(ok) == section:
                return ui.notice(SETTINGS_OK_MESSAGES[ok], "ok", role="status", cls="ds-note") + undo
            return ""

        fmt_current = v.get("deck_format", deck.format or "")
        description = v.get("description", rich_text(deck.description))

        def sel(flag: bool) -> str:
            return " selected" if flag else ""

        fmt_opts = (
            "" if fmt_current in FORMAT_CHOICES else "<option value='' selected>No format set</option>"
        ) + (
            "".join(
                f"<option value='{_esc(n)}'{sel(fmt_current == n)}>{_esc(format_label(n))}</option>"
                for n in FORMAT_CHOICES
            )
        )
        bracket_current = v.get("edh_bracket", str(deck.edh_bracket or ""))
        bracket_opts = "".join(
            f"<option value='{k}'{' selected' if bracket_current == k else ''}>{_esc(label)}</option>"
            for k, label in BRACKETS.items()
        )
        bracket_off = "" if FORMAT_IDS.get(str(fmt_current or "")) == FORMAT_IDS["commander"] else " disabled"
        private = v.get("private", "") if values else ("1" if deck.private else "")
        unlisted = v.get("unlisted", "") if values else ("1" if deck.unlisted else "")
        theorycrafted = v.get("theorycrafted", "") if values else ("1" if deck.theorycrafted else "")
        game_current = v.get("game") or next((k for k, i in GAME_IDS.items() if i == deck.game), "any")
        game_opts = "".join(
            f"<option value='{k}'{sel(game_current == k)}>{_esc(label)}</option>"
            for k, label in (("any", "Any"), *GAME_LABELS.items())
        )
        did = _esc(deck.id)
        title = deck_title(deck)
        baseline = {k: v.get(f"was_{k}", now) for k, now in main_values(deck).items()}

        def switch(name: str, on: str) -> str:
            return (
                f"<label class='switch ds-switch'><input id='{name}' type='checkbox' name='{name}' value='1'"
                + (" checked" if on else "")
                + "><span class='track'></span><span class='sr-only'>"
                + name.capitalize()
                + "</span></label>"
            )

        is_package = packages.block_of(deck) is not None
        if error_in == "package" and not is_package:
            error_in = ""
        main_note = (
            ui.notice(error, "error", role="alert", cls="ds-note")
            if error and not error_in
            else (
                ui.notice(SETTINGS_OK_MESSAGES[ok], "ok", role="status", cls="ds-note")
                if ok in SETTINGS_OK_MESSAGES and ok not in OK_SECTIONS
                else ""
            )
        )
        sections = [
            ("main", "Main settings"),
            *([("package", "Package")] if is_package else []),
            ("categories", "Categories"),
            ("cover", "Cover image"),
            ("tags", "Deck tags"),
            ("folder", "Folder"),
            ("collaborators", "Collaborators"),
            ("delete", "Delete this deck"),
        ]
        nav = (
            "<nav class='ds-nav' aria-label='Sections'><ol>"
            + "".join(
                f"<li><a href='#{'ds-' + k if k in ('main', 'delete') else k}'"
                f"{' class=dz' if k == 'delete' else ''}>{_esc(t)}</a></li>"
                for k, t in sections
            )
            + "</ol></nav>"
        )
        return (
            "<div class='ds-wrap'>"
            + nav
            + f"<div class='ds'>{ui.back_link('Deck', f'/decks/{did}')}"
            + ui.page_head("Deck settings", f"“{title}”" + (" · package" if is_package else ""))
            + f"<form method='post' action='/decks/{did}/settings' class='panel ds-card settings' "
            "id='ds-main' "
            f"data-draft='settings:{did}'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            + "".join(
                f"<input type='hidden' name='was_{k}' value='{_esc(was)}'>" for k, was in baseline.items()
            )
            + "<h2>Main settings</h2>"
            + main_note
            + row(
                "<label for='name'>Deck name</label>",
                "",
                f"<textarea id='name' name='name' class='oneline' rows='1' required maxlength='200' "
                f"autocomplete='off'>{_esc(v.get('name', deck.name))}</textarea>",
            )
            + row(
                "<label for='deck_format'>Format</label>",
                "",
                f"<select id='deck_format' name='deck_format'>{fmt_opts}</select>",
            )
            + row(
                "<label for='edh_bracket'>Commander bracket</label>",
                "Commander only. Changing the format clears it. It does not influence the estimated "
                "bracket on the deck page.",
                f"<select id='edh_bracket' name='edh_bracket' aria-describedby='edh_bracket-why'"
                f"{bracket_off}>{bracket_opts}</select>",
                hint_id="edh_bracket-why",
            )
            + "<div class='ui-row full'><p class='lab'><label for='description'>Description</label></p>"
            "<div class='ctl'><div class='ui-tafade'><textarea id='description' name='description' "
            f"rows='8'>{_esc(description)}</textarea></div></div></div>"
            + row(
                "<label for='private'>Private</label>",
                "The deck is only visible to you.",
                switch("private", private),
            )
            + row(
                "<label for='unlisted'>Unlisted</label>",
                "Viewable with a direct link, but not shown in lists.",
                switch("unlisted", unlisted),
            )
            + row(
                "<label for='theorycrafted'>Theorycrafted</label>",
                "Left out of Archidekt's “In decks” view unless you choose to show it.",
                "<input type='hidden' name='theorycrafted_shown' value='1'>"
                + switch("theorycrafted", theorycrafted),
            )
            + row(
                "<label for='game'>Game type</label>",
                "Where the deck is played: paper, MTGO or Arena.",
                f"<select id='game' name='game'>{game_opts}</select>",
            )
            + f"<div class='acts ds-save'><button class='btn btn-primary'>{icon('check')} Save changes"
            f"</button><a class='btn' href='/decks/{did}'>Cancel</a></div>"
            "<p class='muted small foot' data-instant='Each change is saved to Archidekt as you make it; a "
            "snapshot of the deck as it was before is kept under History.'>Saved to Archidekt when you press "
            "Save changes; a snapshot of the deck as it was before is kept under History.</p></form>"
            + (package_section(deck, csrf, note("package"), pkg_values) if is_package else "")
            + categories_section(deck, csrf, note("categories"), cat_values)
            + template_box_html(deck, csrf, templates, open=templates is not None, error=template_error)
            + cover_section(deck, csrf, note("cover"))
            + tags_section(deck, csrf, note("tags"), typed_tag if error_in == "tags" else "")
            + folder_section(deck, csrf, folders, note("folder"))
            + collaborator_section(
                deck,
                csrf,
                collaborators,
                following,
                follow_hint if error_in == "collaborators" else "",
                note("collaborators"),
            )
            + "<section class='panel ds-card danger' id='ds-delete'><h2>Delete this deck</h2>"
            + row(
                f"{icon('history')} A snapshot is kept under History; no copy is made on Archidekt.",
                "",
                f"<a class='btn btn-outline-danger' href='/decks/{did}/delete' data-box-open='delete'>"
                f"{icon('trash')} Delete deck…</a>",
                "plain",
            )
            + "</section></div></div>"
            + delete_box_html(deck, csrf, backups=bool(state.live.get("archidekt_backups")))
        )

    def package_section(
        deck: Deck, csrf: str | None, note: str = "", values: dict[str, str] | None = None
    ) -> str:
        did = _esc(deck.id)
        block = packages.block_of(deck) or {}
        stored = package_values(block)
        v = values or {}
        keywords = v.get("keywords", stored["keywords"])
        budget = v.get("budget", stored["budget"])
        picked = v.get("formats", stored["format_list"])
        baseline = "".join(
            f"<input type='hidden' name='was_{k}' value='{_esc(now)}'>" for k, now in stored.items()
        )
        return (
            f"<form method='post' action='/decks/{did}/package-settings#package' "
            "class='panel ds-card ds-pkg' "
            f"id='package'><input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}{baseline}"
            f"<h2>{icon('package')} Package</h2>"
            + note
            + row(
                "<label for='pkg-kw'>Keywords</label>",
                "Required. Words people search packages by, separated by commas.",
                f"<input id='pkg-kw' type='text' name='keywords' value='{_esc(keywords)}' required "
                f"maxlength='{packages.KEYWORDS_MAX}'>",
            )
            + row("Budget", "How much the cards cost, roughly.", deck_extras.budget_html(budget))
            + "<div class='ui-row full'><p class='lab' id='pkg-fl'>Intended formats</p><p class='help'>Pick "
            "every format the package is meant for.</p><div class='ctl'>"
            f"{deck_extras.formats_html(picked, labelled_by='pkg-fl')}</div></div>"
            f"<div class='acts'><button class='btn'>{icon('check')} Save package</button></div>"
            "<p class='muted small foot'>Saved to Archidekt when you press Save package; "
            "a snapshot of the deck as it was before is kept under History.</p></form>"
        )

    def template_box_html(
        deck: Deck,
        csrf: str | None,
        templates: list[dict[str, Any]] | None,
        *,
        open: bool = False,
        error: str = "",
    ) -> str:
        did = _esc(deck.id)
        have = {c["name"].casefold() for c in deck_categories(deck)}
        free = [t for t in templates or [] if t["name"].casefold() not in have]
        rows = "".join(
            f"<label><input type='checkbox' name='template' value='{_esc(t['name'])}'>{icon('tag')} "
            f"{_esc(t['name'])}</label>"
            for t in free
        )
        if templates is not None and not free:
            why = _esc(TEMPLATES_NONE_LEFT) if templates else TEMPLATES_NONE
            rows = f"<p id='tplbox-why'>{why}</p>"
        elif templates is None:
            rows = "<p class='muted small'>Your templates are listed here when the box opens.</p>"
        body = (
            f"<form id='tplbox-f' method='post' action='/decks/{did}/categories#categories' novalidate>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            "<input type='hidden' name='action' value='template'>"
            f"<p class='muted small' data-tpl-says{'' if free or templates is None else ' hidden'}>"
            "Each ticked template becomes a category with the template's name and switches; after that "
            "the two are not linked. Names the deck already has are left out.</p>"
            f"<div class='tree' role='group' aria-label='Templates'>{rows}</div>"
            f"<template class='tpl-icon'>{icon('tag')}</template>"
            f"<p class='muted small' data-tpl-says{'' if free or templates is None else ' hidden'}>"
            f"{icon('history')} A snapshot of the deck is kept first; one category is "
            "created per template, then the deck is read back. "
            + ui.text_link("Archidekt lists, Category templates", "/lists/templates")
            + "</p></form>"
            + (ui.notice(error, "error", role="alert", cls="boxnote") if error else "")
        )
        none = f"data-none-left='{_esc(TEMPLATES_NONE_LEFT)}' data-none='{_esc(TEMPLATES_NONE)}'"
        return ui.box(
            "tplbox",
            "Add from a template",
            body,
            actions=[
                ui.box_button("Cancel", cancel=True),
                ui.box_button(
                    "Add 1 category",
                    kind="primary",
                    form="tplbox-f",
                    icon_name="plus",
                    attrs="aria-describedby='tplbox-why'" if templates is not None and not free else "",
                ),
            ],
            open=open,
            close_href=f"/decks/{did}/settings#categories",
            cls="ds-tplbox",
        ).replace("<div class='ui-box", f"<div {none} class='ui-box", 1)

    def categories_section(
        deck: Deck, csrf: str | None, note: str = "", values: dict[str, str] | None = None
    ) -> str:
        did = _esc(deck.id)
        items = ""
        keys = category_keys(deck)
        names = [c["name"] for _k, c in keys]
        for cid, c in keys:
            name = _esc(c["name"])
            typed = values.get(f"name_{cid}") if values else None
            if typed is not None and values and " ".join(typed.split()) == values.get(f"was_name_{cid}"):
                typed = None
            shown = _esc(typed) if typed is not None else name

            def on(key: str, c: dict[str, Any] = c, cid: str = cid) -> bool:
                picked = bool(values) and values.get(f"{key}_{cid}") == "1"
                if values and picked != (values.get(f"was_{key}_{cid}") == "1"):
                    return picked
                return bool(c[key])

            switches = "".join(
                f"<label class='switch'><input type='checkbox' name='{key}_{cid}' value='1'"
                + (" checked" if on(key) else "")
                + f"><span class='track'></span><span class='t'>{_esc(label)}</span></label>"
                for key, label, _f, _i in CATEGORY_FLAGS
            )
            commander = " data-commander='1'" if c["commander"] else ""
            n = int(c["cards"])
            count = f"<span class='cnt'>{n} card{'s' if n != 1 else ''}</span>"
            delete = "<span class='fixed muted small'>built&nbsp;in</span>"
            if c["record"]:
                also = (
                    modes.CATEGORY_DELETING[modes.CATEGORY_COMMANDER_CONFIRM]
                    if c["commander"] or c["premier"] or c["name"].casefold() == "commander"
                    else modes.CATEGORY_DELETING[modes.CATEGORY_COUNTS_CONFIRM]
                    if c["name"].casefold() in ("sideboard", "maybeboard")
                    else ""
                )
                delete = (
                    f"<button class='btn btn-outline-danger del' form='catdel' name='delete' value='{cid}' "
                    f"data-name='{name}' data-cards='{n}' data-also='{_esc(also)}' "
                    f"aria-label='Delete “{name}”' "
                    f"title='Delete “{name}”'>{icon('trash')}</button>"
                )
            items += (
                f"<li data-cat='{cid}' data-name='{name}'{commander}>"
                f"<span class='nm'><label class='sr-only' for='cat-{cid}-name'>Name of “{name}”</label>"
                f"<input id='cat-{cid}-name' type='text' name='name_{cid}' value='{shown}' maxlength='60' "
                "required>" + category_baseline_fields(c, cid) + "</span>"
                f"<span class='ds-sw' role='group' aria-label='Switches of “{name}”'>{switches}</span>"
                f"{count}{delete}</li>"
            )
        unused = unused_category_changes(deck)
        more = len(unused) > MAX_CATEGORY_CHANGES
        unused = unused[:MAX_CATEGORY_CHANGES]
        new_switches = "".join(
            f"<label class='switch'><input type='checkbox' name='{key}' value='1'>"
            f"<span class='track'></span><span class='t'>{_esc(label)}</span></label>"
            for key, label, _f, _i in CATEGORY_FLAGS
        )
        unused_names = [u["category"] for u in unused]
        try:
            unused_wait = modes.category_wait(category_change_rows(deck, unused)[1]) if unused else None
        except DeckError:
            unused_wait = None
        unused_also = {
            modes.CATEGORY_COMMANDER_REASON: modes.CATEGORY_DELETING[modes.CATEGORY_COMMANDER_CONFIRM],
            modes.CATEGORY_COUNTS_REASON: modes.CATEGORY_DELETING[modes.CATEGORY_COUNTS_CONFIRM],
        }.get(unused_wait or "", "")
        return (
            "<section class='panel ds-card' id='categories' "
            "data-confirm-title='Change the commander category?' "
            f"data-confirm='{_esc(modes.CATEGORY_COMMANDER_CONFIRM)}' "
            f"data-counts-confirm-title='{_esc(COUNTS_TITLE)}' "
            f"data-counts-confirm='{_esc(modes.CATEGORY_COUNTS_CONFIRM)}' "
            f"data-delete-confirm-title='{_esc(DELETE_TITLE)}' "
            f"data-delete-confirm='{_esc(modes.CATEGORY_DELETE_CONFIRM)}' "
            f"data-names='{_esc(json.dumps(names))}' "
            f"data-words='{_esc(json.dumps(modes.CATEGORY_WORDS))}'>"
            "<h2>Categories</h2>"
            + note
            + f"<form method='post' action='/decks/{did}/categories#categories' id='catform'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            f"<ul class='ui-lines ds-list ds-cats'>{items or '<li class=muted>No categories yet.</li>'}</ul>"
            + (
                f"<div class='acts'><span class='ds-save'><button class='btn' name='action' value='save'>"
                f"{icon('check')} Save categories</button><button type='reset' class='btn'>Undo changes"
                "</button></span>"
                f"<a class='btn' href='/decks/{did}/settings?templates=1#categories' data-box-open='tplbox'>"
                f"{icon('layers')} Add template…</a></div>"
                + (
                    "<div class='acts ds-unused'>"
                    "<button class='btn btn-outline-danger' form='catunused' name='action' value='unused' "
                    f"data-names='{_esc(json.dumps(unused_names))}' data-also='{_esc(unused_also)}'>"
                    f"{icon('trash')} Delete unused categories "
                    + (f"({len(unused)} at a time)" if more else f"({len(unused)})")
                    + "</button></div>"
                    if unused
                    else ""
                )
                if items
                else ""
            )
            + "</form>"
            + f"<form method='post' action='/decks/{did}/categories#categories' id='catdel'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            + "".join(
                f"<input type='hidden' name='was_name_{cid}' value='{_esc(c['name'])}'>" for cid, c in keys
            )
            + "<input type='hidden' name='action' value='delete'></form>"
            + f"<form method='post' action='/decks/{did}/categories#categories' id='catunused'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            f"<input type='hidden' name='unused_names' value='{_esc(json.dumps(unused_names))}'></form>"
            + f"<form method='post' action='/decks/{did}/categories#categories' class='catnew' id='catnew'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            "<input type='hidden' name='action' value='create'>"
            "<h3><label for='newcat'>New category</label></h3><div class='row'>"
            "<input id='newcat' type='text' name='category' maxlength='60' required "
            f"{ui.hint_attrs('e.g. Removal|Removal')}>"
            "<span class='ds-sw' role='group' aria-label='Switches of the new category'>"
            f"{new_switches}</span>"
            f"<button class='btn'>{icon('plus')} Create category</button></div></form>"
            + "<p class='muted small foot'>Move single cards between categories on the deck page: from a "
            "card's menu, or by dragging it.</p></section>"
        )

    def cover_section(deck: Deck, csrf: str | None, note: str = "") -> str:
        did = _esc(deck.id)
        chosen = cover_of(deck)
        current = next((c for c in deck.cards if c.scryfall_uid.lower() == chosen), None) if chosen else None
        preview = card_image(current, "art_crop") if current else None
        seen: set[str] = set()
        prints: dict[str, set[str]] = {}
        for c in deck.cards:
            prints.setdefault(c.name, set()).add(c.scryfall_uid.lower())
        options = []
        for c in sorted(deck.cards, key=lambda c: ("Commander" not in c.categories, c.name.lower())):
            uid = c.scryfall_uid.lower()
            if not uid or uid in seen or not card_image(c):
                continue
            seen.add(uid)
            label = c.name + (" (commander)" if "Commander" in c.categories else "")
            if len(prints[c.name]) > 1:
                label += f" \u00b7 {c.set_code.upper()}\u00a0#{c.collector_number}"
            options.append(
                f"<option value='{_esc(uid)}'{' selected' if uid == chosen else ''}>{_esc(label)}</option>"
            )
        return (
            "<section class='panel ds-card coverbox' id='cover'><h2>Cover image</h2>"
            + note
            + f"<form method='post' action='/decks/{did}/cover#cover' class='ds-cover'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            f"<input type='hidden' name='was_cover' value='{_esc(chosen)}'>"
            + (
                f"<img class='pv coverart' src='{_esc(preview)}' alt='Current cover: {_esc(current.name)}'>"
                if preview and current
                else "<div class='pvbox'><span class='pv coverart none'></span>"
                "<span class='muted small'>Archidekt picks the image</span></div>"
            )
            + "<div class='field'><label for='cover_pick'>Art that fronts the deck</label>"
            "<div class='ds-inline'><select id='cover_pick' name='cover'>"
            f"<option value=''{'' if chosen else ' selected'}>Automatic (Archidekt picks)</option>"
            + "".join(options)
            + f"</select><button class='btn'>{icon('image')} Set cover</button></div></div></form>"
            "<p class='muted small foot'>Shown on the deck page, in your deck lists and on Archidekt.</p>"
            "</section>"
        )

    def tags_section(deck: Deck, csrf: str | None, note: str = "", typed: str = "") -> str:
        did = _esc(deck.id)
        csrf_in = f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        items = "".join(
            f"<li><span class='pill' title='{_esc(r.get('name'))}'>{_esc(r.get('name'))}</span>"
            f"<form method='post' action='/decks/{did}/tags#tags' class='inline'>{csrf_in}"
            "<input type='hidden' name='action' value='remove'>"
            f"<input type='hidden' name='relation_id' value='{int(r['id'])}'>"
            f"<input type='hidden' name='tag_name' value='{_esc(r.get('name'))}'>"
            f"<button class='icon-only' aria-label='Remove tag {_esc(r.get('name'))}' title='Remove tag'>"
            f"{icon('x')}</button>"
            "</form></li>"
            for r in deck.tag_relations
            if isinstance(r.get("id"), int) and r.get("name")
        )
        taken = [str(r["name"]) for r in deck.tag_relations if r.get("name")]
        bad = "id='tags-msg'" in note
        return (
            "<section class='panel ds-card tagbox' id='tags'><h2>Deck tags</h2>"
            + note
            + f"<ul class='plain taglist'>{items or '<li class=muted>No deck tags yet.</li>'}</ul>"
            f"<form method='post' action='/decks/{did}/tags#tags' class='addtag'>{csrf_in}"
            "<input type='hidden' name='action' value='add'>"
            + row(
                "<label for='tagname'>Add a tag</label>",
                "<span id='tags-help'>Tags come from Archidekt's own tag list: type a few letters and pick "
                "one of its tags.</span>",
                "<div class='ds-inline'>"
                "<input id='tagname' type='text' name='name' maxlength='40' autocomplete='off' "
                "data-suggest='tags' data-suggest-src='/decks/api/tags?q=' data-suggest-delay='250' "
                f"data-suggest-exclude='{_esc(json.dumps(taken, ensure_ascii=False))}' "
                "data-suggest-none='No Archidekt tag by that name' placeholder='Find a tag' "
                f"value='{_esc(typed)}' "
                "aria-describedby='tags-help"
                + (" tags-msg' aria-invalid='true'" if bad else "'")
                + f" required><button class='btn'>{icon('tag')} Add tag</button></div>",
                "wctl",
            )
            + "</form></section>"
        )

    def folder_section(deck: Deck, csrf: str | None, folders: dict[str, Any] | None, note: str = "") -> str:
        did = _esc(deck.id)
        if not folders:
            return (
                "<section class='panel ds-card folderbox' id='folder'><h2>Folder</h2>"
                + note
                + ui.notice(
                    "Your folders could not be read from Archidekt right now.", "error", cls="ds-note"
                )
                + "</section>"
            )
        current = deck.parent_folder if deck.parent_folder is not None else folders["root_id"]
        opts = "".join(
            f"<option value='{f['id']}'{' selected' if f['id'] == current else ''}>"
            f"{_esc(INDENT * max(f['depth'] - 1, 0) + f['name'])}</option>"
            for f in folders["folders"]
            if not f.get("backup") or f["id"] == current
        )
        return (
            "<section class='panel ds-card folderbox' id='folder'><h2>Folder</h2>"
            + note
            + f"<form method='post' action='/decks/{did}/move#folder'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
            f"<input type='hidden' name='was_folder' value='{current}'>"
            + row(
                "<label for='folder_id'>This deck sits in</label>",
                "Manage folders on " + ui.text_link("My decks", "/decks") + ".",
                f"<div class='ds-inline'><select id='folder_id' name='folder_id'>{opts}</select>"
                f"<button class='btn'>{icon('folder')} Move</button></div>",
                "wctl",
            )
            + "</form></section>"
        )

    def collaborator_section(
        deck: Deck,
        csrf: str | None,
        rows: list[dict[str, Any]] | None,
        following: list[str] | None = None,
        follow_hint: str = "",
        note: str = "",
    ) -> str:
        did = _esc(deck.id)
        csrf_in = f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        if rows is None:
            listing = ui.notice(
                "The collaborators could not be read from Archidekt right now.", "error", cls="ds-note"
            )
        else:
            items = "".join(
                f"<li><span class='who'><span class='name'>{_esc(r['username'])}</span>"
                + (f"<span class='when'>added by {_esc(r['added_by'])}</span>" if r["added_by"] else "")
                + "</span>"
                f"<form method='post' action='/decks/{did}/collaborators#collaborators'>{csrf_in}"
                "<input type='hidden' name='action' value='remove'>"
                f"<input type='hidden' name='username' value='{_esc(r['username'])}'>"
                f"<button class='btn btn-outline-danger' aria-label='Remove “{_esc(r['username'])}”'>"
                f"{icon('trash')} Remove</button>"
                "</form></li>"
                for r in rows
            )
            empty = "<li class='none muted'>No collaborators yet. Only you can edit this deck.</li>"
            listing = f"<ul class='ui-lines ds-list collablist'>{items or empty}</ul>"
        taken = {str(r["username"]).casefold() for r in rows or []}
        people = sorted((n for n in following or [] if n.casefold() not in taken), key=str.casefold)
        if follow_hint:
            name = _esc(follow_hint)
            note = (
                "<div class='notice error follownote ds-note' id='collaborators-msg' role='alert'>"
                f"<p class='lead'>{name} isn't someone you follow on Archidekt.</p>"
                "<p>Follow them on their Archidekt profile, then add them here.</p>"
                f"<a class='btn' href='{_esc(profile_url(follow_hint))}' target='_blank' "
                f"rel='noreferrer noopener'>{icon('external')} Open {name} on Archidekt</a></div>"
            )
        if following is not None and not following:
            hint = (
                "You don't follow anyone on Archidekt yet. To find people, "
                + ui.text_link("search decks", "/search")
                + ", open a deck, then its owner's name, and press Follow."
            )
        elif following and not people:
            hint = "Everyone you follow on Archidekt is a collaborator already."
        else:
            hint = (
                "Only people you follow on Archidekt. They can change anything in this deck except its "
                "main settings."
            )
        described = "collab-help" + (" collaborators-msg" if "id='collaborators-msg'" in note else "")
        picker = (
            "data-suggest='list' "
            f"data-options='{_esc(json.dumps(people, ensure_ascii=False))}' "
            "data-suggest-head='People you follow' "
            "data-suggest-none='Not among the people you follow' "
            "placeholder='Pick someone you follow' "
            if people
            else "placeholder='Username' "
        )
        return (
            "<section class='panel ds-card collabbox' id='collaborators' "
            f"data-deck-name='{_esc(deck_title(deck))}' "
            f"data-note='{_esc(COLLABORATOR_NOTE)}'><h2>Collaborators</h2>"
            + listing
            + f"<form method='post' action='/decks/{did}/collaborators#collaborators' class='addtag'>"
            f"{csrf_in}<input type='hidden' name='action' value='add'>"
            + row(
                "<label for='collabname'>Add someone you follow</label>",
                f"<span id='collab-help'>{hint}</span>",
                "<div class='ds-inline'>"
                "<input id='collabname' type='text' name='username' maxlength='60' autocomplete='off' "
                "autocapitalize='none' spellcheck='false' "
                + picker
                + f"value='{_esc(follow_hint)}' aria-describedby='{described}'"
                + (" aria-invalid='true'" if "id='collaborators-msg'" in note else "")
                + f" required><button class='btn'>{icon('plus')} Add</button></div>",
                "wctl",
            )
            + "</form>"
            + note
            + "</section>"
        )

    async def collaborators_or_none(sub: str, deck_id: str) -> list[dict[str, Any]] | None:
        social = state.social
        if social is None:
            return None
        try:
            return await decks.short_reads.get(
                sub, ("editors", str(deck_id)), lambda: social.collaborators(sub, deck_id, owned=True)
            )
        except (DeckError, ArchidektError):
            return None

    async def following_or_none(sub: str) -> list[str] | None:
        social = state.social
        if social is None:
            return None
        try:
            return list((await social.following_names(sub)).values())
        except (DeckError, ArchidektError):
            return None

    LIST_FIELDS = ("template", "format")

    def sent_too_much(request: Request, sub: str, sid: str | None) -> Response:
        if request.headers.get("sec-fetch-mode") != "navigate":
            return json_refusal(TOO_BIG_WORDS, 413)
        return page(
            "Deck settings", ui.notice(TOO_BIG_WORDS, "error", role="alert"), sub=sub, sid=sid, status=413
        )

    async def form_with_lists(request: Request, limit: int = FORM_BYTES) -> dict[str, str] | None:
        from urllib.parse import parse_qs

        raw = await read_limited(request, limit)
        if raw is None:
            return None
        multi = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in multi.items()}
        for key in LIST_FIELDS:
            data[f"{key}_list"] = "\n".join(x for x in multi.get(key, []) if x)
        return data

    async def templates_or_none(sub: str) -> list[dict[str, Any]] | None:
        try:
            return (await account_lists.read(decks, sub, "templates"))["items"]
        except DeckError:
            return None

    def posted_package_values(data: dict[str, str]) -> dict[str, str]:
        def sorted_lines(text: str) -> list[str]:
            return sorted(text.split("\n"))

        return {
            shown: data.get(field, "")
            for shown, field in (("keywords", "keywords"), ("budget", "budget"), ("formats", "format_list"))
            if f"was_{field}" not in data
            or sorted_lines(data.get(field, "")) != sorted_lines(data[f"was_{field}"])
        }

    def unused_now(deck: Deck, data: dict[str, str]) -> list[dict[str, Any]]:
        found = unused_category_changes(deck)
        try:
            named = json.loads(data.get("unused_names") or "null")
        except ValueError:
            named = None
        if isinstance(named, list):
            found = [u for u in found if u["category"] in named]
        return found[:MAX_CATEGORY_CHANGES]

    async def folders_or_none(sub: str) -> dict[str, Any] | None:
        try:
            return await decks.folder_view(sub)
        except DeckError:
            return None

    def settings_problem(
        request: Request, deck_id: str, exc: DeckError, sub: str, sid: str | None
    ) -> Response:
        if busy := busy_response(exc, request, page, sub=sub, sid=sid, title="Deck settings"):
            return busy
        return page(
            "Cannot edit this deck",
            f"<div class='panel'><p>{_esc(exc)}</p>"
            f"<a class='btn' href='/decks/{_esc(deck_id)}'>Back</a></div>",
            sub=sub,
            sid=sid,
            status={"not_found": 404, "forbidden": 403}.get(exc.kind, 400),
        )

    @server.custom_route("/decks/{deck_id}/settings", methods=["GET"], include_in_schema=False)
    async def settings_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/settings")
        got = await asyncio.gather(
            decks.page_own_deck(sub, deck_id),
            folders_or_none(sub),
            collaborators_or_none(sub, deck_id) if is_digits(deck_id) else asyncio.sleep(0, None),
            following_or_none(sub),
            return_exceptions=True,
        )
        if isinstance(got[0], DeckError):
            return settings_problem(request, deck_id, got[0], sub, sid)
        for result in got:
            if isinstance(result, BaseException):
                raise result
        (deck, how), folders, collaborators, following = got
        ok = request.query_params.get("ok") or ""
        undo = ""
        if ok == "category_deleted":
            undo = undo_form(
                sub, sid, deck, request.query_params.get("undo") or "", back=f"/decks/{deck.id}/settings"
            )
        templates = None
        if request.query_params.get("templates"):
            try:
                templates = (await account_lists.read(decks, sub, "templates"))["items"]
            except DeckError as exc:
                return settings_problem(request, deck_id, exc, sub, sid)
        checking = deck_check_html(deck.id, how.get("read_at"), reload=False) if how.get("checking") else ""
        return settings_response(
            checking
            + settings_form(
                deck,
                _csrf(s, sid),
                folders=folders,
                collaborators=collaborators,
                following=following,
                ok=ok,
                templates=templates,
                undo=undo,
            ),
            sub,
            sid,
        )

    def undo_form(sub: str, sid: str | None, deck: Deck, pid: str, *, back: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid):
            return ""
        row = state.db.get_proposal(pid, sub)
        if (
            row is None
            or row.get("state") != "applied"
            or str(row.get("deck_id")) != str(deck.id)
            or not deletes_categories(row)
            or not row.get("snapshot_id")
        ):
            return ""
        return proposals_view.undo_box_form(_csrf(s, sid), row, back=back)

    def settings_response(body: str, sub: str, sid: str | None, status: int = 200) -> Response:
        return page(
            "Deck settings",
            body,
            sub=sub,
            sid=sid,
            status=status,
            current="/decks",
            csp=DECK_CSP,
            deck_css=True,
            heading=False,
            extra_css=SETTINGS_CSS + deck_extras.PACKAGE_FIELDS_CSS,
            extra_scripts=("decksettings.js", "undo-box.js"),
        )

    running = Forms()
    kept: OrderedDict[str, Response] = OrderedDict()

    def made_it(r: Response) -> bool:
        return r.status_code == 303 and not re.search(r"[?&]err=", r.headers.get("location", ""))

    async def once(
        sub: str, data: dict[str, str], work: Any, is_so: Callable[[dict[str, str]], Awaitable[bool]]
    ) -> Response:
        number = data.get(FORM_FIELD, "")
        if not number.startswith(BOOT):
            return await work()
        said = json.dumps([sub, sorted((k, v) for k, v in data.items() if k not in ("csrf", "next"))])
        key = hashlib.sha256(said.encode()).hexdigest()
        sent = dict(data)

        async def still() -> bool:
            try:
                return await is_so(sent)
            except (DeckError, ArchidektError):
                return True

        async def act_or_tell() -> Response:
            r = await work()
            if made_it(r):
                kept[key] = r
                while len(kept) > KEPT_FORMS:
                    kept.popitem(last=False)
            elif key in kept and await still():
                return kept[key]
            return r

        made, _before = await running.once(sub, data, act_or_tell, lambda r: False)
        return made if made is not None else await act_or_tell()

    async def hand_action(
        request: Request, deck_id: str, run: Any, *, ok: str, anchor: str, fresh: Any = None
    ) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/settings")
        data = await form_with_lists(request)
        if data is None:
            return sent_too_much(request, sub, sid)
        if not check_csrf(sid, data):
            if wants_json(data):
                return json_refusal(EXPIRED_WORDS, 403)
            return page("Deck settings", EXPIRED, sub=sub, sid=sid, status=403)
        data.pop("said", None)
        data.pop("made", None)
        return await once(
            sub,
            data,
            lambda: act(request, sub, sid, data, deck_id, run, ok, anchor, fresh),
            lambda sent: deck_is_so(sub, deck_id, anchor, sent),
        )

    async def deck_is_so(sub: str, deck_id: str, anchor: str, sent: dict[str, str]) -> bool:
        action = sent.get("action") or ""
        if anchor == "collaborators":
            rows = await state.social.collaborators(sub, deck_id) if state.social is not None else []
            on = {str(r["username"]).casefold() for r in rows}
            return ((sent.get("username") or "").strip().casefold() in on) is (action != "remove")
        deck = await decks.get_own_deck(sub, deck_id)
        if anchor == "cover":
            asked = (sent.get("cover") or sent.get("card") or "").strip().lower()
            return cover_of(deck) == asked if asked else not deck.raw.get("customFeatured")
        if anchor == "folder":
            at = deck.parent_folder
            at = (await decks.folders(sub))["root_id"] if at is None else at
            return str(at) == (sent.get("folder_id") or "").strip()
        if anchor == "tags":
            tags = {str(r.get("name") or "").casefold(): str(r.get("id")) for r in deck.tag_relations}
            if action == "remove":
                name = (sent.get("tag_name") or "").casefold()
                return name not in tags and sent.get("relation_id") not in tags.values()
            return " ".join((sent.get("name") or "").split()).casefold() in tags
        if anchor == "package":
            now = package_values(packages.block_of(deck) or {})
            return all(
                sorted(sent.get(k, "").split("\n"))
                in (sorted(v.split("\n")), sorted(sent.get(f"was_{k}", v).split("\n")))
                for k, v in now.items()
            )
        gone = action in ("unused", "delete")
        names = {c["name"].casefold(): str(c["id"]) for c in deck_categories(deck) if c["record"] or not gone}
        if action == "create":
            return " ".join((sent.get("category") or "").split()).casefold() in names
        if action == "template":
            return all(n.strip().casefold() in names for n in sent.get("template_list", "").split("\n"))
        if action == "unused":
            return not any(str(n).casefold() in names for n in json.loads(sent.get("unused_names") or "[]"))
        if action == "delete":
            cid = sent.get("delete") or ""
            name = sent.get("was_name", sent.get(f"was_name_{cid}", ""))
            return cid not in names.values() and name.casefold() not in names
        try:
            return not category_changes_from_form(deck, sent)
        except DeckError:
            return False

    async def main_is_so(sub: str, deck_id: str, sent: dict[str, str]) -> bool:
        stored = main_values(await decks.get_own_deck(sub, deck_id))
        posted = posted_main_values(sent)
        if not stored["edh_bracket"] and not any(
            is_commander(name) for name in (stored["deck_format"], posted.get("deck_format"))
        ):
            posted.pop("edh_bracket", None)
        return all(
            " ".join(v.split()) in (" ".join(stored[k].split()), sent.get(f"was_{k}"))
            for k, v in posted.items()
        )

    async def folder_is_so(sub: str, sent: dict[str, str]) -> bool:
        info = await decks.folders(sub)
        name = " ".join((sent.get("name") or "").split()).casefold()
        parent = (sent.get("parent_id") or "").strip() or str(info["root_id"])
        return any(
            f["name"].casefold() == name and (sent.get("folder_id") or "") == str(f["id"])
            if sent.get("action") == "rename"
            else f["name"].casefold() == name and str(f["parent"]) == parent
            for f in info["folders"]
        )

    async def act(
        request: Request,
        sub: str,
        sid: str | None,
        data: dict[str, str],
        deck_id: str,
        run: Any,
        ok: str,
        anchor: str,
        fresh: Any,
    ) -> Response:
        current_client.set(BROWSER_CLIENT_ID)
        try:
            with writes_noted() as written:
                code = await run(sub, data, sid) or ok
        except DeckError as exc:
            if anchor in ("cover", "tags", "folder", "collaborators") and may_have_landed(exc, written):
                extra = exc.extra
                exc = DeckError(
                    exc.kind, f"{refusals.sentence(exc)} {SEE_BELOW}", retry_after=exc.retry_after
                )
                exc.extra.update(extra)
            if wants_json(data):
                stale = bool(exc.extra.get("fresh"))
                answer: dict[str, Any] = {"ok": False, "message": str(exc), "fresh": stale}
                if stale and fresh is not None:
                    try:
                        answer.update(await fresh(sub, sid, data))
                    except DeckError:
                        answer["fresh"] = False
                    if data.get("page") == "deck" and answer["message"] == STALE_PANEL:
                        answer["message"] = STALE_PAGE
                return JSONResponse(answer, status_code=400, headers=NO_STORE)
            try:
                deck = await decks.get_own_deck(sub, deck_id)
            except DeckError as again:
                return settings_problem(request, deck_id, again, sub, sid)
            return settings_response(
                settings_form(
                    deck,
                    _csrf(s, sid),
                    error=str(exc),
                    error_in=anchor,
                    folders=await folders_or_none(sub),
                    collaborators=await collaborators_or_none(sub, deck.id),
                    following=await following_or_none(sub),
                    follow_hint=str(exc.extra.get("follow_username") or ""),
                    typed_tag=(data.get("name") or "")[:40] if data.get("action") == "add" else "",
                    cat_values=data
                    if anchor == "categories"
                    and (data.get("action") or "save") == "save"
                    and not exc.extra.get("fresh")
                    else None,
                    pkg_values=posted_package_values(data) if anchor == "package" else None,
                    templates=(await templates_or_none(sub) if data.get("action") == "template" else None),
                    template_error=str(exc) if data.get("action") == "template" else "",
                ),
                sub,
                sid,
                400,
            )
        if isinstance(code, Response):
            return code
        if wants_json(data):
            said = data.get("said") or SETTINGS_OK_MESSAGES.get(code, "Saved.")
            out: dict[str, Any] = {"ok": True, "message": said}
            if "made" in data:
                out["made"] = data["made"].split()
            if fresh is not None:
                try:
                    out.update(await fresh(sub, sid, data))
                except DeckError:
                    pass
            return JSONResponse(out, headers=NO_STORE)
        return RedirectResponse(f"/decks/{_esc(deck_id)}/settings?ok={code}#{anchor}", status_code=303)

    def confirm_form(
        action_url: str,
        csrf: str | None,
        fields: dict[str, str],
        question: str,
        note: str | list[str],
        yes: str,
        back: str,
        *,
        danger: bool = False,
        extra: str = "",
        answer: str = "confirmed",
        cancel: str = "Cancel",
        error: str = "",
    ) -> str:
        hidden = "".join(
            f"<input type='hidden' name='{_esc(k)}' value='{_esc(v)}'>" for k, v in fields.items()
        )
        return (
            f"<form method='post' action='{_esc(action_url)}' class='panel confirmform'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{hidden}"
            + ("" if FORM_FIELD in fields else form_number())
            + f"<input type='hidden' name='{_esc(answer)}' value='1'>"
            f"<h2>{_esc(question)}</h2>"
            + "".join(f"<p>{_esc(n)}</p>" for n in ([note] if isinstance(note, str) else note) if n)
            + extra
            + (f"<p class='notice error' role='alert'>{_esc(error)}</p>" if error else "")
            + f"<div class='actions'><a class='btn' href='{_esc(back)}'>{_esc(cancel)}</a>"
            + (
                f"<button class='btn btn-danger'>{icon('trash')} {_esc(yes)}</button>"
                if danger
                else f"<button class='btn btn-primary'>{icon('check')} {_esc(yes)}</button>"
            )
            + "</div></form>"
        )

    @server.custom_route("/decks/{deck_id}/collaborators", methods=["POST"], include_in_schema=False)
    async def collaborators_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], sid: str | None) -> str | Response:
            kind = {"add": "collaborator_add", "remove": "collaborator_remove"}.get(data.get("action") or "")
            if kind is None:
                raise DeckError("invalid", "Pick add or remove.")
            if data.get("confirmed") == "1":
                await collaborator_by_hand(decks, sub, deck_id, kind, data.get("username") or "")
                return "collaborator_added" if kind == "collaborator_add" else "collaborator_removed"
            deck = await decks.get_own_deck(sub, deck_id)
            _uid, name = await collaborator_target(decks, sub, deck, kind, data.get("username") or "")
            adding = kind == "collaborator_add"
            body = confirm_form(
                f"/decks/{deck.id}/collaborators#collaborators",
                _csrf(s, sid),
                {"action": data.get("action") or "", "username": name},
                f"Let “{name}” edit “{deck_title(deck)}” on Archidekt?"
                if adding
                else f"Stop “{name}” editing “{deck_title(deck)}” on Archidekt?",
                COLLABORATOR_NOTE if adding else "",
                f"Add “{name}”" if adding else f"Remove “{name}”",
                f"/decks/{deck.id}/settings#collaborators",
                danger=not adding,
            )
            return page("Confirm collaborator", body, sub=sub, sid=sid, current="/decks", deck_css=True)

        return await hand_action(request, deck_id, run, ok="collaborators", anchor="collaborators")

    @server.custom_route("/decks/{deck_id}/categories", methods=["POST"], include_in_schema=False)
    async def categories_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], sid: str | None) -> str | Response:
            one_click.set({})
            hand_save.set(True)
            deck = await decks.get_own_deck(sub, deck_id)
            read_at = time.monotonic()
            action = data.get("action") or "save"
            unused = action == "unused"
            move_field = pick_error = title_name = renamed = ""
            move_n = 0
            ok, yes = "categories", "Save categories"
            if action == "template":
                names = [n.strip() for n in data.get("template_list", "").split("\n") if n.strip()]
                if not names:
                    raise DeckError("invalid", "Tick at least one template.")
                changes: list[dict[str, Any]] = await account_lists.from_templates(
                    decks, sub, [{"action": "create", "from_template": n} for n in names]
                )
                ok, yes = "template_added", f"Add {len(names)} categor{'y' if len(names) == 1 else 'ies'}"
            elif action == "create":
                changes = [
                    {
                        "action": "create",
                        "category": " ".join((data.get("category") or "").split()),
                        **{key: True for key, _l, _f, _i in CATEGORY_FLAGS if data.get(key) == "1"},
                    }
                ]
                ok, yes = "category_created", "Create category"
            elif action == "delete":
                key = data.get("delete") or ""
                if not re.fullmatch(r"[0-9]{1,12}", key):
                    raise DeckError("invalid", "That category could not be identified.")
                cat = next((c for c in deck_categories(deck) if c["id"] == int(key)), None)
                if cat is None:
                    raise stale_categories_error()
                move = " ".join((data.get("move_to") or data.get("move_cards_to") or "").split())
                none = not move and (
                    data.get("no_category") == "1" or data.get("move_to") == WITHOUT_CATEGORY
                )
                changes = [
                    {
                        "action": "delete",
                        "id": int(key),
                        **({"move_cards_to": move} if move else {}),
                        **({"no_category": True} if none else {}),
                    }
                ]
                seen_name = data.get("was_name", data.get(f"was_name_{key}"))
                for field in [f for f in data if f.startswith("was_name")]:
                    del data[field]
                data["was_name"] = cat["name"]
                if seen_name is not None and seen_name != cat["name"] and wants_json(data):
                    return JSONResponse(
                        {
                            "ok": False,
                            "needs_confirm": True,
                            "title": modes.category_words("delete_title", name=cat["name"]),
                            "text": f"“{seen_name}” is called “{cat['name']}” now: it was renamed in another "
                            f"place. {modes.CATEGORY_DELETE_CONFIRM}",
                            "name": cat["name"],
                        },
                        headers=NO_STORE,
                    )
                if seen_name is not None and seen_name != cat["name"]:
                    renamed = f"“{seen_name}” is called “{cat['name']}” now: it was renamed in another place."
                    data.pop("confirmed", None)
                    data.pop("move_ok", None)
                ok, yes = "category_deleted", "Delete category"
                title_name, move_n = cat["name"], int(cat["cards"])
                if cat["cards"] and not cat["customs"] and not move and not none:
                    n = int(cat["cards"])
                    if data.get("move_ok") == "1" or data.get("confirmed") == "1":
                        pick_error = modes.CATEGORY_WORDS["pick_target"]
                    stays = (
                        ("Joins the deck" if n == 1 else "Join the deck")
                        if cat["not_in_deck"]
                        else ("Stays" if n == 1 else "Stay")
                    )
                    targets = (
                        "<option value='' disabled selected hidden>Pick a category…</option>"
                        f"<option value='{WITHOUT_CATEGORY}'>{stays}, without a category</option>"
                    ) + "".join(
                        f"<option value='{_esc(c['name'])}'>{_esc(c['name'])}</option>"
                        for c in deck_categories(deck)
                        if c["name"] != cat["name"]
                    )
                    has_cards = (
                        f"“{cat['name']}” still has {n} card{'s' if n != 1 else ''}. "
                        f"Pick where {'they go' if n != 1 else 'it goes'}."
                    )
                    move_field = (
                        f"<p>{_esc(has_cards)}</p>"
                        f"<label class='mv' for='move_to'>Its card{'s' if n != 1 else ''}</label>"
                        f"<select id='move_to' name='move_to' required>{targets}</select>"
                    )
            elif unused:
                changes = []
                changes = to_go = unused_now(deck, data)
                unused_names = [u["category"] for u in to_go]
                data["unused_names"] = json.dumps(unused_names)
                ok = "categories_unused"
                title_name = unused_names[0] if unused_names else ""
                yes = modes.category_words("unused_ok", name=title_name, n=len(unused_names))
            else:
                stays: list[str] | None = [] if data.get("undo") == "1" else None
                changes = category_changes_from_form(deck, data, stays)
                if not changes:
                    if stays is not None:
                        raise DeckError("invalid", undone_text(False, stays), fresh=True)
                    raise DeckError("invalid", NOTHING_TO_SAVE, fresh=True)
                if stays is not None:
                    data["said"] = undone_text(True, stays)
                data["made"] = " ".join(
                    k for k in ("name", *(f[0] for f in CATEGORY_FLAGS)) if MADE_AS.get(k, k) in changes[0]
                )
            if move_field:
                rows: list[dict[str, Any]] = [{"kind": "deck_category", "delete": True}]
                why: str | None = modes.CATEGORY_DELETE_CONFIRM
            else:
                wanted = parse_category_changes(changes) if changes else []
                if unused and not wanted:
                    raise DeckError(
                        "invalid",
                        "Nothing was deleted: no category of that list is unused any more."
                        if unused_category_changes(deck, 1)
                        else "The deck has no unused categories any more.",
                    )
                _plan, rows = category_change_rows(deck, wanted)
                why = modes.hand_edit_confirm("categories", rows)
            said_yes = not pick_error and (
                data.get("confirmed") == "1"
                or (data.get("move_ok") == "1" and why == modes.CATEGORY_DELETE_CONFIRM)
            )
            if why and not said_yes and wants_json(data) and action == "save":
                title = modes.CATEGORY_CONFIRM_TITLES[why]
                return JSONResponse(
                    {"ok": False, "needs_confirm": True, "title": title, "text": why}, headers=NO_STORE
                )
            if move_field and wants_json(data):
                raise DeckError("invalid", modes.CATEGORY_WORDS["pick_target"])
            if why and not said_yes:
                drop = ("csrf", "confirmed", "move_ok") + (("move_to", "move_cards_to") if move_field else ())
                fields = {k: v for k, v in data.items() if k not in drop}
                if action != "save":
                    fields["action"] = action
                note, title = why, modes.CATEGORY_CONFIRM_TITLES[why]
                if action == "create":
                    kind = "create_commander" if why == modes.CATEGORY_COMMANDER_CONFIRM else "create_counts"
                    title = modes.category_words(f"{kind}_title", name=changes[0]["category"])
                    note = modes.CATEGORY_WORDS[kind]
                if action in ("delete", "unused"):
                    title = modes.category_words("delete_title", name=title_name)
                    notes = [*([renamed] if renamed else []), modes.CATEGORY_DELETE_CONFIRM]
                    bare = bool(action == "delete" and changes and changes[0].get("no_category"))
                    if why == modes.CATEGORY_COMMANDER_CONFIRM and bare:
                        notes.append(
                            "It is no longer a commander, unless its other category makes it one."
                            if move_n == 1
                            else "They are no longer commanders, unless their other category makes them one."
                        )
                    elif why == modes.CATEGORY_COMMANDER_CONFIRM and action == "delete" and move_n:
                        notes.append(modes.category_words("move_commander", n=move_n))
                    elif why == modes.CATEGORY_COUNTS_CONFIRM and action == "delete" and move_n and not bare:
                        notes.append(modes.category_words("move_counts", n=move_n))
                    elif why != modes.CATEGORY_DELETE_CONFIRM:
                        said = modes.CATEGORY_DELETING.get(why, why)
                        notes.append(
                            said
                            if unused
                            else said.replace("Deleting it can", f"Deleting “{title_name}” can")
                        )
                    if unused:
                        title = modes.category_words("unused_title", name=title_name, n=len(unused_names))
                        notes.append(modes.category_names_line(unused_names))
                    elif not move_field:
                        notes.append(" ".join(category_line(r) for r in rows))
                    note = notes
                if wants_json(data):
                    text = note if isinstance(note, str) else " ".join(n for n in note if n)
                    return JSONResponse(
                        {"ok": False, "needs_confirm": True, "title": title, "text": text}, headers=NO_STORE
                    )
                body = confirm_form(
                    f"/decks/{deck.id}/categories#categories",
                    _csrf(s, sid),
                    fields,
                    title,
                    note,
                    yes,
                    f"/decks/{deck.id}/settings#categories",
                    danger=action in ("delete", "unused"),
                    extra=move_field,
                    answer="move_ok" if move_field else "confirmed",
                    cancel=modes.CATEGORY_WORDS["keep"] if action in ("delete", "unused") else "Cancel",
                    error=pick_error,
                )
                return page(
                    "Confirm categories",
                    body,
                    sub=sub,
                    sid=sid,
                    current="/decks",
                    deck_css=True,
                    status=400 if pick_error else 200,
                )
            p = await decks.propose_categories(sub, deck.id, changes, read=deck, read_at=read_at)
            decks.keep_no_backup(sub, p["proposal_id"])
            if wants_json(data):
                result = await decks.apply(sub, p["proposal_id"], via="browser")
                if result.get("state") != "applied":
                    raise DeckError("applying", STILL_SAVING, review_url=f"/proposals/{p['proposal_id']}")
                if data.get("page") == "deck":
                    out: dict[str, Any] = {"ok": True, **await cards_now(data, sub)}
                    if action == "delete":
                        out["undo_html"] = undo_form(
                            sub, sid, await read_back(sub), p["proposal_id"], back=f"/decks/{deck.id}"
                        )
                    return JSONResponse(out, headers=NO_STORE)
                return ok
            done = await apply_now(sub, p["proposal_id"], ok="categories", deck_id=deck.id)
            if done.headers.get("location") == f"/decks/{deck.id}?ok=categories":
                undo = f"&undo={p['proposal_id']}" if action == "delete" else ""
                return RedirectResponse(
                    f"/decks/{deck.id}/settings?ok={ok}{undo}#categories", status_code=303
                )
            return done

        async def read_back(sub: str) -> Deck:
            kept = one_click.get() or {}
            return kept.get("verified") or await decks.get_own_deck(sub, deck_id)

        async def cards_now(data: dict[str, str], sub: str) -> dict[str, Any]:
            deck = await read_back(sub)
            view = data.get("view") if data.get("view") in VIEWS else "text"
            sort = data.get("sort") if data.get("sort") in SORTS else "name"
            owned = {c.name.lower(): c.owned for c in deck.cards if c.owned} or None
            return {
                "cards_html": cards_html(
                    deck,
                    view=view,
                    group="category",
                    sort=sort,
                    q=(data.get("q") or "").strip()[:80],
                    own=True,
                    owned=owned,
                )
            }

        async def fresh(sub: str, sid: str | None, data: dict[str, str]) -> dict[str, Any]:
            if data.get("page") == "deck":
                return await cards_now(data, sub)
            return {"html": categories_section(await read_back(sub), _csrf(s, sid))}

        return await hand_action(request, deck_id, run, ok="categories", anchor="categories", fresh=fresh)

    @server.custom_route("/decks/{deck_id}/package-settings", methods=["POST"], include_in_schema=False)
    async def package_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], sid: str | None) -> str | Response:
            return await newest(lambda: save_package(sub, data))

        async def save_package(sub: str, data: dict[str, str]) -> str | Response:
            deck = await decks.get_own_deck(sub, deck_id)
            if packages.block_of(deck) is None:
                raise DeckError("invalid", "This deck is not a card package.")
            budget = data.get("budget") or ""
            wanted: dict[str, Any] = {
                "keywords": data.get("keywords", ""),
                "budget": int(budget) if re.fullmatch(r"[1-4]", budget) else None,
                "intended_formats": [f for f in data.get("format_list", "").split("\n") if f],
            }
            if budget and not re.fullmatch(r"[1-4]", budget):
                raise DeckError("invalid", "Nothing was saved: pick a budget from the list.")
            stored = package_values(packages.block_of(deck) or {})
            fields = {"keywords": "keywords", "budget": "budget", "intended_formats": "format_list"}
            typed = {f: data.get(f, "") for f in fields.values()}
            typed["format_list"] = "\n".join(sorted(typed["format_list"].split("\n")))
            known = {f: data.get(f"was_{f}", stored[f]) for f in typed}
            known["format_list"] = "\n".join(sorted(known["format_list"].split("\n")))
            got = merge(
                known, typed, {**stored, "format_list": "\n".join(sorted(stored["format_list"].split("\n")))}
            )
            if got.clashes:
                now = ", ".join(f"{PACKAGE_WORDS[f]} {package_shown(f, stored)}" for f in got.clashes)
                raise DeckError(
                    "invalid",
                    f"Changed in another place after this page was opened: {now}. Nothing was saved. "
                    f"{SAVE_AGAIN}",
                )
            wanted = {k: v for k, v in wanted.items() if fields[k] in got.changed}
            if not wanted:
                wanted["keywords"] = stored["keywords"]
            p = await propose_on(sub, deck, {"package": wanted})
            done = await apply_newest(sub, p["proposal_id"], deck)
            if done.headers.get("location") == f"/decks/{deck.id}?ok=saved":
                return RedirectResponse(f"/decks/{deck.id}/settings?ok=package#package", status_code=303)
            return done

        return await hand_action(request, deck_id, run, ok="package", anchor="package")

    @server.custom_route("/decks/{deck_id}/cover", methods=["POST"], include_in_schema=False)
    async def cover_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], _sid: str | None) -> str:
            uid = (data.get("cover") or data.get("card") or "").strip() or None
            if "was_cover" in data:
                deck = await decks.get_own_deck(sub, deck_id)
                stored = cover_of(deck)
                if stored not in (data["was_cover"], (uid or "").lower()):
                    now = next((c.name for c in deck.cards if c.scryfall_uid.lower() == stored), "")
                    raise DeckError(
                        "invalid",
                        "The cover was changed in another place after this page was opened: "
                        f"{f'it is now “{now}”' if now else 'Archidekt picks it now'}. Nothing was saved. "
                        f"{PICK_AGAIN}",
                    )
            done = await decks.set_cover(sub, deck_id, uid)
            if not done.get("changed"):
                raise DeckError("invalid", NO_NEW_COVER)
            if uid:
                state.db.save_deck_cover(done["deck_id"], uid.lower(), done["card_name"], owner_sub=sub)
            return "cover" if uid else "cover_auto"

        return await hand_action(request, deck_id, run, ok="cover", anchor="cover")

    @server.custom_route("/decks/{deck_id}/tags", methods=["POST"], include_in_schema=False)
    async def tags_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], _sid: str | None) -> str:
            if data.get("action") == "remove":
                rid = data.get("relation_id") or ""
                if not re.fullmatch(r"[0-9]{1,12}", rid):
                    raise DeckError("invalid", "That tag could not be identified.")
                await decks.remove_tag(sub, deck_id, int(rid))
                return "tag_removed"
            await decks.add_tag(sub, deck_id, data.get("name") or "")
            return "tag_added"

        return await hand_action(request, deck_id, run, ok="tag_added", anchor="tags")

    @server.custom_route("/decks/api/tags", methods=["GET"], include_in_schema=False)
    async def tag_lookup(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
        if not prefs.from_this_site(request):
            return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers=NO_STORE)
        try:
            names = await decks.tag_suggestions(sub, request.query_params.get("q", ""))
        except (DeckError, ArchidektError) as exc:
            status = {"not_linked": 409, "auth": 409, "rate_limited": 429}.get(exc.kind, 503)
            return JSONResponse({"ok": False, "error": exc.kind}, status, headers=NO_STORE)
        return JSONResponse({"ok": True, "names": names, "complete": False}, headers=NO_STORE)

    @server.custom_route("/decks/{deck_id}/move", methods=["POST"], include_in_schema=False)
    async def move_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, data: dict[str, str], _sid: str | None) -> str:
            fid = (data.get("folder_id") or "").strip()
            if not re.fullmatch(r"[0-9]{1,12}", fid):
                raise DeckError("invalid", "Pick a folder.")
            if data.get("was_folder"):
                deck, info = await decks.get_own_deck(sub, deck_id), await decks.folders(sub)
                stored = int(info["root_id"] if deck.parent_folder is None else deck.parent_folder)
                if str(stored) not in (data["was_folder"], fid):
                    now = next((f["name"] for f in info["folders"] if f["id"] == stored), "another folder")
                    raise DeckError(
                        "invalid",
                        "The deck was moved in another place after this page was opened: it is in "
                        f"“{now}” now. Nothing was moved. {PICK_AGAIN}",
                    )
            done = await decks.move_deck(sub, deck_id, int(fid))
            if not done["changed"]:
                raise DeckError("invalid", "Nothing was moved: the deck is in that folder already.")
            return "moved"

        return await hand_action(request, deck_id, run, ok="moved", anchor="folder")

    @server.custom_route("/decks/{deck_id}/delete", methods=["GET"], include_in_schema=False)
    async def delete_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/delete")
        return await h.deck_page_response(request, sub, sid, deck_id, box="delete")

    sent_away: dict[tuple[str, str], bool] = {}

    async def is_gone(sub: str, deck_id: str) -> bool:
        while len(sent_away) > SENT_AWAY_KEPT:
            sent_away.pop(next(iter(sent_away)))
        try:
            await decks.get_own_deck(sub, deck_id)
        except DeckError as exc:
            return exc.kind in ("not_found", "forbidden")
        return False

    @server.custom_route("/decks/{deck_id}/delete", methods=["POST"], include_in_schema=False)
    async def delete_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/delete")
        data = await form(request)
        if not check_csrf(sid, data):
            return page("Delete deck", EXPIRED, sub=sub, sid=sid, status=403)
        current_client.set(BROWSER_CLIENT_ID)
        written: dict[str, Any] = {}
        try:
            with writes_noted() as written:
                await decks.delete_deck(sub, deck_id, data.get("name") or "")
            sent_away[sub, deck_id] = True
        except DeckError as exc:
            sent = may_have_landed(exc, written)
            if sent:
                sent_away[sub, deck_id] = True
            if (sub, deck_id) in sent_away and await is_gone(sub, deck_id):
                return RedirectResponse("/decks?ok=deleted", status_code=303)
            return await h.deck_page_response(
                request,
                sub,
                sid,
                deck_id,
                box="delete",
                box_error=f"{refusals.sentence(exc)} {MAY_HAVE_GONE_THROUGH} {SNAPSHOT_KEPT}"
                if sent
                else str(exc),
                status={"not_found": 404, "forbidden": 403}.get(exc.kind, 400),
            )
        return RedirectResponse("/decks?ok=deleted", status_code=303)

    @server.custom_route("/folders", methods=["GET"], include_in_schema=False)
    async def folders_page(request: Request) -> Response:
        return RedirectResponse("/decks", status_code=303)

    def folders_problem(message: str) -> str:
        return (
            f"<p class='notice error'>{_esc(message)}</p>"
            "<p><a class='btn' href='/decks'>Back to My decks</a></p>"
        )

    @server.custom_route("/folders", methods=["POST"], include_in_schema=False)
    async def folders_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        data = await form(request)
        if not check_csrf(sid, data):
            return page("Folders", EXPIRED, sub=sub, sid=sid, status=403)
        return await once(
            sub, data, lambda: change_folder(sub, sid, data), lambda sent: folder_is_so(sub, sent)
        )

    async def change_folder(sub: str, sid: str | None, data: dict[str, str]) -> Response:
        current_client.set(BROWSER_CLIENT_ID)
        written: dict[str, Any] = {}
        try:
            if data.get("action") == "rename":
                fid = (data.get("folder_id") or "").strip()
                if not re.fullmatch(r"[0-9]{1,12}", fid):
                    raise DeckError("invalid", "Pick a folder to rename.")
                with writes_noted() as written:
                    await decks.rename_folder(sub, int(fid), data.get("name") or "")
                ok = "folder_renamed"
            else:
                pid = (data.get("parent_id") or "").strip()
                parent = int(pid) if re.fullmatch(r"[0-9]{1,12}", pid) else None
                if data.get("confirmed") != "1":
                    name, inside = await decks.check_new_folder(sub, data.get("name") or "", parent)
                    where = "your top level" if not inside["depth"] else f"“{inside['name']}”"
                    body = confirm_form(
                        "/folders",
                        _csrf(s, sid),
                        {"action": "create", "name": name, "parent_id": str(inside["id"])},
                        f"Create the folder “{name}” in {where} on Archidekt?",
                        "",
                        "Create folder",
                        "/decks",
                    )
                    return page("Confirm new folder", body, sub=sub, sid=sid, current="/decks", deck_css=True)
                with writes_noted() as written:
                    await decks.create_folder(sub, data.get("name") or "", parent)
                ok = "folder_created"
        except DeckError as exc:
            said = str(exc)
            if may_have_landed(exc, written):
                said = f"{refusals.sentence(exc)} It may have gone through; look in My decks."
            return page("Folders", folders_problem(said), sub=sub, sid=sid, status=400, current="/decks")
        return RedirectResponse(f"/decks?ok={ok}", status_code=303)

    @server.custom_route("/decks/{deck_id}/settings", methods=["POST"], include_in_schema=False)
    async def settings_post(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/settings")
        data = await form_with_lists(request, 100_000)
        if data is None:
            return sent_too_much(request, sub, sid)
        as_json = wants_json(data)
        if not check_csrf(sid, data):
            if as_json:
                return json_refusal(EXPIRED_WORDS, 403)
            return page("Deck settings", EXPIRED, sub=sub, sid=sid, status=403)

        async def save() -> Response:
            try:
                return await newest(lambda: save_main(sub, sid, data, deck_id, as_json))
            except DeckError as exc:
                if as_json:
                    return json_refusal(str(exc))
                return page(
                    "Deck settings", f"<p class='notice error'>{_esc(exc)}</p>", sub=sub, sid=sid, status=400
                )

        return await once(sub, data, save, lambda sent: main_is_so(sub, deck_id, sent))

    async def save_main(
        sub: str, sid: str | None, data: dict[str, str], deck_id: str, as_json: bool
    ) -> Response:
        current_client.set(BROWSER_CLIENT_ID)
        try:
            deck = await decks.get_own_deck(sub, deck_id)
        except DeckError as exc:
            if as_json:
                return json_refusal(str(exc))
            return page(
                "Deck settings", f"<p class='notice error'>{_esc(exc)}</p>", sub=sub, sid=sid, status=400
            )
        if as_json and data.get("undo"):
            return await undo_main(sub, deck, data["undo"])
        stored = main_values(deck)
        posted = posted_main_values(data)
        known = {k: data.get(f"was_{k}", stored[k]) if "was_name" in data else stored[k] for k in posted}

        def refused(message: str, status: int = 400) -> Response:
            if as_json:
                return JSONResponse(
                    {"ok": False, "message": message, **main_now(deck)}, status_code=status, headers=NO_STORE
                )
            values = {**stored, "description": rich_text(deck.description)}
            for k, now in posted.items():
                if now != known[k]:
                    values[k] = data.get(k, "")
            return settings_response(settings_form(deck, _csrf(s, sid), values, message), sub, sid, status)

        if posted.get("edh_bracket", "") not in BRACKETS:
            return refused("Nothing was saved: pick a bracket from the list.")
        got = merge(known, posted, stored)
        if got.clashes:
            now = ", ".join(f"{MAIN_WORDS[k]} is now {main_shown(k, deck)}" for k in got.clashes)
            picked = all(k not in ("name", "description") for k in got.clashes)
            then = PICK_AGAIN if picked and as_json else SAVE_AGAIN
            return refused(
                f"Changed in another place after this page was opened: {now}. Nothing was saved. {then}"
            )
        details = {
            k: data.get(k, "").replace("\r\n", "\n") if k == "description" else main_detail(k, posted[k])
            for k in got.changed
        }
        if "was_name" not in data and not is_commander(details.get("deck_format") or deck.format):
            details.pop("edh_bracket", None)
        if not details:
            return refused(NOTHING_CHANGED)
        cleared = clears_bracket(deck, details)
        if cleared:
            details["edh_bracket"] = None
        elif "deck_format" in details and not is_commander(details["deck_format"]):
            details.pop("edh_bracket", None)
        try:
            p = await propose_on(sub, deck, details)
        except ChangedMeanwhile:
            raise
        except DeckError as exc:
            return refused(str(exc))
        ok = "saved_bracket" if cleared else "saved"
        if as_json:
            return await apply_main(sub, deck, p["proposal_id"], SETTINGS_OK_MESSAGES[ok])
        done = await apply_newest(sub, p["proposal_id"], deck)
        if done.headers.get("location") == f"/decks/{deck.id}?ok=saved":
            return RedirectResponse(f"/decks/{deck.id}/settings?ok={ok}#ds-main", status_code=303)
        return done

    async def newest(work: Callable[[], Awaitable[Any]]) -> Any:
        for _ in range(2):
            try:
                return await work()
            except ChangedMeanwhile:
                continue
        return await work()

    async def apply_newest(sub: str, pid: str, deck: Deck) -> Response:
        done = await apply_now(sub, pid, ok="saved", deck_id=deck.id)
        row = state.db.get_proposal(pid, sub) or {}
        if made_it(done) or row.get("state") != "pending" or row.get("status") != "needs_look":
            return done
        with contextlib.suppress(DeckError):
            decks.reject(sub, pid, via="browser")
        raise ChangedMeanwhile("invalid", CHANGING_NOW)

    async def propose_on(sub: str, deck: Deck, details: dict[str, Any]) -> dict[str, Any]:
        p = await decks.propose_deck_details(sub, deck.id, details)
        rows = (state.db.get_proposal(p["proposal_id"], sub) or {}).get("rows") or []
        if "package" in details:
            seen = [packages.text(packages.block_of(deck) or {})]
            base = [r["before"] for r in rows if r.get("field") == "package"]
        else:
            seen = [befores(r) for r in details_rows(deck, parse_details(details))[1]]
            base = [befores(r) for r in rows]
        if seen != base:
            with contextlib.suppress(DeckError):
                decks.reject(sub, p["proposal_id"], via="browser")
            raise ChangedMeanwhile("invalid", CHANGING_NOW)
        return p

    def befores(row: dict[str, Any]) -> list[Any]:
        return [row.get(k) for k in ("field", "before", "before_text")]

    def is_commander(name: Any) -> bool:
        return FORMAT_IDS.get(str(name or "")) == FORMAT_IDS["commander"]

    def clears_bracket(deck: Deck, details: dict[str, Any]) -> bool:
        return (
            deck.edh_bracket is not None
            and bool(details.keys() & {"deck_format", "edh_bracket"})
            and not is_commander(details.get("deck_format") or deck.format)
        )

    def main_now(deck: Deck) -> dict[str, Any]:
        return {"was": main_values(deck), "description": rich_text(deck.description)}

    def as_main(key: str, value: Any) -> str:
        if key in MAIN_SWITCHES:
            return "1" if value else ""
        if key == "description":
            return _digest(rich_text(value))
        return str(value or "")

    async def apply_main(sub: str, deck: Deck, pid: str, message: str) -> Response:
        try:
            result = await decks.apply(sub, pid, via="browser")
        except DeckError as exc:
            row = state.db.get_proposal(pid, sub) or {}
            written = row.get("result") or {}
            lost = may_have_landed(exc, written)
            with contextlib.suppress(DeckError):
                decks.reject(sub, pid, via="browser")
            if exc.kind == "stale" and not lost:
                raise ChangedMeanwhile("invalid", CHANGING_NOW) from exc
            now: dict[str, Any] = {}
            try:
                now = main_now(await decks.get_own_deck(sub, deck.id))
            except DeckError:
                pass
            asked = {k: as_main(k, v) for k, v in (row.get("changes") or {}).items() if k in MAIN_WORDS}
            if lost and now and asked and all(now["was"][k] == v for k, v in asked.items()):
                title = now["was"]["name"] or UNNAMED_DECK
                told = f"{message} {SNAPSHOT_KEPT}" if written.get("snapshot_id") else message
                back = {}
                if row.get("snapshot_id"):
                    state.db.edit_proposal_result(pid, sub, lambda was: {**(was or {}), "told_saved": True})
                    back = {"undo": pid}
                return JSONResponse(
                    {"ok": True, "message": told, **now, "title": title, **back}, headers=NO_STORE
                )
            told = str(own_words(exc, written))
            if lost:
                told = f"{refusals.sentence(told)} {MAY_HAVE_GONE_THROUGH}"
            out: dict[str, Any] = {"ok": False, "message": told, **now, **({"lost": True} if lost else {})}
            return JSONResponse(out, status_code=400, headers=NO_STORE)
        if result.get("state") != "applied":
            return JSONResponse(
                {"ok": False, "message": STILL_SAVING, "review_url": f"/proposals/{pid}"},
                status_code=202,
                headers=NO_STORE,
            )
        made = (state.db.get_proposal(pid, sub) or {}).get("changes") or {}
        out = main_now(deck)
        out["was"].update({k: as_main(k, v) for k, v in made.items() if k in MAIN_WORDS})
        if "description" in made:
            out["description"] = rich_text(made["description"])
        title = out["was"]["name"] or UNNAMED_DECK
        return JSONResponse(
            {"ok": True, "message": message, **out, "title": title, "undo": pid}, headers=NO_STORE
        )

    async def undo_main(sub: str, deck: Deck, pid: str) -> Response:
        row = state.db.get_proposal(pid, sub) if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pid) else None
        snap = state.db.get_snapshot(str((row or {}).get("snapshot_id") or ""), sub)
        if (
            row is None
            or snap is None
            or row.get("kind") != "details"
            or not (row.get("state") == "applied" or (row.get("result") or {}).get("told_saved"))
            or str(row.get("deck_id")) != str(deck.id)
        ):
            return json_refusal(
                "That change can't be undone from here any more. Its snapshot is under History."
            )
        before = parse_deck(snap["deck"])
        made = {k: as_main(k, v) for k, v in row["changes"].items() if k in MAIN_WORDS}
        had = main_values(before)
        text = before.description or ""
        for step in state.db.page_session(sub, snap["id"], told_saved=True):
            if step["id"] == pid:
                break
            earlier = state.db.get_proposal(step["id"], sub) or {}
            done = earlier.get("changes") or {}
            if step["kind"] == "details" and isinstance(done, dict):
                had.update({k: as_main(k, v) for k, v in done.items() if k in MAIN_WORDS})
                docs = [
                    r.get("after_doc") for r in earlier.get("rows") or [] if r.get("kind") == "description"
                ]
                text = str(next(filter(None, docs), None) or done.get("description", text) or "")
        stored = main_values(deck)
        got = put_back({k: had[k] for k in made}, made, stored)
        details = {k: QuillDoc(text) if k == "description" else main_detail(k, had[k]) for k in got.changed}
        notes = []
        if details.get("deck_format") == "":
            del details["deck_format"]
            notes.append("Archidekt can't set a deck back to having no format.")
        if details.get("edh_bracket") and not is_commander(details.get("deck_format") or deck.format):
            del details["edh_bracket"]
            notes.append(
                "The Commander bracket stays empty, because only a Commander deck has one."
                if deck.edh_bracket is None
                else "The Commander bracket can't be put back, because only a Commander deck has one."
            )
        if clears_bracket(deck, details):
            if details.get("edh_bracket", 0) is not None:
                notes.append("The Commander bracket was cleared, because only a Commander deck has one.")
            details["edh_bracket"] = None
        told = (
            f"Nothing was undone: {notes[0][0].lower()}{notes[0][1:]}"
            if not details and notes and not got.clashes
            else None
        )
        words = told or " ".join([undone_text(bool(details), [MAIN_WORDS[k] for k in got.clashes]), *notes])
        if not details:
            return JSONResponse({"ok": False, "message": words, **main_now(deck)}, 400, headers=NO_STORE)
        try:
            p = await propose_on(sub, deck, details)
        except ChangedMeanwhile:
            raise
        except DeckError as exc:
            return json_refusal(str(exc))
        return await apply_main(sub, deck, p["proposal_id"], words)
