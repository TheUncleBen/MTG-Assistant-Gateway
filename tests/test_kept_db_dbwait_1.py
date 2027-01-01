from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from mtg_gateway import cimd, dbwait
from mtg_gateway import db as dbmod
from mtg_gateway.db import Database, DatabaseBusy, ReadThrough, lock_failures, read_through

from .conftest import FakeIdP, make_settings
from .test_cimd import CLIENT_URL, DocHost
from .test_db_lock_wait import _hold
from .test_history_delete import _snapshot
from .test_round4_web import Harness, running


@pytest.fixture
def db(tmp_path: Path):
    d = Database(tmp_path / "gw.sqlite")
    d.upsert_user("u", email=None, name=None, preferred_username=None, groups=[])
    yield d
    d.close()


def _column(d: Database, sql: str) -> list[Any]:
    return [r[0] for r in d._conn.execute(sql).fetchall()]


def test_a_disconnected_app_with_every_token_revoked_is_still_the_members_own(db: Database) -> None:
    db.save_token(
        "t1",
        kind="access",
        client_id="app",
        sub="u",
        scopes=[],
        resource=None,
        family="f",
        expires_at=int(time.time()) + 600,
    )
    assert db.revoke_client_for_user("u", "app")
    assert db.member_used_client("u", "app") is True
    assert db.member_used_client("u", "another-app") is False


async def test_a_refused_document_is_not_served_as_a_stale_copy_when_its_host_then_fails(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cimd, "FAILURE_TTL", 0)
    docs = DocHost()
    docs.serve()
    async with running(Harness(make_settings(tmp_path), idp, cimd=docs.fetcher())) as h:
        provider = h.app.state.gateway.provider
        assert await provider.get_client(CLIENT_URL)
        h.db.mark_cimd_client_signed_in(CLIENT_URL)
        with h.db.tx() as c:
            c.execute("UPDATE cimd_clients SET expires_at = ?", (int(time.time()) - 60,))
        del docs.docs[CLIENT_URL]
        assert await provider.get_client(CLIENT_URL) is None
        docs.serve(status=503)
        assert await provider.get_client(CLIENT_URL) is None


