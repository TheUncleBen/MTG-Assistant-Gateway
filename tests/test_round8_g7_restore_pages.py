from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_module

from .conftest import COLLECTION, Stack, aged_stamp, stack_with
from .test_decks_and_proxy import Browser, linked_user
from .test_round8_g4_restore import reprinted, stop_at

stack_options = stack_with(COLLECTION)


async def test_the_page_of_a_stopped_restore_says_how_far_it_got(stack: Stack) -> None:
    _token, snapshot, _want = await reprinted(stack, 100)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, _seen = stop_at(stack, 50, True)
    with pytest.raises(decks_module.DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = usual
    b = Browser(stack.h)
    await b.login()
    page = (await b.http.get(f"/proposals/{made['proposal_id']}")).text
    assert "before it stopped. 48 of 200 changes had been sent. Propose the rest makes" in page


async def test_an_undo_still_under_way_is_not_called_done(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _token, snapshot, _want = await reprinted(stack, 100)
    monkeypatch.setattr(decks_module, "APPLY_WAIT_SECONDS", 0.05)
    usual, go = stack.ark.transport.handler, asyncio.Event()

    async def slow(req: httpx.Request) -> Any:
        if "/42/modifyCards" in req.url.path:
            await go.wait()
        return usual(req)

    stack.ark.transport.handler = slow
    b = Browser(stack.h)
    await b.login()
    sub = stack.h.idp.user["sub"]
    deck = await stack.gw.decks.get_own_deck(sub, "42")
    sent = {"action": "undo", "snapshot": snapshot, "applied": "", "after": "0", "back": "/decks/42"}
    sent["deck_seen"] = decks_module.undo_seen(deck)
    sent["shown"] = aged_stamp(stack.h.settings, f"undo:{sub}:{snapshot}")
    sent["csrf"] = await b.csrf("/account/details")
    answer = await b.http.post("/proposals/undo", data=sent, follow_redirects=False)
    go.set()
    await asyncio.gather(*stack.gw.decks._running.values())
    assert answer.status_code == 303 and answer.headers["location"].endswith("?ok=applying"), answer.text


@pytest.mark.parametrize("long", [True, False])
async def test_the_plan_of_a_new_deck_shows_the_whole_description(stack: Stack, long: bool) -> None:
    await linked_user(stack)
    text = " ".join(f"word{i}" for i in range(900 if long else 3)) + " the end"
    deck = {"cards": [{"name": "Opt", "quantity": 1}], "description": text}
    made = await stack.gw.decks.propose_new_deck(
        stack.h.idp.user["sub"], name="Told", deck_format="commander", json_text=json.dumps(deck)
    )
    b = Browser(stack.h)
    await b.login()
    page = (await b.http.get(f"/proposals/{made['proposal_id']}")).text
    assert text in page and ("<strong>New description</strong>" in page) is long


async def test_a_first_write_without_an_answer_may_have_landed(stack: Stack) -> None:
    _token, snapshot, _want = await reprinted(stack, 3)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose_restore(sub, snapshot)
    usual, _seen = stop_at(stack, 0, True)
    with pytest.raises(decks_module.DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = usual
    b = Browser(stack.h)
    await b.login()
    page = (await b.http.get(f"/proposals/{made['proposal_id']}")).text
    assert "This change may have reached Archidekt before it stopped answering. Propose the rest" in page
