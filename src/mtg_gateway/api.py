from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import pickle
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import deck_stats, modes, prefs, receipts
from .archidekt import hand_save, label_field, page_turn, shown_label
from .decks import (
    EDIT_REREAD_DELAY,
    DeckError,
    back_already,
    changed_anything,
    changes_left,
    current_client,
    edit_mismatches,
    is_outside_category,
    one_click,
    parse_changes,
    printing_not_shown,
    scopes_allow_writes,
    stored_changes,
    untold_notes,
)
from .digits import is_digits
from .pages import BROWSER_CLIENT_ID, browser_session, csrf_header_ok, read_limited
from .saves import Saves, applying, asking, is_id, settled, told_rows, warned
from .views import deck_brief, deck_out

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .reports import ReportService

logger = logging.getLogger(__name__)

MAX_JSON = 2_000_000
STATUS_FOR = {
    "invalid": 400,
    "not_found": 404,
    "forbidden": 403,
    "not_linked": 409,
    "writes_disabled": 403,
    "browser_required": 403,
    "not_pending": 409,
    "already_applied": 409,
    "stale": 409,
    "changed": 409,
    "rate_limited": 429,
    "other_client": 403,
    "other_account": 409,
    "unavailable": 503,
    "contract": 502,
    "auth": 409,
    "backup_failed": 502,
    "verify_mismatch": 502,
    "deck_being_made": 409,
}


@dataclass(frozen=True)
class Caller:
    sub: str
    actor: str
    via: str
    scopes: tuple[str, ...] = ()


def fail(exc: DeckError) -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error": exc.kind, "message": str(exc), **exc.extra}, STATUS_FOR.get(exc.kind, 400)
    )


def _unauth(message: str = "You're signed out. Sign in to carry on.") -> JSONResponse:
    return JSONResponse(
        {"ok": False, "error": "unauthenticated", "message": message, "login": "/login"},
        401,
        headers={"WWW-Authenticate": 'Bearer realm="mtg-gateway"'},
    )


async def caller_for(state: AppState, request: Request, *, write: bool) -> Caller | Response:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        access = await state.provider.load_access_token(token) if token else None
        if access is None or not access.subject:
            return _unauth("The access token is missing, expired or revoked.")
        page_turn.set(False)
        return Caller(access.subject, access.client_id, "api", tuple(access.scopes or ()))
    sub, sid = browser_session(state, request)
    if not sub or not sid:
        return _unauth()
    if write:
        if not csrf_header_ok(state.settings, sid, request):
            return JSONResponse(
                {"ok": False, "error": "csrf", "message": "Reload the page and try again."}, 403
            )
    elif not prefs.from_this_site(request):
        return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers={"Cache-Control": "no-store"})
    return Caller(sub, BROWSER_CLIENT_ID, "browser")


async def json_body(request: Request) -> dict[str, Any] | Response:
    raw = await read_limited(request, MAX_JSON)
    if raw is None:
        return JSONResponse({"ok": False, "error": "too_large", "message": "request body over 2 MB"}, 413)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return JSONResponse({"ok": False, "error": "invalid", "message": "body must be JSON"}, 400)
    if not isinstance(data, dict):
        return JSONResponse({"ok": False, "error": "invalid", "message": "body must be a JSON object"}, 400)
    return data


def parse_limit(raw: str | None, default: int, maximum: int) -> int:
    if not raw or len(raw) > 6 or not (raw.isascii() and raw.isdigit()):
        return default
    return max(1, min(int(raw), maximum))


Handler = Callable[[Request, Caller], Awaitable[Response]]


