from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import sqlite3
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_mod

from .conftest import AUTO, Stack, stack_with
from .test_backup_delete_later import _calm, _due_now, _stop, quick_waits  # noqa: F401
from .test_browse_collection import api, linked
from .test_db_lock_window import short_busy  # noqa: F401
from .test_decks_and_proxy import linked_user
from .test_kept_decks_4 import SUB, Clock, _add, _around, _decks, _propose, _remove_on_site

stack_options = stack_with(AUTO)


LOCK_SECONDS = 0.8


def _lock_on(stack: Stack, method: str, path: str, held: list[sqlite3.Connection]) -> list[float]:
    loop = asyncio.get_running_loop()
    freed: list[float] = []

    def free(conn: sqlite3.Connection, taken: float) -> None:
        conn.execute("ROLLBACK")
        freed.append(loop.time() - taken)

    def take(req: httpx.Request, _resp: httpx.Response) -> None:
        if req.method == method and path in req.url.path and not held:
            conn = sqlite3.connect(stack.h.settings.db_path, isolation_level=None)
            conn.execute("BEGIN IMMEDIATE")
            held.append(conn)
            loop.call_later(LOCK_SECONDS, free, conn, loop.time())

    _around(stack, take)
    return freed


async def test_a_change_archidekt_took_waits_for_a_locked_database_without_stalling_others(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    pid = await _propose(stack, token, [_add("Opt")])
    held: list[sqlite3.Connection] = []
    freed = _lock_on(stack, "PATCH", "modifyCards", held)
    out = await _decks(stack).apply(SUB, pid, via="browser")
    assert held, "the lock was never taken"
    held[0].close()
    assert freed and freed[0] < LOCK_SECONDS + 1.0, freed
    assert out["state"] == "applied", out
    assert stack.h.db.get_proposal(pid, SUB)["state"] == "applied"


@pytest.mark.usefixtures("quick_waits")
async def test_a_later_delete_waits_out_a_locked_database_without_blocking(
    stack: Stack,
    short_busy: Any,  # noqa: F811
) -> None:
    token = await linked_user(stack)
    _pid, result, seen = await _stop(stack.h, stack.ark, token)
    _calm(stack.h, stack.ark, seen)
    _due_now(stack.h)
    short_busy(stack.h.db)
    held: list[sqlite3.Connection] = []
    _lock_on(stack, "DELETE", "/decks/", held)
    done = await _decks(stack).delete_one_queued_backup()
    assert held, "the lock was never taken"
    held[0].close()
    assert done == {"deleted": result["snapshot_id"]}, done
    assert stack.h.db.queued_backup_deletes() == []


@pytest.mark.usefixtures("quick_waits")
async def test_a_queued_delete_needs_nothing_the_process_only_remembered(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_mod, "BACKUPS_REMEMBERED", 0)
    token = await linked_user(stack)
    _pid, result, seen = await _stop(stack.h, stack.ark, token)
    _calm(stack.h, stack.ark, seen)
    _due_now(stack.h)
    assert await _decks(stack).delete_one_queued_backup() == {"deleted": result["snapshot_id"]}
    assert stack.ark.deleted == [int(result["backup_deck_id"])]


@pytest.mark.usefixtures("quick_waits")
async def test_no_queued_delete_runs_while_writes_are_off(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    _pid, result, seen = await _stop(stack.h, stack.ark, token)
    _calm(stack.h, stack.ark, seen)
    _due_now(stack.h)
    svc = _decks(stack)
    with monkeypatch.context() as off:
        off.setattr(svc, "settings", dataclasses.replace(svc.settings, writes_enabled=False))
        assert await svc.delete_one_queued_backup() is None
        assert stack.ark.deleted == []
    assert await svc.delete_one_queued_backup() == {"deleted": result["snapshot_id"]}


@pytest.mark.usefixtures("quick_waits")
async def test_a_copy_that_took_long_to_write_still_counts_as_unchanged(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock()
    monkeypatch.setattr(decks_mod, "time", clock)
    slow = 30

    copies: list[int] = []

    def take_long(req: httpx.Request, resp: httpx.Response) -> None:
        if req.method == "POST" and req.url.path == "/api/decks/copy/":
            clock.ahead += slow
            copies.append(resp.json()["id"])
        elif req.method == "PATCH" and copies and req.url.path == f"/api/decks/{copies[0]}/update/":
            copy = stack.ark.decks[copies[0]]
            stamp = dt.datetime.fromisoformat(copy["createdAt"].replace("Z", "+00:00"))
            copy["updatedAt"] = (stamp + dt.timedelta(seconds=slow)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    _around(stack, take_long)
    token = await linked_user(stack)
    _pid, result, seen = await _stop(stack.h, stack.ark, token)
    _calm(stack.h, stack.ark, seen)
    _due_now(stack.h)
    assert await _decks(stack).delete_one_queued_backup() == {"deleted": result["snapshot_id"]}


async def test_a_one_click_save_reads_the_deck_again_after_making_a_backup_copy(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 60.0)

    def changed_meanwhile(req: httpx.Request, _resp: httpx.Response) -> None:
        if req.method == "POST" and req.url.path == "/api/decks/copy/":
            _remove_on_site(stack, "Acidic Slime")

    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        _around(stack, changed_meanwhile)
        stack.ark.calls.clear()
        body = {
            "changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}],
            "archidekt_backup": True,
        }
        r = await api(b, "POST", "/api/v1/decks/42/edit", body, csrf=csrf)
        assert ("POST", "/api/decks/copy/") in stack.ark.calls, stack.ark.calls
        assert not [p for m, p in stack.ark.calls if m == "PATCH" and "modifyCards" in p], r.text
        assert r.json().get("applied") is not True, r.text
    finally:
        await b.aclose()


async def test_a_template_added_with_undo_has_a_restore_point_of_its_own(stack: Stack) -> None:
    from .test_deck_categories_page import POST, _csrf, _give_categories
    from .test_deck_extras import _member, _templates

    _give_categories(stack.ark)
    _templates(stack.ark)
    b, _token = await _member(stack)
    try:
        _page, csrf = await _csrf(b)
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "create", "category": "Removal", "json": "1"},
            headers={"Accept": "application/json"},
        )
        assert r.status_code == 200 and r.json()["ok"] is True, r.text
        csrf = await b.csrf("/lists/templates")
        r = await b.http.post(
            "/lists/templates",
            data={"csrf": csrf, "action": "add_to_deck", "was_name": "Draw", "deck": "42"},
        )
        assert r.status_code == 303, r.text
        listed = (await b.http.get("/api/v1/proposals")).json()["proposals"]
        applied = [p["id"] for p in listed if p["state"] == "applied"]
        points = [_decks(stack).describe(SUB, pid)["snapshot_id"] for pid in applied]
        assert len(points) == 2 and None not in points and len(set(points)) == 2, points
    finally:
        await b.aclose()
