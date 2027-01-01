from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from types import SimpleNamespace

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client
from mtg_gateway.digits import is_digits
from mtg_gateway.scan.scryfall import ScryfallClient

from .conftest import AUTO, Stack
from .test_approval_modes import _set_mode
from .test_browse_collection import api, linked
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_move_delete import _setup
from .test_interrupted_apply import _crash, _end, _hang, _start_apply
from .test_track_a_formatting import FORMATTED, rich_text
from .test_unanswered_writes import ONE, _propose, _qty
from .track_a_helpers import press_approve

SUB = "user-1"


def _add(name: str, **more: object) -> dict:
    return {"action": "add", "card_name": name, **more}


async def _proposed(stack: Stack, token: str, changes: list, **more: object) -> dict:
    args = {"deck_id": "42", "changes": changes, "separate": True, **more}
    p = structured(await call(stack.h, token, "propose_deck_changes", args))
    assert p["ok"], p
    return p


def _scryfall_down(stack: Stack) -> list[str]:
    asked: list[str] = []

    def down(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        return httpx.Response(500, json={"object": "error"})

    stack.gw.scan.scryfall = ScryfallClient(
        "https://scryfall.test",
        min_interval=0.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(down)),
    )
    return asked


async def test_a_card_archidekt_lacks_is_asked_about_again_before_a_found_one_as_sets_arrive(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    later = [0.0]
    clock = SimpleNamespace(monotonic=lambda: time.monotonic() + later[0], time=time.time)
    monkeypatch.setattr(decks_mod, "time", clock)
    cards = [{"name": "Notacard Xyzzyplex", "quantity": 1}, {"name": "Opt", "quantity": 1}]

    orig = stack.ark.transport.handler
    asked: list[str] = []

    def heard(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        return orig(req)

    stack.ark.transport.handler = heard

    async def check() -> list[str]:
        since = len(asked)
        await call(stack.h, token, "check_new_deck", {"name": "Brew", "cards": cards})
        return [u for u in asked[since:] if "/cards/" in u]

    first = await check()
    assert any("Notacard" in c for c in first) and any("Opt" in c for c in first), first
    assert await check() == []
    later[0] = 2 * 3600.0
    again = await check()
    assert any("Notacard" in c for c in again), again
    assert not any("Opt" in c for c in again), again


async def test_a_read_under_way_when_the_record_of_writes_is_cleared_is_not_kept(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    decks = stack.gw.decks
    started, release = asyncio.Event(), asyncio.Event()
    reads = 0

    async def slow_read(sub: str, ref: str) -> dict:
        nonlocal reads
        reads += 1
        mine = reads
        started.set()
        await release.wait()
        return {"read": mine}

    monkeypatch.setattr(decks, "get_any_deck", slow_read)
    monkeypatch.setattr(decks_mod, "PAGE_DECKS_MAX", 1)
    task = asyncio.ensure_future(decks.page_deck("u1", "42"))
    await started.wait()
    for deck in ("42", "43"):
        for heard in decks.client.write_listeners:
            heard(f"/decks/{deck}/modifyCards/")
    release.set()
    assert await task == {"read": 1}
    assert await decks.page_deck("u1", "42") == {"read": 2}
    assert await decks.page_deck("u1", "42") == {"read": 2}


async def test_a_failed_card_lookup_still_makes_the_proposal(stack: Stack) -> None:
    stack.ark.decks[42]["deckFormat"] = 3
    token = await linked_user(stack)
    asked = _scryfall_down(stack)
    p = await _proposed(stack, token, [_add("Opt")])
    assert asked and p["state"] == "pending", p


async def test_a_failed_printing_lookup_refuses_no_finish(stack: Stack) -> None:
    token = await linked_user(stack)
    asked = _scryfall_down(stack)
    change = _add("Lightning Bolt", set_code="m10", collector_number="146", finish="etched")
    args = {"deck_id": "42", "changes": [change]}
    out = structured(await call(stack.h, token, "check_deck_changes", args))
    assert asked
    assert out["ok"] is True, out
    assert not any(p["error"] == "finish_not_made" for p in out.get("problems") or []), out


async def test_a_scan_store_that_fails_is_only_a_warning(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    token = await linked_user(stack)

    def broken(sub: str) -> dict:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(stack.gw.decks, "guessed_names", broken)
    p = await _proposed(stack, token, [_add("Opt")])
    assert p["state"] == "pending" and stack.h.db.get_proposal(p["proposal_id"], SUB)
    assert any(r.levelno >= logging.WARNING and "scan" in r.getMessage() for r in caplog.records)


async def test_a_card_approving_a_formatting_change_is_told_where_formatting_shows(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    stack.ark.decks[42]["description"] = FORMATTED
    new = rich_text(FORMATTED).replace("Great", "Fun")
    args = {"deck_id": "42", "details": {"description": new}}
    p = structured(await call(stack.h, token, "propose_deck_details", args))
    press = {"proposal_id": p["proposal_id"], "approval": "stale", "decision": "approve"}
    out = structured(await call(stack.h, token, "confirm_proposal", press))
    assert out["ok"] is False and out["error"] == "browser_required", out
    assert "formatting" in out["message"] and "only the review page shows" in out["message"], out
    assert stack.ark.decks[42]["description"] == FORMATTED


async def test_an_interrupted_deck_that_cannot_be_read_is_read_again_next_round(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    pid = await _propose(h, token, ONE)
    out, release = _hang(ark, method="PATCH", path="/decks/42/modifyCards")
    task = await _start_apply(stack, token, pid, out)
    gone = _crash(stack)
    try:
        assert h.db.fail_interrupted_applies() == 1
        ark.fail_deck_reads = True
        assert await stack.gw.decks.read_back_interrupted() == 0
        ark.fail_deck_reads = False
        assert await stack.gw.decks.read_back_interrupted() == 1
        assert h.db.get_proposal(pid, SUB)["state"] == "applied"
    finally:
        await _end(stack, task, release, gone)


async def test_one_bad_round_never_ends_reading_back_interrupted_changes(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    decks = stack.gw.decks
    second = asyncio.Event()
    rounds = 0

    async def bad_then_good() -> int:
        nonlocal rounds
        rounds += 1
        if rounds == 1:
            raise RuntimeError("surprise")
        second.set()
        return 0

    monkeypatch.setattr(decks, "read_back_interrupted", bad_then_good)
    loop = asyncio.ensure_future(decks.read_back_loop(every=0.01))
    try:
        await asyncio.wait(
            {loop, asyncio.ensure_future(second.wait())}, timeout=10, return_when="FIRST_COMPLETED"
        )
        assert second.is_set() and not loop.done()
    finally:
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)


async def test_one_bad_pass_never_ends_the_queued_copy_deletes(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    decks = stack.gw.decks
    second = asyncio.Event()
    passes = 0

    async def bad_then_good() -> None:
        nonlocal passes
        passes += 1
        if passes == 1:
            raise RuntimeError("surprise")
        second.set()

    monkeypatch.setattr(decks, "delete_one_queued_backup", bad_then_good)
    monkeypatch.setattr(decks_mod, "BACKUP_DELETE_EVERY", 0.01)
    loop = asyncio.ensure_future(decks.backup_delete_loop())
    try:
        await asyncio.wait(
            {loop, asyncio.ensure_future(second.wait())}, timeout=10, return_when="FIRST_COMPLETED"
        )
        assert second.is_set() and not loop.done()
    finally:
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)


async def test_an_apply_cancelled_while_it_waits_for_the_deck_is_not_left_applying(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0.05)
    first = await _proposed(stack, token, [_add("Opt")])
    second = await _proposed(stack, token, [_add("Delver of Secrets")])
    out, release = _hang(ark, method="PATCH", path="/decks/42/modifyCards")
    await call(h, token, "apply_proposal", {"proposal_id": first["proposal_id"]})
    await asyncio.wait_for(out.wait(), 30)
    waiting = structured(await call(h, token, "apply_proposal", {"proposal_id": second["proposal_id"]}))
    assert waiting["state"] == "applying", waiting
    try:
        await stack.gw.decks.aclose(grace=0.05)
        row = h.db.get_proposal(second["proposal_id"], SUB)
        assert row["state"] == "failed" and row["result"]["error"] == "interrupted", row
    finally:
        release.set()


def _down_once_after(stack: Stack, path: str) -> dict[str, bool]:
    orig = stack.ark.transport.handler
    seen = {"written": False, "read_failed": False}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and path in req.url.path:
            seen["written"] = True
            return httpx.Response(503, json={"detail": "down"})
        if seen["written"] and not seen["read_failed"] and req.url.path.endswith("/decks/42/"):
            seen["read_failed"] = True
            return httpx.Response(503, json={"detail": "down"})
        return orig(req)

    stack.ark.transport.handler = handler
    return seen


async def test_a_failed_write_shown_not_to_have_landed_by_a_later_read_waits_again(
    stack: Stack,
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    pid = await _propose(h, token, ONE)
    seen = _down_once_after(stack, "/decks/42/modifyCards")
    out = await press_approve(h, token, pid)
    row = h.db.get_proposal(pid, SUB)
    assert seen["read_failed"], out
    assert row["state"] == "pending" and row["result"]["try_again"] is True, row


async def test_details_read_back_unchanged_are_not_counted_and_the_change_waits_again(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    args = {"deck_id": "42", "details": {"name": "Renamed by the assistant"}}
    p = structured(await call(h, token, "propose_deck_details", args))
    before = ark.decks[42]["name"]
    orig = ark.transport.handler

    def lost(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/decks/42/" in req.url.path:
            raise httpx.ReadTimeout("no answer", request=req)
        return orig(req)

    ark.transport.handler = lost
    await press_approve(h, token, p["proposal_id"])
    row = h.db.get_proposal(p["proposal_id"], SUB)
    assert ark.decks[42]["name"] == before
    assert row["state"] == "pending" and row["result"]["try_again"] is True, row


async def test_a_busy_database_is_retried_until_the_apply_is_recorded(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    pid = await _propose(h, token, ONE)
    real = h.db.finish_proposal
    busy: list[str] = []

    def locked_twice(proposal_id: str, **kw: object) -> object:
        if kw.get("state") == "applied" and len(busy) < 2:
            busy.append(proposal_id)
            raise sqlite3.OperationalError("database is locked")
        return real(proposal_id, **kw)

    monkeypatch.setattr(h.db, "finish_proposal", locked_twice)
    await call(h, token, "apply_proposal", {"proposal_id": pid})
    await stack.gw.decks.wait_applied(pid)
    assert busy == [pid, pid]
    assert h.db.get_proposal(pid, SUB)["state"] == "applied"


async def test_a_color_tag_list_that_cannot_be_read_keeps_the_default_grey(stack: Stack) -> None:
    token = await linked_user(stack)
    orig = stack.ark.transport.handler
    asked: list[str] = []

    def no_tags(req: httpx.Request) -> httpx.Response:
        if "colorTags" in req.url.path:
            asked.append(req.url.path)
            return httpx.Response(500, json={"detail": "down"})
        return orig(req)

    stack.ark.transport.handler = no_tags
    change = {"action": "set_label", "name": "Sol Ring", "label": "Cut"}
    p = await _proposed(stack, token, [change])
    assert asked and "color tag no tag -> Cut (#656565)" in p["diff"], p


async def test_the_next_change_of_a_selection_makes_its_own_copy_once_the_shared_one_is_deleted(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    first = await _proposed(stack, token, [_add("Opt")])
    second = await _proposed(stack, token, [_add("Delver of Secrets")])
    orig = ark.transport.handler
    refused: list[str] = []

    def down_once(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/decks/42/modifyCards" in req.url.path and not refused:
            refused.append(req.url.path)
            return httpx.Response(503, json={"detail": "down"})
        return orig(req)

    ark.transport.handler = down_once
    decks = stack.gw.decks
    reset = current_client.set(BROWSER_CLIENT)
    try:
        run = decks.apply_selection(SUB, [first["proposal_id"], second["proposal_id"]], via="review_page")
        await decks.batches.wait(run["batch_id"], 30)
    finally:
        current_client.reset(reset)
    assert len(run["not_sent"]) == 1 and len(run["applied"]) == 1, run
    assert len(ark.deleted) == 1, ark.deleted
    result = h.db.get_proposal(run["applied"][0]["proposal_id"], SUB)["result"]
    assert result.get("backup_deck_id") and int(result["backup_deck_id"]) in ark.decks, result
    assert int(result["backup_deck_id"]) not in ark.deleted


@pytest.mark.parametrize("stack_options", [AUTO.but(scryfall=True)])
async def test_a_failed_bulk_lookup_never_refuses_a_new_deck(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    args = {"name": "Brew", "cards": [{"name": "Sol Ring", "quantity": 1}]}
    p = structured(await call(h, token, "propose_new_deck", args))
    orig = ark.transport.handler
    bulk: list[str] = []

    def no_bulk(req: httpx.Request) -> httpx.Response:
        if "uids" in req.url.params:
            bulk.append(req.url.params["uids"])
            return httpx.Response(500, json={"detail": "down"})
        return orig(req)

    ark.transport.handler = no_bulk
    out = await press_approve(h, token, p["proposal_id"])
    assert bulk, out
    assert out["state"] == "applied", out


async def test_a_combined_change_still_waits_for_what_its_parts_depended_on(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    base = await _proposed(stack, token, [_add("Opt")])
    top = await _proposed(stack, token, [_add("Arcane Signet")], depends_on=[base["proposal_id"]])
    other = await _proposed(stack, token, [_add("Swamp")])
    parts = {"proposal_ids": [top["proposal_id"], other["proposal_id"]]}
    comb = structured(await call(h, token, "combine_proposals", parts))
    assert comb["ok"], comb
    await _set_mode(h, "auto")
    got = structured(await call(h, token, "get_proposal", {"proposal_id": comb["proposal_id"]}))
    assert got["assistant_may_apply"] is False, got
    assert got["press_reason"] == f"waits for #{base['board_no']}, which is not applied", got


async def test_a_folder_with_more_pages_than_are_read_cannot_be_deleted(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    decks = stack.gw.decks
    stack.ark.folder_page_size = 1
    stack.ark.packages[ids["precons"]] = [{"id": 900 + n, "name": f"Box {n}"} for n in range(60)]
    with pytest.raises(DeckError) as err:
        await decks.folder_contents(SUB, ids["precons"])
    assert err.value.kind == "unavailable" and "can't be deleted" in str(err.value)
    assert stack.ark.folder_deletes == []


async def test_an_apply_that_could_not_reach_archidekt_waits_again(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    pid = await _propose(h, token, ONE)
    orig = ark.transport.handler

    def unreachable(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "modifyCards" in req.url.path:
            raise httpx.ConnectError("refused", request=req)
        return orig(req)

    ark.transport.handler = unreachable
    await press_approve(h, token, pid)
    row = h.db.get_proposal(pid, SUB)
    assert row["state"] == "pending" and row["result"]["error"] == "unavailable", row
    assert row["result"]["try_again"] is True


async def test_when_the_read_after_fails_too_the_writes_failure_is_the_one_reported(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    pid = await _propose(h, token, ONE)
    orig = ark.transport.handler
    wrote: list[str] = []

    def lost_then_gone(req: httpx.Request) -> httpx.Response:
        if wrote and req.url.path.endswith("/decks/42/"):
            return httpx.Response(404, json={"detail": "Not found."})
        resp = orig(req)
        if req.method == "PATCH" and "modifyCards" in req.url.path:
            wrote.append(req.url.path)
            raise httpx.ReadTimeout("no answer", request=req)
        return resp

    ark.transport.handler = lost_then_gone
    out = await press_approve(h, token, pid)
    row = h.db.get_proposal(pid, SUB)
    assert row["result"]["error"] == "unavailable", (out, row)
    assert "didn't answer in time" in row["result"]["detail"], row


async def test_a_printing_change_that_makes_a_new_row_counts_as_made(stack: Stack) -> None:
    b = await linked(stack)
    try:
        ark = stack.ark
        row = next(c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring")
        change = {
            "action": "set_printing",
            "card_name": "Sol Ring",
            "set_code": "sld",
            "collector_number": "1075",
            "relation_id": row["id"],
        }
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [change]})
        got = r.json()
        assert r.status_code == 201 and got["ok"] is True and got["stale"] is False, r.text
        after = [c for c in ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring"]
        assert [c["id"] for c in after] != [row["id"]] and _qty(ark, "Sol Ring") == 1
    finally:
        await b.aclose()


async def test_the_not_a_deck_refusal_names_no_parameter_since_every_tool_shares_it(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    out = structured(await call(stack.h, token, "get_deck", {"deck_ref": "not a deck"}))
    assert out["ok"] is False and "archidekt.com link" in out["message"], out
    assert "deck_id" not in out["message"] and "deck_ref" not in out["message"], out


@pytest.mark.parametrize("length", [1, 4000, 4300, 4301, 5000])
def test_nothing_taken_for_a_number_is_longer_than_python_will_convert(length: int) -> None:
    text = "9" * length
    if is_digits(text):
        assert int(text) > 0
    else:
        assert length > 100


async def test_the_edhplay_button_opens_my_decks_where_its_import_starts(stack: Stack) -> None:
    b = await linked(stack)
    try:
        page = (await b.http.get("/decks/42")).text
    finally:
        await b.aclose()
    tag = next(t for t in page.split("<") if "data-edhplay " in t)
    link = httpx.URL(tag.split("href='", 1)[1].split("'", 1)[0])
    assert (link.host, link.path) == ("edhplay.com", "/decks"), tag
