from __future__ import annotations

import asyncio
import copy
from collections import Counter

import httpx
import pytest

from mtg_gateway.collection import parse_collection_import
from mtg_gateway.decks import BROWSER_CLIENT, changes_left, current_client, parse_changes, parse_deck

from .conftest import COLLECTION, Stack, stack_with
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import call, linked_user, structured
from .test_interrupted_apply import _crash, _end, _start_apply
from .track_a_helpers import apply_any

stack_options = stack_with(COLLECTION)
BUY = {"label": "Buy", "color": "#ff0000"}
SLD = {"set_code": "sld", "collector_number": "1075"}


def _name(row: dict) -> str:
    return row["card"]["oracleCard"]["name"]


def _rows(stack: Stack, name: str, deck: int = 42) -> list[dict]:
    return [c for c in stack.ark.decks[deck]["cards"] if _name(c) == name]


def _shape(stack: Stack, name: str) -> list[tuple]:
    return sorted(
        (
            r["quantity"],
            r["modifier"],
            r["card"]["edition"]["editioncode"],
            (r.get("label") or "").split(",")[0],
        )
        for r in _rows(stack, name)
    )


def _state(stack: Stack, *names: str) -> dict[str, tuple]:
    return {n: (_shape(stack, n), [bool(r.get("companion")) for r in _rows(stack, n)]) for n in names}


def _twin(stack: Stack, name: str, **own) -> dict:
    row = copy.deepcopy(_rows(stack, name)[0])
    row.update(id=1900, **own)
    stack.ark.decks[42]["cards"].append(row)
    return row


async def _propose(stack: Stack, token: str, *changes: dict) -> dict:
    p = structured(
        await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": list(changes)})
    )
    assert p["ok"], p
    return p


WAYS = {
    "pasted list": {"decklist_text": "2 Swamp (M21) 267\n1 Swamp (M21) 267 *F*\n"},
    "foil first": {"decklist_text": "1 Swamp (M21) 267 *F*\n2 Swamp (M21) 267\n"},
    "assistant": {
        "cards": [
            {"name": "Swamp", "quantity": n, "set_code": "m21", "collector_number": "267", "finish": f}
            for n, f in ((2, "nonfoil"), (1, "foil"))
        ]
    },
    "csv": {
        "csv_text": "Quantity,Name,Edition Code,Collector Number,Modifier\n"
        "2,Swamp,m21,267,Normal\n1,Swamp,m21,267,Foil\n"
    },
}


@pytest.mark.parametrize("way", WAYS)
async def test_a_new_deck_keeps_both_finishes_of_a_printing(stack: Stack, way: str) -> None:
    token = await linked_user(stack)
    new = {"name": "TEST", "deck_format": "modern", **WAYS[way]}
    p = structured(await call(stack.h, token, "propose_new_deck", new))
    done = await apply_any(stack.h, token, p["proposal_id"])
    assert done["ok"], done
    held = Counter()
    for row in stack.ark.decks[int(done["result"]["deck_id"])]["cards"]:
        held[(_name(row), row["modifier"])] += row["quantity"]
    assert held == {("Swamp", "Normal"): 2, ("Swamp", "Foil"): 1}


async def test_an_import_of_pasted_text_keeps_both_finishes(stack: Stack) -> None:
    text = "1x Sol Ring (sld) 1075\n2x Sol Ring (sld) 1075 *F*\n"
    got = [(i["quantity"], i["finish"]) for i in parse_collection_import(text)]
    assert got == [(1, "nonfoil"), (2, "foil")]


