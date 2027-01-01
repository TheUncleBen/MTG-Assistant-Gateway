from __future__ import annotations

import datetime as _dt
import logging
import sqlite3
from collections.abc import Callable
from typing import Any

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.context import CallNext, ServerRequestContext

from .db import Database

logger = logging.getLogger(__name__)


class Metrics:
    def __init__(self, db: Database, known_tool: Callable[[str], bool] | None = None):
        self.db = db
        self.known_tool = known_tool

    @staticmethod
    def today() -> str:
        return _dt.datetime.now(_dt.UTC).date().isoformat()

    def record(self, kind: str, name: str, sub: str | None = None, n: int = 1) -> None:
        try:
            self.db.metrics_increment(self.today(), sub, kind, name, n, only_member=True)
        except sqlite3.Error as exc:
            logger.warning("metrics: could not record %s/%s: %s", kind, name, exc)

    def mcp_middleware(self):

        async def _mw(ctx: ServerRequestContext[Any, Any], call_next: CallNext):
            if ctx.method != "tools/call" or not isinstance(ctx.params, dict):
                return await call_next(ctx)
            raw = ctx.params.get("name")
            name = raw if isinstance(raw, str) and raw else "(unnamed)"
            if self.known_tool is not None and not self.known_tool(name):
                name = "(unknown)"
            token = get_access_token()
            sub = token.subject if token is not None else None
            self.record("tool", name, sub)
            try:
                result = await call_next(ctx)
            except Exception:
                self.record("error", name, sub)
                raise
            if isinstance(result, dict) and result.get("isError"):
                self.record("error", name, sub)
            return result

        return _mw


__all__ = ["Metrics"]
