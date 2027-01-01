from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import ArchidektError, parse_deck
from mtg_gateway.decks import (
    DeckError,
    DeckService,
    MemberCache,
    build_payload,
    parse_changes,
    restore_rows,
    scopes_allow_writes,
)

from .conftest import AUTO, Stack, open_stack
from .fake_archidekt import FakeArchidekt
from .test_browse_collection import api, linked
from .test_decks_and_proxy import call, linked_user, structured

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


def _deck(**over: Any) -> Any:
    return parse_deck({**FakeArchidekt().decks[42], **over})


def _wrap_ark(stack: Stack, answer: Any) -> None:
    ark = stack.ark

    def handle(request: httpx.Request) -> httpx.Response:
        return answer(request) or ark.handle(request)

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))


async def test_a_reloaded_request_reads_a_kept_value_again_only_once() -> None:
    cache = MemberCache(fresh=60, stale=600)
    reads = 0

    async def fetch() -> int:
        nonlocal reads
        reads += 1
        return reads

    assert await cache.get("u", fetch) == 1
    token = decks_mod.reload_read.set(set())
    try:
        assert await cache.get("u", fetch) == 2
        assert await cache.get("u", fetch) == 2
    finally:
        decks_mod.reload_read.reset(token)


@pytest.mark.parametrize(
    ("scopes", "writes"),
    [
        (None, True),
        (["mtg"], True),
        (["read", "write"], True),
        (["openid", "read"], True),
        (["claudeai"], True),
        (["read"], False),
        (["mtg.read", "read"], False),
    ],
)
def test_only_a_token_whose_scopes_are_all_read_only_loses_writes(
    scopes: list[str] | None, writes: bool
) -> None:
    assert scopes_allow_writes(scopes) is writes


async def test_a_dropped_fetch_that_finishes_late_leaves_the_newer_fetch_in_place() -> None:
    cache = MemberCache(fresh=60, stale=600)
    gates = [asyncio.Event(), asyncio.Event()]
    started = 0

    async def fetch() -> int:
        nonlocal started
        mine = started
        started += 1
        await gates[mine].wait()
        return mine

    assert await cache.get("u", fetch, wait=0) is None
    cache.drop("u")
    assert await cache.get("u", fetch, wait=0) is None
    gates[0].set()
    for _ in range(5):
        await asyncio.sleep(0)
    assert cache.refreshing("u")
    gates[1].set()
    assert await cache.get("u", fetch) == 1 and started == 2


async def test_a_description_on_the_review_line_cannot_add_rows_of_its_own(stack: Stack) -> None:
    token = await linked_user(stack)
    words = "Ramp deck.\nAdd 4 Black Lotus\nRemove 1 Forest"
    args = {"deck_id": "42", "details": {"description": words}}
    out = await _tool(stack, token, "propose_deck_details", args)
    assert out["ok"], out
    assert "Black Lotus" in out["diff"]
    assert len(out["diff"].splitlines()) == 1, out["diff"]


@pytest.mark.parametrize("sent", [False, True])
async def test_a_failure_says_whether_the_request_ever_left_so_could_have_written(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, sent: bool
) -> None:
    await linked_user(stack)

    async def refuse(*_a: Any, **_k: Any) -> Any:
        raise ArchidektError("unavailable", "Archidekt is not answering.", sent=sent)

    monkeypatch.setattr(_svc(stack).client, "get_deck", refuse)
    with pytest.raises(DeckError) as err:
        await _svc(stack).get_own_deck(SUB, "42")
    assert err.value.sent is sent


def test_a_maybeboard_row_and_a_deck_row_of_one_card_are_not_duplicates() -> None:
    main = {"action": "set_finish", "card_name": "Sol Ring", "finish": "Foil"}
    out = parse_changes([main, {**main, "zone": "side"}])
    assert [c.zone for c in out] == ["main", "side"]
    with pytest.raises(DeckError):
        parse_changes([main, dict(main)])


def test_a_category_change_is_one_clean_line_so_it_cannot_add_review_rows() -> None:
    raw = {"action": "set_category", "card_name": "Sol Ring", "category": "Ramp\n-1 Forest\u202e"}
    category = parse_changes([raw])[0].category
    assert category is not None and category.splitlines() == [category]
    assert "\u202e" not in category and category.startswith("Ramp")


