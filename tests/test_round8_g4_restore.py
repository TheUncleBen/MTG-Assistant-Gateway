from __future__ import annotations

import asyncio
import copy
from collections import Counter
from typing import Any

import httpx
import pytest

from mtg_gateway.decks import DeckError, parse_deck, restore_rows

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_round8_g4_rows import OPT, apply, propose

stack_options = stack_with(COLLECTION)
OLD, NEW = 700000, 800000


def printing_of(known: Any, card_id: int) -> dict[str, Any]:
    if card_id < OLD:
        return known(card_id)
    return {
        "id": card_id,
        "collectorNumber": str(card_id % 100000),
        "edition": {"editioncode": "old" if card_id < NEW else "new"},
        "oracleCard": {"name": f"Card {card_id % 100000}", "types": ["Creature"], "colorIdentity": []},
    }


def fill(stack: Stack, count: int, base: int) -> None:
    ark = stack.ark
    first = copy.deepcopy(ark.decks[42]["cards"][0])
    rows = []
    for i in range(count):
        ark.next_rel_id += 1
        row = {**copy.deepcopy(first), "id": ark.next_rel_id, "categories": ["Ramp"], "quantity": 1}
        rows.append({**row, "card": {**first["card"], **ark.printing(base + i)}})
    ark.decks[42]["cards"] = rows


def held(stack: Stack) -> list[tuple[Any, ...]]:
    return sorted((c["card"]["id"], c["quantity"], *c["categories"]) for c in stack.ark.decks[42]["cards"])


