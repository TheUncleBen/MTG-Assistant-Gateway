from __future__ import annotations

import asyncio
import contextlib
import gzip
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import reports, reports_page
from mtg_gateway.db import Database
from mtg_gateway.scan import bulk
from mtg_gateway.scan.names import NameCatalog
from mtg_gateway.scan.scryfall import ScryfallClient, ScryfallError
from mtg_gateway.scan.service import MAX_LOOKUPS_PER_USER, CardInput, Resolution, ScanError, ScanService

from .conftest import Stack, stack_with
from .fake_scryfall import FakeScryfall
from .test_companion import COMPANION, NAV
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_printings_copy import _gz, _offer
from .test_printings_copy import _service as _copy_service
from .test_scan_art import API, ORACLE, TinyScryfall
from .test_scan_pictures import art as picture_art
from .test_scan_pictures import jpeg

stack_options = stack_with(COMPANION)


def _client(handler: Any) -> ScryfallClient:
    return ScryfallClient(
        API, min_interval=0.0, http=httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=API)
    )


@pytest.mark.parametrize(("number", "term"), [("1\u2605", 'cn:"1\u2605"'), ("A-12", 'cn:"A-12"')])
async def test_a_collector_number_with_symbols_is_quoted_for_scryfall(number: str, term: str) -> None:
    asked: list[str] = []

    def handle(req: httpx.Request) -> httpx.Response:
        asked.append(req.url.params.get("q", ""))
        return httpx.Response(200, json={"object": "list", "has_more": False, "data": []})

    client = _client(handle)
    with contextlib.suppress(ScryfallError):
        await client.prints(ORACLE, set_code="plst", number=number)
    assert term in asked[0], asked
    await client.aclose()


async def test_a_retry_after_given_as_a_date_still_means_a_short_wait() -> None:
    headers = {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}
    client = _client(lambda r: httpx.Response(429, headers=headers, json={"object": "error"}))
    with pytest.raises(ScryfallError) as error:
        await client.named_raw("Sol Ring")
    assert error.value.kind == "rate_limited" and 0 < client.retry_in() <= 10
    await client.aclose()


def _named_search(found: list[dict[str, Any]]) -> ScryfallClient:
    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/cards/search":
            return httpx.Response(200, json={"object": "list", "has_more": False, "data": found})
        return httpx.Response(404, json={"object": "error", "details": "no card"})

    return _client(handle)


async def test_a_token_the_named_lookup_leaves_out_is_still_found() -> None:
    client = _named_search([{"object": "card", "name": "Treasure", "layout": "token"}])
    assert (await client.named_raw("Treasure"))["layout"] == "token"
    await client.aclose()


@pytest.mark.parametrize("layout", ["token", "double_faced_token", "emblem"])
async def test_a_real_card_is_chosen_over_a_token_of_the_same_name(layout: str) -> None:
    client = _named_search(
        [
            {"object": "card", "name": "Marker", "layout": layout},
            {"object": "card", "name": "Marker", "layout": "normal"},
        ]
    )
    assert (await client.exact_card("Marker"))["layout"] == "normal"
    await client.aclose()


def _scan_service(handler: Any = None, **kw: Any) -> ScanService:
    client = _client(handler or (lambda r: httpx.Response(404, json={"object": "error"})))
    return ScanService(Database(":memory:"), client, **kw)


@pytest.mark.parametrize(("turned_margin", "shown"), [(0.3, "Turned"), (0.0, "Upright")])
async def test_an_unsure_picture_is_tried_turned_and_the_clearer_way_up_wins(
    turned_margin: float, shown: str
) -> None:
    def found(cn: str, margin: float) -> dict[str, Any]:
        best = {"set": "tst", "collector_number": cn, "similarity": 0.9}
        return {"best": best, "sure": False, "margin": margin, "same_art": [], "others": []}

    answers = [found("Upright", 0.01), found("Turned", turned_margin)]

    class Pictures:
        def ready(self) -> bool:
            return True

        def identify(self, picture: Any) -> dict[str, Any]:
            return answers.pop(0)

    class Copy:
        def printing_now(self, set_code: str, number: str) -> dict[str, Any]:
            return {"name": number, "scryfall_id": number, "set": set_code, "collector_number": number}

    service = _scan_service()
    service.pictures, service.copy = Pictures(), Copy()
    out = await service.identify(jpeg(picture_art(1)), owner="ann")
    assert out["card"]["name"] == shown, out


