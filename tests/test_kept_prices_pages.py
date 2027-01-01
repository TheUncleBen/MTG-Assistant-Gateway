from __future__ import annotations

import asyncio
import dataclasses
import html
import logging
import re
import time

import httpx
import pytest

from mtg_gateway import prices, refusals

from .conftest import Stack, stack_with
from .fake_mystic_forge import fake_mystic_forge
from .test_approval_modes import _set_mode
from .test_browse_collection import api, linked
from .test_companion import NAV, linked_browser
from .test_deck_categories import _give_categories
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_interrupted_apply import _crash, _end, _hang, _review_page, _start_apply
from .test_unanswered_writes import ONE, _propose
from .test_watchlist import Clock, _browser, _options, _watch
from .test_watchlist_wants import SUB, _ids

stack_options = stack_with(_options().but(mystic_forge=fake_mystic_forge))


async def test_a_binder_apply_cut_off_mid_write_never_says_nothing_was_changed(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "auto")
    made = structured(await call(h, token, "propose_collection_changes", {"add": ["Sol Ring"]}))
    out, release = _hang(ark, method="POST", path="/collection/v2/")
    task = await _start_apply(stack, token, made["proposal_id"], out)
    gone = _crash(stack)
    try:
        assert h.db.fail_interrupted_applies() == 1
        got = structured(await call(h, token, "get_proposal", {"proposal_id": made["proposal_id"]}))
        assert got["state"] == "failed" and not got.get("rest_offered"), got
        assert "Nothing was changed" not in got["next_step"], got["next_step"]
        page = await _review_page(stack, made["proposal_id"])
        assert "Nothing was changed" not in page, page
        assert "part or all of it may be there" in page, page
    finally:
        await _end(stack, task, release, gone)


