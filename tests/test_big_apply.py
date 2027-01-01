from __future__ import annotations

import asyncio
import dataclasses
import html
import re
from collections import Counter

import httpx
import pytest

from mtg_gateway import decks as decks_mod

from . import fake_archidekt as FA
from .conftest import AUTO, Stack
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .track_a_helpers import press_approve

CARDS = 120


@pytest.fixture
def big_list(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 30)
    for n in range(CARDS):
        monkeypatch.setitem(
            FA.CARD_DB, f"test card {n}", {"id": 80000 + n, "oracleCard": {"name": f"Test Card {n}"}}
        )
    rows = [{"name": f"Test Card {n}", "quantity": 1, "categories": ["Main"]} for n in range(CARDS)]
    rows += [{"name": f"Test Card {n}", "quantity": 1, "categories": ["Maybeboard"]} for n in range(5)]
    return rows


def _calls(stack: Stack, since: int) -> Counter:
    out: Counter = Counter()
    for method, path in stack.ark.calls[since:]:
        if path.startswith("/api/cards/v2/"):
            out["card lookups"] += 1
        elif path.endswith("/modifyCards/v2/"):
            out["card writes"] += 1
        else:
            out[f"{method} other"] += 1
    return out


async def test_a_125_card_new_deck_takes_a_few_writes_not_one_per_card(stack: Stack, big_list) -> None:
    h = stack.h
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list}))
    assert p["ok"], p
    since = len(stack.ark.calls)
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", out
    calls = _calls(stack, since)
    print("125-card new deck, Archidekt requests:", dict(calls), "total", sum(calls.values()))
    assert calls["card lookups"] == CARDS
    assert calls["card writes"] == 3
    assert all(len(b["cards"]) <= decks_mod.CARD_WRITE_BATCH for b in stack.ark.patches)
    made = stack.ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 125
    assert sum(calls.values()) <= CARDS + 10


async def test_a_batch_archidekt_refuses_is_sent_one_card_at_a_time(stack: Stack, big_list) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list[:60]}))
    orig = ark.transport.handler

    def no_lists(req: httpx.Request):
        if req.url.path.endswith("/modifyCards/v2/") and req.method == "PATCH":
            import json

            if len(json.loads(req.content)["cards"]) > 1:
                ark.calls.append((req.method, req.url.path))
                return httpx.Response(400, json={"cards": ["Expected a single card."]})
        return orig(req)

    ark.transport.handler = no_lists
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", out
    made = ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 60


async def test_a_batch_saved_with_an_answer_that_is_not_json_is_not_sent_again(
    stack: Stack, big_list
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list[:60]}))
    ark.garble_card_writes = 1
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", out
    made = ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 60
    assert [len(b["cards"]) for b in ark.patches] == [
        decks_mod.CARD_WRITE_BATCH,
        60 - decks_mod.CARD_WRITE_BATCH,
    ]


async def test_a_batch_whose_answer_is_unreadable_and_did_not_land_goes_again_once(
    stack: Stack, big_list
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list[:60]}))
    orig = ark.transport.handler
    seen = {"n": 0}

    def first_lost(req: httpx.Request):
        if req.url.path.endswith("/modifyCards/v2/") and req.method == "PATCH":
            seen["n"] += 1
            if seen["n"] == 1:
                ark.calls.append((req.method, req.url.path))
                return httpx.Response(200, text="<html>Saved</html>")
        return orig(req)

    ark.transport.handler = first_lost
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", out
    made = ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 60
    assert seen["n"] == 2 + decks_mod.CARD_WRITE_BATCH


@pytest.mark.parametrize("lost", [1, 2])
@pytest.mark.parametrize("lands", [True, False], ids=["saved", "not saved"])
async def test_a_part_whose_answer_got_lost_is_looked_up_on_the_deck(
    stack: Stack, big_list, lost: int, lands: bool
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list[:120]}))
    orig, seen = ark.transport.handler, {"n": 0}

    def no_answer(req: httpx.Request):
        if req.url.path.endswith("/modifyCards/v2/") and req.method == "PATCH":
            seen["n"] += 1
            if seen["n"] == lost:
                if lands:
                    orig(req)
                raise httpx.ReadTimeout("no answer", request=req)
        return orig(req)

    ark.transport.handler = no_answer
    out = await press_approve(h, token, p["proposal_id"])
    made = next(d for i, d in ark.decks.items() if d["name"] == "Big brew")
    cards = sum(c["quantity"] for c in made["cards"])
    if lands:
        assert out["ok"] and out["state"] == "applied", out
        assert (cards, seen["n"]) == (120, 3)
        assert "answer_lost" not in out["result"], out["result"]
    else:
        assert not out["ok"], out
        assert (cards, seen["n"]) == ((lost - 1) * decks_mod.CARD_WRITE_BATCH, lost)
        assert "may" in out["message"] and "look at the deck before you add" in out["message"], out