def test_a_title_that_only_vaguely_names_another_card_does_not_win_over_the_number() -> None:
    service = _scan_service()
    read = CardInput(name="Sol Rzzzz", set_code="mh2", collector_number="236")
    printed = {"name": "Sol Talisman", "oracle_id": "o-talisman"}
    by_name = Resolution(read, "fuzzy", {"name": "Solemn Simulacrum", "oracle_id": "o-solemn"})
    out = service._settle_printing(read, printed, by_name)
    assert out.status == "ambiguous" and out.card is None
    assert out.suggestions == ["Sol Talisman", "Solemn Simulacrum"]


async def test_no_art_matcher_can_change_the_printing_a_set_and_number_named() -> None:
    sf = TinyScryfall()

    async def other_printing(inp: CardInput, card: dict[str, Any]) -> dict[str, Any]:
        return {**sf.cards[2], "art": {"status": "matched"}}

    service = _scan_service(sf.api, art_matcher=other_printing)
    (res,) = await service.resolve(
        [CardInput(name="Test Card", set_code="aaa", collector_number="1", art_hash="x")]
    )
    assert res.status == "printing" and res.card["scryfall_id"] == "id-a1"
    assert res.art == {"status": "matched"}


async def test_correcting_a_misread_never_picks_a_card_that_reads_nothing_like_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _scan_service()
    read = "Soi Rlng"

    async def named(name: str, **kw: Any) -> dict[str, Any]:
        if name == read:
            raise ScryfallError("not_found", "no card")
        return {"name": "Anointed Procession", "set": "akh", "collector_number": "2"}

    async def nothing(name: str) -> list[str]:
        return []

    monkeypatch.setattr(service.scryfall, "named", named)
    monkeypatch.setattr(service, "_suggest", nothing)
    monkeypatch.setattr(service, "_complete", nothing)
    (res,) = await service.resolve([CardInput(name=read)])
    assert res.status == "not_found" and res.card is None, res


async def test_one_members_card_text_lookups_are_held_to_their_own_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _scan_service()
    release = asyncio.Event()

    async def slow(name: str) -> dict[str, Any]:
        await release.wait()
        return {"name": name}

    monkeypatch.setattr(service.scryfall, "named_raw", slow)
    running = [
        asyncio.create_task(service.named_raw("Opt", owner="ann")) for _ in range(MAX_LOOKUPS_PER_USER)
    ]
    await asyncio.sleep(0)
    extra = asyncio.create_task(service.named_raw("Opt", owner="ann"))
    other = asyncio.create_task(service.named_raw("Opt", owner="bob"))
    await asyncio.sleep(0.01)
    assert extra.done() and isinstance(extra.exception(), ScanError) and extra.exception().kind == "busy"
    release.set()
    assert await other == {"name": "Opt"}
    await asyncio.gather(*running)


async def test_waiting_for_the_name_catalog_gives_up_without_stopping_its_load() -> None:
    release = asyncio.Event()

    class Slow:
        async def catalog_card_names(self) -> list[str]:
            await release.wait()
            return ["Opt"]

    catalog = NameCatalog(Slow)
    assert await catalog.ready(0.01) is False
    release.set()
    assert await catalog.ready(1) is True


def test_a_file_with_one_unreadable_line_does_not_replace_the_copy(tmp_path: Path) -> None:
    cards = FakeScryfall().cards
    lines = [json.dumps(c) for c in cards]
    lines.insert(len(lines) // 2, "{cut off")
    download = tmp_path / "cards.jsonl.gz"
    download.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode()))
    out = tmp_path / "copy.sqlite"
    out.write_bytes(b"the old copy")
    with pytest.raises(bulk.CopyBroken):
        bulk.build(download, out, {"updated_at": "x"}, min_printings=1)
    assert out.read_bytes() == b"the old copy"


