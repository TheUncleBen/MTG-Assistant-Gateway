from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import actions, deck_bulk, deck_extras, deck_stats, prefs, ui
from .archidekt import format_label
from .busy import busy_plan, busy_response, outage, same_url
from .companion import (
    DECK_CSP,
    DECK_ERR_MESSAGES,
    DECK_OK_MESSAGES,
    DECKS_JSON_TIMEOUT,
    FORMAT_CHOICES,
    LIST_OK_MESSAGES,
    LIST_VIEWS,
)
from .deckpage import (
    DECK_BOXES,
    LIST_ORDERS,
    VIEWS,
    compare_mine_html,
    covers_for,
    deck_boxes_html,
    deck_check_html,
    deck_count_text,
    deck_held_html,
    deck_list_controls_html,
    deck_list_held_html,
    deck_page_html,
    deck_saving_html,
    deck_title,
    decks_unreadable_html,
    featured,
    folder_options_html,
    reread_href,
)
from .decks import (
    MAX_PENDING_PROPOSALS,
    DeckError,
    current_client,
    details_in_json,
    is_pull,
    is_reload,
    may_have_changed,
    owns_deck,
)
from .folderview import (
    FOLDER_CSS,
    arrange,
    breadcrumb_html,
    filter_params,
    level_html,
    read_filters,
    resolve_folder,
)
from .pages import (
    BROWSER_CLIENT_ID,
    _csrf,
    browser_session,
    login_redirect_here,
)
from .running_view import deck_notice_html
from .saves import BOOT, FORM_FIELD, Forms, form_number
from .theme import (
    SPINNER,
    hub_switch,
    icon,
)
from .theme import (
    esc as _esc,
)
from .waiting_strip import waiting_changes

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

NEW_DECK_SCRIPTS = ("filepick.js", "newdeck.js", "newpackage.js")
NEW_DECK_EXPIRED = "This form expired. Press Create deck again."
NEW_DECK_NOT_LINKED = "Link your Archidekt account first. The deck is made in your Archidekt account."
NEW_DECK_TOO_MANY = (
    f"You already have {MAX_PENDING_PROPOSALS} changes waiting. Apply or reject some on "
    "<a href='/proposals'>Proposals</a>, then create the deck."
)
NEW_DECK_HELP = (
    "A deck list (<code>1 Sol Ring</code>, <code>2x Opt (cmr) [Ramp]</code>, a <code># Sideboard</code> "
    "header), an Archidekt CSV export or this gateway's .json export."
)


MENU_FIELD = "menu_id"
NOT_KNOWN_MADE = (
    "The gateway started again after this page was opened, so it is not known whether this was made "
    "already. Nothing was made now. Look at your decks, then send it again."
)


def was_made(answer: Response, proposal: Callable[[str], dict[str, Any] | None]) -> bool:
    where = answer.headers.get("location", "")
    if answer.status_code != 303:
        return False
    if not where.startswith("/proposals/"):
        return "err=" not in where
    row = proposal(where.removeprefix("/proposals/").partition("?")[0]) or {}
    result = row.get("result")
    return row.get("state") != "failed" or (isinstance(result, dict) and may_have_changed(result))


def new_deck_error_html(exc: DeckError) -> str:
    if exc.kind == "not_linked":
        return (
            "<b>Link your Archidekt account first.</b> The deck is made in your Archidekt account. "
            "<a href='/account/details/archidekt'>Link it under Account details</a>"
        )
    if exc.kind == "rate_limited" and "pending proposals" in str(exc):
        return (
            f"<b>You already have {MAX_PENDING_PROPOSALS} changes waiting.</b> Apply or reject some on "
            "<a href='/proposals'>Proposals</a>, then create the deck."
        )
    text = str(exc).strip()
    return _esc(text if text.endswith((".", "!", "?")) else text + ".")


def folder_id_of(data: dict[str, str]) -> int | None:
    fid = (data.get("folder_id") or "").strip()
    if not fid:
        return None
    if not re.fullmatch(r"[0-9]{1,12}", fid):
        raise DeckError("invalid", "That folder is not in your Archidekt account.")
    return int(fid)


def scan_left_out(items: list[dict[str, Any]]) -> str:
    from .scan.service import ready_items

    ready = {id(it) for it in ready_items(items)}
    out = [it for it in items if id(it) not in ready]
    if not out:
        return ""
    n = sum(int(it.get("quantity") or 1) for it in out)
    names = list(dict.fromkeys(str(it["name"]) for it in out if it.get("name")))
    more = f" and {len(names) - 3} more" if len(names) > 3 else ""
    said = f": {', '.join(f'“{name}”' for name in names[:3])}{more}" if names else ""
    return (
        f"{n} card was not matched and is left out{said}."
        if n == 1
        else (f"{n} cards were not matched and are left out{said}.")
    )


