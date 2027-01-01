from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .db import Database

logger = logging.getLogger(__name__)

PREFIX = "mtg-gateway-"
CUT_OFF_AFTER_SECONDS = 86400
CUT_OFF_COPY = re.compile(r"mtg-gateway-\d{8}T\d{6}Z(?:\.[0-9a-f]{8})?\.tmp")
SUFFIX = ".sqlite"
WORK_PREFIX = ".backup-"
STALE_WORK_SECONDS = 3600


def _remove_work_dir(work: Path) -> None:
    try:
        shutil.rmtree(work)
    except OSError as exc:
        logger.warning("could not remove backup work folder %s: %s", work, type(exc).__name__)


def sweep_work_dirs(backup_dir: Path, older_than: float = STALE_WORK_SECONDS) -> int:
    cutoff = time.time() - older_than
    removed = 0
    for d in backup_dir.glob(f"{WORK_PREFIX}*"):
        try:
            if d.is_dir() and not d.is_symlink() and d.lstat().st_mtime < cutoff:
                _remove_work_dir(d)
                removed += 1
                logger.info("removed stale backup work folder %s", d)
        except OSError as exc:
            logger.warning("could not inspect %s: %s", d, type(exc).__name__)
    return removed


def export_now(db: Database, backup_dir: Path, keep_days: int, copy_dir: Path | None = None) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_dir / f"{PREFIX}{stamp}{SUFFIX}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    sweep_work_dirs(backup_dir)
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=backup_dir))
    try:
        tmp = work / dest.name
        os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600))
        db.backup_to(tmp)
        tmp.replace(dest)
    finally:
        _remove_work_dir(work)
    removed = prune(backup_dir, keep_days)
    logger.info("backup written to %s (%d old copies removed)", dest, removed)
    last_run["copy_error"] = None
    if copy_dir is not None:
        try:
            copy_backup(dest, copy_dir, keep_days)
        except OSError as exc:
            last_run["copy_error"] = type(exc).__name__
            logger.error("backup copy to %s failed: %s", copy_dir, type(exc).__name__)
    return dest


def copy_backup(src: Path, copy_dir: Path, keep_days: int) -> Path:
    copy_dir.mkdir(parents=True, exist_ok=True)
    dest = copy_dir / src.name
    tmp = dest.with_suffix(f".{secrets.token_hex(4)}.tmp")
    prune(copy_dir, keep_days, newest_stays=True)
    try:
        _write_copy(src, tmp)
        tmp.replace(dest)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        raise
    removed = prune(copy_dir, keep_days)
    logger.info("backup copied to %s (%d old copies removed)", dest, removed)
    return dest


def _write_copy(src: Path, tmp: Path) -> None:
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as out, open(src, "rb") as data:
        shutil.copyfileobj(data, out)
        os.fchmod(out.fileno(), 0o600)
        if not os.path.samestat(os.fstat(out.fileno()), os.lstat(tmp)):
            raise OSError("the temporary backup copy was replaced while it was written")


def prune(backup_dir: Path, keep_days: int, *, newest_stays: bool = False) -> int:
    cutoff = time.time() - keep_days * 86400
    newest = newest_backup(backup_dir) if newest_stays else None
    removed = 0
    for f in backup_dir.glob(f"{PREFIX}*{SUFFIX}"):
        try:
            if f.stat().st_mtime < cutoff and (newest is None or f != newest[0]):
                f.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("could not prune %s: %s", f, exc)
    for f in backup_dir.glob(f"{PREFIX}*.tmp"):
        try:
            if CUT_OFF_COPY.fullmatch(f.name) and f.stat().st_mtime < time.time() - CUT_OFF_AFTER_SECONDS:
                f.unlink()
        except OSError as exc:
            logger.warning("could not remove the cut-off copy %s: %s", f, exc)
    return removed


def seconds_until(hour_utc: int, now: datetime | None = None) -> float:
    now = now or datetime.now(UTC)
    target = now.replace(hour=hour_utc, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


last_run: dict[str, object] = {}


def newest_backup(backup_dir: Path) -> tuple[Path, float] | None:
    best: tuple[Path, float] | None = None
    for f in backup_dir.glob(f"{PREFIX}*{SUFFIX}"):
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        if best is None or mtime > best[1]:
            best = (f, mtime)
    return best


async def nightly_loop(
    db: Database,
    backup_dir: Path,
    hour_utc: int,
    keep_days: int,
    copy_dir: Path | None = None,
    on_failed: Callable[[str], Awaitable[object]] | None = None,
) -> None:
    while True:
        await asyncio.sleep(seconds_until(hour_utc))
        try:
            dest = await asyncio.to_thread(export_now, db, backup_dir, keep_days, copy_dir)
            last_run.update(ok=True, at=int(time.time()), file=dest.name, error=None)
        except Exception as exc:
            last_run.update(ok=False, at=int(time.time()), error=type(exc).__name__)
            logger.exception("nightly backup failed")
            if on_failed is not None:
                try:
                    await on_failed(type(exc).__name__)
                except Exception:
                    logger.exception("backup alert failed")


PURGE_INTERVAL_SECONDS = 3600


async def purge_loop(
    db: Database, interval: float = PURGE_INTERVAL_SECONDS, also: Callable[[], object] | None = None
) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await asyncio.to_thread(db.purge_expired)
        except Exception:
            logger.exception("database purge failed")
        if also is not None:
            try:
                await asyncio.to_thread(also)
            except Exception:
                logger.exception("hourly purge of Archidekt sessions or missed scanner pictures failed")
