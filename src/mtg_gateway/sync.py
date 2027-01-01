from __future__ import annotations

import asyncio
import contextvars
import logging
import time
from typing import Any

from . import dbwait
from .decks import DeckError, DeckService

logger = logging.getLogger(__name__)

OPEN_GAP = 5 * 60.0
IDLE_WAIT = 10.0
IDLE_POLL = 0.5
MAX_DECK_READS = 5
OTHER_GAP = 30 * 60.0
GONE_GAP = 6 * 3600.0
START_DELAY = 120.0
MAX_SEEN = 20_000


class DeckSync:
    def __init__(self, decks: DeckService, minutes: int):
        self.decks = decks
        self.db = decks.db
        self.interval = max(0, int(minutes)) * 60.0
        self._lock = asyncio.Lock()
        self._checked: dict[str, float] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._seen: dict[tuple[str, str], str] = {}
        self._next_read: dict[tuple[str, str], float] = {}

    @property
    def enabled(self) -> bool:
        return self.interval > 0

    def out_of_date(self, proposal_id: str) -> int | None:
        return self.db.needs_look_since(proposal_id)

    def opened(self, sub: str) -> None:
        if not self.enabled or sub in self._tasks:
            return
        last = self._checked.get(sub)
        if last is not None and time.monotonic() - last < OPEN_GAP:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._checked[sub] = time.monotonic()
        if self.db.get_link(sub) is None:
            return
        task = loop.create_task(self.check(sub), context=contextvars.Context())
        self._tasks[sub] = task

        def done(t: asyncio.Task[Any]) -> None:
            if self._tasks.get(sub) is t:
                self._tasks.pop(sub, None)
            if not t.cancelled() and t.exception() is not None:
                logger.info("deck sync check failed: %r", t.exception())

        task.add_done_callback(done)

    async def loop(self) -> None:
        await asyncio.sleep(START_DELAY)
        while True:
            try:
                await self.run_round()
            except Exception:
                logger.exception("deck sync round failed")
            await asyncio.sleep(self.interval)

    async def run_round(self) -> int:
        subs = list(dict.fromkeys(r["owner_sub"] for r in self.db.pending_baselines()))
        n = 0
        for sub in subs:
            if self.db.get_link(sub) is None:
                continue
            self._checked[sub] = time.monotonic()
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

    async def check(self, sub: str) -> dict[str, Any]:
        async with self._lock:
            try:
                with dbwait.job(self.db):
                    return await self._check(sub)
            except DeckError as exc:
                logger.info("deck sync stopped for a member: %s", exc.kind)
                return {"error": exc.kind}
            except Exception:
                logger.exception("deck sync check failed")
                return {"error": "internal"}

    async def _check(self, sub: str) -> dict[str, Any]:
        if len(self._seen) >= MAX_SEEN:
            self._seen.clear()
        if len(self._next_read) >= MAX_SEEN:
            self._next_read.clear()
        if not await self._idle():
            return {"skipped": "busy"}
        rows = await self.decks.sync_deck_list(sub)
        if rows is None:
            return {"skipped": "slow"}
        listed = {str(d["id"]): str(d.get("updated_at") or "") for d in rows}
        waiting: dict[str, None] = {}
        others: dict[str, None] = {}
        for p in self.db.pending_baselines(sub):
            (waiting if p["deck_id"] in listed else others)[p["deck_id"]] = None
        reads, flagged, updated, skipped = 0, [], [], ""
        for deck_id in [*waiting, *others]:
            key = (sub, deck_id)
            own = deck_id in listed
            if own and listed[deck_id] and self._seen.get(key) == listed[deck_id]:
                continue
            if not own and time.monotonic() < self._next_read.get(key, 0.0):
                continue
            if reads >= MAX_DECK_READS:
                skipped = "read_cap"
                break
            if self.decks.deck_busy(sub, deck_id):
                continue
            if not await self._idle():
                skipped = "busy"
                break
            if own:
                deck = await self.decks.sync_read_deck(sub, deck_id)
            else:
                self._next_read[key] = time.monotonic() + OTHER_GAP
                try:
                    deck = await self.decks.sync_read_any_deck(sub, deck_id)
                except DeckError as exc:
                    if exc.kind not in ("not_found", "auth", "forbidden", "not_linked"):
                        raise
                    reads += 1
                    self._next_read[key] = time.monotonic() + GONE_GAP
                    continue
            reads += 1
            if self.decks.deck_busy(sub, deck_id):
                continue
            for pid, status in self.decks.recheck_waiting(sub, deck).items():
                (flagged if status == "needs_look" else updated).append(pid)
            if own:
                self._seen[key] = listed[deck_id]
        if flagged:
            logger.info("deck sync: %d waiting proposal(s) need a look", len(flagged))
        out: dict[str, Any] = {"decks": len(listed), "reads": reads, "flagged": flagged, "updated": updated}
        return {**out, "skipped": skipped} if skipped else out
