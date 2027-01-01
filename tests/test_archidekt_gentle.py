from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx
import pytest

from mtg_gateway import archidekt as ark_mod
from mtg_gateway.archidekt import ArchidektClient, ArchidektError, Pacer
from mtg_gateway.config import Settings, load_settings
from tests.fake_archidekt import FakeArchidekt
from tests.test_backup_and_config import _write_secrets

ROOT = Path(__file__).resolve().parent.parent


def _client(ark: FakeArchidekt, **kw) -> ArchidektClient:
    pacer = Pacer(0.0, kw.pop("max_per_minute", 0))
    return ArchidektClient("https://archidekt.com/api", "test", pacer, http=ark.client(), **kw)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(ark_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(ark_mod.random, "uniform", lambda lo, hi: hi)
    return waits


def _reads(ark: FakeArchidekt, path: str) -> int:
    return sum(1 for m, p in ark.calls if m == "GET" and p == path)


async def test_the_per_minute_cap_makes_extra_requests_wait_not_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Pacer, "WINDOW", 0.4)
    ark = FakeArchidekt()
    client = _client(ark, max_per_minute=2)
    started = time.monotonic()
    for _ in range(3):
        await client.search_decks(name="Sample")
    elapsed = time.monotonic() - started
    assert _reads(ark, "/api/decks/v3/") == 3
    assert elapsed >= 0.35, elapsed


async def test_no_cap_means_no_wait() -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    started = time.monotonic()
    for _ in range(5):
        await client.search_decks(name="Sample")
    assert time.monotonic() - started < 0.3


async def test_a_read_that_gets_5xx_is_retried_with_growing_jittered_waits(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(503, None), (502, None)]
    client = _client(ark, retries=2, backoff_base=1.0)
    out = await client.search_decks(name="Sample")
    assert out["decks"]
    assert _reads(ark, "/api/decks/v3/") == 3
    assert sleeps == [1.0, 2.0]
    assert client.stats["retries"] == 2 and client.stats["failures"] == 0


async def test_timeouts_are_retried_then_fail_loudly(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(httpx.ReadTimeout("slow"), None)] * 3
    client = _client(ark, retries=2, backoff_base=1.0)
    with pytest.raises(ArchidektError) as err:
        await client.search_decks(name="Sample")
    assert err.value.kind == "unavailable"
    assert len(ark.calls) == 3 and len(sleeps) == 2
    assert client.stats["failures"] == 1


async def test_backoff_is_capped(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(500, None)] * 4
    client = _client(ark, retries=4, backoff_base=8.0)
    await client.search_decks(name="Sample")
    assert sleeps == [8.0, ark_mod.BACKOFF_CAP, ark_mod.BACKOFF_CAP, ark_mod.BACKOFF_CAP]


async def test_writes_are_never_retried(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark, retries=3)
    token = (await client.login("alice", "pw-alice"))["access"]
    ark.calls.clear()
    ark.inject = [(503, None)]
    with pytest.raises(ArchidektError):
        await client.update_deck(token, "42", {"name": "Renamed"})
    assert len(ark.calls) == 1 and sleeps == []


async def test_a_429_is_not_retried_and_pauses_every_call(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "30")]
    client = _client(ark, retries=3)
    with pytest.raises(ArchidektError) as err:
        await client.get_deck(None, "42")
    assert err.value.kind == "rate_limited" and len(ark.calls) == 1 and sleeps == []
    for call in (client.search_decks(name="Sample"), client.get_deck(None, "42")):
        with pytest.raises(ArchidektError) as again:
            await call
        assert again.value.kind == "rate_limited" and len(ark.calls) == 1
        assert "its requests are paused" in str(again.value)
    assert client.stats["rate_limited"] == 3


