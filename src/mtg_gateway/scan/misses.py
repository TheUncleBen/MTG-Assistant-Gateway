from __future__ import annotations

import secrets
import time
from typing import Any

from ..db import Database
from .store import require_member

KEEP_DAYS = 30
MAX_ROWS = 500
MAX_BYTES = 400_000
PER_MEMBER_PER_DAY = 50

SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_misses (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    created_at REAL NOT NULL,
    picture BLOB NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS scan_misses_at ON scan_misses (created_at);
"""


class MissStore:
    def __init__(self, db: Database):
        self.db = db
        with db.tx() as c:
            for stmt in SCHEMA.split(";"):
                if stmt.strip():
                    c.execute(stmt)

    def purge(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        with self.db.tx() as c:
            n = c.execute("DELETE FROM scan_misses WHERE created_at < ?", (now - KEEP_DAYS * 86400,)).rowcount
            n += c.execute(
                "DELETE FROM scan_misses WHERE id NOT IN "
                "(SELECT id FROM scan_misses ORDER BY created_at DESC LIMIT ?)",
                (MAX_ROWS,),
            ).rowcount
        return n

    def add(self, owner: str, picture: bytes, note: str = "", now: float | None = None) -> str | None:
        now = time.time() if now is None else now
        with self.db.tx() as c:
            require_member(c, owner)
            sent = c.execute(
                "SELECT COUNT(*) FROM scan_misses WHERE owner_sub = ? AND created_at > ?",
                (owner, now - 86400),
            ).fetchone()[0]
            if sent >= PER_MEMBER_PER_DAY:
                return None
            mid = secrets.token_urlsafe(9)
            c.execute(
                "INSERT INTO scan_misses (id, owner_sub, created_at, picture, note) VALUES (?,?,?,?,?)",
                (mid, owner, now, picture, note[:300]),
            )
        self.purge(now)
        return mid

    def list(self) -> list[dict[str, Any]]:
        self.purge()
        with self.db.tx() as c:
            rows = c.execute(
                "SELECT id, owner_sub, created_at, note, length(picture) AS size FROM scan_misses "
                "ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def picture(self, mid: str) -> bytes | None:
        with self.db.tx() as c:
            row = c.execute("SELECT picture FROM scan_misses WHERE id = ?", (mid,)).fetchone()
        return bytes(row["picture"]) if row else None

    def delete(self, mid: str) -> bool:
        with self.db.tx() as c:
            return c.execute("DELETE FROM scan_misses WHERE id = ?", (mid,)).rowcount > 0

    def count(self) -> int:
        with self.db.tx() as c:
            return int(c.execute("SELECT COUNT(*) FROM scan_misses").fetchone()[0])
