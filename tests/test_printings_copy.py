from __future__ import annotations

import asyncio
import gc
import gzip
import json
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway.db import Database
from mtg_gateway.scan import bulk
from mtg_gateway.scan.bulk import COPY_FILE, PrintingsCopy
from mtg_gateway.scan.scryfall import ScryfallClient
from mtg_gateway.scan.service import ScanError, ScanService

from .conftest import Stack, StackOptions, stack_with
from .fake_scryfall import FakeScryfall
from .test_db_lock_wait import _Ticker
from .test_decks_and_proxy import Browser, call, mcp_token

stack_options = stack_with(StackOptions(settings={}, archidekt=None, scryfall=True))

AESI = "6511f317-bd38-46d0-b800-7125a3f420da"
DAY_A = "2026-11-03T22:06:49.499+00:00"
AS_OF = "2026-11-03T22:06:49+00:00"
AS_OF_B = "2026-11-04T10:06:49+00:00"
DAY_B = "2026-11-04T10:06:49.499+00:00"
LOOP_PRINTINGS = 20000
LOOP_STALL = 0.25
LOOP_STALL_SHARE = 0.2
FILE = "/default-cards/default-cards-20261103220649.jsonl.gz"


def _gz(cards: list[dict[str, Any]]) -> bytes:
    return gzip.compress("".join(json.dumps(c) + "\n" for c in cards).encode())


def _many(sf: FakeScryfall, n: int) -> list[dict[str, Any]]:
    out = []
    while len(out) < n:
        for c in sf.cards:
            out.append({**c, "id": str(uuid.uuid4())})
    return out[:n]


def _offer(sf: FakeScryfall, body: bytes, updated_at: str = DAY_A, path: str = FILE) -> None:
    sf.bulk_files = {path: body}
    sf.bulk_index = [
        {"object": "bulk_data", "type": "oracle_cards", "updated_at": updated_at, "jsonl_download_uri": None},
        {
            "object": "bulk_data",
            "type": "default_cards",
            "updated_at": updated_at,
            "jsonl_download_uri": f"https://data.scryfall.io{path}",
            "compressed_size": len(body),
        },
    ]


def _service(sf: FakeScryfall, folder: Path) -> ScanService:
    service = ScanService(
        Database(":memory:"), ScryfallClient("https://scryfall.test", min_interval=0.0, http=sf.client())
    )
    service.copy = PrintingsCopy(folder, lambda: service.scryfall)
    service.copy.min_printings = 1
    return service


def _by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(r.get("scryfall_id") or r.get("id")): r for r in rows}


def _oracles(sf: FakeScryfall) -> set[str]:
    return {o for c in sf.cards if (o := bulk._oracle(c))}


async def test_the_copy_builds_from_scryfalls_bulk_file(tmp_path: Path) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service = _service(sf, tmp_path)
    copy = service.copy
    assert copy is not None and copy.as_of is None and copy.due()
    assert await copy.refresh() is True
    assert [u.split("?")[0] for u in sf.bulk_requests] == [
        "https://scryfall.test/bulk-data",
        f"https://data.scryfall.io{FILE}",
    ]
    assert copy.as_of == AS_OF
    assert (tmp_path / COPY_FILE).is_file()
    assert sorted(p.name for p in tmp_path.iterdir()) == [COPY_FILE]
    client = service.scryfall
    for oid in _oracles(sf):
        live = await client.prints(oid)
        kept = await copy.prints(oid)
        assert kept is not None and kept["total_cards"] == live["total_cards"], oid
        assert _by_id(kept["cards"]) == _by_id(live["cards"]), oid
        assert kept["has_more"] is live["has_more"] is False
        oldest = (await copy.prints(oid, order="oldest"))["cards"]
        assert [c["released_at"] for c in oldest] == sorted(c["released_at"] for c in live["cards"]), oid
        cheapest = (await copy.prints(oid, order="cheapest"))["cards"]
        usd = [float(c["prices"]["usd"]) for c in cheapest if c["prices"].get("usd")]
        assert usd == sorted(usd), oid
        assert all(c["prices"].get("usd") for c in cheapest[: len(usd)]), oid
    live_of = await client.printings_of(sorted(_oracles(sf)))
    kept_of = copy.printings_of_now(sorted(_oracles(sf)))
    assert set(kept_of) == set(live_of)
    for oid, rows in live_of.items():
        assert _by_id(kept_of[oid]) == _by_id(rows), oid
    foil = (await copy.prints(AESI, finish="foil"))["cards"]
    assert foil and all("foil" in c["finishes"] for c in foil)
    one = (await copy.prints(AESI, set_code="cmr", number="365"))["cards"]
    assert [(c["set"], c["collector_number"]) for c in one] == [("cmr", "365")]
    assert await copy.oracle_of("aesi, tyrant of gyre strait") == (AESI, "Aesi, Tyrant of Gyre Strait")
    assert await copy.prints("00000000-0000-0000-0000-000000000000") is None


