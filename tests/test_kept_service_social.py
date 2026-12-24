from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx
import pytest
from mcp.server.auth.middleware.auth_context import auth_context_var

from mtg_gateway import archidekt, localday, tool_labels, ui
from mtg_gateway.approve import APPROVAL_META_KEY
from mtg_gateway.archidekt import ArchidektClient, Pacer
from mtg_gateway.db import Database
from mtg_gateway.scan.scryfall import ScryfallError
from mtg_gateway.scan.service import ScanService
from mtg_gateway.setup_hub import phone_code_svg
from mtg_gateway.sync import DeckSync

from .conftest import COLLECTION, Stack, StackOptions, stack_with
from .test_binder_prices import _seed_watches
from .test_decks_and_proxy import call, linked_user, structured
from .test_in_chat_approve import _copies, _propose
from .test_track_a_social import _long_following
from .track_a_helpers import account_call

stack_options = stack_with(
    StackOptions(
        settings={"writes_enabled": True, "approval_mode_default": "manual"},
        scryfall=True,
        mystic_forge=COLLECTION.mystic_forge,
    )
)


class _Unknown:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.cards = _Cache()

    async def collection(self, identifiers: list[dict[str, str]]) -> tuple[list[Any], list[Any]]:
        return [], identifiers

    async def exact_card(self, name: str) -> dict[str, Any]:
        self.asked.append(name)
        raise ScryfallError("not_found", "no such card")


class _Cache(dict):
    def put(self, key: str, value: Any) -> None:
        self[key] = value


def _bare_service(scryfall: Any) -> ScanService:
    return ScanService(Database(":memory:"), scryfall)


@pytest.mark.parametrize(("names", "asked"), [(1, 1), (3, 0), (20, 0)])
async def test_only_a_short_list_spends_a_token_search_on_each_unknown_name(names: int, asked: int) -> None:
    scryfall = _Unknown()
    assert await _bare_service(scryfall).peek([f"Unknown {i}" for i in range(names)]) == []
    assert len(scryfall.asked) == asked


async def test_lists_already_read_are_answered_while_a_refresh_is_still_running() -> None:
    service = _bare_service(None)
    held = {"sets": [], "blocks": [], "types": [], "partial": False}
    service._options = held
    service._options_task = asyncio.create_task(asyncio.Event().wait())
    try:
        assert await asyncio.wait_for(service.search_options(), 1) is held
    finally:
        service._options_task.cancel()


class _NoCatalogs:
    async def sets_list(self) -> list[dict[str, Any]]:
        return []

    async def catalog(self, name: str) -> list[str]:
        raise ScryfallError("unavailable", "down")


@pytest.mark.parametrize(("held_partial", "replaced"), [(False, False), (True, True)])
async def test_an_incomplete_read_never_replaces_complete_lists(held_partial: bool, replaced: bool) -> None:
    service = _bare_service(_NoCatalogs())
    held = {"sets": [], "blocks": [], "types": ["kept"], "partial": held_partial}
    service._options, service._options_at, service._options_error = held, 0.0, None
    await service._read_search_options_now()
    assert (service._options is not held) is replaced


