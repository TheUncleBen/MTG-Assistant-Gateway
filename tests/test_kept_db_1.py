from __future__ import annotations

import asyncio
import contextvars
import json
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import db as db_mod
from mtg_gateway import dbwait, upgrade_backup
from mtg_gateway.config import RETIRED_ENV, ConfigError, load_settings
from mtg_gateway.db import Database, DatabaseBusy

from .conftest import Stack
from .test_backup_and_config import _write_secrets

SUB = "user-1"


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "g.sqlite")
    db.upsert_user(SUB, email=None, name="Ann", preferred_username="ann", groups=[])
    return db


def _sql(path: Path, sql: str, args: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _files(path: Path) -> bytes:
    return b"".join(p.read_bytes() for p in (path, Path(f"{path}-wal")) if p.exists())


def _note(db: Database, pid: str) -> None:
    row = {
        "id": pid,
        "owner_sub": SUB,
        "deck_id": "42",
        "baseline_fingerprint": "f",
        "changes": [],
        "diff_text": "",
        "expires_at": int(time.time()) + 3600,
    }
    assert db.save_proposal(row)


@pytest.mark.parametrize("name", ["MTG_PUBLIC_URL", "MTG_OIDC_ISSUER", "MTG_OIDC_CLIENT_ID"])
def test_no_deployment_value_has_a_built_in_stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    _write_secrets(tmp_path, monkeypatch)
    monkeypatch.delenv(name)
    with pytest.raises(ConfigError, match=name):
        load_settings()


def test_a_removed_variable_left_empty_is_not_warned_about(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _write_secrets(tmp_path, monkeypatch)
    for name in RETIRED_ENV:
        monkeypatch.setenv(name, "  ")
    monkeypatch.setenv(RETIRED_ENV[0], "1")
    load_settings()
    said = " ".join(r.getMessage() for r in caplog.records)
    assert RETIRED_ENV[0] in said
    assert not [n for n in RETIRED_ENV[1:] if f"{n} is set" in said]


def test_a_partly_upgraded_first_database_is_upgraded_again_cleanly(tmp_path: Path) -> None:
    _db(tmp_path).close()
    _sql(tmp_path / "g.sqlite", "PRAGMA user_version = 0")
    again = Database(tmp_path / "g.sqlite")
    assert again.schema_version == db_mod.SCHEMA_VERSION
    assert again.get_user(SUB) is not None


def test_an_interrupted_first_step_is_repeated_at_the_next_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cut_off(conn: sqlite3.Connection) -> None:
        raise RuntimeError("cut off")

    with monkeypatch.context() as m:
        m.setattr(db_mod, "MIGRATIONS", [cut_off, *db_mod.MIGRATIONS[1:]])
        with pytest.raises(RuntimeError):
            Database(tmp_path / "g.sqlite")
    assert _db(tmp_path).schema_version == db_mod.SCHEMA_VERSION


def test_an_upgrade_done_by_another_process_while_waiting_is_not_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "g.sqlite"
    _db(tmp_path).close()
    _sql(path, f"PRAGMA user_version = {db_mod.SCHEMA_VERSION - 1}")
    ran: list[str] = []

    def other_process_upgrades(*args: object) -> None:
        _sql(path, f"PRAGMA user_version = {db_mod.SCHEMA_VERSION}")

    monkeypatch.setattr(upgrade_backup, "save_before_upgrade", other_process_upgrades)
    monkeypatch.setattr(db_mod, "MIGRATIONS", [*db_mod.MIGRATIONS[:-1], lambda conn: ran.append("step")])
    assert Database(path).schema_version == db_mod.SCHEMA_VERSION
    assert ran == []


def test_an_alert_seen_before_the_upgrade_counts_as_read(tmp_path: Path) -> None:
    db = _db(tmp_path)
    seen = db.add_gateway_alert(SUB, "prices", "Seen", "m", "/", seen=True)
    unseen = db.add_gateway_alert(SUB, "prices", "New", "m", "/")
    db.close()
    path = tmp_path / "g.sqlite"
    _sql(path, "UPDATE gateway_alerts SET read_at = NULL")
    _sql(path, f"PRAGMA user_version = {db_mod.SCHEMA_VERSION - 1}")
    read = {a["id"]: a["read_at"] for a in Database(path).gateway_alerts(SUB)}
    assert read[seen] is not None and read[unseen] is None


async def test_no_token_or_code_is_written_to_the_database_as_sent(stack: Stack) -> None:
    h = stack.h
    client = await h.register()
    code, _ = await h.full_login(client)
    with_code = _files(h.settings.db_path)
    tokens = await h.tokens_for(client)
    stored = with_code + _files(h.settings.db_path)
    assert client["client_id"].encode() in stored
    for raw in (code, tokens["access_token"], tokens["refresh_token"]):
        assert raw.encode() not in stored


def test_an_unlinked_session_is_overwritten_on_disk(tmp_path: Path) -> None:
    db = _db(tmp_path)
    secret = "unlinked-session-" * 12
    db.save_link(SUB, username="ann", user_id="7", secret_enc=secret)
    assert secret.encode() in _files(db.path)
    assert db.revoke_link(SUB)
    assert b"unlinked-session-" not in _files(db.path)


def test_a_relinked_over_session_is_gone_from_the_write_ahead_log_at_once(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.save_link(SUB, username="ann", user_id="7", secret_enc="replaced-session-" * 12)
    db.save_link(SUB, username="ann", user_id="7", secret_enc="new")
    on_disk = _files(db.path)
    assert b"ann" in on_disk and b"replaced-session-" not in on_disk


def test_a_refresh_that_raced_an_unlink_stores_no_session(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.save_link(SUB, username="ann", user_id="7", secret_enc="old")
    db.revoke_link(SUB)
    assert db.update_link_secret(SUB, "late") is False
    assert _sql(db.path, "SELECT secret_enc FROM archidekt_links") == [("",)]


def _request(
    db: Database, app: Callable, *, limit: float = 0.3, **options: Any
) -> tuple[httpx.AsyncClient, dbwait.DatabaseWaitMiddleware]:
    wrapped = dbwait.DatabaseWaitMiddleware(app, db=db, limit=limit, **options)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=wrapped), base_url="https://mtg.test")
    return http, wrapped


async def _ok(send: Callable) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"ok"})


