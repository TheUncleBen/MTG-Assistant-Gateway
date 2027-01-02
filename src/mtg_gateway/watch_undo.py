from __future__ import annotations

import contextlib
import secrets
import time
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from . import merge
from .theme import natural_key, plural

ALERT_COLUMNS = ("alert_pct", "alert_above", "alert_below", "alert_drop_pct", "alert_rise_pct")
WATCH_FIELDS = (*ALERT_COLUMNS, "uses_defaults", "list_name")
SINCE = ("added_price", "added_currency", "created_at")
DEFAULT = "the member's default"
KEEP = 15 * 60
KEPT = 2000
ALERT, LIST = "price alert", "list"
NOT_THERE = "That Undo is no longer available."

Row = dict[str, Any]
Pair = tuple[Row | None, Row | None]
MAX_LISTS = 50
LISTS_LEFT_OUT = (
    f"Not every list is back, because you can have at most {MAX_LISTS}. "
    "The cards whose list is not back are in no list now."
)


@dataclass
class Receipt:
    watch: dict[str, Pair] = field(default_factory=dict)
    owned: dict[tuple[str, str], Pair] = field(default_factory=dict)
    decks: dict[str, Pair] = field(default_factory=dict)
    lists: dict[str, Pair] = field(default_factory=dict)
    lists_gone: set[str] = field(default_factory=set)

    def __bool__(self) -> bool:
        return bool(self.watch or self.owned or self.decks or self.lists)

    def add(self, other: Receipt) -> None:
        for name in ("watch", "owned", "decks", "lists"):
            mine, theirs = getattr(self, name), getattr(other, name)
            for key, (was, made) in theirs.items():
                first = mine[key][0] if key in mine else was
                mine[key] = (first, made)
                if first == made:
                    del mine[key]

    def rename_list(self, name: str, new_name: str) -> None:
        if name in self.lists_gone:
            return

        def named(row: Row | None, key: str) -> Row | None:
            return {**row, key: new_name} if row is not None and row.get(key) == name else row

        for pairs in (self.watch, self.owned):
            for key, (was, made) in pairs.items():
                pairs[key] = (named(was, "list_name"), named(made, "list_name"))
        if name in self.lists:
            was, made = self.lists.pop(name)
            self.lists[new_name] = (named(was, "name"), named(made, "name"))


@dataclass
class Undone:
    back: list[str] = field(default_factory=list)
    stopped: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    left: list[tuple[str, list[str]]] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    lists_left_out: set[str] = field(default_factory=set)
    receipt: Receipt = field(default_factory=Receipt)
    token: str = ""

    @property
    def done(self) -> bool:
        return bool(self.receipt)


def _marks(n: int) -> str:
    return ",".join("?" * n)


def _chunks(keys: Iterable[Any], size: int = 400) -> Iterator[list[Any]]:
    todo = list(dict.fromkeys(keys))
    for i in range(0, len(todo), size):
        yield todo[i : i + size]


def owned_key(row: Mapping[str, Any]) -> tuple[str, str] | None:
    return (str(row["scryfall_id"]), str(row["finish"])) if row.get("scryfall_id") else None


def _watches(c: Any, sub: str, ids: Iterable[str]) -> dict[str, Row]:
    out: dict[str, Row] = {}
    for part in _chunks(ids):
        for r in c.execute(
            f"SELECT * FROM watch_cards WHERE sub = ? AND id IN ({_marks(len(part))})", (sub, *part)
        ):
            out[r["id"]] = dict(r)
    return out


def _owned(c: Any, sub: str, keys: Iterable[tuple[str, str]]) -> dict[tuple[str, str], Row]:
    wanted = set(keys)
    out: dict[tuple[str, str], Row] = {}
    for part in _chunks(sid for sid, _finish in wanted):
        for r in c.execute(
            f"SELECT * FROM list_cards WHERE sub = ? AND scryfall_id IN ({_marks(len(part))})", (sub, *part)
        ):
            if (key := (r["scryfall_id"], r["finish"])) in wanted:
                out[key] = dict(r)
    return out


def _decks(c: Any, sub: str, ids: Iterable[str]) -> dict[str, Row]:
    out: dict[str, Row] = {}
    for did in dict.fromkeys(ids):
        r = c.execute("SELECT * FROM watch_decks WHERE sub = ? AND deck_id = ?", (sub, did)).fetchone()
        if r is not None:
            days = c.execute(
                "SELECT * FROM deck_values WHERE sub = ? AND deck_id = ? ORDER BY day", (sub, did)
            ).fetchall()
            out[did] = {**dict(r), "values": [dict(v) for v in days]}
    return out