async def test_an_edit_to_a_deck_still_being_made_is_refused_with_its_progress(
    stack: Stack, big_list
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    svc = h.app.state.gateway.decks
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list}))
    orig = ark.transport.handler
    release = asyncio.Event()
    writes = {"n": 0}

    async def slow_second_batch(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/modifyCards/v2/") and req.method == "PATCH":
            writes["n"] += 1
            if writes["n"] == 2:
                await release.wait()
        return orig(req)

    ark.transport.handler = slow_second_batch
    applying = asyncio.ensure_future(press_approve(h, token, p["proposal_id"]))
    async with asyncio.timeout(10):
        while writes["n"] < 2:
            await asyncio.sleep(0.01)
    row = h.db.get_proposal(p["proposal_id"], "user-1")
    deck_id = str(row["deck_id"])
    assert deck_id.isdigit()
    assert svc._deck_locks[f"user-1:{deck_id}"].locked()
    b = Browser(h)
    await b.login(f"/decks/{deck_id}")
    try:
        csrf = await b.csrf(f"/decks/{deck_id}")
        page = await b.http.get(f"/decks/{deck_id}")
        text = html.unescape(page.text)
        assert (
            "This deck is still being made: 50 of 125 cards added so far. "
            "Changes wait until it is done." in " ".join(re.sub(r"<[^>]+>", " ", text).split())
        )
        notice = text.split("class='notice making'", 1)[1].split("</p>", 1)[0]
        assert "<span class='ui-spin' aria-hidden='true'></span>" in notice
        assert f"data-made-poll='/decks/{deck_id}/made'" in notice
        assert f"/decks/{deck_id}/edit" not in text
        assert re.search(r"<input id='quick'[^>]* disabled", text)
        assert "class='btn addways' aria-disabled='true'" in text
        assert "data-own='1'" not in text.split("class='deckview", 1)[1].split(">", 1)[0]
        made = await b.http.get(f"/decks/{deck_id}/made")
        assert made.status_code == 200 and made.json() == {"made": False}
        from .test_access_control import AMY

        alice, h.idp.user = h.idp.user, AMY
        amy = Browser(h)
        try:
            await amy.login()
            theirs = await amy.http.get(f"/decks/{deck_id}/made")
        finally:
            await amy.aclose()
            h.idp.user = alice
        r = await b.http.post(
            f"/api/v1/decks/{deck_id}/edit",
            json={"changes": [{"action": "set_quantity", "card_name": "Test Card 50", "quantity": 2}]},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code == 409, r.text
        assert r.json()["message"] == (
            "This deck is still being made: 50 of 125 cards added so far. Try again once it is done."
        )
        assert [x["id"] for x in h.db.pending_board("user-1", deck_id)] == []
        release.set()
        out = await applying
        assert out["state"] == "applied", out
        assert theirs.status_code == 200 and theirs.json() == {"made": True}, theirs.text
        made = await b.http.get(f"/decks/{deck_id}/made")
        assert made.json() == {"made": True}
        r = await b.http.post(
            f"/api/v1/decks/{deck_id}/edit",
            json={"changes": [{"action": "set_quantity", "card_name": "Test Card 50", "quantity": 2}]},
            headers={"X-CSRF-Token": csrf},
        )
        assert r.status_code in (200, 201) and r.json()["ok"] and r.json()["applied"], r.text
    finally:
        release.set()
        await b.aclose()


async def test_a_new_deck_that_does_not_match_names_its_deck_id(stack: Stack, big_list) -> None:
    h = stack.h
    token = await linked_user(stack)
    svc = h.app.state.gateway.decks
    p = structured(await call(h, token, "propose_new_deck", {"name": "Short", "cards": big_list[:3]}))
    read = svc.get_deck

    async def one_short(*a, **k):
        deck = await read(*a, **k)
        return dataclasses.replace(deck, cards=deck.cards[:-1])

    svc.get_deck = one_short
    out = await press_approve(h, token, p["proposal_id"])
    row = h.db.get_proposal(p["proposal_id"], "user-1")
    message = str(out.get("message") or out.get("detail") or row["result"])
    assert row["state"] == "failed", (row["state"], out)
    assert f"The deck was created (deck ID {row['deck_id']}) but these cards" in message, message


async def test_a_429_while_a_new_deck_is_written_is_waited_out_and_the_write_resumes(
    stack: Stack, big_list, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mtg_gateway import archidekt as ark_mod

    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    cards = big_list[:82]
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": cards}))
    assert p["ok"], p
    orig = ark.transport.handler
    seen = {"writes": 0, "limited": 0}
    waits: list[float] = []
    real_sleep = ark_mod.asyncio.sleep

    async def noted_sleep(seconds: float) -> None:
        waits.append(seconds)
        await real_sleep(seconds)

    monkeypatch.setattr(ark_mod.asyncio, "sleep", noted_sleep)

    def limit_the_second_batch(req: httpx.Request):
        if req.url.path.endswith("/modifyCards/v2/") and req.method == "PATCH":
            seen["writes"] += 1
            if seen["writes"] == 2:
                seen["limited"] += 1
                ark.calls.append((req.method, req.url.path))
                return httpx.Response(429, headers={"Retry-After": "1"}, json={"detail": "slow down"})
        return orig(req)

    ark.transport.handler = limit_the_second_batch
    since = len(ark.calls)
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", (out, seen, waits, ark.calls[since:])
    assert seen["limited"] == 1 and seen["writes"] == 3, seen
    assert any(w >= 1 for w in waits), waits
    creates = [c for c in ark.calls[since:] if c == ("POST", "/api/decks/v2/")]
    assert len(creates) == 1, ark.calls[since:]
    assert [len(b["cards"]) for b in ark.patches] == [
        decks_mod.CARD_WRITE_BATCH,
        82 - decks_mod.CARD_WRITE_BATCH,
    ]
    made = ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 82
    names = Counter(
        (c["card"]["oracleCard"]["name"], tuple(c.get("categories") or [])) for c in made["cards"]
    )
    assert max(names.values()) == 1, names


@pytest.mark.parametrize("stack_options", [AUTO.but(scryfall=True)])
async def test_a_new_deck_s_printings_come_in_a_few_requests_not_one_per_card(
    stack: Stack, big_list, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    for n in range(CARDS):
        uid = f"00000000-0000-4000-8000-{90000 + n:012d}"
        monkeypatch.setitem(
            FA.CARD_DB,
            f"test card {n}",
            {"id": 80000 + n, "uid": uid, "oracleCard": {"name": f"Test Card {n}"}, "options": ["Normal"]},
        )
        stack.sf.cards.append(
            {
                "object": "card",
                "id": uid,
                "name": f"Test Card {n}",
                "set": "tst",
                "collector_number": str(n),
                "released_at": "2020-01-01",
            }
        )
    stack.sf.cards = [c for c in stack.sf.cards if c["name"] != "Test Card 7"]
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Big brew", "cards": big_list}))
    assert p["ok"], p
    since = len(stack.ark.calls)
    out = await press_approve(h, token, p["proposal_id"])
    assert out["ok"] and out["state"] == "applied", out
    calls = _calls(stack, since)
    print("120-card new deck with bulk printings, Archidekt requests:", dict(calls))
    assert [len(u) for u in stack.ark.uid_lookups] == [60, 59]
    assert calls["card lookups"] <= 4
    assert sum(calls.values()) <= 12
    made = stack.ark.decks[int(out["result"]["deck_id"])]
    assert sum(c["quantity"] for c in made["cards"]) == 125
    assert {c["card"]["id"] for c in made["cards"]} == {80000 + n for n in range(CARDS)}
    assert out["result"]["verified"] is True and not out["result"]["printing_notes"]


async def test_an_apply_says_where_its_time_went(stack: Stack, big_list) -> None:
    h = stack.h
    token = await linked_user(stack)
    p = structured(await call(h, token, "propose_new_deck", {"name": "Timed", "cards": big_list[:10]}))
    made = await press_approve(h, token, p["proposal_id"])
    assert made["state"] == "applied", made
    took = made["result"]["seconds"]
    assert {"card_lookups", "write", "read_back", "total", "waiting_for_a_turn"} <= set(took), took
    assert took["total"] >= took["write"] >= 0
    e = structured(
        await call(
            h,
            token,
            "propose_deck_changes",
            {"deck_id": "42", "changes": [{"action": "add", "name": "Island", "quantity": 1}]},
        )
    )
    done = structured(await call(h, token, "apply_proposal", {"proposal_id": e["proposal_id"]}))
    assert done["state"] == "applied", done
    took = done["result"]["seconds"]
    assert {"read", "backup", "write", "read_back", "total", "waiting_for_a_turn"} <= set(took), took
