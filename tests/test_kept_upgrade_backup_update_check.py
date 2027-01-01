from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import sqlite3
import threading
from pathlib import Path

import httpx
import pytest

from mtg_gateway import db as dbmod
from mtg_gateway import notify, theme, tidy, tool_labels, update_check, upgrade_backup, views
from mtg_gateway.db import Database
from mtg_gateway.upgrade_backup import DatabaseUpgradeError

from .conftest import FakeIdP, Harness, Stack, open_stack
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_upgrade_backup import _add_table, _members, _newer, _old_database, _version
from .test_watchlist import Clock, _browser, _options, _post, _watch

NAV = {"Sec-Fetch-Mode": "navigate", "Accept": "text/html"}
ADD = [{"action": "add", "card_name": "Arcane Signet"}]


@pytest.fixture
async def watching(tmp_path: Path, idp: FakeIdP):
    async with open_stack(tmp_path, idp, _options()) as st:
        yield st


def test_only_plain_digits_are_compared_as_numbers() -> None:
    assert sorted(["Card \u0663", "Card 10", "Card 9"], key=theme.natural_key) == [
        "Card 9",
        "Card 10",
        "Card \u0663",
    ]


@pytest.mark.parametrize("text", ["release 2.0.123456", "id ab12.3456789", "3.1234567x"])
def test_a_number_inside_a_version_or_an_id_is_never_rounded(text: str) -> None:
    assert tidy.tidy_text(text) == text
    assert tidy.tidy_text("share 0.333333 of it") == "share 0.333 of it"


async def test_health_checks_and_static_files_stay_out_of_the_request_log(
    gw: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="mtg_gateway"):
        health = await gw.http.get("/healthz")
        await gw.http.get("/static/pages.js")
        await gw.http.get("/login")
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("GET ")]
    assert any(line.startswith("GET /login ") for line in said), said
    assert not any("healthz" in line or "/static" in line for line in said), said
    assert health.status_code == 200


@pytest.mark.parametrize(
    "name",
    [
        "propose_deck_social",
        "propose_comment",
        "propose_create_folder",
        "propose_collaborator",
        "propose_deck_help",
        "propose_report",
        "propose_contest_entry",
    ],
)
def test_metrics_rows_of_a_retired_tool_still_read_in_words(name: str) -> None:
    said = tool_labels.metric_label("tool", name)
    assert said.startswith("Propose a"), said


async def test_the_unread_deck_list_notes_say_when_asking_again_helps(stack: Stack) -> None:
    token = await linked_user(stack)
    ark, svc = stack.ark, stack.gw.decks
    real = ark._listing_row
    ark._listing_row = lambda d: {**real(d), "owner": None}
    try:
        svc.deck_lists.clear()
        none_read = structured(await call(stack.h, token, "list_my_decks"))
        ark.decks[44] = json.loads(json.dumps({**ark.decks[42], "id": 44, "name": "Unread deck"}))
        ark._listing_row = lambda d: {**real(d), "owner": None} if d["id"] == 44 else real(d)
        svc.deck_lists.clear()
        partly = structured(await call(stack.h, token, "list_my_decks"))
    finally:
        ark._listing_row = real
        ark.decks.pop(44, None)
    assert none_read["count"] == 0 and partly["count"] == 1
    for note in (none_read["note"], partly["note"]):
        assert "for a minute; ask again after that" in note and "Try again" not in note, note


