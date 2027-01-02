from __future__ import annotations

from pathlib import Path

import pytest

from mtg_gateway import notify, prices

from .conftest import FakeIdP, Stack, open_stack
from .test_kept_tools_schemas import TOKEN, _options, _wants_summaries
from .test_watchlist import Clock

DAY = "2026-10-12"


@pytest.fixture
async def pushing(tmp_path: Path, idp: FakeIdP):
    async with open_stack(tmp_path, idp, _options(ntfy_url="https://ntfy.test", ntfy_token=TOKEN)) as st:
        yield st


def kept(st: Stack, sub: str) -> int:
    with st.gw.db._lock:
        return st.gw.db._conn.execute(
            "SELECT COUNT(*) FROM gateway_alerts WHERE sub = ? AND event = 'summary'", (sub,)
        ).fetchone()[0]


@pytest.mark.parametrize("every", ["daily", "weekly"])
async def test_a_summary_that_did_not_get_through_is_tried_again_that_day(pushing: Stack, every: str) -> None:
    _wants_summaries(pushing, "m-one")
    notify.save_prefs(pushing.gw.db, "m-one", summary_every=every)
    due = pushing.gw.summaries.send_due
    pushing.ntfy.status = 503
    assert [await due(DAY), await due(DAY)] == [0, 0]
    pushing.ntfy.status = 200
    assert [await due(DAY), await due(DAY)] == [1, 0]
    assert len(pushing.ntfy.messages) == 1 and kept(pushing, "m-one") == 1


async def test_the_daily_round_goes_on_until_the_summary_is_through(
    pushing: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    _wants_summaries(pushing, "m-one")
    jobs = prices.DailyJobs(None, pushing.gw.summaries, 0)
    pushing.ntfy.status = 503
    await jobs.run_due()
    pushing.ntfy.status = 200
    assert (await jobs.run_due())["summaries"] == 1
    assert await jobs.run_due() == {}
    pushing.ntfy.status = 503
    clock.t += 86400
    await jobs.run_due()
    pushing.ntfy.status = 200
    clock.t += 86400
    assert (await jobs.run_due())["summaries"] == 1
    assert len(pushing.ntfy.messages) == 2


async def test_a_weekly_summary_is_not_tried_after_its_day(pushing: Stack) -> None:
    _wants_summaries(pushing, "m-one")
    notify.save_prefs(pushing.gw.db, "m-one", summary_every="weekly")
    due = pushing.gw.summaries.send_due
    assert await due("2026-10-05") == 1
    pushing.ntfy.status = 503
    assert await due(DAY) == 0
    pushing.ntfy.status = 200
    assert await due("2026-10-13") == 0
    assert await due("2026-10-19") == 1


@pytest.mark.parametrize("opened", [False, True])
async def test_no_second_try_where_none_is_wanted(pushing: Stack, opened: bool) -> None:
    _wants_summaries(pushing, "m-one")
    db, due = pushing.gw.db, pushing.gw.summaries.send_due
    pushing.ntfy.status = 503
    if opened:
        await due(DAY)
        db.dismiss_gateway_alerts("m-one", None)
    else:
        notify.save_deliveries(db, "m-one", {"summary": "list"})
    pushing.ntfy.status = 200
    assert [await due(DAY), pushing.gw.summaries.unsent] == [0, 0]
    assert pushing.ntfy.messages == [] and kept(pushing, "m-one") == 1


async def test_a_member_who_got_it_gets_no_second_one_while_another_phone_is_gone(pushing: Stack) -> None:
    _wants_summaries(pushing, "m-one")
    db, due = pushing.gw.db, pushing.gw.summaries.send_due
    assert await due(DAY) == 1
    for every in ("weekly", "daily"):
        notify.save_prefs(db, "m-one", summary_every=every)
        assert await due(DAY) == 0
    assert len(pushing.ntfy.messages) == 1 and kept(pushing, "m-one") == 1


async def test_a_summary_sent_by_hand_ends_the_tries_of_that_day(
    pushing: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    _wants_summaries(pushing, "m-one")
    due = pushing.gw.summaries.send_due
    pushing.ntfy.status = 503
    assert await due(DAY) == 0
    pushing.ntfy.status = 200
    assert await pushing.gw.summaries.send("m-one", "day")
    assert await due(DAY) == 0 and len(pushing.ntfy.messages) == 1


async def test_switched_on_and_sent_by_hand_after_the_round_gives_one_push(
    pushing: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    _wants_summaries(pushing, "m-one")
    notify.save_prefs(pushing.gw.db, "m-one", summary_every="off")
    due = pushing.gw.summaries.send_due
    assert await due(DAY) == 0
    notify.save_prefs(pushing.gw.db, "m-one", summary_every="daily")
    assert await pushing.gw.summaries.send("m-one", "day")
    assert await due(DAY) == 0
    assert len(pushing.ntfy.messages) == 1 and kept(pushing, "m-one") == 1