def test_trimming_sign_ins_levels_the_busiest_networks_instead_of_emptying_one(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    common: dict[str, Any] = {"params": {}, "oidc_nonce": "n", "oidc_code_verifier": "v"}
    for source, count in (("net-a", 5), ("net-b", 4)):
        for i in range(count):
            db.create_login_session(f"{source}-{i}", client_id="c", ttl=600, source_hash=source, **common)
    monkeypatch.setattr(dbmod, "MAX_LOGIN_SESSIONS", 6)
    db.purge_expired()
    left = _column(db, "SELECT source_hash FROM login_sessions")
    assert (left.count("net-a"), left.count("net-b")) == (3, 3)


def test_saving_a_stored_document_again_at_the_cap_pushes_no_other_out(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dbmod, "MAX_CIMD_CLIENTS", 3)
    urls = [f"https://{n}.example/c" for n in ("one", "two", "three")]
    for url in urls:
        db.save_cimd_client(url, {"client_id": url}, 600)
    db.save_cimd_client(urls[2], {"client_id": urls[2]}, 600)
    assert sorted(_column(db, "SELECT client_id FROM cimd_clients")) == sorted(urls)


def test_the_site_with_the_most_documents_gives_up_rows_before_an_older_lone_one(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    lone = "https://assistant.example/c"
    db.save_cimd_client(lone, {}, 600)
    for i in range(4):
        db.save_cimd_client(f"https://h{i}.flood.example/c", {}, 600)
    monkeypatch.setattr(dbmod, "MAX_CIMD_CLIENTS", 3)
    db.purge_expired()
    left = _column(db, "SELECT client_id FROM cimd_clients")
    assert lone in left and len(left) == 3, left


def _proposal(d: Database, pid: str, **over: Any) -> None:
    d.save_proposal(
        {
            "id": pid,
            "owner_sub": "u",
            "kind": "deck",
            "deck_id": "42",
            "deck_name": "Practice Deck",
            "baseline_fingerprint": "f",
            "changes": [],
            "diff_text": "",
            "expires_at": int(time.time()) + 3600,
            "created_by_client": "__browser__",
            **over,
        }
    )


def test_review_rows_built_for_an_older_version_never_replace_an_amends_rows(db: Database) -> None:
    _proposal(db, "p1", rows=[{"kind": "add", "name": "Opt"}])
    with db.tx() as c:
        c.execute("UPDATE proposals SET version = 2 WHERE id = 'p1'")
    assert db.fill_proposal_rows("p1", "u", [{"kind": "add", "name": "Stale"}], 1) is False
    assert db.get_proposal("p1", "u")["rows"] == [{"kind": "add", "name": "Opt"}]
    assert db.fill_proposal_rows("p1", "u", [{"kind": "add", "name": "Fresh"}], 2) is True


def test_the_snapshot_a_running_restore_is_putting_back_cannot_be_deleted(db: Database) -> None:
    _snapshot(db, "u", "snapheld")
    _proposal(db, "p1", kind="restore", changes={"snapshot_id": "snapheld", "details": {}})
    with db.tx() as c:
        c.execute("UPDATE proposals SET state = 'applying' WHERE id = 'p1'")
    assert db.delete_snapshot("snapheld", "u") is False
    assert db.get_snapshot("snapheld", "u") is not None


def test_a_backup_that_dies_midway_leaves_no_file_holding_a_sign_in(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.save_link("u", username="u", user_id="1", secret_enc="SESSION-MARKER-" + "z" * 200)

    class Dies(sqlite3.Connection):
        def commit(self) -> None:
            raise RuntimeError("the process died")

    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, factory=Dies, **k))
    folder = tmp_path / "backups"
    with pytest.raises(RuntimeError, match="died"):
        db.backup_to(folder / "copy.sqlite")
    assert not [p.name for p in folder.iterdir() if b"SESSION-MARKER" in p.read_bytes()]


def test_a_backup_holds_no_identity_provider_token(db: Database, tmp_path: Path) -> None:
    db.save_idp_grant(
        "holder",
        "u",
        refresh_enc="REFRESH-MARKER-" + "r" * 100,
        access_enc="ACCESS-MARKER-" + "a" * 100,
        access_expires_at=int(time.time()) + 600,
    )
    out = tmp_path / "backups" / "copy.sqlite"
    db.backup_to(out)
    copy = out.read_bytes()
    assert b"REFRESH-MARKER" not in copy and b"ACCESS-MARKER" not in copy


def test_an_archidekt_alert_pushed_past_the_cap_never_comes_back_on_the_next_read(db: Database) -> None:
    def add(key: str) -> int | None:
        return db.add_gateway_alert("u", "comment", key, "m", "/x", keep=1, kind="archidekt", ukey=key)

    assert add("first") is not None
    assert add("second") is not None
    assert add("first") is None
    assert [a["title"] for a in db.gateway_alerts("u")] == ["second"]


class _FreesWhenWaitedFor:
    path = ":memory:"

    def __init__(self) -> None:
        self.locked = True

    def write_free(self) -> bool:
        return not self.locked

    def wait_write_free(self, limit: float) -> bool:
        self.locked = False
        return True


def _behind_the_wait(endpoint: Callable[..., Any]) -> httpx.AsyncClient:
    app = Starlette(routes=[Route("/{rest:path}", endpoint, methods=["GET", "POST"])])
    wrapped = dbwait.DatabaseWaitMiddleware(app, db=_FreesWhenWaitedFor(), limit=2.0, reads=lambda name: True)
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=wrapped), base_url="http://gateway.example.com"
    )


