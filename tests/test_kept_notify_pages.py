from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from mtg_gateway import modes, notify, packages
from mtg_gateway.app_signin import challenge_of
from mtg_gateway.db import Database
from mtg_gateway.notify import Notifier

from .conftest import FakeIdP, Harness, Stack, make_settings, running
from .test_approval_modes import _adds, _set_mode
from .test_decks_and_proxy import Browser, call, linked_user, structured


@pytest.fixture
def db(tmp_path: Path):
    made = Database(tmp_path / "gw.sqlite")
    made.upsert_user("u1", email=None, name=None, preferred_username=None, groups=[])
    yield made
    made.close()


async def test_full_auto_still_waits_for_the_member_before_restoring_a_snapshot(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    added = structured(await _adds(h, token, 1))
    done = structured(await call(h, token, "apply_proposal", {"proposal_id": added["proposal_id"]}))
    back = structured(await call(h, token, "propose_restore_snapshot", {"snapshot_id": done["snapshot_id"]}))
    assert back["ok"] and back["assistant_may_apply"] is False, back
    sent = len(stack.ark.patches)
    tried = structured(await call(h, token, "apply_proposal", {"proposal_id": back["proposal_id"]}))
    assert tried.get("state") != "applied" and len(stack.ark.patches) == sent, tried


@pytest.mark.parametrize("change", [{"private": False}, {"unlisted": False}])
def test_older_stored_details_that_may_show_a_deck_to_more_people_still_wait(
    change: dict[str, bool],
) -> None:
    rows = [{"kind": "details"}]
    assert modes.auto_waits("details", rows, changes={"name": "New"}) is None
    assert modes.auto_waits("details", rows, changes=change) is not None


def test_archidekt_alerts_are_on_for_a_member_who_never_chose(db: Database) -> None:
    assert notify.prefs(db, "u1")["deliver"]["archidekt"] == "push"
    db.set_pref("u1", notify.ALERTS_PREF, False)
    assert notify.prefs(db, "u1")["deliver"]["archidekt"] == "list"


async def test_a_proposal_changed_on_a_worker_thread_is_counted(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    notifier = Notifier("https://ntfy.test", None, db, "https://mtg.test")
    monkeypatch.setattr(notifier, "recount_delay", 0)
    counted = asyncio.Event()
    loop = asyncio.get_running_loop()

    def count(sub: str) -> dict[str, tuple[str, int, str]]:
        loop.call_soon_threadsafe(counted.set)
        return {}

    notifier.watch_waiting(count)
    notifier.start()
    await asyncio.to_thread(notifier.proposals_changed, "u1", None)
    await asyncio.wait_for(counted.wait(), 2)
    await asyncio.wait_for(notifier.drain(), 2)


async def test_stopping_gives_up_a_message_waiting_to_be_sent_again(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(notify, "PUSH_RETRY_DELAYS", (30.0,))
    tries: list[str] = []

    def down(request: httpx.Request) -> httpx.Response:
        tries.append(request.method)
        return httpx.Response(503)

    http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    notifier = Notifier("https://ntfy.test", None, db, "https://mtg.test", http=http)
    assert not await notifier.publish("mtg-topic", "Title", "Words", retry=True)
    await asyncio.wait_for(notifier.drain(), 2)
    assert tries == ["POST"]


async def test_the_drain_never_spins_on_sends_that_already_finished(monkeypatch: pytest.MonkeyPatch) -> None:
    notifier = Notifier(None, None, None, "https://mtg.test")
    real = asyncio.gather
    rounds: list[int] = []

    def counted(*args: object, **kwargs: object):
        rounds.append(1)
        assert len(rounds) < 20, "the drain keeps gathering finished sends"
        return real(*args, **kwargs)

    async def done_now() -> None:
        return None

    monkeypatch.setattr(asyncio, "gather", counted)
    notifier._background(done_now())
    await asyncio.sleep(0)
    await asyncio.wait_for(notifier.drain(), 2)


def test_phones_gone_for_good_are_forgotten_so_memory_stays_bounded() -> None:
    notifier = Notifier(None, None, None, "https://mtg.test")
    for i in range(6000):
        notifier.claim(f"mtg-{i}")
        notifier.release(f"mtg-{i}")
    assert not notifier.phone_recent("mtg-0", 3600)
    assert notifier.phone_recent("mtg-5999", 3600)


@pytest.mark.parametrize(
    "written",
    [[3], ["3"], ["Commander"], ["commander"], [{"id": 3}], [{"name": "Commander"}], [{"format": "3"}]],
)
def test_a_saved_format_is_understood_however_archidekt_wrote_it(written: list[object]) -> None:
    assert packages.format_ids(written) == packages.format_ids([3]) == [3]


@pytest.mark.parametrize("query", ["?fresh=0", "?fresh=", ""])
async def test_nothing_in_the_address_cancels_asking_again_after_a_sign_out(
    tmp_path: Path, idp: FakeIdP, query: str
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        b = Browser(h)
        await b.login()
        await b.http.post("/logout", data={"csrf": await b.csrf("/logout")})
        r = await b.http.get(f"/login{query}")
        assert "prompt=login" in r.headers["location"]
        await b.aclose()


async def test_the_apps_sign_in_never_hands_over_the_browsers_own_session(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        b = Browser(h)
        await b.login()
        r = await b.http.get("/login", params={"app_challenge": challenge_of("v" * 43), "next": "/decks"})
        assert r.status_code == 200 and "location" not in r.headers
        assert "name='leg'" in r.text
        await b.aclose()


async def test_another_sites_page_cannot_post_with_the_apps_sign_in_cookie(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        r = await h.http.get(f"/login?app_challenge={challenge_of('v' * 43)}&next={quote('/decks')}")
        (cookie,) = [c for c in r.headers.get_list("set-cookie") if "mtg_app_leg=" in c]
        assert re.search(r"samesite=(lax|strict)", cookie, re.I), cookie


async def test_the_signed_out_page_offers_one_way_to_sign_in(tmp_path: Path, idp: FakeIdP) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        page = await h.http.get("/signed-out")
        assert page.status_code == 200
        assert len(re.findall(r"<a\b[^>]*href=['\"]/login", page.text)) == 1
