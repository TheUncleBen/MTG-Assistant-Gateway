from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import OrderedDict
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import cardquery as cq
from . import cardsearch_view as cv
from . import prefs, ui
from .busy import outage
from .pages import NO_STORE, _csrf, browser_session, login_redirect_here
from .scan.service import ScanError
from .theme import esc as _esc
from .theme import icon, in_app, render, stylesheet_link

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

logger = logging.getLogger(__name__)

CARDS_CSP = (
    "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "manifest-src 'self'; connect-src 'self'; "
    "img-src 'self' https://cards.scryfall.io; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
MAX_QUERY = 100
SEARCH_PAGES = 200


TEXT_TTL = 6 * 3600
TEXT_MAX = 500
ABSENT_TTL = 1800


CARDS_PURPOSE = "Every Magic card. Open one for its text, rulings and printings, or add it to a deck."


def _face(f: dict[str, Any]) -> dict[str, str]:
    pt = f"{f.get('power')}/{f.get('toughness')}" if f.get("power") or f.get("toughness") else ""
    return {
        "name": str(f.get("name") or ""),
        "mana": str(f.get("mana_cost") or ""),
        "type": str(f.get("type_line") or ""),
        "text": str(f.get("oracle_text") or ""),
        "pt": pt,
        "loyalty": str(f.get("loyalty") or ""),
        "flavor": str(f.get("flavor_text") or ""),
    }


def _https_on(url: Any, hosts: tuple[str, ...]) -> str:
    if not isinstance(url, str) or len(url) > 500 or re.search(r"[\\@\s\x00-\x1f\x7f]", url):
        return ""
    parts = urlsplit(url)
    host = parts.hostname or ""
    return url if parts.scheme == "https" and host in hosts and parts.netloc == host else ""


def card_links(card: dict[str, Any]) -> dict[str, str]:
    related = card.get("related_uris") or {}
    buy = card.get("purchase_uris") or {}
    out: dict[str, str] = {}
    if edhrec := _https_on(related.get("edhrec"), ("edhrec.com",)):
        out["edhrec"] = edhrec
    partner = buy.get("tcgplayer")
    if isinstance(partner, str):
        target = (parse_qs(urlsplit(partner).query).get("u") or [""])[0]
        if tcg := _https_on(target, ("www.tcgplayer.com", "tcgplayer.com")):
            out["tcgplayer"] = tcg
    return out


def back_image(card: dict[str, Any]) -> str:
    faces = [f for f in card.get("card_faces") or [] if isinstance(f, dict)]
    if len(faces) < 2:
        return ""
    uris = faces[1].get("image_uris") or {}
    return _https_on(uris.get("normal"), ("cards.scryfall.io",))


def card_text(card: dict[str, Any]) -> dict[str, Any]:
    faces = [_face(f) for f in card.get("card_faces") or [] if isinstance(f, dict)]
    own = _face(card)
    if len(faces) < 2 and faces:
        own = {**own, **{k: v for k, v in faces[0].items() if v}}
        faces = []
    legal = ",".join(sorted(k for k, v in (card.get("legalities") or {}).items() if v == "legal"))
    prices = card.get("prices") or {}
    rank = card.get("edhrec_rank")
    return {
        "name": str(card.get("name") or ""),
        "text": own["text"],
        "pt": own["pt"],
        "loyalty": own["loyalty"],
        "flavor": own["flavor"],
        "faces": faces,
        "artist": str(card.get("artist") or ""),
        "price": str(prices.get("usd") or ""),
        "rank": str(rank) if isinstance(rank, int) else "",
        "legal": legal,
        "gc": bool(card.get("game_changer")),
        "id": str(card.get("id") or ""),
        "back_img": back_image(card),
        "links": card_links(card),
    }


class TextCache:
    def __init__(self, *, ttl: float = TEXT_TTL, max_items: int = TEXT_MAX):
        self.ttl = ttl
        self.max_items = max_items
        self._items: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._inflight: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._absent: OrderedDict[str, tuple[float, str]] = OrderedDict()

    @staticmethod
    def key(name: str) -> str:
        return " ".join(name.split()).casefold()

    def get(self, name: str) -> dict[str, Any] | None:
        k = self.key(name)
        hit = self._items.get(k)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            self._items.pop(k, None)
            return None
        self._items.move_to_end(k)
        return hit[1]

    def put(self, name: str, text: dict[str, Any]) -> None:
        k = self.key(name)
        self._items[k] = (time.monotonic() + self.ttl, text)
        self._items.move_to_end(k)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)

    def _missing(self, k: str) -> ScanError | None:
        hit = self._absent.get(k)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            self._absent.pop(k, None)
            return None
        return ScanError("not_found", hit[1])

    async def fetch(self, name: str, source: Any) -> dict[str, Any]:
        k = self.key(name)
        while True:
            if (hit := self.get(name)) is not None:
                return hit
            if (missing := self._missing(k)) is not None:
                raise missing
            waiting = self._inflight.get(k)
            if waiting is None:
                break
            try:
                return await asyncio.shield(waiting)
            except ScanError as exc:
                if exc.kind == "busy":
                    continue
                raise
            except asyncio.CancelledError:
                task = asyncio.current_task()
                if waiting.cancelled() and not (task is not None and task.cancelling()):
                    continue
                raise
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._inflight[k] = fut
        try:
            text = card_text(await source(name))
            self.put(name, text)
            fut.set_result(text)
            return text
        except asyncio.CancelledError:
            fut.cancel()
            raise
        except BaseException as exc:
            if isinstance(exc, ScanError) and exc.kind == "not_found":
                self._absent[k] = (time.monotonic() + ABSENT_TTL, str(exc))
                while len(self._absent) > self.max_items:
                    self._absent.popitem(last=False)
            fut.set_exception(exc)
            raise
        finally:
            self._inflight.pop(k, None)
            if fut.done() and not fut.cancelled():
                fut.exception()


