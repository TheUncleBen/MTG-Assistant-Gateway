from __future__ import annotations

import re
import sqlite3
import threading
import time
import tracemalloc
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from mtg_gateway import db as db_mod
from mtg_gateway import dbwait
from mtg_gateway.db import Database
from mtg_gateway.decklist import parse_decklist
from mtg_gateway.mf_proxy import MysticForgeProxy

from .conftest import FakeIdP, Stack, open_stack
from .test_approval_modes import _adds, _set_mode
from .test_companion import COMPANION
from .test_deck_stats import _CAT, _basics, card, compute, deck
from .test_decks_and_proxy import Browser, _ValidateDecklistInput, call, linked_user, structured
from .test_speed import _linked


def _note(db: Database, pid: str, **more: object) -> None:
    db.upsert_user("m1", email=None, name=None, preferred_username=None, groups=[])
    assert db.save_proposal(
        {
            "id": pid,
            "owner_sub": "m1",
            "deck_id": "1",
            "deck_name": "Tide Pool",
            "baseline_fingerprint": "fp",
            "changes": [{"op": "add", "name": pid}],
            "diff_text": f"+1 {pid}",
            "expires_at": int(time.time()) + 3600,
            "created_by_client": "app-1",
            **more,
        }
    )


@pytest.fixture
def store(tmp_path: Path):
    db = Database(tmp_path / "kept.sqlite")
    yield db
    db.close()


def test_a_busy_reader_never_fails_an_unlink_and_the_next_checkpoint_catches_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db_mod, "BUSY_TIMEOUT_MS", 20)
    db = Database(tmp_path / "wal.sqlite")
    db.save_link("m1", username="tidecaller", user_id="7", secret_enc="sealed")
    wal = Path(f"{db.path}-wal")
    reader = sqlite3.connect(str(db.path), isolation_level=None)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM archidekt_links").fetchall()
        assert db.revoke_link("m1") is True
        assert wal.stat().st_size > 0
        reader.execute("COMMIT")
        db.flush_wal()
        assert wal.stat().st_size == 0
    finally:
        reader.close()
        db.close()


async def test_rows_the_member_applied_by_hand_never_count_against_the_assistants_limit(
    stack: Stack,
) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "semi")
    mine = structured(await _adds(h, token, 5))
    b = Browser(h)
    await b.login()
    url = f"/proposals/{mine['proposal_id']}"
    r = await b.http.post(url, data={**await b.review_form(url), "action": "apply"})
    await b.aclose()
    assert r.status_code == 303 and r.headers["location"].endswith("?ok=applied"), r.headers
    changes = [{"action": "add", "card_name": "Command Tower"}]
    p = structured(await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes}))
    assert p["ok"] and p["assistant_may_apply"] is True, p


