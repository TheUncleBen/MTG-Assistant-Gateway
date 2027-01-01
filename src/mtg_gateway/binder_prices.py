from __future__ import annotations

import json
import time
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .db import Database

PRICED_FOR_DAYS = 60
BINDER_PAGE_SIZE = 200
BINDER_READ_PAGES = 50
_COLUMNS = {"nonfoil": ("usd", "eur"), "foil": ("usd_foil", "eur_foil"), "etched": ("usd_etched", None)}
_POINT = "day, usd, usd_foil, usd_etched, eur, eur_foil"


def unit_price(point: dict[str, Any] | None, finish: str) -> tuple[float | None, str]:
    if not point:
        return None, "usd"
    usd, eur = _COLUMNS.get(finish, _COLUMNS["nonfoil"])
    if point.get(usd) is not None:
        return float(point[usd]), "usd"
    if eur and point.get(eur) is not None:
        return float(point[eur]), "eur"
    return None, "usd"


def _usd_column(finish: str) -> str:
    return _COLUMNS.get(finish, _COLUMNS["nonfoil"])[0]


def _latest(alias: str, key: str) -> str:
    return (
        f"LEFT JOIN price_points {alias} ON {alias}.scryfall_id = {key} AND {alias}.day = "
        f"(SELECT MAX(day) FROM price_points q WHERE q.scryfall_id = {key})"
    )


def _told(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if v not in (None, "", []) and k != "tags"}


def merged_row(kept: dict[str, Any], row: dict[str, Any], named: tuple[str, ...]) -> dict[str, Any]:
    return {**kept, **_told(row), **{k: row[k] for k in named if k in row}}