RULINGS_TTL = 24 * 3600
RULINGS_MAX = 300


class RulingsCache:
    def __init__(self, *, ttl: float = RULINGS_TTL, max_items: int = RULINGS_MAX):
        self.ttl = ttl
        self.max_items = max_items
        self._items: OrderedDict[str, tuple[float, list[dict[str, str]]]] = OrderedDict()

    def get(self, card_id: str) -> list[dict[str, str]] | None:
        hit = self._items.get(card_id)
        if hit is None or hit[0] < time.monotonic():
            self._items.pop(card_id, None)
            return None
        self._items.move_to_end(card_id)
        return hit[1]

    def put(self, card_id: str, rows: list[dict[str, str]]) -> None:
        self._items[card_id] = (time.monotonic() + self.ttl, rows)
        self._items.move_to_end(card_id)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)


def clean_query(raw: str | None) -> str:
    return " ".join((raw or "").split())[:MAX_QUERY]


START_HTML = ui.empty(
    "Find a card",
    "Type a card name or pick a filter. Paper cards only, unless you change\u00a0Games.",
)
NO_MATCH_HTML = ui.empty("No card matches these filters", "Check the spelling, or take a filter away.")


def add_cardsearch_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings
    decks = state.decks
    texts = TextCache()
    state.card_texts = texts

    @server.custom_route("/cards/api/text", methods=["GET"], include_in_schema=False)
    async def text_api(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
        name = clean_query(request.query_params.get("name"))
        if len(name) < 2 or len(name) > MAX_QUERY:
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "name is required"}, 400, headers=NO_STORE
            )
        scan = state.scan
        if scan is None:
            return JSONResponse(
                {"ok": False, "error": "unavailable", "message": "Card lookup is switched off."},
                503,
                headers=NO_STORE,
            )

        async def source(n: str) -> dict[str, Any]:
            return await scan.named_raw(n, owner=sub)

        try:
            text = await texts.fetch(name, source)
        except ScanError as exc:
            status = {"not_found": 404, "rate_limited": 429, "busy": 429}.get(exc.kind, 503)
            return JSONResponse(
                {"ok": False, "error": exc.kind, "message": str(exc)}, status, headers=NO_STORE
            )
        return JSONResponse(
            {"ok": True, "card": text},
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    rulings_cache = RulingsCache()
    state.card_rulings = rulings_cache

    @server.custom_route("/cards/api/rulings", methods=["GET"], include_in_schema=False)
    async def rulings_api(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
        name = clean_query(request.query_params.get("name"))
        if len(name) < 2:
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "name is required"}, 400, headers=NO_STORE
            )
        scan = state.scan
        if scan is None:
            return JSONResponse(
                {"ok": False, "error": "unavailable", "message": "Card lookup is switched off."},
                503,
                headers=NO_STORE,
            )

        async def source(n: str) -> dict[str, Any]:
            return await scan.named_raw(n, owner=sub)

        try:
            text = await texts.fetch(name, source)
            card_id = str(text.get("id") or "")
            rows = rulings_cache.get(card_id)
            if rows is None:
                rows = await scan.rulings(card_id, owner=sub)
                rulings_cache.put(card_id, rows)
        except ScanError as exc:
            status = {"not_found": 404, "rate_limited": 429, "busy": 429}.get(exc.kind, 503)
            return JSONResponse(
                {"ok": False, "error": exc.kind, "message": str(exc)}, status, headers=NO_STORE
            )
        return JSONResponse(
            {"ok": True, "name": text.get("name") or name, "rulings": rows},
            headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
        )

    def page(title: str, body: str, *, sub: str, sid: str | None, status: int = 200) -> Response:
        user = state.db.get_user(sub) or {}
        admin = bool(s.admin_group and s.admin_group in (user.get("groups") or []))
        resp = render(
            title,
            ui.page_head(title, CARDS_PURPOSE if title == "Cards" else "") + body,
            site=s.server_name,
            status=status,
            signed_in=True,
            csrf=_csrf(s, sid),
            admin=admin,
            sub=sub,
            wide=True,
            heading=False,
            current="/search",
            head_extra=(
                f"{stylesheet_link('deck.css')}<style>{cv.CROSS_CSS}{cv.CARDS_CSS}</style>"
                "<script src='/static/cardview.js' defer></script>"
                + ("<script src='/static/printpick.js' defer></script>" if state.prices is not None else "")
                + "<script src='/static/searchpanel.js' defer></script>"
                "<script src='/static/cardsearch.js' defer></script>"
            ),
        )
        resp.headers["Content-Security-Policy"] = CARDS_CSP
        return resp

    def problem_text(exc: ScanError) -> str:
        return {
            "rate_limited": outage("slow_down", "Scryfall", again=True),
            "unavailable": outage("unavailable", "Scryfall", again=True),
            "busy": "Your other card lookups are still running. Try again when they finish.",
            "invalid": f"Scryfall could not read that search: {exc}",
            "too_long": "This search is too long. Remove some filters or words.",
            "off": str(exc),
        }.get(exc.kind, f"The cards could not be looked up: {exc}")

    def card_sort(request: Request, sub: str) -> tuple[str, str]:
        return prefs.sort_choice(
            state.db,
            sub,
            request,
            "cards",
            sorts=[v for v, _ in cq.ORDERS],
            default=cq.DEFAULT_ORDER,
            name="order",
            dirs=[v for v, _ in cq.DIRECTIONS],
            default_dir="auto",
        )

    async def run_search(f: cq.Filters, page_no: int, sub: str) -> dict[str, Any]:
        scan = state.scan
        if scan is None:
            raise ScanError("off", "Card lookup is switched off on this gateway.")
        query = cq.scryfall_query(f)
        if len(query) > cq.MAX_QUERY:
            raise ScanError("too_long", f"The search is {len(query)} characters, over {cq.MAX_QUERY}.")
        out = await scan.search_cards(query, order=f.order, direction=f.dir, page=page_no, owner=sub)
        if page_no >= SEARCH_PAGES:
            out = {**out, "has_more": False}
        return out

    def add_reason(sub: str) -> tuple[bool, str]:
        linked = decks.status(sub)["linked"]
        return (
            linked,
            "" if linked else "Link your Archidekt account on the Account page to add cards to a deck.",
        )

    def watched_of(sub: str) -> frozenset[str] | None:
        if state.prices is None:
            return None
        return cv.watched_names(state.prices.watched_cards(sub))

    def view_of(request: Request, sub: str) -> tuple[str, bool]:
        return prefs.view_choice(state.db, sub, request, "cards", cv.VIEWS, "grid")

    @server.custom_route("/cards/api/search", methods=["GET"], include_in_schema=False)
    async def search_api(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
        if not prefs.from_this_site(request):
            return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers=NO_STORE)
        f = cq.parse(request.query_params)
        f.order, f.dir = card_sort(request, sub)
        view, remember = view_of(request, sub)
        try:
            page_no = max(1, min(int(request.query_params.get("page") or 1), SEARCH_PAGES))
        except ValueError:
            page_no = 1
        if not f.chosen():
            return JSONResponse(
                {"ok": True, "html": "", "total": 0, "has_more": False, "page": 1, "empty": True},
                headers=NO_STORE,
            )
        try:
            out = await run_search(f, page_no, sub)
        except ScanError as exc:
            status = {"rate_limited": 429, "busy": 429, "invalid": 400, "too_long": 400}.get(exc.kind, 503)
            return JSONResponse(
                {"ok": False, "error": exc.kind, "message": problem_text(exc)}, status, headers=NO_STORE
            )
        linked, reason = add_reason(sub)
        printing = f.shows_printings()
        watched = watched_of(sub)
        if page_no > 1:
            html_out = cv.results_items_html(
                out["cards"], view=view, can_add=linked, reason=reason, printing=printing, watched=watched
            )
        else:
            html_out = (
                cv.results_list_html(
                    out["cards"],
                    view=view,
                    can_add=linked,
                    reason=reason,
                    printing=printing,
                    linked=linked,
                    watched=watched,
                )
                if out["cards"]
                else NO_MATCH_HTML
            )
        resp = JSONResponse(
            {
                "ok": True,
                "html": html_out,
                "total": out.get("total_cards"),
                "has_more": out.get("has_more", False),
                "page": page_no,
                "count": len(out["cards"]),
                "warnings": out.get("warnings", []),
                "query": cq.scryfall_query(f),
            },
            headers=NO_STORE,
        )
        return (
            prefs.remember_view(
                state.db, sub, resp, "cards", view, secure=s.public_url.startswith("https://")
            )
            if remember
            else resp
        )

    @server.custom_route("/cards/api/options", methods=["GET"], include_in_schema=False)
    async def options_api(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
        scan = state.scan
        if scan is None:
            return JSONResponse(
                {"ok": False, "error": "unavailable", "message": "Card lookup is switched off."},
                503,
                headers=NO_STORE,
            )
        try:
            out = dict(await scan.search_options())
        except ScanError as exc:
            status = {"rate_limited": 429, "busy": 429}.get(exc.kind, 503)
            return JSONResponse(
                {"ok": False, "error": exc.kind, "message": problem_text(exc)}, status, headers=NO_STORE
            )
        out["criteria"] = [{"code": v, "name": label} for v, label in cq.CRITERIA]
        cache = "no-store" if out.get("partial") else "private, max-age=3600"
        return JSONResponse(
            {"ok": True, **out}, headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"}
        )

    @server.custom_route("/cards", methods=["GET"], include_in_schema=False)
    async def cards_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request)
        if state.scan is not None:
            state.scan.ensure_search_options()
        f = cq.parse(request.query_params)
        f.order, f.dir = card_sort(request, sub)
        view, remember = view_of(request, sub)
        linked, reason = add_reason(sub)
        results = ""
        total: int | None = None
        has_more = False
        status_html = ""
        if f.chosen():
            try:
                out = await run_search(f, 1, sub)
            except ScanError as exc:
                status_html = f"<p class='notice error'>{_esc(problem_text(exc))}</p>"
            else:
                total = out.get("total_cards")
                has_more = bool(out.get("has_more"))
                results = (
                    cv.results_list_html(
                        out["cards"],
                        view=view,
                        can_add=linked,
                        reason=reason,
                        printing=f.shows_printings(),
                        linked=linked,
                        watched=watched_of(sub),
                    )
                    if out["cards"]
                    else NO_MATCH_HTML
                )
        else:
            results = START_HTML
        folded = state.db.get_pref(sub, prefs.CARDS_FILTERS) != "open"
        filters = cv.filters_html(f, view=view, total=total, folded=folded)
        body = f"<section class='panel spanel cs-panel'>{filters}"
        if not linked:
            body += (
                f"<p class='readonly' id='cs-noadd'>{icon('link')}<span>Cards can be read but not "
                "added: no Archidekt account is linked.</span>"
                "<a href='/account/details/archidekt'>Link it under Account details</a></p>"
            )
        body += "</section>"
        more = (
            "<div class='cs-more-wrap' id='cs-more'"
            + ("" if has_more else " hidden")
            + "><button type='button' class='btn' data-more>Load more cards</button></div>"
        )
        body += (
            "<section class='cs-out'>"
            + ((cv.HINT_APP_HTML if in_app() else cv.HINT_HTML) if state.prices is not None else "")
            + f"<div id='cs-status' class='cs-status' role='status'>{status_html}</div>"
            + f"<div id='cs-results' class='cs-results' data-linked='{'1' if linked else ''}'>{results}</div>"
            + more
            + f"<template id='cs-start'>{START_HTML}</template>"
            + "</section>"
        )
        resp = page("Cards", body, sub=sub, sid=sid)
        return (
            prefs.remember_view(
                state.db, sub, resp, "cards", view, secure=s.public_url.startswith("https://")
            )
            if remember
            else resp
        )