async def test_printings_are_not_called_truncated_when_only_scryfall_has_more_pages(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def printings(oracle_id: str, **_: Any) -> dict[str, Any]:
        return {"cards": [{"name": "Invented Card", "set": "abc"}], "has_more": True}

    monkeypatch.setattr(stack.gw.scan, "printings", printings)
    token = await linked_user(stack)
    args = {"oracle_id": "11111111-2222-4333-8444-555555555555"}
    out = structured(await call(stack.h, token, "card_printings", args))
    assert out["returned_count"] == 1 and out["truncated"] is False, out
    assert out["has_more"] is True and out["scryfall_more_pages"] is True, out


async def test_a_long_following_list_is_not_read_again_for_a_mistyped_name(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    read: list[int] = []
    social = stack.gw.social

    async def pages(token: str, user_id: str, page: int = 1) -> dict[str, Any]:
        read.append(page)
        row = {"id": 9000 + page, "username": f"p{page}"}
        return {"count": 8, "next": f"page={page + 1}" if page < 8 else None, "results": [row]}

    monkeypatch.setattr(social.client, "following", pages)
    await linked_user(stack)
    assert await social.find_followed("user-1", "typo") is None
    assert read == list(range(1, 9)), read
    assert await social.find_followed("user-1", "typo") is None
    assert read == list(range(1, 9)), read


async def test_a_follow_proposal_alone_reads_as_far_as_a_collaborator_lookup(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    _long_following(stack, monkeypatch, amy_on=8)
    stack.ark.private.discard(43)
    args = {"deck_id": "43", "action": "follow_owner"}
    p = structured(await account_call(stack.h, token, "propose_deck_social", args))
    assert p["rows"][0]["text"] == "Follow amy on Archidekt (already the case; applying changes nothing)", p


@pytest.mark.parametrize("cards", [1, 6])
async def test_the_summary_reads_all_watched_prices_together_however_many(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, cards: int
) -> None:
    await linked_user(stack)
    _seed_watches(stack, cards)
    prices = stack.gw.prices
    real = prices.card_histories
    asked: list[int] = []

    def histories(views: Any, days: int) -> Any:
        asked.append(len(views))
        return real(views, days)

    monkeypatch.setattr(prices, "card_histories", histories)
    assert len(stack.gw.summaries.build("user-1")["cards"]) == cards
    assert asked == [cards]


async def test_the_background_deck_check_carries_no_request_identity_or_timing(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    sync = DeckSync(stack.gw.decks, 1)
    seen: list[tuple[Any, ...]] = []
    checked = asyncio.Event()

    async def check(sub: str) -> None:
        seen.append((auth_context_var.get(), archidekt.page_turn.get(), localday.offset()))
        checked.set()

    monkeypatch.setattr(sync, "check", check)
    signed_in = auth_context_var.set("someone's request")
    turn = archidekt.page_turn.set(True)
    zone = localday.set_offset(120)
    try:
        sync.opened("user-1")
        await asyncio.wait_for(checked.wait(), 2)
    finally:
        auth_context_var.reset(signed_in)
        archidekt.page_turn.reset(turn)
        localday.reset_offset(zone)
    assert seen == [(None, False, 0)]


@pytest.mark.parametrize(
    ("kind", "words"),
    [
        ("api", "Unknown API call"),
        ("admin", "Unknown admin action"),
        ("card", "Unknown card load"),
        ("tool", "Unknown tool"),
        ("error", "Unknown error"),
    ],
)
def test_a_metrics_label_never_shows_an_unknown_raw_name(kind: str, words: str) -> None:
    assert tool_labels.metric_label(kind, "zz_raw_internal_name") == words


async def test_package_marks_are_never_written_into_the_cached_deck_list(stack: Stack) -> None:
    token = await linked_user(stack)
    out = structured(await call(stack.h, token, "list_my_decks", {"packages": "only"}))
    assert out["ok"] is True, out
    _at, cached = stack.gw.decks.deck_lists.last("user-1", 3600)
    assert cached and not [d for d in cached if "package" in d], cached


async def test_card_undo_is_refused_when_it_would_also_revert_an_edit_made_on_archidekt(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    res = await _propose(stack.h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    args = {"proposal_id": p["proposal_id"], "approval": code}
    done = structured(await call(stack.h, token, "confirm_proposal", args))
    assert done["state"] == "applied", done
    edited = next(
        c
        for c in stack.ark.decks[42]["cards"]
        if not c.get("deletedAt") and c["card"]["oracleCard"]["name"] != "Sol Ring"
    )
    edited["quantity"] = int(edited["quantity"]) + 3
    before = json.dumps(stack.ark.decks[42], sort_keys=True), _copies(stack.ark, "Sol Ring")
    refused = structured(await call(stack.h, token, "undo_proposal", args))
    assert refused["ok"] is False and refused["error"] == "more_would_go_back", refused
    assert (json.dumps(stack.ark.decks[42], sort_keys=True), _copies(stack.ark, "Sol Ring")) == before


async def test_two_unpaired_reports_are_filed_apart_and_name_each_other(stack: Stack) -> None:
    token = await linked_user(stack)
    a = "Commander\n1 Aesi, Tyrant of Gyre Strait\n\n// Lands\n99 Island\n"
    args = {"a_list": a, "b_list": a.replace("99 Island", "102 Island"), "simulate": True, "games": 20}
    out = structured(await call(stack.h, token, "compare_decks", args))
    ids = out["report_ids"]
    assert ids["a"] != ids["b"], out
    got = {
        side: structured(await call(stack.h, token, "get_deck_report", {"report_id": ids[side]}))
        for side in ("a", "b")
    }
    names = {side: got[side]["source"][side] for side in ("a", "b")}
    for side, other in (("a", "b"), ("b", "a")):
        assert got[side]["deck_name"] == f"{names[side]} (against {names[other]})", got[side]
    assert got["b"]["source"]["with_report"] == ids["a"], got["b"]["source"]


def test_a_failing_registration_lookup_never_breaks_the_logo_note(monkeypatch) -> None:
    def broken(client_id: str) -> None:
        raise RuntimeError("store closed")

    monkeypatch.setattr(ui, "_client_info", broken)
    assert ui.client_brand_note("an-invented-app") == "No logo: no registration is kept for it."


def test_the_phone_code_keeps_its_own_white_ground_under_black_squares_in_either_theme() -> None:
    svg = phone_code_svg("https://gateway.example/install?for=android")
    side = int(re.search(r'width="(\d+)"', svg)[1]) // 5
    assert f'<path fill="#fff" d="M0 0h{side}v{side}h-{side}z"/>' in svg, svg[:200]
    assert 'class="qrline" stroke="#000"' in svg


async def test_another_owners_deck_is_dropped_even_when_archidekt_ignores_the_owner_filter() -> None:
    def everyones(request: httpx.Request) -> httpx.Response:
        decks = [
            {"id": 1, "name": "Mine", "owner": {"id": 7, "username": "invented_member"}},
            {"id": 2, "name": "Not mine", "owner": {"id": 8, "username": "invented_stranger"}},
        ]
        return httpx.Response(200, json={"count": 2, "next": None, "results": decks})

    client = ArchidektClient(
        "https://ark.test/api",
        "ua",
        Pacer(0.0),
        http=httpx.AsyncClient(transport=httpx.MockTransport(everyones)),
    )
    for user_id in ("7", None):
        listed = await client.list_decks("t", "invented_member", user_id)
        assert [d["id"] for d in listed] == ["1"], (user_id, listed)


async def test_an_unknown_commander_answered_with_a_sentence_is_a_failed_simulation(stack: Stack) -> None:
    token = await linked_user(stack)
    text = "Commander\n1 Unknown Card\n\n99 Island\n"
    rep = structured(await call(stack.h, token, "run_deck_report", {"deck_ref": text, "games": 20}))
    assert rep["ok"] is False and rep["error"] == "simulation_failed", rep
    kept = structured(await call(stack.h, token, "get_deck_report", {"report_id": rep["report_id"]}))
    assert kept["goldfish"]["ok"] is False and "was not recognized" in kept["goldfish"]["text"], kept
