from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.approve import APPROVAL_SET_META_KEY
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decks import Change, DeckError, DeckService

from .conftest import Harness, Stack
from .test_app_signin import client, harness, leg_token, pair
from .test_approval_modes import _set_mode
from .test_archidekt_turns import _Gated, _service
from .test_deck_categories import _give_categories
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_move_delete import _setup
from .test_track_a_changed_by import _propose

SUB = "user-1"
__all__ = ["harness"]


def _svc(stack: Stack) -> DeckService:
    return stack.h.app.state.gateway.decks


def _size(actual: int, ok: bool) -> dict[str, Any]:
    return {"deck_size": {"ok": ok, "actual": actual, "expected": 100}}


def test_a_deck_already_the_wrong_size_is_not_reported_as_newly_broken() -> None:
    assert decks_mod._new_problems(_size(100, True), _size(101, False))
    assert decks_mod._new_problems(_size(99, False), _size(98, False)) == []


@pytest.mark.parametrize("cards", [["Sol Ring"], []], ids=["named card", "deck size"])
def test_a_side_row_is_never_blamed_for_breaking_the_deck(cards: list[str]) -> None:
    rows = [
        {"kind": "add", "name": "Sol Ring", "zone": "side"},
        {"kind": "add", "name": "Sol Ring", "zone": "main"},
    ]
    side, main = decks_mod.mark_breaks(rows, [{"problem": "broken", "cards": cards}])
    assert "breaks" not in side
    assert main["breaks"] == ["broken"]


def test_a_row_the_deck_already_had_keeps_its_own_tag_without_a_warning() -> None:
    def row(relation: int, label: str) -> SimpleNamespace:
        return SimpleNamespace(relation_id=relation, name="Sol Ring", label=label, quantity=1)

    add = Change(action="add", card_name="Sol Ring", quantity=1, label="Tech,#00ff00")
    old = [row(1, "Old,#ff0000")]
    before = SimpleNamespace(cards=old, cards_in=lambda zone: old)
    now = [row(1, "Old,#ff0000"), row(2, "Tech,#00ff00")]
    after = SimpleNamespace(cards=now, cards_in=lambda zone: now)
    assert decks_mod.label_mismatches([add], before, after) == []


@pytest.mark.parametrize("flag", [True, False])
def test_a_custom_rows_own_settings_go_back_unchanged_with_a_new_count(flag: bool) -> None:
    row = SimpleNamespace(
        relation_id=3001,
        quantity=1,
        modifier="Foil",
        custom_cmc=4,
        companion=flag,
        flipped_default=flag,
        label="Tech,#00ff00",
    )
    plan = {"action": "set_quantity", "custom_card_id": 41, "quantity": 3, "categories": ["Ramp"]}
    sent = decks_mod.custom_card_entry(plan, row)["modifications"]
    assert sent == {
        "quantity": 3,
        "modifier": "Foil",
        "customCmc": 4,
        "companion": flag,
        "flippedDefault": flag,
        "label": "Tech,#00ff00",
    }


async def test_a_write_by_nobody_known_forgets_every_members_short_reads(stack: Stack) -> None:
    svc = _svc(stack)
    reads: list[str] = []

    async def read(sub: str) -> None:
        async def fetch() -> int:
            reads.append(sub)
            return 1

        await svc.short_reads.get(sub, ("forum",), fetch)

    for sub in ("user-1", "user-2", "user-1", "user-2"):
        await read(sub)
    assert reads == ["user-1", "user-2"]
    for listener in svc.client.write_listeners:
        listener("/decks/42/modifyCards/")
    await read("user-1")
    await read("user-2")
    assert reads == ["user-1", "user-2", "user-1", "user-2"]


