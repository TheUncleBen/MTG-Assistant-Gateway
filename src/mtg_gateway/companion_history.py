from __future__ import annotations

import asyncio
import logging
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from . import activity_view, archidekt_log, card_models_view, localday, ui
from .busy import _headers as busy_headers
from .busy import busy_body, busy_plan
from .companion import (
    DECKS_JSON_TIMEOUT,
    _filename,
    stats_strip,
)
from .db import DECK_CHANGE_KINDS, SNAPSHOT_HELD_RESTORE
from .decks import DeckError, current_client, mark_gone, owns_deck
from .digits import is_digits
from .history_view import (
    DELETED_NOTICES,
    HISTORY_CSS,
    MAX_OFFSET,
    NOTHING_YET,
    PAGE,
    PAGE_SUB_TEXT,
    TYPES,
    backup_copies_html,
    build_events,
    deck_filter_groups,
    delete_box_html,
    details_panel,
    events_html,
    is_filtered,
    query_string,
    read_query,
    toolbar_html,
    trend_html,
    when_since,
)
from .history_view import _taken as _taken_text
from .pages import (
    BROWSER_CLIENT_ID,
    _csrf,
    _lists_before,
    browser_session,
    login_redirect_here,
)
from .report_view import (
    REPORT_CSS,
    report_export_html,
    report_markdown,
)
from .reports_page import started_again_html
from .saves import Forms
from .theme import (
    VIZ_CSS,
    icon,
    time_text,
)
from .theme import (
    esc as _esc,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .reports import ReportService


RESTORE_NO_LIST = (
    "This report was made before reports kept the list they played, or it is not of one of your decks, "
    "so there is no list to put back."
)

TEST_NOT_STARTED = "Test not started"
NO_LIST_PASTED = "Paste a deck list to test: one card per line, like “1 Sol Ring”."
SNAPSHOT_GONE = "That snapshot isn't in your history. It may have been deleted."
AB_UNAVAILABLE = "The paired solo test needs the research service, which is not set up on this gateway."
AB_PICK_ONE = "Pick a deck or a snapshot to test against."
AB_FORGE_FULL = "Untick Forge games to run the solo test A/B on its own."

REPORT_NOT_FOUND_TITLE = "Report not found"
REPORT_NOT_FOUND_TEXT = "This report isn't in your history. It may have been deleted."


def add_history_routes(
    server: MCPServer, state: AppState, reports: ReportService, h: SimpleNamespace
) -> None:
    check_csrf = h.check_csrf
    decks = h.decks
    form = h.form
    page = h.page
    s = h.s

    archidekt_log.add_routes(server, state, h)

    @server.custom_route("/history", methods=["GET"], include_in_schema=False)
    async def history(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        query = read_query(request.query_params)
        if query["open"].startswith("r-"):
            box = "?box=delete" if request.query_params.get("box") == "delete" else ""
            return RedirectResponse(f"/history/reports/{quote(query['open'][2:])}{box}", status_code=303)
        deck_id = query["deck_id"] or None
        want = query["type"]
        since = when_since(query["when"])
        search = query["q"] or None
        now = time.time()
        fetch = query["offset"] + PAGE + 1
        old = query["order"] == "old"
        restores: list[dict[str, Any]] = []
        snapshots: list[dict[str, Any]] = []
        reps: list[dict[str, Any]] = []
        if want in ("all", "changes"):
            restores = decks.list_proposals(
                sub,
                full=True,
                deck_id=deck_id,
                kinds=list(DECK_CHANGE_KINDS),
                states=["applied"],
                search=search,
                since=since,
                limit=fetch,
                oldest_first=old,
                fold_sessions=True,
                by_applied=True,
            )
            for r in restores:
                if r.get("kind") == "lists":
                    r["before_html"] = _lists_before(state.db.get_proposal(r["id"], sub) or {})
                    continue
                if r.get("kind") != "restore":
                    if r.get("created_by_client") == BROWSER_CLIENT_ID and r.get("snapshot_id"):
                        r["session"] = state.db.page_session(sub, str(r["snapshot_id"]))
                    continue
                full = state.db.get_proposal(r["id"], sub) or {}
                head = (full.get("rows") or [{}])[0]
                r["taken"] = head.get("taken") if head.get("kind") == "restore" else None
        if want in ("all", "snapshots"):
            snapshots = decks.list_snapshots(
                sub, deck_id=deck_id, search=search, since=since, limit=fetch, oldest_first=old
            )
        if want in ("all", "tests"):
            reps = reports.list(sub, deck_id, limit=fetch, search=search, since=since, oldest_first=old)
            heads = reports.headlines(sub, [r["report_id"] for r in reps])
            for r in reps:
                r["headline"] = heads.get(r["report_id"]) or {}
        client_ids = {r.get("created_by_client") for r in reps if r.get("created_by_client")}
        names = {cid: state.db.client_name(cid) for cid in client_ids if not cid.startswith("__")}
        try:
            listed = await asyncio.wait_for(
                decks.on_archidekt(sub, wait=decks.deck_list_wait), DECKS_JSON_TIMEOUT
            )
            live = await asyncio.wait_for(decks.list_decks_quick(sub, wait=0), DECKS_JSON_TIMEOUT)
        except (DeckError, TimeoutError):
            listed, live = None, None
        if snapshots:
            mark_gone(snapshots, listed)
        csrf_in = f"<input type='hidden' name='csrf' value='{_esc(_csrf(s, sid))}'>"
        events = build_events(
            restores, snapshots, reps, csrf_input=csrf_in, client_names=names, oldest_first=old
        )
        shown = events[query["offset"] : query["offset"] + PAGE]
        seen = {**reports.decks_seen(sub), **state.db.history_decks(sub)}
        current, gone = deck_filter_groups(
            seen,
            live,
            listed=listed["ids"] if listed else None,
            own=state.db.own_history_deck_ids(
                sub,
                account_id=listed["account_id"],
                username=listed["username"],
                linked_at=listed["linked_at"],
            )
            if listed
            else set(),
        )
        counts = state.db.history_counts(sub, deck_id=deck_id, search=search, since=since)
        counts["all"] = counts["snapshots"] + counts["changes"] + counts["tests"]
        total = counts[want]
        try:
            copies = await asyncio.wait_for(
                decks.backup_copies(sub, deck_id=deck_id, wait=decks.deck_list_wait, prefer_fresh=True),
                DECKS_JSON_TIMEOUT,
            )
        except (DeckError, TimeoutError):
            copies = []
        unfiltered = want == "all" and not search and not query["when"] and not query["offset"]
        copies_panel = (
            backup_copies_html(
                copies, folder=decks.backup_folder, deck_id=deck_id, names={**seen, **current}, now=now
            )
            if unfiltered
            else ""
        )
        trend = trend_html(reports.trend(sub, deck_id)) if deck_id else ""
        back = ui.back_link("Deck", f"/decks/{deck_id}") if deck_id else ""
        if shown:
            upto = query["offset"] + len(shown)
            listing = events_html(
                shown,
                group=query["group"],
                query=query,
                now=int(now),
                more=upto < total,
                prev_ts=events[query["offset"] - 1]["ts"] if query["offset"] else None,
                next_ts=events[upto]["ts"] if upto < len(events) else None,
            )
            whole = max(total, upto)
            listing += (
                ui.load_more(
                    "/history" + query_string(query, offset=upto, open=""),
                    text="Load more",
                    shown=upto,
                    total=whole,
                    into=".hy-table",
                )
                if upto < total and upto <= MAX_OFFSET
                else ui.load_more("", done=f"All {whole:,} shown.")
                if query["offset"] or whole > PAGE
                else ""
            )
        elif query["offset"]:
            listing = "<div class='ui-card hy-empty'><p>No more entries.</p></div>"
            listing += (
                f"<p><a class='btn btn-plain' href='/history{_esc(query_string(query, offset=0))}'>"
                f"Back to the {'oldest' if old else 'newest'}</a></p>"
            )
        elif is_filtered(query):
            listing = "<div class='ui-card hy-empty'><p>Nothing matches these filters.</p></div>"
        else:
            listing = f"<div class='ui-card hy-empty'><p>{_esc(NOTHING_YET)}</p></div>"
        chips = ui.chips(
            ui.Chip(
                text,
                counts[t],
                "/history" + query_string(query, type=t, offset=0, open=""),
                current=t == want,
            )
            for t, text in TYPES
        )
        if is_filtered({**query, "type": "all"}):
            chips = chips.replace(
                "</nav>",
                f"<a class='ui-chip' href='/history"
                f"{_esc(query_string({'deck_id': query['deck_id']}) if deck_id else '')}'>"
                f"{icon('x')}Clear filters</a></nav>",
                1,
            )
        now_word, other_word = ("Oldest first", "Newest first") if old else ("Newest first", "Oldest first")
        turned = query_string(query, order="" if old else "old", offset=0, open="")
        head = ui.list_head(
            "All entries", counts["all"], note_html=ui.order_note(now_word, other_word, f"/history{turned}")
        )
        list_html = (
            ui.assistant_head(
                "/history",
                "Assistant: History" if not deck_id else "Deck history",
                PAGE_SUB_TEXT,
            )
            + back
            + _history_widgets(sub, deck_id, copies, now=now)
            + trend
            + head
            + chips
            + toolbar_html(query, current, gone=gone)
            + listing
            + (archidekt_log.history_link_html(deck_id) if deck_id and unfiltered else "")
            + copies_panel
        )
        opened = next((e for e in shown if e["key"] == query["open"]), None) if query["open"] else None
        extra = opener_html = ""
        if opened and opened["kind"] == "snapshot":
            oid = opened["key"][2:]
            held = state.db.snapshot_held(oid, sub) or "" if opened["kind"] == "snapshot" else ""
            back = "/history" + query_string(query, open="")
            opener, box = delete_box_html(
                opened["kind"],
                f"/history/{opened['kind']}s/{oid}/delete",
                csrf_in + f"<input type='hidden' name='back' value='{_esc(back)}'>",
                box_id="hy-del",
                held=held,
                open=request.query_params.get("box") == "delete",
                close_href="/history" + query_string(query, open=opened["key"]),
            )
            extra, opener_html = box, opener
        deleted = DELETED_NOTICES.get(request.query_params.get("deleted") or "", "")
        if deleted:
            list_html = f"<p class='notice ok' role='status'>{_esc(deleted)}</p>" + list_html
        acts = [opener_html] if opener_html else []
        panel = details_panel(opened, query, extra_html=extra, extra_actions=acts) if opened else ""
        body = ui.split(list_html, panel)
        return page(
            "Assistant: History" if not deck_id else "Deck history",
            body,
            sub=sub,
            sid=sid,
            current="/history",
            extra_css=HISTORY_CSS,
            heading=False,
            main_class="ui-wide",
        )

    def _taken_ts(text: Any) -> int | None:
        return _taken_text(str(text or "")) if text else None

    def _history_widgets(
        sub: str, deck_id: str | None, copies: list[dict[str, Any]] | None, *, now: float
    ) -> str:
        st = state.db.snapshot_stats(sub, deck_id)
        newest = f"newest {ui.when_text(st['newest'], now=now)}" if st["newest"] else ""
        decks_unit = f"on {st['decks']} deck{'' if st['decks'] == 1 else 's'}"
        if st["binder"] and st["decks"]:
            unit = f"{decks_unit} and your binder"
        elif st["binder"]:
            unit = "of your binder" if st["count"] == st["binder"] else decks_unit
        else:
            unit = decks_unit
        if st["decks"]:
            restore = [ui.button_link("Restore a deck…", "/history?type=snapshots&group=deck")]
        elif st["binder"]:
            restore = [ui.button_link("Restore my binder…", "/history?type=snapshots")]
        else:
            restore = []
        w1 = ui.widget(
            "Snapshots kept",
            "bookmark",
            st["count"],
            unit=unit,
            detail_html=ui.facts([f"Up to {state.db.snapshots_keep()} per deck", newest]),
            actions=restore,
        )
        last = decks.list_proposals(
            sub, deck_id=deck_id, kinds=["restore"], states=["applied"], limit=1, by_applied=True
        )
        if last:
            r = last[0]
            full = state.db.get_proposal(r["id"], sub) or {}
            head = (full.get("rows") or [{}])[0]
            taken = _taken_ts(head.get("taken")) if head.get("kind") == "restore" else None
            at = int(r.get("applied_at") or r["created_at"])
            back_to = f", back to {ui.when_text(taken, now=now)}" if taken else ""
            w2 = ui.widget(
                "Last restore",
                "undo",
                ui.when_text(at, now=now),
                detail=f"{r.get('deck_name') or r['deck_id']}{back_to}",
                actions=[ui.button_link("Open it", f"/proposals/{r['id']}")],
            )
        else:
            w2 = ui.widget("Last restore", "undo", "None yet", detail="Nothing restored from a snapshot.")
        month = localday.month_start(now)
        n_month = state.db.history_counts(sub, deck_id=deck_id, since=month)["tests"]
        latest = reports.list(sub, deck_id, limit=1)
        w3 = ui.widget(
            "Tests",
            "report",
            n_month,
            unit="this month",
            detail=(
                f"Latest: {latest[0].get('deck_name') or 'an unnamed deck'}, "
                f"{ui.when_text(latest[0].get('taken_at'), now=now)}"
                if latest
                else "No test yet."
            ),
            actions=[ui.button_link("All reports", "/reports")],
        )
        n_copies = len(copies or [])
        w4 = ui.widget(
            "Backup copies",
            "clone",
            n_copies,
            unit="on Archidekt",
            detail=f"In the folder “{decks.backup_folder}”",
            actions=[
                ui.button_link("See them", "/history" + query_string({"deck_id": deck_id or ""}) + "#backups")
            ]
            if n_copies
            else [],
        )
        return ui.widgets([w1, w2, w3, w4])

    @server.custom_route("/history/restore", methods=["POST"], include_in_schema=False)
    async def restore(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                "History",
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        current_client.set(BROWSER_CLIENT_ID)
        snapshot_id = str(data.get("snapshot_id", ""))
        try:
            p = await decks.propose_restore(sub, snapshot_id)
        except DeckError as exc:
            details = "/history" + query_string({"open": f"s-{snapshot_id}"}) if snapshot_id else ""
            buttons = (
                f"<a class='btn btn-primary' href='{_esc(details)}'>Back to the snapshot</a>"
                if details
                else ""
            ) + "<a class='btn' href='/history'>Back to History</a>"
            return page(
                "Restore not started",
                f"<div class='card'><p class='notice error'>{_esc(exc)}</p>"
                f"<div class='actions'>{buttons}</div></div>",
                sub=sub,
                sid=sid,
                status=400,
            )
        return RedirectResponse(f"/proposals/{p['proposal_id']}", status_code=303)

    @server.custom_route("/history/snapshots/{snap_id}/new-deck", methods=["POST"], include_in_schema=False)
    async def snapshot_new_deck(request: Request) -> Response:
        snap_id = request.path_params["snap_id"]
        details = "/history" + query_string({"open": f"s-{snap_id}"})
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, details)
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        current_client.set(BROWSER_CLIENT_ID)
        try:
            p = await decks.propose_deck_from_snapshot(sub, snap_id)
        except DeckError as exc:
            if (plan := busy_plan(exc)) is not None:
                busy = page("History", busy_body(plan, details), sub=sub, sid=sid, status=plan.status)
                busy.headers.update(busy_headers(plan))
                return busy
            buttons = (
                f"<a class='btn btn-primary' href='{_esc(details)}'>Back to the snapshot</a>"
                "<a class='btn' href='/history'>Back to History</a>"
            )
            return page(
                "New deck not proposed",
                f"<div class='card'><p class='notice error'>{_esc(exc)}</p>"
                f"<p>Nothing was changed on Archidekt.</p><div class='actions'>{buttons}</div></div>",
                sub=sub,
                sid=sid,
                status=400,
            )
        return RedirectResponse(f"/proposals/{p['proposal_id']}", status_code=303)

    def _after_delete(back: Any) -> str:
        parts = urlsplit(str(back or ""))
        if parts.scheme or parts.netloc or parts.path not in ("/reports", "/history"):
            return "/history?deleted=report"
        keep = [(k, v) for k, v in parse_qsl(parts.query) if k not in ("deleted", "box", "open")]
        return parts.path + "?" + urlencode([*keep, ("deleted", "report")])

    def _expired(sub: str, sid: str | None) -> Response:
        return page(
            "History",
            "<p class='notice error'>This form expired. Reload and try again.</p>",
            sub=sub,
            sid=sid,
            status=403,
        )

    @server.custom_route("/history/reports/{rid}/delete", methods=["POST"], include_in_schema=False)
    async def report_delete(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        current_client.set(BROWSER_CLIENT_ID)
        try:
            reports.delete(sub, request.path_params["rid"])
        except DeckError:
            return _not_found(sub, sid)
        return RedirectResponse(_after_delete(data.get("back")), status_code=303)

    @server.custom_route("/history/snapshots/{snap}/delete", methods=["POST"], include_in_schema=False)
    async def snapshot_delete(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        snap = request.path_params["snap"]
        found = state.db.get_snapshot(snap, sub)
        if found is None:
            return page(
                "Snapshot not found",
                "<div class='card'><p>This snapshot isn't in your history. It may have been deleted.</p>"
                "<div class='actions'><a class='btn btn-primary' href='/history'>Back to History</a></div>"
                "</div>",
                sub=sub,
                sid=sid,
                status=404,
            )
        held = state.db.snapshot_held(snap, sub)
        if held or not state.db.delete_snapshot(snap, sub):
            return page(
                "History",
                f"<p class='notice error'>{_esc(held or SNAPSHOT_HELD_RESTORE)}</p>"
                "<p><a class='btn btn-plain' href='/history'>Back to History</a></p>",
                sub=sub,
                sid=sid,
                status=409,
            )
        state.db.audit(
            "snapshot_deleted", sub=sub, detail={"snapshot_id": snap, "deck_id": found.get("deck_id")}
        )
        return RedirectResponse("/history?deleted=snapshot", status_code=303)

    def _report_or_404(sub: str, rid: str) -> dict[str, Any] | None:
        try:
            return reports.get(sub, rid)
        except DeckError:
            return None

    def _not_found(sub: str, sid: str | None) -> Response:
        return page(
            REPORT_NOT_FOUND_TITLE,
            "<div class='card'>"
            f"<p>{REPORT_NOT_FOUND_TEXT}</p>"
            "<div class='actions'><a class='btn btn-primary' href='/history'>Back to History</a></div></div>",
            sub=sub,
            sid=sid,
            status=404,
        )

    def _card_types(names: list[Any]) -> dict[str, str]:
        scan = getattr(state, "scan", None)
        client = getattr(scan, "scryfall", None)
        cache = getattr(client, "cards", None)
        if cache is None or not hasattr(cache, "get"):
            return {}
        out: dict[str, str] = {}
        for raw in names:
            name = str(raw or "").strip()
            if not name:
                continue
            for key in (f"named:e::{name.lower()}", f"named:f::{name.lower()}"):
                hit = cache.get(key)
                if isinstance(hit, dict) and hit.get("type_line"):
                    out[name] = str(hit["type_line"])
                    break
        return out

    @server.custom_route("/history/reports/{rid}", methods=["GET"], include_in_schema=False)
    async def report_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        rid = request.path_params["rid"]
        r = _report_or_404(sub, rid)
        if r is None:
            return _not_found(sub, sid)
        safe = _esc(rid)
        md = report_markdown(r, report_url=_report_url(r))
        actions = (
            f"<details class='dd'><summary class='btn' aria-haspopup='menu'>{icon('more')} More</summary>"
            f"<div class='menu'><a href='/history/reports/{safe}/export.md' download>{icon('download')} "
            f"Download Markdown</a><a href='/history/reports/{safe}/export.html' download>{icon('download')} "
            "Download HTML page</a><button type='button' data-copy-from='rep-md' "
            f"data-copy-said='Report copied as Markdown.'>{icon('copy')} Copy as Markdown</button>"
        )
        csrf_in = f"<input type='hidden' name='csrf' value='{_esc(_csrf(s, sid) or '')}'>"
        came = urlsplit(request.headers.get("referer") or "")
        back = came.path + (f"?{came.query}" if came.query else "")
        if came.path not in ("/reports", "/history"):
            back = (
                f"/history?deck_id={quote(str(r['deck_id']))}"
                if is_digits(str(r.get("deck_id") or ""))
                else "/history"
            )
        opener, delete_box = delete_box_html(
            "report",
            f"/history/reports/{safe}/delete",
            csrf_in + f"<input type='hidden' name='back' value='{_esc(back)}'>",
            box_id="rep-del",
            open=request.query_params.get("box") == "delete",
            close_href=f"/history/reports/{safe}",
            in_menu=True,
        )
        actions += (
            f"<div class='sep'></div>{opener}</div></details><textarea id='rep-md' class='sr-only' readonly "
            f"aria-label='The report as Markdown'>{_esc(md)}</textarea>"
        )
        from .report_view import MODEL_NOTICES, front_face, kept_models

        used = [u["name"] for u in kept_models(r)]
        mine = frozenset(
            front_face(str(k.get("name") or "")).casefold()
            for k in reports.models.for_cards(sub, used).values()
        )
        notice = (
            MODEL_NOTICES.get(request.query_params.get("models") or "", "")
            if reports.models.available
            else ""
        )
        kind = "notice error" if request.query_params.get("models") == "error" else "notice"
        refused = _more_notices().get(request.query_params.get("more") or "", "")
        if refused:
            notice, kind = _esc(refused), "notice warn"
        from .report_page import REPORT_PAGE_CSS, report_page_html, stop_box_html

        if request.query_params.get("stopped") == "1" and not notice:
            notice, kind = "You stopped this test.", "notice"
        stop_box = (
            stop_box_html(r, _csrf(s, sid) or "", open=request.query_params.get("box") == "stop")
            if isinstance(r.get("progress"), dict)
            else ""
        )

        my_models = "1" if reports.models.available else ""
        left_out: list[Any] = []
        for block in (r.get("forge"), r.get("forge_solo")):
            if isinstance(block, dict) and isinstance(block.get("not_played"), list):
                left_out += block["not_played"]
        from .report_page import since_last_html
        from .reports_page import asked_by

        client = r.get("created_by_client")
        who = asked_by(r, state.db.client_names({client}) if client else {})
        by_html = ui.app_chip(who, client_id=str(client)) if who else ""
        tested = reports.tested(sub, rid)
        changes = await _changes_html(sub, r, tested, wait=0.0, csrf=_csrf(s, sid) or "")
        prev = reports.previous(sub, rid)
        pair = reports.pair_of(sub, rid)
        body = report_page_html(
            r,
            stats_html=stats_strip(r.get("stats")),
            actions_html=actions,
            notice_html=f"<p class='{kind}'>{notice}</p>" if notice else "",
            reused=request.query_params.get("reused") == "1",
            removable=mine,
            csrf=_csrf(s, sid) or "",
            card_types=_card_types(left_out) if left_out else {},
            my_models=my_models,
            models_now=frozenset(front_face(m["name"]).casefold() for m in reports.models.mine(sub))
            if my_models
            else frozenset(),
            boxes_html=delete_box + stop_box,
            by_html=by_html,
            changes_html=changes,
            since_html=since_last_html(r, prev, tested=tested),
            tested=tested,
            pair_href=f"/history/reports/{safe}/head-to-head" if pair else "",
        )
        return page(
            f"Report: {r['deck_name']}",
            body,
            sub=sub,
            sid=sid,
            heading=False,
            current="/reports",
            viewer_only=True,
            extra_scripts=("export.js", "forge-live.js", "report.js"),
            extra_css=REPORT_CSS + REPORT_PAGE_CSS + card_models_view.CSS,
            main_class="ui-wide",
        )

    async def _changes_html(
        sub: str, r: dict[str, Any], tested: list[dict[str, Any]] | None, *, wait: float, csrf: str
    ) -> str:
        from .report_page import changes_placeholder_html, deck_changes_html
        from .reports import list_diff, tested_rows

        deck_id = str(r.get("deck_id") or "")
        if not is_digits(deck_id):
            return ""
        deck = decks.kept_page_deck(sub, deck_id)
        if deck is None:
            task = _deck_reads.get((sub, deck_id))
            if task is None or (task.done() and (task.cancelled() or task.exception() is not None)):
                task = asyncio.ensure_future(decks.read_page_deck(sub, deck_id))
                _deck_reads[(sub, deck_id)] = task
                task.add_done_callback(lambda t, key=(sub, deck_id): _deck_read_ended(key, t))
            if not task.done() and wait <= 0:
                return changes_placeholder_html(r.get("report_id"))
            try:
                deck = await asyncio.wait_for(asyncio.shield(task), wait)
            except TimeoutError:
                return changes_placeholder_html(r.get("report_id"))
            except DeckError:
                return ""
        diff = list_diff(tested, tested_rows(deck)) if tested is not None else None
        link = state.db.get_link(sub)
        own = bool(link) and owns_deck(deck, link) is True
        return deck_changes_html(r, tested, deck, csrf=csrf if own else "", diff=diff)

    _deck_reads: dict[tuple[str, str], asyncio.Future[Any]] = {}

    def _deck_read_ended(key: tuple[str, str], task: asyncio.Future[Any]) -> None:
        _deck_reads.pop(key, None)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None and not isinstance(exc, DeckError):
            logger.warning("report page: deck %s not read (%s)", key[1], exc.__class__.__name__)

    @server.custom_route("/history/reports/{rid}/changes", methods=["GET"], include_in_schema=False)
    async def report_changes(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return Response(status_code=401)
        rid = request.path_params["rid"]
        r = _report_or_404(sub, rid)
        if r is None:
            return Response(status_code=404)
        body = await _changes_html(
            sub, r, reports.tested(sub, rid), wait=DECKS_JSON_TIMEOUT, csrf=_csrf(s, sid) or ""
        )
        return Response(
            body if "data-changes-url" not in body else "",
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @server.custom_route("/history/reports/{rid}/restore", methods=["POST"], include_in_schema=False)
    async def report_restore(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        rid = request.path_params["rid"]
        if not sub:
            return login_redirect_here(request, f"/history/reports/{rid}")
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        current_client.set(BROWSER_CLIENT_ID)
        r = _report_or_404(sub, rid)
        if r is None:
            return _not_found(sub, sid)
        from .reports import restore_changes

        back = f"<a class='btn btn-primary' href='/history/reports/{_esc(rid)}'>Back to the report</a>"
        try:
            tested = reports.tested(sub, rid)
            deck_id = str(r.get("deck_id") or "")
            if tested is None or not is_digits(deck_id):
                raise DeckError("invalid", RESTORE_NO_LIST)
            deck = await decks.get_own_deck(sub, deck_id)
            p = await decks.propose(sub, deck_id, restore_changes(tested, deck))
        except DeckError as exc:
            if (plan := busy_plan(exc)) is not None:
                busy = page(
                    "Report",
                    busy_body(plan, f"/history/reports/{rid}"),
                    sub=sub,
                    sid=sid,
                    status=plan.status,
                )
                busy.headers.update(busy_headers(plan))
                return busy
            return page(
                "Nothing to put back" if exc.kind == "invalid" else "Restore not started",
                f"<div class='card'><p class='notice error'>{_esc(exc)}</p>"
                f"<p>Nothing was changed on Archidekt.</p><div class='actions'>{back}</div></div>",
                sub=sub,
                sid=sid,
                status=409 if exc.kind == "invalid" else 400,
            )
        return RedirectResponse(f"/proposals/{p['proposal_id']}", status_code=303)

    @server.custom_route("/history/reports/{rid}/head-to-head", methods=["GET"], include_in_schema=False)
    async def report_pair(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        rid = request.path_params["rid"]
        if not sub:
            return login_redirect_here(request, f"/history/reports/{rid}/head-to-head")
        pair = reports.pair_of(sub, rid)
        sides = [_report_or_404(sub, x) for x in pair] if pair else []
        if not pair or any(x is None for x in sides):
            return _not_found(sub, sid)
        from .report_page import HEAD_TO_HEAD_CSS, head_to_head_html

        return page(
            "Head to head",
            head_to_head_html(sides[0], sides[1], csrf=_csrf(s, sid) or ""),
            sub=sub,
            sid=sid,
            heading=False,
            current="/reports",
            extra_scripts=("forge-live.js",),
            extra_css=REPORT_CSS + HEAD_TO_HEAD_CSS,
            main_class="ui-wide",
        )

    tests = Forms()

    async def _start_test(
        request: Request, job: Any, *, title: str, back: tuple[str, str]
    ) -> Response | tuple[str, str]:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, back[0])
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        out, _before = await tests.once(
            sub,
            {**data, "path": request.url.path},
            lambda: _started(sub, sid, data, job, title=title, back=back),
            lambda r: r.status_code == 303,
        )
        if out is None:
            return page(title, started_again_html(*back), sub=sub, sid=sid, status=409)
        return out

    async def _started(
        sub: str, sid: str | None, data: dict[str, str], job: Any, *, title: str, back: tuple[str, str]
    ) -> Response:
        current_client.set(BROWSER_CLIENT_ID)
        try:
            report = await reports.start(sub, job=lambda mark: job(sub, data, mark))
        except DeckError as exc:
            if (plan := busy_plan(exc)) is not None:
                busy = page(title, busy_body(plan, back[0]), sub=sub, sid=sid, status=plan.status)
                busy.headers.update(busy_headers(plan))
                return busy
            return page(
                title,
                f"<div class='card'><p class='notice error'>{_esc(exc)}</p>"
                f"<div class='actions'><a class='btn btn-primary' href='{_esc(back[0])}'>{_esc(back[1])}</a>"
                "</div></div>",
                sub=sub,
                sid=sid,
                status=409 if exc.kind == "invalid" else 400,
            )
        reused = "?reused=1" if report.get("reused") else ""
        return RedirectResponse(f"/history/reports/{_esc(report['report_id'])}{reused}", status_code=303)

    @server.custom_route("/proposals/{pid}/test", methods=["POST"], include_in_schema=False)
    async def proposal_test(request: Request) -> Response:
        pid = request.path_params["pid"]

        def job(sub: str, _data: dict[str, str], mark: Any) -> Any:
            return reports.run_proposal(sub, pid, on_stored=mark)

        back = (f"/proposals/{pid}", "Back to it")
        out = await _start_test(request, job, title=TEST_NOT_STARTED, back=back)
        return out

    @server.custom_route("/reports/test", methods=["POST"], include_in_schema=False)
    async def list_test(request: Request) -> Response:

        def job(sub: str, data: dict[str, str], mark: Any) -> Any:
            text = str(data.get("decklist") or "").strip()
            if not text:
                raise DeckError("invalid", NO_LIST_PASTED)
            return reports.run_text(sub, text, on_stored=mark)

        out = await _start_test(request, job, title=TEST_NOT_STARTED, back=("/reports", "Back to Reports"))
        return out

    @server.custom_route("/history/snapshots/{snap_id}/test", methods=["POST"], include_in_schema=False)
    async def snapshot_test(request: Request) -> Response:
        snap_id = request.path_params["snap_id"]
        back = "/history" + query_string({"open": f"s-{snap_id}"})

        def job(sub: str, _data: dict[str, str], mark: Any) -> Any:
            from .archidekt import parse_deck

            snap = state.db.get_snapshot(snap_id, sub)
            if not snap:
                raise DeckError("not_found", SNAPSHOT_GONE)
            decks.snapshot(sub, snap_id)
            deck = parse_deck(snap["deck"])
            return reports.run(sub, snap_id, deck=deck, snapshot_id=snap_id, on_stored=mark)

        out = await _start_test(request, job, title=TEST_NOT_STARTED, back=(back, "Back to the snapshot"))
        return out

    @server.custom_route("/decks/{deck_id}/compare/ab", methods=["POST"], include_in_schema=False)
    async def compare_ab(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]

        async def run(sub: str, other: str, mark: Any, with_forge: bool) -> dict[str, Any]:
            import dataclasses

            from . import deck_stats
            from .archidekt import parse_deck
            from .decks import deck_to_text
            from .reports import SOURCE_COMPARE, sim_mode

            if reports.mf is None:
                raise DeckError("invalid", AB_UNAVAILABLE)
            if not other:
                raise DeckError("invalid", AB_PICK_ONE)
            deck_a = await decks.get_any_deck(sub, deck_id)
            if other.startswith("snap_"):
                snap = state.db.get_snapshot(other[5:], sub)
                if not snap:
                    raise DeckError("not_found", SNAPSHOT_GONE)
                deck_b = parse_deck(snap["deck"])
                b_name = f"{deck_b.name or 'Snapshot'} (snapshot, {time_text(snap.get('taken_at'))})"
            else:
                deck_b = await decks.get_any_deck(sub, other)
                b_name = str(deck_b.name or f"Deck {deck_b.id}")
            a_name = str(deck_a.name or f"Deck {deck_a.id}")
            stats = deck_stats.compute(deck_a)
            source = {
                "kind": "compare",
                "label": SOURCE_COMPARE,
                "a": a_name,
                "b": b_name,
                **({"b_deck_id": str(deck_b.id)} if not other.startswith("snap_") and deck_b.id else {}),
            }
            modes = (sim_mode(stats), sim_mode(deck_stats.compute(deck_b)))
            if with_forge and reports.forge is not None and modes == ("commander", "commander"):
                snap_b = ("snapshot", other[5:]) if other.startswith("snap_") else ("deck", other)
                ids, full = await reports.start_forge_pair(sub, (deck_a, ("deck", deck_id)), (deck_b, snap_b))
                if ids is None:
                    raise DeckError("invalid", f"{full} {AB_FORGE_FULL}")
                source["forge_pair"] = ids
            return await reports.run_source(
                sub,
                dataclasses.replace(deck_a, name=f"{a_name} vs {b_name}"),
                source=source,
                stats=stats,
                simulate=False,
                forge=False,
                on_stored=mark,
                ab_with=(deck_to_text(deck_a), deck_to_text(deck_b), modes),
            )

        def job(sub: str, data: dict[str, str], mark: Any) -> Any:
            return run(sub, str(data.get("with") or "").strip(), mark, data.get("forge") == "1")

        out = await _start_test(
            request, job, title=TEST_NOT_STARTED, back=(f"/decks/{deck_id}/compare", "Back to Compare")
        )
        return out

    @server.custom_route(card_models_view.PAGE, methods=["GET"], include_in_schema=False)
    async def my_models_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, card_models_view.PAGE)
        if not reports.models.available:
            return Response(status_code=404)
        qp = request.query_params
        mine = reports.models.mine(sub)
        remove = str(qp.get("remove") or "")[:286]
        if remove and remove.casefold() not in {m["name"].casefold() for m in mine}:
            remove = ""
        full = reports.models.for_cards(sub, [m["name"] for m in mine])
        models = [
            {
                **m,
                **{k: v for k, v in (full.get(m["card_key"]) or {}).items() if k in ("model", "sim_version")},
            }
            for m in mine
        ]
        from .report_view import MODEL_NOTICES

        notice = MODEL_NOTICES.get(qp.get("models") or "", "")
        kind = "error" if qp.get("models") == "error" else "ok"
        body = card_models_view.page_html(
            models,
            csrf=_csrf(s, sid) or "",
            remove=remove,
            notice_html=ui.notice(notice, kind, role="status") if notice else "",
        )
        return page(
            card_models_view.TITLE,
            body,
            sub=sub,
            sid=sid,
            heading=False,
            current=card_models_view.PAGE,
            viewer_only=True,
            main_class="ui-narrow",
            extra_scripts=("export.js", "cardmodels.js"),
            extra_css=card_models_view.CSS,
        )

    @server.custom_route(card_models_view.REMOVE_ACTION, methods=["POST"], include_in_schema=False)
    async def my_model_remove(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, card_models_view.PAGE)
        if not reports.models.available:
            return Response(status_code=404)
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                card_models_view.TITLE,
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        back = card_models_view.safe_back(data.get("back"))
        outcome = _remove_model(sub, str(data.get("card") or ""))
        sep = "&" if "?" in back else "?"
        return RedirectResponse(f"{back}{sep}models={outcome}", status_code=303)

    def _remove_model(sub: str, card: str) -> str:
        from .card_models import StoreError

        try:
            return "removed" if reports.models.remove(sub, card) else "gone"
        except StoreError:
            return "error"

    @server.custom_route("/history/reports/{rid}/models/remove", methods=["POST"], include_in_schema=False)
    async def report_model_remove(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        rid = request.path_params["rid"]
        if not sub:
            return login_redirect_here(request, "/history")
        if not reports.models.available:
            return Response(status_code=404)
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                "Report",
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        if _report_or_404(sub, rid) is None:
            return _not_found(sub, sid)
        outcome = _remove_model(sub, str(data.get("card") or ""))
        return RedirectResponse(f"/history/reports/{_esc(rid)}?models={outcome}", status_code=303)

    def _more_notices() -> dict[str, str]:
        from .reports import MORE_REFUSALS

        return MORE_REFUSALS

    @server.custom_route("/history/reports/{rid}/forge/more", methods=["POST"], include_in_schema=False)
    async def report_more_games(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        rid = request.path_params["rid"]
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                "Report",
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        current_client.set(BROWSER_CLIENT_ID)
        try:
            await reports.play_more(sub, rid)
        except DeckError as exc:
            if exc.kind == "not_found":
                return _not_found(sub, sid)
            code = next((k for k, v in _more_notices().items() if v == str(exc)), "")
            if not code:
                raise
            return RedirectResponse(f"/history/reports/{_esc(rid)}?more={code}", status_code=303)
        return RedirectResponse(f"/history/reports/{_esc(rid)}", status_code=303)

    @server.custom_route("/history/running", methods=["GET"], include_in_schema=False)
    async def running_marks(request: Request) -> Response:
        from starlette.responses import JSONResponse

        from .home import ended_row, running_row
        from .running_view import deck_done_html, deck_notice_html

        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401)
        qp = request.query_params
        deck_id = str(qp.get("deck_id") or "").strip()
        home = qp.get("shape") != "deck"
        running = reports.running(sub, None if home else deck_id or None)
        if running:
            html_out = running_row(running) if home else deck_notice_html(running, deck_id)
        else:
            ended = []
            for rid in str(qp.get("ids") or "").split()[:20]:
                try:
                    r = reports.get(sub, rid)
                except DeckError:
                    continue
                ended.append({k: r.get(k) for k in ("report_id", "deck_name", "status")})
            html_out = ended_row(ended) if home else deck_done_html(ended)
        resp = JSONResponse({"ok": True, "live": bool(running), "count": len(running), "html": html_out})
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @server.custom_route("/history/reports/{rid}/forge/stop", methods=["POST"], include_in_schema=False)
    async def report_stop(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        rid = request.path_params["rid"]
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return _expired(sub, sid)
        current_client.set(BROWSER_CLIENT_ID)
        try:
            reports.stop(sub, rid)
        except DeckError as exc:
            if exc.kind == "not_found":
                return _not_found(sub, sid)
            raise
        return RedirectResponse(f"/history/reports/{_esc(rid)}?stopped=1", status_code=303)

    def _report_file(r: dict[str, Any], ext: str, body: str, media_type: str) -> Response:
        name = _filename(r.get("deck_name") or r["deck_id"])
        day = time_text(r.get("taken_at"))[:10]
        return Response(
            body,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{name}-report-{day}{ext}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def _report_url(r: dict[str, Any]) -> str:
        return f"{state.settings.public_url}/history/reports/{quote(str(r.get('report_id') or ''), safe='')}"

    @server.custom_route("/history/reports/{rid}/export.md", methods=["GET"], include_in_schema=False)
    async def report_export_md(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        r = _report_or_404(sub, request.path_params["rid"])
        if r is None:
            return _not_found(sub, _sid)
        md = report_markdown(r, report_url=_report_url(r))
        return _report_file(r, ".md", md, "text/markdown; charset=utf-8")

    @server.custom_route("/history/reports/{rid}/export.html", methods=["GET"], include_in_schema=False)
    async def report_export_html_file(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        r = _report_or_404(sub, request.path_params["rid"])
        if r is None:
            return _not_found(sub, _sid)
        html_doc = report_export_html(
            r, stats_html=stats_strip(r.get("stats")), theme_css=VIZ_CSS, report_url=_report_url(r)
        )
        resp = _report_file(r, ".html", html_doc, "text/html; charset=utf-8")
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        )
        return resp

    @server.custom_route("/activity", methods=["GET"], include_in_schema=False)
    async def activity(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/activity")
        body = activity_view.member_body(state, sub, request.query_params)
        return page(
            "My activity",
            body,
            sub=sub,
            sid=sid,
            heading=False,
            main_class="ui-wide",
            extra_css=activity_view.MEMBER_CSS,
        )
