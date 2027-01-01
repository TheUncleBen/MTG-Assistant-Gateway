from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .theme import CARD_SIZE, CARD_SIZE_PAGES, VIEW_COOKIE, VIEW_KINDS

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .db import Database

VIEW = "view."
SORT = "sort."
SORT_KINDS = ("decks", "collection", "profile", "cards", "search", "precons")
_SORT_WORD = re.compile(r"-?[A-Za-z0-9_]{1,40}")
CARD_SIZES = ("s", "m", "l")
DECKSTATS = "deckstats"
EDHPLAY_STEPS = "edhplay.steps"
SCAN_INTRO = "scan.intro"
STACK = "stack:"
BINDER_ADD = "binder.add"
WATCH_ADD = "watch.add"
WATCH_ALERTS = "watch.alerts"
_ALERT_HI = {"pct": 1000, "above": 1_000_000, "below": 1_000_000, "drop": 100, "rise": 1000, "floor": 1000}
_FINISHES = ("nonfoil", "foil", "etched")
_CONDITIONS = ("NM", "LP", "MP", "HP", "DMG")
_LANGUAGES = ("EN", "ES", "FR", "DE", "IT", "PT", "JA", "KO", "RU", "ZHS", "ZHT")
MAX_STACK_ORDERS = 150
MAX_STACK_NAMES = 300
FORGOTTEN = "prefs.forgotten"
CARDS_FILTERS = "cards.filters"
CARDS_FILTERS_STATES = ("open", "closed")

CARD_SIZE_NAMES = (CARD_SIZE, *(f"{CARD_SIZE}.{page}" for page in CARD_SIZE_PAGES))

_STACK_NAME = re.compile(r"stack:(\d{1,12}):([a-z0-9_-]{0,40})")
_WORD = re.compile(r"[a-z0-9_-]{1,40}")


def valid(name: str, value: Any) -> bool:
    if name.startswith(SORT):
        return (
            name[len(SORT) :] in SORT_KINDS
            and isinstance(value, dict)
            and set(value) <= {"sort", "dir"}
            and isinstance(value.get("sort"), str)
            and bool(_SORT_WORD.fullmatch(value["sort"]))
            and (value.get("dir") is None or value["dir"] in ("auto", "asc", "desc"))
        )
    if name.startswith(VIEW):
        return name[len(VIEW) :] in VIEW_KINDS and isinstance(value, str) and bool(_WORD.fullmatch(value))
    if name in CARD_SIZE_NAMES:
        return value in CARD_SIZES
    if name == EDHPLAY_STEPS:
        return value is True
    if name == CARDS_FILTERS:
        return value in CARDS_FILTERS_STATES
    if name == SCAN_INTRO:
        return value is True or value == "seen"
    if name == BINDER_ADD:
        return (
            isinstance(value, dict)
            and set(value) <= {"finish", "condition", "language"}
            and value.get("finish", "nonfoil") in _FINISHES
            and value.get("condition", "NM") in _CONDITIONS
            and value.get("language", "EN") in _LANGUAGES
        )
    if name == WATCH_ADD:
        pct = value.get("alert_pct") if isinstance(value, dict) else None
        return (
            isinstance(value, dict)
            and set(value) <= {"finish", "alert_pct"}
            and value.get("finish", "nonfoil") in _FINISHES
            and (
                pct is None
                or (isinstance(pct, int | float) and not isinstance(pct, bool) and 0 < pct <= 1000)
            )
        )
    if name == WATCH_ALERTS:
        return (
            isinstance(value, dict)
            and set(value) <= set(_ALERT_HI)
            and all(
                isinstance(v, int | float) and not isinstance(v, bool) and 0 < v <= _ALERT_HI[k]
                for k, v in value.items()
            )
        )
    if name == DECKSTATS:
        return (
            isinstance(value, dict)
            and len(value) <= 12
            and all(
                isinstance(k, str)
                and _WORD.fullmatch(k)
                and (isinstance(v, bool) or (isinstance(v, str) and len(v) <= 40))
                for k, v in value.items()
            )
        )
    if _STACK_NAME.fullmatch(name):
        return (
            isinstance(value, list)
            and 0 < len(value) <= MAX_STACK_NAMES
            and all(isinstance(v, str) and len(v) <= 120 for v in value)
        )
    return False


def save(db: Database, sub: str, name: str, value: Any) -> bool:
    if value is None:
        if not (valid_name(name)):
            return False
        db.delete_pref(sub, name)
        return True
    if not valid(name, value):
        return False
    return db.set_pref(sub, name, value, keep_newest=(STACK, MAX_STACK_ORDERS))