async def test_a_slot_handed_to_a_waiter_that_gave_up_reaches_the_next_one_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _service(tmp_path, _Gated())
    monkeypatch.setattr(svc, "max_archidekt_per_user", 1)
    finish, release = asyncio.Event(), asyncio.Event()
    entered: list[str] = []

    async def hold(who: str) -> None:
        async with svc.archidekt_slot("alice"):
            entered.append(who)
            await release.wait()

    async def first_then_the_second_gives_up() -> None:
        async with svc.archidekt_slot("alice"):
            await finish.wait()
        gone.cancel()

    first = asyncio.create_task(first_then_the_second_gives_up())
    await asyncio.sleep(0)
    gone = asyncio.create_task(hold("gone"))
    nxt = asyncio.create_task(hold("next"))
    await asyncio.sleep(0.01)
    assert entered == []
    finish.set()
    await first
    with pytest.raises(asyncio.CancelledError):
        await gone
    await asyncio.sleep(0.01)
    assert entered == ["next"]
    release.set()
    await asyncio.wait_for(nxt, 0.1)


async def test_a_failed_archidekt_sign_in_never_records_the_name_that_was_tried(stack: Stack) -> None:
    svc = _svc(stack)
    with pytest.raises(DeckError):
        await svc.link(SUB, "Mistyped-Login-Name", "wrong")
    events = svc.db.audit_for_user(SUB)
    assert any(e["event"] == "archidekt_link_failed" for e in events)
    assert "Mistyped-Login-Name" not in json.dumps(events)


