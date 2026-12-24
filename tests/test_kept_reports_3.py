from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import mcp_types as types
import pytest

from mtg_gateway import card_models
from mtg_gateway import reports as reports_module
from mtg_gateway.db import Database
from mtg_gateway.decklist import ListCard
from mtg_gateway.decks import MAX_CHANGES, DeckError
from mtg_gateway.report_view import RESEARCH_FAILED
from mtg_gateway.reports import (
    MAX_REPORT_FORGE_GAMES,
    RESEARCH_STOPPED,
    SOLO_NOT_STARTED,
    ReportService,
)

from .conftest import Stack, stack_with
from .test_card_models import FakeMF as _ModelsMF
from .test_card_models import FakeModelsDb
from .test_companion import COMPANION, NAV, linked_browser
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_forge import BRACKETED, FakeForge, _Decks, _more, _PairDecks, _ran
from .test_forge_more import _finished_pair, _finished_report, _until
from .test_round3_hardening import _FakeDecks, _FakeMF
from .test_round4_data import _app_token

stack_options = stack_with(COMPANION)


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "t.sqlite")
    for sub in ("alice", "bob"):
        db.upsert_user(sub, email=None, name=None, preferred_username=None, groups=[])
    return db


def _text(text: str, *, error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=error)


async def test_a_waiting_request_tries_again_when_the_earlier_research_failed(tmp_path: Path) -> None:
    class Failing(_FakeMF):
        async def call(self, name: str, arguments: Any, **kw: Any) -> types.CallToolResult:
            out = await super().call(name, arguments, **kw)
            first = [n for n, _ in self.calls].count("goldfish_run") == 1
            return _text("boom", error=True) if name == "goldfish_run" and first else out

    mf = Failing()
    reports = ReportService(_db(tmp_path), _FakeDecks(), mf)
    one, two = await asyncio.gather(*(reports.run("alice", "42", games=20) for _ in range(2)))
    assert [n for n, _ in mf.calls].count("goldfish_run") == 2
    assert one["report_id"] != two["report_id"] and not two.get("reused")
    assert not one["goldfish"]["ok"] and two["goldfish"]["ok"]


class _HeldMF(_FakeMF):
    def __init__(self, refusal: Exception | None = None) -> None:
        super().__init__()
        self.refusal = refusal
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    async def call(self, name: str, arguments: Any, **kw: Any) -> types.CallToolResult:
        if name == "goldfish_run":
            self.reached.set()
            await self.release.wait()
            if self.refusal is not None:
                raise self.refusal
        return await super().call(name, arguments, **kw)


async def test_a_gateway_stop_is_reported_as_cut_off_and_not_as_a_failure(tmp_path: Path) -> None:
    db = _db(tmp_path)
    mf = _HeldMF()
    reports = ReportService(db, _FakeDecks(), mf)
    rid = (await reports.start("alice", "42"))["report_id"]
    await asyncio.wait_for(mf.reached.wait(), 5)
    tasks = list(reports._background)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    after = ReportService(db, _FakeDecks(), mf).get("alice", rid)
    assert after["goldfish"]["note"] == RESEARCH_STOPPED


async def test_a_refusal_still_reaches_the_waiting_caller_when_the_report_is_kept(tmp_path: Path) -> None:
    mf = _HeldMF(DeckError("rate_limited", "Research calls are still running."))
    reports = ReportService(_db(tmp_path), _FakeDecks(), mf)
    waiting = asyncio.create_task(reports.run("alice", "42"))
    await asyncio.wait_for(mf.reached.wait(), 5)
    rid = (await reports.start("alice", "42"))["report_id"]
    mf.release.set()
    with pytest.raises(DeckError, match="still running"):
        await asyncio.wait_for(waiting, 5)
    await reports.settle()
    assert reports.get("alice", rid)["research"] == "failed"


def _forge_service(tmp_path: Path, fake: FakeForge | None, decks: Any = None) -> ReportService:
    reports = ReportService(
        _db(tmp_path),
        decks or _PairDecks(),
        None,
        forge=fake.client() if fake else None,
        forge_games=4,
    )
    reports.forge_interval = 0.05
    return reports