class _OtherProcess:
    def __init__(self, path: Path) -> None:
        self.conn = sqlite3.connect(path, isolation_level=None)

    def lock(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")

    def free(self) -> None:
        if self.conn.in_transaction:
            self.conn.execute("COMMIT")


def _write(db: Database) -> None:
    try:
        db.touch_user(SUB)
    except DatabaseBusy:
        pass


async def test_a_request_that_already_wrote_is_answered_busy_and_never_run_again(tmp_path: Path) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    runs: list[int] = []

    async def app(scope: Any, receive: Any, send: Callable) -> None:
        runs.append(1)
        other.free()
        _write(db)
        other.lock()
        _write(db)
        asyncio.get_running_loop().call_later(0.05, other.free)
        await _ok(send)

    other.lock()
    http, _ = _request(db, app)
    async with http:
        reply = await http.get("/decks")
    other.free()
    assert reply.status_code == 503 and len(runs) == 1


async def test_an_answer_whose_write_met_the_lock_is_dropped_and_the_request_rerun(tmp_path: Path) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    runs: list[int] = []

    async def app(scope: Any, receive: Any, send: Callable) -> None:
        runs.append(1)
        _write(db)
        asyncio.get_running_loop().call_later(0.05, other.free)
        await _ok(send)

    other.lock()
    http, _ = _request(db, app, limit=5.0)
    async with http:
        reply = await http.get("/decks")
    assert reply.status_code == 200 and len(runs) == 2


async def test_a_usage_counter_never_makes_a_request_wait_or_run_again(tmp_path: Path) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    runs: list[int] = []

    async def app(scope: Any, receive: Any, send: Callable) -> None:
        runs.append(1)
        try:
            db.metrics_increment("2026-12-01", SUB, "tool", "whoami")
        except DatabaseBusy:
            pass
        await _ok(send)

    other.lock()
    http, _ = _request(db, app)
    async with http:
        reply = await http.get("/decks")
    other.free()
    assert reply.status_code == 200 and len(runs) == 1


def _tool_call(padding: int = 0) -> bytes:
    params = {"name": "whoami", "arguments": {"x": "a" * padding}}
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}).encode()


