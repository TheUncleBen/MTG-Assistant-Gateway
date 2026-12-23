import json
import re
import sqlite3
import sys
from pathlib import Path

RELEASES = {"0.7.46": "e87a0af", "0.7.47": "9b12087"}
USAGE = (
    "Writes tests/fixtures/upgrade/db-v<version>.sql with made-up data only, from a released version's "
    "own code (0.7.46 = commit e87a0af, 0.7.47 = commit 9b12087). From the repository root: "
    "git worktree add /tmp/v0747 9b12087 && "
    "PYTHONPATH=/tmp/v0747/src python tests/fixtures/upgrade/make_db_released.py 0.7.47 /tmp/v0747.sqlite. "
    "The released Database creates every table and its own methods add two members, two settings, "
    "an alert, a preference, an approval mode and a card model; then every table is filled to two "
    "rows of made-up values that meet its keys, links and allowed values."
)
NOW = 4_000_000_000
MEMBERS = ("member-1", "admin-1")
SUB_COLUMNS = ("sub", "owner_sub", "member_sub", "user_sub", "created_by", "updated_by")
JSON_COLUMNS = ("data", "deck", "info", "record", "payload")
TIME_ENDINGS = ("_at", "_until", "at", "time", "ts")


def seed(db) -> None:  # noqa: ANN001
    db.upsert_user(
        "member-1",
        email="member1@example.invalid",
        name="Test Member",
        preferred_username="member1",
        groups=["THG-MTG-MCP-Users"],
    )
    db.upsert_user(
        "admin-1",
        email="admin1@example.invalid",
        name="Test Admin",
        preferred_username="admin1",
        groups=["THG-MTG-MCP-Admins"],
    )
    db.save_setting("auto_apply_max_rows", 7, by="admin-1")
    db.save_setting("proposal_expiry_days", 3, by="admin-1")
    db.add_gateway_alert("member-1", "price", "Price alert", "Sol Ring went down", "/watchlist")
    db.set_pref("member-1", "deck_view", "stacks")
    db.set_approval_mode("member-1", "semi")
    db.put_card_model("sol-ring", "Sol Ring", json.dumps({"note": "mana rock"}), "member-1", NOW)


def made_up(c: sqlite3.Connection, table: str, i: int) -> tuple[list[str], list[object]]:
    cols = c.execute(f"PRAGMA table_info({table})").fetchall()
    links = {r[3]: (r[2], r[4]) for r in c.execute(f"PRAGMA foreign_key_list({table})")}
    sql = c.execute("SELECT sql FROM sqlite_master WHERE name = ?", (table,)).fetchone()[0]
    allowed = {m.group(1): m.group(2) for m in re.finditer(r"(\w+)\s+IN\s*\('([^']*)'", sql)}
    one_int_key = len([x for x in cols if x[5]]) == 1
    names: list[str] = []
    values: list[object] = []
    for _cid, name, typ, _notnull, default, pk in cols:
        kind = typ.upper()
        if pk and kind == "INTEGER" and one_int_key:
            continue
        if name in links:
            parent, column = links[name]
            row = c.execute(f"SELECT {column} FROM {parent} LIMIT 1 OFFSET ?", (i,)).fetchone()
            row = row or c.execute(f"SELECT {column} FROM {parent} LIMIT 1").fetchone()
            if row is None:
                raise LookupError(parent)
            value: object = row[0]
        elif name in SUB_COLUMNS:
            value = MEMBERS[i % 2]
        elif default is not None and default.startswith("'"):
            value = default.strip("'")
        elif name in allowed:
            value = allowed[name]
        elif name.endswith("_json") or name in JSON_COLUMNS:
            value = json.dumps({"made_up": f"{table}.{name}.{i}"})
        elif "INT" in kind or "REAL" in kind:
            value = NOW + i if name.endswith(TIME_ENDINGS) else i + 1
        elif "BLOB" in kind:
            value = b"\x00\x01"
        else:
            value = f"test-{table}-{name}-{i}"
        names.append(name)
        values.append(value)
    return names, values


def fill(c: sqlite3.Connection) -> None:
    query = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    tables = [r[0] for r in c.execute(query)]
    pending = tables
    for _round in range(len(tables)):
        left = []
        for table in pending:
            have = c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            try:
                for i in range(have, 2):
                    names, values = made_up(c, table, i)
                    marks = ",".join("?" * len(values))
                    c.execute(f"INSERT INTO {table} ({','.join(names)}) VALUES ({marks})", values)
            except LookupError:
                left.append(table)
        c.commit()
        pending = left
        if not pending:
            return
    raise SystemExit(f"tables left empty: {pending}")


def main(argv: list[str]) -> None:
    if len(argv) != 2 or argv[0] not in RELEASES:
        raise SystemExit(USAGE)
    from mtg_gateway.db import Database

    release, out = argv
    seed(Database(out))
    c = sqlite3.connect(out)
    c.execute("PRAGMA foreign_keys=ON")
    fill(c)
    version = c.execute("PRAGMA user_version").fetchone()[0]
    dump = "\n".join(c.iterdump())
    dump = dump.replace("BEGIN TRANSACTION;", f"PRAGMA user_version={version};\nBEGIN TRANSACTION;", 1)
    Path(__file__).with_name(f"db-v{release}.sql").write_text(dump + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
