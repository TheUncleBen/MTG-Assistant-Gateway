import json
import sqlite3
from pathlib import Path

import pytest

from mtg_gateway.config import LiveSettings
from mtg_gateway.db import SCHEMA_VERSION, Database
from tests.conftest import make_settings
from tests.fixtures.upgrade.make_db_released import RELEASES, USAGE

FIXTURES = Path(__file__).parent / "fixtures" / "upgrade"
SCHEMA_OF = {"0.7.46": 22, "0.7.47": 24}
MEMBER_DATA = {
    "users", "settings", "proposals", "proposal_versions", "snapshots", "owned_decks", "watch_cards",
    "watch_decks", "watch_lists", "binder_records", "binder_reads", "gateway_alerts",
    "account_prefs", "notify_prefs", "card_models", "job_runs", "deck_values", "price_points",
}  # fmt: skip


def _rows(path: Path) -> dict[str, list[dict]]:
    c = sqlite3.connect(path)
    c.row_factory = sqlite3.Row
    try:
        query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        names = [r[0] for r in c.execute(query)]
        return {n: [dict(r) for r in c.execute(f"SELECT * FROM {n}")] for n in names}
    finally:
        c.close()


@pytest.fixture(params=sorted(RELEASES))
def released_db(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[str, Path, dict[str, list[dict]]]:
    path = tmp_path / "gateway.sqlite"
    c = sqlite3.connect(path)
    c.executescript((FIXTURES / f"db-v{request.param}.sql").read_text())
    c.close()
    return request.param, path, _rows(path)


def test_every_released_version_has_a_fixture() -> None:
    assert set(RELEASES) == {"0.7.46", "0.7.47"}
    assert "made-up data only" in USAGE
    assert sorted(p.name for p in FIXTURES.glob("db-v*.sql")) == [f"db-v{v}.sql" for v in sorted(RELEASES)]


def test_the_fixture_is_the_released_schema_with_two_made_up_rows_a_table(released_db) -> None:
    release, path, before = released_db
    assert MEMBER_DATA <= set(before)
    assert all(len(rows) == 2 for rows in before.values()), {t: len(r) for t, r in before.items()}
    c = sqlite3.connect(path)
    assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_OF[release]
    c.close()
    text = (FIXTURES / f"db-v{release}.sql").read_text()
    assert "@example.invalid" in text and "@gmail" not in text


def test_upgrading_a_released_database_keeps_every_row_and_value(released_db, tmp_path: Path) -> None:
    _release, path, before = released_db
    Database(path, upgrade_dir=tmp_path / "before-upgrade")
    after = _rows(path)
    c = sqlite3.connect(path)
    assert c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    assert c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []
    c.close()
    for table, rows in before.items():
        assert table in after, table
        assert len(after[table]) == len(rows), table
        for row in rows:
            assert any(all(new.get(k) == v for k, v in row.items()) for new in after[table]), (table, row)


def test_a_released_database_reads_back_through_the_app(released_db, tmp_path: Path) -> None:
    _release, path, _before = released_db
    db = Database(path, upgrade_dir=tmp_path / "before-upgrade")
    member = db.get_user("member-1")
    assert member["name"] == "Test Member"
    assert member["groups"] == ["THG-MTG-MCP-Users"]
    assert member["approval_mode"] == "semi"
    assert db.get_user("admin-1")["preferred_username"] == "admin1"
    assert db.stored_settings() == {"auto_apply_max_rows": 7, "proposal_expiry_days": 3}
    live = LiveSettings(make_settings(tmp_path), db)
    assert live.get("auto_apply_max_rows") == 7
    assert live.get("proposal_expiry_days") == 3
    assert db.get_pref("member-1", "deck_view") == "stacks"
    alerts = db.gateway_alerts("member-1")
    assert [a["title"] for a in alerts] == ["Price alert"]
    assert db.gateway_alert("member-1", alerts[0]["id"])["message"] == "Sol Ring went down"
    assert [m["name"] for m in db.card_models_of("member-1")] == ["Sol Ring"]
    (model,) = db.get_card_models(["sol-ring"], "member-1")
    assert json.loads(model["model_json"]) == {"note": "mana rock"}
    proposal = db.get_proposal("test-proposals-id-0", "member-1")
    assert proposal is not None and proposal["deck_id"] == "test-proposals-deck_id-0"
    assert [p["id"] for p in db.list_proposals("member-1", states=["pending"])] == ["test-proposals-id-0"]
