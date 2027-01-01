from __future__ import annotations

import copy
from typing import Any

import httpx
import pytest

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(COLLECTION)
TO = {"action": "set_printing", "name": "Sol Ring", "set_code": "sld", "collector_number": "1075"}
FOIL = {**TO, "action": "add", "finish": "foil"}
TAG = {"action": "set_label", "name": "Forest", "label": "Buy", "color": "#ff0000"}
PLAIN = {"action": "add", "name": "Sol Ring", "quantity": 2}
OPT = {"action": "add", "name": "Opt"}


def own_rows(stack: Stack) -> list[dict[str, Any]]:
    return [c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring"]


def second_row(stack: Stack, **over: Any) -> list[int]:
    first = own_rows(stack)[0]
    own = {"id": 90002, "categories": ["Draw"], "label": "Mine,#0000ff", **over}
    stack.ark.decks[42]["cards"].append({**copy.deepcopy(first), **own})
    return [first["id"], 90002]


def held(stack: Stack) -> list[Any]:
    return sorted(
        (c["quantity"], c["card"]["edition"]["editioncode"], c.get("label") or "") for c in own_rows(stack)
    )


def stop_after(stack: Stack, sent: int) -> Any:
    usual, seen = stack.ark.transport.handler, [0]

    def stopped(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/modifyCards" in req.url.path:
            seen[0] += 1
            if seen[0] > sent:
                return httpx.Response(503, json={"detail": "busy"})
        return usual(req)

    stack.ark.transport.handler = stopped
    return usual


async def propose(stack: Stack, token: str, changes: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    args = {"deck_id": "42", "changes": changes, **more}
    return structured(await call(stack.h, token, "propose_deck_changes", args))


async def apply(stack: Stack, proposal_id: str) -> dict[str, Any]:
    return await stack.gw.decks.apply(stack.h.idp.user["sub"], proposal_id, via="browser")


async def test_two_rows_with_one_new_printing_are_counted_together(stack: Stack) -> None:
    token = await linked_user(stack)
    ids = second_row(stack)
    made = await propose(stack, token, [{**TO, "relation_id": rid} for rid in ids])
    done = await apply(stack, made["proposal_id"])
    assert done["state"] == "applied" and done["result"]["verified"]
    assert sum(c["quantity"] for c in own_rows(stack)) == 2


@pytest.mark.parametrize("sent", [1, 2, 3])
@pytest.mark.parametrize("turned", [False, True])
async def test_the_rest_of_two_reprinted_rows_keeps_both(stack: Stack, sent: int, turned: bool) -> None:
    token = await linked_user(stack)
    ids = second_row(stack)
    want = sorted((1, "sld", c.get("label") or "") for c in own_rows(stack))
    made = await propose(stack, token, [{**TO, "relation_id": rid} for rid in (ids[::-1] if turned else ids)])
    usual = stop_after(stack, sent)
    with pytest.raises(Exception, match="stopped|busy|unavailable|Archidekt"):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    assert (await apply(stack, rest["proposal_id"]))["state"] == "applied"
    assert held(stack) == want


@pytest.mark.parametrize("how", ["amend", "join", "combine"])
@pytest.mark.parametrize("first", [[TAG, FOIL, PLAIN], [FOIL, PLAIN, TAG]], ids=["tag first", "tag last"])
async def test_the_rest_keeps_its_rows_when_more_is_asked(stack: Stack, how: str, first: list[Any]) -> None:
    token = await linked_user(stack)
    deck = stack.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c["card"]["oracleCard"]["name"] != "Sol Ring"]
    made = await propose(stack, token, first)
    usual = stop_after(stack, 1)
    with pytest.raises(Exception, match="stopped|busy|unavailable|Archidekt"):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual

    async def tool(name: str, **args: Any) -> dict[str, Any]:
        return structured(await call(stack.h, token, name, args))

    rest = await tool("propose_rest", proposal_id=made["proposal_id"])
    if how == "amend":
        now = await tool("proposal_status", proposal_id=rest["proposal_id"])
        asked = {"version": now["version"], "changes": [*now["changes"], OPT]}
        rest = await tool("amend_proposal", proposal_id=rest["proposal_id"], **asked)
    elif how == "join":
        rest = await propose(stack, token, [OPT])
    else:
        other = await propose(stack, token, [OPT], separate=True)
        both = [rest["proposal_id"], other["proposal_id"]]
        rest = await tool("combine_proposals", proposal_ids=both)
    assert (await apply(stack, rest["proposal_id"]))["state"] == "applied"
    assert sorted((c["quantity"], c["modifier"]) for c in own_rows(stack)) == [(1, "Foil"), (2, "Normal")]


OTHER = {
    "color only": ({"label": ",#ff0000"}, "color tag without a name (#ff0000)"),
    "tag color": ({"label": "Buy,#00ff00"}, "color tag Buy (#00ff00)"),
    "second category": ({"categories": ["Ramp", "Draw"]}, "in Ramp, Draw"),
    "category": ({"categories": ["Draw"]}, "in Draw"),
}


@pytest.mark.parametrize("case", list(OTHER))
async def test_a_plan_says_which_of_two_like_rows_loses_the_copy(stack: Stack, case: str) -> None:
    token = await linked_user(stack)
    first = own_rows(stack)[0]
    first.update(categories=["Ramp"], label="Buy,#ff0000" if case == "tag color" else ",#656565")
    own, words = OTHER[case]
    second_row(stack, **{"label": first["label"], "categories": ["Ramp"], **own})
    made = await propose(stack, token, [{"action": "remove", "name": "Sol Ring", "quantity": 1}])
    await apply(stack, made["proposal_id"])
    went = 90002 not in [c["id"] for c in own_rows(stack)]
    assert "1 from the row " in made["diff"]
    assert (words in made["diff"]) is went