def _lists(c: Any, sub: str) -> dict[str, Row]:
    return {r["name"]: dict(r) for r in c.execute("SELECT * FROM watch_lists WHERE sub = ?", (sub,))}


@dataclass
class _Touched:
    watch: set[str] = field(default_factory=set)
    owned: set[tuple[str, str]] = field(default_factory=set)
    decks: set[str] = field(default_factory=set)


@contextlib.contextmanager
def writing(
    c: Any,
    sub: str,
    receipt: Receipt | None,
    *,
    watch: Iterable[str] = (),
    owned: Iterable[tuple[str, str]] = (),
    decks: Iterable[str] = (),
) -> Iterator[_Touched]:
    touched = _Touched(set(watch), set(owned), set(decks))
    if receipt is None:
        yield touched
        return
    before = (
        _watches(c, sub, touched.watch),
        _owned(c, sub, touched.owned),
        _decks(c, sub, touched.decks),
        _lists(c, sub),
    )
    yield touched
    after = (
        _watches(c, sub, touched.watch),
        _owned(c, sub, touched.owned),
        _decks(c, sub, touched.decks),
        _lists(c, sub),
    )
    step = Receipt()
    for into, was, made in zip((step.watch, step.owned, step.decks, step.lists), before, after, strict=True):
        for key in (*was, *(k for k in made if k not in was)):
            if was.get(key) != made.get(key):
                into[key] = (was.get(key), made.get(key))
    receipt.add(step)


def _plain(row: Mapping[str, Any]) -> Row:
    out = {k: row.get(k) for k in WATCH_FIELDS}
    out["list_name"] = out["list_name"] or ""
    if row.get("uses_defaults"):
        out.update(dict.fromkeys(ALERT_COLUMNS, DEFAULT))
    return out


def put_fields_back(was: Row, made: Row, stored: Row, defaults: Mapping[str, Any]) -> tuple[Row, list[str]]:
    got = merge.put_back(_plain(was), _plain(made), _plain(stored))
    values = got.values
    follows = all(values[k] == DEFAULT for k in ALERT_COLUMNS)
    values["uses_defaults"] = int(follows)
    for k in ALERT_COLUMNS:
        if values[k] == DEFAULT:
            values[k] = defaults.get(k)
    left = [ALERT] if any(k in ALERT_COLUMNS for k in got.clashes) else []
    return values, left + ([LIST] if "list_name" in got.clashes else [])


def _same_printing(c: Any, sub: str, row: Row) -> Row | None:
    r = c.execute(
        "SELECT * FROM watch_cards WHERE sub = ? AND lower(name) = lower(?) AND lower(set_code) = lower(?) "
        "AND lower(collector_number) = lower(?) AND finish = ?",
        (sub, row["name"], row["set_code"], row["collector_number"], row["finish"]),
    ).fetchone()
    return dict(r) if r is not None else None


def _insert(c: Any, table: str, row: Row, sub: str) -> int:
    cols = list(row)
    return c.execute(
        f"INSERT OR IGNORE INTO {table} ({', '.join(cols)}) SELECT {_marks(len(cols))} "
        "WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)",
        (*(row[k] for k in cols), sub),
    ).rowcount


def _store(c: Any, wid: str, values: Mapping[str, Any]) -> None:
    c.execute(
        f"UPDATE watch_cards SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
        (*values.values(), wid),
    )


