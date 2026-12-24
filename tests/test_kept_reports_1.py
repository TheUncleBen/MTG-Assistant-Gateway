from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import report_view as rv
from mtg_gateway import reports as reports_module
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckError
from mtg_gateway.forge import ForgeClient
from mtg_gateway.history_view import MAX_OFFSET, PAGE
from mtg_gateway.reports import ReportService

from .fake_archidekt import FakeArchidekt
from .test_card_models import FakeMF, FakeModelsDb
from .test_forge import BRACKETED, FakeForge, _Decks, _more, _PairDecks, _ran
from .test_forge_jobs import _until
from .test_history_page import store_report


class HeldForge(FakeForge):
    def __init__(self, hold: int = 0, **kw: Any) -> None:
        super().__init__(**kw)
        self.hold = hold
        self.posts = 0
        self.gate = asyncio.Event()

    async def answer(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/jobs":
            self.posts += 1
            if self.posts == self.hold:
                await self.gate.wait()
        return self.handler(request)

    def client(self) -> ForgeClient:
        return ForgeClient("http://forge.test", transport=httpx.MockTransport(self.answer))


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "t.sqlite")
    for sub in ("alice", "bob"):
        db.upsert_user(sub, email=None, name=None, preferred_username=None, groups=[])
    return db


def _service(
    db: Database, fake: FakeForge | None, *, decks: Any = None, client: ForgeClient | None = None
) -> ReportService:
    if client is None and fake is not None:
        client = fake.client()
    reports = ReportService(db, decks or _Decks(), None, forge=client, forge_games=4)
    reports.forge_interval = 0.02
    return reports


async def _run(reports: ReportService, sub: str = "alice", seed: int = 1, ref: str = "42") -> str:
    out = await reports.run(sub, ref, games=300, options={"seed": seed})
    return out["report_id"]


def _forge(reports: ReportService, rid: str, sub: str = "alice") -> dict[str, Any]:
    return reports.get(sub, rid)["forge"]


def _set(db: Database, rid: str, column: str, **values: Any) -> None:
    section = json.loads(db._one(f"SELECT {column} FROM reports WHERE id = ?", (rid,))[column])
    with db.tx() as c:
        c.execute(f"UPDATE reports SET {column} = ? WHERE id = ?", (json.dumps({**section, **values}), rid))


async def test_a_second_reader_of_one_simulation_waits_for_the_first_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    moved, release = threading.Event(), threading.Event()
    parses: list[int] = []
    real = rv.split_sections
    inner = threading.Lock()

    class Watched:
        def __enter__(self) -> None:
            if not inner.acquire(blocking=False):
                moved.set()
                inner.acquire()

        def __exit__(self, *exc: object) -> None:
            inner.release()

    def slow(text: str) -> Any:
        parses.append(1)
        if len(parses) == 1:
            entered.set()
            release.wait(10)
        else:
            moved.set()
        return real(text)

    entered = threading.Event()
    monkeypatch.setattr(rv, "_PARSED_LOCK", Watched())
    monkeypatch.setattr(rv, "split_sections", slow)
    block = {"tool": "goldfish_run", "ok": True, "text": f"# Goldfish\nread twice {time.monotonic_ns()}"}
    readers = [threading.Thread(target=rv.parse_goldfish, args=(block,)) for _ in range(2)]
    readers[0].start()
    assert entered.wait(10)
    readers[1].start()
    assert moved.wait(10)
    release.set()
    for reader in readers:
        reader.join(10)
    assert len(parses) == 1


async def test_the_forge_refresher_finds_unfinished_runs_without_reading_every_report(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)
    reports = _service(db, FakeForge())
    seen: list[str] = []
    before = asyncio.all_tasks()
    db._conn.set_trace_callback(seen.append)
    reports.resume_forge_runs()
    await asyncio.wait_for(asyncio.gather(*(asyncio.all_tasks() - before)), 10)
    db._conn.set_trace_callback(None)
    polls = [s for s in seen if s.lstrip().upper().startswith("SELECT") and "reports" in s]
    assert polls
    for poll in polls:
        plan = [row["detail"] for row in db._conn.execute(f"EXPLAIN QUERY PLAN {poll}")]
        assert all("INDEX" in step for step in plan if "reports" in step), (poll, plan)