async def test_an_apply_answer_does_not_repeat_the_change_the_card_shows(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    made = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": ADD}))
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": made["proposal_id"]}))
    assert out["ok"] is True and out["proposal_id"] == made["proposal_id"], out
    assert not {"rows", "diff", "changes"} & set(out), sorted(out)


async def test_statistics_that_crash_never_break_a_deck_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(deck):
        raise RuntimeError("odd card")

    token = await linked_user(stack)
    monkeypatch.setattr(views.deck_stats, "compute", broken)
    result = await call(stack.h, token, "get_deck", {"deck_ref": "42", "view": "full"})
    assert result.get("isError") is not True, result
    out = structured(result)
    assert out["stats"] is None and "Forest" in out["decklist_text"]


async def test_without_scripts_the_deck_pages_bar_is_there_and_the_click_guard_loads_first(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": ADD})
    b = Browser(stack.h)
    await b.login()
    page = (await b.http.get("/decks/42", headers=NAV)).text
    await b.aclose()
    bar = re.search(r"<div class='wbar[^>]*>", page)
    assert bar and not re.search(r"\shidden\b", bar.group(0)), bar
    scripts = re.findall(r"<script src='([^'?]+)", page)
    guard = next(i for i, s in enumerate(scripts) if "clickguard" in s)
    listing = next(i for i, s in enumerate(scripts) if s.endswith("/proposals.js"))
    assert guard < listing, scripts


async def test_removing_one_watched_row_offers_undo_as_a_plain_form_submit(
    watching: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    b = await _browser(watching)
    await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
    wid = watching.gw.prices.watched_cards("user-1")[0]["id"]
    r = await _post(b, "/watchlist", {"action": "remove_card", "watch_id": wid})
    assert r.status_code == 303 and "undo=" in r.headers["location"], r.headers
    page = (await b.http.get(r.headers["location"])).text
    await b.aclose()
    form = next(f for f in re.findall(r"<form.*?</form>", page, re.S) if "value='rewatch'" in f)
    button = re.search(r"<button([^>]*)>Undo</button>", form)
    assert button and re.findall(r"type='(\w+)'", button.group(1)) in ([], ["submit"]), form


async def test_the_watch_button_keeps_a_watched_cards_alerts_and_says_a_new_ones_alert(
    watching: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    b = await _browser(watching)
    await _post(b, "/watchlist", {"action": "defaults", "alert_pct": "15"})
    head = {"X-CSRF-Token": await b.csrf("/watchlist")}
    card = {"name": "Sol Ring", "set_code": "frc", "collector_number": "21"}
    first = (await b.http.post("/watchlist/api/watch", json=card, headers=head)).json()
    assert first["ok"] and "with a price alert" in first["message"] and "15" in first["message"], first
    (row,) = watching.gw.prices.watched_cards("user-1")
    watching.gw.prices.set_alerts_many("user-1", [row["id"]], pct=7)
    before = watching.gw.prices.watched_cards("user-1")[0]
    assert before["alert_pct"] == 7, before
    again = (await b.http.post("/watchlist/api/watch", json=card, headers=head)).json()
    await b.aclose()
    assert again["ok"], again
    assert watching.gw.prices.watched_cards("user-1") == [before], before


async def test_the_watchlist_sort_options_stay_bare_beside_their_sort_icon(
    watching: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    b = await _browser(watching)
    await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
    page = (await b.http.get("/watchlist")).text
    await b.aclose()
    assert "ui-sort" in page
    select = re.search(r"<select[^>]*name='sort'.*?</select>", page, re.S)
    assert select
    words = re.findall(r"<option[^>]*>([^<]*)</option>", select.group(0))
    assert "Name" in words and "Price: high to low" in words, words
    assert not any("sort" in w.lower() for w in words), words


@pytest.mark.parametrize("box", ["add", "defaults", "newlist", "alerts", "move", "stop"])
async def test_every_watchlist_box_an_address_names_is_drawn_open_without_scripts(
    watching: Stack, monkeypatch: pytest.MonkeyPatch, box: str
) -> None:
    Clock(monkeypatch)
    b = await _browser(watching)
    await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
    shut = (await b.http.get("/watchlist")).text
    page = (await b.http.get(f"/watchlist?box={box}")).text
    await b.aclose()
    opened = re.compile(rf"<div[^>]*id='w-{box}'[^>]*data-open")
    assert opened.search(page) and not opened.search(shut), box


async def test_an_unpriced_card_on_the_watchlist_says_not_priced_yet(
    watching: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    card = next(c for c in watching.sf.cards if c["name"] == "Sol Ring" and c["set"] == "frc")
    card["prices"] = {"usd": None, "usd_foil": None}
    b = await _browser(watching)
    await _watch(b, name="Sol Ring", set_code="frc", collector_number="21")
    page = (await b.http.get("/watchlist")).text
    await b.aclose()
    row = page.split("id='wr-w", 1)[1]
    assert "Not priced yet" in html.unescape(row), row[:600]


def _checker(handler) -> update_check.UpdateChecker:
    return update_check.UpdateChecker(True, httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.fixture
def restored_status():
    saved = dict(update_check.last)
    yield
    update_check.last.clear()
    update_check.last.update(saved)


async def test_releases_are_looked_up_after_the_start_and_then_twice_a_day(
    monkeypatch: pytest.MonkeyPatch, restored_status
) -> None:
    clock, looked = {"now": 0.0}, []
    real_sleep = asyncio.sleep

    async def sleep(seconds: float) -> None:
        clock["now"] += seconds
        if clock["now"] > 86400 + 3600:
            raise asyncio.CancelledError
        await real_sleep(0)

    def handler(request: httpx.Request) -> httpx.Response:
        looked.append(clock["now"])
        tag = "v0.0.1"
        return httpx.Response(200, json={"tag_name": tag, "draft": False, "prerelease": False})

    monkeypatch.setattr(update_check.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await _checker(handler).loop()
    assert looked and looked[0] >= 30, looked
    assert len([t for t in looked if t < looked[0] + 86400]) == 2, looked


async def test_a_lookup_that_cannot_reach_github_never_stops_the_later_ones(
    monkeypatch: pytest.MonkeyPatch, restored_status
) -> None:
    monkeypatch.setattr(update_check, "FIRST_DELAY", 0.0)
    monkeypatch.setattr(update_check, "RETRY", 0.0)
    tried: list[int] = []
    twice = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        tried.append(1)
        if len(tried) >= 2:
            twice.set()
        raise httpx.ConnectError("no route", request=request)

    task = asyncio.create_task(_checker(handler).loop())
    try:
        await asyncio.wait_for(twice.wait(), 2)
        assert not task.done()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_only_one_clean_up_of_the_copies_runs_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entered, release, second = threading.Event(), threading.Event(), threading.Event()
    real = upgrade_backup.copies

    def slow(folder: Path, prefix: str = upgrade_backup.BEFORE_PREFIX):
        if threading.current_thread().name == "second":
            second.set()
        elif not entered.is_set():
            entered.set()
            release.wait(2)
        return real(folder, prefix)

    monkeypatch.setattr(upgrade_backup, "copies", slow)
    one = threading.Thread(target=upgrade_backup.age_out, args=(tmp_path, 14), name="first")
    two = threading.Thread(target=upgrade_backup.age_out, args=(tmp_path, 14), name="second")
    one.start()
    assert entered.wait(2)
    two.start()
    overlapped = second.wait(0.1)
    release.set()
    one.join(2)
    two.join(2)
    assert not overlapped and second.is_set()


def _upgraded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, while_newer) -> Database:
    path, folder = tmp_path / "g.sqlite", tmp_path / "before-upgrade"
    with monkeypatch.context() as m:
        _newer(m, _add_table)
        m.setattr(Database, "scrub_upgrade_copies", lambda self, sub, what: 0)
        newer = Database(path, upgrade_dir=folder)
        try:
            while_newer(newer)
        finally:
            newer.close()
    return Database(path, upgrade_dir=folder)


def test_a_phone_disconnected_since_the_copy_does_not_work_again_after_going_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "g.sqlite"
    _old_database(path, 24)
    first = Database(path)
    notify.save_prefs(first, "u1", ntfy_topic=notify.new_topic(first, "u1"), ntfy_on=True)
    first.close()

    def disconnect(newer: Database) -> None:
        with newer.tx() as c:
            c.execute("UPDATE notify_prefs SET ntfy_topic = NULL WHERE sub = 'u1'")

    db = _upgraded(tmp_path, monkeypatch, disconnect)
    try:
        assert db.schema_version == 24
        assert db._conn.execute("SELECT ntfy_topic FROM notify_prefs").fetchall()[0][0] is None
    finally:
        db.close()


def test_data_deleted_since_the_copy_stays_deleted_after_going_back_even_if_the_copy_kept_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "g.sqlite"
    _old_database(path, 24)
    _members(path, "u2")
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO proposal_versions (proposal_id, version, changes_json, diff_text, made_at)"
        " VALUES ('p-u2', 1, '[]', 'the diff', 1)"
    )
    conn.commit()
    conn.close()
    db = _upgraded(tmp_path, monkeypatch, lambda newer: newer.delete_member_data("u2"))
    try:
        assert db.schema_version == 24 and db.get_user("u2") is None
        assert db._conn.execute("SELECT count(*) FROM proposal_versions").fetchone()[0] == 0
    finally:
        db.close()


def test_a_member_who_joined_after_the_upgrade_does_not_cost_the_others_their_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "g.sqlite"
    _old_database(path, 24)
    _members(path, "u2")

    def join(newer: Database) -> None:
        newer.upsert_user("u9", email="n@example.test", name="N", preferred_username="n", groups=[])
        assert newer.save_link("u9", username="newcomer", user_id="9", secret_enc="sealed-9")

    db = _upgraded(tmp_path, monkeypatch, join)
    try:
        assert db.get_user("u9") is None and db.get_link("u9") is None
        assert db.get_link("u2")["secret_enc"] == "sealed"
    finally:
        db.close()


def test_without_a_saved_newer_database_nothing_is_overwritten_by_going_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, folder = tmp_path / "g.sqlite", tmp_path / "before-upgrade"
    _old_database(path, 24)
    with monkeypatch.context() as m:
        _newer(m, _add_table)
        Database(path, upgrade_dir=folder).close()

    def full(folder: Path):
        raise OSError("no space left")

    monkeypatch.setattr(upgrade_backup.shutil, "disk_usage", full)
    with pytest.raises(DatabaseUpgradeError, match="Nothing was changed"):
        Database(path, upgrade_dir=folder)
    assert _version(path) == 25


def test_a_set_aside_mark_inside_the_copy_is_not_taken_for_going_forward_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, folder = tmp_path / "g.sqlite", tmp_path / "before-upgrade"
    _old_database(path, 24)
    with monkeypatch.context() as m:
        _newer(m, _add_table)
        Database(path, upgrade_dir=folder).close()
    ((copy, _),) = upgrade_backup.copies(folder)
    conn = sqlite3.connect(copy)
    conn.execute(
        "INSERT INTO audit_log (at, sub, client_id, event, detail_json) VALUES (1, NULL, NULL, ?, '{}')",
        (upgrade_backup.SET_ASIDE_EVENT,),
    )
    conn.commit()
    conn.close()
    db = Database(path, upgrade_dir=folder)
    try:
        assert db.schema_version == dbmod.SCHEMA_VERSION
        events = {r[0] for r in db._conn.execute("SELECT event FROM audit_log")}
    finally:
        db.close()
    assert upgrade_backup.last_event["kind"] == "went-back"
    assert upgrade_backup.WENT_FORWARD_EVENT not in events, events
