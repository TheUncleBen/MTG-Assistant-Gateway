from __future__ import annotations

from pathlib import Path

from mtg_gateway.db import Database
from mtg_gateway.forge import start_solo_run
from mtg_gateway.reports import ReportService

from .test_forge import BRACKETED, DECK_TEXT, FakeForge, _more, _PairDecks, _ran
from .test_forge_more import _until


def _service(tmp_path: Path, fake: FakeForge) -> ReportService:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])
    reports = ReportService(db, _PairDecks(), None, forge=fake.client(), forge_games=4)  # type: ignore[arg-type]
    reports.forge_interval = 0.05
    reports.min_interval = 0
    return reports


async def _done(reports: ReportService, fake: FakeForge, rid: str, winners: list[int]) -> None:
    fake.finish(reports.get("alice", rid)["forge"]["job_id"], winners)
    await _until(lambda: reports.get("alice", rid)["forge"]["state"] == "done")


async def test_every_way_the_app_starts_forge_games_sends_a_new_seed(tmp_path: Path) -> None:
    fake = FakeForge(brackets=BRACKETED)
    reports = _service(tmp_path, fake)
    first = await _ran(reports, "alice", "42", simulate=False, forge=True)
    await _done(reports, fake, first["report_id"], [1, 2, 1, 1])
    second = await _ran(reports, "alice", "42", simulate=False, forge=True)
    await _done(reports, fake, second["report_id"], [2, 1, 1, 3])
    await _more(reports, "alice", second["report_id"])
    await _done(reports, fake, second["report_id"], [1, 1, 2, 2])
    deck_a, deck_b = await reports.pair_deck("alice", "42"), await reports.pair_deck("alice", "43")
    out, why = await reports.start_forge_pair("alice", (deck_a, ("deck", "42")), (deck_b, ("deck", "43")))
    assert why is None and out is not None
    await _until(lambda: len(fake.started) == 4)
    await _done(reports, fake, out["a"], [1, 2, 3, 4])
    await _until(lambda: len(fake.started) == 5)
    await _done(reports, fake, out["b"], [4, 3, 2, 1])
    await _more(reports, "alice", out["b"])
    await _until(lambda: len(fake.started) == 6)
    await _done(reports, fake, out["a"], [1, 1, 1, 1])
    await _until(lambda: len(fake.started) == 7)
    seeds = [body.get("seed") for body in fake.started]
    assert len(seeds) == 7 and all(isinstance(s, int) for s in seeds)
    assert len(set(seeds)) == 7
    reports._forge_task.cancel()


async def test_each_forge_solo_test_sends_a_new_seed() -> None:
    fake = FakeForge()
    client = fake.client()
    for _ in range(3):
        await start_solo_run(client, DECK_TEXT, "Liesa", games=4)
    seeds = [body.get("seed") for body in fake.started]
    assert all(isinstance(s, int) for s in seeds) and len(set(seeds)) == 3
