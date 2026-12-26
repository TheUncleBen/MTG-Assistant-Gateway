from __future__ import annotations

import asyncio
import contextvars
import hashlib
import logging
import time
from collections import Counter
from typing import TYPE_CHECKING, Any

from . import dbwait, notify, profile, profile_page
from .decks import DeckError
from .digits import is_digits

if TYPE_CHECKING:
    from .db import Database
    from .decks import DeckService
    from .notify import Notifier

logger = logging.getLogger(__name__)

POLL_EVERY = 15 * 60.0
START_DELAY = 120.0
PHONE_RECENT = 12 * 3600.0
STALE_AFTER = 24 * 3600.0
IDLE_WAIT = 10.0
IDLE_POLL = 0.5
MAX_SINGLE = 3
FINGERPRINT_LEN = 12
ALERTS_STATE = "notify.alerts_state"
TITLE = "New on Archidekt"
KIND_TITLES = {
    "ForumThread": "Forum reply",
    "Global": "Forum news",
    "Sticky": "Forum news",
    "Features": "Forum news",
    "Deck": "Deck comment",
    "DeckThread": "Deck comment",
    "DeckUserEditorLink": "Deck editor",
    "News": "News",
    "Profile": "Profile",
    "Contest": "Contest",
}


def title_for(item: dict[str, Any]) -> str:
    return notify.push_title("archidekt", KIND_TITLES.get(str(item.get("kind") or ""), "New alert"))


def keys_for(items: list[dict[str, Any]]) -> list[str]:
    seen: Counter[str] = Counter()
    out = []
    for item in reversed(items):
        mark = fingerprint(item)
        out.append(f"ark-{mark}-{seen[mark]}")
        seen[mark] += 1
    out.reverse()
    return out


ARCHIDEKT_SITE = "https://archidekt.com/"


def mirror(db: Database, sub: str, items: list[dict[str, Any]]) -> int:
    if notify.prefs(db, sub)["deliver"].get("archidekt") == "off":
        return 0
    n = 0
    for item, key in reversed(list(zip(items, keys_for(items), strict=True))):
        text = str(item.get("text") or "").strip() or "Something new is in your Archidekt alerts."
        got = db.add_gateway_alert(
            sub,
            "alerts",
            title_for(item),
            text,
            path_for(item),
            keep=notify.KEPT_ALERTS,
            kind="archidekt",
            subject=KIND_TITLES.get(str(item.get("kind") or ""), ""),
            ukey=key,
            seen=bool(item.get("seen")),
        )
        n += got is not None
    return n


def fingerprint(item: dict[str, Any]) -> str:
    raw = "\n".join((str(item.get("kind") or ""), str(item.get("text") or ""), str(item.get("url") or "")))
    return hashlib.sha256(raw.encode()).hexdigest()[:FINGERPRINT_LEN]


def path_for(item: dict[str, Any]) -> str:
    href = profile_page._gateway_url(item.get("url"))
    if href and href.startswith("/") and not href.startswith("//"):
        return href
    if href and href.startswith(ARCHIDEKT_SITE):
        return href
    return "/notifications"


def _state(db: Database, sub: str, uid: int) -> dict[str, Any] | None:
    got = db.get_pref(sub, ALERTS_STATE)
    if not isinstance(got, dict) or got.get("uid") != uid or not isinstance(got.get("count"), int):
        return None
    if time.time() - float(got.get("at") or 0) > STALE_AFTER:
        return None
    return got


def _save(db: Database, sub: str, uid: int, count: int, known: list[str] | None) -> None:
    db.set_pref(sub, ALERTS_STATE, {"uid": uid, "count": count, "known": known, "at": int(time.time())})


def forget(db: Database, sub: str) -> None:
    db.delete_pref(sub, ALERTS_STATE)


def seen_in_bell(db: Database, sub: str, uid: int, items: list[dict[str, Any]]) -> None:
    _save(db, sub, uid, 0, [fingerprint(i) for i in items])


def new_alerts(items: list[dict[str, Any]], known: list[str] | None, rise: int) -> list[dict[str, Any]]:
    left = Counter(known or ())
    out = []
    for item in reversed(items):
        mark = fingerprint(item)
        if left[mark] > 0:
            left[mark] -= 1
        elif not item.get("seen"):
            out.append(item)
    out.reverse()
    return out[: max(0, rise)]


