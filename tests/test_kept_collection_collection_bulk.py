from __future__ import annotations

import asyncio
import copy
import csv
import io
import json
import re

import httpx
import pytest

from mtg_gateway import collection, collection_bulk, collection_tags
from mtg_gateway.decks import DeckError

from .conftest import COLLECTION, Stack, stack_with
from .test_account_actions import _browser_apply
from .test_approval_modes import _set_mode
from .test_binder_correctness import THREE, _held, _rows, _then_down
from .test_binder_correctness import _seed as _seed_big
from .test_binder_release3 import _big_csv, _copies, _poll, _seed, _tags
from .test_browse_collection import NAV, api, linked
from .test_decks_and_proxy import Browser, call, mcp_token, structured

stack_options = stack_with(COLLECTION)
SUB = "user-1"


def _binder(stack: Stack) -> dict[int, dict]:
    return stack.ark.collections.get("alice", {})


def _name(stack: Stack, rid: int) -> str:
    return _binder(stack)[rid]["card"]["oracleCard"]["name"]


async def test_an_answer_that_leaves_out_the_tags_is_reported_and_stops_no_entry(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _tags(stack, "Trade")
    first, second = _seed(stack, 2)
    b = await linked(stack)
    orig = stack.ark.transport.handler

    def forgets_tags(req: httpx.Request) -> httpx.Response:
        res = orig(req)
        if req.method == "PATCH" and "/api/collection/" in req.url.path:
            body = json.loads(res.content)
            body.pop("tags", None)
            return httpx.Response(res.status_code, json=body)
        return res

    monkeypatch.setattr(stack.ark.transport, "handler", forgets_tags)
    try:
        entries = [{"id": rid, "name": _name(stack, rid), "tags": ["Trade"]} for rid in (first, second)]
        out = await stack.gw.decks.collection_apply(SUB, {"tag": entries}, {})
        assert [e["id"] for e in out["tagged"]] == [first, second], out
        assert out["verified"] is False and len(out["mismatches"]) == 2, out
    finally:
        await b.aclose()


async def test_a_removed_row_names_its_tags_so_undo_can_put_them_back(stack: Stack) -> None:
    ids = _tags(stack, "Trade")
    rid, *_ = _seed(stack, 2, tags=[ids["Trade"]])
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        r = await api(b, "DELETE", f"/collection/api/rows/{rid}?name={_name(stack, rid)}", {}, csrf=csrf)
        assert r.status_code == 200, r.text
        assert r.json()["removed"]["tags"] == ["Trade"], r.text
    finally:
        await b.aclose()


async def test_a_ticked_row_deep_in_a_big_binder_is_found_in_one_read_by_its_name(stack: Stack) -> None:
    _seed_big(stack, 150)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        before = len(stack.ark.calls)
        r = await b.http.post(
            "/collection",
            data={
                "csrf": csrf,
                "action": "bulk",
                "do": "finish",
                "finish": "foil",
                "sel": [f"1 {_name(stack, 1)}"],
            },
        )
        assert r.status_code == 303 and "ok=" in r.headers["location"], r.headers
        assert _binder(stack)[1]["modifier"] == "Foil"
        reads = [p for m, p in stack.ark.calls[before:] if m == "GET" and "/api/collection/" in p]
        assert len(reads) == 1, reads
    finally:
        await b.aclose()


async def test_another_members_removal_cannot_be_undone_into_my_binder(stack: Stack) -> None:
    rid, *_ = _seed(stack, 2)
    alice = await linked(stack)
    bob = Browser(stack.h)
    try:
        csrf = await alice.csrf("/collection")
        r = await alice.http.post(
            "/collection",
            data={
                "csrf": csrf,
                "action": "bulk",
                "do": "remove",
                "sel": [f"{rid} {_name(stack, rid)}"],
            },
        )
        page = (await alice.http.get(r.headers["location"], headers=NAV)).text
        token = re.search(r"name='token' value='([A-Za-z0-9_-]+)'", page).group(1)
        stack.h.idp.user = {
            **stack.h.idp.user,
            "sub": "bob-sub",
            "preferred_username": "bob",
            "email": "bob@x.test",
        }
        await bob.login("/collection")
        assert (await bob.link("amy", "pw-amy")).status_code == 303
        held = len(stack.ark.collections.get("amy", {}))
        r = await bob.http.post(
            "/collection",
            data={"csrf": await bob.csrf("/collection"), "action": "bulk_restore", "token": token},
        )
        page = (await bob.http.get(r.headers["location"], headers=NAV)).text
        assert "That Undo is no longer available." in page
        assert len(stack.ark.collections.get("amy", {})) == held
    finally:
        await alice.aclose()
        await bob.aclose()


NEWEST = "/collection?view=list&sort=added&dir=desc"


@pytest.mark.parametrize("price", [None, {"unit": 7654.0, "currency": "usd", "value": 7654.0, "day": None}])
async def test_a_held_page_lists_no_card_twice_and_shows_no_price_but_its_own(
    stack: Stack, monkeypatch, price: dict | None
) -> None:
    monkeypatch.setattr(stack.gw, "prices", None)
    _seed_big(stack, 3)
    b, _ = await _then_down(stack, (NEWEST,), [])
    try:

        def add(held: dict) -> None:
            row = copy.deepcopy(held["got"]["rows"][0])
            rid = row["id"]
            if price is not None:
                rid = 999_999
                row |= {"id": rid, "price": price}
            held["added"] = {"ids": [rid], "rows": {str(rid): row}}

        stack.gw.decks.short_reads.amend_last(SUB, "binder", add)
        held = await _held(stack, b, NEWEST)
        assert held.status_code == 200 and "as it was read" in held.text
        shown = [i for i, _ in _rows(held.text)]
        assert len(shown) == len(set(shown)), shown
        assert len(shown) == (4 if price is None else 5), shown
        assert "7,654" not in held.text and "7654" not in held.text
    finally:
        await b.aclose()


async def test_a_held_page_that_cannot_show_every_added_card_counts_no_copies(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "HELD_ADDED_ROWS", 1)
    _seed_big(stack, 3)
    b, _ = await _then_down(stack, (NEWEST,), THREE)
    try:
        held = await _held(stack, b, NEWEST)
        assert held.status_code == 200 and "as it was read" in held.text
        tile = re.search(r"Entries</span></span><span class='big'>7</span>(.{0,80})", held.text, re.S)
        assert tile, held.text[-3000:]
        assert not re.search(r"[\d,]+ cop(y|ies)", tile.group(1)), tile.group(1)
    finally:
        await b.aclose()


async def test_a_removal_review_never_names_more_copies_than_an_entry_holds(stack: Stack) -> None:
    ark = stack.ark
    rows = ark.collections.setdefault("alice", {})
    for rid, qty in ((71, 2), (72, 1)):
        rows[rid] = ark._collection_row(rid, ark.printing(9003), {"quantity": qty})
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    await _set_mode(stack.h, "semi")
    p = structured(
        await call(
            stack.h,
            token,
            "propose_collection_changes",
            {"remove": [{"name": _name(stack, 71), "quantity": 5}]},
        )
    )
    assert p["ok"], p
    assert sorted(r["qty"] for r in p["rows"]) == [1, 2], p["rows"]


@pytest.mark.parametrize(("extra", "kept"), [([], False), ([{"name": "No Such Card"}], True)])
async def test_a_scan_is_kept_unless_every_one_of_its_cards_went_in(
    stack: Stack, extra: list[dict], kept: bool
) -> None:
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    saved = structured(
        await call(stack.h, token, "save_scan_session", {"name": "Page one", "text": "1 Sol Ring"})
    )
    changes = {
        "add": [{"name": "Sol Ring", "quantity": 1}, *extra],
        "scan_session_id": saved["id"],
        "source": "scan",
    }
    out = await stack.gw.decks.collection_apply(SUB, changes, {})
    assert len(out["added"]) == 1 and len(out["skipped"]) == len(extra), out
    assert (stack.gw.scan.store.get(saved["id"], SUB) is not None) is kept


async def test_a_removal_past_what_is_read_back_is_not_called_checked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed_big(stack, 15)
    b = await linked(stack)
    try:
        monkeypatch.setattr(collection, "COLLECTION_PAGE_SIZE", 1)
        gone = {"remove": [{"id": 1, "quantity": 2, "name": _name(stack, 1)}]}
        out = await stack.gw.decks.collection_apply(SUB, gone, {})
        assert 1 not in _binder(stack)
        assert out["verified"] is False, out
        assert "not read back" in out["mismatches"][0], out
    finally:
        await b.aclose()


async def test_the_members_own_action_limit_never_counts_as_archidekt_saying_slow_down(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    b = await linked(stack)
    orig = stack.ark.transport.handler
    writes = {"n": 0}
    refused = {"n": 0}
    real = stack.gw.decks.budget_refusal

    def watch(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and "/api/collection/" in req.url.path:
            writes["n"] += 1
        return orig(req)

    def refuses_for_a_while(sub: str) -> str | None:
        job = stack.gw.collection_jobs.tasks.get(sub)
        many = collection_bulk.SLOW_DOWN_TRIES + 3
        if writes["n"] and asyncio.current_task() is job and refused["n"] < many:
            refused["n"] += 1
            return "used up"
        return real(sub)

    monkeypatch.setattr(stack.ark.transport, "handler", watch)
    monkeypatch.setattr(stack.gw.decks, "budget_refusal", refuses_for_a_while)
    monkeypatch.setattr(collection, "archidekt_wait", lambda exc: 0)
    try:
        csrf = await b.csrf("/collection")
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": _big_csv(3)})
        jid = r.headers["location"].split("=", 1)[1]
        end = await _poll(b, f"/collection/api/import/{jid}", ("done", "failed"), tries=300)
        assert refused["n"] == collection_bulk.SLOW_DOWN_TRIES + 3, refused
        assert end["state"] == "done" and _copies(stack) == 3, end
    finally:
        await b.aclose()


async def test_an_unforeseen_failure_still_ends_the_import_and_says_what_went_in(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "IMPORT_PAUSE_POLL", 0.02)
    b = await linked(stack)
    real = stack.ark.transport.handler
    writes: list[str] = []

    def breaks_on_the_third(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and "/api/collection/" in req.url.path:
            writes.append(req.url.path)
            if len(writes) == 3:
                raise RuntimeError("unforeseen")
        return real(req)

    monkeypatch.setattr(stack.ark.transport, "handler", breaks_on_the_third)
    try:
        csrf = await b.csrf("/collection")
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": _big_csv(4)})
        jid = r.headers["location"].split("=", 1)[1]
        await asyncio.wait([stack.gw.collection_jobs.tasks[SUB]], timeout=10)
        end = (await b.http.get(f"/collection/api/import/{jid}")).json()
        assert end["state"] == "failed" and end["done"] == 2, end
        page = (await b.http.get("/collection", headers=NAV)).text
        assert "Imported 2 cards, then the import stopped" in page
    finally:
        await b.aclose()


async def test_the_kept_copy_of_a_binder_is_written_like_the_binders_own_export(stack: Stack) -> None:
    worn, *_ = _seed(stack, 5)
    _binder(stack)[worn]["condition"] = 5
    b = await linked(stack)
    try:
        records, tags, _ = await collection_tags.whole_records(stack.gw.decks, SUB)
        own = list(csv.DictReader(io.StringIO(await stack.gw.collection.export_csv(SUB))))
        cards = collection_bulk.snapshot_rows(records, tags)
        kept = list(csv.DictReader(io.StringIO(collection_bulk.snapshot_csv({"deck": {"cards": cards}}))))
        shared = [c for c in own[0] if c in kept[0]]
        assert "Condition" in shared and "Language" in shared and "Finish" in shared

        def table(rows: list[dict]) -> list[list[str]]:
            return sorted([r[c] for c in shared] for r in rows)

        assert table(kept) == table(own)
    finally:
        await b.aclose()


async def test_a_binder_that_outgrew_one_whole_read_is_not_cleared(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection_tags, "WHOLE_PAGE_SIZE", 2)
    monkeypatch.setitem(collection_tags.whole_records.__kwdefaults__, "max_pages", 1)
    _seed(stack, 2)
    b = await linked(stack)
    try:
        r = await b.http.post("/collection", data={"csrf": await b.csrf("/collection"), "action": "clear"})
        pid = r.headers["location"].rsplit("/", 1)[1]
        _seed(stack, 1)
        out = await _browser_apply(stack.h, pid)
        assert out.get("state") != "applied", out
        assert stack.ark.collection_clears == 0 and len(_binder(stack)) == 3
    finally:
        await b.aclose()


async def test_the_whole_binder_is_read_under_a_slot_already_held(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(stack, 2)
    b = await linked(stack)
    decks = stack.gw.decks
    monkeypatch.setattr(decks, "max_archidekt_per_user", 1)
    monkeypatch.setattr(decks, "archidekt_slot_wait", 0.0)
    await decks._take_slot(SUB)
    try:
        with pytest.raises(DeckError):
            await collection_tags.whole_records(decks, SUB)
        records, _, complete = await collection_tags.whole_records(decks, SUB, slotted=False)
        assert len(records) == 2 and complete
    finally:
        decks._give_slot(SUB)
        await b.aclose()
