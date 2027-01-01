from __future__ import annotations

import asyncio
import contextvars
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway.archidekt import ArchidektError
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckError, DeckService

from .conftest import AUTO, Stack, make_settings
from .fake_archidekt import to_deck_json
from .test_approval_modes import SHIPPED, _set_mode
from .test_deck_custom_cards import _rows as _custom_rows
from .test_deck_custom_cards import _seed
from .test_decks_and_proxy import Browser, call, linked_user, structured

SUB = "user-1"


def _options(**settings: Any) -> Any:
    return AUTO.but(settings={**AUTO.settings, **settings})


def _svc(stack: Stack) -> DeckService:
    return stack.gw.decks


async def _tool(stack: Stack, token: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return structured(await call(stack.h, token, name, args))


async def _propose(stack: Stack, token: str, changes: list[dict[str, Any]]) -> dict[str, Any]:
    args = {"deck_id": "42", "changes": changes, "separate": True}
    return await _tool(stack, token, "propose_deck_changes", args)


def _wrap_ark(stack: Stack, answer: Any) -> None:
    ark = stack.ark

    def handle(request: httpx.Request) -> httpx.Response:
        return answer(request) or ark.handle(request)

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def test_unlinking_leaves_no_last_read_deck_to_show(stack: Stack) -> None:
    await linked_user(stack)
    await _svc(stack).page_deck(SUB, "42")
    _svc(stack).unlink(SUB)
    _wrap_ark(stack, lambda request: httpx.Response(503))
    with pytest.raises(DeckError) as err:
        await _svc(stack).page_deck_view(SUB, "42")
    assert err.value.kind == "unavailable"


async def test_the_last_read_deck_survives_a_write_for_when_archidekt_cannot_be_asked(
    stack: Stack,
) -> None:
    await linked_user(stack)
    await _svc(stack).page_deck(SUB, "42")
    with pytest.raises(ArchidektError):
        await _svc(stack).client.create_folder("stale-token", "Shelf", 1)
    _wrap_ark(stack, lambda request: httpx.Response(503))
    deck, how = await _svc(stack).page_deck_view(SUB, "42")
    assert deck.id == "42" and how["held_at"] > 0 and how["refused"].kind == "unavailable"


async def test_a_task_holding_the_members_slot_takes_no_second_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    svc = DeckService(make_settings(tmp_path), Database(tmp_path / "t.sqlite"), object())
    monkeypatch.setattr(svc, "max_archidekt_per_user", 1)
    async with svc.archidekt_slot("alice"):
        async with svc.archidekt_slot("alice", wait=0):
            pass
        with pytest.raises(DeckError):
            await asyncio.create_task(_take(svc), context=contextvars.Context())


async def _take(svc: DeckService) -> None:
    async with svc.archidekt_slot("alice", wait=0):
        pass


@pytest.mark.parametrize("stack_options", [_options(required_group="mtg-users")])
async def test_a_member_who_loses_the_group_during_sign_in_has_nothing_stored(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Browser(stack.h)
    await b.login()
    client = _svc(stack).client
    login = client.login

    async def slow_sign_in(*args: Any, **kwargs: Any) -> Any:
        session = await login(*args, **kwargs)
        stack.h.db.upsert_user(SUB, email=None, name=None, preferred_username=None, groups=["elsewhere"])
        return session

    monkeypatch.setattr(client, "login", slow_sign_in)
    with pytest.raises(DeckError) as err:
        await _svc(stack).link(SUB, "alice", "pw-alice")
    assert err.value.kind == "forbidden" and stack.h.db.get_link(SUB) is None
    await b.aclose()


async def test_a_members_write_makes_only_their_own_kept_reads_stale(stack: Stack) -> None:
    token = await linked_user(stack)
    svc = _svc(stack)
    reads = 0

    async def fetch() -> int:
        nonlocal reads
        reads += 1
        return reads

    assert await svc.short_reads.get("someone-else", ("k",), fetch) == 1
    await svc.list_decks(SUB)
    assert svc.deck_lists.peek(SUB)[1] == "fresh"
    proposal = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    done = await _tool(stack, token, "apply_proposal", {"proposal_id": proposal["proposal_id"]})
    assert done["ok"], done
    assert svc.deck_lists.peek(SUB)[1] == "miss"
    assert await svc.short_reads.get("someone-else", ("k",), fetch) == 1


async def test_archidekts_http_status_never_takes_the_place_of_a_proposals_status(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)

    async def odd(*_a: Any, **_k: Any) -> Any:
        raise ArchidektError("contract", "Archidekt answered with something else.", status=418)

    monkeypatch.setattr(_svc(stack).client, "get_deck", odd)
    out = await _tool(stack, token, "get_deck", {"deck_ref": "42"})
    assert out["ok"] is False and out["error"] == "contract", out
    assert "status" not in out, out


async def test_a_background_sync_read_does_not_count_as_the_member_using_the_link(stack: Stack) -> None:
    await linked_user(stack)
    db = stack.h.db
    assert db.get_link(SUB)["last_used_at"] is None
    await _svc(stack).sync_read_deck(SUB, "42")
    assert db.get_link(SUB)["last_used_at"] is None
    await _svc(stack).get_deck(SUB, "42")
    assert db.get_link(SUB)["last_used_at"] is not None


async def test_an_app_that_names_itself_browser_is_still_logged_as_an_app(stack: Stack) -> None:
    await linked_user(stack)
    client = await stack.h.register(client_name="browser")
    token = (await stack.h.tokens_for(client))["access_token"]
    out = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    assert out["ok"], out
    rows = stack.h.db.audit_for_user(SUB, 50)
    origins = [r["detail"]["origin"] for r in rows if r["event"] == "proposal_created"]
    assert origins == ["app"]


async def test_a_member_whose_link_is_revoked_gets_no_kept_deck_list(stack: Stack) -> None:
    await linked_user(stack)
    assert await _svc(stack).list_decks(SUB)
    stack.h.db.revoke_link(SUB)
    with pytest.raises(DeckError) as err:
        await _svc(stack).list_decks(SUB)
    assert err.value.kind == "not_linked"


async def test_a_deck_list_of_unknown_origin_is_not_called_complete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    client = _svc(stack).client
    real = client.list_decks

    async def bare(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return list(await real(*args, **kwargs))

    monkeypatch.setattr(client, "list_decks", bare)
    rows = await _svc(stack).list_decks(SUB)
    assert rows and rows.complete is False


async def test_the_folder_tree_as_last_read_still_hides_backups_when_it_cannot_be_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc, ark = _svc(stack), stack.ark
    ark.decks[77] = to_deck_json([], deck_id=77, name="Old list", owner="alice")
    ark.users["alice"]["decks"].append(77)
    ark.folders["alice"] = [{"id": 5001, "name": svc.settings.archidekt_backup_folder, "private": True}]
    ark.deck_folder[77] = 5001
    real_row = ark._listing_row

    def row(d: dict[str, Any]) -> dict[str, Any]:
        out = real_row(d)
        out.pop("parentFolderName")
        return out

    monkeypatch.setattr(ark, "_listing_row", row)

    async def listed() -> set[str]:
        return {str(d["id"]) for d in await svc.list_decks(SUB)}

    first = await listed()
    assert "42" in first and "77" not in first
    svc.deck_lists.drop(SUB)
    svc.folder_trees.drop(SUB)

    async def down(*_a: Any, **_k: Any) -> Any:
        raise ArchidektError("unavailable", "Archidekt is not answering.")

    monkeypatch.setattr(svc.client, "folder_tree", down)
    again = await listed()
    assert "42" in again and "77" not in again


@pytest.mark.parametrize("status", [403, 404])
async def test_a_deck_the_members_own_read_is_refused_is_read_anonymously(stack: Stack, status: int) -> None:
    await linked_user(stack)

    def refuse(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == "/api/decks/42/" and "authorization" in request.headers:
            return httpx.Response(status)
        return None

    _wrap_ark(stack, refuse)
    deck = await _svc(stack).get_any_deck(SUB, "42")
    assert deck.id == "42"


async def test_the_sync_waits_while_an_apply_is_under_way_between_its_requests(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    proposal = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    svc = _svc(stack)
    entered, release = asyncio.Event(), asyncio.Event()
    real = svc.client.get_deck

    async def held(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        await release.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(svc.client, "get_deck", held)
    apply = asyncio.create_task(
        _tool(stack, token, "apply_proposal", {"proposal_id": proposal["proposal_id"]})
    )
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert not svc.client.pacer.busy()
        assert svc.archidekt_busy()
    finally:
        release.set()
        await apply
    assert not svc.archidekt_busy()


async def test_a_deck_another_process_is_applying_is_left_alone_by_the_sync(stack: Stack) -> None:
    token = await linked_user(stack)
    proposal = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    svc = _svc(stack)
    assert not svc.deck_busy(SUB, "42")
    with stack.h.db.tx() as c:
        c.execute("UPDATE proposals SET state = 'applying' WHERE id = ?", (proposal["proposal_id"],))
    assert svc.deck_busy(SUB, "42")


async def test_the_syncs_own_deck_read_spends_from_the_members_budget(stack: Stack) -> None:
    await linked_user(stack)
    budget = _svc(stack).archidekt_budget
    before = budget.room(SUB)
    await _svc(stack).sync_read_deck(SUB, "42")
    assert before - budget.room(SUB) == pytest.approx(1, abs=0.2)


@pytest.mark.parametrize("stack_options", [_options(auto_big_edit_rows=1)])
async def test_the_risk_reason_stored_at_close_is_the_one_shown_while_it_waited(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "card_name": "Sol Ring"}, {"action": "add", "card_name": "Opt"}]
    proposal = await _propose(stack, token, changes)
    waiting = await _tool(stack, token, "get_proposal", {"proposal_id": proposal["proposal_id"]})
    assert "Full auto" in waiting["risk_reason"], waiting
    _svc(stack).reject(SUB, proposal["proposal_id"])
    closed = await _tool(stack, token, "get_proposal", {"proposal_id": proposal["proposal_id"]})
    assert closed["state"] == "rejected"
    assert closed["risk_reason"] == waiting["risk_reason"]


async def test_proposals_closed_before_tiers_were_stored_get_one_at_startup(stack: Stack) -> None:
    token = await linked_user(stack)
    proposal = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    pid = proposal["proposal_id"]
    _svc(stack).reject(SUB, pid)
    db = stack.h.db
    with db.tx() as c:
        c.execute("UPDATE proposals SET risk = NULL WHERE id = ?", (pid,))
    assert not db.get_proposal(pid, SUB).get("risk")
    DeckService(_svc(stack).settings, db, object())
    assert db.get_proposal(pid, SUB)["risk"] == "low"


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_a_custom_card_count_left_out_keeps_the_decks_count(stack: Stack) -> None:
    _seed(stack.ark)
    token = await linked_user(stack)
    await _set_mode(stack.h, "semi")

    async def change(one: dict[str, Any]) -> dict[str, Any]:
        args = {"deck_id": "42", "changes": [one]}
        return await _tool(stack, token, "propose_custom_card_changes", args)

    add = await change({"action": "add", "custom_card_id": 41, "quantity": 3})
    await _svc(stack).apply(SUB, add["proposal_id"], via="browser")
    assert _custom_rows(stack.ark)[41]["quantity"] == 3
    moved = await change({"action": "set_quantity", "custom_card_id": 41, "category": "Tech"})
    assert moved["ok"] and [(r["before"], r["after"]) for r in moved["rows"]] == [(3, 3)], moved


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_another_members_custom_card_is_refused_beside_one_of_your_own(stack: Stack) -> None:
    _seed(stack.ark)
    token = await linked_user(stack)
    changes = [{"action": "add", "custom_card_id": 41}, {"action": "add", "custom_card_id": 51}]
    args = {"deck_id": "42", "changes": changes}
    out = await _tool(stack, token, "propose_custom_card_changes", args)
    assert out["ok"] is False and "not one of your custom cards" in out["message"], out
