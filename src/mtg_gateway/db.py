from __future__ import annotations

import asyncio
import datetime as _dt
import hashlib
import json
import logging
import sqlite3
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import upgrade_backup
from .cimd import site_of
from .modes import UNJUDGED

_links_ahead: ContextVar[dict[str, dict[str, list[dict[str, Any]]]] | None] = ContextVar(
    "links_ahead", default=None
)
_names_ahead: ContextVar[dict[str, str | None] | None] = ContextVar("names_ahead", default=None)

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    sub TEXT PRIMARY KEY,
    email TEXT,
    name TEXT,
    preferred_username TEXT,
    groups_json TEXT NOT NULL DEFAULT '[]',
    first_login_at INTEGER NOT NULL,
    last_login_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id TEXT PRIMARY KEY,
    info_json TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS cimd_clients (
    client_id TEXT PRIMARY KEY,
    info_json TEXT NOT NULL,
    fetched_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS login_sessions (
    id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    params_json TEXT NOT NULL,
    oidc_nonce TEXT NOT NULL,
    oidc_code_verifier TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    binding_hash TEXT
);
CREATE TABLE IF NOT EXISTS auth_codes (
    code_hash TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    data_json TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    used_family TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    client_id TEXT NOT NULL,
    sub TEXT NOT NULL,
    scopes_json TEXT NOT NULL,
    resource TEXT,
    family TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    auth_time INTEGER
);
CREATE INDEX IF NOT EXISTS tokens_family ON tokens(family);
CREATE INDEX IF NOT EXISTS tokens_sub ON tokens(sub);
CREATE TABLE IF NOT EXISTS browser_sessions (
    id_hash TEXT PRIMARY KEY,
    sub TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS archidekt_links (
    sub TEXT PRIMARY KEY,
    archidekt_username TEXT NOT NULL,
    archidekt_user_id TEXT,
    secret_enc TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at INTEGER NOT NULL,
    refreshed_at INTEGER NOT NULL,
    last_used_at INTEGER
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'edit',
    deck_id TEXT NOT NULL,
    deck_name TEXT,
    baseline_fingerprint TEXT NOT NULL,
    changes_json TEXT NOT NULL,
    diff_text TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending',
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    applied_at INTEGER,
    snapshot_id TEXT,
    result_json TEXT,
    created_by_client TEXT
);
CREATE INDEX IF NOT EXISTS proposals_owner ON proposals(owner_sub);
CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    deck_id TEXT NOT NULL,
    proposal_id TEXT,
    taken_at INTEGER NOT NULL,
    fingerprint TEXT NOT NULL,
    deck_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS snapshots_owner ON snapshots(owner_sub);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at INTEGER NOT NULL,
    sub TEXT,
    client_id TEXT,
    event TEXT NOT NULL,
    detail_json TEXT
);
"""


UNUSED_CLIENT_TTL = 7 * 86400
BROWSER_SESSION_MAX_AGE = 30 * 86400
SESSION_END_REASONS = ("unused", "longest", "idp", "removed", "elsewhere", "admin", "disabled")
SESSION_END_NOTICE = 30 * 86400
SESSION_HOLDER = "s:"
LOGIN_GRANT_TTL = 86400


SESSION_END_AUDITS = 1000


def session_end_detail(reason: str, lived: int) -> dict[str, Any]:
    return {"reason": reason, "lived_hours": round(lived / 3600, 1)}


def _expiry_reason(created: int, expires: int, longest: int) -> str:
    return "longest" if expires >= created + longest - 60 else "unused"


AUDIT_RETENTION_SECONDS = 365 * 86400
MAX_LOGIN_SESSIONS = 5000
MAX_LOGIN_SESSIONS_PER_CLIENT = 500
MAX_LOGIN_SESSIONS_PER_BROWSER = 10
MAX_UNUSED_CLIENTS = 2000
MAX_CIMD_CLIENTS = 1000
MAX_CIMD_CLIENTS_PER_SITE = 50
KNOWN_CIMD_CLIENT_RETENTION_SECONDS = 180 * 86400
ANONYMOUS_AUDIT_EVENTS = ("client_registered", "cimd_rejected", "cimd_accepted")
MAX_ANONYMOUS_AUDIT_ROWS = 5000
ANONYMOUS_AUDIT_TRIM_EVERY = 100
MAX_ANONYMOUS_AUDIT_DETAIL = 1024
CLOSED_PROPOSAL_RETENTION_SECONDS = 30 * 86400
APPLIED_PROPOSAL_RETENTION_SECONDS = 365 * 86400
SNAPSHOTS_KEEP_PER_DECK = 25
PAGE_SESSION_SECONDS = 600
PAGE_SESSION_KINDS = ("edit", "details", "categories")
_PAGE_SNAPSHOT_SQL = (
    "EXISTS (SELECT 1 FROM proposals p WHERE p.id = s.proposal_id AND p.owner_sub = s.owner_sub "
    "AND p.created_by_client = '__browser__' AND p.kind IN ('edit', 'details', 'categories'))"
)
_FOLDED_SQL = (
    "(q.created_by_client = '__browser__' AND q.kind IN ('edit', 'details', 'categories') "
    "AND q.snapshot_id IS NOT NULL AND EXISTS ("
    "SELECT 1 FROM proposals q2 WHERE q2.owner_sub = q.owner_sub AND q2.snapshot_id = q.snapshot_id "
    "AND q2.state = 'applied' AND q2.created_by_client = '__browser__' "
    "AND q2.kind IN ('edit', 'details', 'categories') "
    "AND (q2.created_at > q.created_at OR (q2.created_at = q.created_at AND q2.rowid > q.rowid))))"
)
PURGE_BATCH = 500
METRICS_RETENTION_SECONDS = 400 * 86400
DECK_COVER_RETENTION_SECONDS = 180 * 86400
PRICE_RETENTION_DAYS = 365
BUSY_TIMEOUT_MS = 5000
lock_failures: ContextVar[dict[str, bool] | None] = ContextVar("db_lock_failures", default=None)


class DatabaseBusy(sqlite3.OperationalError):
    def __init__(self) -> None:
        super().__init__("database is locked (the request went ahead without waiting)")


def _worker_thread() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return threading.current_thread() is not threading.main_thread()
    return False


class ReadThrough:
    def __init__(self, db: Database, deadline: float) -> None:
        self.db = db
        self.deadline = deadline
        self.active = True
        self.busy = False
        self.committed = False
        self.said_busy = False


read_through: ContextVar[ReadThrough | None] = ContextVar("db_read_through", default=None)
_optional: ContextVar[bool] = ContextVar("db_optional_write", default=False)


@contextmanager
def optional_writes() -> Iterator[None]:
    token = _optional.set(True)
    try:
        yield
    finally:
        _optional.reset(token)


def _note_locked(exc: BaseException) -> None:
    if isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc) and not _optional.get():
        seen = lock_failures.get()
        if seen is not None:
            seen["locked"] = True


_STARTED_SQL = (
    "CASE WHEN json_type(result_json, '$.apply_progress') IS NULL THEN 1 "
    "ELSE COALESCE(json_extract(result_json, '$.apply_progress.writes_started'), 0) END"
)
INTERRUPTED_SQL = (
    "json_patch(COALESCE(json_extract(result_json, '$.apply_progress'), '{}'), json_object("
    "'error', 'interrupted', "
    f"'writes_started', json(CASE WHEN {_STARTED_SQL} THEN 'true' ELSE 'false' END), "
    f"'detail', :why || CASE WHEN {_STARTED_SQL} "
    "THEN ', while the change was being sent to Archidekt, so part or all of it may be there. Read "
    "the deck before doing anything else with it' "
    "ELSE ', before anything was sent to Archidekt, so nothing was changed there' END, "
    "'snapshot_id', snapshot_id, "
    "'deck_id', CASE WHEN kind = 'create_deck' THEN deck_id END))"
)
MAX_PREFS_PER_ACCOUNT = 300
MAX_PREF_BYTES = 4096
DISMISSED_DAYS = 30
ARCHIDEKT_TOMBSTONES = 500
MAX_PREF_NAME = 120
MAX_CARD_MODEL_BYTES = 4096
_CARD_MODEL_BATCH = 500


class CardModelRefused(Exception):
    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


MAX_PROPOSAL_VERSIONS = 50


HOLDING_STATES = ("rejected", "withdrawn", "failed", "expired")

_SEEN_STATE = "(CASE WHEN o.state = 'pending' AND o.expires_at < :now THEN 'expired' ELSE o.state END)"
_HOLDING_SQL = "(" + ", ".join(f"'{s}'" for s in HOLDING_STATES) + ")"


def _blocking_dependency(c: sqlite3.Connection, proposal_id: str) -> dict[str, Any] | None:
    row = c.execute(
        f"SELECT o.id, o.board_no, {_SEEN_STATE} AS state FROM proposal_links l "
        f"JOIN proposals o ON o.id = l.other_id WHERE l.proposal_id = :pid AND l.kind = 'depends_on' "
        f"AND {_SEEN_STATE} IN {_HOLDING_SQL} ORDER BY l.created_at, l.rowid LIMIT 1",
        {"pid": proposal_id, "now": int(time.time())},
    ).fetchone()
    return dict(row) if row else None


def hold_reason(dep: dict[str, Any]) -> str:
    return f"depends:{dep['id']}:{dep['state']}"


GONE_REASON_SQL = "'replaces:' || o.id || ':applied'"


def replaced_hold_reason(proposal_id: str) -> str:
    return f"replaces:{proposal_id}:applied"


class ProposalVersionsFull(Exception): ...


ASSISTANT_ROWS_KEPT = 86400
_ASSISTANT_ROWS_AT = (
    "COALESCE(CASE WHEN json_valid(result_json) THEN json_extract(result_json, '$.assistant_rows.at') END, 0)"
)
CLOSED_PROPOSAL_STATES = ("expired", "rejected", "failed", "withdrawn", "replaced")
PROPOSAL_STATUSES = ("updated", "needs_look", "held")
PROPOSAL_LINK_KINDS = ("depends_on", "replaces")


def _url_site(url: str) -> str:
    return site_of(urlparse(url).hostname or "")


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def _add_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def _step_1(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _add_column(conn, "snapshots", "backup_deck_id", "TEXT")
    _add_column(conn, "snapshots", "backup_url", "TEXT")


def _step_2(conn: sqlite3.Connection) -> None:
    _add_column(conn, "users", "disabled_at", "INTEGER")
    _add_column(conn, "users", "last_seen_at", "INTEGER")
    conn.execute("UPDATE users SET last_seen_at = last_login_at WHERE last_seen_at IS NULL")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS metrics (
            day TEXT NOT NULL,
            sub TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            n INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day, sub, kind, name)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS audit_log_sub ON audit_log(sub, id)")


def _step_3(conn: sqlite3.Connection) -> None:
    _add_column(conn, "login_sessions", "binding_hash", "TEXT")
    _add_column(conn, "tokens", "auth_time", "INTEGER")
    _add_column(conn, "auth_codes", "used_family", "TEXT")
    _add_column(conn, "proposals", "created_by_client", "TEXT")


def _step_4(conn: sqlite3.Connection) -> None:
    _add_column(conn, "proposals", "rows_json", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS proposals_owner_state ON proposals(owner_sub, state, created_at)"
    )


def _step_5(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS deck_covers (
            deck_id TEXT PRIMARY KEY,
            scryfall_uid TEXT NOT NULL,
            card_name TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL
        )"""
    )


def _step_6(conn: sqlite3.Connection) -> None:
    for sql in (
        "CREATE INDEX IF NOT EXISTS audit_log_event ON audit_log(event, id)",
        "CREATE INDEX IF NOT EXISTS audit_log_at ON audit_log(at)",
        "CREATE INDEX IF NOT EXISTS browser_sessions_sub ON browser_sessions(sub)",
        "CREATE INDEX IF NOT EXISTS browser_sessions_expires ON browser_sessions(expires_at)",
        "CREATE INDEX IF NOT EXISTS tokens_expires ON tokens(expires_at)",
        "CREATE INDEX IF NOT EXISTS snapshots_owner_taken ON snapshots(owner_sub, taken_at)",
        "CREATE INDEX IF NOT EXISTS snapshots_owner_deck ON snapshots(owner_sub, deck_id, taken_at)",
    ):
        conn.execute(sql)


def _step_7(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS idp_grants (
            sub TEXT PRIMARY KEY,
            refresh_enc TEXT NOT NULL DEFAULT '',
            access_enc TEXT NOT NULL DEFAULT '',
            access_expires_at INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL
        )"""
    )
    _add_column(conn, "users", "idp_issuer", "TEXT")


def _step_8(conn: sqlite3.Connection) -> None:
    _add_column(conn, "login_sessions", "source_hash", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS login_sessions_client ON login_sessions(client_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS login_sessions_binding ON login_sessions(binding_hash)")


def _step_9(conn: sqlite3.Connection) -> None:
    _add_column(conn, "deck_covers", "owner_sub", "TEXT")
    conn.execute("CREATE INDEX IF NOT EXISTS deck_covers_owner ON deck_covers(owner_sub)")


def _step_10(conn: sqlite3.Connection) -> None:
    _add_column(conn, "cimd_clients", "signed_in_at", "INTEGER")
    conn.execute(
        "UPDATE cimd_clients SET signed_in_at = "
        "(SELECT MAX(t.created_at) FROM tokens t WHERE t.client_id = cimd_clients.client_id) "
        "WHERE signed_in_at IS NULL"
    )


def _step_11(conn: sqlite3.Connection) -> None:
    _add_column(conn, "users", "approval_mode", "TEXT")


def _step_12(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS watch_cards (
            id TEXT PRIMARY KEY,
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            set_code TEXT NOT NULL DEFAULT '',
            collector_number TEXT NOT NULL DEFAULT '',
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            scryfall_id TEXT,
            alert_pct REAL,
            alert_above REAL,
            alert_below REAL,
            created_at INTEGER NOT NULL,
            UNIQUE (sub, name, set_code, collector_number, finish)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS watch_cards_sub ON watch_cards(sub)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS watch_decks (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            deck_name TEXT NOT NULL DEFAULT '',
            cards_json TEXT NOT NULL DEFAULT '[]',
            refreshed_at INTEGER,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (sub, deck_id)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS price_points (
            scryfall_id TEXT NOT NULL,
            day TEXT NOT NULL,
            usd REAL,
            usd_foil REAL,
            usd_etched REAL,
            eur REAL,
            eur_foil REAL,
            PRIMARY KEY (scryfall_id, day)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS price_points_day ON price_points(day)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS deck_values (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            day TEXT NOT NULL,
            usd REAL,
            eur REAL,
            cards INTEGER NOT NULL DEFAULT 0,
            priced INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (sub, deck_id, day)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS notify_prefs (
            sub TEXT PRIMARY KEY,
            ntfy_on INTEGER NOT NULL DEFAULT 0,
            ntfy_topic TEXT UNIQUE,
            on_proposals INTEGER NOT NULL DEFAULT 1,
            on_reports INTEGER NOT NULL DEFAULT 1,
            on_prices INTEGER NOT NULL DEFAULT 1,
            summary_every TEXT NOT NULL DEFAULT 'off',
            summary_sent_day TEXT,
            updated_at INTEGER NOT NULL
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS job_runs (
            name TEXT PRIMARY KEY,
            day TEXT NOT NULL,
            at INTEGER NOT NULL,
            detail_json TEXT
        )"""
    )


def snapshot_summary(deck: Any) -> tuple[str, int | None, str | None]:
    if not isinstance(deck, dict):
        return "", None, None
    name = deck.get("name")
    cards = deck.get("cards")
    count: int | None = None
    if isinstance(cards, list):
        count = 0
        for c in cards:
            if isinstance(c, dict):
                try:
                    count += int(c.get("quantity", 0) or 0)
                except (TypeError, ValueError):
                    pass
    owner = deck.get("owner")
    owner_id = owner.get("id") if isinstance(owner, dict) else None
    return (str(name) if name is not None else ""), count, (str(owner_id) if owner_id is not None else None)


_STEP_13_BATCH = 200


