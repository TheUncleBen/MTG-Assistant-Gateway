from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Annotated, Any, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver import Context
from mcp_types import CallToolResult
from pydantic import Field

from ..busy import outage
from ..cards import PICKER_CARD_URI, PRINTINGS_CARD_URI, ask_choices, tool_meta, with_card
from ..schemas import change_for_assistant
from . import bulk
from .service import SUGGESTED_WAIT_SECONDS, ScanError, ScanService, parse_cards, parse_text

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from ..cards import CardLinks

LISTED_SESSIONS = 50

PRINTINGS_NOTE = (
    "In an app that shows cards, every printing with its picture is on the card in the chat, where the "
    "user can tap the one they mean. Otherwise ask which set, then call again with set_code."
)

CARD_FIELDS = (
    "name",
    "set",
    "set_name",
    "collector_number",
    "scryfall_id",
    "image_small",
    "finishes",
    "scryfall_uri",
)


def _sub() -> str:
    token = get_access_token()
    if token is None or not token.subject:
        raise RuntimeError("no authenticated user on this request")
    return token.subject


def not_looked_up(name: str, retry_in: int) -> ScanError:
    if retry_in > 0:
        return ScanError(
            "rate_limited",
            f"{outage('slow_down', 'Scryfall')} “{name}” was not looked up yet. Try again after the "
            "wait in retry_in (seconds).",
            extra={"retry_in": retry_in},
        )
    return ScanError(
        "busy",
        f"The card lookups took too long, so “{name}” was not looked up yet. Try again.",
        extra={"retry_in": SUGGESTED_WAIT_SECONDS},
    )


def _err(exc: ScanError) -> dict[str, Any]:
    return {"ok": False, "error": exc.kind, "message": str(exc), **getattr(exc, "extra", {})}


_PAGE_ONLY = (
    "image_small",
    "image_normal",
    "image_art",
    "image_large",
    "scryfall_uri",
    "prices",
    "in_binder",
    "set_named",
)


def _slim(card: Any) -> Any:
    if isinstance(card, dict):
        return {k: v for k, v in card.items() if k not in _PAGE_ONLY}
    return card


def _for_assistant(out: dict[str, Any]) -> dict[str, Any]:
    out = dict(out)
    for key in ("cards", "items"):
        if isinstance(out.get(key), list):
            out[key] = [
                {**_slim(it), "card": _slim(it.get("card"))}
                if isinstance(it, dict) and "card" in it
                else _slim(it)
                for it in out[key]
            ]
    if isinstance(out.get("changes"), list):
        out["changes"] = [change_for_assistant(c) for c in out["changes"]]
    if isinstance(out.get("change_batches"), list):
        out["change_batches"] = [[change_for_assistant(c) for c in b] for b in out["change_batches"]]
    return out


def _finish_asked(r: Any) -> bool:
    return isinstance(r.foil, bool) and (r.input.foil is not None or (r.foil and r.status == "printing"))