async def test_a_live_failure_serves_printings_from_the_copy_with_its_date(tmp_path: Path) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service = _service(sf, tmp_path)
    assert await service.copy.refresh()
    live = await service.printings(AESI)
    assert "from_local_copy" not in live and "as_of" not in live

    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "12"}, json={"object": "error"})

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"object": "error"})

    def no_card(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"object": "error", "details": "no printings found"})

    for handler in (down, failing, limited):
        service.scryfall = ScryfallClient(
            "https://scryfall.test",
            min_interval=0.0,
            http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        out = await service.printings(AESI)
        assert out["from_local_copy"] is True, handler
        assert out["as_of"] == AS_OF and out["prices_as_of"] == AS_OF
        assert out["as_of_note"] == "As of 3 Nov 2026 \u00b7 Scryfall can't be reached right now"
        assert "verif" not in out["as_of_note"].lower()
        assert _by_id(out["cards"]) == _by_id(live["cards"])
        assert [c["scryfall_id"] for c in out["cards"]] == [c["scryfall_id"] for c in live["cards"]]
    service.scryfall = ScryfallClient(
        "https://scryfall.test",
        min_interval=0.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(no_card)),
    )
    with pytest.raises(ScanError) as err:
        await service.printings(AESI)
    assert err.value.kind == "not_found"
    service.copy = PrintingsCopy(tmp_path / "none", lambda: service.scryfall)
    service.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=httpx.AsyncClient(transport=httpx.MockTransport(down))
    )
    with pytest.raises(ScanError) as err:
        await service.printings(AESI)
    assert err.value.kind == "unavailable"


async def test_the_tool_and_the_picker_say_the_printings_are_from_the_copy(stack: Stack) -> None:
    sf = stack.sf
    service = stack.gw.scan
    assert service.copy is not None and service.copy.path.parent == stack.h.settings.data_dir
    _offer(sf, _gz(sf.cards))
    service.copy.min_printings = 1
    assert await service.copy.refresh()

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    service.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=httpx.AsyncClient(transport=httpx.MockTransport(down))
    )
    token = await mcp_token(stack.h)
    line = "As of 3 Nov 2026 \u00b7 Scryfall can't be reached right now"
    for args in ({"oracle_id": AESI}, {"name": "Aesi, Tyrant of Gyre Strait"}):
        out = (await call(stack.h, token, "card_printings", args))["structuredContent"]
        assert out["ok"] is True, out
        assert out["from_local_copy"] is True and out["as_of"] == AS_OF, out
        assert out["note"].split("\n")[:2] == [line, "Prices are from that day, not today."], out
        assert out["note"].split("\n")[0] == bulk.as_of_line(out["as_of"]), out
        assert [c["set"] for c in out["cards"]] == ["sld", "dsc", "plst", "cmr"], out
        if "name" in args:
            assert out["name"] == "Aesi, Tyrant of Gyre Strait", out
    b = Browser(stack.h)
    await b.login("/scan")
    try:
        r = await b.http.get("/scan/api/prints", params={"oracle_id": AESI})
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["from_local_copy"] is True and data["as_of"] == AS_OF and data["as_of_note"] == line
        assert data["as_of_note"] == bulk.as_of_line(data["as_of"])
        assert r.headers["cache-control"] == "no-store"
    finally:
        await b.aclose()


