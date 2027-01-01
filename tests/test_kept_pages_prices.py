from __future__ import annotations

import asyncio
import contextlib
import datetime as dt
import io
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image, PngImagePlugin

from mtg_gateway import (
    account_lists,
    alerts_push,
    dbwait,
    decks,
    pages,
    prefs,
    prices,
    profile_page,
    recheck,
    refusals,
    report_page,
    report_view,
    ui,
)
from mtg_gateway.decks import DeckError, current_client

from .conftest import FakeIdP, Harness, Stack, aged_stamp, make_settings, open_stack, running
from .fake_archidekt import FakeArchidekt
from .test_alerts_push import _arrive, _note, _pushed, _round, _set_up
from .test_avatars import PNG, data_uri
from .test_companion import COMPANION
from .test_db_lock_wait import _hold, _Ticker
from .test_decks_and_proxy import Browser
from .test_notify_app import OPTIONS
from .test_profile_page import member
from .test_report_progress import Gate
from .test_schema13_settings import linked_browser
from .test_test_runs_kept import PAIRED

__all__ = ["member"]


async def test_no_address_parameter_gets_another_members_picture(tmp_path: Path, idp: FakeIdP) -> None:
    settings = make_settings(tmp_path, required_group="mtg-users", membership_check_ttl=0)
    async with running(Harness(settings, idp)) as h:
        idp.user = {**idp.user, "picture": data_uri("image/png", PNG)}
        first = Browser(h)
        await first.login()
        assert (await first.http.get("/account/avatar")).content == PNG
        idp.user = {**idp.user, "sub": "user-2", "picture": "", "name": "Bram"}
        second = Browser(h)
        await second.login()
        got = await second.http.get("/account/avatar", params={"sub": "user-1"})
        assert got.status_code == 200 and got.content != PNG and b">B<" in got.content
        await first.aclose()
        await second.aclose()


@pytest.mark.parametrize("picture", [data_uri("image/png", PNG), ""])
async def test_a_picture_opened_on_its_own_can_run_and_load_nothing(
    tmp_path: Path, idp: FakeIdP, picture: str
) -> None:
    idp.user = {**idp.user, "picture": picture}
    settings = make_settings(tmp_path, required_group="mtg-users", membership_check_ttl=0)
    async with running(Harness(settings, idp)) as h:
        b = Browser(h)
        await b.login()
        r = await b.http.get("/account/avatar")
        rules = [part.strip() for part in r.headers["content-security-policy"].split(";")]
        assert "default-src 'none'" in rules and "sandbox" in rules
        assert not [rule for rule in rules if rule.startswith("script-src")]
        await b.aclose()