class AlertWatch:
    def __init__(self, decks: DeckService, notifier: Notifier, interval: float = POLL_EVERY):
        self.decks = decks
        self.db = decks.db
        self.notifier = notifier
        self.interval = interval
        self._lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return self.notifier.enabled

    async def loop(self) -> None:
        await asyncio.sleep(START_DELAY)
        while True:
            try:
                await self.run_round()
            except Exception:
                logger.exception("Archidekt alerts round failed")
            await asyncio.sleep(self.interval)

    def members(self) -> list[str]:
        out = []
        for sub, topic in notify.push_members(self.db):
            if not self.notifier.phone_recent(topic, PHONE_RECENT):
                continue
            if not notify.prefs(self.db, sub)["on_alerts"] or self.db.get_link(sub) is None:
                continue
            out.append(sub)
        return out

    async def run_round(self) -> int:
        if not self.enabled:
            return 0
        async with self._lock:
            task = asyncio.get_running_loop().create_task(self._round(), context=contextvars.Context())
            return await task

    async def _round(self) -> int:
        with dbwait.job(self.db):
            return await self._members_round()

    async def _members_round(self) -> int:
        n = 0
        for sub in self.members():
            result = await self.check(sub)
            n += 1
            if result.get("error") in ("unavailable", "rate_limited"):
                break
        return n

    async def _idle(self) -> bool:
        if self.decks.client.pacer.paused():
            return False
        deadline = time.monotonic() + IDLE_WAIT
        while self.decks.archidekt_busy():
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(IDLE_POLL)
        return True

    async def _read(self, sub: str, fn: Any) -> Any:
        if not await self._idle():
            return None
        try:
            self.decks._sync_spend(sub)
        except DeckError:
            return None
        return await self.decks._call_unslotted(sub, fn, background=True)

    async def check(self, sub: str) -> dict[str, Any]:
        try:
            return await self._check(sub)
        except DeckError as exc:
            logger.info("Archidekt alerts look stopped for a member: %s", exc.kind)
            return {"error": exc.kind}
        except Exception:
            logger.exception("Archidekt alerts look failed")
            return {"error": "internal"}

    async def _check(self, sub: str) -> dict[str, Any]:
        link = self.db.get_link(sub)
        uid_text = str((link or {}).get("archidekt_user_id") or "")
        if not is_digits(uid_text):
            return {"skipped": "not_linked"}
        uid = int(uid_text)
        client = self.decks.client
        kept = profile_page._COUNT.get(sub)
        if kept and kept[0] > time.monotonic():
            count = kept[1]
        else:
            got = await self._read(sub, lambda token, *_: client.notification_count(token, uid))
            if got is None:
                return {"skipped": "busy"}
            count = int(got)
            profile_page._COUNT[sub] = (time.monotonic() + profile_page.COUNT_TTL, count)
        state = _state(self.db, sub, uid)
        if state is None:
            _save(self.db, sub, uid, count, None)
            return {"count": count, "start": True}
        if count <= state["count"]:
            _save(self.db, sub, uid, count, state.get("known"))
            return {"count": count}
        rows = await self._read(sub, lambda token, *_: client.notifications(token, uid))
        if rows is None:
            return {"skipped": "busy"}
        items = profile.notification_rows(rows)
        state = _state(self.db, sub, uid) or state
        fresh = new_alerts(items, state.get("known"), count - int(state["count"]))
        _save(self.db, sub, uid, count, [fingerprint(i) for i in items])
        await self._push(sub, fresh, dict(zip(map(id, items), keys_for(items), strict=True)))
        mirror(self.db, sub, items)
        return {"count": count, "pushed": len(fresh)}

    async def _push(self, sub: str, fresh: list[dict[str, Any]], keys: dict[int, str]) -> None:
        if len(fresh) > MAX_SINGLE:
            await self.notifier.send(
                sub,
                "alerts",
                notify.push_title("archidekt", f"{len(fresh)} new alerts"),
                "Comments, replies or follows are waiting in your Archidekt alerts.",
                "/notifications?type=archidekt",
                retry=True,
                ukey=f"ark-many-{keys[id(fresh[0])]}",
            )
            return
        for item in reversed(fresh):
            text = str(item.get("text") or "").strip() or "Something new is in your Archidekt alerts."
            await self.notifier.send(
                sub,
                "alerts",
                title_for(item),
                text,
                path_for(item),
                retry=True,
                subject=KIND_TITLES.get(str(item.get("kind") or ""), ""),
                ukey=keys[id(item)],
            )