@pytest.mark.parametrize("finish", [None, "nonfoil"])
async def test_an_add_with_a_tag_keeps_the_tag_beside_a_plain_row(stack: Stack, finish: str | None) -> None:
    token = await linked_user(stack)
    add = {"action": "add", "name": "Harmonize", **BUY, **({"finish": finish} if finish else {})}
    p = await _propose(stack, token, add)
    done = await apply_any(stack.h, token, p["proposal_id"])
    assert done["ok"], done
    assert [(q, tag) for q, _f, _s, tag in _shape(stack, "Harmonize")] == [(1, ""), (1, "Buy")]
    p = await _propose(stack, token, add)
    done = await apply_any(stack.h, token, p["proposal_id"])
    assert [(q, tag) for q, _f, _s, tag in _shape(stack, "Harmonize")] == [(1, ""), (2, "Buy")]


async def test_a_package_with_a_tag_tags_a_card_the_deck_has_already(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    pack = copy.deepcopy(ark.decks[42])
    pack.update(
        id=77,
        name="Pack",
        cards=[copy.deepcopy(_rows(stack, "Harmonize")[0])],
        cardPackage={"id": 7, "keywords": "x", "budget": None, "intendedFormats": [3]},
    )
    ark.decks[77] = pack
    current_client.set(BROWSER_CLIENT)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    how = {"skip_existing": False, "singleton": False, "color_tag": "Buy", "color": "#ff0000"}
    p = await decks.propose_package(sub, "42", "77", **how)
    done = await decks.apply(sub, p["proposal_id"], via="browser")
    assert done["result"]["verified"]
    assert [tag for *_x, tag in _shape(stack, "Harmonize")] == ["", "Buy"]


REST = {
    "printing": ("Sol Ring", [{"action": "set_printing", "name": "Sol Ring", **SLD}]),
    "removal": ("Harmonize", [{"action": "remove", "name": "Harmonize", "quantity": 3}]),
    "two adds": (
        "Swamp",
        [
            {"action": "add", "name": "Swamp", "finish": "nonfoil"},
            {"action": "add", "name": "Swamp", "finish": "foil"},
        ],
    ),
    "count and tag": (
        "Sol Ring",
        [
            {"action": "set_quantity", "name": "Forest", "quantity": 3},
            {"action": "set_label", "name": "Sol Ring", **BUY},
        ],
    ),
    "count and companion": (
        "Sol Ring",
        [
            {"action": "set_quantity", "name": "Forest", "quantity": 3},
            {"action": "set_companion", "name": "Sol Ring", "companion": True},
        ],
    ),
}


@pytest.mark.parametrize("landed", [False, True])
@pytest.mark.parametrize("case", REST)
async def test_the_rest_of_a_stopped_change_ends_as_the_whole_would(
    stack: Stack, case: str, landed: bool
) -> None:
    ark, token = stack.ark, await linked_user(stack)
    name, changes = REST[case]
    if case == "removal":
        _rows(stack, name)[0]["quantity"] = 2
        _twin(stack, name, modifier="Foil")
    start = copy.deepcopy(ark.decks[42])
    whole = await _propose(stack, token, *changes)
    assert (await apply_any(stack.h, token, whole["proposal_id"]))["ok"]
    want = {
        n: (_shape(stack, n), [bool(r.get("companion")) for r in _rows(stack, n)]) for n in (name, "Forest")
    }
    ark.decks[42] = start
    stack.gw.decks.client._cache.clear()
    real, sent = ark.transport.handler, []

    def second_lost(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/modifyCards" in req.url.path:
            sent.append(1)
            if len(sent) >= 2:
                if landed and len(sent) == 2:
                    real(req)
                return httpx.Response(503, json={"detail": "busy"})
        return real(req)

    ark.transport.handler = second_lost
    p = await _propose(stack, token, *changes)
    stopped = await apply_any(stack.h, token, p["proposal_id"])
    ark.transport.handler = real
    stack.gw.decks.client._cache.clear()
    if not stopped["ok"]:
        current_client.set(BROWSER_CLIENT)
        sub, decks = stack.h.idp.user["sub"], stack.gw.decks
        rest = await decks.propose_rest(sub, p["proposal_id"])
        done = await decks.apply(sub, rest["proposal_id"], via="browser")
        assert done["state"] == "applied" and done["result"]["verified"], done
    got = {
        n: (_shape(stack, n), [bool(r.get("companion")) for r in _rows(stack, n)]) for n in (name, "Forest")
    }
    assert got == want


ONE = {
    "finish": {"action": "set_finish", "finish": "foil"},
    "tag": {"action": "set_label", **BUY},
    "mana value": {"action": "set_mana_value", "mana_value": 2},
    "companion": {"action": "set_companion", "companion": True},
    "printing": {"action": "set_printing", **SLD},
    "tagged add": {"action": "add", **BUY},
}


@pytest.mark.parametrize("case", [c for c in ONE if c != "companion"])
async def test_a_change_that_never_left_is_not_called_done_after_a_restart(stack: Stack, case: str) -> None:
    ark, token = stack.ark, await linked_user(stack)
    await _set_mode(stack.h, "auto")
    p = await _propose(stack, token, {"name": "Sol Ring", **ONE[case]})
    real, out, release = ark.transport.handler, asyncio.Event(), asyncio.Event()

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/modifyCards" in req.url.path and not out.is_set():
            out.set()
            await release.wait()
            raise httpx.ConnectError("gone", request=req)
        return real(req)

    ark.transport.handler = handler
    task = await _start_apply(stack, token, p["proposal_id"], out)
    gone = _crash(stack)
    try:
        stack.h.db.fail_interrupted_applies()
        await stack.gw.decks.read_back_interrupted()
        got = structured(await call(stack.h, token, "get_proposal", {"proposal_id": p["proposal_id"]}))
        assert got["state"] != "applied", got
    finally:
        await _end(stack, task, release, gone)


def test_nothing_is_left_of_a_change_that_is_on_the_deck(stack: Stack) -> None:
    before = parse_deck(stack.ark.decks[42])
    for own in ONE.values():
        changes = parse_changes([{"card_name": "Sol Ring", **own}])
        assert [c.action for c in changes_left(before, changes, before)] == [own["action"]]


async def test_a_removal_names_the_row_the_copy_comes_from(stack: Stack) -> None:
    token = await linked_user(stack)
    _twin(stack, "Harmonize", modifier="Foil", notes="gift", label="Keep,#00ff00")
    p = await _propose(stack, token, {"action": "remove", "name": "Harmonize", "quantity": 1})
    first, *more = p["diff"].splitlines()
    assert "1 from the row" in first and "Foil, color tag Keep, with a card note" in first, p["diff"]
    assert "Harmonize: its card note on Archidekt is lost" in " ".join(more), p["diff"]


def _ring(number: str, quantity: int, finish: str, code: str = "sld", **more) -> dict:
    return {
        "action": "add",
        "name": "Sol Ring",
        "set_code": code,
        "collector_number": number,
        "quantity": quantity,
        "finish": finish,
        **more,
    }


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_one_card_in_two_printings_goes_in_with_both(stack: Stack, zone: str) -> None:
    token = await linked_user(stack)
    before = _shape(stack, "Sol Ring")
    adds = [_ring("1075", 2, "foil", zone=zone), _ring("472", 3, "nonfoil", "cmr", zone=zone)]
    p = await _propose(stack, token, *adds)
    assert "2 as SLD 1075, Foil; 3 as CMR 472" in p["diff"], p["diff"]
    a = await apply_any(stack.h, token, p["proposal_id"])
    assert a["ok"] and a["result"]["verified"], a
    new = [
        (r["quantity"], r["modifier"], r["card"]["edition"]["editioncode"], r["card"]["collectorNumber"])
        for r in _rows(stack, "Sol Ring")
    ]
    assert (2, "Foil", "sld", "1075") in new and sum(n[0] for n in new) == sum(x[0] for x in before) + 5, new
    assert sum(n[0] for n in new if n[2:] == ("cmr", "472")) >= 3, new


async def test_over_99_copies_of_a_printing_go_in_whole(stack: Stack) -> None:
    token = await linked_user(stack)
    p = await _propose(stack, token, _ring("1075", 99, "foil"), _ring("1075", 21, "foil"))
    a = await apply_any(stack.h, token, p["proposal_id"])
    assert a["ok"] and a["result"]["verified"], a
    assert [r["quantity"] for r in _rows(stack, "Sol Ring") if r["modifier"] == "Foil"] == [120]


async def test_two_adds_of_a_card_keep_their_own_tags(stack: Stack) -> None:
    token = await linked_user(stack)
    two = [
        {"action": "add", "name": "Swamp", "finish": "nonfoil", "label": "Buy", "color": "#ff0000"},
        {"action": "add", "name": "Swamp", "finish": "foil", "label": "Have", "color": "#00ff00"},
    ]
    p = await _propose(stack, token, *two)
    assert "color tag Buy" in p["diff"] and "color tag Have" in p["diff"], p["diff"]
    a = await apply_any(stack.h, token, p["proposal_id"])
    assert a["ok"] and a["result"]["verified"], a
    assert {(r["label"] or "").split(",")[0] for r in _rows(stack, "Swamp")} == {"Buy", "Have"}


async def test_a_package_with_a_card_in_two_printings_adds_both(stack: Stack) -> None:
    token, ark = await linked_user(stack), stack.ark
    p = await _propose(stack, token, _ring("1075", 2, "foil"))
    assert (await apply_any(stack.h, token, p["proposal_id"]))["ok"]
    pack = copy.deepcopy(ark.decks[42])
    pack.update(
        id=77,
        name="Pack",
        cards=copy.deepcopy(_rows(stack, "Sol Ring")),
        cardPackage={"id": 7, "keywords": "x", "budget": None, "intendedFormats": [3]},
    )
    ark.decks[77] = pack

    def held() -> dict[tuple, int]:
        out: dict[tuple, int] = {}
        for r in _rows(stack, "Sol Ring"):
            key = (r["card"]["collectorNumber"], r["modifier"])
            out[key] = out.get(key, 0) + r["quantity"]
        return out

    had = held()
    assert len(had) == 2, had
    current_client.set(BROWSER_CLIENT)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    p = await decks.propose_package(sub, "42", "77", skip_existing=False, singleton=False)
    done = await decks.apply(sub, p["proposal_id"], via="browser")
    assert done["result"]["verified"]
    assert held() == {k: 2 * n for k, n in had.items()}


@pytest.mark.parametrize("way", ["assistant", "page"])
async def test_a_new_deck_says_before_that_a_printing_has_no_foil(stack: Stack, way: str) -> None:
    await linked_user(stack)

    async def cards(idents: list[dict]) -> tuple[list[dict], list]:
        assert idents == [{"set": "cmr", "collector_number": "427"}]
        return [{"set": "cmr", "collector_number": "427", "finishes": ["nonfoil"]}], []

    stack.gw.decks.card_collection = cards
    if way == "page":
        current_client.set(BROWSER_CLIENT)
    p = await stack.gw.decks.propose_new_deck(
        stack.h.idp.user["sub"],
        name="T",
        deck_format="modern",
        decklist_text="1 Forest\n1 Harmonize (CMR) 427 *F*\n2 Harmonize (CMR) 427\n",
    )
    foil = next(line for line in p["diff"].splitlines() if "Add 1 Harmonize" in line)
    plain = next(line for line in p["diff"].splitlines() if "Add 2 Harmonize" in line)
    assert "is not made in foil; it comes nonfoil. It goes in with a finish it has." in foil
    assert "not made" not in plain and "not made" not in p["diff"].split("Add 1 Harmonize")[0]
    assert len(p["finish_not_made"]) == 1 and p["finish_not_made"][0] in p["warnings"]
