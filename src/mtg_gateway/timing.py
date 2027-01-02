from __future__ import annotations

import logging
import re
import time
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("mtg_gateway.requests")

archidekt_time: ContextVar[float] = ContextVar("archidekt_time", default=0.0)
idp_time: ContextVar[float] = ContextVar("idp_time", default=0.0)
pacer_time: ContextVar[float] = ContextVar("pacer_time", default=0.0)
archidekt_failures: ContextVar[float] = ContextVar("archidekt_failures", default=0.0)

SLOW_REQUEST_SECONDS = 3.0
_QUIET_PREFIXES = ("/static/", "/scan/static/", "/healthz")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def logged_path(scope: Scope) -> str:
    root = str(scope.get("root_path") or "")
    template = getattr(scope.get("route"), "path", None)
    if isinstance(template, str) and template:
        if root and template == root:
            return _CONTROL.sub("?", root)[:300] + "/…"
        return _CONTROL.sub("?", root + template)[:300]
    raw = _CONTROL.sub("?", str(scope.get("path", "")))
    first, _sep, rest = raw.lstrip("/").partition("/")
    return "/" + first[:80] + ("/…" if rest else "")


def add_time(var: ContextVar[float], seconds: float) -> None:
    var.set(var.get() + seconds)


SPEED_WINDOW = 24 * 3600.0
SPEED_MAX = 20000
_NOT_PAGES = (
    "/static/",
    "/scan/static/",
    "/healthz",
    "/api/",
    "/mcp",
    "/oauth",
    "/.well-known",
    "/late/",
    "/notifications/count",
    "/watchlist/api/",
    "/sw.js",
    "/favicon",
)


@dataclass
class PageTime:
    at: float
    route: str
    seconds: float
    archidekt: float
    pacer: float
    failures: int
    status: int
    idp: float = 0.0


class SpeedLog:
    def __init__(self) -> None:
        self._rows: deque[PageTime] = deque(maxlen=SPEED_MAX)
        self.started = time.time()

    def add(self, row: PageTime) -> None:
        self._rows.append(row)

    def rows(self, now: float | None = None) -> list[PageTime]:
        cut = (time.time() if now is None else now) - SPEED_WINDOW
        while self._rows and self._rows[0].at < cut:
            self._rows.popleft()
        return list(self._rows)

    def summary(self, now: float | None = None, *, slow: float = SLOW_REQUEST_SECONDS) -> dict[str, Any]:
        rows = self.rows(now)
        by_route: dict[str, list[PageTime]] = {}
        for r in rows:
            by_route.setdefault(r.route, []).append(r)
        routes = []
        for route, rs in by_route.items():
            times = sorted(r.seconds for r in rs)
            p95 = times[min(len(times) - 1, int(round(0.95 * (len(times) - 1))))]
            routes.append(
                {
                    "route": route,
                    "views": len(rs),
                    "slow": sum(1 for r in rs if r.seconds > slow),
                    "p95": p95,
                    "max": times[-1],
                    "mean": sum(times) / len(times),
                    "pacer": sum(r.pacer for r in rs) / len(rs),
                    "archidekt": sum(max(0.0, r.archidekt - r.pacer) for r in rs) / len(rs),
                    "failures": sum(r.failures for r in rs),
                    "idp": sum(r.idp for r in rs) / len(rs),
                }
            )
        routes.sort(key=lambda r: (r["slow"], r["max"]), reverse=True)
        return {
            "views": len(rows),
            "slow": sum(1 for r in rows if r.seconds > slow),
            "pacer": sum(r.pacer for r in rows),
            "archidekt": sum(max(0.0, r.archidekt - r.pacer) for r in rows),
            "failures": sum(r.failures for r in rows),
            "idp": sum(r.idp for r in rows),
            "routes": routes,
            "since": max(self.started, (time.time() if now is None else now) - SPEED_WINDOW),
        }


speed_log = SpeedLog()


def is_page(scope: Scope) -> bool:
    raw = str(scope.get("path", ""))
    return scope.get("method") == "GET" and not raw.startswith(_NOT_PAGES)


class TimingMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        archidekt_time.set(0.0)
        idp_time.set(0.0)
        pacer_time.set(0.0)
        archidekt_failures.set(0.0)
        status = {"code": 0}

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status["code"] = int(message.get("status", 0))
                headers = list(message.get("headers", []))
                total = (time.perf_counter() - started) * 1000
                value = (
                    f"total;dur={total:.1f}, archidekt;dur={archidekt_time.get() * 1000:.1f}, "
                    f"idp;dur={idp_time.get() * 1000:.1f}"
                )
                headers.append((b"server-timing", value.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            raw = str(scope.get("path", ""))
            if is_page(scope) and status["code"] and not scope.get("mtg_late"):
                speed_log.add(
                    PageTime(
                        time.time(),
                        logged_path(scope),
                        time.perf_counter() - started,
                        archidekt_time.get(),
                        pacer_time.get(),
                        int(archidekt_failures.get()),
                        status["code"],
                        idp_time.get(),
                    )
                )
            if not raw.startswith(_QUIET_PREFIXES):
                path = logged_path(scope)
                total = time.perf_counter() - started
                log.info(
                    "%s %s %d %.0fms archidekt=%.0fms idp=%.0fms",
                    scope.get("method", "-"),
                    path,
                    status["code"],
                    total * 1000,
                    archidekt_time.get() * 1000,
                    idp_time.get() * 1000,
                )
                if total > SLOW_REQUEST_SECONDS:
                    log.warning(
                        "slow request: %s %s %d total=%.0fms archidekt=%.0fms idp=%.0fms",
                        scope.get("method", "-"),
                        path,
                        status["code"],
                        total * 1000,
                        archidekt_time.get() * 1000,
                        idp_time.get() * 1000,
                    )