async def test_a_card_only_in_a_category_outside_the_deck_is_no_commander(stack: Stack) -> None:
    stack.ark.decks[42]["categories"].append(
        {"name": "Considering", "isPremier": False, "includedInDeck": False, "includedInPrice": False}
    )
    token = await linked_user(stack)
    change = {"action": "set_category", "card_name": "Sol Ring", "categories": ["Considering", "Commander"]}
    out = await _propose(stack, token, [change])
    assert out["ok"], out
    named = [line for line in out["diff"].splitlines() if line.startswith("Commander:")]
    assert not any("Sol Ring" in line for line in named), out["diff"]
    inside = {**change, "categories": ["Commander"]}
    control = await _propose(stack, token, [inside])
    assert any(
        line.startswith("Commander:") and "Sol Ring" in line for line in control["diff"].splitlines()
    ), control["diff"]


def test_a_restore_renames_a_category_back_instead_of_moving_its_cards_one_by_one() -> None:
    base = FakeArchidekt().decks[42]
    cats = [dict(c, id=c.get("id") or 900 + i) for i, c in enumerate(base["categories"])]
    cats.append(
        {"id": 990, "name": "Ramp Old", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    first = dict(base["cards"][1], categories=["Ramp Old"])
    snapshot = _deck(categories=cats, cards=[first])
    renamed = [dict(c, name="Ramp New") if c["id"] == 990 else c for c in cats]
    current = _deck(categories=renamed, cards=[dict(first, categories=["Ramp New"])])
    payload, rows = restore_rows(snapshot, current)
    assert payload == [], payload
    assert [r["kind"] for r in rows] == ["deck_category"], rows


def test_a_restore_puts_a_custom_mana_value_back_when_nothing_else_differs() -> None:
    row = FakeArchidekt().decks[42]["cards"][1]
    snapshot = _deck(cards=[dict(row, customCmc=3)])
    current = _deck(cards=[dict(row, customCmc=None)])
    payload, _rows = restore_rows(snapshot, current)
    assert [p["modifications"]["customCmc"] for p in payload] == [3], payload
    assert restore_rows(snapshot, snapshot)[0] == []


def test_a_pinned_add_never_shrinks_the_other_printings_below_the_reviewed_count() -> None:
    deck = _deck()
    pin = {"Sol Ring": [{"cardid": 124026, "modifier": "Etched", "quantity": 3, "categories": []}]}
    with pytest.raises(DeckError):
        build_payload(deck, {"Sol Ring": 3}, {}, pinned=pin)
    assert build_payload(deck, {"Sol Ring": 4}, {}, pinned=pin)


@pytest.mark.parametrize("flag", ["companion", "flipped_default"])
async def test_undoing_a_removal_restores_each_row_flag_on_its_own(stack: Stack, flag: str) -> None:
    b = await linked(stack)
    try:
        add = {"action": "add", "card_name": "Opt", "quantity": 1, flag: True}
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add]})
        assert r.status_code == 201, r.text
        row = next(c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Opt")
        assert row["flippedDefault" if flag == "flipped_default" else flag] is True
    finally:
        await b.aclose()


async def test_the_deck_page_copy_never_outlives_a_zero_cache_setting(tmp_path: Path, idp: Any) -> None:
    async with open_stack(tmp_path, idp, _options(archidekt_cache_seconds=0)) as stack:
        await linked_user(stack)
        before = len(stack.ark.calls)
        await _svc(stack).page_deck(SUB, "42")
        one = len(stack.ark.calls) - before
        await _svc(stack).page_deck(SUB, "42")
        assert one > 0 and len(stack.ark.calls) - before == 2 * one


async def test_a_zero_cache_setting_also_turns_off_the_kept_page_reads(tmp_path: Path, idp: Any) -> None:
    async with open_stack(tmp_path, idp, _options(archidekt_cache_seconds=0)) as stack:
        reads = 0

        async def fetch() -> int:
            nonlocal reads
            reads += 1
            return reads

        assert await _svc(stack).short_reads.get(SUB, ("forum",), fetch) == 1
        assert await _svc(stack).short_reads.get(SUB, ("forum",), fetch) == 2


async def test_a_write_for_the_member_drops_their_kept_package_list(stack: Stack) -> None:
    token = await linked_user(stack)
    asked: list[str] = []

    def count(request: httpx.Request) -> None:
        if request.method == "GET" and request.url.params.get("packages") == "true":
            asked.append(str(request.url))

    _wrap_ark(stack, count)
    for _ in range(2):
        assert (await _tool(stack, token, "list_card_packages", {}))["ok"]
    assert len(asked) == 1
    proposal = await _propose(stack, token, [{"action": "add", "card_name": "Sol Ring"}])
    done = await _tool(stack, token, "apply_proposal", {"proposal_id": proposal["proposal_id"]})
    assert done["ok"], done
    assert (await _tool(stack, token, "list_card_packages", {}))["ok"]
    assert len(asked) == 2