@pytest.mark.parametrize(
    ("reads", "padding", "goes_ahead"),
    [
        (lambda name: True, 0, True),
        (None, 0, False),
        (lambda name: True, 2 * 1024 * 1024, False),
    ],
    ids=["a small read", "no list of reading tools", "a body over the read-ahead size"],
)
async def test_an_assistant_call_goes_ahead_under_a_lock_only_when_it_is_known_to_read(
    tmp_path: Path, reads: Callable[[str], bool] | None, padding: int, goes_ahead: bool
) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    runs: list[int] = []

    async def app(scope: Any, receive: Any, send: Callable) -> None:
        runs.append(1)
        await _ok(send)

    other.lock()
    http, _ = _request(db, app, limit=0.1, reads=reads)
    async with http:
        reply = await http.post("/mcp", content=_tool_call(padding))
    other.free()
    assert (reply.status_code, len(runs)) == ((200, 1) if goes_ahead else (503, 0))


async def test_everyone_waiting_for_the_lock_shares_one_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    real = db.wait_write_free
    waits: list[float] = []

    def counted(timeout: float) -> bool:
        waits.append(timeout)
        return real(timeout)

    monkeypatch.setattr(db, "wait_write_free", counted)
    other.lock()
    waiting = [asyncio.ensure_future(dbwait.until_write_free(db, 5.0)) for _ in range(4)]
    await asyncio.sleep(0.05)
    other.free()
    assert await asyncio.gather(*waiting) == [True] * 4
    assert len(waits) == 1


async def test_settle_waits_in_a_job_step_and_never_stretches_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db(tmp_path)
    other = _OtherProcess(db.path)
    waits: list[float] = []

    def counted(timeout: float) -> bool:
        waits.append(timeout)
        return False

    monkeypatch.setattr(db, "wait_write_free", counted)
    monkeypatch.setattr(dbwait, "JOB_WAIT_SECONDS", 0.05)

    async def app(scope: Any, receive: Any, send: Callable) -> None:
        await dbwait.settle()
        await _ok(send)

    other.lock()
    http, _ = _request(db, app)
    async with http:
        assert (await http.get("/decks")).status_code == 200
    assert waits == []
    with dbwait.job(db):
        await dbwait.settle()
    other.free()
    assert waits


def test_asking_whether_a_write_could_start_never_waits_for_this_process_either(tmp_path: Path) -> None:
    db = _db(tmp_path)
    answers: list[bool] = []
    asker = threading.Thread(target=lambda: answers.append(db.write_free()), daemon=True)
    with db.tx():
        asker.start()
        asker.join(2.0)
        answered_while_held = list(answers)
    asker.join(2.0)
    assert answered_while_held == [False]


