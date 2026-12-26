from __future__ import annotations

import asyncio
import contextlib
import gzip
import json
import logging
import os
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..busy import outage
from ..digits import is_digits
from .names import fold
from .scryfall import PRINT_ORDERS, PRINT_PAGES, ScryfallError, browse_row

logger = logging.getLogger(__name__)

COPY_FILE = "scryfall-printings.sqlite"
BULK_TYPE = "default_cards"
COPY_TTL = 24 * 3600
RETRY_AFTER_FAILURE = 6 * 3600
RETRY_AFTER_BAD_FILE = COPY_TTL
SETTING = "printings_copy"
START_DELAY = 60.0
CHECK_EVERY = 3600.0
MIN_PRINTINGS = 50_000
PAGE = 175
BATCH = 2000
ZDICT_ROWS = 200
ZDICT_MAX = 32 * 1024
CHUNK = 1 << 20
DOWNLOAD_HOSTS = ("data.scryfall.io", "api.scryfall.com")
PRICE_KEYS = ("usd", "usd_foil", "usd_etched", "eur", "eur_foil", "tix")
NAMELESS_LAYOUTS = ("art_series",)
CATALOG_EXTRAS = ("token", "double_faced_token", "emblem", "art_series", "planar", "scheme", "vanguard")
CARD_NAMES_KEY = "card_names"

SCHEMA = """
CREATE TABLE printings (
    oracle_id TEXT NOT NULL,
    released TEXT NOT NULL,
    usd REAL,
    finishes TEXT NOT NULL,
    frame TEXT NOT NULL,
    border TEXT NOT NULL,
    set_code TEXT NOT NULL,
    cn TEXT NOT NULL,
    row BLOB NOT NULL
);
CREATE TABLE names (
    name TEXT PRIMARY KEY, oracle_id TEXT NOT NULL, card_name TEXT NOT NULL, whole INTEGER NOT NULL
) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB) WITHOUT ROWID;
"""
INDEXES = "CREATE INDEX printings_oracle ON printings (oracle_id, released);"


class CopyBroken(Exception): ...


class Stopped(Exception): ...


def _iso(value: Any) -> str | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).astimezone(UTC).isoformat(timespec="seconds")
    except ValueError:
        return None


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day(as_of: str | None) -> str | None:
    try:
        day = datetime.fromisoformat(str(as_of)).astimezone(UTC)
    except ValueError:
        return None
    return f"{day.day} {_MONTHS[day.month - 1]} {day.year}"


def as_of_line(as_of: str | None) -> str:
    day = _day(as_of)
    where = f"As of {day}" if day else "From the gateway's own copy"
    return f"{where} \u00b7 {outage('unavailable', 'Scryfall').removesuffix('.')}"


def prices_line(as_of: str | None) -> str:
    return "Prices are from that day, not today." if _day(as_of) else "Prices are from that copy, not today."


def _oracle(card: dict[str, Any]) -> str | None:
    faces = card.get("card_faces") if isinstance(card.get("card_faces"), list) else []
    oid = card.get("oracle_id") or (
        faces[0].get("oracle_id") if faces and isinstance(faces[0], dict) else None
    )
    return oid.lower() if isinstance(oid, str) and oid else None


