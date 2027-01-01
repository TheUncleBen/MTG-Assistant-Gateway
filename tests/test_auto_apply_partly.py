from __future__ import annotations

import sqlite3
import time
from typing import Any

import httpx
import pytest

from mtg_gateway.decks import BROWSER_CLIENT, REVIEW_PAGE, DeckError, current_client, rows_written

from .conftest import COLLECTION, Stack, stack_with
from .test_auto_apply_at_once import _apply, _binder, _clone, _customs, _lists, _made, _ready, _states
from .test_deck_custom_cards import _custom
from .test_decks_and_proxy import call, structured

stack_options = stack_with(COLLECTION)


def _edit(n: int) -> tuple[str, dict[str, Any]]:
    names = ["Arcane Signet", "Forest"] if n else ["Rampant Growth", "Opt"]
    changes = [{"action": "add", "card_name": name, "quantity": 1} for name in names]
    return "propose_deck_changes", {"deck_id": "42", "changes": changes}


def _stop_at(stack: Stack, nth: int, answer: httpx.Response | Exception) -> list[str]:
    orig, seen = stack.ark.transport.handler, []

    async def handler(req: httpx.Request) -> httpx.Response:
        backup = req.url.path == "/api/decks/folders/" or b"backup" in req.content.lower()
        if req.method != "GET" and "/rest-auth/" not in req.url.path and not backup:
            seen.append(req.url.path)
            if len(seen) >= nth:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        return orig(req)

    stack.ark.transport.handler = handler
    return seen


def _counted(stack: Stack, pid: str) -> int:
    target = stack.h.db.get_proposal(pid, "user-1")["deck_id"]
    return stack.h.db.assistant_applied_rows("user-1", target, 0)


@pytest.mark.parametrize(
    ("make", "limit", "nth"),
    [(_binder, 2, 2), (_lists, 2, 2), (_customs, 2, 2), (_edit, 2, 2), (_clone, 1, 1)],
    ids=["binder", "lists", "custom-cards", "deck", "copies"],
)
async def test_what_a_stopped_apply_wrote_counts_toward_the_24_hour_limit(
    stack: Stack, make: Any, limit: int, nth: int
) -> None:
    stack.ark.account.customs["alice"] = [_custom(60 + n, f"Mentor {n}") for n in range(6)]
    token = await _ready(stack, limit)
    pid = await _made(stack, token, *make(0))
    free = stack.ark.transport.handler
    refusal = httpx.Response(400, json={"detail": "No."})
    seen = _stop_at(stack, nth, refusal if nth > 1 else httpx.ReadTimeout("gone"))
    stopped = await _apply(stack, token, pid)
    assert len(seen) >= nth and _states(stack, [pid]) == ["failed"], (seen, stopped)
    assert _counted(stack, pid) == 1
    assert "assistant_rows" not in str(stack.gw.decks.describe("user-1", pid)), stopped
    stack.ark.transport.handler = free
    tool, args = make(1)
    other = structured(await call(stack.h, token, tool, args))["proposal_id"]
    refused = await _apply(stack, token, other)
    assert refused.get("error") == "browser_required" and "24 hours" in str(refused), refused
    assert _states(stack, [other]) == ["pending"]


@pytest.mark.parametrize("nth", [1, 2])
async def test_a_write_whose_answer_got_lost_counts(stack: Stack, nth: int) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    _stop_at(stack, nth, httpx.ReadTimeout("gone"))
    await _apply(stack, token, pid)
    assert _states(stack, [pid]) == ["failed"] and _counted(stack, pid) == nth