def new_deck_box_html(
    csrf: str,
    values: dict[str, str] | None = None,
    *,
    error_html: str = "",
    open: bool = False,
    scan_name: str = "",
    left_out: str = "",
    back: str = "/decks",
    folders: dict[str, Any] | None = None,
    folder: str = "",
) -> str:
    v = values or {}
    kind = v.get("kind") if v.get("kind") in ("csv", "json") else "list"
    fmt = v.get("format", "commander")
    fmt_opts = "".join(
        f"<option value='{_esc(n)}'{' selected' if fmt == n else ''}>{_esc(format_label(n))}</option>"
        for n in FORMAT_CHOICES
    )
    name = v.get("name", "")
    source = v.get("source", "")
    private = v.get("private", "" if "name" in v else "1")
    src = "paste" if source else "empty"
    tabs = "".join(
        f"<button type='button' role='tab' data-src='{key}' "
        f"aria-selected='{'true' if key == src else 'false'}'"
        + (" disabled" if key == "empty" and scan_name else "")
        + f">{icon(ic)}<span>{label}</span></button>"
        for key, label, ic in (
            ("empty", "Empty", "page"),
            ("paste", "Paste a list", "edit"),
            ("file", "From a file", "upload"),
        )
    )
    body = (
        (f"<div class='notice error' role='alert'>{error_html}</div>" if error_html else "")
        + (
            ui.notice(
                f"{icon('camera')} From your scan “{_esc(scan_name)}”{_esc(left_out and '. ' + left_out)}",
                "info",
                html=True,
            )
            if scan_name
            else ""
        )
        + f"<form id='ndf' method='post' action='/decks/new' class='nd-form' data-src='{src}' novalidate"
        + ("" if scan_name else " data-draft='newdeck'")
        + ">"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        "<div class='nd-grid'><div class='nd-fields'>"
        "<div class='nd-top'><div class='field nd-name'><label for='name'>Deck name (required)</label>"
        f"<input id='name' type='text' name='name' value='{_esc(name)}' placeholder='Deck name' "
        "required maxlength='120' autocomplete='off'>"
        f"<p class='muted small nd-cnt'>{ui.counted(len(name), 120)}</p></div>"
        f"<div class='field'><label for='format'>Format</label><span class='sel'><select id='format' "
        f"name='format'>{fmt_opts}</select></span></div></div>"
        "<label class='switch'><input type='checkbox' name='private' value='1'"
        + (" checked" if private else "")
        + "><span class='track'></span>Private</label>"
        "<label class='switch'><input type='checkbox' name='theorycrafted' value='1'"
        + (" checked" if v.get("theorycrafted") else "")
        + "><span class='track'></span>Theorycrafted</label>"
        "<div class='nd-top'><div class='field nd-folder'><label for='nd-folder'>Folder</label>"
        "<span class='sel'>"
        f"<select id='nd-folder' name='folder_id'>{folder_options_html(folders, v.get('folder_id', folder))}"
        "</select></span></div>"
        "<div class='field nd-game'><label for='game'>Game type</label><span class='sel'>"
        "<select id='game' name='game'>"
        + "".join(
            f"<option value='{k}'{' selected' if v.get('game', 'any') == k else ''}>{label}</option>"
            for k, label in (("any", "Any"), ("paper", "Paper"), ("mtgo", "MTGO"), ("arena", "Arena"))
        )
        + "</select></span></div></div>"
        "<div class='nd-cards'><span class='lbl' id='nd-cards-l'>Cards</span>"
        f"<div class='hubseg segc nd-tabs' role='tablist' aria-labelledby='nd-cards-l'>{tabs}</div>"
        "<div class='nd-src'>"
        "<div class='field filepick'><span class='lbl'>From a file</span><label class='filebtn'>"
        "<input id='file' type='file' accept='.txt,.csv,.json,text/plain,text/csv,application/json' "
        "data-fill='source' data-kind='kind'><span class='btn'>Choose a file</span></label>"
        "<span class='fname' aria-live='polite'>No file chosen</span></div>"
        "<textarea id='source' class='cardlines' name='source' rows='8' aria-label='Cards' "
        "spellcheck='false' "
        "placeholder='1 Sol Ring&#10;2x Opt (cmr) [Ramp]&#10;# Sideboard&#10;1 Duress'>"
        f"{_esc(source)}</textarea>"
        "<div class='nd-row2'><div class='nd-as'><label for='kind' class='muted small'>Read as</label>"
        "<span class='sel'><select id='kind' name='kind'>"
        f"<option value='list'{' selected' if kind == 'list' else ''}>Deck list</option>"
        f"<option value='csv'{' selected' if kind == 'csv' else ''}>Archidekt CSV export</option>"
        f"<option value='json'{' selected' if kind == 'json' else ''}>Gateway .json export</option>"
        "</select></span></div>"
        f"<details class='nd-help'><summary class='fold-btn'>{icon('guide')} What can I paste?</summary>"
        f"<p class='small'>{NEW_DECK_HELP}</p></details></div>"
        "</div></div></div>"
        "<aside class='nd-prev' aria-label='How it will look in My decks'>"
        "<div class='ndtile'><span class='thumb noart'><span class='ini'>"
        f"{_esc((name.strip() or 'Unnamed deck')[:1].upper())}</span>"
        "<span class='views nd-pn'>0 cards</span></span>"
        f"<span class='info'><span class='name nd-pt{'' if name.strip() else ' muted'}'>"
        f"{_esc(name.strip() or 'Unnamed deck')}</span>"
        f"<span class='fmt nd-pf'>{_esc(format_label(fmt))} · {'Private' if private else 'Public'}</span>"
        "</span></div>"
        "<p class='muted small nd-pc' hidden></p></aside>"
        "</div></form>"
    )
    return ui.box(
        "newdeck",
        "New deck",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Create deck",
                kind="primary",
                form="ndf",
                icon_name="plus",
                attrs="data-busy-label='Creating…'",
            ),
        ],
        wide=True,
        open=open,
        close_href=back,
        cls="nd-box",
    )


def new_words(what: str) -> str:
    return f"<span>New {what}</span>"


NEW_PACKAGE_CSS = deck_extras.CSS + deck_extras.PACKAGE_FIELDS_CSS + "#newpkg .dx-under{margin-top:0}"