def _cards(gz_path: Path, stop: threading.Event) -> Any:
    try:
        with gzip.open(gz_path, "rt", encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if stop.is_set():
                    raise Stopped()
                text = line.strip()
                if not text:
                    continue
                try:
                    card = json.loads(text)
                except ValueError as exc:
                    raise CopyBroken(f"line {n} is not JSON") from exc
                if isinstance(card, dict) and card.get("object") == "card":
                    yield card
    except (OSError, EOFError, zlib.error, UnicodeDecodeError) as exc:
        raise CopyBroken(f"the file is cut off or damaged ({exc.__class__.__name__})") from exc


def _row(card: dict[str, Any]) -> dict[str, Any]:
    row = browse_row(card)
    row["_prices"] = card.get("prices") if isinstance(card.get("prices"), dict) else {}
    return row


def build(
    gz_path: Path,
    out: Path,
    meta: dict[str, str],
    *,
    stop: threading.Event | None = None,
    min_printings: int = MIN_PRINTINGS,
) -> int:
    stop = stop or threading.Event()
    tmp = out.with_name(out.name + ".new")
    tmp.unlink(missing_ok=True)
    conn = sqlite3.connect(tmp)
    count = 0
    try:
        conn.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
        rows = ((oid, _row(card)) for card in _cards(gz_path, stop) if (oid := _oracle(card)) is not None)
        first = [r for _n, r in zip(range(ZDICT_ROWS), rows, strict=False)]
        zdict = "".join(json.dumps(r, separators=(",", ":")) for _o, r in first).encode()[-ZDICT_MAX:]
        primed = zlib.compressobj(6, zdict=zdict)

        values: list[tuple[Any, ...]] = []
        full: list[tuple[str, str, str]] = []
        faces: list[tuple[str, str, str]] = []
        card_names: set[str] = set()

        def add(oid: str, row: dict[str, Any]) -> None:
            row["oracle_id"] = oid
            z = primed.copy()
            blob = z.compress(json.dumps(row, separators=(",", ":")).encode()) + z.flush()
            usd = (row.get("prices") or {}).get("usd")
            try:
                price = float(usd) if usd else None
            except ValueError:
                price = None
            values.append(
                (
                    oid,
                    str(row.get("released_at") or ""),
                    price,
                    "," + ",".join(row.get("finishes") or []) + ",",
                    row.get("frame") or "",
                    row.get("border") or "",
                    str(row.get("set") or "").lower(),
                    str(row.get("collector_number") or "").lower(),
                    blob,
                )
            )
            name = str(row.get("name") or "")
            if name and row.get("layout") not in NAMELESS_LAYOUTS:
                full.append((fold(name), oid, name))
                faces.extend((fold(p), oid, name) for p in name.split(" // ") if " // " in name)
            if name and row.get("layout") not in CATALOG_EXTRAS:
                card_names.add(name)

        def put() -> int:
            conn.executemany("INSERT INTO printings VALUES (?,?,?,?,?,?,?,?,?)", values)
            conn.executemany("INSERT OR IGNORE INTO names VALUES (?,?,?,0)", faces)
            conn.executemany(
                "INSERT INTO names VALUES (?,?,?,1) ON CONFLICT (name) DO UPDATE SET "
                "oracle_id = excluded.oracle_id, card_name = excluded.card_name, whole = 1 "
                "WHERE names.whole = 0",
                full,
            )
            n = len(values)
            values.clear()
            full.clear()
            faces.clear()
            return n

        for oid, row in first:
            add(oid, row)
        del first
        for oid, row in rows:
            add(oid, row)
            if len(values) >= BATCH:
                count += put()
        count += put()
        if count < min_printings:
            raise CopyBroken(f"only {count} printings (at least {min_printings} expected)")
        conn.execute(INDEXES)
        conn.executemany(
            "INSERT INTO meta VALUES (?,?)",
            [
                *({**meta, "count": str(count)}.items()),
                ("zdict", zdict),
                (CARD_NAMES_KEY, zlib.compress("\n".join(sorted(card_names)).encode(), 6)),
            ],
        )
        conn.commit()
        conn.close()
        if stop.is_set():
            raise Stopped()
        os.replace(tmp, out)
    except BaseException:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    return count


class PrintingsCopy:
    def __init__(self, folder: Path, scryfall: Callable[[], Any], enabled: Callable[[], bool] | None = None):
        self._scryfall = scryfall
        self._enabled = enabled or (lambda: True)
        self.path = Path(folder) / COPY_FILE
        self.next_path = self.path.with_name(COPY_FILE + ".next")
        self.min_printings = MIN_PRINTINGS
        self._next_try = self._read_next_try()
        self._closed = threading.Event()
        self._halt = threading.Event()
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._opened: tuple[int, int, int] | None = None
        self._meta: dict[str, Any] = {}
        self._derived_names: list[str] | None = None
        self._derived_for: Any = None
        self._damaged_stamp: tuple[int, int, int] | None = None
        self._task: asyncio.Task[None] | None = None

    @property
    def enabled(self) -> bool:
        try:
            return bool(self._enabled())
        except Exception:
            return True

    def _files(self) -> list[Path]:
        return [
            self.path,
            self.path.with_name(COPY_FILE + ".new"),
            self.path.with_name(COPY_FILE + ".download.gz"),
            self.next_path,
        ]

    def _read_next_try(self) -> float:
        try:
            return float(json.loads(self.next_path.read_text())["next_try"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0

    def _wait_until(self, when: float, why: str) -> None:
        self._next_try = when
        try:
            tmp = self.next_path.with_name(self.next_path.name + ".tmp")
            tmp.write_text(json.dumps({"next_try": when, "why": why}))
            os.replace(tmp, self.next_path)
        except OSError as exc:
            logger.warning("could not keep when to download Scryfall's printings next (%s)", exc)

    def _clear_wait(self) -> None:
        self._next_try = 0.0
        with contextlib.suppress(OSError):
            self.next_path.unlink()

    @staticmethod
    def _stamp_of(st: os.stat_result) -> tuple[int, int, int]:
        return (st.st_ino, st.st_mtime_ns, st.st_size)

    def _open(self) -> sqlite3.Connection | None:
        try:
            stamp = self._stamp_of(self.path.stat())
        except OSError:
            return None
        if self._conn is None or self._opened != stamp:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            self._meta = {}
            conn = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
            try:
                self._meta = dict(conn.execute("SELECT key, value FROM meta"))
            except BaseException:
                conn.close()
                raise
            self._conn = conn
            self._opened = stamp
        return self._conn

    def _damaged(self, exc: BaseException) -> None:
        try:
            stamp: tuple[int, int, int] | None = self._stamp_of(self.path.stat())
        except OSError:
            stamp = None
        if stamp != self._damaged_stamp:
            self._damaged_stamp = stamp
            logger.warning(
                "the local copy of Scryfall's printings can't be read (%s: %s); the next download "
                "replaces it",
                exc.__class__.__name__,
                exc,
            )

    def meta(self) -> dict[str, Any]:
        with self._lock:
            try:
                return dict(self._meta) if self._open() is not None else {}
            except (sqlite3.Error, ValueError) as exc:
                self._damaged(exc)
                return {}

    @property
    def as_of(self) -> str | None:
        return _iso(self.meta().get("updated_at"))

    def age(self) -> float:
        try:
            return time.time() - float(self.meta().get("downloaded_at") or "")
        except ValueError:
            return float("inf")

    def due(self) -> bool:
        return self.enabled and self.age() >= COPY_TTL and time.time() >= self._next_try

    def remove(self) -> None:
        self._halt.set()
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            self._opened = None
            self._meta = {}
            removed = []
            for f in self._files():
                with contextlib.suppress(FileNotFoundError):
                    f.unlink()
                    removed.append(f.name)
        self._next_try = 0.0
        if removed:
            logger.info("local copy of Scryfall's printings turned off: %s deleted", ", ".join(removed))

    def setting_changed(self, key: str) -> None:
        if key != SETTING:
            return
        if self.enabled:
            self._halt = threading.Event()
            self._clear_wait()
        else:
            self.remove()

    async def loop(self) -> None:
        await asyncio.sleep(START_DELAY)
        while True:
            await self.refresh()
            await asyncio.sleep(CHECK_EVERY)

    async def refresh(self) -> bool:
        if not self.enabled:
            if any(f.exists() for f in self._files()):
                await asyncio.to_thread(self.remove)
            return False
        if not self.due():
            return False
        client = self._scryfall()
        if client is None:
            return False
        halt = self._halt = threading.Event()
        received = {"whole": False}
        try:
            entry = await self._index(client)
            if entry["updated_at"] == str(self.meta().get("updated_at") or "-"):
                logger.info("Scryfall's printings file is unchanged since %s", entry["updated_at"])
                self._wait_until(time.time() + RETRY_AFTER_FAILURE, "nothing newer")
                return False
            started = time.monotonic()
            count = await self._download_and_build(client, entry, halt, received)
        except asyncio.CancelledError:
            halt.set()
            raise
        except Stopped:
            why = "the gateway is shutting down" if self._closed.is_set() else "the local copy was turned off"
            logger.info("download of Scryfall's printings stopped: %s", why)
            if not self.enabled:
                await asyncio.to_thread(self.remove)
            return False
        except Exception as exc:
            bad_file = received["whole"] and isinstance(exc, CopyBroken)
            wait = RETRY_AFTER_BAD_FILE if bad_file else RETRY_AFTER_FAILURE
            self._wait_until(time.time() + wait, str(exc)[:200])
            logger.warning("local copy of Scryfall's printings not updated (%s); the old one stays", exc)
            return False
        if not self.enabled or halt.is_set():
            await asyncio.to_thread(self.remove)
            return False
        self._clear_wait()
        logger.info(
            "local copy of Scryfall's printings updated: %d printings as of %s, %.1f MB, %.0f s",
            count,
            entry["updated_at"],
            self.path.stat().st_size / 1e6,
            time.monotonic() - started,
        )
        return True

    async def _index(self, client: Any) -> dict[str, str]:
        if client.retry_in() > 0:
            raise ScryfallError("rate_limited", outage("slow_down", "Scryfall"))
        try:
            resp = await client.http.get(f"{client.base}/bulk-data", headers=client.headers)
        except httpx.HTTPError as exc:
            raise ScryfallError("unavailable", f"Bulk-data index: {exc.__class__.__name__}.") from exc
        if resp.status_code != 200:
            raise ScryfallError("unavailable", f"Bulk-data index answered {resp.status_code}.")
        try:
            rows = resp.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise ScryfallError("contract", "Bulk-data index is not JSON.") from exc
        entry = next((r for r in rows or [] if isinstance(r, dict) and r.get("type") == BULK_TYPE), None)
        if entry is None:
            raise ScryfallError("contract", f"Bulk-data index has no {BULK_TYPE}.")
        uri = entry.get("jsonl_download_uri")
        updated = entry.get("updated_at")
        if not isinstance(uri, str) or not isinstance(updated, str) or not updated:
            raise ScryfallError("contract", f"{BULK_TYPE} has no jsonl_download_uri or updated_at.")
        where = urlsplit(uri)
        if where.scheme != "https" or where.hostname not in (*DOWNLOAD_HOSTS, urlsplit(client.base).hostname):
            raise ScryfallError("contract", f"{BULK_TYPE} is offered from an unexpected address.")
        size = entry.get("compressed_size")
        return {"uri": uri, "updated_at": updated, "size": str(size) if isinstance(size, int) else ""}

    async def _download_and_build(
        self, client: Any, entry: dict[str, str], halt: threading.Event, received: dict[str, bool]
    ) -> int:
        gz = self.path.with_name(self.path.name + ".download.gz")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        got = 0
        try:
            out = await asyncio.to_thread(open, gz, "wb")
            try:
                async with client.http.stream("GET", entry["uri"], headers=client.headers) as resp:
                    if resp.status_code != 200:
                        raise ScryfallError("unavailable", f"Bulk file answered {resp.status_code}.")
                    encoded = bool(resp.headers.get("content-encoding"))
                    expected = "" if encoded else resp.headers.get("content-length") or entry["size"]
                    pending = bytearray()
                    async for chunk in resp.aiter_bytes():
                        if halt.is_set():
                            raise Stopped()
                        pending += chunk
                        got += len(chunk)
                        if len(pending) >= CHUNK:
                            await asyncio.to_thread(out.write, bytes(pending))
                            pending.clear()
                    await asyncio.to_thread(out.write, bytes(pending))
            finally:
                await asyncio.to_thread(out.close)
            if expected and is_digits(expected) and int(expected) != got:
                raise ScryfallError("unavailable", f"The download was cut off ({got} of {expected} bytes).")
            if halt.is_set():
                raise Stopped()
            received["whole"] = True
            meta = {"updated_at": entry["updated_at"], "downloaded_at": str(time.time()), "uri": entry["uri"]}
            return await asyncio.to_thread(
                build, gz, self.path, meta, stop=halt, min_printings=self.min_printings
            )
        finally:
            with contextlib.suppress(OSError):
                gz.unlink()

    def close(self) -> None:
        self._closed.set()
        self._halt.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _rows(self, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._open()
            if conn is None:
                return []
            zdict = self._meta.get("zdict") or b""
            out = []
            for (blob,) in conn.execute(sql, args):
                z = zlib.decompressobj(zdict=zdict)
                out.append(json.loads(z.decompress(blob) + z.flush()))
            return out

    def _picker_rows(self, sql: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
        rows = self._rows(sql, args)
        for row in rows:
            row.pop("_prices", None)
        return rows

    def _count(self, sql: str, args: tuple[Any, ...]) -> int:
        with self._lock:
            conn = self._open()
            return int(conn.execute(sql, args).fetchone()[0]) if conn is not None else 0

    def _labelled(self, out: dict[str, Any]) -> dict[str, Any]:
        as_of = _iso(self._meta.get("updated_at"))
        return {
            **out,
            "from_local_copy": True,
            "as_of": as_of,
            "prices_as_of": as_of,
            "as_of_note": as_of_line(as_of),
        }

    def _reading(self, read: Callable[[], Any], empty: Any) -> Any:
        if not self.enabled:
            return empty
        try:
            return read()
        except (sqlite3.Error, zlib.error, ValueError, KeyError) as exc:
            with self._lock:
                self._damaged(exc)
            return empty

    def prints_now(self, oracle_id: str, **kw: Any) -> dict[str, Any] | None:
        return self._reading(lambda: self._prints(oracle_id, **kw), None)

    def _prints(
        self,
        oracle_id: str,
        *,
        page: int = 1,
        finish: str | None = None,
        frame: str | None = None,
        border: str | None = None,
        order: str = "newest",
        set_code: str | None = None,
        number: str | None = None,
    ) -> dict[str, Any] | None:
        oid = oracle_id.strip().lower()
        where, args = ["oracle_id = ?"], [oid]
        if not self._count("SELECT count(*) FROM printings WHERE oracle_id = ?", (oid,)):
            return None
        if finish:
            where.append("finishes LIKE ?")
            args.append(f"%,{finish},%")
        if frame:
            where.append("frame = ?")
            args.append(frame)
        if border:
            where.append("border = ?")
            args.append(border)
        if set_code and number:
            where += ["set_code = ?", "cn = ?"]
            args += [set_code.lower(), number.lower()]
        cond = " AND ".join(where)
        sort, direction = PRINT_ORDERS.get(order, PRINT_ORDERS["newest"])
        if sort == "usd":
            by = "usd IS NULL, usd ASC, released DESC"
        else:
            by = f"released {'DESC' if direction == 'desc' else 'ASC'}"
        total = self._count(f"SELECT count(*) FROM printings WHERE {cond}", tuple(args))
        cards = self._picker_rows(
            f"SELECT row FROM printings WHERE {cond} ORDER BY {by} LIMIT ? OFFSET ?",
            (*args, PAGE, (page - 1) * PAGE),
        )
        has_more = total > page * PAGE and page < PRINT_PAGES
        return self._labelled({"cards": cards, "has_more": has_more, "total_cards": total, "page": page})

    async def prints(self, oracle_id: str, **kw: Any) -> dict[str, Any] | None:
        return await asyncio.to_thread(self.prints_now, oracle_id, **kw)

    def printings_of_now(self, oracle_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        return self._reading(lambda: self._printings_of(oracle_ids), {})

    def _printings_of(self, oracle_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for oid in sorted({o.strip().lower() for o in oracle_ids}):
            for row in self._rows(
                "SELECT row FROM printings WHERE oracle_id = ? ORDER BY released DESC", (oid,)
            ):
                out.setdefault(oid, []).append(
                    {
                        "id": row.get("scryfall_id"),
                        "oracle_id": oid,
                        "name": row.get("name"),
                        "set": row.get("set"),
                        "collector_number": row.get("collector_number"),
                        "finishes": list(row.get("finishes") or []),
                        "prices": row.get("_prices") or {},
                    }
                )
        return out

    def oracle_of_now(self, name: str) -> tuple[str, str] | None:
        return self._reading(lambda: self._oracle_of(name), None)

    def _oracle_of(self, name: str) -> tuple[str, str] | None:
        with self._lock:
            conn = self._open()
            if conn is None:
                return None
            hit = conn.execute(
                "SELECT oracle_id, card_name FROM names WHERE name = ?", (fold(name),)
            ).fetchone()
            return (str(hit[0]), str(hit[1])) if hit else None

    async def oracle_of(self, name: str) -> tuple[str, str] | None:
        return await asyncio.to_thread(self.oracle_of_now, name)

    def picture_rows(self, page: int = 2000) -> Any:
        last = 0
        while self.enabled:
            with self._lock:
                try:
                    conn = self._open()
                    if conn is None:
                        return
                    zdict = self._meta.get("zdict") or b""
                    got = conn.execute(
                        "SELECT rowid, row FROM printings WHERE rowid > ? ORDER BY rowid LIMIT ?",
                        (last, page),
                    ).fetchall()
                except (sqlite3.Error, ValueError) as exc:
                    self._damaged(exc)
                    return
            if not got:
                return
            last = got[-1][0]
            for _rowid, blob in got:
                z = zlib.decompressobj(zdict=zdict)
                try:
                    card = json.loads(z.decompress(blob) + z.flush())
                except (zlib.error, ValueError):
                    continue
                url = card.get("image_small")
                if (
                    not isinstance(url, str)
                    or not url
                    or card.get("digital")
                    or card.get("paper") is False
                    or card.get("layout") in NAMELESS_LAYOUTS
                    or not card.get("scryfall_id")
                ):
                    continue
                yield (
                    str(card["scryfall_id"]),
                    str(card.get("oracle_id") or ""),
                    str(card.get("illustration_id") or ""),
                    str(card.get("set") or "").lower(),
                    str(card.get("collector_number") or "").lower(),
                    url,
                )

    def printing_now(self, set_code: str, number: str) -> dict[str, Any] | None:
        rows = self._reading(
            lambda: self._rows(
                "SELECT row FROM printings WHERE set_code = ? AND cn = ? LIMIT 1",
                (str(set_code).lower(), str(number).lower()),
            ),
            [],
        )
        if not rows:
            return None
        row = rows[0]
        row.pop("_prices", None)
        return row

    def card_names_now(self) -> list[str]:
        return self._reading(self._card_names, [])

    def _card_names(self) -> list[str]:
        with self._lock:
            conn = self._open()
            if conn is None:
                return []
            blob = self._meta.get(CARD_NAMES_KEY)
            if blob:
                return [n for n in zlib.decompress(blob).decode().split("\n") if n]
            if self._derived_names is None or self._derived_for != self._opened:
                zdict = self._meta.get("zdict") or b""
                names: set[str] = set()
                for (row,) in conn.execute("SELECT row FROM printings"):
                    z = zlib.decompressobj(zdict=zdict)
                    card = json.loads(z.decompress(row) + z.flush())
                    name = str(card.get("name") or "")
                    if name and card.get("layout") not in CATALOG_EXTRAS:
                        names.add(name)
                self._derived_names, self._derived_for = sorted(names), self._opened
            return list(self._derived_names)
