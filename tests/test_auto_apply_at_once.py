from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from mtg_gateway.decks import BROWSER_CLIENT, REVIEW_PAGE, current_client

from .conftest import COLLECTION, Stack, stack_with
from .test_approval_modes import _set_mode
from .test_deck_custom_cards import _custom
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(COLLECTION)
BINDER = "propose_collection_changes"
NAMES = ["Arcane Signet", "Rampant Growth", "Sol Ring", "Forest", "Island", "Opt"]


def _binder(n: int) -> tuple[str, dict[str, Any]]:
    return BINDER, {"add": NAMES[2 * n : 2 * n + 2]}


def _lists(n: int) -> tuple[str, dict[str, Any]]:
    changes = [{"op": "create", "name": f"Ramp {n}{x}"} for x in "ab"]
    return "propose_list_change", {"which_list": "templates", "changes": changes}


def _customs(n: int) -> tuple[str, dict[str, Any]]:
    changes = [{"action": "add", "custom_card_id": 60 + 2 * n + x} for x in range(2)]
    return "propose_custom_card_changes", {"deck_id": "42", "changes": changes}


def _clone(n: int) -> tuple[str, dict[str, Any]]:
    return "propose_clone_deck", {"deck_id": "42", "name": f"Copy {n}"}


async def _ready(stack: Stack, limit: int) -> str:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    stack.gw.decks.live.set("auto_big_edit_rows", limit, by="test")
    return token


async def _made(stack: Stack, token: str, tool: str, args: dict[str, Any]) -> str:
    p = structured(await call(stack.h, token, tool, args))
    assert p.get("ok") and p["assistant_may_apply"] is True, p
    return p["proposal_id"]


async def _apply(stack: Stack, token: str, pid: str) -> dict[str, Any]:
    return structured(await call(stack.h, token, "apply_proposal", {"proposal_id": pid}))


def _states(stack: Stack, pids: list[str]) -> list[str]:
    return sorted(stack.h.db.get_proposal(pid, "user-1")["state"] for pid in pids)


@pytest.mark.parametrize(
    ("make", "limit", "rows"),
    [(_binder, 2, 2), (_lists, 2, 2), (_customs, 2, 2), (_clone, 1, 1)],
    ids=["binder", "lists", "custom-cards", "copies"],
)
async def test_applies_sent_at_once_stay_inside_the_24_hour_limit(
    stack: Stack, make: Any, limit: int, rows: int
) -> None:
    stack.ark.account.customs["alice"] = [_custom(60 + n, f"Mentor {n}") for n in range(6)]
    token = await _ready(stack, limit)
    pids = [await _made(stack, token, *make(n)) for n in range(3)]
    orig, release = stack.ark.transport.handler, asyncio.Event()

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.method != "GET":
            await release.wait()
        return orig(req)

    stack.ark.transport.handler = handler
    running = [asyncio.create_task(_apply(stack, token, pid)) for pid in pids]
    async with asyncio.timeout(20):
        while not all(
            t.done() or _states(stack, [p]) == ["applying"] for t, p in zip(running, pids, strict=True)
        ):
            await asyncio.sleep(0.01)
    release.set()
    outs = await asyncio.gather(*running)
    assert _states(stack, pids) == ["applied", "pending", "pending"], outs
    refused = [o for o in outs if o.get("error") == "browser_required"]
    assert len(refused) == 2 and all("24 hours" in str(o) for o in refused), outs
    target = stack.h.db.get_proposal(pids[0], "user-1")["deck_id"]
    assert stack.h.db.assistant_applied_rows("user-1", target, 0) == rows
    assert stack.gw.decks._assistant_rows == {}


async def test_a_failed_apply_gives_its_rows_back(stack: Stack) -> None:
    token = await _ready(stack, 2)
    first, second = [await _made(stack, token, *_binder(n)) for n in range(2)]
    orig = stack.ark.transport.handler
    reached, release = asyncio.Event(), asyncio.Event()

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path == "/api/collection/v2/" and not reached.is_set():
            reached.set()
            await release.wait()
            return httpx.Response(400, json={"detail": "No."})
        return orig(req)

    stack.ark.transport.handler = handler
    running = asyncio.create_task(_apply(stack, token, first))
    await asyncio.wait_for(reached.wait(), 10)
    waits = await _apply(stack, token, second)
    assert waits.get("error") == "browser_required", waits
    release.set()
    failed = await running
    assert failed["ok"] is False and _states(stack, [first]) == ["failed"], failed
    done = await _apply(stack, token, second)
    assert done.get("state") == "applied", done


async def test_the_members_own_press_takes_nothing_from_the_assistants_limit(stack: Stack) -> None:
    token = await _ready(stack, 2)
    first, second = [await _made(stack, token, *_binder(n)) for n in range(2)]
    current_client.set(BROWSER_CLIENT)
    pressed, applied = await asyncio.gather(
        stack.gw.decks.apply("user-1", first, via=REVIEW_PAGE), _apply(stack, token, second)
    )
    assert pressed["state"] == "applied" and applied.get("state") == "applied", (pressed, applied)