async def test_a_damaged_or_cut_off_download_keeps_the_old_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    good = _gz(sf.cards)
    _offer(sf, good)
    service = _service(sf, tmp_path)
    copy = service.copy
    assert await copy.refresh()
    before = await copy.prints(AESI)
    monkeypatch.setattr(bulk, "COPY_TTL", 0)
    damaged = {
        "cut off": good[: len(good) // 2],
        "not gzip": b"<html>not the file</html>",
        "not JSON": gzip.compress(b'{"object": "card", "name": "Sol R\n'),
        "too short": _gz(sf.cards[:1]),
    }
    copy.min_printings = 2
    for why, body in damaged.items():
        _offer(sf, body, updated_at=DAY_B)
        copy._next_try = 0.0
        assert await copy.refresh() is False, why
        assert copy.as_of == AS_OF, why
        assert await copy.prints(AESI) == before, why
        assert sorted(p.name for p in tmp_path.iterdir()) == [COPY_FILE, COPY_FILE + ".next"], why
    _offer(sf, good, updated_at=DAY_B)
    n = len(sf.bulk_requests)
    assert await copy.refresh() is False and len(sf.bulk_requests) == n
    copy._next_try = 0.0
    assert await copy.refresh() is True and copy.as_of == AS_OF_B


async def test_the_refresh_is_skipped_while_the_copy_is_younger_than_a_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service = _service(sf, tmp_path)
    assert await service.copy.refresh()
    n = len(sf.bulk_requests)
    _offer(sf, _gz(sf.cards), updated_at=DAY_B)
    assert not service.copy.due()
    assert await service.copy.refresh() is False
    again = PrintingsCopy(tmp_path, lambda: service.scryfall)
    assert not again.due() and await again.refresh() is False
    assert len(sf.bulk_requests) == n, "a copy younger than a day asked Scryfall again"
    assert 0 < again.age() < 60
    monkeypatch.setattr(bulk, "COPY_TTL", 0)
    _offer(sf, _gz(sf.cards), updated_at=DAY_A)
    assert await again.refresh() is False
    assert [u.split("?")[0] for u in sf.bulk_requests[n:]] == ["https://scryfall.test/bulk-data"]


def test_the_copy_is_downloaded_at_most_once_a_day_and_never_in_a_starts_way() -> None:
    assert bulk.COPY_TTL >= 24 * 3600
    assert bulk.RETRY_AFTER_FAILURE >= 3600
    assert bulk.START_DELAY >= 30


async def test_the_event_loop_keeps_turning_while_the_copy_builds(tmp_path: Path) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(_many(sf, LOOP_PRINTINGS)))
    service = _service(sf, tmp_path)
    with _Ticker() as ticker:
        started = time.monotonic()
        assert await service.copy.refresh()
        took = time.monotonic() - started
        longest = await ticker.done()
    assert took > 0.5, f"the build took {took:.2f} s: too short to say anything about the loop"
    budget = max(LOOP_STALL, took * LOOP_STALL_SHARE)
    print(f"loop stall {longest:.2f} s of a {took:.2f} s build (budget {budget:.2f} s)")
    assert longest < budget, f"the event loop stalled {longest:.2f} s while the copy was built ({took:.1f} s)"
    assert service.copy.meta()["count"] == str(LOOP_PRINTINGS)


def test_the_build_leaves_the_garbage_collector_nothing_to_walk(tmp_path: Path) -> None:
    sf = FakeScryfall()
    gz = tmp_path / "default-cards.jsonl.gz"
    gz.write_bytes(_gz(_many(sf, 8000)))
    gc.collect()
    base = len(gc.get_objects(2))
    grew = [0]

    def watch(phase: str, info: dict[str, Any]) -> None:
        if phase == "stop":
            grew[0] = max(grew[0], len(gc.get_objects(2)) - base)

    gc.callbacks.append(watch)
    try:
        count = bulk.build(gz, tmp_path / COPY_FILE, {"updated_at": DAY_A}, min_printings=1)
    finally:
        gc.callbacks.remove(watch)
    assert count == 8000
    assert grew[0] < 1000, f"the oldest generation grew by {grew[0]} objects while the copy was built"


async def test_a_gateway_under_test_downloads_nothing(stack: Stack) -> None:
    copy = stack.gw.scan.copy
    assert copy is not None
    assert await copy.refresh() is False
    assert stack.sf.bulk_requests == ["https://scryfall.test/bulk-data"]
    assert not copy.path.exists()
    assert stack.sf.requests == []