async def test_the_wait_after_a_failure_holds_even_if_it_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    sf.bulk_index = []
    copy = _copy_service(sf, tmp_path).copy

    def full(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(bulk.os, "replace", full)
    assert await copy.refresh() is False
    assert not copy.due()


async def test_saving_the_copy_as_on_drops_the_wait_from_before(tmp_path: Path) -> None:
    sf = FakeScryfall()
    sf.bulk_index = []
    copy = _copy_service(sf, tmp_path).copy
    assert await copy.refresh() is False and not copy.due()
    copy.setting_changed(bulk.SETTING)
    assert copy.due()


async def test_a_failure_on_this_side_does_not_earn_the_bad_files_day_long_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    copy = _copy_service(sf, tmp_path).copy

    def full(*_: Any, **__: Any) -> int:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(bulk, "build", full)
    assert await copy.refresh() is False
    assert not copy.due()
    later = time.time() + bulk.RETRY_AFTER_FAILURE + 1
    monkeypatch.setattr(bulk.time, "time", lambda: later)
    assert copy.due()
    assert bulk.RETRY_AFTER_FAILURE < bulk.RETRY_AFTER_BAD_FILE


async def test_names_worked_out_from_an_older_copy_leave_out_tokens(tmp_path: Path) -> None:
    sf = FakeScryfall()
    token = {
        **sf.cards[0],
        "id": "00000000-0000-4000-8000-000000000001",
        "oracle_id": "00000000-0000-4000-8000-000000000002",
        "name": "Invented Token",
        "layout": "token",
    }
    _offer(sf, _gz([*sf.cards, token]))
    copy = _copy_service(sf, tmp_path).copy
    assert await copy.refresh()
    with contextlib.closing(sqlite3.connect(tmp_path / bulk.COPY_FILE)) as conn, conn:
        assert conn.execute("DELETE FROM meta WHERE key = ?", (bulk.CARD_NAMES_KEY,)).rowcount == 1
    copy.close()
    names = _copy_service(sf, tmp_path).copy.card_names_now()
    assert sf.cards[0]["name"] in names and "Invented Token" not in names


def test_an_ab_says_both_decks_commanders_are_cast_from_the_command_zone() -> None:
    goldfish = {
        "ok": True,
        "text": "## Honesty report — Deck A\n- Ignored: Ayla (drawn 0%)\n"
        "## Honesty report — Deck B\n- Ignored: Bram (drawn 0%)\n",
    }
    reports._ab_commanders_aside(goldfish, ("Ayla", "Bram"))
    assert "drawn 0%" not in goldfish["text"]
    for name in ("Ayla", "Bram"):
        assert reports.AB_COMMANDER_ENTRY.format(name=name) in goldfish["text"]


def _latest(**extra: Any) -> str:
    now = 1_800_000_000.0
    row = {"report_id": "r1", "deck_id": "42", "deck_name": "A Long Deck Name", "taken_at": now - 840}
    return reports_page.latest_widget({**row, **extra}, now=now)


def test_the_latest_reports_time_is_its_own_item_never_a_comma_after_the_name() -> None:
    out = _latest()
    assert "A Long Deck Name</a></span><span>" in out, out


@pytest.mark.parametrize("kind", ["list", "proposal", "compare"])
def test_a_report_of_something_other_than_the_deck_offers_no_deck_trend(kind: str) -> None:
    assert "Deck trend" in _latest()
    assert "Deck trend" not in _latest(source={"kind": kind, "label": "Other"})


async def test_the_exported_report_carries_the_tile_and_chart_styles(stack: Stack) -> None:
    token = await linked_user(stack)
    rep = structured(await call(stack.h, token, "run_deck_report", {"deck_ref": "42", "games": 20}))
    assert rep["ok"], rep
    b = Browser(stack.h)
    await b.login("/account")
    try:
        doc = (await b.http.get(f"/history/reports/{rep['report_id']}/export.html", headers=NAV)).text
    finally:
        await b.aclose()
    assert "class='tile'" in doc and "class='bars'" in doc
    style = "".join(part.split("</style>")[0] for part in doc.split("<style>")[1:])
    for selector in (".tiles{", ".tile{", ".bars{", ".chart svg{", ".twocol{"):
        assert selector in style, selector