async def test_a_429_on_a_search_pauses_only_lists_and_searches(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark, retries=3)
    token = (await client.login("alice", "pw-alice"))["access"]
    ark.calls.clear()
    ark.inject = [(429, "30")]
    for call in (
        client.search_decks(name="Sample"),
        client.search_decks(name="Other"),
        client.list_decks(token, "alice"),
        client.packages_list(token),
    ):
        with pytest.raises(ArchidektError) as err:
            await call
        assert err.value.kind == "rate_limited" and 0 < err.value.retry_after <= 30
        assert "its deck lists and searches are paused for now" in str(err.value)
    assert len(ark.calls) == 1 and sleeps == []
    assert client.pacer.paused() is False
    assert (await client.get_deck(None, "42")).id == "42"
    await client.update_deck(token, "42", {"name": "Renamed"})
    assert ark.decks[42]["name"] == "Renamed"


async def test_refused_searches_never_pause_the_rest_and_end_with_the_wait(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    for n in range(8):
        ark.inject = [(429, "30")]
        with pytest.raises(ArchidektError):
            await client.search_decks(name=f"Sample {n}")
        await ark_mod.asyncio.sleep(31)
    assert len(ark.calls) == 8 and client.pacer.paused() is False
    assert (await client.search_decks(name="Sample"))["decks"]


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    now = [1000.0]
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(ark_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(ark_mod.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(ark_mod.random, "uniform", lambda lo, hi: 0.0)
    return waits


async def test_an_apply_waits_out_a_429_and_sends_the_read_again(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "30")]
    client = _client(ark)
    note: dict = {}
    token = ark_mod.patient.set(ark_mod.Patience())
    noted = ark_mod.wait_note.set(note)
    try:
        out = await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
        ark_mod.wait_note.reset(noted)
    assert out["decks"]
    assert _reads(ark, "/api/decks/v3/") == 2
    assert clock == [30.0]
    assert client.stats["rate_limit_waits"] == 1 and client.stats["failures"] == 0
    assert "waiting_for_archidekt" not in note


async def test_an_apply_waits_out_a_429_on_a_write_too(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    login = (await client.login("alice", "pw-alice"))["access"]
    ark.calls.clear()
    ark.inject = [(429, "5")]
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        await client.update_deck(login, "42", {"name": "Renamed"})
    finally:
        ark_mod.patient.reset(token)
    assert [m for m, _p in ark.calls] == ["PATCH", "PATCH"]
    assert clock == [5.0]


async def test_an_apply_gives_up_after_a_bounded_number_of_waits(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "1")] * (ark_mod.RATE_LIMIT_WAITS + 1)
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited"
    assert str(err.value) == ark_mod.PATIENCE_SPENT
    assert clock == [1.0] * ark_mod.RATE_LIMIT_WAITS
    assert _reads(ark, "/api/decks/v3/") == ark_mod.RATE_LIMIT_WAITS + 1


async def test_an_apply_s_sixth_wait_is_reached_and_the_seventh_send_goes_through(
    clock: list[float],
) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "1")] * ark_mod.RATE_LIMIT_WAITS
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        out = await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert out["decks"]
    assert clock == [1.0] * 6 and _reads(ark, "/api/decks/v3/") == 7


async def test_an_apply_s_429s_never_open_the_breaker_for_everyone(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "1")] * 10
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        with pytest.raises(ArchidektError):
            await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    ark.inject = []
    await ark_mod.asyncio.sleep(2.0)
    out = await client.search_decks(name="Sample")
    assert out["decks"]


async def test_outside_an_apply_429s_still_count_towards_the_breaker(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "0")] * 5
    client = _client(ark)
    for _ in range(5):
        with pytest.raises(ArchidektError) as err:
            await client.get_deck(None, "42")
        assert err.value.kind == "rate_limited"
    with pytest.raises(ArchidektError) as err:
        await client.get_deck(None, "42")
    assert err.value.kind == "unavailable" and str(err.value) == (
        "Archidekt failed several times in a row, so its requests are paused for now. Try again later."
    )
    assert err.value.sent is False
    assert _reads(ark, "/api/decks/42/") == 5


