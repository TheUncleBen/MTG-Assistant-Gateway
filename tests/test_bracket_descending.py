from __future__ import annotations

import json
import re

import httpx
import pytest

from mtg_gateway import archidekt
from mtg_gateway.archidekt import ArchidektClient, ArchidektError, Pacer

from .conftest import Stack
from .fake_archidekt import FakeArchidekt
from .test_browse_collection import NAV
from .test_decks_and_proxy import Browser, linked_user


def _ark(brackets: list[int | None], *, page_size: int = 4, limit: int = 1000) -> FakeArchidekt:
    ark = FakeArchidekt()
    model = json.dumps(ark.decks[43])
    ark.private.clear()
    ark.decks.clear()
    for i, bracket in enumerate(brackets):
        ark.decks[1000 + i] = {**json.loads(model), "id": 1000 + i, "name": f"Landfall {i}"}
        ark.decks[1000 + i]["edhBracket"] = bracket
    ark.search_page_size, ark.search_limit = page_size, limit
    return ark


def _client(ark: FakeArchidekt) -> ArchidektClient:
    return ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=ark.client())


async def _all(client: ArchidektClient, pages: int = 40) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, pages + 1):
        found = await client.search_decks(name="landfall", deck_format=3, order_by="-edhBracket", page=page)
        assert found["page"] == page
        rows += found["decks"]
        if not found["has_more"]:
            return rows
    raise AssertionError("the list never ended")


MIXED = [None, 2, 5, 3, None, 3, 1, 4, 3, None, 2, 3, None, 3, 4, None, 3, 2, None, 1, None, None, 3, 3]


@pytest.mark.parametrize("page_size", [1, 2, 3, 4, 5, 7, 23, 24, 60])
async def test_every_deck_comes_once_from_the_highest_bracket_down(page_size: int) -> None:
    rows = await _all(_client(_ark(MIXED, page_size=page_size)))
    assert [r["bracket"] for r in rows] == sorted(MIXED, key=lambda b: -(b or 0))
    assert len({r["id"] for r in rows}) == len(MIXED)


async def test_decks_with_a_bracket_are_reached_when_the_rest_fill_the_search() -> None:
    ark = _ark([None] * 40 + [3, 4, 2, 5, 3], page_size=5, limit=20)
    first = await _client(ark).search_decks(name="landfall", order_by="-edhBracket")
    assert [r["bracket"] for r in first["decks"]] == [5, 4, 3, 3, 2]
    assert first["count"] == 20 and first["has_more"] is True
    rows = await _all(_client(ark))
    assert [r["bracket"] for r in rows] == [5, 4, 3, 3, 2] + [None] * 15


async def test_a_first_page_of_one_bracket_takes_two_requests() -> None:
    ark = _ark([None] * 6 + [5] * 9)
    await _client(ark).search_decks(name="landfall", commander="", order_by="-edhBracket")
    assert [p.get("edhBracket") for p in ark.search_params] == [None, "5"]
    assert {p["name"] for p in ark.search_params} == {"landfall"}


async def test_a_short_list_takes_one_request() -> None:
    ark = _ark([None, 3, 5, None], page_size=60)
    found = await _client(ark).search_decks(name="landfall", order_by="-edhBracket")
    assert [r["bracket"] for r in found["decks"]] == [5, 3, None, None] and found["count"] == 4
    assert len(ark.search_params) == 1
    assert (await _client(ark).search_decks(order_by="-edhBracket", page=2))["decks"] == []


async def test_private_decks_stay_out_without_shifting_the_pages() -> None:
    ark = _ark(MIXED, page_size=5)
    inner = ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(inner(request).content)
        for row in body["results"]:
            row["private"] = row["id"] in (1002, 1008, 1012)
        return httpx.Response(200, json=body)

    ark.transport.handler = handler
    rows = await _all(_client(ark))
    assert len({r["id"] for r in rows}) == len(rows) == len(MIXED) - 3


async def test_a_refused_part_fails_the_search_instead_of_showing_a_short_list() -> None:
    ark = _ark(MIXED, page_size=5)
    inner = ark.transport.handler
    ark.transport.handler = lambda r: (
        httpx.Response(200, json={"results": None}) if r.url.params.get("edhBracket") == "4" else inner(r)
    )
    with pytest.raises(ArchidektError) as e:
        await _client(ark).search_decks(name="landfall", order_by="-edhBracket")
    assert e.value.kind == "contract"