def _switchable(sf: FakeScryfall, folder: Path) -> tuple[ScanService, dict[str, bool]]:
    state = {"on": True}
    service = _service(sf, folder)
    service.copy = PrintingsCopy(folder, lambda: service.scryfall, lambda: state["on"])
    service.copy.min_printings = 1
    return service, state


def _down() -> httpx.AsyncClient:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    return httpx.AsyncClient(transport=httpx.MockTransport(down))


async def test_turned_off_the_copy_is_deleted_and_never_downloaded(tmp_path: Path) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service, state = _switchable(sf, tmp_path)
    copy = service.copy
    assert await copy.refresh() and copy.path.exists()
    for leftover in (COPY_FILE + ".new", COPY_FILE + ".download.gz", COPY_FILE + ".next"):
        (tmp_path / leftover).write_bytes(b"left over")
    assert (await copy.prints(AESI)) is not None

    state["on"] = False
    copy.setting_changed("printings_copy")
    assert sorted(p.name for p in tmp_path.iterdir()) == [], "turned off, the copy's files are deleted"
    n = len(sf.bulk_requests)
    assert not copy.due() and await copy.refresh() is False
    assert len(sf.bulk_requests) == n, "turned off, it downloaded"
    (tmp_path / COPY_FILE).write_bytes(b"x")
    assert await copy.refresh() is False and not (tmp_path / COPY_FILE).exists()

    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=_down())
    with pytest.raises(ScanError) as err:
        await service.printings(AESI)
    assert err.value.kind == "unavailable"
    assert await copy.prints(AESI) is None and await copy.oracle_of("Sol Ring") is None

    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=sf.client())
    state["on"] = True
    copy.setting_changed("printings_copy")
    assert copy.due()
    assert await copy.refresh() is True and copy.as_of == AS_OF
    assert len(sf.bulk_requests) == n + 2


async def test_the_settings_row_turns_the_copy_off_and_on(stack: Stack) -> None:
    from mtg_gateway import settings_page
    from mtg_gateway.config import MANAGED_SETTINGS

    spec = MANAGED_SETTINGS["printings_copy"]
    assert spec.kind == "bool" and spec.default is True and spec.env == "" and not spec.restart
    assert settings_page.TEXT["printings_copy"] == (
        "Keep a local copy of card printings",
        "Used only when Scryfall can't be reached. About 55 MB, refreshed daily. Turning it off "
        "deletes the copy.",
    )
    live = stack.gw.decks.live
    copy = stack.gw.scan.copy
    assert copy.enabled is True
    _offer(stack.sf, _gz(stack.sf.cards))
    copy.min_printings = 1
    assert await copy.refresh() and copy.path.exists()
    live.set("printings_copy", False, by="admin-1")
    assert copy.enabled is False and not copy.path.exists()
    live.set("printings_copy", True, by="admin-1")
    assert copy.enabled is True and copy.due()
    assert await copy.refresh() and copy.path.exists()


async def test_as_of_is_an_iso_date_time_with_one_wording(tmp_path: Path) -> None:
    from datetime import datetime

    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service = _service(sf, tmp_path)
    assert await service.copy.refresh()

    def limited(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "12"}, json={"object": "error"})

    def failing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, json={"object": "error"})

    notes = set()
    for http in (
        _down(),
        httpx.AsyncClient(transport=httpx.MockTransport(limited)),
        httpx.AsyncClient(transport=httpx.MockTransport(failing)),
    ):
        service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=http)
        out = await service.printings(AESI)
        when = datetime.fromisoformat(out["as_of"])
        assert when.tzinfo is not None and when.isoformat() == out["as_of"] == AS_OF
        notes.add(out["as_of_note"])
    assert notes == {"As of 3 Nov 2026 \u00b7 Scryfall can't be reached right now"}