def valid_name(name: str) -> bool:
    return (
        (name.startswith(VIEW) and name[len(VIEW) :] in VIEW_KINDS)
        or (name.startswith(SORT) and name[len(SORT) :] in SORT_KINDS)
        or name
        in (*CARD_SIZE_NAMES, DECKSTATS, EDHPLAY_STEPS, SCAN_INTRO, BINDER_ADD, WATCH_ADD, WATCH_ALERTS)
        or bool(_STACK_NAME.fullmatch(name))
    )


def forget(db: Database, sub: str) -> int:
    n = db.delete_prefs(
        sub,
        names=(*CARD_SIZE_NAMES, DECKSTATS, EDHPLAY_STEPS, SCAN_INTRO),
        prefixes=(VIEW, SORT, STACK),
    )
    db.set_pref(sub, FORGOTTEN, True)
    return n


def choices(db: Database, sub: str, name: str) -> dict[str, Any]:
    value = db.get_pref(sub, name)
    return value if isinstance(value, dict) and valid(name, value) else {}


def alert_defaults(db: Database, sub: str) -> dict[str, float]:
    from .prices import DEFAULT_ALERTS

    value = db.get_pref(sub, WATCH_ALERTS)
    if isinstance(value, dict) and valid(WATCH_ALERTS, value):
        return {k: float(v) for k, v in value.items()}
    return dict(DEFAULT_ALERTS)


def copies_refused(db: Database, sub: str) -> bool:
    return db.get_pref(sub, FORGOTTEN) is True


def card_sizes(db: Database, sub: str, page: str) -> dict[str, Any]:
    names = (CARD_SIZE, f"{CARD_SIZE}.{page}", f"{CARD_SIZE}.printings", FORGOTTEN)
    return {n: v for n in names if (v := db.get_pref(sub, n)) is not None}


def from_this_site(request: Request) -> bool:
    site = request.headers.get("sec-fetch-site")
    if site is not None:
        return site in ("none", "same-origin")
    here = _origin(_public_url(request))
    for header in ("origin", "referer"):
        value = request.headers.get(header)
        if value and value != "null" and _origin(value) != here:
            return False
    return True


def _public_url(request: Request) -> str:
    gateway = getattr(request.app.state, "gateway", None)
    url = getattr(getattr(gateway, "settings", None), "public_url", None)
    return url if isinstance(url, str) and url else str(request.base_url)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}".lower()


def view_choice(
    db: Database, sub: str, request: Request, kind: str, allowed: tuple[str, ...] | list[str], default: str
) -> tuple[str, bool]:
    allowed = tuple(allowed)
    stored = db.get_pref(sub, VIEW + kind)
    asked = request.query_params.get("view")
    if asked in allowed:
        if not from_this_site(request):
            return asked, False
        return asked, asked != stored or VIEW_COOKIE + kind in request.cookies
    if stored in allowed:
        return stored, VIEW_COOKIE + kind in request.cookies
    cookie = request.cookies.get(VIEW_COOKIE + kind)
    if cookie in allowed:
        if copies_refused(db, sub):
            return default, True
        return cookie, True
    return default, False


def sort_choice(
    db: Database,
    sub: str,
    request: Request,
    kind: str,
    *,
    sorts: Iterable[str],
    default: str,
    name: str = "sort",
    dirs: Iterable[str] = (),
    default_dir: str = "",
    dir_name: str = "dir",
) -> tuple[str, str]:
    assert kind in SORT_KINDS
    sorts, dirs = tuple(sorts), tuple(dirs)
    stored = db.get_pref(sub, SORT + kind)
    if not isinstance(stored, dict):
        stored = {}
    asked = request.query_params.get(name)
    asked_dir = request.query_params.get(dir_name) if dirs else None
    if asked in sorts:
        direction = (
            asked_dir if asked_dir in dirs else (stored.get("dir") if asked == stored.get("sort") else None)
        )
        if direction not in dirs:
            direction = default_dir
        if from_this_site(request):
            want: dict[str, Any] = {"sort": asked}
            if dirs:
                want["dir"] = direction
            if want != stored:
                db.set_pref(sub, SORT + kind, want)
        return asked, direction
    if stored.get("sort") in sorts:
        direction = stored.get("dir")
        return stored["sort"], direction if direction in dirs else default_dir
    return default, default_dir


