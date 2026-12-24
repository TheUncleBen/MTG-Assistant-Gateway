from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mtg_gateway import cimd, collection
from mtg_gateway.archidekt import ArchidektError
from mtg_gateway.cimd import CimdDnsTimeout, CimdError, CimdFetcher, CimdHeldBack, CimdUnavailable
from mtg_gateway.collection import CollectionError
from mtg_gateway.decks import DeckError

from .conftest import COLLECTION, Stack, stack_with
from .test_cimd import CLIENT_URL, DocHost
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(COLLECTION)


@pytest.mark.parametrize("refused", ["https://off-list.example/c.json", "https://192.0.2.7/c.json"])
async def test_a_refusal_that_needs_no_network_spends_none_of_the_fetch_budget(refused: str) -> None:
    docs = DocHost()
    docs.serve()
    f = docs.fetcher(allowed_hosts=["client.example"])
    for _ in range(cimd.GLOBAL_FETCHES_PER_MINUTE + 1):
        with pytest.raises(CimdError) as err:
            await f.fetch(refused)
        assert "too many" not in str(err.value)
    assert (await f.fetch(CLIENT_URL))[0]["client_id"] == CLIENT_URL
    await f.aclose()


async def test_the_backoff_of_a_signed_in_client_counts_from_the_failure_not_from_the_queueing(
    monkeypatch: Any,
) -> None:
    clock = [1000.0]
    monkeypatch.setattr(cimd, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        clock[0] += cimd.FAILURE_TTL + 1
        return httpx.Response(503)

    async def resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    f = CimdFetcher(http=http, resolver=resolve)
    with pytest.raises(CimdUnavailable):
        await f.fetch(CLIENT_URL, known=True)
    with pytest.raises(CimdHeldBack):
        await f.fetch(CLIENT_URL, known=True)
    assert len(calls) == 1
    await f.aclose()


async def test_a_signed_in_host_whose_dns_timed_out_takes_no_second_lookup_for_a_while(
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(cimd, "DNS_TIMEOUT", 0.01)
    calls: list[str] = []
    answered = asyncio.Event()

    async def late(host: str) -> list[str]:
        calls.append(host)
        await answered.wait()
        return ["93.184.216.34"]

    f = CimdFetcher(http=httpx.AsyncClient(), resolver=late)
    with pytest.raises(CimdDnsTimeout):
        await f.fetch("https://silent.example/a.json", known=True)
    answered.set()
    await asyncio.sleep(0.02)
    answered.clear()
    with pytest.raises(CimdHeldBack):
        await f.fetch("https://silent.example/b.json", known=True)
    assert calls == ["silent.example"]
    await f.aclose()


async def test_a_finish_lookup_that_fails_still_lets_the_proposal_be_made(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    asked: list[int] = []

    async def down(identifiers: list[dict[str, str]]) -> Any:
        asked.append(len(identifiers))
        raise OSError("down")

    monkeypatch.setattr(stack.gw.scan.scryfall, "collection", down)
    add = {"name": "Sol Ring", "set_code": "c21", "collector_number": "263", "finish": "Foil"}
    out = structured(await call(stack.h, token, "propose_collection_changes", {"add": [add]}))
    assert asked and out["ok"] is True, out


@pytest.mark.parametrize(
    "cause,landed",
    [
        (ArchidektError("unavailable", "no answer"), True),
        (ArchidektError("rate_limited", "slow down", sent=False), False),
        (DeckError("invalid", "refused"), False),
        (DeckError("unavailable", "never left", sent=False), False),
    ],
)
def test_only_a_write_archidekt_never_answered_may_have_landed(cause: Exception, landed: bool) -> None:
    exc = CollectionError("unavailable", "x")
    exc.__cause__ = cause
    assert collection._may_have_landed(exc) is landed


@pytest.mark.parametrize("pages,cards", [(1, 5), (2, None)])
async def test_copies_are_counted_only_when_one_page_holds_the_whole_collection(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, pages: int, cards: int | None
) -> None:
    async def page(sub: str, **_: Any) -> dict[str, Any]:
        return {"count": 2, "total_pages": pages, "rows": [{"quantity": 2}, {"quantity": 3}]}

    monkeypatch.setattr(stack.gw.collection, "page", page)
    out = await stack.gw.collection.summary("alice")
    assert out["rows"] == 2 and out.get("cards") == cards


async def test_the_whole_binder_is_read_again_once_a_short_while_has_passed(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    clock = [1000.0]
    monkeypatch.setattr(collection, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    def reads() -> int:
        return len([p for _m, p in stack.ark.calls if "/api/collection/" in p])

    await stack.gw.collection.whole("user-1")
    first = reads()
    assert first
    clock[0] += 5
    await stack.gw.collection.whole("user-1")
    assert reads() == first
    clock[0] += 15 * 60
    await stack.gw.collection.whole("user-1")
    assert reads() > first


@pytest.mark.parametrize("now,landed", [(2, False), (5, True), (4, True), (3, True), (0, True)])
async def test_any_change_from_the_earlier_quantity_counts_as_landed_so_no_card_is_sent_twice(
    stack: Stack, now: int, landed: bool
) -> None:
    await linked_user(stack)
    ark = stack.ark
    rows = ark.collections.setdefault("alice", {})
    if now:
        rows[1] = ark._collection_row(1, ark.printing(9003), {"quantity": now})
    name = ark.printing(9003)["oracleCard"]["name"]
    key = (9003, "nonfoil", "NM", "EN")
    card = collection.in_flight(0, name, key, 2, 5)
    assert (await stack.gw.collection.read_back("user-1", card) is not None) is landed