async def test_a_restart_waits_for_the_next_try(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sf = FakeScryfall()
    sf.bulk_index = None
    service = _service(sf, tmp_path)
    assert await service.copy.refresh() is False
    for _restart in range(3):
        again = PrintingsCopy(tmp_path, lambda: service.scryfall)
        assert not again.due() and await again.refresh() is False
    assert len(sf.bulk_requests) == 1, sf.bulk_requests

    other = tmp_path / "bad"
    sf2 = FakeScryfall()
    _offer(sf2, b"<html>not the file</html>")
    service2 = _service(sf2, other)
    assert await service2.copy.refresh() is False and not service2.copy.path.exists()
    restarted = PrintingsCopy(other, lambda: service2.scryfall)
    assert restarted._next_try - time.time() > bulk.RETRY_AFTER_BAD_FILE - 60
    for _restart in range(3):
        assert await PrintingsCopy(other, lambda: service2.scryfall).refresh() is False
    assert [u for u in sf2.bulk_requests if u.endswith(".gz")] == [f"https://data.scryfall.io{FILE}"]

    third = tmp_path / "same"
    sf3 = FakeScryfall()
    _offer(sf3, _gz(sf3.cards))
    service3 = _service(sf3, third)
    assert await service3.copy.refresh()
    assert not (third / (COPY_FILE + ".next")).exists()
    monkeypatch.setattr(bulk, "COPY_TTL", 0)
    assert await service3.copy.refresh() is False
    n = len(sf3.bulk_requests)
    assert await PrintingsCopy(third, lambda: service3.scryfall).refresh() is False
    assert len(sf3.bulk_requests) == n


async def test_a_damaged_copy_is_logged_once_without_a_traceback(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    service = _service(sf, tmp_path)
    assert await service.copy.refresh()
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=_down())
    data = service.copy.path.read_bytes()
    service.copy.path.write_bytes(data[:4096] + b"\0" * (len(data) - 4096))
    caplog.set_level(logging.INFO)
    for _open in range(4):
        with pytest.raises(ScanError) as err:
            await service.printings(AESI)
        assert err.value.kind == "unavailable"
    said = [r for r in caplog.records if "copy of Scryfall's printings" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in said]
    assert said[0].levelno == logging.WARNING and said[0].exc_info is None
    assert service.copy.due()
    service.copy.path.write_bytes(b"not a database at all")
    for _open in range(3):
        with pytest.raises(ScanError):
            await service.printings(AESI)
    said = [r for r in caplog.records if "copy of Scryfall's printings" in r.getMessage()]
    assert len(said) == 2 and all(r.exc_info is None for r in said), [r.getMessage() for r in said]


def _streaming(sf: FakeScryfall, body: bytes, chunk: int, on_chunk=None, fail_after: int | None = None):
    served = {"chunks": 0}

    async def pieces():
        for n, i in enumerate(range(0, len(body), chunk), 1):
            if fail_after is not None and n > fail_after:
                raise httpx.ReadError("connection reset")
            served["chunks"] = n
            yield body[i : i + chunk]
            if on_chunk is not None:
                on_chunk(n)
            await asyncio.sleep(0)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == FILE:
            sf.bulk_requests.append(str(request.url))
            return httpx.Response(
                200,
                content=pieces(),
                headers={"content-type": "application/gzip", "content-length": str(len(body))},
            )
        return sf.handle(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(handle)), served


async def test_turning_it_off_during_a_download_stops_the_transfer_at_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    sf = FakeScryfall()
    body = _gz(_many(sf, 3000))
    _offer(sf, body)
    service, state = _switchable(sf, tmp_path)
    copy = service.copy
    pieces = len(body) // 2048 + 1

    def off_at(n: int) -> None:
        if n == 3:
            state["on"] = False
            copy.setting_changed("printings_copy")

    client, served = _streaming(sf, body, 2048, on_chunk=off_at)
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
    caplog.set_level(logging.INFO)
    assert pieces > 20
    assert await copy.refresh() is False
    assert served["chunks"] <= 5, f"{served['chunks']} of {pieces} pieces read after Off at the 3rd"
    assert sorted(p.name for p in tmp_path.iterdir()) == [], "Off left files behind"
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING and "bulk" in r.name]
    assert warned == [], [r.getMessage() for r in warned]

    state["on"] = True
    copy.setting_changed("printings_copy")

    def off_and_on_at(n: int) -> None:
        if n == 3:
            state["on"] = False
            copy.setting_changed("printings_copy")
            state["on"] = True
            copy.setting_changed("printings_copy")

    client, served = _streaming(sf, body, 2048, on_chunk=off_and_on_at)
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
    assert await copy.refresh() is False and served["chunks"] <= 5
    assert copy.due(), "Off then On left a wait before the next download"
    assert not copy.next_path.exists()
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING and "bulk" in r.name]
    assert warned == [], [r.getMessage() for r in warned]
    client, served = _streaming(sf, body, 1 << 16)
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
    assert await copy.refresh() is True and copy.as_of == AS_OF


