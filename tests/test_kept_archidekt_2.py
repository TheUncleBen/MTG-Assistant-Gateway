from __future__ import annotations

import asyncio
import base64
import contextlib
import gc
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from mtg_gateway import archidekt, timing
from mtg_gateway.archidekt import (
    ArchidektClient,
    ArchidektError,
    Pacer,
    apply_writes,
    before_apply_write,
    featured_scryfall_id,
    jwt_exp,
    list_row,
    parse_deck,
)
from mtg_gateway.db import ReadThrough, read_through

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED, _set_mode
from .test_db_lock_wait import _hold
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(SHIPPED)

BASE = "https://ark.test/api"


def _client(answer: Callable[[httpx.Request], httpx.Response], **kw: Any) -> ArchidektClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    return ArchidektClient(BASE, "test-agent", Pacer(0.0), http=http, **kw)


def _ok(body: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=body)


async def _write(client: ArchidektClient) -> Any:
    return await client.create_color_tag("token", "Cut", "#ff0000")


async def test_a_list_change_archidekt_accepts_but_does_not_make_is_reported(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    real = ark.transport.handler

    def swallow(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "colorTags" in request.url.path:
            return _ok({"id": 9, "name": "Cut", "color": "#ff0000"}, 201)
        return real(request)

    ark.transport.handler = swallow
    p = structured(
        await call(
            h,
            token,
            "propose_list_change",
            {"which_list": "color_tags", "changes": [{"op": "create", "name": "Cut"}]},
        )
    )
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert out["result"]["verified"] is False and out["result"]["mismatches"], out


def test_only_a_scryfall_id_is_taken_from_a_deck_listings_art_address() -> None:
    art = "https://storage.example.test/art/cover.jpg"
    assert featured_scryfall_id(art) is None
    row = list_row({"id": 1, "name": "Deck", "featured": art, "customFeatured": art})
    assert art not in json.dumps(row)


def _deck(**over: Any) -> Any:
    return parse_deck({"id": 1, "name": "Deck", "updatedAt": "t", "cards": [], **over})


def test_custom_cards_never_change_a_decks_fingerprint() -> None:
    custom = {"id": 5, "quantity": 1, "categories": [], "card": {"id": 6, "frontName": "Homebrew"}}
    with_one = _deck(customCards=[custom])
    assert with_one.custom_cards
    assert with_one.fingerprint() == _deck().fingerprint()
    assert with_one.rows_fingerprint() == _deck().rows_fingerprint()


def test_the_decks_own_maybeboard_is_chosen_over_another_kept_out_category() -> None:
    deck = _deck(categories=[{"name": n, "includedInDeck": False} for n in ("Considering", "Maybeboard")])
    assert deck.side_category() == "Maybeboard"


@pytest.mark.parametrize(
    ("exp", "kept"),
    [(1_900_000_000, 1_900_000_000), (10**18, None), (-(10**12), None)],
)
def test_an_expiry_that_could_not_be_formatted_as_a_date_is_ignored(exp: int, kept: int | None) -> None:
    claims = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    assert jwt_exp(f"h.{claims}.s") == kept


async def test_a_printing_with_no_readable_date_counts_as_released() -> None:
    def printing(cid: int, date: str | None) -> dict[str, Any]:
        return {"id": cid, "oracleCard": {"name": "Sol Ring"}, "releasedAt": date}

    client = _client(lambda _: _ok({"results": [printing(1, None), printing(2, "2020-01-01")]}))
    assert (await client.resolve_card("token", "Sol Ring"))["id"] == 1


async def test_page_reads_get_no_extra_burst_after_background_calls_have_started() -> None:
    pacer = Pacer(30.0, burst=3)
    async with pacer.turn(first=False, page=False):
        pass

    async def page() -> None:
        async with pacer.turn(first=True, page=True):
            pass

    for _ in range(2):
        await asyncio.wait_for(page(), 0.5)
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(page(), 0.1)


@pytest.mark.parametrize(("status", "lost"), [(502, True), (400, False)])
async def test_an_apply_says_nothing_changed_only_when_archidekt_refused_the_write(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, status: int, lost: bool
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "semi")
    change = {"which_list": "color_tags", "changes": [{"op": "create", "name": "Cut"}]}
    p = structured(await call(stack.h, token, "propose_list_change", change))
    real = stack.ark.transport.handler
    sent: list[str] = []

    def failing(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and "colorTags" in req.url.path:
            sent.append(req.url.path)
            return _ok({"detail": "no"}, status)
        return real(req)

    monkeypatch.setattr(stack.ark.transport, "handler", failing)
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    got = structured(await call(stack.h, token, "get_proposal", {"proposal_id": p["proposal_id"]}))
    assert sent and out["ok"] is False and got["state"] == "failed", out
    assert bool(out.get("may_have_changed")) is lost, out
    assert bool(got.get("may_have_changed")) is lost, got
    told = f"{out['message']} {got['result']['detail']}".lower()
    assert ("nothing was changed" in told) is not lost, told


async def test_a_write_is_not_sent_when_its_start_could_not_be_noted() -> None:
    sent: list[str] = []
    client = _client(lambda r: sent.append(r.method) or _ok({}, 201))

    def cannot() -> None:
        raise RuntimeError("database gone")

    one = apply_writes.set({})
    two = before_apply_write.set(cannot)
    try:
        with pytest.raises(RuntimeError):
            await _write(client)
    finally:
        before_apply_write.reset(two)
        apply_writes.reset(one)
    assert sent == []


async def test_a_write_from_a_request_let_through_a_lock_waits_for_it_before_sending(stack: Stack) -> None:
    db = stack.h.db
    free: list[bool] = []
    client = _client(lambda r: free.append(db.write_free()) or _ok({}, 201))
    holder = _hold(str(stack.h.settings.db_path), 1.0)
    through = read_through.set(ReadThrough(db, asyncio.get_running_loop().time() + 10**9))
    try:
        await _write(client)
    finally:
        read_through.reset(through)
        holder.wait(timeout=30)
    assert free == [True]


async def test_a_write_that_fails_still_leaves_no_earlier_deck_read_cached() -> None:
    reads: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method != "GET":
            return _ok({}, 502)
        reads.append(request.url.path)
        return _ok({"id": 1, "name": "Deck", "cards": []})

    client = _client(answer, cache_seconds=600)
    await client.get_deck(None, "1")
    await client.get_deck(None, "1")
    assert len(reads) == 1
    with pytest.raises(ArchidektError):
        await _write(client)
    await client.get_deck(None, "1")
    assert len(reads) == 2


@pytest.mark.parametrize(("status", "order"), [(201, ["drop", "sent", "drop"]), (502, ["drop", "sent"])])
async def test_member_caches_are_dropped_before_a_write_and_again_once_it_landed(
    status: int, order: list[str]
) -> None:
    seen: list[str] = []
    client = _client(lambda _: seen.append("sent") or _ok({}, status))
    client.write_listeners.append(lambda path: seen.append("drop"))
    with contextlib.suppress(ArchidektError):
        await _write(client)
    assert seen == order


async def test_a_failed_read_nobody_waited_for_leaves_no_never_retrieved_warning() -> None:
    loop = asyncio.get_running_loop()
    before = loop.get_exception_handler()
    told: list[str] = []
    loop.set_exception_handler(lambda _, context: told.append(context["message"]))
    try:
        client = _client(lambda _: _ok({}, 502), cache_seconds=600)
        with contextlib.suppress(ArchidektError):
            await client.get_deck(None, "1")
        gc.collect()
    finally:
        loop.set_exception_handler(before)
    assert [m for m in told if "never retrieved" in m] == []


async def test_the_jitter_never_takes_an_applys_waits_past_their_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = [httpx.Response(429, headers={"Retry-After": "0"}), _ok({}, 201)]
    client = _client(lambda _: answers.pop(0))
    slept: list[float] = []
    real = asyncio.sleep

    async def no_wait(seconds: float) -> None:
        slept.append(seconds)
        await real(0)

    monkeypatch.setattr(archidekt.random, "uniform", lambda a, b: b)
    monkeypatch.setattr(archidekt.asyncio, "sleep", no_wait)
    allowance = archidekt.Patience()
    allowance.waited = archidekt.RATE_LIMIT_WAIT_TOTAL - 1.0
    token = archidekt.patient.set(allowance)
    try:
        await _write(client)
    finally:
        archidekt.patient.reset(token)
    assert slept and allowance.waited <= archidekt.RATE_LIMIT_WAIT_TOTAL, allowance.waited


@pytest.mark.parametrize(("status", "failures"), [(404, 0), (400, 0), (502, 1)])
async def test_a_refusal_of_one_request_is_not_counted_as_archidekt_failing(
    status: int, failures: int
) -> None:
    client = _client(lambda _: _ok({}, status))
    token = timing.archidekt_failures.set(0.0)
    try:
        with pytest.raises(ArchidektError):
            await client.get_deck(None, "1")
        assert timing.archidekt_failures.get() == failures
    finally:
        timing.archidekt_failures.reset(token)


@pytest.mark.parametrize("applying", [False, True])
async def test_what_an_apply_reads_waits_its_turn_as_background_work(
    applying: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _client(lambda _: _ok({"id": 1, "name": "Deck", "cards": []}))
    enter = client.pacer.enter
    as_page: list[bool] = []

    async def seen(**kw: Any) -> None:
        as_page.append(kw["page"])
        await enter(**kw)

    monkeypatch.setattr(client.pacer, "enter", seen)
    on_page = archidekt.page_turn.set(True)
    patience = archidekt.patient.set(archidekt.Patience() if applying else None)
    try:
        await client.get_deck("token", "1")
    finally:
        archidekt.patient.reset(patience)
        archidekt.page_turn.reset(on_page)
    assert as_page == [not applying]


async def test_the_password_is_not_in_what_a_sign_in_hands_back() -> None:
    client = _client(lambda _: _ok({"access": "a", "refresh": "r", "user": {"id": 1, "username": "amy"}}))
    out = await client.login("amy", "the-secret-words")
    assert out["access"] == "a"
    assert "the-secret-words" not in json.dumps(out)


async def test_a_listing_whose_count_fell_between_pages_is_not_complete() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page") or 1)
        ids = range(50) if page == 1 else range(50, 52)
        rows = [{"id": i, "name": f"D{i}", "owner": {"username": "amy"}} for i in ids]
        return _ok({"count": 52 if page == 1 else 51, "next": page == 1, "results": rows})

    decks = await _client(answer).list_decks("token", "amy")
    assert len(decks) == 52 and decks.complete is False


async def test_a_username_as_long_as_a_profile_page_takes_is_searched_whole() -> None:
    asked: list[str] = []
    client = _client(lambda r: asked.append(r.url.params["ownerUsername"]) or _ok({"results": []}))
    name = "abcdefghij" * 6
    await client.search_decks(owner=name)
    assert asked == [name]


async def test_a_deck_search_answer_of_an_unknown_shape_is_an_error_not_no_decks() -> None:
    with pytest.raises(ArchidektError) as caught:
        await _client(lambda _: _ok({"decks": []})).search_decks(name="x")
    assert caught.value.kind == "contract"


async def test_a_private_deck_the_listing_returns_is_still_left_out() -> None:
    rows = [{"id": 1, "name": "Open"}, {"id": 2, "name": "Hidden", "private": True}]
    found = await _client(lambda _: _ok({"results": rows})).search_decks(name="x")
    assert [d["name"] for d in found["decks"]] == ["Open"]