async def test_a_report_of_something_else_with_the_same_cards_is_never_the_stored_one(
    tmp_path: Path,
) -> None:
    reports = _service(_db(tmp_path), None)
    first = await reports.run("alice", "42", simulate=False)
    again = await reports.run("alice", "42", simulate=False)
    assert again["report_id"] == first["report_id"] and again["reused"]
    deck = await _Decks().get_any_deck(None, "42")
    other = await reports.run_source(
        "alice", deck, source={"kind": "list", "label": "Pasted list"}, simulate=False
    )
    assert other["report_id"] != first["report_id"] and not other.get("reused")


class _RockDecks:
    async def get_any_deck(self, sub: str | None, ref: str) -> Any:
        raw = json.loads(json.dumps(FakeArchidekt().decks[42]))
        row = next(
            r
            for r in raw["cards"]
            if "Land" not in r["card"]["oracleCard"]["types"] and "Commander" not in (r["categories"] or [])
        )
        for name, mana in (("Charcoal Diamond", {"B": 1}), ("Leather Armor", None)):
            extra = json.loads(json.dumps(row))
            extra["card"]["oracleCard"].update(name=name, manaProduction=mana, types=["Artifact"])
            raw["cards"].append(extra)
        return parse_deck(raw)


async def test_a_mana_maker_is_never_listed_as_a_card_that_never_mattered(tmp_path: Path) -> None:
    db = FakeModelsDb(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])
    reports = ReportService(db, _RockDecks(), FakeMF())
    out = await reports.run("alice", "42", forge=False)
    low = rv.parse_goldfish(out["goldfish"])["honesty"]["low_impact"]
    assert "Leather Armor" in low and "Charcoal Diamond" not in low


async def test_a_report_deleted_while_research_runs_stays_deleted_and_says_so(tmp_path: Path) -> None:
    db = FakeModelsDb(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])

    class Deleting(FakeMF):
        async def call(self, tool: str, args: dict[str, Any], **kw: Any) -> Any:
            if tool == "goldfish_run":
                with db.tx() as c:
                    c.execute("DELETE FROM reports")
            return await super().call(tool, args, **kw)

    reports = ReportService(db, _Decks(), Deleting())
    with pytest.raises(DeckError) as refused:
        await reports.run("alice", "42")
    assert str(refused.value) == reports_module.REPORT_GONE
    assert reports.list("alice") == []


async def test_a_passed_model_is_not_kept_when_the_solo_test_did_not_go_through(tmp_path: Path) -> None:
    db = FakeModelsDb(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])
    name = next(c.name for c in (await _Decks().get_any_deck(None, "42")).cards if c.name != "Plains")

    class Failing(FakeMF):
        async def call(self, tool: str, args: dict[str, Any], **kw: Any) -> Any:
            out = await super().call(tool, args, **kw)
            out.is_error = tool == "goldfish_run"
            return out

    reports = ReportService(db, _Decks(), Failing([name]))
    out = await reports.run("alice", "42", options={"annotations": [{"name": name, "inert": True}]})
    assert not out["goldfish"]["ok"] and "models_kept" not in out["goldfish"]
    assert db.rows == {}


async def test_a_text_result_sent_twice_is_stored_only_once(tmp_path: Path) -> None:
    import mcp_types as types

    text = "# Goldfish run\nCommander: Aesi\n\n## Metrics\n"

    class Twice:
        async def call(self, tool: str, arguments: Any, **kwargs: Any) -> Any:
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=text)], structured_content={"result": text}
            )

    db = _db(tmp_path)
    reports = ReportService(db, _Decks(), Twice())
    out = await reports.run("alice", "42", forge=False)
    row = db._one("SELECT goldfish_json FROM reports WHERE id = ?", (out["report_id"],))
    stored = json.loads(row["goldfish_json"])
    assert stored["text"] == text and "data" not in stored


