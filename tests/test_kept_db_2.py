from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.db import MIGRATIONS, Database

DAY = 86400


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(tmp_path / "g.sqlite")
    yield database
    database.close()


def _proposal(db: Database, pid: str, **over: Any) -> None:
    db.upsert_user("u", email=None, name=None, preferred_username=None, groups=[])
    row = {
        "id": pid,
        "owner_sub": "u",
        "deck_id": "1",
        "baseline_fingerprint": "",
        "changes": [],
        "diff_text": "",
        "expires_at": int(time.time()) + 3600,
        **over,
    }
    assert db.save_proposal(row)


def test_registrations_nobody_ever_signed_in_with_are_cut_back_to_two_thousand(db: Database) -> None:
    for i in range(2_600):
        db.save_client(f"c{i}", {"client_name": "x"})
    db.purge_expired()
    left = sum(db.get_client(f"c{i}") is not None for i in range(2_600))
    assert 1_000 <= left <= 2_000, left


def test_closed_changes_go_after_a_month_and_applied_ones_stay_as_long_as_the_audit_log(
    db: Database,
) -> None:
    now = int(time.time())
    ages = {"closed_25": 25, "closed_32": 32, "applied_40": 40, "applied_360": 360, "applied_370": 370}
    for pid, days in ages.items():
        _proposal(db, pid)
        db.audit(pid)
        then = now - days * DAY
        state = "applied" if pid.startswith("applied") else "rejected"
        with db.tx() as c:
            c.execute(
                "UPDATE proposals SET state = ?, created_at = ?, applied_at = ? WHERE id = ?",
                (state, then, then if state == "applied" else None, pid),
            )
            c.execute("UPDATE audit_log SET at = ? WHERE event = ?", (then, pid))
    db.purge_expired()
    kept = {pid for pid in ages if db.get_proposal(pid, "u") is not None}
    assert kept == {"closed_25", "applied_40", "applied_360"}
    assert db.audit_seen("applied_360") and not db.audit_seen("applied_370")


def test_more_saved_card_models_can_be_asked_for_than_one_sqlite_query_takes(db: Database) -> None:
    keys = [f"card {i}" for i in range(300_000)]
    assert db.get_card_models(keys, "u") == []


def test_the_one_grant_kept_before_sign_outs_becomes_the_members_ai_app_grant(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    for number, step in enumerate(MIGRATIONS[:16], start=1):
        step(conn)
        conn.execute(f"PRAGMA user_version = {number}")
    conn.execute(
        "INSERT INTO idp_grants (sub, refresh_enc, access_enc, access_expires_at, updated_at) "
        "VALUES ('u', 'kept-refresh', 'kept-access', 5, 6)"
    )
    conn.close()
    database = Database(path)
    try:
        grant = database.get_idp_grant("ai:u")
        assert grant is not None and grant["refresh_enc"] == "kept-refresh"
        assert [g["holder"] for g in database.idp_grants_for("u")] == ["ai:u"]
    finally:
        database.close()


def test_a_used_sign_in_code_is_still_known_as_used_after_everything_is_revoked(db: Database) -> None:
    for code in ("used", "unused"):
        db.save_auth_code(code, client_id="c", data={"subject": "u"}, expires_at=int(time.time()) + 600)
    assert db.use_auth_code("used", "family-1")
    db.revoke_all_for_user("u")
    assert db.get_auth_code("used", "c") == {"used_family": "family-1"}
    assert db.get_auth_code("unused", "c") is None


def test_a_browser_that_starts_many_sign_ins_keeps_the_newest_ones(db: Database) -> None:
    for i in range(25):
        db.create_login_session(
            f"login-{i}",
            client_id="c",
            params={},
            oidc_nonce="n",
            oidc_code_verifier="v",
            ttl=600 + i,
            binding_hash="one-browser",
        )
    kept = [i for i in range(25) if db.get_login_session_exists(f"login-{i}")]
    assert 0 < len(kept) < 25 and kept == list(range(25 - len(kept), 25)), kept


@pytest.mark.parametrize(
    ("result", "marked"),
    [
        ({"error": "interrupted"}, True),
        ({"error": "interrupted", "read_back": "none"}, False),
        ({"error": "interrupted", "read_back": "some"}, False),
        ({"error": "refused"}, False),
    ],
)
def test_only_a_cut_off_change_not_yet_read_back_is_marked_applied(
    db: Database, result: dict[str, str], marked: bool
) -> None:
    _proposal(db, "p")
    with db.tx() as c:
        c.execute("UPDATE proposals SET state = 'failed', result_json = ?", (json.dumps(result),))
    assert db.applied_after_read_back("p", "u", {"read_back": "all"}) is marked
    row = db.get_proposal("p", "u")
    assert row is not None and row["state"] == ("applied" if marked else "failed")


def test_a_broken_snapshot_setting_does_not_stop_the_nightly_purge(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> int:
        raise RuntimeError("settings table unreadable")

    monkeypatch.setattr(db, "snapshots_source", broken)
    for i in range(40):
        db.save_snapshot(f"s{i}", owner_sub="u", deck_id="1", proposal_id=None, fingerprint="f", deck={})
    db.save_auth_code("old", client_id="c", data={}, expires_at=1)
    db.purge_expired()
    assert db.get_auth_code("old", "c") is None
    assert 0 < sum(db.get_snapshot(f"s{i}", "u") is not None for i in range(40)) < 40


def test_a_long_run_of_deck_page_edits_never_pushes_out_an_assistants_restore_point(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db, "snapshots_source", lambda: 3)
    now = int(time.time())
    names = ["assistant", *(f"page{i}" for i in range(8))]
    for age, name in enumerate(names):
        by = "some-assistant" if name == "assistant" else "__browser__"
        _proposal(db, name, kind="edit", created_by_client=by)
        db.save_snapshot(name, owner_sub="u", deck_id="1", proposal_id=name, fingerprint="f", deck={})
        with db.tx() as c:
            c.execute("UPDATE snapshots SET taken_at = ? WHERE id = ?", (now - 1000 + age, name))
    db.purge_expired()
    kept = [n for n in names if db.get_snapshot(n, "u") is not None]
    assert kept == ["assistant", "page5", "page6", "page7"]


def _grant(db: Database, refresh: str, *, signed_in: bool = False) -> None:
    db.save_idp_grant(
        "s:abc", "u", refresh_enc=refresh, access_enc="a", access_expires_at=9, signed_in=signed_in
    )


def test_a_renewal_leaves_the_providers_last_yes_as_it_was(db: Database) -> None:
    _grant(db, "first", signed_in=True)
    with db.tx() as c:
        c.execute("UPDATE idp_grants SET checked_at = 1000")
    _grant(db, "renewed")
    grant = db.get_idp_grant("s:abc")
    assert grant is not None and (grant["refresh_enc"], grant["checked_at"]) == ("renewed", 1000)


def test_a_background_renewal_never_overwrites_a_grant_replaced_meanwhile(db: Database) -> None:
    _grant(db, "from-a-newer-sign-in")
    new = {"refresh_enc": "late", "access_enc": "late", "access_expires_at": 1}
    assert db.replace_idp_grant("s:abc", old_refresh_enc="the-one-renewed", **new) is False
    grant = db.get_idp_grant("s:abc")
    assert grant is not None and grant["refresh_enc"] == "from-a-newer-sign-in"
    assert db.replace_idp_grant("s:abc", old_refresh_enc="from-a-newer-sign-in", **new) is True
