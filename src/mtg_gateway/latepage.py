from __future__ import annotations

import asyncio
import contextvars
import hashlib
import html
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .db import DatabaseBusy, ReadThrough, read_through
from .dbwait import _busy as busy_answer
from .dbwait import until_write_free
from .timing import (
    PageTime,
    archidekt_failures,
    archidekt_time,
    idp_time,
    logged_path,
    pacer_time,
    speed_log,
)

LATE_AFTER = 0.8
LATE_KEEP = 60.0
LATE_WAIT = 120.0
LATE_MAX = 300

_PAGES = (
    (re.compile(r"^/decks/\d{1,12}$"), "Deck", "/decks"),
    (re.compile(r"^/decks/\d{1,12}/settings$"), "Deck settings", "/decks"),
    (re.compile(r"^/decks/\d{1,12}/goldfish$"), "Goldfish", "/decks"),
    (re.compile(r"^/decks/\d{1,12}/compare$"), "Compare", "/decks"),
    (re.compile(r"^/decks/\d{1,12}/(export|delete)$"), "Deck", "/decks"),
    (re.compile(r"^/history/reports/[A-Za-z0-9_-]{1,80}$"), "Report", "/reports"),
    (re.compile(r"^/notifications$"), "Alerts", ""),
    (re.compile(r"^/forum(/[^/]+){0,3}$"), "Forum", ""),
    (re.compile(r"^/users/[^/]{1,80}$"), "Profile", ""),
    (re.compile(r"^/lists/[a-z_-]{1,20}$"), "Archidekt lists", "/collection"),
    (re.compile(r"^/collection/wants$"), "Pinned cards", "/collection"),
    (re.compile(r"^/collection$"), "Binder", "/collection"),
)
LOADING_TEXT = "Reading this page from Archidekt…"
FAILED_TEXT = "This page could not be loaded."


def late_page_of(path: str) -> tuple[str, str] | None:
    for pattern, title, current in _PAGES:
        if pattern.match(path):
            return title, current
    return None


@dataclass
class _Late:
    owner: str
    sub: str
    url: str
    task: asyncio.Task[list[Message] | None]
    started: float = field(default_factory=time.monotonic)
    done_at: float | None = None


class LateStore:
    def __init__(self) -> None:
        self.by_key: dict[str, _Late] = {}

    def prune(self, now: float) -> None:
        for key, late in list(self.by_key.items()):
            if late.done_at is not None and now - late.done_at > LATE_KEEP:
                del self.by_key[key]
        while len(self.by_key) > LATE_MAX:
            oldest = min(self.by_key, key=lambda k: self.by_key[k].started)
            self.by_key.pop(oldest)

    def forget(self, owner: str) -> None:
        for key, late in list(self.by_key.items()):
            if late.owner == owner:
                del self.by_key[key]

    def finished(self, owner: str, url: str, sub: str | None) -> list[Message] | None:
        if not sub:
            return None
        for key, late in list(self.by_key.items()):
            if late.owner == owner and late.sub == sub and late.url == url and late.task.done():
                del self.by_key[key]
                if late.task.cancelled() or late.task.exception() is not None:
                    return None
                return late.task.result()
        return None


def _cookie(scope: Scope, cookie: str) -> str | None:
    for k, v in scope.get("headers", []):
        if k == b"cookie":
            for part in v.decode("latin-1").split(";"):
                name, _, val = part.strip().partition("=")
                if name == cookie and val:
                    return val.strip()
    return None


def _wants_html(scope: Scope) -> bool:
    headers = dict(scope.get("headers", []))
    return b"text/html" in headers.get(b"accept", b"") and b"x-requested-with" not in headers


def _url(scope: Scope) -> str:
    query = scope.get("query_string", b"").decode("latin-1")
    return str(scope.get("path", "")) + (f"?{query}" if query else "")


