from __future__ import annotations

import asyncio
import contextlib
import html
import json
import logging
import re
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl

from starlette.datastructures import Headers
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

if TYPE_CHECKING:
    from .db import Database

logger = logging.getLogger(__name__)

WAIT_LIMIT_SECONDS = 20.0
SKIP_PREFIXES = ("/static/", "/scan/static/", "/healthz")
NEVER_READ_THROUGH = ("/auth/", "/authorize", "/login", "/logout", "/token", "/register", "/revoke")
READ_AHEAD_LIMIT = 1024 * 1024
MACHINE_PREFIXES = ("/api/", "/mcp", "/.well-known/", "/token", "/register", "/revoke", "/authorize")
BUSY_MESSAGE = (
    "The gateway is busy (its database is being backed up or changed). Nothing was changed; try again."
)
BUSY_REASON = "Its database is being backed up or changed."
TOOL_BUSY = (
    "The gateway is busy (its database is being backed up or changed), so this call could not "
    "finish. Try again."
)
TOOL_BUSY_CHANGE = (
    " If it was a change, check where it stands first (list_my_proposals or get_proposal), so "
    "nothing is made twice."
)


class DatabaseWaitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        db: Database,
        limit: float = WAIT_LIMIT_SECONDS,
        reads: Callable[[str], bool] | None = None,
    ):
        self.app = app
        self.db = db
        self.limit = limit
        self.reads = reads

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or str(scope.get("path", "")).startswith(SKIP_PREFIXES)
            or self.db.write_free()
        ):
            await self.app(scope, receive, send)
            return
        deadline = time.monotonic() + self.limit
        body: bytes | None = b""
        if self._may_read(scope):
            if str(scope.get("method", "")).upper() == "POST":
                body, receive = await _read_body(receive)
            if body is not None and self._reads_only(scope, body):
                if await self._read_through(scope, receive, send, deadline):
                    return
                receive = _again(body, receive)
        if await self.until_write_free(max(0.0, deadline - time.monotonic())):
            await self.app(scope, receive, send)
            return
        logger.warning("a request was turned away: the database stayed locked for %.0f s", self.limit)
        await (await _busy(scope, receive))(scope, receive, send)

    async def until_write_free(self, limit: float) -> bool:
        return await until_write_free(self.db, limit)

    def _may_read(self, scope: Scope) -> bool:
        path = str(scope.get("path", ""))
        method = str(scope.get("method", "")).upper()
        if path == "/mcp" or path.startswith("/mcp/"):
            return method == "POST" and self.reads is not None
        return method in ("GET", "HEAD") and not path.startswith(NEVER_READ_THROUGH)

    def _reads_only(self, scope: Scope, body: bytes) -> bool:
        path = str(scope.get("path", ""))
        if not (path == "/mcp" or path.startswith("/mcp/")):
            return True
        from .app import mcp_only_reads

        return self.reads is not None and mcp_only_reads(body, self.reads)

    async def _read_through(self, scope: Scope, receive: Receive, send: Send, deadline: float) -> bool:
        from .db import DatabaseBusy, ReadThrough, read_through

        through = ReadThrough(self.db, deadline)
        held: list[Message] = []
        passing = False

        async def keep(message: Message) -> None:
            nonlocal passing
            if not passing and message["type"] == "http.response.start" and _streamed(message):
                passing = True
                through.active = False
                for m in held:
                    await send(m)
                held.clear()
            if passing:
                await send(message)
            else:
                held.append(message)

        token = read_through.set(through)
        try:
            await self.app(scope, receive, keep)
        except Exception as exc:
            if passing or not (through.busy or isinstance(exc, DatabaseBusy)):
                raise
            through.busy = True
        finally:
            through.active = False
            read_through.reset(token)
        if passing:
            return True
        if through.busy:
            if not through.committed:
                return False
            logger.warning("a read went ahead during a database lock and met it again; answered busy")
            await (await _busy(scope, _again(b"", receive)))(scope, receive, send)
            return True
        for m in held:
            await send(m)
        return True


async def until_write_free(db: Database, limit: float) -> bool:
    deadline = time.monotonic() + limit
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        task: asyncio.Future[bool] | None = getattr(db, "_async_wait", None)
        if task is None or task.done():
            task = asyncio.ensure_future(asyncio.to_thread(db.wait_write_free, left))
            db._async_wait = task
        try:
            await asyncio.wait_for(asyncio.shield(task), left)
        except TimeoutError:
            return False
        if db.write_free():
            return True


