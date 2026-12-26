from __future__ import annotations

import datetime as _dt
import functools
import re
import time
import zoneinfo
from contextvars import ContextVar

TZ_COOKIE = "mtg_tzo"
ZONE_COOKIE = "mtg_tz"
_MOST = 14 * 60
_ZONE_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}")
_ZONE_MAX = 64
_NO_PLACE = frozenset({"localtime", "factory"})

_offset: ContextVar[int] = ContextVar("local_day_offset", default=0)
_zone: ContextVar[zoneinfo.ZoneInfo | None] = ContextVar("local_day_zone", default=None)


def offset_from_cookie(value: str | None) -> int:
    text = (value or "").strip()
    digits = text[1:] if text[:1] == "-" else text
    if not (digits.isascii() and digits.isdigit() and len(digits) <= 3) or int(digits) > _MOST:
        return 0
    return int(text) * 60


def set_offset(seconds: int):
    return _offset.set(seconds)


def reset_offset(token) -> None:
    _offset.reset(token)


def offset() -> int:
    return _offset.get()


@functools.lru_cache(maxsize=1)
def _known_zones() -> frozenset[str]:
    return frozenset(zoneinfo.available_timezones())


def zone_from_cookie(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text or len(text) > _ZONE_MAX or not _ZONE_RE.fullmatch(text) or text not in _known_zones():
        return None
    if text.casefold() in _NO_PLACE:
        return None
    return text


def set_zone(name: str | None):
    try:
        return _zone.set(zoneinfo.ZoneInfo(name) if name else None)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError):
        return _zone.set(None)


def reset_zone(token) -> None:
    _zone.reset(token)


def day_of(ts: float) -> str:
    zone = _zone.get()
    if zone is not None:
        try:
            return _dt.datetime.fromtimestamp(int(ts), zone).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            pass
    return time.strftime("%Y-%m-%d", time.gmtime(int(ts) + offset()))


def _zone_date(now: float) -> tuple[zoneinfo.ZoneInfo, _dt.date] | None:
    zone = _zone.get()
    if zone is None:
        return None
    try:
        return zone, _dt.datetime.fromtimestamp(int(now), zone).date()
    except (OverflowError, OSError, ValueError):
        return None


def _midnight(zone: zoneinfo.ZoneInfo, day: _dt.date) -> int:
    return int(_dt.datetime(day.year, day.month, day.day, tzinfo=zone).timestamp())


def day_start(now: float, days_back: int = 0) -> int:
    at = _zone_date(now)
    if at is not None:
        try:
            return _midnight(at[0], at[1] - _dt.timedelta(days=days_back))
        except (OverflowError, OSError, ValueError):
            pass
    local = int(now) + offset()
    return (local // 86400 - days_back) * 86400 - offset()


def year_start(now: float) -> int:
    import calendar

    at = _zone_date(now)
    if at is not None:
        try:
            return _midnight(at[0], at[1].replace(month=1, day=1))
        except (OverflowError, OSError, ValueError):
            pass
    year = time.gmtime(int(now) + offset()).tm_year
    return int(calendar.timegm((year, 1, 1, 0, 0, 0))) - offset()


def month_start(now: float) -> int:
    import calendar

    at = _zone_date(now)
    if at is not None:
        try:
            return _midnight(at[0], at[1].replace(day=1))
        except (OverflowError, OSError, ValueError):
            pass
    t = time.gmtime(int(now) + offset())
    return int(calendar.timegm((t.tm_year, t.tm_mon, 1, 0, 0, 0))) - offset()
