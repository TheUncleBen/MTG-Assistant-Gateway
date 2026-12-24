from __future__ import annotations

import copy
import json
from contextlib import contextmanager
from typing import Any

import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, DeckService, current_client

from . import fake_archidekt as fa
from .conftest import AUTO, Stack, open_stack
from .test_account_actions import _browser_apply
from .test_deck_categories import _ready
from .test_decks_and_proxy import call, linked_user, structured
from .test_new_card_names import _cards, _mode
from .test_packages import _new_package
from .track_a_helpers import review_page_apply

SUB = "user-1"
APP = "app-one"


def _svc(stack: Stack) -> DeckService:
    return stack.h.app.state.gateway.decks


@contextmanager
def _as(client: str | None) -> Any:
    token = current_client.set(client)
    try:
        yield
    finally:
        current_client.reset(token)


async def _tool(stack: Stack, token: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    return structured(await call(stack.h, token, name, args))


async def _apply(stack: Stack, pid: str) -> dict[str, Any]:
    with _as(BROWSER_CLIENT):
        return await _svc(stack).apply(SUB, pid, via="browser")


def _after_backup(stack: Stack, monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    client = _svc(stack).client
    real = client.backup_deck

    async def backup(*args: Any, **kwargs: Any) -> Any:
        made = await real(*args, **kwargs)
        change()
        return made

    monkeypatch.setattr(client, "backup_deck", backup)


def _row(stack: Stack, name: str) -> dict[str, Any]:
    return next(c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name)


def _state(stack: Stack, pid: str) -> dict[str, Any]:
    return _svc(stack).db.get_proposal(pid, SUB)


async def test_a_binder_change_is_refused_when_no_account_is_linked_to_apply_it_to(stack: Stack) -> None:
    with pytest.raises(DeckError) as exc:
        await _svc(stack).propose_collection(SUB, [{"name": "Sol Ring", "quantity": 1}], [])
    assert exc.value.kind == "not_linked"
    assert _svc(stack).board_lines(SUB) == []


async def test_a_restore_reads_the_deck_again_after_the_backup_before_writing(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    older = copy.deepcopy(stack.ark.decks[42])
    next(c for c in older["cards"] if c["card"]["oracleCard"]["name"] == "Island")["quantity"] += 1
    assert _svc(stack).db.save_snapshot(
        "older", owner_sub=SUB, deck_id="42", proposal_id=None, fingerprint="fp", deck=older
    )
    with _as(APP):
        back = await _svc(stack).propose_restore(SUB, "older")

    def meanwhile() -> None:
        _row(stack, "Forest")["quantity"] = 3
        stack.ark.bump(42)

    _after_backup(stack, monkeypatch, meanwhile)
    with pytest.raises(DeckError) as exc:
        await _apply(stack, back["proposal_id"])
    assert exc.value.kind == "stale"
    assert stack.ark.patches == []


async def test_a_new_deck_never_takes_a_printing_that_is_not_out_yet_for_a_name(
    tmp_path: Any, idp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_stack(tmp_path, idp, AUTO.but(scryfall=True)) as stack:
        uids = {}
        for n, (name, released) in enumerate((("Old Test", "2001-01-01"), ("Soon Test", "2999-01-01"))):
            uid = uids[name] = f"00000000-0000-4000-8000-{70000 + n:012d}"
            monkeypatch.setitem(
                fa.CARD_DB,
                name.lower(),
                {"id": 70000 + n, "uid": uid, "oracleCard": {"name": name}, "options": ["Normal"]},
            )
            stack.sf.cards.append(
                {
                    "object": "card",
                    "id": uid,
                    "name": name,
                    "set": "tst",
                    "collector_number": str(n),
                    "released_at": released,
                }
            )
        token = await linked_user(stack)
        p = await _tool(stack, token, "propose_new_deck", {"name": "Brew", "cards": _cards(*uids)})
        out = await _apply(stack, p["proposal_id"])
        assert out["state"] == "applied", out
        asked = {u for batch in stack.ark.uid_lookups for u in batch}
        assert uids["Old Test"] in asked and uids["Soon Test"] not in asked


async def test_a_card_asked_for_by_set_is_never_quietly_left_out_of_a_new_deck(stack: Stack) -> None:
    token = await linked_user(stack)
    await _mode(stack.h, "manual")
    before = set(stack.ark.decks)
    cards = [*_cards("Opt"), {"name": "Notacard Xyzzyplex", "quantity": 1, "set_code": "xyz"}]
    p = await _tool(stack, token, "propose_new_deck", {"name": "Brew", "cards": cards})
    assert p["ok"], p
    got = await review_page_apply(stack.h, token, p["proposal_id"])
    assert got["state"] != "applied", got
    assert set(stack.ark.decks) == before


async def test_a_new_package_missing_from_the_first_read_is_read_again_before_judging(
    stack: Stack,
) -> None:
    stack.ark.account.package_late = True
    token = await linked_user(stack)
    p = await _new_package(stack, token)
    out = await _browser_apply(stack.h, p["proposal_id"])
    assert out["state"] == "applied", out
    assert "package_saved_as" not in out["result"], out["result"]


async def test_an_app_cannot_reject_a_proposal_that_no_app_made(stack: Stack) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    with _as(None):
        p = await svc.propose_collection(SUB, [{"name": "Sol Ring", "quantity": 1}], [])
    assert _state(stack, p["proposal_id"])["created_by_client"] is None
    with _as(APP):
        with pytest.raises(DeckError) as exc:
            svc.reject(SUB, p["proposal_id"], via="mcp")
    assert exc.value.kind == "other_client"
    assert _state(stack, p["proposal_id"])["state"] == "pending"


async def test_the_members_reason_for_rejecting_is_kept_as_cleaned_plain_text(stack: Stack) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    p = await svc.propose_collection(SUB, [{"name": "Sol Ring", "quantity": 1}], [])
    with _as(BROWSER_CLIENT):
        svc.reject(SUB, p["proposal_id"], reason="Too\u202e dear\x00")
    kept = json.dumps(_state(stack, p["proposal_id"])["result"], ensure_ascii=False)
    assert "Too dear" in kept, kept
    assert "\u202e" not in kept and "\\u0000" not in kept


async def test_the_board_lists_more_than_fifty_waiting_notes_with_none_cut_off(stack: Stack) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    for n in range(51):
        await svc.propose_collection(SUB, [{"name": f"Card {n}", "quantity": 1}], [])
    assert len(svc.board_lines(SUB)) == 51


async def test_the_board_marks_deletions_and_formatting_edits_for_the_review_page_only(
    stack: Stack,
) -> None:
    ops = [{"insert": "Big", "attributes": {"bold": True}}, {"insert": " plan\n"}]
    stack.ark.decks[42]["description"] = json.dumps({"ops": ops})
    await linked_user(stack)
    svc = _svc(stack)
    with _as(APP):
        kept = await svc.propose_deck_details(SUB, "42", {"description": "Big scheme"})
        plain = await svc.propose_deck_details(SUB, "42", {"name": "Renamed"})
        gone = await svc.propose_action(SUB, "delete_deck", deck_id="42")
        only = {x["proposal_id"]: x["review_page_only"] for x in svc.board_lines(SUB)}
    assert only == {kept["proposal_id"]: True, plain["proposal_id"]: False, gone["proposal_id"]: True}


async def test_a_category_change_cannot_be_amended_into_another_kind(stack: Stack) -> None:
    await _ready(stack)
    svc = _svc(stack)
    p = await svc.propose_categories(SUB, "42", [{"category": "Ramp", "rename_to": "Mana"}])
    with pytest.raises(DeckError) as exc:
        await svc.amend(SUB, p["proposal_id"], {"name": "Other"}, version=p["version"])
    assert exc.value.kind == "invalid"
    assert _state(stack, p["proposal_id"])["version"] == p["version"]


async def test_a_malformed_amendment_is_refused_before_the_tag_colors_are_looked_up(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    p = await _tool(
        stack,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": "add", "card_name": "Opt"}]},
    )
    bad = {"action": "explode", "card_name": "x"}
    tag = {"action": "set_label", "card_name": "Sol Ring", "label": "Cut"}

    async def calls(changes: list[dict[str, Any]]) -> int:
        before = len(stack.ark.calls)
        with pytest.raises(DeckError):
            await _svc(stack).amend(SUB, p["proposal_id"], changes, version=p["version"])
        return len(stack.ark.calls) - before

    await calls([bad])
    plain = await calls([bad])
    assert await calls([tag, bad]) == plain


async def test_a_malformed_custom_card_change_is_refused_before_any_lookup(stack: Stack) -> None:
    await linked_user(stack)
    before = len(stack.ark.calls)
    changes = [
        {"action": "add", "custom_card_id": 41, "label": "Cut"},
        {"action": "move", "custom_card_id": 44},
    ]
    with pytest.raises(DeckError):
        await _svc(stack).propose_custom_cards(SUB, "42", changes)
    assert len(stack.ark.calls) == before


async def test_the_plan_first_memory_drops_old_calls_and_so_stays_bounded(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [0.0]
    monkeypatch.setattr(decks_mod, "_plan_clock", lambda: now[0])
    svc = _svc(stack)
    with _as(APP):
        for n in range(3000):
            now[0] += decks_mod.PLAN_WINDOW_SECONDS + 1
            svc.plan_hint(SUB, str(n), {}, "")
    assert max(len(v) for v in vars(svc).values() if isinstance(v, dict)) < 1500


async def test_a_proposal_depending_on_an_unknown_one_is_refused_before_anything_is_saved(
    stack: Stack,
) -> None:
    await linked_user(stack)
    svc = _svc(stack)
    with _as(APP):
        with pytest.raises(DeckError) as exc:
            await svc.propose_linked(SUB, "42", [{"action": "add", "card_name": "Opt"}], depends_on=["nope"])
    assert exc.value.kind == "invalid"
    assert svc.board_lines(SUB) == []


async def test_a_waiting_card_package_import_takes_no_later_additions(stack: Stack) -> None:
    token = await linked_user(stack)
    made = await _browser_apply(
        stack.h, (await _new_package(stack, token, decklist_text="1 Arcane Signet"))["proposal_id"]
    )
    package = {"deck_id": "42", "package_id": str(made["result"]["deck_id"])}
    first = await _tool(stack, token, "propose_add_package", package)
    assert first["ok"], first
    more = {"deck_id": "42", "changes": [{"action": "add", "card_name": "Opt"}]}
    second = await _tool(stack, token, "propose_deck_changes", more)
    assert second["ok"] and second["proposal_id"] != first["proposal_id"], second
    assert "Opt" not in _state(stack, first["proposal_id"])["diff_text"]
