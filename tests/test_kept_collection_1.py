from __future__ import annotations

import httpx
import pytest

from mtg_gateway import (
    collection,
    collection_bulk,
)
from mtg_gateway.binder_prices import BinderStore

from .conftest import (
    COLLECTION,
    Stack,
)
from .test_binder_correctness import _held, _poll, _rows, _seed
from .test_binder_prices import SOL, Clock, _card, _priced_record, _record, _sols
from .test_browse_collection import api, linked

SUB = "user-1"


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_an_import_waits_out_any_number_of_refusals_of_the_members_own_budget(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.001)
    monkeypatch.setattr(collection, "archidekt_wait", lambda exc: 0)
    refusals = collection_bulk.SLOW_DOWN_TRIES + 3
    left = [refusals]
    real = stack.gw.decks.budget_refusal

    def refuse(sub: str) -> str | None:
        if stack.ark.collection_posts and left[0]:
            left[0] -= 1
            return "Your account has used its Archidekt actions for now."
        return real(sub)

    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        monkeypatch.setattr(stack.gw.decks, "budget_refusal", refuse)
        text = "Quantity,Name\n1,Sol Ring\n1,Opt"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed", "stopped"))
        assert end["state"] == "done" and end["done"] == 2 and not left[0], end
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_an_assistant_or_page_cannot_set_the_printing_id_tags_or_price_paid(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        item = {"name": "Sol Ring", "card_id": 9010, "tag_ids": [77], "purchase_price": 99}
        r = await api(b, "POST", "/collection/api/add", {"items": [item]}, csrf=csrf)
        assert r.status_code == 200, r.text
        (row,) = stack.ark.collections["alice"].values()
        assert row["card"]["oracleCard"]["name"] == "Sol Ring"
        assert row["card"]["id"] != 9010 and not row["tags"] and row["purchasePrice"] is None
    finally:
        await b.aclose()


def test_a_binder_record_without_the_card_fields_still_reads_as_a_row() -> None:
    row = collection.row_out({"id": 5, "quantity": 2})
    assert (row["id"], row["quantity"], row["name"], row["set"]) == (5, 2, "", "")


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_double_faced_card_is_found_when_archidekt_names_it_by_its_front_face(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "WHOLE_READ_SIZE", 2)
    old = _record(stack, 1, SOL)
    old["card"] = {**old["card"], "oracleCard": {"name": "Delver of Secrets"}}
    old["createdAt"] = "2020-01-01T00:00:00Z"
    for rid in (2, 3, 4):
        _record(stack, rid, SOL)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        name = "Delver of Secrets // Insectile Aberration"
        r = await api(b, "POST", "/collection/api/rows/1", {"delta": 1, "name": name}, csrf=csrf)
        assert r.status_code == 200, r.text
        assert stack.ark.collections["alice"][1]["quantity"] == 2
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_another_write_during_an_add_is_read_again_without_resolving_the_card_twice(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _record(stack, 1, SOL, condition=1)
    b = await linked(stack)
    asked: list[str] = []
    orig = stack.ark.transport.handler

    def counting(req: httpx.Request) -> httpx.Response:
        if "/cards/" in req.url.path:
            asked.append(str(req.url))
        return orig(req)

    monkeypatch.setattr(stack.ark.transport, "handler", counting)
    service = stack.gw.collection
    looked: list[int] = []

    async def elsewhere() -> None:
        looked.append(len(asked))
        if len(looked) == 2:
            await service.set_quantity(SUB, 1, delta=5, name="Sol Ring")

    try:
        out = await service.add(SUB, ["Sol Ring"] * 3, source="manual", before_item=elsewhere)
        assert len(out["added"]) == 3
        assert stack.ark.collections["alice"][1]["quantity"] == 9
        assert looked[1] > 0 and len(asked) == looked[1]
    finally:
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_copies_go_to_the_oldest_record_of_the_same_entry(stack: Stack) -> None:
    for rid, year in ((1, 2020), (2, 2024)):
        _record(stack, rid, SOL, condition=1)["createdAt"] = f"{year}-01-01T00:00:00Z"
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring"}]}, csrf=csrf)
        assert r.status_code == 200, r.text
        rows = stack.ark.collections["alice"]
        assert (rows[1]["quantity"], rows[2]["quantity"]) == (2, 1)
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_write_drops_the_whole_binder_kept_for_tag_filters(stack: Stack) -> None:
    stack.ark.collection_tag_lists["alice"] = {7: {"id": 7, "name": "Trade", "color": "#000000"}}
    _record(stack, 1, SOL, tags=[7])
    b = await linked(stack)
    try:
        service = stack.gw.collection
        assert [r["quantity"] for r in (await service.tagged(SUB, "Trade"))["rows"]] == [1]
        await service.set_quantity(SUB, 1, delta=2, name="Sol Ring")
        assert [r["quantity"] for r in (await service.tagged(SUB, "Trade"))["rows"]] == [3]
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_change_from_the_gateway_reaches_the_binder_held_for_value_and_price_sort(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    _priced_record(stack, 1, _card(stack, "Sol Ring", "frc", "21"), 1)
    b = await linked(stack)
    try:
        await b.http.get("/collection")
        await stack.gw.prices.run_daily()
        held = BinderStore(stack.h.db)
        assert held.value(SUB)["copies"] == 1
        await stack.gw.collection.set_quantity(SUB, 1, delta=2, name="Sol Ring")
        assert held.value(SUB)["copies"] == 3
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_changed_old_record_off_the_held_page_is_not_shown_as_added_since(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(stack, 130)
    stack.ark.collections["alice"][1]["createdAt"] = "2020-01-01T00:00:00Z"
    newest = "/collection?view=list&sort=added&dir=desc"
    b = await linked(stack)
    try:
        first = await b.http.get(newest)
        assert 1 not in [i for i, _ in _rows(first.text)] and _rows(first.text)
        await stack.gw.collection.set_quantity(SUB, 1, delta=1, name="Acidic Slime")
        held = await _held(stack, b, newest)
        assert "as it was read" in held.text
        assert 1 not in [i for i, _ in _rows(held.text)]
        assert "Added since" not in "".join(r for _, r in _rows(held.text))
    finally:
        monkeypatch.setattr(stack.gw.decks.client.pacer, "_open_until", 0)
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_an_add_with_no_linked_account_fails_before_any_item_is_waited_for(stack: Stack) -> None:
    waited: list[bool] = []

    async def wait() -> None:
        waited.append(True)

    with pytest.raises(collection.CollectionError) as err:
        await stack.gw.collection.add("nobody", ["Sol Ring"], source="manual", before_item=wait)
    assert err.value.kind == "not_linked" and not waited


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_with_no_condition_picked_copies_join_a_record_with_none_set(stack: Stack) -> None:
    _record(stack, 1, SOL)["condition"] = None
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring"}]}, csrf=csrf)
        assert r.status_code == 200, r.text
        assert [q for q, _, _ in _sols(stack)] == [2]
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_new_entry_is_named_when_archidekt_answers_with_only_the_card_id(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await linked(stack)
    orig = stack.ark.transport.handler

    def bare(req: httpx.Request) -> httpx.Response:
        resp = orig(req)
        if req.method == "POST" and req.url.path == "/api/collection/v2/":
            body = resp.json()
            return httpx.Response(201, json={**body, "card": {"id": body["card"]["id"]}})
        return resp

    monkeypatch.setattr(stack.ark.transport, "handler", bare)
    try:
        csrf = await b.csrf("/collection")
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring"}]}, csrf=csrf)
        assert r.status_code == 200, r.text
        (added,) = r.json()["added"]
        assert added["name"] == "Sol Ring"
    finally:
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()