async def test_a_new_deck_list_can_be_tested_from_its_proposal_page(stack: Stack) -> None:
    token = await linked_user(stack)
    made = structured(
        await call(
            stack.h,
            token,
            "propose_new_deck",
            {"name": "Island pile", "decklist_text": "Commander\n1 Aesi, Tyrant of Gyre Strait\n\n99 Island"},
        )
    )
    b = await linked_browser(stack)
    try:
        page = (await b.http.get(f"/proposals/{made['proposal_id']}", headers=NAV)).text
        assert f"action='/proposals/{made['proposal_id']}/test'" in page, page
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("back", "kept"),
    [
        ("/decks/42", True),
        ("/decks/42/settings", True),
        ("/lists/templates", True),
        ("/decks/42/delete", False),
        ("/decks/42/anything/else", False),
        ("/decks/42/settings/x", False),
    ],
)
async def test_undo_returns_only_to_the_deck_its_settings_or_the_templates_tab(
    stack: Stack, back: str, kept: bool
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    _give_categories(stack.ark)
    pid = await _propose(stack.h, token, ONE)
    done = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": pid}))
    snapshot = done["snapshot_id"]
    b = await linked_browser(stack)
    try:
        form = {"csrf": await b.csrf(), "snapshot": snapshot, "deck": "42", "back": back, "action": "preview"}
        r = await b.http.post("/proposals/undo", data=form)
        assert r.status_code == 200 and "name='action' value='undo'" in r.text, r.text
        sent = re.findall(r"name='back' value='([^']*)'", r.text)
        assert (back in sent) is kept, sent
    finally:
        await b.aclose()


async def test_a_save_number_past_what_a_page_script_counts_exactly_is_refused(stack: Stack) -> None:
    b = await linked(stack)
    try:

        async def save(seq: int, size: str) -> httpx.Response:
            body = {"set": {"card.size": size}, "page": "page-a", "seq": seq}
            return await api(b, "POST", "/api/v1/prefs", body)

        too_far = await save(2**53, "l")
        assert too_far.status_code == 400 and stack.h.db.get_pref(SUB, "card.size") is None, too_far.text
        last = await save(2**53 - 1, "s")
        assert last.status_code == 200 and last.json()["saved"] == ["card.size"], last.text
    finally:
        await b.aclose()


def test_an_etched_card_takes_no_euro_price_from_the_foil_one() -> None:
    point = prices.point_of({"prices": {"eur": "1.00", "eur_foil": "9.00"}})
    assert prices.headline(point, "foil") == (9.0, "eur")
    assert prices.headline(point, "etched")[0] is None


async def test_a_stopped_watch_can_still_be_brought_back_ten_minutes_later(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    b = await _browser(stack, link=True)
    try:
        await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
        csrf = await b.csrf("/watchlist")
        r = await b.http.post(
            "/watchlist",
            data={"csrf": csrf, "action": "bulk", "do": "remove", "watch_id": [_ids(stack)["Sol Ring"]]},
        )
        token = r.headers["location"].split("&undo=")[1]
        later = time.time() + 10 * 60
        monkeypatch.setattr(time, "time", lambda: later)
        r = await b.http.post("/watchlist", data={"csrf": csrf, "action": "rewatch", "token": token})
        assert r.status_code == 303, r.text
        assert list(_ids(stack)) == ["Sol Ring"]
    finally:
        await b.aclose()


async def test_a_watch_is_still_added_when_scryfall_cannot_list_the_printings(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await mcp_token(stack.h)
    monkeypatch.setattr(stack.sf, "printings", lambda q, request: httpx.Response(503, json={}))
    out = structured(await call(stack.h, token, "watch_card", {"name": "Sol Talisman"}))
    assert out["ok"], out
    assert "next daily check" in out["watch"]["note"], out
    assert list(_ids(stack)) == ["Sol Talisman"]


async def test_watching_an_owned_card_leaves_it_in_the_list_it_was_in(stack: Stack) -> None:
    b = await _browser(stack, link=True)
    try:
        card = stack.sf.by_print("frc", "21")
        with stack.gw.db.tx() as c:
            c.execute(
                "INSERT INTO list_cards (sub, scryfall_id, finish, name, list_name, added_at) "
                "VALUES (?, ?, 'nonfoil', 'Sol Ring', 'Trade for', 0)",
                (SUB, card["id"]),
            )
        await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
        watched = stack.gw.prices.watched_cards(SUB)
        assert [(w["name"], w["list_name"]) for w in watched] == [("Sol Ring", "Trade for")]
    finally:
        await b.aclose()


async def test_a_deck_is_still_watched_when_scryfall_is_busy(stack: Stack) -> None:
    b = await _browser(stack, link=True)
    await b.aclose()
    token = await mcp_token(stack.h)
    stack.sf.fail_with = 503
    out = structured(await call(stack.h, token, "watch_deck", {"deck_id": "42"}))
    assert out["ok"], out
    assert "next daily check" in out["deck"]["note"], out


class _FailingSummaries:
    def __init__(self, db: object) -> None:
        self.db = db
        self.rounds = 0
        self.again = asyncio.Event()

    async def send_due(self, day: str) -> int:
        self.rounds += 1
        if self.rounds > 1:
            self.again.set()
        raise RuntimeError("not an error anyone planned for")


async def test_the_daily_job_loop_runs_again_after_any_failure(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    Clock(monkeypatch)
    monkeypatch.setattr(prices, "FIRST_DELAY", 0)
    monkeypatch.setattr(prices, "LOOP_EVERY", 0)
    summaries = _FailingSummaries(stack.gw.db)
    jobs = prices.DailyJobs(None, summaries, 0)
    with caplog.at_level(logging.CRITICAL):
        task = asyncio.ensure_future(jobs.loop())
        waiting = asyncio.ensure_future(summaries.again.wait())
        try:
            await asyncio.wait({task, waiting}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
            assert summaries.again.is_set() and not task.done()
        finally:
            task.cancel()
            waiting.cancel()
            await asyncio.gather(task, waiting, return_exceptions=True)


async def test_writes_switched_off_reads_the_same_on_a_page_and_to_the_assistant(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    pid = await _propose(h, token, ONE)
    b = await linked_browser(stack)
    decks = stack.gw.decks
    settings = decks.settings
    decks.settings = dataclasses.replace(settings, writes_enabled=False)
    try:
        told = structured(await call(h, token, "apply_proposal", {"proposal_id": pid}))
        page = html.unescape((await b.http.get("/collection?err=writes", headers=NAV)).text)
        assert refusals.WRITES_OFF in page
        shown = re.search(r"Archidekt writes are switched off[^<]*?Archidekt\.", page)
        assert shown and told["message"].startswith(shown.group(0)), (told, shown)
    finally:
        decks.settings = settings
        await b.aclose()