def _step_13(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL,
            updated_by TEXT
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS account_prefs (
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            value_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (sub, name)
        )"""
    )
    for column, decl in (
        ("version", "INTEGER NOT NULL DEFAULT 1"),
        ("amended_at", "INTEGER"),
        ("amended_by_client", "TEXT"),
        ("version_note", "TEXT"),
        ("status", "TEXT"),
        ("status_reason", "TEXT"),
        ("status_at", "INTEGER"),
        ("board_no", "INTEGER"),
        ("archidekt_user_id", "TEXT"),
    ):
        _add_column(conn, "proposals", column, decl)
    conn.execute("CREATE INDEX IF NOT EXISTS proposals_state_expires ON proposals(state, expires_at)")
    conn.execute(
        """UPDATE proposals SET board_no = (
             SELECT n FROM (
               SELECT id, ROW_NUMBER() OVER (
                 PARTITION BY owner_sub, deck_id ORDER BY created_at, rowid) AS n
               FROM proposals WHERE state IN ('pending', 'applying')) AS numbered
             WHERE numbered.id = proposals.id)
           WHERE state IN ('pending', 'applying')"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS proposal_versions (
            proposal_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            changes_json TEXT NOT NULL,
            rows_json TEXT,
            diff_text TEXT NOT NULL,
            made_by_client TEXT,
            made_at INTEGER NOT NULL,
            what_changed TEXT,
            PRIMARY KEY (proposal_id, version)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS proposal_links (
            proposal_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK (kind IN ('depends_on', 'replaces')),
            other_id TEXT NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (proposal_id, kind, other_id)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS proposal_links_other ON proposal_links(other_id, kind)")
    for column, decl in (
        ("deck_name", "TEXT"),
        ("card_count", "INTEGER"),
        ("deck_owner_id", "TEXT"),
        ("archidekt_user_id", "TEXT"),
    ):
        _add_column(conn, "snapshots", column, decl)
    last = -1
    while True:
        rows = conn.execute(
            "SELECT rowid, deck_json FROM snapshots WHERE rowid > ? ORDER BY rowid LIMIT ?",
            (last, _STEP_13_BATCH),
        ).fetchall()
        if not rows:
            break
        last = rows[-1][0]
        for rowid, deck_json in rows:
            try:
                deck = json.loads(deck_json)
            except (TypeError, ValueError):
                deck = None
            name, count, owner_id = snapshot_summary(deck)
            conn.execute(
                "UPDATE snapshots SET deck_name = ?, card_count = ?, deck_owner_id = ? WHERE rowid = ?",
                (name, count, owner_id, rowid),
            )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS backup_deletes (
            snapshot_id TEXT PRIMARY KEY,
            sub TEXT NOT NULL,
            archidekt_user_id TEXT,
            backup_deck_id TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            proposal_id TEXT,
            due_at INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            queued_at INTEGER NOT NULL,
            expect_json TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS backup_deletes_due ON backup_deletes(due_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS backup_deletes_sub ON backup_deletes(sub)")
    moved = conn.execute(
        "SELECT name, at, detail_json FROM job_runs WHERE name LIKE ? ESCAPE '\\'",
        (_like_prefix(BACKUP_DELETE_JOB),),
    ).fetchall()
    for name, at, detail_json in moved:
        try:
            d = json.loads(detail_json or "{}")
        except ValueError:
            d = {}
        if not isinstance(d, dict):
            d = {}
        snapshot_id = str(d.get("snapshot_id") or name[len(BACKUP_DELETE_JOB) :])
        sub = d.get("sub")
        backup_deck_id = d.get("backup_deck_id")
        if not sub or backup_deck_id is None:
            continue
        account = conn.execute(
            "SELECT archidekt_user_id FROM archidekt_links WHERE sub = ?", (str(sub),)
        ).fetchone()
        try:
            attempts = int(d.get("attempts") or 0)
        except (TypeError, ValueError):
            attempts = 0
        try:
            queued_at = int(d.get("queued_at") or at)
        except (TypeError, ValueError):
            queued_at = int(at)
        conn.execute(
            """INSERT OR IGNORE INTO backup_deletes (snapshot_id, sub, archidekt_user_id, backup_deck_id,
               deck_id, proposal_id, due_at, attempts, queued_at, expect_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                snapshot_id,
                str(sub),
                account[0] if account else None,
                str(backup_deck_id),
                str(d.get("deck_id") or ""),
                str(d["proposal_id"]) if d.get("proposal_id") is not None else None,
                int(at),
                attempts,
                queued_at,
                json.dumps(d["expect"]) if isinstance(d.get("expect"), dict) else None,
            ),
        )
    conn.execute("DELETE FROM job_runs WHERE name LIKE ? ESCAPE '\\'", (_like_prefix(BACKUP_DELETE_JOB),))


def _step_14(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS card_models (
            card_key TEXT NOT NULL,
            name TEXT NOT NULL,
            model_json TEXT NOT NULL CHECK (length(CAST(model_json AS BLOB)) <= 4096),
            sim_version TEXT,
            oracle_hash TEXT,
            added_by TEXT NOT NULL,
            added_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (card_key, added_by)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_card_models_added_by ON card_models(added_by)")


def _card_models_need_repair(conn: sqlite3.Connection) -> bool:
    cols = {r[1]: r[5] for r in conn.execute("PRAGMA table_info(card_models)")}
    return bool(cols) and not ("sim_version" in cols and cols.get("card_key") and cols.get("added_by"))


def _repair_card_models(conn: sqlite3.Connection) -> bool:
    if not _card_models_need_repair(conn):
        return False
    conn.execute("ALTER TABLE card_models RENAME TO card_models_old")
    conn.execute("DROP INDEX IF EXISTS idx_card_models_added_by")
    _step_14(conn)
    conn.execute(
        """INSERT INTO card_models (card_key, name, model_json, sim_version, oracle_hash, added_by,
               added_at, updated_at)
           SELECT card_key, name, model_json, NULL, oracle_hash, added_by, added_at, updated_at
           FROM card_models_old"""
    )
    conn.execute("DROP TABLE card_models_old")
    return True


def _step_15(conn: sqlite3.Connection) -> None:
    _add_column(conn, "proposals", "risk", "TEXT")


def _step_16(conn: sqlite3.Connection) -> None:
    _add_column(conn, "proposals", "card_seqs", "TEXT")


def _step_17(conn: sqlite3.Connection) -> None:
    if "holder" not in _columns(conn, "idp_grants"):
        conn.execute("ALTER TABLE idp_grants RENAME TO idp_grants_old")
        conn.execute(
            """CREATE TABLE idp_grants (
                holder TEXT PRIMARY KEY,
                sub TEXT NOT NULL,
                refresh_enc TEXT NOT NULL DEFAULT '',
                access_enc TEXT NOT NULL DEFAULT '',
                access_expires_at INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL,
                checked_at INTEGER
            )"""
        )
        conn.execute(
            """INSERT INTO idp_grants (holder, sub, refresh_enc, access_enc, access_expires_at, updated_at)
               SELECT 'ai:' || sub, sub, refresh_enc, access_enc, access_expires_at, updated_at
               FROM idp_grants_old"""
        )
        conn.execute("DROP TABLE idp_grants_old")
    conn.execute("CREATE INDEX IF NOT EXISTS idp_grants_sub ON idp_grants(sub)")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS session_ends (
            id_hash TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            ended_at INTEGER NOT NULL
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS session_ends_at ON session_ends(ended_at)")


def _step_18(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS binder_records (
            sub TEXT NOT NULL,
            rid INTEGER NOT NULL,
            scryfall_id TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            quantity INTEGER NOT NULL DEFAULT 0,
            row_json TEXT NOT NULL DEFAULT '{}',
            PRIMARY KEY (sub, rid)
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS binder_reads (
            sub TEXT PRIMARY KEY,
            seen_at INTEGER,
            read_at INTEGER,
            records INTEGER NOT NULL DEFAULT 0,
            complete INTEGER NOT NULL DEFAULT 0
        )"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS owned_decks (
            sub TEXT NOT NULL,
            deck_id TEXT NOT NULL,
            deck_name TEXT NOT NULL DEFAULT '',
            cards_json TEXT NOT NULL DEFAULT '[]',
            read_at INTEGER NOT NULL,
            PRIMARY KEY (sub, deck_id)
        )"""
    )
    for column in ("oracle_id", "cheapest_id", "cheapest_set", "cheapest_cn"):
        _add_column(conn, "watch_cards", column, "TEXT")


def _step_19(conn: sqlite3.Connection) -> None:
    _add_column(conn, "proposals", "deck_after_json", "TEXT")


def _step_20(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS assistant_modes (
            sub TEXT NOT NULL,
            assistant TEXT NOT NULL,
            mode TEXT,
            set_at INTEGER,
            first_seen_at INTEGER NOT NULL,
            opened_at INTEGER,
            PRIMARY KEY (sub, assistant)
        )"""
    )


def _step_21(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS watch_lists (
            sub TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (sub, name)
        )"""
    )
    _add_column(conn, "watch_cards", "list_name", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "watch_cards", "added_price", "REAL")
    _add_column(conn, "watch_cards", "added_currency", "TEXT")
    _add_column(conn, "watch_cards", "alert_drop_pct", "REAL")
    _add_column(conn, "watch_cards", "alert_rise_pct", "REAL")


def _step_22(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS gateway_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sub TEXT NOT NULL,
            event TEXT NOT NULL,
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            path TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            seen_at INTEGER
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS gateway_alerts_sub ON gateway_alerts (sub, id)")


def _step_23(conn: sqlite3.Connection) -> None:
    _add_column(conn, "watch_cards", "uses_defaults", "INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS list_cards (
            sub TEXT NOT NULL,
            scryfall_id TEXT NOT NULL,
            finish TEXT NOT NULL DEFAULT 'nonfoil',
            name TEXT NOT NULL DEFAULT '',
            list_name TEXT NOT NULL,
            added_at INTEGER NOT NULL,
            PRIMARY KEY (sub, scryfall_id, finish)
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS list_cards_list ON list_cards (sub, list_name)")
    cols = ("alert_pct", "alert_above", "alert_below", "alert_drop_pct", "alert_rise_pct")
    keys = ("pct", "above", "below", "drop", "rise")
    saved: dict[str, dict[str, Any]] = {}
    for sub, value in conn.execute("SELECT sub, value_json FROM account_prefs WHERE name = 'watch.alerts'"):
        try:
            v = json.loads(value)
        except ValueError:
            continue
        if isinstance(v, dict):
            saved[sub] = v
    rows = conn.execute(f"SELECT id, sub, {', '.join(cols)} FROM watch_cards").fetchall()
    for r in rows:
        wid, sub, have = r[0], r[1], tuple(r[2:])
        if sub in saved:
            want = tuple(saved[sub].get(k) for k in keys)
            if have == tuple(None if x is None else float(x) for x in want):
                conn.execute("UPDATE watch_cards SET uses_defaults = 1 WHERE id = ?", (wid,))
        elif have == (None, None, None, 10.0, None):
            conn.execute(
                "UPDATE watch_cards SET uses_defaults = 1, alert_rise_pct = 20.0 WHERE id = ?", (wid,)
            )


_EVENT_KINDS = {"prices": "price", "reports": "report", "summary": "summary"}


def _step_24(conn: sqlite3.Connection) -> None:
    _add_column(conn, "gateway_alerts", "kind", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "gateway_alerts", "subject", "TEXT NOT NULL DEFAULT ''")
    _add_column(conn, "gateway_alerts", "read_at", "INTEGER")
    _add_column(conn, "gateway_alerts", "dismissed_at", "INTEGER")
    _add_column(conn, "gateway_alerts", "ukey", "TEXT")
    for event, kind in _EVENT_KINDS.items():
        conn.execute("UPDATE gateway_alerts SET kind = ? WHERE event = ? AND kind = ''", (kind, event))
    conn.execute("UPDATE gateway_alerts SET kind = event WHERE kind = ''")
    conn.execute("UPDATE gateway_alerts SET read_at = seen_at WHERE read_at IS NULL AND seen_at IS NOT NULL")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS gateway_alerts_ukey ON gateway_alerts (sub, ukey) "
        "WHERE ukey IS NOT NULL"
    )


RISK_REASON_KEY = "_risk_reason"

MIGRATIONS = [
    _step_1,
    _step_2,
    _step_3,
    _step_4,
    _step_5,
    _step_6,
    _step_7,
    _step_8,
    _step_9,
    _step_10,
    _step_11,
    _step_12,
    _step_13,
    _step_14,
    _step_15,
    _step_16,
    _step_17,
    _step_18,
    _step_19,
    _step_20,
    _step_21,
    _step_22,
    _step_23,
    _step_24,
]
SCHEMA_VERSION = len(MIGRATIONS)


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _like(search: str) -> str:
    text = str(search).strip()[:200]
    text = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{text}%"


def _marks(values: tuple[Any, ...] | list[Any]) -> str:
    return ",".join("?" * len(values))


def _like_prefix(prefix: str) -> str:
    return prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


BACKUP_MADE_JOB = "backup_made:"
DECK_CHANGE_KINDS = ("edit", "restore", "details", "categories", "create_deck", "lists")
SNAPSHOT_HELD_RESTORE = (
    "A restore that is waiting puts the deck back to this snapshot, so it can't be deleted. Reject "
    "or apply that restore first."
)
SNAPSHOT_HELD_BACKUP = (
    "The gateway still needs this snapshot to tidy up its backup copy on Archidekt, so it can't be "
    "deleted yet."
)
BACKUP_FOLDER_JOB = "backup_folder:"
BACKUP_DELETE_JOB = "backup_delete:"


MEMBER_TABLES = (
    ("proposals", "owner_sub"),
    ("snapshots", "owner_sub"),
    ("reports", "owner_sub"),
    ("scan_sessions", "owner_sub"),
    ("scan_misses", "owner_sub"),
    ("archidekt_links", "sub"),
    ("tokens", "sub"),
    ("browser_sessions", "sub"),
    ("idp_grants", "sub"),
    ("metrics", "sub"),
    ("watch_cards", "sub"),
    ("watch_lists", "sub"),
    ("list_cards", "sub"),
    ("watch_decks", "sub"),
    ("deck_values", "sub"),
    ("binder_records", "sub"),
    ("binder_reads", "sub"),
    ("binder_jobs", "sub"),
    ("owned_decks", "sub"),
    ("notify_prefs", "sub"),
    ("account_prefs", "sub"),
    ("assistant_modes", "sub"),
    ("gateway_alerts", "sub"),
    ("card_models", "added_by"),
    ("backup_deletes", "sub"),
    ("users", "sub"),
)


def _is_member(c: sqlite3.Connection, sub: str | None) -> bool:
    return c.execute("SELECT 1 FROM users WHERE sub = ?", (sub,)).fetchone() is not None


def delete_member_rows(c: sqlite3.Connection, sub: str) -> dict[str, int]:
    out: dict[str, int] = {}
    present = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    deck_ids = (
        {r[0] for r in c.execute("SELECT DISTINCT deck_id FROM snapshots WHERE owner_sub = ?", (sub,))}
        if "snapshots" in present
        else set()
    )
    covers = c.execute("DELETE FROM deck_covers WHERE owner_sub = ?", (sub,)).rowcount
    for deck_id in deck_ids:
        covers += c.execute(
            "DELETE FROM deck_covers WHERE deck_id = ? AND owner_sub IS NULL", (deck_id,)
        ).rowcount
    out["deck_covers"] = covers
    out["backup_records"] = (
        c.execute(
            """DELETE FROM job_runs WHERE substr(name, 1, ?) = ?
            AND (CASE WHEN json_valid(detail_json) THEN json_extract(detail_json, '$.sub') END = ?
                 OR substr(name, ? + 1) IN (
                     SELECT backup_deck_id FROM snapshots
                     WHERE owner_sub = ? AND backup_deck_id IS NOT NULL))""",
            (len(BACKUP_MADE_JOB), BACKUP_MADE_JOB, sub, len(BACKUP_MADE_JOB), sub),
        ).rowcount
        if "snapshots" in present
        else 0
    )
    if "job_runs" in present:
        out["backup_folders"] = c.execute(
            "DELETE FROM job_runs WHERE substr(name, 1, ?) = ?",
            (len(BACKUP_FOLDER_JOB) + len(sub) + 1, f"{BACKUP_FOLDER_JOB}{sub}:"),
        ).rowcount
    for table, column in MEMBER_TABLES:
        if table in present:
            out[table] = c.execute(f"DELETE FROM {table} WHERE {column} = ?", (sub,)).rowcount
    c.execute(
        "INSERT INTO audit_log (at, sub, client_id, event, detail_json) VALUES (?, ?, NULL, ?, ?)",
        (int(time.time()), sub, "member_data_deleted", json.dumps(out)),
    )
    return out


NEWEST_ID = 2**62


class Database:
    def __init__(self, path: Path | str, *, upgrade_dir: Path | None = None):
        self.path = Path(path)
        self.upgrade_dir = upgrade_dir
        self.upgrade_keep_days: int | None = None
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._atomic_thread: int | None = None
        self._anonymous_audit_inserts = 0
        self.on_new_assistant: Callable[[str, str, str], None] | None = None
        self.price_days = PRICE_RETENTION_DAYS
        self.snapshots_per_deck: int | None = None
        self.snapshots_source: Callable[[], int] | None = None
        self.session_max_age_source: Callable[[], int] | None = None
        self.risk_source: Callable[[dict[str, Any]], str | tuple[str, str]] | None = None
        self._watchlist_writes: dict[str, int] = {}
        self._price_writes = 0
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if str(self.path) != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            self._conn.execute("PRAGMA secure_delete=ON")
            try:
                self._migrate()
                upgrade_backup.went_forward(self._conn)
                self._count_watchlist_writes()
            except Exception:
                self._conn.close()
                raise

    @property
    def upgrade_folder(self) -> Path | None:
        if str(self.path) == ":memory:":
            return None
        return self.upgrade_dir if self.upgrade_dir is not None else self.path.parent / upgrade_backup.FOLDER

    def scrub_upgrade_copies(self, sub: str, what: str) -> int:
        folder = self.upgrade_folder
        if folder is None:
            return 0
        return upgrade_backup.scrub_member(folder, sub, what, delete_member_rows, len(MIGRATIONS))

    def reconcile_upgrade_copies(self) -> int:
        folder = self.upgrade_folder
        if folder is None:
            return 0
        with self._lock:
            return upgrade_backup.reconcile(folder, self._conn, delete_member_rows, len(MIGRATIONS))

    def age_out_upgrade_copies(self) -> int:
        folder = self.upgrade_folder
        if folder is None or self.upgrade_keep_days is None:
            return 0
        return upgrade_backup.age_out(folder, self.upgrade_keep_days)

    def _migrate(self) -> None:
        version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        on_disk = str(self.path) != ":memory:"
        folder = (
            self.upgrade_dir if self.upgrade_dir is not None else self.path.parent / upgrade_backup.FOLDER
        )
        if version > len(MIGRATIONS):
            if not on_disk or not upgrade_backup.go_back(
                self._conn, self.path, folder, version, len(MIGRATIONS), delete_member_rows
            ):
                raise upgrade_backup.DatabaseUpgradeError(
                    f"database schema version {version} is newer than this gateway supports "
                    f"({len(MIGRATIONS)}), and {folder} has no copy of the database from before it was "
                    "upgraded. Run the newer version again, or put a copy back by hand "
                    "(docs/UPGRADING.md, “Going back to an older version”)."
                )
            self._conn.execute("PRAGMA journal_mode=WAL")
            version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if version < len(MIGRATIONS) and on_disk and upgrade_backup.has_data(self._conn):
            upgrade_backup.went_forward(self._conn)
            upgrade_backup.save_before_upgrade(self._conn, self.path, folder, version, len(MIGRATIONS))
        if version < 1:
            MIGRATIONS[0](self._conn)
            self._conn.execute("PRAGMA user_version = 1")
            version = 1
        if version < len(MIGRATIONS):
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
                for number, step in enumerate(MIGRATIONS[version:], start=version + 1):
                    step(self._conn)
                    self._conn.execute(f"PRAGMA user_version = {number}")
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")
        if not _card_models_need_repair(self._conn):
            return
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            _repair_card_models(self._conn)
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    @property
    def schema_version(self) -> int:
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def atomic(self) -> Iterator[sqlite3.Connection]:
        with self.tx() as c:
            outer = self._atomic_thread
            self._atomic_thread = threading.get_ident()
            try:
                yield c
            finally:
                self._atomic_thread = outer

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        if self._atomic_thread == threading.get_ident():
            with self._lock:
                self._conn.execute("SAVEPOINT tx")
                try:
                    yield self._conn
                except Exception:
                    self._conn.execute("ROLLBACK TO tx")
                    self._conn.execute("RELEASE tx")
                    raise
                else:
                    self._conn.execute("RELEASE tx")
            return
        if _worker_thread():
            self._begin_off_loop()
        else:
            self._lock.acquire()
            through = read_through.get()
            try:
                if through is not None and through.active:
                    self._begin_without_waiting(through)
                else:
                    self._conn.execute("BEGIN IMMEDIATE")
            except BaseException as exc:
                self._lock.release()
                _note_locked(exc)
                raise
        try:
            yield self._conn
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        else:
            self._conn.execute("COMMIT")
            through = read_through.get()
            if through is not None and through.active:
                through.committed = True
        finally:
            self._lock.release()

    def _begin_without_waiting(self, through: ReadThrough) -> None:
        if str(self.path) == ":memory:":
            self._conn.execute("BEGIN IMMEDIATE")
            return
        self._conn.execute("PRAGMA busy_timeout=0")
        try:
            self._conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            if not _optional.get():
                through.busy = True
            raise DatabaseBusy() from exc
        finally:
            self._conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")

    def _begin_off_loop(self) -> None:
        deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000
        while True:
            self._lock.acquire()
            try:
                if self._conn.in_transaction:
                    self._conn.execute("BEGIN IMMEDIATE")
                self._conn.execute("PRAGMA busy_timeout=0")
                try:
                    self._conn.execute("BEGIN IMMEDIATE")
                    return
                except sqlite3.OperationalError as exc:
                    left = deadline - time.monotonic()
                    if "locked" not in str(exc) or left <= 0:
                        raise
                finally:
                    self._conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            except BaseException:
                self._lock.release()
                raise
            self._lock.release()
            self.wait_write_free(left)

    def write_free(self) -> bool:
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if self._conn.in_transaction or str(self.path) == ":memory:":
                return True
            self._conn.execute("PRAGMA busy_timeout=0")
            try:
                self._conn.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                return False
            finally:
                self._conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            self._conn.execute("ROLLBACK")
            return True
        finally:
            self._lock.release()

    def wait_write_free(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        if not self._lock.acquire(timeout=max(timeout, 0.0)):
            return False
        self._lock.release()
        if str(self.path) == ":memory:":
            return True
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        conn = sqlite3.connect(str(self.path), isolation_level=None, timeout=left)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
            return True
        except sqlite3.OperationalError:
            return False
        finally:
            conn.close()

    def _one(self, sql: str, args: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, args).fetchone()

    def upsert_user(
        self,
        sub: str,
        *,
        email: str | None,
        name: str | None,
        preferred_username: str | None,
        groups: list[str],
        issuer: str | None = None,
    ) -> None:
        now = int(time.time())
        with self.tx() as c:
            c.execute(
                """INSERT INTO users
                   (sub, email, name, preferred_username, groups_json, first_login_at, last_login_at,
                    last_seen_at, idp_issuer)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(sub) DO UPDATE SET email=excluded.email, name=excluded.name,
                     preferred_username=excluded.preferred_username, groups_json=excluded.groups_json,
                     last_login_at=excluded.last_login_at, last_seen_at=excluded.last_seen_at,
                     idp_issuer=COALESCE(users.idp_issuer, excluded.idp_issuer)""",
                (sub, email, name, preferred_username, json.dumps(groups), now, now, now, issuer),
            )

    def touch_user(self, sub: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE users SET last_seen_at = ? WHERE sub = ?", (int(time.time()), sub))

    def watch_proposals(self, callback: Callable[[str, str | None], None]) -> None:

        def changed(sub: Any, deck_id: Any) -> None:
            try:
                callback(str(sub), None if deck_id is None else str(deck_id))
            except Exception:
                logger.exception("proposal watch failed")

        watched = "state, status, expires_at, version, rows_json, changes_json, amended_by_client"
        with self._lock:
            self._conn.create_function("mtg_proposal_changed", 2, changed)
            for name, event, ref in (
                ("added", "INSERT", "NEW"),
                ("removed", "DELETE", "OLD"),
                ("changed", f"UPDATE OF {watched}", "NEW"),
            ):
                self._conn.execute(
                    f"CREATE TEMP TRIGGER IF NOT EXISTS mtg_proposal_{name} AFTER {event} ON proposals "
                    f"BEGIN SELECT mtg_proposal_changed({ref}.owner_sub, {ref}.deck_id); END"
                )
            self._conn.execute(
                "CREATE TEMP TRIGGER IF NOT EXISTS mtg_mode_changed AFTER UPDATE OF approval_mode ON users "
                "BEGIN SELECT mtg_proposal_changed(NEW.sub, NULL); END"
            )

    def _count_watchlist_writes(self) -> None:

        def member(sub: Any) -> None:
            key = str(sub)
            self._watchlist_writes[key] = self._watchlist_writes.get(key, 0) + 1

        def shared() -> None:
            self._price_writes += 1

        self._conn.create_function("mtg_watchlist_write", 1, member)
        self._conn.create_function("mtg_price_write", 0, shared)
        present = {r[0] for r in self._conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for table in ("watch_cards", "binder_records", "list_cards", "price_points"):
            if table not in present:
                continue
            for event, body in (
                ("INSERT", "SELECT mtg_watchlist_write(NEW.sub);"),
                ("DELETE", "SELECT mtg_watchlist_write(OLD.sub);"),
                (
                    "UPDATE",
                    "SELECT mtg_watchlist_write(OLD.sub); "
                    "SELECT mtg_watchlist_write(NEW.sub) WHERE NEW.sub IS NOT OLD.sub;",
                ),
            ):
                if table == "price_points":
                    body = "SELECT mtg_price_write();"
                self._conn.execute(
                    f"CREATE TEMP TRIGGER IF NOT EXISTS mtg_{table}_{event.lower()} AFTER {event} ON {table} "
                    f"BEGIN {body} END"
                )

    def watchlist_stamp(self, sub: str) -> tuple[int, int]:
        return self._watchlist_writes.get(sub, 0), self._price_writes

    def pending_proposal_decks(self) -> list[tuple[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT owner_sub, deck_id FROM proposals"
                " WHERE state = 'pending' AND expires_at >= ?",
                (int(time.time()),),
            ).fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]

    def set_approval_mode(self, sub: str, mode: str | None) -> bool:
        with self.tx() as c:
            cur = c.execute("UPDATE users SET approval_mode = ? WHERE sub = ?", (mode, sub))
            return cur.rowcount > 0

    def note_assistant(self, sub: str, assistant: str, client_id: str) -> bool:
        now = int(time.time())
        with self.tx() as c:
            if not _is_member(c, sub):
                return False
            known = c.execute(
                "SELECT 1 FROM tokens WHERE sub = ? AND client_id = ? LIMIT 1", (sub, client_id)
            ).fetchone()
            cur = c.execute(
                "INSERT OR IGNORE INTO assistant_modes (sub, assistant, mode, set_at, first_seen_at, "
                "opened_at) VALUES (?, ?, NULL, NULL, ?, ?)",
                (sub, assistant, now, now if known else None),
            )
            return cur.rowcount > 0 and not known

    def assistant_modes(self, sub: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT assistant, mode, set_at, first_seen_at, opened_at FROM assistant_modes WHERE sub = ?",
                (sub,),
            ).fetchall()
        return {r["assistant"]: dict(r) for r in rows}

    def assistant_mode(self, sub: str, assistant: str) -> str | None:
        row = self._one("SELECT mode FROM assistant_modes WHERE sub = ? AND assistant = ?", (sub, assistant))
        return row["mode"] if row else None

    def set_assistant_mode(self, sub: str, assistant: str, mode: str | None) -> None:
        now = int(time.time())
        with self.tx() as c:
            if not _is_member(c, sub):
                return
            c.execute(
                "INSERT INTO assistant_modes (sub, assistant, mode, set_at, first_seen_at, opened_at) "
                "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (sub, assistant) DO UPDATE SET "
                "mode = excluded.mode, set_at = excluded.set_at, "
                "opened_at = COALESCE(assistant_modes.opened_at, excluded.opened_at)",
                (sub, assistant, mode, now, now, now),
            )

    def mark_assistant_opened(self, sub: str, assistant: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE assistant_modes SET opened_at = ? "
                "WHERE sub = ? AND assistant = ? AND opened_at IS NULL",
                (int(time.time()), sub, assistant),
            )

    def forget_assistant(self, sub: str, assistant: str | None = None) -> int:
        with self.tx() as c:
            if assistant is None:
                cur = c.execute("DELETE FROM assistant_modes WHERE sub = ?", (sub,))
            else:
                cur = c.execute(
                    "DELETE FROM assistant_modes WHERE sub = ? AND assistant = ?", (sub, assistant)
                )
            return cur.rowcount

    def client_redirects(self, client_id: str) -> list[str]:
        info = self.get_client(client_id)
        if info is None:
            row = self._one("SELECT info_json FROM cimd_clients WHERE client_id = ?", (client_id,))
            info = json.loads(row["info_json"]) if row else None
        uris = info.get("redirect_uris") if isinstance(info, dict) else None
        return [str(u) for u in uris] if isinstance(uris, list) else []

    def set_user_disabled(self, sub: str, disabled: bool, *, by: str | None = None) -> bool:
        with self.tx() as c:
            cur = c.execute(
                "UPDATE users SET disabled_at = ? WHERE sub = ? AND (? IS NULL OR EXISTS "
                "(SELECT 1 FROM users a WHERE a.sub = ? AND a.disabled_at IS NULL))",
                (int(time.time()) if disabled else None, sub, by, by),
            )
        if disabled and cur.rowcount > 0:
            self.scrub_upgrade_copies(sub, "account")
        return cur.rowcount > 0

    def list_users(self) -> list[dict[str, Any]]:
        now = int(time.time())
        with self._lock:
            rows = self._conn.execute(
                """SELECT u.sub, u.name, u.email, u.preferred_username, u.groups_json, u.first_login_at,
                          u.last_login_at, u.last_seen_at, u.disabled_at,
                          l.archidekt_username,
                          (SELECT COUNT(*) FROM tokens t WHERE t.sub = u.sub AND t.revoked = 0
                              AND t.expires_at >= ?) AS active_tokens,
                          (SELECT COUNT(*) FROM browser_sessions b WHERE b.sub = u.sub
                              AND b.expires_at >= ?) AS browser_sessions
                   FROM users u
                   LEFT JOIN archidekt_links l ON l.sub = u.sub AND l.status = 'active'
                   ORDER BY u.last_login_at DESC, u.sub""",
                (now, now),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["groups"] = json.loads(d.pop("groups_json") or "[]")
            out.append(d)
        return out

    def user_clients(self, sub: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT client_id, MAX(created_at) AS last_issued_at, COUNT(*) AS tokens FROM tokens
                   WHERE sub = ? AND revoked = 0 AND expires_at >= ?
                   GROUP BY client_id ORDER BY last_issued_at DESC""",
                (sub, int(time.time())),
            ).fetchall()
        return [
            {
                "client_id": r["client_id"],
                "name": self.client_name(r["client_id"]),
                "last_issued_at": r["last_issued_at"],
                "tokens": r["tokens"],
            }
            for r in rows
        ]

    def member_used_client(self, sub: str, client_id: str | None) -> bool:
        if not client_id:
            return False
        return (
            self._one("SELECT 1 FROM tokens WHERE sub = ? AND client_id = ? LIMIT 1", (sub, client_id))
            is not None
        )

    def all_user_clients(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT sub, client_id, MAX(created_at) AS last_issued_at, COUNT(*) AS tokens FROM tokens
                   WHERE revoked = 0 AND expires_at >= ?
                   GROUP BY sub, client_id ORDER BY sub, last_issued_at DESC""",
                (int(time.time()),),
            ).fetchall()
        names = self.client_names({r["client_id"] for r in rows})
        out: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            out.setdefault(r["sub"], []).append(
                {
                    "client_id": r["client_id"],
                    "name": names.get(r["client_id"]),
                    "last_issued_at": r["last_issued_at"],
                    "tokens": r["tokens"],
                }
            )
        return out

    def family_known(self, family: str) -> bool:
        return self._one("SELECT 1 AS x FROM tokens WHERE family = ? LIMIT 1", (family,)) is not None

    def revoke_client_for_user(self, sub: str, client_id: str | None = None) -> int:
        with self.tx() as c:
            if client_id is None:
                cur = c.execute("UPDATE tokens SET revoked = 1 WHERE sub = ? AND revoked = 0", (sub,))
            else:
                cur = c.execute(
                    "UPDATE tokens SET revoked = 1 WHERE sub = ? AND client_id = ? AND revoked = 0",
                    (sub, client_id),
                )
            return cur.rowcount

    def revoke_all_for_user(self, sub: str, reason: str = "admin") -> dict[str, int]:
        with self.tx() as c:
            tokens = c.execute("UPDATE tokens SET revoked = 1 WHERE sub = ? AND revoked = 0", (sub,)).rowcount
            sessions = self._end_sessions(c, "sub = ?", (sub,), reason)
            c.execute("DELETE FROM idp_grants WHERE sub = ?", (sub,))
            codes = c.execute(
                "DELETE FROM auth_codes WHERE json_extract(data_json, '$.subject') = ?"
                " AND used_family IS NULL",
                (sub,),
            ).rowcount
        return {"tokens": tokens, "sessions": sessions, "codes": codes}

    def get_user(self, sub: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM users WHERE sub = ?", (sub,))
        if row is None:
            return None
        d = dict(row)
        d["groups"] = json.loads(d.pop("groups_json"))
        return d

    def save_client(self, client_id: str, info: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO oauth_clients (client_id, info_json, created_at) VALUES (?, ?, ?)",
                (client_id, json.dumps(info), int(time.time())),
            )

    def get_client(self, client_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT info_json FROM oauth_clients WHERE client_id = ?", (client_id,))
        return json.loads(row["info_json"]) if row else None

    def client_name(self, client_id: str | None) -> str | None:
        if not client_id:
            return None
        ahead = _names_ahead.get()
        if ahead is not None and client_id in ahead:
            return ahead[client_id]
        info = self.get_client(client_id)
        if info is None:
            row = self._one("SELECT info_json FROM cimd_clients WHERE client_id = ?", (client_id,))
            info = json.loads(row["info_json"]) if row else None
        name = info.get("client_name") if isinstance(info, dict) else None
        return str(name)[:200] if name else None

    def client_names(self, client_ids: Iterable[str | None]) -> dict[str, str]:
        wanted = sorted({c for c in client_ids if c})
        infos: dict[str, Any] = {}
        for table in ("oauth_clients", "cimd_clients"):
            left = [c for c in wanted if c not in infos]
            for i in range(0, len(left), 500):
                part = left[i : i + 500]
                with self._lock:
                    for row in self._conn.execute(
                        f"SELECT client_id, info_json FROM {table} WHERE client_id IN ({_marks(part)})", part
                    ):
                        infos[row["client_id"]] = json.loads(row["info_json"])
        out: dict[str, str] = {}
        for cid, info in infos.items():
            name = info.get("client_name") if isinstance(info, dict) else None
            if name:
                out[cid] = str(name)[:200]
        return out

    def save_cimd_client(self, client_id: str, info: dict[str, Any], ttl: int) -> None:
        now = int(time.time())
        with self.tx() as c:
            self._purge_cimd_clients(c, now)
            site = _url_site(client_id)
            self._trim_cimd_clients(c, MAX_CIMD_CLIENTS_PER_SITE - 1, site=site, skip=client_id)
            self._trim_cimd_clients(c, MAX_CIMD_CLIENTS - 1, skip=client_id)
            c.execute(
                "INSERT INTO cimd_clients (client_id, info_json, fetched_at, expires_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(client_id) DO UPDATE SET info_json = excluded.info_json, "
                "fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
                (client_id, json.dumps(info), now, now + ttl),
            )

    def mark_cimd_client_signed_in(self, client_id: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE cimd_clients SET signed_in_at = ? WHERE client_id = ?", (int(time.time()), client_id)
            )

    def cimd_client_known(self, client_id: str) -> bool:
        row = self._one(
            "SELECT 1 FROM cimd_clients WHERE client_id = ? AND signed_in_at IS NOT NULL", (client_id,)
        )
        return row is not None

    @staticmethod
    def _purge_cimd_clients(c: sqlite3.Connection, now: int) -> int:
        return c.execute(
            "DELETE FROM cimd_clients WHERE expires_at < ? AND (signed_in_at IS NULL OR signed_in_at < ?)",
            (now - 86400, now - KNOWN_CIMD_CLIENT_RETENTION_SECONDS),
        ).rowcount

    def expire_cimd_client(self, client_id: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE cimd_clients SET expires_at = 0 WHERE client_id = ?", (client_id,))

    def get_cimd_client(self, client_id: str, *, stale_for: int = 0) -> dict[str, Any] | None:
        row = self._one(
            "SELECT info_json FROM cimd_clients WHERE client_id = ? AND expires_at >= ?",
            (client_id, int(time.time()) - stale_for),
        )
        return json.loads(row["info_json"]) if row else None

    def create_login_session(
        self,
        session_id: str,
        *,
        client_id: str,
        params: dict[str, Any],
        oidc_nonce: str,
        oidc_code_verifier: str,
        ttl: int,
        binding_hash: str | None = None,
        source_hash: str | None = None,
    ) -> None:
        now = int(time.time())
        with self.tx() as c:
            c.execute("DELETE FROM login_sessions WHERE expires_at < ?", (now,))
            if binding_hash:
                c.execute(
                    """DELETE FROM login_sessions WHERE rowid IN (
                           SELECT rowid FROM login_sessions WHERE binding_hash = ?
                           ORDER BY expires_at DESC, rowid DESC LIMIT -1 OFFSET ?)""",
                    (binding_hash, MAX_LOGIN_SESSIONS_PER_BROWSER - 1),
                )
            self._trim_login_sessions(c, MAX_LOGIN_SESSIONS_PER_CLIENT - 1, client_id=client_id)
            self._trim_login_sessions(c, MAX_LOGIN_SESSIONS - 1)
            c.execute(
                """INSERT INTO login_sessions (id, client_id, params_json, oidc_nonce, oidc_code_verifier,
                   expires_at, binding_hash, source_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    client_id,
                    json.dumps(params),
                    oidc_nonce,
                    oidc_code_verifier,
                    now + ttl,
                    binding_hash,
                    source_hash,
                ),
            )

    def get_login_session_exists(self, session_id: str) -> bool:
        row = self._one(
            "SELECT 1 FROM login_sessions WHERE id = ? AND expires_at >= ?", (session_id, int(time.time()))
        )
        return row is not None

    def get_login_session_client_id(self, session_id: str) -> str | None:
        row = self._one(
            "SELECT client_id FROM login_sessions WHERE id = ? AND expires_at >= ?",
            (session_id, int(time.time())),
        )
        return row["client_id"] if row else None

    def get_login_session(self, session_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT * FROM login_sessions WHERE id = ? AND expires_at >= ?", (session_id, int(time.time()))
        )
        if row is None:
            return None
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json"))
        return d

    def pop_login_session(self, session_id: str) -> dict[str, Any] | None:
        with self.tx() as c:
            row = c.execute("SELECT * FROM login_sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                return None
            c.execute("DELETE FROM login_sessions WHERE id = ?", (session_id,))
        d = dict(row)
        if d["expires_at"] < int(time.time()):
            return None
        d["params"] = json.loads(d.pop("params_json"))
        return d

    def save_auth_code(self, code: str, *, client_id: str, data: dict[str, Any], expires_at: int) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO auth_codes (code_hash, client_id, data_json, expires_at) VALUES (?, ?, ?, ?)",
                (hash_token(code), client_id, json.dumps(data), expires_at),
            )

    def get_auth_code(self, code: str, client_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT data_json, used_family FROM auth_codes WHERE code_hash = ? AND client_id = ?",
            (hash_token(code), client_id),
        )
        if row is None:
            return None
        if row["used_family"]:
            return {"used_family": row["used_family"]}
        return json.loads(row["data_json"])

    def use_auth_code(self, code: str, family: str) -> bool:
        with self.tx() as c:
            cur = c.execute(
                "UPDATE auth_codes SET used_family = ? WHERE code_hash = ? AND used_family IS NULL",
                (family, hash_token(code)),
            )
            return cur.rowcount > 0

    def save_token(
        self,
        token: str,
        *,
        kind: str,
        client_id: str,
        sub: str,
        scopes: list[str],
        resource: str | None,
        family: str,
        expires_at: int,
        auth_time: int | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                """INSERT INTO tokens (token_hash, kind, client_id, sub, scopes_json, resource, family,
                   expires_at, revoked, created_at, auth_time) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)""",
                (
                    hash_token(token),
                    kind,
                    client_id,
                    sub,
                    json.dumps(scopes),
                    resource,
                    family,
                    expires_at,
                    int(time.time()),
                    auth_time,
                ),
            )

    def get_token(self, token: str, kind: str, *, include_revoked: bool = False) -> dict[str, Any] | None:
        sql = "SELECT * FROM tokens WHERE token_hash = ? AND kind = ?"
        if not include_revoked:
            sql += " AND revoked = 0"
        row = self._one(sql, (hash_token(token), kind))
        if row is None:
            return None
        d = dict(row)
        d["scopes"] = json.loads(d.pop("scopes_json"))
        return d

    def token_live(self, token_hash: str) -> bool:
        return (
            self._one(
                "SELECT 1 FROM tokens WHERE token_hash = ? AND revoked = 0 AND expires_at >= ?",
                (token_hash, int(time.time())),
            )
            is not None
        )

    def note_apply_progress(self, proposal_id: str, progress: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE proposals SET result_json = json_set(COALESCE(result_json, '{}'), "
                "'$.apply_progress', json(?)) WHERE id = ? AND state = 'applying'",
                (json.dumps(progress), proposal_id),
            )

    def applied_after_read_back(self, proposal_id: str, owner_sub: str, result: dict[str, Any]) -> bool:
        with self.tx() as c:
            done = c.execute(
                "UPDATE proposals SET state = 'applied', applied_at = ?, result_json = ? "
                "WHERE id = ? AND owner_sub = ? AND state = 'failed' "
                "AND json_extract(result_json, '$.error') = 'interrupted' "
                "AND json_extract(result_json, '$.read_back') IS NULL",
                (int(time.time()), json.dumps(result), proposal_id, owner_sub),
            ).rowcount
        if done:
            self.settle_risks([proposal_id])
        return bool(done)

    def interrupted_to_read_back(self, since: int, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, owner_sub FROM proposals WHERE state = 'failed' AND kind IN ('edit', 'restore') "
                "AND snapshot_id IS NOT NULL AND COALESCE(applied_at, created_at) >= ? "
                "AND json_extract(result_json, '$.error') = 'interrupted' "
                "AND COALESCE(json_extract(result_json, '$.writes_started'), 1) != 0 "
                "AND json_extract(result_json, '$.read_back') IS NULL ORDER BY applied_at LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def revoke_family(self, family: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE tokens SET revoked = 1 WHERE family = ?", (family,))

    def revoke_generation(self, family: str, created_at: int) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE tokens SET revoked = 1 WHERE family = ? AND created_at <= ?", (family, created_at)
            )

    def fail_interrupted_applies(self) -> int:
        with self.tx() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM proposals WHERE state = 'applying'")]
            n = c.execute(
                f"UPDATE proposals SET state = 'failed', result_json = {INTERRUPTED_SQL} "
                "WHERE state = 'applying'",
                {"why": "the gateway restarted before the apply finished"},
            ).rowcount
        self.settle_risks(ids)
        return n

    def purge_expired(self) -> int:
        now = int(time.time())
        n = self.age_out_upgrade_copies()
        n += self._delete_batched("tokens", "expires_at < ?", (now - 86400,))
        n += self._delete_batched("auth_codes", "expires_at < ?", (now,))
        n += self._delete_batched("login_sessions", "expires_at < ?", (now,))
        ran_out: list[tuple[str, str, int]] = []
        with self.tx() as c:
            longest = self.session_max_age()
            for key, sub, created, expires in c.execute(
                "SELECT id_hash, sub, created_at, expires_at FROM browser_sessions WHERE expires_at < ?",
                (now,),
            ).fetchall():
                reason = _expiry_reason(int(created), int(expires), longest)
                c.execute(
                    "INSERT OR IGNORE INTO session_ends (id_hash, reason, ended_at) VALUES (?, ?, ?)",
                    (key, reason, int(expires)),
                )
                ran_out.append((str(sub), reason, max(0, int(expires) - int(created))))
        n += self._delete_batched("browser_sessions", "expires_at < ?", (now,))
        for sub, reason, lived in ran_out[:SESSION_END_AUDITS]:
            self.audit("browser_session_ended", sub=sub, detail=session_end_detail(reason, lived))
        n += self._delete_batched("session_ends", "ended_at < ?", (now - SESSION_END_NOTICE,))
        with self.tx() as c:
            n += c.execute(
                """DELETE FROM idp_grants WHERE holder LIKE 's:%'
                   AND substr(holder, 3) NOT IN (SELECT id_hash FROM browser_sessions)"""
            ).rowcount
            n += c.execute(
                "DELETE FROM idp_grants WHERE holder LIKE 'login:%' AND updated_at < ?",
                (now - LOGIN_GRANT_TTL,),
            ).rowcount
        with self.tx() as c:
            n += self._purge_cimd_clients(c, now)
        n += self._delete_batched(
            "oauth_clients",
            """created_at < ?
               AND client_id NOT IN (SELECT client_id FROM tokens)
               AND client_id NOT IN (SELECT client_id FROM auth_codes)
               AND client_id NOT IN (SELECT client_id FROM login_sessions)""",
            (now - UNUSED_CLIENT_TTL,),
        )
        n += self._delete_batched("audit_log", "at < ?", (now - AUDIT_RETENTION_SECONDS,))
        with self.tx() as c:
            n += self._prune_caps(c, now)
        with self.tx() as c:
            n += self._prune_snapshots(c, self.snapshots_keep())
            n += c.execute(
                """DELETE FROM job_runs WHERE name LIKE ? ESCAPE '\\'
                   AND substr(name, ?) NOT IN
                       (SELECT backup_deck_id FROM snapshots WHERE backup_deck_id IS NOT NULL)""",
                (_like_prefix(BACKUP_MADE_JOB), len(BACKUP_MADE_JOB) + 1),
            ).rowcount
        n += self._delete_batched(
            "metrics", "day < ?", (self._since_day(METRICS_RETENTION_SECONDS // 86400),)
        )
        n += self._delete_batched("deck_covers", "updated_at < ?", (now - DECK_COVER_RETENTION_SECONDS,))
        oldest_day = self._since_day(self.price_days)
        n += self._delete_batched("price_points", "day < ?", (oldest_day,))
        n += self._delete_batched("deck_values", "day < ?", (oldest_day,))
        with self.tx() as c:
            expiring = "SELECT id FROM proposals WHERE state = 'pending' AND expires_at < ?"
            closed = [r[0] for r in c.execute(expiring, (now,))]
            n += c.execute(
                "UPDATE proposals SET state = 'expired' WHERE state = 'pending' AND expires_at < ?", (now,)
            ).rowcount
        n += self._delete_batched(
            "proposals",
            f"state IN ({_marks(CLOSED_PROPOSAL_STATES)}) AND created_at < ? AND {_ASSISTANT_ROWS_AT} < ?",
            (*CLOSED_PROPOSAL_STATES, now - CLOSED_PROPOSAL_RETENTION_SECONDS, now - ASSISTANT_ROWS_KEPT),
        )
        n += self._delete_batched(
            "proposals",
            "state = 'applied' AND COALESCE(applied_at, created_at) < ?",
            (now - APPLIED_PROPOSAL_RETENTION_SECONDS,),
        )
        with self.tx() as c:
            stuck = (
                "SELECT id FROM proposals WHERE state = 'applying' AND COALESCE(applied_at, created_at) < ?"
            )
            closed += [r[0] for r in c.execute(stuck, (now - 6 * 3600,))]
            n += c.execute(
                f"UPDATE proposals SET state = 'failed', result_json = {INTERRUPTED_SQL} "
                "WHERE state = 'applying' AND COALESCE(applied_at, created_at) < :before",
                {"why": "the apply did not finish", "before": now - 6 * 3600},
            ).rowcount
        self.settle_risks(closed)
        return n

    def _delete_batched(self, table: str, where: str, args: tuple[Any, ...]) -> int:
        n = 0
        while True:
            with self.tx() as c:
                done = c.execute(
                    f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE {where} LIMIT ?)",
                    (*args, PURGE_BATCH),
                ).rowcount
            n += done
            if done < PURGE_BATCH:
                return n

    def snapshots_keep(self) -> int:
        if self.snapshots_source is not None:
            try:
                return int(self.snapshots_source())
            except Exception:
                logger.exception("snapshots per deck setting unreadable; the default applies")
        return int(self.snapshots_per_deck or SNAPSHOTS_KEEP_PER_DECK)

    @staticmethod
    def _prune_caps(c: sqlite3.Connection, now: int) -> int:
        n = Database._trim_anonymous_audit(c)
        n += Database._trim_login_sessions(c, MAX_LOGIN_SESSIONS)
        n += Database._trim_cimd_clients(c, MAX_CIMD_CLIENTS)
        n += c.execute(
            """DELETE FROM oauth_clients WHERE client_id IN (
                   SELECT client_id FROM oauth_clients
                   WHERE client_id NOT IN (SELECT client_id FROM tokens)
                     AND client_id NOT IN (SELECT client_id FROM auth_codes)
                     AND client_id NOT IN (SELECT client_id FROM login_sessions)
                   ORDER BY created_at DESC, rowid DESC
                   LIMIT -1 OFFSET ?)""",
            (MAX_UNUSED_CLIENTS,),
        ).rowcount
        return n

    @staticmethod
    def _prune_snapshots(c: sqlite3.Connection, keep: int = SNAPSHOTS_KEEP_PER_DECK) -> int:
        return c.execute(
            """DELETE FROM snapshots WHERE id IN (
                   SELECT id FROM (
                       SELECT id, ROW_NUMBER() OVER (
                           PARTITION BY owner_sub, deck_id, page ORDER BY taken_at DESC, rowid DESC) AS n
                       FROM (SELECT s.id, s.owner_sub, s.deck_id, s.taken_at, s.rowid,
                                    """
            + _PAGE_SNAPSHOT_SQL
            + """ AS page FROM snapshots s))
                   WHERE n > ?)
               AND id NOT IN (SELECT json_extract(changes_json, '$.snapshot_id') FROM proposals
                              WHERE kind = 'restore'
                                AND (state IN ('pending', 'applying') OR (state = 'failed'
                                     AND json_extract(result_json, '$.snapshot_id') IS NOT NULL
                                     AND json_extract(result_json, '$.rest_proposal_id') IS NULL
                                     AND json_extract(result_json, '$.rest_done') IS NULL
                                     AND coalesce(json_extract(result_json, '$.read_back'), '')
                                         NOT IN ('none', 'all')
                                     AND coalesce(json_extract(result_json, '$.writes_started'), 1) != 0
                                     AND (json_extract(result_json, '$.sent_entries') > 0
                                          OR json_extract(result_json, '$.answer_lost') = 1
                                          OR json_array_length(result_json, '$.categories_saved') > 0
                                          OR json_extract(result_json, '$.error')
                                             IN ('interrupted', 'verify_mismatch'))))
                                AND json_extract(changes_json, '$.snapshot_id') IS NOT NULL)
            AND id NOT IN (SELECT snapshot_id FROM backup_deletes)
            AND id NOT IN (SELECT (SELECT s2.id FROM snapshots s2
                                   WHERE s2.owner_sub = s.owner_sub AND s2.deck_id = s.deck_id
                                     AND s2.backup_deck_id = s.backup_deck_id
                                   ORDER BY s2.taken_at, s2.rowid LIMIT 1)
                           FROM snapshots s WHERE s.backup_deck_id IS NOT NULL
                             AND EXISTS (SELECT 1 FROM job_runs j WHERE j.name = ? || s.backup_deck_id
                                         AND coalesce(json_extract(j.detail_json, '$.kept'), 0) != 1))""",
            (keep, BACKUP_MADE_JOB),
        ).rowcount

    @staticmethod
    def _trim_login_sessions(c: sqlite3.Connection, keep: int, *, client_id: str | None = None) -> int:
        where, args = ("client_id = ?", (client_id,)) if client_id is not None else ("1", ())
        n = 0
        while True:
            total = c.execute(f"SELECT COUNT(*) FROM login_sessions WHERE {where}", args).fetchone()[0]
            over = total - max(0, keep)
            if over <= 0:
                return n
            groups = c.execute(
                f"""SELECT COALESCE(source_hash, '') AS src, COUNT(*) AS k FROM login_sessions
                    WHERE {where} GROUP BY src ORDER BY k DESC, MIN(expires_at) ASC LIMIT 2""",
                args,
            ).fetchall()
            top, top_count = groups[0][0], groups[0][1]
            runner_up = groups[1][1] if len(groups) > 1 else 0
            take = min(over, max(1, top_count - runner_up))
            n += c.execute(
                f"""DELETE FROM login_sessions WHERE rowid IN (
                       SELECT rowid FROM login_sessions WHERE {where} AND COALESCE(source_hash, '') = ?
                       ORDER BY expires_at ASC, rowid ASC LIMIT ?)""",
                (*args, top, take),
            ).rowcount

    @staticmethod
    def _trim_cimd_clients(
        c: sqlite3.Connection, keep: int, *, site: str | None = None, skip: str | None = None
    ) -> int:
        rows = [
            (r[0], r[1], _url_site(r[0]))
            for r in c.execute(
                "SELECT client_id, fetched_at FROM cimd_clients WHERE signed_in_at IS NULL "
                "ORDER BY fetched_at, rowid"
            )
            if r[0] != skip
        ]
        if site is not None:
            rows = [r for r in rows if r[2] == site]
        over = len(rows) - max(0, keep)
        if over <= 0:
            return 0
        by_host: dict[str, list[str]] = {}
        for client_id, _at, h in rows:
            by_host.setdefault(h, []).append(client_id)
        doomed: list[str] = []
        for _ in range(over):
            busiest = max(by_host, key=lambda h: len(by_host[h]))
            doomed.append(by_host[busiest].pop(0))
        c.executemany("DELETE FROM cimd_clients WHERE client_id = ?", [(d,) for d in doomed])
        return len(doomed)

    @staticmethod
    def _trim_anonymous_audit(c: sqlite3.Connection) -> int:
        marks = ",".join("?" for _ in ANONYMOUS_AUDIT_EVENTS)
        return c.execute(
            f"""DELETE FROM audit_log WHERE id IN (
                   SELECT id FROM audit_log WHERE event IN ({marks})
                   ORDER BY id DESC LIMIT -1 OFFSET ?)""",
            (*ANONYMOUS_AUDIT_EVENTS, MAX_ANONYMOUS_AUDIT_ROWS),
        ).rowcount

    def audit(
        self,
        event: str,
        *,
        sub: str | None = None,
        client_id: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        detail_json = json.dumps(detail) if detail else None
        anonymous = event in ANONYMOUS_AUDIT_EVENTS
        if anonymous and detail_json and len(detail_json) > MAX_ANONYMOUS_AUDIT_DETAIL:
            detail_json = json.dumps({"truncated": detail_json[: MAX_ANONYMOUS_AUDIT_DETAIL - 64]})
        with self.tx() as c:
            c.execute(
                "INSERT INTO audit_log (at, sub, client_id, event, detail_json) VALUES (?, ?, ?, ?, ?)",
                (int(time.time()), sub, client_id, event, detail_json),
            )
            if anonymous:
                self._anonymous_audit_inserts += 1
                if self._anonymous_audit_inserts % ANONYMOUS_AUDIT_TRIM_EVERY == 0:
                    self._trim_anonymous_audit(c)

    def audit_recent(self, limit: int = 100, sub: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        sql = "SELECT id, at, sub, client_id, event, detail_json FROM audit_log"
        args: tuple[Any, ...] = ()
        if sub is not None:
            sql += " WHERE sub = ?"
            args = (sub,)
        sql += " ORDER BY id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(sql, (*args, limit)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            raw = d.pop("detail_json")
            try:
                d["detail"] = json.loads(raw) if raw else None
            except ValueError:
                d["detail"] = {"raw": raw}
            out.append(d)
        return out

    def audit_for_user(self, sub: str, limit: int = 100) -> list[dict[str, Any]]:
        return self.audit_recent(limit, sub=sub)

    def count_audit(self, sub: str, event: str, since: int) -> int:
        row = self._one(
            "SELECT COUNT(*) FROM audit_log WHERE sub = ? AND event = ? AND at >= ?", (sub, event, since)
        )
        return int(row[0]) if row else 0

    def metrics_increment(
        self, day: str, sub: str | None, kind: str, name: str, n: int = 1, *, only_member: bool = False
    ) -> None:
        with optional_writes(), self.tx() as c:
            if only_member and sub and not _is_member(c, sub):
                return
            c.execute(
                """INSERT INTO metrics (day, sub, kind, name, n) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(day, sub, kind, name) DO UPDATE SET n = n + excluded.n""",
                (day, sub or "", kind[:40], name[:120], int(n)),
            )

    @staticmethod
    def _since_day(days: int) -> str:
        days = max(1, min(int(days), 3650))
        today = _dt.datetime.now(_dt.UTC).date()
        return (today - _dt.timedelta(days=days - 1)).isoformat()

    def metrics_totals(self, days: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT kind, name, SUM(n) AS n FROM metrics WHERE day >= ? GROUP BY kind, name "
                "ORDER BY n DESC, kind, name",
                (self._since_day(days),),
            ).fetchall()
        return [dict(r) for r in rows]

    def metrics_series(self, days: int = 30, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT day, kind, SUM(n) AS n FROM metrics WHERE day >= ?"
        args: tuple[Any, ...] = (self._since_day(days),)
        if kind is not None:
            sql += " AND kind = ?"
            args += (kind,)
        sql += " GROUP BY day, kind ORDER BY day, kind"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def overview_counts(self, days: int = 30) -> dict[str, Any]:
        since = int(time.time()) - max(1, int(days)) * 86400
        with self._lock:
            users = self._conn.execute(
                "SELECT COUNT(*) AS n, SUM(disabled_at IS NOT NULL) AS disabled FROM users"
            ).fetchone()
            linked = self._conn.execute(
                "SELECT COUNT(*) AS n FROM archidekt_links WHERE status = 'active'"
            ).fetchone()
            props = self._conn.execute(
                f"SELECT {_SEEN_STATE} AS seen, COUNT(*) AS n FROM proposals o "
                "WHERE o.created_at >= :since GROUP BY seen",
                {"since": since, "now": int(time.time())},
            ).fetchall()
        return {
            "users": int(users["n"] or 0),
            "disabled": int(users["disabled"] or 0),
            "linked": int(linked["n"] or 0),
            "proposals": {r["seen"]: int(r["n"]) for r in props},
        }

    def session_max_age(self) -> int:
        if self.session_max_age_source is not None:
            try:
                return int(self.session_max_age_source())
            except Exception:
                logger.exception("could not read the longest sign-in time; the default applies")
        return BROWSER_SESSION_MAX_AGE

    def create_browser_session(self, session_id: str, sub: str, ttl: int) -> None:
        now = int(time.time())
        with self.tx() as c:
            c.execute(
                "INSERT INTO browser_sessions (id_hash, sub, created_at, expires_at) VALUES (?, ?, ?, ?)",
                (hash_token(session_id), sub, now, now + min(ttl, self.session_max_age())),
            )

    def get_browser_session(self, session_id: str) -> str | None:
        now = int(time.time())
        row = self._one(
            "SELECT sub FROM browser_sessions WHERE id_hash = ? AND expires_at >= ? AND created_at > ?",
            (hash_token(session_id), now, now - self.session_max_age()),
        )
        return row["sub"] if row else None

    def renew_browser_session(self, session_id: str, ttl: int) -> int | None:
        now = int(time.time())
        key = hash_token(session_id)
        longest = self.session_max_age()
        row = self._one(
            "SELECT created_at, expires_at FROM browser_sessions WHERE id_hash = ? AND expires_at >= ? "
            "AND created_at > ?",
            (key, now, now - longest),
        )
        if row is None or int(row["expires_at"]) - now >= ttl / 2:
            return None
        until = min(now + ttl, int(row["created_at"]) + longest)
        if until <= int(row["expires_at"]):
            return None
        with self.tx() as c:
            done = c.execute(
                "UPDATE browser_sessions SET expires_at = ? WHERE id_hash = ? AND expires_at = ?",
                (until, key, row["expires_at"]),
            ).rowcount
        return until - now if done else None

    def delete_browser_session(self, session_id: str) -> None:
        key = hash_token(session_id)
        with self.tx() as c:
            c.execute("DELETE FROM browser_sessions WHERE id_hash = ?", (key,))
            c.execute("DELETE FROM idp_grants WHERE holder = ?", (SESSION_HOLDER + key,))

    def delete_browser_sessions_for(self, sub: str, reason: str = "elsewhere") -> int:
        with self.tx() as c:
            return self._end_sessions(c, "sub = ?", (sub,), reason)

    def end_browser_session(self, id_hash: str, reason: str) -> bool:
        with self.tx() as c:
            return self._end_sessions(c, "id_hash = ?", (id_hash,), reason) > 0

    @staticmethod
    def _end_sessions(c: sqlite3.Connection, where: str, args: tuple[Any, ...], reason: str) -> int:
        assert reason in SESSION_END_REASONS, reason
        now = int(time.time())
        rows = [r[0] for r in c.execute(f"SELECT id_hash FROM browser_sessions WHERE {where}", args)]
        for key in rows:
            c.execute(
                "INSERT OR REPLACE INTO session_ends (id_hash, reason, ended_at) VALUES (?, ?, ?)",
                (key, reason, now),
            )
            c.execute("DELETE FROM idp_grants WHERE holder = ?", (SESSION_HOLDER + key,))
        c.execute(f"DELETE FROM browser_sessions WHERE {where}", args)
        return len(rows)

    def session_end_reason(self, session_id: str) -> str | None:
        now = int(time.time())
        key = hash_token(session_id)
        row = self._one("SELECT created_at, expires_at FROM browser_sessions WHERE id_hash = ?", (key,))
        longest = self.session_max_age()
        if row is not None:
            created, expires = int(row["created_at"]), int(row["expires_at"])
            if created <= now - longest:
                return "longest"
            if expires < now:
                return _expiry_reason(created, expires, longest)
            return None
        row = self._one("SELECT reason FROM session_ends WHERE id_hash = ?", (key,))
        return str(row["reason"]) if row is not None else None

    def note_session_expiry(self, session_id: str) -> tuple[str, str, int] | None:
        now = int(time.time())
        key = hash_token(session_id)
        longest = self.session_max_age()
        with self.tx() as c:
            row = c.execute(
                "SELECT sub, created_at, expires_at FROM browser_sessions WHERE id_hash = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            created, expires = int(row["created_at"]), int(row["expires_at"])
            if created <= now - longest:
                reason = "longest"
            elif expires < now:
                reason = _expiry_reason(created, expires, longest)
            else:
                return None
            c.execute(
                "INSERT OR REPLACE INTO session_ends (id_hash, reason, ended_at) VALUES (?, ?, ?)",
                (key, reason, now),
            )
            c.execute("DELETE FROM idp_grants WHERE holder = ?", (SESSION_HOLDER + key,))
            c.execute("DELETE FROM browser_sessions WHERE id_hash = ?", (key,))
        return str(row["sub"]), reason, max(0, min(expires, now) - created)

    MEMBER_TABLES = MEMBER_TABLES

    def delete_member_data(self, sub: str) -> dict[str, int]:
        with self.tx() as c:
            out = delete_member_rows(c, sub)
        self.flush_wal()
        self.scrub_upgrade_copies(sub, "data")
        return out

    def drop_member(self, sub: str, groups: list[str]) -> int:
        with self.tx() as c:
            c.execute("UPDATE users SET groups_json = ? WHERE sub = ?", (json.dumps(groups), sub))
            c.execute("UPDATE archidekt_links SET status = 'revoked', secret_enc = '' WHERE sub = ?", (sub,))
        self.flush_wal()
        self.scrub_upgrade_copies(sub, "account")
        return sum(self.revoke_all_for_user(sub, "removed").values())

    def set_user_issuer(self, sub: str, issuer: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE users SET idp_issuer = ? WHERE sub = ?", (issuer, sub))

    def set_user_groups(self, sub: str, groups: list[str]) -> None:
        with self.tx() as c:
            c.execute("UPDATE users SET groups_json = ? WHERE sub = ?", (json.dumps(groups), sub))

    def save_idp_grant(
        self,
        holder: str,
        sub: str,
        *,
        refresh_enc: str,
        access_enc: str,
        access_expires_at: int,
        signed_in: bool = False,
        only_member: bool = False,
    ) -> None:
        now = int(time.time())
        with self.tx() as c:
            if only_member and not _is_member(c, sub):
                return
            c.execute(
                """INSERT INTO idp_grants
                     (holder, sub, refresh_enc, access_enc, access_expires_at, updated_at, checked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(holder) DO UPDATE SET sub=excluded.sub, refresh_enc=excluded.refresh_enc,
                     access_enc=excluded.access_enc, access_expires_at=excluded.access_expires_at,
                     updated_at=excluded.updated_at,
                     checked_at=COALESCE(excluded.checked_at, idp_grants.checked_at)""",
                (holder, sub, refresh_enc, access_enc, access_expires_at, now, now if signed_in else None),
            )

    def replace_idp_grant(
        self, holder: str, *, old_refresh_enc: str, refresh_enc: str, access_enc: str, access_expires_at: int
    ) -> bool:
        with self.tx() as c:
            cur = c.execute(
                """UPDATE idp_grants SET refresh_enc=?, access_enc=?, access_expires_at=?, updated_at=?
                   WHERE holder = ? AND refresh_enc = ?""",
                (refresh_enc, access_enc, access_expires_at, int(time.time()), holder, old_refresh_enc),
            )
            return cur.rowcount == 1

    def get_idp_grant(self, holder: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM idp_grants WHERE holder = ?", (holder,))
        return dict(row) if row else None

    def idp_grants_for(self, sub: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM idp_grants WHERE sub = ? AND (holder LIKE 's:%' OR holder LIKE 'ai:%')
                   ORDER BY COALESCE(checked_at, 0) DESC, updated_at DESC""",
                (sub,),
            ).fetchall()
        return [dict(r) for r in rows]

    def move_idp_grant(self, old: str, new: str) -> bool:
        with self.tx() as c:
            if c.execute("SELECT 1 FROM idp_grants WHERE holder = ?", (old,)).fetchone() is None:
                return False
            c.execute("DELETE FROM idp_grants WHERE holder = ?", (new,))
            c.execute("UPDATE idp_grants SET holder = ? WHERE holder = ?", (new, old))
            return True

    def delete_idp_grant(self, holder: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM idp_grants WHERE holder = ?", (holder,))

    def mark_idp_grant_checked(self, holder: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE idp_grants SET checked_at = ? WHERE holder = ?", (int(time.time()), holder))

    def save_link(
        self, sub: str, *, username: str, user_id: str | None, secret_enc: str, only_member: bool = False
    ) -> bool:
        now = int(time.time())
        with self.tx() as c:
            replaced = c.execute(
                "SELECT 1 FROM archidekt_links WHERE sub = ? AND secret_enc != ''", (sub,)
            ).fetchone()
            cur = c.execute(
                """INSERT INTO archidekt_links (sub, archidekt_username, archidekt_user_id, secret_enc,
                   status, created_at, refreshed_at)
                   SELECT ?, ?, ?, ?, 'active', ?, ? WHERE ? = 0
                     OR EXISTS (SELECT 1 FROM users WHERE sub = ? AND disabled_at IS NULL)
                   ON CONFLICT(sub) DO UPDATE SET archidekt_username=excluded.archidekt_username,
                     archidekt_user_id=excluded.archidekt_user_id, secret_enc=excluded.secret_enc,
                     status='active', created_at=excluded.created_at,
                     refreshed_at=excluded.refreshed_at, last_used_at=NULL""",
                (sub, username, user_id, secret_enc, now, now, 1 if only_member else 0, sub),
            )
            stored = cur.rowcount > 0
        if replaced:
            self.flush_wal()
            if stored:
                self.scrub_upgrade_copies(sub, "link")
        return stored

    def audit_seen(self, event: str) -> bool:
        with self._lock:
            return (
                self._conn.execute("SELECT 1 FROM audit_log WHERE event = ? LIMIT 1", (event,)).fetchone()
                is not None
            )

    def all_user_subs(self) -> list[str]:
        with self._lock:
            return [r[0] for r in self._conn.execute("SELECT sub FROM users").fetchall()]

    def active_links(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT sub, secret_enc FROM archidekt_links WHERE status = 'active' AND secret_enc != ''"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_link_username(self, sub: str, username: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE archidekt_links SET archidekt_username = ? WHERE sub = ?", (username, sub))

    def update_link_secret(self, sub: str, secret_enc: str, *, only_secret: str | None = None) -> bool:
        sql = (
            "UPDATE archidekt_links SET secret_enc = ?, refreshed_at = ? WHERE sub = ? AND status = 'active'"
        )
        args: tuple[Any, ...] = (secret_enc, int(time.time()), sub)
        if only_secret is not None:
            sql += " AND secret_enc = ?"
            args += (only_secret,)
        with self.tx() as c:
            cur = c.execute(sql, args)
        return cur.rowcount == 1

    def get_link(self, sub: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM archidekt_links WHERE sub = ? AND status = 'active'", (sub,))
        return dict(row) if row else None

    def touch_link(self, sub: str) -> None:
        with self.tx() as c:
            c.execute("UPDATE archidekt_links SET last_used_at = ? WHERE sub = ?", (int(time.time()), sub))

    def revoke_link(self, sub: str, *, only_secret: str | None = None) -> bool:
        sql = "UPDATE archidekt_links SET status = 'revoked', secret_enc = '' WHERE sub = ?"
        args: tuple[Any, ...] = (sub,)
        if only_secret is not None:
            sql += " AND status = 'active' AND secret_enc = ?"
            args += (only_secret,)
        with self.tx() as c:
            changed = c.execute(sql, args).rowcount > 0
        if changed:
            self.flush_wal()
        if only_secret is None:
            self.scrub_upgrade_copies(sub, "link")
        return changed

    def flush_wal(self) -> None:
        if str(self.path) == ":memory:":
            return
        with self._lock:
            try:
                self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass

    def save_proposal(
        self,
        row: dict[str, Any],
        *,
        max_pending: int | None = None,
        max_closed: int | None = None,
        max_pending_per_client: int | None = None,
    ) -> bool:
        now = int(time.time())
        with self.tx() as c:
            if not _is_member(c, row["owner_sub"]):
                return False
            if max_pending is not None:
                (pending,) = c.execute(
                    "SELECT COUNT(*) FROM proposals "
                    "WHERE owner_sub = ? AND state = 'pending' AND expires_at >= ?",
                    (row["owner_sub"], now),
                ).fetchone()
                if pending >= max_pending:
                    return False
            if max_pending_per_client is not None:
                mine = self.count_pending_for_client(row["owner_sub"], row.get("created_by_client"), c=c)
                if mine >= max_pending_per_client:
                    return False
            account = (
                "?"
                if "archidekt_user_id" in row
                else "(SELECT archidekt_user_id FROM archidekt_links WHERE sub = ? AND status = 'active')"
            )
            c.execute(
                f"""INSERT INTO proposals (id, owner_sub, kind, deck_id, deck_name, baseline_fingerprint,
                   changes_json, diff_text, state, created_at, expires_at, created_by_client, rows_json,
                   deck_after_json, board_no, archidekt_user_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?,
                     (SELECT COALESCE(MAX(board_no), 0) + 1 FROM proposals
                      WHERE owner_sub = ? AND deck_id = ?
                        AND (state = 'applying' OR (state = 'pending' AND expires_at >= ?))),
                     {account})""",
                (
                    row["id"],
                    row["owner_sub"],
                    row.get("kind", "edit"),
                    row["deck_id"],
                    row.get("deck_name"),
                    row["baseline_fingerprint"],
                    json.dumps(row["changes"]),
                    row["diff_text"],
                    now,
                    row["expires_at"],
                    row.get("created_by_client"),
                    json.dumps(row["rows"]) if row.get("rows") is not None else None,
                    json.dumps(row["deck_after"]) if row.get("deck_after") is not None else None,
                    row["owner_sub"],
                    row["deck_id"],
                    now,
                    row["archidekt_user_id"] if "archidekt_user_id" in row else row["owner_sub"],
                ),
            )
            if max_closed is not None:
                c.execute(
                    f"""DELETE FROM proposals WHERE id IN (
                           SELECT id FROM proposals WHERE owner_sub = ?
                             AND (state IN ({_marks(CLOSED_PROPOSAL_STATES)})
                                  OR (state = 'pending' AND expires_at < ?))
                             AND {_ASSISTANT_ROWS_AT} < ?
                           ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?)""",
                    (row["owner_sub"], *CLOSED_PROPOSAL_STATES, now, now - ASSISTANT_ROWS_KEPT, max_closed),
                )
        return True

    def count_pending_proposals(self, owner_sub: str) -> int:
        row = self._one(
            "SELECT COUNT(*) FROM proposals WHERE owner_sub = ? AND state = 'pending' AND expires_at >= ?",
            (owner_sub, int(time.time())),
        )
        return int(row[0]) if row else 0

    def count_pending_for_client(
        self, owner_sub: str, client_id: str | None, *, c: sqlite3.Connection | None = None
    ) -> int:
        sql = (
            "SELECT COUNT(*) FROM proposals WHERE owner_sub = ? AND state = 'pending' AND expires_at >= ? "
            "AND created_by_client IS ?"
        )
        args = (owner_sub, int(time.time()), client_id)
        row = c.execute(sql, args).fetchone() if c is not None else self._one(sql, args)
        return int(row[0]) if row else 0

    def reject_client_proposals(self, owner_sub: str, client_id: str | None = None) -> list[str]:
        browser = "__browser__"
        with self.tx() as c:
            if client_id is None:
                where = "created_by_client IS NOT NULL AND created_by_client != ?"
                args: tuple[Any, ...] = (owner_sub, browser)
            else:
                where = "created_by_client = ?"
                args = (owner_sub, client_id)
            ids = [
                r[0]
                for r in c.execute(
                    f"SELECT id FROM proposals WHERE owner_sub = ? AND state = 'pending' AND {where}", args
                )
            ]
            for pid in ids:
                c.execute(
                    "UPDATE proposals SET state = 'rejected', applied_at = ?, "
                    "result_json = json_patch(COALESCE(result_json, '{}'), ?) "
                    "WHERE id = ? AND state = 'pending'",
                    (int(time.time()), json.dumps({"rejected_by": "disconnected"}), pid),
                )
        self.settle_risks(ids)
        return ids

    def get_proposal(self, proposal_id: str, owner_sub: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM proposals WHERE id = ? AND owner_sub = ?", (proposal_id, owner_sub))
        if row is None:
            return None
        d = dict(row)
        d["changes"] = json.loads(d.pop("changes_json"))
        d["result"] = json.loads(d["result_json"]) if d.get("result_json") else None
        rows_json = d.pop("rows_json", None)
        d["rows"] = json.loads(rows_json) if rows_json else None
        after_json = d.pop("deck_after_json", None)
        d["deck_after"] = json.loads(after_json) if after_json else None
        return d

    def list_proposals(
        self,
        owner_sub: str,
        limit: int = 20,
        *,
        deck_id: str | None = None,
        kinds: list[str] | tuple[str, ...] | None = None,
        states: list[str] | tuple[str, ...] | None = None,
        search: str | None = None,
        since: int | None = None,
        until: int | None = None,
        offset: int = 0,
        oldest_first: bool = False,
        fold_sessions: bool = False,
        by_applied: bool = False,
    ) -> list[dict[str, Any]]:
        at = "COALESCE(applied_at, created_at)" if by_applied else "created_at"
        sql = (
            "SELECT id, kind, deck_id, deck_name, state, created_at, expires_at, applied_at, "
            "created_by_client, diff_text, version, board_no, status, status_reason, status_at, "
            "amended_by_client" + (", snapshot_id" if fold_sessions else "") + " FROM proposals q "
            "WHERE owner_sub = ?"
        )
        args: list[Any] = [owner_sub]
        if fold_sessions:
            sql += " AND NOT " + _FOLDED_SQL
        if deck_id:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args.extend(str(k) for k in kinds)
        if states:
            now = int(time.time())
            parts = []
            for st in states:
                if st == "expired":
                    parts.append("(state = 'pending' AND expires_at < ?)")
                    args.append(now)
                elif st == "pending":
                    parts.append("(state = 'pending' AND expires_at >= ?)")
                    args.append(now)
                else:
                    parts.append("state = ?")
                    args.append(str(st))
            sql += " AND (" + " OR ".join(parts) + ")"
        if search:
            like = _like(search)
            sql += " AND (deck_name LIKE ? ESCAPE '\\' OR diff_text LIKE ? ESCAPE '\\')"
            args += [like, like]
        if since is not None:
            sql += f" AND {at} >= ?"
            args.append(int(since))
        if until is not None:
            sql += f" AND {at} < ?"
            args.append(int(until))
        order = "ASC" if oldest_first else "DESC"
        sql += f" ORDER BY {at} {order}, rowid {order} LIMIT ? OFFSET ?"
        args += [min(max(0, int(limit)), 10**9), min(max(0, int(offset)), 10**12)]
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def proposal_index(self, owner_sub: str) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, kind, deck_id, deck_name, state, created_at, expires_at, applied_at, "
            "created_by_client, amended_by_client, diff_text, version, board_no, status, status_reason, "
            "status_at, risk, snapshot_id, result_json FROM proposals WHERE owner_sub = ? "
            "ORDER BY created_at DESC, rowid DESC"
        )
        with self._lock:
            rows = self._conn.execute(sql, (owner_sub,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            raw = d.pop("result_json", None)
            try:
                d["result"] = json.loads(raw) if raw else None
            except ValueError:
                d["result"] = None
            out.append(d)
        return out

    def history_counts(
        self,
        owner_sub: str,
        *,
        deck_id: str | None = None,
        search: str | None = None,
        since: int | None = None,
    ) -> dict[str, int]:

        def narrow(time_col: str, *, diff: bool = False) -> tuple[str, list[Any]]:
            where, args = " WHERE owner_sub = ?", [owner_sub]
            if deck_id:
                where += " AND deck_id = ?"
                args.append(str(deck_id))
            if search:
                like = _like(search)
                if diff:
                    where += " AND (deck_name LIKE ? ESCAPE '\\' OR diff_text LIKE ? ESCAPE '\\')"
                    args += [like, like]
                else:
                    where += " AND deck_name LIKE ? ESCAPE '\\'"
                    args.append(like)
            if since is not None:
                where += f" AND {time_col} >= ?"
                args.append(int(since))
            return where, args

        out = {}
        with self._lock:
            w, a = narrow("taken_at")
            out["snapshots"] = int(self._conn.execute("SELECT COUNT(*) FROM snapshots" + w, a).fetchone()[0])
            has_reports = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reports'"
            ).fetchone()
            out["reports"] = (
                int(self._conn.execute("SELECT COUNT(*) FROM reports" + w, a).fetchone()[0])
                if has_reports
                else 0
            )
            w, a = narrow("COALESCE(applied_at, created_at)", diff=True)
            kinds = ",".join("?" * len(DECK_CHANGE_KINDS))
            out["changes"] = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM proposals q"
                    + w
                    + f" AND kind IN ({kinds}) AND state = 'applied' AND NOT "
                    + _FOLDED_SQL,
                    [*a, *DECK_CHANGE_KINDS],
                ).fetchone()[0]
            )
            out["tests"] = out["reports"]
            out["restores"] = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM proposals" + w + " AND kind = 'restore' AND state = 'applied'", a
                ).fetchone()[0]
            )
        return out

    def snapshot_stats(self, owner_sub: str, deck_id: str | None = None) -> dict[str, int]:
        from .collection_bulk import TARGET as binder

        sql = (
            "SELECT COUNT(*), COUNT(DISTINCT CASE WHEN deck_id = ? THEN NULL ELSE deck_id END), "
            "SUM(deck_id = ?), MAX(taken_at) FROM snapshots WHERE owner_sub = ?"
        )
        args: list[Any] = [binder, binder, owner_sub]
        if deck_id:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        with self._lock:
            n, decks, copies, newest = self._conn.execute(sql, args).fetchone()
        return {
            "count": int(n or 0),
            "decks": int(decks or 0),
            "binder": int(copies or 0),
            "newest": int(newest or 0),
        }

    def assistant_applied_rows(self, owner_sub: str, deck_id: str, since: int) -> int:
        row = self._one(
            "SELECT COALESCE(SUM((SELECT SUM(COALESCE(json_extract(j.value, '$.deck_rows'), 1)) "
            "FROM json_each(p.rows_json) j "
            "WHERE json_type(j.value) = 'object' "
            "AND COALESCE(json_extract(j.value, '$.kind'), '') != 'package')), 0) FROM proposals p "
            "WHERE p.owner_sub = ? AND p.deck_id = ? AND p.state = 'applied' AND p.applied_at >= ? "
            "AND p.rows_json IS NOT NULL AND json_valid(p.rows_json) AND EXISTS ("
            "SELECT 1 FROM audit_log a WHERE a.sub = p.owner_sub AND a.event = 'proposal_applied' "
            "AND a.at >= ? AND json_valid(a.detail_json) "
            "AND json_extract(a.detail_json, '$.proposal_id') = p.id "
            "AND json_extract(a.detail_json, '$.via') IN ('mcp', 'api'))",
            (owner_sub, deck_id, int(since), int(since)),
        )
        stopped = self._one(
            "SELECT COALESCE(SUM(json_extract(p.result_json, '$.assistant_rows.rows')), 0) FROM proposals p "
            "WHERE p.owner_sub = ? AND p.deck_id = ? AND p.state IN ('failed', 'applied') "
            "AND p.result_json IS NOT NULL AND json_valid(p.result_json) "
            "AND json_extract(p.result_json, '$.assistant_rows.at') >= ? "
            "AND COALESCE(json_extract(p.result_json, '$.read_back'), '') != 'none'",
            (owner_sub, deck_id, int(since)),
        )
        return sum(int(r[0] or 0) for r in (row, stopped) if r)

    def applied_via(self, owner_sub: str, proposal_id: str) -> str | None:
        row = self._one(
            "SELECT json_extract(detail_json, '$.via') FROM audit_log WHERE sub = ? "
            "AND event = 'proposal_applied' AND json_valid(detail_json) "
            "AND json_extract(detail_json, '$.proposal_id') = ? ORDER BY id DESC LIMIT 1",
            (owner_sub, proposal_id),
        )
        return str(row[0]) if row and row[0] is not None else None

    def history_decks(self, owner_sub: str) -> dict[str, str]:
        with self._lock:
            reports = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'reports'"
            ).fetchone()
            sql = (
                "SELECT deck_id, deck_name, created_at AS at FROM proposals WHERE owner_sub = ? "
                "UNION ALL SELECT deck_id, deck_name, taken_at FROM snapshots WHERE owner_sub = ? "
            )
            args: tuple[Any, ...] = (owner_sub, owner_sub)
            if reports:
                sql += (
                    "UNION ALL SELECT deck_id, deck_name, taken_at FROM reports WHERE owner_sub = ? "
                    "AND deck_id != '' AND json_extract(stats_json, '$._run.source') IS NULL "
                )
                args += (owner_sub,)
            rows = self._conn.execute(sql + "ORDER BY at", args).fetchall()
        out: dict[str, str] = {}
        for r in rows:
            out[str(r["deck_id"])] = str(r["deck_name"] or out.get(str(r["deck_id"])) or "")
        return out

    def own_history_deck_ids(
        self, owner_sub: str, *, account_id: str, username: str, linked_at: int
    ) -> set[str]:
        with self._lock:
            snaps = self._conn.execute(
                "SELECT deck_id FROM snapshots WHERE owner_sub = ? AND deck_owner_id = ?",
                (owner_sub, str(account_id)),
            ).fetchall()
            props = self._conn.execute(
                "SELECT deck_id, created_at FROM proposals WHERE owner_sub = ? "
                "AND kind IN ('edit', 'details', 'categories', 'custom_cards', 'restore', 'create_deck') "
                "UNION ALL SELECT deck_id, taken_at FROM snapshots WHERE owner_sub = ? "
                "AND deck_owner_id IS NULL",
                (owner_sub, owner_sub),
            ).fetchall()
            links = self._conn.execute(
                "SELECT at, detail_json FROM audit_log WHERE sub = ? AND event = 'archidekt_linked' "
                "ORDER BY at, id",
                (owner_sub,),
            ).fetchall()
        me = str(username or "").casefold()

        def named(detail: Any) -> str:
            try:
                d = json.loads(detail or "{}")
            except ValueError:
                return ""
            return str(d.get("archidekt_username") or "").casefold() if isinstance(d, dict) else ""

        linked = [(int(r["at"]), named(r["detail_json"])) for r in links]
        only_me = bool(me) and all(name == me for _at, name in linked)
        out = {str(r["deck_id"]) for r in snaps}
        for r in props:
            at = int(r["created_at"])
            if at >= int(linked_at):
                out.add(str(r["deck_id"]))
                continue
            earlier = [name for when, name in linked if when <= at]
            if (earlier[-1] == me and bool(me)) if earlier else only_me:
                out.add(str(r["deck_id"]))
        return out

    def settle_risks(self, ids: Iterable[str] | None = None) -> int:
        if self.risk_source is None:
            return 0
        sql = (
            "SELECT id, owner_sub FROM proposals WHERE risk IS NULL AND state NOT IN ('pending', 'applying')"
        )
        args: list[Any] = []
        if ids is not None:
            wanted = [str(i) for i in ids]
            if not wanted:
                return 0
            sql += f" AND id IN ({_marks(wanted)})"
            args.extend(wanted)
        with self._lock:
            todo = [(r["id"], r["owner_sub"]) for r in self._conn.execute(sql, args).fetchall()]
        n = 0
        for pid, owner in todo:
            row = self.get_proposal(pid, owner)
            if row is None:
                continue
            reason = ""
            try:
                risk = self.risk_source(row)
                if isinstance(risk, tuple):
                    risk, reason = risk
            except Exception:
                logger.exception("risk of proposal %s could not be worked out", pid)
                risk = UNJUDGED
            if risk not in ("low", "high", "consent", "destructive"):
                risk, reason = UNJUDGED, ""
            with self.tx() as c:
                stored = c.execute(
                    "UPDATE proposals SET risk = ? WHERE id = ? AND risk IS NULL "
                    "AND state NOT IN ('pending', 'applying')",
                    (risk, pid),
                ).rowcount
                if stored and reason:
                    got = c.execute("SELECT result_json FROM proposals WHERE id = ?", (pid,)).fetchone()
                    result = json.loads(got["result_json"]) if got and got["result_json"] else None
                    result = result if isinstance(result, dict) else {}
                    c.execute(
                        "UPDATE proposals SET result_json = ? WHERE id = ?",
                        (json.dumps({**result, RISK_REASON_KEY: str(reason)}), pid),
                    )
            if risk != UNJUDGED:
                n += stored
        return n

    def reject_proposal(
        self, proposal_id: str, owner_sub: str, closed_by: dict[str, Any] | None = None
    ) -> bool:
        patch = json.dumps(closed_by) if closed_by else None
        with self.tx() as c:
            cur = c.execute(
                "UPDATE proposals SET state = 'rejected', applied_at = ?, result_json = CASE WHEN ? IS NULL "
                "THEN result_json ELSE json_patch(COALESCE(result_json, '{}'), ?) END "
                "WHERE id = ? AND owner_sub = ? AND state = 'pending' AND expires_at >= ?",
                (int(time.time()), patch, patch, proposal_id, owner_sub, int(time.time())),
            )
            done = cur.rowcount == 1
        if done:
            self.settle_risks([proposal_id])
        return done

    def pending_baselines(self, owner_sub: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, owner_sub, deck_id, baseline_fingerprint FROM proposals "
            "WHERE state = 'pending' AND expires_at >= ? AND baseline_fingerprint != ''"
        )
        args: tuple[Any, ...] = (int(time.time()),)
        if owner_sub is not None:
            sql += " AND owner_sub = ?"
            args += (owner_sub,)
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY created_at", args).fetchall()
        return [dict(r) for r in rows]

    def deck_applying(self, owner_sub: str, deck_id: str) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM proposals WHERE owner_sub = ? AND deck_id = ? AND state = 'applying' LIMIT 1",
                (owner_sub, deck_id),
            ).fetchone()
        return row is not None

    def pending_board(self, owner_sub: str, deck_id: str | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, kind, deck_id, deck_name, created_at, expires_at, created_by_client, diff_text, "
            "version, amended_at, amended_by_client, version_note, status, status_reason, status_at, "
            "board_no, archidekt_user_id FROM proposals "
            "WHERE owner_sub = ? AND state = 'pending' AND expires_at >= ?"
        )
        self.hold_blocked(owner_sub)
        args: list[Any] = [owner_sub, int(time.time())]
        if deck_id is not None:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY created_at, rowid", args).fetchall()
        return [dict(r) for r in rows]

    def pending_count_by_deck(self, owner_sub: str) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT deck_id, COUNT(*) AS n FROM proposals WHERE owner_sub = ? AND state = 'pending' "
                "AND expires_at >= ? GROUP BY deck_id",
                (owner_sub, int(time.time())),
            ).fetchall()
        return {str(r["deck_id"]): int(r["n"]) for r in rows}

    def amend_proposal(
        self,
        proposal_id: str,
        owner_sub: str,
        *,
        expect_version: int,
        changes: Any,
        rows: list[dict[str, Any]] | None,
        diff_text: str,
        by_client: str | None,
        what_changed: str | None = None,
        baseline_fingerprint: str | None = None,
        deck_name: str | None = None,
        deck_after: dict[str, Any] | None = None,
    ) -> int | None:
        now = int(time.time())
        with self.tx() as c:
            row = c.execute(
                "SELECT version, changes_json, rows_json, diff_text, created_by_client, created_at, "
                "amended_by_client, amended_at, version_note, status, status_reason FROM proposals "
                "WHERE id = ? AND owner_sub = ? "
                "AND state = 'pending' AND expires_at >= ? AND version = ?",
                (proposal_id, owner_sub, now, int(expect_version)),
            ).fetchone()
            if row is None:
                return None
            (kept,) = c.execute(
                "SELECT COUNT(*) FROM proposal_versions WHERE proposal_id = ?", (proposal_id,)
            ).fetchone()
            if kept >= MAX_PROPOSAL_VERSIONS:
                raise ProposalVersionsFull(proposal_id)
            held = row["status"] == "held" and _blocking_dependency(c, proposal_id) is not None
            old = int(row["version"])
            c.execute(
                """INSERT INTO proposal_versions (proposal_id, version, changes_json, rows_json, diff_text,
                   made_by_client, made_at, what_changed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    proposal_id,
                    old,
                    row["changes_json"],
                    row["rows_json"],
                    row["diff_text"],
                    row["amended_by_client"] if old > 1 else row["created_by_client"],
                    row["amended_at"] if old > 1 and row["amended_at"] else row["created_at"],
                    row["version_note"],
                ),
            )
            c.execute(
                "UPDATE proposals SET changes_json = ?, rows_json = ?, diff_text = ?, version = ?, "
                "amended_at = ?, amended_by_client = ?, version_note = ?, status = ?, "
                "status_reason = ?, status_at = ?, "
                "baseline_fingerprint = COALESCE(?, baseline_fingerprint), "
                "deck_name = COALESCE(?, deck_name), deck_after_json = ? WHERE id = ?",
                (
                    json.dumps(changes),
                    json.dumps(rows) if rows is not None else None,
                    diff_text,
                    old + 1,
                    now,
                    by_client,
                    what_changed,
                    "held" if held else None,
                    row["status_reason"] if held else None,
                    now,
                    baseline_fingerprint,
                    deck_name,
                    json.dumps(deck_after) if deck_after is not None else None,
                    proposal_id,
                ),
            )
            return old + 1

    def next_card_seq(self, proposal_id: str, owner_sub: str, client: str | None) -> int:
        key = str(client or "")
        with self.tx() as c:
            row = c.execute(
                "SELECT card_seqs FROM proposals WHERE id = ? AND owner_sub = ?", (proposal_id, owner_sub)
            ).fetchone()
            if row is None:
                return 0
            try:
                seqs = json.loads(row[0]) if row[0] else {}
            except ValueError:
                seqs = {}
            if not isinstance(seqs, dict):
                seqs = {}
            n = int(seqs.get(key) or 0) + 1
            seqs[key] = n
            c.execute("UPDATE proposals SET card_seqs = ? WHERE id = ?", (json.dumps(seqs), proposal_id))
            return n

    def proposal_versions(self, proposal_id: str, owner_sub: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT v.version, v.changes_json, v.rows_json, v.diff_text, v.made_by_client, v.made_at, "
                "v.what_changed FROM proposal_versions v JOIN proposals p ON p.id = v.proposal_id "
                "WHERE v.proposal_id = ? AND p.owner_sub = ? ORDER BY v.version",
                (proposal_id, owner_sub),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["changes"] = json.loads(d.pop("changes_json"))
            rows_json = d.pop("rows_json")
            d["rows"] = json.loads(rows_json) if rows_json else None
            out.append(d)
        return out

    def set_proposal_status(
        self, proposal_id: str, owner_sub: str, status: str | None, reason: str | None = None
    ) -> bool:
        if status is not None and status not in PROPOSAL_STATUSES:
            raise ValueError(f"unknown proposal status {status!r}")
        with self.tx() as c:
            return (
                c.execute(
                    "UPDATE proposals SET status = ?, status_reason = ?, status_at = ? "
                    "WHERE id = ? AND owner_sub = ? AND state = 'pending'",
                    (status, reason, int(time.time()), proposal_id, owner_sub),
                ).rowcount
                == 1
            )

    def close_proposal(
        self, proposal_id: str, owner_sub: str, state: str, reason: str | None = None, *, by: Any = None
    ) -> bool:
        if state not in ("withdrawn", "replaced"):
            raise ValueError(f"close_proposal does not set {state!r}")
        patch = json.dumps({"closed_by": by}) if by is not None else None
        now = int(time.time())
        with self.tx() as c:
            done = (
                c.execute(
                    "UPDATE proposals SET state = ?, status_reason = ?, status_at = ?, result_json = CASE "
                    "WHEN ? IS NULL THEN result_json ELSE json_patch(COALESCE(result_json, '{}'), ?) END "
                    "WHERE id = ? AND owner_sub = ? AND state = 'pending' AND expires_at >= ?",
                    (state, reason, now, patch, patch, proposal_id, owner_sub, now),
                ).rowcount
                == 1
            )
        if done:
            self.settle_risks([proposal_id])
        return done

    def reopen_proposal(self, proposal_id: str, owner_sub: str, *, max_pending: int | None = None) -> bool:
        now = int(time.time())
        with self.tx() as c:
            if max_pending is not None:
                (pending,) = c.execute(
                    "SELECT COUNT(*) FROM proposals "
                    "WHERE owner_sub = ? AND state = 'pending' AND expires_at >= ?",
                    (owner_sub, now),
                ).fetchone()
                if pending >= max_pending:
                    return False
            blocking = _blocking_dependency(c, proposal_id)
            changed = (
                c.execute(
                    "UPDATE proposals SET state = 'pending', status = ?, status_reason = ?, "
                    "status_at = ?, risk = NULL WHERE id = ? AND owner_sub = ? "
                    "AND state IN ('withdrawn', 'replaced') "
                    "AND expires_at >= ?",
                    (
                        "held" if blocking else None,
                        hold_reason(blocking) if blocking else None,
                        now,
                        proposal_id,
                        owner_sub,
                        now,
                    ),
                ).rowcount
                == 1
            )
            if changed:
                c.execute(
                    """UPDATE proposals SET board_no = (
                         SELECT COALESCE(MAX(o.board_no), 0) + 1 FROM proposals o
                         WHERE o.owner_sub = proposals.owner_sub AND o.deck_id = proposals.deck_id
                           AND o.id != proposals.id
                           AND (o.state = 'applying' OR (o.state = 'pending' AND o.expires_at >= ?)))
                       WHERE id = ? AND (board_no IS NULL OR EXISTS (
                         SELECT 1 FROM proposals o WHERE o.owner_sub = proposals.owner_sub
                           AND o.deck_id = proposals.deck_id AND o.id != proposals.id
                           AND o.board_no = proposals.board_no
                           AND (o.state = 'applying' OR (o.state = 'pending' AND o.expires_at >= ?))))""",
                    (now, proposal_id, now),
                )
            return changed

    def link_proposals(self, proposal_id: str, owner_sub: str, kind: str, other_id: str) -> bool:
        if kind not in PROPOSAL_LINK_KINDS:
            raise ValueError(f"unknown proposal link {kind!r}")
        if proposal_id == other_id:
            return False
        with self.tx() as c:
            (owned,) = c.execute(
                "SELECT COUNT(*) FROM proposals WHERE owner_sub = ? AND id IN (?, ?)",
                (owner_sub, proposal_id, other_id),
            ).fetchone()
            if owned != 2:
                return False
            if _links_ahead.get() is not None:
                _links_ahead.set(None)
            c.execute(
                "INSERT OR IGNORE INTO proposal_links (proposal_id, kind, other_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (proposal_id, kind, other_id, int(time.time())),
            )
            return True

    @contextmanager
    def read_ahead(
        self, owner_sub: str, proposal_ids: Iterable[str], client_ids: Iterable[str | None] = ()
    ) -> Iterator[None]:
        ids = [str(i) for i in proposal_ids]
        by_id: dict[str, list[dict[str, Any]]] = {i: [] for i in ids}
        links = [
            lk for i in range(0, len(ids), 500) for lk in self.proposal_links(owner_sub, ids[i : i + 500])
        ]
        for link in links:
            for side in ("proposal_id", "other_id"):
                if link[side] in by_id and link not in by_id[link[side]]:
                    by_id[link[side]].append(link)
        names = self.client_names(client_ids)
        wanted = {c for c in client_ids if c}
        links_token = _links_ahead.set({owner_sub: by_id})
        names_token = _names_ahead.set({c: names.get(c) for c in wanted})
        try:
            yield
        finally:
            _links_ahead.reset(links_token)
            _names_ahead.reset(names_token)

    def proposal_links(self, owner_sub: str, proposal_ids: list[str]) -> list[dict[str, Any]]:
        ids = [str(i) for i in proposal_ids][:500]
        if not ids:
            return []
        ahead = _links_ahead.get()
        if ahead is not None and len(ids) == 1 and ids[0] in ahead.get(owner_sub, {}):
            return [dict(r) for r in ahead[owner_sub][ids[0]]]
        marks = _marks(ids)
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT l.proposal_id, l.kind, l.other_id, l.created_at FROM proposal_links l
                    JOIN proposals p ON p.id = l.proposal_id AND p.owner_sub = ?
                    WHERE l.proposal_id IN ({marks}) OR l.other_id IN ({marks})
                    ORDER BY l.created_at, l.rowid""",
                (owner_sub, *ids, *ids),
            ).fetchall()
        return [dict(r) for r in rows]

    def claim_proposal(self, proposal_id: str, owner_sub: str, *, expect_version: int | None = None) -> bool:
        with self.tx() as c:
            now = int(time.time())
            sql = (
                "UPDATE proposals SET state = 'applying', applied_at = ?, result_json = json_set("
                "COALESCE(result_json, '{}'), '$.apply_progress', json('{\"writes_started\": false}')) "
                "WHERE id = ? AND owner_sub = ? AND state = 'pending' AND expires_at >= ?"
            )
            args: tuple[Any, ...] = (now, proposal_id, owner_sub, now)
            if expect_version is not None:
                sql += " AND version = ?"
                args += (int(expect_version),)
            cur = c.execute(sql, args)
            return cur.rowcount == 1

    def rebase_proposal(
        self,
        proposal_id: str,
        owner_sub: str,
        *,
        was: str,
        fingerprint: str,
        status: str | None,
        reason: str | None = None,
        version: int | None = None,
    ) -> bool:
        if status is not None and status not in PROPOSAL_STATUSES:
            raise ValueError(f"unknown proposal status {status!r}")
        sql = (
            "UPDATE proposals SET baseline_fingerprint = ?, status = ?, status_reason = ?, status_at = ? "
            "WHERE id = ? AND owner_sub = ? AND state = 'pending' AND baseline_fingerprint = ? "
            "AND COALESCE(status, '') != 'held'"
        )
        args: tuple[Any, ...] = (
            fingerprint if status == "updated" else was,
            status,
            reason,
            int(time.time()),
            proposal_id,
            owner_sub,
            was,
        )
        if version is not None:
            sql += " AND version = ?"
            args += (int(version),)
        with self.tx() as c:
            return c.execute(sql, args).rowcount == 1

    def fill_proposal_rows(
        self, proposal_id: str, owner_sub: str, rows: list[dict[str, Any]], version: int
    ) -> bool:
        with self.tx() as c:
            return (
                c.execute(
                    "UPDATE proposals SET rows_json = ? WHERE id = ? AND owner_sub = ? AND state = 'pending' "
                    "AND version = ?",
                    (json.dumps(rows), proposal_id, owner_sub, int(version)),
                ).rowcount
                == 1
            )

    def dependents(self, owner_sub: str, proposal_id: str) -> list[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT p.id FROM proposal_links l JOIN proposals p ON p.id = l.proposal_id "
                "WHERE l.other_id = ? AND l.kind = 'depends_on' AND p.owner_sub = ? "
                "AND p.state = 'pending' AND p.expires_at >= ? ORDER BY p.created_at, p.rowid",
                (proposal_id, owner_sub, int(time.time())),
            ).fetchall()
        return [str(r[0]) for r in rows]

    def hold_blocked(self, owner_sub: str) -> int:
        first = (
            f"SELECT {{}} FROM proposal_links l JOIN proposals o ON o.id = l.other_id "
            f"WHERE l.proposal_id = proposals.id AND l.kind = 'depends_on' "
            f"AND {_SEEN_STATE} IN {_HOLDING_SQL} ORDER BY l.created_at, l.rowid LIMIT 1"
        )
        reason = first.format("'depends:' || o.id || ':' || " + _SEEN_STATE)
        gone = (
            "SELECT {} FROM proposal_links l JOIN proposals o ON o.id = l.other_id "
            "WHERE l.proposal_id = proposals.id AND l.kind = 'replaces' AND o.state = 'applied' "
            "ORDER BY l.created_at, l.rowid LIMIT 1"
        )
        args = {"sub": owner_sub, "now": int(time.time())}
        live = (
            "WHERE owner_sub = :sub AND state = 'pending' AND expires_at >= :now "
            "AND COALESCE(status, '') <> 'held' "
        )
        again = "WHERE owner_sub = :sub AND state = 'pending' AND expires_at >= :now AND status = 'held' "

        def added(cause: str) -> str:
            return (
                "UPDATE proposals SET status_at = MAX(:now, COALESCE(status_at, 0) + 1), "
                f"status_reason = status_reason || '|' || ({cause}) "
                f"{again}AND instr('|' || COALESCE(status_reason, '') || '|', '|' || ({cause}) || '|') = 0 "
            )

        with self.tx() as c:
            held = c.execute(
                f"UPDATE proposals SET status = 'held', status_at = :now, status_reason = ({reason}) "
                f"{live}AND EXISTS ({first.format('1')})",
                args,
            ).rowcount
            held += c.execute(
                "UPDATE proposals SET status = 'held', status_at = :now, status_reason = "
                f"({gone.format(GONE_REASON_SQL)}) {live}AND EXISTS ({gone.format('1')})",
                args,
            ).rowcount
            c.execute(f"{added(reason)}AND EXISTS ({first.format('1')})", args)
            c.execute(f"{added(gone.format(GONE_REASON_SQL))}AND EXISTS ({gone.format('1')})", args)
            return held

    def set_hold(self, proposal_id: str, owner_sub: str, reason: str | None) -> bool:
        now = int(time.time())
        with self.tx() as c:
            if reason is None:
                cur = c.execute(
                    "UPDATE proposals SET status = NULL, status_reason = NULL, status_at = ? "
                    "WHERE id = ? AND owner_sub = ? AND state = 'pending' AND status = 'held'",
                    (now, proposal_id, owner_sub),
                )
            else:
                cur = c.execute(
                    "UPDATE proposals SET status = 'held', status_reason = ?, "
                    "status_at = MAX(?, COALESCE(status_at, 0) + 1) "
                    "WHERE id = ? AND owner_sub = ? AND state = 'pending'",
                    (reason, now, proposal_id, owner_sub),
                )
            return cur.rowcount == 1

    def find_duplicate(
        self, owner_sub: str, *, deck_id: str, kind: str, changes: Any, client: str | None
    ) -> str | None:
        row = self._one(
            "SELECT id FROM proposals WHERE owner_sub = ? AND deck_id = ? AND kind = ? "
            "AND changes_json = ? AND created_by_client IS ? AND state = 'pending' AND expires_at >= ? "
            "AND (status IS NULL OR status != 'needs_look') "
            "ORDER BY created_at, rowid LIMIT 1",
            (owner_sub, str(deck_id), kind, json.dumps(changes), client, int(time.time())),
        )
        return str(row[0]) if row else None

    def restart_expiry(self, proposal_id: str, owner_sub: str, expires_at: int) -> bool:
        with self.tx() as c:
            return (
                c.execute(
                    "UPDATE proposals SET expires_at = ? "
                    "WHERE id = ? AND owner_sub = ? AND state = 'pending'",
                    (int(expires_at), proposal_id, owner_sub),
                ).rowcount
                == 1
            )

    def needs_look_since(self, proposal_id: str) -> int | None:
        row = self._one(
            "SELECT status_at FROM proposals WHERE id = ? AND state = 'pending' AND expires_at >= ? "
            "AND status = 'needs_look'",
            (proposal_id, int(time.time())),
        )
        return int(row[0] or 0) or None if row else None

    def proposal_board_numbers(self, owner_sub: str, ids: list[str]) -> dict[str, int | None]:
        ids = [str(i) for i in ids][:500]
        if not ids:
            return {}
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, board_no FROM proposals WHERE owner_sub = ? AND id IN ({_marks(ids)})",
                (owner_sub, *ids),
            ).fetchall()
        return {str(r[0]): r[1] for r in rows}

    def finish_proposal(
        self,
        proposal_id: str,
        *,
        state: str,
        snapshot_id: str | None = None,
        result: dict[str, Any] | None = None,
        deck_id: str | None = None,
    ) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE proposals SET state = ?, "
                "applied_at = CASE WHEN ? = 'applying' OR (? = 'failed' AND ? = 'interrupted') "
                "THEN applied_at ELSE ? END, "
                "snapshot_id = COALESCE(?, snapshot_id), "
                "result_json = CASE WHEN ? = 'pending' AND ? IS NOT NULL THEN json_patch(?, json_object("
                "'no_backup_copy', CASE WHEN json_extract(result_json, '$.no_backup_copy') "
                "THEN json('true') END)) "
                "ELSE COALESCE(?, result_json) END, deck_id = COALESCE(?, deck_id) WHERE id = ?",
                (
                    state,
                    state,
                    state,
                    str((result or {}).get("error") or "") if isinstance(result, dict) else "",
                    int(time.time()) if state == "applied" else None,
                    snapshot_id,
                    state,
                    json.dumps(result) if result is not None else None,
                    json.dumps(result) if result is not None else None,
                    json.dumps(result) if result is not None else None,
                    deck_id,
                    proposal_id,
                ),
            )
        if state not in ("pending", "applying"):
            self.settle_risks([proposal_id])

    def save_snapshot(
        self,
        snapshot_id: str,
        *,
        owner_sub: str,
        deck_id: str,
        proposal_id: str | None,
        fingerprint: str,
        deck: dict[str, Any],
        while_applying: bool = False,
        only_member: bool = False,
    ) -> bool:
        name, count, owner_id = snapshot_summary(deck)
        values = (
            snapshot_id,
            owner_sub,
            deck_id,
            proposal_id,
            int(time.time()),
            fingerprint,
            json.dumps(deck),
            name,
            count,
            owner_id,
            owner_sub,
        )
        sql = """INSERT INTO snapshots (id, owner_sub, deck_id, proposal_id, taken_at, fingerprint,
                 deck_json, deck_name, card_count, deck_owner_id, archidekt_user_id)
                 SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                        (SELECT archidekt_user_id FROM archidekt_links WHERE sub = ? AND status = 'active')"""
        if while_applying:
            sql += """ WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)
                       AND EXISTS (SELECT 1 FROM proposals WHERE id = ? AND owner_sub = ?
                                   AND state = 'applying')"""
            values += (owner_sub, proposal_id, owner_sub)
        elif only_member:
            sql += " WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)"
            values += (owner_sub,)
        with self.tx() as c:
            return c.execute(sql, values).rowcount == 1

    def page_session_snapshot(
        self, owner_sub: str, deck_id: str, *, now: int | None = None
    ) -> dict[str, Any] | None:
        since = int(time.time() if now is None else now) - PAGE_SESSION_SECONDS
        kinds = ",".join("?" * len(PAGE_SESSION_KINDS))
        row = self._one(
            "SELECT s.id, json_extract(p.result_json, '$.after_fingerprint') FROM snapshots s "
            "JOIN proposals p ON p.owner_sub = s.owner_sub AND p.snapshot_id = s.id "
            "WHERE s.owner_sub = ? AND s.deck_id = ? AND p.state = 'applied' "
            f"AND p.created_by_client = '__browser__' AND p.kind IN ({kinds}) AND p.applied_at >= ? "
            "AND s.id = (SELECT id FROM snapshots WHERE owner_sub = ? AND deck_id = ? "
            "ORDER BY taken_at DESC, rowid DESC LIMIT 1) "
            "ORDER BY p.applied_at DESC, p.rowid DESC LIMIT 1",
            (owner_sub, str(deck_id), *PAGE_SESSION_KINDS, since, owner_sub, str(deck_id)),
        )
        if not row or not row[1]:
            return None
        return {"snapshot_id": str(row[0]), "after_fingerprint": str(row[1])}

    def page_session(
        self, owner_sub: str, snapshot_id: str, *, told_saved: bool = False
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, kind, diff_text, applied_at, created_at FROM proposals "
                "WHERE owner_sub = ? AND snapshot_id = ? "
                "AND (state = 'applied' OR (? AND json_extract(result_json, '$.told_saved'))) "
                "AND created_by_client = '__browser__' AND kind IN ('edit', 'details', 'categories') "
                "ORDER BY created_at, rowid",
                (owner_sub, snapshot_id, told_saved),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_snapshots(
        self,
        owner_sub: str,
        limit: int = 20,
        *,
        deck_id: str | None = None,
        search: str | None = None,
        since: int | None = None,
        until: int | None = None,
        offset: int = 0,
        oldest_first: bool = False,
    ) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, deck_id, proposal_id, taken_at, deck_name, card_count, deck_owner_id, "
            "archidekt_user_id, backup_deck_id, backup_url, "
            "(SELECT 1 FROM proposals p WHERE p.id = snapshots.proposal_id "
            "AND p.owner_sub = snapshots.owner_sub AND (p.state IN ('pending', 'expired', 'rejected') "
            "OR (p.snapshot_id IS NOT NULL AND p.snapshot_id != snapshots.id))) AS stopped_attempt "
            "FROM snapshots WHERE owner_sub = ?"
        )
        args: list[Any] = [owner_sub]
        if deck_id:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        if search:
            sql += " AND deck_name LIKE ? ESCAPE '\\'"
            args.append(_like(search))
        if since is not None:
            sql += " AND taken_at >= ?"
            args.append(int(since))
        if until is not None:
            sql += " AND taken_at < ?"
            args.append(int(until))
        order = "ASC" if oldest_first else "DESC"
        sql += f" ORDER BY taken_at {order}, rowid {order} LIMIT ? OFFSET ?"
        args += [min(max(0, int(limit)), 10**9), min(max(0, int(offset)), 10**12)]
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [
            {
                "snapshot_id": r["id"],
                "deck_id": r["deck_id"],
                "deck_name": r["deck_name"] or "",
                "proposal_id": r["proposal_id"],
                "taken_at": r["taken_at"],
                "backup_deck_id": r["backup_deck_id"],
                "backup_url": r["backup_url"],
                "account_id": r["deck_owner_id"],
                "linked_account_id": r["archidekt_user_id"],
                "card_count": r["card_count"],
                **({"stopped_attempt": True} if r["stopped_attempt"] else {}),
            }
            for r in rows
        ]

    def backup_copies(self, owner_sub: str) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, deck_id, taken_at, backup_deck_id FROM snapshots "
                "WHERE owner_sub = ? AND backup_deck_id IS NOT NULL ORDER BY taken_at",
                (owner_sub,),
            ).fetchall()
        return {
            str(r["backup_deck_id"]): {
                "deck_id": r["deck_id"],
                "snapshot_id": r["id"],
                "taken_at": r["taken_at"],
            }
            for r in rows
        }

    def set_snapshot_backup(
        self, snapshot_id: str, *, backup_deck_id: str, backup_url: str, made: dict[str, Any] | None = None
    ) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE snapshots SET backup_deck_id = ?, backup_url = ? WHERE id = ?",
                (backup_deck_id, backup_url, snapshot_id),
            )
            if made is not None:
                c.execute(
                    "INSERT OR REPLACE INTO job_runs (name, day, at, detail_json) VALUES (?, ?, ?, ?)",
                    (
                        BACKUP_MADE_JOB + str(backup_deck_id),
                        self._since_day(0),
                        int(time.time()),
                        json.dumps(made),
                    ),
                )

    def clear_snapshot_backup(self, snapshot_id: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE snapshots SET backup_deck_id = NULL, backup_url = NULL WHERE id = ?", (snapshot_id,)
            )

    def clear_backup_everywhere(self, owner_sub: str, backup_deck_id: str) -> int:
        with self.tx() as c:
            n = c.execute(
                "UPDATE snapshots SET backup_deck_id = NULL, backup_url = NULL "
                "WHERE owner_sub = ? AND backup_deck_id = ?",
                (owner_sub, str(backup_deck_id)),
            ).rowcount
            c.execute("DELETE FROM job_runs WHERE name = ?", (BACKUP_MADE_JOB + str(backup_deck_id),))
        return n

    def backup_users(self, owner_sub: str, backup_deck_id: str) -> int:
        row = self._one(
            "SELECT COUNT(*) AS n FROM snapshots WHERE owner_sub = ? AND backup_deck_id = ?",
            (owner_sub, str(backup_deck_id)),
        )
        return int(row["n"]) if row else 0

    def deck_backup_copies(self, owner_sub: str, deck_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT backup_deck_id, MAX(backup_url) AS backup_url, MIN(taken_at) AS made_at,
                          (SELECT s2.id FROM snapshots s2
                           WHERE s2.owner_sub = s.owner_sub AND s2.deck_id = s.deck_id
                             AND s2.backup_deck_id = s.backup_deck_id
                           ORDER BY s2.taken_at, s2.rowid LIMIT 1) AS snapshot_id
                   FROM snapshots s WHERE owner_sub = ? AND deck_id = ? AND backup_deck_id IS NOT NULL
                   GROUP BY backup_deck_id ORDER BY made_at DESC, backup_deck_id DESC""",
                (owner_sub, str(deck_id)),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_backup_made(self, backup_deck_id: str, record: dict[str, Any]) -> None:
        now = int(time.time())
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO job_runs (name, day, at, detail_json) VALUES (?, ?, ?, ?)",
                (BACKUP_MADE_JOB + str(backup_deck_id), self._since_day(0), now, json.dumps(record)),
            )

    def record_backup_folder(self, sub: str, folder_id: str | int) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO job_runs (name, day, at, detail_json) VALUES (?, ?, ?, ?)",
                (f"{BACKUP_FOLDER_JOB}{sub}:{int(folder_id)}", self._since_day(0), int(time.time()), "{}"),
            )

    def backup_folder_ids(self, sub: str) -> set[int]:
        prefix = f"{BACKUP_FOLDER_JOB}{sub}:"
        with self._lock:
            names = self._conn.execute(
                "SELECT substr(name, ?) FROM job_runs WHERE substr(name, 1, ?) = ?",
                (len(prefix) + 1, len(prefix), prefix),
            ).fetchall()
            made = self._conn.execute(
                """SELECT folder_id FROM (
                       SELECT CASE WHEN json_valid(detail_json)
                                   THEN json_extract(detail_json, '$.folder_id') END AS folder_id,
                              CASE WHEN json_valid(detail_json)
                                   THEN json_extract(detail_json, '$.sub') END AS sub
                       FROM job_runs WHERE substr(name, 1, ?) = ?)
                   WHERE sub = ?""",
                (len(BACKUP_MADE_JOB), BACKUP_MADE_JOB, sub),
            ).fetchall()
        out: set[int] = set()
        for (v,) in [*names, *made]:
            try:
                out.add(int(v))
            except (TypeError, ValueError):
                continue
        return out

    def backup_made(self, backup_deck_id: str) -> dict[str, Any] | None:
        row = self._one(
            "SELECT detail_json FROM job_runs WHERE name = ?", (BACKUP_MADE_JOB + str(backup_deck_id),)
        )
        if row is None or not row["detail_json"]:
            return None
        try:
            out = json.loads(row["detail_json"])
        except ValueError:
            return None
        return out if isinstance(out, dict) else None

    _BACKUP_DELETE_COLUMNS = (
        "snapshot_id, sub, archidekt_user_id, backup_deck_id, deck_id, proposal_id, due_at, attempts, "
        "queued_at, expect_json"
    )

    @staticmethod
    def _backup_delete_row(r: sqlite3.Row) -> dict[str, Any]:
        d: dict[str, Any] = {
            "sub": r["sub"],
            "snapshot_id": r["snapshot_id"],
            "backup_deck_id": r["backup_deck_id"],
            "deck_id": r["deck_id"],
            "proposal_id": r["proposal_id"],
            "attempts": r["attempts"],
            "queued_at": r["queued_at"],
            "archidekt_user_id": r["archidekt_user_id"],
        }
        if r["expect_json"]:
            d["expect"] = json.loads(r["expect_json"])
        d["due"] = r["due_at"]
        return d

    def queue_backup_delete(
        self,
        snapshot_id: str,
        *,
        sub: str,
        backup_deck_id: str,
        deck_id: str,
        proposal_id: str | None,
        due: int,
        expect: dict[str, Any] | None = None,
    ) -> None:
        with self.tx() as c:
            if not _is_member(c, sub):
                return
            c.execute(
                f"""INSERT OR REPLACE INTO backup_deletes ({self._BACKUP_DELETE_COLUMNS})
                   VALUES (?, ?, (SELECT archidekt_user_id FROM archidekt_links
                                  WHERE sub = ? AND status = 'active'), ?, ?, ?, ?, 0, ?, ?)""",
                (
                    snapshot_id,
                    sub,
                    sub,
                    str(backup_deck_id),
                    str(deck_id),
                    proposal_id,
                    int(due),
                    int(time.time()),
                    json.dumps(expect) if expect else None,
                ),
            )

    def next_backup_delete(self, now: int) -> dict[str, Any] | None:
        row = self._one(
            f"SELECT {self._BACKUP_DELETE_COLUMNS} FROM backup_deletes WHERE due_at <= ? "
            "ORDER BY due_at, snapshot_id LIMIT 1",
            (int(now),),
        )
        return self._backup_delete_row(row) if row else None

    def queued_backup_deletes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {self._BACKUP_DELETE_COLUMNS} FROM backup_deletes ORDER BY due_at, snapshot_id"
            ).fetchall()
        return [self._backup_delete_row(r) for r in rows]

    def reschedule_backup_delete(self, snapshot_id: str, *, due: int, attempts: int) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE backup_deletes SET due_at = ?, attempts = ? WHERE snapshot_id = ?",
                (int(due), int(attempts), snapshot_id),
            )

    def backup_delete_queued(self, snapshot_id: str) -> bool:
        return self._one("SELECT 1 FROM backup_deletes WHERE snapshot_id = ?", (snapshot_id,)) is not None

    def backup_copy_queued(self, owner_sub: str, backup_deck_id: str) -> bool:
        return (
            self._one(
                "SELECT 1 FROM backup_deletes WHERE sub = ? AND backup_deck_id = ?",
                (owner_sub, str(backup_deck_id)),
            )
            is not None
        )

    def drop_backup_delete(self, snapshot_id: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM backup_deletes WHERE snapshot_id = ?", (snapshot_id,))

    def edit_proposal_result(
        self, proposal_id: str, owner_sub: str, edit: Callable[[Any], dict[str, Any] | None]
    ) -> bool:
        with self.tx() as c:
            row = c.execute(
                "SELECT result_json FROM proposals WHERE id = ? AND owner_sub = ?", (proposal_id, owner_sub)
            ).fetchone()
            if row is None:
                return False
            new = edit(json.loads(row["result_json"]) if row["result_json"] else None)
            if new is None:
                return False
            c.execute("UPDATE proposals SET result_json = ? WHERE id = ?", (json.dumps(new), proposal_id))
            return True

    def snapshot_held(self, snapshot_id: str, owner_sub: str) -> str | None:
        with self._lock:
            return self._snapshot_held(self._conn, snapshot_id, owner_sub)

    @staticmethod
    def _snapshot_held(c: sqlite3.Connection, snapshot_id: str, owner_sub: str) -> str | None:
        if c.execute(
            "SELECT 1 FROM proposals WHERE owner_sub = ? AND kind = 'restore' AND state IN ('pending', "
            "'applying') AND json_extract(changes_json, '$.snapshot_id') = ? LIMIT 1",
            (owner_sub, snapshot_id),
        ).fetchone():
            return SNAPSHOT_HELD_RESTORE
        if (
            c.execute("SELECT 1 FROM backup_deletes WHERE snapshot_id = ? LIMIT 1", (snapshot_id,)).fetchone()
            or c.execute(
                "SELECT 1 FROM snapshots s WHERE s.id = ? AND s.owner_sub = ? AND "
                "s.backup_deck_id IS NOT NULL AND s.id = (SELECT s2.id FROM snapshots s2 WHERE "
                "s2.owner_sub = s.owner_sub AND s2.deck_id = s.deck_id AND "
                "s2.backup_deck_id = s.backup_deck_id ORDER BY s2.taken_at, s2.rowid LIMIT 1) AND "
                "EXISTS (SELECT 1 FROM job_runs j WHERE j.name = ? || s.backup_deck_id AND "
                "coalesce(json_extract(j.detail_json, '$.kept'), 0) != 1)",
                (snapshot_id, owner_sub, BACKUP_MADE_JOB),
            ).fetchone()
        ):
            return SNAPSHOT_HELD_BACKUP
        return None

    def delete_snapshot(self, snapshot_id: str, owner_sub: str) -> bool:
        with self.tx() as c:
            if self._snapshot_held(c, snapshot_id, owner_sub):
                return False
            return (
                c.execute(
                    "DELETE FROM snapshots WHERE id = ? AND owner_sub = ?", (snapshot_id, owner_sub)
                ).rowcount
                > 0
            )

    def has_snapshot(self, snapshot_id: str, owner_sub: str) -> bool:
        return (
            self._one("SELECT 1 FROM snapshots WHERE id = ? AND owner_sub = ?", (snapshot_id, owner_sub))
            is not None
        )

    def get_snapshot(self, snapshot_id: str, owner_sub: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM snapshots WHERE id = ? AND owner_sub = ?", (snapshot_id, owner_sub))
        if row is None:
            return None
        d = dict(row)
        d["deck"] = json.loads(d.pop("deck_json"))
        return d

    def save_deck_cover(
        self, deck_id: str, scryfall_uid: str, card_name: str = "", *, owner_sub: str | None = None
    ) -> None:
        with self.tx() as c:
            if owner_sub is not None and not _is_member(c, owner_sub):
                return
            c.execute(
                "INSERT INTO deck_covers (deck_id, scryfall_uid, card_name, updated_at, owner_sub) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(deck_id) DO UPDATE SET scryfall_uid = excluded.scryfall_uid, "
                "card_name = excluded.card_name, updated_at = excluded.updated_at, "
                "owner_sub = COALESCE(excluded.owner_sub, deck_covers.owner_sub)",
                (str(deck_id), scryfall_uid, card_name[:200], int(time.time()), owner_sub),
            )

    def deck_covers(self, deck_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not deck_ids:
            return {}
        ids = [str(d) for d in deck_ids][:500]
        marks = ",".join("?" * len(ids))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT deck_id, scryfall_uid, card_name FROM deck_covers WHERE deck_id IN ({marks})", ids
            ).fetchall()
        return {r["deck_id"]: {"scryfall_uid": r["scryfall_uid"], "card_name": r["card_name"]} for r in rows}

    def backup_to(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        mem = sqlite3.connect(":memory:")
        try:
            if str(self.path) == ":memory:":
                with self._lock:
                    self._conn.backup(mem)
            else:
                source = sqlite3.connect(str(self.path))
                try:
                    source.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
                    source.backup(mem)
                finally:
                    source.close()
            mem.execute("PRAGMA secure_delete=ON")
            mem.execute(
                "UPDATE archidekt_links SET secret_enc = '', status = 'revoked' WHERE secret_enc != ''"
            )
            mem.execute("UPDATE idp_grants SET refresh_enc = '', access_enc = ''")
            mem.execute("UPDATE notify_prefs SET ntfy_topic = NULL WHERE ntfy_topic IS NOT NULL")
            mem.commit()
            mem.execute("VACUUM")
            target = sqlite3.connect(str(dest))
            try:
                mem.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
                result = target.execute("PRAGMA quick_check").fetchone()[0]
                if result != "ok":
                    raise RuntimeError(f"backup copy failed its integrity check: {result}")
            finally:
                target.close()
        finally:
            mem.close()

    def size_bytes(self) -> int | None:
        if str(self.path) == ":memory:":
            return None
        total = 0
        for suffix in ("", "-wal"):
            try:
                total += Path(f"{self.path}{suffix}").stat().st_size
            except OSError:
                pass
        return total

    def stored_settings(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
        out: dict[str, Any] = {}
        for r in rows:
            try:
                out[str(r["key"])] = json.loads(r["value_json"])
            except ValueError:
                continue
        return out

    def save_setting(self, key: str, value: Any, *, by: str | None) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO settings (key, value_json, updated_at, updated_by) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, "
                "updated_at = excluded.updated_at, updated_by = excluded.updated_by",
                (key, json.dumps(value), int(time.time()), by),
            )

    def clear_setting(self, key: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM settings WHERE key = ?", (key,)).rowcount > 0

    def setting_changes(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT key, updated_at, updated_by FROM settings").fetchall()
        return {str(r["key"]): {"updated_at": r["updated_at"], "updated_by": r["updated_by"]} for r in rows}

    def get_prefs(self, sub: str) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT name, value_json FROM account_prefs WHERE sub = ?", (sub,)
            ).fetchall()
        out: dict[str, Any] = {}
        for r in rows:
            try:
                out[str(r["name"])] = json.loads(r["value_json"])
            except ValueError:
                continue
        return out

    def get_pref(self, sub: str, name: str, default: Any = None) -> Any:
        row = self._one("SELECT value_json FROM account_prefs WHERE sub = ? AND name = ?", (sub, name))
        if row is None:
            return default
        try:
            return json.loads(row["value_json"])
        except ValueError:
            return default

    def add_gateway_alert(
        self,
        sub: str,
        event: str,
        title: str,
        message: str,
        path: str,
        *,
        keep: int = 200,
        kind: str = "",
        subject: str = "",
        ukey: str | None = None,
        seen: bool = False,
    ) -> int | None:
        now = int(time.time())
        with self.tx() as c:
            if not _is_member(c, sub):
                return None
            if (
                ukey is not None
                and c.execute(
                    "SELECT 1 FROM gateway_alerts WHERE sub = ? AND ukey = ?", (sub, ukey[:120])
                ).fetchone()
            ):
                return None
            cur = c.execute(
                "INSERT INTO gateway_alerts (sub, event, title, message, path, created_at, kind, subject, "
                "ukey, seen_at, read_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sub,
                    event[:32],
                    title[:120],
                    message[:1000],
                    path[:500],
                    now,
                    (kind or _EVENT_KINDS.get(event, event))[:32],
                    subject[:200],
                    None if ukey is None else ukey[:120],
                    now if seen else None,
                    now if seen else None,
                ),
            )
            new_id = int(cur.lastrowid or 0)
            self._prune_alerts(c, sub, max(1, keep), now)
        return new_id

    @staticmethod
    def _prune_alerts(c: sqlite3.Connection, sub: str, keep: int, now: int) -> None:
        old = c.execute(
            "SELECT id, kind FROM gateway_alerts WHERE sub = ? AND dismissed_at IS NULL AND id NOT IN "
            "(SELECT id FROM gateway_alerts WHERE sub = ? AND dismissed_at IS NULL ORDER BY id DESC LIMIT ?)",
            (sub, sub, keep),
        ).fetchall()
        for row in old:
            if row["kind"] == "archidekt":
                c.execute(
                    "UPDATE gateway_alerts SET dismissed_at = ?, title = '', message = '' WHERE id = ?",
                    (now, row["id"]),
                )
            else:
                c.execute("DELETE FROM gateway_alerts WHERE id = ?", (row["id"],))
        cutoff = now - DISMISSED_DAYS * 86400
        c.execute(
            "DELETE FROM gateway_alerts WHERE sub = ? AND kind != 'archidekt' AND dismissed_at < ?",
            (sub, cutoff),
        )
        c.execute(
            "UPDATE gateway_alerts SET title = '', message = '' WHERE sub = ? AND kind = 'archidekt' "
            "AND dismissed_at < ? AND title != ''",
            (sub, cutoff),
        )
        c.execute(
            "DELETE FROM gateway_alerts WHERE sub = ? AND kind = 'archidekt' AND dismissed_at IS NOT NULL "
            "AND id NOT IN (SELECT id FROM gateway_alerts WHERE sub = ? AND kind = 'archidekt' "
            "AND dismissed_at IS NOT NULL ORDER BY id DESC LIMIT ?)",
            (sub, sub, ARCHIDEKT_TOMBSTONES),
        )

    def gateway_alerts(
        self,
        sub: str,
        *,
        events: tuple[str, ...] | None = None,
        kinds: tuple[str, ...] | None = None,
        dismissed: bool = False,
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, event, kind, title, subject, message, path, created_at, seen_at, read_at, "
                "dismissed_at, ukey FROM gateway_alerts WHERE sub = ? AND dismissed_at IS "
                + ("NOT NULL" if dismissed else "NULL")
                + " ORDER BY id DESC",
                (sub,),
            ).fetchall()
        out = [dict(r) for r in rows]
        if events is not None:
            out = [r for r in out if r["event"] in events]
        if kinds is not None:
            out = [r for r in out if r["kind"] in kinds]
        return out

    def gateway_alert(self, sub: str, alert_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT id, event, kind, title, subject, message, path, created_at, seen_at, read_at, "
                "dismissed_at, ukey FROM gateway_alerts WHERE sub = ? AND id = ?",
                (sub, int(alert_id)),
            ).fetchone()
        return None if row is None else dict(row)

    def alert_owner(self, alert_id: int) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT sub FROM gateway_alerts WHERE id = ?", (int(alert_id),)
            ).fetchone()
        return None if row is None else row["sub"]

    def unseen_gateway_alerts(self, sub: str, *, events: tuple[str, ...] | None = None) -> int:
        return sum(1 for r in self.gateway_alerts(sub, events=events) if r["seen_at"] is None)

    def mark_gateway_alerts_seen(self, sub: str) -> None:
        with self.tx() as c:
            c.execute(
                "UPDATE gateway_alerts SET seen_at = ? WHERE sub = ? AND seen_at IS NULL",
                (int(time.time()), sub),
            )

    def _alert_ids(
        self, c: sqlite3.Connection, sub: str, ids: list[int] | None, where: str, *, upto: int | None = None
    ) -> list[int]:
        q = f"SELECT id FROM gateway_alerts WHERE sub = ? AND id <= ? AND {where}"
        args: list[Any] = [sub, NEWEST_ID if upto is None else int(upto)]
        if ids is not None:
            ids = [int(i) for i in ids][:500]
            if not ids:
                return []
            q += f" AND id IN ({','.join('?' * len(ids))})"
            args += ids
        return [r["id"] for r in c.execute(q, args).fetchall()]

    def set_gateway_alerts_read(
        self, sub: str, ids: list[int] | None, *, read: bool = True, upto: int | None = None
    ) -> list[int]:
        now = int(time.time())
        with self.tx() as c:
            if read:
                changed = self._alert_ids(c, sub, ids, "read_at IS NULL AND dismissed_at IS NULL", upto=upto)
                for i in changed:
                    c.execute(
                        "UPDATE gateway_alerts SET read_at = ?, seen_at = COALESCE(seen_at, ?) WHERE id = ?",
                        (now, now, i),
                    )
            else:
                changed = self._alert_ids(c, sub, ids, "read_at IS NOT NULL AND dismissed_at IS NULL")
                for i in changed:
                    c.execute("UPDATE gateway_alerts SET read_at = NULL WHERE id = ?", (i,))
        return changed

    def dismiss_gateway_alerts(
        self, sub: str, ids: list[int] | None, *, undo: bool = False, upto: int | None = None
    ) -> list[int]:
        now = int(time.time())
        with self.tx() as c:
            if undo:
                if ids is None:
                    return []
                changed = self._alert_ids(c, sub, ids, "dismissed_at IS NOT NULL AND title != ''")
                for i in changed:
                    c.execute(
                        "UPDATE gateway_alerts SET dismissed_at = NULL, "
                        "read_at = CASE WHEN read_at = dismissed_at THEN NULL ELSE read_at END WHERE id = ?",
                        (i,),
                    )
            else:
                changed = self._alert_ids(c, sub, ids, "dismissed_at IS NULL", upto=upto)
                for i in changed:
                    c.execute(
                        "UPDATE gateway_alerts SET dismissed_at = ?, "
                        "read_at = CASE WHEN read_at IS NULL THEN ? ELSE MIN(read_at, ?) END, "
                        "seen_at = COALESCE(seen_at, ?) WHERE id = ?",
                        (now, now, now - 1, now, i),
                    )
        return changed

    def set_pref(
        self, sub: str, name: str, value: Any, *, keep_newest: tuple[str, int] | None = None
    ) -> bool:
        name = str(name)
        raw = json.dumps(value, separators=(",", ":"))
        if not name or len(name) > MAX_PREF_NAME or len(raw.encode("utf-8")) > MAX_PREF_BYTES:
            return False
        with self.tx() as c:
            if not _is_member(c, sub):
                return False
            known = c.execute(
                "SELECT 1 FROM account_prefs WHERE sub = ? AND name = ?", (sub, name)
            ).fetchone()
            if known is None and keep_newest is not None and name.startswith(keep_newest[0]):
                prefix, n = keep_newest
                c.execute(
                    "DELETE FROM account_prefs WHERE sub = ? AND rowid IN (SELECT rowid FROM account_prefs "
                    "WHERE sub = ? AND name LIKE ? ESCAPE '\\' ORDER BY updated_at DESC, rowid DESC "
                    "LIMIT -1 OFFSET ?)",
                    (sub, sub, _like_prefix(prefix), max(0, n - 1)),
                )
            if known is None:
                (count,) = c.execute("SELECT COUNT(*) FROM account_prefs WHERE sub = ?", (sub,)).fetchone()
                if count >= MAX_PREFS_PER_ACCOUNT:
                    return False
            c.execute(
                "INSERT INTO account_prefs (sub, name, value_json, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(sub, name) DO UPDATE SET value_json = excluded.value_json, "
                "updated_at = excluded.updated_at",
                (sub, name, raw, int(time.time())),
            )
        return True

    def delete_prefs(self, sub: str, *, names: Iterable[str] = (), prefixes: Iterable[str] = ()) -> int:
        names, prefixes = list(names), list(prefixes)
        where = ["name = ?"] * len(names) + ["name LIKE ? ESCAPE '\\'"] * len(prefixes)
        if not where:
            return 0
        with self.tx() as c:
            return c.execute(
                f"DELETE FROM account_prefs WHERE sub = ? AND ({' OR '.join(where)})",
                (sub, *names, *(_like_prefix(p) for p in prefixes)),
            ).rowcount

    def delete_pref(self, sub: str, name: str) -> bool:
        with self.tx() as c:
            return c.execute("DELETE FROM account_prefs WHERE sub = ? AND name = ?", (sub, name)).rowcount > 0

    def get_card_models(self, keys: list[str], sub: str) -> list[dict[str, Any]]:
        wanted = list(dict.fromkeys(str(k) for k in keys if k))
        out: list[dict[str, Any]] = []
        for i in range(0, len(wanted), _CARD_MODEL_BATCH):
            part = wanted[i : i + _CARD_MODEL_BATCH]
            with self._lock:
                rows = self._conn.execute(
                    "SELECT card_key, name, model_json, sim_version, oracle_hash, added_by, added_at, "
                    f"updated_at FROM card_models WHERE added_by = ? AND card_key IN ({_marks(part)})",
                    [sub, *part],
                ).fetchall()
            out += [dict(r) for r in rows]
        return out

    def put_card_model(
        self,
        card_key: str,
        name: str,
        model_json: str,
        sub: str,
        now: int,
        *,
        sim_version: str | None = None,
        oracle_hash: str | None = None,
        most: int | None = None,
    ) -> bool:
        if not card_key or not sub:
            raise ValueError("a card model needs a card key and a member")
        if len(model_json.encode("utf-8")) > MAX_CARD_MODEL_BYTES:
            raise ValueError(f"a card model is at most {MAX_CARD_MODEL_BYTES} bytes")
        with self.tx() as c:
            row = c.execute(
                "SELECT 1 FROM card_models WHERE card_key = ? AND added_by = ?", (card_key, sub)
            ).fetchone()
            if row is None and most is not None:
                (have,) = c.execute("SELECT COUNT(*) FROM card_models WHERE added_by = ?", (sub,)).fetchone()
                if have >= most:
                    raise CardModelRefused("most")
            if row is None:
                c.execute(
                    "INSERT INTO card_models (card_key, name, model_json, sim_version, oracle_hash, "
                    "added_by, added_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (card_key, name, model_json, sim_version, oracle_hash, sub, int(now), int(now)),
                )
                return True
            c.execute(
                "UPDATE card_models SET name = ?, model_json = ?, sim_version = ?, oracle_hash = ?, "
                "updated_at = ? WHERE card_key = ? AND added_by = ?",
                (name, model_json, sim_version, oracle_hash, int(now), card_key, sub),
            )
            return False

    def delete_card_model(self, card_key: str, sub: str) -> bool:
        with self.tx() as c:
            return (
                c.execute(
                    "DELETE FROM card_models WHERE card_key = ? AND added_by = ?", (card_key, sub)
                ).rowcount
                > 0
            )

    def admin_delete_card_model(self, card_key: str, added_by: str, *, by: str) -> bool:
        with self.tx() as c:
            row = c.execute(
                "SELECT name, added_by FROM card_models WHERE card_key = ? AND added_by = ?",
                (card_key, added_by),
            ).fetchone()
            if row is None:
                return False
            c.execute("DELETE FROM card_models WHERE card_key = ? AND added_by = ?", (card_key, added_by))
        self.audit(
            "card_model_removed",
            sub=by,
            detail={"card": str(row["name"]), "card_key": card_key, "added_by": str(row["added_by"])},
        )
        return True

    def list_card_models(self, *, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT card_key, name, added_by, added_at, updated_at, "
                "length(CAST(model_json AS BLOB)) AS size FROM card_models "
                "ORDER BY updated_at DESC, card_key, added_by LIMIT ? OFFSET ?",
                (min(max(0, int(limit)), 10**9), min(max(0, int(offset)), 10**12)),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_all_card_models(self) -> int:
        row = self._one("SELECT COUNT(*) AS n FROM card_models", ())
        return int(row["n"]) if row else 0

    def card_models_of(self, sub: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT card_key, name, added_at, updated_at FROM card_models WHERE added_by = ? "
                "ORDER BY updated_at DESC, name COLLATE NOCASE",
                (sub,),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_card_models(self, sub: str) -> int:
        row = self._one("SELECT COUNT(*) AS n FROM card_models WHERE added_by = ?", (sub,))
        return int(row["n"]) if row else 0
