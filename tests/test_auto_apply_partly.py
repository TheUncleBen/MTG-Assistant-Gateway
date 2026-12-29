from __future__ import annotations

from typing import Any

import httpx
import pytest

from mtg_gateway.decks import BROWSER_CLIENT, REVIEW_PAGE, DeckError, current_client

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