def put_back(
    c: Any, sub: str, receipt: Receipt, defaults: Mapping[str, Any], *, most_lists: int, t: int
) -> Undone:
    out = Undone()
    watches = _watches(c, sub, receipt.watch)
    twins: dict[str, Row] = {}
    for wid, (was, made) in receipt.watch.items():
        if was is not None and made is None and wid not in watches:
            if (twin := _same_printing(c, sub, was)) is not None:
                twins[wid] = twin
    lists_now = _lists(c, sub)
    back = {n for n, (was, _made) in receipt.lists.items() if was is not None}
    for was, made in (*receipt.watch.values(), *receipt.owned.values()):
        if was is not None and was.get("list_name") and was != made:
            back.add(was["list_name"])
    standing = {n.casefold(): n for n in lists_now}
    new = sorted((n for n in back if n.casefold() not in standing), key=natural_key)
    full = set(new[max(0, most_lists - len(lists_now)) :])
    used: set[str] = set()

    def room(name: str) -> str:
        if not name:
            return ""
        if name in full:
            out.lists_left_out.add(name)
            return ""
        if name not in lists_now:
            name = standing.get(name.casefold(), name)
        if name not in lists_now and name not in used:
            _insert(c, "watch_lists", {"sub": sub, "name": name, "created_at": t}, sub)
        used.add(name)
        return name

    owned_keys = set(receipt.owned)
    for was, made in receipt.watch.values():
        for row in (was, made):
            if row is not None and (key := owned_key(row)) is not None:
                owned_keys.add(key)
    watched_now = {
        (r["scryfall_id"], r["finish"]): dict(r)
        for part in _chunks(sid for sid, _f in receipt.owned)
        for r in c.execute(
            f"SELECT * FROM watch_cards WHERE sub = ? AND scryfall_id IN ({_marks(len(part))})", (sub, *part)
        )
    }
    with writing(
        c,
        sub,
        out.receipt,
        watch={*receipt.watch, *(x["id"] for x in twins.values()), *(x["id"] for x in watched_now.values())},
        owned=owned_keys,
        decks=receipt.decks,
    ):
        for name, (was, _made) in receipt.lists.items():
            if was is not None:
                room(name)
        owned_now = _owned(c, sub, owned_keys)
        settled: set[tuple[str, str]] = set()
        counted: set[tuple[str, str]] = set()
        for wid, (was, made) in receipt.watch.items():
            stored = watches.get(wid)
            name = str((was or made or {}).get("name") or "")
            if made is not None and stored is None:
                out.gone.append(name)
                if was is None and (key := owned_key(made)) is not None:
                    settled.add(key)
                continue
            if was is None:
                then, there = _plain(made), _plain(stored)
                left = [ALERT] if any(then[k] != there[k] for k in ALERT_COLUMNS) else []
                left += [LIST] if then["list_name"] != there["list_name"] else []
                key = owned_key(stored)
                if left:
                    out.left.append((name, left))
                    if key is not None:
                        settled.add(key)
                    continue
                c.execute("DELETE FROM watch_cards WHERE id = ? AND sub = ?", (wid, sub))
                out.stopped.append(name)
                if key is not None:
                    counted.add(key)
                continue
            if made is None:
                left = []
                key = owned_key(was)
                moved_to = (receipt.owned.get(key, (None, None))[1] or {}).get("list_name") if key else None
                moved_now = (owned_now.get(key) or {}).get("list_name") if key else None
                wanted = was["list_name"] or ""
                if stored is not None or wid in twins:
                    twin = stored if stored is not None else twins[wid]
                    if twin.get("uses_defaults"):
                        alerts = {k: was[k] for k in (*ALERT_COLUMNS, "uses_defaults", *SINCE)}
                    else:
                        alerts = {}
                        if any(twin[k] != was[k] for k in ALERT_COLUMNS) or was["uses_defaults"]:
                            left.append(ALERT)
                    held = twin["list_name"] or ""
                    if held and held != wanted:
                        wanted = held
                        left.append(LIST)
                    if alerts.get("uses_defaults"):
                        alerts.update({k: defaults.get(k) for k in ALERT_COLUMNS})
                    _store(c, twin["id"], {**alerts, "list_name": room(wanted)})
                else:
                    if moved_now != moved_to:
                        wanted = moved_now or ""
                        left.append(LIST)
                    row = {**was, "list_name": room(wanted)}
                    if was["uses_defaults"]:
                        row.update({k: defaults.get(k) for k in ALERT_COLUMNS})
                    if not _insert(c, "watch_cards", row, sub):
                        out.gone.append(name)
                        continue
                if key is not None:
                    settled.add(key)
                    c.execute(
                        "DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?", (sub, *key)
                    )
                out.back.append(name)
                if left:
                    out.left.append((name, left))
                continue
            values, left = put_fields_back(was, made, stored, defaults)
            values["list_name"] = room(values["list_name"])
            if left:
                out.left.append((name, left))
            if any(values[k] != stored[k] for k in WATCH_FIELDS):
                _store(c, wid, values)
                out.changed.append(name)
        for key, (was, made) in receipt.owned.items():
            watched = None if key in counted else watched_now.get(key)
            if key in settled or (watched is not None and watched["id"] in receipt.watch):
                continue
            stored = watched or owned_now.get(key)
            name = str((was or made or {}).get("name") or "")
            at = (stored or {}).get("list_name") or ""
            before = (was or {}).get("list_name") or ""
            if at == before:
                continue
            if at != ((made or {}).get("list_name") or ""):
                out.left.append((name, [LIST]))
                continue
            if watched is not None:
                _store(c, watched["id"], {"list_name": room(before)})
                out.changed.append(name)
                continue
            c.execute("DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?", (sub, *key))
            if was is not None and room(was["list_name"]):
                _insert(c, "list_cards", was, sub)
            if key not in counted:
                out.changed.append(name)
        _decks_back(c, sub, receipt, out)
        for name, (was, made) in receipt.lists.items():
            if was is None and made is not None and name not in used:
                c.execute(
                    "DELETE FROM watch_lists WHERE sub = ? AND name = ? AND NOT EXISTS (SELECT 1 FROM "
                    "watch_cards WHERE sub = ? AND list_name = ?) AND NOT EXISTS (SELECT 1 FROM list_cards "
                    "WHERE sub = ? AND list_name = ?)",
                    (sub, name, sub, name, sub, name),
                )
    for names in (out.back, out.stopped, out.changed):
        names.sort(key=str.casefold)
    return out