NEW_DECK_CSS = """
.mtgbox.nd-box{width:min(100%,50rem)}
.nd-grid{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:1.1rem;align-items:stretch}
.nd-fields{display:grid;grid-template-columns:minmax(0,1fr);gap:.9rem;min-width:0}
.nd-top{display:grid;grid-template-columns:minmax(0,1fr) 11rem;gap:.75rem;align-items:start}
.nd-form .field,.mtgbox .body .nd-form .field + .field{margin:0;min-width:0}
.mtgbox .body .nd-form > .notice.draft-note{margin:0 0 .75rem}
.nd-form .field.nd-name{display:flex;flex-flow:row wrap;gap:.3rem .75rem}
.nd-name > :is(label,input){flex:1 1 100%;min-width:0}
.nd-form .nd-name > .field-err{flex:0 1 auto;width:auto;margin:0}
.nd-form .nd-name > .nd-cnt{margin:0;flex:1 0 auto;text-align:right}
.nd-top.nd-long{grid-template-columns:minmax(0,1fr)}
.nd-form .switch{justify-self:start;margin:0}
.nd-fields > .switch + .switch{margin-top:-.9rem}
.nd-cards{display:grid;gap:.6rem} .nd-cards > .lbl{font-weight:700}
.mtgbox .body .nd-tabs{display:flex;width:100%;margin:0}
.mtgbox .body .nd-tabs [role=tab]{flex:1 1 0;min-width:0;gap:.35rem;display:inline-flex;align-items:center;
  justify-content:center}
.nd-tabs [role=tab] span{white-space:normal;overflow-wrap:break-word;min-width:0}
@media (max-width:759.98px){ .mtgbox .body .nd-tabs [role=tab]{flex:1 1 auto} }
@media (min-width:760px){ .mtgbox .body .nd-tabs [role=tab]{min-width:max-content} }
.nd-tabs [role=tab] svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none}
.nd-src{display:grid;grid-template-columns:minmax(0,1fr);gap:.6rem}
.nd-src .filepick{min-width:0;max-width:100%}
.nd-src[hidden]{display:none}
.nd-src .filepick[hidden]{display:none}
.nd-src .filepick{justify-content:center;border:2px dashed var(--control-border);
  border-radius:var(--radius-panel);
  padding:1rem;min-height:5rem}
.nd-src .filepick > .lbl{display:none}
.nd-row2{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem 1rem}
.nd-as{display:flex;align-items:center;gap:.5rem}
.nd-as label{margin:0}
.nd-help{min-width:0}
.nd-help p{margin:.2rem 0 0;max-width:30rem}
.nd-prev{display:flex;flex-direction:column;justify-content:flex-start;padding-left:1.1rem;
  border-left:1px solid var(--border-soft)}
.ndtile{display:block;width:max(242px,17.286em);max-width:100%;box-sizing:border-box;
  border:1px solid var(--border);border-radius:var(--radius-panel);overflow:hidden;
  background:var(--surface)}
.ndtile .thumb{position:relative;display:block;width:240px;max-width:100%;margin-inline:auto;
  height:110px;container-type:size;
  background:linear-gradient(135deg,#3a3a3a,#1f1f1f)}
.ndtile .ini{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
  font-size:min(1.85rem,47cqb);top:clamp(0px,(2rem - 32px) * 1.7,44.5%);line-height:1;
  font-weight:900;color:rgba(255,255,255,.25)}
.ndtile .views{position:absolute;left:.5rem;top:.5rem;font-size:.857rem;color:#fff;background:rgba(0,0,0,.55);
  padding:.1rem .4rem;border-radius:3px}
.ndtile .info{display:flex;flex-direction:column;gap:.1rem;padding:.5rem .75rem;min-width:0}
.ndtile .name{font-weight:700;overflow-wrap:break-word}
.ndtile .fmt{font-size:.86rem;color:var(--text-muted)}
.nd-pc{margin:.4rem 0 0;text-align:center} .nd-pc[hidden]{display:none}
.nd-box .notice{margin:0 0 .75rem}
.np-box .body .field input[type=text]{padding-inline:var(--field-x)}
.ui-box.nd-box:not(.in-scrim) .nd-tabs{display:none}
@media (max-width:759.98px){ .nd-grid{grid-template-columns:minmax(0,1fr)} .nd-prev{display:none} }
@media (max-width:599.98px){ .nd-top{grid-template-columns:minmax(0,1fr)} }
.nd-form{container:ndform/inline-size}
.nd-fields{container:ndfields/inline-size}
@container ndform (max-width:45em){ .nd-grid{grid-template-columns:minmax(0,1fr)}
  .nd-prev{padding:1.1rem 0 0;border-left:0;border-top:1px solid var(--border-soft)} }
@container ndform (max-width:45em) and (max-width:630.9px){ .nd-prev{display:none} }
@container ndfields (max-width:26em){ .nd-top{grid-template-columns:minmax(0,1fr)} }
"""