def add_api_routes(server: MCPServer, state: AppState, reports: ReportService) -> None:
    s = state.settings
    decks = state.decks
    saves = Saves(decks)

    def route(path: str, method: str, *, write: bool = False) -> Callable[[Handler], Handler]:

        def deco(fn: Handler) -> Handler:
            async def wrapped(request: Request) -> Response:
                who = await caller_for(state, request, write=write)
                if isinstance(who, Response):
                    return who
                if write and who.via == "api" and not scopes_allow_writes(who.scopes):
                    return JSONResponse(
                        {
                            "ok": False,
                            "error": "insufficient_scope",
                            "message": "This app was connected read-only (scope mtg.read); it cannot "
                            "change anything. Reconnect it with the mtg scope to propose changes.",
                        },
                        403,
                        headers={"WWW-Authenticate": 'Bearer error="insufficient_scope", scope="mtg"'},
                    )
                current_client.set(who.actor)
                if state.metrics is not None:
                    state.metrics.record("api", f"{method} {path}", who.sub)
                try:
                    resp = await fn(request, who)
                except DeckError as exc:
                    return fail(exc)
                resp.headers.setdefault("Cache-Control", "no-store")
                return resp

            server.custom_route("/api/v1" + path, methods=[method], include_in_schema=False)(wrapped)
            return fn

        return deco

    def ok(payload: dict[str, Any], status: int = 200) -> JSONResponse:
        return JSONResponse({"ok": True, **payload}, status)

    @route("/me", "GET")
    async def me(_request: Request, who: Caller) -> Response:
        user = state.db.get_user(who.sub) or {}
        if who.via == "api":
            names = [str(v) for v in (user.get("name"), user.get("preferred_username")) if v]
            return ok(
                {
                    "name": next((v for v in names if "@" not in v), None),
                    "account": decks.status(who.sub),
                    "via": who.via,
                }
            )
        return ok(
            {
                "sub": who.sub,
                "name": user.get("name"),
                "preferred_username": user.get("preferred_username"),
                "email": user.get("email"),
                "groups": user.get("groups", []),
                "is_admin": bool(s.admin_group and s.admin_group in (user.get("groups") or [])),
                "account": decks.status(who.sub),
                "via": who.via,
            }
        )

    @route("/decks", "GET")
    async def list_decks(request: Request, who: Caller) -> Response:
        rows = await decks.list_decks(who.sub)
        q = (request.query_params.get("q") or "").strip().lower()
        fmt = (request.query_params.get("format") or "").strip().lower()
        folder = request.query_params.get("folder")
        if q:
            rows = [d for d in rows if q in str(d.get("name", "")).lower()]
        if fmt:
            rows = [d for d in rows if str(d.get("format_name") or d.get("format") or "").lower() == fmt]
        if folder is not None:
            rows = [d for d in rows if (d.get("folder") or "") == folder]
        for d in rows:
            d.setdefault("url", f"https://archidekt.com/decks/{d['id']}")
        return ok({"decks": rows, "count": len(rows)})

    @route("/decks/{deck_id}", "GET")
    async def get_deck(request: Request, who: Caller) -> Response:
        deck = await decks.get_any_deck(who.sub, request.path_params["deck_id"])
        with_cards = request.query_params.get("cards", "1") != "0"
        out = deck_out(deck, with_cards=with_cards)
        out["outside_categories"] = [c for c in out["categories"] if is_outside_category(deck, c)]
        return ok(out)

    @route("/decks/{deck_id}/stats", "GET")
    async def stats(request: Request, who: Caller) -> Response:
        deck = await decks.get_any_deck(who.sub, request.path_params["deck_id"])
        return ok({"deck": deck_brief(deck), "stats": deck_stats.compute(deck)})

    @route("/decks/{deck_id}/history", "GET")
    async def deck_history(request: Request, who: Caller) -> Response:
        deck_id = str(request.path_params["deck_id"])
        proposals = decks.list_proposals(who.sub, deck_id=deck_id)
        snapshots = decks.list_snapshots(who.sub, deck_id=deck_id)
        return ok(
            {
                "deck_id": deck_id,
                "proposals": proposals,
                "snapshots": snapshots,
                "reports": reports.list(who.sub, deck_id),
                "series": reports.series(who.sub, deck_id),
            }
        )

    @route("/compare", "GET")
    async def compare(request: Request, who: Caller) -> Response:
        a = request.query_params.get("a", "")
        b = request.query_params.get("b", "")
        if not a or not b:
            raise DeckError("invalid", "Give a and b: deck IDs or URLs, or snapshot IDs.")
        deck_a = await _deck_or_snapshot(who.sub, a)
        deck_b = await _deck_or_snapshot(who.sub, b)
        return ok({"a": deck_brief(deck_a), "b": deck_brief(deck_b), **deck_stats.compare(deck_a, deck_b)})

    async def _deck_or_snapshot(sub: str, ref: str) -> Any:
        from .archidekt import parse_deck

        if ref.startswith("snap_") or (not is_digits(ref) and "/" not in ref and "." not in ref):
            return parse_deck(decks.snapshot(sub, ref.removeprefix("snap_"))["deck"])
        return await decks.get_any_deck(sub, ref)

    @route("/saves/{save_id}", "GET")
    async def save_state(request: Request, who: Caller) -> Response:
        save_id = str(request.path_params["save_id"])
        if who.via != "browser" or not is_id(save_id):
            raise DeckError("not_found", "No such save.")
        return ok(saves.check(who.sub, save_id))

    def when_applied(proposal_id: str, then: Callable[[], Any]) -> None:
        task = decks._running.get(proposal_id)

        def over(done: asyncio.Future[Any]) -> None:
            if done.cancelled() or done.exception() is not None:
                return
            try:
                then()
            except Exception:
                logger.exception("the receipt of a late save was not kept")

        if task is not None:
            task.add_done_callback(over)

    async def undo_edit(
        who: Caller, deck_id: str, data: dict[str, Any], view: Callable[..., dict[str, Any]]
    ) -> Response:
        from .archidekt import parse_deck

        pid = data["undo"]
        if not isinstance(pid, str) or not pid:
            raise DeckError("invalid", "Undo needs the proposal_id of a saved change.")
        row = state.db.get_proposal(pid, who.sub) or {}
        undoable = row.get("state") == "applied" or receipts.load(row) is not None
        if (row.get("kind"), str(row.get("deck_id"))) != ("edit", deck_id) or not undoable:
            raise DeckError("not_found", "That change can't be undone here any more: History has it.")
        pairs = data.get("renamed") or []
        if not isinstance(pairs, list) or not all(
            isinstance(pair, list) and len(pair) == 2 and all(isinstance(name, str) for name in pair)
            for pair in pairs[:1000]
        ):
            raise DeckError("invalid", "The field renamed takes pairs of category names.")

        def renamed(name: str) -> str:
            for was, now in pairs[:1000]:
                name = now if name == was else name
            return name

        hand_save.set(True)
        deck = await decks.get_own_deck(who.sub, deck_id)
        note = receipts.load(row)
        if note is None or note.get("open"):
            asked = stored_changes(row.get("changes"))
            before = parse_deck(decks.snapshot(who.sub, str(row.get("snapshot_id")))["deck"])
            note = receipts.make(before, deck, asked)
            if not receipts.is_all(note, asked):
                raise DeckError("invalid", "The deck was changed somewhere else; nothing was changed.")
            receipts.keep(state.db, who.sub, pid, note)
        numbers = receipts.Numbers(receipts.of_deck(state.db, who.sub, deck_id))
        faces = {receipts.face_of((r["was"] or r["made"])["name"]) for r in note["rows"]}
        older = receipts.older_undos(state.db, who.sub, deck_id, pid)
        out = receipts.taken_out(state.db, who.sub, deck_id)

        def planned(deck: Any, numbers: receipts.Numbers) -> receipts.Plan:
            own = [
                made
                for one in note.get("begun") or []
                if (made := receipts.load(state.db.get_proposal(one, who.sub))) is not None
            ]
            return receipts.plan_undo(note, deck, numbers, renamed=renamed, older=older, own=own, out=out)

        plan = planned(deck, numbers)
        refused = [*plan.changed, *plan.gone, *plan.short]
        begun = bool(note.get("begun"))
        if not plan.steps and not (plan.took or plan.there or plan.before or begun) and refused:
            raise DeckError("invalid", f"“{refused[0]}” was changed somewhere else; nothing was changed.")
        if plan.numbers or plan.targets:
            note["numbers"] = {**(note.get("numbers") or {}), **plan.numbers}
            note["targets"] = {**(note.get("targets") or {}), **plan.targets}
            receipts.keep(state.db, who.sub, pid, note)
        done: dict[str, Any] = {
            **plan.said(begun),
            "receipts": note.get("begun") or [],
            "names": sorted({(r["was"] or r["made"])["name"] for r in note["rows"]}),
            "joined": [],
            "numbers": dict(plan.numbers),
            "changes": [],
            "refused": {},
            "more": False,
        }
        told: dict[str, Any] = {"removed": [], "grown": [], "new_rows": []}
        steps = list(plan.steps)
        last = pid
        wrote = False
        while steps and not wrote:
            step = steps.pop(0)
            kept: dict[str, Any] = {}
            one_click.set(kept)
            try:
                p = await decks.propose(who.sub, deck_id, step, row_flags=True, read=deck)
            except DeckError as exc:
                if exc.kind not in ("invalid", "not_found", "unknown_cards"):
                    raise
                if len(step) > 1:
                    steps[:0] = [step[: len(step) // 2], step[len(step) // 2 :]]
                    continue
                if not steps and not begun:
                    raise
                done["refused"][step[0]["card_name"]] = str(exc)
                continue
            last = p["proposal_id"]
            decks.keep_no_backup(who.sub, last)
            why = " ".join(
                x
                for x in (
                    untold_notes(p.get("rows"), data.get("notes_told")),
                    modes.hand_edit_confirm("edit", p.get("rows")),
                )
                if x
            )
            if why and data.get("confirmed") is not True:
                decks.reject(who.sub, last, via="browser")
                return ok({"applied": False, "needs_confirm": True, "why": why}, 201)
            changes = stored_changes(p.get("changes"))
            wants = [w for w in plan.wants if any(ch.get("row") == w["rel"] for ch in step)]

            def noted(
                last: str = last, kept: dict[str, Any] = kept, changes: Any = changes, wants: Any = wants
            ) -> dict[str, Any]:
                made = receipts.record(
                    state.db,
                    who.sub,
                    last,
                    pickle.loads(kept["base"]),
                    kept["verified"],
                    changes,
                    wants=wants,
                    adds=plan.adds,
                )
                note["begun"] = [*(note.get("begun") or []), last]
                receipts.keep(state.db, who.sub, pid, note)
                return made

            def tell(made: dict[str, Any], kept: dict[str, Any] = kept, step: Any = step) -> None:
                before = pickle.loads(kept["base"])
                ids = {c.relation_id for c in before.cards}
                told["new_rows"] = [c.relation_id for c in kept["verified"].cards if c.relation_id not in ids]
                done.update(
                    receipts=note["begun"],
                    joined=made["joined"],
                    numbers={**done["numbers"], **made["numbers"]},
                    changes=[receipts.plain_change(ch, before) for ch in step],
                    nothing=False,
                )

            applying(last)
            try:
                result = await decks.apply(who.sub, last, via="browser", archidekt_backup=False)
            except DeckError as exc:
                stored = (state.db.get_proposal(last, who.sub) or {}).get("result") or {}
                if not changed_anything(stored):
                    raise
                try:
                    deck = await decks.get_own_deck(who.sub, deck_id)
                except DeckError:
                    raise exc from None
                if kept.get("base"):
                    kept["verified"] = deck
                    tell(noted())
                    numbers = receipts.Numbers(receipts.of_deck(state.db, who.sub, deck_id))
                    done["more"] = bool(planned(deck, numbers).steps)
                    if not done["more"]:
                        wrote = True
                        continue
                return JSONResponse(
                    {
                        "ok": False,
                        "error": exc.kind,
                        "message": str(exc),
                        **exc.extra,
                        "may_have_changed": True,
                        **({"undone": done, **told} if kept.get("base") else {}),
                        **view(deck, faces, stale=False),
                    },
                    STATUS_FOR.get(exc.kind, 400),
                )
            if result.get("state") != "applied":
                when_applied(last, noted)
                return ok({"applied": False, "proposal_id": last}, 202)
            tell(noted())
            wrote = True
            deck = kept["verified"]
            done["more"] = bool(steps)
        if not wrote:
            settled("saved")
        told_rows({"undone": done, **told})
        return ok(
            {
                "applied": True,
                "proposal_id": last,
                "undone": done,
                **told,
                **view(deck, faces, stale=False),
            },
            201,
        )

    @route("/decks/{deck_id}/edit", "POST", write=True)
    @saves.numbered
    async def edit_deck(request: Request, who: Caller) -> Response:
        from .archidekt import front_face, parse_deck
        from .deckpage import (
            GROUPS,
            ROW_VIEWS,
            SORTS,
            VIEWS,
            card_image,
            card_row,
            category_info,
            checks_panel_html,
            group_cards,
            image_card,
            legal_problems,
            legality_chip_html,
            legality_panel_html,
            salt_text,
            updated_when,
        )

        if who.via != "browser":
            raise DeckError(
                "browser_required",
                "This is the deck page's own save; apps propose through /api/v1/proposals.",
            )
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        deck_id = str(request.path_params["deck_id"])

        def choice(key: str, allowed: Any, default: str | None) -> str | None:
            value = data.get(key)
            return value if isinstance(value, str) and value in allowed else default

        draw = choice("view", VIEWS, None)
        grouping = choice("group", GROUPS, "category")
        sorting = choice("sort", SORTS, "name")

        def saved_row(deck: Any, c: Any) -> dict[str, Any]:
            return {
                "name": c.name,
                "qty": c.quantity,
                "zone": "main" if deck.in_deck(c) else "side",
                "categories": list(c.categories),
                "relation_id": c.relation_id,
                "finish": c.modifier or "Normal",
                "label": c.label,
                "mana_value": c.custom_cmc,
                "notes": c.notes or "",
                "companion": c.companion,
                "back_face": c.flipped_default,
                "set_code": c.set_code,
                "collector_number": c.collector_number,
                "image": card_image(c),
                "price": c.price,
            }

        def view(deck: Any, touched: set[str], *, stale: bool) -> dict[str, Any]:
            stats = deck_stats.compute(deck)
            checks = stats.get("checks") or {}
            shown = [c for c in deck.cards if front_face(c.name).casefold() in touched]
            drawn: dict[int, dict[str, Any]] = {}
            if draw and shown:
                owned = {c.name.lower(): c.owned for c in deck.cards if c.owned} or None
                where = {id(c): name for name, group in group_cards(deck, grouping, sorting) for c in group}
                for c in shown:
                    html = (
                        card_row(c, deck=deck, view=draw, owned=owned)
                        if draw in ROW_VIEWS
                        else image_card(c, deck=deck, owned=owned)
                    )
                    drawn[id(c)] = {"html": html, "stack": where.get(id(c))}
            return {
                "stale": stale,
                "categories": category_info(deck),
                "rows": [
                    {
                        **drawn.get(id(c), {}),
                        **saved_row(deck, c),
                    }
                    for c in shown
                ],
                "stats": {
                    "legal": bool(deck.format) and not legal_problems(stats),
                    "problems": deck_stats.card_legality_problems(checks),
                    "checks": checks,
                    "checks_ok": bool(checks.get("ok", True)),
                    "card_count": stats.get("card_count", 0),
                    "distinct": stats.get("distinct", 0),
                    "land_count": stats.get("land_count", 0),
                    "side_count": sum(c.quantity for c in deck.side_cards),
                    "price_total": stats.get("price_total"),
                    "priced_cards": stats.get("priced_cards", 0),
                    "salt_total": stats.get("salt_total"),
                    "salt_text": salt_text(stats),
                    "format": deck.format,
                    **label_field(deck.format),
                },
                "banner_html": legality_chip_html(deck, stats),
                "updated_html": updated_when(deck.updated_at),
                "checks_html": checks_panel_html(deck, stats),
                "legality_html": legality_panel_html(deck, stats),
            }

        if data.get("refresh") is True:
            names = data.get("names")
            if not isinstance(names, list) or len(names) > 40 or not all(isinstance(n, str) for n in names):
                raise DeckError("invalid", "Names must be a list of up to 40 card names.")
            deck = await decks.get_own_deck(who.sub, deck_id)
            return ok({"applied": None, **view(deck, {front_face(n).casefold() for n in names}, stale=False)})
        decks.refuse_while_made(deck_id)
        if data.get("undo") is not None:
            return await undo_edit(who, deck_id.strip(), data, view)
        kept: dict[str, Any] = {}
        one_click.set(kept)
        hand_save.set(True)
        want_backup = data.get("archidekt_backup") is True
        pid = data.get("proposal_id")
        answer = pid is not None
        if answer:
            if not isinstance(pid, str) or not pid:
                raise DeckError("invalid", "proposal_id must be a string.")
            p = decks.describe(who.sub, pid)
            if p.get("kind") != "edit" or str(p.get("deck_id")) != deck_id.strip():
                raise DeckError("invalid", "That proposal is not an edit of this deck.")
            row = state.db.get_proposal(pid, who.sub) or {}
            if row.get("created_by_client") != BROWSER_CLIENT_ID:
                raise DeckError(
                    "invalid",
                    "That proposal was made by an assistant. Apply it on its review page.",
                    review_url=f"/proposals/{pid}",
                )
            if p.get("state") != "pending":
                raise DeckError("invalid", f"That proposal is {p.get('state')}, not waiting for an answer.")
            version = data.get("version")
            if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
                raise DeckError("invalid", "version must be a whole number.")
            if version is None:
                raise DeckError("invalid", "Send the version of the proposal the page showed.")
        else:
            p = await decks.propose(who.sub, deck_id, data.get("changes"), row_flags=True)
            if not want_backup:
                decks.keep_no_backup(who.sub, p["proposal_id"])
            why = modes.hand_edit_confirm("edit", p.get("rows"))
            told = data.get("notes_told")
            why = " ".join(x for x in (untold_notes(p.get("rows"), told), why) if x)
            if why and data.get("confirmed") is not True:
                pid = p["proposal_id"]
                asking(pid)
                return ok(
                    {
                        "applied": False,
                        "needs_confirm": True,
                        "why": why,
                        "proposal_id": pid,
                        "version": int(p.get("version") or 1),
                    },
                    201,
                )
        pid = p["proposal_id"]
        if not s.writes_enabled:
            return ok({"applied": False, "proposal_id": pid, "review_url": f"/proposals/{pid}"}, 201)
        given = data.get("changes")
        sent = parse_changes(given, row_flags=True) if given or not answer else []
        applying(pid)
        try:
            result = await decks.apply(
                who.sub,
                pid,
                via="browser",
                archidekt_backup=want_backup,
                version=data.get("version") if answer else None,
            )
        except DeckError as exc:
            stored = (state.db.get_proposal(pid, who.sub) or {}).get("result") or {}
            if not changed_anything(stored):
                raise
            try:
                deck = await decks.get_own_deck(who.sub, deck_id)
            except DeckError:
                raise exc from None
            made: dict[str, Any] = {"rows": []}
            asked = stored_changes(p.get("changes"))
            touched = {front_face(ch.card_name).casefold() for ch in [*asked, *sent]}
            if kept.get("base"):
                made = receipts.record(state.db, who.sub, pid, pickle.loads(kept["base"]), deck, asked)
            return JSONResponse(
                {
                    "ok": False,
                    "error": exc.kind,
                    "message": str(exc),
                    **exc.extra,
                    "may_have_changed": True,
                    "proposal_id": pid,
                    "receipt": bool(made["rows"]),
                    "all_added": all(ch.action == "add" for ch in asked) and receipts.is_all(made, asked),
                    **view(deck, touched, stale=False),
                },
                STATUS_FOR.get(exc.kind, 400),
            )
        applied = result.get("state") == "applied"
        out: dict[str, Any] = {
            "applied": applied,
            "proposal_id": pid,
            "snapshot_id": result.get("snapshot_id"),
            "result": result,
        }
        if not applied:
            asked = stored_changes(p.get("changes"))
            when_applied(
                pid,
                lambda: receipts.record(
                    state.db, who.sub, pid, pickle.loads(kept["base"]), kept["verified"], asked
                ),
            )
            return ok(out, 202)
        changes = stored_changes(result.get("changes") or p.get("changes"))
        deck = kept.get("verified") or await decks.get_own_deck(who.sub, deck_id)
        kept_names = {front_face(ch.card_name).casefold() for ch in changes}
        already = [ch.card_name for ch in sent if front_face(ch.card_name).casefold() not in kept_names]
        if already:
            out["already"] = list(dict.fromkeys(already))
            told_rows({"already": out["already"]})
        stale = False
        try:
            before = (
                pickle.loads(kept["base"])
                if kept.get("base")
                else parse_deck(decks.snapshot(who.sub, str(result.get("snapshot_id")))["deck"])
            )
            if (
                edit_mismatches(before, changes, deck)
                or changes_left(before, changes, deck)
                or printing_not_shown(changes, deck)
            ):
                await asyncio.sleep(EDIT_REREAD_DELAY)
                deck = await decks.get_own_deck(who.sub, deck_id)
                stale = bool(
                    edit_mismatches(before, changes, deck)
                    or changes_left(before, changes, deck)
                    or printing_not_shown(changes, deck)
                )
            known = {c.relation_id for c in before.cards}
            gone = {ch.relation_id for ch in changes if ch.action == "remove"} - {None}
            had = {c.relation_id: c.quantity for c in before.cards}
            put_in = {front_face(ch.card_name).casefold() for ch in changes if ch.action == "add"}
            told = {
                "removed": [saved_row(before, c) for c in before.cards if c.relation_id in gone],
                "grown": [
                    {
                        "name": c.name,
                        "zone": "main" if deck.in_deck(c) else "side",
                        "relation_id": c.relation_id,
                        "was": had[c.relation_id],
                        "qty": c.quantity,
                    }
                    for c in deck.cards
                    if c.quantity > had.get(c.relation_id, c.quantity)
                    and front_face(c.name).casefold() in put_in
                ],
                "new_rows": [c.relation_id for c in deck.cards if c.relation_id not in known],
                "back_rows": list(back_already(before, sent).items()),
            }
            out.update(told)
            if stale:
                receipts.keep(state.db, who.sub, pid, {"open": True})
            else:
                receipts.record(state.db, who.sub, pid, before, deck, changes)
            if not stale:
                told_rows({**told, **({"already": out["already"]} if already else {})})
        except DeckError:
            logger.info("edit %s: could not compare the re-read deck with its snapshot", pid)
        out.update(view(deck, {front_face(ch.card_name).casefold() for ch in [*changes, *sent]}, stale=stale))
        broke = p.get("legality_after") or []
        if broke:
            out["warnings"] = [f"The deck now breaks its format's rules: {b}." for b in broke]
            warned(out["warnings"])
        return ok(out, 201)

    @route("/decks/{deck_id}/custom_cards", "POST", write=True)
    @saves.numbered
    async def custom_cards_edit(request: Request, who: Caller) -> Response:
        from .archidekt import parse_deck
        from .deckpage import (
            category_info,
            checks_panel_html,
            legal_problems,
            legality_chip_html,
            legality_panel_html,
            salt_text,
            updated_when,
        )

        if who.via != "browser":
            raise DeckError(
                "browser_required",
                "This is the deck page's own save; apps propose through propose_custom_card_changes.",
            )
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        deck_id = str(request.path_params["deck_id"])

        def custom_row(c: Any) -> dict[str, Any]:
            return {
                "name": c.name,
                "custom_card_id": c.custom_card_id,
                "relation_id": c.relation_id,
                "qty": c.quantity,
                "categories": list(c.categories),
                "label": shown_label(c.label),
                "mana_value": c.custom_cmc,
            }

        def view(deck: Any) -> dict[str, Any]:
            stats = deck_stats.compute(deck)
            return {
                "categories": category_info(deck),
                "custom_rows": [custom_row(c) for c in deck.custom_cards],
                "stats": {
                    "legal": bool(deck.format) and not legal_problems(stats),
                    "card_count": stats.get("card_count", 0),
                    "distinct": stats.get("distinct", 0),
                    "land_count": stats.get("land_count", 0),
                    "price_total": stats.get("price_total"),
                    "salt_total": stats.get("salt_total"),
                    "salt_text": salt_text(stats),
                },
                "banner_html": legality_chip_html(deck, stats),
                "updated_html": updated_when(deck.updated_at),
                "checks_html": checks_panel_html(deck, stats),
                "legality_html": legality_panel_html(deck, stats),
            }

        if data.get("refresh") is True:
            return ok({"applied": None, **view(await decks.get_own_deck(who.sub, deck_id))})
        kept: dict[str, Any] = {}
        one_click.set(kept)
        hand_save.set(True)
        pid = data.get("proposal_id")
        if pid is not None:
            if not isinstance(pid, str) or not pid:
                raise DeckError("invalid", "proposal_id must be a string.")
            p = decks.describe(who.sub, pid)
            if p.get("kind") != "custom_cards" or str(p.get("deck_id")) != deck_id.strip():
                raise DeckError("invalid", "That proposal is not a custom card change of this deck.")
            row = state.db.get_proposal(pid, who.sub) or {}
            if row.get("created_by_client") != BROWSER_CLIENT_ID:
                raise DeckError(
                    "invalid",
                    "That proposal was made by an assistant. Apply it on its review page.",
                    review_url=f"/proposals/{pid}",
                )
            if p.get("state") != "pending":
                raise DeckError("invalid", f"That proposal is {p.get('state')}, not waiting for an answer.")
            version = data.get("version")
            if version is None or isinstance(version, bool) or not isinstance(version, int):
                raise DeckError("invalid", "Send the version of the proposal the page showed.")
        else:
            p = await decks.propose_custom_cards(who.sub, deck_id, data.get("changes"), back_ok=True)
            decks.keep_no_backup(who.sub, p["proposal_id"])
            why = modes.hand_edit_confirm("custom_cards", p.get("rows"))
            if why and data.get("confirmed") is not True:
                asking(p["proposal_id"])
                return ok(
                    {
                        "applied": False,
                        "needs_confirm": True,
                        "why": why,
                        "proposal_id": p["proposal_id"],
                        "version": int(p.get("version") or 1),
                    },
                    201,
                )
            version = None
        pid = p["proposal_id"]
        if not s.writes_enabled:
            return ok({"applied": False, "proposal_id": pid, "review_url": f"/proposals/{pid}"}, 201)
        applying(pid)
        result = await decks.apply(who.sub, pid, via="browser", archidekt_backup=False, version=version)
        applied = result.get("state") == "applied"
        out: dict[str, Any] = {
            "applied": applied,
            "proposal_id": pid,
            "snapshot_id": result.get("snapshot_id"),
            "result": result,
        }
        if not applied:
            return ok(out, 202)
        with contextlib.suppress(DeckError):
            before = parse_deck(decks.snapshot(who.sub, str(result.get("snapshot_id")))["deck"])
            gone = {int(r["custom_card_id"]) for r in p.get("rows") or [] if r.get("action") == "remove"}
            out["removed"] = [custom_row(c) for c in before.custom_cards if c.custom_card_id in gone]
            told_rows({"removed": out["removed"]})
        out.update(view(kept.get("verified") or await decks.get_own_deck(who.sub, deck_id)))
        return ok(out, 201)

    @route("/proposals", "GET")
    async def list_proposals(request: Request, who: Caller) -> Response:
        rows = decks.list_proposals(who.sub)
        state_filter = request.query_params.get("state")
        if state_filter:
            rows = [p for p in rows if p["state"] == state_filter]
        return ok({"proposals": rows})

    @route("/proposals", "POST", write=True)
    @saves.numbered
    async def create_proposal(request: Request, who: Caller) -> Response:
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        kind = str(data.get("kind") or ("new_deck" if "name" in data and "deck_id" not in data else "edit"))
        if kind == "edit":
            p = await decks.propose(who.sub, str(data.get("deck_id", "")), data.get("changes"))
            if who.via == "browser" and data.get("apply") is True:
                if data.get("archidekt_backup") is False:
                    decks.keep_no_backup(who.sub, p["proposal_id"])
                why = modes.hand_edit_confirm("edit", p.get("rows"))
                if why and data.get("confirmed") is not True:
                    return ok({**p, "applied": False, "needs_confirm": True, "why": why}, 201)
                applying(p["proposal_id"])
                result = await decks.apply(
                    who.sub,
                    p["proposal_id"],
                    via="browser",
                    archidekt_backup=data.get("archidekt_backup") is not False,
                )
                return ok({**p, "applied": result.get("state") == "applied", "result": result}, 201)
            return ok(p, 201)
        if kind == "new_deck":
            return ok(
                await decks.propose_new_deck(
                    who.sub,
                    name=str(data.get("name") or ""),
                    deck_format=str(data.get("format") or data.get("deck_format") or "commander"),
                    cards=data.get("cards"),
                    decklist_text=data.get("decklist_text"),
                    csv_text=data.get("csv_text"),
                    private=data.get("private", True) is not False,
                    theorycrafted=data.get("theorycrafted", False),
                    game=data.get("game") or "any",
                ),
                201,
            )
        if kind == "restore":
            return ok(await decks.propose_restore(who.sub, str(data.get("snapshot_id") or "")), 201)
        if kind == "details":
            return ok(
                await decks.propose_deck_details(who.sub, str(data.get("deck_id", "")), data.get("details")),
                201,
            )
        if kind == "clone":
            name = data.get("name")
            if name is not None and not isinstance(name, str):
                raise DeckError("invalid", "name must be a string.")
            return ok(await decks.propose_clone(who.sub, str(data.get("deck_id", "")), name), 201)
        raise DeckError("invalid", "Kind must be edit, new_deck, restore, details or clone.")

    @route("/proposals/{pid}", "GET")
    async def get_proposal(request: Request, who: Caller) -> Response:
        return ok(decks.describe(who.sub, request.path_params["pid"]))

    @route("/proposals/{pid}/apply", "POST", write=True)
    async def apply(request: Request, who: Caller) -> Response:
        pid = request.path_params["pid"]
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        version = data.get("version")
        if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
            raise DeckError("invalid", "version must be a whole number.")
        if version is None and who.via == "browser":
            decks.describe(who.sub, pid)
            raise DeckError("invalid", "Send the version of the proposal the page showed.")
        via = "browser" if who.via == "browser" else "mcp"
        backup = None
        if via == "browser" and isinstance(data.get("archidekt_backup"), bool):
            row = state.db.get_proposal(pid, who.sub) or {}
            own = row.get("created_by_client") == BROWSER_CLIENT_ID and not decks.rewritten_by_another_app(
                who.sub, row
            )
            backup = data["archidekt_backup"] if own else None
            if backup is not None:
                decks.keep_backup_box(who.sub, pid, version, keep=backup)
        logged = "api" if via == "mcp" else None
        return ok(
            await decks.apply(
                who.sub, pid, via=via, version=version, archidekt_backup=backup, logged_via=logged
            )
        )

    @route("/proposals/{pid}/reject", "POST", write=True)
    async def reject(request: Request, who: Caller) -> Response:
        return ok(decks.reject(who.sub, request.path_params["pid"], via=who.via))

    @route("/snapshots", "GET")
    async def list_snapshots(request: Request, who: Caller) -> Response:
        rows = decks.list_snapshots(who.sub)
        deck_id = request.query_params.get("deck_id")
        if deck_id:
            rows = [x for x in rows if x["deck_id"] == deck_id]
        return ok({"snapshots": rows})

    @route("/snapshots/{sid}", "GET")
    async def get_snapshot(request: Request, who: Caller) -> Response:
        from .archidekt import parse_deck

        snap = decks.snapshot(who.sub, request.path_params["sid"])
        deck = parse_deck(snap["deck"])
        return ok(
            {
                "snapshot_id": snap["id"],
                "proposal_id": snap.get("proposal_id"),
                "taken_at": snap["taken_at"],
                "backup_url": snap.get("backup_url"),
                "deck": deck_out(deck),
            }
        )

    @route("/reports", "GET")
    async def list_reports(request: Request, who: Caller) -> Response:
        return ok({"reports": reports.list(who.sub, request.query_params.get("deck_id"))})

    @route("/reports", "POST", write=True)
    async def run_report(request: Request, who: Caller) -> Response:
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        games = data.get("games", 300)
        forge, share, pair = data.get("forge"), data.get("same_opponents_as"), data.get("compare_with")
        return ok(
            await reports.run(
                who.sub,
                str(data.get("deck_id") or data.get("deck_ref") or ""),
                simulate=data.get("simulate", True) is not False,
                games=games if isinstance(games, int) else 300,
                forge=forge if isinstance(forge, bool) else None,
                same_opponents_as=share if isinstance(share, str) else None,
                pair_with=str(pair) if isinstance(pair, (str, int)) and not isinstance(pair, bool) else None,
            ),
            201,
        )

    @route("/reports/running", "GET")
    async def running_reports(request: Request, who: Caller) -> Response:
        return ok({"running": reports.running(who.sub, request.query_params.get("deck_id") or None)})

    @route("/reports/{rid}", "GET")
    async def get_report(request: Request, who: Caller) -> Response:
        return ok(reports.get(who.sub, request.path_params["rid"]))

    @route("/reports/{rid}/forge", "GET")
    async def report_forge_status(request: Request, who: Caller) -> Response:
        from .report_view import forge_status

        return ok(forge_status(reports.get(who.sub, request.path_params["rid"])))

    @route("/reports/{rid}/forge/more", "POST", write=True)
    async def report_more_games(request: Request, who: Caller) -> Response:
        report = await reports.play_more(who.sub, request.path_params["rid"])
        return ok(report, 202)

    @route("/reports/{rid}/forge/stop", "POST", write=True)
    async def report_stop(request: Request, who: Caller) -> Response:
        return ok(reports.stop(who.sub, request.path_params["rid"]))

    @route("/reports/{rid}", "DELETE", write=True)
    async def delete_report(request: Request, who: Caller) -> Response:
        reports.delete(who.sub, request.path_params["rid"], client_id=who.actor if who.via == "api" else None)
        return ok({})

    @route("/activity", "GET")
    async def activity(request: Request, who: Caller) -> Response:
        limit = parse_limit(request.query_params.get("limit"), 50, 1000)
        if who.via == "api":
            rows = [r for r in state.db.audit_for_user(who.sub, 1000) if r.get("client_id") == who.actor]
            return ok({"events": rows[:limit]})
        return ok({"events": state.db.audit_for_user(who.sub, limit)})


__all__ = ["Caller", "add_api_routes", "caller_for", "fail", "json_body"]