async def test_unlinking_forgets_that_accounts_my_lists_counts(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        await account_lists.read(stack.gw.decks, "user-1", "templates")
        assert account_lists.counts("user-1")
        csrf = await b.csrf()
        r = await b.http.post("/account", data={"csrf": csrf, "action": "unlink"})
        assert r.status_code == 303
        assert account_lists.counts("user-1") == {}
    finally:
        await b.aclose()


async def test_the_disconnected_notice_never_repeats_words_a_link_chose(gw: Harness) -> None:
    b = Browser(gw)
    try:
        await b.login()
        page = await b.http.get(
            "/account/assistants",
            params={"ok": "disconnected_assistant", "name": "Call 555 to restore access"},
        )
        assert "<div class='notice ok'>Disconnected.</div>" in page.text
        assert "restore access" not in page.text
    finally:
        await b.aclose()


async def test_a_refused_write_on_the_members_own_press_is_recorded_as_the_browsers(
    member: Browser, stack: Stack
) -> None:
    state = stack.gw
    proposal = await state.decks.propose_action("user-1", "profile", field="username", username="amy")
    before = len(state.db.audit_for_user("user-1", 500))
    shown = aged_stamp(stack.h.settings, "press:user-1")
    token = current_client.set("an-assistant")
    try:
        with pytest.raises(DeckError):
            await pages.apply_own_press(state, "user-1", proposal["proposal_id"], shown)
    finally:
        current_client.reset(token)
    rows = state.db.audit_for_user("user-1", 500)
    new = rows[: len(rows) - before]
    assert new
    assert {row["client_id"] for row in new} == {pages.BROWSER_CLIENT_ID}, new


def test_the_review_page_shows_a_long_new_description_in_full() -> None:
    after = "word " * 400 + "the very last words"
    shown, _ = pages._detail_rows(
        [{"kind": "description", "before_text": "old", "after_text": after}], diff=""
    )
    assert "the very last words" in shown


def test_an_unanswered_write_never_claims_that_part_reached_archidekt() -> None:
    step = pages._page_step({"state": "failed", "kind": "cards", "result": {"answer_lost": True}})
    assert "may have reached it" in step
    assert "Part of this change reached" not in step


def test_a_difference_within_chance_is_called_neither_better_nor_worse() -> None:
    shown = pages._proposal_paired({"sim_reports": [{"status": "done", "report_id": "r1", "paired": PAIRED}]})
    cells = shown.split("Could be chance")
    assert len(cells) == 2 and shown.count("Clear difference") == 1
    by_chance = cells[0].rsplit("<dd", 1)[-1]
    assert "Better" not in by_chance and "Worse" not in by_chance, by_chance
    assert shown.count("Better") + shown.count("Worse") == 1


def test_a_card_names_the_app_alone_without_badge_or_client_id() -> None:
    said = pages._changed_by_names({"changed_by_apps": ["app: ChatGPT (client-9f2)", "browser"]})
    assert said == "ChatGPT, then you, in your browser"


SID = "00000000-0000-0000-0000-000000000001"
NOON = dt.datetime(2026, 10, 12, 12, 0, tzinfo=dt.UTC).timestamp()


def _member_row(stack: Stack, sub: str = "user-1") -> None:
    stack.gw.db.upsert_user(sub, email=None, name=None, preferred_username=None, groups=[])


def _watch_row(stack: Stack, **more: Any) -> None:
    row = {"id": "w1", "sub": "user-1", "name": "Sol Ring", "scryfall_id": SID, "created_at": 0, **more}
    with stack.gw.db.tx() as c:
        c.execute(
            f"INSERT INTO watch_cards ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )


async def test_another_members_undo_token_brings_nothing_back(stack: Stack) -> None:
    _member_row(stack)
    _member_row(stack, "user-2")
    _watch_row(stack)
    service = stack.gw.prices
    token, _ = service.stop_watching("user-1", ["w1"])
    with pytest.raises(DeckError, match="no longer available"):
        service.rewatch("user-2", token)
    assert service.watch_count("user-1") == 0


async def test_the_count_of_watched_things_holds_the_decks_too(stack: Stack) -> None:
    _member_row(stack)
    _member_row(stack, "user-2")
    _watch_row(stack)
    _watch_row(stack, id="w2", name="Opt", scryfall_id="opt")
    with stack.gw.db.tx() as c:
        c.execute(
            "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, refreshed_at, created_at) "
            "VALUES ('user-1', '42', 'Simic value', '[]', 0, 0)"
        )
    assert stack.gw.prices.watch_count("user-1") == 3
    assert stack.gw.prices.watch_count("user-2") == 0


async def test_listing_a_watched_printing_moves_its_watch_and_keeps_no_second_entry(stack: Stack) -> None:
    _member_row(stack)
    _watch_row(stack)
    service = stack.gw.prices
    assert service.put_owned_in_list("user-1", [{"scryfall_id": SID, "name": "Sol Ring"}], "Trade") == 1
    assert service.watched_cards("user-1")[0]["list_name"] == "Trade"
    assert service.owned_lists("user-1") == {}


async def test_two_deck_watches_at_once_never_pass_the_limit(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _member_row(stack)
    service = stack.gw.prices
    monkeypatch.setattr(service, "_limit", lambda _name: 1)
    monkeypatch.setattr(service.decks, "kept_page_deck", lambda _sub, _deck: None)

    async def slow_deck(_sub: str, deck_id: str) -> SimpleNamespace:
        await asyncio.sleep(0.02)
        return SimpleNamespace(id=deck_id, name=f"Deck {deck_id}", main_cards=[])

    monkeypatch.setattr(service.decks, "get_any_deck", slow_deck)
    got = await asyncio.gather(
        service.watch_deck("user-1", "41"), service.watch_deck("user-1", "42"), return_exceptions=True
    )
    assert [type(x) for x in got].count(DeckError) == 1, got
    with stack.gw.db.tx() as c:
        assert c.execute("SELECT COUNT(*) FROM watch_decks").fetchone()[0] == 1


@pytest.mark.parametrize(("spare", "reads"), [(-1, 0), (0, 1)])
async def test_the_daily_binder_read_leaves_a_quarter_of_the_allowance_for_the_members_changes(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, spare: int, reads: int
) -> None:
    _member_row(stack)
    service = stack.gw.prices
    service.binder.seen("user-1")
    pages_needed, per_window = 2, 40
    room = pages_needed + per_window // 4 + spare
    budget = SimpleNamespace(per_window=per_window, room=lambda _sub: room)
    monkeypatch.setattr(service.decks, "archidekt_budget", budget, raising=False)
    asked: list[str] = []

    async def read_binder(sub: str) -> tuple[list[dict[str, Any]], bool]:
        asked.append(sub)
        return [], True

    monkeypatch.setattr(service, "read_binder", read_binder)
    assert await service._read_binders("2026-10-12") == reads
    assert len(asked) == reads


async def test_a_watched_deck_already_read_today_is_not_read_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _member_row(stack)
    with stack.gw.db.tx() as c:
        c.execute(
            "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, refreshed_at, created_at) "
            "VALUES ('user-1', '42', 'Read today', '[]', ?, 0)",
            (int(NOON),),
        )
    asked: list[str] = []

    async def get_any_deck(_sub: str, deck_id: str) -> None:
        asked.append(deck_id)
        raise RuntimeError("not read in this test")

    monkeypatch.setattr(stack.gw.prices.decks, "get_any_deck", get_any_deck)
    await stack.gw.prices.run_daily(prices.day_of(NOON))
    assert asked == []
    await stack.gw.prices.run_daily(prices.day_of(NOON + 86400))
    assert asked == ["42"]


async def test_a_failed_first_binder_read_is_left_for_the_daily_check(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def read_binder(_sub: str) -> None:
        raise RuntimeError("Archidekt is down")

    monkeypatch.setattr(stack.gw.prices, "read_binder", read_binder)
    assert await stack.gw.prices.first_read("user-1") is False


async def test_the_cheapest_printing_search_goes_at_the_single_lookup_pace(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _member_row(stack)
    _watch_row(stack, scryfall_id="", oracle_id="11111111-1111-1111-1111-111111111111")
    client = stack.gw.scan.scryfall
    monkeypatch.setattr(client, "lookup_interval", 0.01)
    paced: list[float | None] = []

    async def printings_of(_oids: list[str], *, interval: float | None = None) -> dict[str, list]:
        paced.append(interval)
        return {}

    monkeypatch.setattr(client, "printings_of", printings_of)
    await stack.gw.prices.run_daily("2026-10-12")
    assert paced == [0.01]


@pytest.mark.parametrize(
    ("point", "finish"),
    [
        ({"usd": 2.0}, "foil"),
        ({"usd": 2.0}, "etched"),
        ({"usd_foil": 2.0}, "nonfoil"),
        ({"usd_foil": 2.0}, "etched"),
    ],
)
def test_a_deck_card_without_its_own_finishs_price_still_counts(point: dict[str, float], finish: str) -> None:
    assert prices._with_fallback(point, finish, "usd") == 2.0


async def test_the_daily_jobs_wait_for_the_database_without_stopping_the_server(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    holders = []

    async def run_daily(_day: str) -> dict[str, Any]:
        holders.append(_hold(str(stack.h.settings.db_path), 0.6))
        await dbwait.settle()
        with stack.gw.db.tx() as c:
            c.execute("DELETE FROM job_runs WHERE name = 'none'")
        return {}

    monkeypatch.setattr(stack.gw.prices, "run_daily", run_daily)
    monkeypatch.setattr(prices, "now", lambda: NOON)
    jobs = prices.DailyJobs(stack.gw.prices, None, hour_utc=0)
    try:
        with _Ticker() as ticker:
            await asyncio.sleep(0.02)
            assert await jobs.run_due() == {"prices": {}}
            longest = await ticker.done()
    finally:
        for holder in holders:
            with contextlib.suppress(Exception):
                holder.wait(timeout=30)
    assert longest < 0.35, longest


@pytest.mark.parametrize(("names", "kept"), [(60, True), (20_000, False)])
def test_a_stack_order_far_longer_than_any_decks_groups_is_refused(names: int, kept: bool) -> None:
    assert prefs.valid("stack:42:category", [f"Group {i}" for i in range(names)]) is kept


async def test_the_picture_sent_to_archidekt_is_the_checked_and_resaved_one(
    member: Browser, stack: Stack
) -> None:
    marker = b"private-note-in-the-file"
    info = PngImagePlugin.PngInfo()
    info.add_text("Comment", marker.decode())
    out = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 120, 200)).save(out, format="PNG", pnginfo=info)
    assert marker in out.getvalue()
    csrf = await member.csrf("/account/details")
    r = await member.http.post(
        "/account/picture", data={"csrf": csrf}, files={"picture": ("me.png", out.getvalue(), "image/png")}
    )
    assert r.status_code == 303, r.text
    assert marker not in stack.ark.account.uploads[-1][1]


async def test_many_alerts_read_in_the_bell_are_not_then_pushed_as_new_ones(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alerts_push, "IDLE_WAIT", 0.3)
    monkeypatch.setattr(alerts_push, "IDLE_POLL", 0.01)
    for cache in (profile_page._PROFILE, profile_page._COUNT, profile_page._LIST):
        cache.clear()
    async with open_stack(tmp_path, idp, OPTIONS) as stack:
        b, watch = await _set_up(stack)
        try:
            await _round(watch)
            many = range(alerts_push.MAX_SINGLE + 1)
            _arrive(stack, *(_note(f"reply {i}", selfId=i + 1) for i in many))
            r = await b.http.get("/notifications", headers={"Accept": "application/json"})
            assert "reply 0" in r.json()["html"]
            profile_page._COUNT.clear()
            await _round(watch)
            assert _pushed(stack) == []
        finally:
            await b.aclose()


def test_a_card_filed_under_a_renamed_category_second_still_needs_review() -> None:
    row = {"kind": "edit", "changes": [{"name": "Sol Ring", "categories": ["Draw", "Ramp"]}]}
    assert recheck.renamed_reason(row, {"Ramp": "Mana"}) is not None


def _details_row(deck: Any, organise: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "details",
        "status": "pending",
        "baseline_fingerprint": "made-before-the-deck-changed",
        "changes": {"organise": organise},
        "rows": [],
    }


def test_an_old_folder_tags_or_cover_change_waits_for_review_after_any_deck_change() -> None:
    deck = decks.parse_deck(FakeArchidekt().decks[42])
    row = _details_row(deck, {"folder": 5})
    assert recheck.check(None, "user-1", row, deck) == ("needs_look", recheck.REASON_CHANGED)


def test_a_folder_moved_since_the_change_was_made_sends_it_back_to_review() -> None:
    deck = decks.parse_deck(FakeArchidekt().decks[42])
    was = recheck.organise_was(deck)
    same = recheck.check(None, "user-1", _details_row(deck, {"was": was}), deck)
    assert same == ("updated", None)
    moved = _details_row(deck, {"was": {**was, "folder": "somewhere-else"}})
    status, reason = recheck.check(None, "user-1", moved, deck)
    assert status == "needs_look" and "changed since" in str(reason)


@pytest.mark.parametrize("words", ["It failed.", "Stop!", "Really?", "Still waiting…", "It failed"])
def test_a_refusal_ends_with_one_full_stop_never_two(words: str) -> None:
    said = refusals.sentence(words)
    assert said == (words if words != "It failed" else "It failed.")


def test_a_remove_box_exists_only_for_a_description_the_member_may_remove() -> None:
    boxes = report_page.remove_model_boxes(
        [{"name": "Mine Card"}, {"name": "Other Card"}],
        removable=frozenset({"mine card"}),
        csrf="c",
        report_id="rep_1",
    )
    assert "Mine Card" in boxes and "Other Card" not in boxes


def test_an_old_runs_draws_and_time_limit_endings_are_still_told() -> None:
    shown = report_page._ended_html({"state": "done"}, {"draws": 3, "stopped_slow": 1}, 10)
    counts = [int(n) for n in re.findall(r"<b>(\d+)</b>", shown)]
    assert counts == [7, 2, 1]


@pytest.mark.parametrize(("now_print", "says_changed"), [("tested", False), ("another", True)])
def test_an_old_report_says_the_deck_changed_only_when_it_did(now_print: str, says_changed: bool) -> None:
    deck = SimpleNamespace(fingerprint=lambda: now_print, fingerprint_is=lambda old: old == now_print)
    shown = report_page.deck_changes_html(
        {"report_id": "rep_1", "fingerprint": "tested"}, None, deck, csrf=""
    )
    assert ("has changed since this test" in shown) is says_changed


def _running(state: str) -> dict[str, Any]:
    return {
        "report_id": "rep_1",
        "progress": {"text": "Playing", "elapsed_text": "3 minutes so far"},
        "forge": {"state": state},
    }


def test_a_running_test_shows_the_time_so_far_and_never_a_time_left() -> None:
    shown = report_page.progress_html(_running("running"))
    assert re.findall(r"class='ui-hint rv-time'>(.*?)</p>", shown) == ["3 minutes so far."]


@pytest.mark.parametrize(("state", "offered"), [("running", True), ("queued", True), ("done", False)])
def test_stop_the_test_is_offered_only_while_forge_can_still_be_stopped(state: str, offered: bool) -> None:
    assert ("Stop the test" in report_page.progress_html(_running(state))) is offered


def test_a_kept_card_model_is_dated_by_day_without_a_time() -> None:
    said = report_view._kept_who({"changed_at": int(NOON)})
    assert said == "last changed " + ui.day_text("2026-10-12")


def test_the_remove_button_still_submits_its_form_without_scripts() -> None:
    shown = report_view._remove_form({"name": "Sol Ring"}, "c", "rep_1", box_prefix="rm-model")
    assert re.findall(r"<button type='(\w+)'", shown) == ["submit"]


@pytest.mark.parametrize("live", [True, False])
def test_an_exported_report_links_no_paired_report(live: bool) -> None:
    forge = {"state": "done", "shared_with": {"report_id": "rep_other", "deck_name": "Other"}}
    assert ("/history/reports/rep_other" in report_view.forge_html(forge, live=live)) is live


def test_the_exported_files_own_disclosure_rules_win_over_the_sites() -> None:
    css = report_view.export_css()
    indents = re.findall(r"(?m)^\.disclosure ul\{[^}]*?padding-left:([^;}]+)", css)
    assert len(indents) > 1 and "vw" in indents[-1], indents


async def test_a_website_press_joining_a_run_gets_the_report_as_soon_as_it_is_stored(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_stack(tmp_path, idp, COMPANION) as stack:
        gw = stack.gw
        b = await linked_browser(stack)
        real = gw.reports.decks.get_any_deck
        reading, read = asyncio.Event(), asyncio.Event()

        async def slow_read(sub: str, ref: str) -> Any:
            reading.set()
            await read.wait()
            return await real(sub, ref)

        monkeypatch.setattr(gw.reports.decks, "get_any_deck", slow_read)
        stored: list[str] = []
        with Gate(gw.reports) as gate:
            first = asyncio.create_task(gw.reports.run("user-1", "42", games=20))
            second = None
            try:
                await asyncio.wait_for(reading.wait(), 3)
                second = asyncio.create_task(
                    gw.reports.run("user-1", "42", games=20, on_stored=stored.append)
                )
                await asyncio.sleep(0.02)
                read.set()
                out = await asyncio.wait_for(asyncio.shield(second), 3)
                assert out["reused"] and not first.done()
            finally:
                read.set()
                gate.open.set()
                await asyncio.wait_for(first, 5)
                if second is not None:
                    await asyncio.wait_for(second, 5)
                await asyncio.wait_for(gw.reports.settle(), 5)
                await b.aclose()