def tool_busy_middleware(only_reads: Callable[[str], bool]):
    from mcp import types

    from .db import lock_failures

    async def _mw(ctx: Any, call_next: Any) -> Any:
        if ctx.method != "tools/call" or not isinstance(ctx.params, dict):
            return await call_next(ctx)
        name = str(ctx.params.get("name") or "")
        seen: dict[str, bool] = {}
        token = lock_failures.set(seen)
        try:
            result = await call_next(ctx)
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            seen["locked"] = True
            result = None
        finally:
            lock_failures.reset(token)
        failed = result is None or (
            result.get("isError") if isinstance(result, dict) else getattr(result, "isError", False)
        )
        if not (seen.get("locked") and failed):
            return result
        logger.warning("tool %s met the database's lock and was answered busy", name)
        message = BUSY_MESSAGE if only_reads(name) else TOOL_BUSY + TOOL_BUSY_CHANGE
        body = {"ok": False, "error": "busy", "message": message, "retry_after": 5}
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(body))],
            structuredContent=body,
            isError=True,
        ).model_dump(by_alias=True, exclude_none=True, mode="json")

    return _mw


async def before_side_effect() -> None:
    from .db import DatabaseBusy, read_through

    through = read_through.get()
    if through is None or not through.active:
        return
    if through.busy:
        raise DatabaseBusy()
    through.active = False
    if not through.db.write_free() and not await until_write_free(
        through.db, max(0.0, through.deadline - time.monotonic())
    ):
        through.busy = True
        raise DatabaseBusy()


def _streamed(start: Message) -> bool:
    for name, value in start.get("headers") or []:
        if name.lower() == b"content-type":
            kind = value.decode("latin-1").split(";")[0].strip().lower()
            return kind in ("text/event-stream", "application/x-ndjson")
    return False


async def _read_body(receive: Receive) -> tuple[bytes | None, Receive]:
    held: list[Message] = []
    size = 0
    complete = False
    while True:
        message = await receive()
        held.append(message)
        if message["type"] != "http.request":
            break
        size += len(message.get("body", b""))
        if size > READ_AHEAD_LIMIT:
            break
        if not message.get("more_body", False):
            complete = True
            break
    body = b"".join(m.get("body", b"") for m in held) if complete else None

    async def replay() -> Message:
        if held:
            return held.pop(0)
        return await receive()

    return body, replay


def _again(body: bytes | None, receive: Receive) -> Receive:
    sent = False

    async def again() -> Message:
        nonlocal sent
        if not sent and body is not None:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return again


_job_db: ContextVar[Database | None] = ContextVar("dbwait_job_db", default=None)
JOB_WAIT_SECONDS = 60.0


@contextlib.contextmanager
def job(db: Database | None) -> Iterator[None]:
    token = _job_db.set(db)
    try:
        yield
    finally:
        _job_db.reset(token)


async def settle() -> None:
    db = _job_db.get()
    if db is None:
        return
    try:
        if not db.write_free():
            await until_write_free(db, JOB_WAIT_SECONDS)
    except Exception:
        logger.debug("waiting for the database's write lock failed", exc_info=True)


KEEP_BODY_LIMIT = 256 * 1024
BUSY_HEADER = "X-MTG-Busy"
_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; img-src data:; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
_FORM_TYPE = "application/x-www-form-urlencoded"
SECRET_WORDS = frozenset(
    {"password", "passwd", "pwd", "pass", "secret", "token", "verifier", "otp", "credential", "auth"}
)
SECRET_NAMES = frozenset({"code", "key", "pin"})


def looks_secret(name: str) -> bool:
    snake = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower().replace("-", "_")
    if snake in SECRET_NAMES or "api_key" in snake or "apikey" in snake:
        return True
    return any(w in SECRET_WORDS for w in re.split(r"[^a-z0-9]+", snake) if w)


async def _busy(scope: Scope, receive: Receive) -> Response:
    headers = {"Retry-After": "5", "Cache-Control": "no-store", BUSY_HEADER: "1"}
    path = str(scope.get("path", ""))
    request_headers = Headers(scope=scope)
    if path.startswith(MACHINE_PREFIXES) or "text/html" not in request_headers.get("accept", ""):
        return JSONResponse({"ok": False, "error": "busy", "message": BUSY_MESSAGE}, 503, headers=headers)
    query = scope.get("query_string", b"").decode("latin-1")
    same_url = path + (f"?{query}" if query else "")
    method = str(scope.get("method", "GET")).upper()
    fields: list[tuple[str, str]] | None = None
    if method == "POST":
        fields = await _posted_fields(receive, request_headers)
        if fields is not None and any(looks_secret(name) for name, _ in fields):
            fields = None
    page = busy_page(same_url, method, fields, theme=_theme_cookie(request_headers.get("cookie", "")))
    return HTMLResponse(page, 503, headers={**headers, "Content-Security-Policy": _CSP})


