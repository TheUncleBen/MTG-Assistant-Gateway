from __future__ import annotations

import json

import httpx
import pytest

from mtg_gateway import account_lists
from mtg_gateway import collection as collection_mod
from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.collection import CollectionError
from mtg_gateway.decks import BACKUP_WITHOUT_CUSTOMS, DeckError

from .conftest import Stack
from .test_binder_release3 import _seed as seed_binder
from .test_binder_release3 import linked
from .test_browse_collection import api
from .test_deck_custom_cards import _custom
from .test_decks_and_proxy import linked_user

SUB = "user-1"


@pytest.fixture(autouse=True)
def _no_reread_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)


def _customs(stack: Stack) -> None:
    stack.ark.account.customs["alice"] = [_custom(41, "Grizzled Mentor"), _custom(44, "Old Ranger")]
    stack.ark.account.customs["amy"] = [_custom(51, "Amy's Secret", owner=78)]


def _custom_row(rid: int, card: dict, quantity: int, category: str, **more: object) -> dict:
    return {
        "id": rid,
        "quantity": quantity,
        "categories": [category],
        "modifier": "Normal",
        "label": ",#656565",
        "customCmc": None,
        "companion": False,
        "flippedDefault": False,
        "card": card,
        **more,
    }


def _custom_view(stack: Stack, deck_id: int) -> list[tuple]:
    return sorted(
        (c.custom_card_id, c.quantity, c.categories, c.label, c.modifier, c.custom_cmc, c.flipped_default)
        for c in parse_deck(stack.ark.decks[deck_id]).custom_cards
    )


async def _clone(stack: Stack) -> dict:
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    return await decks.apply(SUB, p["proposal_id"], via="browser")


async def test_a_copy_gets_every_row_of_the_members_own_custom_cards(stack: Stack) -> None:
    await linked_user(stack)
    _customs(stack)
    mentor, ranger = stack.ark.account.customs["alice"]
    twin = _custom(45, "Old Ranger")
    stack.ark.account.customs["alice"].append(twin)
    stack.ark.decks[42]["customCards"] = [
        _custom_row(901, mentor, 2, "Ramp", label="Test,#ff0000", customCmc=3.0),
        _custom_row(902, mentor, 1, "Draw", modifier="Foil", flippedDefault=True),
        _custom_row(903, ranger, 1, "Draw"),
        _custom_row(904, twin, 4, "Ramp"),
    ]
    out = await _clone(stack)
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert "left_out_custom_cards" not in out["result"]
    assert _custom_view(stack, int(out["result"]["deck_id"])) == _custom_view(stack, 42)
    assert len(_custom_view(stack, 42)) == 4


async def test_a_copy_says_which_custom_cards_belong_to_someone_else(stack: Stack) -> None:
    await linked_user(stack)
    _customs(stack)
    mentor, amys = stack.ark.account.customs["alice"][0], stack.ark.account.customs["amy"][0]
    stack.ark.decks[42]["customCards"] = [
        _custom_row(901, mentor, 2, "Ramp"),
        _custom_row(902, amys, 1, "Draw"),
    ]
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    said = (
        "The copy does not hold 1 custom card made by another Archidekt member (“Amy's Secret”). "
        "Only their maker can add it."
    )
    assert said in p["diff"], p["diff"]
    out = await decks.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["left_out_custom_cards"] == ["Amy's Secret"], out
    assert said in out["applied_text"]
    assert [r[0] for r in _custom_view(stack, int(out["result"]["deck_id"]))] == [41]


async def test_a_copy_whose_custom_cards_did_not_land_is_not_called_complete(stack: Stack) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.decks[42]["customCards"] = [_custom_row(901, stack.ark.account.customs["alice"][0], 2, "Ramp")]
    stack.ark.custom_adds_dropped = True
    with pytest.raises(DeckError) as exc:
        await _clone(stack)
    assert "Grizzled Mentor" in str(exc.value) and "archidekt.com/decks/" in str(exc.value)


