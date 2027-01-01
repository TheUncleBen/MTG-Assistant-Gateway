from __future__ import annotations

import json
import time
from typing import Any

import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import ArchidektError, parse_deck
from mtg_gateway.decks import (
    DeckError,
    category_restore_plan,
    category_states,
    deck_categories,
    deck_with_categories,
)

from .conftest import Stack
from .fake_archidekt import FakeArchidekt
from .test_approval_modes import _set_mode
from .test_backup_delete_later import _calm, _due_now, _stop, quick_waits
from .test_deck_categories import _cats, _ready
from .test_deck_custom_cards import _custom, _seed
from .test_decks_and_proxy import linked_user
from .test_folder_move_delete import _setup
from .test_kept_decks_6 import APP, SUB, _after_backup, _apply, _as, _state, _svc, _tool

__all__ = ["quick_waits"]
PLAIN = json.dumps({"ops": [{"insert": "Big plan\n"}]})
BOLD = json.dumps({"ops": [{"insert": "Big plan", "attributes": {"bold": True}}, {"insert": "\n"}]})


def _cat(cid: int | None, name: str, **over: Any) -> dict[str, Any]:
    flags = {"isPremier": False, "includedInDeck": True, "includedInPrice": True}
    return {**({} if cid is None else {"id": cid}), "name": name, **flags, **over}


def _deck(categories: list[dict[str, Any]], cards: list[dict[str, Any]] | None = None) -> Any:
    over: dict[str, Any] = {"categories": categories}
    if cards is not None:
        over["cards"] = cards
    return parse_deck({**FakeArchidekt().decks[42], **over})


async def test_a_description_is_judged_for_lost_formatting_again_on_the_deck_just_read(
    stack: Stack,
) -> None:
    stack.ark.decks[42]["description"] = PLAIN
    await linked_user(stack)
    with _as(APP):
        p = await _svc(stack).propose_deck_details(SUB, "42", {"description": ""})
    stack.ark.decks[42]["description"] = BOLD
    with pytest.raises(DeckError) as exc:
        await _apply(stack, p["proposal_id"])
    assert exc.value.kind == "stale"
    assert stack.ark.decks[42]["description"] == BOLD