def remember_view(
    db: Database, sub: str, response: Response, kind: str, view: str, *, secure: bool
) -> Response:
    assert kind in VIEW_KINDS
    db.set_pref(sub, VIEW + kind, view)
    response.delete_cookie(VIEW_COOKIE + kind, path="/", secure=secure, httponly=True, samesite="lax")
    return response


def page_prefs(db: Database, sub: str | None, *names: str) -> str:
    if not sub:
        return ""
    stored = db.get_prefs(sub)
    names = (*names, FORGOTTEN)
    out = {
        k: v for k, v in stored.items() if any(k == n or (n.endswith(":") and k.startswith(n)) for n in names)
    }
    blob = json.dumps(out, separators=(",", ":")).replace("<", "\\u003c")
    return f"<script id='mtg-prefs' type='application/json'>{blob}</script>"


SEQ_PER_MEMBER = 300
SEQ_MEMBERS = 500
_PAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_MAX_SEQ = 2**53 - 1


class SaveNumbers:
    def __init__(self, *, per_member: int = SEQ_PER_MEMBER, members: int = SEQ_MEMBERS) -> None:
        from collections import OrderedDict

        self.per_member, self.members = per_member, members
        self._subs: OrderedDict[str, OrderedDict[str, tuple[str, int]]] = OrderedDict()

    def get(self, sub: str, name: str) -> tuple[str, int] | None:
        mine = self._subs.get(sub)
        return mine.get(name) if mine is not None else None

    def keep(self, sub: str, name: str, page: str, seq: int) -> None:
        from collections import OrderedDict

        mine = self._subs.get(sub)
        if mine is None:
            while len(self._subs) >= self.members:
                self._subs.popitem(last=False)
            mine = self._subs[sub] = OrderedDict()
        self._subs.move_to_end(sub)
        mine[name] = (page, seq)
        mine.move_to_end(name)
        while len(mine) > self.per_member:
            mine.popitem(last=False)

    def size(self) -> int:
        return sum(len(m) for m in self._subs.values())


def add_prefs_routes(server: MCPServer, state: AppState) -> None:
    from .api import caller_for, json_body

    numbers = SaveNumbers()

    async def who(request: Request, *, write: bool) -> str | Response:
        caller = await caller_for(state, request, write=write)
        if isinstance(caller, Response):
            return caller
        if caller.via != "browser":
            return JSONResponse(
                {"ok": False, "error": "browser_required", "message": "Only the gateway's pages use this."},
                403,
            )
        return caller.sub

    @server.custom_route("/api/v1/prefs", methods=["GET"], include_in_schema=False)
    async def get_prefs(request: Request) -> Response:
        sub = await who(request, write=False)
        if isinstance(sub, Response):
            return sub
        mine = {k: v for k, v in state.db.get_prefs(sub).items() if valid_name(k)}
        return JSONResponse({"ok": True, "prefs": mine}, headers={"Cache-Control": "no-store"})

    @server.custom_route("/api/v1/prefs", methods=["POST"], include_in_schema=False)
    async def set_prefs(request: Request) -> Response:
        sub = await who(request, write=True)
        if isinstance(sub, Response):
            return sub
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        changes, copy = data.get("set") or {}, data.get("copy") or {}
        if not isinstance(changes, dict) or not isinstance(copy, dict) or len(changes) + len(copy) > 400:
            return JSONResponse({"ok": False, "error": "invalid", "message": "set and copy are objects"}, 400)
        page, seq = data.get("page"), data.get("seq")
        if (page, seq) != (None, None) and not (
            isinstance(page, str) and _PAGE_ID.fullmatch(page) and type(seq) is int and 0 < seq <= _MAX_SEQ
        ):
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "page is an ID and seq a whole number from 1"},
                400,
            )
        have = state.db.get_prefs(sub) if copy else {}
        if copy and have.get(FORGOTTEN) is True:
            copy = {}
        stale = {
            n
            for n in {*map(str, copy), *map(str, changes)}
            if seq is not None and (kept := numbers.get(sub, n)) and kept[0] == page and kept[1] >= seq
        }
        saved, refused, superseded = [], [], []
        for name, value in [*((n, v) for n, v in copy.items() if n not in have), *changes.items()]:
            name = str(name)
            if name in stale:
                if name not in superseded:
                    superseded.append(name)
                continue
            if not save(state.db, sub, name, value):
                refused.append(name)
                continue
            saved.append(name)
            if seq is not None:
                numbers.keep(sub, name, page, seq)
        return JSONResponse(
            {"ok": True, "saved": saved, "refused": refused, "superseded": superseded},
            headers={"Cache-Control": "no-store"},
        )