async def test_a_category_only_custom_cards_use_keeps_its_settings_in_a_copy_or_is_named(
    stack: Stack,
) -> None:
    await linked_user(stack)
    _customs(stack)
    ark = stack.ark
    ark.decks[42]["customCards"] = [_custom_row(901, ark.account.customs["alice"][0], 2, "Tokens")]
    ark.decks[42]["categories"].append(
        {"id": 7001, "name": "Tokens", "isPremier": False, "includedInDeck": False, "includedInPrice": False}
    )
    inner = ark.transport.handler

    def flags_lost(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path == "/api/decks/copy/":
            for c in ark.decks[max(ark.decks)]["categories"]:
                if c["name"] == "Tokens":
                    c.update(includedInDeck=True, includedInPrice=True)
        return answer

    ok = await _clone(stack)
    assert ok["result"]["verified"] is True
    ark.transport.handler = flags_lost
    with pytest.raises(DeckError, match="category “Tokens”"):
        await _clone(stack)


async def _edit(stack: Stack, quantity: int) -> dict:
    decks = stack.h.app.state.gateway.decks
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": quantity}
    p = await decks.propose(SUB, "42", [change])
    return await decks.apply(SUB, p["proposal_id"], via="browser")


async def test_a_backup_copy_holds_the_decks_custom_cards(stack: Stack) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.decks[42]["customCards"] = [
        _custom_row(901, stack.ark.account.customs["alice"][0], 2, "Ramp"),
        _custom_row(902, stack.ark.account.customs["alice"][0], 1, "Draw"),
    ]
    was = _custom_view(stack, 42)
    out = await _edit(stack, 2)
    assert out["state"] == "applied" and "backup_missing" not in out["result"], out
    assert _custom_view(stack, int(out["result"]["backup_deck_id"])) == was
    again = await _edit(stack, 1)
    assert again["result"]["backup_reused"] is True, again


@pytest.mark.parametrize("status", [400, 403, 404])
async def test_a_backup_copy_that_could_not_take_the_custom_cards_says_so_and_the_edit_goes_on(
    stack: Stack, status: int
) -> None:
    await linked_user(stack)
    inner = stack.ark.transport.handler

    def refuse(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path.endswith("/modifyCards/v2/") and answer.status_code == 400:
            return httpx.Response(status, json=answer.json())
        return answer

    stack.ark.transport.handler = refuse
    _customs(stack)
    mentor, amys = stack.ark.account.customs["alice"][0], stack.ark.account.customs["amy"][0]
    stack.ark.decks[42]["customCards"] = [
        _custom_row(901, amys, 2, "Ramp"),
        _custom_row(902, mentor, 1, "Draw"),
    ]
    out = await _edit(stack, 2)
    assert out["state"] == "applied" and out["result"]["backup_deck_id"], out
    assert out["result"]["backup_missing"] == BACKUP_WITHOUT_CUSTOMS
    assert [r[0] for r in _custom_view(stack, int(out["result"]["backup_deck_id"]))] == [41]
    assert BACKUP_WITHOUT_CUSTOMS in out["applied_text"]
    again = await _edit(stack, 1)
    assert again["result"]["backup_reused"] and BACKUP_WITHOUT_CUSTOMS in again["applied_text"], again


async def test_a_deck_without_custom_cards_is_copied_without_asking_for_any(stack: Stack) -> None:
    await linked_user(stack)
    out = await _clone(stack)
    assert out["state"] == "applied", out
    await _edit(stack, 2)
    assert not [c for c in stack.ark.calls if "custom" in str(c[1]).lower()], stack.ark.calls


def test_the_backup_check_sees_a_changed_custom_card() -> None:
    raw = {"id": 9, "name": "D", "cards": [], "categories": [], "owner": {"username": "alice"}}
    one = parse_deck({**raw, "customCards": [_custom_row(1, _custom(41, "Mentor"), 1, "Ramp")]})
    two = parse_deck({**raw, "customCards": [_custom_row(1, _custom(41, "Mentor"), 2, "Ramp")]})
    same = parse_deck({**raw, "customCards": [_custom_row(1, _custom(41, "Mentor"), 1, "Ramp")]})
    assert decks_mod._content_key(one) == decks_mod._content_key(same) != decks_mod._content_key(two)


async def _change_custom(stack: Stack, change: dict) -> dict:
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_lists(SUB, "custom_cards", [change])
    return await decks.apply(SUB, p["proposal_id"], via="browser")


@pytest.mark.parametrize("page_size", [50, 1])
async def test_a_renamed_custom_card_is_found_by_its_name_now(stack: Stack, page_size: int) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.account.customs_page_size = page_size
    decks = stack.h.app.state.gateway.decks
    out = await _change_custom(
        stack, {"op": "edit", "name": "Old Ranger", "fields": {"frontName": "Young Ranger"}}
    )
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    names = [
        i["name"] for i in (await account_lists.read(decks, SUB, "custom_cards", search="young"))["items"]
    ]
    assert names == ["Young Ranger"]
    assert (await account_lists.read(decks, SUB, "custom_cards", search="old"))["items"] == []
    out = await _change_custom(
        stack, {"op": "edit", "name": "Young Ranger", "fields": {"frontText": "Vigilance"}}
    )
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    out = await _change_custom(stack, {"op": "delete", "name": "Young Ranger"})
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert [c["id"] for c in stack.ark.account.customs["alice"]] == [41]


async def test_a_list_too_long_to_read_whole_is_searched_on_archidekt_and_says_so(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.account.customs_page_size = 1
    monkeypatch.setattr(account_lists, "CHECK_PAGES", 1)
    decks = stack.h.app.state.gateway.decks
    got = await account_lists.read(decks, SUB, "custom_cards", search="Old")
    assert [i["name"] for i in got["items"]] == ["Old Ranger"] and got["note"] == account_lists.SEARCH_NOTE


def _tag(stack: Stack) -> int:
    stack.ark.collection_tag_lists["alice"] = {7: {"id": 7, "name": "Trade", "color": "#ff0000"}}
    return 7


def _tags_ignored(stack: Stack) -> None:
    inner = stack.ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and request.url.path.startswith("/api/collection/v2/"):
            body = {k: v for k, v in json.loads(request.content).items() if k != "tags"}
            request = httpx.Request("PATCH", request.url, headers=request.headers, json=body)
        return inner(request)

    stack.ark.transport.handler = handler


def _binder(stack: Stack):
    return stack.h.app.state.gateway.collection


async def test_tags_put_on_an_entry_are_read_from_the_binder(stack: Stack) -> None:
    await linked_user(stack)
    tag = _tag(stack)
    [rid] = seed_binder(stack, 1)
    name = stack.ark.collections["alice"][rid]["card"]["oracleCard"]["name"]
    got = await _binder(stack).update(SUB, rid, {"tags": ["Trade"]}, name=name)
    assert got["row"]["tags"] == ["Trade"] and not got["wrong"], got
    assert stack.ark.collections["alice"][rid]["tags"] == [tag]


async def test_tags_archidekt_leaves_out_are_reported(stack: Stack) -> None:
    await linked_user(stack)
    _tag(stack)
    [rid] = seed_binder(stack, 1)
    _tags_ignored(stack)
    name = stack.ark.collections["alice"][rid]["card"]["oracleCard"]["name"]
    with pytest.raises(CollectionError):
        await _binder(stack).update(SUB, rid, {"tags": ["Trade"]}, name=name)


@pytest.mark.parametrize("ignored", [False, True])
async def test_a_tag_proposal_is_checked_against_the_binder(stack: Stack, ignored: bool) -> None:
    await linked_user(stack)
    _tag(stack)
    ids = seed_binder(stack, 3)
    if ignored:
        _tags_ignored(stack)
    decks = stack.h.app.state.gateway.decks
    rows = [{"id": r, "name": stack.ark.collections["alice"][r]["card"]["oracleCard"]["name"]} for r in ids]
    out = await decks.collection_apply(SUB, {"tag": [{**r, "tags": ["Trade"]} for r in rows]}, {})
    assert out["verified"] is (not ignored), out
    assert [t["tags"] for t in out["tagged"]] == [[] if ignored else ["Trade"]] * 3
    assert len(out["mismatches"]) == (3 if ignored else 0)


async def test_many_tagged_entries_are_checked_with_one_reading_of_the_binder(stack: Stack) -> None:
    await linked_user(stack)
    _tag(stack)
    ids = seed_binder(stack, collection_mod.TAGS_READ_BY_NAME + 7)
    service = _binder(stack)
    rows = {r: {"id": r, "name": "x", "tags": []} for r in ids}
    for r in ids:
        stack.ark.collections["alice"][r]["tags"] = [7]
    stack.ark.calls.clear()
    assert await service.check_tags(SUB, {r: [7] for r in ids}, rows) == (set(), set())
    assert len(stack.ark.calls) == 1, stack.ark.calls


async def test_tags_sent_but_not_readable_afterwards_are_not_called_a_mismatch(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _tag(stack)
    ids = seed_binder(stack, 2)
    service = _binder(stack)

    async def down(*_a: object, **_k: object) -> dict:
        raise CollectionError("unavailable", "Archidekt is not answering.")

    monkeypatch.setattr(service, "_tags_seen", down)
    decks = stack.h.app.state.gateway.decks
    entry = {"id": ids[0], "name": "Sol Ring", "tags": ["Trade"]}
    entry["name"] = stack.ark.collections["alice"][ids[0]]["card"]["oracleCard"]["name"]
    out = await decks.collection_apply(SUB, {"tag": [entry]}, {})
    assert out["verified"] is False and "could not be read back" in out["mismatches"][0], out
    assert stack.ark.collections["alice"][ids[0]]["tags"] == [7]


@pytest.mark.parametrize("foreign", [False, True])
async def test_a_custom_card_past_the_pages_read_is_never_called_someone_elses(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, foreign: bool
) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.account.customs_page_size = 1
    monkeypatch.setattr(decks_mod.DeckService, "MAX_CUSTOM_LIST_PAGES", 1)
    mentor, ranger = stack.ark.account.customs["alice"]
    rows = [_custom_row(901, mentor, 1, "Ramp"), _custom_row(902, ranger, 1, "Draw")]
    if foreign:
        rows.append(_custom_row(903, stack.ark.account.customs["amy"][0], 1, "Draw"))
    stack.ark.decks[42]["customCards"] = rows
    if foreign:
        with pytest.raises(DeckError) as exc:
            await _clone(stack)
        assert "Amy's Secret" in str(exc.value) and "Old Ranger" not in str(exc.value)
        assert "another Archidekt member" not in str(exc.value)
        return
    out = await _clone(stack)
    assert out["state"] == "applied" and "left_out_custom_cards" not in out["result"], out
    assert _custom_view(stack, int(out["result"]["deck_id"])) == _custom_view(stack, 42)


async def test_a_long_list_costs_one_search_more_and_a_changed_card_past_it_is_still_checked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.account.customs_page_size = 1
    monkeypatch.setattr(account_lists, "CHECK_PAGES", 1)
    decks = stack.h.app.state.gateway.decks
    stack.ark.calls.clear()
    change = {"op": "edit", "name": "Old Ranger", "fields": {"frontText": "Vigilance"}}
    p = await decks.propose_lists(SUB, "custom_cards", [change])
    assert len(stack.ark.calls) == 2, stack.ark.calls
    out = await decks.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out


async def test_the_binder_page_says_that_a_change_was_taken_when_its_tags_could_not_be_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    _tag(stack)
    [rid] = seed_binder(stack, 1)
    name = stack.ark.collections["alice"][rid]["card"]["oracleCard"]["name"]

    async def down(*_a: object, **_k: object) -> None:
        raise CollectionError("unavailable", "Archidekt is not answering.")

    monkeypatch.setattr(_binder(stack), "_tags_seen", down)
    try:
        csrf = await b.csrf("/collection")
        form = {"csrf": csrf, "action": "details", "id": rid, "name": name, "tags_shown": "1"}
        body = {"name": name, "tags": ["Trade"]}
        answer = (await api(b, "POST", f"/collection/api/rows/{rid}", body, csrf=csrf)).json()
        assert answer["error"] == "accepted" and answer["message"].startswith("Archidekt took"), answer
        stack.ark.collections["alice"][rid]["tags"] = []
        r = await b.http.post("/collection", data={**form, "tag:Trade": "1"})
        page = (await b.http.get(r.headers["location"])).text
        assert "Archidekt took the change" in page, r.headers["location"]
        assert stack.ark.collections["alice"][rid]["tags"] == [7]
    finally:
        await b.aclose()


async def test_a_bulk_tag_change_that_stops_early_still_checks_what_it_sent(stack: Stack) -> None:
    b = await linked(stack)
    _tag(stack)
    ids = seed_binder(stack, 2)
    inner = stack.ark.transport.handler
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and request.url.path.startswith("/api/collection/v2/"):
            sent.append(request.url.path)
            if len(sent) > 1:
                return httpx.Response(503, json={"detail": "Service unavailable."})
            body = {k: v for k, v in json.loads(request.content).items() if k != "tags"}
            request = httpx.Request("PATCH", request.url, headers=request.headers, json=body)
        return inner(request)

    try:
        csrf = await b.csrf("/collection")
        stack.ark.transport.handler = handler
        names = [stack.ark.collections["alice"][r]["card"]["oracleCard"]["name"] for r in ids]
        form = {"csrf": csrf, "action": "bulk", "do": "tags", "tags": ["Trade"]}
        form["sel"] = [f"{rid} {name}" for rid, name in zip(ids, names, strict=True)]
        r = await b.http.post("/collection", data=form)
        page = (await b.http.get(r.headers["location"])).text
        assert "0 cards changed, then it stopped" in page, page[:3000]
        assert "Archidekt does not show the tags that were sent" in page
    finally:
        await b.aclose()


async def test_an_entry_past_the_pages_read_is_not_called_a_mismatch(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = seed_binder(stack, 8)
    monkeypatch.setattr(collection_mod.collection_tags, "WHOLE_PAGES", 1)
    monkeypatch.setattr(collection_mod.collection_tags, "WHOLE_PAGE_SIZE", 5)
    rows = {r: {"id": r, "name": "x", "tags": []} for r in ids}
    stack.ark.calls.clear()
    off, unread = await _binder(stack).check_tags(SUB, {r: [] for r in ids}, rows)
    assert off == set() and len(unread) == 3
    assert len([c for c in stack.ark.calls if "/collection/" in c[1]]) == 1, stack.ark.calls


async def test_adding_a_custom_card_past_the_pages_read_says_the_list_is_too_long(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    _customs(stack)
    stack.ark.account.customs_page_size = 1
    monkeypatch.setattr(decks_mod.DeckService, "MAX_CUSTOM_LIST_PAGES", 1)
    decks = stack.h.app.state.gateway.decks
    with pytest.raises(DeckError, match="too long to read whole"):
        await decks.propose_custom_cards(SUB, "42", [{"action": "add", "custom_card_id": 44}])
