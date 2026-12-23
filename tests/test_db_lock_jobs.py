from __future__ import annotations

import asyncio
import subprocess
import sys
import textwrap
import time

import httpx
import pytest

from mtg_gateway import sync as sync_mod

from .conftest import AUTO, Stack, StackOptions
from .test_db_lock_wait import _Ticker
from .test_deck_sync import _edit_elsewhere, _later, _propose, _sync
from .test_decks_and_proxy import call, linked_user, structured

SUB = "user-1"
HOLD = 3.0
TICKS_IN_HOLD = 200
GAP_IN_HOLD = 0.5

HOLD_WHEN_TOLD = textwrap.dedent(
    """
    import sqlite3, sys, time
    c = sqlite3.connect(sys.argv[1], isolation_level=None)
    sys.stdin.readline()
    c.execute("BEGIN IMMEDIATE")
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))  # fixed wait: holds the write lock for the time the test gives
    c.execute("COMMIT")
    """
)


class _Holder:
    def __init__(self, path: str, seconds: float) -> None:
        self.p = subprocess.Popen(
            [sys.executable, "-c", HOLD_WHEN_TOLD, path, str(seconds)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self.taken_at: float | None = None

    def take(self) -> None:
        assert self.p.stdin is not None and self.p.stdout is not None
        self.p.stdin.write("go\n")
        self.p.stdin.flush()
        assert self.p.stdout.readline().strip() == "held"
        self.taken_at = time.monotonic()

    def wait(self) -> None:
        if self.taken_at is None:
            assert self.p.stdin is not None
            self.p.stdin.close()
        self.p.wait(timeout=30)


class _TickCounter(_Ticker):
    def longest_in(self, start: float, end: float) -> float:
        stamps = [start, *(t for t in self.ticks if start < t < end), end]
        return max(b - a for a, b in zip(stamps, stamps[1:], strict=False))

    def __init__(self) -> None:
        super().__init__()
        self.ticks: list[float] = []

    async def _run(self) -> None:
        last = time.monotonic()
        while not self._stop:
            await asyncio.sleep(0.01)
            now = time.monotonic()
            self.longest = max(self.longest, now - last)
            self.ticks.append(now)
            last = now


@pytest.fixture
def stack_options(monkeypatch) -> StackOptions:
    monkeypatch.setattr(sync_mod, "IDLE_WAIT", 0.3)
    monkeypatch.setattr(sync_mod, "IDLE_POLL", 0.01)
    return AUTO


async def test_the_deck_sync_waits_off_the_loop_for_a_lock_taken_while_it_reads(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    pid = await _propose(h, token)
    sync = _sync(stack)
    _edit_elsewhere(ark)
    _later(stack)
    orig = ark.transport.handler
    holder = _Holder(str(h.settings.db_path), HOLD)

    def lock_while_reading(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path == "/api/decks/42/" and holder.taken_at is None:
            holder.take()
        return orig(req)

    ark.transport.handler = lock_while_reading
    try:
        with _TickCounter() as ticker:
            started = time.monotonic()
            out = await sync.check(SUB)
            ended = time.monotonic()
            await ticker.done()
    finally:
        holder.wait()
    assert holder.taken_at is not None, "the deck was never read"
    assert out.get("flagged") == [pid], out
    assert ended - holder.taken_at >= HOLD - 0.1, (started, holder.taken_at, ended)
    in_hold = [t for t in ticker.ticks if holder.taken_at <= t <= holder.taken_at + HOLD]
    assert len(in_hold) >= TICKS_IN_HOLD, f"the loop turned {len(in_hold)} times in the {HOLD:.0f} s hold"
    gap = ticker.longest_in(holder.taken_at, holder.taken_at + HOLD)
    assert gap < GAP_IN_HOLD, f"the loop stood still {gap:.2f} s in the hold"
    got = structured(await call(h, token, "get_proposal", {"proposal_id": pid}))
    assert got["status"] == "needs_look", got


async def test_a_job_in_a_worker_thread_waits_without_holding_up_the_loops_reads(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    holder = _Holder(str(h.settings.db_path), HOLD)
    read_at: list[float] = []
    try:
        with _TickCounter() as ticker:
            holder.take()
            purge = asyncio.ensure_future(asyncio.to_thread(h.db.purge_expired))
            while not purge.done():
                assert h.db.get_user(SUB) is not None
                read_at.append(time.monotonic())
                await asyncio.sleep(0.02)
            await purge
            await ticker.done()
    finally:
        holder.wait()
    assert holder.taken_at is not None
    end = holder.taken_at + HOLD
    assert read_at[-1] >= end - 0.2, (holder.taken_at, read_at[-1])
    in_hold = [t for t in ticker.ticks if holder.taken_at <= t <= end]
    assert len(in_hold) >= TICKS_IN_HOLD, f"the loop turned {len(in_hold)} times in the {HOLD:.0f} s hold"
    gap = ticker.longest_in(holder.taken_at, end)
    assert gap < GAP_IN_HOLD, f"the loop stood still {gap:.2f} s in the hold"
    reads = [t for t in read_at if holder.taken_at + 0.2 <= t <= end]
    assert len(reads) > 30, f"the loop read {len(reads)} times while the purge waited"