def test_the_list_reaches_one_past_historys_last_page(tmp_path: Path) -> None:
    db = _db(tmp_path)
    reports = _service(db, None)
    deepest = MAX_OFFSET + PAGE + 1
    store_report(db, "alice", "rep_0", goldfish=None)
    columns = [r["name"] for r in db._conn.execute("PRAGMA table_info(reports)") if r["name"] != "id"]
    listed = ", ".join(columns)
    with db.tx() as c:
        for i in range(1, deepest + 1):
            c.execute(
                f"INSERT INTO reports (id, {listed}) SELECT ?, {listed} FROM reports WHERE id = 'rep_0'",
                (f"rep_{i}",),
            )
    assert len(reports.list("alice", limit=deepest)) == deepest


def test_a_report_is_read_only_by_its_own_member(tmp_path: Path) -> None:
    db = _db(tmp_path)
    reports = _service(db, None)
    store_report(db, "alice", "rep_mine")
    assert reports.get("alice", "rep_mine")["report_id"] == "rep_mine"
    with pytest.raises(DeckError) as refused:
        reports.get("bob", "rep_mine")
    assert refused.value.kind == "not_found"


async def test_reading_an_unfinished_report_after_a_restart_starts_watching_it_again(
    tmp_path: Path,
) -> None:
    db, fake = _db(tmp_path), FakeForge()
    before = _service(db, fake)
    rid = (await _ran(before, "alice", "42", games=300, options={"seed": 1}))["report_id"]
    await before.aclose()
    after = _service(db, fake)
    job = _forge(after, rid)["job_id"]
    fake.finish(job, [1, 1, 1, 1])
    await _until(lambda: _forge(after, rid)["state"] == "done")


async def _busy_lookup_does_not_hold_bob(
    reports: ReportService, client: ForgeClient, monkeypatch: pytest.MonkeyPatch, first: Any
) -> None:
    release, asked = asyncio.Event(), []
    real = client.copies

    async def copies() -> Any:
        asked.append(1)
        if len(asked) == 1:
            await release.wait()
        return await real()

    monkeypatch.setattr(client, "copies", copies)
    await first()
    await _until(lambda: asked)
    rid = await _run(reports, "bob", 9)
    try:
        await _until(lambda: _forge(reports, rid, "bob").get("job_id"))
    finally:
        release.set()
    await reports.starts_settled()
    await reports.aclose()


async def test_a_slow_copy_lookup_for_one_start_holds_no_other_members_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeForge()
    client = fake.client()
    reports = _service(_db(tmp_path), None, client=client)

    async def first() -> None:
        await _run(reports)

    await _busy_lookup_does_not_hold_bob(reports, client, monkeypatch, first)


async def test_a_slow_copy_lookup_for_waiting_runs_holds_no_other_members_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, fake = _db(tmp_path), FakeForge()
    before = _service(db, fake)
    await _ran(before, "alice", "42", games=300, options={"seed": 1})
    await _ran(before, "alice", "42", games=300, options={"seed": 2})
    await before.aclose()
    client = fake.client()
    reports = _service(db, None, client=client)

    async def first() -> None:
        reports.resume_forge_runs()

    await _busy_lookup_does_not_hold_bob(reports, client, monkeypatch, first)


async def test_only_one_forge_start_is_under_way_so_the_next_sees_it_saved(tmp_path: Path) -> None:
    second_sent = asyncio.Event()
    saved_when_second_sent: list[Any] = []
    ids: list[str] = []

    class Noting(HeldForge):
        async def answer(self, request: httpx.Request) -> httpx.Response:
            if request.method == "POST" and request.url.path == "/jobs" and self.posts == 1:
                saved_when_second_sent.append(_forge(reports, ids[0]).get("job_id"))
                second_sent.set()
            return await super().answer(request)

    fake = Noting(hold=1)
    reports = _service(_db(tmp_path), fake)
    ids.append(await _run(reports))
    await _until(lambda: fake.posts == 1)
    ids.append(await _run(reports, "bob", 2))
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(second_sent.wait(), 0.5)
    fake.gate.set()
    await reports.starts_settled()
    assert len(saved_when_second_sent) == 1 and saved_when_second_sent[0], saved_when_second_sent
    assert _forge(reports, ids[0])["job_id"] and _forge(reports, ids[1], "bob")["job_id"]
    await reports.aclose()


