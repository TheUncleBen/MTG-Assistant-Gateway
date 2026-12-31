from __future__ import annotations

import asyncio
import copy
import json
from typing import Any

import pytest
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from mtg_gateway import saves
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decks import row_label, row_line

from .fake_archidekt import FakeArchidekt
from .test_decks_and_proxy import Stack, call, linked_user, structured
from .test_fixall_g4_plans import _twin
from .track_a_helpers import apply_any

AESI = "Aesi, Tyrant of Gyre Strait"
SUB = "user-1"
STAYS = "its card note stays as it is now, because the gateway can't write card notes."


def _row(ark: FakeArchidekt, name: str) -> dict[str, Any]:
    return next(
        c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name and c["quantity"]
    )


async def _snapshot(stack: Stack, token: str) -> str:
    change = {"action": "add", "card_name": "Opt", "quantity": 1}
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change]}))
    done = await apply_any(stack.h, token, p["proposal_id"])
    assert done["ok"], done
    return str(done["snapshot_id"])


@pytest.mark.parametrize(
    ("before", "after"), [("signed", "signed by the artist"), ("signed", ""), ("", "signed")]
)
async def test_a_restore_says_that_a_changed_card_note_does_not_come_back(
    stack: Stack, before: str, after: str
) -> None:
    token = await linked_user(stack)
    _row(stack.ark, "Harmonize")["notes"] = before
    snapshot = await _snapshot(stack, token)
    _row(stack.ark, "Harmonize")["notes"] = after
    undo = await stack.gw.decks.undo_preview(SUB, snapshot, applied=[], after_at=0)
    r = structured(await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": snapshot}))
    for rows in (undo["rows"], r["rows"]):
        said = [x["text"] for x in rows if x.get("kind") == "card_note"]
        assert len(said) == 1 and said[0].startswith("Harmonize: "), rows
        assert said[0].endswith(STAYS) or (not after and "comes back without its card note" in said[0]), said
    assert (await apply_any(stack.h, token, r["proposal_id"]))["ok"]
    assert (_row(stack.ark, "Harmonize").get("notes") or "") == after


async def test_a_restore_says_nothing_of_notes_that_are_the_same(stack: Stack) -> None:
    token = await linked_user(stack)
    _row(stack.ark, "Harmonize")["notes"] = "signed"
    snapshot = await _snapshot(stack, token)
    r = structured(await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": snapshot}))
    assert not [x for x in r["rows"] if x.get("kind") == "card_note"], r["rows"]


def _request(number: str, path: str = "/collection/api/add") -> Request:
    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    head = [(saves.HEADER.lower().encode(), number.encode())]
    scope = {"type": "http", "method": "POST", "path": path, "query_string": b"", "headers": head}
    return Request(scope, receive)


async def test_at_most_three_numbered_adds_of_a_member_run_at_once() -> None:
    answers, go, worked = saves.Answers(), asyncio.Event(), []

    async def work() -> Response:
        worked.append(1)
        await go.wait()
        return JSONResponse({"ok": True})

    running = [asyncio.ensure_future(answers.once(SUB, _request(f"a{n}"), work)) for n in range(3)]
    await asyncio.sleep(0.01)
    fourth = await asyncio.wait_for(answers.once(SUB, _request("a3"), work), 2)
    assert fourth.status_code == 429 and b'"busy"' in fourth.body and b"Try again" in fourth.body
    assert len(worked) == 3
    again = asyncio.ensure_future(answers.once(SUB, _request("a0"), work))
    other = asyncio.ensure_future(answers.once("user-2", _request("a3"), work))
    change = asyncio.ensure_future(answers.once(SUB, _request("c1", "/collection/api/change"), work))
    await asyncio.sleep(0.01)
    assert len(worked) == 5
    go.set()
    said = await asyncio.gather(*running, again, other, change)
    assert {r.status_code for r in said} == {200}
    assert (await answers.once(SUB, _request("a3"), work)).status_code == 200 and len(worked) == 6


def test_a_row_without_card_facts_takes_them_from_the_same_card_in_the_deck() -> None:
    body = FakeArchidekt().decks[42]
    full = next(c for c in body["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring")
    full["card"]["oracleCard"].update(types=["Artifact"], cmc=1, manaCost="{1}")
    bare = {**copy.deepcopy(full), "id": 9999, "categories": ["Maybeboard"]}
    bare["card"].update(id=9003, oracleCard={"name": "Sol Ring"}, edition={"editioncode": "plst"})
    other = {**copy.deepcopy(bare), "id": 9998, "customCard": None}
    other["card"]["oracleCard"] = {"name": "Unknown"}
    body["cards"] += [bare, other]
    rows = {c.relation_id: c for c in parse_deck(body).cards}
    assert (rows[9999].types, rows[9999].cmc, rows[9999].mana_cost) == (["Artifact"], 1, "{1}")
    assert rows[9999].set_code == "plst"
    assert rows[9998].cmc is None and rows[9998].types == []


def test_a_card_with_two_equal_faces_is_named_once() -> None:
    twice = f"{AESI} // {AESI}"
    row = {"kind": "add", "qty": 1, "name": twice}
    assert row_line(row) == f"Add 1 {AESI}" and row_label(row) == AESI
    assert row_line({"kind": "category", "name": twice, "before": "Ramp", "after": "Draw"}).startswith(
        f"{AESI}: "
    )
    two = "Delver of Secrets // Insectile Aberration"
    assert row_line({"kind": "add", "qty": 1, "name": two}) == f"Add 1 {two}"


async def test_a_waiting_change_whose_named_row_is_gone_needs_a_look(stack: Stack) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1)
    other = _twin(ark, "Sol Ring", categories=["Draw"], modifier="Foil", quantity=1)
    ark.bump(42)
    p = await decks.propose(SUB, "42", [{"action": "add", "card_name": "Sol Ring", "quantity": 2}])
    assert "in Ramp" in p["diff"], p["diff"]
    ark.decks[42]["cards"].remove(first)
    other["quantity"] = 2
    ark.bump(42)
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    assert decks.describe(SUB, p["proposal_id"])["status"] == "needs_look"


async def test_a_waiting_change_whose_named_row_is_still_there_stays_ready(stack: Stack) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    _row(ark, "Sol Ring").update(categories=["Ramp"], quantity=1)
    _twin(ark, "Sol Ring", categories=["Draw"], modifier="Foil", quantity=1)
    ark.bump(42)
    p = await decks.propose(SUB, "42", [{"action": "add", "card_name": "Sol Ring", "quantity": 2}])
    _row(ark, "Forest")["quantity"] += 1
    ark.bump(42)
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    assert decks.describe(SUB, p["proposal_id"])["status"] == "updated"


async def test_a_note_that_moved_to_another_printing_is_named_and_not_counted(stack: Stack) -> None:
    token = await linked_user(stack)
    ark = stack.ark
    here = _row(ark, "Harmonize")
    here["notes"] = "signed"
    there = _twin(ark, "Harmonize", notes="", categories=["Draw"])
    there["card"]["id"] = 9001999
    snapshot = await _snapshot(stack, token)
    here["notes"], there["notes"] = "", "signed"
    r = structured(await call(stack.h, token, "propose_restore_snapshot", {"snapshot_id": snapshot}))
    said = [x["text"] for x in r["rows"] if x.get("kind") == "card_note"]
    assert said == [f"Harmonize: {STAYS}"], r["rows"]
    assert "(1 change)" in r["diff"], r["diff"]


@pytest.mark.parametrize("second", ["quantity", "add"])
async def test_a_tag_put_on_a_row_does_not_hold_the_next_change_to_it(stack: Stack, second: str) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1)
    _twin(ark, "Sol Ring", categories=["Draw"], modifier="Foil", quantity=1)
    here = {"card_name": "Sol Ring", "relation_id": first["id"]}
    tag = {**here, "action": "set_label", "label": "Lend", "color": "#112233"}
    tagged = await decks.propose(SUB, "42", [tag], row_flags=True)
    change = {**here, "action": "set_quantity", "quantity": 3}
    if second == "add":
        change = {"action": "add", "card_name": "Sol Ring", "quantity": 2}
    p = await decks.propose(SUB, "42", [change], row_flags=True)
    await decks.apply(SUB, tagged["proposal_id"], via="browser", version=1)
    assert decks.describe(SUB, p["proposal_id"])["status"] == "updated"


async def test_a_restore_planned_before_the_update_is_not_held_for_its_count(stack: Stack) -> None:
    token = await linked_user(stack)
    ark, decks = stack.ark, stack.gw.decks
    _row(ark, "Harmonize")["notes"] = "signed"
    snapshot = await _snapshot(stack, token)
    _row(ark, "Harmonize")["notes"] = ""
    _row(ark, "Forest")["quantity"] += 2
    ark.decks[42]["updatedAt"] = "2026-11-01T00:00:00Z"
    p = await decks.propose_restore(SUB, snapshot)
    rows = decks.db.get_proposal(p["proposal_id"], SUB)["rows"]
    rows[0]["changes"] += 1
    with decks.db.tx() as c:
        c.execute("UPDATE proposals SET rows_json = ? WHERE id = ?", (json.dumps(rows), p["proposal_id"]))
    ark.decks[42]["updatedAt"] = "2026-11-03T00:00:00Z"
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    assert decks.describe(SUB, p["proposal_id"])["status"] == "updated"


@pytest.mark.parametrize("change", ["finish", "printing"])
@pytest.mark.parametrize("how", ["add", "quantity"])
async def test_a_named_row_that_is_another_card_now_needs_a_look(stack: Stack, change: str, how: str) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1)
    _twin(ark, "Sol Ring", categories=["Draw"], quantity=1)
    asked = {"action": "add", "card_name": "Sol Ring", "quantity": 2}
    if how == "quantity":
        asked = {**asked, "action": "set_quantity", "relation_id": first["id"], "quantity": 3}
    p = await decks.propose(SUB, "42", [asked], row_flags=True)
    if change == "finish":
        first["modifier"] = "Foil"
    else:
        first["card"].update(id=9001998, collectorNumber="77", edition={"editioncode": "plst"})
    ark.decks[42]["updatedAt"] = "2026-11-03T00:00:00Z"
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    now = decks.describe(SUB, p["proposal_id"])
    assert now["status"] == "needs_look"
    was, _sep, then = now["status_reason"].partition("Now it would be: ")
    assert "Normal" in was and ("Foil" if change == "finish" else "PLST 77") in then, now["status_reason"]
