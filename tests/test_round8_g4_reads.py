from __future__ import annotations

import asyncio
import copy
import dataclasses
import random
import time
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, RateBudget, current_client

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import call, linked_user, structured
from .test_decks_bulk import _browser, _setup

stack_options = stack_with(COLLECTION)
FIELDS = {
    "color tag": ({"action": "set_label", "label": "Buy", "color": "#ff0000"}, {"label": "Buy,#ff0000"}),
    "mana value": ({"action": "set_mana_value", "mana_value": 3}, {"customCmc": 3}),
    "companion": ({"action": "set_companion", "companion": True}, {"companion": True}),
    "order": ({"action": "set_category", "categories": ["Draw", "Ramp"]}, {"categories": ["Draw", "Ramp"]}),
}
CULTIVATE = [{"action": "add", "card_name": "Cultivate", "quantity": 1}]


def two_lands(stack: Stack) -> list[dict[str, Any]]:
    cards = stack.ark.decks[42]["cards"]
    lands = [c for c in cards if c["card"]["oracleCard"]["name"] in ("Forest", "Island")]
    for c in lands:
        c["categories"] = ["Ramp", "Draw"]
    return lands


@pytest.mark.parametrize("case", list(FIELDS))
async def test_a_write_whose_answer_is_lost_is_never_called_not_sent(stack: Stack, case: str) -> None:
    token = await linked_user(stack)
    two_lands(stack)
    raw = [{**FIELDS[case][0], "name": name} for name in ("Forest", "Island")]
    args = {"deck_id": "42", "changes": raw}
    made = structured(await call(stack.h, token, "propose_deck_changes", args))
    usual, seen = stack.ark.transport.handler, [0]

    def lost(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/modifyCards" in req.url.path:
            seen[0] += 1
            if seen[0] == 1:
                usual(req)
                raise httpx.ReadTimeout("gone")
        return usual(req)

    was = copy.deepcopy(two_lands(stack))
    stack.ark.transport.handler = lost
    with pytest.raises(DeckError) as said:
        await stack.gw.decks.apply(stack.h.idp.user["sub"], made["proposal_id"], via="browser")
    now = [c for c in stack.ark.decks[42]["cards"] if c["id"] in {x["id"] for x in was}]
    assert now != was
    assert "Nothing was changed on Archidekt" not in str(said.value)


@pytest.mark.parametrize("case", list(FIELDS))
def test_each_field_a_change_can_write_makes_another_fingerprint(stack: Stack, case: str) -> None:
    two_lands(stack)
    before = parse_deck(stack.ark.decks[42])
    two_lands(stack)[0].update(FIELDS[case][1])
    after = parse_deck(stack.ark.decks[42])
    assert after.fingerprint() != before.fingerprint()
    assert after.rows_fingerprint() != before.rows_fingerprint()


def test_a_fingerprint_kept_by_an_older_version_is_still_known(stack: Stack) -> None:
    import hashlib
    import json

    deck = parse_deck(stack.ark.decks[42])
    rows = sorted(
        (c.relation_id or 0, c.card_id or 0, c.name, c.quantity, tuple(sorted(c.categories)), c.modifier)
        for c in deck.cards
    )
    blob = json.dumps({"id": deck.id, "updated_at": deck.updated_at, "rows": rows}, sort_keys=True)
    older = hashlib.sha256(blob.encode()).hexdigest()
    assert deck.fingerprint_is(older) and deck.fingerprint_is(deck.fingerprint())
    fewer = dataclasses.replace(deck, cards=deck.cards[1:])
    assert not fewer.fingerprint_is(older) and not deck.fingerprint_is(None)


@pytest.mark.parametrize("pair", ["page+page", "page+assistant", "page+package"])
async def test_two_changes_at_one_moment_lose_no_copy(
    stack: Stack, pair: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.01)
    await linked_user(stack)
    _setup(stack)
    b, csrf = await _browser(stack)
    svc, ark, sub = stack.gw.decks, stack.ark, stack.h.idp.user["sub"]
    svc.archidekt_budget = RateBudget(100_000)
    chance, slow = random.Random(), [False]

    async def handle(req: httpx.Request) -> httpx.Response:
        if slow[0]:
            await asyncio.sleep(chance.random() * 0.02)
        answer = ark.handle(req)
        if slow[0]:
            await asyncio.sleep(chance.random() * 0.02)
        return answer

    svc.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    package = copy.deepcopy(ark.decks[42])
    kind = {"id": 9, "keywords": "x", "budget": None, "intendedFormats": [], "importCount": 0}
    package.update(id=777, name="Pkg", cardPackage=kind)
    package["cards"] = [c for c in package["cards"] if c["card"]["oracleCard"]["name"] == "Cultivate"]
    package["cards"][0]["id"] = 70000
    ark.decks[777] = package
    start = copy.deepcopy(ark.decks)

    def copies() -> int:
        cards = ark.decks[42]["cards"]
        return sum(c["quantity"] for c in cards if c["card"]["oracleCard"]["name"] == "Cultivate")

    async def page() -> bool:
        headers = {"X-CSRF-Token": csrf}
        r = await b.http.post("/api/v1/decks/42/edit", json={"changes": CULTIVATE}, headers=headers)
        return r.status_code < 300

    async def tool(proposal_id: str) -> bool:
        try:
            return (await svc.apply(sub, proposal_id, via="mcp"))["state"] == "applied"
        except DeckError:
            return False

    async def later(act: Any) -> bool:
        await asyncio.sleep(chance.random() * 0.06)
        return await act

    wrong = []
    for seed in range(30):
        chance.seed(seed)
        ark.decks.clear()
        ark.decks.update(copy.deepcopy(start))
        svc.client._cache.clear()
        before = copies()
        current_client.set(BROWSER_CLIENT)
        acts = []
        for who in pair.split("+"):
            if who == "page":
                acts.append(page())
            elif who == "assistant":
                acts.append(tool((await svc.propose(sub, "42", CULTIVATE))["proposal_id"]))
            else:
                free = {"skip_existing": False, "skip_outside_identity": False, "singleton": False}
                acts.append(tool((await svc.propose_package(sub, "42", "777", **free))["proposal_id"]))
        slow[0] = True
        saved = await asyncio.gather(*map(later, acts))
        slow[0] = False
        if copies() - before != sum(saved):
            wrong.append((seed, saved, copies() - before))
    await b.aclose()
    assert not wrong


def test_a_read_from_before_a_write_is_not_used_again(stack: Stack) -> None:
    svc = stack.gw.decks
    began = time.monotonic()
    assert not svc._written_since("42", began)
    svc._note_deck_write("/decks/43/modifyCards/v2/")
    assert not svc._written_since("42", began)
    svc._note_deck_write("/decks/42/modifyCards/v2/")
    assert svc._written_since("42", began) and not svc._written_since("42", time.monotonic() + 1)
    svc._note_deck_write("/decks/folders/")
    assert svc._written_since("7", began)


async def test_a_write_that_fails_counts_as_a_write_when_it_ends(stack: Stack) -> None:
    client, seen = stack.gw.decks.client, []
    client.failed_write_listeners.append(seen.append)

    async def gone(*_args: Any, **_more: Any) -> Any:
        raise httpx.ReadTimeout("gone")

    client._attempts = gone
    with pytest.raises(httpx.ReadTimeout):
        await client._request("PATCH", "/decks/42/modifyCards/v2/", token="t", json_body={})
    assert seen == ["/decks/42/modifyCards/v2/"]