async def test_a_run_still_starting_already_takes_the_members_one_place(tmp_path: Path) -> None:
    fake = HeldForge(hold=1)
    reports = _service(_db(tmp_path), fake)
    first = await _run(reports)
    await _until(lambda: fake.posts == 1)
    assert not _forge(reports, first).get("job_id")
    second = await _run(reports, seed=2)
    state = _forge(reports, second)["state"]
    fake.gate.set()
    await reports.starts_settled()
    assert state == "queued" and fake.posts == 1
    await reports.aclose()


class _NoCommanderDecks:
    async def get_any_deck(self, sub: str | None, ref: str) -> Any:
        raw = json.loads(json.dumps(FakeArchidekt().decks[42]))
        for row in raw["cards"]:
            row["categories"] = None
        raw.update(categories=[])
        return parse_deck(raw)


async def test_a_commander_deck_with_no_marked_commander_never_starts_a_forge_run(
    tmp_path: Path,
) -> None:
    fake = FakeForge()
    reports = _service(_db(tmp_path), fake, decks=_NoCommanderDecks())
    out = await _ran(reports, "alice", "42", games=300, options={"seed": 1})
    assert out["forge"]["state"] == "skipped" and fake.started == []


async def test_a_run_stopped_while_starting_stays_stopped_and_its_new_job_is_cancelled(
    tmp_path: Path,
) -> None:
    fake = HeldForge(hold=1)
    reports = _service(_db(tmp_path), fake)
    rid = await _run(reports)
    await _until(lambda: fake.posts == 1)
    reports.stop("alice", rid)
    fake.gate.set()
    await reports.starts_settled()
    assert _forge(reports, rid)["state"] == "cancelled"
    await _until(lambda: len(fake.cancelled) == 1)
    await reports.aclose()


async def test_a_solo_test_given_up_while_starting_stays_given_up_and_its_job_is_cancelled(
    tmp_path: Path,
) -> None:
    fake = HeldForge(hold=2)
    fake.solo = True
    reports = _service(_db(tmp_path), fake)
    rid = await _run(reports)
    await _until(lambda: fake.posts == 2)
    reports.stop("alice", rid)
    fake.gate.set()
    await reports.starts_settled()
    assert reports.get("alice", rid)["forge_solo"]["state"] == "cancelled"
    solo_job = list(fake.jobs)[1]
    await _until(lambda: solo_job in fake.cancelled)
    await reports.aclose()


async def _finished(reports: ReportService, fake: FakeForge, ref: str = "42") -> str:
    out = await _ran(reports, "alice", ref, games=300, options={"seed": 7})
    fake.finish(out["forge"]["job_id"], [1, 2, 1, 1])
    await _until(lambda: _forge(reports, out["report_id"])["state"] == "done")
    return out["report_id"]


async def test_waiting_runs_go_in_the_order_they_joined_the_queue_not_by_report_age(
    tmp_path: Path,
) -> None:
    db, fake = _db(tmp_path), FakeForge()
    reports = _service(db, fake)
    old = await _finished(reports, fake)
    await _ran(reports, "alice", "42", games=300, options={"seed": 2})
    newer = (await _ran(reports, "alice", "42", games=300, options={"seed": 3}))["report_id"]
    await _more(reports, "alice", old)
    _set(db, newer, "forge_json", queued_at=1000)
    _set(db, old, "forge_json", queued_at=2000)
    assert (_forge(reports, newer)["position"], _forge(reports, old)["position"]) == (1, 2)
    await reports.aclose()