class LatePageMiddleware:
    def __init__(self, app: ASGIApp, state: Any, *, after: float | None = None):
        self.app = app
        self.state = state
        self.after = LATE_AFTER if after is None else after
        self.store: LateStore = state.late_pages

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return
        page = late_page_of(str(scope.get("path", "")))
        from .auth_provider import cookie_name
        from .pages import SESSION_COOKIE

        cookie = _cookie(scope, cookie_name(SESSION_COOKIE, self.state.settings)) if page else None
        owner = hashlib.sha256(cookie.encode()).hexdigest()[:32] if cookie else None
        if page is None or cookie is None or owner is None or not _wants_html(scope):
            await self.app(scope, receive, send)
            return
        url = _url(scope)
        now = time.monotonic()
        self.store.prune(now)
        live = self.state.db.get_browser_session(cookie)
        if live is None:
            self.store.forget(owner)
            await self.app(scope, receive, send)
            return
        kept = self.store.finished(owner, url, live)
        if kept is not None:
            for message in kept:
                await send(message)
            return
        messages: list[Message] = []

        async def capture(message: Message) -> None:
            messages.append(message)

        async def quiet_receive() -> Message:
            return {"type": "http.request", "body": b"", "more_body": False}

        started = time.perf_counter()
        context = contextvars.copy_context()
        parent = context.run(read_through.get)
        own = ReadThrough(parent.db, parent.deadline) if parent is not None and parent.active else None
        if own is not None:
            context.run(read_through.set, own)
        framed = False

        async def run() -> list[Message] | None:
            if own is None:
                await self.app(scope, quiet_receive, capture)
                return messages
            return await self._late_run(scope, quiet_receive, capture, messages, own, lambda: framed)

        task = asyncio.get_running_loop().create_task(run(), context=context)
        done, _pending = await asyncio.wait({task}, timeout=self.after)
        if done:
            if own is not None and parent is not None:
                parent.busy = parent.busy or own.busy
                parent.committed = parent.committed or own.committed
            for message in task.result() or []:
                await send(message)
            return
        framed = True
        key = secrets.token_urlsafe(16)
        late = _Late(owner, live, url, task)
        self.store.by_key[key] = late
        scope["mtg_late"] = True

        def finished(t: asyncio.Task[list[Message] | None]) -> None:
            late.done_at = time.monotonic()
            status = 0
            if not t.cancelled() and t.exception() is None:
                status = next(
                    (int(m.get("status", 0)) for m in t.result() or [] if m["type"] == "http.response.start"),
                    0,
                )
            ctx = t.get_context()
            speed_log.add(
                PageTime(
                    time.time(),
                    logged_path(scope),
                    time.perf_counter() - started,
                    ctx.get(archidekt_time, 0.0),
                    ctx.get(pacer_time, 0.0),
                    int(ctx.get(archidekt_failures, 0.0)),
                    status or 500,
                    ctx.get(idp_time, 0.0),
                )
            )

        task.add_done_callback(finished)
        response = self.frame(scope, page, key)
        await response(scope, receive, send)

    async def _late_run(
        self,
        scope: Scope,
        receive: Receive,
        capture: Send,
        messages: list[Message],
        own: ReadThrough,
        framed: Callable[[], bool],
    ) -> list[Message]:
        try:
            await self.app(scope, receive, capture)
        except Exception as exc:
            if not (own.busy or isinstance(exc, DatabaseBusy)):
                raise
            own.busy = True
        finally:
            own.active = False
        if not own.busy or not framed():
            return messages
        messages.clear()
        if not own.committed and await until_write_free(own.db, max(0.0, own.deadline - time.monotonic())):
            token = read_through.set(None)
            try:
                await self.app(scope, receive, capture)
            finally:
                read_through.reset(token)
            return messages
        await (await busy_answer(scope, receive))(scope, receive, capture)
        return messages

    def frame(self, scope: Scope, page: tuple[str, str], key: str) -> Response:
        from .pages import _csrf, browser_session
        from .theme import render

        request = Request(scope)
        sub, sid = browser_session(self.state, request)
        s = self.state.settings
        user = self.state.db.get_user(sub) if sub else None
        admin = bool(sub and s.admin_group and s.admin_group in ((user or {}).get("groups") or []))
        title, current = page
        url = html.escape(_url(scope))
        body = (
            f"<div class='late' data-late='/late/{html.escape(key)}' data-href='{url}'>"
            f"<p class='late-note' role='status'>{html.escape(LOADING_TEXT)}</p>"
            "<div class='late-skel skeleton' aria-hidden='true'>" + "<span></span>" * 6 + "</div>"
            f"<noscript><p><a class='btn' href='{url}'>Show the page</a></p></noscript></div>"
        )
        resp = render(
            title,
            body,
            site=s.server_name,
            signed_in=sub is not None,
            csrf=_csrf(s, sid),
            admin=admin,
            sub=sub,
            current=current or None,
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp


def add_late_routes(server: Any, state: Any) -> None:
    @server.custom_route("/late/{key}", methods=["GET"], include_in_schema=False)
    async def late_wait(request: Request) -> Response:
        from .auth_provider import cookie_name
        from .pages import SESSION_COOKIE

        store: LateStore = state.late_pages
        late = store.by_key.get(request.path_params["key"])
        cookie = _cookie(request.scope, cookie_name(SESSION_COOKIE, state.settings))
        owner = hashlib.sha256(cookie.encode()).hexdigest()[:32] if cookie else None
        headers = {"Cache-Control": "no-store"}
        live = state.db.get_browser_session(cookie) if cookie else None
        if owner is not None and live is None:
            store.forget(owner)
        if late is None or owner is None or late.owner != owner or late.sub != live:
            return JSONResponse({"ready": False, "gone": True}, 404, headers=headers)
        try:
            await asyncio.wait_for(asyncio.shield(late.task), LATE_WAIT)
        except TimeoutError:
            return JSONResponse({"ready": False}, 202, headers=headers)
        except Exception:
            pass
        return JSONResponse({"ready": True}, headers=headers)