def test_watchers_are_told_when_only_a_proposals_expiry_changes(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _note(db, "a")
    told: list[tuple[str, str | None]] = []
    db.watch_proposals(lambda sub, deck_id: told.append((sub, deck_id)))
    assert db.restart_expiry("a", SUB, int(time.time()) + 7200)
    assert told == [(SUB, "42")]


def test_an_app_that_already_held_a_token_is_not_a_new_assistant(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.save_token(
        "t",
        kind="access",
        client_id="old-app",
        sub=SUB,
        scopes=[],
        resource=None,
        family="f",
        expires_at=int(time.time()) + 60,
    )
    assert db.note_assistant(SUB, "one", "old-app") is False
    assert db.note_assistant(SUB, "two", "new-app") is True


def test_an_authorization_code_can_be_used_once_only(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.save_auth_code("code", client_id="c", data={}, expires_at=int(time.time()) + 60)
    assert db.use_auth_code("code", "first") is True
    assert db.use_auth_code("code", "second") is False
    assert db.get_auth_code("code", "c") == {"used_family": "first"}


def test_an_event_with_no_member_is_on_the_admin_page_and_no_members(tmp_path: Path) -> None:
    db = _db(tmp_path)
    db.audit("nobody_event")
    db.audit("member_event", sub=SUB)
    assert [r["event"] for r in db.audit_for_user(SUB)] == ["member_event"]
    assert "nobody_event" in [r["event"] for r in db.audit_recent()]


def test_the_history_decks_list_works_before_any_report_was_ever_made(tmp_path: Path) -> None:
    assert _db(tmp_path).history_decks(SUB) == {}


def test_links_read_ahead_are_not_served_after_their_block_ends(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _note(db, "a")
    _note(db, "b")
    with db.read_ahead(SUB, ["a", "b"]):
        assert db.proposal_links(SUB, ["a"]) == []
    elsewhere = contextvars.copy_context()
    assert elsewhere.run(db.link_proposals, "a", SUB, "depends_on", "b")
    assert [lk["other_id"] for lk in db.proposal_links(SUB, ["a"])] == ["b"]


def test_a_note_already_held_is_given_the_new_cause_too(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _note(db, "first")
    _note(db, "waiting")
    assert db.link_proposals("waiting", SUB, "depends_on", "first")
    assert db.set_hold("waiting", SUB, "depends:other:failed")
    _sql(db.path, "UPDATE proposals SET state = 'rejected' WHERE id = 'first'")
    db.hold_blocked(SUB)
    reason = db.get_proposal("waiting", SUB)["status_reason"]
    assert reason.split("|") == ["depends:other:failed", "depends:first:rejected"]


@pytest.mark.parametrize("gone", ["the member", "the apply"])
def test_an_apply_that_outlives_delete_my_data_stores_no_snapshot(tmp_path: Path, gone: str) -> None:
    db = _db(tmp_path)
    _note(db, "a")

    def take(snapshot_id: str) -> bool:
        return db.save_snapshot(
            snapshot_id,
            owner_sub=SUB,
            deck_id="42",
            proposal_id="a",
            fingerprint="f",
            deck={},
            while_applying=True,
        )

    assert db.claim_proposal("a", SUB)
    assert take("during") is True
    if gone == "the member":
        db.delete_member_data(SUB)
    else:
        _sql(db.path, "UPDATE proposals SET state = 'pending'")
    assert take("after") is False
    assert _sql(db.path, "SELECT COUNT(*) FROM snapshots WHERE id = 'after'") == [(0,)]


def test_every_snapshot_of_one_proposal_keeps_its_own_queued_copy_delete(tmp_path: Path) -> None:
    db = _db(tmp_path)
    for snapshot_id, copy in (("s1", "501"), ("s2", "502")):
        db.queue_backup_delete(
            snapshot_id, sub=SUB, backup_deck_id=copy, deck_id="42", proposal_id="a", due=0
        )
    assert [q["backup_deck_id"] for q in db.queued_backup_deletes()] == ["501", "502"]


def test_nothing_can_write_a_result_between_its_read_and_its_rewrite(tmp_path: Path) -> None:
    db = _db(tmp_path)
    _note(db, "a")
    got_in: list[bool] = []

    def edit(result: Any) -> dict[str, Any]:
        conn = sqlite3.connect(db.path, isolation_level=None, timeout=0)
        try:
            conn.execute("BEGIN IMMEDIATE")
            got_in.append(True)
            conn.execute("ROLLBACK")
        except sqlite3.OperationalError:
            got_in.append(False)
        finally:
            conn.close()
        return {"edited": True}

    assert db.edit_proposal_result("a", SUB, edit)
    assert got_in == [False]


def test_a_dismissed_alert_is_not_kept_again_under_the_same_key(tmp_path: Path) -> None:
    db = _db(tmp_path)
    first = db.add_gateway_alert(SUB, "prices", "A", "m", "/", ukey="same")
    assert first is not None
    db.dismiss_gateway_alerts(SUB, [first])
    assert db.add_gateway_alert(SUB, "prices", "A", "m", "/", ukey="same") is None


def test_an_archidekt_alert_dismissed_long_ago_never_comes_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _db(tmp_path)

    def add(title: str, key: str) -> int | None:
        return db.add_gateway_alert(SUB, "archidekt", title, "m", "/", kind="archidekt", ukey=key)

    with monkeypatch.context() as m:
        long_ago = time.time() - 400 * 86400
        m.setattr(time, "time", lambda: long_ago)
        old = add("Old", "old")
        assert old is not None
        db.dismiss_gateway_alerts(SUB, [old])
    assert add("Later", "later") is not None
    assert add("Old", "old") is None
    assert [a["title"] for a in db.gateway_alerts(SUB, dismissed=True)] == [""]