def _picker_rows(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for it in items:
        card = it.get("card") or None
        rows.append(
            {
                "input_name": (it.get("input") or {}).get("name"),
                "quantity": it.get("quantity"),
                "status": it.get("status"),
                "note": it.get("note"),
                "suggestions": list(it.get("suggestions") or [])[:6],
                "foil": it.get("foil"),
                "finish": it.get("finish"),
                "card": {k: card.get(k) for k in CARD_FIELDS if card.get(k) is not None} if card else None,
            }
        )
    return rows


def summarize_sets(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sets: dict[str, dict[str, Any]] = {}
    for c in cards:
        code = str(c.get("set") or "").lower()
        row = sets.setdefault(
            code,
            {
                "set": code,
                "set_name": c.get("set_name"),
                "printings": 0,
                "newest": c.get("released_at"),
                "finishes": [],
            },
        )
        row["printings"] += 1
        for f in c.get("finishes") or []:
            if f not in row["finishes"]:
                row["finishes"].append(f)
    return sorted(sets.values(), key=lambda r: str(r.get("newest") or ""), reverse=True)


def add_scan_tools(
    server: MCPServer, service: ScanService, *, links: CardLinks | None = None, public_url: str = ""
) -> None:
    @server.tool(
        name="resolve_cards",
        title="Resolve card names to exact cards",
        description=(
            "Turn card names (photos, a typed list, a decklist) into exact Magic cards via Scryfall: "
            "cards ({name, set?, collector_number?, quantity?}) or text (one per line, e.g. '2 Sol "
            "Ring (CMR) 472'). Status: exact, printing (by set and number), fuzzy (name corrected: "
            "confirm with the user), ambiguous or not_found (with suggestions), or conflict (set and "
            "number are another card, in requested: ask). No set: Scryfall's default printing if on "
            "paper, else the newest paper one (newer_printings: those passed over). Returns a decklist "
            "and changes for propose_deck_changes. In an app that shows cards the user confirms them "
            "first: wait. One lookup per account at a time (else busy, suggested_wait). Does not touch "
            "Archidekt."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": True},
        meta=tool_meta(PICKER_CARD_URI) if links is not None else None,
    )
    async def resolve_cards(
        ctx: Context,
        cards: list[dict[str, Any] | str] | None = None,
        text: str | None = None,
    ) -> CallToolResult:
        try:
            unread: list[str] = []
            inputs = parse_cards(cards) if cards else parse_text(text or "", unread)
            if not inputs:
                raise ScanError("invalid", "Give `cards` or `text` with at least one card.")
            waited: list[float] = []
            results = await service.resolve(inputs, owner=_sub(), waited=waited)
            results = await _ask_about_ambiguous(ctx, results)
        except ScanError as exc:
            return with_card(_err(exc), None)
        described = service.describe(results)
        out = {"ok": True, **_for_assistant(described)}
        if unread:
            out["unread_lines"] = unread[:20]
        if waited and waited[0] >= 1:
            out["waited_seconds"] = round(waited[0])
        return with_card(out, {"rows": _picker_rows(described["cards"])} if links is not None else None)

    async def _ask_about_ambiguous(ctx: Context, results: list[Any]) -> list[Any]:
        asks = [
            (i, r) for i, r in enumerate(results) if r.status in ("ambiguous", "not_found") and r.suggestions
        ]
        if not asks:
            return results
        questions = [
            {"key": f"q{i}", "title": f"Which card is “{r.input.name}”?", "options": list(r.suggestions)[:12]}
            for i, r in asks
        ]
        answers = await ask_choices(
            ctx, "Some names matched several cards. Pick the ones you meant.", questions
        )
        if not answers:
            return results
        redo: list[tuple[int, Any]] = []
        for i, r in asks:
            picked = answers.get(f"q{i}")
            if picked:
                redo.append((i, replace(r.input, name=picked, art_hash="")))
        if not redo:
            return results
        try:
            fresh = await service.resolve([inp for _, inp in redo], owner=_sub())
        except ScanError:
            return results
        out = list(results)
        for (i, inp), res in zip(redo, fresh, strict=True):
            if res.status == "deferred":
                kept = out[i]
                note = f"the pick “{inp.name}” could not be checked yet; ask again"
                out[i] = replace(kept, note=f"{kept.note}; {note}" if kept.note else note)
                continue
            original = results[i].input
            picked_note = f"picked from the suggestions for “{original.name}”"
            res = replace(res, input=original, note=f"{res.note}; {picked_note}" if res.note else picked_note)
            out[i] = res
        return out

    @server.tool(
        name="card_printings",
        title="List the printings of a card",
        description=(
            "A Magic card's printings from Scryfall (set, set name, collector number, release date, "
            "rarity, finishes): released paper printings newest first (the first is the default when "
            "no set is named), then previews and non-paper ones (paper false). oracle_id (from "
            "resolve_cards) or name; narrow with set_code and finish. matching_total match; "
            "returned_count are in cards (truncated: limit cut it); sets: every set it was printed in "
            "(sets_total, sets_truncated). In an app that shows cards the user taps the printing: wait "
            "for that pick. Does not touch Archidekt."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": True},
        meta=tool_meta(PRINTINGS_CARD_URI) if links is not None else None,
    )
    async def card_printings(
        oracle_id: Annotated[str | None, Field(description="The card's Scryfall oracle ID.")] = None,
        name: Annotated[str | None, Field(description="Or the card's name.")] = None,
        set_code: Annotated[str | None, Field(description="Only printings from this set, e.g. cmr.")] = None,
        finish: Annotated[
            Literal["nonfoil", "foil", "etched"] | None, Field(description="Only printings that come in it.")
        ] = None,
        limit: Annotated[int, Field(description="Rows to return, 1 to 175.")] = 25,
    ) -> CallToolResult:
        try:
            if not oracle_id:
                if not name:
                    raise ScanError("invalid", "Give oracle_id or name.")
                try:
                    results = await service.resolve(parse_cards([{"name": name}]), owner=_sub())
                    if results and results[0].status == "deferred":
                        raise not_looked_up(name, service.scryfall.retry_in())
                except ScanError as exc:
                    kept = None
                    if exc.kind in ("unavailable", "rate_limited", "busy"):
                        kept = await service.oracle_from_copy(name)
                    if kept is None:
                        raise
                    results = []
                    oracle_id, name = kept
                if not oracle_id:
                    card = results[0].card if results else None
                    if not card or not card.get("oracle_id"):
                        raise ScanError("not_found", f"No card is called “{name}”.")
                    oracle_id = str(card["oracle_id"])
                    name = str(card.get("name") or name)
            out = await service.printings(oracle_id, owner=_sub())
        except ScanError as exc:
            return with_card(_err(exc), None)
        cards = [c for c in out.get("cards", []) if isinstance(c, dict)]
        sets = summarize_sets(cards)
        if set_code:
            want = set_code.strip().lower()
            cards = [c for c in cards if str(c.get("set") or "").lower() == want]
        if finish:
            cards = [c for c in cards if finish in (c.get("finishes") or [])]
        shown = max(1, min(int(limit or 25), 175))
        rows = [_slim(c) for c in cards[:shown]]
        data = {
            "ok": True,
            "oracle_id": oracle_id,
            "name": name or (cards[0].get("name") if cards else None),
            "matching_total": len(cards),
            "returned_count": len(rows),
            "cards": rows,
            "truncated": len(cards) > shown,
            "has_more": len(cards) > shown or bool(out.get("has_more")),
            "scryfall_more_pages": bool(out.get("has_more")),
            "total_cards": out.get("total_cards"),
            "sets": sets[:shown],
            "sets_total": len(sets),
            "sets_truncated": len(sets) > shown,
            "sets_scope": "the sets the card was printed in, not narrowed by set_code or finish",
            "note": PRINTINGS_NOTE,
        }
        if out.get("from_local_copy"):
            data["from_local_copy"] = True
            data["as_of"] = out.get("as_of")
            as_of = out.get("as_of")
            data["note"] = "\n".join([bulk.as_of_line(as_of), bulk.prices_line(as_of), PRINTINGS_NOTE])
        card = None
        if links is not None:
            card = {
                "link": links.issue(_sub(), "printings", oracle_id),
                "name": data["name"],
                "oracle_id": oracle_id,
                "total": data["total_cards"],
            }
        return with_card(data, card)

    @server.tool(
        name="save_scan_session",
        title="Save a scan session",
        description=(
            "Resolve cards (same input as resolve_cards) and store them as a named scan session for the "
            "signed-in user, so they can be reviewed at the gateway's /scan page or fetched later with "
            "get_scan_session. Nothing is sent to Archidekt."
        ),
        annotations={"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True},
    )
    async def save_scan_session(
        name: str, cards: list[dict[str, Any] | str] | None = None, text: str | None = None
    ) -> dict[str, Any]:
        try:
            unread: list[str] = []
            inputs = parse_cards(cards) if cards else parse_text(text or "", unread)
            if not inputs:
                raise ScanError("invalid", "Give `cards` or `text` with at least one card.")
            results = await service.resolve(inputs, owner=_sub())
            items = [
                {
                    "quantity": r.input.quantity,
                    "name": (r.card or {}).get("name") or r.input.name,
                    "status": r.status,
                    "note": r.note,
                    "card": None if r.status == "conflict" else r.card,
                    **({"foil": r.foil} if _finish_asked(r) else {}),
                    **({"finish": "etched"} if r.etched else {}),
                }
                for r in results
            ]
            session = service.new_session(_sub(), name, items, source="assistant")
        except ScanError as exc:
            return _err(exc)
        return {"ok": True, **_for_assistant(session), **({"unread_lines": unread[:20]} if unread else {})}

    @server.tool(
        name="list_scan_sessions",
        title="List my scan sessions",
        description=(
            "List the signed-in user's card scan sessions (from the gateway's /scan page or "
            "save_scan_session), newest first, with card counts and how many cards still need review."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": False},
    )
    async def list_scan_sessions() -> dict[str, Any]:
        rows = service.store.list(_sub(), LISTED_SESSIONS + 1)
        if len(rows) <= LISTED_SESSIONS:
            return {"ok": True, "sessions": rows}
        return {
            "ok": True,
            "sessions": rows[:LISTED_SESSIONS],
            "has_more": True,
            "note": f"The newest {LISTED_SESSIONS} are listed. An older one is still read by its name or ID "
            "with get_scan_session.",
        }

    @server.tool(
        name="get_scan_session",
        title="Get a scan session",
        description=(
            "One of the user's scan sessions, by ID (scan_…) or name: the resolved cards, a decklist text "
            "and changes (adds) for propose_deck_changes. Items without a card were not resolved: ask the "
            "user about them."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": False},
    )
    async def get_scan_session(session: str) -> dict[str, Any]:
        try:
            return {"ok": True, **_for_assistant(service.find_session(_sub(), session))}
        except ScanError as exc:
            return _err(exc)

    @server.tool(
        name="propose_delete_scan_session",
        title="Ask to delete a scan session",
        description=(
            "Ask the user to delete one of their scan sessions (id or name), only when they asked. It "
            "deletes nothing itself: delete_url opens the Scan page with the Delete question open, where "
            "only the user's press deletes it."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": False},
    )
    async def propose_delete_scan_session(session: str) -> dict[str, Any]:
        try:
            found = service.find_session(_sub(), session)
        except ScanError as exc:
            return _err(exc)
        return {
            "ok": True,
            "deleted": False,
            "delete_url": f"{public_url}/scan?delete={found['id']}",
            "message": (
                f"Nothing is deleted until the user presses Yes under “{found['name']}” on that page; "
                "give them the link. It can't be undone, and nothing changes on Archidekt."
            ),
        }