async def test_the_wait_allowance_covers_the_whole_apply_not_each_request(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        ark.inject = [(429, "120"), (429, "120")]
        await client.search_decks(name="Sample")
        ark.inject = [(429, "120"), (429, "120")]
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="Other")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited" and str(err.value) == ark_mod.PATIENCE_SPENT
    assert clock == [120.0, 120.0] and sum(clock) <= ark_mod.RATE_LIMIT_WAIT_TOTAL
    assert _reads(ark, "/api/decks/v3/") == 4


async def test_the_wait_count_covers_the_whole_apply_too(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        for name in ("a", "b", "c"):
            ark.inject = [(429, "1"), (429, "1")]
            await client.search_decks(name=name)
        ark.inject = [(429, "1")]
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="d")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited" and len(clock) == 6


async def test_a_retry_after_longer_than_what_is_left_stops_the_apply_at_once(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "3600")]
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited" and str(err.value) == ark_mod.PATIENCE_SPENT
    assert clock == [] and _reads(ark, "/api/decks/v3/") == 1


async def test_an_apply_waits_as_long_as_archidekt_asks_past_the_shared_cap(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "200")]
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert clock == [200.0] and _reads(ark, "/api/decks/v3/") == 2


async def test_a_call_the_pacer_refuses_is_marked_not_sent(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    client.pacer.record(False, 20.0)
    with pytest.raises(ArchidektError) as err:
        await client.search_decks(name="Sample")
    assert err.value.kind == "rate_limited" and err.value.sent is False and ark.calls == []


async def test_retries_count_towards_the_breaker(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(503, None)] * 5
    client = _client(ark, retries=4)
    with pytest.raises(ArchidektError):
        await client.search_decks(name="Sample")
    assert len(ark.calls) == 5
    with pytest.raises(ArchidektError) as err:
        await client.search_decks(name="Sample")
    assert "paused" in str(err.value) and len(ark.calls) == 5


@pytest.mark.parametrize(
    ("value", "seconds"),
    [
        ("120", 120.0),
        (" 7 ", 7.0),
        ("0", 0.0),
        ("9" * 5000, float("inf")),
        (None, ark_mod.DEFAULT_RETRY_AFTER),
        ("", ark_mod.DEFAULT_RETRY_AFTER),
        ("soon", ark_mod.DEFAULT_RETRY_AFTER),
        ("-5", ark_mod.DEFAULT_RETRY_AFTER),
        ("1.5", ark_mod.DEFAULT_RETRY_AFTER),
        ("Wed, 99 Foo 2026 25:61:00 GMT", ark_mod.DEFAULT_RETRY_AFTER),
    ],
)
def test_retry_after_seconds_reads_delay_seconds_and_falls_back_on_garbage(value, seconds) -> None:
    assert ark_mod.retry_after_seconds(value, now=1_000_000.0) == seconds


def test_retry_after_seconds_reads_an_http_date() -> None:
    now = 1_791_000_000.0
    ahead = "Sat, 03 Oct 2026 04:01:30 GMT"
    assert ark_mod.retry_after_seconds(ahead, now=now) == 90.0
    assert ark_mod.retry_after_seconds("Sat, 03 Oct 2026 03:59:00 GMT", now=now) == 0.0
    assert ark_mod.retry_after_seconds("Saturday, 03-Oct-26 04:01:30 GMT", now=now) == 90.0


def test_pacer_record_caps_the_pause_and_keeps_the_longest(clock: list[float]) -> None:
    pacer = Pacer(0.0)
    assert pacer.retry_wait() == 0.0 and not pacer.paused()
    pacer.record(False, 10_000.0)
    assert pacer.retry_wait() == Pacer.MAX_RETRY_AFTER and pacer.paused()
    pacer.record(False, 5.0)
    assert pacer.retry_wait() == Pacer.MAX_RETRY_AFTER
    pacer.record(True)
    assert pacer.retry_wait() == Pacer.MAX_RETRY_AFTER


def test_pacer_without_a_retry_after_sets_no_pause(clock: list[float]) -> None:
    pacer = Pacer(0.0)
    pacer.record(False, None)
    pacer.record(False, 0.0)
    assert pacer.retry_wait() == 0.0 and not pacer.paused()


async def test_retry_wait_counts_down_and_never_goes_below_zero(clock: list[float]) -> None:
    pacer = Pacer(0.0)
    pacer.record(False, 30.0)
    await ark_mod.asyncio.sleep(10.0)
    assert pacer.retry_wait() == 20.0
    await ark_mod.asyncio.sleep(25.0)
    assert pacer.retry_wait() == 0.0 and not pacer.paused()


@pytest.mark.parametrize(
    ("header", "paused_for"),
    [
        ("45", 45.0),
        (None, ark_mod.DEFAULT_RETRY_AFTER),
        ("later", ark_mod.DEFAULT_RETRY_AFTER),
        ("100000", Pacer.MAX_RETRY_AFTER),
    ],
)
async def test_a_429_pauses_for_what_retry_after_says(clock: list[float], header, paused_for) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, header)]
    client = _client(ark)
    with pytest.raises(ArchidektError):
        await client.get_deck(None, "42")
    assert client.pacer.retry_wait() == paused_for