async def test_extra_games_are_undone_for_both_when_the_second_deck_cannot_start(
    tmp_path: Path, monkeypatch: Any
) -> None:
    fake = FakeForge(brackets=BRACKETED)
    reports = _forge_service(tmp_path, fake)
    a, b = await _finished_pair(reports, fake)
    real, claimed = reports._claim, []

    def second_refused(*args: Any, **kw: Any) -> Any:
        claimed.append(args[1])
        if len(claimed) == 2:
            raise DeckError("invalid", "no room for the second deck")
        return real(*args, **kw)

    monkeypatch.setattr(reports, "_claim", second_refused)
    with pytest.raises(DeckError, match="no room"):
        await reports.play_more("alice", a)
    first = reports.get("alice", claimed[0])["forge"]
    assert first["state"] == "done" and first["more_note"] == "no room for the second deck"
    await reports.aclose()


async def test_taking_back_extra_games_also_stops_their_forge_job(tmp_path: Path) -> None:
    fake = FakeForge()
    reports = _forge_service(tmp_path, fake, _Decks())
    rid = await _finished_report(reports, fake, [1, 2, 1, 1])
    before = reports._own_forge("alice", rid)[1]
    playing = (await _more(reports, "alice", rid))["forge"]
    reports._undo_more("alice", rid, before, "taken back")
    await _until(lambda: playing["job_id"] in fake.cancelled)
    await reports.aclose()


async def test_both_decks_of_a_comparison_get_only_as_many_games_as_the_fuller_one_takes(
    tmp_path: Path,
) -> None:
    fake = FakeForge(brackets=BRACKETED)
    reports = _forge_service(tmp_path, fake)
    a, b = await _finished_pair(reports, fake)
    row = reports._own_forge("alice", a)[1]
    nearly = [{"game": i + 1, "winner": 1} for i in range(MAX_REPORT_FORGE_GAMES - 1)]
    reports._save_forge(a, {**row, "played": nearly})
    assert reports.get("alice", b)["forge"]["more_games"] == 1
    await reports.aclose()


async def test_a_shared_table_never_reads_another_members_report(tmp_path: Path) -> None:
    fake = FakeForge()
    reports = _forge_service(tmp_path, fake, _Decks())
    rid = await _finished_report(reports, fake, [1, 2, 1, 1])
    asked = {"report_id": rid, "deck_name": "Mine"}
    assert reports._shared_now("alice", asked)["opponents"]
    assert reports._shared_now("bob", asked) == asked
    await reports.aclose()


async def test_a_solo_test_still_without_a_job_after_a_quarter_hour_never_started(tmp_path: Path) -> None:
    fake = FakeForge()
    fake.solo = True
    reports = _forge_service(tmp_path, fake, _Decks())
    rid = (await _ran(reports, "alice", "42", games=300, forge=False))["report_id"]
    reports._save_solo(rid, {"state": "queued", "started_at": int(time.time()) - 15 * 60})
    reports._ensure_forge_refresher()
    await _until(lambda: reports.get("alice", rid)["forge_solo"]["state"] == "failed")
    assert reports.get("alice", rid)["forge_solo"]["error"] == SOLO_NOT_STARTED
    await reports.aclose()


async def test_an_ab_of_decks_of_two_sizes_is_marked_refused_like_other_refusals(tmp_path: Path) -> None:
    class Sizes(_FakeMF):
        async def call(self, name: str, arguments: Any, **kw: Any) -> types.CallToolResult:
            return _text(f"{reports_module.AB_SIZE_REFUSAL} for position-stable pairing: 2 and 1.")

    reports = ReportService(_db(tmp_path), _FakeDecks(), Sizes())
    out = await reports.ab("alice", "2 Island", "1 Island", modes=("commander", "commander"))
    assert out is not None and out["ok"] is False and out["refused"] is True, out


