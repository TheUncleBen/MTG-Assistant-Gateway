from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.db import MEMBER_TABLES, Database

GONE = "gone"


def stored(db: Database) -> dict[str, int]:
    return stored_for(db, GONE)


def stored_for(db: Database, sub: str) -> dict[str, int]:
    there = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    out = {}
    for table, column in (*MEMBER_TABLES, ("deck_covers", "owner_sub")):
        if table not in there:
            continue
        row = db._conn.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (sub,)).fetchone()
        out[table] = row[0]
    return {table: n for table, n in out.items() if n}


def a_change() -> dict[str, Any]:
    return {
        "id": "p1",
        "owner_sub": GONE,
        "deck_id": "42",
        "baseline_fingerprint": "x",
        "changes": [],
        "diff_text": "",
        "expires_at": int(time.time()) + 1000,
    }


def delete_later(db: Database) -> None:
    db.queue_backup_delete("s1", sub=GONE, backup_deck_id="7", deck_id="42", proposal_id=None, due=0)


WRITERS = {
    "a proposal": lambda db: db.save_proposal(a_change()),
    "an assistant seen": lambda db: db.note_assistant(GONE, "claude", "c1"),
    "an assistant's mode": lambda db: db.set_assistant_mode(GONE, "claude", "auto"),
    "a backup copy to delete": delete_later,
    "a cover": lambda db: db.save_deck_cover("42", "uid", "Opt", owner_sub=GONE),
    "a choice": lambda db: db.set_pref(GONE, "look", "dark"),
    "an alert": lambda db: db.add_gateway_alert(GONE, "x", "a", "b", "/"),
}


@pytest.mark.parametrize("what", WRITERS)
def test_nothing_is_stored_for_a_deleted_member(tmp_path: Path, what: str) -> None:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user(GONE, email=None, name=None, preferred_username=None, groups=[])
    WRITERS[what](db)
    kept = stored(db)
    assert len(kept) == 2, kept
    db.delete_member_data(GONE)
    assert stored(db) == {}
    WRITERS[what](db)
    assert stored(db) == {}