async def test_a_429_with_an_http_date_pauses_until_that_date(clock: list[float]) -> None:
    from email.utils import formatdate

    ark = FakeArchidekt()
    ark.inject = [(429, formatdate(time.time() + 90, usegmt=True))]
    client = _client(ark)
    with pytest.raises(ArchidektError):
        await client.get_deck(None, "42")
    assert 88.0 <= client.pacer.retry_wait() <= 90.0


async def test_an_apply_shows_the_wait_while_it_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    during: list[dict] = []
    note: dict = {"sent_entries": 3}

    async def fake_sleep(seconds: float) -> None:
        during.append(dict(note))
        now[0] += seconds

    monkeypatch.setattr(ark_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(ark_mod.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(ark_mod.random, "uniform", lambda lo, hi: 0.4)
    ark = FakeArchidekt()
    ark.inject = [(429, "12")]
    client = _client(ark)
    token, noted = ark_mod.patient.set(ark_mod.Patience()), ark_mod.wait_note.set(note)
    try:
        await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
        ark_mod.wait_note.reset(noted)
    assert during == [{"sent_entries": 3, "waiting_for_archidekt": 13}]
    assert note == {"sent_entries": 3}


async def test_an_apply_waits_out_a_pause_that_was_already_running(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    client.pacer.record(False, 20.0)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert clock == [20.0] and _reads(ark, "/api/decks/v3/") == 1
    assert client.stats["rate_limited"] == 1 and client.stats["rate_limit_waits"] == 1


async def test_outside_an_apply_a_running_pause_refuses_at_once(clock: list[float]) -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    client.pacer.record(False, 20.0)
    ark_mod.wait_note.set({"x": 1})
    with pytest.raises(ArchidektError) as err:
        await client.search_decks(name="Sample")
    assert err.value.kind == "rate_limited" and (
        "Archidekt asked the gateway to slow down, so its requests are paused for now. Try again later."
    ) == str(err.value)
    assert 20 <= err.value.retry_after <= 21
    assert clock == [] and ark.calls == []


async def test_an_apply_s_waits_never_add_up_past_the_total(monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(ark_mod.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(ark_mod.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(ark_mod.random, "uniform", lambda lo, hi: hi)
    ark = FakeArchidekt()
    ark.inject = [(429, "149")] * 3
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited"
    assert waits == [150.0, 150.0] and sum(waits) == ark_mod.RATE_LIMIT_WAIT_TOTAL, waits
    assert _reads(ark, "/api/decks/v3/") == 3


async def test_an_apply_no_longer_meets_the_breaker_after_five_429s_in_a_row(clock: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(429, "1")] * 10
    client = _client(ark)
    token = ark_mod.patient.set(ark_mod.Patience())
    try:
        with pytest.raises(ArchidektError) as err:
            await client.search_decks(name="Sample")
    finally:
        ark_mod.patient.reset(token)
    assert err.value.kind == "rate_limited" and str(err.value) == ark_mod.PATIENCE_SPENT
    assert _reads(ark, "/api/decks/v3/") == 7 and len(clock) == 6
    assert client.pacer._failures == 0 and client.pacer._open_until == 0.0


async def test_a_repeat_search_is_a_cache_hit_with_no_upstream_call() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    first = await client.search_decks(name="Sample")
    second = await client.search_decks(name="Sample")
    assert first == second and _reads(ark, "/api/decks/v3/") == 1
    assert client.stats == {**client.stats, "requests": 1, "cache_hits": 1}
    await client.search_decks(name="Other")
    assert _reads(ark, "/api/decks/v3/") == 2


async def test_a_fresh_deck_read_skips_the_shared_cache_and_refreshes_it() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    await client.get_deck(None, "42")
    await client.get_deck(None, "42")
    assert _reads(ark, "/api/decks/42/") == 1
    ark.decks[42]["name"] = "Renamed on Archidekt"
    assert (await client.get_deck(None, "42", fresh=True)).name == "Renamed on Archidekt"
    assert _reads(ark, "/api/decks/42/") == 2
    assert (await client.get_deck(None, "42")).name == "Renamed on Archidekt"
    assert _reads(ark, "/api/decks/42/") == 2


async def test_cached_values_are_copies() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    first = await client.search_decks(name="Sample")
    first["decks"].clear()
    assert (await client.search_decks(name="Sample"))["decks"]


async def test_cache_entries_expire(monkeypatch: pytest.MonkeyPatch) -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    now = [1000.0]
    monkeypatch.setattr(ark_mod.time, "monotonic", lambda: now[0])
    await client.get_deck(None, "42")
    now[0] += 59
    await client.get_deck(None, "42")
    assert _reads(ark, "/api/decks/42/") == 1
    now[0] += 2
    await client.get_deck(None, "42")
    assert _reads(ark, "/api/decks/42/") == 2


async def test_any_write_clears_deck_and_search_reads_but_not_cards() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60, card_cache_seconds=3600)
    token = (await client.login("alice", "pw-alice"))["access"]
    await client.get_deck(None, "42")
    await client.resolve_card(token, "Sol Ring")
    cards_before = _reads(ark, "/api/cards/v2/")
    await client.update_deck(token, "42", {"name": "Renamed"})
    renamed = await client.get_deck(None, "42")
    assert renamed.name == "Renamed" and _reads(ark, "/api/decks/42/") == 2
    await client.resolve_card(token, "Sol Ring")
    assert _reads(ark, "/api/cards/v2/") == cards_before


def _gate_sends(client: ArchidektClient, method: str, *, before: bool = False) -> asyncio.Event:
    gate = asyncio.Event()
    send = client._send

    async def gated(m: str, path: str, **kw):
        if m == method and before:
            await gate.wait()
        value = await send(m, path, **kw)
        if m == method and not before:
            await gate.wait()
        return value

    client._send = gated
    return gate


async def test_a_read_that_overlaps_a_write_is_not_kept() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    token = (await client.login("alice", "pw-alice"))["access"]
    gate = _gate_sends(client, "GET")
    read = asyncio.create_task(client.get_deck(None, "42"))
    await asyncio.sleep(0.01)
    await client.update_deck(token, "42", {"name": "Renamed"})
    gate.set()
    assert (await read).name != "Renamed"
    assert (await client.get_deck(None, "42")).name == "Renamed"
    assert _reads(ark, "/api/decks/42/") == 2


async def test_a_read_made_while_a_write_is_out_is_not_kept() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    token = (await client.login("alice", "pw-alice"))["access"]
    gate = _gate_sends(client, "PATCH", before=True)
    write = asyncio.create_task(client.update_deck(token, "42", {"name": "Renamed"}))
    await asyncio.sleep(0.01)
    assert (await client.get_deck(None, "42")).name != "Renamed"
    gate.set()
    await write
    assert (await client.get_deck(None, "42")).name == "Renamed"
    assert _reads(ark, "/api/decks/42/") == 2


async def test_card_lookups_are_cached_per_member_never_shared() -> None:
    ark = FakeArchidekt()
    client = _client(ark, card_cache_seconds=3600)
    alice = (await client.login("alice", "pw-alice"))["access"]
    amy = (await client.login("amy", "pw-amy"))["access"]
    await client.resolve_card(alice, "Sol Ring")
    n = _reads(ark, "/api/cards/v2/")
    await client.resolve_card(alice, "Sol Ring")
    assert _reads(ark, "/api/cards/v2/") == n and client.stats["cache_hits"] >= 1
    hits = client.stats["cache_hits"]
    await client.resolve_card(amy, "Sol Ring")
    assert _reads(ark, "/api/cards/v2/") > n and client.stats["cache_hits"] == hits
    assert not any(alice in k or amy in k for k in client._cache)


async def test_signed_in_reads_are_never_cached() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=60)
    token = (await client.login("alice", "pw-alice"))["access"]
    await client.get_deck(token, "42")
    await client.get_deck(token, "42")
    await client.list_decks(token, "alice")
    await client.list_decks(token, "alice")
    assert _reads(ark, "/api/decks/42/") == 2 and _reads(ark, "/api/decks/v3/") == 2
    assert client.stats["cache_hits"] == 0


async def test_failures_are_not_cached(sleeps: list[float]) -> None:
    ark = FakeArchidekt()
    ark.inject = [(503, None)]
    client = _client(ark, cache_seconds=60)
    with pytest.raises(ArchidektError):
        await client.get_deck(None, "42")
    assert (await client.get_deck(None, "42")).id == "42"


async def test_cache_off_by_zero() -> None:
    ark = FakeArchidekt()
    client = _client(ark, cache_seconds=0, card_cache_seconds=0)
    await client.search_decks(name="Sample")
    await client.search_decks(name="Sample")
    assert _reads(ark, "/api/decks/v3/") == 2


async def test_requests_carry_the_gateways_own_user_agent() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json={"results": [], "count": 0})

    ua = Settings.__dataclass_fields__["archidekt_user_agent"].default
    client = ArchidektClient(
        "https://archidekt.com/api",
        ua,
        Pacer(0.0),
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await client.search_decks(name="x")
    assert seen == [ua] and "github.com/TheUncleBen/MTG-Assistant-Gateway" in ua
    assert "Mozilla" not in ua


GENTLE = {
    "archidekt_min_interval": 1.0,
    "archidekt_max_per_minute": 30,
    "archidekt_retries": 2,
    "archidekt_backoff_base": 1.0,
    "archidekt_cache_seconds": 60,
    "archidekt_card_cache_seconds": 3600,
}


def test_settings_defaults_and_bounds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from mtg_gateway.config import MANAGED_SETTINGS, SettingError

    _write_secrets(tmp_path, monkeypatch)
    s = load_settings()
    for attr, default in GENTLE.items():
        assert getattr(s, attr) == default == MANAGED_SETTINGS[attr].default, attr
    with pytest.raises(SettingError):
        MANAGED_SETTINGS["archidekt_max_per_minute"].parse(500)
    with pytest.raises(SettingError):
        MANAGED_SETTINGS["archidekt_min_interval"].parse(0.1)


def test_a_dev_null_copy_folder_means_no_copies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _write_secrets(tmp_path, monkeypatch)
    monkeypatch.setenv("MTG_BACKUP_DIR", str(tmp_path / "b"))
    monkeypatch.setenv("MTG_BACKUP_COPY_DIR", "/dev/null")
    s = load_settings()
    assert s.backup_copy_dir is None
    monkeypatch.setenv("MTG_BACKUP_COPY_DIR", str(tmp_path / "copies"))
    assert load_settings().backup_copy_dir == tmp_path / "copies"


@pytest.mark.parametrize("path", ["deploy/portainer-stack.yml", "deploy/compose/docker-compose.yml"])
def test_stack_files_mount_the_optional_copy_folder(path: str) -> None:
    text = (ROOT / path).read_text()
    assert "MTG_BACKUP_COPY_DIR: /backup-copy" in text
    assert "source: ${MTG_BACKUP_COPY_DIR:-/dev/null}\n        target: /backup-copy" in text


@pytest.mark.parametrize("path", ["deploy/stack.env.example", "deploy/compose/.env.example"])
def test_example_env_files_leave_the_copy_folder_empty(path: str) -> None:
    assert "\nMTG_BACKUP_COPY_DIR=\n" in (ROOT / path).read_text()


def test_entrypoint_chowns_only_a_real_copy_folder() -> None:
    text = (ROOT / "docker/entrypoint.sh").read_text()
    assert '"${MTG_BACKUP_COPY_DIR:-}"' in text and '[ -d "$d" ] && chown' in text


async def test_a_403_says_archidekt_refused_and_never_asks_to_relink() -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    ark.inject = [(403, None)]
    with pytest.raises(ArchidektError) as err:
        await client.search_decks(name="Sample")
    assert err.value.kind == "forbidden"
    assert str(err.value) == "Archidekt refused this request: injected"
    assert "relink" not in str(err.value)
    ark.inject = [(401, None)]
    with pytest.raises(ArchidektError) as auth:
        await client.get_deck("signed-in-token", "42", fresh=True)
    assert auth.value.kind == "auth" and "relink" in str(auth.value)


async def test_a_401_on_a_read_made_without_a_sign_in_never_blames_a_stored_session() -> None:
    ark = FakeArchidekt()
    client = _client(ark)
    ark.inject = [(401, None)]
    with pytest.raises(ArchidektError) as auth:
        await client.search_decks(name="Sample")
    assert auth.value.kind == "auth"
    assert str(auth.value) == "Archidekt asked for a sign-in, and this request was made without one"
    ark.inject = [(401, None)]
    with pytest.raises(ArchidektError) as anon:
        await client.get_deck(None, "42", fresh=True)
    assert str(anon.value) == "Archidekt asked for a sign-in, and this request was made without one"


def test_the_review_page_no_longer_blames_another_account_for_a_refusal() -> None:
    from mtg_gateway.pages import ERR_MESSAGES

    assert "another Archidekt account" not in ERR_MESSAGES["forbidden"]
    assert "no need to relink" in ERR_MESSAGES["forbidden"]


def test_the_user_agent_names_the_running_version() -> None:
    from mtg_gateway import __version__
    from mtg_gateway.config import USER_AGENT
    from mtg_gateway.scan.scryfall import ScryfallClient

    assert USER_AGENT.startswith(f"mtg-assistant-gateway/{__version__} (+https://github.com/")
    assert Settings.__dataclass_fields__["archidekt_user_agent"].default == USER_AGENT
    assert ScryfallClient().headers["User-Agent"] == USER_AGENT


@pytest.mark.parametrize(
    "header,body,wait",
    [
        (None, {"retry_after": 75}, 75.0),
        (None, {"retry_after": 12.5}, 12.5),
        (None, {"retry_after": 0.4}, 0.4),
        (None, {"retry_after": True}, 30.0),
        (None, {"retry_after": 10**400}, 1e9),
        ("20", {"retry_after": 75}, 20.0),
        (None, {"retry_after": "x"}, 30.0),
    ],
)
async def test_the_wait_named_in_the_answer_counts_when_no_header_names_one(
    clock: list[float], header: str | None, body: dict, wait: float
) -> None:
    headers = {"Retry-After": header} if header else {}
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, json=body, headers=headers))
    )
    client = ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=http)
    for call in (client.search_decks(name="Sample"), client.get_deck(None, "42")):
        with pytest.raises(ArchidektError) as err:
            await call
        assert err.value.retry_after == wait