async def test_an_apply_that_wrote_nothing_counts_nothing(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    _stop_at(stack, 1, httpx.Response(400, json={"detail": "No."}))
    await _apply(stack, token, pid)
    assert _states(stack, [pid]) == ["failed"] and _counted(stack, pid) == 0


@pytest.mark.parametrize(("read_back", "rows"), [(None, 2), ("part", 2), ("none", 0)])
async def test_an_apply_cut_off_by_a_restart_counts_unless_the_deck_shows_none_of_it(
    stack: Stack, read_back: str | None, rows: int
) -> None:
    db = stack.h.db
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_edit(0))
    kept: dict[str, Any] = {}
    orig = db.note_apply_progress

    def noted(proposal_id: str, progress: dict[str, Any]) -> None:
        orig(proposal_id, progress)
        kept.update(db.get_proposal(proposal_id, "user-1")["result"])

    db.note_apply_progress = noted
    await _apply(stack, token, pid)
    assert _counted(stack, pid) == 2
    with db.tx() as c:
        c.execute("DELETE FROM audit_log WHERE event = 'proposal_applied'")
    db.finish_proposal(pid, state="applying", result=kept)
    assert db.fail_interrupted_applies() == 1
    if read_back:
        db.edit_proposal_result(pid, "user-1", lambda r: {**r, "read_back": read_back})
    assert _counted(stack, pid) == rows


async def test_a_change_found_on_the_deck_after_a_restart_counts_once(stack: Stack) -> None:
    db = stack.h.db
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_edit(0))
    kept: dict[str, Any] = {}
    orig = db.note_apply_progress

    def noted(proposal_id: str, progress: dict[str, Any]) -> None:
        orig(proposal_id, progress)
        kept.update(db.get_proposal(proposal_id, "user-1")["result"])

    db.note_apply_progress = noted
    await _apply(stack, token, pid)
    with db.tx() as c:
        c.execute("DELETE FROM audit_log WHERE event = 'proposal_applied'")
    db.finish_proposal(pid, state="applying", result=kept)
    db.fail_interrupted_applies()
    assert await stack.gw.decks.read_back_interrupted() == 1
    assert _states(stack, [pid]) == ["applied"] and _counted(stack, pid) == 2