async def test_history_names_a_deck_by_the_deck_not_by_a_report_on_a_proposal(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with open_stack(tmp_path, idp, COMPANION) as stack:
        await _names_after_a_proposal_report(stack)


async def _names_after_a_proposal_report(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    gw = h.app.state.gateway
    changes = [{"action": "add", "card_name": "Arcane Signet"}]
    args = {"deck_id": "42", "changes": changes}
    p = structured(await call(h, token, "propose_deck_changes", args))
    applied = {"proposal_id": p["proposal_id"]}
    assert structured(await call(h, token, "apply_proposal", applied))["state"] == "applied"
    stack.ark.decks[42]["name"] = "Renamed Since"
    gw.decks.forget_member("user-1")
    own = structured(await call(h, token, "run_deck_report", {"deck_ref": "42", "games": 20}))
    assert own["ok"], own
    with gw.db.tx() as c:
        c.execute("UPDATE proposals SET created_at = created_at - 200")
        c.execute("UPDATE snapshots SET taken_at = taken_at - 200")
        c.execute("UPDATE reports SET taken_at = taken_at - 100")
    rep = structured(await call(h, token, "run_deck_report", {**applied, "games": 20}))
    assert rep.get("stored") is True, rep
    names = [r[0] for r in gw.db._conn.execute("SELECT deck_name FROM reports ORDER BY taken_at")]
    assert names == ["Renamed Since", "Sample Commander Deck"]
    assert gw.db.history_decks("user-1")["42"] == "Renamed Since"


def test_an_expired_proposal_cannot_be_amended(store: Database) -> None:
    _note(store, "old", expires_at=int(time.time()) - 60)
    _note(store, "live")
    new = {"expect_version": 1, "changes": [], "rows": None, "diff_text": "n", "by_client": "app-1"}
    assert store.amend_proposal("live", "m1", **new) == 2
    assert store.amend_proposal("old", "m1", **new) is None


def test_an_amend_that_works_out_no_resulting_deck_clears_the_old_one(store: Database) -> None:
    _note(store, "a")
    new = {"changes": [], "rows": None, "diff_text": "n", "by_client": "app-1"}
    assert store.amend_proposal("a", "m1", expect_version=1, deck_after={"cards": 100}, **new) == 2
    assert store.get_proposal("a", "m1")["deck_after"] == {"cards": 100}
    assert store.amend_proposal("a", "m1", expect_version=2, **new) == 3
    assert store.get_proposal("a", "m1")["deck_after"] is None


def test_a_waiting_note_is_held_once_the_note_it_replaces_was_applied(store: Database) -> None:
    _note(store, "first")
    _note(store, "second")
    assert store.link_proposals("second", "m1", "replaces", "first")
    store.finish_proposal("first", state="applied")
    board = {row["id"]: row for row in store.pending_board("m1")}
    assert board["second"]["status"] == "held"


def test_a_snapshot_and_a_queued_copy_delete_name_only_an_active_links_account(store: Database) -> None:
    store.upsert_user("m1", email=None, name=None, preferred_username=None, groups=[])

    def keep(sid: str) -> tuple[object, object]:
        store.save_snapshot(sid, owner_sub="m1", deck_id="1", proposal_id=None, fingerprint="f", deck={})
        store.queue_backup_delete(sid, sub="m1", backup_deck_id="9", deck_id="1", proposal_id=None, due=0)
        (row,) = [r for r in store.list_snapshots("m1") if r["snapshot_id"] == sid]
        queued = store.next_backup_delete(int(time.time()))
        assert queued is not None and queued["snapshot_id"] == sid
        store.drop_backup_delete(sid)
        return row["linked_account_id"], queued["archidekt_user_id"]

    store.save_link("m1", username="tidecaller", user_id="7", secret_enc="sealed")
    assert keep("linked") == ("7", "7")
    store.revoke_link("m1")
    assert keep("unlinked") == (None, None)


def test_listing_snapshots_never_loads_the_whole_decks(store: Database) -> None:
    whole = {"name": "Tide Pool", "note": "x" * 1_000_000}
    for n in range(8):
        store.save_snapshot(
            f"s{n}", owner_sub="m1", deck_id="1", proposal_id=None, fingerprint="f", deck=whole
        )
    tracemalloc.start()
    try:
        assert len(store.list_snapshots("m1")) == 8
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 500_000, peak


@pytest.mark.parametrize(
    ("state", "stopped"), [("rejected", True), ("expired", True), ("pending", True), ("applied", False)]
)
def test_a_snapshot_of_a_proposal_that_was_never_applied_is_a_stopped_attempt(
    store: Database, state: str, stopped: bool
) -> None:
    _note(store, "a")
    store.save_snapshot("s", owner_sub="m1", deck_id="1", proposal_id="a", fingerprint="f", deck={})
    with store.tx() as c:
        c.execute("UPDATE proposals SET state = ?", (state,))
    (row,) = store.list_snapshots("m1")
    assert row.get("stopped_attempt", False) is stopped


def test_a_card_models_listed_size_is_its_bytes(store: Database) -> None:
    model = '{"note": "éééééééé"}'
    assert store.put_card_model("opt", "Opt", model, "m1", 100)
    (row,) = store.list_card_models()
    assert row["size"] == len(model.encode())


def _locked(db: Database) -> sqlite3.Connection:
    holder = sqlite3.connect(str(db.path), isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    return holder


async def _ok(scope, receive, send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def _client(app) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://mtg.test")


@pytest.mark.parametrize("method", ["GET", "HEAD", "POST"])
async def test_the_health_check_is_never_held_back_by_a_locked_database(store: Database, method: str) -> None:
    holder = _locked(store)
    try:
        async with _client(dbwait.DatabaseWaitMiddleware(_ok, db=store, limit=0.05)) as http:
            assert (await http.request(method, "/healthz")).status_code == 200
            assert (await http.post("/account")).status_code == 503
    finally:
        holder.close()


async def test_a_streamed_answer_waits_for_the_lock_because_it_cannot_be_run_again(
    store: Database,
) -> None:
    holder = _locked(store)
    release = threading.Timer(0.05, holder.rollback)

    async def stream(scope, receive, send) -> None:
        kind = [(b"content-type", b"text/event-stream")]
        await send({"type": "http.response.start", "status": 200, "headers": kind})
        release.start()
        store.audit("streamed_write", sub="m1")
        await send({"type": "http.response.body", "body": b"data: done\n\n"})

    try:
        async with _client(dbwait.DatabaseWaitMiddleware(stream, db=store)) as http:
            r = await http.get("/events")
    finally:
        release.join()
        holder.close()
    assert r.status_code == 200 and "done" in r.text
    assert [a["event"] for a in store.audit_for_user("m1", 5)] == ["streamed_write"]


async def test_a_lock_that_escapes_a_tool_call_is_answered_busy_not_raised() -> None:
    middleware = dbwait.tool_busy_middleware(lambda name: name == "get_deck")
    ctx = SimpleNamespace(method="tools/call", params={"name": "get_deck"})

    async def meets_the_lock(_ctx: object) -> None:
        raise sqlite3.OperationalError("database is locked")

    out = await middleware(ctx, meets_the_lock)
    assert out["isError"] is True and out["structuredContent"]["error"] == "busy", out


async def test_a_failed_wait_for_the_lock_never_fails_the_job(tmp_path: Path) -> None:
    db = Database(tmp_path / "gone.sqlite")
    db.close()
    with pytest.raises(sqlite3.Error):
        db.write_free()
    with dbwait.job(db):
        await dbwait.settle()


async def test_nothing_but_its_own_script_file_can_run_on_the_busy_page(store: Database) -> None:
    holder = _locked(store)
    try:
        async with _client(dbwait.DatabaseWaitMiddleware(_ok, db=store, limit=0.0)) as http:
            r = await http.post("/account", data={"password": "x"}, headers={"accept": "text/html"})
    finally:
        holder.close()
    policy = dict(d.strip().split(" ", 1) for d in r.headers["content-security-policy"].split(";"))
    assert policy["default-src"] == "'none'" and policy["script-src"] == "'self'"
    assert re.findall(r"<script[^>]*>", r.text) == ["<script src='/static/busy.js' defer>"]


@pytest.mark.parametrize("fmt", [25, 21], ids=["canadian-highlander", "gladiator"])
def test_a_second_copy_is_a_problem_in_singleton_formats_without_a_command_zone(fmt: int) -> None:
    two = deck([card("Sol Ring", 2), _basics(98)], format_id=fmt, categories=_CAT)
    checks = compute(two)["checks"]
    assert checks["singleton_violations"] and any("singleton" in p for p in checks["problems"])


async def test_a_list_the_gateway_cannot_read_gets_no_gateway_section_and_no_error() -> None:
    mf = MCPServer(name="mystic-forge-validate")

    @mf.tool(name="validate_decklist", description="validate a decklist")
    async def validate_decklist(params: _ValidateDecklistInput) -> str:
        return "# Validation: PASSED"

    proxy = MysticForgeProxy("http://mf.test/mcp", client_factory=lambda: Client(mf))
    out = await proxy.call("validate_decklist", {"decklist": "1 Sol Ring\n" + "x" * 400})
    assert not out.is_error
    assert out.content[0].text == "# Validation: PASSED"


@pytest.mark.parametrize("heading", ["Main Deck", "Main Deck (2 cards)"])
def test_a_research_tools_main_deck_heading_is_never_read_as_a_card(heading: str) -> None:
    cards = parse_decklist(f"Sideboard\n1 Opt\n\n{heading}\n1 Sol Ring\n1 Island\n")
    assert [(c.name, c.zone) for c in cards] == [
        ("Opt", "side"),
        ("Sol Ring", "main"),
        ("Island", "main"),
    ]


class _Page(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None], tuple[str, ...]]] = []
        self.open: list[str] = []
        self.feed(text)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs), tuple(self.open)))
        if tag not in ("input", "img", "br", "meta", "link", "source", "hr", "col"):
            self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        if tag in self.open:
            del self.open[len(self.open) - 1 - self.open[::-1].index(tag) :]


async def _deck_page(stack: Stack) -> httpx.Response:
    b = await _linked(stack, "/decks")
    try:
        r = await b.http.get("/decks/42", headers={"accept": "text/html"})
    finally:
        await b.aclose()
    assert r.status_code == 200, r.text
    return r


async def test_the_comment_count_sits_in_the_heading_and_the_thread_reads_as_loading(
    stack: Stack,
) -> None:
    r = await _deck_page(stack)
    (count,) = [t for t in _Page(r.text).tags if "data-count" in t[1] and t[1].get("class") == "cn"]
    assert count[2][-1] == "h2"
    panel = r.text[r.text.index("id='comments'") :]
    thread = panel[panel.index("class='thread'") : panel.index("Read the thread on Archidekt")]
    assert "Loading" in thread


async def test_the_deck_page_has_no_inline_handler_for_its_policy_to_block(stack: Stack) -> None:
    r = await _deck_page(stack)
    policy = r.headers["content-security-policy"]
    assert (
        "script-src 'self'" in policy and "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    )
    page = _Page(r.text)
    assert any("oddsform" in (a.get("class") or "") for _, a, _ in page.tags)
    assert [(t, k) for t, a, _ in page.tags for k in a if k.startswith("on")] == []
