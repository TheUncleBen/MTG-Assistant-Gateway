from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from mtg_gateway.archidekt import QuillDoc
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client, one_click

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import linked_user
from .test_round8_g4_deleted import stored_for
from .test_round8_g4_rows import apply, own_rows, propose
from .test_round8_g4_second import tags

stack_options = stack_with(COLLECTION)
LOOK = json.dumps({"ops": [{"insert": "Bold", "attributes": {"bold": True}}, {"insert": " words\n"}]})


def with_ramp(stack: Stack) -> dict[str, Any]:
    deck = stack.ark.decks[42]
    deck["categories"] = [c for c in deck["categories"] if c["name"] != "Ramp"]
    deck["categories"].append(
        {"id": 1, "name": "Ramp", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    return deck


async def test_a_description_gets_its_look_back_three_times(stack: Stack) -> None:
    await linked_user(stack)
    sub, decks, deck = stack.h.idp.user["sub"], stack.gw.decks, stack.ark.decks[42]
    current_client.set(BROWSER_CLIENT)
    deck["description"] = LOOK
    for _ in range(3):
        for words in ("Other words", QuillDoc(LOOK)):
            made = await decks.propose_deck_details(sub, "42", {"description": words})
            await decks.apply(sub, made["proposal_id"], via="browser")
        assert json.loads(deck["description"]) == json.loads(LOOK)


async def test_two_pages_that_rename_one_category_are_not_both_told_saved(stack: Stack) -> None:
    await linked_user(stack)
    sub, decks, deck = stack.h.idp.user["sub"], stack.gw.decks, with_ramp(stack)

    async def page(name: str) -> str:
        current_client.set(BROWSER_CLIENT)
        one_click.set({})
        made = await decks.propose_categories(sub, "42", [{"category": "Ramp", "rename_to": name}])
        try:
            return str((await decks.apply(sub, made["proposal_id"], via="browser"))["state"])
        except DeckError as exc:
            return exc.kind

    said = await asyncio.gather(page("One"), page("Two"))
    names = [c["name"] for c in deck["categories"]]
    assert sorted(said).count("applied") == 1, said
    assert ("One" in names) is (said[0] == "applied") and ("Two" in names) is (said[1] == "applied")


@pytest.mark.parametrize("client", [BROWSER_CLIENT, None])
async def test_a_stopped_delete_speaks_to_its_reader(stack: Stack, client: str | None) -> None:
    await linked_user(stack)
    sub, decks, deck = stack.h.idp.user["sub"], stack.gw.decks, with_ramp(stack)
    current_client.set(client)
    deck["cards"][5]["categories"] = ["Ramp"]
    made = await decks.propose_categories(
        sub, "42", [{"action": "delete", "category": "Ramp", "no_category": True}]
    )
    usual = stack.ark.transport.handler

    def stopped(req: httpx.Request) -> httpx.Response:
        if req.method == "DELETE" or "ategor" in req.url.path and req.method != "GET":
            return httpx.Response(503, json={"detail": "busy"})
        return usual(req)

    stack.ark.transport.handler = stopped
    with pytest.raises(DeckError) as err:
        await decks.apply(sub, made["proposal_id"], via="browser")
    said = str(err.value)
    assert ("propose_restore_snapshot" in said) is (client is None), said
    assert ("under History" in said) is (client is not None), said
    assert ".." not in said


async def test_a_lost_answer_of_a_category_has_one_full_stop(stack: Stack) -> None:
    await linked_user(stack)
    sub, decks, _ = stack.h.idp.user["sub"], stack.gw.decks, with_ramp(stack)
    made = await decks.propose_categories(sub, "42", [{"category": "Ramp", "rename_to": "Mana"}])
    usual = stack.ark.transport.handler

    def lost(req: httpx.Request) -> httpx.Response:
        if "ategor" in req.url.path and req.method != "GET":
            raise httpx.ReadTimeout("late", request=req)
        return usual(req)

    stack.ark.transport.handler = lost
    with pytest.raises(DeckError) as err:
        await decks.apply(sub, made["proposal_id"], via="browser")
    assert ".." not in str(err.value), str(err.value)


@pytest.mark.parametrize("joined", [False, True])
@pytest.mark.parametrize("second", ["buy", "buy,"])
async def test_one_plan_spells_a_new_tag_one_way(stack: Stack, joined: bool, second: str) -> None:
    token = await linked_user(stack)
    first = {"action": "set_label", "name": "Forest", "label": "Buy"}
    then = {"action": "add", "name": "Opt", "label": second}
    if joined:
        await propose(stack, token, [first])
        made = await propose(stack, token, [then])
    else:
        made = await propose(stack, token, [first, then])
    await apply(stack, made["proposal_id"])
    assert {t.partition(",")[0] for t in tags(stack)} == {"Buy"}


async def test_the_page_keeps_the_spelling_a_member_typed(stack: Stack) -> None:
    await linked_user(stack)
    sub, decks, deck = stack.h.idp.user["sub"], stack.gw.decks, stack.ark.decks[42]
    current_client.set(BROWSER_CLIENT)
    other = next(c for c in deck["cards"] if c["card"]["oracleCard"]["name"] == "Forest")
    other["label"] = own_rows(stack)[0]["label"] = "Buy,#ff0000"
    typed = {"action": "set_label", "card_name": "Sol Ring", "label": "BUY", "color": "#ff0000"}
    made = await decks.propose(sub, "42", [typed], row_flags=True)
    await decks.apply(sub, made["proposal_id"], via="browser")
    assert tags(stack) == ["BUY,#ff0000", "Buy,#ff0000"]


async def test_no_tokens_for_a_member_deleted_while_signing_in(stack: Stack) -> None:
    await linked_user(stack)
    h, members = stack.h, stack.gw.membership
    sub, db, real = h.idp.user["sub"], h.db, members.oidc.userinfo

    async def late(access: str) -> Any:
        said = await real(access)
        db.delete_member_data(sub)
        stack.gw.decks.forget_member(sub)
        members.avatars.delete(sub)
        members.oidc.userinfo = real
        return said

    client = await h.register()
    code, verifier = await h.full_login(client)
    members._checked.clear()
    members.oidc.userinfo = late
    answer = await h.token(
        client,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri="https://client.test/cb",
    )
    assert answer.status_code == 400, answer.text
    assert stored_for(db, sub) == {}


async def test_no_card_models_for_a_member_deleted_during_the_run(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    sub, reports, kept = stack.h.idp.user["sub"], stack.gw.reports, []

    async def run(*_: Any, **__: Any) -> dict[str, Any]:
        return {"ok": True}

    async def unmodeled(*_: Any) -> list[str]:
        stack.h.db.delete_member_data(sub)
        return ["Opt"]

    monkeypatch.setattr(reports, "_mf", run)
    monkeypatch.setattr(reports, "_unmodeled", unmodeled)
    monkeypatch.setattr(reports.models, "keep", lambda *a, **k: kept.append(a))
    options = {"annotations": [{"name": "Opt", "inert": True}]}
    await reports._solo_test(sub, "1 Opt", 10, options, "commander", ["Opt"], keep=True)
    assert kept == []


async def test_plain_words_of_a_description_come_back_too(stack: Stack) -> None:
    await linked_user(stack)
    sub, decks, deck = stack.h.idp.user["sub"], stack.gw.decks, stack.ark.decks[42]
    current_client.set(BROWSER_CLIENT)
    deck["description"] = LOOK
    made = await decks.propose_deck_details(sub, "42", {"description": "Plain words"})
    await decks.apply(sub, made["proposal_id"], via="browser")
    plain = deck["description"]
    for back in (LOOK, plain, LOOK, plain):
        made = await decks.propose_deck_details(sub, "42", {"description": QuillDoc(back)})
        await decks.apply(sub, made["proposal_id"], via="browser")
        assert deck["description"] == back