def add_deck_routes(server: MCPServer, state: AppState, h: SimpleNamespace) -> None:
    EXPIRED = h.EXPIRED
    apply_now = h.apply_now
    check_csrf = h.check_csrf
    deck_list_skeleton = h.deck_list_skeleton
    decks = h.decks
    form = h.form
    link_prompt = h.link_prompt
    list_query = h.list_query
    my_decks = h.my_decks
    page = h.page
    s = h.s
    secure = h.secure

    forms = Forms()

    async def made_once(
        sub: str,
        data: dict[str, str],
        work: Callable[[], Awaitable[Response]],
        not_known: Callable[[], Awaitable[Response]],
    ) -> Response:
        number = data.get(MENU_FIELD, "")
        if number and not data.get(FORM_FIELD):
            data = {**{k: v for k, v in data.items() if k != MENU_FIELD}, FORM_FIELD: BOOT + number}
        made, _before = await forms.once(
            sub, data, work, lambda r: was_made(r, lambda pid: state.db.get_proposal(pid, sub))
        )
        return made if made is not None else await not_known()

    async def folder_tree(sub: str, *, wait: float) -> tuple[dict[str, Any] | None, bool]:
        try:
            tree = await decks.folder_view(sub, wait=wait, last_read_ok=True)
        except DeckError:
            return None, False
        return tree, tree is None

    async def my_decks_response(
        request: Request,
        sub: str,
        sid: str | None,
        *,
        new_deck: dict[str, Any] | None = None,
        new_package: dict[str, Any] | None = None,
        status: int = 200,
    ) -> Response:
        qp = request.query_params
        chosen, remember = prefs.view_choice(state.db, sub, request, "decks", LIST_VIEWS, "grid")
        q, order, view, folder = list_query(qp, chosen)
        order, _dir = prefs.sort_choice(
            state.db, sub, request, "decks", sorts=LIST_ORDERS, default="updated", name="order"
        )
        filters = read_filters(qp)
        rows, problem, failure = await my_decks(sub, wait=decks.deck_list_wait, last_read_ok=True)
        if failure is not None and (
            busy := busy_response(failure, request, page, sub=sub, sid=sid, title="My decks")
        ):
            return busy
        pending = rows is None
        unreadable = bool(getattr(rows, "unreadable", 0))
        last_read = getattr(rows, "last_read", None)
        hidden = 0
        if not pending and not problem and not unreadable and last_read is None:
            try:
                hidden = len(await decks.backup_copies(sub, wait=0.0) or [])
            except DeckError:
                hidden = 0
        tree, tree_pending = None, False
        if not pending and not problem:
            tree, tree_pending = await folder_tree(sub, wait=decks.deck_list_wait)
        pending = pending or tree_pending
        folder_id = resolve_folder(tree, folder)
        level = arrange(rows or [], tree, folder_id=folder_id, q=q, order=order, **filters)
        total = len(level.decks) if level.searching else level.total
        if not pending:
            folder = str(folder_id) if folder_id is not None else ""
        unread_html = (
            decks_unreadable_html(some_shown=total > 0, again=reread_href("/decks", qp)) if unreadable else ""
        ) + (deck_list_held_html(last_read) if last_read is not None else "")
        packages = filters["show"] == "packages"
        in_folder = f"folder={quote(folder, safe='')}" if folder else ""
        makes = [
            f"<a class='btn{' btn-primary' if packages else ''}' href='/decks/new-package' "
            f"{ui.box_open_attr('newpkg')}>{icon('plus')} {new_words('package')}</a>",
            f"<button type='button' class='btn' data-new-folder>{icon('plus')} "
            f"{new_words('folder')}</button>",
            f"<a class='btn{'' if packages else ' btn-primary'}' href='/decks/new' "
            f"{ui.box_open_attr('newdeck')}>{icon('plus')} {new_words('deck')}</a>",
        ]
        head = (
            f"<div class='dkhead'><div class='ui-head phead dkrow'>{ui.title('Decks')}<span class='acts'>"
            + "".join(reversed(makes) if packages else makes)
            + "</span></div><div class='hubbar'>"
            + hub_switch(
                "Decks",
                [
                    ("/decks" + (f"?{in_folder}" if in_folder else ""), "My decks", ""),
                    ("/decks?show=packages" + (f"&{in_folder}" if in_folder else ""), "Packages", "packages"),
                ],
                filters["show"],
            )
            + "</div></div>"
        )
        notice = ""
        if qp.get("err") == "bad_ref":
            notice = "<p class='notice error'>That is not an Archidekt deck link or ID.</p>"
        if qp.get("ok") in LIST_OK_MESSAGES:
            notice = f"<p class='notice ok'>{_esc(LIST_OK_MESSAGES[qp['ok']])}</p>"
        if "bulk" in (qp.get("ok"), qp.get("err")):
            notice += state.deck_bulk_notice(sub, qp.get("t"))
        nd = new_deck or {}
        here = str(folder_id) if folder_id is not None else ""
        box = new_deck_box_html(
            _csrf(s, sid) or "",
            nd.get("values"),
            error_html=nd.get("error_html", ""),
            open=new_deck is not None,
            scan_name=nd.get("scan_name", ""),
            left_out=nd.get("left_out", ""),
            folders=tree,
            folder=here,
        )
        np = new_package or {}
        box += deck_extras.new_package_box_html(
            _csrf(s, sid) or "",
            np.get("values"),
            error=np.get("error", ""),
            open=new_package is not None,
            folders=tree,
            folder=here,
        )
        if problem == "not_linked":
            return page(
                "My decks",
                notice + link_prompt() + box,
                sub=sub,
                sid=sid,
                current="/decks",
                status=status,
                extra_scripts=NEW_DECK_SCRIPTS,
                extra_css=NEW_DECK_CSS + NEW_PACKAGE_CSS,
            )
        if pending:
            src = "/api/decks/mine?" + urlencode(
                [("shape", "list")]
                + filter_params(q, order, view, request.query_params.get("folder") or "", filters)
            )
            listing = (
                f"<div id='decks-list' data-decks-src='{_esc(src)}' aria-busy='true'>"
                f"{deck_list_skeleton(view)}</div>"
            )
        else:
            shown = level.decks
            covers = covers_for(shown, state.db.deck_covers([str(d["id"]) for d in shown]))
            listing = (f"<p class='notice error'>{_esc(problem)}</p>" if problem else "") + unread_html
            if not (unreadable and not total):
                listing += level_html(
                    level, covers=covers, q=q, view=view, order=order, tick=True, crumb=False
                )
            listing = f"<div id='decks-list'>{listing}</div>"
        crumb = "" if pending else breadcrumb_html(level, order=order)
        body = (
            crumb
            + head
            + notice
            + box
            + deck_list_controls_html(
                q=q,
                order=order,
                view=view,
                folder=folder,
                total=None if unreadable and not total else total,
                in_folders=0 if level.searching else sum(int(f.get("decks") or 0) for f in level.folders),
                pending=pending,
                direction=filters["direction"],
                colors=filters["colors"],
                colour_mode=filters["colour_mode"],
                fmt=filters["fmt"],
                show=filters["show"],
                count_extra=deck_bulk.select_button_html(),
            )
            + listing
            + deck_bulk.bulk_html(_csrf(s, sid) or "", tree, same_url(request))
            + (
                f"<p class='muted small backups-note'>{hidden} backup "
                f"{'copy' if hidden == 1 else 'copies'} made before changes "
                "are kept out of this list (a deck named like a copy counts as one): "
                + ui.text_link("See them under History", "/history#backups")
                + "</p>"
                if hidden
                else ""
            )
        )
        resp = page(
            ("Packages" if filters["show"] == "packages" else "My decks")
            if new_deck is None and new_package is None
            else "New deck"
            if new_deck
            else "New package",
            body,
            sub=sub,
            sid=sid,
            status=status,
            two_pane=True,
            heading=False,
            current="/decks",
            scripts=True,
            csp=DECK_CSP,
            deck_css=True,
            extra_scripts=("searchpanel.js", "decks.js", "deckselect.js") + NEW_DECK_SCRIPTS,
            extra_css=FOLDER_CSS + NEW_DECK_CSS + NEW_PACKAGE_CSS + deck_bulk.BULK_CSS,
        )
        return prefs.remember_view(state.db, sub, resp, "decks", view, secure=secure) if remember else resp

    @server.custom_route("/decks", methods=["GET"], include_in_schema=False)
    async def decks_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        qp = request.query_params
        if qp.get("reread"):
            if prefs.from_this_site(request):
                decks.reread_deck_list(sub)
            rest = urlencode([(k, v) for k, v in qp.multi_items() if k != "reread"])
            return RedirectResponse("/decks" + (f"?{rest}" if rest else ""), 303)
        return await my_decks_response(request, sub, sid)

    @server.custom_route("/api/decks/mine", methods=["GET"], include_in_schema=False)
    async def my_decks_json(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse(
                {"ok": False, "error": "unauthenticated"}, 401, headers={"Cache-Control": "no-store"}
            )
        if not prefs.from_this_site(request):
            return JSONResponse(
                {"ok": False, "error": "cross_site"}, 403, headers={"Cache-Control": "no-store"}
            )
        qp = request.query_params
        shape = qp.get("shape") if qp.get("shape") in ("recent", "pick") else "list"
        q, order, view, folder = list_query(qp)
        if shape == "list":
            order, _dir = prefs.sort_choice(
                state.db, sub, request, "decks", sorts=LIST_ORDERS, default="updated", name="order"
            )
        filters = read_filters(qp)
        try:
            rows = await asyncio.wait_for(decks.list_decks(sub), DECKS_JSON_TIMEOUT)
        except DeckError as exc:
            rows, problem = None, (exc.kind, str(exc))
        except TimeoutError:
            rows, problem = None, ("unavailable", outage("timeout"))
        else:
            problem = None
        if problem is not None and problem[0] in ("rate_limited", "unavailable"):
            try:
                held = decks.last_deck_list(sub)
            except DeckError:
                held = None
            if held is not None:
                rows, problem = held, None
        last_read = getattr(rows, "last_read", None)
        held_html = deck_list_held_html(last_read) if last_read is not None else ""
        fetched_at = decks.decks_fetched_at(sub)
        out: dict[str, Any] = {
            "ok": problem is None,
            "shape": shape,
            "fetched_at": datetime.fromtimestamp(fetched_at, UTC).isoformat() if fetched_at else None,
        }
        if problem is not None:
            out["error"], out["message"] = problem
        if shape == "pick":
            deck_id = re.sub(r"[^0-9]", "", qp.get("deck") or "")[:12]
            out["html"] = (
                compare_mine_html(deck_id, rows, other_ref=(qp.get("with") or "").strip()[:2000])
                if rows is not None and deck_id
                else ""
            )
            out["count"] = sum(1 for d in rows or [] if str(d.get("id")) != deck_id)
        elif shape == "recent":
            from .home import recent_panel_inner

            recent = sorted(rows or [], key=lambda d: d.get("updated_at") or "", reverse=True)
            covers = covers_for(recent, state.db.deck_covers([str(d["id"]) for d in recent]))
            out["html"] = recent_panel_inner(
                None if problem else recent,
                covers,
                unreadable=bool(getattr(rows, "unreadable", 0)),
                last_read=last_read,
                why=problem[1] if problem else None,
            )
            out["count"] = len(recent)
        else:
            unreadable = bool(getattr(rows, "unreadable", 0))
            tree = None
            if rows is not None:
                tree, _late = await folder_tree(sub, wait=DECKS_JSON_TIMEOUT)
            level = arrange(
                rows or [], tree, folder_id=resolve_folder(tree, folder), q=q, order=order, **filters
            )
            shown, total = level.decks, (len(level.decks) if level.searching else level.total)
            covers = covers_for(shown, state.db.deck_covers([str(d["id"]) for d in shown]))
            out["html"] = (
                (f"<p class='notice error'>{_esc(problem[1])}</p>" if problem else "")
                + (
                    decks_unreadable_html(some_shown=total > 0, again=reread_href("/decks", qp))
                    if unreadable
                    else ""
                )
                + held_html
            )
            if not (unreadable and not total):
                out["html"] += level_html(level, covers=covers, q=q, view=view, order=order, tick=True)
            out["count"] = len(shown)
            out["total"] = None if unreadable and not total else total
            out["count_text"] = deck_count_text(out["total"])
        for d in rows or []:
            d.setdefault("url", f"https://archidekt.com/decks/{d['id']}")
        if rows is not None and qp.get("packages") == "1":
            out["packages_marked"] = await decks.mark_packages(sub, rows)
        out["decks"] = rows or []
        resp = JSONResponse(out, headers={"Cache-Control": "no-store"})
        if shape == "list" and qp.get("view") in LIST_VIEWS:
            return prefs.remember_view(state.db, sub, resp, "decks", view, secure=secure)
        return resp

    @server.custom_route("/api/decks/names", methods=["GET"], include_in_schema=False)
    async def my_deck_names(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        headers = {"Cache-Control": "no-store"}
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=headers)
        rows: list[dict[str, Any]] | None = None
        try:
            if state.db.get_link(sub):
                rows = await asyncio.wait_for(decks.list_decks_quick(sub, wait=0), 5.0)
        except (DeckError, TimeoutError):
            rows = None
        names = [
            {"id": str(d["id"]), "name": str(d.get("name") or "Unnamed deck")}
            for d in sorted(rows or [], key=lambda d: d.get("updated_at") or "", reverse=True)
        ]
        return JSONResponse({"ok": True, "decks": names}, headers=headers)

    @server.custom_route("/decks/open", methods=["GET"], include_in_schema=False)
    async def open_deck(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        ref = (request.query_params.get("ref") or "").strip()
        try:
            from .decks import _clean_deck_id

            deck_id = _clean_deck_id(ref)
        except DeckError:
            return RedirectResponse("/decks?err=bad_ref", status_code=303)
        return RedirectResponse(f"/decks/{deck_id}", status_code=303)

    @server.custom_route("/decks/new", methods=["GET"], include_in_schema=False)
    async def new_deck_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks/new")
        values: dict[str, str] = {}
        scan_name = left_out = ""
        scan_ref = (request.query_params.get("scan_session") or "").strip()[:80]
        if scan_ref and state.scan is not None:
            from .scan.service import ScanError

            try:
                sess = state.scan.find_session(sub, scan_ref)
                values["source"] = sess.get("decklist_text") or ""
                values["name"] = str(sess.get("name") or "")[:120]
                scan_name = values["name"] or "your scan"
                left_out = scan_left_out(sess.get("items") or [])
            except ScanError:
                pass
        return await my_decks_response(
            request,
            sub,
            sid,
            new_deck={"values": values, "scan_name": scan_name, "left_out": left_out},
        )

    @server.custom_route("/decks/new", methods=["POST"], include_in_schema=False)
    async def new_deck_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks/new?draft=1")
        data = await form(request, limit=4_200_000)
        values = {
            k: v
            for k, v in data.items()
            if k in ("name", "format", "private", "theorycrafted", "game", "source", "kind", "folder_id")
        }
        if not check_csrf(sid, data):
            return await my_decks_response(
                request,
                sub,
                sid,
                new_deck={
                    "values": values,
                    "error_html": "<b>This form expired.</b> Press Create deck again.",
                },
                status=403,
            )

        async def make() -> Response:
            source = data.get("source", "").strip()
            current_client.set(BROWSER_CLIENT_ID)
            try:
                p = await decks.propose_new_deck(
                    sub,
                    name=data.get("name", ""),
                    deck_format=data.get("format", "commander"),
                    cards=[] if not source else None,
                    decklist_text=source if source and data.get("kind") not in ("csv", "json") else None,
                    csv_text=source if source and data.get("kind") == "csv" else None,
                    json_text=source if source and data.get("kind") == "json" else None,
                    private=bool(data.get("private")),
                    theorycrafted=bool(data.get("theorycrafted")),
                    game=data.get("game") or "any",
                    folder_id=folder_id_of(data),
                )
            except DeckError as exc:
                return await my_decks_response(
                    request,
                    sub,
                    sid,
                    new_deck={"values": values, "error_html": new_deck_error_html(exc)},
                    status=400,
                )
            left_out = data.get("kind") == "json" and details_in_json(source)[1]
            shown = (state.db.get_proposal(p["proposal_id"], sub) or {}).get("changes", {}).get("details")
            if left_out or shown:
                return RedirectResponse(f"/proposals/{p['proposal_id']}", status_code=303)
            return await apply_now(sub, p["proposal_id"], ok="created")

        return await made_once(
            sub,
            data,
            make,
            lambda: my_decks_response(
                request, sub, sid, new_deck={"values": values, "error_html": _esc(NOT_KNOWN_MADE)}, status=409
            ),
        )

    @server.custom_route("/decks/new-package", methods=["GET"], include_in_schema=False)
    async def new_package_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks/new-package")
        return await my_decks_response(request, sub, sid, new_package={"values": {}})

    @server.custom_route("/decks/new-package", methods=["POST"], include_in_schema=False)
    async def new_package_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks/new-package")
        data = await deck_extras.read_form(request, lists=("format",))
        values = {
            "name": data.get("name", ""),
            "keywords": data.get("keywords", ""),
            "budget": data.get("budget", ""),
            "formats": data.get("format_list", ""),
            "private": data.get("private", ""),
            "folder_id": data.get("folder_id", ""),
        }
        if not check_csrf(sid, data):
            return await my_decks_response(
                request,
                sub,
                sid,
                new_package={"values": values, "error": "This form expired. Press Create package again."},
                status=403,
            )
        if not values["name"].strip():
            error = deck_extras.NEW_PACKAGE_NAME
        elif not values["keywords"].strip():
            error = deck_extras.NEW_PACKAGE_KEYWORDS
        else:
            error = ""
        if error:
            return await my_decks_response(
                request, sub, sid, new_package={"values": values, "error": error}, status=400
            )

        async def make() -> Response:
            budget = values["budget"]
            current_client.set(BROWSER_CLIENT_ID)
            try:
                p = await decks.propose_new_deck(
                    sub,
                    name=values["name"],
                    deck_format="commander",
                    cards=[],
                    private=bool(values["private"]),
                    package={
                        "keywords": values["keywords"],
                        "budget": int(budget) if re.fullmatch(r"[1-4]", budget) else None,
                        "intended_formats": [f for f in values["formats"].split("\n") if f],
                    },
                    folder_id=folder_id_of(data),
                )
            except DeckError as exc:
                return await my_decks_response(
                    request, sub, sid, new_package={"values": values, "error": str(exc)}, status=400
                )
            return await apply_now(sub, p["proposal_id"], ok="created")

        return await made_once(
            sub,
            data,
            make,
            lambda: my_decks_response(
                request, sub, sid, new_package={"values": values, "error": NOT_KNOWN_MADE}, status=409
            ),
        )

    async def deck_page_response(
        request: Request,
        sub: str,
        sid: str | None,
        deck_id: str,
        *,
        box: str = "",
        box_error: str = "",
        box_values: dict[str, str] | None = None,
        status: int = 200,
        templates: list[str] | None = None,
        color_tags: list[dict[str, Any]] | None = None,
    ) -> Response:
        reload = is_reload(request.headers)
        try:
            deck, how = await decks.page_deck_view(sub, deck_id, fresh=reload, pull=is_pull(request.headers))
        except DeckError as exc:
            return h.deck_problem(request, exc, sub=sub, sid=sid)
        link = state.db.get_link(sub)
        own = bool(link) and owns_deck(deck, link) is True
        held_at = how.get("held_at")
        if held_at is not None:
            plan = busy_plan(how["refused"])
            held = deck_held_html(
                held_at, plan.title if plan else "Archidekt can't be asked", same_url(request)
            )
            own, box = False, ""
        else:
            held = (
                deck_check_html(deck.id, how.get("read_at"), reload=bool(how.get("reload")))
                if how.get("checking")
                else ""
            )
        if box == "delete" and not own:
            box, box_error = "", ""
        stats = deck_stats.compute(deck)
        art = featured(deck)
        if own and art is not None:
            state.db.save_deck_cover(deck.id, art.scryfall_uid, art.name, owner_sub=sub)
        notice = ""
        qp = request.query_params
        ok_code, err_code = qp.get("ok"), qp.get("err")
        if ok_code in DECK_OK_MESSAGES:
            notice = f"<p class='notice ok'>{_esc(DECK_OK_MESSAGES[ok_code])}</p>"
        elif ok_code in deck_extras.OK_MESSAGES:
            notice = deck_extras.notice_html(ok_code, (qp.get("n") or "")[:200])
        elif err_code in DECK_ERR_MESSAGES:
            notice = f"<p class='notice error'>{_esc(DECK_ERR_MESSAGES[err_code])}</p>"
        notice = held + notice
        saving = decks.deck_saving(sub, deck.id) if own else 0
        if saving:
            notice = deck_saving_html(deck.id, saving) + notice
        if deck.link_notice:
            notice = f"<p class='notice error'>{_esc(deck.link_notice)}</p>" + notice
        being_made = decks.being_made(deck.id, sub)
        if being_made:
            notice = (
                f"<p class='notice making' role='status' data-made-poll='/decks/{_esc(deck.id)}/made'>"
                f"{SPINNER} {_esc(being_made)} Changes wait until it is done.</p>" + notice
            )
        running = state.reports.running(sub, deck.id) if state.reports is not None else []
        if running:
            notice = deck_notice_html(running, str(deck.id)) + notice
        owned = {c.name.lower(): c.owned for c in deck.cards if c.owned} if link else None
        view, remember = prefs.view_choice(state.db, sub, request, "deck", VIEWS, "text")
        csrf = _csrf(s, sid)
        folders = None
        if csrf and link:
            folders, _late = await folder_tree(sub, wait=0.0)
        body = deck_page_html(
            deck,
            stats,
            own=own,
            csrf=csrf,
            writes_enabled=s.writes_enabled and held_at is None,
            forge_on=bool(s.forge_url),
            owned=owned or None,
            view=view,
            group=qp.get("group") or "category",
            sort=qp.get("sort") or "name",
            q=(qp.get("q") or "").strip()[:80],
            notice=notice,
            making=bool(being_made),
            me_name=str((link or {}).get("archidekt_username") or ""),
            add_opts={
                "scan": state.scan is not None,
                "backups": bool(state.live.get("archidekt_backups")),
                "backup_default": bool(state.live.get("archidekt_backup_box_default")),
            },
            waiting=waiting_changes(state.db, sub, deck.id, own=own, risk_of=decks.proposal_risk),
            boxes=deck_boxes_html(
                deck,
                own=own,
                csrf=csrf,
                backups=bool(state.live.get("archidekt_backups")),
                folders=folders,
                open_box=box if box in DECK_BOXES else "",
                box_error=box_error,
                box_values=box_values,
            )
            + deck_extras.boxes_html(
                deck,
                own=own,
                csrf=csrf,
                open_box=box if box in deck_extras.EXTRA_BOXES else "",
                box_error=box_error,
                box_values=box_values,
                templates=templates,
                color_tags=color_tags,
            ),
            before=deck_extras.help_strip_html(deck, actions.deck_help_of(deck)) if own and csrf else "",
        ) + prefs.page_prefs(state.db, sub, f"{prefs.STACK}{deck.id}:", prefs.EDHPLAY_STEPS, prefs.DECKSTATS)
        titles = {
            "export": "Export",
            "delete": "Delete",
            "compare": "Compare",
            "clone": "Clone deck",
            "help": "Request deck help",
            "delist": "Delist",
            "report": "Report",
            "reportcard": "Report",
            "reportcomment": "Report",
            "pdf": "Registration PDF",
            "package": "Add a package",
            "lock": "Lock categories…",
            "contest": "Contest entry",
            "withdraw": "Withdraw contest entry",
        }
        title = f"{titles[box]}: {deck_title(deck)}" if box in titles else deck_title(deck)
        resp = page(
            title,
            body,
            sub=sub,
            sid=sid,
            status=status,
            two_pane=True,
            current="/decks",
            scripts=True,
            csp=DECK_CSP,
            heading=False,
            deck_css=True,
            extra_scripts=(
                "social.js",
                "deckstats.js",
                "printpick.js",
                "export.js",
                "deckextras.js",
                "undo-box.js",
                *(("running-live.js",) if running else ()),
            ),
            extra_css=deck_extras.CSS,
        )
        return prefs.remember_view(state.db, sub, resp, "deck", view, secure=secure) if remember else resp

    h.deck_page_response = deck_page_response

    @server.custom_route("/decks/{deck_id}", methods=["GET"], include_in_schema=False)
    async def deck_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        from .forum import thread_of

        if thread_of(deck_id) is not None:
            return RedirectResponse(f"/forum/thread/{thread_of(deck_id)}", status_code=303)
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}")
        return await deck_page_response(request, sub, sid, deck_id)

    @server.custom_route("/decks/{deck_id}/check", methods=["GET"], include_in_schema=False)
    async def deck_check(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"signed_in": False}, status_code=401, headers={"Cache-Control": "no-store"})
        try:
            found = await decks.page_check(sub, request.path_params["deck_id"], wait=25.0)
        except DeckError:
            return JSONResponse(
                {"changed": False, "failed": False}, status_code=404, headers={"Cache-Control": "no-store"}
            )
        return JSONResponse(
            found or {"changed": False, "failed": False}, headers={"Cache-Control": "no-store"}
        )

    @server.custom_route("/decks/{deck_id}/busy", methods=["GET"], include_in_schema=False)
    async def deck_busy(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"busy": False, "signed_in": False}, status_code=401)
        changes = decks.deck_saving(sub, request.path_params["deck_id"])
        return JSONResponse({"busy": changes > 0, "changes": changes}, headers={"Cache-Control": "no-store"})

    @server.custom_route("/decks/{deck_id}/made", methods=["GET"], include_in_schema=False)
    async def deck_made(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"made": False, "signed_in": False}, status_code=401)
        made = decks.being_made(request.path_params["deck_id"], sub) is None
        return JSONResponse({"made": made}, headers={"Cache-Control": "no-store"})

    @server.custom_route("/decks/{deck_id}/clone", methods=["POST"], include_in_schema=False)
    async def clone_deck(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}")
        data = await form(request)
        if not check_csrf(sid, data):
            return page("Deck", EXPIRED, sub=sub, sid=sid, status=403)
        fid = (data.get("folder_id") or "").strip()
        values = {"name": data.get("name") or "", "folder_id": fid}

        async def make() -> Response:
            current_client.set(BROWSER_CLIENT_ID)
            try:
                if fid and not re.fullmatch(r"[0-9]{1,12}", fid):
                    raise DeckError("invalid", "That folder is not in your Archidekt account.")
                p = await decks.propose_clone(
                    sub, deck_id, data.get("name") or None, folder_id=int(fid) if fid else None
                )
            except DeckError as exc:
                if busy := busy_response(exc, request, page, sub=sub, sid=sid, title="Clone deck"):
                    return busy
                if exc.kind in ("not_linked", "forbidden", "auth") or (exc.kind == "not_found" and not fid):
                    code = exc.kind if exc.kind in DECK_ERR_MESSAGES else "invalid"
                    return RedirectResponse(f"/decks/{deck_id}?err={code}", status_code=303)
                return await deck_page_response(
                    request, sub, sid, deck_id, box="clone", box_error=str(exc), box_values=values, status=400
                )
            return await apply_now(sub, p["proposal_id"], ok="created")

        return await made_once(
            sub,
            {"deck_id": deck_id, **data},
            make,
            lambda: deck_page_response(
                request,
                sub,
                sid,
                deck_id,
                box="clone",
                box_error=NOT_KNOWN_MADE,
                box_values=values,
                status=409,
            ),
        )