async def test_a_folder_delete_whose_session_refresh_failed_says_nothing_was_deleted(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)
    real = stack.ark.transport.handler

    def session_dies_at_the_delete(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/rest-auth/token/refresh/":
            return httpx.Response(503, json={"detail": "down"})
        if request.method != "GET" and "folder" in request.url.path.lower():
            stack.ark.expire_access_tokens()
        return real(request)

    monkeypatch.setattr(stack.ark.transport, "handler", session_dies_at_the_delete)
    with pytest.raises(DeckError) as exc:
        await svc.delete_folder(SUB, ids["precons"], "Precons", {"decks": 1, "packages": 1, "folders": 0})
    assert "Nothing was deleted." in str(exc.value), str(exc.value)
    assert stack.ark.folder_deletes == []


async def test_the_last_deck_list_is_answered_without_asking_archidekt(stack: Stack) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    assert await svc.list_decks_quick(SUB, wait=5)
    svc.folder_trees.forget(SUB)
    before = len(stack.ark.calls)
    assert svc.last_deck_list(SUB)
    await asyncio.sleep(0.05)
    assert stack.ark.calls[before:] == []


async def test_a_copy_recorded_for_another_deck_is_not_listed_for_a_deck_of_the_same_name(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _svc(stack)

    async def rows(sub: str, **_: object) -> list[dict[str, Any]]:
        return [
            {"id": "42", "name": "Twin"},
            {"id": "100", "name": "Twin (backup a)", "backup": True, "backup_of": "43"},
            {"id": "101", "name": "Twin (backup b)", "backup": True, "backup_of": "42"},
            {"id": "102", "name": "Twin (backup c)", "backup": True},
        ]

    monkeypatch.setattr(svc, "_deck_rows", rows)
    assert [d["id"] for d in await svc.backup_copies(SUB, deck_id="42")] == ["101", "102"]


async def test_the_dropped_link_notice_never_lands_on_the_shared_copy_of_a_deck(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    shared = parse_deck({"id": 42, "name": "D", "cards": [], "updatedAt": "x"})
    before = shared.link_notice

    async def dropped(sub: str, deck_id: str) -> None:
        svc.db.revoke_link(sub)
        raise DeckError("not_linked", "Link it again.")

    async def cached(*_: object, **__: object) -> object:
        return shared

    monkeypatch.setattr(svc, "get_deck", dropped)
    monkeypatch.setattr(svc.client, "get_deck", cached)
    got = await svc.get_any_deck(SUB, "42")
    assert got.link_notice == "Link it again."
    assert shared.link_notice == before


async def test_a_deck_page_shown_twice_while_archidekt_is_slow_is_read_again_only_once(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    monkeypatch.setattr(svc, "page_deck_seconds", 0.02)
    await svc.page_deck_view(SUB, "42")
    release = asyncio.Event()
    started: list[str] = []

    async def slow(sub: str, deck_ref: str, **_: object) -> None:
        started.append(deck_ref)
        await release.wait()
        raise DeckError("unavailable", "down")

    monkeypatch.setattr(svc, "get_any_deck", slow)
    await asyncio.sleep(0.03)
    await svc.page_deck_view(SUB, "42")
    await asyncio.sleep(0)
    await svc.page_deck_view(SUB, "42")
    await asyncio.sleep(0.01)
    release.set()
    await svc.page_check(SUB, "42", wait=1)
    assert started == ["42"]


@pytest.mark.parametrize(
    ("kind", "stays"),
    [("unavailable", True), ("rate_limited", True), ("not_found", False), ("forbidden", False)],
)
async def test_the_deck_on_show_outlives_an_outage_but_not_a_deck_gone_or_private(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, kind: str, stays: bool
) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    monkeypatch.setattr(svc, "page_deck_seconds", 0.02)
    first, _how = await svc.page_deck_view(SUB, "42")

    async def refuse(*_: object, **__: object) -> None:
        raise DeckError(kind, "no")

    monkeypatch.setattr(svc, "get_any_deck", refuse)
    await asyncio.sleep(0.03)
    await svc.page_deck_view(SUB, "42")
    assert await svc.page_check(SUB, "42", wait=1) == {"changed": False, "failed": True}
    if stays:
        again, how = await svc.page_deck_view(SUB, "42")
        assert again.name == first.name and how["checking"]
    else:
        with pytest.raises(DeckError):
            await svc.page_deck_view(SUB, "42")


async def test_a_research_tool_is_given_double_faced_cards_by_their_front_face(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = _svc(stack)
    deck = SimpleNamespace(id="42", cards=[object()], is_commander=lambda c: True)

    async def read(sub: str, deck_ref: str) -> object:
        return deck

    monkeypatch.setattr(svc, "get_any_deck", read)
    monkeypatch.setattr(decks_mod, "deck_to_text", lambda d: "1 Fire // Ice\n1 Sol Ring")
    assert await svc.research_deck_text(SUB, "42") == "1 Fire\n1 Sol Ring"


@pytest.mark.parametrize("tool", ["propose_deck_changes", "check_new_deck"])
async def test_one_failed_card_lookup_stops_the_rest_and_leaves_them_unchecked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, tool: str
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    names = ["Card One", "Card Two", "Card Three"]

    async def cannot_judge(asked: list[str]) -> dict[str, None]:
        return dict.fromkeys(asked)

    monkeypatch.setattr(_svc(stack), "known_cards", cannot_judge)
    looked: list[str] = []
    real = stack.ark.transport.handler

    def card_search_down(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/cards/v2/":
            looked.append(request.url.params.get("name", ""))
            return httpx.Response(503, json={"detail": "down"})
        return real(request)

    monkeypatch.setattr(stack.ark.transport, "handler", card_search_down)
    if tool == "check_new_deck":
        args = {"name": "Brew", "cards": [{"name": n, "quantity": 1} for n in names]}
    else:
        args = {"deck_id": "42", "changes": [{"action": "add", "card_name": n} for n in names]}
    out = structured(await call(stack.h, token, tool, args))
    assert set(looked) == {"Card One"}, (looked, out)
    if tool == "check_new_deck":
        assert "Couldn't check that “Card One”, “Card Two”, “Card Three” are cards." in out["warnings"], out
    else:
        assert sorted(out["unchecked_names"]) == sorted(names), out


async def test_a_backup_copy_deleted_after_the_apply_is_seen_on_the_next_view(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    svc = _svc(stack)
    pid = structured(await call(stack.h, token, "propose_delete_deck", {"deck_id": "42"}))["proposal_id"]
    assert svc.db.claim_proposal(pid, SUB)
    svc.db.finish_proposal(pid, state="applied", result={"backup_deck_id": "100"})
    gone = [False]
    monkeypatch.setattr(svc, "backup_gone", lambda sub, backup_id: gone[0])
    there = svc.describe(SUB, pid)["applied_text"]
    gone[0] = True
    after = svc.describe(SUB, pid)["applied_text"]
    assert "backup copy" in there and "backup copy" not in after, (there, after)


@pytest.mark.parametrize("left", ["applying", "may have changed", "rejected"])
async def test_a_new_proposal_is_suggested_only_when_nothing_can_be_made_twice(
    stack: Stack, left: str
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = structured(await _propose(stack.h, token, "Opt"))["proposal_id"]
    db = _svc(stack).db
    if left == "rejected":
        _svc(stack).reject(SUB, pid)
    else:
        assert db.claim_proposal(pid, SUB)
    if left == "may have changed":
        db.finish_proposal(pid, state="failed", result={"error": "unavailable", "answer_lost": True})
    args = {"proposal_id": pid, "version": 1, "changes": [{"action": "add", "card_name": "Swamp"}]}
    said = structured(await call(stack.h, token, "amend_proposal", args))["message"]
    assert ("ask for a new proposal if" in said) is (left == "rejected"), said
    assert ("don't ask for it again or make a new proposal" in said) is (left == "applying"), said
    assert ("check the deck before asking" in said) is (left == "may have changed"), said
    if left == "applying":
        seen = structured(await call(stack.h, token, "proposal_status", {"proposal_id": pid}))
        assert "Do not apply it again or make a new proposal." in str(seen), seen


async def test_waiting_new_decks_are_counted_together_in_one_message(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    for name in ("Fresh One", "Fresh Two"):
        p = structured(await call(stack.h, token, "propose_new_deck", {"name": name, "cards": []}))
        assert p["state"] == "pending", p
    waiting = _svc(stack).waiting_by_deck(SUB)
    assert list(waiting) == ["new"] and waiting["new"][1] == 2


@pytest.mark.parametrize(("offered", "said"), [(1, False), (2, True)])
async def test_left_out_changes_are_mentioned_only_where_apply_all_is_offered(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, offered: int, said: bool
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    made = [structured(await _propose(stack.h, token, n)) for n in ("Opt", "Swamp", "Ponder")]
    svc = _svc(stack)
    inside = {p["proposal_id"] for p in made[:offered]}
    monkeypatch.setattr(svc, "in_apply_all", lambda sub, row: row["id"] in inside)
    res = await call(stack.h, token, "show_waiting_changes", {"deck_id": "42"})
    info = structured(res)
    assert (APPROVAL_SET_META_KEY in res["_meta"]) is said
    assert ("left_out" in info) is said
    assert any(x.get("not_in_apply_all") for x in info["waiting"]) is said


@pytest.mark.parametrize(("others_skipped", "backup"), [(True, False), (False, None)])
async def test_undo_makes_no_backup_copy_only_when_every_undone_change_made_none(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, others_skipped: bool, backup: bool | None
) -> None:
    svc = _svc(stack)
    sent: list[bool | None] = []

    def saved(result: dict[str, Any]) -> dict[str, Any]:
        return {
            "state": "applied",
            "created_by_client": decks_mod.BROWSER_CLIENT,
            "snapshot_id": "s1",
            "result": result,
        }

    skipped = saved({"archidekt_backup": "skipped"})
    stored = {"a": skipped, "b": skipped if others_skipped else saved({"archidekt_backup": "made"})}

    async def propose(sub: str, snapshot_id: str) -> dict[str, str]:
        return {"proposal_id": "p9"}

    async def apply(sub: str, pid: str, *, via: str, archidekt_backup: bool | None) -> dict[str, Any]:
        sent.append(archidekt_backup)
        return {}

    monkeypatch.setattr(svc.db, "get_proposal", lambda pid, sub: stored[pid])
    monkeypatch.setattr(svc, "propose_restore", propose)
    monkeypatch.setattr(svc, "apply", apply)
    await svc.undo(SUB, "s1", applied=["a", "b"])
    assert sent == [backup]


async def test_a_printing_that_does_not_exist_is_refused_before_anything_is_sent(stack: Stack) -> None:
    token = await linked_user(stack)
    change = {"action": "set_printing", "card_name": "Sol Ring", "set_code": "zzz", "collector_number": "999"}
    made = structured(
        await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change]})
    )
    before = len(stack.ark.calls)
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": made["proposal_id"]}))
    assert out["ok"] is False and out["error"] == "not_found", out
    assert all(method == "GET" for method, _path in stack.ark.calls[before:])


async def test_a_details_change_never_moves_a_deck_into_the_backup_folder(stack: Stack) -> None:
    token = await linked_user(stack)
    _setup(stack)
    folder = _svc(stack).settings.archidekt_backup_folder
    args = {"deck_id": "42", "details": {"folder": folder}}
    out = structured(await call(stack.h, token, "propose_deck_details", args))
    assert out["ok"] is False and out["message"].startswith("No folder is called"), out


@pytest.mark.parametrize(("status", "none_changed"), [(502, False), (400, True)])
async def test_an_unanswered_category_write_never_says_no_category_was_changed(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, status: int, none_changed: bool
) -> None:
    token = await linked_user(stack)
    _give_categories(stack.ark)
    await _set_mode(stack.h, "auto")
    change = {"deck_id": "42", "changes": [{"category": "Ramp", "rename_to": "Mana"}]}
    p = structured(await call(stack.h, token, "propose_deck_categories", change))
    real = stack.ark.transport.handler
    sent: list[str] = []

    def failing(request: httpx.Request) -> httpx.Response:
        if request.method != "GET" and "categor" in request.url.path.lower():
            sent.append(request.url.path)
            return httpx.Response(status, json={"detail": "no"})
        return real(request)

    monkeypatch.setattr(stack.ark.transport, "handler", failing)
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert sent and out["ok"] is False, out
    assert ("No category was changed" in out["message"]) is none_changed, out["message"]


async def test_nothing_goes_into_a_subfolder_of_a_folder_being_deleted(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)
    real = svc.client.delete_folders
    refused: list[str] = []

    async def meanwhile(token: str, folder_ids: list[int]) -> Any:
        with pytest.raises(DeckError) as exc:
            await svc.move_deck(SUB, "202", ids["precons"])
        refused.append(str(exc.value))
        return await real(token, folder_ids)

    monkeypatch.setattr(svc.client, "delete_folders", meanwhile)
    shown = {"decks": 3, "packages": 1, "folders": 2}
    await svc.delete_folder(SUB, ids["commander"], "Commander", shown)
    assert len(refused) == 1 and "being deleted" in refused[0], refused


@pytest.mark.parametrize("arrives", ["package", "folder"])
async def test_a_package_or_folder_arriving_during_the_snapshots_stops_the_delete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, arrives: str
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    svc = _svc(stack)
    real = stack.ark.transport.handler
    came: list[str] = []

    def more_arrives_as_a_deck_is_read(request: httpx.Request) -> httpx.Response:
        answer = real(request)
        if not came and request.method == "GET" and re.fullmatch(r"/api/decks/\d+/", request.url.path):
            came.append(request.url.path)
            if arrives == "package":
                stack.ark.packages[ids["precons"]].append({"id": 901, "name": "Late package"})
            else:
                stack.ark.folders["alice"].append(
                    {"id": 506, "name": "Late folder", "private": False, "parent": ids["precons"]}
                )
        return answer

    monkeypatch.setattr(stack.ark.transport, "handler", more_arrives_as_a_deck_is_read)
    with pytest.raises(DeckError) as exc:
        await svc.delete_folder(SUB, ids["precons"], "Precons", {"decks": 1, "packages": 1, "folders": 0})
    assert came and exc.value.kind == "changed"
    assert stack.ark.folder_deletes == []


@pytest.mark.parametrize("action", ["cancel", "continue"])
async def test_a_stopped_app_sign_in_offers_no_website_sign_in(harness: Harness, action: str) -> None:
    _verifier, challenge = pair()
    async with client(harness) as browser:
        page = await browser.get("/login", params={"next": "/decks", "app_challenge": challenge})
        token = leg_token(page) if action == "cancel" else "x" * 43
        done = await browser.post("/login", data={"leg": token, "action": action})
        assert "<h1>Sign-in canceled</h1>" in done.text
        assert "href='/login" not in done.text and 'href="/login' not in done.text