async def reprinted(stack: Stack, count: int) -> tuple[str, str, list[Any]]:
    token = await linked_user(stack)
    known = stack.ark.printing
    stack.ark.printing = lambda card_id: printing_of(known, card_id)
    fill(stack, count, OLD)
    stack.ark.decks[42]["description"] = "As it was"
    stack.ark.decks[42]["categories"] = [
        {"id": 4700 + i, "name": n, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
        for i, n in enumerate(("Ramp", "Draw"))
    ]
    want = held(stack)
    made = await propose(stack, token, [OPT])
    snapshot = (await apply(stack, made["proposal_id"]))["result"]["snapshot_id"]
    fill(stack, count, NEW)
    stack.ark.decks[42]["description"] = "As it is"
    had = stack.ark.decks[42]["categories"]
    stack.ark.wanted_groups = groups(stack)
    stack.ark.decks[42]["categories"] = [
        {**c, "includedInPrice": False} if c["name"] == "Ramp" else c
        for c in copy.deepcopy(had)
        if c["name"] != "Draw"
    ] + [{"id": 4711, "name": "Later", "isPremier": False, "includedInDeck": True, "includedInPrice": True}]
    return token, snapshot, want


def of_deck(req: httpx.Request) -> bool:
    return req.method != "GET" and ("/decks/42/" in req.url.path or "ategor" in req.url.path)


def groups(stack: Stack) -> list[tuple[Any, ...]]:
    keys = ("name", "includedInDeck", "includedInPrice", "isPremier")
    return sorted(tuple(c.get(k) for k in keys) for c in stack.ark.decks[42]["categories"])


def stop_at(stack: Stack, step: int, landed: bool) -> tuple[Any, list[str]]:
    usual, seen = stack.ark.transport.handler, []

    def stopped(req: httpx.Request) -> httpx.Response:
        if of_deck(req):
            seen.append(req.url.path)
            if len(seen) > step:
                if landed and len(seen) == step + 1:
                    usual(req)
                raise httpx.ReadTimeout("no answer", request=req)
        return usual(req)

    stack.ark.transport.handler = stopped
    return usual, seen


@pytest.mark.parametrize("count", [76, 100, 150])
async def test_a_version_with_many_changed_printings_comes_back(stack: Stack, count: int) -> None:
    token, snapshot, want = await reprinted(stack, count)
    usual, most, least = stack.ark.transport.handler, [0], [count]

    def watched(req: httpx.Request) -> httpx.Response:
        out = usual(req)
        if "/42/modifyCards" in req.url.path:
            names = Counter(c["card"]["oracleCard"]["name"] for c in stack.ark.decks[42]["cards"])
            most[0] = max(most[0], sum(n > 1 for n in names.values()))
            least[0] = min(least[0], len(names))
        return out

    stack.ark.transport.handler = watched
    made = structured(await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": snapshot}))
    assert made["ok"], made
    done = await apply(stack, made["proposal_id"])
    assert done["state"] == "applied" and done["result"]["sent_entries"] == 2 * count
    assert held(stack) == want
    assert most[0] == 1 and least[0] == count


async def test_more_than_150_changed_printings_are_refused_with_a_way_on(stack: Stack) -> None:
    _token, snapshot, _want = await reprinted(stack, 151)
    with pytest.raises(DeckError, match="302 deck rows, more than the 300"):
        await stack.gw.decks.propose_restore(stack.h.idp.user["sub"], snapshot)


async def go_on(stack: Stack, failed: str, want: list[Any], browser: bool) -> None:
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    row = decks.describe(sub, failed)
    assert row["state"] == "failed" and row["rest_offered"] is True, row
    if browser:
        b = Browser(stack.h)
        await b.login()
        page = (await b.http.get(f"/proposals/{failed}")).text
        assert "Propose the rest" in page
    rest = await decks.propose_rest(sub, failed)
    again = await decks.propose_rest(sub, failed)
    assert again["proposal_id"] == rest["proposal_id"]
    done = await apply(stack, rest["proposal_id"])
    assert done["state"] == "applied" and done["result"]["verified"]
    assert held(stack) == want
    assert "As it was" in stack.ark.decks[42]["description"]
    assert groups(stack) == stack.ark.wanted_groups


@pytest.mark.parametrize("landed", [False, True])
async def test_after_a_stop_at_any_step_the_rest_is_offered_and_right(stack: Stack, landed: bool) -> None:
    _token, snapshot, want = await reprinted(stack, 2)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    start = copy.deepcopy(stack.ark.decks[42])
    made = await decks.propose_restore(sub, snapshot)
    _usual, seen = stop_at(stack, 99, False)
    await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = _usual
    steps = len(seen)
    assert steps == 8, seen
    assert held(stack) == want
    for step in range(steps):
        stack.ark.decks[42] = copy.deepcopy(start)
        made = await decks.propose_restore(sub, snapshot)
        usual, _seen = stop_at(stack, step, landed)
        with pytest.raises(DeckError):
            await apply(stack, made["proposal_id"])
        stack.ark.transport.handler = usual
        if decks.describe(sub, made["proposal_id"])["state"] == "pending":
            assert step == 0
            continue
        if landed and step == steps - 1:
            with pytest.raises(DeckError, match="nothing left to propose"):
                await decks.propose_rest(sub, made["proposal_id"])
            assert not decks.describe(sub, made["proposal_id"]).get("rest_offered")
            continue
        await go_on(stack, made["proposal_id"], want, False)


@pytest.mark.parametrize("landed", [False, True])
@pytest.mark.parametrize("step", [1, 2, 3, 99, 200, 201])
async def test_a_large_restore_goes_on_after_a_stop(stack: Stack, step: int, landed: bool) -> None:
    _token, snapshot, want = await reprinted(stack, 100)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, seen = stop_at(stack, step, landed)
    with pytest.raises(DeckError) as told:
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    sent = sum("modifyCards" in path for path in seen[:step])
    if sent:
        assert f"{sent} of 200" in str(told.value)
    await go_on(stack, made["proposal_id"], want, True)


async def test_undo_and_redo_of_a_large_restore(stack: Stack) -> None:
    _token, snapshot, want = await reprinted(stack, 100)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    was = held(stack)
    done = await decks.undo(sub, snapshot)
    assert held(stack) == want
    for expected in (was, want, was):
        done = await decks.undo(sub, done["result"]["snapshot_id"], applied=[done["proposal_id"]])
        assert done["state"] == "applied" and held(stack) == expected


async def test_a_closed_page_does_not_stop_a_large_restore(stack: Stack) -> None:
    _token, snapshot, want = await reprinted(stack, 100)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, sent, half, go = stack.ark.transport.handler, [0], asyncio.Event(), asyncio.Event()

    async def slow(req: httpx.Request) -> httpx.Response:
        if "/42/modifyCards" in req.url.path:
            sent[0] += 1
            if sent[0] == 101:
                half.set()
                await go.wait()
        return usual(req)

    stack.ark.transport.handler = slow
    b = Browser(stack.h)
    await b.login()
    page = asyncio.create_task(decks.apply(sub, made["proposal_id"], via="browser"))
    await half.wait()
    page.cancel()
    await asyncio.gather(page, return_exceptions=True)
    shown = (await b.http.get(f"/proposals/{made['proposal_id']}")).text
    assert "sent 100 of 200 changes" in shown
    go.set()
    await asyncio.gather(*decks._running.values())
    assert decks.describe(sub, made["proposal_id"])["state"] == "applied"
    assert held(stack) == want


@pytest.mark.parametrize(("sent", "found"), [(1, "none"), (102, "part"), (201, "part"), (999, "all")])
async def test_a_restart_during_a_large_restore_is_read_back(stack: Stack, sent: int, found: str) -> None:
    _token, snapshot, want = await reprinted(stack, 100)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    pid = made["proposal_id"]
    usual, seen, ended = stack.ark.transport.handler, [0], [False]

    async def cut(req: httpx.Request) -> httpx.Response:
        if of_deck(req):
            seen[0] += 1
            if seen[0] == sent:
                decks._running[pid].cancel()
                await asyncio.sleep(0)
            ended[0] = req.url.path.endswith("/42/update/")
        elif ended[0] and sent == 999:
            decks._running[pid].cancel()
            await asyncio.sleep(0)
        return usual(req)

    stack.ark.transport.handler = cut
    await asyncio.gather(decks.apply(sub, pid, via="browser"), return_exceptions=True)
    stack.ark.transport.handler = usual
    assert decks.describe(sub, pid)["state"] == "failed"
    await decks.read_back_interrupted()
    row = decks.describe(sub, pid)
    if found == "all":
        assert row["state"] == "applied" and held(stack) == want
        return
    assert row["result"]["read_back"] == found
    if found == "part":
        await go_on(stack, pid, want, True)
    else:
        assert not row.get("rest_offered")


def test_a_land_in_two_printings_is_added_before_any_is_taken_off(stack: Stack) -> None:
    body = copy.deepcopy(stack.ark.decks[42])
    forest = next(c for c in body["cards"] if c["card"]["oracleCard"]["name"] == "Forest")
    other = copy.deepcopy(forest)
    other["id"], other["card"]["id"] = 91001, 91001
    body["cards"] = [forest, other]
    now = copy.deepcopy(body)
    for n, c in enumerate(now["cards"]):
        c["id"] = c["card"]["id"] = 92000 + n
    payload, _lines = restore_rows(parse_deck(body), parse_deck(now))
    assert [e["action"] for e in payload] == ["add", "add", "remove", "remove"]


async def stopped(stack: Stack, step: int, snapshot: str) -> str:
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, _seen = stop_at(stack, step, False)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    return made["proposal_id"]


async def test_the_version_stays_while_its_rest_is_open(stack: Stack) -> None:
    _token, snapshot, want = await reprinted(stack, 3)
    db, sub = stack.gw.db, stack.h.idp.user["sub"]
    pid = await stopped(stack, 4, snapshot)
    with db.tx() as c:
        c.execute("DELETE FROM job_runs")
        db._prune_snapshots(c, 1)
    assert db.has_snapshot(snapshot, sub)
    await go_on(stack, pid, want, False)


async def test_no_rest_is_offered_once_the_version_is_deleted(stack: Stack) -> None:
    _token, snapshot, _want = await reprinted(stack, 3)
    db, sub = stack.gw.db, stack.h.idp.user["sub"]
    pid = await stopped(stack, 4, snapshot)
    with db.tx() as c:
        c.execute("DELETE FROM snapshots WHERE id = ?", (snapshot,))
    assert not stack.gw.decks.describe(sub, pid).get("rest_offered")


@pytest.mark.parametrize(("step", "offered"), [(0, False), (2, True), (9, True)])
async def test_a_refused_restore_says_what_was_saved(stack: Stack, step: int, offered: bool) -> None:
    _token, snapshot, _want = await reprinted(stack, 3)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, seen = stack.ark.transport.handler, [0]

    def refused(req: httpx.Request) -> httpx.Response:
        seen[0] += of_deck(req)
        if of_deck(req) and seen[0] == step + 1:
            return httpx.Response(400, json={"detail": "no"})
        return usual(req)

    stack.ark.transport.handler = refused
    with pytest.raises(DeckError) as told:
        await apply(stack, made["proposal_id"])
    assert bool(decks.describe(sub, made["proposal_id"]).get("rest_offered")) is offered
    assert ("Categories saved before it stopped: “Ramp”, “Draw”" in str(told.value)) is offered


@pytest.mark.parametrize("cut_off", [False, True])
async def test_a_version_is_not_kept_for_a_rest_that_is_not_offered(stack: Stack, cut_off: bool) -> None:
    _token, snapshot, _want = await reprinted(stack, 3)
    db, sub, decks = stack.gw.db, stack.h.idp.user["sub"], stack.gw.decks
    pid = await stopped(stack, 4, snapshot)
    db.edit_proposal_result(pid, sub, lambda r: {**r, "sent_entries": 0, "categories_saved": []})
    db.edit_proposal_result(pid, sub, lambda r: {k: v for k, v in r.items() if k != "answer_lost"})
    if cut_off:
        db.edit_proposal_result(pid, sub, lambda r: {**r, "error": "interrupted", "read_back": "none"})
    assert not decks.describe(sub, pid).get("rest_offered")
    with db.tx() as c:
        c.execute("DELETE FROM job_runs")
        db._prune_snapshots(c, 1)
    assert not db.has_snapshot(snapshot, sub)