async def test_a_tool_call_run_again_after_the_lock_gets_its_whole_body_again() -> None:
    seen: list[bytes] = []

    async def endpoint(request: Request) -> PlainTextResponse:
        seen.append(await request.body())
        through = read_through.get()
        if through is not None and through.active:
            through.busy = True
            raise DatabaseBusy()
        return PlainTextResponse("done")

    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "whoami"}}
    async with _behind_the_wait(endpoint) as http:
        r = await asyncio.wait_for(http.post("/mcp", json=call), 5)
    assert r.text == "done"
    assert len(seen) == 2 and seen[0] == seen[1] != b""


async def test_a_request_that_already_saved_something_is_answered_busy_and_not_run_twice() -> None:
    runs: list[int] = []

    async def endpoint(request: Request) -> PlainTextResponse:
        runs.append(1)
        through = read_through.get()
        if through is not None and through.active:
            through.committed = True
            through.busy = True
            raise DatabaseBusy()
        return PlainTextResponse("ran again")

    async with _behind_the_wait(endpoint) as http:
        r = await http.get("/proposals")
    assert r.status_code == 503 and runs == [1]


async def test_a_changing_tool_that_met_the_lock_says_to_check_and_never_that_nothing_changed() -> None:
    async def call_next(ctx: Any) -> dict[str, Any]:
        seen = lock_failures.get()
        assert seen is not None
        seen["locked"] = True
        return {"isError": True}

    middleware = dbwait.tool_busy_middleware(lambda name: name == "reading")
    said = {}
    for name in ("changing", "reading"):
        ctx = SimpleNamespace(method="tools/call", params={"name": name})
        said[name] = (await middleware(ctx, call_next))["structuredContent"]["message"]
    assert "check where it stands first" in said["changing"]
    assert "Nothing was changed" not in said["changing"]
    assert "Nothing was changed" in said["reading"]


async def test_after_an_outside_change_a_write_waits_for_the_lock_and_is_kept(db: Database) -> None:
    through = ReadThrough(db, time.monotonic() + 10)
    token = read_through.set(through)
    try:
        await dbwait.before_side_effect()
        holder = _hold(str(db.path), 0.4)
        try:
            db.upsert_user("kept", email=None, name=None, preferred_username=None, groups=[])
        finally:
            holder.wait(timeout=30)
    finally:
        read_through.reset(token)
    assert "kept" in _column(db, "SELECT sub FROM users")


@pytest.mark.parametrize("content_type", ["multipart/form-data; boundary=x", "application/json"])
async def test_an_upload_turned_away_busy_is_still_read_to_its_end(content_type: str) -> None:
    chunks = [
        {"type": "http.request", "body": b"one", "more_body": True},
        {"type": "http.request", "body": b"two", "more_body": True},
        {"type": "http.request", "body": b"three", "more_body": False},
    ]
    sent: list[dict[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return chunks.pop(0)

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    async def never(scope: Any, receive: Any, send: Any) -> None:
        raise AssertionError("the database is locked")

    locked = SimpleNamespace(write_free=lambda: False, wait_write_free=lambda limit: False)
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/collection/import",
        "query_string": b"",
        "headers": [(b"accept", b"text/html"), (b"content-type", content_type.encode())],
    }
    await dbwait.DatabaseWaitMiddleware(never, db=locked, limit=0.0)(scope, receive, send)
    assert sent[0]["status"] == 503
    assert chunks == []


async def test_the_busy_pages_icon_needs_no_second_request_and_its_policy_lets_it_show() -> None:
    async def never(request: Request) -> PlainTextResponse:
        raise AssertionError("the database is locked")

    locked = SimpleNamespace(write_free=lambda: False, wait_write_free=lambda limit: False)
    app = Starlette(routes=[Route("/decks", never, methods=["POST"])])
    wrapped = dbwait.DatabaseWaitMiddleware(app, db=locked, limit=0.0)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=wrapped), base_url="http://gateway.example.com"
    ) as http:
        r = await http.post("/decks", headers={"Accept": "text/html"})
    assert r.status_code == 503 and "<img src='data:image/" in r.text, r.text
    rules = [rule.split() for rule in r.headers["content-security-policy"].split(";")]
    assert ["img-src", "data:"] in rules, rules