async def test_only_a_file_received_whole_and_found_damaged_waits_a_day(tmp_path: Path) -> None:

    def waits(folder: Path) -> float:
        return PrintingsCopy(folder, lambda: None)._next_try - time.time()

    sf = FakeScryfall()
    body = _gz(sf.cards)
    _offer(sf, body)

    def answer_503(request: httpx.Request) -> httpx.Response:
        if request.url.path == FILE:
            return httpx.Response(503, json={"object": "error"})
        return sf.handle(request)

    cases: dict[str, tuple[httpx.AsyncClient, float]] = {
        "503 on the file": (
            httpx.AsyncClient(transport=httpx.MockTransport(answer_503)),
            bulk.RETRY_AFTER_FAILURE,
        ),
        "connection reset part way": (_streaming(sf, body, 512, fail_after=2)[0], bulk.RETRY_AFTER_FAILURE),
    }
    damaged = FakeScryfall()
    _offer(damaged, b"<html>not the file</html>")
    cases["received whole, not a gzip file"] = (damaged.client(), bulk.RETRY_AFTER_BAD_FILE)
    for why, (client, wait) in cases.items():
        folder = tmp_path / why.replace(" ", "-")
        service = _service(sf, folder)
        service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
        assert await service.copy.refresh() is False, why
        assert wait - 60 < waits(folder) <= wait, (why, waits(folder) / 3600)
        assert sorted(p.name for p in folder.iterdir()) == [COPY_FILE + ".next"], why
    assert bulk.RETRY_AFTER_FAILURE == 6 * 3600 and bulk.RETRY_AFTER_BAD_FILE == 24 * 3600


def test_one_wording_for_the_copys_day_on_the_tools_and_the_pages() -> None:
    assert bulk.as_of_line(AS_OF) == "As of 3 Nov 2026 \u00b7 Scryfall can't be reached right now"
    late = "2026-01-21T23:30:00-05:00"
    assert bulk.as_of_line(late) == "As of 22 Jan 2026 \u00b7 Scryfall can't be reached right now"
    for unread in (None, "", "soon"):
        assert (
            bulk.as_of_line(unread)
            == "From the gateway's own copy \u00b7 Scryfall can't be reached right now"
        )
        assert bulk.prices_line(unread) == "Prices are from that copy, not today."
    assert bulk.prices_line(AS_OF) == "Prices are from that day, not today."
    for line in (bulk.as_of_line(AS_OF), bulk.as_of_line(None)):
        assert "price" not in line.lower()


async def test_a_stopped_download_says_why_it_stopped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    sf = FakeScryfall()
    body = _gz(_many(sf, 3000))
    _offer(sf, body)
    caplog.set_level(logging.INFO, logger="mtg_gateway.scan.bulk")

    service, state = _switchable(sf, tmp_path / "off")
    copy = service.copy

    def off_at(n: int) -> None:
        if n == 3:
            state["on"] = False
            copy.setting_changed("printings_copy")

    client, _ = _streaming(sf, body, 2048, on_chunk=off_at)
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
    assert await copy.refresh() is False
    said = [r.getMessage() for r in caplog.records if "stopped" in r.getMessage()]
    assert said == ["download of Scryfall's printings stopped: the local copy was turned off"], said

    caplog.clear()
    service, _ = _switchable(sf, tmp_path / "shutdown")
    closing = service.copy

    def shut_at(n: int) -> None:
        if n == 3:
            closing.close()

    client, served = _streaming(sf, body, 2048, on_chunk=shut_at)
    service.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=client)
    assert await closing.refresh() is False and served["chunks"] <= 5
    said = [r.getMessage() for r in caplog.records if "stopped" in r.getMessage()]
    assert said == ["download of Scryfall's printings stopped: the gateway is shutting down"], said
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warned == [], [r.getMessage() for r in warned]