@pytest.mark.parametrize("mode", ["constructed", "commander"])
async def test_cards_without_an_effect_are_read_from_the_runs_own_deck_and_game(
    tmp_path: Path, monkeypatch: Any, mode: str
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    mf = _ModelsMF()
    reports = ReportService(FakeModelsDb(tmp_path / "t.sqlite"), _Decks(), mf)
    await reports._unmodeled("alice", "4 Opt\n56 Island", mode)
    ((tool, params),) = mf.calls
    assert tool == "goldfish_annotate" and params["deck"] == "4 Opt\n56 Island"
    assert params.get("constructed", False) is (mode == "constructed")


async def test_a_research_services_own_error_words_are_never_shown_to_members(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    gw = stack.h.app.state.gateway
    b = await linked_browser(stack)
    try:
        real = gw.reports.mf.call

        async def broken(name: str, arguments: Any, **kw: Any) -> Any:
            if name == "goldfish_run":
                return _text("KeyError in worker seventeen", error=True)
            return await real(name, arguments, **kw)

        monkeypatch.setattr(gw.reports.mf, "call", broken)
        out = await gw.reports.run("user-1", "42", forge=False)
        assert "worker seventeen" in out["goldfish"]["text"]
        where = f"/history/reports/{out['report_id']}"
        page = (await b.http.get(where, headers=NAV)).text
        md = (await b.http.get(f"{where}/export.md")).text
        assert "worker seventeen" not in page and "worker seventeen" not in md
        assert RESEARCH_FAILED in md
    finally:
        await b.aclose()


async def test_a_report_with_no_recorded_app_is_deleted_only_in_the_browser(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    app, _ = await _app_token(h, "app-a")
    rep = structured(await call(h, app, "run_deck_report", {"deck_ref": "42", "simulate": False}))
    rid = rep["report_id"]
    with h.app.state.gateway.db.tx() as c:
        c.execute("UPDATE reports SET created_by_client = NULL WHERE id = ?", (rid,))
    r = await h.http.delete(f"/api/v1/reports/{rid}", headers={"Authorization": f"Bearer {app}"})
    assert r.status_code == 404, r.text
    b = Browser(h)
    await b.login()
    csrf = await b.csrf("/account/details")
    r = await b.http.delete(f"/api/v1/reports/{rid}", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    await b.aclose()


def test_a_restored_card_comes_back_in_the_printing_that_was_tested() -> None:
    tested = reports_module.tested_rows(
        reports_module.list_deck(
            [
                ListCard(quantity=1, name="Opt", set_code="xln", collector_number="65"),
                ListCard(quantity=9, name="Island"),
            ],
            "D",
        )
    )
    now = reports_module.list_deck([ListCard(quantity=9, name="Island")], "D")
    (change,) = reports_module.restore_changes(tested, now)
    assert change["action"] == "add" and change["card_name"] == "Opt"
    assert (change["set_code"].lower(), change["collector_number"]) == ("xln", "65")


@pytest.mark.parametrize("lost", [MAX_CHANGES, MAX_CHANGES + 1])
def test_a_restore_never_passes_what_one_proposal_holds(lost: int) -> None:
    cards = [ListCard(quantity=1, name=f"Invented Card {i}") for i in range(lost)]
    tested = reports_module.tested_rows(reports_module.list_deck(cards, "D"))
    now = reports_module.list_deck([], "D")
    if lost <= MAX_CHANGES:
        assert len(reports_module.restore_changes(tested, now)) == lost
    else:
        with pytest.raises(DeckError):
            reports_module.restore_changes(tested, now)


def test_simulation_numbers_to_different_last_turns_are_not_compared(
    tmp_path: Path, monkeypatch: Any
) -> None:
    reports = ReportService(_db(tmp_path), _Decks(), None)
    series = [
        {
            "report_id": f"rep_{i}",
            "taken_at": i,
            "kill_pct": pct,
            "settings": {"mode": "commander", "until_turn": turn},
        }
        for i, (pct, turn) in enumerate([(10.0, 10), (50.0, 6), (60.0, 6)])
    ]
    monkeypatch.setattr(reports, "series", lambda *args, **kw: series)
    trend = reports.trend("alice", "42")
    assert trend is not None
    (kill,) = [m for m in trend["metrics"] if m["key"] == "kill_pct"]
    assert (kill["first"], kill["latest"], kill["left_out"]) == (50.0, 60.0, 1)


def test_a_setting_one_report_does_not_hold_is_not_called_a_change() -> None:
    series = [
        {"report_id": "rep_a", "taken_at": 1, "settings": {"seed": 7}},
        {"report_id": "rep_b", "taken_at": 2, "settings": {"seed": None}},
        {"report_id": "rep_c", "taken_at": 3, "settings": {"seed": 7}},
    ]
    assert reports_module.settings_changes(series) == []


async def test_a_report_made_without_forge_is_not_reused_once_games_are_asked_for(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)
    without = ReportService(db, _Decks(), None)
    old = await without.run("alice", "42", simulate=False, forge=True)
    fake = FakeForge()
    reports = ReportService(db, _Decks(), None, forge=fake.client(), forge_games=4)
    new = await _ran(reports, "alice", "42", simulate=False, forge=True)
    assert new["report_id"] != old["report_id"] and not new.get("reused")
    assert len(fake.started) == 1
    await reports.aclose()