async def test_a_backup_that_only_moves_the_decks_date_does_not_stop_a_details_change(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    with _as(APP):
        p = await _svc(stack).propose_deck_details(SUB, "42", {"name": "Gateway name"})
    _after_backup(stack, monkeypatch, lambda: stack.ark.bump(42))
    out = await _apply(stack, p["proposal_id"])
    assert out["state"] == "applied", out
    assert stack.ark.decks[42]["name"] == "Gateway name"


@pytest.mark.parametrize("organise", [False, True])
async def test_organize_steps_keep_the_earlier_read_from_judging_notes_or_marking_the_deck(
    stack: Stack, organise: bool
) -> None:
    token = await linked_user(stack)
    waiting = await _tool(
        stack,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": "add", "card_name": "Opt"}]},
    )
    extra = {"add_tags": ["budget"]} if organise else {}
    with _as(APP):
        p = await _svc(stack).propose_deck_details(SUB, "42", {"name": "Gateway name", **extra})
    out = await _apply(stack, p["proposal_id"])
    assert out["state"] == "applied", out
    assert ("after_fingerprint" in out["result"]) is not organise, out["result"]
    assert (_state(stack, waiting["proposal_id"])["status"] is None) is organise


async def test_a_category_change_points_out_a_card_edit_waiting_on_the_deck(stack: Stack) -> None:
    await _ready(stack, own=False)
    svc = _svc(stack)
    with _as(APP):
        card = await svc.propose_linked(SUB, "42", [{"action": "add", "card_name": "Opt"}])
        out = await svc.propose_categories(SUB, "42", [{"category": "Ramp", "rename_to": "Mana"}])
    assert [w["proposal_id"] for w in out["waiting_on_deck"]] == [card["proposal_id"]], out


async def test_a_category_switch_flipped_during_the_backup_stops_the_category_write(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ready(stack)
    p = await _svc(stack).propose_categories(SUB, "42", [{"category": "Ramp", "rename_to": "Mana"}])

    def flip() -> None:
        _cats(stack.ark)["Maybeboard"]["includedInPrice"] = True

    _after_backup(stack, monkeypatch, flip)
    with pytest.raises(DeckError) as exc:
        await _apply(stack, p["proposal_id"])
    assert exc.value.kind == "stale" and stack.ark.category_patches == []


async def test_a_custom_card_count_changed_during_the_backup_stops_the_write(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    _seed(ark)
    row = {"id": 3100, "quantity": 1, "categories": None, "card": _custom(41, "Grizzled Mentor")}
    ark.decks[42]["customCards"] = [row]
    await linked_user(stack)
    await _set_mode(stack.h, "semi")
    change = {"action": "set_quantity", "custom_card_id": 41, "quantity": 3}
    with _as(APP):
        p = await _svc(stack).propose_custom_cards(SUB, "42", [change])

    def meanwhile() -> None:
        ark.decks[42]["customCards"][0]["quantity"] = 2

    _after_backup(stack, monkeypatch, meanwhile)
    with pytest.raises(DeckError) as exc:
        await _apply(stack, p["proposal_id"])
    assert exc.value.kind == "stale" and ark.decks[42]["customCards"][0]["quantity"] == 2
    assert [e["action"] for p in ark.patches for e in p["cards"]] == ["add"], ark.patches


async def test_archidekts_top_folder_is_called_no_folder(stack: Stack) -> None:
    await linked_user(stack)
    _setup(stack)
    folders = (await _svc(stack).folders(SUB))["folders"]
    assert [f["name"] for f in folders if f["depth"] == 0] == ["No folder"]


async def test_a_folder_delete_counts_folders_at_every_depth(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    stack.ark.folders["alice"].append({"id": 506, "name": "Deep", "private": False, "parent": 502})
    got = await _svc(stack).folder_contents(SUB, ids["commander"])
    assert sorted(f["name"] for f in got["folders"]) == ["Brews", "Deep", "Precons"]


async def test_a_folder_listing_is_read_past_its_second_page(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    stack.ark.folder_page_size = 1
    stack.ark.packages[502] += [{"id": 901, "name": "Draw"}, {"id": 902, "name": "Lands"}]
    got = await _svc(stack).folder_contents(SUB, ids["precons"])
    assert [p["name"] for p in got["packages"]] == ["Ramp package", "Draw", "Lands"]


async def test_a_folder_holding_one_backup_copy_among_other_decks_is_not_deleted(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    db = _svc(stack).db
    assert db.save_snapshot(
        "s-copy", owner_sub=SUB, deck_id="42", proposal_id=None, fingerprint="fp", deck={"name": "x"}
    )
    db.set_snapshot_backup("s-copy", backup_deck_id="201", backup_url="")
    with pytest.raises(DeckError) as exc:
        await _svc(stack).folder_contents(SUB, ids["commander"])
    assert exc.value.kind == "backup_inside"


def test_a_category_flag_archidekt_leaves_out_reads_as_counted_in_the_deck_and_price() -> None:
    deck = _deck([{"id": 7, "name": "Ramp"}])
    ramp = next(c for c in deck_categories(deck) if c["name"] == "Ramp")
    assert ramp["not_in_deck"] is False and ramp["not_in_price"] is False


def test_categories_answered_in_another_order_are_not_a_change() -> None:
    cats = [_cat(9, "Ramp"), _cat(3, "Lands")]
    assert category_states(_deck(cats)) == category_states(_deck(cats[::-1]))


def test_a_restore_leaves_a_flag_the_snapshot_never_recorded_as_it_is() -> None:
    old = _cat(9, "Ramp")
    del old["includedInPrice"]
    bodies, rows = category_restore_plan(_deck([old]), _deck([_cat(9, "Ramp", includedInPrice=False)]))
    assert bodies == [] and rows == []


@pytest.mark.parametrize("recorded", [False, True])
def test_a_restore_deletes_added_categories_only_when_the_snapshot_recorded_ids(recorded: bool) -> None:
    snapshot = _deck([_cat(9 if recorded else None, "Ramp")], [])
    current = _deck([_cat(9, "Ramp"), _cat(12, "Extra")], [])
    bodies, _rows = category_restore_plan(snapshot, current)
    assert [b["name"] for b in bodies if b["op"] == "delete"] == (["Extra"] if recorded else [])


def test_the_cards_of_a_renamed_category_follow_it_as_on_archidekt() -> None:
    card = dict(FakeArchidekt().decks[42]["cards"][1], categories=["Ramp"])
    after = deck_with_categories(_deck([_cat(9, "Ramp")], [card]), [_cat(9, "Mana")])
    assert [c.categories for c in after.cards] == [["Mana"]]


async def test_the_time_of_a_step_that_runs_once_per_card_adds_up(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    cards = [{"name": n, "quantity": 1} for n in ("Opt", "Island", "Forest")]
    p = await _tool(stack, token, "propose_new_deck", {"name": "Timed", "cards": cards})
    skew = [0.0]

    class Clock:
        def __getattr__(self, name: str) -> Any:
            return getattr(time, name)

        def monotonic(self) -> float:
            return time.monotonic() + skew[0]

    client = _svc(stack).client
    real = client.resolve_card

    async def slow(*args: Any, **kwargs: Any) -> Any:
        skew[0] += 5
        return await real(*args, **kwargs)

    monkeypatch.setattr(decks_mod, "time", Clock())
    monkeypatch.setattr(client, "resolve_card", slow)
    out = await _apply(stack, p["proposal_id"])
    assert out["result"]["seconds"]["card_lookups"] >= 15, out["result"]["seconds"]


def _fail(stack: Stack, monkeypatch: pytest.MonkeyPatch, name: str, error: Exception, after: int = 0) -> None:
    client = _svc(stack).client
    real = getattr(client, name)
    seen = 0

    async def write(*args: Any, **kwargs: Any) -> Any:
        nonlocal seen
        seen += 1
        if seen > after:
            raise error
        return await real(*args, **kwargs)

    monkeypatch.setattr(client, name, write)


@pytest.mark.parametrize(("sent", "answered"), [(False, "unavailable"), (True, "contract")])
async def test_a_write_that_never_left_or_was_refused_is_not_called_maybe_saved(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, sent: bool, answered: str
) -> None:
    await _ready(stack)
    changes = [{"category": "Ramp", "rename_to": "Mana"}, {"category": "Maybeboard", "not_in_price": False}]
    p = await _svc(stack).propose_categories(SUB, "42", changes)
    error = ArchidektError(answered, "Archidekt said no.", sent=sent)
    if answered == "contract":
        error.status = 400
    _fail(stack, monkeypatch, "update_category", error, after=1)
    with pytest.raises(DeckError) as exc:
        await _apply(stack, p["proposal_id"])
    assert "Saved before it stopped: “Mana”; the other categories were not changed." in str(exc.value)


async def test_a_first_write_that_never_left_the_gateway_is_not_recorded_as_changing_anything(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    with _as(APP):
        p = await _svc(stack).propose_deck_details(SUB, "42", {"name": "Gateway name"})
    _fail(stack, monkeypatch, "update_deck", ArchidektError("unavailable", "Not answering.", sent=False))
    with pytest.raises(DeckError):
        await _apply(stack, p["proposal_id"])
    assert not (_state(stack, p["proposal_id"])["result"] or {}).get("deck_written")


async def test_a_write_archidekt_refused_is_never_reported_as_maybe_changed(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    with _as(APP):
        p = await _svc(stack).propose_deck_details(SUB, "42", {"name": "Gateway name"})
    error = ArchidektError("contract", "Archidekt refused it.")
    error.status = 400
    _fail(stack, monkeypatch, "update_deck", error)
    with pytest.raises(DeckError):
        await _apply(stack, p["proposal_id"])
    got = await _tool(stack, token, "get_proposal", {"proposal_id": p["proposal_id"]})
    assert got["state"] == "failed" and not got.get("may_have_changed"), got


async def test_the_note_after_an_error_without_a_full_stop_starts_a_new_sentence(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "card_name": "Opt"}, {"action": "add", "card_name": "Arcane Signet"}]
    p = await _tool(stack, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    _fail(stack, monkeypatch, "modify_card", ArchidektError("forbidden", "Archidekt said no"), after=1)
    monkeypatch.setattr(
        _svc(stack).client, "modify_cards", _raising(ArchidektError("forbidden", "Archidekt said no"))
    )
    with pytest.raises(DeckError):
        await _apply(stack, p["proposal_id"])
    detail = _state(stack, p["proposal_id"])["result"]["detail"]
    assert "Archidekt said no. " in detail, detail


def _raising(error: Exception) -> Any:
    async def raise_it(*args: Any, **kwargs: Any) -> Any:
        raise error

    return raise_it


@pytest.mark.usefixtures("quick_waits")
async def test_a_token_refresh_does_not_stop_a_queued_backup_delete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0.2)
    token = await linked_user(stack)
    _pid, result, seen = await _stop(stack.h, stack.ark, token)
    _calm(stack.h, stack.ark, seen)
    svc = _svc(stack)
    real = svc.client.get_deck

    async def read_then_refresh(*args: Any, **kwargs: Any) -> Any:
        out = await real(*args, **kwargs)
        with stack.h.db.tx() as c:
            c.execute("UPDATE archidekt_links SET refreshed_at = refreshed_at + 100 WHERE sub = ?", (SUB,))
        return out

    monkeypatch.setattr(svc.client, "get_deck", read_then_refresh)
    _due_now(stack.h)
    assert await svc.delete_one_queued_backup() == {"deleted": result["snapshot_id"]}
    assert stack.ark.deleted == [int(result["backup_deck_id"])]
