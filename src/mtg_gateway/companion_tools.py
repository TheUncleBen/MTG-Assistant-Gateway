from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import card_models_view, deck_stats, prefs, ui
from .archidekt import DEFAULT_LABEL_COLOUR, Deck, label_text, mana_value_text, parse_deck, whole_label
from .archidekt_csv import written_names
from .busy import _headers, busy_body, busy_json_response, busy_plan, busy_text_response
from .companion import (
    DECK_CSP,
    DECK_ERR_MESSAGES,
    DECKS_JSON_TIMEOUT,
    TEXT_PLAIN,
    _filename,
)
from .decklist import DecklistError, marked_category, parse_decklist
from .deckpage import (
    COMPARE_CSS,
    GOLDFISH_CSS,
    GOLDFISH_GUIDE_PREF,
    compare_page_html,
    deck_check_html,
    deck_title,
    goldfish_page_html,
    precon_by_label,
)
from .decks import DeckError, category_settings, current_client, is_busy
from .digits import is_digits
from .history_view import DELETED_NOTICES
from .pages import (
    BROWSER_CLIENT_ID,
    _csrf,
    browser_session,
    csrf_header_ok,
    login_redirect_here,
    read_limited,
)
from .reports import NO_FORGE_TO_SHARE, PAIR_NO_FORGE
from .reports_page import CHIPS as REPORTS_CHIPS
from .reports_page import PAGE as REPORTS_PAGE
from .reports_page import REPORTS_PAGE_CSS, reports_page_html, started_again_html
from .reports_page import Query as ReportsQuery
from .reports_page import in_chip as reports_in_chip
from .reports_page import matches as reports_matches
from .saves import Forms
from .theme import (
    esc as _esc,
)
from .theme import (
    time_text,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .reports import ReportService

COMPARE_NO_COMMANDER = (
    "Forge plays only decks with a commander, and the deck you are comparing from has none now, so no "
    "report was made."
)


def _checking(deck: Deck, how: dict[str, Any]) -> str:
    return deck_check_html(deck.id, how.get("read_at"), reload=False) if how.get("checking") else ""


def add_deck_tool_routes(
    server: MCPServer, state: AppState, reports: ReportService, h: SimpleNamespace
) -> None:
    check_csrf = h.check_csrf
    decks = h.decks
    form = h.form
    page = h.page
    s = h.s

    @server.custom_route("/decks/{deck_id}/edit", methods=["GET"], include_in_schema=False)
    async def edit_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        keep = {
            k: (request.query_params.get(k) or "").strip()[:200]
            for k in ("add", "scan_session")
            if (request.query_params.get(k) or "").strip()
        }
        target = f"/decks/{quote(str(deck_id), safe='')}" + (f"?{urlencode(keep)}" if keep else "")
        return RedirectResponse(target, status_code=303)

    @server.custom_route("/decks/{deck_id}/export", methods=["GET"], include_in_schema=False)
    async def export_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/export")
        return await h.deck_page_response(request, sub, sid, deck_id, box="export")

    @server.custom_route("/decks/{deck_id}/export.archidekt.txt", methods=["GET"], include_in_schema=False)
    async def export_archidekt_txt(request: Request) -> Response:
        from .decks import deck_to_archidekt_text

        return await _download(
            request, ".archidekt.txt", lambda deck: deck_to_archidekt_text(deck) + "\n", TEXT_PLAIN
        )

    @server.custom_route("/decks/{deck_id}/export.txt", methods=["GET"], include_in_schema=False)
    async def export_txt(request: Request) -> Response:
        from .export_formats import to_plain

        return await _download(request, ".txt", to_plain, TEXT_PLAIN)

    async def _download(request: Request, ext: str, make: Any, media_type: str) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        if not prefs.from_this_site(request):
            return Response(
                "Open this from the gateway's own pages.", 403, headers={"Cache-Control": "no-store"}
            )
        try:
            deck = await decks.get_any_deck(sub, request.path_params["deck_id"])
        except DeckError as exc:
            return busy_text_response(exc) or Response(str(exc), 404)
        name = _filename(deck.name or deck.id)
        body = make(deck)
        return Response(
            body,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{name}{ext}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @server.custom_route("/decks/{deck_id}/export.arena.txt", methods=["GET"], include_in_schema=False)
    async def export_arena(request: Request) -> Response:
        from .export_formats import to_arena

        return await _download(request, ".arena.txt", to_arena, TEXT_PLAIN)

    @server.custom_route("/decks/{deck_id}/edhplay.json", methods=["GET"], include_in_schema=False)
    async def export_edhplay(request: Request) -> Response:
        from .export_formats import to_edhplay

        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=headers)
        if not prefs.from_this_site(request):
            return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers=headers)
        try:
            deck = await decks.page_deck(sub, request.path_params["deck_id"])
        except DeckError as exc:
            return busy_json_response(exc) or JSONResponse(
                {"ok": False, "error": exc.kind, "message": str(exc)},
                404 if exc.kind == "not_found" else 400,
                headers=headers,
            )
        edh = to_edhplay(deck)
        return JSONResponse(
            {
                "ok": True,
                "list": edh.text,
                "left_out": ", ".join(name if n == 1 else f"{n} {name}" for n, name in edh.left_out),
                "left_count": sum(n for n, _name in edh.left_out),
                "companion": edh.companion,
                "no_commander": not edh.commanders,
            },
            headers=headers,
        )

    @server.custom_route("/decks/{deck_id}/export.dek", methods=["GET"], include_in_schema=False)
    async def export_dek(request: Request) -> Response:
        from .export_formats import to_mtgo_dek

        return await _download(request, ".dek", to_mtgo_dek, "application/xml; charset=utf-8")

    @server.custom_route("/decks/{deck_id}/export.pdf", methods=["GET"], include_in_schema=False)
    async def export_pdf(request: Request) -> Response:
        from .export_formats import to_pdf

        return await _download(request, ".pdf", to_pdf, "application/pdf")

    @server.custom_route("/decks/{deck_id}/export.json", methods=["GET"], include_in_schema=False)
    async def export_json(request: Request) -> Response:
        from .views import deck_out

        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        if not prefs.from_this_site(request):
            return Response(
                "Open this from the gateway's own pages.", 403, headers={"Cache-Control": "no-store"}
            )
        try:
            deck = await decks.get_any_deck(sub, request.path_params["deck_id"])
        except DeckError as exc:
            return busy_json_response(exc) or JSONResponse(
                {"ok": False, "error": exc.kind, "message": str(exc)}, 404
            )
        name = _filename(deck.name or deck.id)
        return JSONResponse(
            {**deck_out(deck), "category_settings": category_settings(deck)},
            headers={
                "Content-Disposition": f'attachment; filename="{name}.json"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @server.custom_route("/decks/{deck_id}/export.csv", methods=["GET"], include_in_schema=False)
    async def export_csv(request: Request) -> Response:
        import csv
        import io

        def make(deck: Deck) -> str:
            def cell(value: Any) -> str:
                s = str(value)
                return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s

            buf = io.StringIO()
            w = csv.writer(buf, lineterminator="\r\n")
            w.writerow(
                [
                    "Quantity",
                    "Name",
                    "Finish",
                    "Edition Code",
                    "Collector Number",
                    "Category",
                    "Secondary Categories",
                    "Label",
                    "Mana Value",
                    "Mana Cost",
                    "Types",
                    "Rarity",
                    "Price",
                    "Scryfall ID",
                    "Label Color",
                    "Custom Mana Value",
                    "Companion",
                    "Back Face",
                    "Category Settings",
                ]
            )
            marks = {s["name"]: marked_category(s["name"], s) for s in category_settings(deck)}
            for c in deck.cards:
                w.writerow(
                    [
                        c.quantity,
                        cell(c.name),
                        c.modifier or "Normal",
                        c.set_code,
                        c.collector_number,
                        cell(c.categories[0]) if c.categories else "",
                        cell(written_names([cell(x) for x in c.categories[1:]])),
                        cell(whole_label(c.label)[0]),
                        "" if c.cmc is None else (int(c.cmc) if float(c.cmc).is_integer() else c.cmc),
                        cell(c.mana_cost),
                        cell(" ".join(c.supertypes + c.types)),
                        c.rarity,
                        "" if c.price is None else f"{c.price:.2f}",
                        c.scryfall_uid,
                        (whole_label(c.label)[1] or DEFAULT_LABEL_COLOUR)
                        if label_text(c.label) != "no tag"
                        else "",
                        "" if c.custom_cmc is None else mana_value_text(c.custom_cmc),
                        "Yes" if c.companion else "",
                        "Yes" if c.flipped_default else "",
                        cell(written_names([cell(marks[x]) for x in c.categories if x in marks])),
                    ]
                )
            return buf.getvalue()

        return await _download(request, ".csv", make, "text/csv; charset=utf-8")

    @server.custom_route("/decks/{deck_id}/report", methods=["POST"], include_in_schema=False)
    async def run_report(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}")
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                "Deck",
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        current_client.set(BROWSER_CLIENT_ID)
        no_forge = str(data.get("forge", "")).strip().lower() in ("0", "false", "off", "no")
        try:
            report = await reports.start(sub, deck_id, forge=False if no_forge else None)
        except DeckError as exc:
            code = exc.kind if exc.kind in DECK_ERR_MESSAGES else "report_failed"
            return RedirectResponse(f"/decks/{deck_id}?err={code}", status_code=303)
        reused = "?reused=1" if report.get("reused") else ""
        return RedirectResponse(f"/history/reports/{_esc(report['report_id'])}{reused}", status_code=303)

    @server.custom_route("/reports", methods=["GET"], include_in_schema=False)
    async def reports_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/reports")
        query = ReportsQuery.parse(request.query_params)
        now = time.time()
        index = reports.index(sub)
        apps = state.db.client_names({str(r["created_by_client"] or "") for r in index})
        passing = [r for r in index if reports_matches(r, query, apps, now)]
        if query.order:
            passing.reverse()
        counts = {key: sum(1 for r in passing if reports_in_chip(r, key)) for key, _t in REPORTS_CHIPS}
        shown = [r for r in passing if reports_in_chip(r, query.show)]
        ids = [r["report_id"] for r in shown[query.offset : query.offset + REPORTS_PAGE]]
        rows = reports.summaries(sub, ids)
        latest = None
        if index:
            got = [r for r in rows if r["report_id"] == index[0]["report_id"]]
            latest = got[0] if got else (reports.summaries(sub, [index[0]["report_id"]]) or [None])[0]
        two: dict[str, list[dict[str, Any]]] = {}
        for r in index:
            if r.get("source_label"):
                continue
            if r["deck_id"] in two or len(two) < 3:
                two.setdefault(r["deck_id"], [])
                if len(two[r["deck_id"]]) < 2:
                    two[r["deck_id"]].append(r)
        nums = reports.headlines(sub, [r["report_id"] for pair in two.values() for r in pair])
        trends = [
            {
                "deck_name": pair[0]["deck_name"],
                "latest": (nums.get(pair[0]["report_id"]) or {}).get("kill_median_turn"),
                "previous": (nums.get(pair[1]["report_id"]) or {}).get("kill_median_turn")
                if len(pair) > 1
                else None,
            }
            for pair in two.values()
        ]
        body = reports_page_html(
            index,
            rows,
            query=query,
            total=len(shown),
            counts=counts,
            runs=reports.forge_queue(sub),
            decks=reports.decks_seen(sub),
            apps=apps,
            latest=latest,
            trends=trends,
            now=now,
            notice=DELETED_NOTICES.get(request.query_params.get("deleted") or "", ""),
            csrf=_csrf(s, sid) or "",
        )
        return page(
            "Assistant: Reports",
            body,
            sub=sub,
            sid=sid,
            current="/reports",
            heading=False,
            main_class="ui-wide",
            extra_css=REPORTS_PAGE_CSS,
            extra_scripts=("reports.js",),
        )

    @server.custom_route("/decks/{deck_id}/goldfish", methods=["GET"], include_in_schema=False)
    async def goldfish_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/goldfish")
        try:
            deck, how = await decks.page_deck_live(sub, deck_id)
        except DeckError as exc:
            return h.deck_problem(request, exc, sub=sub, sid=sid)
        newest = getattr(reports, "newest_forge_solo", None)
        forge_solo = None
        if callable(newest):
            try:
                forge_solo = newest(sub, str(deck.id))
            except Exception:
                forge_solo = None
        extra = models = ""
        if getattr(getattr(reports, "models", None), "available", False):
            from .report_view import MODEL_NOTICES

            note = MODEL_NOTICES.get(request.query_params.get("models") or "", "")
            kind = "error" if request.query_params.get("models") == "error" else "ok"
            extra = ui.notice(note, kind, role="status") if note else ""
            models = card_models_view.opener()
        return page(
            f"Goldfish: {deck_title(deck)}",
            goldfish_page_html(
                deck,
                guide_hidden=state.db.get_pref(sub, GOLDFISH_GUIDE_PREF) == "hidden",
                forge_solo=forge_solo if isinstance(forge_solo, dict) else None,
                csrf=_csrf(s, sid),
                extra_head=_checking(deck, how) + extra,
                models=models,
            ),
            sub=sub,
            sid=sid,
            two_pane=True,
            current="/decks",
            csp=DECK_CSP,
            viewer_only=True,
            heading=False,
            deck_css=True,
            extra_css=GOLDFISH_CSS + card_models_view.CSS,
            extra_scripts=("goldfish.js",),
        )

    @server.custom_route("/goldfish/guide", methods=["POST"], include_in_schema=False)
    async def goldfish_guide(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub or not csrf_header_ok(state.settings, sid, request):
            return JSONResponse({"ok": False, "error": "forbidden", "message": "Sign in again."}, 403)
        try:
            data = json.loads(await read_limited(request, 1024) or b"{}")
        except (ValueError, TypeError):
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("hidden"), bool):
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "hidden must be true or false."}, 400
            )
        if data["hidden"]:
            saved = state.db.set_pref(sub, GOLDFISH_GUIDE_PREF, "hidden")
        else:
            state.db.delete_pref(sub, GOLDFISH_GUIDE_PREF)
            saved = True
        return JSONResponse({"ok": saved, "hidden": data["hidden"]}, 200 if saved else 409)

    forge_pairs = Forms()

    @server.custom_route("/decks/{deck_id}/compare/forge", methods=["POST"], include_in_schema=False)
    async def compare_forge(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/compare")
        data = await form(request)
        if not check_csrf(sid, data):
            return page(
                "Compare",
                "<p class='notice error'>This form expired. Reload and try again.</p>",
                sub=sub,
                sid=sid,
                status=403,
            )
        out, _before = await forge_pairs.once(
            sub,
            {**data, "path": request.url.path},
            lambda: start_pair(deck_id, sub, sid, data),
            lambda r: r.status_code == 303,
        )
        if out is None:
            back = (f"/decks/{deck_id}/compare", "Back to Compare")
            return page("Compare", started_again_html(*back), sub=sub, sid=sid, status=409)
        return out

    async def start_pair(deck_id: str, sub: str, sid: str | None, data: dict[str, str]) -> Response:
        other = str(data.get("with") or "").strip()
        query = f"?with={other}" if is_digits(other) else ""
        back = f"<a class='btn' href='/decks/{_esc(deck_id)}/compare{query}'>Back to the comparison</a>"
        current_client.set(BROWSER_CLIENT_ID)
        hold = None
        try:
            if not is_digits(other):
                raise DeckError("invalid", "Pick the other deck on the Compare page first.")
            hold, full = reports.reserve_pair(sub) if reports.forge is not None else (None, None)
            if full is not None:
                return page(
                    "Compare",
                    f"<div class='panel'><p class='notice error'>{_esc(full)}</p>{back}</div>",
                    sub=sub,
                    sid=sid,
                    status=409,
                )
            other_deck = await reports.pair_deck(sub, other)
            pair = other_deck if reports.forge is not None else None
            first = await reports.run(
                sub, deck_id, simulate=False, forge=True, pair_with=pair, pair_hold=hold
            )
            try:
                second = await reports.run(
                    sub,
                    other,
                    simulate=False,
                    forge=True,
                    deck=other_deck,
                    same_opponents_as=first["report_id"],
                    pair_hold=hold,
                )
            except DeckError as exc:
                if str(exc) != NO_FORGE_TO_SHARE:
                    raise
                name = first.get("deck_name") or "the first deck"
                return page(
                    "Compare",
                    "<div class='panel'><p class='notice error'>"
                    f"Forge could not start games for {_esc(name)}, so there are no opponents to share. "
                    f"<a href='/history/reports/{_esc(first['report_id'])}'>Its report</a> is on the "
                    "<a href='/reports'>Reports</a> page. If your Forge queue is full, wait for a run to "
                    "finish, then try again."
                    f"</p>{back}</div>",
                    sub=sub,
                    sid=sid,
                    status=409,
                )
        except DeckError as exc:
            if (plan := busy_plan(exc)) is not None:
                compare_url = f"/decks/{deck_id}/compare{query}"
                busy = page("Compare", busy_body(plan, compare_url), sub=sub, sid=sid, status=plan.status)
                busy.headers.update(_headers(plan))
                return busy
            text = COMPARE_NO_COMMANDER if str(exc) == PAIR_NO_FORGE else str(exc)
            return page(
                "Compare",
                f"<div class='panel'><p class='notice error'>{_esc(text)}</p>{back}</div>",
                sub=sub,
                sid=sid,
                status=404 if exc.kind == "not_found" else 400,
            )
        finally:
            reports.release_pair(sub, hold)
        return RedirectResponse(f"/history/reports/{_esc(second['report_id'])}/head-to-head", status_code=303)

    @server.custom_route("/decks/{deck_id}/compare", methods=["GET"], include_in_schema=False)
    async def compare_page(request: Request) -> Response:
        deck_id = request.path_params["deck_id"]
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, f"/decks/{deck_id}/compare")
        try:
            deck, how = await decks.page_deck_live(sub, deck_id)
        except DeckError as exc:
            return h.deck_problem(request, exc, sub=sub, sid=sid)
        qp = request.query_params
        other_ref = (qp.get("with") or "").strip()[:2000]
        paste = (qp.get("paste") or "").strip()[:20000]
        try:
            precons = await decks.precons(sub)
        except DeckError:
            precons = {}
        other: Deck | dict[str, int] | None = None
        other_name = ""
        error = ""
        status = 200
        if paste:
            try:
                cards = parse_decklist(paste)
                other = {}
                for c in cards:
                    if c.zone == "main":
                        other[c.name] = other.get(c.name, 0) + c.quantity
                other_name = "the pasted list"
            except DecklistError as exc:
                error, status = f"The pasted list could not be read: {_esc(exc)}", 400
        elif other_ref.startswith("snap_"):
            snap = state.db.get_snapshot(other_ref[5:], sub)
            if snap:
                other = parse_deck(snap["deck"])
                other_name = f"{other.name or 'this deck'} (snapshot, {time_text(snap['taken_at'])})"
            else:
                error, status = "That snapshot isn't in your history. It may have been deleted.", 404
        elif other_ref:
            try:
                precon_id = precon_by_label(precons, other_ref)
                other = await decks.get_any_deck(sub, str(precon_id) if precon_id else other_ref)
                other_name = other.name or f"deck {other.id}"
            except DeckError as exc:
                if is_busy(exc):
                    return h.deck_problem(request, exc, sub=sub, sid=sid)
                error, status = (
                    f"That deck could not be read: {_esc(exc)}",
                    400 if exc.kind != "not_found" else 404,
                )
        result = deck_stats.compare(other, deck) if other is not None else None
        try:
            mine = await asyncio.wait_for(decks.list_decks_quick(sub, wait=0), DECKS_JSON_TIMEOUT)
        except (DeckError, TimeoutError):
            mine = None
        if mine is None:
            try:
                mine = decks.last_deck_list(sub)
            except DeckError:
                mine = None
        body = _checking(deck, how) + compare_page_html(
            deck,
            other=other,
            other_name=other_name,
            other_ref=other_ref,
            paste=paste,
            result=result,
            precons=precons,
            error=error,
            csrf=_csrf(s, sid),
            forge_on=reports.forge is not None,
            mine=mine,
            snapshots=decks.list_snapshots(sub, deck_id=str(deck.id), limit=8),
            ab_on=reports.mf is not None,
        )
        return page(
            f"Compare: {deck_title(deck)}",
            body,
            sub=sub,
            sid=sid,
            status=status,
            two_pane=True,
            current="/decks",
            csp=DECK_CSP,
            viewer_only=True,
            heading=False,
            deck_css=True,
            extra_css=COMPARE_CSS,
            extra_scripts=("compare.js",),
        )