async def test_a_run_being_handed_to_forge_already_counts_as_going_not_waiting(tmp_path: Path) -> None:
    fake = HeldForge(hold=2)
    reports = _service(_db(tmp_path), fake)
    first = (await _ran(reports, "alice", "42", games=300, options={"seed": 1}))["report_id"]
    second = (await _ran(reports, "alice", "42", games=300, options={"seed": 2}))["report_id"]
    fake.finish(_forge(reports, first)["job_id"], [1, 1, 1, 1])
    await _until(lambda: fake.posts == 2)
    third = await _run(reports, seed=3)
    handed, later = _forge(reports, second), _forge(reports, third)
    fake.gate.set()
    assert "position" not in handed
    assert later["position"] == 1
    await reports.aclose()


async def test_a_deck_playing_beside_its_comparison_is_not_told_to_wait_for_it(tmp_path: Path) -> None:
    fake = FakeForge(brackets=BRACKETED)
    fake.max_parallel = 2
    reports = _service(_db(tmp_path), fake, decks=_PairDecks())
    await _finished(reports, fake, "44")
    first = await _ran(reports, "alice", "42", simulate=False, forge=True, pair_with="43")
    second = await _ran(
        reports, "alice", "43", simulate=False, forge=True, same_opponents_as=first["report_id"]
    )
    view = _forge(reports, second["report_id"])
    assert view["state"] == "running"
    assert view["expected_seconds"] == 4 * 60
    await reports.aclose()


def test_deleting_a_members_data_outside_an_event_loop_does_not_crash(tmp_path: Path) -> None:
    fake = FakeForge()
    reports = _service(_db(tmp_path), fake)

    async def start() -> str:
        out = await _ran(reports, "alice", "42", games=300, options={"seed": 1})
        await reports.aclose()
        return out["forge"]["state"]

    assert asyncio.run(start()) == "running"
    reports.forget_member("alice")


async def test_a_background_start_waits_for_a_locked_database_without_stopping_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db(tmp_path)
    holder = sqlite3.connect(str(tmp_path / "t.sqlite"), isolation_level=None)
    loop = asyncio.get_running_loop()
    released: list[float] = []

    def release() -> None:
        holder.execute("ROLLBACK")
        released.append(loop.time())

    class Locking(FakeForge):
        def handler(self, request: httpx.Request) -> httpx.Response:
            answer = super().handler(request)
            if request.method == "POST" and request.url.path == "/jobs":
                holder.execute("BEGIN IMMEDIATE")
                loop.call_later(0.3, release)
            return answer

    reports = _service(db, Locking())
    monkeypatch.setattr(reports, "forge_interval", 3600)
    try:
        rid = await _run(reports)
        await asyncio.wait_for(reports.starts_settled(), 30)
        assert released
        assert _forge(reports, rid)["state"] == "running"
    finally:
        await reports.aclose()
        holder.close()


@pytest.mark.parametrize(("silent_for", "state"), [(3000, "running"), (3700, "lost")])
async def test_a_silent_solo_test_is_given_up_after_an_hour_not_four(
    tmp_path: Path, silent_for: int, state: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Silent(FakeForge):
        silent = False

        def handler(self, request: httpx.Request) -> httpx.Response:
            if self.silent and request.url.path.startswith("/jobs/"):
                raise httpx.ConnectError("silent")
            return super().handler(request)

    db, fake = _db(tmp_path), Silent()
    fake.solo = True
    before = _service(db, fake)
    rid = (await _ran(before, "alice", "42", games=300, options={"seed": 1}))["report_id"]
    await before.aclose()
    fake.silent = True
    _set(db, rid, "forge_solo_json", started_at=int(time.time()) - silent_for)
    asked: list[int] = []
    handler = fake.handler

    def counting(request: httpx.Request) -> httpx.Response:
        asked.append(1)
        return handler(request)

    monkeypatch.setattr(fake, "handler", counting)
    after = _service(db, fake)
    after.resume_forge_runs()
    await _until(lambda: len(asked) >= 6)
    assert after.get("alice", rid)["forge_solo"]["state"] == state
    await after.aclose()