async def test_the_search_page_lists_the_highest_brackets_first(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    ark.private.discard(43)
    model = json.dumps(ark.decks[43])
    for i, bracket in enumerate(MIXED):
        ark.decks[1000 + i] = {**json.loads(model), "id": 1000 + i, "name": f"Landfall {i}"}
        ark.decks[1000 + i]["edhBracket"] = bracket
    ark.search_page_size = 4
    b = Browser(stack.h)
    await b.login()
    try:
        url = "/search?name=landfall&order=edhBracket&dir=desc"
        page = (await b.http.get(url, headers=NAV)).text
        ids = [int(i) for i in re.findall(r"href='/decks/(1\d{3})'", page)]
        shown = [ark.decks[i]["edhBracket"] for i in dict.fromkeys(ids)]
        assert shown == [5, 4, 4, 3]
    finally:
        await b.aclose()


async def test_later_pages_ask_only_for_what_was_not_read_yet() -> None:
    ark = _ark([4] * 3 + [None] * 30, page_size=5)
    client = _client(ark)
    asked = []
    for page in (1, 2, 3, 4, 1, 2):
        before = len(ark.search_params)
        await client.search_decks(name="landfall", order_by="-edhBracket", page=page)
        asked.append(len(ark.search_params) - before)
    assert asked == [2, 1, 1, 1, 0, 1]


@pytest.mark.parametrize("brackets", [MIXED, [1] * 30 + [None] * 30, [None] * 40, [5, 1] * 20, [3] * 40])
async def test_paging_on_costs_few_searches(brackets: list[int | None]) -> None:
    ark = _ark(brackets, page_size=5)
    client = _client(ark)
    asked = []
    for page in range(1, len(brackets) // 5 + 1):
        before = len(ark.search_params)
        await client.search_decks(name="landfall", order_by="-edhBracket", page=page)
        asked.append(len(ark.search_params) - before)
    assert asked[0] <= 7 and sum(asked) <= len(asked) + 7


async def test_the_parts_kept_for_one_search_stay_out_of_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ark = _ark(MIXED)
    client = _client(ark)
    await client.search_decks(name="landfall", order_by="-edhBracket")
    before = len(ark.search_params)
    assert (await client.search_decks(name="nothing", order_by="-edhBracket", page=2))["decks"] == []
    assert {p["name"] for p in ark.search_params[before:]} == {"nothing"}
    for n in range(40):
        await client.search_decks(name=f"nothing {n}", order_by="-edhBracket")
    assert len(client._bracket_parts) == archidekt.BRACKET_PARTS_MAX
    monkeypatch.setattr(archidekt, "BRACKET_PARTS_SECONDS", 0)
    await client.search_decks(name="landfall", order_by="-edhBracket")
    assert len(client._bracket_parts) == 1


@pytest.mark.parametrize("fault", ["no count", "filter ignored", "filter ignored later"])
async def test_an_answer_that_would_skip_or_repeat_decks_fails_the_search(fault: str) -> None:
    ark = _ark(MIXED, page_size=4)
    inner = ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        later = request.url.params.get("page", "1") != "1"
        if fault == "filter ignored" or (fault == "filter ignored later" and later):
            request = httpx.Request(
                "GET", request.url.copy_remove_param("edhBracket"), headers=request.headers
            )
        body = json.loads(inner(request).content)
        if fault == "no count":
            del body["count"]
        return httpx.Response(200, json=body)

    ark.transport.handler = handler
    with pytest.raises(ArchidektError) as e:
        for page in range(1, 7):
            await _client(ark).search_decks(name="landfall", order_by="-edhBracket", page=page)
    assert e.value.kind == "contract"


async def test_a_change_the_gateway_sends_shows_in_the_next_search() -> None:
    ark = _ark(MIXED)
    client = _client(ark)
    await client.search_decks(name="landfall", order_by="-edhBracket")
    token = (await client.login("alice", "pw-alice"))["access"]
    ark.decks[1000]["owner"] = {"username": "alice"}
    await client.update_deck(token, "1000", {"edhBracket": 5})
    found = await client.search_decks(name="landfall", order_by="-edhBracket")
    assert "1000" in [r["id"] for r in found["decks"][:2]]
