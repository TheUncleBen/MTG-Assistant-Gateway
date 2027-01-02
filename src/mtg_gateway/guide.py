from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import card_models, modes, tool_labels, ui
from .collection import MAX_IMPORT_ROWS
from .decks import DECK_LIST_FRESH, DECK_LIST_STALE, MAX_RESTORE_ENTRIES
from .pages import DELETED_LIST, LOG_STAYS, _csrf, backups_keep, browser_session
from .theme import (
    ASSISTANT_PAGES,
    NAV_LINKS,
    binder_pages,
    icon,
    in_app,
    more_groups,
    offer_android,
    rail_extra,
    render,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .config import LiveSettings

_esc = html.escape
PAGE = "/guide"
TITLE = "Guide"
LEAD = "What you can do here, with or without an assistant."

GUIDE_CSS = """
.guide{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem;align-items:start}
.guide h2{overflow-wrap:break-word}
.guide .gside{min-width:0}
.gsearch{margin:0 0 .75rem}
.ui-head + .gsearch{margin-top:.5rem}
.gsearch label:not(.sr-only){display:block;font-weight:700;margin-bottom:.25rem}
.gsearch .status{min-height:1.2em;margin:.35rem 0 0}
.gsearch .status:empty{display:none}
.gcontents{display:block;columns:2 26em;column-gap:1rem;margin-top:1rem}
.gcontents .gpart{margin:0 0 1rem;break-inside:avoid;page-break-inside:avoid;container-type:inline-size}
@container (min-width:27em){ .gcontents .gtoc{columns:2;column-gap:1rem}
  .gcontents .gtoc li{break-inside:avoid}
  .gcontents .gtoc .half{break-after:column} }
.gnotice{margin:2rem 0 0;color:var(--text-muted);font-size:.86rem;max-width:60rem}
.gnotice p{margin:.4rem 0}
.gtoc{list-style:none;margin:0;padding:0;container-type:inline-size}
.gtoc li{margin:0}
.gtoc a{display:flex;align-items:center;gap:.5rem;min-height:var(--ctl);padding:.4rem .5rem;
  border-radius:var(--radius);color:var(--text);text-decoration:none;font-weight:700}
.gtoc a svg{color:var(--orange);width:max(18px, 1.2857em);height:max(18px, 1.2857em);flex:none}
@container (max-width:10em){
  .gtoc a{flex-direction:column;align-items:flex-start;justify-content:center;gap:.15rem} }
.gtoc a:hover,.gtoc a:focus-visible{background:var(--surface-2)}
.gmain .ui-head h1{display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 .35em;align-items:start}
.gmain .ui-head h1 svg{color:var(--orange);width:1.1em;height:1.1em;margin-top:calc(.5lh - .55em)}
@container (max-width:14em){.gmain .ui-head h1{display:block}
  .gmain .ui-head h1 svg{width:1em;margin:0 .14em 0 0;vertical-align:-.15em}}
.gturn{display:flex;flex-wrap:wrap;justify-content:space-between;gap:.75rem;margin:1.5rem 0 0;
  padding-top:1rem;
  border-top:1px solid var(--border-soft)}
.gturn .btn{margin:0;flex:1 1 11em;max-width:100%;display:inline-flex;align-items:center;gap:.4rem;
  min-width:0;justify-content:center;text-align:center}
.gturn .btn span{min-width:0;overflow-wrap:break-word}
@media (max-width:599.98px){.gturn .btn{flex-basis:100%}}
.gturn{container-type:inline-size}
@container (max-width:10em){ .gturn .btn{flex-wrap:wrap} }
.gturn .btn svg{flex:none}
.gturn a[rel=prev] svg{transform:rotate(90deg)}
.gturn a[rel=next] svg{transform:rotate(-90deg)}
.gresults .where{display:block;color:var(--orange-text);font-size:.8rem;font-weight:700}
.gsearch ul.gresults,ul.gresults{list-style:none;margin:.35rem 0 0;padding:0}
.gresults li{margin:0 0 .25rem}
.gresults a{display:block;padding:.4rem .6rem;border-radius:var(--radius);color:var(--text);
  text-decoration:none;border:1px solid var(--border-soft)}
.gresults a:hover,.gresults a:focus-visible{background:var(--surface-2);color:var(--text)}
.gresults .t{display:block;font-weight:700;overflow-wrap:break-word}
.gresults .snip{display:block;color:var(--text-muted);font-size:.86rem;overflow-wrap:break-word}
.gresults mark{background:var(--orange-tint);color:var(--text);border-radius:2px;padding:0 .1rem}
details.gnav{margin:0 0 .5rem}
details.gnav > summary{list-style:none;cursor:pointer;user-select:none;width:100%}
details.gnav > summary::-webkit-details-marker{display:none}
.gnav nav{margin-top:.5rem}
.guide .gnav ul{list-style:none;margin:0;padding:0}
.gnav > nav > ul > li{margin:0 0 .35rem}
.guide .gnav li ul{margin:.1rem 0 .25rem .75rem;border-left:2px solid var(--border-soft);padding-left:.35rem}
.gnav a{display:flex;align-items:center;gap:.5rem;padding:.4rem .6rem;border-radius:var(--radius);
  color:var(--text);text-decoration:none;min-height:2.2rem}
.gnav a{min-height:var(--ctl)}
.gnav .part{display:flex;align-items:flex-start;gap:.4rem;padding:.4rem .6rem;font-weight:800}
.gnav .part svg{color:var(--orange);flex:none;height:1lh}
.gnav li ul a{font-size:.95rem;color:var(--text-muted)}
.gnav a:hover{background:var(--surface-2);color:var(--text)}
.gnav a[aria-current=page]{background:var(--orange-tint);color:var(--text);font-weight:700;
  box-shadow:inset 3px 0 0 var(--orange)}
.gmain{min-width:0}
.gmain a:not([class]){color:var(--link);text-decoration:underline;text-underline-offset:.15em}
.gmain a:not([class]):hover{color:var(--orange-text)}
.gpart{margin:0 0 1.5rem}
.gpart > header{margin:0 0 .75rem}
.gpart > header h2{display:block}
.gpart > header h2 svg{color:var(--orange);width:1.1em;height:1.1em;vertical-align:-.15em;margin-right:.4rem}
.gpart > header p{margin:0;color:var(--text-muted)}
.gsec{margin:0 0 1rem;scroll-margin-top:4.5rem}
.gpart,.gsec h2{scroll-margin-top:4.5rem}
.gsec h2{display:flex;align-items:center;gap:.4rem}
.guide .anchor{color:var(--text-muted);text-decoration:none;font-weight:400;opacity:0;margin-left:auto;
  padding:0 .35rem;border-radius:var(--radius);font-size:.9em}
.guide h2:hover .anchor,
.guide .anchor:focus-visible{opacity:1}
.guide .anchor:hover{color:var(--orange-text);background:var(--surface-2)}
.guide ul,.guide ol{padding-left:1.2rem}
.guide li{margin:.2rem 0}
.guide p,.guide li{overflow-wrap:break-word}
.guide ul{margin:.5rem 0}
.guide .gmain .ui-head + *{margin-top:.5rem}
.guide .tip{border-left:4px solid var(--text-muted);padding:.5rem .75rem;background:var(--surface-2);
  border-radius:0 var(--radius) var(--radius) 0;margin:.75rem 0}
.guide .tip.warn{border-left-color:var(--orange);background:var(--orange-tint)}
.guide .tbl{overflow-x:auto;max-width:100%;container-type:inline-size}
.guide table{border-collapse:collapse;width:100%;font-size:.95rem}
.guide th,.guide td{text-align:left;vertical-align:top;padding:.4rem .5rem;overflow-wrap:break-word;
  border-bottom:1px solid var(--border-soft)}
.guide tbody tr:last-child,.guide tbody tr:last-child td{border-bottom:0}
.guide th{background:var(--surface-2);font-weight:700}
@container (min-width:32.01em){ .guide :is(th,td){min-width:10.5em} }
@container (max-width:32em){ @TABLES }
@container (max-width:38em){ @THREE_COLUMNS }
@container (max-width:43em){ @WIDE_TABLES }
.guide td:has(kbd){line-height:1.75}
.guide code,.guide kbd{font:inherit;font-size:.9em;background:var(--surface-2);border-radius:3px;
  padding:.05rem .3rem}
.guide code{display:inline-block;max-width:100%;box-sizing:border-box;vertical-align:baseline;
  line-height:1.3}
.guide kbd{border:1px solid var(--border);font-weight:700;white-space:nowrap}
.guide .gadv code{white-space:nowrap}
@container (max-width:14em){.guide .gadv code{padding-inline:.1rem}}
#adv-tools th:last-child{width:15rem}
.guide :is(p,li) code{margin-block:-.2em}
.guide .glue{white-space:nowrap}
.guide .glue code{white-space:normal}
.gtop{position:fixed;right:var(--gutter);bottom:1.5rem;z-index:7;display:inline-flex;align-items:center;gap:.4rem;
  box-shadow:var(--shadow)}
.gtop.hide{display:none}
@media screen{ body main.wrap.wrap:has(> .gtop){padding-bottom:var(--foot-room,5.5rem)} }
.gtop svg{transform:rotate(180deg)}
@media (max-width:599px){.gtop{bottom:calc(4.5rem + env(safe-area-inset-bottom))}}
@container (max-width:20em){
  .guide:has(details.gnav) .gside{position:relative}
  .guide:has(details.gnav) .gsearch label{display:flex;align-items:center;min-height:var(--ctl);margin-top:0;
    padding-right:calc(var(--ctl) + .5rem)}
  details.gnav,.guide:has(details.gnav) .gsearch{margin:0}
  .guide:has(details.gnav){gap:.25rem}
  details.gnav > summary{position:absolute;top:0;right:0;width:var(--ctl);height:var(--ctl);
    min-height:0;padding:0;justify-content:center}
  details.gnav > summary span{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);
    white-space:nowrap}
}
@media (min-width:900px){ @container (min-width:52em){
  .guide{grid-template-columns:minmax(9rem,min(16rem,30%)) minmax(0,44rem);gap:1.5rem;justify-content:center}
  .guide .gside{position:sticky;top:4rem;display:flex;flex-direction:column;
    max-height:calc(100vh - 4rem - var(--foot-room,5.5rem))}
  .guide .gsearch{flex:none}
  .guide .gresults{max-height:max(4rem,min(55vh,100vh - 19rem));overflow:auto;scroll-padding-block:24px}
  .guide .gnav{flex:0 1 auto;min-height:4rem;overflow:auto;padding-right:.25rem}
  .guide :is(.gnav,.gresults).more-end{
    -webkit-mask-image:linear-gradient(to bottom,#000 calc(100% - 24px),transparent);
    mask-image:linear-gradient(to bottom,#000 calc(100% - 24px),transparent)}
  .guide :is(.gnav,.gresults).more-start:not(.more-end){
    -webkit-mask-image:linear-gradient(to bottom,transparent,#000 24px);
    mask-image:linear-gradient(to bottom,transparent,#000 24px)}
  .guide :is(.gnav,.gresults).more-start.more-end{
    -webkit-mask-image:linear-gradient(to bottom,transparent,#000 24px,#000 calc(100% - 24px),transparent);
    mask-image:linear-gradient(to bottom,transparent,#000 24px,#000 calc(100% - 24px),transparent)}
  .gside .ui-search{--glass:.45rem}
  details.gnav > summary{display:none}
}}
@media (min-width:900px){ @container (min-width:52em) and (max-width:66em){
  .guide ~ .gtop{right:calc(var(--gutter) + max(0px,(100cqi - 61.5rem) / 2))}
}}
"""

_STACKED = """  :is(@T, @T :is(tbody, tr, td)){display:block;width:auto}
  @T thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);
    white-space:nowrap}
  @T tbody tr:not(:last-child){border-bottom:1px solid var(--border-soft)}
  @T tbody tr{padding:.35rem 0}
  @T tbody td{border:0;padding:.15rem 0;min-width:0}
  @T td[data-label]::before{content:attr(data-label);content:attr(data-label) / "";display:block;
    font-size:.85em;font-weight:700;color:var(--text-muted)}"""
for _mark, _table in (
    ("@TABLES", ".guide table"),
    ("@THREE_COLUMNS", ".guide table:has(th:nth-child(3))"),
    ("@WIDE_TABLES", ".guide table:has(th:nth-child(4))"),
):
    GUIDE_CSS = GUIDE_CSS.replace(_mark, _STACKED.replace("@T", _table))

HELD_CASES = (
    "a held change",
    "a change waiting for another change first",
    "a change another app had a hand in",
    "a change that replaces another app's change",
    "a change that another app's waiting change would replace",
)
PLAYTEST_TITLE = "Why Playtest opens Archidekt"
ADVANCED_TITLE = "Advanced: tool names"
PARTS: list[tuple[str, str, str, str, list[tuple[str, str, str]]]] = [
    (
        "tutorials",
        "play",
        "Tutorials",
        "Learn the site by doing: the first time through, one step at a time.",
        [
            ("tut-start", "home", "Start here"),
            ("tut-link", "link", "Link Archidekt"),
            ("tut-connect", "comment", "Connect your assistant"),
            ("tut-first-edit", "edit", "Your first deck edit"),
            ("tut-first-sim", "stats", "Your first solo test"),
        ],
    ),
    (
        "howto",
        "check",
        "How-to guides",
        "One task at a time, for when you already know your way around.",
        [
            ("how-new-deck", "plus", "Create a deck"),
            ("how-add-cards", "edit", "Add or change cards"),
            ("how-organise", "folder", "Settings, folders, tags and deleting"),
            ("how-approve", "proposals", "Apply a proposal"),
            ("how-restore", "undo", "Restore a snapshot"),
            ("how-compare", "swap", "Compare with a precon"),
            ("how-export", "download", "Export and import"),
            ("how-search", "search", "Find public decks and precons"),
            ("how-scan", "camera", "Scan a photo of your cards"),
            ("how-collection", "collection", "Use your binder"),
            ("how-playtest", "play", "Playtest a deck"),
            ("how-layout", "sun", "Change the theme or layout"),
            ("how-app", "download", "Use the Android app"),
            ("how-signout", "logout", "Sign out everywhere"),
        ],
    ),
    (
        "reference",
        "list",
        "Reference",
        "The facts, laid out to look things up.",
        [
            ("ref-assistant", "comment", "What the assistant can do"),
            ("ref-pages", "link", "Pages and addresses"),
            ("ref-approval", "proposals", "Approval modes and risk levels"),
            ("ref-keys", "keyboard", "Keyboard shortcuts"),
            ("ref-syntax", "edit", "Add a card and list syntax"),
            ("ref-formats", "download", "Export formats"),
            ("ref-tools", "list", ADVANCED_TITLE),
        ],
    ),
    (
        "explanation",
        "guide",
        "Explanation",
        "How things work behind the pages, and why they work that way.",
        [
            ("exp-approvals", "proposals", "Approvals, snapshots and backups"),
            ("exp-fresh", "refresh", "How lists stay fresh"),
            ("exp-assistant", "comment", "How the assistant works with you"),
            ("exp-privacy", "account", "Privacy and what is stored"),
            ("exp-playtest", "play", PLAYTEST_TITLE),
        ],
    ),
]


ADVANCED_INTRO = "Your assistant picks these for you. They are listed here in case you need the exact name."
WATCH_TOOLS = frozenset({"watch_card", "watch_deck", "unwatch", "list_watchlist", "card_price_history"})
_PROPOSES = frozenset(
    {
        "propose_deck_changes",
        "propose_clone_deck",
        "propose_deck_details",
        "propose_deck_categories",
        "propose_custom_card_changes",
        "propose_collection_changes",
        "propose_list_change",
        "propose_add_package",
        "propose_rest",
    }
)
_YOUR_PRESS = frozenset(
    {
        "propose_account_action",
        "propose_delete_deck",
        "propose_new_deck",
        "propose_restore_snapshot",
        "propose_profile_change",
    }
)
_CARD_PRESS = frozenset({"confirm_proposal", "undo_proposal", "confirm_waiting"})
_ASKS_TO_DELETE = frozenset(
    {"propose_delete_report", "propose_delete_snapshot", "propose_delete_scan_session", "remove_card_model"}
)
_CHECKS = frozenset({"check_deck_changes", "check_new_deck"})
_NOW = dict.fromkeys(
    (
        "propose_deck_social",
        "propose_comment",
        "propose_create_folder",
        "propose_collaborator",
        "propose_deck_help",
        "propose_report",
        "propose_contest_entry",
    ),
    "propose_account_action",
)
_ON_PROPOSALS = frozenset(
    {
        "apply_proposal",
        "reject_proposal",
        "amend_proposal",
        "withdraw_proposal",
        "combine_proposals",
    }
)


DECK_MENU = (
    "Rename…",
    "Move to folder…",
    "Deck settings",
    "Share…",
    "Export…",
    "Open on Archidekt",
    "Deck stats",
    "Deck reports",
    "History",
    "Compare with…",
    "Watch deck price",
    "Deck help…",
    "Contests…",
    "Report deck…",
    "Delete deck…",
)
WATCH_ENTRY = "Watch deck price"
PLAY_MENU = ("Goldfish", "Run test", "Playtest on Archidekt", "Play on EDHPlay")


def _asked(words: tool_labels.ToolWords) -> str:
    return f"“{_esc(words.ask)}”" + (f" ({_esc(words.note)})" if words.note else "")


def _does(raw: str) -> str:
    if raw in _PROPOSES:
        return "A change you approve first (a proposal), as your approval mode allows"
    if raw in _YOUR_PRESS:
        return "A proposal only your own press applies, in every approval mode"
    if raw in _CARD_PRESS:
        return "Only your own press on the card does it, in every approval mode"
    if raw in _ASKS_TO_DELETE:
        return "Gives you a link; only your own press there deletes it"
    if raw in _CHECKS:
        return "Checks the plan; saves and changes nothing"
    if raw in _ON_PROPOSALS:
        return "Acts on your proposals; applying follows your approval mode"
    if raw in ("run_deck_report", "play_more_games"):
        return "Runs a test report (Forge games too, when Forge is set up); nothing on Archidekt changes"
    if raw == "save_scan_session":
        return "Saves a scan draft on this gateway"
    if raw in WATCH_TOOLS - {"list_watchlist", "card_price_history"}:
        return "Your watchlist on this gateway; nothing on Archidekt changes"
    return "Reads; nothing changes"


def _anchor(target: str, label: str) -> str:
    return f"<a class='anchor' href='#{target}' aria-label='Link to “{_esc(label)}”'>#</a>"


def _sec(hid: str, label: str) -> str:
    return f"<h2 id='{hid}'>{_esc(label)}{_anchor(hid, label)}</h2>"


def _stackable(page: str) -> str:

    def one(m: re.Match[str]) -> str:
        head, body = m.group(1), m.group(2)
        names = [html.unescape(re.sub(r"<[^>]+>", "", h)) for h in re.findall(r"<th>(.*?)</th>", head, re.S)]
        head = head.replace("<tr>", "<tr role='row'>").replace("<th>", "<th role='columnheader'>")

        def row(r: re.Match[str]) -> str:
            cells = iter(names)
            return (
                "<tr role='row'>"
                + re.sub(
                    r"<td>", lambda _c: f"<td role='cell' data-label='{_esc(next(cells, ''))}'>", r.group(1)
                )
                + "</tr>"
            )

        body = re.sub(r"<tr>(.*?)</tr>", row, body, flags=re.S)
        return (
            f"<table role='table'><thead role='rowgroup'>{head}</thead>"
            f"<tbody role='rowgroup'>{body}</tbody></table>"
        )

    return re.sub(r"<table><thead>(.*?)</thead><tbody>(.*?)</tbody></table>", one, page, flags=re.S)


@dataclass(frozen=True)
class Guide:
    parts: list[tuple[str, str, str, str, list[tuple[str, str, str]]]]
    bodies: dict[str, str]

    @property
    def topics(self) -> list[tuple[str, str, str, str]]:
        return [(sid, ic, label, pid) for pid, _i, _t, _l, secs in self.parts for sid, ic, label in secs]

    def part_of(self, sid: str) -> tuple[str, str, str, str, list[tuple[str, str, str]]] | None:
        return next((p for p in self.parts if any(x[0] == sid for x in p[4])), None)

    def owner_of(self, anchor: str) -> str | None:
        if anchor in self.bodies:
            return anchor
        return next((sid for sid, body in self.bodies.items() if f"id='{anchor}'" in body), None)


def _plain(label: str) -> str:
    return f"<strong>{_esc(label)}</strong>"


def nav_description(*, html_out: bool = True, app: bool = False) -> str:
    b = _plain if html_out else (lambda t: t)
    places = [label for _h, label, _i in NAV_LINKS]
    assistant = [label for _h, label, _i in ASSISTANT_PAGES]
    binder = [label for _h, label, _i in binder_pages()]
    more = [label for _g, links in more_groups() for _h, label, _i in links]
    rail = [label for _h, label, _i in rail_extra()]
    text = (
        f"On a phone the tabs at the bottom are {', '.join(b(x) for x in places[:-1])} and "
        f"{b(places[-1])}, then {b('More')}. {b(places[2])} holds {', '.join(binder[:-1])} and {binder[-1]}, "
        f"switched at its top; {b(places[3])} holds {', '.join(assistant[:-1])} and {assistant[-1]} the same "
        f"way, and shows how many proposals are waiting. {b('More')} opens {', '.join(more[:-1])} and "
        f"{more[-1]}; the magnifier at the top opens the search box for cards and decks. On a wider touch "
        f"screen, such as an unfolded foldable or a tablet, and in {'this' if app else 'the Android'} app on "
        "a wide screen, the same "
        f"places are on a rail down the left edge, then {', '.join(rail)} and {b('Alerts')}, with no More. "
        "A computer's browser shows them all in the top bar when it is wide enough, else the four places "
        "with More as a drop-down; a search box stands beside them. Where they don't fit there, as with "
        "large text, the same rail takes their place. Your "
        "picture at the top right opens the Account page: Account details, Lists, My activity, "
        f"the look, your assistants{' and their Card models' if card_models.SWITCHED_ON else ''}, "
        "the Guide, the assistant skill and the apps, and Sign out."
    )
    if html_out:
        text = text.replace("the Account page", "the <a href='/account'>Account</a> page")
    return text


def build(
    *,
    site: str,
    writes_enabled: bool,
    has_collection: bool,
    max_rows: int = modes.DEFAULT_MAX_ROWS,
    big_rows: int = modes.DEFAULT_BIG_EDIT_ROWS,
    archidekt_backups: bool = True,
    backup_folder: str = "MTG Gateway Backups",
    watchlists: bool = False,
    live: LiveSettings | None = None,
    app: bool = False,
    backup_days: int | None = None,
) -> Guide:
    left = _esc(" ".join(x for x in (LOG_STAYS, backups_keep(backup_days)) if x))
    if live is not None:
        max_rows = int(live.get("auto_apply_max_rows"))
        big_rows = int(live.get("auto_big_edit_rows"))
    folder = _esc(backup_folder)
    tap = " or a tap" if app else ", a click or a tap"
    menu_way = "or press and hold" if app else "a right-click, or press and hold on a phone"
    card_menu_way = (
        "a press and hold on a card (or <kbd>Shift</kbd>\u202f+\u202f<kbd>F10</kbd> "
        "or the Menu key on a focused card with a keyboard)"
        if app
        else "a right-click on a card (a press and hold on a phone, <kbd>Shift</kbd>"
        "\u202f+\u202f<kbd>F10</kbd> or the Menu key on a focused card)"
    )
    writes = (
        "Edits are switched on here: what you save here goes to Archidekt at once, and an "
        "approved proposal from your assistant is applied for you."
        if writes_enabled
        else "Archidekt writes are switched off on this gateway for now: what you save here and "
        "what your assistant proposes stay waiting, and can be applied once the person who runs the "
        "gateway switches writes on."
    )
    box_ticked = bool(live.get("archidekt_backup_box_default")) if live is not None else False
    backup_box = (
        (
            "Paste a list and Add from a scan have a tick box, <strong>Also keep a backup copy on "
            "Archidekt</strong>, ticked by default on this gateway: untick it to skip that extra copy."
            if box_ticked
            else "Paste a list and Add from a scan have a tick box, <strong>Also keep a backup copy on "
            "Archidekt</strong>, unticked by default on this gateway: tick it to also keep that extra copy."
        )
        if archidekt_backups
        else "The backup copy on Archidekt is switched off on this gateway, so no tick box is offered."
    )
    backup_assistant = "Applies made by your assistant always make the copy. " if archidekt_backups else ""
    backup_delete = "a snapshot (no backup copy on Archidekt)"
    tut_start = (
        f"<p>{_esc(site)} is a private companion to <strong>Archidekt</strong>. Everything you can do on "
        "the Archidekt website with your own decks, you can do here on your phone or computer, and an AI "
        "assistant such as Claude or ChatGPT can do it with you. Your decks stay on Archidekt; what you do "
        "here is saved there, and an assistant asks you before it changes one, unless you choose another "
        "<a href='#ref-approval'>approval mode</a>.</p>"
        "<p>The first time through, go in this order:</p>"
        "<ol class='ui-steps'>"
        "<li><span><a href='#tut-link'><strong>Link Archidekt</strong></a> once in Account details, so "
        "the site sees the decks of that account, private ones included.</span></li>"
        "<li><span><a href='/decks'><strong>Open Decks</strong></a> to browse them the way Archidekt shows "
        "them: text, stacks or grid, grouped and sorted how you like; then make "
        "<a href='#tut-first-edit'>your first edit</a>.</span></li>"
        "<li><span><a href='/scan'><strong>Scan cards</strong></a> with your phone, add them to a deck or to "
        "your "
        "binder, and <a href='/search'>search</a> public decks for ideas (the how-to guides cover "
        "each).</span></li>"
        "<li><span><a href='#tut-connect'><strong>Connect an assistant</strong></a> (optional) from the home "
        "page and ask it to research, test or edit for you. An assistant's edit comes back to you as a "
        "proposal; in the approval mode you start with, you approve each one. Then run "
        "<a href='#tut-first-sim'>your first solo test</a>.</span></li></ol>"
        f"<p class='tip'>{nav_description(app=app)}</p>"
    )
    tut_link = (
        "<p>Linking gives this site your Archidekt decks, your binder and the right to save for you. "
        "It takes a minute. Archidekt ends the link after about 40 days; then you link again. Account "
        "details shows your date.</p>"
        "<ol class='ui-steps'>"
        "<li><span>Open <a href='/account/details/archidekt'>Account details\u00a0› Archidekt account</a>."
        "</span>"
        "</li>"
        "<li><span>Read the note there first: Archidekt has no official way for other apps to reach decks, "
        "so the site uses the same requests archidekt.com's own pages use, and Archidekt's terms restrict "
        "automated access, so it could limit or block an account used this way. You tick a box to say you "
        "accept that.</span></li>"
        "<li><span>Type your Archidekt login and password and press <strong>Link account</strong>. The "
        "password is used once to sign in; the site keeps Archidekt's session, encrypted, and never shows it "
        "again.</span></li>"
        "<li><span>Open <a href='/'>Home</a> or <a href='/decks'>Decks</a>: your decks are there with "
        "their cover art, private ones included.</span></li></ol>"
        "<p>Unlinking on the same page removes the stored Archidekt session at once. Account details "
        "spells out exactly what linking gives this site, its admins and the person who runs it "
        "(<a href='/account/details/archidekt#archidekt-disclosure'>What linking gives this gateway</a>); "
        "<a href='#exp-privacy'>Privacy and what is stored</a> has the short version.</p>"
    )
    tut_connect = (
        "<p>Connect Claude or ChatGPT from the <a href='/install'>setup page</a> on the "
        "web, desktop or phone app you use. You sign in with the same account as here, and the assistant "
        "acts as you: it can read your decks, and it asks you before it changes one, unless you choose "
        "another <a href='#ref-approval'>approval mode</a>.</p>"
        "<ol class='ui-steps'>"
        "<li><span>On <a href='/'>Home</a>, press <strong>Guided setup</strong> under AI assistant, or open "
        "the <a href='/install'>setup page</a>, and follow the "
        "steps for your assistant; it ends with a sign-in to this site in your browser.</span></li>"
        "<li><span>Install the <a href='/install?for=skill'>assistant skill</a> once per assistant. "
        "It teaches your "
        "assistant the house rules: look things up instead of guessing, show the diff before changing "
        "anything, never ask for a password.</span></li>"
        "<li><span>Ask it something that only reads: “Show me my decks”, “open my Krenko deck and tell me "
        "its mana curve”.</span></li>"
        "<li><span>Ask for a change: “Swap these three cards”. It comes back as a <strong>proposal</strong> "
        "with a review link and, in Claude on the web, desktop and phones (and ChatGPT on the web and "
        "in its Android app), as a card in the chat with Apply and Reject. "
        "<a href='#how-approve'>Apply a proposal</a> has the details.</span></li></ol>"
        "<p>Things you can ask it:</p><ul>"
        "<li>“Search for Atraxa decks under bracket 3”, “what does this deck run that mine "
        "doesn't?”.</li>"
        "<li>“Look up this card”, rulings, prices, combos, EDHREC data, the Comprehensive Rules.</li>"
        "<li>“Test this deck with 500 games” (it reports the seed, the settings and what the "
        "solo test leaves out).</li>"
        "<li>“Build a new deck from this list”, “undo yesterday's change”: each comes back as a proposal "
        "with a review link.</li>"
        "<li>“Here are photos of my cards”: it reads the names and matches them; or “use my last scan” to "
        "pick up a scan from the Scan page.</li>"
        "<li>“Which cards in this deck do I own?” using your binder.</li></ul>"
        "<p>Your assistant's access can be withdrawn at any time under "
        "<a href='/account/assistants'>Assistants</a> (Account) and ends on its own after a while (30 days "
        "after you "
        "connected it, unless this gateway is set otherwise); signing in again renews it.</p>"
    )
    tut_first_edit = (
        "<p>Add one card to a deck of your own, the way every edit works: right on the deck page.</p>"
        "<ol class='ui-steps'>"
        "<li><span>Open <a href='/decks'>Decks</a> and tap one of your decks.</span></li>"
        "<li><span>Type a name in <strong>Add a card</strong> above the cards. Suggestions appear as you "
        "type, with the card's picture, mana cost and type line: tap one, or move with "
        "<kbd>↑</kbd>\u00a0<kbd>↓</kbd> and press <kbd>Enter</kbd>. "
        "<code>3 sol ring</code> asks for three.</span></li>"
        "<li><span>The card opens in a preview: its picture and rules text, how many copies are already in "
        "the deck, and what to add. Pick the <strong>Copies</strong>, the <strong>Category</strong> "
        "(<strong>Auto</strong> files it by its type, as Archidekt does; <strong>New category…</strong> "
        "makes one), the <strong>Printing</strong> (the set used last on this deck comes first) and the "
        "<strong>Finish</strong>.</span></li>"
        "<li><span>Press <strong>Add to deck</strong>. The card is saved to Archidekt at once, after a "
        "snapshot of the deck as it was, and shows in its category with <strong>Undo</strong>.</span></li>"
        "<li><span>Under <a href='/history'>History</a> the snapshot taken just before the change is "
        "filed, with <strong>Restore (review first)</strong> if you ever want the deck back as it was."
        "</span></li></ol>"
        f"<p class='tip'>{_esc(writes)}</p>"
    )
    tut_first_sim = (
        "<p>The solo test tells you how the deck plays on its own: how fast the commander lands, how "
        "often the mana flows, how much damage it would deal to an opponent who does nothing. A deck "
        "without a commander "
        "and with 60 or more cards plays a 60-card game instead (20 life, on the play). With nobody to "
        "interact, its numbers usually look faster than the deck plays at a table.</p>"
        "<ol class='ui-steps'>"
        "<li><span>Open one of your decks, open <strong>Test and play</strong> and press "
        "<strong>Run test</strong>. The report opens at "
        "once and fills in by itself as the solo test and the Forge games finish.</span></li>"
        "<li><span>The report shows: the deck, its commander, the games run and when; the headline numbers "
        "as tiles with their 95% intervals (the turn the commander lands, the chance of 40 damage or a "
        "lethal board by the last turn, mulligans, land drops); four small charts (milestones reached by "
        "turn, the turn the commander was cast, mana available and damage per turn); in plain words what "
        "the quick solo test leaves out, with each group's share of the deck; and the validation verdict "
        "as a badge with the problems listed. The raw output stays, folded away at the end.</span></li>"
        "<li><span>Keep it: <strong>More</strong> downloads the report as <strong>Markdown</strong> or as a "
        "self-contained <strong>HTML page</strong> (light and dark, no scripts) and <strong>Copy as "
        "Markdown</strong> puts it on the clipboard.</span></li>"
        "<li><span>Find it again on <a href='/reports'>Reports</a>, or on the deck's timeline under "
        "<a href='/history'>History</a> (the Tests chip). A report reused because the deck had not "
        "changed says so.</span></li>"
        "<li><span>The report keeps the exact list it played. Once the deck changes, the report says "
        "what moved since, and <strong>Put this list back (review first)</strong> makes a proposal you "
        "confirm like any other. <strong>Since your last test</strong> puts its numbers beside those "
        "of the deck's previous test.</span></li></ol>"
        "<p>Some cards the solo test can't play on its own: it lists them under <strong>Played without "
        "their effect</strong>, and tapping one says what the test did with it. A <strong>card "
        "model</strong> teaches it one such card: a short description of the card's effect that your "
        "assistant writes and the gateway checks. Looking a card up changes nothing; a card model "
        "changes how your own solo tests play it. <a href='/history/models'>Card models</a> explains "
        "them and lists yours, each with what is saved, a request to have your assistant change it, "
        "and Remove. <strong>Shortcuts the solo test takes</strong> lists the rules it simplifies to "
        "play quickly, and which way each can push the numbers.</p>"
        "<p>The website starts every kind of test an assistant can: a pasted list (<strong>Test a "
        "pasted list</strong> on Reports), a waiting proposal (<strong>Test this change</strong> on its "
        "page, played against the deck as it is now), a snapshot (<strong>Test this version</strong> "
        "under History) and two decks or a deck and its snapshot (<strong>Solo test both (A/B)</strong> "
        "on the page <strong>Compare with…</strong> opens). Until Forge has played enough games, a "
        "report leads with the solo test.</p>"
        "<p>It is the same run the assistant makes for “test this deck”: the statistics, the "
        "validation and the solo test (300 games), so the numbers match whichever way it is "
        "started.</p>"
    )

    how_new_deck = (
        "<p><a href='/decks'>Decks</a> lists the decks of your linked Archidekt account with their cover "
        "art. Filter by name or folder, switch between grid and list, and sort by last updated, created, "
        "name or format.</p><ul>"
        "<li><strong>New deck</strong> creates one from a name, a pasted list, a CSV export, the gateway's "
        "own .json export, a file you choose (.txt, .csv or .json) or a scan.</li>"
        "<li>From a public deck, <strong>Clone deck</strong> copies it into your own account.</li>"
        "<li>From the Scan page, <strong>start a new deck</strong> from the cards you scanned.</li>"
        "<li>Ask your assistant: “build a new deck from this list” comes back as a proposal.</li></ul>"
    )
    how_add_cards = (
        f"{_sec('how-add-editor', 'Add a card')}"
        "<p>Your own deck is edited on its page; there is no separate editor. <strong>Add a card</strong> "
        "above the cards suggests names as you type; a pick or <kbd>Enter</kbd> opens the card's preview "
        "(picture, rules text, the copies already in the deck), where you choose the copies, the category "
        "(Auto by type, any of the deck's, the maybeboard, or a new one), the printing (the set used last "
        "on this deck first) and the finish, then <strong>Add to deck</strong>. "
        "<code>3 sol ring</code> asks for three. A category's own menu has "
        "<strong>Add a card here</strong>, which files the next cards there until you clear its chip.</p>"
        "<p><strong>More ways to add</strong> beside the box (in the\u00a0⋮\u00a0menu on a phone): "
        "<strong>Paste a list</strong> (one card per line), <strong>Add from a scan</strong> and "
        "<strong>Add a package</strong>. A list or a scan is checked first: every card found, each with "
        "its category (or one for them all), and the lines that match no card (in a pasted list, each with "
        f"the closest name to use instead). Then one press adds them all, with Undo. {backup_box}</p>"
        f"{_sec('how-add-page', 'Straight from the deck page')}"
        "<ul>"
        f"<li>On your own deck {card_menu_way} opens the site's own card menu: open the card, "
        "one more or one fewer copy, move it to a category (a new one too) or the maybeboard, change its "
        "printing or finish, or remove it. The card viewer has the same quantity buttons and Remove. Each "
        "change is saved at once as one proposal (with an “are you sure” for a big removal or a "
        "commander change), and the page redraws in place with a toast offering <strong>Undo</strong>. Edits "
        "made less than 10 minutes apart share one snapshot, taken before the first, and are one entry "
        "in History. These quick edits keep the gateway snapshot only, without the backup copy on "
        "Archidekt. On someone "
        "else's deck the menu offers Open card and Open on Scryfall.</li>"
        "<li><strong>Drag a card</strong> onto another category: with a mouse, or press and hold on a "
        "touch screen and slide. The move is saved to Archidekt when you let go, like a change from the "
        "menu.</li>"
        "<li><strong>Undo</strong> and <strong>Redo</strong> (beside Select cards, and the toast's Undo) "
        "take back or redo any change saved on the page, also with the keys: "
        "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Z</kbd>, and "
        "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Shift</kbd>\u202f+\u202f<kbd>Z</kbd> or "
        "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Y</kbd>. Removing a card that has notes asks first: Archidekt "
        "gives the gateway no way to "
        "write notes, so they do not come back.</li>"
        "<li>Stacks come in the order Archidekt's own deck page "
        "shows them.</li>"
        "</ul>"
        f"<p class='tip'>{_esc(writes)}</p>"
    )
    deck_menu = [x for x in DECK_MENU if watchlists or x != WATCH_ENTRY]
    how_organise = (
        "<ul>"
        f"<li>The <strong>More</strong> menu in a deck's banner holds "
        f"{', '.join(deck_menu[:-1])} and "
        f"<strong>{deck_menu[-1]}</strong>, "
        f"which asks you to type the deck's name and keeps {backup_delete} first.</li>"
        "<li><strong>Deck settings</strong> changes the name, format, bracket, description and whether the "
        "deck is private or unlisted, and also sets the deck's <strong>cover image</strong>, its "
        "<strong>tags</strong> and the <strong>folder</strong> it sits in.</li>"
        f"<li><strong>New folder</strong> on My decks makes a folder; a folder tile's menu (its\u00a0⋮, "
        f"{menu_way}) renames, moves or deletes it.</li>"
        "<li>Your assistant can propose moving a deck to another folder, changing its tags or its cover "
        "(a settings change, under your approval mode like any other). It can also propose deleting a deck "
        "or "
        "creating a folder, but only your own press applies either one (a deletion on its review page "
        "only). Your assistant can't rename a folder.</li></ul>"
    )
    how_approve = (
        "<p>What you save here yourself goes to Archidekt at once: pressing Save is your approval. An "
        "<strong>assistant's</strong> edit, new deck, clone, settings change, restore or binder change "
        "is first saved as a <strong>proposal</strong>: the exact list of what would change.</p>"
        "<ol class='ui-steps'>"
        "<li><span>Press <strong>Apply</strong> on the card the assistant shows in the chat "
        "(<strong>Reject</strong> can carry a reason), or "
        "open <a href='/proposals'>Proposals</a>, which lists what is waiting by deck, oldest first. "
        "Open one to read the diff and press <strong>Apply</strong> or <strong>Reject</strong>, or check "
        "several and press <strong>Apply</strong>: the gateway shows the order first, then applies them "
        "one deck at a time. A deck's own page shows its waiting changes at the top, and asking the "
        "assistant what is waiting shows them as a card with <strong>Apply</strong> and their number. "
        "Each app keeps "
        "one waiting change per deck: when you ask for more, it is added to that change, so the chat "
        "shows one card for it.</span></li>"
        "<li><span>Before the edit is applied, the gateway checks it still fits the deck"
        + (
            f", saves a snapshot and puts a backup copy of the deck in a “{folder}” folder on your "
            "Archidekt account"
            if archidekt_backups
            else " and saves a snapshot"
        )
        + ". It sends the edit, then reads the deck back to confirm.</span></li>"
        "<li><span>If Archidekt doesn't answer and nothing reached it, the change waits again: press "
        "<strong>Try again</strong> on its card, its review page or Proposals. If part of an edit or a "
        "restore reached Archidekt before it stopped, "
        "<strong>Propose the rest</strong> makes a new proposal of what is still missing.</span></li>"
        "<li><span>After an apply, <strong>Undo</strong> puts the deck back as it was before; it "
        "says first if it would also take back later changes.</span></li>"
        "<li><span>Your own saves appear under Proposals too, already applied, so every change has a "
        "record.</span></li></ol>"
        "<p><strong>When the deck changes first:</strong> Archidekt is the master copy of your decks. When "
        "you open the app, and regularly while proposals are waiting (every 30 minutes unless this "
        "gateway is set otherwise), the gateway reads your decks on Archidekt; it only reads. If a deck "
        "changed after a proposal for it was made, on archidekt.com, in another app or by another "
        "change applied here, the gateway works the proposal out again on the deck as it is now. When "
        "it still makes exactly the same change it shows <strong>Updated</strong> and can be applied as "
        "before; when it no longer fits (a card it removes is gone, a count moved) it shows "
        "<strong>Needs a look</strong> with the reason, and Apply is refused with nothing sent until the "
        "assistant changes it or you reject it. A change that depends on one that was rejected, withdrawn, "
        "failed or expired shows <strong>Held</strong>, and so does one that would replace a change "
        "already applied. The check never changes a deck, a snapshot or your undo "
        "history.</p>"
        "<p>On <a href='/account/assistants'>Assistants</a> (Account) you can pick an approval mode for "
        "each assistant:</p>"
        "<ul>"
        f"<li><strong>{_esc(modes.MODE_LABELS['manual'])}</strong> (Manual): every change asks you.</li>"
        f"<li><strong>{_esc(modes.MODE_LABELS['semi'])}</strong> (Semi-auto): the assistant applies "
        "low-risk changes itself, such as a small edit or a private copy of a deck, and asks about the "
        "rest.</li>"
        f"<li><strong>{_esc(modes.MODE_LABELS['auto'])}</strong> (Full auto): it also applies bigger deck, "
        "binder and list changes and changes to a deck's details and categories, except "
        f"{_esc(modes.auto_waits_line(big_rows))}. What assistants applied to the same deck, binder or "
        "lists in the last 24 hours counts too.</li>"
        "<li><strong>Always waits for your press</strong>, in every mode: actions on your Archidekt account "
        "(likes, follows, comments and the like), deleting a deck, clearing your binder, "
        f"{modes.LISTS_DELETE_TEXT}, {modes.LISTS_PREMIER_TEXT}, {modes.CUSTOM_OUT_TEXT}, "
        f"{', '.join(HELD_CASES[:-1])} and {HELD_CASES[-1]}.</li>"
        "</ul>"
        "<p>When a change waits for your press, its card and "
        "review page say why. "
        "Every deck change keeps a snapshot either way; <a href='#ref-approval'>Approval modes and risk "
        "levels</a> has the exact rules.</p>"
        f"<p class='tip'>{_esc(writes)}</p>"
    )
    how_restore = (
        "<ol class='ui-steps'>"
        "<li><span>Open <a href='/history'>History</a>, your decks' timeline: the changes applied to them, "
        "their snapshots and their tests, newest first and grouped by day (or by deck, with "
        "<strong>Group by</strong>). The chips pick Everything, Changes, Snapshots or Tests; the search "
        "finds a deck by name, and the filters "
        "narrow by deck and when "
        "(today, the last 7, 30 or 90 days or this year, counted in your own local days), and "
        "<strong>Load more</strong> adds the next 25 under the list. Changes waiting for you, and every "
        "change your assistants proposed, are on <a href='/proposals?show=all'>Proposals</a>.</span></li>"
        "<li><span>A snapshot row has <strong>Restore (review first)</strong> (on a phone, "
        "under <strong>Details</strong>), and its Details have the link <strong>Open the change after "
        "it</strong>. Press Restore to see what would "
        "change.</span></li>"
        "<li><span>Confirm. <strong>Restore</strong> puts the deck back exactly as the snapshot had it, "
        "cards and the deck's own name, description, format, bracket and privacy alike.</span></li></ol>"
        f"<p>One restore can put back up to {MAX_RESTORE_ENTRIES // 2} changed printings. Archidekt's pace "
        "sets the time, about 8 minutes for 100 cards; you can leave the page. If a restore stops partway, "
        "<strong>Propose the rest</strong> goes on from there.</p>"
        "<p>A deck deleted since can't be restored onto; its snapshot has <strong>Make a new deck from "
        "this</strong> instead, a new deck with the snapshot's name, format, cards, categories, "
        "description and bracket that "
        "you review and apply like any new deck.</p>"
        "<p>Or ask your assistant to “undo yesterday's change”: the restore comes to you as a proposal, "
        "and a restore always waits for your press, whatever approval mode you chose.</p>"
    )
    how_compare = (
        "<p><strong>Compare with…</strong> (More menu on a deck) pits the deck against a "
        "preconstructed deck from Archidekt's list, any Archidekt deck link or a pasted list: cards taken "
        "out, "
        "put in, changed counts and the statistics' differences. The precon box suggests as you type. "
        "<a href='/precons'>Precons</a> lists every preconstructed deck Archidekt knows, by set.</p>"
        "<p>Your assistant makes the same comparison when you ask (“what does this deck run that mine "
        "doesn't?”). Two decks, or a deck and its snapshot, can also play the same solo test: press "
        "<strong>Solo test both (A/B)</strong> on that page, or ask your assistant.</p>"
    )
    how_export = (
        f"{_sec('how-export-deck', 'A deck')}"
        "<p><strong>Export</strong> (More menu) gives the deck as Archidekt import text with every row's "
        "printing, finish, categories and labels (paste it into Archidekt's Import dialog or the New deck "
        "page), as a plain deck list and as the list of sideboard and maybeboard (<strong>Side and "
        "maybe</strong>), each with a Copy button, plus downloads as Archidekt\u00a0.txt, "
        "plain\u00a0.txt, .csv and .json (each imports back here or into Archidekt) and Arena\u00a0.txt, "
        "MTGO\u00a0.dek and PDF (one-way); "
        f"{'this' if app else 'the Android'} app saves downloads to your Downloads folder. "
        "<strong>New deck</strong> on the Decks page imports a pasted list, a CSV export, the gateway's "
        ".json or a chosen file.</p>"
        f"{_sec('how-export-collection', 'The binder')}"
        "<p><strong>Export CSV</strong> downloads the whole binder in the column layout Archidekt's "
        "own import reads. <strong>Import a list</strong> adds cards from that CSV, from a CSV with "
        "Archidekt's column names or from a plain card list, pasted or chosen as a file, up to "
        f"{MAX_IMPORT_ROWS:,} rows at a time.</p>"
        f"{_sec('how-export-report', 'A report')}"
        "<p>A deck report downloads as Markdown or as a self-contained HTML page (More menu), and "
        "<strong>Copy as Markdown</strong> there puts it on the clipboard. "
        "<a href='#ref-formats'>Export formats</a> lists "
        "every format in one place.</p>"
    )
    how_search = (
        "<p>The search box at the top of every page finds cards and decks at once. Type part of a name: "
        "the <strong>Cards</strong> group lists matching cards with their cost and type (pick one to open "
        "it on the <a href='/cards'>Cards</a> page, where you can read it large and <strong>add it to any "
        "of your decks</strong>, choosing the copies and category; the add is saved like an edit on the "
        "deck page, with its snapshot), and the <strong>Decks</strong> group offers the deck search for "
        "what you typed and, when a legendary creature matches, “Decks with commander\u00a0…”. Enter on "
        "plain "
        "text searches decks. On a phone the box is behind the magnifier at the top.</p>"
        "<p><a href='/search'>Search</a> finds public decks on Archidekt the way the Archidekt site does: by "
        "deck name, commander, format, colors or the person who built it, ordered by newest, most viewed "
        "or largest. Open any result to read it with the same views as your own decks; the owner's name "
        "opens their profile with every public deck they have. Archidekt matches a commander by its full "
        "name only; type part of one (“Krenko”) and the search looks it up for you: one match shows "
        "“Showing decks led by\u00a0…”, several give a “Did you mean” list to pick from.</p>"
        "<p>From a public deck you can run the statistics, export it, like, bookmark or comment on it "
        "(your own comments can be edited and deleted), follow its owner, or clone it into your own "
        "account. <a href='/precons'>Precons</a> lists every preconstructed deck Archidekt knows, by set.</p>"
    )
    how_scan = (
        "<p><a href='/scan'>Scan</a> turns physical cards into a list with your phone camera. Once the "
        "gateway has learned every printing's picture, hold a card inside the frame and keep it still: it "
        "is found by its picture and added at once. The bar under the camera shows the card added; "
        "<strong>Change</strong> fixes its printing, finish, count or the card itself, and "
        "<strong>Undo</strong> takes it back. Until then the page reads the title on the phone and "
        "matches it on Scryfall through the gateway.</p>"
        "<ol class='ui-steps'>"
        "<li><span><strong>Camera.</strong> Hold a card in the frame with its title in the dashed box and "
        "tap the shutter, or switch on <strong>Auto</strong> and show cards one after another: sure "
        "matches are added on their own (with Undo), doubtful ones wait for your tap. When Auto can't "
        "find a card's edges it reads the dashed box and asks you to check what it read. A running count "
        "of the scan shows in the viewfinder's corner.</span></li>"
        "<li><span><strong>Check the list.</strong> Fix a wrong match from the suggestions, pick the exact "
        "printing or foil, adjust quantities. Cards the camera could not read are kept with a picture of "
        "the title so you can type them.</span></li>"
        "<li><span><strong>Choose what to do with it:</strong> save the cards to your "
        "<a href='/collection'>binder</a>, add them to one of your decks, start a new deck from them, "
        "or save the scan for later (your assistant can pick it up too).</span></li></ol>"
        "<p>You can also type or paste names instead of using the camera, and earlier scans are listed "
        "under <strong>Sessions</strong>. "
        + (
            "<strong>Scan cards</strong> on the Account page opens the same Scan page.</p>"
            if app
            else "In the Android app <strong>Scan cards</strong> on the Account "
            "page opens the same Scan page, with the same camera.</p>"
        )
        + "<p>A scan is a draft that stays here as long as you like, up to a whole deck: fix misread cards, "
        "printings and quantities first, then send it to your binder or a deck, which removes the "
        "draft. Nothing expires; you delete what you do not want.</p>"
    )
    how_collection = (
        "<p><a href='/collection'>Binder</a> is the list of cards you own (your Archidekt collection), "
        "shown and edited here through the account you linked, and what you add here appears "
        "on archidekt.com at once. Scan a pile and save it, or add cards by name; each card keeps its "
        "printing, finish, condition, language and count.</p><ul>"
        "<li>Added copies join an entry you already have only when its printing, finish, condition and "
        "language all match; anything else becomes a new entry, and the page says which one. "
        "<strong>Use this finish, condition and language next time</strong> keeps your choices.</li>"
        "<li>With watchlists on, <strong>Value</strong> shows what the binder is worth at today's "
        "prices, each row shows its price, and it sorts by price. The gateway keeps a copy of the binder "
        "for this, read whole once a day while you open it at least every 60 days; "
        "<strong>Work it out now</strong> does the first read at once. The card viewer's "
        "<strong>Price history</strong> shows the daily prices of a printing you own.</li>"
        "<li>Filter by name, show it as a grid or a list, sort it, and press <strong>Load more</strong> for "
        "the rest. Plus "
        "and minus change the count. The\u00a0⋮\u00a0button opens the card's menu; "
        "<strong>Details…</strong> there changes finish, condition, language and price paid.</li>"
        "<li>Cards you own show a <strong>green dot</strong> on every deck page, your own decks and public "
        "ones alike, with the number of copies Archidekt knows about.</li>"
        "<li><strong>Export CSV</strong> and <strong>Import a list</strong> are described under "
        "<a href='#how-export'>Export and import</a>.</li></ul>"
        "<p class='tip'>Your assistant can read the binder too, for questions like “which cards in "
        "this deck do I not own yet?”, and propose additions or removals that you approve like a deck "
        "edit. It can also propose a like, follow or comment, but each one waits for your own press, "
        "on its card in the chat or on its review page, whatever your approval mode.</p>"
    )
    by_hand = "in this app" if app else "in your browser"
    where_playtest = "in your browser" if app else "in a new tab, or in the phone's browser from the app"
    how_playtest = (
        "<p><strong>Test and play</strong> in a deck's banner holds the tests and three ways to play the "
        "deck.</p>"
        "<p><strong>Goldfish</strong> plays the deck by hand here on the gateway: seven cards "
        f"with London mulligans, then draw, play, tap and next turn, all {by_hand}. A Commander deck "
        "starts with its commander in the command zone.</p>"
        "<p><strong>Playtest on Archidekt</strong> opens the deck in Archidekt's own playtester "
        f"(opening hand, mulligans, turns played by hand) {where_playtest}. "
        "A private deck shows there when that browser is signed in to Archidekt, so sign in on "
        f"archidekt.com once in the browser you use. <a href='#exp-playtest'>{PLAYTEST_TITLE}</a> "
        "explains.</p>"
        "<p><strong>Play on EDHPlay</strong> takes the deck to EDHPlay, the free online table for "
        "Commander. A short box asks first; its <strong>Copy and open EDHPlay.com</strong> copies the "
        "deck in EDHPlay's import format and opens EDHPlay. The import steps show in that box the "
        "first time and stay folded under <strong>How to import</strong> after that. The list has "
        "the commander first, then the rest of the deck with "
        "each card's printing, then a Sideboard section with your companion and sideboard. EDHPlay's "
        "sideboard holds 15 cards, so anything past that is left out and a note names it; your "
        "maybeboard is not sent, and EDHPlay does not take tokens from a list, so add those there by "
        "hand. On EDHPlay go to <strong>My Decks</strong>, choose <strong>Add Deck</strong> and open the "
        "new deck, then press <strong>Import</strong>: paste the list and press <strong>Import &amp; "
        "Replace</strong>. EDHPlay cannot receive a deck by link, "
        "so after a change on Archidekt press the button again.</p>"
    )
    how_layout = (
        "<ul>"
        "<li><strong>Light, Dark or System theme</strong> is under Look on the <a href='/account'>Account"
        "</a> page (your picture at the top right) and applies "
        f"{'here and on the website' if app else 'in the Android app too'}.</li>"
        "<li><strong>Desktop layout</strong>, under Look too and remembered per device, shows the "
        f"computer layout {'in this app' if app else 'on a phone or in the Android app'}, like a browser's "
        "Desktop site switch; <strong>Fit the "
        "screen</strong> goes back to the adaptive layout.</li>"
        + (
            ""
            if app
            else "<li>Without the Android app, add this site to your home screen from the browser (Chrome "
            "and "
            "Samsung Internet on Android, Safari on iPhone: Share, then Add to Home Screen) and it opens "
            "like an app, scanning included.</li>"
        )
        + "</ul>"
    )
    app_name = (
        "This app"
        if app
        else "The <a href='/install?for=android'>Android app</a>"
        if offer_android()
        else "The Android app"
    )
    how_app = (
        f"<p>{app_name} shows these same pages as a "
        "native-feeling app with the phone "
        "camera built in. Sign in once, then it opens on your home page. The app's own actions "
        "(<strong>Scan cards</strong>, <strong>Reload</strong>, <strong>Open a copied link</strong>, "
        "<strong>Change gateway</strong>, <strong>Check for app updates</strong>) are under "
        "<strong>This app</strong> on the <a href='/account'>Account</a> page. A deck's Share opens the "
        "phone's own share "
        "sheet. Links to Archidekt or Scryfall open in your browser; gateway links shared from other apps "
        "open in the app.</p>"
        "<p>The app can also send you <strong>push notifications</strong>: when an assistant leaves "
        "changes waiting for you, a deck report finishes, a watched price crosses your price alert, a new "
        "assistant connects, or something new arrives in your Archidekt alerts (a comment, a reply, a new "
        "follower). Each one says its type first, then the deck or card it is about (Price drop, then "
        "Sol Ring), and each type has its own channel in Android's settings. Turn them on, and choose "
        "which types, under <a href='/account/details/notifications'>Push notifications</a> "
        f"{'in this' if app else 'inside the'} app. "
        "Pressing one opens the right page here and marks it read; Mark read on the notification does "
        "the same without opening it. Every alert is also under <a href='/notifications'>Alerts</a>, the "
        "bell, where you can mark them read, dismiss them or clear them all.</p>"
        "<p>On a foldable, the folded screen has the tabs at the bottom and the unfolded screen moves them "
        "to a rail down the left edge, like other Android apps; the layout follows the window, so split "
        "screen and pop-up windows work too. While scanning, half-folding the phone puts the camera on "
        "the top half and the list on the bottom.</p>"
    )
    how_signout = (
        "<p>The <a href='/account'>Account</a> page shows who you are signed in as, with "
        "<strong>Sign out</strong> at its foot: it ends this device's session. One press is enough: the "
        "button says “Signing out…” and locks at once. <strong>Sign out on all my "
        "devices</strong>, under <a href='/account/details'>Account details\u00a0› Your data</a>, asks "
        "first; after you confirm, it ends every browser and Android app session.</p><ul>"
        "<li>Your connected assistants keep working until you disconnect them under "
        "<a href='/account/assistants'>Assistants</a> (Account); disconnecting one rejects its pending "
        "proposals.</li>"
        "<li><strong>Unlink Archidekt</strong> removes the stored Archidekt session at once.</li>"
        "<li><strong>Delete my data</strong> deletes everything this gateway keeps for your account: "
        f"{_esc(DELETED_LIST)}. {left} Your decks on Archidekt are not touched.</li>"
        "<li>When the gateway signs you out by itself, the page you land on says why: the device wasn't "
        "used for a while, the sign-in reached the longest time one lasts, the sign-in service asked "
        "you to sign in again, you signed out on all devices elsewhere, an admin signed you out, or "
        "your account is no longer in the group that may use the gateway. Only that last one "
        "disconnects your connected assistants. If the sign-in service stops accepting every one of your "
        "sign-ins, your connected assistants wait, still connected, until you sign in on the website "
        "again.</li></ul>"
    )

    asks = [
        (_NOW.get(raw, raw), _asked(w), _does(_NOW.get(raw, raw)))
        for raw, w in tool_labels.TOOLS.items()
        if watchlists or raw not in WATCH_TOOLS
    ]
    ref_assistant = (
        "<p>The assistant acts as the signed-in member. Reads need nothing more than the connection; "
        "<strong>every change to Archidekt is a proposal</strong>, and who applies it is decided by your "
        "approval mode "
        "on <a href='/account/assistants'>Assistants</a> (Account), never by the assistant. "
        "Every job has exactly one way to do it, so the "
        "assistant never guesses between two ways of doing the same thing. Ask in your own words; these "
        "are examples.</p>"
        "<div class='tbl'><table><thead><tr><th>Ask your assistant</th><th>What happens</th></tr></thead>"
        "<tbody>"
        + "".join(f"<tr><td>{ask}</td><td>{_esc(does)}</td></tr>" for _raw, ask, does in asks)
        + "</tbody></table></div>"
        f"<p><strong>Your own approval, every time:</strong> {_esc(modes.MEMBER_ONLY_TEXT)} An "
        "assistant can propose them, and no setting lets an assistant apply them. "
        "<strong>The assistant cannot:</strong> rename "
        "folders, link or unlink Archidekt, change your approval mode, or do anything an admin does.</p>"
        "<p><strong>Only the assistant does:</strong> research lookups (EDHREC, combos, rules), "
        "reading card names from photos you send in the chat, proposing changes it worked out itself. "
        "<strong>Both reach:</strong> reading decks and the binder, "
        "statistics, creating and editing decks, deck settings (folder, tags and cover included), "
        "cloning, restoring snapshots, binder changes, scan drafts. Your path applies at once (a restore "
        "opens its review page first); the "
        "assistant's change is a proposal under your mode, a new deck or a restore always waits for your "
        "own press, and a scan draft is saved at once. The solo test of one deck and the "
        "comparison of two are both paths: <strong>Run test</strong> and <strong>Compare with…</strong> "
        "on the deck page for people, "
        "“Run a test report” and “Compare two decks” for the assistant, same engine and settings.</p>"
    )
    by_tool: dict[str, list[str]] = {}
    for raw, ask, _does_what in asks:
        by_tool.setdefault(raw, []).append(ask)
    ref_tools = (
        f"<div class='gadv' id='adv-tools'><p>{_esc(ADVANCED_INTRO)}</p>"
        "<div class='tbl'><table><thead><tr><th>Ask</th><th>Tool name</th></tr></thead><tbody>"
        + "".join(
            f"<tr><td>{', '.join(said)}</td><td><code>{_esc(raw)}</code></td></tr>"
            for raw, said in by_tool.items()
        )
        + "</tbody></table></div></div>"
    )
    page_rows = [
        (
            "Home",
            "<code>/</code>",
            "what needs you (proposals waiting, tests running, alerts, watched cards), your newest "
            "decks with covers, and the AI assistant panel until one is connected",
        ),
        (
            "Decks",
            "<code>/decks</code>",
            "the linked account's decks (grid or list, filter, sort), New deck (<code>/decks/new</code>), "
            "Folders",
        ),
        (
            "One deck",
            "<code>/decks/&lt;id&gt;</code>",
            "views, grouping, sorting, filter, the whole card on tap, the card menu, drag to move, Undo and "
            "Redo, "
            "Add to the deck (a preview with copies, category, printing and finish), More ways to add "
            "(Paste a list, Add from a scan, Add a package), "
            f"Test and play: {', '.join(PLAY_MENU)}, and Solo test only when this gateway runs Forge; "
            "statistics with Probability "
            "of draw and Deck "
            "checks, "
            f"description, comments, like, bookmark, follow; More: {', '.join(deck_menu)}.",
        ),
        (
            "Deck settings",
            "<code>/decks/&lt;id&gt;/settings</code>",
            "name, format, bracket, description, private, unlisted; cover image; tags; folder; Delete",
        ),
        (
            "Compare",
            "<code>/decks/&lt;id&gt;/compare</code>",
            "a precon, any Archidekt deck or a pasted list against this deck",
        ),
        (
            "Export",
            "<code>/decks/&lt;id&gt;/export</code>",
            "import text, plain list, sideboard and maybeboard, downloads",
        ),
        (
            "Goldfish",
            "<code>/decks/&lt;id&gt;/goldfish</code>",
            f"play the deck by hand {by_hand}: opening hand, mulligans, draw, play, next turn",
        ),
        (
            "Folders",
            "<code>/decks</code>",
            "your Archidekt folders on My decks: a new folder, rename, move or delete one",
        ),
        ("Search", "<code>/search</code>", "public decks by name, commander, format, colors, owner"),
        ("Cards", "<code>/cards</code>", "cards by name, with picture, cost and type; add one to a deck"),
        (
            "A member of Archidekt",
            "<code>/users/&lt;name&gt;</code>",
            "their profile and every public deck they have",
        ),
        ("Precons", "<code>/precons</code>", "every preconstructed deck Archidekt knows, by set"),
        (
            "Scan",
            "<code>/scan</code>",
            "camera or photos to a draft; Sessions; save to a deck or the binder",
        ),
        (
            "Binder",
            "<code>/collection</code>",
            "the cards you own: filter, sort, grid or list, add, quantity, details, remove, CSV "
            "export and import",
        ),
        (
            "Proposals",
            "<code>/proposals</code>",
            "what waits for you, grouped by deck, to apply or reject one at a time or several at once; "
            "every change proposed, newest first, under All",
        ),
        (
            "History",
            "<code>/history</code>",
            "snapshots (Restore), restores and reports, newest first, with filters",
        ),
        (
            "Reports",
            "<code>/reports</code>",
            "your test reports, and a test of a pasted list; each report at "
            "<code>/history/reports/&lt;id&gt;</code> with its Markdown and HTML exports",
        ),
        ("My activity", "<code>/activity</code>", "what your account and its connected assistants did"),
        (
            "Alerts",
            "<code>/notifications</code>",
            "what is new here and on Archidekt: mark read, dismiss, or clear all",
        ),
        (
            "Lists",
            "<code>/collection/lists</code>",
            "your Archidekt lists: category templates, default categories, color tags, pinned cards, "
            "custom cards and binder tags",
        ),
        ("Forum", "<code>/forum</code>", "Archidekt's forum, to read, search and reply"),
    ]
    if card_models.SWITCHED_ON:
        page_rows.append(
            (
                "Card models",
                "<code>/history/models</code>",
                "what a card model is, and yours: change one through your assistant, or remove it",
            )
        )
    if watchlists:
        page_rows.append(
            ("Watchlist", "<code>/watchlist</code>", "the card prices and deck values you watch, once a day")
        )
    page_rows += [
        (
            "Account",
            "<code>/account</code>",
            "link or unlink Archidekt, your assistants and their approval modes, theme, sign out (two "
            "buttons), "
            "Delete my data",
        ),
        (
            "Assistant skill",
            "<code>/install?for=skill</code>",
            "the house rules to install in your assistant",
        ),
        ("This app", "<code>/install?for=android</code>", "updates and set-up")
        if app
        else ("Android app", "<code>/install?for=android</code>", "download and set-up"),
        ("Guide", "<code>/guide</code>", "the guide"),
        ("Admin (admin group only)", "<code>/admin</code>", "members, activity, metrics, the System card"),
    ]
    ref_pages = (
        "<p>Every page needs the same sign-in. Addresses are relative to this gateway.</p>"
        "<div class='tbl'><table><thead><tr><th>Page</th><th>Address</th><th>What is there</th></tr></thead>"
        "<tbody>"
        + "".join(f"<tr><td>{_esc(p)}</td><td>{a}</td><td>{w}</td></tr>" for p, a, w in page_rows)
        + "</tbody></table></div>"
        f"<p>{nav_description(app=app)}</p>"
    )
    own_press = "<td>you press Apply</td>"
    ref_approval = (
        "<p>The approval mode on <a href='/account/assistants'>Assistants</a> says how much each "
        "assistant may change on Archidekt without asking you first. Claude on the web, desktop and phone "
        "is one assistant, ChatGPT another, and an app on your own computer, such as Claude Code, its own; "
        "each starts with your <strong>Default for new assistants</strong> until you give it its own. It "
        "is your own setting and applies to nobody else; the gateway may cap the choices.</p>"
        "<div class='tbl'><table><thead><tr><th>Mode</th><th>Low-risk proposal</th><th>High-risk proposal"
        "</th><th>Account action or deck deletion</th></tr></thead><tbody>"
        f"<tr><td><strong>Manual</strong> (default):<br>{_esc(modes.MODE_LABELS['manual'])}</td>"
        "<td>you press Apply</td><td>you press Apply</td>"
        f"{own_press}</tr>"
        f"<tr><td><strong>Semi-auto</strong>:<br>{_esc(modes.MODE_LABELS['semi'])}</td>"
        "<td>the assistant applies it</td><td>you press Apply</td>"
        f"{own_press}</tr>"
        f"<tr><td><strong>Full auto</strong>:<br>{_esc(modes.MODE_LABELS['auto'])}</td>"
        "<td>the assistant applies it</td><td>the assistant applies it, with exceptions</td>"
        f"{own_press}</tr>"
        "</tbody></table></div>"
        "<p>You press Apply on the card in the chat or on the review page; a few things, such as deleting a "
        "deck, only on the review page (see “Always your own press”).</p>"
        "<p><strong>Exceptions in Full auto:</strong> you press Apply for "
        f"{_esc(modes.auto_waits_line(big_rows))}.</p>"
        f"<p><strong>Low risk:</strong> {_esc(modes.low_risk_text(max_rows))}</p>"
        f"<p><strong>High risk:</strong> {_esc(modes.HIGH_RISK_TEXT)}</p>"
        f"<p><strong>Always your own press:</strong> {_esc(modes.MEMBER_ONLY_TEXT)}</p>"
        "<p><strong>In every mode:</strong> a held change, a change waiting for another change first, one "
        "another app had a hand in, one that replaces another app's change, or one that another app's "
        "waiting change would replace waits for your press; its card and review page say why.</p>"
        "<p>A change to one of your decks keeps a snapshot first, and deck and binder changes are read "
        "back to check them.</p>"
        f"<p class='tip warn'>{_esc(modes.AUTO_WARNING)}</p>"
        f"{_sec('ref-approval-hand', 'Your own saves')}"
        "<p>A hand save needs no approval: pressing Save is it. It still keeps a snapshot, and asks "
        "“are you sure” only for a restore, a commander change, or a removal of "
        f"{modes.HAND_EDIT_CONFIRM_ROWS} or more different cards or more than "
        f"{modes.HAND_EDIT_CONFIRM_COPIES} copies in one go; deleting a deck asks for its name, and "
        "adding or removing a collaborator or creating a folder asks once more before it is sent.</p>"
    )
    key_rows = [
        ("Deck page", "<kbd>Tab</kbd>", "moves through the cards; a focused card has an outline"),
        ("Deck page", "<kbd>Enter</kbd> or <kbd>Space</kbd>", "opens the focused card in the viewer"),
        (
            "Deck page",
            "<kbd>Shift</kbd>\u202f+\u202f<kbd>F10</kbd> or the Menu key",
            "opens the card menu for the focused card (your own deck: quantity, move, printing, remove; "
            "another's: Open card, Open on Scryfall)",
        ),
        (
            "Deck page",
            "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Z</kbd>",
            "undoes the last change saved on the page",
        ),
        (
            "Deck page",
            "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Shift</kbd>\u202f+\u202f<kbd>Z</kbd> or "
            "<kbd>Ctrl</kbd>\u202f+\u202f<kbd>Y</kbd>",
            "redoes it",
        ),
        (
            "Card menu",
            "<kbd>↑</kbd>\u00a0<kbd>↓</kbd>, <kbd>Enter</kbd>, <kbd>Esc</kbd>",
            "move, choose, close",
        ),
        (
            "Card viewer",
            "<kbd>Esc</kbd>",
            "closes it (so does the phone's Back button); focus stays inside while it is open",
        ),
        (
            "Any card-name box",
            "<kbd>↑</kbd>\u00a0<kbd>↓</kbd>, <kbd>Enter</kbd>, <kbd>Esc</kbd>, <kbd>Tab</kbd>",
            "move through the suggestions, pick one, close the list, leave the box",
        ),
        (
            "Deck page, Add a card",
            "<kbd>Enter</kbd>",
            "opens the preview of the highlighted card (or of the name typed); <kbd>Enter</kbd> again "
            "adds it",
        ),
        (
            "Any dropdown",
            "<kbd>Enter</kbd>, <kbd>Space</kbd> or <kbd>↓</kbd>; then <kbd>↑</kbd>\u00a0<kbd>↓</kbd>, "
            "letters, "
            "<kbd>Enter</kbd>, <kbd>Esc</kbd>",
            "opens the site's own list; move, jump to a choice by its first letters, pick, close",
        ),
        ("Guide", "<kbd>Esc</kbd> in the search box", "clears the search and shows the whole guide again"),
        ("Menus and dialogs", "<kbd>Esc</kbd>", "closes the open menu, sheet or dialog"),
    ]
    ref_keys = (
        "<div class='tbl'><table><thead><tr><th>Where</th><th>Keys</th><th>What happens</th></tr></thead>"
        "<tbody>"
        + "".join(f"<tr><td>{_esc(w)}</td><td>{k}</td><td>{d}</td></tr>" for w, k, d in key_rows)
        + "</tbody></table></div>"
        + (
            "<p>A press and hold on a card opens the same card menu.</p>"
            if app
            else "<p>With a mouse, a right-click on a card opens the same card menu; on a touch screen, "
            "press and hold.</p>"
        )
    )
    ref_syntax = (
        f"{_sec('ref-syntax-bar', 'Add a card')}"
        "<ul>"
        "<li><code>sol ring</code>: suggestions as you type; <kbd>Enter</kbd>"
        f"{tap} opens the highlighted card's&nbsp;preview.</li>"
        "<li><code>3 sol ring</code> or <code>3x sol ring</code>: the preview starts at three copies (up to "
        "99).</li>"
        "<li>In the preview, <strong>Category</strong> chooses where the card goes: <strong>Auto</strong> "
        "(the category follows the card's type), one of the deck's categories, "
        "<strong>New category…</strong> or the maybeboard. <strong>Printing</strong> starts on the set used "
        "last on this "
        "deck when the card was printed in it.</li>"
        "</ul>"
        f"{_sec('ref-syntax-list', 'A pasted list')}"
        "<p>New deck and the assistant read the shapes people paste from "
        "Archidekt, Moxfield, MTGO and Arena: one card per line as <code>1 Sol Ring</code> or "
        "<code>1x Sol Ring</code>; a printing as the set code in parentheses and the collector number, as "
        "<code>1 Sol Ring (cmr) 436</code>; <code>*F*</code> for foil and <code>*E*</code> for etched; a "
        "category in brackets, "
        "as <code>[Ramp]</code>; a line that is only <code>Sideboard</code>, <code>Maybeboard</code>, "
        "<code>Commander</code> or <code>// Lands</code> starts that section and becomes the category of the "
        "rows under it; <code>SB:</code> in front of a row is MTGO's sideboard mark. Lines starting with "
        "<code>#</code> and blank lines are ignored, and a name without a count adds one copy. A CSV export "
        "from Archidekt and the gateway's own .json are read as they are.</p>"
        "<p>The deck page's <strong>Paste a list</strong> reads the card lines the same way (counts, "
        "printings, <code>*F*</code> and <code>*E*</code>) and skips the section lines; you pick the "
        "categories in its review before anything is added.</p>"
    )
    ref_formats = (
        "<p>What you can download, and what can be imported again.</p>"
        "<div class='tbl'><table><thead><tr><th>What</th><th>Formats</th><th>Comes back in?</th></tr></thead>"
        "<tbody>"
        "<tr><td>A deck (Export in the More menu)</td><td>Archidekt import text, plain deck list and the "
        "sideboard and maybeboard list, each with Copy; downloads as Archidekt\u00a0.txt, plain\u00a0.txt, "
        ".csv and .json</td>"
        "<td>Yes: New deck here, or Archidekt's Import dialog</td></tr>"
        "<tr><td>A deck, one-way</td><td>Arena\u00a0.txt, MTGO\u00a0.dek, PDF</td><td>No</td></tr>"
        "<tr><td>The binder</td><td>.csv in the column layout Archidekt's own import reads</td>"
        "<td>Yes: Import a list here, or Archidekt</td></tr>"
        "<tr><td>A deck report</td><td>Markdown (.md), a self-contained HTML page (light and dark, no "
        "scripts), Copy as Markdown</td><td>No (reports are read, not imported)</td></tr>"
        "</tbody></table></div>"
        f"<p>{'This' if app else 'The Android'} app saves downloads to your Downloads folder.</p>"
    )

    exp_approvals = (
        "<p>A hand save and an applied proposal travel the same path: a proposal record, a snapshot when "
        "it changes the cards or details of one of your decks, the Archidekt write, a read-back, an audit "
        "row. That is why every change, yours or the assistant's, has a record under Proposals and "
        "History, and why such a change to one of your decks can be undone by restoring its snapshot. "
        "Restoring a snapshot does not put back a deck's folder, tags, cover or custom cards.</p>"
        f"{_sec('exp-approvals-proposal', 'Proposals')}"
        "<p>An assistant never writes to Archidekt directly. It proposes: the exact list of rows that "
        "would change, stored on the gateway with a review page and, in a chat that shows cards, a card "
        "with Apply and Reject. Whether the assistant may then apply the proposal itself depends only on "
        "your approval mode and the proposal's risk level (<a href='#ref-approval'>the reference</a> has "
        "the rules). In these cases it waits for your press in every mode, whatever its risk level:</p>"
        f"<ul>{''.join(f'<li>{held}</li>' for held in HELD_CASES)}</ul>"
        "<p>Your own saves count as approved by the press. Before anything is applied the "
        "gateway checks the change still fits the deck as it is now, and after the write it reads the deck "
        "back to confirm what landed.</p>"
        f"{_sec('exp-approvals-snapshot', 'Snapshots and the backup copy')}"
        "<p>Every apply to one of your decks takes a <strong>snapshot</strong> first: the deck as it "
        "was, cards and the deck's own name, description, format, bracket and privacy, kept on the "
        "gateway and listed under History "
        "with <strong>Restore</strong>. The gateway can also put a <strong>backup copy</strong> of the "
        f"whole deck in a “{folder}” folder on your Archidekt account, so you have a copy "
        "even where this gateway is not. "
        f"{backup_box} {backup_assistant}Quick edits from the deck "
        "page (the card menu and the viewer's quantity buttons) keep the gateway snapshot only, so a "
        "one-card change does not fill your Archidekt folder with copies; deleting a deck keeps "
        f"{backup_delete} first.</p>"
        f"<p class='tip'>{_esc(writes)}</p>"
    )
    exp_fresh = (
        "<p>Archidekt answers slowly and asks every app to go easy on it, so the gateway keeps what it "
        "read for a short while instead of asking again on every page.</p><ul>"
        "<li>Your <strong>deck list</strong> is kept in memory for "
        f"{int(DECK_LIST_FRESH)} seconds after Archidekt answered and served from there by Home, Decks, the "
        f"deck tools and the assistant; after that, for up to {int(DECK_LIST_STALE // 3600)} hours, the "
        "older list is shown while one refresh runs in the background.</li>"
        "<li>Every change the gateway sends to Archidekt for you (a new deck, an applied proposal, a "
        "deleted deck, a folder, a tag, a cover) <strong>drops the list first</strong>, so the next view "
        "is live again. A change made on archidekt.com itself shows up with the "
        f"first refresh after those {int(DECK_LIST_FRESH)} seconds.</li>"
        "<li>The binder's unfiltered first page is kept for a minute per sort and dropped by every "
        "binder add, change or removal.</li>"
        "<li>When the list is cold and Archidekt has not answered within a second and a half, Home and "
        "Decks open at once with a gray <strong>placeholder</strong> that the page fills as soon as the "
        "list arrives; without script a reload shows the list.</li>"
        "<li>Card names suggest instantly because the gateway downloads Scryfall's card-name catalog once "
        "a day and answers from memory; until it has loaded (the first minute after a start) suggestions "
        "come from Scryfall directly.</li></ul>"
    )
    exp_assistant = (
        "<p>In Claude on the web, desktop and phones (and ChatGPT on the web and in its Android app), "
        "the things you have to pick or press come as <strong>cards in the chat</strong>: "
        "a proposal with <strong>Apply</strong> "
        "and <strong>Reject</strong> (Reject can carry a reason), the changes waiting for you with "
        "<strong>Apply</strong> and their number, the printings of a card as pictures to tap, and the cards "
        "read from your photos "
        "to keep or drop. Everything else, such as a deck, its statistics, a comparison, a list of "
        "decks or your account's setup, comes as the assistant's own words, which keeps a long chat "
        "light. A tap on a picker is passed to the assistant as text, which it reads with your next "
        "message; "
        "it changes nothing by itself. On a card only <strong>Apply</strong>, <strong>Reject</strong> and "
        "<strong>Undo</strong> change anything, and each uses the card's one-time code; "
        "<strong>Propose the rest</strong> makes a new proposal. Whether the assistant "
        "may apply a proposal "
        "without asking depends on your <a href='#ref-approval'>approval mode</a>. The card tells the "
        "assistant what "
        "you pressed, and it reads that with your next message; the card never writes in the chat for "
        "you. Claude Code and older "
        "apps show the text instead and ask about unsure names with a short form.</p>"
        "<p>Every job has exactly one tool, so the assistant never guesses between two ways of doing "
        "the same thing. It can propose moving a deck to another folder, changing its tags or its cover "
        "(a settings change, under your approval mode like any other). Some changes always wait for you: an "
        "assistant "
        "can propose deleting a deck, creating a folder, a like, a comment or a follow, but each one "
        "waits for your own press every time. Renaming folders, linking Archidekt and choosing your "
        "approval mode have no assistant tool at all. "
        "<a href='#ref-assistant'>What the assistant can do</a> is the full map.</p>"
        "<p class='tip'>The <a href='/install?for=skill'>assistant skill</a> teaches your assistant "
        "the house rules: "
        "look things up instead of guessing, show the diff before changing anything, never ask for a "
        "password. Install it once per assistant.</p>"
    )
    exp_privacy = (
        "<p>The gateway keeps as little as it can: who you are (from your sign-in), your Archidekt link, "
        "your proposals, snapshots, reports and scan drafts, your approval mode and theme, and an "
        "activity log of what your account and its apps did. Decks live on Archidekt and your binder "
        "is Archidekt's; card data and images come from Scryfall.</p><ul>"
        "<li>Only you can see your proposals, snapshots, scans, binder and private decks here; another "
        "member cannot reach them, and neither can their assistant.</li>"
        "<li>Your Archidekt sign-in is stored encrypted. No page, admin tool, log or backup shows it, and "
        "backups leave it out, so after the site is restored from a backup you sign in again and relink "
        "Archidekt. The key that opens it is on the same server, so whoever runs the server can use it "
        "to act as you on Archidekt until it expires. Account details spells out exactly what linking "
        "gives this site, its admins and the person who runs it "
        "(<a href='/account/details/archidekt#archidekt-disclosure'>What linking gives this "
        "gateway</a>).</li>"
        "<li>Your binder is read from and written to Archidekt through your link, and the gateway keeps "
        "only this of it: a copy made just before <strong>Clear binder</strong> empties it (the card "
        "names, printings, finishes, conditions, languages, tags and prices paid, kept under History "
        "like a snapshot until you delete it), the lines of a list you import or a copy you put "
        "back while that import runs, dropped when it has ended, and, with watchlists on, your binder as "
        "last read whole, so it can be priced.</li>"
        "<li>Your assistant's access can be withdrawn at any time under "
        "<a href='/account/assistants'>Assistants</a> (Account) and ends on its own after a while (30 days "
        "after you "
        "connected it, unless this gateway is set otherwise); signing in again renews it.</li>"
        "<li>The gateway makes nothing of yours public by itself. What is public on Archidekt (public "
        "decks and packages, comments, forum posts, likes) can be seen there and through Search here. "
        "Nothing here is indexed. Only this guide and the setup "
        "steps can be read without signing in. Links to Archidekt and Scryfall carry no referrer.</li>"
        "<li><strong>Delete my data</strong> in "
        "<a href='/account/details'>Account details</a> deletes all of it, your sign-in "
        f"included. {left} Your decks on Archidekt are not touched.</li></ul>"
    )
    opens_playtest = (
        "in your browser, where your Archidekt sign-in lives."
        if app
        else "in its own tab, where your Archidekt sign-in lives; the Android app hands it to the phone's "
        "browser for the same reason."
    )
    exp_playtest = (
        "<p>There are two places to draw and play a deck by hand: the gateway's own <strong>Goldfish"
        f"</strong> page, which plays the deck {by_hand}, and Archidekt's playtester, which only "
        "shows a private deck to a browser signed in to Archidekt. A "
        "frame on a page of the gateway can't carry your Archidekt sign-in, so "
        "<strong>Playtest on Archidekt</strong> opens the playtester "
        f"{opens_playtest}</p>"
    )

    bodies: dict[str, str] = {
        "tut-start": tut_start,
        "tut-link": tut_link,
        "tut-connect": tut_connect,
        "tut-first-edit": tut_first_edit,
        "tut-first-sim": tut_first_sim,
        "how-new-deck": how_new_deck,
        "how-add-cards": how_add_cards,
        "how-organise": how_organise,
        "how-approve": how_approve,
        "how-restore": how_restore,
        "how-compare": how_compare,
        "how-export": how_export,
        "how-search": how_search,
        "how-scan": how_scan,
        "how-collection": how_collection if has_collection else "",
        "how-playtest": how_playtest,
        "how-layout": how_layout,
        "how-app": how_app,
        "how-signout": how_signout,
        "ref-assistant": ref_assistant,
        "ref-pages": ref_pages,
        "ref-approval": ref_approval,
        "ref-keys": ref_keys,
        "ref-syntax": ref_syntax,
        "ref-formats": ref_formats,
        "ref-tools": ref_tools,
        "exp-approvals": exp_approvals,
        "exp-fresh": exp_fresh,
        "exp-assistant": exp_assistant,
        "exp-privacy": exp_privacy,
        "exp-playtest": exp_playtest,
    }
    titles = {"how-app": "Use this app"} if app else {}
    parts = [
        (
            pid,
            ic,
            title,
            lead,
            [(sid, sic, titles.get(sid, label)) for sid, sic, label in sections if bodies.get(sid)],
        )
        for pid, ic, title, lead, sections in PARTS
    ]
    return Guide(parts, {k: _stackable(v) for k, v in bodies.items() if v})


def guide_body(**facts: Any) -> str:
    g = build(**facts)
    return "".join(
        f"<section class='gsec' id='{sid}'><h3>{_esc(label)}</h3>{g.bodies[sid]}</section>"
        for sid, _ic, label, _pid in g.topics
    )


def topic_href(sid: str) -> str:
    return f"{PAGE}/{sid}"


_INNER_LINK = re.compile(r"href='#([a-z0-9-]+)'")


def relink(g: Guide, body: str, sid: str) -> str:

    def one(m: re.Match[str]) -> str:
        target = m.group(1)
        if target == "top":
            return m.group(0)
        owner = g.owner_of(target)
        if owner is None or owner == sid:
            return m.group(0)
        return f"href='{topic_href(owner)}'" if owner == target else f"href='{topic_href(owner)}#{target}'"

    return ui.glue_boxes(_INNER_LINK.sub(one, body))


def search_form_html(q: str = "", *, titled: bool = False) -> str:
    quiet = " class='sr-only'" if titled else ""
    return (
        f"<form class='gsearch' method='get' action='{PAGE}/search' role='search'>"
        f"<label for='guide-q'{quiet}>Search the guide</label>"
        + ui.search_field(
            "q",
            value=q,
            placeholder="Search",
            input_id="guide-q",
            submit_label="Search the guide",
            attrs=" maxlength='100' autocomplete='off' spellcheck='false' aria-describedby='guide-status' "
            f"data-search='{PAGE}/search.json'",
        )
        + "<p id='guide-status' class='status muted small' role='status' aria-live='polite'></p>"
        "<ul id='guide-results' class='gresults' aria-label='Matching topics' hidden></ul></form>"
    )


def contents_nav(g: Guide, current: str = "") -> str:
    items = []
    for _pid, ic, title, _lead, sections in g.parts:
        subs = "".join(
            f"<li><a href='{topic_href(sid)}'{' aria-current=page' if sid == current else ''}>"
            f"{_esc(label)}</a></li>"
            for sid, _i, label in sections
        )
        items.append(f"<li><span class='part'>{icon(ic)}{_esc(title)}</span><ul>{subs}</ul></li>")
    return (
        f"<details class='gnav' open><summary class='btn'>{icon('menu')} <span>Contents</span></summary>"
        f"<nav aria-label='Guide contents'><ul>{''.join(items)}</ul></nav></details>"
    )


def fan_notice(site: str) -> str:
    return (
        "<section class='gnotice' aria-label='About this site'>"
        f"<p>{_esc(site)} is unofficial Fan Content permitted under the Fan Content Policy. Not "
        "approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the "
        "Coast. &copy;Wizards of the Coast LLC.</p>"
        "<p>Magic: The Gathering is a trademark of Wizards of the Coast. Card data and images come from "
        "Scryfall; decks live on Archidekt. This is a private deck gateway: nothing on these pages is "
        "indexed or shared.</p></section>"
    )


def contents_body(g: Guide, *, anchors_json: str, site: str = "MTG Assistant Gateway") -> str:
    cards = []
    for pid, ic, title, lead, sections in g.parts:
        links = "".join(
            f"<li{' class=half' if at * 2 in (len(sections), len(sections) + 1) else ''}>"
            f"<a href='{topic_href(sid)}'>{icon(i)}{_esc(label)}</a></li>"
            for at, (sid, i, label) in enumerate(sections, 1)
        )
        cards.append(
            f"<section class='panel gpart' id='{pid}' aria-labelledby='{pid}-h'><header>"
            f"<h2 id='{pid}-h'>{icon(ic)}{_esc(title)}</h2><p>{_esc(lead)}</p></header>"
            f"<ul class='gtoc'>{links}</ul></section>"
        )
    return (
        ui.page_head(TITLE, LEAD)
        + search_form_html()
        + f"<script type='application/json' id='guide-anchors'>{anchors_json}</script>"
        + f"<div class='gcontents'>{''.join(cards)}</div>"
        + fan_notice(site)
        + to_top()
    )


def _end_together(title: str) -> str:
    words = title.split(" ")
    if len(words) < 3 or len(words[-1]) + len(words[-2]) > 13:
        return title
    return " ".join(words[:-1]) + "\u00a0" + words[-1]


def to_top() -> str:
    return f"<a class='btn gtop hide' href='#top'>{icon('chev')} Back to top</a>"


def topic_body(g: Guide, sid: str) -> str:
    part = g.part_of(sid)
    assert part is not None
    pid, _pic, ptitle, _lead, _secs = part
    topics = g.topics
    at = next(i for i, t in enumerate(topics) if t[0] == sid)
    _sid, ic, label, _p = topics[at]
    crumbs = (
        f"<nav class='crumbs' aria-label='You are in'>{ui.cap_link('Guide', PAGE)}"
        f"<span aria-hidden='true'>›</span>{ui.cap_link(ptitle, f'{PAGE}#{pid}')}</nav>"
    )
    prev_t = topics[at - 1] if at > 0 else None
    next_t = topics[at + 1] if at + 1 < len(topics) else None
    turn = (
        "<nav class='gturn' aria-label='Nearby topics'>"
        + (
            f"<a class='btn' href='{topic_href(prev_t[0])}' rel='prev'>{icon('chev')}<span>{_esc(prev_t[2])}"
            "</span></a>"
            if prev_t
            else ""
        )
        + (
            f"<a class='btn' href='{topic_href(next_t[0])}' rel='next'><span>{_esc(next_t[2])}</span>"
            f"{icon('chev')}</a>"
            if next_t
            else ""
        )
        + "</nav>"
    )
    main = (
        f"<article class='gsec' id='{sid}' aria-labelledby='{sid}-h' data-title='{_esc(label)}'>"
        f"{ui.page_head(label, id=f'{sid}-h', title_html=icon(ic) + _esc(_end_together(label)))}"
        f"{relink(g, g.bodies[sid], sid)}</article>"
    )
    return (
        f"<div class='guide' id='top'><div class='gside'>{search_form_html()}{contents_nav(g, sid)}</div>"
        f"<div class='gmain'>{crumbs}{main}{turn}</div></div>"
        f"{to_top()}"
    )


_TAGS = re.compile(r"<[^>]+>")
_UNREAD = re.compile(r"<a class='anchor'.*?</a>|<thead.*?</thead>", re.S)
_ENDS = re.compile(r"</(?:p|li|h[1-6]|tr|ul|ol|table)>")
_NEXT = re.compile(r"(?<=[.!?])\s+(?=[A-Z“])")
_WHOLE = re.compile(r"[.!?:][”)]?$")


_CELL = re.compile(r"<td\b[^>]*data-label='([^']*)'")


def _shown_row(cells: list[tuple[str, str]]) -> str:
    (_head, first), *rest = cells
    if len(rest) == 1:
        return f"{first}: {rest[0][1]}"
    said = (f"{label}{' ' if label.endswith('?') else ': '}{cell}" for label, cell in rest)
    return f"{first}. {'; '.join(said)}" if rest else first


def _read(part: str) -> str:
    return " ".join(html.unescape(_TAGS.sub("", part.replace("<br>", " "))).split())


def _passages(body: str) -> list[tuple[str, str, str]]:
    out: list[tuple[str, str, str]] = []
    for part in _ENDS.sub("\n", _UNREAD.sub("", body)).split("\n"):
        line = _read(part.replace("</td><td", "</td> · <td"))
        if not line:
            continue
        if re.search(r"<h[1-6]\b", part):
            out.append(("heading", line, line))
        elif "<td" in part:
            texts = [_read(cell) for cell in part.split("</td>")]
            cells = zip([html.unescape(label) for label in _CELL.findall(part)], texts, strict=False)
            out.append(("row", line, _shown_row([c for c in cells if c[1]])))
        else:
            out.extend(("text", s, s) for s in _NEXT.split(line))
    return out


def _snippet(passages: list[tuple[str, str, str]], word: str) -> str:
    texts = [s for kind, _line, s in passages if kind == "text"]
    found = [s for s in texts if word in s.casefold()]
    whole = [s for s in found if _WHOLE.search(s)]
    if whole or found:
        return (whole or found)[0]
    for n, (kind, line, _shown) in enumerate(passages):
        if kind == "heading" and word in line.casefold():
            after = next((s for k, _line, s in passages[n + 1 :] if k == "text"), "")
            if after:
                return after
    rows = [(line, s) for kind, line, s in passages if kind == "row"]
    return next((s for line, s in rows if word in line.casefold()), "") or next(
        iter(texts or [s for _line, s in rows]), ""
    )


OPENING, EARLY = 3, 8


def search(g: Guide, q: str) -> list[dict[str, str]]:
    words = [w for w in q.casefold().split() if w]
    if not words:
        return []
    hits = []
    for sid, _ic, label, pid in g.topics:
        passages = _passages(g.bodies[sid])
        text = " ".join(line for _kind, line, _shown in passages)
        hay = f"{label} {text}".casefold()
        if not all(w in hay for w in words):
            continue
        in_title = all(w in label.casefold() for w in words)
        at = next((n for n, row in enumerate(passages) if words[0] in row[1].casefold()), len(passages))
        part = next(p[2] for p in g.parts if p[0] == pid)
        hits.append(
            {
                "id": sid,
                "href": topic_href(sid),
                "title": label,
                "part": part,
                "snippet": _snippet(passages, words[0]),
                "word": words[0],
                "_rank": (not in_title, at > OPENING and not in_title, at > EARLY and not in_title),
            }
        )
    hits.sort(key=lambda h: h["_rank"])
    return [{k: v for k, v in h.items() if k != "_rank"} for h in hits]


def _marked(snippet: str, word: str) -> str:
    low, find, out, pos = snippet.lower(), word.lower(), [], 0
    while find and (at := low.find(find, pos)) >= 0:
        out += [_esc(snippet[pos:at]), f"<mark>{_esc(snippet[at : at + len(find)])}</mark>"]
        pos = at + len(find)
    return "".join(out) + _esc(snippet[pos:])


def results_html(hits: list[dict[str, str]], q: str) -> str:
    if not hits:
        return ui.empty(f"Nothing in the guide matches “{q}”", "Try fewer or other words.")
    rows = "".join(
        f"<li><a href='{h['href']}'><span class='t'>{_esc(h['title'])}</span>"
        f"<span class='where'>{_esc(h['part'])}</span>"
        f"<span class='snip'>{_marked(h['snippet'], h['word'])}</span></a></li>"
        for h in hits
    )
    n = len(hits)
    return (
        f"<div class='gstatic'><p class='muted'>{n} topic{' matches' if n == 1 else 's match'}.</p>"
        f"<ul class='gresults' aria-label='Matching topics'>{rows}</ul></div>"
    )


def search_body(g: Guide, q: str) -> str:
    found = results_html(search(g, q), q) if q else ""
    crumbs = f"<nav class='crumbs' aria-label='You are in'>{ui.cap_link('Guide', PAGE)}</nav>"
    form = search_form_html(q, titled=True)
    return crumbs + ui.page_head("Search the guide") + form + found + to_top()


def add_guide_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings

    def guide_for() -> Guide:
        return build(
            site=s.server_name,
            live=state.decks.live,
            writes_enabled=bool(s.writes_enabled),
            has_collection=getattr(state, "collection", None) is not None,
            max_rows=int(getattr(s, "auto_apply_max_rows", modes.DEFAULT_MAX_ROWS)),
            archidekt_backups=bool(state.live.get("archidekt_backups")),
            backup_folder=state.decks.backup_folder,
            watchlists=bool(s.watchlists_enabled),
            app=in_app(),
            backup_days=s.backup_keep_days if s.backup_dir is not None else None,
        )

    def page(request: Request, title: str, body: str, *, current: str = PAGE) -> Response:
        sub, sid = browser_session(state, request)
        user = (state.db.get_user(sub) or {}) if sub else {}
        admin = bool(sub and s.admin_group and s.admin_group in (user.get("groups") or []))
        return render(
            title,
            body,
            site=s.server_name,
            signed_in=sub is not None,
            csrf=_csrf(s, sid),
            admin=admin,
            sub=sub,
            current=current,
            heading=False,
            main_class="ui-wide",
            head_extra=f"<style>{GUIDE_CSS}</style>"
            + ("" if sub else "<script src='/static/fetchjson.js' defer></script>")
            + "<script src='/static/guide.js' defer></script>",
        )

    @server.custom_route(PAGE, methods=["GET"], include_in_schema=False)
    async def contents(request: Request) -> Response:
        g = guide_for()
        anchors = {sid: sid for sid in g.bodies} | {
            m: g.owner_of(m) for body in g.bodies.values() for m in re.findall(r"id='([a-z0-9-]+)'", body)
        }
        return page(
            request,
            TITLE,
            contents_body(g, anchors_json=json.dumps(anchors).replace("<", "\\u003c"), site=s.server_name),
        )

    @server.custom_route(PAGE + "/search", methods=["GET"], include_in_schema=False)
    async def search_page(request: Request) -> Response:
        q = (request.query_params.get("q") or "").strip()[:100]
        return page(request, "Search the guide", search_body(guide_for(), q))

    @server.custom_route(PAGE + "/search.json", methods=["GET"], include_in_schema=False)
    async def search_json(request: Request) -> Response:
        q = (request.query_params.get("q") or "").strip()[:100]
        hits = search(guide_for(), q)
        return JSONResponse({"ok": True, "q": q, "hits": hits}, headers={"Cache-Control": "no-store"})

    @server.custom_route(PAGE + "/{topic}", methods=["GET"], include_in_schema=False)
    async def topic(request: Request) -> Response:
        sid = str(request.path_params["topic"])[:40]
        g = guide_for()
        if sid not in g.bodies:
            return RedirectResponse(PAGE, status_code=302)
        label = next(t[2] for t in g.topics if t[0] == sid)
        return page(request, f"{label}: {TITLE}", topic_body(g, sid))