async def _posted_fields(receive: Receive, headers: Headers) -> list[tuple[str, str]] | None:
    keep = headers.get("content-type", "").split(";")[0].strip().lower() == _FORM_TYPE
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] != "http.request":
            return None
        if keep and len(body) <= KEEP_BODY_LIMIT:
            body.extend(message.get("body", b""))
        if not message.get("more_body", False):
            break
    if not keep or len(body) > KEEP_BODY_LIMIT:
        return None
    return parse_qsl(body.decode("utf-8", "replace"), keep_blank_values=True)


def _theme_cookie(cookie: str) -> str:
    for part in cookie.split(";"):
        name, _, value = part.strip().partition("=")
        if name == "mtg_theme" and value in ("light", "dark"):
            return value
    return ""


_STYLE = (
    ":root{--bg:#181818;--surface:#232323;--border:#5f5f5f;--text:#e3e3e3;--muted:#a8a8a8;--focus:#fa890d;"
    "--ctl:max(44px,2.5rem)}"
    "@media (prefers-color-scheme: light){:root:not([data-theme=dark]){--bg:#f9fafb;--surface:#fafafa;"
    "--border:#bababa;--text:#383838;--muted:#5e5e5e;--focus:#944b00}}"
    ":root[data-theme=light]{--bg:#f9fafb;--surface:#fafafa;--border:#bababa;--text:#383838;"
    "--muted:#5e5e5e;--focus:#944b00}"
    "body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
    "font:16px/1.4 Lato,'Helvetica Neue',Arial,sans-serif;background:var(--bg);color:var(--text);"
    "padding:1rem;box-sizing:border-box}"
    "main{max-width:28rem;width:100%;text-align:center}"
    "h1{font-size:1.4rem;margin:.75rem 0 .5rem;overflow-wrap:break-word}"
    "p{margin:.5rem 0;overflow-wrap:break-word}"
    ".site{color:var(--muted);font-weight:700;font-size:.9rem;margin:0}"
    "img{width:64px;height:64px;border-radius:14px}form{margin:0}"
    ".btn{display:inline-flex;align-items:center;justify-content:center;min-height:var(--ctl);min-width:var(--ctl);"
    "margin-top:1rem;padding:0 1.2rem;border:0;border-radius:5px;background:#fa890d;color:#111;"
    "font:inherit;font-weight:700;text-decoration:none;cursor:pointer;max-width:100%;box-sizing:border-box}"
    ".btn:focus-visible{outline:2px solid var(--focus);outline-offset:2px}"
)


def busy_page(same_url: str, method: str, fields: list[tuple[str, str]] | None, *, theme: str = "") -> str:
    from .theme import ICON_DATA_URL

    url = html.escape(same_url, quote=True)
    theme_attr = f" data-theme='{theme}'" if theme else ""
    script = ""
    if method != "POST":
        what = "Nothing was changed."
        action = f"<a class='btn btn-primary' href='{url}'>Try again</a>"
    elif fields is not None:
        what = "Nothing was sent, so nothing was changed. What you sent is kept here."
        hidden = "".join(
            f"<input type='hidden' name='{html.escape(name, quote=True)}' "
            f"value='{html.escape(value, quote=True)}'>"
            for name, value in fields
        )
        action = (
            f"<form method='post' action='{url}'>{hidden}"
            "<button type='submit' class='btn btn-primary'>Try again</button></form>"
        )
    else:
        what = "Nothing was sent, so nothing was changed. Go back to what you typed, then send it again."
        action = "<button type='button' class='btn btn-primary' data-busy-back>Go back</button>"
        script = "<script src='/static/busy.js' defer></script>"
    return (
        f"<!doctype html><html lang='en'{theme_attr}>"
        "<head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<meta name='color-scheme' content='{theme or 'dark light'}'>"
        "<meta name='robots' content='noindex, nofollow'>"
        "<title>The gateway is busy</title>"
        f"<link rel='icon' href='{ICON_DATA_URL}' type='image/svg+xml'>"
        f"<style>{_STYLE}</style></head><body><main>"
        f"<img src='{ICON_DATA_URL}' alt=''>"
        f"<h1>The gateway is busy</h1><p>{html.escape(BUSY_REASON)}</p><p>{html.escape(what)}</p>"
        f"{action}</main>{script}</body></html>"
    )