class BinderStore:
    def __init__(self, db: Database):
        self.db = db

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute(sql, args).fetchall()]

    def seen(self, sub: str, now: float | None = None) -> None:
        t = int(time.time() if now is None else now)
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO binder_reads (sub, seen_at) SELECT ?, ? WHERE EXISTS (SELECT 1 FROM users "
                "WHERE sub = ?) ON CONFLICT(sub) DO UPDATE SET seen_at = excluded.seen_at",
                (sub, t, sub),
            )

    def info(self, sub: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT * FROM binder_reads WHERE sub = ?", (sub,))
        return rows[0] if rows else None

    def in_use(self, since: float) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT * FROM binder_reads WHERE seen_at >= ? ORDER BY coalesce(read_at, 0)", (int(since),)
        )

    def anything(self, since: float) -> bool:
        with self.db._lock:
            return bool(
                self.db._conn.execute(
                    "SELECT EXISTS (SELECT 1 FROM binder_reads WHERE seen_at >= ?) OR EXISTS "
                    "(SELECT 1 FROM owned_decks WHERE read_at >= ?)",
                    (int(since), int(since)),
                ).fetchone()[0]
            )

    @staticmethod
    def _values(sub: str, r: dict[str, Any]) -> tuple[Any, ...]:
        return (
            sub,
            int(r["id"]),
            str(r.get("scryfall_id") or ""),
            str(r.get("name") or ""),
            str(r.get("finish") or "nonfoil"),
            int(r.get("quantity") or 0),
            json.dumps(r, separators=(",", ":")),
        )

    def replace(
        self, sub: str, rows: list[dict[str, Any]], *, complete: bool, now: float | None = None
    ) -> None:
        t = int(time.time() if now is None else now)
        with self.db.tx() as c:
            c.execute("DELETE FROM binder_records WHERE sub = ?", (sub,))
            c.executemany(
                "INSERT OR REPLACE INTO binder_records (sub, rid, scryfall_id, name, finish, quantity, "
                "row_json) VALUES (?,?,?,?,?,?,?)",
                [self._values(sub, r) for r in rows if isinstance(r.get("id"), int)],
            )
            c.execute(
                "INSERT INTO binder_reads (sub, seen_at, read_at, records, complete) VALUES (?,?,?,?,?) "
                "ON CONFLICT(sub) DO UPDATE SET read_at = excluded.read_at, records = excluded.records, "
                "complete = excluded.complete",
                (sub, t, t, len(rows), int(complete)),
            )

    def _held(self, c: Any, sub: str) -> bool:
        return (
            c.execute("SELECT 1 FROM binder_reads WHERE sub = ? AND read_at IS NOT NULL", (sub,)).fetchone()
            is not None
        )

    def put(self, sub: str, row: dict[str, Any] | None, *, named: tuple[str, ...] = ()) -> None:
        if not row or not isinstance(row.get("id"), int):
            return
        with self.db.tx() as c:
            if not self._held(c, sub):
                return
            if int(row.get("quantity") or 0) <= 0:
                c.execute("DELETE FROM binder_records WHERE sub = ? AND rid = ?", (sub, row["id"]))
                return
            old = c.execute(
                "SELECT row_json FROM binder_records WHERE sub = ? AND rid = ?", (sub, row["id"])
            ).fetchone()
            if old is not None:
                row = merged_row(json.loads(old[0]), row, named)
            c.execute(
                "INSERT OR REPLACE INTO binder_records (sub, rid, scryfall_id, name, finish, quantity, "
                "row_json) VALUES (?,?,?,?,?,?,?)",
                self._values(sub, row),
            )

    def drop(self, sub: str, rid: int) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM binder_records WHERE sub = ? AND rid = ?", (sub, int(rid)))

    def unfilled(self, sub: str) -> set[int]:
        rows = self._rows("SELECT rid FROM binder_records WHERE sub = ? AND scryfall_id = ''", (sub,))
        return {r["rid"] for r in rows}

    def fill(self, sub: str, rows: list[dict[str, Any]]) -> None:
        want = self.unfilled(sub)
        found = [r for r in rows if r.get("id") in want and r.get("scryfall_id")]
        if not found:
            return
        with self.db.tx() as c:
            for r in found:
                old = c.execute(
                    "SELECT row_json FROM binder_records WHERE sub = ? AND rid = ?", (sub, r["id"])
                ).fetchone()
                if old is not None:
                    kept = json.loads(old[0])
                    c.execute(
                        "UPDATE binder_records SET scryfall_id = ?, row_json = ? WHERE sub = ? AND rid = ?",
                        (
                            r["scryfall_id"],
                            json.dumps({**r, **_told(kept), "tags": kept.get("tags") or []}),
                            sub,
                            r["id"],
                        ),
                    )

    def rename_tag(self, sub: str, was: str, now: str) -> None:
        with self.db.tx() as c:
            for rid, text in c.execute(
                "SELECT rid, row_json FROM binder_records WHERE sub = ?", (sub,)
            ).fetchall():
                row = json.loads(text)
                tags = [str(t) for t in row.get("tags") or []]
                new = [t if t.casefold() != was.casefold() else now for t in tags]
                if new != tags:
                    row["tags"] = [t for t in new if t]
                    c.execute(
                        "UPDATE binder_records SET row_json = ? WHERE sub = ? AND rid = ?",
                        (json.dumps(row), sub, rid),
                    )

    def set_uid(self, sub: str, rid: int, uid: str) -> None:
        with self.db.tx() as c:
            c.execute(
                "UPDATE binder_records SET scryfall_id = ? WHERE sub = ? AND rid = ? AND scryfall_id = ''",
                (uid, sub, int(rid)),
            )

    def to_price(self, since: float, *, sub: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in self._rows(
            "SELECT b.sub, b.rid, b.scryfall_id, b.row_json FROM binder_records b JOIN binder_reads s "
            "ON s.sub = b.sub WHERE s.seen_at >= ?" + (" AND b.sub = ?" if sub else ""),
            (int(since), sub) if sub else (int(since),),
        ):
            row = json.loads(r["row_json"])
            out.append(
                {
                    "sub": r["sub"],
                    "rid": r["rid"],
                    "uid": r["scryfall_id"],
                    "name": str(row.get("name") or ""),
                    "set": str(row.get("set") or ""),
                    "cn": str(row.get("collector_number") or ""),
                }
            )
        if sub:
            return out
        for d in self._rows("SELECT cards_json FROM owned_decks WHERE read_at >= ?", (int(since),)):
            out += [c for c in json.loads(d["cards_json"] or "[]") if isinstance(c, dict)]
        return out

    def forget_old(self, since: float) -> int:
        with self.db.tx() as c:
            n = c.execute("DELETE FROM owned_decks WHERE read_at < ?", (int(since),)).rowcount
            old = [r[0] for r in c.execute("SELECT sub FROM binder_reads WHERE seen_at < ?", (int(since),))]
            for sub in old:
                c.execute("DELETE FROM binder_records WHERE sub = ?", (sub,))
            n += c.execute("DELETE FROM binder_reads WHERE seen_at < ?", (int(since),)).rowcount
            return n

    def note_deck(
        self, sub: str, deck_id: str, name: str, rows: list[dict[str, Any]], now: float | None = None
    ) -> None:
        t = int(time.time() if now is None else now)
        with self.db.tx() as c:
            c.execute(
                "INSERT INTO owned_decks (sub, deck_id, deck_name, cards_json, read_at) "
                "SELECT ?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?) "
                "ON CONFLICT(sub, deck_id) DO UPDATE SET deck_name = excluded.deck_name, "
                "cards_json = excluded.cards_json, read_at = excluded.read_at",
                (sub, str(deck_id), name, json.dumps(rows, separators=(",", ":")), t, sub),
            )

    def latest(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        want = sorted({i for i in ids if i})
        out: dict[str, dict[str, Any]] = {}
        for i in range(0, len(want), 500):
            chunk = want[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for r in self._rows(
                f"SELECT p.scryfall_id, p.{_POINT.replace(', ', ', p.')} FROM price_points p "
                f"WHERE p.scryfall_id IN ({marks}) AND p.day = "
                "(SELECT MAX(day) FROM price_points q WHERE q.scryfall_id = p.scryfall_id)",
                tuple(chunk),
            ):
                out[r.pop("scryfall_id")] = r
        return out

    def with_prices(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        points = self.latest(r.get("scryfall_id") or "" for r in rows)
        for r in rows:
            point = points.get(r.get("scryfall_id") or "")
            unit, cur = unit_price(point, r.get("finish") or "nonfoil")
            r["price"] = (
                None
                if unit is None
                else {
                    "unit": unit,
                    "currency": cur,
                    "value": round(unit * int(r.get("quantity") or 0), 2),
                    "day": point["day"] if point else None,
                }
            )
        return rows

    def value(self, sub: str) -> dict[str, Any] | None:
        info = self.info(sub)
        if info is None or info.get("read_at") is None:
            return None
        usd = 0.0
        copies = entries = unpriced = 0
        day = ""
        for r in self._rows(
            "SELECT b.finish, b.quantity, p.day, p.usd, p.usd_foil, p.usd_etched FROM binder_records b "
            + _latest("p", "b.scryfall_id")
            + " WHERE b.sub = ?",
            (sub,),
        ):
            entries += 1
            copies += int(r["quantity"] or 0)
            unit = r.get(_usd_column(r["finish"]))
            if unit is None:
                unpriced += 1
                continue
            usd += float(unit) * int(r["quantity"] or 0)
            day = max(day, r["day"] or "")
        return {
            "usd": round(usd, 2),
            "copies": copies,
            "entries": entries,
            "unpriced": unpriced,
            "day": day or None,
            "read_at": info["read_at"],
            "complete": bool(info["complete"]),
        }

    def listing(
        self, sub: str, *, q: str = "", offset: int = 0, limit: int = 24, descending: bool = True
    ) -> dict[str, Any]:
        price = "CASE b.finish WHEN 'foil' THEN p.usd_foil WHEN 'etched' THEN p.usd_etched ELSE p.usd END"
        where, args = "b.sub = ?", [sub]
        if q.strip():
            where += " AND b.name LIKE ? ESCAPE '\\'"
            text = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            args.append(f"%{text}%")
        with self.db._lock:
            total = int(
                self.db._conn.execute(
                    f"SELECT COUNT(*) FROM binder_records b WHERE {where}", args
                ).fetchone()[0]
            )
        rows = self._rows(
            "SELECT b.row_json FROM binder_records b "
            + _latest("p", "b.scryfall_id")
            + f" WHERE {where} ORDER BY ({price}) IS NULL, ({price}) {'DESC' if descending else 'ASC'}, "
            "b.name COLLATE NOCASE, b.rid LIMIT ? OFFSET ?",
            (*args, int(limit), int(offset)),
        )
        return {"rows": self.with_prices([json.loads(r["row_json"]) for r in rows]), "total": total}

    def history(self, scryfall_id: str, since: str) -> list[dict[str, Any]]:
        if not scryfall_id:
            return []
        return self._rows(
            f"SELECT {_POINT} FROM price_points WHERE scryfall_id = ? AND day >= ? ORDER BY day",
            (scryfall_id, since),
        )

    def owned_where(self, sub: str, scryfall_id: str) -> list[str]:
        if not scryfall_id:
            return []
        out = []
        with self.db._lock:
            if self.db._conn.execute(
                "SELECT 1 FROM binder_records WHERE sub = ? AND scryfall_id = ? LIMIT 1", (sub, scryfall_id)
            ).fetchone():
                out.append("binder")
            for (cards,) in self.db._conn.execute("SELECT cards_json FROM owned_decks WHERE sub = ?", (sub,)):
                if f'"{scryfall_id}"' in cards and any(
                    isinstance(c, dict) and c.get("uid") == scryfall_id for c in json.loads(cards or "[]")
                ):
                    out.append("decks")
                    break
        return out