async def test_the_members_own_stopped_apply_counts_nothing(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    _stop_at(stack, 2, httpx.Response(400, json={"detail": "No."}))
    current_client.set(BROWSER_CLIENT)
    with pytest.raises(DeckError):
        await stack.gw.decks.apply("user-1", pid, via=REVIEW_PAGE)
    assert _states(stack, [pid]) == ["failed"] and _counted(stack, pid) == 0


async def test_newer_closed_proposals_do_not_push_the_written_rows_out_of_the_count(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    free = stack.ark.transport.handler
    _stop_at(stack, 2, httpx.Response(400, json={"detail": "No."}))
    await _apply(stack, token, pid)
    stack.ark.transport.handler = free
    row = stack.h.db.get_proposal(pid, "user-1")
    keys = ("owner_sub", "deck_id", "deck_name", "baseline_fingerprint", "changes", "diff_text", "expires_at")

    def newer(name: str) -> None:
        stack.h.db.save_proposal({"id": name, **{k: row[k] for k in keys}}, max_closed=3)
        stack.h.db.finish_proposal(name, state="rejected")

    for n in range(6):
        newer(f"later-{n}")
    assert stack.h.db.get_proposal("later-1", "user-1") is None
    assert _counted(stack, pid) == 1
    with stack.h.db.tx() as c:
        c.execute("UPDATE proposals SET created_at = 1 WHERE id IN (?, 'later-5')", (pid,))
        c.execute("UPDATE proposals SET result_json = 'no json' WHERE id = 'later-5'")
    stack.h.db.purge_expired()
    assert stack.h.db.get_proposal("later-5", "user-1") is None and _counted(stack, pid) == 1
    with stack.h.db.tx() as c:
        c.execute("UPDATE proposals SET state = 'failed', result_json = 'no json' WHERE id = 'later-4'")
    assert _counted(stack, pid) == 1
    old = {"assistant_rows": {"rows": 1, "at": int(time.time()) - 86401}}
    stack.h.db.edit_proposal_result(pid, "user-1", lambda r: {**r, **old})
    since = int(time.time()) - 86400
    assert stack.h.db.assistant_applied_rows("user-1", row["deck_id"], since) == 0
    newer("last")
    assert stack.h.db.get_proposal(pid, "user-1") is None


async def test_an_app_that_applies_through_the_api_is_counted_too(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    _stop_at(stack, 2, httpx.Response(400, json={"detail": "No."}))
    await stack.h.http.post(
        f"/api/v1/proposals/{pid}/apply", headers={"Authorization": f"Bearer {token}"}, json={}
    )
    assert _states(stack, [pid]) == ["failed"] and _counted(stack, pid) == 1


async def test_a_fault_inside_the_gateway_after_a_write_counts_every_row(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    apply_changes = stack.gw.decks.collection_apply

    async def broken(*args: Any) -> dict[str, Any]:
        await apply_changes(*args)
        raise RuntimeError("fault")

    stack.gw.decks.collection_apply = broken
    await _apply(stack, token, pid)
    assert _states(stack, [pid]) == ["failed"] and _counted(stack, pid) == 2


async def test_rows_stay_counted_while_the_end_of_an_apply_is_not_saved(stack: Stack) -> None:
    token = await _ready(stack, 2)
    first, second = [await _made(stack, token, *_binder(n)) for n in range(2)]
    decks, save = stack.gw.decks, stack.gw.decks._record_when_free

    async def locked(*args: Any, **kw: Any) -> None:
        raise sqlite3.OperationalError("database is locked")

    decks._record_when_free = locked
    free = stack.ark.transport.handler
    _stop_at(stack, 2, httpx.Response(400, json={"detail": "No."}))
    await _apply(stack, token, first)
    stack.ark.transport.handler, decks._record_when_free = free, save
    assert _states(stack, [first]) == ["applying"]
    assert decks._over_the_window("user-2", {"rows": [{}], "deck_id": "42"}, "auto") is None
    waits = await _apply(stack, token, second)
    assert waits.get("error") == "browser_required", waits
    stack.h.db.finish_proposal(first, state="failed", result={"error": "invalid"})
    done = await _apply(stack, token, second)
    assert done.get("state") == "applied" and decks._assistant_rows == {}, done


@pytest.mark.parametrize(
    ("kind", "progress", "landed", "error", "rows"),
    [
        ("edit", {"writes_started": True}, 0, "interrupted", 0),
        ("edit", {"sent_entries": 1, "of_entries": 3}, 1, "interrupted", 3),
        ("edit", {"sent_entries": 1, "of_entries": 3}, 1, "internal", 3),
        ("edit", {"sent_entries": 1, "of_entries": 3}, 1, "verify_mismatch", 3),
        ("edit", {"sent_entries": 1, "of_entries": 3}, 1, "rate_limited", 1),
        ("edit", {"sent_entries": 1, "of_entries": 4}, 1, "rate_limited", 3),
        ("edit", {"sent_entries": 1, "of_entries": 3, "answer_lost": True}, 1, "unavailable", 3),
        ("edit", {"sent_entries": 0, "read_back_unchanged": True}, 1, "unavailable", 0),
        ("collection", {"sent_entries": 1, "of_entries": 3, "answer_lost": True}, 1, "unavailable", 2),
        ("lists", {"done": 1}, 2, "rejected", 2),
        ("categories", {"categories_saved": ["Ramp"]}, 1, "rate_limited", 3),
    ],
)
def test_how_many_rows_a_stopped_apply_counts(
    kind: str, progress: dict[str, Any], landed: int, error: str, rows: int
) -> None:
    row = {"kind": kind, "rows": [{"kind": "add"}] * 3, "changes": {"ops": [{}] * 3}}
    assert rows_written(row, progress, landed, error) == rows


async def test_a_lookup_that_fails_at_the_end_of_an_apply_changes_no_answer(stack: Stack) -> None:
    token = await _ready(stack, 2)
    pid = await _made(stack, token, *_binder(0))
    db, decks = stack.h.db, stack.gw.decks
    read = db.get_proposal

    def failing(*args: Any) -> Any:
        if read(*args)["state"] == "applied" and decks._assistant_unsaved:
            raise sqlite3.OperationalError("disk I/O error")
        return read(*args)

    db.get_proposal = failing
    done = await _apply(stack, token, pid)
    assert done.get("state") == "applied" and pid in decks._assistant_rows, done
    db.get_proposal = read
    decks._over_the_window("user-1", {"rows": [{}], "deck_id": "42"}, "auto")
    decks._forget_assistant_rows(pid)
    assert decks._assistant_rows == {} and decks._assistant_unsaved == set()