def _decks_back(c: Any, sub: str, receipt: Receipt, out: Undone) -> None:
    now = _decks(c, sub, receipt.decks)
    for did, (was, made) in receipt.decks.items():
        name = str((was or made or {}).get("deck_name") or "") or "Unnamed deck"
        if was is None:
            if did not in now:
                out.gone.append(name)
                continue
            c.execute("DELETE FROM watch_decks WHERE sub = ? AND deck_id = ?", (sub, did))
            c.execute("DELETE FROM deck_values WHERE sub = ? AND deck_id = ?", (sub, did))
            out.stopped.append(name)
            continue
        if did not in now:
            _insert(c, "watch_decks", {k: v for k, v in was.items() if k != "values"}, sub)
        for day in was["values"]:
            _insert(c, "deck_values", day, sub)
        out.back.append(name)


class Kept:
    def __init__(self) -> None:
        self._kept: dict[str, tuple[str, float, Receipt]] = {}

    def keep(self, sub: str, receipt: Receipt) -> str:
        if not receipt:
            return ""
        self.forget()
        while len(self._kept) >= KEPT:
            self._kept.pop(next(iter(self._kept)))
        token = secrets.token_urlsafe(18)
        self._kept[token] = (sub, time.time() + KEEP, receipt)
        return token

    def get(self, sub: str, token: str) -> Receipt | None:
        self.forget()
        kept = self._kept.get(str(token or ""))
        return kept[2] if kept is not None and kept[0] == sub else None

    def rename_list(self, sub: str, name: str, new_name: str) -> None:
        for owner, _until, receipt in self._kept.values():
            if owner == sub:
                receipt.rename_list(name, new_name)

    def delete_list(self, sub: str, name: str) -> None:
        for owner, _until, receipt in self._kept.values():
            if owner == sub:
                receipt.lists_gone.add(name)

    def drop(self, token: str) -> None:
        self._kept.pop(str(token or ""), None)

    def forget(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        for token in [t for t, (_s, until, _r) in self._kept.items() if until <= now]:
            self._kept.pop(token, None)


def joined(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def names_or_count(names: list[str], most: int = 3) -> str:
    return joined([f"“{n}”" for n in names]) if len(names) <= most else plural(len(names), "card")


def left_words(out: Undone) -> str:
    said = []
    for what in ([ALERT], [LIST], [ALERT, LIST]):
        names = [name for name, left in out.left if left == what]
        if names:
            one = len(names) * len(what) == 1
            said.append(
                f"The {' and the '.join(what if len(names) == 1 else [w + 's' for w in what])} of "
                f"{names_or_count(names)} {'was' if one else 'were'} changed in another place since and "
                f"{'stays as it is' if one else 'stay as they are'}."
            )
    if out.gone:
        names = list(dict.fromkeys(out.gone))
        said.append(f"{names_or_count(names)} {'is' if len(names) == 1 else 'are'} no longer watched.")
    if out.lists_left_out:
        said.append(LISTS_LEFT_OUT)
    return " ".join(said)


def changed_words(out: Undone) -> str:
    if not out.changed:
        return ""
    one = len(out.changed) == 1
    has = "has its alert and list" if one else "have their alerts and lists"
    return f"{names_or_count(out.changed)} {has} from before again."


def undone_words(out: Undone) -> str:
    said = left_words(out)
    if not out.done:
        return f"Nothing was put back. {said}".strip()
    if said:
        said = f"Undone for {plural(len(out.back) + len(out.stopped) + len(out.changed), 'card')}. {said}"
    return said or "Undone."


_notes: dict[str, tuple[str, float, str]] = {}


def keep_note(sub: str, text: str) -> str:
    t = time.time()
    for k in [k for k, (_s, at, _x) in _notes.items() if t - at > KEEP]:
        _notes.pop(k, None)
    while len(_notes) >= 500:
        _notes.pop(next(iter(_notes)))
    token = secrets.token_urlsafe(12)
    _notes[token] = (sub, t, text[:600])
    return token


def read_note(sub: str, token: str) -> str | None:
    hit = _notes.get(token or "")
    if hit is None or hit[0] != sub or time.time() - hit[1] > KEEP:
        return None
    return hit[2]
