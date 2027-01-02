from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import dataclasses
import datetime
import hashlib
import heapq
import json
import logging
import math
import pickle
import re
import secrets
import sqlite3
import time
import uuid
import weakref
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
from typing import Any, NamedTuple, TypeVar
from urllib.parse import urlparse
from weakref import WeakValueDictionary

from cryptography.fernet import Fernet, InvalidToken

from . import assistants, batch, board, dbwait, formatting, modes, refusals, ui
from .approve import approval_code, approval_matches, approval_set_code, card_seq_of
from .archidekt import (
    DEFAULT_LABEL_COLOUR,
    FORMAT_IDS,
    GAME_IDS,
    GAME_LABELS,
    LABEL_COLOUR,
    MAX_LIST_PAGES,
    NOT_ACTED_ON,
    PATIENCE_SPENT,
    RATE_LIMIT_WAITS,
    VOTE_DOWN,
    VOTE_NONE,
    ArchidektClient,
    ArchidektError,
    Deck,
    DeckCard,
    DeckList,
    Pacer,
    Patience,
    QuillDoc,
    _owned_by,
    answer_lost,
    apply_writes,
    art_url,
    backup_name,
    backup_writes,
    before_apply_write,
    category_sort_key,
    copy_details,
    finish_modifier,
    format_label,
    front_face,
    jwt_exp,
    label_text,
    list_row,
    mana_value_text,
    no_retry,
    page_turn,
    parse_deck,
    patient,
    plain_text,
    rich_text,
    same_rich_text,
    shown_name,
    split_label,
    wait_note,
    whole_label,
    written_text,
)
from .archidekt_csv import CsvError, parse_export
from .busy import BUSY_TEXTS, busy_cause, outage
from .config import LiveSettings, Settings
from .db import (
    ASSISTANT_ROWS_KEPT,
    MAX_PROPOSAL_VERSIONS,
    PAGE_SESSION_KINDS,
    RISK_REASON_KEY,
    Database,
    DatabaseBusy,
    ProposalVersionsFull,
    read_through,
)
from .decklist import (
    COLLECTOR_NUMBER,
    DecklistError,
    ListCard,
    clean_category,
    clean_text,
    flags_of,
    flags_state,
    front_faces,
    marked_category,
    parse_decklist,
    to_text,
)
from .digits import is_digits
from .timing import add_time, archidekt_time, pacer_time

logger = logging.getLogger(__name__)

ACTIONS = (
    "add",
    "remove",
    "set_quantity",
    "set_category",
    "set_commander",
    "set_finish",
    "set_printing",
    "set_label",
    "set_mana_value",
    "set_companion",
    "set_back_face",
)
COUNT_ACTIONS = ("add", "remove", "set_quantity")
SWITCH_ACTIONS = ("set_companion", "set_back_face")
SWITCHES = {
    "set_companion": ("companion", "companion", "companion", "companion"),
    "set_back_face": ("back_face", "flipped_default", "flippedDefault", "show back face"),
}
CATEGORY_ACTIONS = ("set_category", "set_commander")
PRINTING_ACTIONS = ("set_finish", "set_printing", "set_label", "set_mana_value", *SWITCH_ACTIONS)
ROW_TAG_ACTIONS = ("set_label", "set_mana_value", *SWITCH_ACTIONS)
ROW_TARGET_ACTIONS = (
    "remove",
    "set_quantity",
    "set_category",
    "set_printing",
    "set_finish",
    *ROW_TAG_ACTIONS,
)
T = TypeVar("T")

MAX_MANA_VALUE = 15
MAX_BACK_MANA_VALUE = 1_000_000
MAX_LABEL = 40
MAX_BACK_LABEL = 1000
MAX_NEW_CARDS = 400
MAX_NEW_ROWS = 300
TOO_MANY_NEW_CARDS = (
    f"That is more cards than a proposal may create at once ({MAX_NEW_ROWS} rows, {MAX_NEW_CARDS} cards)."
)
COMMANDER = "Commander"
SESSION_PURPOSE = "archidekt_session"
SEALED_MARKER = "archidekt_sessions_sealed"
MAX_CATEGORY = 60
DETAIL_FIELDS = {
    "name": "name",
    "description": "description",
    "deck_format": "deckFormat",
    "edh_bracket": "edhBracket",
    "private": "private",
    "unlisted": "unlisted",
    "theorycrafted": "theorycrafted",
    "game": "game",
}
GAME_CHOICES = ("any", *GAME_IDS)
MAX_DESCRIPTION = 20_000
ORGANISE_FIELDS = ("folder", "add_tags", "remove_tags", "cover", "package")
current_client: ContextVar[str | None] = ContextVar("current_client", default=None)

PLAN_FIRST_AFTER = 3
AUTO_WINDOW_SECONDS = ASSISTANT_ROWS_KEPT
PLAN_WINDOW_SECONDS = 300
PLAN_FIRST_TEXT = (
    "Your app has sent {n} changes to this deck in the last {minutes} minutes. Finish the review "
    "first and send one proposal with every change: check_deck_changes checks a plan without a "
    "card in the chat, and amend_proposal changes a proposal that is still waiting. Many small "
    "proposals leave the deck half changed, often not legal, between them."
)
PLAN_NEW_DECK_TEXT = (
    "Your app has proposed {n} new decks in the last {minutes} minutes, and each one put a card in "
    "the user's chat. Check a deck with check_new_deck before proposing it, change one that still "
    "waits with amend_proposal (new_deck), and pass replaces when a new deck takes the place of one "
    "that waits, rather than withdrawing it and proposing again."
)


def _plan_clock() -> float:
    return time.monotonic()


SEEN_AT_PROPOSE = (
    "Nothing found in the list itself. The deck is read only when you propose (that it exists, is the "
    "user's own and holds each card a change needs), so propose it in one call and that call says so."
)
MAX_CHANGES = 40
MAX_PACKAGE_CHANGES = 500
MAX_PACKAGE_PAGES = 4
APPLY_WAIT_SECONDS = 20.0
EDIT_REREAD_DELAY = 1.5
BROWSER_APPLY_WAIT_SECONDS = 3.0
UNANSWERED = "unanswered"
JOURNAL_KEYS = ("writes_started", "sent_entries", "of_entries", "snapshot_id", "deck_id", "categories_saved")
RECORD_WAIT_SECONDS = 600.0
READ_BACK_WITHIN_SECONDS = 2 * 86400
CARD_WRITE_BATCH = 50
SHUTDOWN_GRACE_SECONDS = 90.0
BACKUP_KEPT = "The unused backup copy could not be deleted; it stays in the backup folder."
BACKUP_LATER = (
    "The unused backup copy will be deleted from the backup folder by itself once Archidekt allows it."
)
BACKUP_DELETE_TRANSIENT = frozenset({"rate_limited", "unavailable"})
COPY_MADE = (
    "The copy {deck_id} was made on Archidekt, but the gateway could not check it. Look at it on "
    "Archidekt before asking for another copy."
)
BACKUP_DELETE_MARGIN = 30
BACKUP_DELETE_BACKOFF = 600
BACKUP_DELETE_TRIES = 4
BACKUP_DELETE_EVERY = 60.0
BACKUP_UNCHANGED_SLACK = 2
BACKUPS_REMEMBERED = 256
BACKUP_SHARE_SECONDS = 15 * 60
DELETE_KEEPS_NO_COPY = True
DELETE_KEPT_NOTE = (
    "Archidekt has no undo for a deleted deck. A snapshot stays under History, and History can make a "
    "new deck from it."
)
DELETE_PREP_SECONDS = 60
DELETE_PREP_REMEMBERED = 256
BROWSER_CLIENT = "__browser__"
NO_BACKUP_KEY = "no_backup_copy"
ASSISTANT_ROWS_KEY = "assistant_rows"
ADMIN_CLIENT = "__admin__"
MAX_PENDING_PROPOSALS = 100
MAX_SELECTION = 100
MAX_CLOSED_PROPOSALS = 100
MAX_LINK_FAILURES = 5
LINK_FAILURE_WINDOW = 15 * 60
READ_ONLY_SCOPES = frozenset({"mtg.read", "read"})
FULL_SCOPE = "mtg"
MAX_ARCHIDEKT_PER_USER = 3
ARCHIDEKT_SLOT_WAIT = 20.0
MAX_ARCHIDEKT_WAITING_PER_USER = 8
_slot_holder: ContextVar[str | None] = ContextVar("_slot_holder", default=None)
_acting_sub: ContextVar[str | None] = ContextVar("_acting_sub", default=None)
one_click: ContextVar[dict[str, Any] | None] = ContextVar("one_click", default=None)
ONE_CLICK_REUSE = 2.0
WRITES_REMEMBERED = 3600.0
ANY_DECK = "*"
own_snapshot: ContextVar[bool] = ContextVar("own_snapshot", default=False)
reload_read: ContextVar[set[Any] | None] = ContextVar("reload_read", default=None)
_RELOAD_RE = re.compile(r"max-age\s*=\s*0\b|no-cache", re.I)


PULL_HEADER = "x-mtg-pull"


def is_pull(headers: Any) -> bool:
    return (headers.get(PULL_HEADER, "") or "").strip() == "1"


def is_reload(headers: Any) -> bool:
    return bool(
        is_pull(headers)
        or _RELOAD_RE.search(headers.get("cache-control", "") or "")
        or "no-cache" in (headers.get("pragma", "") or "").lower()
    )


def reloading(key: Any) -> bool:
    seen = reload_read.get()
    if seen is None or key in seen:
        return False
    seen.add(key)
    return True


DECK_LIST_FRESH = 90.0
DECK_LIST_STALE = 24 * 3600.0
DECK_LIST_PARTIAL = 60.0
DECK_LIST_COLD_WAIT = 1.5
PAGE_DECK_SECONDS = 20.0
PAGE_DECK_STALE = 6 * 3600.0
PAGE_DECK_RELOAD = 30.0
PAGE_DECK_PULL_FLOOR = 3.0
PAGE_DECK_LAST = 24 * 3600.0
_DECK_WRITE_PATH = re.compile(r"^/decks/(\d+)/")
DECK_LIST_LAST = 24 * 3600.0
PAGE_DECKS_MAX = 200
SHORT_READ_SECONDS = 120.0
TOUCH_LINK_INTERVAL = 60.0
CHANGED_SINCE = "the deck changed after this proposal was made and it"
OUT_OF_DATE_STEP = (
    "Needs a look: the deck changed after this proposal was made and it would now do something "
    "other than what was reviewed, so applying it will be refused and nothing will be sent. Amend "
    "it to fit the deck as it is now, or reject it. "
)


def _out_of_date_step(reason: Any) -> str:
    from .recheck import PLANNED

    if str(reason or "").startswith(PLANNED):
        return OUT_OF_DATE_STEP.replace(CHANGED_SINCE, "this proposal")
    return OUT_OF_DATE_STEP


PICK_ONE = (
    "{new} replaces {old} on {deck}, so they can't be applied together. Nothing was sent. "
    "Uncheck one of them, then apply again."
)


def _made_by_another_app(row: dict[str, Any], client: str | None) -> bool:
    apps = {row.get("created_by_client"), row.get("amended_by_client")} - {None, ""}
    return any(a != client for a in apps)


UNDO_KINDS = ("edit", "details", "restore", "categories")
UNDO_CHANGED = (
    "The deck changed after you opened this Undo, so nothing was sent. Open the change again and "
    "press Undo to see what it would put back now."
)


def undo_seen(deck: Deck) -> str:
    blob = json.dumps(
        {"rows": deck.rows_fingerprint(), "details": snapshot_details(deck)}, sort_keys=True, default=str
    )
    return hashlib.sha256(blob.encode()).hexdigest()


HELD_STEP = (
    "Held: a proposal this one depends on was closed without being applied (status_reason says how). "
    "An assistant never applies it in any mode; the user may still apply it themselves, or it can be "
    "amended. "
)
NOW_HELD = (
    "This change is now held, so nothing was sent to Archidekt. {reason} The user can read why on "
    "the card and still apply it there."
)
HELD_REPLACED_STEP = (
    "Held: the proposal this one would replace was applied on its own (status_reason says which), "
    "so applying this one too would change the deck twice. An assistant never applies it in any "
    "mode; the user may still apply it themselves, or it can be amended or withdrawn. "
)
ARCHIDEKT_BUDGET_WINDOW = 600


def is_busy(exc: BaseException) -> bool:
    return isinstance(exc, DeckError) and exc.kind in ("rate_limited", "unavailable")


def scopes_allow_writes(scopes: list[str] | tuple[str, ...] | None) -> bool:
    have = set(scopes or ())
    return not have or not have <= READ_ONLY_SCOPES


def say_busy(what: str) -> None:
    through = read_through.get()
    if through is not None:
        if through.said_busy:
            return
        through.said_busy = True
    logger.warning("%s found the database locked; the request runs again once it is free", what)


class RateBudget:
    def __init__(self, per_window: int, window: float = ARCHIDEKT_BUDGET_WINDOW):
        self.per_window = max(1, int(per_window))
        self.window = float(window)
        self._buckets: dict[str, tuple[float, float]] = {}

    def take(self, key: str, *, keep: int = 0) -> bool:
        now = time.monotonic()
        tokens, at = self._buckets.get(key, (float(self.per_window), now))
        tokens = min(float(self.per_window), tokens + (now - at) * self.per_window / self.window)
        if tokens < 1 + keep:
            self._buckets[key] = (tokens, now)
            return False
        self._buckets[key] = (tokens - 1, now)
        if len(self._buckets) > 10_000:
            self._buckets = {
                k: v
                for k, v in self._buckets.items()
                if v[0] + (now - v[1]) * self.per_window / self.window < self.per_window
            }
        return True

    def room(self, key: str) -> float:
        tokens, at = self._buckets.get(key, (float(self.per_window), time.monotonic()))
        return min(float(self.per_window), tokens + (time.monotonic() - at) * self.per_window / self.window)

    def retry_after(self, key: str) -> int:
        tokens, at = self._buckets.get(key, (float(self.per_window), time.monotonic()))
        tokens += (time.monotonic() - at) * self.per_window / self.window
        if tokens >= 1:
            return 1
        return max(1, math.ceil((1 - tokens) * self.window / self.per_window - 1e-6))


class MemberCache:
    def __init__(self, fresh: float, stale: float, *, keep_for: Callable[[Any], float | None] | None = None):
        self.fresh = fresh
        self.stale = stale
        self.keep_for = keep_for
        self._entries: dict[str, tuple[float, float, Any]] = {}
        self._limits: dict[str, float] = {}
        self._refreshing: dict[str, tuple[asyncio.Task[Any], float]] = {}
        self._dropped: dict[str, float] = {}
        self._last: dict[str, tuple[float, Any]] = {}
        self._background: weakref.WeakSet[asyncio.Task[Any]] = weakref.WeakSet()

    def peek(self, sub: str) -> tuple[Any, str]:
        hit = self._entries.get(sub)
        if hit is None:
            return None, "miss"
        age = time.monotonic() - hit[0]
        limit = self._limits.get(sub)
        if limit is not None:
            if age < limit:
                return hit[2], "fresh"
            self._entries.pop(sub, None)
            self._limits.pop(sub, None)
            return None, "miss"
        if age < self.fresh:
            return hit[2], "fresh"
        if age < self.stale:
            return hit[2], "stale"
        self._entries.pop(sub, None)
        return None, "miss"

    def fetched_at(self, sub: str) -> float | None:
        hit = self._entries.get(sub)
        return hit[1] if hit else None

    def drop(self, sub: str) -> None:
        self._entries.pop(sub, None)
        self._limits.pop(sub, None)
        self._dropped[sub] = time.monotonic()

    def forget(self, sub: str) -> None:
        self.drop(sub)
        self._last.pop(sub, None)

    def last(self, sub: str, max_age: float) -> tuple[float, Any] | None:
        hit = self._last.get(sub)
        if hit is None or time.time() - hit[0] >= max_age:
            return None
        return hit

    def clear(self) -> None:
        for sub in list(self._entries):
            self.drop(sub)

    async def refreshed(self, sub: str, fetch: Callable[[], Awaitable[Any]], *, wait: float) -> Any | None:
        task = self._refresh(sub, fetch, background=True)
        done, _pending = await asyncio.wait({task}, timeout=wait)
        return task.result() if done else None

    def refreshing(self, sub: str) -> bool:
        return sub in self._refreshing

    def _refresh(
        self, sub: str, fetch: Callable[[], Awaitable[Any]], *, background: bool = False
    ) -> asyncio.Task[Any]:
        running = self._refreshing.get(sub)
        started = time.monotonic()
        if running is not None and not running[0].done() and self._dropped.get(sub, 0.0) <= running[1]:
            return running[0]

        for_page = page_turn.get() and not background

        async def run() -> Any:
            page_turn.set(for_page)
            value = await fetch()
            if self._dropped.get(sub, 0.0) <= started:
                self._entries[sub] = (time.monotonic(), time.time(), value)
                limit = self.keep_for(value) if self.keep_for else None
                if limit is None:
                    self._limits.pop(sub, None)
                    self._last[sub] = (time.time(), value)
                else:
                    self._limits[sub] = limit
            return value

        def done(t: asyncio.Task[Any]) -> None:
            if self._refreshing.get(sub, (None,))[0] is t:
                self._refreshing.pop(sub, None)
            if not t.cancelled() and t.exception() is not None:
                logger.debug("member cache refresh failed for a member: %r", t.exception())

        task = asyncio.create_task(run(), context=contextvars.Context())
        task.add_done_callback(done)
        if background:
            self._background.add(task)
        self._refreshing[sub] = (task, started)
        if len(self._entries) > 10_000:
            self._entries.clear()
            self._limits.clear()
            self._dropped.clear()
            self._last.clear()
        return task

    async def get(
        self,
        sub: str,
        fetch: Callable[[], Awaitable[Any]],
        *,
        wait: float | None = None,
        prefer_fresh: bool = False,
    ) -> Any | None:
        value, state = self.peek(sub)
        if state != "miss" and reloading((id(self), sub)):
            task = self._refresh(sub, fetch)
            started = time.perf_counter()
            done, _pending = await asyncio.wait({task}, timeout=wait)
            add_time(archidekt_time, time.perf_counter() - started)
            if done and not task.cancelled() and task.exception() is None:
                return task.result()
            return value
        if state == "fresh":
            return value
        if state == "stale":
            task = self._refresh(sub, fetch)
            if prefer_fresh and wait:
                started = time.perf_counter()
                done, _pending = await asyncio.wait({task}, timeout=wait)
                add_time(archidekt_time, time.perf_counter() - started)
                if done and not task.cancelled() and task.exception() is None:
                    return task.result()
            return value
        task = self._refresh(sub, fetch)
        started = time.perf_counter()
        try:
            for attempt in (1, 2):
                try:
                    if wait is None:
                        return await asyncio.shield(task)
                    done, _pending = await asyncio.wait({task}, timeout=wait)
                    if not done:
                        return None
                    return task.result()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if attempt == 2 or task not in self._background:
                        raise
                    task = self._refresh(sub, fetch)
            return None
        finally:
            add_time(archidekt_time, time.perf_counter() - started)

    async def aclose(self) -> None:
        tasks = [task for task, _started in self._refreshing.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class ShortReads:
    MAX_ENTRIES = 2000

    def __init__(self, seconds: float):
        self.seconds = seconds
        self._entries: dict[tuple[str, tuple[Any, ...]], tuple[float, Any]] = {}
        self._last: dict[tuple[str, tuple[Any, ...]], tuple[float, Any]] = {}
        self._gen: dict[str, int] = {}
        self._all_gen = 0

    def _stamp(self, sub: str) -> tuple[int, int]:
        return self._all_gen, self._gen.get(sub, 0)

    async def get(
        self, sub: str, key: tuple[Any, ...], fetch: Callable[[], Awaitable[Any]], *, fresh: bool = False
    ) -> Any:
        if self.seconds <= 0 or not sub:
            return await fetch()
        k = (sub, key)
        hit = self._entries.get(k)
        if hit is not None and reloading((id(self), k)):
            fresh = True
        if hit is not None and not fresh and time.monotonic() - hit[0] < self.seconds:
            return copy.deepcopy(hit[1])
        stamp = self._stamp(sub)
        value = await fetch()
        if self._stamp(sub) == stamp:
            if k not in self._entries and len(self._entries) >= self.MAX_ENTRIES:
                oldest = min(self._entries, key=lambda e: self._entries[e][0])
                self._entries.pop(oldest, None)
            self._entries[k] = (time.monotonic(), copy.deepcopy(value))
        self.keep_last(sub, key, value)
        return value

    async def get_held(
        self, sub: str, key: tuple[Any, ...], fetch: Callable[[], Awaitable[Any]], *, fresh: bool = False
    ) -> tuple[Any, dict[str, Any] | None]:
        try:
            return await self.get(sub, key, fetch, fresh=fresh), None
        except DeckError as exc:
            if not is_busy(exc):
                raise
            held = self.last(sub, key)
            if held is None:
                raise
            return held[1], {"held_at": held[0], "refused": exc}

    def keep_last(self, sub: str, key: tuple[Any, ...], value: Any) -> None:
        if self.seconds <= 0 or not sub:
            return
        k = (sub, key)
        if k not in self._last and len(self._last) >= self.MAX_ENTRIES:
            oldest = min(self._last, key=lambda e: self._last[e][0])
            self._last.pop(oldest, None)
        self._last[k] = (time.time(), copy.deepcopy(value))

    def amend_last(self, sub: str, kind: str, change: Callable[[Any], None]) -> None:
        for k in [k for k in self._last if k[0] == sub and k[1][:1] == (kind,)]:
            change(self._last[k][1])

    def last(self, sub: str, key: tuple[Any, ...]) -> tuple[float, Any] | None:
        held = self._last.get((sub, key))
        if held is None or time.time() - held[0] > PAGE_DECK_LAST:
            return None
        return held[0], copy.deepcopy(held[1])

    def forget(self, sub: str) -> None:
        self.drop(sub)
        for k in [k for k in self._last if k[0] == sub]:
            del self._last[k]

    def drop(self, sub: str) -> None:
        self._gen[sub] = self._gen.get(sub, 0) + 1
        for k in [k for k in self._entries if k[0] == sub]:
            del self._entries[k]
        if len(self._gen) > 10_000:
            self._gen.clear()
            self._all_gen += 1

    def clear(self) -> None:
        self._entries.clear()
        self._all_gen += 1


FULL_TEXT_FIELDS = ("before_text", "after_text", "after_doc")


def _copies(qty: int) -> str:
    return "1 copy" if qty == 1 else f"{qty} copies"


def commander_stays_text(stay: dict[str, Any]) -> str:
    if stay.get("others") is None:
        return f"{stay.get('name')} stays in the commander zone."
    said = f"{stay.get('name')} stays in the commander zone, now with {_copies(int(stay.get('qty') or 0))}."
    if stay.get("alone"):
        return said
    where = "maybeboard or sideboard" if stay.get("zone") == "side" else "deck"
    left = int(stay["others"])
    others = f"hold {_copies(left)}" if left else "are removed"
    return f"{said} Its other rows in the {where} {others}."


def commander_moved_text(moved: dict[str, Any]) -> str:
    if moved.get("added"):
        return (
            f"This add asks for a commander-zone category ({moved.get('after')}), so it counts as a "
            "commander change."
        )
    return (
        f"{moved.get('name')}'s categories change from {moved.get('before')} to {moved.get('after')}. "
        "One of them is the commander zone, so this counts as a commander change."
    )


def commander_row_texts(r: dict[str, Any]) -> list[str]:
    stays = r.get("stays") if isinstance(r.get("stays"), list) else []
    moved = r.get("moved") if isinstance(r.get("moved"), list) else []
    return [commander_stays_text(x) for x in stays] + [commander_moved_text(x) for x in moved]


def _row(kind: str, **fields: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind}
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, str) and key not in FULL_TEXT_FIELDS:
            value = clean_text(value)
        out[key] = value
    return out


def _commander_names(*lists: list[str]) -> list[str] | None:
    return sorted({n for names in lists for n in names}, key=str.lower) or None


def _split_names(text: str, known: set[str]) -> list[str] | None:
    parts = text.split(", ")
    out: list[str] = []
    i = 0
    while i < len(parts):
        j = next((j for j in range(len(parts), i, -1) if ", ".join(parts[i:j]) in known), None)
        if j is None:
            return None
        out.append(", ".join(parts[i:j]))
        i = j
    return out


def fill_commander_names(
    rows: list[dict[str, Any]] | None, deck: Deck, changes: Any
) -> list[dict[str, Any]] | None:
    if not any(r.get("kind") == "commander" and not r.get("names") for r in rows or []):
        return None
    known = {c.name for c in deck.cards} | {
        str(ch["card_name"]) for ch in changes or [] if isinstance(ch, dict) and ch.get("card_name")
    }
    out = []
    for r in rows or []:
        if r.get("kind") == "commander" and not r.get("names"):
            sides = [str(r.get(k) or "") for k in ("before", "after")]
            split = [[] if s in ("", "(none)") else _split_names(s, known) for s in sides]
            if any(s is None for s in split):
                return None
            r = {**r, "names": _commander_names(*split)}
        out.append(r)
    return out


def _counted_rows(rows: Any) -> int:
    if not isinstance(rows, list):
        return 0
    return modes.rows_touched([r for r in rows if isinstance(r, dict)])


def rows_written(row: dict[str, Any], progress: dict[str, Any], landed: int, error: str) -> int:
    total = _counted_rows(row.get("rows"))
    lost = bool(progress.get("answer_lost"))
    if progress.get("read_back_unchanged") or (not landed and not lost):
        return 0
    if error in ("interrupted", "internal", "verify_mismatch"):
        return total
    kind = row.get("kind") or "edit"
    sent, of = progress.get("sent_entries"), progress.get("of_entries")
    if kind == "collection":
        sent = sent or 0
    elif kind == "lists":
        sent, of = progress.get("done"), len((row.get("changes") or {}).get("ops") or [])
    counted = kind in ("collection", "custom_cards", "lists") or (kind == "edit" and not lost)
    if not counted or sent is None or of != total:
        return total
    return min(total, int(sent) + (1 if lost or landed > int(sent) else 0))


def row_cards(rows: list[dict[str, Any]] | None) -> list[str]:
    return sorted(
        {
            str(n)
            for r in rows or []
            if r.get("kind") != "deck_category"
            for n in [r.get("name"), *(r.get("names") or [])]
            if n
        }
    )


def row_categories(rows: list[dict[str, Any]] | None) -> list[str]:
    return sorted({str(r["name"]) for r in rows or [] if r.get("kind") == "deck_category" and r.get("name")})


def _printing_label(item: dict[str, Any]) -> str | None:
    card = item.get("card") or {}
    code = str(item.get("set") or card.get("set") or "").upper()
    number = str(item.get("collector_number") or card.get("collector_number") or "")
    finish = str(item.get("finish") or ("foil" if item.get("foil") is True else "") or "")
    bits = [
        b
        for b in (f"{code} {number}".strip(), finish.capitalize() if finish and finish != "nonfoil" else "")
        if b
    ]
    return f"({', '.join(bits)})" if bits else None


def row_label(r: dict[str, Any]) -> str:
    label = shown_name(str(r.get("name", "")))
    if r.get("printing"):
        label += f" {r['printing']}"
    if r.get("row"):
        label += f" ({r['row']})"
    elif r.get("category"):
        label += f" [{r['category']}]"
    if r.get("guessed_from"):
        label += f" (name guessed from “{r['guessed_from']}”; check it)"
    if r.get("tag"):
        label += f", color tag {clean_text(str(r['tag']))}"
    if r.get("breaks"):
        label += " (breaks the deck's rules: " + "; ".join(clean_text(str(b)) for b in r["breaks"]) + ")"
    if r.get("not_made"):
        label += f" ({r['not_made']})"
    if r.get("missing"):
        label += " (Archidekt doesn't have this card)"
    elif r.get("unchecked"):
        label += " (not checked)"
    return label


DESCRIPTION_EXCERPT = 300


def tag_change_text(r: dict[str, Any]) -> str:
    if r.get("field") != "tags":
        return ""
    bits = []
    if r.get("added"):
        bits.append("adds " + ", ".join(clean_text(str(n)) for n in r["added"]))
    if r.get("removed"):
        bits.append("removes " + ", ".join(clean_text(str(n)) for n in r["removed"]))
    return "; ".join(bits)


def diff_of(rows: list[dict[str, Any]]) -> str:
    lines = [row_line(r) for r in rows]
    last = max((i for i, r in enumerate(rows) if r.get("kind") == "deck_category"), default=None)
    if last is not None:
        lines[last] += f" {OPEN_TABS_NOTE}"
    return "\n".join(lines)


DETAIL_WORDS = {
    "name": "Deck name",
    "format": "Format",
    "bracket": "Commander bracket",
    "description": "Description",
    "private": "Private",
    "unlisted": "Unlisted",
    "theorycrafted": "Theorycrafted",
    "game": "Game type",
    "cover": "Cover image",
    "tags": "Deck tags",
    "folder": "Folder",
    "package": "Package",
}


def detail_word(field: Any) -> str:
    key = str(field or "")
    return DETAIL_WORDS.get(key) or key.replace("_", " ").capitalize()


def without_tabs_note(text: str) -> str:
    return text.replace(f" {OPEN_TABS_NOTE}", "").replace(OPEN_TABS_NOTE, "")


def row_line(r: dict[str, Any]) -> str:
    kind = r.get("kind")
    label = row_label(r)
    name = shown_name(str(r.get("name")))
    named = f"{name} ({r['row']})" if r.get("row") else name
    not_made = f" ({r['not_made']})" if r.get("not_made") else ""
    side = " (maybeboard/sideboard)" if r.get("zone") == "side" else ""
    if kind == "add":
        return f"Add {r['qty']} {label}{side}"
    if kind in ("remove", "change") and r.get("companion_card"):
        return row_line({**r, "companion_card": None}) + " (the deck's companion)"
    if kind == "remove":
        return f"Remove {r['qty']} {label}{side}"
    if kind == "change":
        try:
            d = int(r["after"]) - int(r["before"])
        except (TypeError, ValueError):
            d = 0
        if d:
            line = f"{'Add' if d > 0 else 'Remove'} {abs(d)} {label}{side} ({r['before']} -> {r['after']})"
        else:
            line = f"{r['before']} -> {r['after']} {label}{side}"
        if r.get("fold"):
            return f"{line}. {commander_stays_text(r['fold'])}"
        return line
    if kind == "deck_category":
        return category_line(r)
    if kind == "custom_card":
        return custom_card_line(r)
    if kind == "category":
        line = f"{named}: category {r['before']} -> {r['after']}"
        if r.get("leaves"):
            line += f" (leaves the deck, -{r['leaves']})"
        if r.get("enters"):
            line += f" (enters the deck, +{r['enters']})"
        return line
    if kind == "finish":
        return f"{named}: finish {r['before']} -> {r['after']}{not_made}"
    if kind == "label":
        return f"{named}: color tag {r['before']} -> {r['after']}{side}"
    if kind == "mana_value":
        return f"{named}: custom mana value {r['before']} -> {r['after']}{side}"
    if kind == "companion":
        return f"{named}: companion {r['before']} -> {r['after']}{side}"
    if kind == "back_face":
        return f"{named}: show back face {r['before']} -> {r['after']}{side}"
    if kind == "printing":
        return f"{named}: printing {r['before']} -> {r['after']}{not_made}"
    if kind == "clone":
        where = f" in folder “{r['folder']}”" if r.get("folder") else ""
        n = int(r.get("cards") or 0)
        left_out = f". {left_out_customs_text(r['left_out'])}" if r.get("left_out") else ""
        return (
            f"Clone “{r['source']}” ({n} {'card' if n == 1 else 'cards'}) as “{r['name']}”{where}{left_out}"
        )
    if kind == "commander":
        if r.get("stays") or r.get("moved"):
            return " ".join(commander_row_texts(r))
        return f"Commander: {r['before']} -> {r['after']}"
    if kind == "new_deck":
        visibility = "private" if r.get("private") else "public"
        side = f", {r['side_cards']} more in the maybeboard or sideboard" if r.get("side_cards") else ""
        more = (", theorycrafted" if r.get("theorycrafted") else "") + (
            f", {r['game']}" if r.get("game") else ""
        )
        where = f" in folder “{r['folder']}”" if r.get("folder") else ""
        n = int(r.get("cards") or 0)
        count = f"{n} {'card' if n == 1 else 'cards'}"
        if r.get("package"):
            what = f"{count}{side}, {visibility}; {r['package']}"
            return f"New card package “{r['name']}”{where} ({what})"
        fmt = r.get("format_label") or format_label(r.get("format"))
        return f"New {fmt} deck “{r['name']}”{where} ({count}{side}, {visibility}{more})"
    if kind == "restore":
        taken = short_time(r["taken_at"]) if r.get("taken_at") else r["taken"]
        if "changes" in r:
            n = int(r["changes"])
            count = f"{n} change{'' if n == 1 else 's'}"
            return f"Put the deck back as it stood on {taken} ({count})"
        return f"Put the deck back as it stood on {taken} ({r['rows']} rows)"
    if kind == "description":
        after_len = int(r.get("after_len") or 0)
        if not after_len:
            return "Description: cleared"
        text = clean_text(r.get("after_text") or "")
        shown = text if len(text) <= DESCRIPTION_EXCERPT else text[: DESCRIPTION_EXCERPT - 1] + "…"
        return (
            f"Description: changed, {after_len} chars: “{shown}”"
            if shown
            else (f"Description: changed, {after_len} chars")
        )
    if kind == "detail":
        line = f"{detail_word(r.get('field'))}: {r['before']} → {r['after']}"
        said = tag_change_text(r)
        return f"{line} ({said})" if said else line
    return str(r.get("text", ""))


def actor_label(client_id: str | None, name: str | None = None) -> str:
    if not client_id:
        return ""
    if client_id == BROWSER_CLIENT:
        return "browser"
    if client_id == ADMIN_CLIENT:
        return "administrator"
    short = clean_text(client_id)
    short = short if len(short) <= 40 else short[:37] + "..."
    shown = clean_text(name or "")[:60]
    return f"app: {shown} ({short})" if shown else f"app: {short}"


REVIEW_PAGE = "review_page"
REVIEW_PAGE_ONLY = ("delete_deck", "clear_collection", "purge_removed")
REJECTED_BY = ("assistant", "card", "review_page", "browser", "api", "disconnected")
REJECT_REASON_MAX = 500
OLDER_CARDS = 50
NEW_DECK_FIELDS = (
    "name",
    "deck_format",
    "cards",
    "decklist_text",
    "csv_text",
    "json_text",
    "private",
    "theorycrafted",
    "game",
    "package",
    "folder_id",
)


def archidekt_wait(exc: BaseException) -> int | None:
    asked = getattr(exc, "retry_after", None)
    if asked is None:
        return None
    return max(1, math.ceil(min(asked, Pacer.MAX_RETRY_AFTER)))


OVERLAP_STEP = (
    "Other waiting changes on this deck touch the same cards or categories (overlaps). Before "
    "anything is applied, combine them (combine_proposals), amend one (amend_proposal) or withdraw "
    "one (withdraw_proposal), so one does not undo or break the other. Then:"
)


def _new_deck_fields(kind: str, result: Any) -> dict[str, Any]:
    new = result.get("deck_id") if kind == "clone" and isinstance(result, dict) else None
    if new is None or not is_digits(str(new)):
        return {}
    return {"new_deck_id": str(new), "new_deck_url": f"https://archidekt.com/decks/{new}"}


def no_card_called(names: list[str], *, in_deck: bool = False, meant: dict[str, str] | None = None) -> str:
    quoted = ", ".join(
        f"“{n}”" + (f" (did you mean “{meant[n]}”?)" if meant and meant.get(n) else "") for n in names
    )
    if not in_deck:
        return f"No card is called {quoted}."
    them = "it" if len(names) == 1 else "them"
    return f"No card is called {quoted} (unless the deck already has {them})."


class DeckError(Exception):
    busy_cause: str | None = None

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        retry_after: int | None = None,
        sent: bool = True,
        http_status: int | None = None,
        **extra: Any,
    ):
        super().__init__(message)
        self.kind = kind
        self.extra = extra
        self.retry_after = retry_after
        self.sent = sent
        self.http_status = http_status


@dataclass(frozen=True)
class Change:
    action: str
    card_name: str
    quantity: int | None = None
    category: str | None = None
    set_code: str | None = None
    collector_number: str | None = None
    finish: str | None = None
    label: str | None = None
    mana_value: int | None = None
    on: bool | None = None
    zone: str = "main"
    categories: tuple[str, ...] = ()
    companion: bool = False
    flipped_default: bool = False
    relation_id: int | None = None
    seen: int | None = None
    back: bool = False
    was: tuple[dict[str, Any], dict[str, Any]] | None = None
    rows_left: tuple[int, ...] | None = None
    beside: int | None = None

    @property
    def pinned(self) -> bool:
        return bool(self.set_code and self.collector_number)

    def printing_label(self) -> str:
        bits = []
        if self.pinned:
            bits.append(f"{(self.set_code or '').upper()} {self.collector_number}")
        if self.finish and self.finish != "Normal":
            bits.append(self.finish)
        return f" ({', '.join(bits)})" if bits else ""

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"action": self.action, "card_name": self.card_name}
        if self.quantity is not None:
            d["quantity"] = self.quantity
        if self.category:
            d["category"] = self.category
        if self.categories:
            d["categories"] = list(self.categories)
        if self.set_code:
            d["set_code"] = self.set_code
        if self.collector_number:
            d["collector_number"] = self.collector_number
        if self.finish:
            d["finish"] = self.finish
        if self.action == "set_label" or (self.action == "add" and self.label):
            name, colour = split_label(self.label or "")
            d["label"] = name
            if colour:
                d["color"] = colour
        if self.action == "set_mana_value" or (self.action == "add" and self.mana_value is not None):
            d["mana_value"] = self.mana_value
        if self.companion:
            d["companion"] = True
        if self.flipped_default:
            d["flipped_default"] = True
        if self.back:
            d["back"] = True
        if self.beside is not None:
            d["beside"] = self.beside
        if self.action in SWITCHES:
            d[SWITCHES[self.action][0]] = bool(self.on)
        if self.zone == "side":
            d["zone"] = "side"
        if self.relation_id is not None:
            d["relation_id"] = self.relation_id
        return d


class AddFlags(NamedTuple):
    companion: bool = False
    flipped_default: bool = False
    mana_value: int | None = None


NO_FLAGS = AddFlags()
ZONES = ("main", "side")
_SET_CODE = re.compile(r"[A-Za-z0-9]{2,6}")
FINISHES = {"normal": "Normal", "foil": "Foil", "etched": "Etched"}
FINISH_NAMES = {**FINISHES, "nonfoil": "Normal"}


def _row_and_whole(name: str) -> str:
    return (
        f"“{name}” has a change for one of its rows and another for the card as a whole; "
        "propose them separately."
    )


ADD_ONLY_ON_THE_PAGE = {
    "mana_value": "set_mana_value",
    "companion": "set_companion",
    "flipped_default": "set_back_face",
}


def _in_a_new_row(ch: Change) -> bool:
    return ch.action == "add" and ch.beside is not None


def refuse_row_and_whole(changes: list[Change]) -> None:
    whole = {
        (ch.zone, front_face(ch.card_name).lower())
        for ch in changes
        if not ch.relation_id and not _in_a_new_row(ch)
    }
    for ch in changes:
        if ch.relation_id and (ch.zone, front_face(ch.card_name).lower()) in whole:
            raise DeckError("invalid", _row_and_whole(ch.card_name))


def _seen_count(i: int, item: dict[str, Any], least: int = 1) -> int | None:
    seen = item.get("seen")
    if seen is not None and (isinstance(seen, bool) or not isinstance(seen, int) or seen < least):
        raise DeckError("invalid", f"Change {i}: seen must be the count the page shows.")
    return seen


def _refuse_other_count(name: str, wanted: int, seen: int, have: int) -> None:
    if have not in (wanted, seen):
        raise DeckError(
            "invalid",
            f"“{name}” was changed somewhere else and has {have} in the deck now; nothing was changed.",
        )


def _row_reads(c: Any, action: str, said: dict[str, Any]) -> bool:
    def text(key: str) -> str:
        return str(said.get(key) or "").strip().casefold()

    if action == "set_label":
        name, colour = split_label(c.label)
        if not name and not text("label"):
            return (colour or DEFAULT_LABEL_COLOUR) == (text("color") or DEFAULT_LABEL_COLOUR)
        return name.casefold() == text("label") and (not text("color") or colour == text("color"))
    if action == "set_mana_value":
        value = said.get("mana_value")
        if value in (None, "") or c.custom_cmc is None:
            return value in (None, "") and c.custom_cmc is None
        return isinstance(value, (int, float)) and float(value) == float(c.custom_cmc)
    if action == "set_category":
        return not c.categories or c.categories[0].casefold() == text("category")
    if action == "set_finish":
        return (c.modifier or "Normal").casefold() == text("finish")
    if action == "set_printing":
        printing = (c.set_code.casefold(), str(c.collector_number).casefold())
        same = printing == (text("set_code"), text("collector_number"))
        return same and (not text("finish") or (c.modifier or "Normal").casefold() == text("finish"))
    if action in SWITCHES:
        have = c.companion if action == "set_companion" else c.flipped_default
        return bool(have) == bool(said.get(SWITCHES[action][0]))
    return True


def _refuse_other_look(rows: dict[int | None, Any], ch: Change) -> None:
    row = rows.get(ch.relation_id) if ch.relation_id else None
    if row is None or ch.was is None or any(_row_reads(row, ch.action, said) for said in ch.was):
        return
    raise DeckError("invalid", f"“{ch.card_name}” was changed somewhere else; nothing was changed.")


def _back_already(deck: Deck, ch: Change, taken: set[int]) -> Any | None:
    if ch.rows_left is None:
        return None
    printing = ((ch.set_code or "").casefold(), str(ch.collector_number or "").casefold())
    for c in deck.side_cards if ch.zone == "side" else deck.main_cards:
        if (
            c.relation_id not in ch.rows_left
            and c.relation_id not in taken
            and front_face(c.name).casefold() == front_face(ch.card_name).casefold()
            and (not ch.set_code or printing == (c.set_code.casefold(), str(c.collector_number).casefold()))
            and (c.modifier or "Normal") == (ch.finish or "Normal")
            and _same_label(c.label or "", ch.label or "")
            and c.quantity == (ch.quantity or 1)
            and (not ch.category or (_primary(c) or "").casefold() == ch.category.casefold())
            and _same_mana_value(c.custom_cmc, ch.mana_value)
        ):
            return c
    return None


def back_already(deck: Deck, changes: list[Change]) -> dict[int, int]:
    found: dict[int, int] = {}
    for i, ch in enumerate(changes):
        if (row := _back_already(deck, ch, set(found.values()))) is not None:
            found[i] = row.relation_id
    return found


def from_seen(deck: Deck, changes: list[Change]) -> list[Change]:
    row_of = {c.relation_id: c for c in deck.cards}
    for ch in changes:
        _refuse_other_look(row_of, ch)
    changes = [dataclasses.replace(ch, was=None) if ch.was else ch for ch in changes]
    rows = {c.relation_id: c.quantity for c in deck.cards}
    added: dict[tuple[str, str], int] = {}
    for ch in changes:
        if ch.action == "add" and ch.seen is not None:
            key = (ch.zone, front_face(ch.card_name).lower())
            added[key] = added.get(key, 0) + (ch.quantity or 1)
    out = []
    back = back_already(deck, changes)
    for i, ch in enumerate(changes):
        if i in back:
            continue
        if ch.seen is None or ch.rows_left is not None:
            out.append(dataclasses.replace(ch, seen=None, rows_left=None))
        elif ch.action == "add":
            key = (ch.zone, front_face(ch.card_name).lower())
            cards = deck.side_cards if ch.zone == "side" else deck.main_cards
            have = sum(c.quantity for c in cards if front_face(c.name).lower() == key[1])
            _refuse_other_count(ch.card_name, ch.seen + added[key], ch.seen, have)
            if have == ch.seen:
                out.append(dataclasses.replace(ch, seen=None))
        else:
            have = rows.get(ch.relation_id, ch.seen)
            wanted = ch.seen if ch.action == "remove" else ch.quantity or 0
            _refuse_other_count(ch.card_name, wanted, ch.seen, have)
            out.append(dataclasses.replace(ch, seen=None))
    if not out:
        raise DeckError(
            "invalid",
            "These changes would leave the deck exactly as it is.",
            back_rows=list(back.items()) or None,
        )
    return out


PAGE_FIELDS = (*ADD_ONLY_ON_THE_PAGE, "back", "beside", "seen", "rows_left")
TWO_COUNTS = "two counts in one change"
COMBINE_CLASH = {"removed more than once": "removes it", TWO_COUNTS: "sets its count"}


def _as_kept(item: dict[str, Any], kept: list[dict[str, Any]]) -> bool:
    def which(x: dict[str, Any]) -> tuple[Any, ...]:
        return (
            str(x.get("action") or "").strip().lower(),
            clean_text(str(x.get("card_name") or "")).casefold(),
            str(x.get("zone") or "main").strip().lower(),
            str(x.get("relation_id") or ""),
        )

    own = {k: item[k] for k in PAGE_FIELDS if item.get(k) is not None and item.get(k) is not False}
    return bool(own) and any(
        which(k) == which(item) and all(k.get(field) == value for field, value in own.items()) for k in kept
    )


def _refuse_other_zone(deck: Deck, raw: Any) -> None:
    rows = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
    for item in raw if isinstance(raw, list) else []:
        zone = str(item.get("zone") or "").strip().lower()
        row = rows.get(int(item["relation_id"])) if item.get("relation_id") is not None else None
        if not zone or row is None or zone == ("main" if deck.in_deck(row) else "side"):
            continue
        where = ("in the deck", "in the maybeboard or sideboard")
        there, asked = where if deck.in_deck(row) else where[::-1]
        raise DeckError(
            "invalid",
            f"“{row.name}”: row {row.relation_id} is {there}, not {asked}. Name a row that is {asked}, or "
            "leave zone out.",
        )


def stored_changes(raw: Any) -> list[Change]:
    return parse_changes(raw, row_flags=True, most=MAX_PACKAGE_CHANGES, stored=True)


def parse_changes(
    raw: Any,
    *,
    row_flags: bool = False,
    most: int = MAX_CHANGES,
    stored: bool = False,
    kept: list[dict[str, Any]] | None = None,
) -> list[Change]:
    if not isinstance(raw, list) or not raw:
        raise DeckError("invalid", "changes must be a non-empty list.")
    if len(raw) > most:
        raise DeckError("invalid", f"At most {most} changes per proposal.")
    out: list[Change] = []
    rels: list[int | None] = []
    from_page = row_flags
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise DeckError("invalid", f"Change {i} must be an object.")
        row_flags = from_page or _as_kept(item, kept or [])
        action = str(item.get("action", "")).strip().lower()
        if action not in ACTIONS:
            raise DeckError("invalid", f"Change {i}: action must be one of {', '.join(ACTIONS)}.")
        name = clean_text(item.get("card_name", ""))
        if not name or len(name) > 200:
            raise DeckError("invalid", f"Change {i}: card_name is required.")
        zone = str(item.get("zone") or "main").strip().lower()
        if zone not in ZONES:
            raise DeckError("invalid", f"Change {i}: zone must be main or side.")
        rel = item.get("relation_id")
        if rel is not None:
            if action not in ROW_TARGET_ACTIONS:
                raise DeckError(
                    "invalid", f"Change {i}: relation_id goes with {', '.join(ROW_TARGET_ACTIONS)} only."
                )
            if isinstance(rel, str) and is_digits(rel):
                rel = int(rel)
            if isinstance(rel, bool) or not isinstance(rel, int) or rel <= 0:
                raise DeckError(
                    "invalid", f"Change {i}: relation_id must be the number of one of the card's rows."
                )
        rels.append(rel)
        if action in CATEGORY_ACTIONS:
            bare = row_flags and rel is not None and item.get("back") is True
            ch = _parse_category_change(i, action, name, item, back=bare)
            if zone == "side" and action == "set_commander":
                raise DeckError(
                    "invalid", f"Change {i}: set_commander works on the deck proper, not zone side."
                )
            out.append(dataclasses.replace(ch, zone=zone))
            continue
        if action in PRINTING_ACTIONS:
            if action == "set_label":
                from_undo = row_flags and item.get("back") is True
                ch = _parse_label_change(i, name, item, back=from_undo)
                out.append(dataclasses.replace(ch, zone=zone, back=from_undo))
                continue
            if action == "set_mana_value":
                out.append(dataclasses.replace(_parse_mana_value_change(i, name, item), zone=zone))
                continue
            if action in SWITCHES:
                given = {k: v for k, v in item.items() if k != "was" or not row_flags}
                out.append(dataclasses.replace(_parse_switch_change(i, action, name, given), zone=zone))
                continue
            out.append(dataclasses.replace(_parse_printing_change(i, action, name, item), zone=zone))
            continue
        qty = item.get("quantity")
        if action == "remove":
            qty = None if qty is None else qty
        if action in ("add", "set_quantity") and qty is None:
            qty = 1 if action == "add" else None
        if qty is not None:
            if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0 or qty > 99:
                raise DeckError("invalid", f"Change {i}: quantity must be an integer from 0 to 99.")
            if qty == 0 and action != "set_quantity" and not stored:
                raise DeckError(
                    "invalid",
                    f"Change {i}: quantity must be 1 or more for {action}."
                    + (" Leave quantity out to remove every copy." if action == "remove" else ""),
                )
        if action == "set_quantity" and qty is None:
            raise DeckError("invalid", f"Change {i}: set_quantity needs a quantity.")
        cat = clean_text(item.get("category") or "") or None
        if cat and len(cat) > MAX_CATEGORY:
            raise DeckError("invalid", f"Change {i}: category is longer than {MAX_CATEGORY} characters.")
        cats = _parse_add_categories(i, action, item.get("categories"))
        if cats:
            if cat and cat != cats[0]:
                raise DeckError("invalid", f"Change {i}: category must be the first of categories.")
            cat = cats[0]
        set_code = str(item.get("set_code") or item.get("set") or "").strip().lower() or None
        number = str(item.get("collector_number") or "").strip() or None
        finish_raw = item.get("finish") or item.get("modifier")
        if finish_raw is None and item.get("foil") is True:
            finish_raw = "foil"
        finish = FINISHES.get(str(finish_raw).strip().lower()) if finish_raw else None
        if finish_raw and finish is None:
            raise DeckError("invalid", f"Change {i}: finish must be normal, foil or etched.")
        if (set_code or number or finish) and action != "add":
            raise DeckError(
                "invalid", f"Change {i}: set_code, collector_number and finish apply to add only."
            )
        if bool(set_code) != bool(number):
            raise DeckError("invalid", f"Change {i}: set_code and collector_number go together.")
        if set_code and not _SET_CODE.fullmatch(set_code):
            raise DeckError("invalid", f"Change {i}: set_code must be a set code such as cmr.")
        if number and not COLLECTOR_NUMBER.fullmatch(number):
            raise DeckError("invalid", f"Change {i}: collector_number looks wrong.")
        flags: dict[str, Any] = {}
        back = row_flags and action == "add" and item.get("back") is True
        if back:
            flags["back"] = True
            left = item.get("rows_left")
            if isinstance(left, list) and len(left) <= 1000:
                flags["rows_left"] = tuple(n for n in left if isinstance(n, int))
        if row_flags and action == "add" and isinstance(item.get("beside"), int):
            flags["beside"] = int(item["beside"])
        if row_flags and action in ("set_quantity", "remove") and rel is not None:
            flags["seen"] = _seen_count(i, item)
        elif row_flags and action == "add":
            flags["seen"] = _seen_count(i, item, 0)
        for key, own in ADD_ONLY_ON_THE_PAGE.items() if action == "add" and not row_flags else ():
            if item.get(key) is not None and item.get(key) is not False:
                raise DeckError(
                    "invalid", f"Change {i}: {key} does not go with add; add the card first, then use {own}."
                )
        for flag in ("companion", "flipped_default") if row_flags else ():
            given = item.get(flag)
            if given is None:
                continue
            if not isinstance(given, bool):
                raise DeckError("invalid", f"Change {i}: {flag} must be true or false.")
            if given and action != "add":
                raise DeckError("invalid", f"Change {i}: {flag} applies to add only.")
            flags[flag] = given
        if row_flags and action == "add" and item.get("mana_value") is not None:
            flags["mana_value"] = _parse_mana_value_change(
                i, name, {"mana_value": item["mana_value"]}, back=back
            ).mana_value
        label = None
        if item.get("label") not in (None, "") or (back and item.get("color")):
            if action != "add":
                raise DeckError("invalid", f"Change {i}: label goes with add or set_label only.")
            label = _parse_label_change(
                i, name, {"label": item.get("label") or "", "color": item.get("color")}, back=back
            ).label
        out.append(
            Change(
                action,
                name,
                qty,
                cat,
                set_code,
                number,
                finish,
                zone=zone,
                categories=cats,
                label=label,
                **flags,
            )
        )
    out = [dataclasses.replace(ch, relation_id=rel) if rel else ch for ch, rel in zip(out, rels, strict=True)]
    if from_page:
        out = [
            dataclasses.replace(ch, was=(item["was"], item)) if isinstance(item.get("was"), dict) else ch
            for ch, item in zip(out, raw, strict=True)
        ]
    pinned_faces = {
        (ch.zone, front_face(ch.card_name.lower()))
        for ch in out
        if ch.action == "add" and (ch.pinned or ch.finish)
    }
    for ch in out:
        if (
            ch.action in ("remove", "set_quantity")
            and (
                ch.zone,
                front_face(ch.card_name.lower()),
            )
            in pinned_faces
        ):
            raise DeckError(
                "invalid",
                f"“{ch.card_name}” has a pinned printing or a finish added and is also removed or set in "
                "the same zone in the same proposal; propose the removal and the add separately.",
            )

    def key(ch: Change) -> str:
        row = f" #{ch.relation_id}" if ch.relation_id else ""
        return front_face(ch.card_name).lower() + ("" if ch.zone == "main" else " (side)") + row

    counts: dict[str, int] = {}
    for ch in out:
        if ch.action == "set_quantity" and not stored:
            wanted = int(ch.quantity or 0)
            if counts.setdefault(key(ch), wanted) != wanted:
                raise DeckError(
                    "invalid",
                    f"“{ch.card_name}” is given {TWO_COUNTS}, {counts[key(ch)]} and {wanted}. Give it one.",
                )
    categorised = [key(ch) for ch in out if ch.action in CATEGORY_ACTIONS]
    if len(categorised) != len(set(categorised)):
        raise DeckError("invalid", "One set_category or set_commander per card name per proposal.")
    reprinted = [key(ch) for ch in out if ch.action in PRINTING_ACTIONS]
    if len(reprinted) != len(set(reprinted)):
        raise DeckError(
            "invalid",
            "One set_finish, set_printing, set_label, set_mana_value, set_companion or set_back_face per "
            "card name per proposal.",
        )
    counted = {key(ch) for ch in out if ch.action in COUNT_ACTIONS}
    clash = sorted((set(categorised) | set(reprinted)) & counted)
    if clash:
        raise DeckError(
            "invalid",
            "A card cannot be added, removed or recounted and recategorized or reprinted in the same "
            "proposal: " + ", ".join(clash) + ".",
        )
    clash = sorted(set(categorised) & set(reprinted))
    if clash:
        raise DeckError(
            "invalid",
            "A card cannot be recategorized and reprinted in the same proposal: " + ", ".join(clash) + ".",
        )
    return out


MAX_ADD_CATEGORIES = 10


def _all_categories(chs: list[Change]) -> list[str]:
    named = next((c.categories for c in chs if c.categories), ())
    if named:
        return list(named)
    cat = next((c.category for c in chs if c.category), None)
    return [cat] if cat else []


def _added_apart(chs: list[Change]) -> bool:
    return len({category_key(own) for ch in chs if (own := _all_categories([ch]))}) > 1


def _parse_add_categories(i: int, action: str, raw: Any) -> tuple[str, ...]:
    if raw is None or raw == []:
        return ()
    if action not in ("add", "set_category"):
        raise DeckError("invalid", f"Change {i}: categories apply to add and set_category only.")
    if not isinstance(raw, list) or len(raw) > MAX_ADD_CATEGORIES or not all(isinstance(c, str) for c in raw):
        raise DeckError(
            "invalid", f"Change {i}: categories must be a list of up to {MAX_ADD_CATEGORIES} names."
        )
    out: list[str] = []
    for c in raw:
        cat = clean_text(c)
        if not cat or len(cat) > MAX_CATEGORY:
            raise DeckError("invalid", f"Change {i}: each category is 1 to {MAX_CATEGORY} characters.")
        if cat not in out:
            out.append(cat)
    return tuple(out)


def _parse_label_change(i: int, name: str, item: dict[str, Any], *, back: bool = False) -> Change:
    for key in ("quantity", "category", "set_code", "set", "collector_number", "finish", "modifier", "foil"):
        if item.get(key) not in (None, "", False):
            raise DeckError("invalid", f"Change {i}: set_label takes only card_name, label, color and zone.")
    raw = item.get("label")
    if raw is None:
        raise DeckError("invalid", f"Change {i}: set_label needs a label (an empty one takes the tag off).")
    text = clean_text(str(raw))
    colour = str(item.get("color") or item.get("colour") or "").strip()
    if "," in text and not colour and not back:
        text, colour = text.rsplit(",", 1)[0].strip(), text.rsplit(",", 1)[1].strip()
    if ("," in text or len(text) > MAX_LABEL) and not (back and len(text) <= MAX_BACK_LABEL):
        raise DeckError("invalid", f"Change {i}: a label is at most {MAX_LABEL} characters, without commas.")
    if not text and not (back and colour):
        return Change("set_label", name, label="")
    if colour and not LABEL_COLOUR.fullmatch(colour):
        raise DeckError("invalid", f"Change {i}: color must be a color like #37d67a.")
    if back and not colour:
        return Change("set_label", name, label=text)
    return Change("set_label", name, label=f"{text},{(colour or DEFAULT_LABEL_COLOUR).lower()}")


NO_LABEL = "," + DEFAULT_LABEL_COLOUR
TAG_ACTIONS = ("set_label", "add")


def _package_label(name: str, colour: str) -> str:
    try:
        return str(_parse_label_change(0, "package", {"label": name, "color": colour}).label)
    except DeckError as exc:
        said = str(exc).removeprefix("Change 0: ")
        raise DeckError(exc.kind, said[:1].upper() + said[1:]) from None


def _parse_mana_value_change(i: int, name: str, item: dict[str, Any], *, back: bool = False) -> Change:
    for key in ("quantity", "category", "set_code", "set", "collector_number", "finish", "label", "color"):
        if item.get(key) not in (None, "", False):
            raise DeckError(
                "invalid", f"Change {i}: set_mana_value takes only card_name, mana_value and zone."
            )
    if "mana_value" not in item:
        raise DeckError(
            "invalid", f"Change {i}: set_mana_value needs mana_value (null takes the override off)."
        )
    raw = item.get("mana_value")
    if raw is None or raw == "":
        return Change("set_mana_value", name, mana_value=None)
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise DeckError(
            "invalid", f"Change {i}: mana_value must be a whole number from 0 to {MAX_MANA_VALUE}."
        )
    try:
        value = float(str(raw).strip())
    except ValueError:
        value = -1.0
    if back and 0 <= value <= MAX_BACK_MANA_VALUE:
        return Change("set_mana_value", name, mana_value=int(value) if value.is_integer() else value)
    if not value.is_integer() or not 0 <= value <= MAX_MANA_VALUE:
        raise DeckError(
            "invalid", f"Change {i}: mana_value must be a whole number from 0 to {MAX_MANA_VALUE}."
        )
    return Change("set_mana_value", name, mana_value=int(value))


def _parse_switch_change(i: int, action: str, name: str, item: dict[str, Any]) -> Change:
    field = SWITCHES[action][0]
    extra = {k for k, v in item.items() if v not in (None, "", False)} - {
        "action",
        "card_name",
        "zone",
        "relation_id",
        field,
    }
    if extra:
        raise DeckError("invalid", f"Change {i}: {action} takes only card_name, {field} and zone.")
    if not isinstance(item.get(field), bool):
        raise DeckError("invalid", f"Change {i}: {action} needs {field}: true or false.")
    return Change(action, name, on=item[field])


def _parse_printing_change(i: int, action: str, name: str, item: dict[str, Any]) -> Change:
    for key in ("quantity", "category"):
        if item.get(key) not in (None, "", False):
            raise DeckError("invalid", f"Change {i}: {action} takes no {key}.")
    finish_raw = item.get("finish") or item.get("modifier")
    if finish_raw is None and item.get("foil") is True:
        finish_raw = "foil"
    finish = FINISHES.get(str(finish_raw).strip().lower()) if finish_raw else None
    if finish_raw and finish is None:
        raise DeckError("invalid", f"Change {i}: finish must be normal, foil or etched.")
    if action == "set_finish":
        if not finish:
            raise DeckError("invalid", f"Change {i}: set_finish needs a finish (normal, foil or etched).")
        return Change(action, name, finish=finish)
    set_code = str(item.get("set_code") or item.get("set") or "").strip().lower() or None
    number = str(item.get("collector_number") or "").strip() or None
    if not (set_code and number):
        raise DeckError("invalid", f"Change {i}: set_printing needs set_code and collector_number.")
    if not _SET_CODE.fullmatch(set_code):
        raise DeckError("invalid", f"Change {i}: set_code must be a set code such as cmr.")
    if not COLLECTOR_NUMBER.fullmatch(number):
        raise DeckError("invalid", f"Change {i}: collector_number looks wrong.")
    return Change(action, name, set_code=set_code, collector_number=number, finish=finish)


def target_rows(deck: Deck, changes: list[Change]) -> list[Change]:
    if not any(ch.relation_id for ch in changes):
        return changes
    rows = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
    out = []
    for ch in changes:
        if ch.relation_id:
            row = rows.get(ch.relation_id)
            if row is None or front_face(row.name).casefold() != front_face(ch.card_name).casefold():
                raise DeckError(
                    "invalid",
                    f"That row of “{ch.card_name}” is no longer in the deck. Reload the deck and try again.",
                )
            ch = dataclasses.replace(ch, card_name=row.name, zone="main" if deck.in_deck(row) else "side")
        out.append(ch)
    return out


def row_counts(deck: Deck, changes: list[Change]) -> dict[int, int]:
    rows = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
    out: dict[int, int] = {}
    for ch in changes:
        if ch.action not in ("remove", "set_quantity") or not ch.relation_id:
            continue
        cur = out.get(ch.relation_id, rows[ch.relation_id].quantity)
        if ch.action == "remove":
            out[ch.relation_id] = max(0, cur - ch.quantity) if ch.quantity else 0
        else:
            out[ch.relation_id] = ch.quantity or 0
    return out


def _taken_out(deck: Deck, changes: list[Change]) -> set[int]:
    out = {rid for rid, n in row_counts(deck, changes).items() if not n}
    for ch in changes:
        if ch.relation_id or ch.action not in ("remove", "set_quantity"):
            continue
        face = front_face(ch.card_name).casefold()
        rows = [c for c in deck.cards_in(ch.zone) if front_face(c.name).casefold() == face]
        have = sum(c.quantity for c in rows)
        if not ch.quantity or (ch.action == "remove" and ch.quantity >= have):
            out |= {c.relation_id for c in rows if c.relation_id is not None}
    return out


def one_write_per_row(deck: Deck, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
    first: dict[int, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for entry in payload:
        rid = entry.get("deckRelationId")
        if rid is None or rid not in rows:
            out.append(entry)
            continue
        kept = first.get(rid)
        if kept is None:
            first[rid] = entry
            out.append(entry)
            continue
        if kept["action"] == "remove":
            continue
        if entry["action"] == "remove":
            kept.clear()
            kept.update(entry)
            continue
        was = _entry("modify", rows[rid], rows[rid].quantity)
        if entry["categories"] != was["categories"]:
            kept["categories"] = entry["categories"]
        for k, v in entry["modifications"].items():
            if k not in was["modifications"] or v != was["modifications"][k]:
                kept["modifications"][k] = v
    return out


def _primary(row: Any) -> str | None:
    return clean_text((row.categories or [""])[0] or "") or None


def _has_face(c: Any, ch: Change) -> bool:
    return front_face(c.name).casefold() == front_face(ch.card_name).casefold()


def _as_asked(c: Any, ch: Change) -> bool:
    same = c.set_code.lower() == ch.set_code and c.collector_number == ch.collector_number
    return same and ch.finish in (None, c.modifier or "Normal")


def printing_plan_rows(
    deck: Deck, changes: list[Change]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    changes = target_rows(deck, changes)
    refiled, _filed = category_plan_rows(deck, changes)
    specs: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    by_name: dict[str, list[Any]] = {}
    side_by_name: dict[str, list[Any]] = {}
    for c in deck.main_cards:
        by_name.setdefault(c.name.lower(), []).append(c)
        by_name.setdefault(front_face(c.name).lower(), []).append(c)
    for c in deck.side_cards:
        side_by_name.setdefault(c.name.lower(), []).append(c)
        side_by_name.setdefault(front_face(c.name).lower(), []).append(c)
    for ch in changes:
        if ch.action not in PRINTING_ACTIONS:
            continue
        pool = side_by_name if ch.zone == "side" else by_name
        cards = list({c.relation_id: c for c in pool.get(ch.card_name.lower(), [])}.values())
        if ch.relation_id:
            cards = [c for c in cards if c.relation_id == ch.relation_id]
        if not cards:
            raise DeckError(
                "invalid",
                f"“{ch.card_name}” is not in the deck"
                + (" (maybeboard or sideboard)" if ch.zone == "side" else "")
                + (
                    ", so it cannot be tagged"
                    if ch.action == "set_label"
                    else ", so its mana value cannot be set"
                    if ch.action == "set_mana_value"
                    else f", so its {SWITCHES[ch.action][3]} cannot be switched"
                    if ch.action in SWITCHES
                    else ", so its printing cannot be changed"
                ),
            )
        if ch.zone == "side" and ch.action not in ROW_TAG_ACTIONS and len(cards) > 1:
            raise DeckError(
                "invalid",
                f"“{ch.card_name}” has more than one maybeboard or sideboard row; "
                "name the row to change (relation_id).",
            )
        if any(c.relation_id is None or c.card_id is None for c in cards):
            raise DeckError("contract", f"Archidekt did not number the deck rows of “{ch.card_name}”.")
        first = cards[0]
        spec: dict[str, Any] = {
            "name": first.name,
            "relation_ids": [c.relation_id for c in cards],
            "other_ids": [c.relation_id for c in deck.cards if c.name == first.name and c not in cards],
            "quantity": sum(c.quantity for c in cards),
            "categories": list(refiled.get(first.relation_id, first.categories)),
            "rows": [
                {
                    "relation_id": c.relation_id,
                    "quantity": c.quantity,
                    "categories": list(refiled.get(c.relation_id, c.categories)),
                    "finish": ch.finish or (c.modifier or "Normal"),
                    "companion": c.companion,
                    "flipped_default": c.flipped_default,
                    "label": c.label,
                    "custom_cmc": c.custom_cmc,
                }
                for c in cards
            ],
        }
        finishes = sorted({r["finish"] for r in spec["rows"]})
        if ch.action in SWITCHES:
            _field, key, _ark, words = SWITCHES[ch.action]
            if ch.action == "set_back_face" and "//" not in first.name:
                raise DeckError("invalid", f"“{first.name}” has no back face to show.")
            if all(bool(getattr(c, key)) == ch.on for c in cards):
                continue
            spec[key] = bool(ch.on)
            spec["zone"] = ch.zone
            rows.append(
                _row(
                    "companion" if ch.action == "set_companion" else "back_face",
                    name=first.name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(sorted({"on" if getattr(c, key) else "off" for c in cards})),
                    after="on" if ch.on else "off",
                    category=_primary(first) if ch.relation_id else None,
                    zone="side" if ch.zone == "side" else None,
                    deck_rows=_many(sum(bool(getattr(c, key)) != bool(ch.on) for c in cards)),
                )
            )
            specs.append(spec)
            continue
        if ch.action == "set_mana_value":
            if all(_same_mana_value(c.custom_cmc, ch.mana_value) for c in cards):
                continue
            before = sorted({mana_value_text(c.custom_cmc) for c in cards})
            spec["mana_value"] = ch.mana_value
            spec["zone"] = ch.zone
            rows.append(
                _row(
                    "mana_value",
                    name=first.name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(before),
                    after=mana_value_text(ch.mana_value),
                    category=_primary(first) if ch.relation_id else None,
                    zone="side" if ch.zone == "side" else None,
                    deck_rows=_many(sum(not _same_mana_value(c.custom_cmc, ch.mana_value) for c in cards)),
                )
            )
            specs.append(spec)
            continue
        if ch.action == "set_label":
            want = ch.label or ""
            if all(_same_label(c.label, want) for c in cards):
                continue
            before = sorted({label_text(c.label) for c in cards})
            spec["label"] = want
            spec["zone"] = ch.zone
            rows.append(
                _row(
                    "label",
                    name=first.name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(before),
                    after=label_text(want),
                    colour=split_label(want)[1] or None,
                    category=_primary(first) if ch.relation_id else None,
                    zone="side" if ch.zone == "side" else None,
                    deck_rows=_many(sum(not _same_label(c.label, want) for c in cards)),
                )
            )
        elif ch.action == "set_finish":
            before = sorted({c.modifier or "Normal" for c in cards})
            if before == [ch.finish]:
                continue
            spec["finish"] = ch.finish
            spec["zone"] = ch.zone
            rows.append(
                _row(
                    "finish",
                    name=first.name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(before),
                    after=ch.finish,
                    category=_primary(first) if ch.relation_id or ch.zone == "side" else None,
                    zone="side" if ch.zone == "side" else None,
                    deck_rows=_many(sum((c.modifier or "Normal") != ch.finish for c in cards)),
                )
            )
        else:
            before = sorted({f"{c.set_code.upper()} {c.collector_number}" for c in cards})
            after = f"{(ch.set_code or '').upper()} {ch.collector_number}"
            if finishes != ["Normal"]:
                after += ", " + " / ".join(finishes)
            if all(_as_asked(c, ch) for c in cards):
                continue
            spec.update(
                {
                    "set_code": ch.set_code,
                    "collector_number": ch.collector_number,
                    "finish": ch.finish,
                    "zone": ch.zone,
                }
            )
            if noted := next((c for c in cards if c.notes), None):
                rows.append(note_row(noted))
            rows.append(
                _row(
                    "printing",
                    name=first.name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(before),
                    after=after,
                    category=_primary(first) if ch.relation_id or ch.zone == "side" else None,
                    zone="side" if ch.zone == "side" else None,
                    there=sum(c.quantity for c in deck.cards if _has_face(c, ch) and _is_printing(c, ch)),
                    deck_rows=_many(len(cards)),
                )
            )
        specs.append(spec)
    return specs, rows


def short_time(ts: int) -> str:
    at, now = time.gmtime(int(ts)), time.gmtime()
    year = f", {at.tm_year}" if at.tm_year != now.tm_year else ""
    return f"{time.strftime('%b', at)} {at.tm_mday}{year}, {time.strftime('%H:%M', at)} UTC"


def _many(rows: int) -> int | None:
    return rows if rows > 1 else None


def _same_mana_value(have: float | None, want: int | None) -> bool:
    return (have is None and want is None) or (have is not None and want is not None and float(have) == want)


def _same_label(have: str, want: str) -> bool:
    return _tag_key(have) == _tag_key(want)


def _parse_category_change(
    i: int, action: str, name: str, item: dict[str, Any], *, back: bool = False
) -> Change:
    for key in ("quantity", "set_code", "set", "collector_number", "finish", "modifier", "foil"):
        if item.get(key) not in (None, "", False):
            raise DeckError(
                "invalid",
                f"Change {i}: {action} takes only card_name"
                + (" and category" if action == "set_category" else ""),
            )
    cat = clean_text(item.get("category") or "")
    cats = _parse_add_categories(i, action, item.get("categories"))
    if action == "set_commander":
        if cat and cat != COMMANDER:
            raise DeckError("invalid", f"Change {i}: set_commander always files the card under Commander.")
        return Change(action, name, category=COMMANDER)
    if cats:
        if cat and cat != cats[0]:
            raise DeckError("invalid", f"Change {i}: category must be the first of categories.")
        cat = cats[0]
    if not cat and back:
        return Change(action, name, back=True)
    if not cat or len(cat) > MAX_CATEGORY:
        raise DeckError("invalid", f"Change {i}: set_category needs a category (up to {MAX_CATEGORY} chars).")
    return Change(action, name, category=cat, categories=cats)


def category_plan(deck: Deck, changes: list[Change]) -> tuple[dict[int, list[str]], list[str]]:
    want, rows = category_plan_rows(deck, changes)
    return want, [row_line(r) for r in rows]


def category_plan_rows(
    deck: Deck, changes: list[Change]
) -> tuple[dict[int, list[str]], list[dict[str, Any]]]:
    changes = target_rows(deck, changes)
    cat_changes = [ch for ch in changes if ch.action in CATEGORY_ACTIONS]
    if not cat_changes:
        return {}, []
    rows_by_zone: dict[str, dict[str, list[Any]]] = {"main": {}, "side": {}}
    for zone in ZONES:
        for c in deck.cards_in(zone):
            rows_by_zone[zone].setdefault(c.name.lower(), []).append(c)
            rows_by_zone[zone].setdefault(front_face(c.name).lower(), []).append(c)
    want: dict[int, list[str]] = {}
    told: set[int] = set()
    lines: list[dict[str, Any]] = []
    new_commanders: list[str] = []
    leads = {front_face(c.name).lower() for c in deck.main_cards if COMMANDER in c.categories}
    for ch in cat_changes:
        rows = rows_by_zone[ch.zone].get(ch.card_name.lower())
        if not rows:
            where = "the deck" if ch.zone == "main" else "the maybeboard or sideboard"
            raise DeckError("invalid", f"“{ch.card_name}” is not in {where}, so its category cannot be set.")
        rows = list({r.relation_id: r for r in rows}.values())
        if ch.relation_id:
            rows = [r for r in rows if r.relation_id == ch.relation_id]
        if any(r.relation_id is None for r in rows):
            raise DeckError("contract", f"Archidekt did not number the deck rows of “{ch.card_name}”.")
        new = [] if ch.back and not ch.category else list(ch.categories) or [ch.category or COMMANDER]
        if ch.action == "set_commander":
            new_commanders.append(rows[0].name)
        per_row = {
            r.relation_id: (
                [COMMANDER] + [c for c in r.categories if c != COMMANDER]
                if ch.action == "set_commander"
                else new
            )
            for r in rows
        }
        changed = [r for r in rows if list(r.categories) != per_row[r.relation_id]]
        for r in changed:
            want[r.relation_id] = per_row[r.relation_id]
        led = front_face(ch.card_name).lower() in leads
        reordered = [r for r in changed if ch.action == "set_commander" and led]
        if reordered:
            told |= {r.relation_id for r in reordered}
            lines.append(
                _row(
                    "category",
                    name=rows[0].name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(
                        sorted({", ".join(clean_text(c) for c in r.categories) for r in reordered})
                    ),
                    after=" / ".join(
                        sorted({", ".join(clean_text(c) for c in per_row[r.relation_id]) for r in reordered})
                    ),
                    deck_rows=_many(len(reordered)),
                )
            )
        if ch.action == "set_category" and changed:
            told |= {r.relation_id for r in changed}
            old = sorted({", ".join(clean_text(c) for c in r.categories) or "(none)" for r in rows})
            lines.append(
                _row(
                    "category",
                    name=rows[0].name,
                    row=_which_row(deck, ch.relation_id),
                    before=" / ".join(old),
                    after=", ".join(new) or "(none)",
                    zone="side" if ch.zone == "side" else None,
                    deck_rows=_many(len(changed)),
                )
            )
    if new_commanders:
        wanted_lower = {n.lower() for n in new_commanders}
        old_commanders: list[str] = []
        gone = _taken_out(deck, changes)
        for c in deck.main_cards:
            if COMMANDER not in c.categories:
                continue
            old_commanders.append(c.name)
            if c.name.lower() in wanted_lower or c.relation_id in want or c.relation_id in gone:
                continue
            if c.relation_id is None:
                raise DeckError("contract", f"Archidekt did not number the deck rows of “{c.name}”.")
            rest = [cat for cat in c.categories if cat != COMMANDER]
            if not rest and c.default_category and c.default_category != COMMANDER:
                rest = [c.default_category]
            want[c.relation_id] = rest
        old_names = sorted(set(old_commanders), key=str.lower)
        new_names = sorted(set(new_commanders), key=str.lower)
        if [n.lower() for n in old_names] != [n.lower() for n in new_names]:
            lines.append(
                _row(
                    "commander",
                    before=", ".join(old_names) or "(none)",
                    after=", ".join(new_names),
                    names=_commander_names(old_names, new_names),
                    deck_rows=_many(len(want.keys() - told)),
                )
            )
    return want, lines


def leaving_deck(deck: Deck, recategorise: dict[int, list[str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in deck.main_cards:
        cats = recategorise.get(c.relation_id) if c.relation_id is not None else None
        if cats and not deck.categories_count(cats):
            out[c.name] = out.get(c.name, 0) + c.quantity
    return out


def entering_deck(deck: Deck, recategorise: dict[int, list[str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in deck.side_cards:
        cats = recategorise.get(c.relation_id) if c.relation_id is not None else None
        if cats is not None and deck.categories_count(cats):
            out[c.name] = out.get(c.name, 0) + c.quantity
    return out


def is_outside_category(deck: Deck, category: str) -> bool:
    return not deck.categories_count([category]) or category.casefold() in ("maybeboard", "sideboard")


def _new_row_in(deck: Deck, rows: list[Any], ch: Change, shared: list[str]) -> str:
    if _row_grown_by(deck, rows, ch) is not None:
        return ""
    return ", ".join(_named_categories(deck, ch) or shared)


def _named_categories(deck: Deck, ch: Change) -> list[str]:
    return _side_categories(deck, [ch]) if ch.zone == "side" else _all_categories([ch])


def _usual_categories(deck: Deck, rows: list[Any]) -> list[str]:
    premier = deck.premier_keys()
    beside = next((c for c in rows if not _in_premier(premier, c.categories)), None)
    if beside:
        return list(beside.categories or [])
    usual = next((c.default_category for c in rows if c.default_category), "")
    return [usual] if usual and not _in_premier(premier, [usual]) else []


class Placed(NamedTuple):
    change: Change
    row: Any | None
    categories: list[str]
    label: str = ""
    mana_value: Any = None


def adds_placed(deck: Deck, rows: list[Any], chs: list[Change]) -> list[Placed]:
    if not _own_rows(deck, chs, rows):
        if not rows:
            cats = _side_categories(deck, chs) if chs[0].zone == "side" else _all_categories(chs)
            return [Placed(ch, None, cats) for ch in chs]
        grown = _row_grown(deck, rows, _all_categories(chs))
        return [Placed(ch, grown, []) for ch in chs]
    side = chs[0].zone == "side"
    shared = _side_categories(deck, chs) if side else _all_categories(chs)
    premier = deck.premier_keys()
    alone = bool(rows) and all(_in_premier(premier, c.categories) for c in rows)
    like = next((c for c in rows if not _in_premier(premier, c.categories)), rows[0] if rows else None)
    named = any(_marked(ch) for ch in chs)
    grown = [_row_grown_by(deck, rows, ch) for ch in chs]
    lent = next((ch for ch in chs if _all_categories([ch])), None)
    if not side and any(ch is lent and row is not None for ch, row in zip(chs, grown, strict=True)):
        shared = []
    out = []
    for ch, held in zip(chs, grown, strict=True):
        if held is not None:
            out.append(Placed(ch, held, []))
            continue
        cats = _named_categories(deck, ch) or ([] if ch.beside is not None else shared)
        if side and like is not None and not (ch.category or ch.pinned or ch.back):
            cats = list(like.categories or cats)
        if not cats and (alone or not ch.pinned):
            cats = _usual_categories(deck, rows)
        own = not (ch.pinned or named or ch.back or ch.beside is not None or like is None)
        label = like.label if own and split_label(like.label or "")[0] else ""
        out.append(Placed(ch, None, cats, label, like.custom_cmc if own else None))
    return out


def _adds_of(changes: list[Change], name: str, zone: str) -> list[Change]:
    face = front_face(name).lower()
    return [
        ch
        for ch in changes
        if ch.action == "add" and ch.zone == zone and front_face(ch.card_name).lower() == face
    ]


def categories_left_out(deck: Deck, changes: list[Change]) -> list[str]:
    out: dict[str, None] = {}
    for name, zone in dict.fromkeys((ch.card_name, ch.zone) for ch in changes if ch.action == "add"):
        face = front_face(name).casefold()
        held = deck.side_cards if zone == "side" else deck.main_cards
        rows = [c for c in held if front_face(c.name).casefold() == face]
        if not rows:
            continue
        for p in adds_placed(deck, rows, _adds_of(changes, name, zone)):
            asked = _all_categories([p.change])
            if p.row is None or not asked:
                continue
            if not {c.casefold() for c in asked} <= {c.casefold() for c in p.row.categories or []}:
                out[p.row.name] = None
    return list(out)


def left_out_said(names: list[str]) -> str:
    if len(names) == 1:
        said = "is already in the deck, so it stays where it is and the category given is left out."
        return f"“{names[0]}” {said}"
    return (
        f"{_quoted_few(names)} are already in the deck, so they stay where they are and the categories given "
        "are left out."
    )


def _rows_then(
    deck: Deck, rows: list[Any], chs: list[Change], left: int
) -> tuple[dict[int, int], list[Placed]]:
    then = {i: c.quantity for i, c in enumerate(rows)}
    at = {id(c): i for i, c in enumerate(rows)}
    if chs and _own_rows(deck, chs, rows):
        placed = adds_placed(deck, rows, chs)
        for p in placed:
            if p.row is not None:
                then[at[id(p.row)]] += p.change.quantity or 1
        new = [p for p in placed if p.row is None]
        grown = {id(p.row) for p in placed if p.row is not None}
        rest = [c for c in rows if id(c) not in grown]
        left -= sum(p.change.quantity or 1 for p in new) + sum(
            then[i] for i, c in enumerate(rows) if id(c) in grown
        )
    else:
        new, rest = [], rows
    of = {c.relation_id: i for i, c in enumerate(rows)}
    cats = None if chs and chs[0].zone == "side" else _all_categories(chs)
    for e in _counted_entries(deck, rest, left, cats) if rest else ():
        then[of[e["deckRelationId"]]] = 0 if e["action"] == "remove" else e["modifications"]["quantity"]
    if rows and not rest and left > 0:
        then[at[id(_rows_kept_first(deck, rows)[0])]] += left
    return then, new


def _new_row_words(p: Placed) -> str:
    said = [
        f"in {', '.join(p.categories)}" if p.categories else "without a category",
        f"color tag {label_text(p.label)}" if p.label else "",
        f"mana value {mana_value_text(p.mana_value)}" if p.mana_value is not None else "",
    ]
    return "a new row " + ", ".join(x for x in said if x)


def _category_words(categories: Any) -> tuple[str, ...]:
    return category_key([str(c).casefold() for c in categories or []])


def _rows_changed(deck: Deck, name: str, zone: str, changes: list[Change], left: int) -> int | None:
    rows = [c for c in deck.cards_in(zone) if c.name.lower() == name.lower()]
    adds = _adds_of(changes, name, zone)
    if len(rows) < 2 and not (adds and _own_rows(deck, adds, rows)):
        return None
    then, new = _rows_then(deck, rows, adds, left)
    own = {
        (
            p.change.printing_label(),
            _category_words(p.categories),
            p.change.label or p.label,
            p.change.mana_value if p.mana_value is None else p.mana_value,
        )
        for p in new
    }
    return _many(sum(then[i] != c.quantity for i, c in enumerate(rows)) + len(own))


def _added_where(
    deck: Deck, name: str, zone: str, changes: list[Change], left: int
) -> tuple[str | None, list[list[Any]] | None]:
    rows = [c for c in deck.cards_in(zone) if c.name.lower() == name.lower()]
    adds = _adds_of(changes, name, zone)
    then, new = _rows_then(deck, rows, adds, left)
    alone = all(_in_premier(deck.premier_keys(), c.categories) for c in rows)
    held = {(_primary(c) or "").casefold() for c in rows}
    filed = {_category_words(c.categories) for c in rows}
    told = any(
        p.label
        or p.mana_value is not None
        or p.change.beside is not None
        or (zone == "side" and p.categories and p.categories[0].casefold() not in held)
        or (_all_categories([p.change]) and _category_words(p.categories) not in filed)
        for p in new
    )
    both = len(new) == len(adds) and any(then[i] > c.quantity for i, c in enumerate(rows))
    if len(rows) < 2 and not (new and (alone or told or both)):
        return None, None
    words = _row_names(rows)
    said = [f"{then[i] - c.quantity} to {words[i]}" for i, c in enumerate(rows) if then[i] > c.quantity]
    added: dict[str, int] = {}
    looks = {p.change.printing_label() for p in new}
    for p in new:
        look = p.change.printing_label().strip(" ()") if len(looks) > 1 else ""
        where = ", ".join(x for x in (_new_row_words(p), look) if x)
        added[where] = added.get(where, 0) + (p.change.quantity or 1)
    said += [f"{n} to {where}" for where, n in added.items()]
    ids = [[*_row_is(c), then[i] - c.quantity] for i, c in enumerate(rows) if then[i] > c.quantity]
    ids = sorted(ids, key=str) + [[where, n] for where, n in added.items()]
    return ("; ".join(said), ids) if said else (None, None)


def _row_names(rows: list[Any]) -> list[str]:
    words = _rows_words(rows)
    return [
        f"the row {w}" + (f", {_copies(c.quantity)}" if words.count(w) > 1 else "")
        for w, c in zip(words, rows, strict=True)
    ]


def _row_is(card: Any) -> list[Any]:
    look = f"{card.set_code} {card.collector_number}".lower()
    return [card.relation_id, look, card.modifier or "Normal"]


def _which_row(deck: Deck, relation_id: int | None) -> str | None:
    row = next((c for c in deck.cards if relation_id and c.relation_id == relation_id), None)
    if row is None:
        return None
    rows = [c for c in deck.cards_in("main" if deck.in_deck(row) else "side") if c.name == row.name]
    at = next(i for i, c in enumerate(rows) if c.relation_id == relation_id)
    return _row_names(rows)[at] if len(rows) > 1 else None


def _side_categories(deck: Deck, chs: list[Change]) -> list[str]:
    side_cat = side_category_for(deck, chs[0])
    return [side_cat] + [c for c in _all_categories(chs)[1:] if c != side_cat]


def side_category_for(deck: Deck, ch: Change) -> str:
    if ch.category and is_outside_category(deck, ch.category):
        return ch.category
    return deck.side_category()


def plan(deck: Deck, changes: list[Change]) -> tuple[dict[str, int], dict[str, int], list[str]]:
    before, after, rows = plan_rows(deck, changes)
    return before, after, [row_line(r) for r in rows]


def plan_rows(
    deck: Deck, changes: list[Change]
) -> tuple[dict[str, int], dict[str, int], list[dict[str, Any]]]:
    before, after, rows, _before_side, _after_side = plan_zones(deck, changes)
    return before, after, rows


def new_card_adds(deck: Deck, changes: list[Change]) -> dict[str, Change]:
    have = {c.name.casefold() for c in deck.cards} | {front_face(c.name).casefold() for c in deck.cards}
    out: dict[str, Change] = {}
    for ch in changes:
        name = ch.card_name
        if ch.action != "add" or name.casefold() in have or front_face(name).casefold() in have:
            continue
        out.setdefault(name, ch)
    return out


async def card_name_checks(
    deck: Deck,
    changes: list[Change],
    known: Callable[[list[str]], Awaitable[dict[str, bool | None]]] | None,
) -> dict[str, bool | None]:
    names = list(new_card_adds(deck, changes))
    if not names:
        return {}
    if known is None:
        return dict.fromkeys(names)
    try:
        found = await known(names)
    except Exception:
        logger.exception("card-name check failed")
        return dict.fromkeys(names)
    return {n: found.get(n) for n in names}


async def unknown_card_names(
    deck: Deck,
    changes: list[Change],
    known: Callable[[list[str]], Awaitable[dict[str, bool | None]]] | None,
) -> list[str]:
    if known is None:
        return []
    return [n for n, ok in (await card_name_checks(deck, changes, known)).items() if ok is False]


CHECK_LOOKUPS = 8
CHECK_SECONDS = 6.0
PRINTING_CACHE_TTL = 24 * 3600
NOT_FOUND_CACHE_TTL = 3600
PRINTING_CACHE_SIZE = 4096
SCRYFALL_FINISH = {"normal": "nonfoil"}


def _printing_of(card: Any) -> tuple[str, str]:
    return str(card.set_code or "").lower(), str(card.collector_number or "")


def _finishes_wanted(ch: Change, deck: Deck | None) -> list[tuple[tuple[str, str], str]]:
    if ch.action not in ("add", "set_printing", "set_finish"):
        return []
    if ch.pinned and ch.finish:
        return [(_printing_of(ch), ch.finish)]
    if deck is None or ch.action == "add":
        return []
    rows = [
        c
        for c in deck.cards_in(ch.zone)
        if front_face(c.name).casefold() == front_face(ch.card_name).casefold()
        and (not ch.relation_id or c.relation_id == ch.relation_id)
    ]
    if ch.action == "set_printing":
        return [(_printing_of(ch), c.modifier or "Normal") for c in rows]
    return [(_printing_of(c), str(ch.finish)) for c in rows if c.set_code and c.collector_number]


def _listed_finishes(deck: Deck | None) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = {}
    for row in (deck.raw.get("cards") or []) if deck else []:
        card = row.get("card") if isinstance(row, dict) else None
        if not isinstance(card, dict) or not isinstance(card.get("options"), list):
            continue
        edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
        key = str(edition.get("editioncode") or "").lower(), str(card.get("collectorNumber") or "")
        named = [str(o).casefold() for o in card["options"]]
        if all(key) and named:
            out[key] = [SCRYFALL_FINISH.get(o, o) for o in named]
    return out


NOT_ON_ARCHIDEKT = "not_found"
FINISHES_UNREAD = (
    "The finishes of {cards} can't be looked up right now, so this change can't tell which row the copies "
    "go to. Name the finish (normal, foil or etched), or try again."
)


def _printing_key(ch: Change) -> tuple[str, str, str, bool]:
    if not ch.pinned:
        return (ch.card_name.casefold(), "", "", False)
    return (
        ch.card_name.casefold(),
        (ch.set_code or "").casefold(),
        (ch.collector_number or "").casefold(),
        True,
    )


NAMES_LISTED = 8


def _some_names(names: list[str]) -> str:
    shown = ", ".join(f"“{n}”" for n in names[:NAMES_LISTED])
    return shown + (f" and {len(names) - NAMES_LISTED} more" if len(names) > NAMES_LISTED else "")


def _with_warnings(note: dict[str, Any], more: dict[str, Any]) -> dict[str, Any]:
    warnings = [*(note.get("warnings") or []), *(more.get("warnings") or [])]
    return {**note, **more, **({"warnings": warnings} if warnings else {})}


def mark_name_checks(
    rows: list[dict[str, Any]], missing: list[str], unchecked: list[str]
) -> list[dict[str, Any]]:
    gone = {n.casefold() for n in missing}
    loose = {n.casefold() for n in unchecked}
    out = []
    for r in rows:
        name = str(r.get("name") or "").casefold()
        if r.get("kind") == "add" and name in gone:
            r = {**r, "missing": True}
        elif r.get("kind") == "add" and name in loose:
            r = {**r, "unchecked": True}
        out.append(r)
    return out


_COLOUR_WORDS = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green"}
_COLOUR_LETTER = {
    **{w.casefold(): k for k, w in _COLOUR_WORDS.items()},
    **{k.casefold(): k for k in _COLOUR_WORDS},
}


def _with_card_facts(card: DeckCard, facts: dict[str, Any] | None, words: bool) -> DeckCard:
    if not isinstance(facts, dict):
        return card
    ident = [str(x) for x in facts.get("color_identity") or [] if isinstance(x, str)]
    if words:
        ident = [_COLOUR_WORDS.get(x.upper(), x) for x in ident]
    type_line = str(facts.get("type_line") or "").split("//", 1)[0]
    head, _, tail = type_line.partition("—")
    words_ = head.split()
    supers = [w for w in words_ if w in ("Basic", "Legendary", "Snow", "World")]
    legal = facts.get("legalities") if isinstance(facts.get("legalities"), dict) else {}
    return dataclasses.replace(
        card,
        color_identity=ident,
        types=[w for w in words_ if w not in supers],
        supertypes=supers,
        subtypes=tail.split(),
        legalities={str(k): str(v) for k, v in legal.items() if isinstance(v, str)},
        oracle_text=str(facts.get("oracle_text") or ""),
        price=card.price if card.price is not None else _scryfall_price(facts, card.modifier),
    )


def _scryfall_price(facts: dict[str, Any], modifier: str) -> float | None:
    prices = facts.get("prices") if isinstance(facts.get("prices"), dict) else {}
    key = {"foil": "usd_foil", "etched": "usd_etched"}.get(str(modifier or "").lower(), "usd")
    try:
        value = float(prices.get(key) or "")
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


PRICE_NOTE = (
    "From the prices known: the deck's own (Archidekt's) and Scryfall's USD price for an added "
    "card in its finish."
)
UNPRICED_NOTE = " An added card with no price (unpriced_added) is not counted."


def deck_after_block(now: dict[str, Any], then: dict[str, Any], after: Deck) -> dict[str, Any]:
    checks = then.get("checks") or {}
    unpriced = sorted({c.name for c in after.main_cards if c.relation_id is None and c.price is None})
    priced = bool(then.get("priced_cards", 1))
    known = priced or bool(now.get("priced_cards", 1))
    change = round(float(then.get("price_total") or 0) - float(now.get("price_total") or 0), 2)
    return {
        "card_count": then.get("card_count"),
        "legal": checks.get("legal") if after.format else None,
        "problems": list(checks.get("problems") or []),
        "price_total": then.get("price_total") if priced else None,
        "price_change": change if known else None,
        "unpriced_added": unpriced,
        "price_note": PRICE_NOTE + (UNPRICED_NOTE if unpriced else ""),
    }


def _new_problems(
    before: dict[str, Any], after: dict[str, Any], *, now: bool = False
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def names(checks: dict[str, Any], key: str) -> list[str]:
        return [str(r["name"]) for r in checks.get(key) or [] if isinstance(r, dict) and r.get("name")]

    size_b, size_a = before.get("deck_size") or {}, after.get("deck_size") or {}
    if size_b.get("ok", True) and not size_a.get("ok", True):
        want = size_a.get("expected") or size_a.get("minimum")
        how = "" if size_a.get("expected") else "at least "
        problem = f"the deck {'has' if now else 'would have'} {size_a.get('actual')} cards, not {how}{want}"
        out.append({"problem": problem, "cards": []})
    had = set(names(before, "color_identity_violations"))
    outside = [
        r
        for r in after.get("color_identity_violations") or []
        if isinstance(r, dict) and r.get("name") not in had
    ]
    if outside:
        out.append(
            {
                "problem": "outside the commander's color identity: "
                + ", ".join(f"{r['name']} ({', '.join(_letters(r.get('outside')))})" for r in outside),
                "cards": [str(r["name"]) for r in outside],
            }
        )
    had = set(names(before, "singleton_violations"))
    extra = [n for n in names(after, "singleton_violations") if n not in had]
    if extra:
        problem = "more than one copy in a singleton format: " + ", ".join(extra)
        out.append({"problem": problem, "cards": extra})
    for key, words in (("banned", "banned"), ("not_legal", "not legal in this format")):
        had = set((before.get("legality") or {}).get(key) or [])
        new = [str(n) for n in (after.get("legality") or {}).get(key) or [] if n not in had]
        if new:
            out.append({"problem": f"{words}: " + ", ".join(new), "cards": new})
    return out


def _letters(colours: Any) -> list[str]:
    have = {_COLOUR_LETTER.get(str(c).casefold(), str(c)) for c in colours or []}
    return [c for c in "WUBRG" if c in have] + sorted(have - set("WUBRG"))


def mark_breaks(rows: list[dict[str, Any]], problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = [dict(r) for r in rows]

    def adds(r: dict[str, Any]) -> bool:
        if r.get("kind") == "add":
            return True
        try:
            return r.get("kind") == "change" and int(r.get("after") or 0) > int(r.get("before") or 0)
        except (TypeError, ValueError):
            return False

    for p in problems:
        wanted = {str(n).casefold() for n in p["cards"]}
        hit = [
            r
            for r in out
            if wanted
            and r.get("zone") != "side"
            and (
                str(r.get("name") or "").casefold() in wanted
                or front_face(str(r.get("name") or "")).casefold() in {front_face(n) for n in wanted}
            )
        ]
        if not hit:
            hit = [r for r in out if adds(r) and r.get("zone") != "side"][:1]
        for r in hit:
            r["breaks"] = [*(r.get("breaks") or []), p["problem"]]
    return out


def _change_key(c: dict[str, Any]) -> str:
    row = f" #{c['relation_id']}" if c.get("relation_id") else ""
    side = "" if (c.get("zone") or "main") == "main" else " (side)"
    return front_face(str(c.get("card_name") or "")).lower() + side + row


def _own_add(c: dict[str, Any]) -> bool:
    keys = ("set_code", "finish", "label", "mana_value", "category", "categories")
    return c.get("action") == "add" and any(c.get(k) for k in keys)


def _join_clash(old: dict[str, Any], new: dict[str, Any]) -> bool:
    if _change_key(old) != _change_key(new) or old.get("action") == new.get("action"):
        return False
    if new.get("action") in COUNT_ACTIONS and old.get("action") in COUNT_ACTIONS:
        return new.get("action") != "set_quantity" and (_own_add(old) or _own_add(new))
    return True


def _join_replaces(old: dict[str, Any], new: dict[str, Any]) -> bool:
    if _change_key(old) != _change_key(new):
        return False
    counts = new.get("action") == "set_quantity" and old.get("action") in COUNT_ACTIONS
    return counts or old.get("action") == new.get("action")


@dataclass(frozen=True)
class Merged:
    changes: list[dict[str, Any]] | None
    clash: tuple[str, ...] = ()
    replaced: tuple[str, ...] = ()
    no_commander: tuple[str, ...] = ()


def merge_changes(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> Merged:
    clash = sorted({str(o.get("card_name")) for o in old if any(_join_clash(o, n) for n in new)})
    if clash:
        return Merged(None, clash=tuple(clash))
    leads = {_change_key(n) for n in new if n.get("action") == "set_commander"}

    def led(o: dict[str, Any]) -> bool:
        named = [o.get("category"), *(o.get("categories") or [])]
        return o.get("action") == "set_commander" or COMMANDER in named

    out: list[dict[str, Any]] = []
    placed: list[int] = []
    replaced: list[str] = []
    no_commander: list[str] = []
    for o in old:
        name = str(o.get("card_name"))
        if leads and led(o) and _change_key(o) not in leads:
            no_commander.append(name)
            if o.get("action") == "add" and any(_join_replaces(o, n) for n in new):
                replaced.append(name)
            elif o.get("action") == "add":
                out.append({k: v for k, v in o.items() if k not in ("category", "categories")})
            continue
        hits = [i for i, n in enumerate(new) if _join_replaces(o, n)]
        if not hits:
            out.append(o)
            continue
        if o not in new:
            replaced.append(name)
        fresh = [i for i in hits if i not in placed]
        placed += fresh
        out += [new[i] for i in fresh]
    out += [n for i, n in enumerate(new) if i not in placed]
    return Merged(
        out, replaced=tuple(dict.fromkeys(replaced)), no_commander=tuple(dict.fromkeys(no_commander))
    )


def _merged_note(merged: Merged) -> list[str]:
    out = []
    if merged.replaced:
        out.append(f"It replaces the earlier change to {_some_names(list(merged.replaced))}.")
    if merged.no_commander:
        verb = "is" if len(merged.no_commander) == 1 else "are"
        out.append(
            f"{_some_names(list(merged.no_commander))} {verb} no longer made the commander by it; for two "
            "commanders, name both in one call."
        )
    return out


def _names_on(row: dict[str, Any]) -> list[str]:
    return [str(row.get("name") or ""), *map(str, row.get("names") or [])]


def unchanged_said(same: list[dict[str, str]]) -> list[str]:
    asked: dict[str, list[str]] = {}
    for u in same:
        asked.setdefault(u["name"], []).append(u["action"])
    return [
        f"“{name}” is already that way, so its {actions[0]} changes nothing and is left out."
        if len(actions := list(dict.fromkeys(found))) == 1
        else f"“{name}” is already that way, so its {' and '.join(actions)} change nothing and are left out."
        for name, found in asked.items()
    ]


COUNT_LINES = ("add", "remove", "change")
LINES_OF = {
    "set_category": ("category", "commander"),
    "set_commander": ("category", "commander"),
    "set_label": ("label",),
    "set_mana_value": ("mana_value",),
    "set_companion": ("companion",),
    "set_back_face": ("back_face",),
    "set_finish": ("finish",),
    "set_printing": ("printing",),
}


def unchanged_changes(changes: list[Change], rows: list[dict[str, Any]], deck: Deck) -> list[dict[str, str]]:
    def said(ch: Change) -> bool:
        kinds = LINES_OF.get(ch.action, COUNT_LINES)
        which = _which_row(deck, ch.relation_id)
        face = front_face(ch.card_name).casefold()
        return any(
            r.get("kind") in kinds
            and (r.get("kind") == "commander" or (r.get("zone") or "main") == ch.zone)
            and (which is None or r.get("kind") == "commander" or r.get("row") == which)
            and any(front_face(name).casefold() == face for name in _names_on(r))
            for r in rows
        )

    return [
        {"action": ch.action, "name": ch.card_name}
        for ch, placed in zip(changes, target_rows(deck, changes), strict=True)
        if not said(placed)
    ]


def _refuse_adds_written_otherwise(deck: Deck, changes: list[Change], main_lookup: dict[str, str]) -> None:
    premier = deck.premier_keys()
    main_rows: dict[str, list[Any]] = {}
    for c in deck.main_cards:
        main_rows.setdefault(c.name.lower(), []).append(c)
    for ch in changes:
        if ch.action != "add":
            continue
        cats = _all_categories([ch])
        if ch.zone == "side":
            if _in_premier(premier, cats) and not is_outside_category(deck, cats[0]):
                raise DeckError(
                    "invalid",
                    f"“{ch.card_name}”: a card added to the maybeboard or sideboard cannot go in the "
                    f"commander zone in the same step ({', '.join(cats)}). Add it without the commander "
                    "zone; you can then change its categories.",
                )
            continue
        primary = cats[0] if cats else ""
        if cats and is_outside_category(deck, primary):
            raise DeckError(
                "invalid",
                f"“{ch.card_name}”: its first category, {primary}, is outside the deck, so the "
                "copies would not count in it. Add it to the maybeboard instead; you can then change "
                "its categories.",
            )
        name = main_lookup.get(ch.card_name.lower()) or main_lookup.get(front_face(ch.card_name).lower())
        rows = main_rows.get(name.lower(), []) if name else []
        if rows and _in_premier(premier, cats) and not any(_in_premier(premier, r.categories) for r in rows):
            raise DeckError(
                "invalid",
                f"“{ch.card_name}” is already in the deck, so adding it raises the count of its row "
                "there and cannot put it in the commander zone. Set its category to move it.",
            )


def _known_as(lookup: dict[str, str], name: str) -> str:
    return lookup.get(name.lower()) or lookup.get(front_face(name).lower()) or name


def plan_zones(
    deck: Deck, changes: list[Change]
) -> tuple[dict[str, int], dict[str, int], list[dict[str, Any]], dict[str, int], dict[str, int]]:
    changes = target_rows(deck, changes)
    before = deck.counts_by_name()
    before_side = deck.side_counts_by_name()
    lookups: dict[str, dict[str, str]] = {}
    for zone, counts in (("main", before), ("side", before_side)):
        lookup = {n.lower(): n for n in counts}
        for n in counts:
            lookup.setdefault(front_face(n).lower(), n)
        lookups[zone] = lookup
    _refuse_adds_written_otherwise(deck, changes, lookups["main"])
    after = dict(before)
    after_side = dict(before_side)
    cats_want, cat_lines = category_plan_rows(deck, changes)
    leaving = leaving_deck(deck, cats_want)
    entering = entering_deck(deck, cats_want)
    for r in cat_lines:
        if r.get("kind") != "category":
            continue
        if r.get("name") in leaving and r.get("zone") != "side":
            r["leaves"] = leaving.pop(r["name"])
        if r.get("name") in entering and r.get("zone") == "side":
            r["enters"] = entering.pop(r["name"])
    cat_lines += [_row("remove", name=name, qty=qty) for name, qty in leaving.items()]
    cat_lines += [_row("add", name=name, qty=qty) for name, qty in entering.items()]
    _specs, print_lines = printing_plan_rows(deck, changes)
    cat_lines = cat_lines + print_lines
    by_rel = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
    counted = row_counts(deck, changes)
    row_lines: list[dict[str, Any]] = []
    by_row: set[tuple[str, str]] = set()
    for rid, n in counted.items():
        r = by_rel[rid]
        zone = "main" if deck.in_deck(r) else "side"
        key = lookups[zone].get(r.name.lower(), r.name)
        target = after_side if zone == "side" else after
        target[key] = target.get(key, 0) - r.quantity + n
        by_row.add((zone, key.lower()))
        side = "side" if zone == "side" else None
        which = _which_row(deck, rid)
        own = {
            "name": r.name,
            "row": which,
            "row_is": _row_is(r) if which else None,
            "category": _primary(r),
            "zone": side,
        }
        if n == 0:
            row_lines.append(_row("remove", qty=r.quantity, **own))
            if r.notes:
                row_lines.append(note_row(r))
        elif n != r.quantity:
            row_lines.append(_row("change", before=r.quantity, after=n, **own))
    for ch in changes:
        if ch.action in CATEGORY_ACTIONS or ch.action in PRINTING_ACTIONS or ch.relation_id:
            continue
        target = after_side if ch.zone == "side" else after
        lookup = lookups[ch.zone]
        key = _known_as(lookup, ch.card_name)
        if (ch.zone, key.lower()) in by_row and not _in_a_new_row(ch):
            raise DeckError("invalid", _row_and_whole(ch.card_name))
        cur = target.get(key, 0)
        if ch.action == "add":
            target[key] = cur + (ch.quantity or 1)
        elif ch.action == "remove":
            if cur == 0:
                where = "the deck" if ch.zone == "main" else "the maybeboard or sideboard"
                had = (before_side if ch.zone == "side" else before).get(key, 0)
                if had:
                    copies = f"{had} {'copy' if had == 1 else 'copies'}"
                    raise DeckError(
                        "invalid",
                        f"“{ch.card_name}” is removed more than once in these changes, and {where} has "
                        f"only {copies}. Remove it once.",
                    )
                raise DeckError("invalid", f"“{ch.card_name}” is not in {where}, so it cannot be removed.")
            target[key] = max(0, cur - ch.quantity) if ch.quantity else 0
        else:
            target[key] = ch.quantity or 0
        lookup.setdefault(key.lower(), key)
        lookup.setdefault(front_face(key).lower(), key)
    lines: list[dict[str, Any]] = []
    for zone, b_counts, a_counts in (("main", before, after), ("side", before_side, after_side)):
        adds_by_name: dict[str, list[Change]] = {}
        for ch in changes:
            if ch.action == "add" and ch.zone == zone:
                adds_by_name.setdefault(_known_as(lookups[zone], ch.card_name).lower(), []).append(ch)
        labels = {n: _added_as(chs) for n, chs in adds_by_name.items()}
        if zone == "main":
            shared = {n: _all_categories(chs) for n, chs in adds_by_name.items()}
        else:
            shared = {n: _side_categories(deck, chs) for n, chs in adds_by_name.items()}
        cats = {n: ", ".join(own) or None for n, own in shared.items()}
        for n, chs in adds_by_name.items():
            if _added_apart(chs):
                rows = [c for c in deck.cards_in(zone) if c.name.lower() == n]
                cats[n] = None
                labels[n] = _added_as(chs, [_new_row_in(deck, rows, ch, shared[n]) for ch in chs])
        pinned_names = {n for n, chs in adds_by_name.items() if any(c.pinned for c in chs)}
        tags = {
            n: chs[0].label or "" for n, chs in adds_by_name.items() if len({c.label or "" for c in chs}) == 1
        }
        side = "side" if zone == "side" else None
        own: dict[str, set[str]] = {}
        for c in deck.side_cards if side else []:
            own.setdefault(c.name.lower(), set()).add(_primary(c) or "")
        for name in sorted(set(b_counts) | set(a_counts), key=str.lower):
            b, a = b_counts.get(name, 0), a_counts.get(name, 0)
            left = a
            if (zone, name.lower()) in by_row:
                added = sum(ch.quantity or 1 for ch in adds_by_name.get(name.lower(), []))
                b, left = a - added, b + added
            if a == b:
                continue
            where = own.get(name.lower(), set())
            where_cat = next(iter(where)) if len(where) == 1 else None
            printing = labels.get(name.lower()) or None
            cat = cats.get(name.lower())
            if not (cat and (b == 0 or name.lower() in pinned_names)):
                cat = None
            if b == 0:
                row = _row(
                    "add",
                    name=name,
                    qty=a,
                    printing=printing,
                    category=cat,
                    zone=side,
                    deck_rows=_rows_changed(deck, name, zone, changes, a),
                )
                if tags.get(name.lower()):
                    row["tag"] = label_text(tags[name.lower()])
                lines.append(row)
            elif a == 0:
                gone = [c for c in deck.cards_in(zone) if c.name.lower() == name.lower()]
                lines.append(
                    _row(
                        "remove",
                        name=name,
                        qty=b,
                        category=where_cat,
                        zone=side,
                        deck_rows=_many(len(gone)),
                    )
                )
                lines += [note_row(c) for c in gone if c.notes]
            else:
                taken, noted = _taken_from(deck, name, zone, a) if a < b else (None, [])
                to_rows, row_ids = _added_where(deck, name, zone, changes, left) if a > b else (None, None)
                if to_rows and name.lower() in adds_by_name:
                    printing = _added_as(adds_by_name[name.lower()]) or None
                row = _row(
                    "change",
                    name=name,
                    before=b,
                    after=a,
                    printing=taken or printing,
                    row=to_rows,
                    row_ids=row_ids,
                    category=where_cat if not cat else None,
                    zone=side,
                    deck_rows=_rows_changed(deck, name, zone, changes, left),
                )
                if a > b and tags.get(name.lower()):
                    row["tag"] = label_text(tags[name.lower()])
                lines += [row, *noted]
    _refuse_counts_with_own_rows(deck, changes, {"main": after, "side": after_side})
    alone: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for line in reversed(row_lines):
        if line["kind"] == "card_note":
            notes.insert(0, line)
            continue
        same = (line["name"], line.get("zone"))
        at = next((i for i, r in enumerate(lines) if (r.get("name"), r.get("zone")) == same), None)
        into, start = (alone, 0) if at is None else (lines, at)
        into[start:start] = [line, *notes]
        notes = []
    lines.extend(alone)
    lines.extend(cat_lines)
    if not lines:
        raise DeckError("invalid", "These changes would leave the deck exactly as it is.")
    companions = {(c.name.lower(), "main" if deck.in_deck(c) else "side") for c in deck.cards if c.companion}
    for r in lines:
        cut = r.get("kind") == "remove" or (
            r.get("kind") == "change" and int(r.get("after") or 0) < int(r.get("before") or 0)
        )
        if cut and (str(r.get("name", "")).lower(), r.get("zone") or "main") in companions:
            r["companion_card"] = True
    if not any(r.get("kind") == "commander" for r in lines):
        was, now, unsure, moved, folds = _commanders_before_after(
            deck, changes, cats_want, {"main": after, "side": after_side}
        )
        if [n.lower() for n in was] != [n.lower() for n in now]:
            lines.append(
                _row(
                    "commander",
                    before=", ".join(was) or "(none)",
                    after=", ".join(now) or "(none)",
                    names=_commander_names(was, now),
                    deck_rows=0,
                )
            )
        elif unsure or moved:
            lines.append(
                _row(
                    "commander",
                    before=", ".join(was),
                    after=", ".join(now),
                    names=_commander_names(was, now),
                    deck_rows=0,
                    stays=unsure or None,
                    moved=moved or None,
                )
            )
        for fold in folds:
            for r in lines:
                if (
                    r.get("kind") == "change"
                    and str(r.get("name", "")).lower() == fold["name"].lower()
                    and (r.get("zone") or "main") == fold["zone"]
                ):
                    r["fold"] = fold
    return before, after, lines, before_side, after_side


def _commanders_before_after(
    deck: Deck, changes: list[Change], cats_want: dict[int, list[str]], after: dict[str, dict[str, int]]
) -> tuple[list[str], list[str], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    premier = deck.premier_keys()

    def commander(categories: Any) -> bool:
        cats = [c for c in categories or () if isinstance(c, str)]
        primary_out = bool(cats) and cats[0].casefold() in ("maybeboard", "sideboard")
        return _in_premier(premier, cats) and deck.categories_count(cats) and not primary_out

    was: dict[str, str] = {}
    now: dict[str, str] = {}
    unsure: list[dict[str, Any]] = []
    moved: list[dict[str, Any]] = []
    folds: list[dict[str, Any]] = []
    counted = row_counts(deck, changes)
    for zone in ZONES:
        left = {n.lower() for n, q in after[zone].items() if q > 0}
        rows: dict[str, list[Any]] = {}
        for c in deck.cards_in(zone):
            rows.setdefault(c.name.lower(), []).append(c)
            if commander(c.categories):
                was[c.name.lower()] = c.name
            cats = cats_want.get(c.relation_id, c.categories) if c.relation_id is not None else c.categories
            if commander(cats) and c.name.lower() in left and counted.get(c.relation_id) != 0:
                now[c.name.lower()] = c.name
            if list(cats or []) != list(c.categories or []) and (
                _in_premier(premier, c.categories) or _in_premier(premier, cats)
            ):
                moved.append(
                    {
                        "name": c.name,
                        "before": ", ".join(c.categories or []) or "(none)",
                        "after": ", ".join(cats or []) or "(none)",
                    }
                )
        counts = {n.lower(): q for n, q in after[zone].items()}
        for key, cards in rows.items():
            if len(cards) > 1 and any(_in_premier(premier, c.categories) for c in cards):
                total = sum(c.quantity for c in cards)
                left_now = counts.get(key, total)
                then, new = _rows_then(deck, cards, _adds_of(changes, cards[0].name, zone), left_now)
                kept = sum(then[i] for i, c in enumerate(cards) if _in_premier(premier, c.categories))
                kept += sum(p.change.quantity or 1 for p in new if _in_premier(premier, p.categories))
                if any(c.relation_id in counted for c in cards):
                    zone_rows = [
                        counted.get(c.relation_id, c.quantity)
                        for c in cards
                        if _in_premier(premier, c.categories)
                    ]
                    kept = sum(zone_rows)
                    if not kept:
                        continue
                stay = {"name": cards[0].name, "qty": kept, "others": left_now - kept, "zone": zone}
                if kept == left_now and all(_in_premier(premier, c.categories) for c in cards):
                    stay["alone"] = True
                if 0 < left_now < total:
                    unsure.append(stay)
                elif left_now > total:
                    folds.append(stay)
    for ch in changes:
        cats = _all_categories([ch])
        if ch.action == "add" and _in_premier(premier, cats):
            if ch.zone == "main" and commander(cats):
                now.setdefault(ch.card_name.lower(), ch.card_name)
            else:
                moved.append({"name": ch.card_name, "added": True, "after": ", ".join(cats)})
    return (
        sorted(was.values(), key=str.lower),
        sorted(now.values(), key=str.lower),
        unsure,
        moved,
        folds,
    )


def _in_premier(premier: set[str], categories: Any) -> bool:
    return any(isinstance(c, str) and c.casefold() in premier for c in categories or ())


def _rows_kept_first(deck: Deck, rows: list[Any]) -> list[Any]:
    premier = deck.premier_keys()
    return sorted(rows, key=lambda c: not _in_premier(premier, c.categories))


MAX_RESTORE_ENTRIES = 300


def category_key(categories: Any) -> tuple[str, ...]:
    first, *rest = categories or [""]
    return (first, *sorted(rest))


def _rel_key(card: Any) -> tuple[int | None, str, tuple[str, ...]]:
    return (card.card_id, card.modifier or "Normal", category_key(card.categories))


def _rel_fields(card: Any) -> dict[str, Any]:
    bits = [b for b in (card.set_code, card.collector_number) if b]
    detail = " ".join(bits)
    if (card.modifier or "Normal") != "Normal":
        detail = f"{detail}, {card.modifier}" if detail else card.modifier
    cats = ", ".join(clean_text(c) for c in card.categories) if card.categories else None
    return {"name": card.name, "printing": f"({detail})" if detail else None, "category": cats}


def _rel_row(kind: str, card: Any, **more: Any) -> dict[str, Any]:
    return _row(kind, **_rel_fields(card), **more)


def copy_marks(source: Deck, copy: Deck) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    rows: dict[tuple[Any, ...], list[Any]] = {}
    for c in copy.cards:
        rows.setdefault((*_rel_key(c), c.quantity), []).append(c)

    def off(card: Any, row: Any) -> list[str]:
        out = []
        if not _same_label(row.label, card.label):
            out.append(f"color tag {label_text(row.label)}, not {label_text(card.label)}")
        if row.custom_cmc != card.custom_cmc:
            out.append(
                f"mana value {mana_value_text(row.custom_cmc)}, not {mana_value_text(card.custom_cmc)}"
            )
        for _field, key, _ark, words in SWITCHES.values():
            if bool(getattr(row, key)) != bool(getattr(card, key)):
                out.append(f"{words} {'on, not off' if getattr(row, key) else 'off, not on'}")
        return out

    entries: list[dict[str, Any]] = []
    wrong: list[str] = []
    gone: list[str] = []
    for card in source.cards:
        left = rows.get((*_rel_key(card), card.quantity))
        if not left:
            words = _rel_fields(card)
            row_words = [f"{card.quantity}×", words["printing"], f"in {words['category'] or 'no category'}"]
            gone.append(f"“{card.name}” (no row of {' '.join(w for w in row_words if w)})")
            continue
        row = min(left, key=lambda r: len(off(card, r)))
        left.remove(row)
        if words := off(card, row):
            wrong.append(f"“{card.name}” ({'; '.join(words)})")
            entry = _entry("modify", dataclasses.replace(card, relation_id=row.relation_id), row.quantity)
            if row.custom_cmc is not None:
                entry["modifications"]["customCmc"] = card.custom_cmc
            entries.append(entry)

    customs: dict[tuple[Any, ...], list[Any]] = {}
    for c in copy.custom_cards:
        customs.setdefault((c.custom_card_id, c.quantity, category_key(c.categories)), []).append(c)
    for c in source.custom_cards:
        same = customs.get((c.custom_card_id, c.quantity, category_key(c.categories)))
        if same:
            row = min(same, key=lambda r: len(off(c, r)))
            same.remove(row)
            if words := off(c, row):
                wrong.append(f"“{c.name}” ({'; '.join(words)})")
        else:
            gone.append(f"“{c.name}” (no row of {c.quantity}× in {', '.join(c.categories) or 'no category'})")
    return entries, wrong, list(dict.fromkeys(gone))


def _left_to_restore(wanted: Deck, now: Deck) -> tuple[Any, ...]:
    details = details_rows(now, snapshot_details(wanted))[0]
    rows = [{k: v for k, v in e.items() if k != "patchId"} for e in restore_rows(wanted, now)[0]]
    return rows, category_restore_plan(wanted, now)[0], details


def restore_steps(snapshot: Deck, current: Deck) -> tuple[list[dict[str, Any]], list[str]]:
    payload, rows = restore_rows(snapshot, current)
    return payload, [row_line(r) for r in rows]


NOTE_LOST = "{name}: its card note on Archidekt is lost, because the gateway can't write card notes."
CUSTOM_NOT_BACK = "{name}: this custom card is left out. Add it from the new deck's page."
DESCRIPTION_LEFT_OUT = (
    "The file's description is left out: it has {length:,} characters, and a deck's has at most {most:,}."
)
CATEGORY_NOT_BACK = (
    "Category “{name}”: the new deck starts with its usual settings. Set on its Categories page: {what}."
)
NOTE_NOT_BACK = "{name}: comes back without its card note, because the gateway can't write card notes."


NOTE_STAYS = "{name}: its card note stays as it is now, because the gateway can't write card notes."


def changes_in(rows: list[dict[str, Any]]) -> int:
    return sum(r.get("kind") != "card_note" for r in rows)


def note_row(card: Any, words: str = NOTE_LOST) -> dict[str, Any]:
    return _row("card_note", text=words.format(name=card.name))


def _quoted_few(names: list[str]) -> str:
    return _few([f"“{n}”" for n in names])


def _few(names: list[str]) -> str:
    more = [f"{len(names) - 3} more"] if names[3:] else []
    said = names[:3] + more
    return " and ".join([", ".join(said[:-1]), said[-1]] if said[1:] else said)


def untold_notes(rows: Any, told: Any) -> str:
    known = {NOTE_LOST.format(name=n) for n in told} if isinstance(told, list) else set()
    end = NOTE_LOST.format(name="")
    texts = [str(r.get("text") or "") for r in rows or [] if r.get("kind") == "card_note"]
    names = list(dict.fromkeys(t.removesuffix(end) for t in texts if t.endswith(end) and t not in known))
    if not names:
        return ""
    who = _quoted_few(names)
    one = len(names) == 1
    has, them = ("has a card note", "it") if one else ("have card notes", "them")
    return f"{who} {has} on Archidekt. This deletes {them} for good: Undo doesn't bring a note back."


def _row_marks(card: Any) -> tuple[Any, ...]:
    tag = _tag_key(getattr(card, "label", "") or "")
    cmc = getattr(card, "custom_cmc", None)
    return (
        tag,
        None if cmc is None else float(cmc),
        *(bool(getattr(card, key, False)) for _f, key, _ark, _w in SWITCHES.values()),
    )


def _row_put_back(row: Any, card: Any) -> dict[str, Any]:
    entry = _entry(
        "modify", row, card.quantity, None if _rel_key(row) == _rel_key(card) else list(card.categories)
    )
    mods = entry["modifications"]
    mods["modifier"] = card.modifier or "Normal"
    if not _same_label(row.label, card.label):
        mods["label"] = card.label
    if card.custom_cmc is not None or row.custom_cmc is not None:
        mods["customCmc"] = card.custom_cmc
    for _f, key, ark, _w in SWITCHES.values():
        mods[ark] = bool(getattr(card, key, False))
    return entry


def _put_back_lines(row: Any, card: Any) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    if _rel_key(row) != _rel_key(card):
        lines += [_rel_row("remove", row, qty=row.quantity), _rel_row("add", card, qty=card.quantity)]
    elif row.quantity != card.quantity:
        lines.append(_rel_row("change", card, before=row.quantity, after=card.quantity))
    if not _same_label(row.label, card.label):
        lines.append(
            _row(
                "label",
                name=card.name,
                before=label_text(row.label),
                after=label_text(card.label),
                colour=split_label(card.label)[1] or None,
            )
        )
    if not _same_mana_value(row.custom_cmc, card.custom_cmc):
        lines.append(
            _row(
                "mana_value",
                name=card.name,
                before=mana_value_text(row.custom_cmc),
                after=mana_value_text(card.custom_cmc),
            )
        )
    for _f, key, _ark, _w in SWITCHES.values():
        was, now = bool(getattr(row, key, False)), bool(getattr(card, key, False))
        if was != now:
            lines.append(
                _row(
                    "companion" if key == "companion" else "back_face",
                    name=card.name,
                    before="on" if was else "off",
                    after="on" if now else "off",
                )
            )
    return lines


def _rows_to_put_back(
    wants: list[Any], rows: list[Any]
) -> tuple[list[tuple[Any, Any]], list[Any], list[Any]]:
    pairs: list[tuple[Any, Any]] = []
    for fits in (
        lambda r, c: not _put_back_lines(r, c),
        lambda r, c: r.relation_id is not None and r.relation_id == c.relation_id,
        lambda r, c: _rel_key(r) == _rel_key(c) and _row_marks(r) == _row_marks(c),
        lambda r, c: _rel_key(r) == _rel_key(c) and r.quantity == c.quantity,
        lambda r, c: _rel_key(r) == _rel_key(c),
        lambda r, c: r.quantity == c.quantity,
        lambda r, c: True,
    ):
        left = []
        for card in wants:
            row = next((r for r in rows if r.card_id == card.card_id and fits(r, card)), None)
            if row is None:
                left.append(card)
                continue
            rows = [r for r in rows if r is not row]
            pairs.append((row, card))
        wants = left
    return pairs, wants, rows


def restore_rows(snapshot: Deck, current: Deck) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    _bodies, category_lines = category_restore_plan(snapshot, current)
    if _bodies:
        current = deck_with_categories(current, _bodies)
    want: dict[tuple[Any, ...], list[Any]] = {}
    for c in snapshot.cards:
        if c.card_id is None:
            raise DeckError(
                "invalid", f"The snapshot does not record which printing of “{c.name}” was in the deck."
            )
        want.setdefault((_rel_key(c), _row_marks(c)), []).append(c)
    have: dict[tuple[Any, ...], list[Any]] = {}
    for c in current.cards:
        have.setdefault((_rel_key(c), _row_marks(c)), []).append(c)
    for key in [k for k in want if k in have]:
        if sum(c.quantity for c in want[key]) == sum(r.quantity for r in have[key]):
            del want[key], have[key]
    payload: list[dict[str, Any]] = []
    lines: list[dict[str, Any]] = []
    pairs, new, out = _rows_to_put_back(
        [c for cards in want.values() for c in cards], [r for rows in have.values() for r in rows]
    )
    for row, card in pairs:
        if said := _put_back_lines(row, card):
            payload.append(_row_put_back(row, card))
            lines += said
    added: dict[tuple[Any, ...], tuple[Any, int]] = {}
    steps: dict[str, list[dict[str, Any]]] = {c.name: [] for c in new}
    for card in new:
        flags = AddFlags(bool(card.companion), bool(card.flipped_default), card.custom_cmc)
        steps[card.name].append(
            _add_entry(
                card.card_id,
                card.quantity,
                card.categories,
                card.modifier or "Normal",
                flags,
                card.label,
            )
        )
        added[_rel_key(card)] = (card, added.get(_rel_key(card), (card, 0))[1] + card.quantity)
    lines += [_rel_row("add", card, qty=qty) for card, qty in added.values()]
    gone: dict[tuple[Any, ...], tuple[Any, int]] = {}
    for row in out:
        steps.setdefault(row.name, []).append(_entry("remove", row, 0))
        gone[_rel_key(row)] = (row, gone.get(_rel_key(row), (row, 0))[1] + row.quantity)
    payload += [entry for of_card in steps.values() for entry in of_card]
    lines += [_rel_row("remove", row, qty=qty) for row, qty in gone.values()]
    lost = {r.name: note_row(r) for r in out if r.notes}
    noted = Counter((c.name, c.card_id, c.notes) for c in snapshot.cards if c.notes)
    stay = Counter((r.name, r.card_id, r.notes) for r in current.cards if r.notes and r not in out)
    had, has = Counter(k[0] for k in noted.elements()), Counter(k[0] for k in stay.elements())
    names = {c.name: c for c in [*current.cards, *snapshot.cards]}
    back = {n: note_row(names[n], NOTE_NOT_BACK) for n in had if had[n] > has[n] and n not in lost}
    other = {
        n: note_row(names[n], NOTE_STAYS)
        for n in dict.fromkeys(k[0] for k in ((stay - noted) + (noted - stay)))
        if n not in lost and n not in back
    }
    lines += [*lost.values(), *back.values(), *other.values()]
    return payload, category_lines + sorted(lines, key=lambda r: row_label(r).lower())


def build_payload(
    deck: Deck,
    after: dict[str, int],
    resolve: dict[str, int],
    categories: dict[str, list[str]] | None = None,
    modifiers: dict[str, str] | None = None,
    pinned: dict[str, list[dict[str, Any]]] | None = None,
    recategorise: dict[int, list[str]] | None = None,
    after_side: dict[str, int] | None = None,
    side_categories: dict[str, list[str]] | None = None,
    flags: dict[str, AddFlags] | None = None,
    side_flags: dict[str, AddFlags] | None = None,
    side_pinned: dict[str, list[dict[str, Any]]] | None = None,
    side_modifiers: dict[str, str] | None = None,
    labels: dict[str, str] | None = None,
    side_labels: dict[str, str] | None = None,
    rows_to: dict[int, int] | None = None,
) -> list[dict[str, Any]]:
    by_name: dict[str, list[Any]] = {}
    for c in deck.main_cards:
        by_name.setdefault(c.name.lower(), []).append(c)
    payload: list[dict[str, Any]] = []

    def by_row(
        existing: list[Any],
        qty: int,
        pins: list[dict[str, Any]],
        flags: AddFlags | None,
        label: str | None,
        side: bool,
    ) -> bool:
        hit = [c for c in existing if c.relation_id in (rows_to or {})]
        if not hit:
            return False
        for c in hit:
            n = (rows_to or {})[c.relation_id]
            if n != c.quantity:
                payload.append(_entry("modify" if n > 0 else "remove", c, n))
        rest = sum(c.quantity for c in existing if c not in hit)
        new = sum(int(pin["quantity"]) for pin in pins)
        if pins:
            _pinned_entries(payload, existing[0].name, new, [], pins, flags, side=side, label=label)
        if qty - new - sum((rows_to or {})[c.relation_id] for c in hit) != rest:
            raise DeckError("invalid", "A row's count does not match the planned count; nothing was sent.")
        return True

    for name, qty in after.items():
        existing = by_name.get(name.lower(), [])
        current = sum(c.quantity for c in existing)
        pin = (pinned or {}).get(name)
        if by_row(existing, qty, pin or [], (flags or {}).get(name), (labels or {}).get(name), False):
            continue
        if qty == current:
            continue
        if pin:
            qty, existing = _pinned_entries(
                payload,
                name,
                qty,
                _rows_kept_first(deck, existing),
                pin,
                (flags or {}).get(name),
                label=(labels or {}).get(name),
            )
            if qty == sum(c.quantity for c in existing):
                continue
        if existing:
            payload.extend(_counted_entries(deck, existing, qty, (categories or {}).get(name)))
        else:
            payload.append(
                _add_entry(
                    resolve[name],
                    qty,
                    (categories or {}).get(name),
                    (modifiers or {}).get(name, "Normal"),
                    (flags or {}).get(name, NO_FLAGS),
                    (labels or {}).get(name),
                )
            )
    side_by_name: dict[str, list[Any]] = {}
    for c in deck.side_cards:
        side_by_name.setdefault(c.name.lower(), []).append(c)
    for name, qty in (after_side or {}).items():
        existing = side_by_name.get(name.lower(), [])
        pin = (side_pinned or {}).get(name)
        if by_row(
            existing, qty, pin or [], (side_flags or {}).get(name), (side_labels or {}).get(name), True
        ):
            continue
        if qty == sum(c.quantity for c in existing):
            continue
        if pin:
            qty, existing = _pinned_entries(
                payload,
                name,
                qty,
                _rows_kept_first(deck, existing),
                pin,
                (side_flags or {}).get(name),
                side=True,
                label=(side_labels or {}).get(name),
            )
            if qty == sum(c.quantity for c in existing):
                continue
        if existing:
            payload.extend(_counted_entries(deck, existing, qty))
        else:
            payload.append(
                _add_entry(
                    resolve[name],
                    qty,
                    (side_categories or {}).get(name) or [deck.side_category()],
                    (side_modifiers or {}).get(name, "Normal"),
                    (side_flags or {}).get(name, NO_FLAGS),
                    (side_labels or {}).get(name),
                )
            )
    for card in deck.cards:
        if card.relation_id in (recategorise or {}):
            payload.append(_entry("modify", card, card.quantity, categories=recategorise[card.relation_id]))
    return payload


def _made_in(name: str, card: dict[str, Any], finish: str | None) -> str:
    modifier = finish_modifier(card["options"], foil=finish == "Foil", etched=finish == "Etched")
    if finish and modifier != finish:
        printing = f"{card.get('set_code') or ''} {card.get('collector_number') or ''}".strip().upper()
        said = (
            f"{name}{f' ({printing})' if printing else ''} does not come in {finish}; it offers "
            f"{', '.join(card['options'])}."
        )
        raise DeckError("invalid", f"{said} {PICK_ANOTHER_FINISH}", finish_not_made=[said])
    return modifier


PICK_ANOTHER_FINISH = "Pick another finish or printing. Nothing was changed."


def _all_refused(refused: list[DeckError]) -> DeckError:
    said = list(dict.fromkeys(x for exc in refused for x in exc.extra["finish_not_made"]))
    return DeckError("invalid", " ".join([*said, PICK_ANOTHER_FINISH]), finish_not_made=said)


def _names_side(deck: Deck, ch: Change) -> bool:
    return ch.zone == "side" and bool(ch.category) and is_outside_category(deck, str(ch.category))


def _elsewhere(deck: Deck, ch: Change, rows: list[Any]) -> bool:
    if not _names_side(deck, ch):
        return False
    want = side_category_for(deck, ch).casefold()
    return all((_primary(c) or "").casefold() != want for c in rows)


def _own_rows(deck: Deck, chs: list[Change], rows: list[Any]) -> bool:
    return any(
        c.pinned
        or c.beside is not None
        or ((c.finish or _marked(c)) and (rows or len(chs) > 1))
        or (rows and _names_side(deck, c) and _row_grown_by(deck, rows, c) is not _row_grown(deck, rows))
        for c in chs
    ) or (
        _added_apart(chs)
        and (
            not rows
            or chs[0].zone == "side"
            or len({id(_row_grown(deck, rows, _all_categories([c]))) for c in chs}) > 1
        )
    )


def joins_side_rows(deck: Deck, changes: list[Change]) -> list[Change]:
    out = []
    for ch in changes:
        rows = [c for c in deck.side_cards if front_face(c.name).lower() == front_face(ch.card_name).lower()]
        plain = ch.action == "add" and not (
            ch.pinned or ch.finish or _marked(ch) or ch.back or ch.beside is not None
        )
        if (
            plain
            and rows
            and _elsewhere(deck, ch, rows)
            and len(_adds_of(changes, ch.card_name, "side")) == 1
        ):
            ch = dataclasses.replace(ch, category=None, categories=())
        out.append(ch)
    return out


ONE_AFTER_THE_OTHER = (
    "“{name}”: one change can't take copies out or set their number and also add copies with a printing, "
    "finish, color tag, mana value or category of their own. Make the two changes one after the other."
)


def _refuse_counts_with_own_rows(deck: Deck, changes: list[Change], after: dict[str, dict[str, int]]) -> None:
    adds: dict[tuple[str, str], list[Change]] = {}
    for ch in changes:
        if ch.action == "add":
            adds.setdefault((ch.zone, front_face(ch.card_name).lower()), []).append(ch)
    for (zone, face), chs in adds.items():
        rows = [c for c in deck.cards_in(zone) if front_face(c.name).lower() == face]
        if not _own_rows(deck, chs, rows):
            continue
        before = sum(c.quantity for c in rows)
        added = sum(c.quantity or 1 for c in chs)
        want = sum(n for name, n in after[zone].items() if front_face(name).lower() == face)
        if want < before + added or (not rows and want != added):
            raise DeckError("invalid", ONE_AFTER_THE_OTHER.format(name=chs[0].card_name))


def as_moves(deck: Deck, changes: list[Change]) -> list[Change]:
    of_card: dict[tuple[str, str], list[int]] = {}
    for i, ch in enumerate(changes):
        of_card.setdefault((ch.zone, front_face(ch.card_name).casefold()), []).append(i)
    out: dict[int, Change | None] = dict(enumerate(changes))
    for (zone, face), places in of_card.items():
        chs = [changes[i] for i in places]
        adds = [ch for ch in chs if ch.action == "add"]
        less = [ch for ch in chs if ch.action in ("remove", "set_quantity")]
        rows = [c for c in deck.cards_in(zone) if front_face(c.name).casefold() == face]
        have = sum(c.quantity for c in rows)
        if not rows or not adds or len(less) != 1 or less[0].relation_id:
            continue
        named = [_all_categories([ch]) for ch in adds]
        filed = {(_primary(c) or "").casefold() for c in rows}
        whole = {_category_words(c.categories) for c in rows}
        if not any(
            cats and (filed != {cats[0].casefold()} or (cats[1:] and whole != {_category_words(cats)}))
            for cats in named
        ):
            continue
        asked = less[0].quantity
        left = max(0, have - asked if asked else 0) if less[0].action == "remove" else int(asked or 0)
        if left >= have:
            continue
        add = adds[0]
        plain = Change("add", add.card_name, add.quantity, add.category, zone=zone, categories=add.categories)
        if left or len(adds) > 1 or add != plain or (add.quantity or 1) != have:
            raise DeckError("invalid", ONE_AFTER_THE_OTHER.format(name=add.card_name))
        move = Change(
            "set_category", add.card_name, category=named[0][0], zone=zone, categories=add.categories
        )
        out |= {i: move if changes[i] is add else None for i in places}
    return [ch for ch in out.values() if ch is not None]


def _marked(ch: Change) -> bool:
    return bool(ch.label) or ch.mana_value is not None


def _own_flags(ch: Change) -> AddFlags:
    return AddFlags(bool(ch.companion), bool(ch.flipped_default), ch.mana_value)


def _row_grown_by(deck: Deck, rows: list[Any], ch: Change) -> Any | None:
    if (ch.back and ch.pinned) or ch.beside is not None:
        return None
    if _names_side(deck, ch) or (ch.zone == "side" and ch.pinned):
        want = side_category_for(deck, ch).casefold()
        rows = [c for c in rows if (_primary(c) or "").casefold() == want]
    ordered = [
        c
        for c in _rows_grown_first(deck, rows, _all_categories([ch]))
        if (not ch.label or _same_label(c.label, ch.label))
        and (ch.mana_value is None or _same_mana_value(c.custom_cmc, ch.mana_value))
    ]
    if not ch.pinned:
        return next((c for c in ordered if not ch.finish or (c.modifier or "Normal") == ch.finish), None)
    printing = (str(ch.set_code).lower(), str(ch.collector_number), ch.finish or "Normal")
    return next(
        (
            c
            for c in ordered
            if (str(c.set_code).lower(), str(c.collector_number), c.modifier or "Normal") == printing
        ),
        None,
    )


def _rows_grown_first(deck: Deck, rows: list[Any], categories: Any = None) -> list[Any]:
    premier = deck.premier_keys()
    zone = _in_premier(premier, categories)
    asked = str((list(categories or []) or [""])[0]).casefold()
    return sorted(
        rows,
        key=lambda c: (
            _in_premier(premier, c.categories) != zone,
            bool(asked) and (_primary(c) or "").casefold() != asked,
        ),
    )


def _row_grown(deck: Deck, rows: list[Any], categories: Any = None) -> Any:
    return _rows_grown_first(deck, rows, categories)[0]


def _counted_entries(deck: Deck, rows: list[Any], qty: int, categories: Any = None) -> list[dict[str, Any]]:
    primary, *extras = _rows_kept_first(deck, rows)
    more = qty - sum(c.quantity for c in rows)
    if more > 0:
        grown = _row_grown(deck, rows, categories)
        return [_entry("modify", grown, grown.quantity + more)]
    out = []
    for card in (*reversed(extras), primary):
        off = min(card.quantity, -more)
        more += off
        if off:
            left = card.quantity - off
            out.append(_entry("modify" if left else "remove", card, left))
    return out


def _tag_words(label: str | None) -> str:
    return f"color tag {label_text(label)}" if label else "no color tag"


def _added_as(chs: list[Change], cats: list[str] | None = None) -> str:
    copies: dict[str, int] = {}
    tagged = len({label_text(ch.label) if ch.label else "" for ch in chs}) > 1
    for i, ch in enumerate(chs):
        printing = ch.printing_label().strip(" ()")
        said = f"as {printing}" if printing else "without a named printing"
        if tagged:
            said += f", {_tag_words(ch.label)}"
        if cats and cats[i]:
            said += f", in {cats[i]}"
        copies[said] = copies.get(said, 0) + (ch.quantity or 1)
    if len(copies) == 1 and not any(cats or ()):
        return chs[0].printing_label()
    parts = [f"{n} {said}" for said, n in copies.items()]
    return f" ({'; '.join(parts)})"


def _row_words(c: Any, *, whole: bool = False) -> str:
    name, colour = split_label(c.label or "")
    tagged = name or (whole and colour not in ("", DEFAULT_LABEL_COLOUR))
    filed = ", ".join(x for x in map(clean_text, c.categories or []) if x) if whole else _primary(c)
    said = [
        f"{(c.set_code or '').upper()} {c.collector_number or ''}".strip(),
        c.modifier or "Normal",
        f"color tag {label_text(c.label) if whole else name}" if tagged else "",
        f"in {filed}" if filed else "",
        f"mana value {mana_value_text(c.custom_cmc)}" if c.custom_cmc is not None else "",
        *(words for _field, key, _ark, words in SWITCHES.values() if getattr(c, key, False)),
        "with a card note" if c.notes else "",
    ]
    return ", ".join(x for x in said if x)


def _rows_words(rows: list[Any]) -> list[str]:
    short = [_row_words(c) for c in rows]
    return [_row_words(c, whole=True) if short.count(w) > 1 else w for w, c in zip(short, rows, strict=True)]


def _taken_from(deck: Deck, name: str, zone: str, left: int) -> tuple[str | None, list[dict[str, Any]]]:
    rows = [c for c in deck.cards_in(zone) if c.name.lower() == name.lower()]
    if len(rows) < 2:
        return None, []
    cut = _counted_entries(deck, rows, left)
    by_id = {c.relation_id: c for c in rows}
    gone = [by_id[e["deckRelationId"]] for e in cut if e["action"] == "remove"]
    noted = [note_row(c) for c in gone if c.notes]
    words = _rows_words(rows)
    if len(set(words)) < 2:
        return None, noted
    said = []
    for e in cut:
        row = by_id[e["deckRelationId"]]
        said.append(f"{row.quantity - e['modifications']['quantity']} from the row {words[rows.index(row)]}")
    return f"({'; '.join(said)})", noted


def _pinned_entries(
    payload: list[dict[str, Any]],
    name: str,
    qty: int,
    existing: list[Any],
    pins: list[dict[str, Any]],
    flags: AddFlags | None,
    side: bool = False,
    label: str | None = None,
) -> tuple[int, list[Any]]:
    grown: dict[int, int] = {}
    new: dict[tuple[Any, ...], dict[str, Any]] = {}
    for pin in pins:
        want_cat = str((pin.get("categories") or [""])[0] or "").casefold() if side else None
        fits = [
            i
            for i, c in enumerate(existing)
            if not pin.get("back")
            and c.card_id == pin["cardid"]
            and (c.modifier or "Normal") == pin["modifier"]
            and (want_cat is None or str((c.categories or [""])[0] or "").casefold() == want_cat)
        ]
        if fits:
            row = next((i for i in fits if existing[i].relation_id == pin.get("relation_id")), fits[0])
            grown[row] = grown.get(row, 0) + int(pin["quantity"])
        else:
            own = (pin.get("label"), pin.get("flags"), category_key(pin.get("categories")))
            first = new.setdefault((pin["cardid"], pin["modifier"], want_cat, own), {**pin, "quantity": 0})
            first["quantity"] += int(pin["quantity"])
    over = qty - sum(c.quantity for c in existing) - sum(int(pin["quantity"]) for pin in pins)
    if grown and len(grown) == len(existing) and over > 0:
        grown[0] += over
    for i, more in grown.items():
        payload.append(_entry("modify", existing[i], existing[i].quantity + more))
        qty -= existing[i].quantity + more
    for pin in new.values():
        payload.append(
            _add_entry(
                pin["cardid"],
                pin["quantity"],
                pin.get("categories"),
                pin["modifier"],
                pin.get("flags", flags) or NO_FLAGS,
                pin.get("label", label),
            )
        )
        qty -= pin["quantity"]
    rest = [c for i, c in enumerate(existing) if i not in grown]
    if qty < sum(c.quantity for c in rest):
        raise DeckError("invalid", f"The pinned add of “{name}” does not match the planned count.")
    return qty, rest


def _add_entry(
    cardid: int,
    qty: int,
    categories: list[str] | None,
    modifier: str,
    flags: AddFlags = NO_FLAGS,
    label: str | None = None,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "action": "add",
        "cardid": cardid,
        "patchId": uuid.uuid4().hex,
        "categories": list(categories or []),
        "modifications": {
            "quantity": qty,
            "companion": flags.companion,
            "flippedDefault": flags.flipped_default,
            "modifier": modifier,
        },
    }
    if label is not None:
        entry["modifications"]["label"] = label
    if flags.mana_value is not None:
        entry["modifications"]["customCmc"] = flags.mana_value
    return entry


def add_labels(changes: list[Change], counts: dict[str, int], zone: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for ch in changes:
        if ch.action == "add" and ch.zone == zone and ch.label:
            out[next((k for k in counts if k.lower() == ch.card_name.lower()), ch.card_name)] = ch.label
    return out


def label_mismatches(changes: list[Change], deck: Deck, verified: Deck) -> list[str]:
    had = {c.relation_id for c in deck.cards}
    out: list[str] = []

    def face(name: str) -> str:
        return front_face(name).lower()

    def counted(name: str, zone: str) -> bool:
        return any(
            x.action in ("remove", "set_quantity") and (x.zone, face(x.card_name)) == (zone, name)
            for x in changes
        )

    def with_tag(d: Deck, ch: Change) -> int:
        rows = [c for c in d.cards_in(ch.zone) if face(c.name) == face(ch.card_name)]
        return sum(c.quantity for c in rows if _same_label(c.label, ch.label))

    for ch in changes:
        if ch.action != "add" or not (ch.label or ch.mana_value is not None):
            continue
        name = face(ch.card_name)
        new = [c for c in verified.cards_in(ch.zone) if c.relation_id not in had and face(c.name) == name]
        adds = [x for x in changes if x.action == "add" and (x.zone, face(x.card_name)) == (ch.zone, name)]
        if ch.label and not all(any(_same_label(c.label, x.label) for x in adds) for c in new):
            out.append(f"the color tag on {ch.card_name}")
        if ch.label and not counted(name, ch.zone):
            tagged = sum(x.quantity or 1 for x in adds if _same_label(x.label, ch.label))
            if (
                with_tag(verified, ch) - with_tag(deck, ch) < tagged
                and f"the color tag on {ch.card_name}" not in out
            ):
                out.append(f"the color tag on {ch.card_name}")
        if ch.mana_value is not None and not all(
            any(_same_mana_value(c.custom_cmc, x.mana_value) for x in adds) for c in new
        ):
            out.append(f"the mana value of {ch.card_name}")
    return out


def add_flags(changes: list[Change], counts: dict[str, int], zone: str) -> dict[str, AddFlags]:
    out: dict[str, AddFlags] = {}
    for ch in changes:
        if ch.action != "add" or ch.zone != zone:
            continue
        if not (ch.companion or ch.flipped_default or ch.mana_value is not None):
            continue
        key = next((k for k in counts if k.lower() == ch.card_name.lower()), ch.card_name)
        was = out.get(key, NO_FLAGS)
        out[key] = AddFlags(
            was.companion or ch.companion,
            was.flipped_default or ch.flipped_default,
            was.mana_value if ch.mana_value is None else ch.mana_value,
        )
    return out


def _entry(action: str, card: Any, qty: int, categories: list[str] | None = None) -> dict[str, Any]:
    mods: dict[str, Any] = {
        "quantity": qty,
        "companion": bool(getattr(card, "companion", False)),
        "flippedDefault": bool(getattr(card, "flipped_default", False)),
        "modifier": card.modifier or "Normal",
        "label": getattr(card, "label", ""),
    }
    if getattr(card, "custom_cmc", None) is not None:
        mods["customCmc"] = card.custom_cmc
    return {
        "action": action,
        "cardid": card.card_id,
        "deckRelationId": card.relation_id,
        "patchId": uuid.uuid4().hex,
        "categories": list(card.categories if categories is None else categories),
        "modifications": mods,
    }


CUSTOM_CARD_ACTIONS = ("add", "remove", "set_quantity")
MAX_CUSTOM_CARD_CHANGES = 20
MAX_CUSTOM_COPIES = 99


def parse_custom_card_changes(raw: Any, *, back_ok: bool = False) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise DeckError("invalid", "changes must be a non-empty list.")
    if len(raw) > MAX_CUSTOM_CARD_CHANGES:
        raise DeckError("invalid", f"At most {MAX_CUSTOM_CARD_CHANGES} custom card changes at once.")
    out: list[dict[str, Any]] = []
    seen: set[int] = set()
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise DeckError("invalid", f"Change {i}: must be an object.")
        action = item.get("action")
        if action not in CUSTOM_CARD_ACTIONS:
            raise DeckError("invalid", f"Change {i}: action must be one of {', '.join(CUSTOM_CARD_ACTIONS)}.")
        cid = item.get("custom_card_id")
        if isinstance(cid, str) and is_digits(cid.strip()):
            cid = int(cid.strip())
        if not isinstance(cid, int) or isinstance(cid, bool) or cid < 1:
            raise DeckError("invalid", f"Change {i}: custom_card_id must be the custom card's ID (a number).")
        if cid in seen:
            raise DeckError(
                "invalid", f"Change {i}: custom card {cid} is named twice; give one change per card."
            )
        seen.add(cid)
        qty = item.get("quantity")
        back = back_ok and action == "add" and item.get("back") is True
        label: str | None = None
        mana: dict[str, Any] = {}
        if action == "remove":
            qty = None
            if item.get("label") is not None or "mana_value" in item:
                raise DeckError("invalid", f"Change {i}: a remove takes no label or mana_value.")
        else:
            if item.get("label") is not None:
                label = _parse_label_change(
                    i, "", {"label": item["label"], "color": item.get("color")}, back=back
                ).label
            if "mana_value" in item:
                mana = {
                    "mana_value": _parse_mana_value_change(
                        i, "", {"mana_value": item["mana_value"]}, back=back
                    ).mana_value
                }
            qty = 1 if qty is None and action == "add" else qty
        if qty is None and action == "set_quantity":
            pass
        elif action != "remove":
            if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= MAX_CUSTOM_COPIES:
                raise DeckError(
                    "invalid", f"Change {i}: quantity must be a whole number from 1 to {MAX_CUSTOM_COPIES}."
                )
        counts = action == "remove" or (action == "set_quantity" and qty is not None)
        shown = _seen_count(i, item) if counts else None
        cat = item.get("category")
        if cat is not None and not isinstance(cat, str):
            raise DeckError("invalid", f"Change {i}: category must be text.")
        cat = clean_text(cat or "")
        if len(cat) > 60:
            raise DeckError("invalid", f"Change {i}: a category name is at most 60 characters.")
        if action == "remove" and cat:
            raise DeckError("invalid", f"Change {i}: a remove takes no category.")
        out.append(
            {
                "action": action,
                "custom_card_id": cid,
                "quantity": qty,
                "category": cat or None,
                "label": label,
                **({"categories": _names_back(i, item)} if back and item.get("categories") else {}),
                **mana,
                **({"seen": shown} if shown is not None else {}),
            }
        )
    return out


def _names_back(i: int, item: dict[str, Any]) -> list[str]:
    raw = item["categories"]
    names = [clean_text(n) for n in raw if isinstance(n, str)] if isinstance(raw, list) else []
    if not names or len(names) > 50 or any(not n or len(n) > 200 for n in names):
        raise DeckError("invalid", f"Change {i}: categories must be a list of category names.")
    return list(dict.fromkeys(names))


def custom_card_rows(
    deck: Deck, wanted: list[dict[str, Any]], names: dict[int, str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    premier = {c.casefold() for c in deck.premier_categories()}
    by_id: dict[int, list[Any]] = {}
    for c in deck.custom_cards:
        if c.custom_card_id is not None:
            by_id.setdefault(c.custom_card_id, []).append(c)
    plan: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for w in wanted:
        cid, action, cat = int(w["custom_card_id"]), w["action"], w.get("category")
        have = by_id.get(cid, [])
        if len(have) > 1:
            raise DeckError(
                "invalid",
                f"“{have[0].name}” is in this deck in {len(have)} rows; change it on Archidekt.",
            )
        cur = have[0] if have else None
        if action == "add":
            if cid not in names:
                raise DeckError(
                    "not_found",
                    f"Custom card {cid} is not one of your custom cards, so it can't be added. Only "
                    "your own custom cards (Archidekt lists, Custom cards) go in a deck.",
                )
            if cur is not None:
                raise DeckError(
                    "invalid",
                    f"“{cur.name}” is already in this deck ({cur.quantity}); use set_quantity to change "
                    "its count.",
                )
            name, before, after = names[cid], 0, int(w["quantity"])
            was: list[str] = []
            now = list(w.get("categories") or ([cat] if cat else []))
            label_was, cmc_was = "", None
        else:
            if cur is None:
                raise DeckError("invalid", f"Custom card {cid} isn't in this deck.")
            name, before = cur.name, cur.quantity
            after = 0 if action == "remove" else int(w["quantity"] or before)
            if w.get("seen") is not None:
                _refuse_other_count(name, after, int(w["seen"]), before)
            was = list(cur.categories)
            now = [cat] if cat else list(was)
            label_was, cmc_was = cur.label or "", cur.custom_cmc
        label_now = label_was if w.get("label") is None else w["label"]
        cmc_now = w["mana_value"] if "mana_value" in w else cmc_was
        same_label = _same_label(label_was, label_now)
        same_cmc = _same_mana_value(cmc_was, cmc_now)
        if action == "set_quantity" and after == before and now == was and same_label and same_cmc:
            raise DeckError("invalid", f"“{name}” already has {before} in this deck; nothing would change.")
        plan.append(
            {
                "action": action,
                "custom_card_id": cid,
                "quantity": after,
                "categories": now,
                "label": label_now,
                "mana_value": cmc_now,
            }
        )
        row: dict[str, Any] = {
            "kind": "custom_card",
            "action": action,
            "custom_card_id": cid,
            "name": name,
            "before": before,
            "after": after,
            "category_before": ", ".join(was),
            "category": ", ".join(now),
        }
        if action != "remove" and not same_label:
            row["label_before"], row["label"] = label_text(label_was), label_text(label_now)
        if action != "remove" and not same_cmc:
            row["mana_value_before"], row["mana_value"] = mana_value_text(cmc_was), mana_value_text(cmc_now)
        if any(c.casefold() in premier for c in was + now):
            row["commander_zone"] = True
        rows.append(row)
    return plan, rows


def custom_card_line(r: dict[str, Any]) -> str:
    name = clean_text(str(r.get("name") or ""))
    count = f"{int(r.get('before') or 0)} -> {int(r.get('after') or 0)}"
    was, now = str(r.get("category_before") or ""), str(r.get("category") or "")
    if r.get("action") == "add":
        where = f"category “{now}”" if now else "no category given (Archidekt files it)"
        return f"Add custom card “{name}”: {count}, {where}{_custom_extras(r)}"
    if r.get("action") == "remove":
        return f"Remove custom card “{name}”: {count}" + (f", from “{was}”" if was else "")
    if was != now:
        where = f", category “{was or 'none'}” -> “{now}”"
    else:
        where = f", category “{now}”" if now else ""
    return f"Custom card “{name}”: {count}{where}{_custom_extras(r)}"


def _custom_extras(r: dict[str, Any]) -> str:
    out = ""
    if "label" in r:
        out += f", color tag {clean_text(str(r.get('label_before')))} -> {clean_text(str(r.get('label')))}"
    if "mana_value" in r:
        out += f", mana value {r.get('mana_value_before')} -> {r.get('mana_value')}"
    return out


def custom_row_add(row: Any) -> dict[str, Any]:
    return {
        "action": "add",
        "cardid": None,
        "customCardId": row.custom_card_id,
        "categories": list(row.categories),
        "patchId": uuid.uuid4().hex,
        "modifications": {
            "quantity": row.quantity,
            "modifier": row.modifier or "Normal",
            "customCmc": row.custom_cmc,
            "companion": bool(row.companion),
            "flippedDefault": bool(row.flipped_default),
            "label": row.label,
        },
    }


def custom_categories_off(source: Deck, copy: Deck) -> list[str]:
    now = {s["name"].casefold(): s for s in category_states(copy)}
    used = {n.casefold() for c in source.custom_cards for n in c.categories}
    flags = ("isPremier", "includedInDeck", "includedInPrice")
    return [
        f"category “{s['name']}” (its settings)"
        for s in category_states(source)
        if (key := s["name"].casefold()) in used
        and key in now
        and any(now[key][flag] != s[flag] for flag in flags)
    ]


def left_out_customs_text(names: list[str]) -> str:
    one = len(names) == 1
    return (
        f"The copy does not hold {len(names)} custom card{'' if one else 's'} made by another Archidekt "
        f"member ({', '.join(f'“{n}”' for n in names)}). Only their maker can add {'it' if one else 'them'}."
    )


BACKUP_WITHOUT_CUSTOMS = "The backup copy does not hold all of this deck's custom cards."


def custom_card_entry(p: dict[str, Any], row: Any) -> dict[str, Any]:
    if p["action"] == "add":
        return {
            "action": "add",
            "cardid": None,
            "customCardId": p["custom_card_id"],
            "categories": list(p["categories"]),
            "patchId": uuid.uuid4().hex,
            "modifications": {
                "quantity": p["quantity"],
                "modifier": "Normal",
                "customCmc": p.get("mana_value"),
                "companion": False,
                "flippedDefault": False,
                "label": p.get("label") or NO_LABEL,
            },
        }
    return {
        "action": "remove" if p["action"] == "remove" else "modify",
        "cardid": None,
        "customCardId": p["custom_card_id"],
        "deckRelationId": row.relation_id,
        "patchId": uuid.uuid4().hex,
        "categories": list(p["categories"]),
        "modifications": {
            "quantity": p["quantity"] or row.quantity,
            "modifier": row.modifier or "Normal",
            "customCmc": p["mana_value"] if "mana_value" in p else row.custom_cmc,
            "companion": bool(row.companion),
            "flippedDefault": bool(row.flipped_default),
            "label": (p["label"] or NO_LABEL) if "label" in p else row.label,
        },
    }


def custom_card_mismatches(plan: list[dict[str, Any]], names: dict[int, str], verified: Deck) -> list[str]:
    by_id: dict[int, list[Any]] = {}
    for c in verified.custom_cards:
        if c.custom_card_id is not None:
            by_id.setdefault(c.custom_card_id, []).append(c)
    out: list[str] = []
    for p in plan:
        have = by_id.get(p["custom_card_id"], [])
        name = have[0].name if have else names.get(p["custom_card_id"], f"custom card {p['custom_card_id']}")
        total = sum(c.quantity for c in have)
        if total != p["quantity"]:
            out.append(f"“{name}” ({total} in the deck, not {p['quantity']})")
        elif (
            p["quantity"]
            and p["categories"]
            and not any(category_key(c.categories) == category_key(p["categories"]) for c in have)
        ):
            got = ", ".join(have[0].categories) or "none"
            out.append(f"“{name}” (category “{got}”, not “{', '.join(p['categories'])}”)")
        elif (
            p["quantity"] and have and "label" in p and not _same_label(have[0].label or "", p["label"] or "")
        ):
            out.append(
                f"“{name}” (color tag {label_text(have[0].label or '')}, not {label_text(p['label'] or '')})"
            )
        elif (
            p["quantity"]
            and have
            and "mana_value" in p
            and not _same_mana_value(have[0].custom_cmc, p["mana_value"])
        ):
            out.append(
                f"“{name}” (mana value {mana_value_text(have[0].custom_cmc)}, "
                f"not {mana_value_text(p['mana_value'])})"
            )
    return out


def row_key(c: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(c.get("name", "")).casefold(),
        str(c.get("set_code") or "").casefold(),
        str(c.get("collector_number") or ""),
    )


def row_and_finish(c: dict[str, Any]) -> tuple[str, str, str, str]:
    return (*row_key(c), str(c.get("finish") or ("Foil" if c.get("foil") else "")))


DETAIL_SAID = {"description": "description", "edh_bracket": "bracket", "unlisted": "setting Unlisted"}


def card_marks(c: dict[str, Any]) -> tuple[bool, bool, float | None]:
    mana = c.get("mana_value")
    return bool(c.get("companion")), bool(c.get("back_face")), None if mana is None else float(mana)


def _marks_text(c: dict[str, Any]) -> str | None:
    companion, back, mana = card_marks(c)
    said = [
        " ".join(
            x for x in (str(c.get("set_code") or "").upper(), str(c.get("collector_number") or "")) if x
        ),
        str(c.get("finish") or ("Foil" if c.get("foil") else "")),
        "companion" if companion else "",
        "back face shown" if back else "",
        f"mana value {mana_value_text(mana)}" if mana is not None else "",
    ]
    return f" ({', '.join(x for x in said if x)})" if any(said) else None


def _marks_not_kept(now: Deck, cards: list[dict[str, Any]]) -> list[str]:
    want: Counter[tuple[str, Any]] = Counter()
    for c in cards:
        want[(front_face(str(c["name"])).casefold(), card_marks(c))] += int(c["quantity"])
    got: Counter[tuple[str, Any]] = Counter()
    for vc in now.cards:
        mana = None if vc.custom_cmc is None else float(vc.custom_cmc)
        got[(front_face(vc.name).casefold(), (bool(vc.companion), bool(vc.flipped_default), mana))] += (
            vc.quantity
        )
    names = {
        front_face(str(c["name"])).casefold(): str(c["name"])
        for c in cards
        if any(card_marks(c)[:2]) or c.get("mana_value") is not None
    }
    return [
        f"{name} (companion, back face or mana value)"
        for low, name in names.items()
        if any(got[k] != n for k, n in want.items() if k[0] == low)
    ]


def new_deck_entries(
    cards: list[dict[str, Any]],
    resolve: dict[tuple[str, str, str], int],
    modifiers: dict[tuple[str, str, str, str], str] | None = None,
) -> list[dict[str, Any]]:
    out = []
    for c in cards:
        key = row_key(c)
        out.append(
            {
                "action": "add",
                "cardid": resolve[key],
                "patchId": uuid.uuid4().hex,
                "categories": list(c.get("categories") or []),
                "modifications": {
                    "quantity": int(c["quantity"]),
                    "companion": bool(c.get("companion")),
                    "flippedDefault": bool(c.get("back_face")),
                    **({"customCmc": c["mana_value"]} if c.get("mana_value") is not None else {}),
                    "modifier": (modifiers or {}).get(
                        row_and_finish(c), c.get("finish") or ("Foil" if c.get("foil") else "Normal")
                    ),
                    **({"label": c["label"]} if c.get("label") else {}),
                },
            }
        )
    return out


def deck_to_text(deck: Deck, *, zone: str = "main") -> str:
    cards = [
        ListCard(
            quantity=c.quantity,
            name=c.name,
            set_code=c.set_code,
            collector_number=c.collector_number,
            categories=list(c.categories)
            + (["Commander"] if deck.is_commander(c) and "Commander" not in c.categories else []),
            foil=c.modifier.lower() in ("foil", "etched"),
            finish=c.modifier.capitalize() if c.modifier.lower() in ("foil", "etched") else "",
            zone="main" if deck.in_deck(c) else "side",
        )
        for c in deck.cards
    ]
    return to_text(cards, zone=zone)


_FINISH_MARKS = {"foil": " *F*", "etched": " *E*"}


def _written_states(deck: Deck) -> list[dict[str, Any]]:
    out = []
    for c in deck.categories:
        if isinstance(c, dict) and isinstance(c.get("name"), str) and c["name"]:
            state = category_state(c)
            if "includedInPrice" not in c:
                state["includedInPrice"] = state["includedInDeck"]
            out.append({k: v for k, v in state.items() if k != "id"})
    return out


def _own_settings(state: dict[str, Any]) -> bool:
    if state["name"] in SIDE_CATEGORIES:
        return bool(state["includedInDeck"] or state["includedInPrice"] or state["isPremier"])
    premier = state["isPremier"] and state["name"] != COMMANDER
    return bool(premier or not state["includedInDeck"] or not state["includedInPrice"])


def category_settings(deck: Deck) -> list[dict[str, Any]]:
    return [s for s in _written_states(deck) if _own_settings(s)]


def deck_to_archidekt_text(deck: Deck) -> str:
    states = {s["name"]: s for s in _written_states(deck)}
    lines: list[tuple[str, str, str, str]] = []
    for c in deck.cards:
        line = f"{c.quantity}x {clean_text(c.name.replace(chr(94), chr(32)))}"
        if c.set_code:
            line += f" ({clean_text(c.set_code)})"
            if c.collector_number:
                line += f" {clean_text(c.collector_number)}"
        line += _FINISH_MARKS.get(c.modifier.lower(), "")
        cats = []
        for cat in c.categories:
            name = clean_category(cat)
            if not name:
                continue
            cats.append(marked_category(name, states.get(cat)))
        if cats:
            line += " [" + ",".join(cats) + "]"
        label = clean_text(c.label).replace("^", " ").strip()
        if label and _tag_key(label) != ("", ""):
            line += f" ^{label}^"
        lines.append((c.name.casefold(), c.set_code, c.collector_number, line))
    lines.sort()
    return "\n".join(line for *_, line in lines) + ("\n" if lines else "")


class _Duplicate(Exception):
    def __init__(self, proposal_id: str):
        super().__init__(proposal_id)
        self.proposal_id = proposal_id


def _dedupe(fn: Any) -> Any:

    @wraps(fn)
    async def run(self: DeckService, sub: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return await fn(self, sub, *args, **kwargs)
        except _Duplicate as dup:
            out = self.describe(sub, dup.proposal_id)
            no = out.get("board_no")
            out["duplicate_of"] = dup.proposal_id
            out["note"] = (
                (f"Already waiting as #{no}" if no else "Already waiting")
                + ": this exact change was proposed before and has not been decided, so no second "
                "copy was made."
            )
            return out

    return run


class DeckService:
    def __init__(self, settings: Settings, db: Database, client: ArchidektClient):
        self.settings = settings
        self.db = db
        self.client = client
        self.fernet = Fernet(settings.fernet_key.encode())
        self._deck_locks: dict[str, asyncio.Lock] = {}
        self._write_turns: WeakValueDictionary[tuple[str, str], asyncio.Lock] = WeakValueDictionary()
        self._being_made: dict[str, tuple[str, dict[str, Any], list[dict[str, Any]]]] = {}
        self._deleting: dict[str, set[int]] = {}
        self._running: dict[str, asyncio.Task[Any]] = {}
        self._assistant_rows: dict[str, tuple[str, str, int]] = {}
        self._assistant_unsaved: set[str] = set()
        self._plan_calls: dict[tuple[str, str, str], list[float]] = {}
        self._progress: dict[str, dict[str, Any]] = {}
        self.batches = batch.Batches()
        self._archidekt_in_flight: dict[str, int] = {}
        self._link_locks: dict[str, asyncio.Lock] = {}
        self._backups_made: dict[str, dict[str, str]] = {}
        self._delete_prep: dict[tuple[str, str], dict[str, Any]] = {}
        self._prep_tasks: set[asyncio.Task[None]] = set()
        self.max_archidekt_per_user = MAX_ARCHIDEKT_PER_USER
        self.archidekt_slot_wait = ARCHIDEKT_SLOT_WAIT
        self._slot_waiters: dict[str, list[tuple[int, int, asyncio.Future[None]]]] = {}
        self._slot_seq = 0
        self.archidekt_budget = RateBudget(settings.archidekt_calls_per_10_min)
        self.live = LiveSettings(settings, db)
        db.risk_source = self.stored_risk
        db.settle_risks()
        self.guessed_names: Callable[[str], dict[str, str]] | None = None
        self.known_cards: Callable[[list[str]], Awaitable[dict[str, bool | None]]] | None = None
        self._printings: dict[tuple[str, str, str, bool], tuple[float, Any]] = {}
        self.suggest_cards: Callable[[list[str]], Awaitable[dict[str, str]]] | None = None
        self.card_collection: Callable[[list[dict[str, str]]], Awaitable[tuple[list, list]]] | None = None
        self.collection_apply: Any = None
        self._precon_cache: tuple[float, dict[str, list[dict[str, Any]]]] | None = None
        self._tag_lookups: dict[str, tuple[float, list[str]]] = {}
        self.deck_lists = MemberCache(
            DECK_LIST_FRESH,
            DECK_LIST_STALE,
            keep_for=lambda rows: DECK_LIST_PARTIAL if getattr(rows, "unreadable", 0) else None,
        )
        self.deck_list_wait = DECK_LIST_COLD_WAIT
        self.folder_trees = MemberCache(DECK_LIST_FRESH, DECK_LIST_STALE)
        self._page_decks: dict[tuple[str, str], tuple[float, bytes]] = {}
        self._page_decks_gen = 0
        self._page_decks_dropped: dict[str, float] = {}
        self._page_refreshing: dict[tuple[str, str], asyncio.Task[Any]] = {}
        self._page_checked: dict[tuple[str, str], dict[str, bool]] = {}
        self._page_last: dict[tuple[str, str], tuple[float, bytes]] = {}
        self.page_deck_seconds = min(PAGE_DECK_SECONDS, float(settings.archidekt_cache_seconds))
        self.short_reads = ShortReads(
            SHORT_READ_SECONDS if float(settings.archidekt_cache_seconds) > 0 else 0.0
        )
        self.write_hooks: list[Callable[[str, str], None]] = []
        self.on_applied: Callable[[str, dict[str, Any], dict[str, Any]], None] | None = None
        self.read_hooks: list[Callable[[str, Deck], None]] = []
        from . import packages

        self.write_hooks.append(packages.forget)
        listeners = getattr(self.client, "write_listeners", None)
        if listeners is not None:
            listeners.append(self._on_archidekt_write)
            listeners.append(self._note_deck_write)
            self.client.failed_write_listeners.append(self._note_deck_write)
        self._touched: dict[str, float] = {}
        self._deck_writes: dict[str, float] = {}
        self.out_of_date: Callable[[str], int | None] | None = None
        self.social: Any = None

    def _on_archidekt_write(self, path: str) -> None:
        one = _DECK_WRITE_PATH.match(path)
        if one is not None:
            self._forget_page_deck(one.group(1))
        else:
            self._forget_page_decks()
        self._delete_prep.clear()
        sub = _acting_sub.get()
        if not sub:
            self.short_reads.clear()
            return
        self.short_reads.drop(sub)
        if not path.startswith("/collection"):
            self.deck_lists.drop(sub)
            self.folder_trees.drop(sub)
        for hook in self.write_hooks:
            hook(sub, path)

    def _note_deck_write(self, path: str) -> None:
        one = _DECK_WRITE_PATH.match(path)
        now = time.monotonic()
        self._deck_writes = {k: at for k, at in self._deck_writes.items() if now - at < WRITES_REMEMBERED}
        self._deck_writes[one.group(1) if one is not None else ANY_DECK] = now

    def _written_since(self, deck_id: str, began: float) -> bool:
        return any(self._deck_writes.get(k, began - 1) >= began for k in (str(deck_id), ANY_DECK))

    def write_turn(self, sub: str, what: str) -> asyncio.Lock:
        return self._write_turns.setdefault((sub, what), asyncio.Lock())

    def forget_member(self, sub: str) -> None:
        self.deck_lists.forget(sub)
        self.folder_trees.forget(sub)
        self.short_reads.forget(sub)
        self._forget_page_decks()
        for key in [k for k in self._page_last if k[0] == sub]:
            del self._page_last[key]
        for key in [k for k in self._delete_prep if k[0] == sub]:
            del self._delete_prep[key]
        from . import account_lists, custom_pictures, packages, profile_page

        profile_page.forget_all(sub)
        account_lists.forget_counts(sub)
        packages.forget(sub)
        custom_pictures.forget(sub)
        for hook in self.write_hooks:
            hook(sub, "")

    @asynccontextmanager
    async def archidekt_slot(self, sub: str | None, *, wait: float | None = None) -> AsyncIterator[None]:
        if not sub or _slot_holder.get() == sub:
            yield
            return
        await self._take_slot(sub, wait=wait)
        try:
            refused = self.budget_refusal(sub)
            if refused:
                err = DeckError("rate_limited", refused, retry_after=self.archidekt_budget.retry_after(sub))
                err.busy_cause = "budget"
                raise err
            token = _slot_holder.set(sub)
            try:
                yield
            finally:
                _slot_holder.reset(token)
        finally:
            self._give_slot(sub)

    def _slots_full(self, sub: str) -> DeckError:
        err = DeckError(
            "rate_limited",
            f"{self.max_archidekt_per_user} Archidekt actions for your account are still running "
            "or waiting their turn; wait for them to finish and try again.",
        )
        err.busy_cause = "member_slots"
        return err

    async def _take_slot(self, sub: str, *, wait: float | None = None) -> None:
        waiters = self._slot_waiters.get(sub, [])
        if self._archidekt_in_flight.get(sub, 0) < self.max_archidekt_per_user and not waiters:
            self._archidekt_in_flight[sub] = self._archidekt_in_flight.get(sub, 0) + 1
            return
        limit = self.archidekt_slot_wait if wait is None else min(wait, self.archidekt_slot_wait)
        if self.max_archidekt_per_user <= 0 or limit <= 0 or len(waiters) >= MAX_ARCHIDEKT_WAITING_PER_USER:
            raise self._slots_full(sub)
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._slot_seq += 1
        entry = (0 if page_turn.get() else 1, self._slot_seq, fut)
        heapq.heappush(self._slot_waiters.setdefault(sub, waiters), entry)
        try:
            await asyncio.wait_for(fut, limit)
        except BaseException as exc:
            if fut.done() and not fut.cancelled():
                self._give_slot(sub)
            else:
                self._drop_waiter(sub, entry)
            if isinstance(exc, TimeoutError):
                raise self._slots_full(sub) from None
            raise

    def _drop_waiter(self, sub: str, entry: tuple[int, int, asyncio.Future[None]]) -> None:
        waiters = self._slot_waiters.get(sub)
        if waiters is None:
            return
        if entry in waiters:
            waiters.remove(entry)
            heapq.heapify(waiters)
        if not waiters:
            self._slot_waiters.pop(sub, None)

    def _give_slot(self, sub: str) -> None:
        waiters = self._slot_waiters.get(sub)
        while waiters:
            _line, _seq, fut = heapq.heappop(waiters)
            if not fut.done():
                if not waiters:
                    self._slot_waiters.pop(sub, None)
                fut.set_result(None)
                return
        self._slot_waiters.pop(sub, None)
        left = self._archidekt_in_flight.get(sub, 1) - 1
        if left > 0:
            self._archidekt_in_flight[sub] = left
        else:
            self._archidekt_in_flight.pop(sub, None)

    def budget_refusal(self, sub: str) -> str | None:
        if self.archidekt_budget.take(sub):
            return None
        return (
            f"Your account has used its {self.archidekt_budget.per_window} Archidekt actions for "
            f"the last {ARCHIDEKT_BUDGET_WINDOW // 60} minutes; try again later."
        )

    def _sync_spend(self, sub: str) -> None:
        if not self.archidekt_budget.take(sub, keep=self.archidekt_budget.per_window // 4):
            raise DeckError("budget", "The deck sync waits while the member's Archidekt budget is low.")

    async def _link_attempt(self, sub: str, login: str, password: str) -> dict[str, Any]:
        since = int(time.time()) - LINK_FAILURE_WINDOW
        if self.db.count_audit(sub, "archidekt_link_failed", since) >= MAX_LINK_FAILURES:
            raise DeckError(
                "rate_limited",
                f"Too many failed Archidekt sign-ins in the last {LINK_FAILURE_WINDOW // 60} minutes. "
                "Wait a while, check your Archidekt username and password, then try again.",
            )
        try:
            async with self.archidekt_slot(sub):
                session: dict[str, Any] = await self.client.login(login, password)
        except ArchidektError as exc:
            if exc.kind in ("auth", "forbidden", "contract"):
                self._audit("archidekt_link_failed", sub=sub, detail={"error": exc.kind})
                raise DeckError("auth", "Archidekt did not accept that username and password.") from exc
            raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc
        return session

    async def link(self, sub: str, login: str, password: str) -> dict[str, Any]:
        async with self._link_locks.setdefault(sub, asyncio.Lock()):
            session = await self._link_attempt(sub, login, password)
        user = self.db.get_user(sub)
        refused = DeckError(
            "forbidden", "Your account can no longer link Archidekt here; nothing was stored."
        )
        allowed = user is not None and self.settings.grants_access(user.get("groups") or [])
        if not allowed or user.get("disabled_at"):
            raise refused
        if not self.db.save_link(
            sub,
            username=session["username"],
            user_id=session.get("user_id"),
            secret_enc=self._seal(sub, session["access"], session.get("refresh")),
            only_member=True,
        ):
            raise refused
        self._audit("archidekt_linked", sub=sub, detail={"archidekt_username": session["username"]})
        self._drop_backup_deletes_on_relink(sub)
        self.forget_member(sub)
        return self.status(sub)

    def unlink(self, sub: str) -> None:
        self.db.revoke_link(sub)
        self.forget_member(sub)
        self._audit("archidekt_unlinked", sub=sub)

    def status(self, sub: str) -> dict[str, Any]:
        row = self.db.get_link(sub)
        return {
            "linked": row is not None,
            "archidekt_username": row["archidekt_username"] if row else None,
            "linked_at": row["created_at"] if row else None,
            "last_used_at": row["last_used_at"] if row else None,
            "link_expires_at": self._expiry(sub, row["secret_enc"]) if row else None,
            "writes_enabled": self.settings.writes_enabled,
            "account_page": f"{self.settings.public_url}/account",
            **self.mode_info(sub),
        }

    def mode_of(self, sub: str, client_id: str | None = None) -> str:
        user = self.db.get_user(sub) or {}
        chosen = assistants.chosen_mode(self.db, sub, client_id) or user.get("approval_mode")
        return modes.effective_mode(
            chosen,
            default=str(self.live.get("approval_mode_default")),
            cap=str(self.live.get("approval_mode_max")),
        )

    def mode_info(self, sub: str) -> dict[str, Any]:
        mode = self.mode_of(sub, current_client.get())
        return {
            "approval_mode": mode,
            "approval_mode_label": modes.MODE_LABELS[mode],
            "approval_mode_note": modes.mode_help(
                mode,
                max_rows=int(self.live.get("auto_apply_max_rows")),
                big_rows=int(self.live.get("auto_big_edit_rows")),
            )
            + " The user sets it for each assistant on Assistants (Account).",
        }

    def _seal(self, sub: str, access: str, refresh: str | None) -> str:
        blob = {"p": SESSION_PURPOSE, "s": sub, "access": access, "refresh": refresh}
        return self.fernet.encrypt(json.dumps(blob).encode()).decode()

    def _open(self, sub: str, secret_enc: str, *, legacy: bool = False) -> dict[str, Any] | None:
        try:
            secret = json.loads(self.fernet.decrypt(secret_enc.encode()).decode())
        except (InvalidToken, ValueError, TypeError, UnicodeDecodeError):
            return None
        if not isinstance(secret, dict):
            return None
        sealed = secret.get("p") == SESSION_PURPOSE and secret.get("s") == sub
        is_legacy = "p" not in secret and "s" not in secret
        if not (sealed or (legacy and is_legacy)):
            return None
        return secret

    def _expiry(self, sub: str, secret_enc: str) -> int | None:
        secret = self._open(sub, secret_enc)
        if secret is None:
            return None
        refresh, access = secret.get("refresh"), secret.get("access")
        if isinstance(refresh, str) and refresh:
            return jwt_exp(refresh)
        return jwt_exp(access) if isinstance(access, str) else None

    def reseal_legacy_links(self) -> int:
        first = not self.db.audit_seen(SEALED_MARKER)
        n = dropped = 0
        for row in self.db.active_links():
            secret = self._open(row["sub"], row["secret_enc"], legacy=True)
            if secret is None or "p" in secret:
                continue
            access, refresh = secret.get("access"), secret.get("refresh")
            if first and isinstance(access, str) and access:
                sealed = self._seal(row["sub"], access, refresh if isinstance(refresh, str) else None)
                if self.db.update_link_secret(row["sub"], sealed, only_secret=row["secret_enc"]):
                    n += 1
            elif self.db.revoke_link(row["sub"], only_secret=row["secret_enc"]):
                self.db.audit(
                    "archidekt_link_unsealed", sub=row["sub"], detail={"reason": "session not sealed"}
                )
                dropped += 1
        if first:
            self.db.audit(SEALED_MARKER, detail={"resealed": n})
        if dropped:
            logger.warning("%d stored Archidekt session(s) were not sealed and were deleted", dropped)
        return n

    def purge_expired_links(self, now: float | None = None) -> int:
        now = time.time() if now is None else now
        n = 0
        for row in self.db.active_links():
            exp = self._expiry(row["sub"], row["secret_enc"])
            if (
                exp is not None
                and exp < now
                and self.db.revoke_link(row["sub"], only_secret=row["secret_enc"])
            ):
                self.db.audit("archidekt_link_expired", sub=row["sub"], detail={"reason": "session expired"})
                n += 1
        return n

    def _token(self, sub: str) -> tuple[str, dict[str, Any]]:
        row = self.db.get_link(sub)
        if row is None:
            raise DeckError("not_linked", refusals.not_linked(self.settings.public_url))
        secret = self._open(sub, row["secret_enc"])
        access = secret.get("access") if secret is not None else None
        if not isinstance(access, str) or not access:
            raise DeckError("not_linked", refusals.relink(self.settings.public_url))
        row["_secret"] = secret
        return access, row

    async def _call(self, sub: str, fn: Any, *args: Any, slot_wait: float | None = None) -> Any:
        async with self.archidekt_slot(sub, wait=slot_wait):
            return await self._call_unslotted(sub, fn, *args)

    async def _call_unslotted(self, sub: str, fn: Any, *args: Any, background: bool = False) -> Any:
        token, row = self._token(sub)
        refresh = (row.get("_secret") or {}).get("refresh")
        stored = {"secret_enc": row["secret_enc"]}

        def expire(reason: str) -> DeckError:
            if background:
                return DeckError("not_linked", refusals.relink(self.settings.public_url))
            if self.db.revoke_link(sub, only_secret=stored["secret_enc"]):
                self._audit("archidekt_link_expired", sub=sub, detail={"reason": reason})
            return DeckError("not_linked", refusals.relink(self.settings.public_url))

        async def refreshed(reason: str) -> str:
            if not isinstance(refresh, str) or not refresh:
                raise expire(f"{reason}, no refresh token")
            try:
                access = await self.client.refresh(refresh)
            except ArchidektError as exc:
                if exc.kind == "auth":
                    raise expire(f"{reason}, refresh rejected") from exc
                raise DeckError(exc.kind, str(exc), sent=False, retry_after=archidekt_wait(exc)) from exc
            new_enc = self._seal(sub, access, refresh)
            if not self.db.update_link_secret(sub, new_enc, only_secret=stored["secret_enc"]):
                try:
                    now_access, now_row = self._token(sub)
                except DeckError:
                    now_row = None
                if now_row is not None and _same_account(now_row, row):
                    stored["secret_enc"] = now_row["secret_enc"]
                    return now_access
                raise DeckError(
                    "not_linked",
                    "Your Archidekt link changed while this request ran. Nothing was sent; try again"
                    f" (the link is managed at {self.settings.public_url}/account).",
                )
            stored["secret_enc"] = new_enc
            detail = {"reason": reason, **({"by": "deck sync"} if background else {})}
            self._audit("archidekt_session_refreshed", sub=sub, detail=detail)
            return access

        exp = jwt_exp(token)
        if exp is None or exp - time.time() < 300:
            token = await refreshed("expiring")
        acting = _acting_sub.set(sub)
        quiet = no_retry.set(background or no_retry.get())
        try:
            try:
                result = await fn(token, *args)
            except ArchidektError as exc:
                if exc.kind != "auth":
                    raise
                token = await refreshed("rejected")
                result = await fn(token, *args)
        except ArchidektError as exc:
            if exc.kind == "auth":
                raise expire("rejected after refresh") from exc
            raise DeckError(
                exc.kind, str(exc), sent=exc.sent, retry_after=archidekt_wait(exc), http_status=exc.status
            ) from exc
        finally:
            no_retry.reset(quiet)
            _acting_sub.reset(acting)
        if not background:
            self._touch(sub)
        return result

    def _touch(self, sub: str) -> None:
        now = time.monotonic()
        if now - self._touched.get(sub, -TOUCH_LINK_INTERVAL) < TOUCH_LINK_INTERVAL:
            return
        self._touched[sub] = now
        if len(self._touched) > 10_000:
            self._touched = {sub: now}
        self.db.touch_link(sub)

    def _audit(self, event: str, *, sub: str | None = None, detail: dict[str, Any] | None = None) -> None:
        client_id = current_client.get()
        if client_id == BROWSER_CLIENT:
            detail = {**(detail or {}), "origin": "browser"}
        elif client_id == ADMIN_CLIENT:
            detail = {**(detail or {}), "origin": "admin", "by": "admin"}
        elif client_id:
            name = self.db.client_name(client_id)
            detail = {
                **(detail or {}),
                "origin": "app",
                **({"client_name": clean_text(name)[:80]} if name else {}),
            }
        self.db.audit(event, sub=sub, client_id=client_id, detail=detail)

    async def list_decks(self, sub: str, *, folder_names: bool = False) -> list[dict[str, Any]]:
        rows = await self.list_decks_quick(sub, wait=None, folder_names=folder_names)
        assert rows is not None
        return rows

    async def _deck_rows(
        self, sub: str, *, wait: float | None, prefer_fresh: bool = False, folder_names: bool = False
    ) -> DeckList | None:
        _token, row = self._token(sub)
        folder = self.backup_folder

        async def fetch() -> list[dict[str, Any]]:
            return await self._call(
                sub,
                lambda token, *_: self.client.list_decks(
                    token, row["archidekt_username"], row.get("archidekt_user_id"), backup_folder=folder
                ),
            )

        rows = await self.deck_lists.get(sub, fetch, wait=wait, prefer_fresh=prefer_fresh)
        if rows is None:
            return None
        unnamed = any(d.get("folder_id") is not None and not d.get("folder") for d in rows)
        info = None
        if unnamed:
            info = await self._folder_tree_now(sub, wait=wait)
        out = self._marked(sub, rows, self._backup_folder_ids(sub, info))
        if folder_names and unnamed:
            if info is None:
                out.folder_names_unread = True
            else:
                names = {f["id"]: f["name"] for f in info["folders"] if f["depth"] > 0}
                for d in out:
                    if d.get("folder_id") is not None and not d.get("folder"):
                        d["folder"] = names.get(d["folder_id"])
        return out

    def _marked(
        self, sub: str, rows: list[dict[str, Any]], backup_ids: set[int], last_read: float | None = None
    ) -> DeckList:
        unreadable = getattr(rows, "unreadable", 0)
        known = self.db.backup_copies(sub)
        out = []
        for d in rows:
            d = dict(d)
            if d.get("folder_id") in backup_ids:
                d["backup"] = True
            if d["id"] in known:
                d["backup"] = True
                d["backup_of"] = known[d["id"]]["deck_id"]
                d["snapshot_id"] = known[d["id"]]["snapshot_id"]
            out.append(d)
        return DeckList(
            out, complete=getattr(rows, "complete", False) is True, unreadable=unreadable, last_read=last_read
        )

    def last_deck_list(self, sub: str) -> DeckList | None:
        self._token(sub)
        held = self.deck_lists.last(sub, DECK_LIST_LAST)
        if held is None:
            return None
        tree = self.folder_trees.last(sub, DECK_LIST_LAST)
        backup_ids = (
            {f["id"] for f in self._flatten_folders(tree[1]).get("folders", []) if f.get("backup")}
            if tree is not None and tree[1] is not None
            else set()
        )
        rows = self._marked(sub, held[1], backup_ids, last_read=held[0])
        return DeckList(
            [d for d in rows if not d.get("backup")], complete=False, unreadable=0, last_read=held[0]
        )

    async def _folder_tree_now(self, sub: str, *, wait: float | None) -> dict[str, Any] | None:
        slot_wait = None if page_turn.get() else 0.0

        async def fetch() -> dict[str, Any]:
            return await self._call(sub, self.client.folder_tree, slot_wait=slot_wait)

        try:
            tree = await self.folder_trees.get(sub, fetch, wait=wait)
        except DeckError:
            return None
        return None if tree is None else self._flatten_folders(tree)

    def _backup_folder_ids(self, sub: str, info: dict[str, Any] | None) -> set[int]:
        if info is None:
            held = self.folder_trees.last(sub, DECK_LIST_LAST)
            info = self._flatten_folders(held[1]) if held is not None and held[1] is not None else None
        return {f["id"] for f in (info or {}).get("folders", []) if f.get("backup")}

    async def mark_packages(self, sub: str, rows: list[dict[str, Any]]) -> bool:
        from . import packages

        _token, link = self._token(sub)
        username, user_id = link["archidekt_username"], link.get("archidekt_user_id")

        for d in rows:
            d.setdefault("package", None)
        found: list[dict[str, Any]] = []
        try:
            for page in range(1, MAX_PACKAGE_PAGES + 1):
                body = await self._call(
                    sub,
                    lambda token, *_, p=page: self.client.packages_list(token, owner=username, page=p),
                )
                found += [
                    r for r in body["results"] if isinstance(r, dict) and is_digits(str(r.get("id") or ""))
                ]
                if not body.get("next"):
                    break
        except (DeckError, ArchidektError) as exc:
            logger.info("deck list: card packages not read (%s)", exc)
            return False
        by_id = {str(d["id"]): d for d in rows}
        for r in found:
            block = r.get("cardPackage") if isinstance(r.get("cardPackage"), dict) else {}
            words = packages.text(block) if block else None
            have = by_id.get(str(r["id"]))
            if have is not None:
                have["package"] = words
            elif _owned_by(r.get("owner"), username, user_id):
                extra = list_row(r)
                extra.update(owner=username, package=words)
                rows.append(extra)
        rows.sort(key=lambda d: d.get("updated_at") or "", reverse=True)
        return True

    async def list_decks_quick(
        self, sub: str, *, wait: float | None = None, folder_names: bool = False
    ) -> list[dict[str, Any]] | None:
        rows = await self._deck_rows(sub, wait=wait, folder_names=folder_names)
        if rows is None:
            return None
        out = DeckList(
            [d for d in rows if not d.get("backup")], complete=rows.complete, unreadable=rows.unreadable
        )
        out.folder_names_unread = rows.folder_names_unread
        return out

    async def backup_copies(
        self,
        sub: str,
        *,
        deck_id: str | None = None,
        wait: float | None = None,
        prefer_fresh: bool = False,
    ) -> list[dict[str, Any]] | None:
        rows = await self._deck_rows(sub, wait=wait, prefer_fresh=prefer_fresh)
        if rows is None:
            return None
        copies = [d for d in rows if d.get("backup")]
        if deck_id:
            names = {str(d.get("name", "")) for d in rows if d["id"] == str(deck_id)}

            def of_this_deck(d: dict[str, Any]) -> bool:
                if d.get("backup_of"):
                    return d["backup_of"] == str(deck_id)
                return any(str(d.get("name", "")).startswith(n + " (backup ") for n in names)

            copies = [d for d in copies if of_this_deck(d)]
        return copies

    async def on_archidekt(self, sub: str, *, wait: float | None = None) -> dict[str, Any] | None:
        return self._listed(sub, await self._deck_rows(sub, wait=wait, prefer_fresh=True))

    def _listed(self, sub: str, rows: Any) -> dict[str, Any] | None:
        _token, link = self._token(sub)
        read_at = self.deck_lists.fetched_at(sub)
        if rows is None or read_at is None or not link.get("archidekt_user_id"):
            return None
        if not rows.complete or len(rows) >= MAX_LIST_PAGES * 50:
            return None
        return {
            "ids": {str(d["id"]) for d in rows},
            "read_at": read_at,
            "account_id": str(link["archidekt_user_id"]),
            "username": str(link.get("archidekt_username") or ""),
            "linked_at": int(link.get("created_at") or 0),
        }

    def backup_gone(self, sub: str, backup_id: str) -> bool:
        copy = self.db.backup_copies(sub).get(str(backup_id))
        if copy is None:
            return False
        snaps = self.db.list_snapshots(sub, 50, deck_id=str(copy["deck_id"]))
        snap = next((x for x in snaps if str(x.get("backup_deck_id") or "") == str(backup_id)), None)
        rows, _fresh = self.deck_lists.peek(sub)
        try:
            listed = self._listed(sub, rows)
        except DeckError:
            return False
        return snap is not None and bool(mark_gone([snap], listed)[0].get("backup_gone"))

    def decks_fetched_at(self, sub: str) -> float | None:
        return self.deck_lists.fetched_at(sub)

    def reread_deck_list(self, sub: str) -> None:
        rows, _state = self.deck_lists.peek(sub)
        if getattr(rows, "unreadable", 0):
            self.deck_lists.drop(sub)

    async def get_deck(self, sub: str, deck_id: str) -> Deck:
        deck_id = _clean_deck_id(deck_id)
        began = time.monotonic()
        deck: Deck = await self._call(sub, self.client.get_deck, deck_id)
        deck.read_began = began
        return deck

    async def get_own_deck(self, sub: str, deck_id: str) -> Deck:
        return self._require_own(sub, await self.get_deck(sub, deck_id))

    def _require_own(self, sub: str, deck: Deck) -> Deck:
        _token, link = self._token(sub)
        owned = owns_deck(deck, link)
        if owned is None:
            raise DeckError("contract", "Archidekt did not say who owns this deck, so it cannot be edited.")
        if not owned:
            raise DeckError(
                "forbidden",
                f"Deck {deck.id} belongs to {deck.owner or 'another Archidekt account'}, not to your "
                "linked account. "
                "Use get_deck to read it.",
            )
        return deck

    async def get_any_deck(self, sub: str | None, deck_ref: str, *, fresh: bool = False) -> Deck:
        deck_id = _clean_deck_id(deck_ref)
        linked: DeckError | None = None
        if sub and self.db.get_link(sub):
            try:
                return await self.get_deck(sub, deck_id)
            except DeckError as exc:
                if exc.kind not in ("not_found", "auth", "forbidden", "not_linked"):
                    raise
                if exc.kind == "not_linked":
                    linked = exc
        async with self.archidekt_slot(sub):
            try:
                if fresh:
                    deck = await self.client.get_deck(None, deck_id, fresh=True)
                else:
                    deck = await self.client.get_deck(None, deck_id)
                if linked is not None and sub and self.db.get_link(sub) is None:
                    return dataclasses.replace(deck, link_notice=str(linked))
                return deck
            except ArchidektError as exc:
                if linked is not None and exc.kind in ("not_found", "auth", "forbidden"):
                    raise DeckError(linked.kind, str(linked)) from exc
                if exc.kind == "auth" and not (sub and self.db.get_link(sub)):
                    raise DeckError(
                        "not_linked",
                        "Archidekt shows this deck to signed-in readers only. "
                        + refusals.not_linked(self.settings.public_url)
                        + ".",
                    ) from exc
                raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc

    def archidekt_busy(self) -> bool:
        return bool(self._archidekt_in_flight) or bool(self._running) or self.client.pacer.busy()

    def being_made(self, deck_id: str, sub: str | None = None) -> str | None:
        made = self._being_made.get(str(deck_id))
        if made is None:
            return None
        owner, progress, entries = made
        if sub is not None and sub != owner:
            return None
        sent = int(progress.get("sent_entries") or 0)
        cards = sum(int(e["modifications"]["quantity"]) for e in entries[:sent])
        total = sum(int(e["modifications"]["quantity"]) for e in entries)
        return f"This deck is still being made: {cards} of {total} cards added so far."

    def refuse_while_made(self, deck_id: str) -> None:
        notice = self.being_made(deck_id)
        if notice is not None:
            raise DeckError("deck_being_made", f"{notice} Try again once it is done.")

    def is_running(self, proposal_id: str) -> bool:
        return proposal_id in self._running

    def deck_busy(self, sub: str, deck_id: str) -> bool:
        lock = self._deck_locks.get(f"{sub}:{deck_id}")
        return (lock is not None and lock.locked()) or self.db.deck_applying(sub, deck_id)

    def deck_saving(self, sub: str, deck_id: str) -> int:
        if not self.deck_busy(sub, deck_id):
            return 0
        rows = self.db.list_proposals(sub, 100, deck_id=str(deck_id), states=("applying",))
        return max(1, sum(len(r.get("changes") or []) for r in rows))

    async def sync_deck_list(self, sub: str, *, wait: float = 120.0) -> list[dict[str, Any]] | None:
        value, state = self.deck_lists.peek(sub)
        if state == "fresh":
            return [dict(d) for d in value]
        self._sync_spend(sub)
        _token, row = self._token(sub)
        folder = self.backup_folder

        async def fetch() -> list[dict[str, Any]]:
            return await self._call_unslotted(
                sub,
                lambda token, *_: self.client.list_decks(
                    token, row["archidekt_username"], row.get("archidekt_user_id"), backup_folder=folder
                ),
                background=True,
            )

        rows = await self.deck_lists.refreshed(sub, fetch, wait=wait)
        return None if rows is None else [dict(d) for d in rows]

    async def sync_read_deck(self, sub: str, deck_id: str) -> Deck:
        deck_id = _clean_deck_id(deck_id)
        self._sync_spend(sub)
        deck: Deck = await self._call_unslotted(sub, self.client.get_deck, deck_id, background=True)
        return deck

    async def sync_read_any_deck(self, sub: str, deck_id: str) -> Deck:
        deck_id = _clean_deck_id(deck_id)
        self._sync_spend(sub)
        try:
            deck: Deck = await self._call_unslotted(sub, self.client.get_deck, deck_id, background=True)
            return deck
        except DeckError as exc:
            if exc.kind not in ("not_found", "auth", "forbidden", "not_linked"):
                raise
        quiet = no_retry.set(True)
        try:
            return await self.client.get_deck(None, deck_id, fresh=True)
        except ArchidektError as exc:
            raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc
        finally:
            no_retry.reset(quiet)

    def proposal_risk(self, sub: str, row: dict[str, Any]) -> tuple[str, str]:
        kind = row.get("kind") or "edit"
        risk, why = modes.risk_of(kind, row.get("rows"), max_rows=int(self.live.get("auto_apply_max_rows")))
        if risk not in modes.MEMBER_ONLY and self.rewritten_by_another_app(sub, row):
            return "high", "was changed by another app after it was made"
        return risk, why

    @staticmethod
    def unjudged(row: dict[str, Any]) -> bool:
        return (row.get("kind") or "edit") in ("edit", "collection") and row.get("rows") is None

    def stored_risk(self, row: dict[str, Any]) -> tuple[str, str]:
        if self.unjudged(row):
            return modes.UNJUDGED, ""
        risk, why, _mode, _allowed = self._assistant_policy(str(row.get("owner_sub") or ""), row)
        return risk, why

    def _assistant_policy(self, sub: str, row: dict[str, Any]) -> tuple[str, str, str, bool]:
        kind = row.get("kind", "edit")
        risk, why = modes.risk_of(kind, row.get("rows"), max_rows=int(self.live.get("auto_apply_max_rows")))
        mode = self.mode_of(sub, row.get("created_by_client"))
        if risk not in modes.MEMBER_ONLY and self.rewritten_by_another_app(sub, row):
            return "high", "was changed by another app after it was made", mode, False
        if risk not in modes.MEMBER_ONLY and self.press_reason(sub, row):
            return risk, why, mode, False
        wait = modes.auto_waits(
            kind,
            row.get("rows"),
            big_rows=int(self.live.get("auto_big_edit_rows")),
            changes=row.get("changes") if isinstance(row.get("changes"), dict) else None,
        )
        if mode == "auto" and wait and risk not in modes.MEMBER_ONLY:
            why = wait
        allowed = modes.assistant_may_apply(mode, risk, auto_wait=wait)
        if allowed and row.get("state") == "pending":
            over = self._over_the_window(sub, row, mode)
            if over:
                return risk, over, mode, False
        return risk, why, mode, allowed

    def _over_the_window(self, sub: str, row: dict[str, Any], mode: str) -> str | None:
        rows = row.get("rows")
        if not isinstance(rows, list):
            return None
        limit = int(self.live.get("auto_big_edit_rows" if mode == "auto" else "auto_apply_max_rows"))
        own = _counted_rows(rows)
        target = str(row.get("deck_id") or "")
        for pid in list(self._assistant_unsaved):
            self._forget_assistant_rows(pid)
        earlier = self.db.assistant_applied_rows(sub, target, int(time.time()) - AUTO_WINDOW_SECONDS)
        earlier += sum(
            n for who, deck, n in list(self._assistant_rows.values()) if (who, deck) == (sub, target)
        )
        if not earlier or earlier + own <= limit:
            return None
        return (
            f"would bring the rows assistants applied here without your press in 24 hours to "
            f"{earlier + own}, more than {limit}"
        )

    def press_reason(self, sub: str, row: dict[str, Any]) -> str | None:
        if row.get("state") != "pending":
            return None
        replaced = next(
            (c for c in board.hold_causes(row.get("status_reason")) if c.startswith("replaces:")), None
        )
        if row.get("status") == "held" and replaced:
            other = replaced.split(":", 2)[1]
            no = self.db.proposal_board_numbers(sub, [other]).get(other)
            return f"would replace {f'#{no}' if no else 'a change'}, which was applied"
        if self._takes_over_another_app(sub, row):
            return "includes or replaces a change another app made or changed"
        later = self._replaced_by_waiting(sub, row["id"])
        if later is not None:
            return f"would be replaced by {board.number(later)}, which also waits"
        if row.get("status") == "held":
            return "is held because a change it depends on didn't go through"
        first = self._first_step_not_applied(sub, row["id"])
        if first is not None:
            if first.get("board_no"):
                return f"waits for #{first['board_no']}, which is not applied"
            return "waits for a change it depends on, which is not applied"
        return None

    def _replaced_by_waiting(self, sub: str, proposal_id: str) -> dict[str, Any] | None:
        return board.replaced_by_waiting(self.db, sub, proposal_id)

    def replace_links(self, sub: str, row: dict[str, Any]) -> dict[str, Any]:
        note = board.replace_note(self.db, sub, row)
        return {"replace_note": note} if note else {}

    def _takes_over_another_app(self, sub: str, row: dict[str, Any]) -> bool:
        creator = row.get("created_by_client")
        for link in self.db.proposal_links(sub, [row["id"]]):
            if link["proposal_id"] == row["id"] and link["kind"] == "replaces":
                if _made_by_another_app(self.db.get_proposal(link["other_id"], sub) or {}, creator):
                    return True
        return False

    def _first_step_not_applied(self, sub: str, proposal_id: str) -> dict[str, Any] | None:
        return board.first_step_not_applied(self.db, sub, proposal_id)

    def _status_fields(self, sub: str, row: dict[str, Any]) -> dict[str, Any]:
        status = row.get("status")
        text = board.status_text(self.db, sub, row)
        return {"status": status, "status_reason": text, "status_at": row.get("status_at")}

    def _forget_page_decks(self) -> None:
        self._page_decks.clear()
        self._page_decks_gen += 1

    def _forget_page_deck(self, deck_id: str) -> None:
        for key in [k for k in self._page_decks if k[1] == deck_id]:
            del self._page_decks[key]
        if len(self._page_decks_dropped) >= PAGE_DECKS_MAX:
            self._page_decks_dropped.clear()
            self._page_decks_gen += 1
        self._page_decks_dropped[deck_id] = time.monotonic()

    def _keep_page_deck(self, key: tuple[str, str], deck: Deck, gen: int, started: float) -> None:
        if self.page_deck_seconds <= 0 or gen != self._page_decks_gen:
            return
        if self._page_decks_dropped.get(key[1], -1.0) >= started:
            return
        if key not in self._page_decks and len(self._page_decks) >= PAGE_DECKS_MAX:
            oldest = min(self._page_decks, key=lambda k: self._page_decks[k][0])
            self._page_decks.pop(oldest, None)
        kept = pickle.dumps(deck)
        self._page_decks[key] = (time.monotonic(), kept)
        if key not in self._page_last and len(self._page_last) >= PAGE_DECKS_MAX:
            oldest = min(self._page_last, key=lambda k: self._page_last[k][0])
            self._page_last.pop(oldest, None)
        self._page_last[key] = (time.time(), kept)

    async def _read_page_deck(self, sub: str, deck_ref: str, key: tuple[str, str], *, fresh: bool) -> Deck:
        gen, started = self._page_decks_gen, time.monotonic()
        deck = await (
            self.get_any_deck(sub, deck_ref, fresh=True) if fresh else self.get_any_deck(sub, deck_ref)
        )
        if sub:
            self.recheck_waiting(sub, deck)
            for hook in self.read_hooks:
                try:
                    hook(sub, deck)
                except DatabaseBusy:
                    say_busy("a deck read hook")
                except Exception:
                    logger.exception("a deck read hook failed")
        self._keep_page_deck(key, deck, gen, started)
        return deck

    def _refresh_page_deck(
        self, sub: str, deck_ref: str, key: tuple[str, str], *, fresh: bool = False
    ) -> None:
        running = self._page_refreshing.get(key)
        if running is not None and not running.done():
            return
        shown = self._page_decks.get(key)
        self._page_checked.pop(key, None)

        async def run() -> None:
            try:
                deck = await self._read_page_deck(sub, deck_ref, key, fresh=fresh)
            except DeckError as exc:
                if exc.kind not in ("unavailable", "rate_limited"):
                    self._page_decks.pop(key, None)
                self._page_checked[key] = {"changed": False, "failed": True}
                logger.info("background re-read of a deck page failed: %s", exc.kind)
                return
            changed = shown is None or pickle.dumps(deck) != shown[1]
            if len(self._page_checked) >= PAGE_DECKS_MAX:
                self._page_checked.clear()
            self._page_checked[key] = {"changed": changed, "failed": False}

        task = asyncio.get_running_loop().create_task(run(), context=contextvars.Context())
        self._page_refreshing[key] = task
        task.add_done_callback(
            lambda t: self._page_refreshing.get(key) is t and self._page_refreshing.pop(key)
        )

    async def page_deck(self, sub: str, deck_ref: str, *, fresh: bool = False) -> Deck:
        deck, _how = await self.page_deck_view(sub, deck_ref, fresh=fresh)
        return deck

    async def page_deck_view(
        self, sub: str, deck_ref: str, *, fresh: bool = False, pull: bool = False
    ) -> tuple[Deck, dict[str, Any]]:
        ttl = self.page_deck_seconds
        key = (sub, _clean_deck_id(deck_ref))
        hit = self._page_decks.get(key)
        if pull:
            fresh = True
            if hit is not None and ttl > 0 and time.monotonic() - hit[0] < PAGE_DECK_PULL_FLOOR:
                return pickle.loads(hit[1]), {}
        elif hit is not None and ttl > 0:
            age = time.monotonic() - hit[0]
            if age < (max(ttl, PAGE_DECK_RELOAD) if fresh else ttl):
                return pickle.loads(hit[1]), {}
            if age < PAGE_DECK_STALE:
                self._refresh_page_deck(sub, deck_ref, key, fresh=fresh)
                return pickle.loads(hit[1]), {"checking": True, "reload": fresh, "read_at": time.time() - age}
        try:
            return await self._read_page_deck(sub, deck_ref, key, fresh=fresh), {}
        except DeckError as exc:
            last = self._page_last.get(key) if exc.kind in ("unavailable", "rate_limited") else None
            if last is None or time.time() - last[0] > PAGE_DECK_LAST:
                raise
            return pickle.loads(last[1]), {"held_at": last[0], "refused": exc}

    async def page_check(self, sub: str, deck_ref: str, *, wait: float) -> dict[str, bool] | None:
        key = (sub, _clean_deck_id(deck_ref))
        running = self._page_refreshing.get(key)
        if running is not None and not running.done():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(running), wait)
        return self._page_checked.pop(key, None)

    async def page_deck_live(self, sub: str, deck_ref: str) -> tuple[Deck, dict[str, Any]]:
        deck, how = await self.page_deck_view(sub, deck_ref)
        if how.get("held_at") is not None:
            raise how["refused"]
        return deck, how

    async def page_own_deck(self, sub: str, deck_ref: str) -> tuple[Deck, dict[str, Any]]:
        deck, how = await self.page_deck_live(sub, deck_ref)
        return self._require_own(sub, deck), how

    def kept_page_deck(self, sub: str, deck_ref: str) -> Deck | None:
        hit = self._page_decks.get((sub, _clean_deck_id(deck_ref)))
        if hit is None or self.page_deck_seconds <= 0 or time.monotonic() - hit[0] >= self.page_deck_seconds:
            return None
        return pickle.loads(hit[1])

    async def read_page_deck(self, sub: str, deck_ref: str) -> Deck:
        key = (sub, _clean_deck_id(deck_ref))
        return await self._read_page_deck(sub, deck_ref, key, fresh=False)

    async def research_deck_text(self, sub: str, deck_ref: str) -> str:
        try:
            deck = await self.get_any_deck(sub, deck_ref)
        except DeckError as exc:
            if exc.kind != "not_found":
                raise
            deck_id = _clean_deck_id(deck_ref)
            link = self.db.get_link(sub)
            if link:
                raise DeckError(
                    "not_found",
                    f"Archidekt shows no deck {deck_id} to your linked account "
                    f"({link['archidekt_username']}) or to the public: the ID is wrong, or the deck is "
                    "someone else's private deck, which only its owner can read.",
                ) from exc
            raise DeckError(
                "not_found",
                f"Archidekt has no public deck {deck_id}: the ID is wrong, or the deck is private. If it "
                f"is your own private deck, link your Archidekt account at {self.settings.public_url}"
                "/account and try again.",
            ) from exc
        if not any(deck.is_commander(c) for c in deck.cards):
            raise DeckError(
                "invalid",
                f"Deck {deck.id} has no card in a Commander (premier) category, so its commander is not "
                "known. Put the commander in that category, or paste the list with the commander first.",
            )
        return front_faces(deck_to_text(deck))

    async def search_decks(self, sub: str | None, **query: Any) -> dict[str, Any]:
        async with self.archidekt_slot(sub):
            try:
                return await self.client.search_decks(**query)
            except ArchidektError as exc:
                raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc

    async def user_profile(self, sub: str | None, username: str) -> dict[str, Any] | None:
        username = re.sub(r"[^A-Za-z0-9_.@ -]", "", str(username or "")).strip()[:60]
        if not username:
            raise DeckError("invalid", "Give an Archidekt username.")
        async with self.archidekt_slot(sub):
            try:
                return await self.client.user_profile(username)
            except ArchidektError as exc:
                raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc

    @_dedupe
    async def propose(
        self,
        sub: str,
        deck_id: str,
        raw_changes: Any,
        *,
        row_flags: bool = False,
        source_row: dict[str, Any] | None = None,
        read: Deck | None = None,
        most: int = MAX_CHANGES,
        package: Deck | None = None,
        kept: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_id)
        refuse_row_and_whole(parse_changes(raw_changes, row_flags=row_flags, most=most, kept=kept))
        self._room_for_proposal(sub)
        deck = read if read is not None and read.id == deck_id else await self.get_own_deck(sub, deck_id)
        raw_changes = (
            await self._own_tag_colours(sub, raw_changes, TAG_ACTIONS)
            if row_flags
            else await self._tag_colours(
                sub,
                raw_changes,
                deck,
                waiting=[
                    ch
                    for row in self.drafts_of(sub, deck_id, current_client.get())
                    for ch in row["changes"] or []
                ],
            )
        )
        changes = parse_changes(raw_changes, row_flags=row_flags, most=most, kept=kept)
        if (click := one_click.get()) is not None:
            click["read"] = (time.monotonic(), deck.id, pickle.dumps(deck))
        if read is None:
            self.recheck_waiting(sub, deck)
        if not row_flags:
            _refuse_other_zone(deck, raw_changes)
            changes = as_moves(deck, changes)
        changes = from_seen(deck, changes)
        if row_flags:
            changes = joins_side_rows(deck, changes)
        changes = await self._own_finishes(sub, deck, changes)
        _before, _after, rows = plan_rows(deck, changes)
        rows, names_note = await self._check_names(sub, deck, changes, rows)
        rows, legality, after = await self._judge_rules(deck, changes, rows)
        rows, finish_note = await self._mark_not_made(sub, deck, changes, rows, package)
        if source_row is not None:
            rows = [source_row, *rows]
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": [c.as_dict() for c in changes],
                "deck_after": after,
            },
            rows,
        )
        self._audit("proposal_created", sub=sub, detail={"proposal_id": pid, "deck_id": deck.id})
        out = self._board_note(sub, self.describe(sub, pid), deck.id, rows, pid)
        note = _with_warnings(self._rules_note(changes, rows, legality, deck), names_note)
        note = _with_warnings(note, finish_note)
        return {**out, **note, "deck_after": after}

    async def _judge_rules(
        self, deck: Deck, changes: list[Change], rows: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[str], dict[str, Any]]:
        from . import deck_stats
        from .reports import deck_after

        after = deck_after(deck, changes)
        new = {c.name for c in after.cards if c.relation_id is None}
        if new and deck.format and self.card_collection is not None:
            try:
                found, _missing = await self.card_collection([{"name": n} for n in sorted(new)][:75])
            except Exception:
                logger.warning("card lookup for a proposal's legality failed", exc_info=True)
                found = []
            facts: dict[str, dict[str, Any]] = {}
            for card in found:
                full = str(card.get("name") or "")
                facts.setdefault(full.casefold(), card)
                facts.setdefault(front_face(full).casefold(), card)
            words = any(len(x) > 1 for c in deck.cards if deck.is_commander(c) for x in c.color_identity)
            after = dataclasses.replace(
                after,
                cards=[
                    _with_card_facts(c, facts.get(c.name.casefold()), words) if c.relation_id is None else c
                    for c in after.cards
                ],
            )
        now, then = deck_stats.compute(deck), deck_stats.compute(after)
        block = deck_after_block(now, then, after)
        if not deck.format:
            return rows, [], block
        problems = _new_problems(now["checks"], then["checks"])
        if not problems:
            return rows, [], block
        return mark_breaks(rows, problems), [p["problem"] for p in problems], block

    @staticmethod
    def _rules_note(
        changes: list[Change], rows: list[dict[str, Any]], legality: list[str], deck: Deck
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        warnings: list[str] = []
        if legality:
            out["legality_after"] = legality
            warnings += [f"Once applied, the deck would break its format's rules: {p}." for p in legality]
        same = unchanged_changes(changes, rows, deck)
        if same:
            out["unchanged"] = same
            warnings += unchanged_said(same)
        kept = categories_left_out(deck, changes)
        if kept:
            warnings.append(left_out_said(kept))
        if warnings:
            out["warnings"] = warnings
        return out

    @_dedupe
    async def propose_package(
        self,
        sub: str,
        deck_id: str,
        package_ref: str,
        *,
        categories: str = "package",
        skip_existing: bool = True,
        skip_outside_identity: bool = True,
        singleton: bool | None = None,
        color_tag: str | None = None,
        color: str | None = None,
    ) -> dict[str, Any]:
        from . import packages

        own = await self.get_own_deck(sub, _clean_deck_id(deck_id))
        tag = await self._package_tag(sub, own, color_tag, color) if (color_tag or "").strip() else None
        pkg_deck, changes, skipped = packages.adds(
            own,
            await self.get_any_deck(sub, package_ref),
            categories=categories,
            skip_existing=skip_existing,
            skip_outside_identity=skip_outside_identity,
            singleton=singleton,
            color_tag=tag,
        )
        line = _row(
            "package",
            package_id=pkg_deck.id,
            name=pkg_deck.name,
            text=packages.source_text(pkg_deck.name, changes, skipped),
            cards=list(dict.fromkeys(c["card_name"] for c in changes)),
            skipped=skipped,
        )
        if len(changes) > MAX_PACKAGE_CHANGES:
            raise DeckError(
                "invalid",
                f"“{pkg_deck.name}” has {len(changes):,} cards to add; at most {MAX_PACKAGE_CHANGES} go in "
                "at once. Split the package in two.",
            )
        return await self.propose(
            sub, deck_id, changes, source_row=line, most=MAX_PACKAGE_CHANGES, package=pkg_deck
        )

    async def _package_tag(self, sub: str, deck: Deck, name: str | None, color: str | None) -> str:
        from . import account_lists

        text = clean_text(str(name or ""))
        if color:
            return _package_label(text, color)
        for c in deck.cards:
            have, colour = split_label(c.label)
            if have.casefold() == text.casefold() and colour:
                return f"{have},{colour}"
        mine = await account_lists.read(self, sub, "color_tags")
        for t in mine.get("items") or []:
            if str(t.get("name") or "").casefold() == text.casefold():
                return _package_label(t["name"], t["color"])
        raise DeckError(
            "invalid",
            f"No color tag named “{text}” on this deck or in your color tags. Pick one, or give its color.",
        )

    async def plan_new_deck(
        self,
        sub: str,
        *,
        name: str,
        deck_format: str,
        cards: Any = None,
        decklist_text: str | None = None,
        csv_text: str | None = None,
        json_text: str | None = None,
        private: bool = True,
        theorycrafted: bool = False,
        game: str = "any",
        package: dict[str, Any] | None = None,
        folder_id: int | None = None,
        entries: list[dict[str, Any]] | None = None,
        parsed_package: dict[str, Any] | None = None,
        details: dict[str, Any] | None = None,
        not_back: list[str] | None = None,
    ) -> dict[str, Any]:
        name = clean_text(name or "")
        if not name:
            raise DeckError("invalid", "Give the new deck a name.")
        if len(name) > 120:
            raise DeckError("invalid", f"A deck name is at most 120 characters; this one has {len(name):,}.")
        fmt = str(deck_format or "commander").strip().lower()
        if fmt not in FORMAT_IDS:
            raise DeckError("invalid", f"deck_format must be one of: {', '.join(sorted(FORMAT_IDS))}.")
        extra = parse_details({"theorycrafted": theorycrafted, "game": game or "any"})
        pkg = parsed_package
        if package is not None:
            from . import packages

            pkg = packages.parse(package)
        if entries is None:
            if pkg is not None and cards is None and not (decklist_text or csv_text or json_text):
                cards = []
            entries = normalise_cards(
                cards=cards, decklist_text=decklist_text, csv_text=csv_text, json_text=json_text
            )
            own = [CUSTOM_NOT_BACK.format(name=n) for n in customs_named(json_text)]
            of_file, too_long = details_in_json(json_text)
            details = {**(details or {}), **of_file} or None
            own += [DESCRIPTION_LEFT_OUT.format(length=too_long, most=MAX_DESCRIPTION)] if too_long else []
            not_back = [*(not_back or []), *own] or None
        _token, link = self._token(sub)
        folder = None
        if folder_id is not None:
            if isinstance(folder_id, bool) or not is_digits(str(folder_id)):
                raise DeckError("invalid", "That folder is not in your Archidekt account.")
            _info, folder = await self._folder_in(sub, int(folder_id))
            if folder.get("backup"):
                raise DeckError("not_found", "That folder is not in your Archidekt account.")
        flags: dict[str, dict[str, Any]] = {}
        for c in entries:
            cat = c["categories"][0] if c["categories"] else ""
            if not cat or cat in SIDE_CATEGORIES:
                continue
            f = flags.setdefault(
                cat, {"name": cat, "includedInDeck": True, "includedInPrice": True, "isPremier": False}
            )
            if c.get("in_deck") is False:
                f["includedInDeck"] = False
            if c.get("no_price"):
                f["includedInPrice"] = False
        for c in entries:
            for f in c.pop("category_settings", []):
                if f["name"] in (COMMANDER, *SIDE_CATEGORIES):
                    if _own_settings(f):
                        flags[f["name"]] = f
                else:
                    flags[f["name"]] = f
        category_flags = [f for f in flags.values() if _own_settings(f)]
        seen: dict[str, str] = {}
        for f in category_flags:
            seen.setdefault(f["name"].casefold(), f["name"])
        kept_apart = [
            f
            for f in category_flags
            if f["name"] in (COMMANDER, *SIDE_CATEGORIES) or seen[f["name"].casefold()] != f["name"]
        ]
        category_flags = [f for f in category_flags if f not in kept_apart]
        not_back = [
            *(not_back or []),
            *(CATEGORY_NOT_BACK.format(name=f["name"], what=_settings_words(f)) for f in kept_apart),
        ]
        if len(category_flags) > MAX_NEW_CATEGORIES:
            raise DeckError(
                "invalid",
                f"The list flags {len(category_flags)} categories {{top}}, {{noDeck}} or {{noPrice}}; a "
                f"new deck can make at most {MAX_NEW_CATEGORIES} with their switches.",
            )
        for f in category_flags:
            if len(f["name"]) > MAX_CATEGORY:
                raise DeckError(
                    "invalid", f"A category name is 1 to {MAX_CATEGORY} characters: “{f['name'][:40]}…”."
                )
        total = sum(c["quantity"] for c in entries if c.get("in_deck", True))
        side = sum(c["quantity"] for c in entries) - total
        rows = [
            _row(
                "new_deck",
                name=name,
                format=fmt,
                format_label=format_label(fmt),
                cards=total,
                side_cards=side or None,
                private=bool(private),
                theorycrafted=extra["theorycrafted"] or None,
                game=GAME_LABELS.get(extra["game"]),
                package=_package_text(pkg),
                folder=str(folder.get("name") or "") if folder else None,
            )
        ]
        rows += [
            _row(
                "add",
                name=c["name"],
                qty=c["quantity"],
                printing=_marks_text(c),
                category=", ".join(c["categories"]) or None,
                zone=None if c.get("in_deck", True) else "side",
            )
            for c in entries
        ]
        for f in category_flags:
            row = _row(
                "deck_category", name=f["name"], create=True, counts=True if not f["includedInDeck"] else None
            )
            _flag_rows(row, None, f)
            rows.append(row)
        if details and fmt != "commander":
            details = {k: v for k, v in details.items() if k != "edh_bracket"}
        if details:
            blank = Deck("new", name, "", "", [], [], {}, format_id=FORMAT_IDS[fmt], format=fmt)
            rows += details_rows(blank, _details_asked(details))[1]
        rows += [_row("card_note", text=x) for x in not_back or []]
        changes = {
            "name": name,
            "format": fmt,
            "private": private,
            "cards": entries,
            "archidekt_username": link["archidekt_username"],
            "archidekt_user_id": link.get("archidekt_user_id"),
            **({"category_flags": category_flags} if category_flags else {}),
            **({"theorycrafted": True} if extra["theorycrafted"] else {}),
            **({"game": extra["game"]} if extra["game"] != "any" else {}),
            **({"package": pkg} if pkg else {}),
            **({"folder_id": int(folder["id"])} if folder else {}),
            **({"details": details} if details else {}),
            **({"not_back": list(not_back)} if not_back else {}),
        }
        return {"name": name, "changes": changes, "rows": rows, "cards": total, "side_cards": side}

    def waiting_new_deck_named(self, sub: str, name: str, *, package: bool) -> dict[str, Any] | None:
        client = current_client.get()
        if client in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            return None
        want = clean_text(name or "").strip().casefold()
        for line in reversed(self.db.pending_board(sub, "new")):
            if line.get("kind") != "create_deck" or line.get("created_by_client") != client:
                continue
            if str(line.get("deck_name") or "").strip().casefold() != want:
                continue
            row = self.db.get_proposal(line["id"], sub)
            changes = (row or {}).get("changes")
            if row is not None and isinstance(changes, dict) and bool(changes.get("package")) == package:
                return row
        return None

    def _replaceable_new_deck(self, sub: str, proposal_id: Any) -> dict[str, Any]:
        row = self.db.get_proposal(str(proposal_id or ""), sub)
        if row is None or row["state"] != "pending" or row["expires_at"] < int(time.time()):
            raise DeckError(
                "invalid",
                f"{proposal_id} is not a waiting proposal of this user, so nothing was replaced or proposed.",
            )
        if row.get("kind") != "create_deck":
            raise DeckError(
                "invalid",
                "Replaces names a waiting new deck or card package only. To change a waiting deck "
                "edit, use amend_proposal; nothing was proposed.",
            )
        return row

    def _already_waiting(self, sub: str, proposal_id: str, what: str) -> dict[str, Any]:
        out = self.describe(sub, proposal_id)
        no = out.get("board_no")
        out["duplicate_of"] = proposal_id
        out["note"] = (
            f"Already waiting as #{no}" if no else "Already waiting"
        ) + f": {what} was proposed before and has not been decided, so no second copy was made."
        return out

    async def _update_new_deck(
        self, sub: str, row: dict[str, Any], plan: dict[str, Any], *, version: int | None = None
    ) -> dict[str, Any]:
        pid = row["id"]
        if version is None and plan["changes"] == row.get("changes"):
            return self._already_waiting(sub, pid, "exactly this new deck")
        rows = plan["rows"]
        try:
            new = self.db.amend_proposal(
                pid,
                sub,
                expect_version=int(version if version is not None else row.get("version") or 1),
                changes=plan["changes"],
                rows=rows,
                diff_text=diff_of(rows),
                by_client=current_client.get(),
                what_changed=board.what_changed(row.get("rows"), rows),
                deck_name=plan["name"],
            )
        except ProposalVersionsFull:
            if version is not None:
                raise DeckError(
                    "versions_full",
                    f"This proposal already keeps {MAX_PROPOSAL_VERSIONS} earlier versions, so it cannot "
                    "be amended again. Call propose_new_deck with the whole new deck and pass replaces "
                    "with this one's ID; nothing was changed.",
                    proposal_id=pid,
                ) from None
            made = await self._save_new_deck(sub, plan)
            if made.get("duplicate_of"):
                return made
            done, _later = self.mark_replaced(sub, made["proposal_id"], [pid])
            return {**self.describe(sub, made["proposal_id"]), **({"replaced": done} if done else {})}
        if new is None:
            now = self.db.get_proposal(pid, sub)
            if now is not None and now["state"] == "pending":
                raise self._changed(now)
            raise self._not_pending(sub, pid, "amended")
        self.db.restart_expiry(pid, sub, int(time.time()) + self.expiry_seconds())
        self._audit(
            "proposal_amended", sub=sub, detail={"proposal_id": pid, "deck_id": "new", "version": new}
        )
        return self.describe(sub, pid)

    async def _save_new_deck(self, sub: str, plan: dict[str, Any]) -> dict[str, Any]:
        self._room_for_proposal(sub)
        pid = secrets.token_urlsafe(12)
        try:
            self._save_proposal(
                {
                    "id": pid,
                    "owner_sub": sub,
                    "kind": "create_deck",
                    "deck_id": "new",
                    "deck_name": plan["name"],
                    "baseline_fingerprint": "",
                    "changes": plan["changes"],
                },
                plan["rows"],
            )
        except _Duplicate as dup:
            return self._already_waiting(sub, dup.proposal_id, "this exact change")
        self._audit("proposal_created", sub=sub, detail={"proposal_id": pid, "kind": "create_deck"})
        return self.describe(sub, pid)

    async def propose_new_deck(
        self,
        sub: str,
        *,
        name: str,
        deck_format: str,
        cards: Any = None,
        decklist_text: str | None = None,
        csv_text: str | None = None,
        json_text: str | None = None,
        private: bool = True,
        theorycrafted: bool = False,
        game: str = "any",
        package: dict[str, Any] | None = None,
        folder_id: int | None = None,
        replaces: str | None = None,
        details: dict[str, Any] | None = None,
        not_back: list[str] | None = None,
    ) -> dict[str, Any]:
        target = self._replaceable_new_deck(sub, replaces) if replaces else None
        plan = await self.plan_new_deck(
            sub,
            name=name,
            deck_format=deck_format,
            cards=cards,
            decklist_text=decklist_text,
            csv_text=csv_text,
            json_text=json_text,
            private=private,
            theorycrafted=theorycrafted,
            game=game,
            package=package,
            folder_id=folder_id,
            details=details,
            not_back=not_back,
        )
        plan, names_note = await self._new_deck_names(sub, plan)
        if target is None:
            target = self.waiting_new_deck_named(
                sub, plan["name"], package=bool(plan["changes"].get("package"))
            )
        if target is None:
            return _with_warnings(await self._save_new_deck(sub, plan), names_note)
        before = int(target.get("version") or 1)
        out = _with_warnings(await self._update_new_deck(sub, target, plan), names_note)
        if out.get("duplicate_of") or out.get("proposal_id") != target["id"]:
            return out
        no = out.get("board_no")
        what = "card package" if plan["changes"].get("package") else "new deck"
        why = "replaces names it" if replaces else f"one named “{plan['name']}” was already waiting"
        return {
            **out,
            "updated_in_place": True,
            "replaced_version": before,
            "note": (
                f"Updated your waiting {what}{f' #{no}' if no else ''} to version {out['version']} instead "
                f"of making a second proposal, because {why}. The user approves this one proposal; "
                "older cards for it in the chat now say a newer version is below."
            ),
        }

    async def check_new_names(self, sub: str, names: list[str], *, look_up: bool = True) -> dict[str, Any]:
        names = list(dict.fromkeys(n for n in names if n and n != "?"))
        found: dict[str, bool | None] = {}
        if names and self.known_cards is not None:
            try:
                found = await self.known_cards(names)
            except Exception:
                logger.exception("card-name check failed")
        unknown = [n for n in names if found.get(n) is False]
        meant: dict[str, str] = {}
        if unknown and self.suggest_cards is not None:
            try:
                meant = await self.suggest_cards(unknown)
            except Exception:
                logger.warning("card-name suggestions failed", exc_info=True)
        missing: list[str] = []
        unchecked: list[str] = []
        unjudged = [Change(action="add", card_name=n) for n in names if found.get(n) is None]
        if unjudged and not unknown and look_up:
            missing, unchecked = await self._look_up_unjudged(sub, unjudged)
        return {"unknown": unknown, "meant": meant, "missing": missing, "unchecked": unchecked}

    async def _new_deck_names(self, sub: str, plan: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        cards = plan["changes"].get("cards") or []
        client = current_client.get()
        got = await self.check_new_names(
            sub,
            [str(c.get("name") or "") for c in cards],
            look_up=client not in (None, BROWSER_CLIENT, ADMIN_CLIENT),
        )
        if got["unknown"]:
            raise DeckError(
                "unknown_cards",
                no_card_called(got["unknown"], meant=got["meant"]) + " Nothing was proposed.",
                unknown_cards=got["unknown"],
                **({"did_you_mean": got["meant"]} if got["meant"] else {}),
            )
        missing, unchecked = got["missing"], got["unchecked"]
        plan, not_made = await self._new_deck_finishes(plan, cards)
        if not (missing or unchecked):
            return plan, {"finish_not_made": not_made, "warnings": not_made} if not_made else {}
        note: dict[str, Any] = {"warnings": list(not_made)}
        if not_made:
            note["finish_not_made"] = not_made
        if missing:
            one = len(missing) == 1
            note["missing_on_archidekt"] = missing[:NAMES_LISTED]
            note["warnings"].append(
                f"Archidekt doesn't have {_some_names(missing)}, so applying leaves "
                f"{'it' if one else 'them'} out (fix the {'name' if one else 'names'} with amend_proposal "
                "if a card was meant)."
            )
        if unchecked:
            note["unchecked_names"] = unchecked[:NAMES_LISTED]
            note["warnings"].append(
                f"Couldn't check that {_some_names(unchecked)} "
                + ("is a card on Archidekt." if len(unchecked) == 1 else "are cards on Archidekt.")
            )
        for key, names in (("missing_on_archidekt", missing), ("unchecked_names", unchecked)):
            if len(names) > NAMES_LISTED:
                note[f"{key}_total"] = len(names)
        return {**plan, "rows": mark_name_checks(plan["rows"], missing, unchecked)}, note

    async def _new_deck_finishes(
        self, plan: dict[str, Any], cards: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], list[str]]:
        asked = [
            Change(
                "add",
                str(c.get("name") or ""),
                set_code=c.get("set_code") or None,
                collector_number=c.get("collector_number") or None,
                finish=str(c.get("finish") or ("Foil" if c.get("foil") else "")) or None,
            )
            for c in cards
        ]
        found = await self._not_made(asked)
        said = {ch: f"{line} It goes in with a finish it has." for ch, line in found.items()}
        if not said:
            return plan, []
        left = iter(asked)
        rows = []
        for r in plan["rows"]:
            ch = next(left, None) if r.get("kind") == "add" else None
            rows.append({**r, "not_made": said[ch]} if ch in said else r)
        return {**plan, "rows": rows}, list(dict.fromkeys(said.values()))

    async def _refuse_unknown_cards(self, deck: Deck, changes: list[Change]) -> dict[str, bool | None]:
        checks = await card_name_checks(deck, changes, self.known_cards)
        unknown = [n for n, ok in checks.items() if ok is False]
        if unknown:
            raise DeckError("unknown_cards", no_card_called(unknown), unknown_cards=unknown)
        return checks

    def _printing_cached(self, ch: Change) -> Any:
        hit = self._printings.get(_printing_key(ch))
        ttl = NOT_FOUND_CACHE_TTL if hit is not None and hit[1] == NOT_ON_ARCHIDEKT else PRINTING_CACHE_TTL
        if hit is None or time.monotonic() - hit[0] > ttl:
            return None
        return hit[1]

    async def _lookup_printing(self, sub: str, ch: Change) -> Any:
        found = self._printing_cached(ch)
        if found is not None:
            return found
        try:
            found = await self._call(
                sub,
                lambda token, *_: self.client.resolve_card(
                    token,
                    ch.card_name,
                    set_code=ch.set_code if ch.pinned else None,
                    collector_number=ch.collector_number if ch.pinned else None,
                    require_printing=bool(ch.pinned),
                ),
            )
        except DeckError as exc:
            if exc.kind != "not_found":
                raise
            found = NOT_ON_ARCHIDEKT
        if len(self._printings) >= PRINTING_CACHE_SIZE:
            self._printings.pop(next(iter(self._printings)))
        self._printings[_printing_key(ch)] = (time.monotonic(), found)
        return found

    async def _resolved(self, sub: str, name: str) -> dict[str, Any]:
        found = await self._lookup_printing(sub, Change(action="add", card_name=name))
        if found == NOT_ON_ARCHIDEKT:
            raise DeckError("not_found", f"Archidekt doesn't have “{name}”.")
        return found

    async def _check_names(
        self, sub: str, deck: Deck, changes: list[Change], rows: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        checks = await self._refuse_unknown_cards(deck, changes)
        client = current_client.get()
        if not checks or client in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            return rows, {}
        adds = new_card_adds(deck, changes)
        missing: list[str] = []
        unchecked: list[str] = []
        asked, stop = 0, False
        deadline = time.monotonic() + CHECK_SECONDS
        for name, ch in adds.items():
            found = self._printing_cached(ch)
            if found is None and not stop and asked < CHECK_LOOKUPS:
                asked += 1
                try:
                    async with asyncio.timeout(max(0.1, deadline - time.monotonic())):
                        found = await self._lookup_printing(sub, ch)
                except (DeckError, TimeoutError):
                    stop = True
            if found == NOT_ON_ARCHIDEKT:
                missing.append(name)
            elif found is None and checks.get(name) is not True:
                unchecked.append(name)
        if not (missing or unchecked):
            return rows, {}
        note: dict[str, Any] = {"warnings": []}
        if missing:
            note["missing_on_archidekt"] = missing
            note["warnings"].append(
                "Archidekt doesn't have "
                + ", ".join(f"“{n}”" for n in missing)
                + (", so applying leaves it out." if len(missing) == 1 else ", so applying leaves them out.")
            )
        if unchecked:
            note["unchecked_names"] = unchecked
            note["warnings"].append(
                "Couldn't check that "
                + ", ".join(f"“{n}”" for n in unchecked)
                + (" is a card" if len(unchecked) == 1 else " are cards")
                + ", so this change waits for the user."
            )
        return mark_name_checks(rows, missing, unchecked), note

    async def _look_up_unjudged(self, sub: str, adds: list[Change]) -> tuple[list[str], list[str]]:
        missing: list[str] = []
        unchecked: list[str] = []
        asked, stop = 0, False
        deadline = time.monotonic() + CHECK_SECONDS
        for ch in adds:
            found = self._printing_cached(ch)
            if found is None and not stop and asked < CHECK_LOOKUPS:
                asked += 1
                try:
                    async with asyncio.timeout(max(0.1, deadline - time.monotonic())):
                        found = await self._lookup_printing(sub, ch)
                except (DeckError, TimeoutError):
                    stop = True
            if found == NOT_ON_ARCHIDEKT:
                missing.append(ch.card_name)
            elif found is None:
                unchecked.append(ch.card_name)
        return missing, unchecked

    def keep_no_backup(self, sub: str, proposal_id: str) -> None:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None or row.get("created_by_client") != BROWSER_CLIENT:
            return
        self.db.edit_proposal_result(proposal_id, sub, lambda r: {**(r or {}), NO_BACKUP_KEY: True})

    def keep_backup_box(self, sub: str, proposal_id: str, version: int | None, *, keep: bool) -> None:
        row = self.db.get_proposal(proposal_id, sub)
        if (
            row is None
            or row.get("created_by_client") != BROWSER_CLIENT
            or row["state"] != "pending"
            or (version is not None and int(row.get("version") or 1) != int(version))
        ):
            return

        def mark(r: Any) -> dict[str, Any]:
            out = {k: v for k, v in (r or {}).items() if k != NO_BACKUP_KEY}
            return out if keep else {**out, NO_BACKUP_KEY: True}

        self.db.edit_proposal_result(proposal_id, sub, mark)

    def _applied_backup_gone(self, sub: str, row: dict[str, Any]) -> bool:
        changes = row.get("changes") if isinstance(row.get("changes"), dict) else {}
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        if row.get("kind") != "action" or changes.get("action") != "delete_deck":
            return False
        return bool(result.get("backup_deck_id")) and self.backup_gone(sub, str(result["backup_deck_id"]))

    def describe(self, sub: str, proposal_id: str) -> dict[str, Any]:
        self.db.hold_blocked(sub)
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        state = row["state"]
        if state == "pending" and row["expires_at"] < int(time.time()):
            state = "expired"
        kind = row.get("kind", "edit")
        risk, why, mode, allowed = self._assistant_policy(sub, row)
        if state not in ("pending", "applying"):
            stored = row.get("risk")
            if stored in ("low", "high", *modes.MEMBER_ONLY):
                kept = (row["result"] or {}).get(RISK_REASON_KEY) if isinstance(row["result"], dict) else None
                risk, why = stored, str(kept or "")
            elif stored == modes.UNJUDGED:
                risk, why = None, ""
        if risk == "high" and why == modes.NO_ROWS_REASON:
            risk, why = None, ""
        press = self.press_reason(sub, row) if risk not in modes.MEMBER_ONLY else None
        may_apply = (
            state == "pending"
            and self.settings.writes_enabled
            and allowed
            and row.get("status") != "needs_look"
        )
        closed_by, closed_by_app = self._closer(row) if state == "rejected" else (None, None)
        reject_reason = (
            str((row["result"] or {}).get("reject_reason") or "")
            if state == "rejected" and isinstance(row["result"], dict)
            else ""
        )
        status = row.get("status") if state == "pending" else None
        out_of_date = int(row.get("status_at") or row["created_at"]) if status == "needs_look" else None
        status_info = self._status_fields(sub, row) if status else {}
        stopped = (row["result"] or {}).get("error") == "rate_limited" and (
            state == "failed" or (state == "pending" and self.settings.writes_enabled and not out_of_date)
        )
        try_again = bool(
            state == "pending"
            and (row["result"] or {}).get("try_again")
            and self.settings.writes_enabled
            and not out_of_date
        )
        applied = (
            applied_text(
                kind, row.get("changes"), row["result"], backup_gone=self._applied_backup_gone(sub, row)
            )
            if state == "applied"
            else ""
        )
        return {
            "proposal_id": row["id"],
            "kind": kind,
            **({"applied_text": applied} if applied else {}),
            **({"try_again": True} if try_again else {}),
            **({"deck_after": row["deck_after"]} if state == "pending" and row.get("deck_after") else {}),
            **({"rest_offered": True} if self.rest_offered(row) else {}),
            **(
                {"may_have_changed": True}
                if state == "failed" and isinstance(row["result"], dict) and may_have_changed(row["result"])
                else {}
            ),
            **(
                {"rest_proposal_id": row["result"]["rest_proposal_id"]}
                if isinstance(row["result"], dict) and row["result"].get("rest_proposal_id")
                else {}
            ),
            **(
                {"left_out": row["result"]["left_out"]}
                if state == "applied" and isinstance(row["result"], dict) and row["result"].get("left_out")
                else {}
            ),
            "deck_id": row["deck_id"],
            "deck_url": f"https://archidekt.com/decks/{row['deck_id']}"
            if is_digits(row["deck_id"])
            else None,
            "deck_name": row["deck_name"],
            "state": state,
            "diff": row["diff_text"],
            "rows": row.get("rows"),
            **(
                {
                    "guessed_names": [
                        {"name": r["name"], "read_as": r["guessed_from"]}
                        for r in row["rows"]
                        if r.get("guessed_from")
                    ]
                }
                if any(r.get("guessed_from") for r in row.get("rows") or [])
                else {}
            ),
            "changes": row["changes"],
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "applied_at": row["applied_at"],
            **({"applied_via": self._applied_via(sub, row["id"])} if state == "applied" else {}),
            **_new_deck_fields(kind, row.get("result")),
            **({"closed_at": row["applied_at"]} if state in ("rejected", "failed") else {}),
            **({"closed_at": row["expires_at"]} if state == "expired" else {}),
            **({"closed_by": closed_by} if closed_by else {}),
            **({"closed_by_app": closed_by_app} if closed_by_app else {}),
            **({"reject_reason": reject_reason} if reject_reason else {}),
            **(
                {"progress": _progress_view(self._progress[row["id"]])}
                if state == "applying" and row["id"] in self._progress
                else {}
            ),
            "snapshot_id": row["snapshot_id"],
            "result": {
                k: v
                for k, v in row["result"].items()
                if k not in (NO_BACKUP_KEY, RISK_REASON_KEY, ASSISTANT_ROWS_KEY, "apply_progress", "receipt")
            }
            or None
            if isinstance(row["result"], dict)
            else row["result"],
            "review_url": f"{self.settings.public_url}/proposals/{row['id']}",
            "created_by": self._creator_label(row.get("created_by_client")),
            "created_by_client": row.get("created_by_client"),
            "writes_enabled": self.settings.writes_enabled,
            "approval_mode": mode,
            "risk": risk,
            "risk_reason": why,
            "assistant_may_apply": may_apply,
            **({"press_reason": press} if press and state == "pending" else {}),
            **self.replace_links(sub, {**row, "state": state}),
            **({"out_of_date": True, "out_of_date_since": out_of_date} if out_of_date else {}),
            "version": int(row.get("version") or 1),
            **(
                {
                    "changed_by": self._creator_label(row["amended_by_client"]),
                    "changed_by_apps": self.changed_by_apps(sub, row),
                    "what_changed": board.member_arrows(row.get("version_note")),
                }
                if int(row.get("version") or 1) > 1 and row.get("amended_by_client")
                else {}
            ),
            "board_no": row.get("board_no"),
            **status_info,
            "next_step": (
                _out_of_date_step(row.get("status_reason")) + status_info["status_reason"] + " "
                if out_of_date
                else ""
            )
            + (
                "".join(
                    step
                    for step, kind in ((HELD_STEP, "depends:"), (HELD_REPLACED_STEP, "replaces:"))
                    if any(c.startswith(kind) for c in board.hold_causes(row.get("status_reason")))
                )
                or HELD_STEP
                if status == "held"
                else ""
            )
            + (
                "The last attempt to apply this stopped before anything changed: the backup copy "
                "could not be made on Archidekt"
                + (
                    ", as Archidekt no longer accepts the stored session. Relink, then apply it again. "
                    if (row["result"] or {}).get("relink")
                    else ". "
                )
                if state == "pending" and (row["result"] or {}).get("error") == "backup_failed"
                else ""
            )
            + (PATIENCE_SPENT + " " if stopped else "")
            + _next_step(
                state,
                self.settings.writes_enabled,
                may_apply=may_apply,
                mode=mode,
                risk=risk,
                risk_reason=why,
                in_chat=self.settings.apply_in_chat,
                partial=bool(
                    (row["result"] or {}).get("sent_entries")
                    or (row["result"] or {}).get("categories_saved")
                    or (row["result"] or {}).get("answer_lost")
                    or (
                        state == "failed"
                        and isinstance(row["result"], dict)
                        and may_have_changed(row["result"])
                    )
                ),
                interrupted=(
                    interrupted_outcome(row["result"])
                    if state == "failed" and isinstance(row["result"], dict)
                    else ""
                ),
                kind=kind,
                card_may_approve=self.card_may_approve(row),
                press_reason=press or "",
                policy_allows=allowed,
                opens_first=formatting_review_only(row) if formatting.keeps_formatting(row) else "",
                rate_limited=(
                    _rate_limited_note(
                        row["result"] or {},
                        pending=state == "pending",
                        collection=kind == "collection",
                        clone=kind == "clone",
                    )
                    if stopped
                    else try_again_step(on_card=self.card_may_approve(row))
                    if try_again
                    else ""
                ),
                closed_by=closed_by,
                closed_by_app=closed_by_app,
                applied=applied,
                shows_card=ui.client_brand(current_client.get()) in ("claude", "openai"),
            ),
        }

    def _closer(self, row: dict[str, Any]) -> tuple[str | None, str | None]:
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        by = result.get("rejected_by")
        if by not in REJECTED_BY:
            return None, None
        client = result.get("client")
        app = client and client not in (BROWSER_CLIENT, ADMIN_CLIENT)
        name = clean_text(self.db.client_name(client) or "")[:60] if app else ""
        return by, name or None

    def _applied_via(self, sub: str, proposal_id: str) -> str | None:
        via = self.db.applied_via(sub, proposal_id)
        if via is None:
            return None
        return {
            "mcp": "assistant",
            "app": "card",
            REVIEW_PAGE: "review_page",
            "browser": "browser",
            "api": "api",
        }.get(via, "api")

    def _changed(self, row: dict[str, Any]) -> DeckError:
        return DeckError(
            "changed",
            "There is a newer version of this change, so nothing was sent to Archidekt. Open it again "
            "to see what it does now.",
            review_url=f"{self.settings.public_url}/proposals/{row['id']}",
            state=row["state"],
            version=int(row.get("version") or 1),
        )

    def _not_pending(self, sub: str, proposal_id: str, doing: str) -> DeckError:
        p = self.describe(sub, proposal_id)
        keys = ("state", "closed_at", "closed_by", "closed_by_app", "may_have_changed", "rest_offered")
        extra = {k: p[k] for k in keys if p.get(k)}
        after = (
            "it is still being applied: check it again with get_proposal in a while, and don't ask "
            "for it again or make a new proposal."
            if p["state"] == "applying"
            else "check the deck before asking for this change again."
            if p.get("may_have_changed")
            else "ask for a new proposal if the change is still wanted."
        )
        return DeckError(
            "not_pending",
            f"This proposal is already {p['state']}, so it cannot be {doing}. Nothing was sent to "
            f"Archidekt now; {after}",
            review_url=p["review_url"],
            **extra,
        )

    def _creator_label(self, client_id: str | None) -> str:
        if not client_id:
            return ""
        name = None if client_id in (BROWSER_CLIENT, ADMIN_CLIENT) else self.db.client_name(client_id)
        return actor_label(client_id, name)

    def expiry_seconds(self) -> int:
        return int(self.live.get("proposal_expiry_days")) * 86400

    def _room_for_proposal(self, sub: str) -> None:
        if self.db.count_pending_proposals(sub) >= MAX_PENDING_PROPOSALS:
            raise DeckError(
                "rate_limited",
                f"You already have {MAX_PENDING_PROPOSALS} pending proposals. Apply or reject some "
                f"of them at {self.settings.public_url}/proposals (or wait for them to expire) "
                "before proposing more.",
            )

    def _save_proposal(self, row: dict[str, Any], rows: list[dict[str, Any]]) -> None:
        try:
            guesses = self.guessed_names(row["owner_sub"]) if self.guessed_names else {}
        except Exception:
            logger.exception("reading scan guesses failed")
            guesses = {}
        client = current_client.get()
        if client not in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            dup = self.db.find_duplicate(
                row["owner_sub"],
                deck_id=str(row["deck_id"]),
                kind=str(row.get("kind") or "edit"),
                changes=row["changes"],
                client=client,
            )
            if dup is not None:
                raise _Duplicate(dup)
        for r in rows:
            adds = r.get("kind") == "add" or (
                r.get("kind") == "change" and int(r.get("after") or 0) > int(r.get("before") or 0)
            )
            read = guesses.get(str(r.get("name", "")).lower()) if adds else None
            if read and not r.get("guessed_from"):
                r["guessed_from"] = clean_text(read)[:120]
        saved = self.db.save_proposal(
            {
                **row,
                "rows": rows,
                "diff_text": diff_of(rows),
                "expires_at": int(time.time()) + self.expiry_seconds(),
                "created_by_client": current_client.get(),
            },
            max_pending=MAX_PENDING_PROPOSALS,
            max_closed=MAX_CLOSED_PROPOSALS,
        )
        if not saved:
            if self.db.get_user(row["owner_sub"]) is None:
                raise DeckError("not_found", "Your data here was deleted, so this was not kept.")
            self._room_for_proposal(row["owner_sub"])
            raise DeckError("rate_limited", "Too many pending proposals; apply or reject some first.")

    def waiting_by_deck(self, sub: str) -> dict[str, tuple[str, int, str]]:
        now = int(time.time())
        out: dict[str, tuple[str, int, str]] = {}
        listed = self.db.list_proposals(sub, limit=MAX_PENDING_PROPOSALS, states=("pending",))
        for r in listed:
            if r.get("created_by_client") in (None, BROWSER_CLIENT, ADMIN_CLIENT) or r["expires_at"] < now:
                continue
            deck_id = str(r.get("deck_id") or "")
            if r.get("kind") == "create_deck":
                deck_id = "new"
            elif not is_digits(deck_id):
                continue
            row = self.db.get_proposal(r["id"], sub)
            if row is None or row["state"] != "pending":
                continue
            if self._assistant_policy(sub, row)[3]:
                continue
            name, count, newest = out.get(deck_id, (str(r.get("deck_name") or ""), 0, r["id"]))
            out[deck_id] = (name, count + 1, newest)
        return out

    def list_proposals(self, sub: str, *, full: bool = False, **narrow: Any) -> list[dict[str, Any]]:
        now = int(time.time())
        out = []
        rows = self.db.list_proposals(sub, **narrow)
        with self.db.read_ahead(sub, [r["id"] for r in rows], [r.get("created_by_client") for r in rows]):
            for r in rows:
                out.append(self._proposal_listed(sub, r, now, full))
        return out

    def _proposal_listed(self, sub: str, r: dict[str, Any], now: int, full: bool) -> dict[str, Any]:
        state = "expired" if r["state"] == "pending" and r["expires_at"] < now else r["state"]
        diff_text = without_tabs_note(str(r.pop("diff_text", None) or ""))
        lines = diff_text.splitlines()
        summary = "; ".join(lines[:3]) + (f" (+{len(lines) - 3} more)" if len(lines) > 3 else "")
        if full:
            r["diff_text"] = diff_text
        return {
            **r,
            "summary": summary[:400],
            "state": state,
            "created_by": self._creator_label(r.get("created_by_client")),
            "created_by_client": r.get("created_by_client"),
            "review_url": f"{self.settings.public_url}/proposals/{r['id']}",
            **({"out_of_date": True} if state == "pending" and r.get("status") == "needs_look" else {}),
            **(self._status_fields(sub, r) if state == "pending" and r.get("status") else {"status": None}),
        }

    def _review_page_only(self, sub: str, row: dict[str, Any]) -> DeckError:
        risk, _why = modes.risk_of(row.get("kind") or "edit", row.get("rows"))
        self._audit(
            "apply_needs_user",
            sub=sub,
            detail={"proposal_id": row["id"], "deck_id": row["deck_id"], "risk": risk},
        )
        if formatting.keeps_formatting(row):
            return DeckError(
                "browser_required",
                formatting_review_only(row) + " Nothing was sent to Archidekt; do not retry.",
                review_url=f"{self.settings.public_url}/proposals/{row['id']}",
                state=row["state"],
                approval_mode=self.mode_of(sub, row.get("created_by_client")),
                risk=risk,
            )
        where = (
            "on the review page (review_url)"
            if not self.card_may_approve(row)
            else "on the proposal card in the chat or on the review page (review_url)"
        )
        return DeckError(
            "browser_required",
            "This is an action on the user's Archidekt account (a like, vote, bookmark, follow, "
            "comment, folder, collaborator change or a deletion). Each one needs the user's "
            f"own approval {where}, in every approval mode. Nothing was sent to Archidekt; do not retry.",
            review_url=f"{self.settings.public_url}/proposals/{row['id']}",
            state=row["state"],
            approval_mode=self.mode_of(sub, row.get("created_by_client")),
            risk=risk,
        )

    @staticmethod
    def card_may_approve(row: dict[str, Any]) -> bool:
        if row.get("kind") == "action" and (row.get("changes") or {}).get("action") in REVIEW_PAGE_ONLY:
            return False
        return not formatting.keeps_formatting(row)

    def rewritten_by_another_app(self, sub: str, row: dict[str, Any]) -> bool:
        if int(row.get("version") or 1) <= 1:
            return False
        maker = row.get("created_by_client")
        apps = {row.get("amended_by_client")} | {
            v.get("made_by_client") for v in self.db.proposal_versions(row["id"], sub)
        }
        return any(a and a != maker for a in apps)

    def changed_by_apps(self, sub: str, row: dict[str, Any]) -> list[str]:
        if int(row.get("version") or 1) <= 1:
            return []
        makers = [
            v.get("made_by_client")
            for v in self.db.proposal_versions(row["id"], sub)
            if int(v["version"]) > 1
        ]
        out: list[str] = []
        for c in [*makers, row.get("amended_by_client")]:
            label = self._creator_label(c) if c else ""
            if label:
                if label in out:
                    out.remove(label)
                out.append(label)
        return out

    def in_apply_all(self, sub: str, row: dict[str, Any]) -> bool:
        return self.card_may_approve(row) and not self.rewritten_by_another_app(sub, row)

    def approval_for(
        self, sub: str, row: dict[str, Any], *, version: int | None = None, card_seq: int | None = None
    ) -> str:
        if not self.card_may_approve(row):
            raise DeckError(
                "browser_required",
                formatting_review_only(row)
                if formatting.keeps_formatting(row)
                else "Deleting a deck has no in-chat approval code; only its review page applies it.",
                review_url=f"{self.settings.public_url}/proposals/{row['id']}",
            )
        return approval_code(
            self.settings.session_secret,
            proposal_id=row["id"],
            sub=sub,
            client_id=row.get("created_by_client") or "",
            created_at=int(row["created_at"]),
            version=int(version if version is not None else row.get("version") or 1),
            card_seq=card_seq if card_seq is not None else _card_seq(row, row.get("created_by_client")),
        )

    def check_approval(self, sub: str, proposal_id: str, approval: Any) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        if not self.card_may_approve(row):
            raise self._review_page_only(sub, row)
        creator = row.get("created_by_client")
        version = int(row.get("version") or 1)
        mine = bool(creator and creator == current_client.get())
        stale = mine and not approval_matches(self.approval_for(sub, row), approval)
        seqs = [0, *range(max(1, _card_seq(row, creator) - OLDER_CARDS), _card_seq(row, creator))]
        if stale and any(approval_matches(self.approval_for(sub, row, card_seq=n), approval) for n in seqs):
            raise DeckError(
                "not_newest_card",
                "A newer card for this change is further down the chat, so nothing was sent to "
                "Archidekt from this one. Use the newest card for this change.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
                state=row["state"],
                version=version,
            )
        if (
            stale
            and version > 1
            and any(
                approval_matches(self.approval_for(sub, row, version=v, card_seq=n), approval)
                for v in range(1, version)
                for n in [*seqs, _card_seq(row, creator)]
            )
        ):
            raise DeckError(
                "changed",
                "There is a newer version of this change than this card shows, so nothing was sent to "
                "Archidekt. Open it again to see what it does now.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
                state=row["state"],
                version=version,
            )
        if (
            not creator
            or creator != current_client.get()
            or not approval_matches(self.approval_for(sub, row), approval)
        ):
            self._audit(
                "approval_refused", sub=sub, detail={"proposal_id": proposal_id, "deck_id": row["deck_id"]}
            )
            raise DeckError(
                "invalid_approval",
                "This approval code does not belong to this proposal, this app and this account. "
                "Nothing was sent to Archidekt. Only the Apply button on the proposal card or the "
                "review page can apply it.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
            )
        return row

    def set_approval_for(self, sub: str, proposal_ids: list[str]) -> str:
        items = []
        for pid in proposal_ids:
            row = self.db.get_proposal(str(pid), sub)
            if row is not None:
                items.append((row["id"], int(row.get("version") or 1)))
        return approval_set_code(
            self.settings.session_secret, sub=sub, client_id=current_client.get() or "", items=items
        )

    def check_set_approval(self, sub: str, proposal_ids: list[str], approval: Any) -> list[str]:
        ids = list(dict.fromkeys(str(p) for p in proposal_ids))[:MAX_SELECTION]
        client = current_client.get()
        rows = [self.db.get_proposal(pid, sub) for pid in ids]
        if not ids or any(
            r is None or not client or r.get("created_by_client") != client or not self.in_apply_all(sub, r)
            for r in rows
        ):
            self._audit("approval_refused", sub=sub, detail={"proposal_ids": ids[:20], "set": True})
            raise DeckError(
                "invalid_approval",
                "This approval code does not belong to these proposals, this app and this account. "
                "Nothing was sent to Archidekt.",
                review_url=f"{self.settings.public_url}/proposals",
            )
        if approval_matches(self.set_approval_for(sub, ids), approval):
            return ids
        if any(int(r.get("version") or 1) > 1 for r in rows if r is not None):
            raise DeckError(
                "changed",
                "There is a newer version of one of these changes than this card shows, so nothing was "
                "sent to Archidekt. Show the waiting changes again.",
                review_url=f"{self.settings.public_url}/proposals",
            )
        self._audit("approval_refused", sub=sub, detail={"proposal_ids": ids[:20], "set": True})
        raise DeckError(
            "invalid_approval",
            "This approval code does not belong to these proposals, this app and this account. "
            "Nothing was sent to Archidekt.",
            review_url=f"{self.settings.public_url}/proposals",
        )

    def waiting_board(self, sub: str, deck_id: str | None, *, in_chat: bool) -> tuple[dict[str, Any], dict]:
        from . import approve

        lines = self.board_lines(sub, deck_id)
        client = current_client.get()
        mine = [x for x in lines if x["own"]]
        apps: dict[str, int] = {}
        for x in lines:
            if not x["own"]:
                label = x.get("created_by") or ""
                name = label[5:].rsplit(" (", 1)[0] if label.startswith("app: ") else "you"
                apps[name] = apps.get(name, 0) + 1
        clean = None if deck_id is None else _clean_deck_id(deck_id)
        data: dict[str, Any] = {
            "ok": True,
            "deck_id": clean,
            "deck_name": lines[0]["deck_name"] if clean and lines else None,
            "waiting": lines,
            "count": len(lines),
            "own_count": len(mine),
            "other_apps": [{"app": a, "count": n} for a, n in sorted(apps.items())],
            "review_all_url": f"{self.settings.public_url}/proposals" + (f"#deck-{clean}" if clean else ""),
            "writes_enabled": self.settings.writes_enabled,
        }
        meta: dict[str, Any] = {}
        if in_chat and client and self.settings.writes_enabled:
            codes = {}
            for x in mine:
                row = self.db.get_proposal(x["proposal_id"], sub)
                if row is not None and self.card_may_approve(row):
                    codes[row["id"]] = self.approval_for(sub, row)
            if codes:
                meta[approve.APPROVALS_META_KEY] = codes
            in_set = [
                pid for pid in codes if self.in_apply_all(sub, self.db.get_proposal(pid, sub) or {"id": pid})
            ]
            if len(in_set) >= 2:
                out = [pid for pid in codes if pid not in in_set]
                data["left_out"] = len(out)
                data["left_out_nos"] = [
                    x["board_no"] for x in lines if x["proposal_id"] in out and x.get("board_no")
                ]
                for x in lines:
                    if x["proposal_id"] in out:
                        x["not_in_apply_all"] = True
                meta[approve.APPROVAL_SET_META_KEY] = {
                    "ids": in_set,
                    "code": self.set_approval_for(sub, in_set),
                }
        return data, meta

    def selection_result(self, run: dict[str, Any]) -> dict[str, Any]:

        def brief(c: dict[str, Any]) -> dict[str, Any]:
            return {
                k: c.get(k)
                for k in ("proposal_id", "board_no", "deck_id", "deck_name", "summary", "why")
                if c.get(k) is not None
            }

        return {
            "ok": True,
            "batch_id": run["batch_id"],
            "state": run["state"],
            "summary": batch.summary_text(run),
            "applied": [brief(c) for c in run["applied"]],
            "not_sent": [brief(c) for c in run["not_sent"]],
            "failed": [brief(c) for c in run["failed"]],
            "result_url": f"{self.settings.public_url}/proposals/applied/{run['batch_id']}",
        }

    async def apply(
        self,
        sub: str,
        proposal_id: str,
        *,
        via: str,
        archidekt_backup: bool | None = None,
        version: int | None = None,
        shown_status: str | None = None,
        shown_status_at: int | None = None,
        logged_via: str | None = None,
        wait: float | None = None,
    ) -> dict[str, Any]:
        if not self.settings.writes_enabled:
            raise DeckError("writes_disabled", refusals.WRITES_OFF_KEPT)
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        if row["state"] == "applied":
            raise DeckError(
                "already_applied",
                "This proposal was already applied; nothing was sent again.",
                state="applied",
            )
        if row["state"] == "pending":
            self.refuse_while_made(str(row.get("deck_id") or ""))
        review_page = via == REVIEW_PAGE
        if review_page:
            via = "browser"
        own = row.get("created_by_client") == BROWSER_CLIENT and not self.rewritten_by_another_app(sub, row)
        if own and via == "browser":
            if archidekt_backup is False or (
                archidekt_backup is None and (row.get("result") or {}).get(NO_BACKUP_KEY)
            ):
                row["archidekt_backup"] = False
        creator = row.get("created_by_client")
        if version is not None and int(row.get("version") or 1) != int(version):
            raise self._changed(row)
        if (
            not review_page
            and row.get("kind") == "action"
            and not (via == "app" and self.card_may_approve(row))
        ):
            raise self._review_page_only(sub, row)
        if via == "mcp":
            self._assistant_may_apply(sub, row)
        if via in ("mcp", "app") and (not creator or creator != current_client.get()):
            raise DeckError(
                "other_client",
                "This proposal was made by a different connected app, so it cannot be applied from "
                "here. The user can press Apply on the review page. Nothing was sent to Archidekt.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
            )
        if proposal_id in self._running:
            return self.describe(sub, proposal_id)

        expect = int(row.get("version") or 1)

        async def run() -> dict[str, Any]:
            async with self.archidekt_slot(sub):
                return await self._apply_slotted(
                    sub,
                    proposal_id,
                    row,
                    via=REVIEW_PAGE if review_page else via,
                    logged_via=logged_via,
                    version=expect,
                    shown_status=shown_status,
                    shown_status_at=shown_status_at,
                )

        task = asyncio.create_task(run())
        self._running[proposal_id] = task

        def done(t: asyncio.Task[Any]) -> None:
            self._running.pop(proposal_id, None)
            self._progress.pop(proposal_id, None)
            if not t.cancelled():
                if t.exception() is None and via == "mcp" and self.on_applied is not None:
                    out = t.result()
                    try:
                        self.on_applied(sub, row, out if isinstance(out, dict) else {})
                    except Exception:
                        logger.exception("applied alert failed")

        task.add_done_callback(done)
        try:
            timeout = APPLY_WAIT_SECONDS if wait is None else min(wait, APPLY_WAIT_SECONDS)
            return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except TimeoutError:
            return self.describe(sub, proposal_id)

    def _assistant_may_apply(self, sub: str, row: dict[str, Any]) -> None:
        risk, why, mode, allowed = self._assistant_policy(sub, row)
        if allowed:
            return
        if not self.card_may_approve(row):
            raise self._review_page_only(sub, row)
        press = self.press_reason(sub, row) if risk not in modes.MEMBER_ONLY else None
        self._audit(
            "apply_needs_user",
            sub=sub,
            detail={"proposal_id": row["id"], "deck_id": row["deck_id"], "mode": mode, "risk": risk},
        )
        raise DeckError(
            "browser_required",
            _needs_press_message(press) if press else _needs_user_message(mode, why),
            review_url=f"{self.settings.public_url}/proposals/{row['id']}",
            state=row["state"],
            approval_mode=mode,
            risk=risk,
        )

    def _now_held(self, sub: str, row: dict[str, Any]) -> DeckError:
        now = self.describe(sub, row["id"])
        return DeckError(
            "now_held",
            NOW_HELD.format(reason=now.get("status_reason") or "").strip(),
            review_url=f"{self.settings.public_url}/proposals/{row['id']}",
            state="pending",
            version=int(row.get("version") or 1),
            status=now.get("status"),
            status_reason=now.get("status_reason") or "",
            status_at=now.get("status_at"),
            press_reason=now.get("press_reason") or "",
            replace_note=now.get("replace_note") or "",
            assistant_may_apply=bool(now.get("assistant_may_apply")),
        )

    async def wait_applied(self, proposal_id: str) -> None:
        task = self._running.get(proposal_id)
        if task is not None:
            await asyncio.gather(asyncio.shield(task), return_exceptions=True)

    def plan_selection(
        self,
        sub: str,
        proposal_ids: list[str],
        versions: dict[str, int] | None = None,
        shown: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self.db.hold_blocked(sub)
        self._refuse_replaced_pairs(sub, [str(p) for p in proposal_ids][:MAX_SELECTION])
        return batch.plan(self, sub, [str(p) for p in proposal_ids][:MAX_SELECTION], versions, shown)

    def _refuse_replaced_pairs(self, sub: str, picks: list[str]) -> None:
        chosen = set(picks)
        for link in self.db.proposal_links(sub, sorted(chosen)):
            new, old = link["proposal_id"], link["other_id"]
            if link["kind"] != "replaces" or new not in chosen or old not in chosen:
                continue
            row = self.db.get_proposal(old, sub) or {}
            if row.get("state") != "pending":
                continue
            nos = self.db.proposal_board_numbers(sub, [new, old])
            raise DeckError(
                "pick_one",
                PICK_ONE.format(
                    new=f"#{nos[new]}" if nos.get(new) else "One change",
                    old=f"#{nos[old]}" if nos.get(old) else "another",
                    deck=row.get("deck_name") or "this deck",
                ),
            )

    def apply_selection(
        self,
        sub: str,
        proposal_ids: list[str],
        *,
        via: str,
        versions: dict[str, int] | None = None,
        shown: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not self.settings.writes_enabled:
            raise DeckError(
                "writes_disabled",
                refusals.WRITES_OFF_KEPT if len(proposal_ids) == 1 else refusals.WRITES_OFF_KEPT_MANY,
            )
        the_plan = self.plan_selection(sub, proposal_ids, versions, shown)
        if not the_plan["count"]:
            only = the_plan["skipped"][0] if len(the_plan["skipped"]) == 1 else {}
            if only.get("replaced_by"):
                old = f"#{only['board_no']}" if only.get("board_no") else "This change"
                raise DeckError("invalid", batch.REPLACED_ALONE.format(old=old, new=only["replaced_by"]))
            raise DeckError("invalid", "None of the selected changes can be applied together.")
        return self.batches.start(self, sub, the_plan, via=via)

    def read_back_outcome(self, sub: str, row: dict[str, Any], before: Deck, now: Deck) -> str:
        same_rows = now.rows_fingerprint() == before.rows_fingerprint()
        if row.get("kind") == "restore":
            wanted = parse_deck(self.snapshot(sub, str(row["changes"]["snapshot_id"]))["deck"])
            left, had = _left_to_restore(wanted, now), _left_to_restore(wanted, before)
            return "all" if not any(left) else "none" if same_rows and left == had else "part"
        changes = stored_changes(row["changes"])
        if not (
            changes_left(before, changes, now)
            or edit_mismatches(before, changes, now)
            or label_mismatches(changes, before, now)
        ):
            return "all"
        return "none" if same_rows else "part"

    async def read_back_interrupted(self) -> int:
        n = 0
        since = int(time.time()) - int(READ_BACK_WITHIN_SECONDS)
        for found in self.db.interrupted_to_read_back(since):
            sub, pid = found["owner_sub"], found["id"]
            row = self.db.get_proposal(pid, sub)
            if row is None or row["state"] != "failed" or not isinstance(row.get("result"), dict):
                continue
            try:
                before = parse_deck(self.snapshot(sub, str(row["snapshot_id"]))["deck"])
                now = await self.get_own_deck(sub, row["deck_id"])
                outcome = self.read_back_outcome(sub, row, before, now)
            except Exception as exc:
                logger.info("could not read back the deck of an interrupted change: %s", exc)
                continue
            if outcome == "all":
                result = {
                    "snapshot_id": row["snapshot_id"],
                    "sent_entries": int(row["result"].get("sent_entries") or 0),
                    "verified": True,
                    "mismatched_cards": [],
                    "after_fingerprint": now.fingerprint(),
                    "read_back": "all",
                    "read_back_at": int(time.time()),
                    **{k: v for k, v in row["result"].items() if k == ASSISTANT_ROWS_KEY},
                }
                if self.db.applied_after_read_back(pid, sub, result):
                    n += 1
                    self._audit(
                        "proposal_read_back", sub=sub, detail={"proposal_id": pid, "read_back": outcome}
                    )
                    board.settle(self, sub, pid, "applied")
                continue

            def keep(r: Any, outcome: str = outcome) -> dict[str, Any] | None:
                if not isinstance(r, dict) or r.get("error") != "interrupted" or r.get("read_back"):
                    return None
                return {**r, "read_back": outcome, "read_back_at": int(time.time())}

            if self.db.edit_proposal_result(pid, sub, keep):
                n += 1
                self._audit("proposal_read_back", sub=sub, detail={"proposal_id": pid, "read_back": outcome})
        return n

    async def read_back_loop(self, every: float = 3600.0) -> None:
        while True:
            try:
                with dbwait.job(self.db):
                    await self.read_back_interrupted()
            except Exception:
                logger.exception("reading back interrupted changes failed")
            await asyncio.sleep(every)

    def rest_offered(self, row: dict[str, Any]) -> bool:
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        cut_off = interrupted_outcome(result)
        kind = row.get("kind") or "edit"
        return bool(
            row.get("state") == "failed"
            and (
                (kind == "edit" and (result.get("sent_entries") or result.get("answer_lost")))
                or (kind == "restore" and may_have_changed(result))
                or (kind in ("edit", "restore") and cut_off in ("may", "part"))
            )
            and cut_off not in ("all", "none")
            and result.get("snapshot_id")
            and not result.get("rest_proposal_id")
            and not result.get("rest_done")
            and (
                kind != "restore"
                or self.db.has_snapshot(str(row["changes"].get("snapshot_id")), row["owner_sub"])
            )
        )

    async def propose_rest(self, sub: str, proposal_id: str) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        client = current_client.get()
        if client != BROWSER_CLIENT and client != row.get("created_by_client"):
            raise DeckError(
                "invalid",
                "Only the app that made this change, or you on its review page, can propose the rest.",
            )
        made = (
            (row.get("result") or {}).get("rest_proposal_id") if isinstance(row.get("result"), dict) else None
        )
        if made:
            return self.describe(sub, str(made))
        if not self.rest_offered(row):
            raise DeckError("invalid", "Only a deck change that stopped partway has a rest to propose.")
        now = await self.get_own_deck(sub, row["deck_id"])
        if row.get("kind") == "restore":
            wanted = parse_deck(self.snapshot(sub, str(row["changes"]["snapshot_id"]))["deck"])
            rest: list[Change] = []
            done = not any(_left_to_restore(wanted, now))
        else:
            before = parse_deck(self.snapshot(sub, str(row["result"]["snapshot_id"]))["deck"])
            rest = changes_left(before, stored_changes(row["changes"]), now)
            done = not rest
        if done:
            self.db.edit_proposal_result(proposal_id, sub, lambda r: {**(r or {}), "rest_done": True})
            raise DeckError(
                "invalid",
                "Everything in this change is on the deck now, so there is nothing left to propose.",
            )
        out = (
            await self.propose_restore(sub, str(row["changes"]["snapshot_id"]))
            if row.get("kind") == "restore"
            else await self.propose(
                sub,
                row["deck_id"],
                [c.as_dict() for c in rest],
                row_flags=True,
                read=now,
                most=MAX_PACKAGE_CHANGES,
            )
        )
        self.db.edit_proposal_result(
            proposal_id, sub, lambda r: {**(r or {}), "rest_proposal_id": out["proposal_id"]}
        )
        return out

    async def undo_preview(
        self, sub: str, snapshot_id: str, *, applied: list[str], after_at: int
    ) -> dict[str, Any]:
        snap = self.snapshot(sub, str(snapshot_id))
        deck = await self.get_own_deck(sub, snap["deck_id"])
        wanted = parse_deck(snap["deck"])
        payload, lines = restore_rows(wanted, deck)
        details, detail_lines = details_rows(deck, snapshot_details(wanted))
        later = [
            r
            for r in self.db.list_proposals(sub, 100, deck_id=str(snap["deck_id"]), states=("applied",))
            if r["id"] not in applied and int(r.get("applied_at") or 0) >= int(after_at)
        ]
        last = None
        for pid in applied:
            row = self.db.get_proposal(pid, sub)
            if row is not None and (row.get("result") or {}).get("after_fingerprint"):
                last = row["result"]["after_fingerprint"]
        outside = bool(last) and not later and not deck.fingerprint_is(last)
        return {
            "deck_id": str(snap["deck_id"]),
            "deck_name": deck.name,
            "snapshot_id": snap["id"],
            "rows": lines + detail_lines,
            "nothing": not payload and not details and not category_restore_plan(wanted, deck)[0],
            "later": len(later),
            "outside": outside,
            "warning": undo_warning(len(later), outside),
            "fingerprint": undo_seen(deck),
        }

    async def undo(
        self,
        sub: str,
        snapshot_id: str,
        *,
        seen: str | None = None,
        applied: list[str] | None = None,
        via: str = "browser",
    ) -> dict[str, Any]:
        if seen is not None:
            snap = self.snapshot(sub, str(snapshot_id))
            deck = await self.get_own_deck(sub, snap["deck_id"])
            if undo_seen(deck) != seen:
                raise DeckError("changed", UNDO_CHANGED)
        rows = [self.db.get_proposal(pid, sub) for pid in applied or []]
        one_click = bool(rows) and all(
            r is not None
            and r.get("state") == "applied"
            and r.get("created_by_client") == BROWSER_CLIENT
            and str(r.get("snapshot_id") or "") == str(snapshot_id)
            and (
                (r.get("result") or {}).get(NO_BACKUP_KEY)
                or (r.get("result") or {}).get("archidekt_backup") == "skipped"
            )
            for r in rows
        )
        made = await self.propose_restore(sub, snapshot_id)
        return await self.apply(
            sub, made["proposal_id"], via=via, archidekt_backup=False if one_click else None
        )

    async def aclose(self, grace: float = SHUTDOWN_GRACE_SECONDS) -> None:
        await self.deck_lists.aclose()
        for task in [*self._prep_tasks, *self._page_refreshing.values()]:
            task.cancel()
        await asyncio.gather(*self._prep_tasks, *self._page_refreshing.values(), return_exceptions=True)
        await self.batches.aclose()
        running = list(self._running.values())
        if not running:
            return
        _done, pending = await asyncio.wait(running, timeout=grace)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

    async def _apply_slotted(
        self,
        sub: str,
        proposal_id: str,
        row: dict[str, Any],
        *,
        via: str,
        version: int | None = None,
        shown_status: str | None = None,
        shown_status_at: int | None = None,
        logged_via: str | None = None,
    ) -> dict[str, Any]:
        if shown_status is not None:
            self.db.hold_blocked(sub)
            now = self.db.get_proposal(proposal_id, sub)
            held = now is not None and now["state"] == "pending" and now.get("status") == "held"
            moved = (
                shown_status_at is not None and int(now.get("status_at") or 0) != shown_status_at
                if held
                else False
            )
            if held and (shown_status != "held" or moved):
                raise self._now_held(sub, now)
        if via == "mcp":
            self.db.hold_blocked(sub)
            now = self.db.get_proposal(proposal_id, sub)
            if now is not None and now["state"] == "pending":
                self._assistant_may_apply(sub, now)
        if not self.db.claim_proposal(proposal_id, sub, expect_version=version):
            now = self.db.get_proposal(proposal_id, sub)
            if now is not None and now["state"] == "pending" and version is not None:
                raise self._changed(now)
            raise self._not_pending(sub, proposal_id, "applied")
        fresh = self.db.get_proposal(proposal_id, sub)
        if fresh is not None:
            row = {**fresh, **({"archidekt_backup": False} if row.get("archidekt_backup") is False else {})}
        if via != "mcp":
            return await self._apply_owned(sub, proposal_id, row, via=via, logged_via=logged_via)
        self._assistant_rows[proposal_id] = (
            sub,
            str(row.get("deck_id") or ""),
            _counted_rows(row.get("rows")),
        )
        try:
            return await self._apply_owned(sub, proposal_id, row, via=via, logged_via=logged_via)
        finally:
            self._assistant_unsaved.add(proposal_id)
            self._forget_assistant_rows(proposal_id)

    def _forget_assistant_rows(self, proposal_id: str) -> None:
        entry = self._assistant_rows.get(proposal_id)
        try:
            now = self.db.get_proposal(proposal_id, entry[0]) if entry else None
        except (sqlite3.Error, ValueError):
            logger.exception("could not look up how an apply ended")
            return
        if now is None or now["state"] != "applying":
            self._assistant_unsaved.discard(proposal_id)
            self._assistant_rows.pop(proposal_id, None)

    async def _apply_owned(
        self, sub: str, proposal_id: str, row: dict[str, Any], *, via: str, logged_via: str | None
    ) -> dict[str, Any]:
        lock = self._deck_locks.setdefault(f"{sub}:{row['deck_id']}", asyncio.Lock())
        progress: dict[str, Any] = {}
        coll = row.get("kind") == "collection"
        clone = row.get("kind") == "clone"
        new = row.get("kind") == "create_deck"
        account = row.get("kind") in ("lists", "action")
        self._progress[proposal_id] = progress
        progress["writes_started"] = False

        def journal() -> None:
            progress["writes_started"] = True
            self.db.note_apply_progress(
                proposal_id,
                {
                    **{k: progress[k] for k in JOURNAL_KEYS if k in progress},
                    **by_assistant(_counted_rows(row.get("rows"))),
                },
            )

        def by_assistant(rows: int) -> dict[str, Any]:
            return (
                {ASSISTANT_ROWS_KEY: {"rows": rows, "at": int(time.time())}} if via == "mcp" and rows else {}
            )

        patient.set(Patience())
        wait_note.set(progress)
        apply_writes.set(progress)
        before_apply_write.set(journal)
        dbwait._job_db.set(self.db)
        try:
            await lock.acquire()
        except BaseException:
            self.db.finish_proposal(proposal_id, state="failed", result={"error": "interrupted"})
            raise
        try:
            try:
                result = await self._apply_claimed(sub, row, progress)
            except DeckError as exc:
                landed = int(progress.pop("writes_landed", 0))
                if exc.kind == "backup_failed":
                    raise
                waits_again = exc.kind in TRY_AGAIN_KINDS and (
                    via == REVIEW_PAGE
                    or row.get("created_by_client") not in (None, BROWSER_CLIENT, ADMIN_CLIENT)
                )
                if (
                    waits_again
                    and _changed_anything(progress)
                    and await self._deck_as_before(sub, row, progress)
                ):
                    progress["deck_written"] = False
                    progress.pop("answer_lost", None)
                    progress["read_back_unchanged"] = True
                await self._drop_unused_backup(sub, proposal_id, progress, source_deck_id=row["deck_id"])
                if waits_again and not _changed_anything(progress):
                    if earlier := (row.get("result") or {}).get(UNANSWERED):
                        progress.setdefault(UNANSWERED, earlier)
                    if progress.get("read_back_unchanged"):
                        progress[UNANSWERED] = {
                            "version": row.get("version"),
                            "snapshot_id": progress.get("snapshot_id"),
                        }
                    detail = f"{_sentence(exc)} {TRY_AGAIN_NOTE}"
                    self.db.finish_proposal(
                        proposal_id,
                        state="pending",
                        result={**progress, "error": exc.kind, "detail": detail, "try_again": True},
                    )
                    self._audit(
                        "proposal_apply_stopped",
                        sub=sub,
                        detail={"proposal_id": proposal_id, "error": exc.kind, "state": "pending"},
                    )
                    raise DeckError(
                        exc.kind,
                        detail,
                        **{**exc.extra, **_sent(progress), "state": "pending", "try_again": True},
                    ) from exc
                if exc.kind == "stale" and not _changed_anything(progress):
                    if earlier := (row.get("result") or {}).get(UNANSWERED):
                        progress.setdefault(UNANSWERED, earlier)
                    self.db.finish_proposal(
                        proposal_id,
                        state="pending",
                        result={**progress, "error": exc.kind, "detail": str(exc)},
                    )
                    self.db.rebase_proposal(
                        proposal_id,
                        sub,
                        was=row["baseline_fingerprint"],
                        fingerprint=row["baseline_fingerprint"],
                        status="needs_look",
                        reason=getattr(exc, "recheck_reason", None) or "changed",
                    )
                    self._audit(
                        "proposal_apply_stopped",
                        sub=sub,
                        detail={"proposal_id": proposal_id, "error": exc.kind, "state": "pending"},
                    )
                    if isinstance(exc.extra, dict) and "state" not in exc.extra:
                        exc.extra.update(state="pending", status="needs_look")
                    raise
                if exc.kind == "rate_limited" and not _changed_anything(progress):
                    detail = f"{_sentence(exc)} {_rate_limited_note(progress, pending=True, collection=coll)}"
                    self.db.finish_proposal(
                        proposal_id,
                        state="pending",
                        result={**progress, "error": exc.kind, "detail": detail},
                    )
                    self._audit(
                        "proposal_apply_stopped",
                        sub=sub,
                        detail={"proposal_id": proposal_id, "error": exc.kind, "state": "pending"},
                    )
                    raise DeckError(
                        exc.kind, detail, **{**exc.extra, **_sent(progress), "state": "pending"}
                    ) from exc
                partial = (
                    bool(
                        progress.get("sent_entries") or progress.get("deck_id") or progress.get("answer_lost")
                    )
                    and exc.kind != "verify_mismatch"
                )
                detail = (
                    f"{_sentence(exc)} {_rate_limited_note(progress, collection=coll, clone=clone)}"
                    if exc.kind == "rate_limited"
                    else (
                        f"{_sentence(exc)} "
                        + _partial_note(progress, collection=coll, clone=clone, new_deck=new, account=account)
                    )
                    if partial
                    else str(exc)
                )
                written = by_assistant(rows_written(row, progress, landed, exc.kind))
                await self._record_when_free(
                    proposal_id,
                    state="failed",
                    result={**progress, "error": exc.kind, "detail": detail, **written},
                )
                board.settle(self, sub, proposal_id, "failed")
                self._audit(
                    "proposal_failed",
                    sub=sub,
                    detail={"proposal_id": proposal_id, "error": exc.kind, **_sent(progress)},
                )
                if exc.kind == "rate_limited" or partial:
                    raise DeckError(
                        exc.kind,
                        detail,
                        **{**exc.extra, **_sent(progress), **self._stopped_extras(sub, proposal_id)},
                    ) from exc
                raise
            except BaseException as exc:
                landed = int(progress.pop("writes_landed", 0))
                if _db_locked(exc) and "recording" in progress:
                    await self._record_when_free(proposal_id, state="applied", **progress["recording"])
                    result = self.describe(sub, proposal_id)
                else:
                    kind = "internal" if isinstance(exc, Exception) else "interrupted"
                    note = _partial_note(
                        progress, collection=coll, clone=clone, new_deck=new, account=account
                    )
                    unexpected = f"Applying failed unexpectedly. {note}"
                    progress.pop("recording", None)
                    stored = {
                        **progress,
                        "error": kind,
                        **({"detail": unexpected} if kind == "internal" else {}),
                        **by_assistant(rows_written(row, progress, landed, kind)),
                    }
                    if isinstance(exc, Exception):
                        await self._record_when_free(proposal_id, state="failed", result=stored)
                    else:
                        self.db.finish_proposal(proposal_id, state="failed", result=stored)
                    board.settle(self, sub, proposal_id, "failed")
                    self._audit(
                        "proposal_failed",
                        sub=sub,
                        detail={"proposal_id": proposal_id, "error": kind, **_sent(progress)},
                    )
                    if not isinstance(exc, Exception):
                        raise
                    logger.exception("apply failed")
                    raise DeckError("internal", unexpected) from exc
        finally:
            lock.release()
        self._audit(
            "proposal_applied", sub=sub, detail={"proposal_id": proposal_id, "via": logged_via or via}
        )
        board.settle(self, sub, proposal_id, "applied")
        if isinstance(result, dict) and "applied_via" in result:
            result["applied_via"] = self._applied_via(sub, proposal_id)
        return result

    def record_applied(
        self, proposal_id: str, result: dict[str, Any], progress: dict[str, Any], **kw: Any
    ) -> None:
        progress["recording"] = {"result": result, **kw}
        self.db.finish_proposal(proposal_id, state="applied", result=result, **kw)

    async def _record_when_free(self, proposal_id: str, **kw: Any) -> None:
        deadline = time.monotonic() + RECORD_WAIT_SECONDS
        while True:
            left = deadline - time.monotonic()
            if not self.db.write_free() and left > 0:
                await dbwait.until_write_free(self.db, left)
            try:
                self.db.finish_proposal(proposal_id, **kw)
                return
            except sqlite3.OperationalError as exc:
                if not _db_locked(exc) or deadline - time.monotonic() <= 0:
                    raise

    def _stopped_extras(self, sub: str, proposal_id: str) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub) or {}
        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        if not may_have_changed(result):
            return {"state": "failed"}
        return {
            "state": "failed",
            "may_have_changed": True,
            "retryable": False,
            **({"rest_offered": True} if self.rest_offered(row) else {}),
        }

    async def _apply_claimed(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        if row.get("kind") == "create_deck":
            return await self._apply_create(sub, row, progress)
        if row.get("kind") == "restore":
            return await self._apply_restore(sub, row, progress)
        if row.get("kind") == "details":
            return await self._apply_details(sub, row, progress)
        if row.get("kind") == "categories":
            return await self._apply_categories(sub, row, progress)
        if row.get("kind") == "custom_cards":
            return await self._apply_custom_cards(sub, row, progress)
        if row.get("kind") == "clone":
            return await self._apply_clone(sub, row, progress)
        if row.get("kind") == "collection":
            return await self._apply_collection(sub, row, progress)
        if row.get("kind") == "action":
            from . import actions

            return await actions.apply(self, sub, row, progress)
        if row.get("kind") == "lists":
            from . import account_lists

            return await account_lists.apply(self, sub, row, progress)
        changes = stored_changes(row["changes"])
        refuse_row_and_whole(changes)
        times = _StepTimes()
        async with times.step("read"):
            deck = await self._current_deck_for(sub, row)
        progress["read_rows"] = deck.rows_fingerprint()
        async with times.step("card_lookups"):
            changes, left_out = await self._left_out(sub, row, deck, changes)
        _before, after, _lines, _before_side, after_side = plan_zones(deck, changes)
        recategorise, _cat_lines = category_plan(deck, changes)
        async with times.step("card_lookups"):
            (
                resolve,
                modifiers,
                pinned,
                new_cats,
                side_cats,
                side_pinned,
                side_modifiers,
            ) = await self._resolve_adds(sub, deck, changes, after, after_side)
        payload = build_payload(
            deck,
            after,
            resolve,
            new_cats,
            modifiers,
            pinned,
            recategorise,
            after_side,
            side_cats,
            add_flags(changes, after, "main"),
            add_flags(changes, after_side, "side"),
            side_pinned,
            side_modifiers,
            add_labels(changes, after, "main"),
            add_labels(changes, after_side, "side"),
            row_counts(deck, target_rows(deck, changes)),
        )
        specs, _print_lines = printing_plan_rows(deck, changes)
        async with times.step("card_lookups"):
            payload += await self._printing_entries(sub, deck, specs)
        payload = one_write_per_row(deck, payload)
        snapshot_id = self._take_snapshot(sub, row, deck)
        progress["snapshot_id"] = snapshot_id
        async with times.step("backup"):
            backup = await self._backup_shared(sub, row, deck, snapshot_id)
        progress.update(backup)
        if not self._unchanged_since_read(deck, backup):
            async with times.step("read_again"):
                await self._rows_unchanged(sub, deck)
        if (kept := one_click.get()) is not None:
            kept["base"] = pickle.dumps(deck)
        for r in row.get("rows") or []:
            if r.get("kind") == "package":
                await self._call(
                    sub, lambda token, *_, i=str(r["package_id"]): self.client.package_cards(token, i)
                )

        def not_as_proposed(now: Deck) -> list[str]:
            return [
                *edit_mismatches(deck, changes, now, specs),
                *label_mismatches(changes, deck, now),
                *commander_surprise(row, deck, now),
            ]

        async with times.step("write"):
            whole = any(r.get("kind") == "package" for r in row.get("rows") or [])
            sending = (
                self._send_batched(sub, deck.id, payload, progress, held=deck)
                if whole and all(e["action"] in ("add", "modify") for e in payload)
                else self._send(sub, deck.id, payload, progress)
            )
            unanswered = await _unless_unanswered(sending)
        async with times.step("read_back"):
            verified = await _read_after(
                settled(lambda: self.get_deck(sub, deck.id), not_as_proposed, unsure=unanswered is not None),
                unanswered,
            )
        if (kept := one_click.get()) is not None:
            kept["verified"] = pickle.loads(pickle.dumps(verified))
        self.recheck_waiting(sub, verified)
        mismatches = not_as_proposed(verified)
        if unanswered is not None and mismatches:
            if not progress.get("sent_entries") and verified.rows_fingerprint() == progress["read_rows"]:
                progress["deck_written"] = False
                progress.pop("answer_lost", None)
                progress["read_back_unchanged"] = True
            else:
                progress["not_on_deck"] = mismatches
            raise unanswered
        result = {
            "snapshot_id": snapshot_id,
            **backup,
            "sent_entries": len(payload),
            "verified": not mismatches,
            "mismatched_cards": mismatches,
            "after_fingerprint": verified.fingerprint(),
            **({"left_out": left_out} if left_out else {}),
            **({"answer_lost": True} if unanswered is not None else {}),
            "seconds": times.result(),
        }
        if mismatches:
            progress.update(result)
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but the deck does not match the proposal for: "
                + ", ".join(mismatches)
                + f". A snapshot ({snapshot_id}) of the deck before the change was kept.",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    async def _left_out(
        self, sub: str, row: dict[str, Any], deck: Deck, changes: list[Change]
    ) -> tuple[list[Change], list[dict[str, str]]]:
        if row.get("created_by_client") in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            return changes, []
        gone: set[str] = set()
        for name, ch in new_card_adds(deck, changes).items():
            if not ch.pinned and await self._lookup_printing(sub, ch) == NOT_ON_ARCHIDEKT:
                gone.add(name.casefold())
        if not gone:
            return changes, []
        kept = [
            c for c in changes if not (c.action == "add" and not c.pinned and c.card_name.casefold() in gone)
        ]
        names = list(dict.fromkeys(c.card_name for c in changes if c not in kept))
        if not kept:
            raise DeckError(
                "not_found",
                "Archidekt doesn't have " + ", ".join(f"“{n}”" for n in names) + ", so nothing was sent.",
            )
        return kept, [{"name": n, "why": "Archidekt doesn't have this card"} for n in names]

    async def _resolve_adds(
        self,
        sub: str,
        deck: Deck,
        changes: list[Change],
        after: dict[str, int],
        after_side: dict[str, int] | None = None,
    ) -> tuple[
        dict[str, int],
        dict[str, str],
        dict[str, list[dict[str, Any]]],
        dict[str, list[str]],
        dict[str, list[str]],
        dict[str, list[dict[str, Any]]],
        dict[str, str],
    ]:
        after_side = after_side or {}

        def key_for(name: str, counts: dict[str, int]) -> str:
            face = front_face(name).lower()
            whole = next((k for k in counts if k.lower() == name.lower()), None)
            return whole or next((k for k in counts if front_face(k).lower() == face), name)

        have = {c.name.lower() for c in deck.main_cards}
        have_side = {c.name.lower() for c in deck.side_cards}
        adds: dict[str, list[Change]] = {}
        side_adds: dict[str, list[Change]] = {}
        for ch in changes:
            if ch.action == "add" and ch.zone == "side":
                side_adds.setdefault(key_for(ch.card_name, after_side), []).append(ch)
            elif ch.action == "add":
                adds.setdefault(key_for(ch.card_name, after), []).append(ch)
        resolve: dict[str, int] = {}
        modifiers: dict[str, str] = {}
        pinned: dict[str, list[dict[str, Any]]] = {}
        new_cats: dict[str, list[str]] = {}
        side_cats: dict[str, list[str]] = {}
        side_pinned: dict[str, list[dict[str, Any]]] = {}
        side_modifiers: dict[str, str] = {}

        async def pin_for(ch: Change, cats: list[str]) -> dict[str, Any]:
            card = await self._call(
                sub,
                lambda token, *_: self.client.resolve_card(
                    token,
                    ch.card_name,
                    set_code=ch.set_code,
                    collector_number=ch.collector_number,
                    require_printing=True,
                ),
            )
            return {
                "cardid": card["id"],
                "modifier": ch.finish or "Normal" if ch.back else _made_in(ch.card_name, card, ch.finish),
                "quantity": ch.quantity or 1,
                "categories": cats,
                "back": ch.back,
            }

        async def pin_plain(ch: Change, rows: list[Any], cats: list[str]) -> dict[str, Any]:
            finish = ch.finish or "Normal"
            if ch.beside is not None:
                rows = [c for c in rows if c.relation_id == ch.beside]
            first = _rows_kept_first(deck, rows)[0] if rows else None
            if first and first.set_code and first.collector_number:
                same = {"set_code": first.set_code, "collector_number": first.collector_number}
                try:
                    pin = await pin_for(dataclasses.replace(ch, **same), cats)
                except DeckError:
                    pin = None
                if pin and pin["modifier"] == finish:
                    return pin
            card = await self._resolved(sub, ch.card_name)
            return {
                "cardid": card["id"],
                "modifier": _made_in(ch.card_name, card, ch.finish),
                "quantity": ch.quantity or 1,
                "categories": cats,
            }

        refused: list[DeckError] = []

        async def pins(chs: list[Change], rows: list[Any]) -> list[dict[str, Any]]:
            if not _own_rows(deck, chs, rows):
                return []
            made = []
            for p in adds_placed(deck, rows, chs):
                c, held = p.change, p.row
                try:
                    if held is not None and not c.pinned:
                        pin = {
                            "cardid": held.card_id,
                            "modifier": held.modifier or "Normal",
                            "quantity": c.quantity or 1,
                            "categories": list(held.categories or []),
                        }
                    elif c.pinned:
                        pin = await pin_for(c, list(held.categories or []) if held else p.categories)
                    else:
                        pin = await pin_plain(c, rows, p.categories)
                except DeckError as exc:
                    if not exc.extra.get("finish_not_made"):
                        raise
                    refused.append(exc)
                    continue
                if held is not None:
                    pin["relation_id"] = held.relation_id
                elif _marked(c) or c.beside is not None:
                    pin["back"] = True
                flags = _own_flags(c)
                if p.mana_value is not None:
                    flags = flags._replace(mana_value=p.mana_value)
                made.append({**pin, "label": c.label or p.label or None, "flags": flags})
            return made

        def modifier_of(name: str, card: dict[str, Any], finish: str) -> str:
            try:
                return _made_in(name, card, finish)
            except DeckError as exc:
                refused.append(exc)
                return finish

        for key, chs in side_adds.items():
            side_cats[key] = _side_categories(deck, chs)
            rows = [c for c in deck.side_cards if c.name.lower() == key.lower()]
            side_pinned[key] = await pins(chs, rows)
            if after_side.get(key, 0) > 0 and key.lower() not in have_side and not side_pinned[key]:
                card = await self._resolved(sub, key)
                resolve[key] = card["id"]
                finish = next((c.finish for c in chs if c.finish), None)
                if finish:
                    side_modifiers[key] = modifier_of(key, card, finish)
        for name, qty in after_side.items():
            if qty > 0 and name.lower() not in have_side and name not in side_adds:
                side_cats[name] = _side_categories(deck, [Change("add", name, zone="side")])
                resolve[name] = (await self._resolved(sub, name))["id"]
        for key, chs in adds.items():
            cats = _all_categories(chs)
            if cats:
                new_cats[key] = cats
            rows = [c for c in deck.main_cards if c.name.lower() == key.lower()]
            pinned[key] = await pins(chs, rows)
        for name, qty in after.items():
            if qty > 0 and name.lower() not in have and not pinned.get(name):
                card = await self._resolved(sub, name)
                resolve[name] = card["id"]
                finish = next((c.finish for c in adds.get(name, []) if c.finish), None)
                if finish:
                    modifiers[name] = modifier_of(name, card, finish)
        if refused:
            raise _all_refused(refused)
        return resolve, modifiers, pinned, new_cats, side_cats, side_pinned, side_modifiers

    async def _printing_entries(
        self, sub: str, deck: Deck, specs: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        rows = {c.relation_id: c for c in deck.cards if c.relation_id is not None}
        out: list[dict[str, Any]] = []
        for spec in specs:
            switch = next(((k, a) for _f, k, a, _w in SWITCHES.values() if k in spec), None)
            if switch is not None:
                for rid in spec["relation_ids"]:
                    entry = _entry("modify", rows[rid], rows[rid].quantity)
                    entry["modifications"][switch[1]] = spec[switch[0]]
                    if bool(getattr(rows[rid], switch[0])) != spec[switch[0]]:
                        out.append(entry)
                continue
            if "mana_value" in spec:
                for rid in spec["relation_ids"]:
                    if _same_mana_value(rows[rid].custom_cmc, spec["mana_value"]):
                        continue
                    entry = _entry("modify", rows[rid], rows[rid].quantity)
                    entry["modifications"]["customCmc"] = spec["mana_value"]
                    entry["modifications"]["companion"] = bool(rows[rid].companion)
                    out.append(entry)
                continue
            if "label" in spec:
                for rid in spec["relation_ids"]:
                    if _same_label(rows[rid].label, spec["label"]):
                        continue
                    entry = _entry("modify", rows[rid], rows[rid].quantity)
                    entry["modifications"]["label"] = spec["label"] or NO_LABEL
                    entry["modifications"]["companion"] = bool(rows[rid].companion)
                    out.append(entry)
                continue
            if spec.get("set_code"):
                card = await self._call(
                    sub,
                    lambda token, *_, spec=spec: self.client.resolve_card(
                        token,
                        spec["name"],
                        set_code=spec["set_code"],
                        collector_number=spec["collector_number"],
                        require_printing=True,
                    ),
                )
                spec["cardid"] = card["id"]
                spec["modifiers"] = {}
                for r in spec["rows"]:
                    modifier = finish_modifier(
                        card["options"], foil=r["finish"] == "Foil", etched=r["finish"] == "Etched"
                    )
                    if modifier != r["finish"]:
                        raise DeckError(
                            "invalid",
                            f"{spec['name']} ({spec['set_code'].upper()} {spec['collector_number']}) does "
                            f"not come in {r['finish']}; it offers "
                            f"{', '.join(card['options']) or 'no finish'}. Name the finish in the change, "
                            "or pick another printing. Nothing was changed.",
                        )
                    spec["modifiers"][modifier] = spec["modifiers"].get(modifier, 0) + int(r["quantity"])
                    entry = _add_entry(card["id"], int(r["quantity"]), r["categories"], modifier)
                    entry["modifications"]["companion"] = bool(r.get("companion"))
                    entry["modifications"]["flippedDefault"] = bool(r.get("flipped_default"))
                    if r.get("label"):
                        entry["modifications"]["label"] = r["label"]
                    if r.get("custom_cmc") is not None:
                        entry["modifications"]["customCmc"] = r["custom_cmc"]
                    out.append(entry)
                spec["modifier"] = next(iter(spec["modifiers"])) if len(spec["modifiers"]) == 1 else None
                for rid in spec["relation_ids"]:
                    out.append(_entry("remove", rows[rid], 0))
            else:
                spec["modifier"] = spec["finish"]
                for rid in spec["relation_ids"]:
                    if (rows[rid].modifier or "Normal") == spec["finish"]:
                        continue
                    entry = _entry("modify", rows[rid], rows[rid].quantity)
                    entry["modifications"]["modifier"] = spec["finish"]
                    entry["modifications"]["companion"] = bool(rows[rid].companion)
                    out.append(entry)
        return out

    async def _send_batched(
        self,
        sub: str,
        deck_id: str,
        payload: list[dict[str, Any]],
        progress: dict[str, Any],
        *,
        held: Deck | None = None,
    ) -> None:
        there = (
            [
                {
                    "cardid": c.card_id,
                    "categories": c.categories,
                    "held": c.relation_id,
                    "quantity": c.quantity,
                }
                for c in held.cards
            ]
            if held
            else []
        )
        progress["sent_entries"], progress["of_entries"] = 0, len(payload)
        for start in range(0, len(payload), CARD_WRITE_BATCH):
            batch = payload[start : start + CARD_WRITE_BATCH]
            lost_before = progress.get("answer_lost")
            try:
                await _writing(progress, self._call(sub, self.client.modify_cards, deck_id, batch))
            except DeckError as exc:
                taken = (
                    exc.kind == "contract" and exc.http_status is not None and 200 <= exc.http_status < 300
                )
                if not taken and may_have_landed(exc):
                    logger.warning("Archidekt did not answer for %d cards; reading the deck", len(batch))
                    try:
                        again = await self._entries_missing(sub, deck_id, [*there, *payload[:start]], batch)
                    except DeckError as unread:
                        raise exc from unread
                    if again:
                        raise
                    if not lost_before:
                        progress.pop("answer_lost", None)
                    progress["sent_entries"] += len(batch)
                    continue
                if not taken and (exc.kind != "contract" or exc.http_status != 400 or len(batch) == 1):
                    raise
                if taken:
                    logger.warning(
                        "Archidekt's answer to %d cards could not be read; reading the deck", len(batch)
                    )
                    again = await self._entries_missing(sub, deck_id, [*there, *payload[:start]], batch)
                else:
                    logger.warning(
                        "Archidekt refused %d cards in one request; sending them one at a time", len(batch)
                    )
                    again = batch
                progress["sent_entries"] += len(batch) - len(again)
                for entry in again:
                    await _writing(progress, self._call(sub, self.client.modify_card, deck_id, entry))
                    progress["sent_entries"] += 1
                continue
            progress["sent_entries"] += len(batch)

    async def _entries_missing(
        self, sub: str, deck_id: str, before: list[dict[str, Any]], batch: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:

        def key(card_id: Any, categories: Any) -> tuple[Any, str]:
            return card_id, str((list(categories or []) or [""])[0]).casefold()

        def copies_to_spare(cards: list[Any]) -> Counter[Any]:
            asked = {
                e["deckRelationId"]: e["modifications"]["quantity"]
                for e in [*before, *batch]
                if e.get("action") == "modify"
            }
            stood = {e["held"]: max(e["quantity"], asked.get(e["held"], 0)) for e in before if "held" in e}
            spare: Counter[Any] = Counter()
            for c in cards:
                spare[c.card_id] += max(0, c.quantity - stood.get(c.relation_id, 0))
            for e in before:
                if e.get("action") == "add":
                    spare[e.get("cardid")] -= e["modifications"]["quantity"]
            return spare

        async def missing() -> list[dict[str, Any]]:
            deck = await self.get_deck(sub, deck_id)
            have = Counter(key(c.card_id, c.categories) for c in deck.cards)
            count = {c.relation_id: c.quantity for c in deck.cards}
            for entry in before:
                if entry.get("action") == "modify":
                    continue
                have[key(entry.get("cardid"), entry.get("categories"))] -= 1
            spare = copies_to_spare(deck.cards)
            out = []
            for entry in sorted(batch, key=lambda e: not e.get("categories")):
                if entry.get("action") == "modify":
                    if count.get(entry["deckRelationId"]) != entry["modifications"]["quantity"]:
                        out.append(entry)
                    continue
                card, qty = entry.get("cardid"), entry["modifications"]["quantity"]
                k = key(card, entry.get("categories"))
                if spare[card] >= qty and (have[k] > 0 or not entry.get("categories")):
                    have[k] -= 1
                    spare[card] -= qty
                else:
                    out.append(entry)
            return [e for e in batch if e in out]

        first = await missing()
        if not first:
            return first
        await asyncio.sleep(EDIT_REREAD_DELAY)
        return await missing()

    async def _send(
        self, sub: str, deck_id: str, payload: list[dict[str, Any]], progress: dict[str, Any]
    ) -> None:
        progress["sent_entries"], progress["of_entries"] = 0, len(payload)
        for entry in payload:
            await _writing(progress, self._call(sub, self.client.modify_card, deck_id, entry))
            progress["sent_entries"] += 1

    async def _current_deck_for(self, sub: str, row: dict[str, Any]) -> Deck:
        from . import recheck

        kept = one_click.get()
        read = kept.pop("read", None) if kept is not None else None
        if (
            read is not None
            and read[1] == str(row["deck_id"])
            and time.monotonic() - read[0] < ONE_CLICK_REUSE
            and not self._written_since(read[1], (before := pickle.loads(read[2])).read_began)
        ):
            deck = before
            kept["read_at"] = read[0]
        else:
            deck = await self.get_own_deck(sub, row["deck_id"])
        status, reason = recheck.check(self, sub, row, deck)
        if status == "needs_look":
            raise needs_look_error(reason)
        self._words_as_now(sub, row, deck)
        return deck

    def _words_as_now(self, sub: str, row: dict[str, Any], deck: Deck) -> None:
        from . import recheck

        try:
            rows = recheck.words_now(self, sub, row, deck)
            if rows is None:
                return
            said, at = str(row.get("diff_text") or ""), 0
            for was, now in zip(map(row_line, row["rows"]), map(row_line, rows), strict=True):
                here = said.find(was, at)
                if here >= 0:
                    said = said[:here] + now + said[here + len(was) :]
                    at = here + len(now)
            with self.db.tx() as c:
                c.execute(
                    "UPDATE proposals SET rows_json = ?, diff_text = ? WHERE id = ? AND owner_sub = ? "
                    "AND state IN ('pending', 'applying') AND version = ?",
                    (json.dumps(rows), said, row["id"], sub, int(row.get("version") or 1)),
                )
            row["rows"], row["diff_text"] = rows, said
        except Exception:
            logger.exception("the words of a waiting proposal were not brought up to date")

    async def _rows_unchanged(self, sub: str, deck: Deck) -> None:
        from . import recheck

        now = await self.get_own_deck(sub, deck.id)
        if now.rows_fingerprint() != deck.rows_fingerprint():
            raise needs_look_error(recheck.REASON_DURING_APPLY)

    def _unchanged_since_read(self, deck: Deck, backup: dict[str, Any]) -> bool:
        kept = one_click.get()
        read_at = kept.get("read_at") if kept is not None else None
        return (
            read_at is not None
            and not backup.get("backup_deck_id")
            and not backup.get("backup_url")
            and time.monotonic() - read_at < ONE_CLICK_REUSE
            and not self._written_since(deck.id, deck.read_began)
        )

    def recheck_waiting(
        self, sub: str, deck: Deck, *, renamed: dict[str, str] | None = None
    ) -> dict[str, str]:
        from . import recheck

        out: dict[str, str] = {}
        try:
            board = self.db.pending_board(sub, deck.id)
        except DatabaseBusy:
            say_busy("the re-check of waiting proposals")
            return out
        except Exception:
            logger.exception("re-check of waiting proposals failed")
            return out
        for line in board:
            row = self.db.get_proposal(line["id"], sub)
            filled = row and fill_commander_names(row.get("rows"), deck, row.get("changes"))
            if (
                row
                and filled
                and self.db.fill_proposal_rows(row["id"], sub, filled, int(row.get("version") or 1))
            ):
                row["rows"] = filled
            if row:
                self._words_as_now(sub, row, deck)
            if line.get("status") == "held":
                continue
            if row is None or not row.get("baseline_fingerprint"):
                continue
            try:
                status, reason = recheck.check(self, sub, row, deck)
            except Exception:
                logger.exception("re-check of a waiting proposal failed")
                continue
            was_renamed = recheck.renamed_reason(row, renamed or {})
            if was_renamed:
                status, reason = "needs_look", was_renamed
            if status is None:
                continue
            if self.db.rebase_proposal(
                row["id"],
                sub,
                was=row["baseline_fingerprint"],
                fingerprint=deck.fingerprint(),
                status=status,
                reason=reason,
                version=row.get("version"),
            ):
                out[row["id"]] = status
        return out

    async def _own_tag_colours(self, sub: str, raw: Any, actions: tuple[str, ...] | None) -> Any:
        from . import account_lists

        if not isinstance(raw, list):
            return raw

        def bare(item: Any) -> bool:
            if not isinstance(item, dict) or (actions is not None and item.get("action") not in actions):
                return False
            if item.get("back"):
                return False
            label = item.get("label")
            return (
                isinstance(label, str)
                and bool(clean_text(label))
                and "," not in label
                and not item.get("color")
                and not item.get("colour")
            )

        if not any(bare(item) for item in raw):
            return raw
        try:
            tags = (await account_lists.read(self, sub, "color_tags"))["items"]
        except DeckError:
            return raw
        own = {
            str(t["name"]).casefold(): t
            for t in tags
            if t.get("name") and LABEL_COLOUR.fullmatch(str(t.get("color") or ""))
        }
        out = []
        for item in raw:
            tag = own.get(clean_text(item["label"]).casefold()) if bare(item) else None
            out.append({**item, "label": tag["name"], "color": tag["color"]} if tag else item)
        return out

    async def _tag_colours(
        self,
        sub: str,
        raw: Any,
        deck: Deck,
        actions: tuple[str, ...] | None = TAG_ACTIONS,
        waiting: list[dict[str, Any]] | None = None,
        as_typed: bool = False,
    ) -> Any:
        if not isinstance(raw, list):
            return raw
        tagged = [
            isinstance(item, dict)
            and (actions is None or item.get("action") in actions)
            and not item.get("back")
            and isinstance(item.get("label"), str)
            and ("," not in (said := item["label"].rstrip(", ")) or bool(split_label(said)[1]))
            for item in raw
        ]
        given = [
            split_label(clean_text(item["label"].rstrip(", "))) if on else ("", "")
            for item, on in zip(raw, tagged, strict=True)
        ]
        given = [
            (name, colour or str(item.get("color") or item.get("colour") or "") if on else "")
            for item, on, (name, colour) in zip(raw, tagged, given, strict=True)
        ]

        def named(name: Any, tag: str) -> tuple[str, str]:
            return front_face(clean_text(name or "")).casefold(), tag.casefold()

        renewed = {
            named(item.get("card_name"), name)
            for item, on, (name, _) in zip(raw, tagged, given, strict=True)
            if on and item.get("action") == "set_label"
        }
        renewed_ids = {
            (str(item.get("custom_card_id")).strip(), name.casefold())
            for item, on, (name, _) in zip(raw, tagged, given, strict=True)
            if on and item.get("custom_card_id") is not None
        }
        held = [
            (name, colour or str(ch.get("color") or ""), (ch.get("action"), named(ch.get("card_name"), name)))
            for ch in waiting or []
            for name, colour in [split_label(str(ch.get("label") or ""))]
        ]
        colours: dict[str, str] = {}
        spelled: dict[str, str] = {}
        left_behind: list[tuple[str, str]] = []
        changed = renewed | {
            named(ch.get("card_name"), split_label(str(ch.get("label") or ""))[0])
            for ch in waiting or []
            if ch.get("action") == "set_label"
        }
        for c in [*deck.cards, *deck.custom_cards]:
            name, colour = split_label(c.label)
            own_id = (str(getattr(c, "custom_card_id", None)), name.casefold())
            if named(c.name, name) in changed or own_id in renewed_ids:
                left_behind.append((name, colour))
                continue
            if name and colour:
                colours.setdefault(name.casefold(), colour)
            if name:
                spelled.setdefault(name.casefold(), name)
        asked_again = {
            (item.get("action"), named(item.get("card_name"), name))
            for item, on, (name, _) in zip(raw, tagged, given, strict=True)
            if on
        }
        for name, _colour, whose in held:
            if name and whose not in asked_again:
                spelled.setdefault(name.casefold(), name)
        for name, colour in [*given, *((name, colour) for name, colour, _ in held), *left_behind]:
            if name and colour:
                colours.setdefault(name.casefold(), colour)
        out = []
        for item, on, (name, colour) in zip(raw, tagged, given, strict=True):
            typed = item.get("color") or item.get("colour") or colour if on else None
            known = typed or colours.get(name.casefold())
            out.append(
                {**item, "label": name, **({"color": known} if known else {})} if on and name else item
            )
        out = await self._own_tag_colours(sub, out, actions)
        if as_typed:
            return out
        for item, on, (name, _) in zip(out, tagged, given, strict=True):
            if on and name:
                spelled.setdefault(name.casefold(), item["label"])
        return [
            {**item, "label": spelled[name.casefold()]} if on and name else item
            for item, on, (name, _) in zip(out, tagged, given, strict=True)
        ]

    def _take_snapshot(self, sub: str, row: dict[str, Any], deck: Deck) -> str:
        shared = batch.shared_snapshots.get()
        if shared is not None and str(deck.id) in shared:
            snapshot_id = shared[str(deck.id)]["snapshot_id"]
            self.db.finish_proposal(row["id"], state="applying", snapshot_id=snapshot_id)
            return snapshot_id
        if (
            shared is None
            and row.get("created_by_client") == BROWSER_CLIENT
            and row.get("kind") in PAGE_SESSION_KINDS
            and not deletes_categories(row)
            and not own_snapshot.get()
        ):
            prev = self.db.page_session_snapshot(sub, str(deck.id))
            if prev and deck.fingerprint_is(prev["after_fingerprint"]):
                self.db.finish_proposal(row["id"], state="applying", snapshot_id=prev["snapshot_id"])
                return prev["snapshot_id"]
        snapshot_id = secrets.token_urlsafe(12)
        saved = self.db.save_snapshot(
            snapshot_id,
            owner_sub=sub,
            deck_id=deck.id,
            proposal_id=row["id"],
            fingerprint=deck.fingerprint(),
            deck=deck.raw,
            while_applying=True,
        )
        if not saved:
            raise DeckError(
                "not_found",
                "This proposal was deleted, with your gateway data, while it was being applied. "
                "Nothing was sent to Archidekt.",
            )
        self.db.finish_proposal(row["id"], state="applying", snapshot_id=snapshot_id)
        if shared is not None:
            shared[str(deck.id)] = {"snapshot_id": snapshot_id}
        return snapshot_id

    async def _deck_as_before(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> bool:
        if progress.get("sent_entries") or progress.get("deck_id") or not progress.get("read_rows"):
            return False

        def as_before(now: Deck) -> bool:
            return now.rows_fingerprint() == progress["read_rows"]

        try:
            now = await settled(lambda: self.get_own_deck(sub, row["deck_id"]), as_before, unsure=True)
        except DeckError:
            return False
        return as_before(now)

    async def _drop_unused_backup(
        self, sub: str, proposal_id: str, progress: dict[str, Any], *, source_deck_id: str
    ) -> None:
        backup_id = progress.get("backup_deck_id")
        if not backup_id or _changed_anything(progress):
            return
        if progress.get("backup_reused") or self.db.backup_users(sub, str(backup_id)) > 1:
            return
        snap = self.db.get_snapshot(str(progress.get("snapshot_id") or ""), sub)
        shared = batch.shared_snapshots.get()
        for made in (shared or {}).values():
            if str((made.get("backup") or {}).get("backup_deck_id")) == str(backup_id):
                made.pop("backup")
        if (
            not is_digits(str(backup_id))
            or str(backup_id) == str(source_deck_id)
            or snap is None
            or str(snap.get("backup_deck_id") or "") != str(backup_id)
        ):
            self._audit(
                "backup_delete_skipped",
                sub=sub,
                detail={"proposal_id": proposal_id, "backup_deck_id": str(backup_id)},
            )
            return
        if self.client.pacer.paused():
            self._queue_backup_delete(sub, proposal_id, progress, source_deck_id, why="paused")
            return
        spent = Patience()
        spent.waits = RATE_LIMIT_WAITS
        allowance = patient.set(spent)
        try:
            with backup_writes():
                await self._call(sub, self.client.delete_deck, str(backup_id))
        except DeckError as exc:
            if exc.kind in BACKUP_DELETE_TRANSIENT:
                self._queue_backup_delete(sub, proposal_id, progress, source_deck_id, why=exc.kind)
                return
            progress["backup_note"] = BACKUP_KEPT
            self._audit(
                "backup_delete_failed",
                sub=sub,
                detail={"proposal_id": proposal_id, "backup_deck_id": backup_id, "error": exc.kind},
            )
            return
        finally:
            patient.reset(allowance)
        self.db.clear_backup_everywhere(sub, str(backup_id))
        progress.pop("backup_deck_id", None)
        progress.pop("backup_url", None)
        progress["backup_deleted"] = True
        self._audit(
            "backup_deleted", sub=sub, detail={"proposal_id": proposal_id, "backup_deck_id": backup_id}
        )

    def _queue_backup_delete(
        self, sub: str, proposal_id: str, progress: dict[str, Any], source_deck_id: str, *, why: str
    ) -> None:
        due = int(time.time() + self.client.pacer.pause_left()) + BACKUP_DELETE_MARGIN
        backup_id = str(progress["backup_deck_id"])
        self.db.queue_backup_delete(
            str(progress["snapshot_id"]),
            sub=sub,
            backup_deck_id=backup_id,
            deck_id=str(source_deck_id),
            proposal_id=proposal_id,
            due=due,
            expect=self._backups_made.pop(backup_id, None) or self.db.backup_made(backup_id),
        )
        progress["backup_note"] = BACKUP_LATER
        self._audit(
            "backup_delete_queued",
            sub=sub,
            detail={"proposal_id": proposal_id, "backup_deck_id": backup_id, "error": why, "due": due},
        )

    async def backup_delete_loop(self) -> None:
        while True:
            await asyncio.sleep(BACKUP_DELETE_EVERY)
            try:
                await self.delete_one_queued_backup()
            except Exception:
                logger.exception("queued backup delete failed")

    async def delete_one_queued_backup(self) -> dict[str, Any] | None:
        with dbwait.job(self.db):
            return await self._delete_one_queued_backup()

    async def _delete_one_queued_backup(self) -> dict[str, Any] | None:
        if not self.settings.writes_enabled or self.client.pacer.paused():
            return None
        job = self.db.next_backup_delete(int(time.time()))
        if job is None:
            return None
        sub, sid = job["sub"], job["snapshot_id"]
        backup_id, deck_id, pid = job["backup_deck_id"], job["deck_id"], job["proposal_id"]
        snap = self.db.get_snapshot(sid, sub)
        expect = job.get("expect") if isinstance(job.get("expect"), dict) else {}
        trim = bool(expect.get("trim"))
        if trim and not self._over_backup_limit(sub, deck_id, backup_id):
            self.db.drop_backup_delete(sid)
            self._audit(
                "backup_delete_skipped",
                sub=sub,
                detail={"backup_deck_id": backup_id, "later": True, "within_limit": True},
            )
            return {"skipped": sid, "within_limit": True}
        proposal = self.db.get_proposal(pid, sub) if pid else None
        changed = (
            proposal is not None
            and proposal.get("snapshot_id") == sid
            and _changed_anything(proposal.get("result") or {})
        )
        if (
            not is_digits(backup_id)
            or backup_id == deck_id
            or snap is None
            or str(snap.get("backup_deck_id") or "") != backup_id
            or str(snap.get("deck_id") or "") != deck_id
            or changed
        ):
            self.db.drop_backup_delete(sid)
            self._audit(
                "backup_delete_skipped",
                sub=sub,
                detail={"proposal_id": pid, "backup_deck_id": backup_id, "later": True},
            )
            return {"skipped": sid}
        attempts = int(job["attempts"]) + 1
        link = self.db.get_link(sub) or {}
        linked = _link_identity(link)

        def relinked() -> bool:
            return (
                not self.db.backup_delete_queued(sid) or _link_identity(self.db.get_link(sub) or {}) != linked
            )

        gone = False
        try:
            copy = await self._call(sub, self.client.get_deck, backup_id)
            if relinked():
                return {"relinked": sid}
            user_id = str(link.get("archidekt_user_id") or "")
            if not user_id or not copy.owner_id or str(copy.owner_id) != user_id:
                return self._give_up_backup_delete(job, attempts, "not_owner")
            if not _backup_as_made(copy, job):
                if trim:
                    self.db.record_backup_made(
                        backup_id, {**(self.db.backup_made(backup_id) or {}), "kept": True}
                    )
                return self._give_up_backup_delete(job, attempts, "copy_changed")
            await self._call(sub, self.client.delete_deck, backup_id)
        except DeckError as exc:
            if relinked():
                return {"relinked": sid}
            if exc.kind == "not_found":
                gone = True
            elif exc.kind in BACKUP_DELETE_TRANSIENT and attempts < BACKUP_DELETE_TRIES:
                return self._retry_backup_delete(job, attempts, exc.kind)
            else:
                return self._give_up_backup_delete(job, attempts, exc.kind)
        except Exception:
            logger.exception("queued backup delete %s failed unexpectedly", sid)
            if attempts < BACKUP_DELETE_TRIES:
                return self._retry_backup_delete(job, attempts, "internal")
            return self._give_up_backup_delete(job, attempts, "internal")
        self.db.drop_backup_delete(sid)
        self.db.clear_backup_everywhere(sub, backup_id)
        self._reword_backup_note(sub, pid, sid, None)
        self._audit(
            "backup_deleted",
            sub=sub,
            detail={
                "proposal_id": pid,
                "backup_deck_id": backup_id,
                "later": True,
                **({"already_gone": True} if gone else {}),
            },
        )
        return {"deleted": sid, **({"already_gone": True} if gone else {})}

    def _retry_backup_delete(self, job: dict[str, Any], attempts: int, error: str) -> dict[str, Any]:
        sid = job["snapshot_id"]
        wait = max(
            self.client.pacer.pause_left() + BACKUP_DELETE_MARGIN,
            BACKUP_DELETE_BACKOFF * 2 ** (attempts - 1),
        )
        due = int(time.time() + wait)
        self.db.reschedule_backup_delete(sid, due=due, attempts=attempts)
        self._audit(
            "backup_delete_failed",
            sub=job["sub"],
            detail={
                "proposal_id": job["proposal_id"],
                "backup_deck_id": job["backup_deck_id"],
                "error": error,
                "later": True,
                "attempts": attempts,
                "due": due,
            },
        )
        return {"retry": sid, "attempts": attempts, "due": due}

    def _give_up_backup_delete(self, job: dict[str, Any], attempts: int, error: str) -> dict[str, Any]:
        sid, sub, pid = job["snapshot_id"], job["sub"], job["proposal_id"]
        self.db.drop_backup_delete(sid)
        backup_id = str(job["backup_deck_id"])
        if error != "copy_changed" and is_digits(backup_id):
            record = self.db.backup_made(backup_id) or {"sub": sub, "deck_id": str(job["deck_id"])}
            self.db.record_backup_made(backup_id, {**record, "kept": True, "given_up": error})
        self._reword_backup_note(sub, pid, sid, BACKUP_KEPT)
        self._audit(
            "backup_delete_given_up",
            sub=sub,
            detail={
                "proposal_id": pid,
                "backup_deck_id": job["backup_deck_id"],
                "error": error,
                "attempts": attempts,
            },
        )
        return {"given_up": sid, "error": error}

    def _drop_backup_deletes_on_relink(self, sub: str) -> None:
        for job in self.db.queued_backup_deletes():
            if job.get("sub") == sub:
                self._give_up_backup_delete(job, int(job.get("attempts") or 0), "relinked")

    def _reword_backup_note(self, sub: str, proposal_id: str, snapshot_id: str, note: str | None) -> None:

        def reword(result: Any) -> dict[str, Any] | None:
            if (
                not isinstance(result, dict)
                or str(result.get("snapshot_id") or "") != snapshot_id
                or result.get("backup_note") != BACKUP_LATER
            ):
                return None
            out = dict(result)
            if note is None:
                for key in ("backup_note", "backup_deck_id", "backup_url"):
                    out.pop(key, None)
                out["backup_deleted"] = True
            else:
                out["backup_note"] = note
            if isinstance(out.get("detail"), str):
                out["detail"] = (
                    out["detail"].replace(f" {BACKUP_LATER}", "").replace(BACKUP_LATER, "")
                    if note is None
                    else out["detail"].replace(BACKUP_LATER, note)
                )
            return out

        if proposal_id:
            self.db.edit_proposal_result(proposal_id, sub, reword)

    async def _backup_shared(
        self, sub: str, row: dict[str, Any], deck: Deck, snapshot_id: str
    ) -> dict[str, Any]:
        made = await self._backup_on_archidekt(sub, row, deck, snapshot_id)
        shared = (batch.shared_snapshots.get() or {}).get(str(deck.id))
        if shared is not None and made.get("backup_deck_id") and not made.get("backup_shared"):
            shared["backup"] = dict(made)
        return made

    async def _backup_on_archidekt(
        self, sub: str, row: dict[str, Any], deck: Deck, snapshot_id: str
    ) -> dict[str, Any]:
        if not self.live.get("archidekt_backups"):
            return {}
        if row.get("archidekt_backup") is False:
            return {"archidekt_backup": "skipped"}
        if self.is_backup_copy(sub, deck):
            return {"archidekt_backup": "skipped_backup_copy"}
        shared = (batch.shared_snapshots.get() or {}).get(str(deck.id))
        if shared is not None and shared.get("backup"):
            return {"backup_url": shared["backup"].get("backup_url", ""), "backup_shared": True}
        reason = f"before proposal {row['id']} changed this deck ({row.get('kind') or 'edit'})"
        try:
            reused = await self._reuse_backup(sub, deck, snapshot_id)
            if reused:
                return reused
            made = await self._backup_copy(sub, deck, snapshot_id, reason=reason)
        except DeckError as exc:
            relink = exc.kind == "not_linked"
            self.db.finish_proposal(
                row["id"],
                state="pending",
                result={"error": "backup_failed", "detail": str(exc), **({"relink": True} if relink else {})},
            )
            self._audit(
                "backup_failed",
                sub=sub,
                detail={"proposal_id": row["id"], "deck_id": deck.id, "error": exc.kind},
            )
            then = (
                "Relink your Archidekt account, then apply it again"
                if relink
                else "It can be applied again once Archidekt answers"
            )
            why = str(exc).rstrip(".")
            raise DeckError(
                "backup_failed",
                f"The backup copy of “{deck.name}” could not be made on Archidekt ({why}). Nothing was "
                f"changed and the proposal is still pending. {then}.",
                **({"relink": True} if relink else {}),
            ) from exc
        self._trim_backups(sub, deck.id)
        return made

    async def _reuse_backup(self, sub: str, deck: Deck, snapshot_id: str) -> dict[str, Any] | None:
        copies = self.db.deck_backup_copies(sub, deck.id)
        if not copies:
            return None
        newest = copies[0]
        backup_id = str(newest["backup_deck_id"])
        made = self.db.backup_made(backup_id)
        if not made or made.get("kept") or not is_digits(backup_id) or backup_id == str(deck.id):
            return None
        if self.db.backup_copy_queued(sub, backup_id):
            return None
        made_at = int(made.get("made_at") or 0)
        recent = 0 <= time.time() - made_at < BACKUP_SHARE_SECONDS
        if not recent:
            origin = self.db.get_snapshot(str(newest["snapshot_id"]), sub)
            if origin is None or _content_key(parse_deck(origin["deck"])) != _content_key(deck):
                return None
        try:
            copy = await self._call(sub, self.client.get_deck, backup_id)
        except DeckError:
            return None
        link = self.db.get_link(sub) or {}
        user_id = str(link.get("archidekt_user_id") or "")
        if not user_id or str(copy.owner_id or "") != user_id or not _backup_as_made(copy, {"expect": made}):
            return None
        url = str(newest.get("backup_url") or "")
        self.db.set_snapshot_backup(snapshot_id, backup_deck_id=backup_id, backup_url=url)
        return {
            "backup_deck_id": backup_id,
            "backup_url": url,
            "backup_reused": True,
            "backup_made_at": made_at,
            "backup_reason": "recent" if recent else "unchanged",
            **({"backup_missing": BACKUP_WITHOUT_CUSTOMS} if made.get("without_customs") else {}),
            "backup_shared": backup_shared_note(made_at, recent=recent),
        }

    def _trim_backups(self, sub: str, deck_id: str) -> list[str]:
        keep = int(self.live.get("archidekt_backup_copies"))
        queued: list[str] = []
        counted = 0
        copies = [
            (c, self.db.backup_made(str(c["backup_deck_id"])) or {})
            for c in self.db.deck_backup_copies(sub, deck_id)
        ]
        for c, made in copies:
            backup_id, sid = str(c["backup_deck_id"]), str(c["snapshot_id"] or "")
            if not made or made.get("kept"):
                continue
            counted += 1
            if counted <= keep or not is_digits(backup_id) or backup_id == str(deck_id) or not sid:
                continue
            if self.db.backup_delete_queued(sid):
                continue
            self.db.queue_backup_delete(
                sid,
                sub=sub,
                backup_deck_id=backup_id,
                deck_id=str(deck_id),
                proposal_id=None,
                due=int(time.time()) + BACKUP_DELETE_MARGIN,
                expect={**made, "trim": True},
            )
            queued.append(backup_id)
        if queued:
            self._audit("backup_trim_queued", sub=sub, detail={"deck_id": str(deck_id), "copies": queued})
        return queued

    def _over_backup_limit(self, sub: str, deck_id: str, backup_id: str) -> bool:
        keep = int(self.live.get("archidekt_backup_copies"))
        counted = 0
        for c in self.db.deck_backup_copies(sub, deck_id):
            made = self.db.backup_made(str(c["backup_deck_id"])) or {}
            if not made or made.get("kept"):
                continue
            counted += 1
            if str(c["backup_deck_id"]) == str(backup_id):
                return counted > keep
        return False

    def is_backup_copy(self, sub: str, deck: Deck) -> bool:
        did = str(deck.id)
        if did in self.db.backup_copies(sub) or self.db.backup_made(did) is not None:
            return True
        return deck.parent_folder is not None and deck.parent_folder in self.db.backup_folder_ids(sub)

    async def _backup_copy(
        self, sub: str, deck: Deck, snapshot_id: str, *, reason: str, folder: dict[str, str] | None = None
    ) -> dict[str, Any]:
        name = backup_name(deck.name, time.time())[:200]
        description = (
            f"Automatic backup made by the MTG Assistant Gateway {reason}. Gateway snapshot "
            f"{snapshot_id}. To undo the change, ask the assistant to restore snapshot {snapshot_id}, or "
            f"copy this deck back by hand. Original deck: https://archidekt.com/decks/{deck.id}"
        )
        folder_name = self.backup_folder
        with backup_writes():
            if folder is None:
                folder = await self._call(
                    sub,
                    lambda token, *_: self.client.ensure_folder(token, name=folder_name),
                )
            self.db.record_backup_folder(sub, folder["id"])
            started = time.monotonic()
            copy = await self._call(
                sub,
                lambda token, *_: self.client.backup_deck(
                    token, deck, name=name, folder_id=str(folder["id"]), description=description
                ),
            )
            plain = dataclasses.replace(deck, custom_cards=[])
            if any(c.custom_cmc is not None or c.flipped_default for c in deck.cards):
                try:
                    made_copy = await settled(
                        lambda: self.get_deck(sub, str(copy["id"])),
                        lambda now: copy_marks(plain, now)[2],
                        new=True,
                    )
                except DeckError as exc:
                    logger.info("backup %s: card marks not set (%s)", copy["id"], exc.kind)
                else:
                    await self._mark_copy(sub, str(copy["id"]), copy_marks(plain, made_copy)[0])
            without_customs = not await self._backup_customs(sub, str(copy["id"]), deck)
            written_within = math.ceil(time.monotonic() - started)
        backup = {"backup_deck_id": str(copy["id"]), "backup_url": str(copy.get("url") or "")}
        made = {
            "name": name,
            "description": description,
            "folder_id": str(folder["id"]),
            "written_within": written_within,
            **({"without_customs": True} if without_customs else {}),
        }
        self.db.set_snapshot_backup(
            snapshot_id,
            **backup,
            made={
                **made,
                "made_at": int(time.time()),
                "deck_id": str(deck.id),
                "snapshot_id": snapshot_id,
                "sub": sub,
            },
        )
        self._backups_made[str(copy["id"])] = made
        while len(self._backups_made) > BACKUPS_REMEMBERED:
            self._backups_made.pop(next(iter(self._backups_made)))
        if without_customs:
            return {**backup, "backup_missing": BACKUP_WITHOUT_CUSTOMS}
        return backup

    async def _backup_customs(self, sub: str, copy_id: str, deck: Deck) -> bool:
        took = await self._add_customs(sub, copy_id, deck.custom_cards)
        if took is not None:
            return took
        try:
            own, unknown, _names = await self._split_customs(sub, deck)
        except DeckError as exc:
            logger.info("backup %s: custom cards not looked up (%s)", copy_id, exc.kind)
            return False
        if unknown or len(own) < len(deck.custom_cards):
            await self._add_own_customs(sub, copy_id, own, unknown)
        return False

    async def _add_own_customs(self, sub: str, copy_id: str, own: list[Any], unknown: list[Any]) -> None:
        await self._add_customs(sub, copy_id, own)
        for row in unknown:
            await self._add_customs(sub, copy_id, [row])

    async def _add_customs(self, sub: str, copy_id: str, rows: list[Any]) -> bool | None:
        entries = [custom_row_add(c) for c in rows if c.custom_card_id is not None]
        for start in range(0, len(entries), CARD_WRITE_BATCH):
            part = entries[start : start + CARD_WRITE_BATCH]
            try:
                answer = await self._call(sub, self.client.modify_cards, copy_id, part)
            except DeckError as exc:
                logger.info("copy %s: custom cards not added (%s)", copy_id, exc.kind)
                status = exc.http_status or 0
                refused = exc.kind in ("not_found", "forbidden", "invalid") or 400 <= status < 500
                return None if refused and start == 0 else False
            added = answer.get("add") if isinstance(answer, dict) else None
            landed = {a.get("patchId") for a in added or [] if isinstance(a, dict)}
            if any(e["patchId"] not in landed for e in part):
                logger.info("copy %s: Archidekt's answer does not name every custom card", copy_id)
                return False
        return len(entries) == len(rows)

    async def _split_customs(self, sub: str, deck: Deck) -> tuple[list[Any], list[Any], list[str]]:
        ids = [c.custom_card_id for c in deck.custom_cards if c.custom_card_id is not None]
        mine, whole = await self.own_custom_cards(sub, ids) if ids else ({}, True)
        own = [c for c in deck.custom_cards if c.custom_card_id is None or c.custom_card_id in mine]
        rest = [c for c in deck.custom_cards if c not in own]
        if not whole:
            return own, rest, []
        return own, [], list(dict.fromkeys(c.name for c in rest))

    COLLECTION_TARGET = "collection"
    COLLECTION_NAME = "Your binder"

    @_dedupe
    async def propose_collection(
        self,
        sub: str,
        adds: list[dict[str, Any]],
        removes: list[dict[str, Any]],
        *,
        extra: dict[str, Any] | None = None,
        missing: list[str] | None = None,
        unchecked: list[str] | None = None,
        tags: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self._token(sub)
        self._room_for_proposal(sub)
        tags = tags or []
        if not adds and not removes and not tags:
            raise DeckError("invalid", "Nothing to change: give cards to add, remove or tag.")
        rows = [
            _row(
                "add",
                name=str(it.get("name") or (it.get("card") or {}).get("name") or "card"),
                qty=int(it.get("quantity") or 1),
                printing=_printing_label(it),
            )
            for it in adds
        ] + [
            _row("remove", name=str(r["name"]), qty=int(r["quantity"]), printing=r.get("printing"))
            for r in removes
        ]
        for t in tags:
            label = str(t["name"]) + (f" {t['printing']}" if t.get("printing") else "")
            after = ", ".join(f"“{n}”" for n in t["tags"]) or "none"
            before = ", ".join(f"“{n}”" for n in t.get("before") or []) or "none"
            new = [n for n in t.get("new") or []]
            rows.append(
                _row(
                    "binder_tags",
                    name=str(t["name"]),
                    printing=t.get("printing"),
                    text=f"{label}: binder tags {before} -> {after}"
                    + (
                        f" (new tag{'s' if len(new) != 1 else ''} {', '.join(f'“{n}”' for n in new)})"
                        if new
                        else ""
                    ),
                )
            )
        if missing or unchecked:
            rows = mark_name_checks(rows, missing or [], unchecked or [])
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "collection",
                "deck_id": self.COLLECTION_TARGET,
                "deck_name": self.COLLECTION_NAME,
                "baseline_fingerprint": "",
                "changes": {
                    **{k: v for k, v in (extra or {}).items() if v},
                    "add": adds,
                    "remove": [
                        {"id": r["id"], "quantity": r["quantity"], "name": str(r.get("name") or "")}
                        for r in removes
                    ],
                    **(
                        {"tag": [{"id": t["id"], "name": t["name"], "tags": list(t["tags"])} for t in tags]}
                        if tags
                        else {}
                    ),
                },
            },
            rows,
        )
        self._audit("proposal_created", sub=sub, detail={"proposal_id": pid, "kind": "collection"})
        return self.describe(sub, pid)

    async def _apply_collection(
        self, sub: str, row: dict[str, Any], progress: dict[str, Any]
    ) -> dict[str, Any]:
        if self.collection_apply is None:
            raise DeckError("unavailable", "The binder pages are not loaded on this gateway.")
        changes = row.get("changes") or {}
        applied = await self.collection_apply(sub, changes, progress)
        result = {**applied, "verified": applied.get("verified") is True, "snapshot_id": None}
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    @_dedupe
    async def propose_lists(
        self,
        sub: str,
        kind: str,
        changes: Any,
        *,
        picture: dict[str, str] | None = None,
        seen: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from . import account_lists

        return await account_lists.propose(self, sub, kind, changes, picture=picture, seen=seen)

    @_dedupe
    async def propose_action(self, sub: str, action: str, **params: Any) -> dict[str, Any]:
        from . import actions

        return await actions.propose(self, sub, action, params)

    @_dedupe
    async def propose_clone(
        self, sub: str, deck_id: str, name: str | None = None, *, folder_id: int | None = None
    ) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_id)
        self._token(sub)
        self._room_for_proposal(sub)
        deck = await self.get_any_deck(sub, deck_id)
        new_name = clean_text(name or "") or f"Copy of - {deck.name}"
        if len(new_name) > 200:
            raise DeckError(
                "invalid", f"A deck name is at most 200 characters; this one has {len(new_name):,}."
            )
        changes: dict[str, Any] = {"name": new_name}
        folder_name = None
        if folder_id is not None:
            if isinstance(folder_id, bool) or not is_digits(str(folder_id)):
                raise DeckError("invalid", "That folder is not in your Archidekt account.")
            _info, folder = await self._folder_in(sub, int(folder_id))
            changes["folder_id"] = int(folder["id"])
            folder_name = str(folder.get("name") or "")
        pid = secrets.token_urlsafe(12)
        cards = sum(c.quantity for c in deck.cards)
        try:
            _own, _unknown, left_out = await self._split_customs(sub, deck)
        except DeckError as exc:
            logger.info("clone of %s: custom cards not looked up (%s)", deck.id, exc.kind)
            left_out = []
        clone = _row("clone", name=new_name, source=deck.name, cards=cards, folder=folder_name)
        if left_out:
            clone["left_out"] = left_out
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "clone",
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": changes,
            },
            [clone],
        )
        self._audit(
            "proposal_created", sub=sub, detail={"proposal_id": pid, "deck_id": deck.id, "kind": "clone"}
        )
        return self.describe(sub, pid)

    async def _apply_clone(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        deck = await self.get_any_deck(sub, row["deck_id"])
        if not deck.fingerprint_is(row["baseline_fingerprint"]):
            raise needs_look_error(None)
        name = clean_text(str((row.get("changes") or {}).get("name") or "")) or f"Copy of - {deck.name}"
        folder_id = (row.get("changes") or {}).get("folder_id")
        folder = str(int(folder_id)) if folder_id is not None else None
        own, unknown, left_out = await self._split_customs(sub, deck)
        deck = dataclasses.replace(deck, custom_cards=own + unknown)
        plain = dataclasses.replace(deck, custom_cards=[])
        copy = await self._call(
            sub, lambda token, *_: self.client.copy_deck(token, deck, name=name, folder_id=folder)
        )
        progress["deck_id"] = str(copy["id"])
        lost: dict[str, Any] = {}
        if deck.description:
            lost["description"] = QuillDoc(deck.description)
        if deck.edh_bracket is not None:
            lost["edhBracket"] = deck.edh_bracket
        for fields in copy_details(lost):
            try:
                await self._call(sub, self.client.update_deck, str(copy["id"]), fields)
                break
            except DeckError as exc:
                logger.info("copy %s: %s not set (%s)", copy["id"], ", ".join(fields), exc.kind)

        def counts(of: Deck) -> dict[str, int]:
            out: Counter[str] = Counter()
            for c in (*of.cards, *of.custom_cards):
                out[c.name] += c.quantity
            return dict(out)

        def cards_off(now: Deck, want: Deck = deck) -> list[str]:
            return _mismatches(counts(now), counts(want))

        def details_off(now: Deck) -> list[str]:
            same = {
                "description": formatting.same_description(now.description, deck.description),
                "bracket": now.edh_bracket == deck.edh_bracket,
            }
            return [k for k, ok in same.items() if not ok]

        async def read(wrong: Callable[[Deck], Any]) -> Deck:
            return await settled(lambda: self.get_deck(sub, str(copy["id"])), wrong, new=True)

        def marks_off(now: Deck) -> list[str]:
            _entries, wrong, gone = copy_marks(deck, now)
            return gone + wrong + custom_categories_off(deck, now)

        verified = await read(
            lambda now: cards_off(now, plain) or details_off(now) or copy_marks(plain, now)[2]
        )
        entries = [] if cards_off(verified, plain) else copy_marks(plain, verified)[0]
        if entries:
            await self._mark_copy(sub, str(copy["id"]), entries)
        if deck.custom_cards:
            await self._add_own_customs(sub, str(copy["id"]), own, unknown)
        if entries or deck.custom_cards:
            verified = await read(lambda now: cards_off(now) or details_off(now) or marks_off(now))
        mismatches = cards_off(verified) or marks_off(verified)
        fields = details_off(verified)
        result = {
            "deck_id": str(copy["id"]),
            "deck_url": str(copy.get("url") or f"https://archidekt.com/decks/{copy['id']}"),
            "name": verified.name or name,
            "verified": not mismatches and not fields,
            "mismatched_cards": mismatches,
            "mismatched_fields": fields,
            **({"left_out_custom_cards": left_out} if left_out else {}),
        }
        if not result["verified"]:
            progress.update(result)
            wrong = [
                f"it does not match the source for: {', '.join(mismatches)}" if mismatches else "",
                f"it does not have the source deck's {' and '.join(fields)}" if fields else "",
            ]
            raise DeckError(
                "verify_mismatch",
                f"Archidekt made the copy ({result['deck_url']}) but "
                + ", and ".join(w for w in wrong if w)
                + ".",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    async def _mark_copy(self, sub: str, copy_id: str, entries: list[dict[str, Any]]) -> None:
        try:
            await self._send_batched(sub, copy_id, entries, {})
        except DeckError as exc:
            logger.info("copy %s: card marks not set (%s)", copy_id, exc.kind)

    async def _apply_restore(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        snap = self.db.get_snapshot(str(row["changes"]["snapshot_id"]), sub)
        if snap is None:
            raise DeckError("not_found", "The snapshot this proposal restores no longer exists.")
        wanted = parse_deck(snap["deck"])
        deck = await self._current_deck_for(sub, row)
        payload, _lines = restore_steps(wanted, deck)
        bodies, _cat_rows = category_restore_plan(wanted, deck)
        stuck: list[str] = []
        snapshot_id = self._take_snapshot(sub, row, deck)
        progress["snapshot_id"] = snapshot_id
        backup = await self._backup_shared(sub, row, deck, snapshot_id)
        progress.update(backup)
        await self._rows_unchanged(sub, deck)
        if bodies:
            await self._categories_unchanged(sub, deck)
            await self._send_categories(
                sub, deck.id, [b for b in bodies if not b.get("after_cards")], progress
            )

            def unfit(now: Deck) -> bool:
                try:
                    restore_steps(wanted, now)
                except DeckError:
                    return True
                return False

            after = await settled(lambda: self.get_own_deck(sub, deck.id), unfit)
            try:
                payload, _lines = restore_steps(wanted, after)
            except DeckError as exc:
                payload, stuck = [], [_sentence(exc).rstrip(".")]
        if payload:
            with _naming_saved_categories(progress):
                await self._send(sub, deck.id, payload, progress)
        reviewed = {
            r.get("id")
            for r in row.get("rows") or []
            if r.get("kind") == "deck_category" and r.get("delete") and r.get("id") is not None
        }
        late = [b for b in bodies if b.get("after_cards") and b["id"] in reviewed]
        kept = await self._delete_empty_categories(sub, deck.id, late, progress) if late else []
        details, _lines = details_rows(deck, snapshot_details(wanted))
        if details:
            with _naming_saved_categories(progress):
                await _writing(
                    progress, self._call(sub, self.client.update_deck, deck.id, details_payload(details))
                )

        def not_restored(now: Deck) -> list[str]:
            try:
                left = [row_line(x) for x in restore_rows(wanted, now)[1] if x.get("kind") != "card_note"]
            except DeckError as exc:
                left = [_sentence(exc).rstrip(".")]
            try:
                left_rows = category_restore_plan(wanted, now)[1]
            except DeckError:
                left_rows = []
            unreviewed = {row_line(r) for r in left_rows if r.get("delete") and r.get("id") not in reviewed}
            still, _lines = details_rows(now, snapshot_details(wanted)) if details else ({}, [])
            return [
                *(m for m in left if m not in stuck and m not in unreviewed),
                *(f"{k} (deck detail)" for k in sorted(still)),
            ]

        verified = await settled(lambda: self.get_deck(sub, deck.id), not_restored)
        self.recheck_waiting(
            sub, verified, renamed=_renames([b for b in bodies if "op" not in b], category_states(deck))
        )
        mismatches = [
            *stuck,
            *(f"“{b['name']}” (category still has cards, so it was kept)" for b in kept),
            *not_restored(verified),
        ]
        try:
            notes = [row_line(x) for x in restore_rows(wanted, verified)[1] if x.get("kind") == "card_note"]
        except DeckError:
            notes = []
        result = {
            "snapshot_id": snapshot_id,
            **backup,
            "restored_snapshot_id": snap["id"],
            "sent_entries": len(payload),
            "restored_details": sorted(details),
            **({"categories_saved": progress.get("categories_saved", [])} if bodies else {}),
            **({"not_back": notes} if notes else {}),
            "verified": not mismatches,
            "mismatched_cards": mismatches,
        }
        if mismatches:
            progress.update(result)
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but the deck does not match the snapshot for: "
                + "; ".join(mismatches)
                + f". A snapshot ({snapshot_id}) of the deck before the restore was kept.",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    async def _printings_at_once(
        self, sub: str, cards: list[dict[str, Any]]
    ) -> dict[tuple[str, str, str], dict[str, Any]]:
        if self.card_collection is None or not cards:
            return {}
        idents: dict[tuple[str, str, str], dict[str, str]] = {}
        for c in cards:
            code = str(c.get("set_code") or "").strip().lower()
            number = str(c.get("collector_number") or "").strip()
            if code and number:
                idents.setdefault(row_key(c), {"set": code, "collector_number": number})
            elif code:
                idents.setdefault(row_key(c), {"name": str(c["name"]), "set": code})
            else:
                idents.setdefault(row_key(c), {"name": str(c["name"])})
        try:
            got, _missing = await self.card_collection(list(idents.values()))
        except Exception:
            logger.warning(
                "bulk printing lookup for a new deck failed; looking up one at a time", exc_info=True
            )
            return {}
        today = datetime.datetime.now(datetime.UTC).date().isoformat()
        names = {row_key(c): str(c["name"]) for c in cards}
        uid_of: dict[tuple[str, str, str], str] = {}
        for key, ident in idents.items():
            want = front_face(names[key]).casefold()
            for card in got:
                if not isinstance(card, dict) or not card.get("id"):
                    continue
                same_name = front_face(str(card.get("name") or "")).casefold() == want
                if "collector_number" in ident:
                    hit = (
                        str(card.get("set") or "").lower() == ident["set"]
                        and str(card.get("collector_number") or "").casefold()
                        == ident["collector_number"].casefold()
                        and same_name
                    )
                elif "set" in ident:
                    hit = same_name and str(card.get("set") or "").lower() == ident["set"]
                else:
                    hit = same_name and str(card.get("released_at") or "")[:10] <= today
                if hit:
                    uid_of[key] = str(card["id"]).lower()
                    break
        if not uid_of:
            return {}
        wanted = {uid: names[key] for key, uid in uid_of.items()}
        try:
            by_uid = await self._call(sub, lambda token, *_: self.client.printings_by_uids(token, wanted))
        except DeckError:
            logger.warning("bulk Archidekt printing lookup failed; looking up one at a time", exc_info=True)
            return {}
        out: dict[tuple[str, str, str], dict[str, Any]] = {}
        for key, uid in uid_of.items():
            if uid in by_uid:
                out[key] = {**by_uid[uid], "exact_printing": bool(idents[key].get("set"))}
        return out

    async def _apply_create(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        spec = row["changes"]
        _token, link = self._token(sub)
        if spec.get("archidekt_username") and not _same_account(link, spec):
            raise DeckError(
                "other_account",
                f"This new deck was proposed for Archidekt account {spec['archidekt_username']}, but "
                f"{link['archidekt_username']} is linked now. Nothing was created; ask for a new "
                "proposal if the deck should go to this account.",
            )
        cards = spec["cards"]
        may_leave_out = row.get("created_by_client") not in (None, BROWSER_CLIENT, ADMIN_CLIENT)
        gone: list[str] = []
        resolve: dict[tuple[str, str, str], int] = {}
        modifiers: dict[tuple[str, str, str, str], str] = {}
        printing_notes: list[str] = []
        found: dict[tuple[str, str, str], dict[str, Any]] = {}
        times = _StepTimes()
        progress["resolved_cards"], progress["of_cards"] = 0, len(cards)
        async with times.step("card_lookups"):
            ready = await self._printings_at_once(sub, cards)
        for c in cards:
            card = found.get(row_key(c))
            repeat = card is not None
            if card is None and row_key(c) in ready:
                card = found[row_key(c)] = ready[row_key(c)]
            leave_out = may_leave_out and not c.get("set_code")
            if leave_out and c["name"] in gone:
                progress["resolved_cards"] += 1
                continue
            if card is None:
                try:
                    if leave_out and self._printing_cached(Change(action="add", card_name=c["name"])) == (
                        NOT_ON_ARCHIDEKT
                    ):
                        raise DeckError("not_found", ".")
                    async with times.step("card_lookups"):
                        card = await self._call(
                            sub,
                            lambda token, *_, c=c: self.client.resolve_card(
                                token,
                                c["name"],
                                set_code=c.get("set_code") or None,
                                collector_number=c.get("collector_number") or None,
                            ),
                        )
                except DeckError as exc:
                    if not (leave_out and exc.kind == "not_found"):
                        raise
                    gone.append(c["name"])
                    progress["resolved_cards"] += 1
                    continue
                found[row_key(c)] = card
            resolve[row_key(c)] = card["id"]
            progress["resolved_cards"] += 1
            finish = str(c.get("finish") or ("Foil" if c.get("foil") else ""))
            told = row_and_finish(c) in modifiers
            made = finish_modifier(card["options"], foil=finish == "Foil", etched=finish == "Etched")
            modifiers[row_and_finish(c)] = made
            if finish in ("Foil", "Etched") and made != finish and not told:
                printing_notes.append(
                    f"{c['name']}: this printing does not come in {finish}, added in {made}"
                )
            if c.get("set_code") and not card["exact_printing"] and not repeat:
                wanted = f"{c['set_code'].upper()} {c.get('collector_number') or ''}".strip()
                got = (
                    f"{card['set_code'].upper()} {card['collector_number']}".strip() or "its default printing"
                )
                printing_notes.append(f"{c['name']}: {wanted} not found on Archidekt, added {got} instead")
        left_out = [{"name": n, "why": "Archidekt doesn't have this card"} for n in gone]
        if gone:
            cards = [c for c in cards if c.get("set_code") or c["name"] not in gone]
            if not cards:
                raise DeckError(
                    "not_found",
                    "Archidekt doesn't have " + ", ".join(f"“{n}”" for n in gone) + ", so nothing was sent.",
                )
        if spec.get("package"):
            made = await self._call(
                sub,
                lambda token, *_: self.client.create_package(
                    token,
                    {
                        "name": spec["name"],
                        "private": bool(spec.get("private", True)),
                        "cardPackage": spec["package"],
                        "parent_folder": spec.get("folder_id"),
                    },
                ),
            )
            created = Deck(str(made["id"]), spec["name"], "", "", [], [], {})
        else:
            created = await self._call(
                sub,
                lambda token, *_: self.client.create_deck(
                    token,
                    name=spec["name"],
                    format_id=FORMAT_IDS[spec["format"]],
                    private=bool(spec.get("private", True)),
                    theorycrafted=bool(spec.get("theorycrafted")),
                    game=GAME_IDS.get(str(spec.get("game") or "")),
                    folder_id=spec.get("folder_id"),
                ),
            )
        self.db.finish_proposal(row["id"], state="applying", deck_id=created.id)
        progress.update(deck_id=created.id, deck_url=f"https://archidekt.com/decks/{created.id}")
        entries = new_deck_entries(cards, resolve, modifiers)
        lock = self._deck_locks.setdefault(f"{sub}:{created.id}", asyncio.Lock())
        await lock.acquire()
        self._being_made[str(created.id)] = (sub, progress, entries)
        try:
            for f in spec.get("category_flags") or []:
                await self._call(
                    sub,
                    lambda token, *_, f=f: self.client.create_category(token, created.id, {**f, "id": None}),
                )
            async with times.step("write"):
                await self._send_batched(sub, created.id, entries, progress)
        finally:
            self._being_made.pop(str(created.id), None)
            lock.release()
        not_back = list(spec.get("not_back") or [])
        details = _details_asked(spec.get("details") or {})
        for key, value in details.items():
            try:
                await self._call(sub, self.client.update_deck, created.id, details_payload({key: value}))
            except DeckError as exc:
                logger.info("new deck %s: %s not set (%s)", created.id, key, exc.kind)

        def details_off(now: Deck) -> list[str]:
            same = {
                "description": lambda v: formatting.same_description(now.description, str(v)),
                "edh_bracket": lambda v: now.edh_bracket == v,
                "unlisted": lambda v: bool(now.unlisted) == v,
            }
            return [k for k, v in details.items() if not same[k](v)]

        want_folder = spec.get("folder_id")
        want: dict[str, int] = {}
        for c in cards:
            want[c["name"]] = want.get(c["name"], 0) + int(c["quantity"])

        def not_as_asked(now: Deck) -> list[str]:
            got: dict[str, int] = {}
            for vc in now.cards:
                got[vc.name] = got.get(vc.name, 0) + vc.quantity
            out = _mismatches(got, want) + _new_deck_printing_mismatches(now, cards, entries)
            out += _marks_not_kept(now, cards)
            states = {x["name"]: x for x in category_states(now)}
            for f in spec.get("category_flags") or []:
                got_cat = states.get(f["name"])
                if got_cat is None or any(
                    got_cat[k] != f[k] for k in ("isPremier", "includedInDeck", "includedInPrice")
                ):
                    out.append(f"category “{f['name']}” (its switches)")
            return out

        def elsewhere(now: Deck) -> bool:
            return want_folder is not None and now.parent_folder != want_folder

        def package_differs(now: Deck) -> list[str]:
            from . import packages

            return (
                packages.differences(packages.block_of(now), spec["package"]) if spec.get("package") else []
            )

        async with times.step("read_back"):
            verified = await settled(
                lambda: self.get_deck(sub, created.id),
                lambda now: not_as_asked(now) or package_differs(now) or details_off(now),
                new=True,
            )
        if elsewhere(verified):
            await self._call(
                sub,
                lambda token, *_: self.client.mass_update(
                    token, [{"type": "deck", "id": int(created.id), "patch": {"parentFolder": want_folder}}]
                ),
            )
            verified = await settled(
                lambda: self.get_deck(sub, created.id), lambda now: elsewhere(now) or not_as_asked(now)
            )
        mismatches = not_as_asked(verified) + (["the folder"] if elsewhere(verified) else [])
        not_back += [
            f"The {DETAIL_SAID[k]} could not be saved. Set it in the new deck's settings."
            for k in details_off(verified)
        ]
        saved_otherwise = package_differs(verified)
        package_read: dict[str, Any] = {}
        if saved_otherwise:
            from . import packages

            package_read = {
                "package_saved_as": saved_otherwise,
                "package_block": json.loads(json.dumps(packages.block_of(verified), default=str)),
            }
        result = {
            "deck_id": created.id,
            "deck_url": f"https://archidekt.com/decks/{created.id}",
            "printing_notes": printing_notes,
            "sent_entries": len(entries),
            "seconds": times.result(),
            "verified": not mismatches,
            "mismatched_cards": mismatches,
            **package_read,
            **({"left_out": left_out} if left_out else {}),
            **({"not_back": not_back} if not_back else {}),
        }
        if mismatches:
            progress.update(result)
            differently = f"Archidekt saved it differently: {'; '.join(saved_otherwise)}."
            raise DeckError(
                "verify_mismatch",
                f"Made, but {differently}"
                if not mismatches
                else f"The deck was created (deck ID {created.id}) but these cards do not match the "
                "proposal: " + ", ".join(mismatches) + (f". {differently}" if saved_otherwise else ""),
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    def reject(
        self, sub: str, proposal_id: str, *, via: str | None = None, reason: str | None = None
    ) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        actor = current_client.get()
        from_browser = actor == BROWSER_CLIENT and via in (None, "browser", REVIEW_PAGE)
        creator = row.get("created_by_client")
        if not from_browser and (not creator or creator != actor):
            raise DeckError(
                "other_client",
                "This proposal was made by a different connected app (or in the browser), so it "
                "cannot be rejected from here. The user can reject it on the review page.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
            )
        if from_browser:
            by = "review_page" if via == REVIEW_PAGE else "browser"
        else:
            by = {"app": "card", "mcp": "assistant"}.get(via or "", "api")
        closed = {"rejected_by": by, **({"client": actor} if actor and not from_browser else {})}
        why = clean_text(str(reason or ""))[:REJECT_REASON_MAX].strip()
        if why:
            closed["reject_reason"] = why
        if not self.db.reject_proposal(proposal_id, sub, closed):
            raise self._not_pending(sub, proposal_id, "rejected")
        self._audit(
            "proposal_rejected", sub=sub, detail={"proposal_id": proposal_id, "deck_id": row["deck_id"]}
        )
        board.settle(self, sub, proposal_id, "rejected")
        return self.describe(sub, proposal_id)

    @staticmethod
    def max_pending() -> int:
        return MAX_PENDING_PROPOSALS

    def board_lines(self, sub: str, deck_id: str | None = None) -> list[dict[str, Any]]:
        caller = current_client.get()
        out = []
        lines_ = self.db.pending_board(sub, None if deck_id is None else clean_target(deck_id))
        clients = [
            c for line in lines_ for c in (line.get("created_by_client"), line.get("amended_by_client"))
        ]
        with self.db.read_ahead(sub, [line["id"] for line in lines_], clients):
            self._board_rows(sub, lines_, caller, out)
        return out

    def _board_rows(
        self, sub: str, lines_: list[dict[str, Any]], caller: Any, out: list[dict[str, Any]]
    ) -> None:
        for line in lines_:
            row = self.db.get_proposal(line["id"], sub) or {}
            lines = str(line.get("diff_text") or "").splitlines()
            summary = board.member_arrows("; ".join(lines[:3])) + (
                f" (+{len(lines) - 3} more)" if len(lines) > 3 else ""
            )
            amender = line.get("amended_by_client")
            out.append(
                {
                    "proposal_id": line["id"],
                    "board_no": line.get("board_no"),
                    "kind": line.get("kind"),
                    "deck_id": line["deck_id"],
                    "deck_name": line.get("deck_name"),
                    "created_at": line["created_at"],
                    "expires_at": line["expires_at"],
                    "created_by": self._creator_label(line.get("created_by_client")),
                    "created_by_client": line.get("created_by_client"),
                    "own": bool(caller) and line.get("created_by_client") == caller,
                    "version": int(line.get("version") or 1),
                    "risk": self.proposal_risk(sub, row)[0] if row else None,
                    **(
                        {
                            "changed_by": self._creator_label(amender),
                            "changed_by_apps": self.changed_by_apps(sub, row or line),
                            "changed_at": line.get("amended_at"),
                            "what_changed": board.member_arrows(line.get("version_note")) or None,
                        }
                        if amender
                        else {}
                    ),
                    **(self._status_fields(sub, line) if line.get("status") else {"status": None}),
                    "summary": summary[:400],
                    "cards": row_cards(row.get("rows"))[:60],
                    **({"categories": cats} if (cats := row_categories(row.get("rows"))[:60]) else {}),
                    "links": board.links_text(self.db, sub, line["id"]),
                    "link_note": board.link_note(self.db, sub, line),
                    "review_url": f"{self.settings.public_url}/proposals/{line['id']}",
                    "review_page_only": not self.card_may_approve(row) if row else False,
                }
            )
        return out

    def _board_note(
        self, sub: str, out: dict[str, Any], deck_id: str, rows: Any, exclude: str
    ) -> dict[str, Any]:
        others = [
            r
            for r in (self.db.get_proposal(x["id"], sub) for x in self.db.pending_board(sub, deck_id))
            if r is not None and r["id"] != exclude
        ]
        numbers = {r["id"]: r.get("board_no") for r in others}
        found = board.overlaps(others, rows, numbers)
        extra: dict[str, Any] = {
            "waiting_on_deck": [
                {
                    "proposal_id": r["id"],
                    "board_no": r.get("board_no"),
                    "summary": str(r.get("diff_text") or "")[:200],
                }
                for r in others
            ]
        }
        if found:
            extra["overlaps"] = found
            if out.get("next_step"):
                extra["next_step"] = OVERLAP_STEP + " " + str(out["next_step"])
        if len(others) + 1 >= board.SOFT_PER_DECK:
            extra["hint"] = (
                f"This deck has {len(others) + 1} changes waiting. Combine or amend them "
                "(combine_proposals, amend_proposal) before adding more, so the user can review them."
            )
        return {**out, **extra}

    async def amend(self, sub: str, proposal_id: str, raw_changes: Any, *, version: int) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        if row["state"] != "pending" or row["expires_at"] < int(time.time()):
            raise self._not_pending(sub, proposal_id, "amended")
        kind = row.get("kind") or "edit"
        if kind == "create_deck":
            return await self.amend_new_deck(sub, row, raw_changes, version=version)
        if kind not in ("edit", "details"):
            raise DeckError(
                "invalid",
                "Only a deck edit, a deck details change or a new deck can be amended. Withdraw this "
                "one with withdraw_proposal and make a new proposal instead; nothing was changed.",
            )
        deck = await self.get_own_deck(sub, row["deck_id"])
        self.recheck_waiting(sub, deck)
        return await self._amend_on(sub, row, deck, raw_changes, version=version)

    async def _amend_on(
        self, sub: str, row: dict[str, Any], deck: Deck, raw_changes: Any, *, version: int
    ) -> dict[str, Any]:
        proposal_id = row["id"]
        kind = row.get("kind") or "edit"
        note: dict[str, Any] = {}
        if kind == "edit":
            kept = row.get("changes") if isinstance(row.get("changes"), list) else []
            parse_changes(raw_changes, kept=kept)
            raw_changes = await self._tag_colours(sub, raw_changes, deck)
            changes = parse_changes(raw_changes, kept=kept)
            refuse_row_and_whole(changes)
            _refuse_other_zone(deck, raw_changes)
            changes = await self._own_finishes(sub, deck, as_moves(deck, changes))
            _before, _after, rows = plan_rows(deck, changes)
            rows, names_note = await self._check_names(sub, deck, changes, rows)
            rows, legality, after = await self._judge_rules(deck, changes, rows)
            rows, finish_note = await self._mark_not_made(sub, deck, changes, rows)
            note = _with_warnings(self._rules_note(changes, rows, legality, deck), names_note)
            note = {
                **_with_warnings(note, finish_note),
                "deck_after": after,
            }
            stored: Any = [c.as_dict() for c in changes]
            from . import packages

            lines = (
                packages.amended_line(r, stored) for r in row.get("rows") or [] if r.get("kind") == "package"
            )
            rows = [*(r for r in lines if r is not None), *rows]
        else:
            raw = dict(raw_changes) if isinstance(raw_changes, dict) else raw_changes
            organise_raw = (
                {k: raw.pop(k) for k in ORGANISE_FIELDS if k in raw} if isinstance(raw, dict) else {}
            )
            wanted = parse_details(raw) if raw or not organise_raw else {}
            stored, rows = details_rows(deck, wanted)
            stored = stored_details(stored)
            organise, organise_rows = await self._organise_plan(sub, deck, organise_raw)
            if organise:
                stored = {**stored, "organise": organise}
                rows = [*rows, *organise_rows]
            if not stored:
                raise DeckError("invalid", "The deck already has these details; nothing would change.")
        try:
            new = self.db.amend_proposal(
                proposal_id,
                sub,
                expect_version=int(version),
                changes=stored,
                rows=rows,
                diff_text=diff_of(rows),
                by_client=current_client.get(),
                what_changed=board.what_changed(row.get("rows"), rows),
                baseline_fingerprint=deck.fingerprint(),
                deck_after=note.get("deck_after"),
            )
        except ProposalVersionsFull:
            raise DeckError(
                "versions_full",
                f"This proposal already keeps {MAX_PROPOSAL_VERSIONS} earlier versions, so it cannot "
                "be amended again. "
                + (
                    "Make a new proposal with propose_deck_changes and pass replaces with this one's ID"
                    if kind == "edit"
                    else "Withdraw it with withdraw_proposal and make a new one with propose_deck_details"
                )
                + "; nothing was changed.",
                proposal_id=proposal_id,
            ) from None
        if new is None:
            now = self.db.get_proposal(proposal_id, sub)
            if now is not None and now["state"] == "pending":
                raise self._changed(now)
            raise self._not_pending(sub, proposal_id, "amended")
        self.db.restart_expiry(proposal_id, sub, int(time.time()) + self.expiry_seconds())
        self._audit(
            "proposal_amended",
            sub=sub,
            detail={"proposal_id": proposal_id, "deck_id": row["deck_id"], "version": new},
        )
        out = self._board_note(sub, self.describe(sub, proposal_id), row["deck_id"], rows, proposal_id)
        return {**out, **note}

    async def amend_new_deck(
        self, sub: str, row: dict[str, Any], raw: Any, *, version: int
    ) -> dict[str, Any]:
        if not isinstance(raw, dict) or not raw:
            raise DeckError(
                "invalid",
                "For a new deck, pass new_deck with the fields to change: name, deck_format, the whole "
                "new card list (cards, decklist_text, csv_text or json_text), private, theorycrafted, "
                "game, package or folder. Nothing was changed.",
            )
        unknown = sorted(str(k) for k in raw if k not in NEW_DECK_FIELDS)
        if unknown:
            raise DeckError(
                "invalid",
                f"A new deck has no field {', '.join(unknown)}; use {', '.join(NEW_DECK_FIELDS)}. "
                "Nothing was changed.",
            )
        had = row.get("changes") if isinstance(row.get("changes"), dict) else {}
        given = {k: v for k, v in raw.items() if v is not None}
        new_list = any(k in given for k in ("cards", "decklist_text", "csv_text", "json_text"))
        plan = await self.plan_new_deck(
            sub,
            name=given.get("name", had.get("name") or row.get("deck_name") or ""),
            deck_format=given.get("deck_format", had.get("format") or "commander"),
            cards=given.get("cards"),
            decklist_text=given.get("decklist_text"),
            csv_text=given.get("csv_text"),
            json_text=given.get("json_text"),
            private=bool(given.get("private", had.get("private", True))),
            theorycrafted=bool(given.get("theorycrafted", had.get("theorycrafted", False))),
            game=str(given.get("game", had.get("game") or "any")),
            package=given.get("package"),
            folder_id=given.get("folder_id", had.get("folder_id")),
            entries=None if new_list else list(had.get("cards") or []),
            parsed_package=None if "package" in given else had.get("package"),
            details=had.get("details"),
            not_back=None if new_list else had.get("not_back"),
        )
        names_note: dict[str, Any] = {}
        if new_list:
            plan, names_note = await self._new_deck_names(sub, plan)
        return _with_warnings(await self._update_new_deck(sub, row, plan, version=version), names_note)

    def withdraw(self, sub: str, proposal_id: str, reason: str) -> dict[str, Any]:
        row = self.db.get_proposal(proposal_id, sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        caller = current_client.get()
        if not caller or row.get("created_by_client") != caller:
            raise DeckError(
                "other_client",
                "Only the app that made a proposal may withdraw it. Tell the user; they can reject it "
                "on the review page. Nothing was changed.",
                review_url=f"{self.settings.public_url}/proposals/{proposal_id}",
            )
        why = clean_text(str(reason or ""))[:200]
        if not why:
            raise DeckError("invalid", "reason is required: why the user's request makes it pointless.")
        if not self.db.close_proposal(proposal_id, sub, "withdrawn", why, by={"client": caller}):
            raise self._not_pending(sub, proposal_id, "withdrawn")
        self._audit(
            "proposal_withdrawn", sub=sub, detail={"proposal_id": proposal_id, "deck_id": row["deck_id"]}
        )
        board.settle(self, sub, proposal_id, "withdrawn")
        return self.describe(sub, proposal_id)

    def bring_back(self, sub: str, proposal_id: str) -> dict[str, Any]:
        if not self.db.reopen_proposal(proposal_id, sub, max_pending=MAX_PENDING_PROPOSALS):
            row = self.db.get_proposal(proposal_id, sub)
            if row is None:
                raise DeckError("not_found", "No such proposal for your account.")
            if row["state"] in ("withdrawn", "replaced") and row["expires_at"] >= int(time.time()):
                self._room_for_proposal(sub)
            raise self._not_pending(sub, proposal_id, "brought back")
        self._audit("proposal_reopened", sub=sub, detail={"proposal_id": proposal_id})
        board.settle(self, sub, proposal_id, "pending")
        return self.describe(sub, proposal_id)

    def mark_replaced(self, sub: str, new_id: str, old_ids: list[str]) -> tuple[list[str], list[str]]:
        no = self.db.proposal_board_numbers(sub, [new_id]).get(new_id)
        client = current_client.get()
        done, later = [], []
        for old in old_ids:
            if _made_by_another_app(self.db.get_proposal(old, sub) or {}, client):
                if self.db.link_proposals(new_id, sub, "replaces", old):
                    later.append(old)
                continue
            if self.db.link_proposals(new_id, sub, "replaces", old) and self.db.close_proposal(
                old,
                sub,
                "replaced",
                f"replaced by #{no}" if no else "replaced",
                by={"client": current_client.get()},
            ):
                done.append(old)
                board.settle(self, sub, old, "withdrawn")
        return done, later

    def check_replaceable(self, sub: str, deck_id: str, old_ids: Any) -> list[str]:
        if not isinstance(old_ids, list) or not old_ids or len(old_ids) > MAX_CHANGES:
            raise DeckError("invalid", "replaces must be a non-empty list of waiting proposal IDs.")
        out = []
        for pid in dict.fromkeys(str(x) for x in old_ids):
            row = self.db.get_proposal(pid, sub)
            if row is None or row["state"] != "pending" or row["expires_at"] < int(time.time()):
                raise DeckError("invalid", f"{pid} is not a waiting proposal of this user.")
            if str(row["deck_id"]) != str(deck_id):
                raise DeckError(
                    "invalid",
                    f"{pid} is for another deck; a proposal replaces proposals on its own deck only.",
                )
            out.append(pid)
        return out

    async def propose_linked(
        self,
        sub: str,
        deck_id: str,
        raw_changes: Any,
        *,
        replaces: Any = None,
        depends_on: Any = None,
        separate: bool = False,
        kept: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        out = await self._propose_linked(
            sub,
            deck_id,
            raw_changes,
            replaces=replaces,
            depends_on=depends_on,
            separate=separate,
            kept=kept,
        )
        return self.plan_hint(sub, _clean_deck_id(deck_id), out, PLAN_FIRST_TEXT)

    def plan_hint(self, sub: str, target: str, out: dict[str, Any], text: str) -> dict[str, Any]:
        client = current_client.get()
        if not out.get("ok", True) or client in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            return out
        key = (sub, client, target)
        now = _plan_clock()
        recent = [t for t in self._plan_calls.get(key, []) if now - t <= PLAN_WINDOW_SECONDS] + [now]
        self._plan_calls[key] = recent
        if len(self._plan_calls) > 1000:
            self._plan_calls = {
                k: v for k, v in self._plan_calls.items() if now - v[-1] <= PLAN_WINDOW_SECONDS
            }
        if len(recent) >= PLAN_FIRST_AFTER:
            out = {
                **out,
                "plan_first": text.format(n=len(recent), minutes=PLAN_WINDOW_SECONDS // 60),
            }
        return out

    async def _propose_linked(
        self,
        sub: str,
        deck_id: str,
        raw_changes: Any,
        *,
        replaces: Any = None,
        depends_on: Any = None,
        separate: bool = False,
        kept: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        deck = _clean_deck_id(deck_id)
        old = self.check_replaceable(sub, deck, replaces) if replaces else []
        if depends_on and (not isinstance(depends_on, list) or len(depends_on) > MAX_CHANGES):
            raise DeckError("invalid", "depends_on must be a list of proposal IDs.")
        for other in depends_on or []:
            if self.db.get_proposal(str(other), sub) is None:
                raise DeckError("invalid", f"{other} is not a proposal of this user.")
        read: Deck | None = None
        aside = ""
        if not (separate or replaces or depends_on):
            added, read, aside = await self._add_to_draft(sub, deck, raw_changes)
            if added is not None:
                return added
        out = await self.propose(sub, deck, raw_changes, read=read, kept=kept)
        if aside and not out.get("duplicate_of"):
            out = {**out, "note": " ".join(x for x in (aside, out.get("note")) if x)}
        if out.get("duplicate_of"):
            return out
        pid = out["proposal_id"]
        self.link_depends(sub, pid, depends_on)
        done, later = self.mark_replaced(sub, pid, old)
        if not depends_on and not done and not later:
            return out
        fresh = self.describe(sub, pid)
        if done:
            board_keys = ("waiting_on_deck", "overlaps", "hint")
            base = {k: v for k, v in {**out, **fresh}.items() if k not in board_keys}
            fresh = self._board_note(sub, base, deck, fresh.get("rows"), pid)
            out = {k: v for k, v in out.items() if k not in board_keys}
        return {
            **out,
            **fresh,
            **({"replaced": done} if done else {}),
            **({"replaces_when_applied": later} if later else {}),
        }

    def drafts_of(self, sub: str, deck_id: str, client: str | None) -> list[dict[str, Any]]:
        if client in (None, BROWSER_CLIENT, ADMIN_CLIENT):
            return []
        out = []
        for line in reversed(self.db.pending_board(sub, deck_id)):
            if line.get("kind") != "edit" or line.get("created_by_client") != client:
                continue
            if line.get("status") in ("held", "needs_look") or line["id"] in self._running:
                continue
            row = self.db.get_proposal(line["id"], sub)
            if row is None or self.rewritten_by_another_app(sub, row):
                continue
            if self.db.proposal_links(sub, [row["id"]]):
                continue
            if any(r.get("kind") == "package" for r in row.get("rows") or []):
                continue
            out.append(row)
        return out

    async def _add_to_draft(
        self, sub: str, deck_id: str, raw_changes: Any
    ) -> tuple[dict[str, Any] | None, Deck | None, str]:
        client = current_client.get()
        if not self.drafts_of(sub, deck_id, client):
            return None, None, ""
        parse_changes(raw_changes)
        deck = await self.get_own_deck(sub, deck_id)
        held = self.drafts_of(sub, deck_id, client)
        waiting = list(held[0]["changes"] or []) if held else []
        asked = parse_changes(await self._tag_colours(sub, raw_changes, deck, waiting=waiting))
        new = [c.as_dict() for c in as_moves(deck, asked)]
        self.recheck_waiting(sub, deck)
        drafts = self.drafts_of(sub, deck_id, client)
        if not drafts:
            return None, deck, ""
        draft = drafts[0]
        no = f"#{draft['board_no']}" if draft.get("board_no") else "your waiting change"
        joined = merge_changes(list(draft["changes"] or []), new)
        merged = joined.changes
        if merged is None:
            return (
                None,
                deck,
                (
                    f"Made as its own proposal: {no} already makes another kind of change to "
                    + ", ".join(f"“{n}”" for n in joined.clash)
                    + ", and a card takes one kind of change per proposal."
                ),
            )
        if merged == list(draft["changes"] or []):
            out = self.describe(sub, draft["id"])
            out["duplicate_of"] = draft["id"]
            out["note"] = f"Already in {no}: it holds these changes, so nothing was added."
            return out, None, ""
        if len(merged) > MAX_CHANGES:
            return (
                None,
                deck,
                (f"Made as its own proposal: {no} would pass {MAX_CHANGES} changes with these added."),
            )
        try:
            out = await self._amend_on(sub, draft, deck, merged, version=int(draft.get("version") or 1))
        except DeckError as exc:
            if exc.kind in ("versions_full", "changed", "not_pending"):
                return None, deck, f"Made as its own proposal: {no} couldn't take more changes."
            mine = {str(c.get("card_name") or "").casefold() for c in new}
            if exc.kind == "unknown_cards" and all(
                str(n).casefold() in mine for n in exc.extra.get("unknown_cards") or []
            ):
                raise
            logger.info("adding to a draft failed (%s); proposing apart", exc.kind)
            return None, deck, ""
        out["added_to"] = draft["id"]
        out["note"] = " ".join(
            x
            for x in (
                f"Added to {no}, this app's waiting change for this deck (version {out.get('version')}).",
                *_merged_note(joined),
                out.get("note"),
            )
            if x
        )
        return out, None, ""

    async def combine(self, sub: str, proposal_ids: Any) -> dict[str, Any]:
        if not isinstance(proposal_ids, list) or len(set(map(str, proposal_ids))) < 2:
            raise DeckError("invalid", "proposal_ids must name two or more waiting proposals.")
        self.db.hold_blocked(sub)
        client = current_client.get()
        rows = []
        for pid in dict.fromkeys(str(x) for x in proposal_ids):
            row = self.db.get_proposal(pid, sub)
            if row is None or row["state"] != "pending" or row["expires_at"] < int(time.time()):
                raise DeckError("invalid", f"{pid} is not a waiting proposal of this user.")
            if (row.get("kind") or "edit") != "edit":
                raise DeckError("invalid", f"{pid} is not a deck edit; only card edits can be combined.")
            no = f"#{row['board_no']}" if row.get("board_no") else pid
            if row.get("created_by_client") != client or self.rewritten_by_another_app(sub, row):
                raise DeckError(
                    "invalid",
                    f"{no} was made or changed by another app, so it can't be combined. Ask the user "
                    "to approve or reject it, or leave it separate.",
                )
            if row.get("status") == "held":
                raise DeckError(
                    "invalid",
                    f"{no} is held, so it can't be combined. Ask the user about it, or leave it separate.",
                )
            rows.append(row)
        if len({str(r["deck_id"]) for r in rows}) != 1:
            raise DeckError("invalid", "Only proposals for the same deck can be combined.")
        rows.sort(key=lambda r: (r["created_at"], r.get("board_no") or 0))
        changes = [c for r in rows for c in r["changes"]]
        parts = [r["id"] for r in rows]
        try:
            out = await self.propose_linked(sub, rows[0]["deck_id"], changes, replaces=parts, kept=changes)
        except DeckError as exc:
            does = next((w for said, w in COMBINE_CLASH.items() if said in str(exc)), None)
            if does is None:
                raise
            raise DeckError(
                exc.kind,
                f"{exc} More than one of these proposals {does}: amend or withdraw one of them, "
                "then combine.",
            ) from None
        if out.get("duplicate_of"):
            return out
        pid = out["proposal_id"]
        carried = False
        for link in self.db.proposal_links(sub, parts):
            if (
                link["proposal_id"] in parts
                and link["kind"] == "depends_on"
                and link["other_id"] not in parts
            ):
                carried = self.db.link_proposals(pid, sub, "depends_on", link["other_id"]) or carried
        held = next((r for r in rows if r.get("status") == "held" and r.get("status_reason")), None)
        if held is not None:
            carried = self.db.set_hold(pid, sub, str(held["status_reason"])) or carried
        return {**out, **self.describe(sub, pid)} if carried else out

    async def _mark_not_made(
        self,
        sub: str,
        deck: Deck,
        changes: list[Change],
        rows: list[dict[str, Any]],
        package: Deck | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        found = {
            **await self._not_made(changes, deck, package),
            **await self._not_offered(sub, deck, changes),
        }
        if not found:
            return rows, {}
        said: dict[tuple[str, str, str], list[str]] = {}
        for ch, line in found.items():
            row = _which_row(deck, ch.relation_id) or ""
            said.setdefault((ch.zone, front_face(ch.card_name).casefold(), row), []).append(line)
        by_row = {key[:2] for key in said if key[2]}
        out = []
        for r in rows:
            card = (str(r.get("zone") or "main"), front_face(str(r.get("name") or "")).casefold())
            key = (*card, str(r.get("row") or "") if card in by_row else "")
            hit = r.get("kind") in ("add", "change", "finish", "printing") and key in said
            out.append({**r, "not_made": " ".join(dict.fromkeys(said[key]))} if hit else r)
        lines = list(dict.fromkeys(found.values()))
        return out, {"finish_not_made": lines, "warnings": lines}

    async def _not_offered(self, sub: str, deck: Deck, changes: list[Change]) -> dict[Change, str]:
        listed = _listed_finishes(deck)
        out: dict[Change, str] = {}
        asked = 0
        for ch in changes:
            if ch.action != "add" or not ch.finish or ch.pinned or ch.beside is not None:
                continue
            face = front_face(ch.card_name).casefold()
            rows = [c for c in deck.cards_in(ch.zone) if front_face(c.name).casefold() == face]
            want = SCRYFALL_FINISH.get(ch.finish.casefold(), ch.finish.casefold())
            first = _rows_kept_first(deck, rows)[0] if rows else None
            known = _row_grown_by(deck, rows, ch) is not None
            own = listed.get(_printing_of(first)) if first is not None else None
            if known or want in (own or []):
                continue
            if asked >= CHECK_LOOKUPS:
                break
            asked += 1
            try:
                if first is not None and own is None and await self._comes_in(sub, first, ch.finish):
                    continue
                _made_in(ch.card_name, await self._resolved(sub, ch.card_name), ch.finish)
            except DeckError as exc:
                if exc.extra.get("finish_not_made"):
                    out[ch] = exc.extra["finish_not_made"][0]
        return out

    async def _comes_in(self, sub: str, card: Any, finish: str) -> bool:
        if not card.set_code or not card.collector_number:
            return False
        code, number = str(card.set_code).lower(), str(card.collector_number)
        found = await self._lookup_printing(
            sub, Change("add", card.name, set_code=code, collector_number=number)
        )
        return found != NOT_ON_ARCHIDEKT and finish in found["options"]

    async def _made_as(self, wanted: list[Change]) -> dict[tuple[str, str], list[str]]:
        if not wanted or self.card_collection is None:
            return {}
        keys = dict.fromkeys((str(c.set_code).lower(), str(c.collector_number)) for c in wanted)
        idents = [{"set": code, "collector_number": number} for code, number in keys]
        found: list[Any] = []
        try:
            for i in range(0, len(idents), 75):
                found += (await self.card_collection(idents[i : i + 75]))[0]
        except Exception:
            logger.warning("printing lookup for a plan's finishes failed", exc_info=True)
        return {
            (str(card.get("set") or "").lower(), str(card.get("collector_number") or "")): list(
                card.get("finishes") or []
            )
            for card in found
            if isinstance(card, dict)
        }

    async def _own_finishes(self, sub: str, deck: Deck, changes: list[Change]) -> list[Change]:
        open_adds = [c for c in changes if c.action == "add" and c.pinned and not c.finish]
        made = await self._made_as(open_adds)
        listed = _listed_finishes(deck)
        asked, deadline = 0, time.monotonic() + CHECK_SECONDS
        unread: list[str] = []
        for ch in open_adds:
            key = (str(ch.set_code).lower(), str(ch.collector_number))
            rows = [c for c in deck.cards if _is_printing(c, ch)]
            if made.get(key) or not rows or any((c.modifier or "Normal") == "Normal" for c in rows):
                continue
            if key in listed:
                made[key] = listed[key]
                continue
            card = self._printing_cached(ch)
            if card is None and asked < CHECK_LOOKUPS:
                asked += 1
                try:
                    async with asyncio.timeout(max(0.1, deadline - time.monotonic())):
                        card = await self._lookup_printing(sub, ch)
                except (DeckError, TimeoutError):
                    asked = CHECK_LOOKUPS
            if card is not None and card != NOT_ON_ARCHIDEKT:
                modifier = _made_in(ch.card_name, card, None).casefold()
                made[key] = ["nonfoil" if modifier == "normal" else modifier]
            elif not (ch.back or _marked(ch) or ch.beside is not None) and any(
                deck.in_deck(c) == (ch.zone == "main") for c in rows
            ):
                said = f"“{ch.card_name}” ({str(ch.set_code).upper()} {ch.collector_number})"
                unread += [said] if said not in unread else []
        if unread:
            raise DeckError("unavailable", FINISHES_UNREAD.format(cards=_few(unread)))

        def named(c: Change) -> Change:
            if c.action != "add" or not c.pinned or c.finish:
                return c
            finishes = made.get((str(c.set_code).lower(), str(c.collector_number))) or ["nonfoil"]
            if "nonfoil" in finishes or finishes[0].casefold() not in FINISHES:
                return c
            return dataclasses.replace(c, finish=FINISHES[finishes[0].casefold()])

        return [named(c) for c in changes]

    async def _not_made(
        self, changes: list[Change], deck: Deck | None = None, package: Deck | None = None
    ) -> dict[Change, str]:
        wanted = [(ch, *w) for ch in changes for w in _finishes_wanted(ch, deck)]
        listed = {**_listed_finishes(deck), **_listed_finishes(package)}
        unknown = [
            Change("add", ch.card_name, set_code=key[0], collector_number=key[1])
            for ch, key, _finish in wanted
            if key not in listed
        ]
        made = {**await self._made_as(unknown), **listed}
        out: dict[Change, list[str]] = {}
        for ch, key, finish in wanted:
            finishes = made.get(key)
            want = SCRYFALL_FINISH.get(finish.casefold(), finish.casefold())
            if finishes and want not in finishes:
                said = (
                    f"{key[0].upper()} {key[1]} ({ch.card_name}) is not made in {finish}; it comes in "
                    f"{', '.join(FINISH_NAMES.get(f.casefold(), f) for f in finishes)}."
                )
                if said not in out.setdefault(ch, []):
                    out[ch].append(said)
        return {ch: " ".join(said) for ch, said in out.items()}

    async def check_plan(self, sub: str, deck_id: str, raw_changes: Any) -> dict[str, Any]:
        deck = _clean_deck_id(deck_id)
        problems: list[dict[str, Any]] = []
        changes: list[Change] = []
        try:
            self._token(sub)
        except DeckError as exc:
            problems.append({"error": exc.kind, "message": str(exc)})
        names_of: list[Change] = []
        try:
            changes = parse_changes(raw_changes)
            names_of = list(changes)
            refuse_row_and_whole(changes)
        except DeckError as exc:
            problems.append({"error": exc.kind, "message": str(exc)})
            for i, item in enumerate(raw_changes if isinstance(raw_changes, list) else [], 1):
                try:
                    names_of += parse_changes([item])
                except DeckError as one:
                    message = re.sub(r"^Change 1\b", f"Change {i}", str(one))
                    if message != str(exc):
                        problems.append({"error": one.kind, "message": message})
        unknown: list[str] = []
        adds = list(dict.fromkeys(c.card_name for c in names_of if c.action == "add"))
        found: dict[str, bool | None] = {}
        if adds and self.known_cards is not None:
            try:
                found = await self.known_cards(adds)
                unknown = [n for n in adds if found.get(n) is False]
            except Exception:
                logger.exception("card-name check failed")
        unjudged: dict[str, Change] = {}
        for c in names_of:
            if c.action == "add" and found.get(c.card_name) is None:
                unjudged.setdefault(c.card_name, c)
        missing: list[str] = []
        unchecked: list[str] = []
        if unjudged and not problems:
            missing, unchecked = await self._look_up_unjudged(sub, list(unjudged.values()))
        if unknown:
            meant: dict[str, str] = {}
            if self.suggest_cards is not None:
                try:
                    meant = await self.suggest_cards(unknown)
                except Exception:
                    logger.warning("card-name suggestions failed", exc_info=True)
            problems.append(
                {
                    "error": "unknown_cards",
                    "message": no_card_called(unknown, in_deck=True, meant=meant),
                    "unknown_cards": unknown,
                    **({"did_you_mean": meant} if meant else {}),
                }
            )
        if changes and (not_made := list(dict.fromkeys((await self._not_made(changes)).values()))):
            problems.append(
                {
                    "error": "finish_not_made",
                    "message": " ".join(not_made)
                    + " Ask for a finish the printing has, or another printing.",
                    "finish_not_made": not_made,
                }
            )
        if missing:
            problems.append(
                {
                    "error": "missing_on_archidekt",
                    "message": "Archidekt doesn't have "
                    + ", ".join(f"“{n}”" for n in missing)
                    + ", so applying the change would leave "
                    + ("it out." if len(missing) == 1 else "them out."),
                    "missing_on_archidekt": missing,
                }
            )
        if unchecked:
            problems.append(
                {
                    "error": "unchecked_names",
                    "message": "Couldn't check that "
                    + ", ".join(f"“{n}”" for n in unchecked)
                    + (" is a card." if len(unchecked) == 1 else " are cards."),
                    "unchecked_names": unchecked,
                }
            )
        client = current_client.get()
        dup = (
            self.db.find_duplicate(
                sub, deck_id=deck, kind="edit", changes=[c.as_dict() for c in changes], client=client
            )
            if changes and client not in (None, BROWSER_CLIENT, ADMIN_CLIENT)
            else None
        )
        names = {c.card_name.casefold() for c in changes}
        drafts = self.drafts_of(sub, deck, client)
        draft = drafts[0] if drafts and drafts[0]["id"] != dup else None
        waiting, overlaps, others_share = [], [], False
        for line in self.board_lines(sub, deck):
            shared = [n for n in line.get("cards") or [] if str(n).casefold() in names]
            waiting.append(
                {k: line.get(k) for k in ("proposal_id", "board_no", "version", "own", "status", "summary")}
                | {"shares_cards": shared}
            )
            label = f"#{line.get('board_no')}" if line.get("board_no") else "a waiting change"
            if draft is None or line["proposal_id"] != draft["id"]:
                overlaps += [f"{n}: {label} changes it too." for n in shared]
                others_share = others_share or bool(shared)
        full: DeckError | None = None
        try:
            self._room_for_proposal(sub)
        except DeckError as exc:
            full = exc
        joined = (
            merge_changes(list(draft["changes"] or []), [c.as_dict() for c in changes])
            if draft is not None and changes
            else Merged(None)
        )
        merged = joined.changes
        if draft is not None and merged == list(draft["changes"] or []):
            dup = draft["id"]
        joins = merged is not None and len(merged) <= MAX_CHANGES
        if full is not None and dup is None and not joins:
            problems.append({"error": full.kind, "message": str(full)})
        out: dict[str, Any] = {
            "deck_id": deck,
            "changes": len(changes),
            "problems": problems,
            "waiting_on_deck": waiting,
            **({"overlaps": overlaps} if overlaps else {}),
        }
        if problems and all(p["error"] == "unchecked_names" for p in problems):
            out["suggest"] = "fix"
            out["next_step"] = (
                "Check the spelling of each name in unchecked_names with scryfall_named. If it is "
                "right, you may propose it, but the proposal is high risk and waits for the user's "
                "own press (unless the deck already has the card)."
            )
        elif problems:
            out["suggest"] = "fix"
            out["next_step"] = (
                "Fix each problem first; a proposal with them would be refused or high risk (a name "
                "in unknown_cards passes only if the deck already has it)."
            )
        elif dup:
            no = (self.db.get_proposal(dup, sub) or {}).get("board_no")
            out |= {"suggest": "already_waiting", "duplicate_of": dup}
            out["next_step"] = (
                f"This exact change already waits as #{no}. Don't propose it again."
                if no
                else "This exact change already waits. Don't propose it again."
            )
        elif draft is not None:
            no = f"#{draft['board_no']}" if draft.get("board_no") else "your waiting change"
            out |= {
                "suggest": "propose",
                "adds_to": {
                    "proposal_id": draft["id"],
                    "board_no": draft.get("board_no"),
                    "version": int(draft.get("version") or 1),
                },
            }
            if merged is None:
                out["next_step"] = (
                    f"Propose it in one call. It becomes a proposal of its own: {no} already makes "
                    "another kind of change to " + ", ".join(f"“{n}”" for n in joined.clash) + "."
                )
            elif not joins:
                out["next_step"] = (
                    f"Propose it in one call. It becomes a proposal of its own: {no} would pass "
                    f"{MAX_CHANGES} changes with it."
                )
            else:
                out["next_step"] = (
                    f"Propose it in one call: it is added to {no}, your waiting change for this deck "
                    "(a change here to a card it already changes takes that change's place)."
                )
        else:
            out["suggest"] = "propose"
            out["next_step"] = (
                "Nothing found in the list itself, but other waiting changes share cards with it "
                "(overlaps): tell the user. The deck is read only when you propose (that it exists, is "
                "the user's own and holds each card a change needs), so propose it in one call and that "
                "call says so."
                if others_share
                else SEEN_AT_PROPOSE
            )
        return out

    def link_depends(self, sub: str, proposal_id: str, others: Any) -> None:
        if not others:
            return
        if not isinstance(others, list) or len(others) > MAX_CHANGES:
            raise DeckError("invalid", "depends_on must be a list of proposal IDs.")
        for other in dict.fromkeys(str(x) for x in others):
            if not self.db.link_proposals(proposal_id, sub, "depends_on", other):
                raise DeckError("invalid", f"{other} is not a proposal of this user.")

    def snapshot(self, sub: str, snapshot_id: str) -> dict[str, Any]:
        row = self.db.get_snapshot(snapshot_id, sub)
        if row is None:
            raise DeckError("not_found", "No such snapshot for your account.")
        if str(row.get("deck_id") or "") == "collection":
            raise DeckError(
                "invalid",
                "That snapshot is a copy of your binder from before it was cleared, not a deck. Put it "
                "back with “Restore to my binder” under History, or download it there as a CSV.",
            )
        return row

    def list_snapshots(self, sub: str, **narrow: Any) -> list[dict[str, Any]]:
        return self.db.list_snapshots(sub, **narrow)

    async def propose_deck_from_snapshot(self, sub: str, snapshot_id: str) -> dict[str, Any]:
        from .views import card_out

        snap = self.snapshot(sub, str(snapshot_id or "").strip())
        deck = parse_deck(snap["deck"])
        details = snapshot_details(deck)
        rows = [card_out(deck, c) for c in deck.cards]
        kept: dict[str, Any] = {
            **({"description": deck.description} if written_text(details["description"]).strip() else {}),
            **({"edh_bracket": deck.edh_bracket} if deck.edh_bracket is not None else {}),
            **({"unlisted": True} if deck.unlisted else {}),
        }
        lost = [NOTE_NOT_BACK.format(name=n) for n in dict.fromkeys(c.name for c in deck.cards if c.notes)]
        lost += [CUSTOM_NOT_BACK.format(name=n) for n in dict.fromkeys(c.name for c in deck.custom_cards)]
        return await self.propose_new_deck(
            sub,
            name=str(deck.name or f"Deck {snap['deck_id']}")[:200],
            deck_format=str(details.get("deck_format") or "commander"),
            json_text=json.dumps({"cards": rows, "category_settings": category_settings(deck)}),
            private=bool(details.get("private")),
            theorycrafted=bool(details.get("theorycrafted")),
            game=str(details.get("game") or "any"),
            details=kept or None,
            not_back=lost or None,
        )

    @_dedupe
    async def propose_restore(self, sub: str, snapshot_id: str) -> dict[str, Any]:
        snap = self.snapshot(sub, str(snapshot_id or "").strip())
        wanted = parse_deck(snap["deck"])
        self._room_for_proposal(sub)
        try:
            deck = await self.get_own_deck(sub, snap["deck_id"])
        except DeckError as exc:
            if exc.kind != "not_found":
                raise
            raise DeckError(
                "not_found",
                f"Deck {snap['deck_id']} is no longer on your Archidekt account (deleted there?), so "
                f"snapshot {snap['id']} cannot be restored onto it. Nothing was changed, and the "
                "snapshot with its card list is still kept in the gateway: Make a new deck from this, "
                "under History, or propose_new_deck makes a new deck from it.",
            ) from exc
        self.recheck_waiting(sub, deck)
        payload, lines = restore_rows(wanted, deck)
        details, detail_lines = details_rows(deck, snapshot_details(wanted))
        lines += detail_lines
        if not payload and not details and not category_restore_plan(wanted, deck)[0]:
            gone = " ".join(str(r["text"]) for r in lines if r.get("kind") == "card_note")
            raise DeckError(
                "invalid",
                "The deck already matches this snapshot; nothing to restore."
                + (f" Except: {gone}" if gone else ""),
            )
        if len(payload) > MAX_RESTORE_ENTRIES:
            raise DeckError(
                "invalid",
                f"Restoring this snapshot would touch {len(payload)} deck rows, more than the "
                f"{MAX_RESTORE_ENTRIES} a single restore may send. An assistant can put the cards back in "
                "parts, or you can change them by hand from the snapshot's list.",
            )
        taken_at = int(snap["taken_at"])
        taken = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(taken_at))
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "restore",
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": {"snapshot_id": snap["id"], "details": details},
            },
            [
                _row(
                    "restore",
                    snapshot_id=snap["id"],
                    taken=taken,
                    taken_at=taken_at,
                    changes=changes_in(lines),
                ),
                *lines,
            ],
        )
        self._audit(
            "proposal_created",
            sub=sub,
            detail={"proposal_id": pid, "deck_id": deck.id, "restores_snapshot": snap["id"]},
        )
        return self._board_note(sub, self.describe(sub, pid), deck.id, lines, pid)

    @_dedupe
    async def propose_deck_details(self, sub: str, deck_id: str, details: Any) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_id)
        raw = dict(details) if isinstance(details, dict) else details
        organise_raw = {k: raw.pop(k) for k in ORGANISE_FIELDS if k in raw} if isinstance(raw, dict) else {}
        wanted = parse_details(raw) if raw or not organise_raw else {}
        self._room_for_proposal(sub)
        deck = await self.get_own_deck(sub, deck_id)
        self.recheck_waiting(sub, deck)
        changes, rows = details_rows(deck, wanted)
        changes = stored_details(changes)
        organise, organise_rows = await self._organise_plan(sub, deck, organise_raw)
        if organise:
            changes = {**changes, "organise": organise}
            rows = [*rows, *organise_rows]
        if not changes:
            raise DeckError("invalid", "The deck already has these details; nothing would change.")
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "details",
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": changes,
            },
            rows,
        )
        self._audit(
            "proposal_created",
            sub=sub,
            detail={"proposal_id": pid, "deck_id": deck.id, "kind": "details", "fields": sorted(changes)},
        )
        return self.describe(sub, pid)

    async def _organise_plan(
        self, sub: str, deck: Deck, raw: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        plan: dict[str, Any] = {}
        rows: list[dict[str, Any]] = []
        if not raw:
            return plan, rows
        if "folder" in raw:
            want = clean_text(str(raw["folder"] or "")).casefold()
            info = await self.folders(sub)
            root = int(info["root_id"])
            by_id = {f["id"]: f for f in info["folders"]}
            if not want or want in ("top", "top level", "none"):
                target = by_id[root]
            else:
                hits = [f for f in _shown_folders(info) if f["name"].casefold() == want]
                if len(hits) != 1:
                    raise _no_such_folder(info, raw["folder"], several=bool(hits))
                target = hits[0]
            current = deck.parent_folder if deck.parent_folder is not None else root
            if target["id"] != current:
                plan["folder_id"] = target["id"]
                before = by_id.get(current, {}).get("name", "unknown")
                rows.append(_row("detail", field="folder", before=before, after=target["name"]))
        on_deck = {str(r.get("name") or "").casefold(): r for r in deck.tag_relations}
        add: list[str] = []
        looked_up: set[str] = set()
        for given in _names(raw.get("add_tags"), "add_tags"):
            n = self._tag_name(given)
            if n.casefold() in on_deck or n.casefold() in looked_up:
                continue
            looked_up.add(n.casefold())
            found = (await self._archidekt_tag(sub, n))[1]
            if found.casefold() not in on_deck and found.casefold() not in {a.casefold() for a in add}:
                add.append(found)
        remove = []
        for name in _names(raw.get("remove_tags"), "remove_tags"):
            rel = on_deck.get(self._tag_name(name).casefold())
            if rel is None:
                raise DeckError("invalid", f"The deck has no tag “{name}”.")
            remove.append({"id": int(rel["id"]), "name": str(rel.get("name") or name)})
        if len(deck.tag_relations) - len(remove) + len(add) > self.MAX_TAGS:
            raise DeckError("invalid", f"A deck has at most {self.MAX_TAGS} tags here.")
        if add:
            plan["add_tags"] = add
        if remove:
            plan["remove_tags"] = remove
        if add or remove:
            before = [str(r.get("name") or "") for r in deck.tag_relations]
            gone = {r["name"].casefold() for r in remove}
            after = [n for n in before if n.casefold() not in gone] + add
            rows.append(
                _row(
                    "detail",
                    field="tags",
                    before=", ".join(before) or "none",
                    after=", ".join(after) or "none",
                    added=add,
                    removed=[r["name"] for r in remove],
                )
            )
        if "cover" in raw:
            pick = clean_text(str(raw["cover"] or "")).casefold()
            card = next((c for c in deck.cards if c.name.casefold() == pick and c.scryfall_uid), None)
            if card is None:
                raise DeckError("invalid", f"“{raw['cover']}” is not a card in this deck.")
            chosen = str(deck.raw.get("customFeatured") or "").lower()
            if not _cover_is(deck, card.scryfall_uid.lower()):
                plan["cover_uid"] = card.scryfall_uid
                was = next(
                    (c.name for c in deck.cards if c.scryfall_uid and c.scryfall_uid.lower() in chosen), ""
                )
                before = was or ("a card not in this deck" if chosen else "automatic")
                rows.append(_row("detail", field="cover", before=before, after=card.name))
        if "package" in raw:
            from . import packages

            block = packages.block_of(deck)
            if block is None:
                raise DeckError(
                    "invalid", "This deck is not a card package; package settings are for packages."
                )
            new = packages.changed(block, packages.parse(raw["package"], partial=True))
            if new is not None:
                plan["package"] = {"id": int(block["id"]), "block": new}
                rows.append(
                    _row("detail", field="package", before=packages.text(block), after=packages.text(new))
                )
        if plan:
            from .recheck import organise_was

            plan["was"] = organise_was(deck)
        return plan, rows

    async def _apply_organise(
        self, sub: str, deck_id: str, plan: dict[str, Any], progress: dict[str, Any]
    ) -> list[str]:
        done: list[str] = []
        if "folder_id" in plan:
            await self.move_deck(sub, deck_id, int(plan["folder_id"]), progress=progress)
            done.append("folder")
        for name in plan.get("add_tags") or []:
            await self.add_tag(sub, deck_id, name, progress=progress)
            done.append(f"tag +{name}")
        for rel in plan.get("remove_tags") or []:
            await self.remove_tag(sub, deck_id, int(rel["id"]), progress=progress)
            done.append(f"tag -{rel['name']}")
        if "cover_uid" in plan:
            await self.set_cover(sub, deck_id, plan["cover_uid"], progress=progress)
            done.append("cover")
        if "package" in plan:
            await self.set_package(sub, deck_id, plan["package"], progress=progress)
            done.append("package")
        return done

    async def _apply_details(self, sub: str, row: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        stored = dict(row["changes"])
        organise = stored.pop("organise", None) or {}
        wanted = parse_details(stored) if stored else {}
        if "description" in wanted and any(r.get("given_doc") for r in row.get("rows") or []):
            wanted["description"] = QuillDoc(_description_doc(row.get("rows")))
        deck = await self._current_deck_for(sub, row)
        changes, now_rows = details_rows(deck, wanted)
        if _description_doc(now_rows) != _description_doc(row.get("rows")):
            raise needs_look_error(DESCRIPTION_CHANGED)
        was, now_text = _description_before(row.get("rows")), _description_before(now_rows)
        if was is not None and (now_text is None or was != now_text):
            raise needs_look_error(DESCRIPTION_CHANGED)
        if not changes and not organise:
            raise DeckError("invalid", "The deck already has these details; nothing was sent.")
        if formatting.loses_formatting({"rows": now_rows}) != formatting.loses_formatting(row):
            raise needs_look_error(DESCRIPTION_CHANGED)
        was_seen = [
            (r.get("seen_before"), r.get("seen_after")) for r in row.get("rows") or [] if r.get("seen_after")
        ]
        now_seen = [(r.get("seen_before"), r.get("seen_after")) for r in now_rows if r.get("seen_after")]
        if was_seen and was_seen != now_seen:
            from . import recheck

            raise needs_look_error("rows:" + recheck.first_difference(row.get("rows") or [], now_rows))
        snapshot_id = self._take_snapshot(sub, row, deck)
        progress["snapshot_id"] = snapshot_id
        backup = await self._backup_shared(sub, row, deck, snapshot_id)
        progress.update(backup)
        now = await self.get_own_deck(sub, deck.id)
        if any(_current_detail(now, key) != _current_detail(deck, key) for key in DETAIL_FIELDS):
            from . import recheck

            raise needs_look_error(recheck.REASON_DURING_APPLY)
        unanswered = None
        if changes:
            unanswered = await _unless_unanswered(
                _writing(
                    progress, self._call(sub, self.client.update_deck, deck.id, details_payload(changes))
                )
            )
        verified = await _read_after(
            settled(
                lambda: self.get_deck(sub, deck.id),
                lambda now: details_diff(now, wanted)[0],
                unsure=unanswered is not None,
            ),
            unanswered,
        )
        if not organise:
            self.recheck_waiting(sub, verified)
        still, _lines = details_diff(verified, wanted)
        mismatches = sorted(still)
        if unanswered is not None and mismatches:
            if all(_current_detail(verified, key) == _current_detail(deck, key) for key in DETAIL_FIELDS):
                progress["deck_written"] = False
                progress.pop("answer_lost", None)
                progress["read_back_unchanged"] = True
            else:
                progress["not_on_deck"] = mismatches
            raise unanswered
        organised: list[str] = []
        if organise and not mismatches:
            try:
                organised = await self._apply_organise(sub, deck.id, organise, progress)
            except DeckError as exc:
                progress.update({"snapshot_id": snapshot_id, **backup, "fields": sorted(changes)})
                applied = " The deck's other details were applied." if changes else ""
                raise DeckError(
                    exc.kind,
                    f"{exc}{applied} A snapshot ({snapshot_id}) of the deck before the change was kept.",
                ) from exc
        result = {
            "snapshot_id": snapshot_id,
            **backup,
            "fields": sorted(changes) + organised,
            "verified": not mismatches,
            "mismatched_fields": mismatches,
            **({} if organise else {"after_fingerprint": verified.fingerprint()}),
        }
        if mismatches:
            progress.update(result)
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but the deck's details do not match the proposal for: "
                + ", ".join(mismatches)
                + f". A snapshot ({snapshot_id}) of the deck before the change was kept.",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    @_dedupe
    async def propose_categories(
        self,
        sub: str,
        deck_id: str,
        changes: Any,
        *,
        delete_unused: bool = False,
        read: Deck | None = None,
        read_at: float | None = None,
    ) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_id)
        wanted = parse_category_changes(changes) if changes or not delete_unused else []
        self._room_for_proposal(sub)
        if read is None or read.id != deck_id or read_at is None:
            deck, read_at = await self.get_own_deck(sub, deck_id), time.monotonic()
        else:
            deck = read
        if (kept := one_click.get()) is not None:
            kept["read"] = (read_at, deck.id, pickle.dumps(deck))
        self.recheck_waiting(sub, deck)
        boards: list[str] = []
        if delete_unused:
            named = {w.get("id") for w in wanted} | {w["category"].casefold() for w in wanted}
            unused = [
                u
                for u in unused_category_changes(deck)
                if u["id"] not in named and u["category"].casefold() not in named
            ]
            if not unused and not wanted:
                raise DeckError("invalid", "The deck has no unused categories; nothing would change.")
            room = MAX_CATEGORY_CHANGES - len(wanted)
            taken = unused[:room] if room > 0 else unused
            boards = [u["category"] for u in taken if u["category"].casefold() in SIZE_CATEGORY_NAMES]
            wanted += taken
            if len(wanted) > MAX_CATEGORY_CHANGES:
                raise DeckError("invalid", f"At most {MAX_CATEGORY_CHANGES} categories can change at once.")
        plan, rows = category_change_rows(deck, wanted)
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "categories",
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": {"categories": plan, "was": category_states(deck)},
            },
            rows,
        )
        self._audit(
            "proposal_created",
            sub=sub,
            detail={"proposal_id": pid, "deck_id": deck.id, "kind": "categories", "count": len(plan)},
        )
        out = self._board_note(sub, self.describe(sub, pid), deck.id, rows, pid)
        if boards:
            names = " and ".join(f"“{b}”" for b in boards)
            out["warnings"] = [
                f"{names} {'is' if len(boards) == 1 else 'are'} Archidekt's default "
                f"{'board' if len(boards) == 1 else 'boards'}, deleted here because "
                f"{'it is' if len(boards) == 1 else 'they are'} empty. Tell the user, or leave "
                f"{'it' if len(boards) == 1 else 'them'} out by naming the categories to delete instead."
            ]
        return out

    async def _categories_unchanged(self, sub: str, deck: Deck) -> Deck:
        from . import recheck

        now = await self.get_own_deck(sub, deck.id)
        if now.rows_fingerprint() != deck.rows_fingerprint() or category_states(now) != category_states(deck):
            raise needs_look_error(recheck.REASON_DURING_APPLY)
        return now

    async def _send_categories(
        self, sub: str, deck_id: str, bodies: list[dict[str, Any]], progress: dict[str, Any]
    ) -> None:
        saved = progress.setdefault("categories_saved", [])
        for body in bodies:
            op = body.get("op", "update")
            if op == "create":
                fn: Any = self.client.create_category
                args: tuple[Any, ...] = (deck_id, body)
            elif op == "delete":
                fn, args = self.client.delete_category, (deck_id, int(body["id"]))
            else:
                fn, args = self.client.update_category, (deck_id, body)
            try:
                await _writing(progress, self._call(sub, fn, *args))
            except DeckError as exc:
                done = ", ".join(f"“{n}”" for n in saved)
                landed = may_have_landed(exc)
                note = (
                    f" Saved before it stopped: {done}; “{body['name']}” may have been saved too, and the "
                    "other categories were not changed."
                    if saved and landed
                    else f" Saved before it stopped: {done}; the other categories were not changed."
                    if saved
                    else ""
                    if landed
                    else " No category was changed."
                )
                raise DeckError(exc.kind, _sentence(exc) + note, **exc.extra) from exc
            saved.append(body["name"] + (" (deleted)" if op == "delete" else ""))

    async def _delete_empty_categories(
        self, sub: str, deck_id: str, bodies: list[dict[str, Any]], progress: dict[str, Any]
    ) -> list[dict[str, Any]]:
        full = []
        for b in bodies:
            fresh = await settled(
                lambda: self.get_own_deck(sub, deck_id), lambda now, b=b: _category_in_use(now, b["id"])
            )
            name = _name_of_category(fresh, b["id"])
            if name is None:
                continue
            if any(name in c.categories for c in (*fresh.cards, *fresh.custom_cards)):
                full.append({**b, "name": name})
                continue
            await self._send_categories(sub, deck_id, [{**b, "name": name}], progress)
        return full

    async def _apply_categories(
        self, sub: str, row: dict[str, Any], progress: dict[str, Any]
    ) -> dict[str, Any]:
        from . import recheck

        stored = row["changes"]
        plan = list(stored.get("categories") or [])
        deck = await self._current_deck_for(sub, row)
        if category_states(deck) != stored.get("was"):
            raise needs_look_error(recheck.REASON_CHANGED)
        snapshot_id = self._take_snapshot(sub, row, deck)
        progress["snapshot_id"] = snapshot_id
        backup = await self._backup_shared(sub, row, deck, snapshot_id)
        progress.update(backup)
        now = (
            deck if self._unchanged_since_read(deck, backup) else await self._categories_unchanged(sub, deck)
        )
        states = category_states(now)
        ids = {s["name"]: s["id"] for s in states}
        for p in plan:
            op = p.get("op", "update")
            if op == "create" and p.get("was") is None:
                if any(x["name"].casefold() == p["to"]["name"].casefold() for x in states):
                    raise needs_look_error(recheck.REASON_DURING_APPLY)
            elif op == "create" or p["id"] is None:
                if p["was"]["name"] not in ids or ids[p["was"]["name"]] is not None:
                    raise needs_look_error(recheck.REASON_DURING_APPLY)
            elif ids.get(p["was"]["name"]) != p["id"]:
                raise needs_look_error(recheck.REASON_DURING_APPLY)
        creates = [{**p["to"], "op": "create"} for p in plan if p.get("op") == "create"]
        later = [p for p in plan if p.get("op", "update") == "update" and p["id"] is None]
        first = creates + [
            dict(p["to"]) for p in plan if p.get("op", "update") == "update" and p["id"] is not None
        ]
        deletes = [p for p in plan if p.get("op") == "delete"]
        progress["of_categories"] = len(plan)
        await self._send_categories(sub, deck.id, first, progress)
        if later:

            def ids_by_name(on: Deck) -> dict[str, Any]:
                return {x["name"]: x["id"] for x in category_states(on)}

            made = ids_by_name(
                await settled(
                    lambda: self.get_own_deck(sub, deck.id),
                    lambda on: any(ids_by_name(on).get(p["was"]["name"]) is None for p in later),
                )
            )
            plan = [dict(p) for p in plan]
            for p in plan:
                if p.get("op", "update") == "update" and p["id"] is None:
                    if made.get(p["was"]["name"]) is None:
                        raise DeckError(
                            "verify_mismatch",
                            f"Archidekt did not keep a record for “{p['was']['name']}”, so it was not "
                            "renamed.",
                        )
                    p["id"], p["made"] = made[p["was"]["name"]], True
                    p["to"] = {**p["to"], "id": p["id"]}
                    p["was"] = {**p["was"], "id": p["id"]}
            later_names = {q["was"]["name"] for q in later}
            renames = [
                dict(p["to"])
                for p in plan
                if p.get("op", "update") == "update" and p["was"]["name"] in later_names
            ]
            await self._send_categories(sub, deck.id, renames, progress)
            first += renames
        rows = {c.relation_id: c for c in now.cards if c.relation_id is not None}
        moves = [m for p in deletes for m in p.get("moves") or []]
        if moves:
            payload = [
                _entry("modify", rows[m["relation_id"]], rows[m["relation_id"]].quantity, m["to"])
                for m in moves
            ]
            await self._send(sub, deck.id, payload, progress)
        kept = await self._delete_empty_categories(
            sub,
            deck.id,
            [{"op": "delete", "id": p["id"], "name": p["was"]["name"]} for p in deletes],
            progress,
        )

        def still_there(m: str) -> bool:
            return any(m.startswith(f"“{b['name']}” (still there") for b in kept)

        def not_as_planned(on: Deck) -> list[str]:
            return [m for m in category_mismatches(deck, plan, on) if not still_there(m)]

        verified = await settled(lambda: self.get_deck(sub, deck.id), not_as_planned)
        if (kept_click := one_click.get()) is not None:
            kept_click["verified"] = pickle.loads(pickle.dumps(verified))
        updates = [b for b in first if b.get("op", "update") == "update"]
        self.recheck_waiting(sub, verified, renamed=_renames(updates, category_states(deck)))
        mismatches = not_as_planned(verified) + [
            f"“{b['name']}” (still has cards on Archidekt, so it was not deleted)" for b in kept
        ]
        result = {
            "snapshot_id": snapshot_id,
            **backup,
            "categories_saved": list(progress.get("categories_saved") or []),
            "verified": not mismatches,
            "mismatched_categories": mismatches,
            "after_fingerprint": verified.fingerprint(),
        }
        if mismatches:
            progress.update(result)
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the change but the deck does not show it for: "
                + "; ".join(mismatches)
                + f". A snapshot ({snapshot_id}) of the deck as it was before was kept: Restore under "
                "History puts the categories back.",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    MAX_CUSTOM_LIST_PAGES = 20

    async def own_custom_cards(self, sub: str, ids: list[int]) -> tuple[dict[int, str], bool]:
        from . import account_lists

        want, found = set(ids), {}
        for page in range(1, self.MAX_CUSTOM_LIST_PAGES + 1):
            got = await account_lists.read(self, sub, "custom_cards", page=page)
            for item in got.get("items") or []:
                if isinstance(item.get("id"), int) and item["id"] in want:
                    found[item["id"]] = str(item.get("name") or "")
            if want <= found.keys() or not got.get("more"):
                return found, True
        return found, False

    @_dedupe
    async def propose_custom_cards(
        self, sub: str, deck_id: str, changes: Any, *, back_ok: bool = False
    ) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_id)
        parse_custom_card_changes(changes, back_ok=back_ok)
        self._room_for_proposal(sub)
        deck = await self.get_own_deck(sub, deck_id)
        wanted = parse_custom_card_changes(
            await self._tag_colours(sub, changes, deck, None, as_typed=back_ok), back_ok=back_ok
        )
        if (kept := one_click.get()) is not None:
            kept["read"] = (time.monotonic(), deck.id, pickle.dumps(deck))
        self.recheck_waiting(sub, deck)
        adds = [w["custom_card_id"] for w in wanted if w["action"] == "add"]
        names, whole = await self.own_custom_cards(sub, adds) if adds else ({}, True)
        if not whole and (unread := [str(cid) for cid in adds if cid not in names]):
            raise DeckError(
                "invalid",
                f"Custom card {', '.join(unread)} is not in the part of your custom cards that the gateway "
                "reads (the list is too long to read whole). Add it on Archidekt's deck page.",
            )
        _plan, rows = custom_card_rows(deck, wanted, names)
        pid = secrets.token_urlsafe(12)
        self._save_proposal(
            {
                "id": pid,
                "owner_sub": sub,
                "kind": "custom_cards",
                "deck_id": deck.id,
                "deck_name": deck.name,
                "baseline_fingerprint": deck.fingerprint(),
                "changes": {"custom_cards": wanted, "names": {str(k): v for k, v in names.items()}},
            },
            rows,
        )
        self._audit(
            "proposal_created",
            sub=sub,
            detail={"proposal_id": pid, "deck_id": deck.id, "kind": "custom_cards", "count": len(rows)},
        )
        return self.describe(sub, pid)

    async def _apply_custom_cards(
        self, sub: str, row: dict[str, Any], progress: dict[str, Any]
    ) -> dict[str, Any]:
        from . import recheck

        stored = row["changes"]
        wanted = list(stored.get("custom_cards") or [])
        names = {int(k): str(v) for k, v in (stored.get("names") or {}).items()}

        def plan_on(deck: Deck, reason: str) -> list[dict[str, Any]]:
            try:
                plan, rows = custom_card_rows(deck, wanted, names)
            except DeckError as exc:
                raise needs_look_error(reason) from exc
            if recheck._clean(rows) != recheck._clean(row.get("rows")):
                raise needs_look_error(reason)
            return plan

        deck = await self._current_deck_for(sub, row)
        plan_on(deck, recheck.REASON_CHANGED)
        snapshot_id = self._take_snapshot(sub, row, deck)
        progress["snapshot_id"] = snapshot_id
        backup = await self._backup_shared(sub, row, deck, snapshot_id)
        progress.update(backup)
        now = deck if self._unchanged_since_read(deck, backup) else await self.get_own_deck(sub, deck.id)
        if now.rows_fingerprint() != deck.rows_fingerprint():
            raise needs_look_error(recheck.REASON_DURING_APPLY)
        plan = plan_on(now, recheck.REASON_DURING_APPLY)
        rows_by_id = {c.custom_card_id: c for c in now.custom_cards if c.custom_card_id is not None}
        payload = [custom_card_entry(p, rows_by_id.get(p["custom_card_id"])) for p in plan]
        await self._send(sub, deck.id, payload, progress)
        verified = await settled(
            lambda: self.get_deck(sub, deck.id), lambda now: custom_card_mismatches(plan, names, now)
        )
        if (kept := one_click.get()) is not None:
            kept["verified"] = pickle.loads(pickle.dumps(verified))
        self.recheck_waiting(sub, verified)
        mismatches = custom_card_mismatches(plan, names, verified)
        result = {
            "snapshot_id": snapshot_id,
            **backup,
            "sent_entries": len(payload),
            "verified": not mismatches,
            "mismatched_cards": mismatches,
            "after_fingerprint": verified.fingerprint(),
        }
        if mismatches:
            progress.update(result)
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but the deck does not match the proposal for: "
                + ", ".join(mismatches)
                + f". A snapshot ({snapshot_id}) of the deck's cards and details before the change "
                "was kept; it does not hold custom cards.",
            )
        self.record_applied(row["id"], result, progress)
        return self.describe(sub, row["id"])

    MAX_TAGS = 20
    MAX_FOLDERS = 200
    TAG_LOOKUP_SECONDS = 300.0
    TAG_LOOKUP_ENTRIES = 512
    TAG_LOOKUP_NAMES = 20

    def _hand_snapshot(self, sub: str, deck: Deck, proposal_id: str | None = None) -> str:
        snapshot_id = secrets.token_urlsafe(12)
        if not self.db.save_snapshot(
            snapshot_id,
            owner_sub=sub,
            deck_id=deck.id,
            proposal_id=proposal_id,
            fingerprint=deck.fingerprint(),
            deck=deck.raw,
            only_member=True,
        ):
            raise DeckError("unavailable", "The snapshot could not be stored; nothing was sent to Archidekt.")
        return snapshot_id

    def _writes_switch(self) -> None:
        if not self.settings.writes_enabled:
            raise DeckError("writes_disabled", refusals.WRITES_OFF)

    async def prepare_delete(self, sub: str, deck_id: str) -> Deck:
        deck = await self.get_own_deck(sub, deck_id)
        key = (sub, str(deck.id))
        entry: dict[str, Any] = {
            "at": time.monotonic(),
            "deck": deck,
            "folder": None,
            "link": self._link_id(sub),
        }
        self._delete_prep[key] = entry
        while len(self._delete_prep) > DELETE_PREP_REMEMBERED:
            self._delete_prep.pop(next(iter(self._delete_prep)))
        return deck

    def _prepared(self, sub: str, deck_id: str) -> dict[str, Any] | None:
        entry = self._delete_prep.pop((sub, str(deck_id)), None)
        if entry is None or time.monotonic() - entry["at"] > DELETE_PREP_SECONDS:
            return None
        if entry.get("link") != self._link_id(sub):
            return None
        return entry

    def _link_id(self, sub: str) -> str:
        link = self.db.get_link(sub) or {}
        return str(link.get("archidekt_user_id") or "")

    async def delete_deck(
        self,
        sub: str,
        deck_id: str,
        typed_name: str,
        *,
        progress: dict[str, Any] | None = None,
        proposal_id: str | None = None,
    ) -> dict[str, Any]:
        self._writes_switch()
        prepared = self._prepared(sub, _clean_deck_id(deck_id)) if progress is None else None
        deck = prepared["deck"] if prepared else await self.get_own_deck(sub, deck_id)
        expected = clean_text(deck.name) or "Unnamed deck"
        if clean_text(typed_name).casefold() != expected.casefold():
            raise DeckError(
                "invalid", "The name you typed does not match the deck's name. Nothing was deleted."
            )
        snapshot_id = self._hand_snapshot(sub, deck, proposal_id)
        if progress is not None:
            progress["snapshot_id"] = snapshot_id
        await self._call(sub, self.client.delete_deck, deck.id)

        async def gone_or_unread() -> tuple[bool, DeckError | None]:
            try:
                await self.get_deck(sub, deck.id)
            except DeckError as exc:
                gone = exc.kind in ("not_found", "forbidden")
                return gone, None if gone else exc
            return False, None

        gone, unread = await settled(gone_or_unread, lambda seen: not seen[0])
        self._audit(
            "deck_deleted",
            sub=sub,
            detail={"deck_id": deck.id, "snapshot_id": snapshot_id, "verified": gone},
        )
        if unread is not None:
            raise DeckError(
                "verify_mismatch",
                f"Archidekt accepted the delete, but “{deck.name}” couldn't be read back to check it is "
                f"gone ({unread}). Check it on Archidekt.",
            )
        if not gone:
            raise DeckError(
                "verify_mismatch",
                f"Archidekt accepted the request but “{deck.name}” can still be read. Check it on Archidekt.",
            )
        return {"deck_id": deck.id, "name": deck.name, "snapshot_id": snapshot_id}

    async def set_package(
        self, sub: str, deck_id: str, plan: dict[str, Any], *, progress: dict[str, Any] | None = None
    ) -> None:
        from . import packages

        self._writes_switch()
        deck = await self.get_own_deck(sub, deck_id)
        block = packages.block_of(deck)
        if block is None or int(block["id"]) != int(plan["id"]):
            raise DeckError("invalid", "The deck is no longer that card package; its settings were not sent.")
        want = plan["block"]
        pid = int(block["id"])
        await _writing(
            progress, self._call(sub, lambda token, *_: self.client.update_package(token, pid, want))
        )
        verified = await settled(
            lambda: self.get_deck(sub, deck.id),
            lambda now: packages.differences(packages.block_of(now), want),
        )
        differ = packages.differences(packages.block_of(verified), want)
        if differ:
            raise DeckError(
                "verify_mismatch", f"Sent, but Archidekt saved it differently: {'; '.join(differ)}."
            )

    async def set_cover(
        self, sub: str, deck_id: str, scryfall_uid: str | None, *, progress: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._writes_switch()
        deck = await self.get_own_deck(sub, deck_id)
        uid = str(scryfall_uid or "").strip().lower()
        card_name = ""
        if uid:
            card = next((c for c in deck.cards if c.scryfall_uid.lower() == uid), None)
            if card is None:
                raise DeckError("invalid", "Pick a card that is in this deck for its cover.")
            card_name = card.name
            try:
                url = art_url(uid, card.image_hash)
            except ArchidektError as exc:
                raise DeckError("invalid", "That card has no usable art ID.") from exc
        else:
            url = ""
        if _cover_is(deck, uid):
            return {"deck_id": deck.id, "featured": deck.featured, "changed": False, "card_name": card_name}
        snapshot_id = self._hand_snapshot(sub, deck)
        await _writing(progress, self._call(sub, self.client.update_deck, deck.id, {"customFeatured": url}))
        verified = await settled(lambda: self.get_deck(sub, deck.id), lambda now: not _cover_is(now, uid))
        ok = _cover_is(verified, uid)
        self._audit(
            "deck_cover_changed",
            sub=sub,
            detail={"deck_id": deck.id, "snapshot_id": snapshot_id, "auto": not uid, "verified": ok},
        )
        if not ok:
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but the deck's cover did not change as asked. "
                f"A snapshot ({snapshot_id}) from before was kept.",
            )
        return {
            "deck_id": deck.id,
            "featured": verified.featured,
            "changed": True,
            "snapshot_id": snapshot_id,
            "card_name": card_name,
        }

    async def folders(self, sub: str) -> dict[str, Any]:
        tree = await self._call(sub, self.client.folder_tree)
        return self._flatten_folders(tree)

    async def folder_view(
        self, sub: str, *, wait: float | None = None, last_read_ok: bool = False
    ) -> dict[str, Any] | None:

        async def fetch() -> dict[str, Any]:
            return await self._call(sub, self.client.folder_tree)

        try:
            tree = await self.folder_trees.get(sub, fetch, wait=wait)
        except DeckError as exc:
            held = self.folder_trees.last(sub, DECK_LIST_LAST) if last_read_ok and is_busy(exc) else None
            if held is None:
                raise
            tree = held[1]
        return None if tree is None else self._flatten_folders(tree)

    @property
    def backup_folder(self) -> str:
        return str(self.live.get("archidekt_backup_folder"))

    def _is_backup_folder(self, name: str, depth: int) -> bool:
        wanted = self.backup_folder
        return name == wanted or (depth == 1 and name.casefold() == wanted.casefold())

    def _flatten_folders(self, tree: dict[str, Any]) -> dict[str, Any]:
        out: list[dict[str, Any]] = []

        def walk(node: dict[str, Any], depth: int, parent: int | None, hidden: bool) -> None:
            if len(out) >= self.MAX_FOLDERS or not isinstance(node.get("id"), int):
                return
            raw = clean_text(str(node.get("name") or ""))
            hidden = hidden or (depth > 0 and self._is_backup_folder(raw, depth))
            out.append(
                {
                    "id": node["id"],
                    "name": "No folder" if depth == 0 else raw or "Folder",
                    "depth": depth,
                    "parent": parent,
                    "private": bool(node.get("private")),
                    "backup": hidden,
                }
            )
            children = node.get("children") or []
            for child in sorted(
                (c for c in children if isinstance(c, dict)), key=lambda c: str(c.get("name") or "").lower()
            ):
                walk(child, depth + 1, node["id"], hidden)

        walk(tree, 0, None, False)
        return {"root_id": tree["id"], "folders": out}

    async def folder_named(self, sub: str, name: str) -> int | None:
        want = clean_text(str(name or "")).casefold()
        if not want or want in ("top", "top level", "none"):
            return None
        info = await self.folders(sub)
        hits = [f for f in _shown_folders(info) if f["name"].casefold() == want]
        if len(hits) != 1:
            raise _no_such_folder(info, name, several=bool(hits))
        return int(hits[0]["id"])

    async def _folder_in(self, sub: str, folder_id: int) -> tuple[dict[str, Any], dict[str, Any]]:
        info = await self.folders(sub)
        for f in info["folders"]:
            if f["id"] == folder_id:
                return info, f
        raise DeckError("not_found", "That folder is not in your Archidekt account.")

    @staticmethod
    def _folder_name(name: Any) -> str:
        clean = clean_text(str(name or ""))
        if not clean or len(clean) > 100:
            raise DeckError("invalid", "A folder name is 1 to 100 characters.")
        return clean

    async def check_new_folder(
        self, sub: str, name: str, parent_id: int | None = None
    ) -> tuple[str, dict[str, Any]]:
        self._writes_switch()
        name = self._folder_name(name)
        info = await self.folders(sub)
        parent = int(parent_id) if parent_id is not None else int(info["root_id"])
        found = next((f for f in info["folders"] if f["id"] == parent), None)
        if found is None:
            raise DeckError("not_found", "That parent folder is not in your Archidekt account.")
        if found.get("backup"):
            raise _no_such_folder(info, found["name"])
        self._not_being_deleted(sub, parent)
        self._not_the_backup_name(name, found["depth"] + 1)
        if any(f["parent"] == parent and f["name"].casefold() == name.casefold() for f in info["folders"]):
            raise DeckError("invalid", f"There is already a folder called “{name}” there.")
        return name, found

    def _not_the_backup_name(self, name: str, depth: int) -> None:
        if self._is_backup_folder(name, depth):
            raise DeckError(
                "invalid", f"“{name}” is the name of the gateway's backup folder. Pick another name."
            )

    async def create_folder(self, sub: str, name: str, parent_id: int | None = None) -> dict[str, Any]:
        name, found = await self.check_new_folder(sub, name, parent_id)
        parent = int(found["id"])
        made = await self._call(sub, lambda token, *_: self.client.create_folder(token, name, parent))
        _after, folder = await settled(
            lambda: self._folder_in(sub, int(made["id"])), lambda seen: False, new=True
        )
        self._audit("folder_created", sub=sub, detail={"folder_id": folder["id"], "parent": parent})
        return folder

    async def rename_folder(self, sub: str, folder_id: int, name: str) -> dict[str, Any]:
        self._writes_switch()
        name = self._folder_name(name)
        info, folder = await self._folder_in(sub, int(folder_id))
        if folder["depth"] == 0:
            raise DeckError("invalid", "The top-level folder cannot be renamed.")
        if folder.get("backup"):
            raise _no_such_folder(info, folder["name"])
        if folder["name"] == name:
            return folder
        self._not_the_backup_name(name, folder["depth"])
        await self._call(
            sub,
            lambda token, *_: self.client.mass_update(
                token, [{"id": folder["id"], "type": "folder", "patch": {"name": name}}]
            ),
        )
        _after, now = await settled(
            lambda: self._folder_in(sub, folder["id"]), lambda seen: seen[1]["name"] != name
        )
        self._audit(
            "folder_renamed", sub=sub, detail={"folder_id": folder["id"], "verified": now["name"] == name}
        )
        if now["name"] != name:
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the folder's name did not change."
            )
        return now

    async def move_deck(
        self, sub: str, deck_id: str, folder_id: int | None, *, progress: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._writes_switch()
        deck = await self.get_own_deck(sub, deck_id)
        info = await self.folders(sub)
        root = int(info["root_id"])
        target = int(folder_id) if folder_id is not None else root
        if target not in {f["id"] for f in info["folders"]}:
            raise DeckError("not_found", "That folder is not in your Archidekt account.")
        current = deck.parent_folder if deck.parent_folder is not None else root
        if current == target:
            return {"deck_id": deck.id, "folder_id": target, "changed": False}
        hidden = next((f for f in info["folders"] if f["id"] == target and f.get("backup")), None)
        if hidden is not None:
            raise _no_such_folder(info, hidden["name"])
        self._not_being_deleted(sub, target)
        await _writing(
            progress,
            self._call(
                sub,
                lambda token, *_: self.client.mass_update(
                    token, [{"type": "deck", "id": int(deck.id), "patch": {"parentFolder": target}}]
                ),
            ),
        )

        def folder_of(on: Deck) -> int:
            return on.parent_folder if on.parent_folder is not None else root

        now = folder_of(
            await settled(lambda: self.get_deck(sub, deck.id), lambda on: folder_of(on) != target)
        )
        self._audit(
            "deck_moved", sub=sub, detail={"deck_id": deck.id, "folder_id": target, "verified": now == target}
        )
        if now != target:
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the deck is not in that folder."
            )
        return {"deck_id": deck.id, "folder_id": target, "changed": True}

    FOLDER_PAGES = 40
    TOO_MUCH_TO_LIST = "The folder holds more than the gateway can list, so it can't be deleted here."

    @staticmethod
    def _inside(info: dict[str, Any], folder_id: int) -> list[dict[str, Any]]:
        below: list[dict[str, Any]] = []
        parents = {int(folder_id)}
        for f in info["folders"]:
            if f["parent"] in parents:
                below.append(f)
                parents.add(f["id"])
        return below

    def _movable_folder(self, info: dict[str, Any], folder: dict[str, Any]) -> None:
        if folder["depth"] == 0:
            raise DeckError("invalid", "Your top level can't be moved or deleted.")
        if folder.get("backup"):
            raise _no_such_folder(info, folder["name"])

    def _not_being_deleted(self, sub: str, folder_id: int, *, moving: bool = False) -> None:
        if folder_id in self._deleting.get(sub, set()):
            if moving:
                raise DeckError("busy", "That folder is being deleted, so it can't be moved now.")
            raise DeckError("busy", "That folder is being deleted, so nothing can go into it now.")

    async def move_folder(self, sub: str, folder_id: int, parent_id: int | None) -> dict[str, Any]:
        self._writes_switch()
        info, folder = await self._folder_in(sub, int(folder_id))
        self._movable_folder(info, folder)
        target_id = int(parent_id) if parent_id is not None else int(info["root_id"])
        target = next((f for f in info["folders"] if f["id"] == target_id), None)
        if target is None:
            raise DeckError("not_found", "That folder is not in your Archidekt account.")
        if target_id == folder["id"] or target_id in {f["id"] for f in self._inside(info, folder["id"])}:
            raise DeckError("invalid", "A folder can't go inside itself or one of its own folders.")
        if target.get("backup"):
            raise _no_such_folder(info, target["name"])
        if any(f.get("backup") for f in self._inside(info, folder["id"])):
            from .backup_place import in_the_way

            raise DeckError(
                "backup_inside",
                f"The gateway's backup folder is inside “{folder['name']}”, so it can't be moved. Move "
                "the backup folder to your top level first.",
                backup_folder_id=in_the_way(self, sub, info, folder["id"]),
            )
        self._not_being_deleted(sub, target_id)
        self._not_being_deleted(sub, folder["id"], moving=True)
        if folder["parent"] == target_id:
            return {**folder, "changed": False}
        if any(
            f["parent"] == target_id and f["name"].casefold() == folder["name"].casefold()
            for f in info["folders"]
        ):
            raise DeckError("invalid", f"There is already a folder called “{folder['name']}” there.")
        self._not_the_backup_name(folder["name"], target["depth"] + 1)
        await self._call(
            sub,
            lambda token, *_: self.client.mass_update(
                token, [{"type": "folder", "id": folder["id"], "patch": {"parentFolder": target_id}}]
            ),
        )
        _after, now = await settled(
            lambda: self._folder_in(sub, folder["id"]), lambda seen: seen[1]["parent"] != target_id
        )
        ok = now["parent"] == target_id
        self._audit(
            "folder_moved", sub=sub, detail={"folder_id": folder["id"], "parent": target_id, "verified": ok}
        )
        if not ok:
            raise DeckError("verify_mismatch", "Archidekt accepted the request but the folder did not move.")
        return {**now, "changed": True}

    async def _folder_items(
        self, sub: str, folder_id: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[int]]:
        decks: list[dict[str, Any]] = []
        packages: list[dict[str, Any]] = []
        subfolders: set[int] = set()
        for page in range(1, self.FOLDER_PAGES + 1):
            body = await self._call(
                sub, lambda token, *_, page=page: self.client.folder_details(token, folder_id, page)
            )
            for d in body["decks"]:
                item = {"id": str(d["id"]), "name": clean_text(str(d.get("name") or ""))}
                (packages if d.get("cardPackage") else decks).append(item)
            subs = body.get("subfolders")
            if not isinstance(subs, list) or not all(isinstance(f, dict) and "id" in f for f in subs):
                raise DeckError("unavailable", self.TOO_MUCH_TO_LIST)
            subfolders |= {int(f["id"]) for f in subs}
            if not body.get("next"):
                return decks, packages, subfolders
        raise DeckError("unavailable", self.TOO_MUCH_TO_LIST)

    async def folder_contents(self, sub: str, folder_id: int) -> dict[str, Any]:
        info, folder = await self._folder_in(sub, int(folder_id))
        self._movable_folder(info, folder)
        below = self._inside(info, folder["id"])
        recorded = self.db.backup_folder_ids(sub)
        if folder["id"] in recorded:
            raise DeckError(
                "backup_inside",
                "The gateway keeps the backup copies of your decks in this folder (renamed on Archidekt). "
                "Deleting it would delete them too."
                if current_client.get() == BROWSER_CLIENT
                else f"“{folder['name']}” is the folder the gateway keeps backup copies of your decks in, "
                "renamed on Archidekt. Deleting it would delete the backup copies, so it can't be "
                "deleted here.",
            )
        if any(f.get("backup") or f["id"] in recorded for f in below):
            from .backup_place import in_the_way

            raise DeckError(
                "backup_inside",
                f"The gateway's backup folder is inside “{folder['name']}”, and deleting it would delete "
                "the backup copies too. Move the backup folder to your top level first.",
                backup_folder_id=in_the_way(self, sub, info, folder["id"]),
            )
        decks: list[dict[str, Any]] = []
        packages: list[dict[str, Any]] = []
        for f in [folder, *below]:
            d, p, subs = await self._folder_items(sub, f["id"])
            decks += d
            packages += p
            if subs != {g["id"] for g in below if g["parent"] == f["id"]}:
                raise DeckError("unavailable", self.TOO_MUCH_TO_LIST)
        made = self.db.backup_copies(sub)
        if any(d["id"] in made for d in decks):
            raise DeckError(
                "backup_inside",
                f"“{folder['name']}” holds backup copies the gateway made of your decks, and deleting it "
                "would delete them too. Move those decks out of it on Archidekt first.",
            )
        return {"folder": folder, "decks": decks, "packages": packages, "folders": below}

    LIMIT_WAITS = 30

    async def _waiting_out_limits(self, state: dict[str, Any], run: Any) -> Any:
        for _ in range(self.LIMIT_WAITS):
            try:
                return await run()
            except DeckError as exc:
                if exc.kind != "rate_limited":
                    raise
                wait = max(1, min(int(exc.retry_after or 5), 60))
                step = state.get("step")
                if exc.busy_cause == "budget":
                    state["step"] = BUSY_TEXTS["budget"]
                elif exc.busy_cause == "member_slots":
                    state["step"] = (
                        "Your account already has several Archidekt actions running or waiting, so "
                        "the folder delete is waiting for a free turn."
                    )
                else:
                    state["step"] = (
                        f"{outage('searches' if busy_cause(exc) == 'searches' else 'slow_down')} "
                        f"The folder delete goes on in {wait} "
                        f"second{'' if wait == 1 else 's'}."
                    )
                await asyncio.sleep(wait)
                state["step"] = step
        return await run()

    async def delete_folder(
        self,
        sub: str,
        folder_id: int,
        typed_name: str,
        shown: dict[str, Any],
        *,
        progress: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._writes_switch()
        state = progress if progress is not None else {}
        state.update(step="Reading what is inside the folder", done=0, total=0)
        inside = await self.folder_contents(sub, int(folder_id))
        folder = inside["folder"]
        if clean_text(typed_name).casefold() != folder["name"].casefold():
            raise DeckError(
                "invalid", "The name you typed does not match the folder's name. Nothing was deleted."
            )
        now = {k: len(inside[k]) for k in ("decks", "packages", "folders")}
        if any(_count_of(shown.get(k)) != now[k] for k in now):
            raise DeckError(
                "changed",
                "What is inside the folder changed since you looked. Nothing was deleted; check the new "
                "counts and confirm again.",
                counts=now,
            )
        held = {folder["id"], *(f["id"] for f in inside["folders"])}
        if self._deleting.get(sub):
            raise DeckError("busy", "A folder of yours is already being deleted. Wait for it to finish.")
        self._deleting[sub] = held
        try:
            return await self._delete_folder_held(sub, inside, now, state)
        finally:
            self._deleting.pop(sub, None)

    async def _delete_folder_held(
        self, sub: str, inside: dict[str, Any], now: dict[str, int], state: dict[str, Any]
    ) -> dict[str, Any]:
        folder = inside["folder"]
        snapshots: list[dict[str, Any]] = []
        state.update(total=len(inside["decks"]))
        for n, item in enumerate(inside["decks"], 1):
            state["step"] = f"Snapshot {n} of {len(inside['decks'])}"
            try:
                deck = await self._waiting_out_limits(
                    state, lambda deck_id=item["id"]: self.get_own_deck(sub, deck_id)
                )
                snapshot_id = self._hand_snapshot(sub, deck)
                made: dict[str, Any] = {"deck_id": deck.id, "name": deck.name, "snapshot_id": snapshot_id}
            except DeckError as exc:
                self._audit(
                    "folder_delete_stopped",
                    sub=sub,
                    detail={
                        "folder_id": folder["id"],
                        "deck_id": item["id"],
                        "error": exc.kind,
                        "made": len(snapshots),
                    },
                )
                which = f"The deck “{item['name']}”" if item["name"] else "An unnamed deck"
                why = str(exc).rstrip(".") or outage("unavailable").removesuffix(".")
                kept = "; the snapshots already made are kept." if snapshots else "."
                raise DeckError(
                    "backup_failed", f"{which} could not be saved first ({why}). Nothing was deleted{kept}"
                ) from exc
            snapshots.append(made)
            state["done"] = n
        state["step"] = "Reading what is inside the folder"
        again = await self._waiting_out_limits(state, lambda: self.folder_contents(sub, folder["id"]))
        if any(
            {x["id"] for x in again[k]} != {x["id"] for x in inside[k]}
            for k in ("decks", "packages", "folders")
        ):
            raise DeckError(
                "changed",
                "What is inside the folder changed while the decks were being saved. Nothing was "
                "deleted; the snapshots already made are kept. Check the new counts "
                "and confirm again.",
                counts={k: len(again[k]) for k in ("decks", "packages", "folders")},
            )
        state["step"] = "Deleting the folder on Archidekt"
        state["delete_sent"] = True
        try:
            await self._waiting_out_limits(
                state,
                lambda: self._call(sub, lambda token, *_: self.client.delete_folders(token, [folder["id"]])),
            )
        except DeckError as exc:
            if not exc.sent or exc.kind in NOT_ACTED_ON:
                state["delete_sent"] = False
                raise DeckError(
                    exc.kind, f"{str(exc).rstrip('.')}. Nothing was deleted.", sent=False
                ) from exc
            raise DeckError(
                "unknown",
                "Archidekt did not say whether the folder was deleted. Check it on Archidekt; every "
                "deck's snapshot is under History.",
            ) from exc
        state["step"] = "Checking that everything is gone"

        async def still_there() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            after = await self._waiting_out_limits(state, lambda: self.folders(sub))
            rows = await self._waiting_out_limits(state, lambda: self.list_decks(sub))
            listed = {str(d.get("id")) for d in rows}
            if not rows.complete:
                listed |= await self._still_readable(
                    sub, [d["id"] for d in inside["decks"] if d["id"] not in listed], state
                )
            ids = {g["id"] for g in after["folders"]}
            return (
                [f for f in [folder, *inside["folders"]] if f["id"] in ids],
                [d for d in inside["decks"] if d["id"] in listed],
            )

        try:
            left_folders, left_decks = await settled(still_there, any)
        except DeckError as exc:
            raise DeckError(
                exc.kind, f"{str(exc).rstrip('.')}. Check the folder on Archidekt to see what was deleted."
            ) from exc
        ok = not left_folders and not left_decks
        self._audit(
            "folder_deleted",
            sub=sub,
            detail={
                "folder_id": folder["id"],
                "decks": now["decks"],
                "packages": now["packages"],
                "folders": now["folders"],
                "snapshots": [s["snapshot_id"] for s in snapshots],
                "verified": ok,
            },
        )
        if not ok:
            names = [f["name"] for f in left_folders] + [d["name"] or "Unnamed deck" for d in left_decks]
            raise DeckError(
                "verify_mismatch",
                "Archidekt accepted the request but these are still there: "
                + ", ".join(names[:10])
                + ". Check them on Archidekt. Every deck's snapshot is under History.",
            )
        return {"folder": folder, "counts": now, "snapshots": snapshots}

    async def _still_readable(self, sub: str, deck_ids: list[str], state: dict[str, Any]) -> set[str]:
        left: set[str] = set()
        for deck_id in deck_ids:
            try:
                await self._waiting_out_limits(state, lambda deck_id=deck_id: self.get_deck(sub, deck_id))
            except DeckError as exc:
                if exc.kind not in ("not_found", "forbidden"):
                    raise
            else:
                left.add(deck_id)
        return left

    @staticmethod
    def _tag_name(name: Any) -> str:
        clean = clean_text(str(name or "")).strip("#").strip()
        if not clean or len(clean) > 40:
            raise DeckError("invalid", "A tag is 1 to 40 characters.")
        return clean

    async def _archidekt_tag(self, sub: str, name: str) -> tuple[int, str]:
        found = await self._call(sub, lambda token, *_: self.client.search_tags(token, name))
        for t in found:
            if str(t.get("name") or "").casefold() == name.casefold() and isinstance(t.get("id"), int):
                return t["id"], str(t["name"])
        close = [str(t.get("name")) for t in found if t.get("name")][:8]
        raise DeckError(
            "invalid",
            f"Archidekt has no deck tag called “{name}”. Tags are picked from Archidekt's own list"
            + (f"; close ones: {', '.join(close)}." if close else "; try a shorter or different word."),
        )

    async def tag_suggestions(self, sub: str, text: Any) -> list[str]:
        q = clean_text(str(text or "")).strip("#").strip()[:40]
        if len(q) < 2:
            return []
        key = q.casefold()
        now = time.monotonic()
        hit = self._tag_lookups.get(key)
        if hit and hit[0] > now:
            return list(hit[1])
        found = await self._call(sub, lambda token, *_: self.client.search_tags(token, q))
        names: list[str] = []
        for t in found:
            name = str(t.get("name") or "").strip()
            if name and name.casefold() not in {n.casefold() for n in names}:
                names.append(name)
        names = names[: self.TAG_LOOKUP_NAMES]
        self._tag_lookups.pop(key, None)
        self._tag_lookups[key] = (now + self.TAG_LOOKUP_SECONDS, names)
        while len(self._tag_lookups) > self.TAG_LOOKUP_ENTRIES:
            self._tag_lookups.pop(next(iter(self._tag_lookups)))
        return list(names)

    async def add_tag(
        self, sub: str, deck_id: str, name: str, *, progress: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._writes_switch()
        name = self._tag_name(name)
        async with self.write_turn(sub, f"tags:{deck_id}"):
            deck = await self.get_own_deck(sub, deck_id)
            if any(str(r.get("name") or "").casefold() == name.casefold() for r in deck.tag_relations):
                raise DeckError("invalid", f"This deck already has the tag “{name}”.")
            if len(deck.tag_relations) >= self.MAX_TAGS:
                raise DeckError("invalid", f"A deck has at most {self.MAX_TAGS} tags here.")
            tag_id, name = await self._archidekt_tag(sub, name)
            snapshot_id = self._hand_snapshot(sub, deck)
            position = next_tag_position([r.get("position") for r in deck.tag_relations])
            await _writing(
                progress,
                self._call(sub, lambda token, *_: self.client.add_deck_tag(token, deck.id, tag_id, position)),
            )

            def tagged(on: Deck) -> bool:
                return any(str(r.get("name") or "").casefold() == name.casefold() for r in on.tag_relations)

            verified = await settled(lambda: self.get_deck(sub, deck.id), lambda on: not tagged(on))
            ok = tagged(verified)
            self._audit(
                "deck_tag_added",
                sub=sub,
                detail={"deck_id": deck.id, "tag_id": tag_id, "snapshot_id": snapshot_id, "verified": ok},
            )
            if not ok:
                raise DeckError(
                    "verify_mismatch", "Archidekt accepted the request but the tag is not on the deck."
                )
            return {"deck_id": deck.id, "tags": verified.tag_relations, "snapshot_id": snapshot_id}

    async def remove_tag(
        self, sub: str, deck_id: str, relation_id: int, *, progress: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._writes_switch()
        deck = await self.get_own_deck(sub, deck_id)
        rel = next((r for r in deck.tag_relations if r.get("id") == int(relation_id)), None)
        if rel is None:
            raise DeckError("not_found", "That tag is not on this deck.")
        snapshot_id = self._hand_snapshot(sub, deck)
        await _writing(
            progress, self._call(sub, lambda token, *_: self.client.remove_deck_tag(token, int(relation_id)))
        )

        def untagged(on: Deck) -> bool:
            return all(r.get("id") != int(relation_id) for r in on.tag_relations)

        verified = await settled(lambda: self.get_deck(sub, deck.id), lambda on: not untagged(on))
        ok = untagged(verified)
        self._audit(
            "deck_tag_removed",
            sub=sub,
            detail={
                "deck_id": deck.id,
                "relation_id": int(relation_id),
                "snapshot_id": snapshot_id,
                "verified": ok,
            },
        )
        if not ok:
            raise DeckError(
                "verify_mismatch", "Archidekt accepted the request but the tag is still on the deck."
            )
        return {"deck_id": deck.id, "tags": verified.tag_relations, "snapshot_id": snapshot_id}

    PRECON_TTL = 3600.0

    async def precons(self, sub: str | None) -> dict[str, list[dict[str, Any]]]:
        now = time.monotonic()
        cached = self._precon_cache
        if cached and now - cached[0] < self.PRECON_TTL:
            return cached[1]
        async with self.archidekt_slot(sub):
            try:
                listing = await self.client.precons()
            except ArchidektError as exc:
                if cached:
                    return cached[1]
                raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc
        self._precon_cache = (now, listing)
        return listing


def _package_text(block: dict[str, Any] | None) -> str | None:
    if not block:
        return None
    from . import packages

    return packages.text(block)


def parse_details(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        raise DeckError(
            "invalid", "details must be a non-empty object with any of: " + ", ".join(DETAIL_FIELDS) + "."
        )
    unknown = sorted(str(k) for k in raw if k not in DETAIL_FIELDS)
    if unknown:
        known = ", ".join([*DETAIL_FIELDS, *ORGANISE_FIELDS])
        raise DeckError("invalid", f"Unknown details: {', '.join(unknown)}; use {known}.")
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key == "name":
            name = clean_text(value) if isinstance(value, str) else ""
            if not name or len(name) > 200:
                raise DeckError("invalid", "name must be 1 to 200 characters.")
            out[key] = name
        elif key == "description":
            if not isinstance(value, str) or len(written_text(value)) > MAX_DESCRIPTION:
                raise DeckError(
                    "invalid", f"description must be a string of up to {MAX_DESCRIPTION} characters."
                )
            out[key] = value if isinstance(value, QuillDoc) else plain_text(value)
        elif key == "deck_format":
            fmt = str(value or "").strip().lower()
            if fmt not in FORMAT_IDS:
                raise DeckError("invalid", f"deck_format must be one of: {', '.join(sorted(FORMAT_IDS))}.")
            out[key] = fmt
        elif key == "edh_bracket":
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5
            ):
                raise DeckError("invalid", "edh_bracket must be an integer from 1 to 5, or null to clear it.")
            out[key] = value
        elif key == "game":
            game = value.strip().lower() if isinstance(value, str) else None
            if game not in GAME_CHOICES:
                raise DeckError("invalid", f"game must be one of: {', '.join(GAME_CHOICES)}.")
            out[key] = game
        else:
            if not isinstance(value, bool):
                raise DeckError("invalid", f"{key} must be true or false.")
            out[key] = value
    return out


def _names(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or len(value) > 20 or not all(isinstance(v, str) for v in value):
        raise DeckError("invalid", f"{field} must be a list of up to 20 tag names.")
    return value


def _current_detail(deck: Deck, key: str) -> Any:
    if key == "deck_format":
        return deck.format_id
    if key == "game":
        return next((k for k, v in GAME_IDS.items() if v == deck.game), "any")
    return getattr(deck, key)


def _detail_label(key: str, value: Any) -> str:
    if key == "name":
        return f"“{value}”"
    if key in ("private", "unlisted", "theorycrafted"):
        return "yes" if value else "no"
    if key == "game":
        return GAME_LABELS.get(value, "Any")
    if value is None:
        return "none"
    return str(value)


def details_diff(deck: Deck, wanted: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    changes, rows = details_rows(deck, wanted)
    return changes, [row_line(r) for r in rows]


def details_rows(deck: Deck, wanted: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    commander = FORMAT_IDS["commander"]
    fmt_after = FORMAT_IDS[wanted["deck_format"]] if "deck_format" in wanted else deck.format_id
    if fmt_after != commander:
        if wanted.get("edh_bracket") is not None:
            raise DeckError(
                "invalid",
                "Only a Commander deck has a bracket (as on archidekt.com); set the format to "
                "commander, or leave edh_bracket out.",
            )
        if "deck_format" in wanted and deck.edh_bracket is not None:
            wanted = {**wanted, "edh_bracket": None}
    changes: dict[str, Any] = {}
    lines: list[dict[str, Any]] = []
    for key, value in wanted.items():
        new = FORMAT_IDS[value] if key == "deck_format" else value
        kept: tuple[str, int] | None = None
        if key == "description":
            current, after = rich_text(deck.description), written_text(value)
            if after.strip() == current.strip():
                continue
            if not isinstance(value, QuillDoc):
                kept = formatting.keep_formatting(deck.description, after)
                if kept is not None:
                    value = QuillDoc(kept[0])
        elif new == _current_detail(deck, key):
            continue
        changes[key] = value
        if key == "description":
            lines.append(
                _row(
                    "description",
                    before_len=len(current),
                    after_len=len(after),
                    before_text=current,
                    after_text=after,
                    **({"after_doc": kept[0], "dropped_embeds": kept[1]} if kept else {}),
                    **(
                        {"after_doc": str(value), "dropped_embeds": [], "given_doc": True}
                        if not kept and isinstance(value, QuillDoc)
                        else {}
                    ),
                    **(
                        {"formatting_lost": True, "dropped_embeds": formatting.embeds(deck.description)}
                        if not kept
                        and not isinstance(value, QuillDoc)
                        and formatting.is_formatted(deck.description)
                        else {}
                    ),
                )
            )
        elif key == "deck_format":
            before = format_label(deck.format)
            lines.append(_row("detail", field="format", before=before, after=format_label(value)))
        elif key == "edh_bracket":
            lines.append(
                _row(
                    "detail",
                    field="bracket",
                    before=_detail_label(key, deck.edh_bracket),
                    after=_detail_label(key, value),
                )
            )
        elif key in ("theorycrafted", "game"):
            lines.append(
                _row(
                    "detail",
                    field=key,
                    before=_detail_label(key, _current_detail(deck, key)),
                    after=_detail_label(key, value),
                )
            )
        else:
            lines.append(
                _row(
                    "detail",
                    field=key,
                    before=_detail_label(key, _current_detail(deck, key)),
                    after=_detail_label(key, value),
                    seen_before=visibility(bool(deck.private), bool(deck.unlisted)),
                    seen_after=visibility(
                        bool(wanted.get("private", deck.private)), bool(wanted.get("unlisted", deck.unlisted))
                    ),
                )
            )
    return changes, lines


def visibility(private: bool, unlisted: bool) -> str:
    return "private" if private else "unlisted" if unlisted else "public"


DESCRIPTION_CHANGED = (
    "The description changed on Archidekt since this was reviewed, so it would not look as reviewed."
)


def _description_doc(rows: list[dict[str, Any]] | None) -> str:
    return next((str(r.get("after_doc") or "") for r in rows or [] if r.get("kind") == "description"), "")


def _description_before(rows: list[dict[str, Any]] | None) -> str | None:
    return next(
        (str(r["before_text"]) for r in rows or [] if r.get("kind") == "description" and "before_text" in r),
        None,
    )


def _details_asked(details: dict[str, Any]) -> dict[str, Any]:
    if "description" in details:
        return {**details, "description": QuillDoc(str(details["description"] or ""))}
    return dict(details)


def stored_details(changes: dict[str, Any]) -> dict[str, Any]:
    if isinstance(changes.get("description"), QuillDoc):
        return {**changes, "description": written_text(changes["description"])}
    return changes


def snapshot_details(snapshot: Deck) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": snapshot.name,
        "description": QuillDoc(snapshot.description or ""),
        "private": bool(snapshot.private),
        "unlisted": bool(snapshot.unlisted),
        "theorycrafted": bool(snapshot.theorycrafted),
        "game": _current_detail(snapshot, "game"),
    }
    if snapshot.format_id == FORMAT_IDS["commander"]:
        out["edh_bracket"] = snapshot.edh_bracket
    if snapshot.format in FORMAT_IDS:
        out["deck_format"] = snapshot.format
    return out


CATEGORY_FLAGS = (
    ("premier", "Premier", "isPremier", False),
    ("not_in_deck", "Not in deck", "includedInDeck", True),
    ("not_in_price", "Not in price", "includedInPrice", True),
)
MAX_CATEGORY_CHANGES = 30
MAX_NEW_CATEGORIES = 100
SIZE_CATEGORY_NAMES = frozenset({"sideboard", "maybeboard"})
OPEN_TABS_NOTE = "Archidekt tabs already open on this deck show the old categories until they are reloaded."
CATEGORIES_SAVED = "Categories saved to Archidekt. A snapshot of the deck as it was before is under History."
CATEGORY_GONE = "The deck has no category “{name}”."
CATEGORY_TAKEN = "The deck already has a category named “{name}”. Pick another name."


def deletes_categories(row: dict[str, Any]) -> bool:
    changes = row.get("changes")
    if row.get("kind") != "categories" or not isinstance(changes, dict):
        return False
    return any(isinstance(p, dict) and p.get("op") == "delete" for p in changes.get("categories") or [])


def category_state(c: dict[str, Any]) -> dict[str, Any]:
    cid = c.get("id")
    return {
        "id": cid if isinstance(cid, int) and not isinstance(cid, bool) else None,
        "name": str(c.get("name") or ""),
        "isPremier": c.get("isPremier") is True,
        "includedInDeck": c.get("includedInDeck") is not False,
        "includedInPrice": c.get("includedInPrice") is not False,
    }


DEFAULT_CATEGORIES = ("Maybeboard", "Sideboard")


def category_states(deck: Deck) -> list[dict[str, Any]]:
    out = [
        category_state(c) for c in deck.categories if isinstance(c, dict) and isinstance(c.get("name"), str)
    ]
    have = {s["name"].casefold() for s in out}
    out += [
        category_state({"name": name, "includedInDeck": False, "includedInPrice": False})
        for name in DEFAULT_CATEGORIES
        if name.casefold() not in have
    ]
    return sorted(out, key=lambda s: (s["id"] or 0, s["name"]))


def _holds_commander(deck: Deck, name: str) -> bool:
    return any(name in c.categories and deck.is_commander(c) for c in deck.cards)


def _copies_in(deck: Deck, name: str) -> int:
    return sum(c.quantity for c in (*deck.cards, *deck.custom_cards) if name in c.categories)


def deck_categories(deck: Deck) -> list[dict[str, Any]]:
    out = []
    for s in category_states(deck):
        copies = _copies_in(deck, s["name"])
        out.append(
            {
                "id": s["id"],
                "name": s["name"],
                "premier": s["isPremier"],
                "not_in_deck": not s["includedInDeck"],
                "not_in_price": not s["includedInPrice"],
                "cards": copies,
                "customs": sum(c.quantity for c in deck.custom_cards if s["name"] in c.categories),
                "commander": _touches_commander(deck, s),
                "editable": True,
                "record": s["id"] is not None,
            }
        )
    return sorted(out, key=lambda c: (not c["premier"], category_sort_key(c["name"])))


def category_keys(deck: Deck) -> list[tuple[str, dict[str, Any]]]:
    out, n = [], 0
    for c in deck_categories(deck):
        if c["record"]:
            out.append((str(int(c["id"])), c))
        else:
            n += 1
            out.append((f"d{n}", c))
    return out


def _touches_commander(deck: Deck, s: dict[str, Any], new_name: str | None = None) -> bool:
    names = {s["name"].casefold(), (new_name or "").casefold()}
    return bool(s["isPremier"]) or COMMANDER.casefold() in names or _holds_commander(deck, s["name"])


def _flag_value(s: dict[str, Any], key: str) -> bool:
    _key, _label, field, inverted = next(f for f in CATEGORY_FLAGS if f[0] == key)
    return (not s[field]) if inverted else bool(s[field])


CATEGORY_ACTIONS_ALL = ("change", "create", "delete")
CATEGORY_HAS_CARDS = (
    "“{name}” still has {n} card{s}. Archidekt only deletes an empty category: pick a category to "
    "move {them} to first."
)
CATEGORY_HAS_CUSTOMS = (
    "“{name}” still has your custom card{s} {cards}, so it can't be deleted. Move {them} to another "
    "category first, then delete “{name}”."
)
CATEGORY_NO_RECORD = "“{name}” has no record on Archidekt yet, so there is nothing to delete."


def _category_name(i: int, raw: Any) -> str:
    new = clean_text(str(raw or ""))
    if not new or len(new) > MAX_CATEGORY:
        raise DeckError("invalid", f"Change {i}: a category name is 1 to {MAX_CATEGORY} characters.")
    if "," in new:
        raise DeckError("invalid", f"Change {i}: a category name can't have a comma.")
    return new


def parse_category_changes(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        raise DeckError("invalid", "changes must be a non-empty list of category changes.")
    if len(raw) > MAX_CATEGORY_CHANGES:
        raise DeckError("invalid", f"At most {MAX_CATEGORY_CHANGES} categories can change at once.")
    out = []
    flag_keys = [f[0] for f in CATEGORY_FLAGS]
    allowed = {
        "change": {"action", "category", "id", "rename_to", *flag_keys},
        "create": {"action", "category", *flag_keys},
        "delete": {"action", "category", "id", "move_cards_to", "no_category"},
    }
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise DeckError("invalid", f"Change {i}: each change is an object.")
        action = str(item.get("action") or "change").strip().lower()
        if action not in CATEGORY_ACTIONS_ALL:
            raise DeckError("invalid", f"Change {i}: action must be change, create or delete.")
        unknown = {k for k, v in item.items() if v is not None} - allowed[action]
        if unknown:
            raise DeckError("invalid", f"Change {i}: unknown field {sorted(unknown)[0]} for {action}.")
        cid = item.get("id")
        if cid is not None and (isinstance(cid, bool) or not isinstance(cid, int)):
            raise DeckError("invalid", f"Change {i}: id must be a whole number.")
        name = clean_text(str(item.get("category") or ""))
        entry: dict[str, Any] = {"action": action, "id": cid, "category": name}
        if action == "create":
            entry["category"] = _category_name(i, item.get("category"))
        elif cid is None and not name:
            raise DeckError("invalid", f"Change {i}: name the category to {action}.")
        if action == "change" and item.get("rename_to") is not None:
            entry["rename_to"] = _category_name(i, item["rename_to"])
        if action == "delete" and item.get("move_cards_to") is not None:
            entry["move_cards_to"] = _category_name(i, item["move_cards_to"])
        if action == "delete" and item.get("no_category"):
            if not isinstance(item["no_category"], bool):
                raise DeckError("invalid", f"Change {i}: no_category must be true or false.")
            if entry.get("move_cards_to"):
                raise DeckError("invalid", f"Change {i}: no_category and move_cards_to together.")
            entry["no_category"] = True
        for key in flag_keys if action != "delete" else ():
            if key in item and item[key] is not None:
                if not isinstance(item[key], bool):
                    raise DeckError("invalid", f"Change {i}: {key} must be true or false.")
                entry[key] = item[key]
        out.append(entry)
    return out


def unused_category_changes(deck: Deck, limit: int | None = None) -> list[dict[str, Any]]:
    return [
        {"action": "delete", "id": c["id"], "category": c["name"]}
        for c in deck_categories(deck)
        if c["id"] is not None and not c["cards"]
    ][:limit]


def _find_category(states: list[dict[str, Any]], w: dict[str, Any]) -> dict[str, Any] | None:
    if w.get("id") is not None:
        return next((x for x in states if x["id"] == w["id"]), None)
    return next((x for x in states if x["name"] == w["category"]), None) or next(
        (x for x in states if x["name"].casefold() == w["category"].casefold()), None
    )


def _flag_rows(row: dict[str, Any], was: dict[str, Any] | None, to: dict[str, Any]) -> None:
    for key, _label, _field, _inv in CATEGORY_FLAGS:
        after = _flag_value(to, key)
        if was is None:
            if after:
                row[f"{key}_after"] = True
            continue
        before = _flag_value(was, key)
        if before != after:
            row[f"{key}_before"], row[f"{key}_after"] = before, after


def _filed_in(deck: Deck, category: str) -> list[DeckCard]:
    return [c for c in deck.cards if category in c.categories]


def category_change_rows(
    deck: Deck, wanted: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    states = category_states(deck)
    plan: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen: set[Any] = set()
    final_names: dict[Any, str] = {}
    deleted: set[int] = set()
    for w in wanted:
        if w.get("action") == "create":
            continue
        s = _find_category(states, w)
        if s is None:
            raise DeckError("invalid", CATEGORY_GONE.format(name=w.get("category") or w.get("id")))
        key = s["id"] if s["id"] is not None else "name:" + s["name"].casefold()
        if key in seen:
            raise DeckError("invalid", f"“{s['name']}” is listed twice. Name each category once.")
        seen.add(key)
        if w.get("action") == "delete" and s["id"] is not None:
            deleted.add(s["id"])
    taken = {x["name"].casefold() for x in states}
    new_names: set[str] = set()

    def claim(name: str, own: dict[str, Any], counted: bool) -> None:
        others = {
            x["name"].casefold()
            for x in states
            if x is not own
            and (x["id"] is not None or (counted and x["name"] == "Sideboard") or _copies_in(deck, x["name"]))
        }
        if name.casefold() in others or name.casefold() in new_names:
            raise DeckError("invalid", CATEGORY_TAKEN.format(name=name))
        new_names.add(name.casefold())

    creates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    updates: list[tuple[dict[str, Any], dict[str, Any]]] = []
    deletes: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for w in wanted:
        action = w.get("action") or "change"
        if action == "create":
            name = w["category"]
            record_less = next(
                (x for x in states if x["id"] is None and x["name"].casefold() == name.casefold()), None
            )
            if record_less is not None and record_less["name"].casefold() not in new_names:
                flags = {key: False for key, _label, _field, _inv in CATEGORY_FLAGS}
                w = {**flags, **w, "action": "change", "category": record_less["name"]}
                updates.append((w, record_less))
                new_names.add(name.casefold())
                continue
            if name.casefold() in taken or name.casefold() in new_names:
                raise DeckError("invalid", CATEGORY_TAKEN.format(name=name))
            new_names.add(name.casefold())
            creates.append((w, {}))
            final_names["new:" + name.casefold()] = name
            continue
        s = _find_category(states, w)
        assert s is not None
        if action == "delete":
            if s["id"] is None:
                raise DeckError("invalid", CATEGORY_NO_RECORD.format(name=s["name"]))
            deletes.append((w, s))
        else:
            if w.get("rename_to") and w["rename_to"] != s["name"]:
                claim(w["rename_to"], s, not w.get("not_in_deck", not s["includedInDeck"]))
                final_names[s["id"] if s["id"] is not None else "name:" + s["name"]] = w["rename_to"]
            updates.append((w, s))

    for w, _ in creates:
        to = {
            "id": None,
            "name": w["category"],
            "isPremier": False,
            "includedInDeck": True,
            "includedInPrice": True,
        }
        for key, _label, field, inverted in CATEGORY_FLAGS:
            if key in w:
                to[field] = (not w[key]) if inverted else w[key]
        plan.append({"op": "create", "id": None, "was": None, "to": to})
        row = _row(
            "deck_category",
            name=to["name"],
            create=True,
            commander=(to["isPremier"] or to["name"].casefold() == COMMANDER.casefold()) or None,
            counts=(to["name"].casefold() in SIZE_CATEGORY_NAMES) or None,
        )
        _flag_rows(row, None, to)
        rows.append(row)

    for w, s in updates:
        to = dict(s)
        new = w.get("rename_to")
        if new and new != s["name"]:
            to["name"] = new
        for key, _label, field, inverted in CATEGORY_FLAGS:
            if key in w:
                to[field] = (not w[key]) if inverted else w[key]
        record = s["id"] is None
        if to == s:
            continue
        copies = _copies_in(deck, s["name"])
        names = {s["name"].casefold(), to["name"].casefold()}
        if record:
            plan.append({"op": "create", "id": None, "was": s, "to": {**to, "name": s["name"]}})
            if to["name"] != s["name"]:
                plan.append({"op": "update", "id": None, "was": {**to, "name": s["name"]}, "to": to})
        else:
            plan.append({"op": "update", "id": s["id"], "was": s, "to": to})
        row = _row(
            "deck_category",
            id=s["id"],
            name=s["name"],
            rename_to=to["name"] if to["name"] != s["name"] else None,
            cards=copies,
            record=record or None,
            commander=_touches_commander(deck, s, to["name"]) or None,
            counts=(bool(names & SIZE_CATEGORY_NAMES) and to["name"] != s["name"]) or None,
        )
        _flag_rows(row, s, to)
        rows.append(row)

    by_name = {x["name"].casefold(): x for x in states}
    renamed = {p["was"]["name"]: p["to"]["name"] for p in plan if p["op"] == "update"}
    created = {p["to"]["name"].casefold(): p["to"] for p in plan if p["op"] == "create" and p["was"] is None}
    goes_to: dict[str, str | None] = {}
    targets: dict[str, dict[str, Any] | None] = {}
    for w, s in deletes:
        customs = list(dict.fromkeys(c.name for c in deck.custom_cards if s["name"] in c.categories))
        if customs:
            raise DeckError(
                "invalid",
                CATEGORY_HAS_CUSTOMS.format(
                    name=s["name"],
                    cards=_quoted_few(customs),
                    s="s" if len(customs) != 1 else "",
                    them="them" if len(customs) != 1 else "it",
                ),
            )
        filed = _filed_in(deck, s["name"])
        copies = sum(c.quantity for c in filed)
        move_to: str | None = None
        target_state: dict[str, Any] | None = None
        no_category = bool(w.get("no_category"))
        if w.get("move_cards_to"):
            want = w["move_cards_to"]
            target_state = by_name.get(want.casefold()) or created.get(want.casefold())
            if target_state is None:
                raise DeckError("invalid", CATEGORY_GONE.format(name=want))
            if target_state.get("id") is not None and target_state["id"] == s["id"]:
                raise DeckError(
                    "invalid", f"“{s['name']}” can't move its cards to itself. Pick another category."
                )
            if target_state.get("id") in deleted:
                raise DeckError(
                    "invalid",
                    f"“{target_state['name']}” is deleted by this change too, so “{s['name']}” can't move "
                    "its cards there. Pick a category that stays.",
                )
            tid = target_state.get("id")
            move_to = final_names.get(tid if tid is not None else "name:" + target_state["name"]) or (
                final_names.get("new:" + target_state["name"].casefold()) or target_state["name"]
            )
        if filed and move_to is None and not no_category:
            n = copies
            raise DeckError(
                "invalid",
                CATEGORY_HAS_CARDS.format(
                    name=s["name"], n=n, s="s" if n != 1 else "", them="them" if n != 1 else "it"
                ),
                category=s["name"],
                cards=n,
            )
        goes_to[s["name"]], targets[s["name"]] = move_to, target_state
    moved: set[int] = set()
    gone_names = {s["name"] for _w, s in deletes}
    counted = {
        x["name"]: x["includedInDeck"]
        for x in states
        if x["id"] is not None and x["name"] not in gone_names | renamed.keys()
    }
    counted |= {p["to"]["name"]: p["to"]["includedInDeck"] for p in plan}
    kept_out = {"Sideboard", *(name for name, counts in counted.items() if counts is False)}
    for w, s in deletes:
        filed = _filed_in(deck, s["name"])
        copies = sum(c.quantity for c in filed)
        move_to, target_state = goes_to[s["name"]], targets[s["name"]]
        no_category = bool(w.get("no_category"))
        moves: list[dict[str, Any]] = []
        places = {"stays": 0, "stays_out": 0, "joins": 0, "leaves": 0}
        counts = s["name"].casefold() in SIZE_CATEGORY_NAMES
        for c in filed:
            if c.relation_id is None:
                raise DeckError("contract", f"Archidekt did not number the deck rows of “{c.name}”.")
            if c.relation_id not in moved:
                moved.add(c.relation_id)
                new_cats = [goes_to[x] if x in goes_to else renamed.get(x, x) for x in c.categories]
                to_cats = list(dict.fromkeys(x for x in new_cats if x))
                moves.append(
                    {
                        "relation_id": c.relation_id,
                        "name": c.name,
                        "from": list(c.categories),
                        "to": to_cats,
                    }
                )
                was_in, now_in = deck.in_deck(c), not to_cats or to_cats[0] not in kept_out
                if was_in == now_in:
                    places["stays" if now_in else "stays_out"] += c.quantity
                else:
                    places["joins" if now_in else "leaves"] += c.quantity
                    counts = True
            else:
                places["stays" if deck.in_deck(c) else "stays_out"] += c.quantity
            if c.categories and c.categories[0] == s["name"]:
                t_in = (target_state or {}).get("includedInDeck", True) is not False
                if (
                    t_in != s["includedInDeck"]
                    or {
                        s["name"].casefold(),
                        str(move_to).casefold(),
                    }
                    & SIZE_CATEGORY_NAMES
                ):
                    counts = True
        plan.append({"op": "delete", "id": s["id"], "was": s, "move_to": move_to, "moves": moves})
        rows.append(
            _row(
                "deck_category",
                id=s["id"],
                name=s["name"],
                delete=True,
                cards=copies,
                move_to=move_to,
                no_category=(no_category and bool(filed)) or None,
                joins_deck=places["joins"] == copies or places["joins"] or None,
                leaves_deck=places["leaves"] or None,
                stays_out=places["stays_out"] or None,
                commander=_touches_commander(deck, s)
                or bool(
                    filed
                    and target_state
                    and (target_state.get("isPremier") or str(move_to).casefold() == COMMANDER.casefold())
                )
                or None,
                counts=counts or None,
            )
        )
    if not plan:
        raise DeckError("invalid", "The deck's categories are already this way; nothing would change.")
    return plan, rows


def _places_said(r: dict[str, Any], n: int) -> list[tuple[int, str]]:
    joins = n if r.get("joins_deck") is True else int(r.get("joins_deck") or 0)
    leaves, out = int(r.get("leaves_deck") or 0), int(r.get("stays_out") or 0)
    places = ((n - joins - leaves - out, "stay in"), (out, "stay out of"), (joins, "join"), (leaves, "leave"))
    said = []
    for k, words in places:
        verb, *more = words.split()
        if k > 0:
            said.append((k, " ".join([verb + ("s" if k == 1 else ""), *more, "the deck"])))
    return said


def category_line(r: dict[str, Any]) -> str:
    name = r.get("name", "")
    flags = [
        f"{label} {'on' if r[f'{key}_after'] else 'off'}"
        for key, label, _field, _inv in CATEGORY_FLAGS
        if f"{key}_after" in r
    ]
    if r.get("delete"):
        n = int(r.get("cards") or 0)
        its = f"its {n} card{'s' if n != 1 else ''}"
        places = _places_said(r, n)
        if n and r.get("move_to"):
            said = [x for x in places if not x[1].startswith("stay")]
            move = f": {its} move{'s' if n == 1 else ''} to “{r['move_to']}” first"
            if len(places) == 1:
                move += "".join(f" and {words}" for _n, words in said)
            else:
                move += "".join(f"; {k} card{'s' if k != 1 else ''} {words}" for k, words in said)
        elif n and r.get("no_category"):
            if len(places) == 1:
                move = f": {its} {places[0][1]} without this category"
            else:
                move = f": {its} lose this category; " + ", ".join(f"{k} {words}" for k, words in places)
        else:
            move = ""
        why = " (added since the snapshot)" if r.get("since") else ""
        return f"Delete category “{name}”{why}{move}."
    if r.get("create"):
        why = " (deleted since the snapshot)" if r.get("since") else ""
        return f"New category “{name}”{why}" + (": " + ", ".join(flags) if flags else "") + "."
    bits = []
    if r.get("rename_to"):
        n = int(r.get("cards") or 0)
        cards = f" (its {n} card{'s go' if n != 1 else ' goes'} with it)" if n else ""
        bits.append(f"rename to “{r['rename_to']}”{cards}")
    bits += flags
    if not bits and r.get("record"):
        return f"Category “{name}” is kept on the deck again, as it was in the snapshot."
    return f"Category “{name}”: " + ", ".join(bits) + "."


def category_restore_plan(snapshot: Deck, current: Deck) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    now = {s["id"]: s for s in category_states(current) if s["id"] is not None}
    now_names = {s["name"].casefold(): s for s in category_states(current)}
    bodies: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    recorded: set[int] = set()
    snap_names: set[str] = set()
    for c in snapshot.categories:
        if not isinstance(c, dict) or not isinstance(c.get("name"), str):
            continue
        was = category_state(c)
        snap_names.add(was["name"].casefold())
        if was["id"] is None:
            continue
        recorded.add(was["id"])
        cur = now.get(was["id"])
        if cur is None:
            same = now_names.get(was["name"].casefold())
            if "includedInPrice" not in c:
                was["includedInPrice"] = was["includedInDeck"]
            if same is not None:
                cur = same
                was = {**was, "id": same["id"], "name": same["name"]}
                if same["id"] is None:
                    body = {"op": "create", **{k: v for k, v in was.items() if k != "id"}, "id": None}
                    bodies.append(body)
                    row = _row("deck_category", name=same["name"], record=True, cards=None)
                    _flag_rows(row, same, was)
                    rows.append(row)
                    continue
            else:
                bodies.append({"op": "create", **{k: v for k, v in was.items() if k != "id"}, "id": None})
                row = _row(
                    "deck_category",
                    name=was["name"],
                    create=True,
                    since=True,
                    commander=(was["isPremier"] or was["name"].casefold() == COMMANDER.casefold()) or None,
                )
                _flag_rows(row, None, was)
                rows.append(row)
                continue
        if "includedInPrice" not in c:
            was["includedInPrice"] = cur["includedInPrice"]
        if was == cur:
            continue
        if was["name"] != cur["name"] and any(
            x["id"] != cur["id"] and x["name"].casefold() == was["name"].casefold() for x in now.values()
        ):
            raise DeckError(
                "invalid",
                f"The category “{cur['name']}” can't get its name “{was['name']}” back: another "
                f"category on the deck has that name now. Rename or delete “{was['name']}” first.",
            )
        bodies.append(dict(was))
        row = _row(
            "deck_category",
            id=cur["id"],
            name=cur["name"],
            rename_to=was["name"] if was["name"] != cur["name"] else None,
            cards=_copies_in(current, cur["name"]),
            commander=_touches_commander(current, cur, was["name"]) or None,
        )
        _flag_rows(row, cur, was)
        rows.append(row)
    if recorded:
        back = {b["name"].casefold() for b in bodies}
        filed = {
            x.casefold()
            for c in (*snapshot.cards, *snapshot.custom_cards, *current.custom_cards)
            for x in c.categories
        }
        for cur in category_states(current):
            if (
                cur["id"] is None
                or cur["id"] in recorded
                or cur["name"].casefold() in snap_names
                or cur["name"].casefold() in back
                or cur["name"].casefold() in filed
            ):
                continue
            bodies.append({"op": "delete", "id": cur["id"], "name": cur["name"], "after_cards": True})
            rows.append(
                _row(
                    "deck_category",
                    id=cur["id"],
                    name=cur["name"],
                    delete=True,
                    since=True,
                    commander=_touches_commander(current, cur) or None,
                )
            )
    return bodies, rows


def deck_with_categories(deck: Deck, bodies: list[dict[str, Any]]) -> Deck:
    raw = json.loads(json.dumps(deck.raw))
    by_id = {b["id"]: b for b in bodies if b.get("op", "update") == "update"}
    renames: dict[str, str] = {}
    cats = raw.get("categories") or []
    for c in cats:
        b = by_id.get(c.get("id")) if isinstance(c, dict) else None
        if b is None:
            continue
        if c.get("name") != b["name"]:
            renames[str(c.get("name"))] = b["name"]
        c.update({k: b[k] for k in ("name", "isPremier", "includedInDeck", "includedInPrice")})
    for b in bodies:
        if b.get("op") == "create":
            hit = next((c for c in cats if isinstance(c, dict) and c.get("name") == b["name"]), None)
            if hit is None:
                hit = {"name": b["name"]}
                cats.append(hit)
            hit.update({k: b[k] for k in ("isPremier", "includedInDeck", "includedInPrice")})
    raw["categories"] = cats
    for row in raw.get("cards") or []:
        if isinstance(row, dict) and isinstance(row.get("categories"), list):
            row["categories"] = [renames.get(x, x) if isinstance(x, str) else x for x in row["categories"]]
    return parse_deck(raw)


def _name_of_category(deck: Deck, category_id: Any) -> str | None:
    return next((s["name"] for s in category_states(deck) if s["id"] == category_id), None)


def _category_in_use(deck: Deck, category_id: Any) -> bool:
    name = _name_of_category(deck, category_id)
    return name is not None and any(name in c.categories for c in deck.cards)


def category_mismatches(before: Deck, plan: list[dict[str, Any]], after: Deck) -> list[str]:
    now = {s["id"]: s for s in category_states(after) if s["id"] is not None}
    named = {s["name"]: s for s in category_states(after)}
    rows_after = {c.relation_id: c for c in after.cards if c.relation_id is not None}
    out: list[str] = []
    counts: dict[str, int] = {}
    first: dict[str, str] = {}
    for s in category_states(after):
        key = s["name"].casefold()
        counts[key] = counts.get(key, 0) + 1
        first.setdefault(key, s["name"])
    touched = {str((p.get("to") or p.get("was") or {}).get("name", "")).casefold() for p in plan}
    out += [f"“{first[k]}” (on the deck twice)" for k in sorted(touched) if counts.get(k, 0) > 1]
    renamed_new = {
        p["was"]["name"]
        for p in plan
        if p.get("op", "update") == "update" and (p.get("id") is None or p.get("made"))
    }
    for p in plan:
        op = p.get("op", "update")
        if op == "create" and p["to"]["name"] in renamed_new:
            continue
        if op == "delete":
            if p["id"] in now:
                out.append(f"“{p['was']['name']}” (still there)")
            stuck = [
                m["name"]
                for m in p.get("moves") or []
                if m["relation_id"] in rows_after
                and category_key(rows_after[m["relation_id"]].categories) != category_key(m["to"])
            ]
            if stuck:
                out.append(f"“{p['was']['name']}” (cards that did not move: {', '.join(sorted(set(stuck)))})")
            continue
        want = p["to"]
        got = named.get(want["name"]) if op == "create" or p.get("id") is None else now.get(p["id"])
        if got is None:
            out.append(f"“{want['name']}” (category not found)")
            continue
        wrong = [
            label for key, label, _f, _i in CATEGORY_FLAGS if _flag_value(got, key) != _flag_value(want, key)
        ]
        if got["name"] != want["name"]:
            wrong.insert(0, "name")
        old = (p.get("was") or {}).get("name", want["name"])
        if old != want["name"]:
            stuck = [
                c.name
                for c in before.cards
                if old in c.categories
                and c.relation_id in rows_after
                and want["name"] not in rows_after[c.relation_id].categories
            ]
            if stuck:
                wrong.append(f"cards that did not follow: {', '.join(sorted(set(stuck)))}")
        if wrong:
            out.append(f"“{want['name']}” ({'; '.join(wrong)})")
    return out


def details_payload(changes: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in changes.items():
        if key == "deck_format":
            value = FORMAT_IDS[value]
        elif key == "game":
            value = GAME_IDS.get(value)
        out[DETAIL_FIELDS[key]] = value
    return out


def _new_deck_printing_mismatches(
    verified: Deck, cards: list[dict[str, Any]], entries: list[dict[str, Any]]
) -> list[str]:
    want: dict[tuple[int, str], int] = {}
    names: dict[tuple[int, str], str] = {}
    for c, e in zip(cards, entries, strict=True):
        key = (int(e["cardid"]), str(e["modifications"].get("modifier") or "Normal"))
        want[key] = want.get(key, 0) + int(e["modifications"]["quantity"])
        names.setdefault(key, str(c["name"]))
    got: dict[tuple[int, str], int] = {}
    for vc in verified.cards:
        if vc.card_id is None:
            continue
        key = (int(vc.card_id), vc.modifier or "Normal")
        got[key] = got.get(key, 0) + vc.quantity
    out: list[str] = []
    for key, qty in want.items():
        if got.get(key, 0) != qty:
            label = f"{names[key]} (printing or finish)"
            if label not in out:
                out.append(label)
    want_tags: dict[tuple[int, tuple[str, str]], int] = {}
    tag_names: dict[int, str] = {}
    for c, e in zip(cards, entries, strict=True):
        key = (int(e["cardid"]), _tag_key(c.get("label") or ""))
        want_tags[key] = want_tags.get(key, 0) + int(e["modifications"]["quantity"])
        tag_names.setdefault(int(e["cardid"]), str(c["name"]))
    got_tags: dict[tuple[int, tuple[str, str]], int] = {}
    for vc in verified.cards:
        if vc.card_id is not None and int(vc.card_id) in tag_names:
            key = (int(vc.card_id), _tag_key(vc.label))
            got_tags[key] = got_tags.get(key, 0) + vc.quantity
    for key in sorted(set(want_tags) | set(got_tags)):
        if want_tags.get(key, 0) != got_tags.get(key, 0):
            label = f"{tag_names[key[0]]} (label)"
            if label not in out:
                out.append(label)
    return out


def _tag_key(label: str) -> tuple[str, str]:
    name, colour = split_label(label)
    return (name, colour) if name or colour not in ("", DEFAULT_LABEL_COLOUR) else ("", "")


def _new_printing_key(spec: dict[str, Any]) -> tuple[str, str, int]:
    return str(spec.get("zone") or "main"), str(spec["name"]).lower(), int(spec["cardid"])


def _new_printing_shown(verified: Deck, specs: list[dict[str, Any]]) -> bool:
    zone, name, cardid = _new_printing_key(specs[0])
    changed = {rid for spec in specs for rid in spec.get("relation_ids", [])}
    others = {rid for spec in specs for rid in spec.get("other_ids", [])} - changed
    pool = verified.side_cards if zone == "side" else verified.main_cards
    rows = [c for c in pool if c.name.lower() == name and c.card_id == cardid and c.relation_id not in others]
    finishes: Counter[Any] = Counter()
    filed: Counter[tuple[str, ...]] = Counter()
    for spec in specs:
        finishes.update(spec.get("modifiers", {spec.get("modifier"): int(spec["quantity"])}))
        for r in spec.get("rows", []):
            filed[category_key(r["categories"])] += r["quantity"]
    got_finishes: Counter[Any] = Counter()
    got_filed: Counter[tuple[str, ...]] = Counter()
    for c in rows:
        got_finishes[c.modifier or "Normal"] += c.quantity
        got_filed[category_key(c.categories)] += c.quantity
    return got_finishes == finishes and (got_filed == filed or not filed)


def _printing_mismatches(verified: Deck, specs: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    together: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    for spec in specs:
        if spec.get("cardid") is not None:
            together.setdefault(_new_printing_key(spec), []).append(spec)
    for spec in specs:
        pool = verified.side_cards if spec.get("zone") == "side" else verified.main_cards
        rows = [c for c in pool if c.name.lower() == spec["name"].lower()]
        mine = [c for c in rows if c.relation_id in spec.get("relation_ids", [])] or rows
        switch = next((k for _f, k, _a, _w in SWITCHES.values() if k in spec), None)
        if switch is not None:
            if not mine or not all(bool(getattr(c, switch)) == spec[switch] for c in mine):
                out.append(spec["name"])
            continue
        if "mana_value" in spec:
            if not mine or not all(_same_mana_value(c.custom_cmc, spec["mana_value"]) for c in mine):
                out.append(spec["name"])
            continue
        if "label" in spec:
            if not mine or not all(_same_label(c.label, spec["label"]) for c in mine):
                out.append(spec["name"])
            continue
        if spec.get("cardid") is not None:
            group = together.pop(_new_printing_key(spec), None)
            ok = group is None or _new_printing_shown(verified, group)
        else:
            ok = bool(mine) and all((c.modifier or "Normal") == spec["modifier"] for c in mine)
        if not ok:
            out.append(spec["name"])
    return out


def _count_of(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _shown_folders(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in info["folders"] if f["depth"] > 0 and not f.get("backup")]


def _no_such_folder(info: dict[str, Any], name: Any, *, several: bool = False) -> DeckError:
    names = ", ".join(sorted({f["name"] for f in _shown_folders(info)})[:30])
    what = "More than one folder" if several else "No folder"
    return DeckError("invalid", f"{what} is called “{name}”. Your folders: {names}.")


def _category_mismatches(verified: Deck, want: dict[int, list[str]]) -> list[str]:
    rows = {c.relation_id: c for c in verified.cards if c.relation_id is not None}
    out = set()
    for rel, cats in want.items():
        row = rows.get(rel)
        if row is None or category_key(row.categories) != category_key(cats):
            out.add(row.name if row else f"deck row {rel}")
    return sorted(out)


def _same_account(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("archidekt_user_id") and b.get("archidekt_user_id"):
        return str(a["archidekt_user_id"]) == str(b["archidekt_user_id"])
    return str(a.get("archidekt_username") or "").lower() == str(b.get("archidekt_username") or "").lower()


def owns_deck(deck: Deck, link: dict[str, Any]) -> bool | None:
    if not deck.owner and not deck.owner_id:
        return None
    return _owned_by(
        {"id": deck.owner_id, "username": deck.owner},
        str(link.get("archidekt_username") or ""),
        str(link.get("archidekt_user_id") or "") or None,
    )


def _db_locked(exc: BaseException) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc)


def _sent(progress: dict[str, Any]) -> dict[str, Any]:
    return {k: progress[k] for k in ("sent_entries", "of_entries", "snapshot_id", "deck_id") if k in progress}


TRY_AGAIN_KINDS = frozenset({"unavailable", "unreachable", "temporarily_unavailable", "busy", "owner_budget"})
TRY_AGAIN_NOTE = "Nothing was changed on Archidekt. The change is waiting again, so you can press Try again."


def try_again_step(*, on_card: bool) -> str:
    where = "its card or review page" if on_card else "its review page"
    return (
        f"Applying stopped: {outage('stopped')} The change is waiting again: tell the user they can press "
        f"Try again on {where}. Don't retry it yourself."
    )


NOTHING_WRITTEN = frozenset(
    {"invalid", "forbidden", "not_found", "not_linked", "writes_disabled", "rate_limited", "stale"}
)


class _StepTimes:
    def __init__(self) -> None:
        self.started = time.monotonic()
        self.steps: dict[str, float] = {}
        self.waited = 0.0

    @asynccontextmanager
    async def step(self, name: str) -> AsyncIterator[None]:
        began, wait0 = time.monotonic(), pacer_time.get()
        try:
            yield
        finally:
            self.steps[name] = round(self.steps.get(name, 0.0) + time.monotonic() - began, 1)
            self.waited += pacer_time.get() - wait0

    def result(self) -> dict[str, float]:
        return {
            **self.steps,
            "total": round(time.monotonic() - self.started, 1),
            "waiting_for_a_turn": round(self.waited, 1),
        }


async def settled(
    read: Callable[[], Awaitable[T]], wrong: Callable[[T], Any], *, new: bool = False, unsure: bool = False
) -> T:
    first: list[T] = []
    try:
        first.append(await read())
    except DeckError as exc:
        if not new or exc.kind != "not_found":
            raise
    if first and not wrong(first[0]):
        return first[0]
    await asyncio.sleep(EDIT_REREAD_DELAY)
    try:
        return await read()
    except DeckError:
        if unsure or not first:
            raise
        return first[0]


@contextlib.contextmanager
def _naming_saved_categories(progress: dict[str, Any]) -> Iterator[None]:
    try:
        yield
    except DeckError as exc:
        if not (saved := progress.get("categories_saved")):
            raise
        done = ", ".join(f"“{n}”" for n in saved)
        raise DeckError(
            exc.kind, f"{_sentence(exc)} Categories saved before it stopped: {done}.", **exc.extra
        ) from exc


async def _writing(progress: dict[str, Any] | None, work: Awaitable[Any]) -> Any:
    if progress is None:
        return await work
    try:
        out = await work
    except DeckError as exc:
        if exc.kind not in NOTHING_WRITTEN and exc.sent:
            progress["deck_written"] = True
            if answer_lost(exc):
                progress["answer_lost"] = True
        raise
    progress["deck_written"] = True
    return out


def may_have_landed(exc: DeckError) -> bool:
    return exc.kind not in NOTHING_WRITTEN and answer_lost(exc)


async def _unless_unanswered(work: Awaitable[Any]) -> DeckError | None:
    try:
        await work
    except DeckError as exc:
        if not may_have_landed(exc):
            raise
        return exc
    return None


async def _read_after(read: Awaitable[Deck], unanswered: DeckError | None) -> Deck:
    if unanswered is None:
        return await read
    try:
        return await read
    except DeckError:
        raise unanswered from None


def _link_identity(link: dict[str, Any]) -> tuple[Any, ...]:
    return (link.get("created_at"), link.get("archidekt_user_id"), link.get("archidekt_username"))


def _iso_time(value: str) -> float | None:
    try:
        when = datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if when.tzinfo is None:
        return None
    return when.timestamp()


def backup_shared_note(made_at: int, *, recent: bool) -> str:
    when = short_time(made_at)
    why = "made less than 15 minutes before this edit" if recent else "the deck hasn't changed since then"
    return f"No new backup copy: this edit shares the one made {when} ({why})."


def _content_key(deck: Deck) -> str:
    details = {key: _current_detail(deck, key) for key in DETAIL_FIELDS}
    customs = sorted(
        json.dumps([c.relation_id, c.custom_card_id, {**custom_row_add(c), "patchId": ""}], sort_keys=True)
        for c in deck.custom_cards
    )
    kept = {"rows": deck.rows_fingerprint(), "details": details, "customs": customs}
    blob = json.dumps(kept, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def _backup_as_made(copy: Deck, job: dict[str, Any]) -> bool:
    expect = job.get("expect")
    if not isinstance(expect, dict):
        return False
    updated = _iso_time(copy.updated_at)
    created = _iso_time(copy.created_at)
    within = expect.get("written_within")
    return (
        str(copy.parent_folder) == str(expect.get("folder_id"))
        and copy.name == expect.get("name")
        and same_rich_text(copy.description, str(expect.get("description") or ""))
        and updated is not None
        and created is not None
        and isinstance(within, int)
        and not isinstance(within, bool)
        and within >= 0
        and updated <= created + within + BACKUP_UNCHANGED_SLACK
    )


def undo_warning(later: int, outside: bool) -> str:
    if later:
        word = "change" if later == 1 else "changes"
        return f"This also reverts {later} later {word} to this deck."
    if outside:
        return "This also reverts the edits made to this deck on Archidekt since."
    return ""


def _renames(bodies: list[dict[str, Any]], was: list[dict[str, Any]]) -> dict[str, str]:
    names = {s["id"]: s["name"] for s in was if s.get("id") is not None}
    out = {}
    for b in bodies:
        old = names.get(b.get("id"))
        if old is not None and old != b.get("name"):
            out[old] = str(b.get("name"))
    return out


def needs_look_error(reason: str | None) -> DeckError:
    from . import recheck

    step = (
        "Nothing was sent again. The change is still waiting, marked Needs a look."
        if reason == recheck.REASON_ARRIVED
        else "Nothing was sent to Archidekt. The change is still waiting, marked Needs a look: it can't be "
        "applied as it is. Amend it to fit the deck now, or reject it."
    )
    exc = DeckError(
        "stale",
        f"Not applied: {recheck.reason_text(reason or recheck.REASON_CHANGED)} {step}",
        state="pending",
        status="needs_look",
    )
    exc.recheck_reason = reason or recheck.REASON_CHANGED
    return exc


def changed_anything(progress: dict[str, Any]) -> bool:
    return _changed_anything(progress)


def may_have_changed(result: dict[str, Any]) -> bool:
    return bool(
        result.get("sent_entries")
        or result.get("deck_id")
        or result.get("answer_lost")
        or result.get("categories_saved")
        or result.get("done")
        or result.get("error") == "verify_mismatch"
        or interrupted_outcome(result) in ("may", "all", "part")
    )


def interrupted_outcome(result: dict[str, Any]) -> str:
    if result.get("error") != "interrupted":
        return ""
    read = result.get("read_back")
    if read in ("all", "part", "none"):
        return str(read)
    return "nothing" if result.get("writes_started") is False else "may"


def _changed_anything(progress: dict[str, Any]) -> bool:
    return bool(progress.get("sent_entries") or progress.get("deck_id") or progress.get("deck_written"))


def _sentence(exc: Exception) -> str:
    text = str(exc).rstrip()
    return text if not text or text[-1] in ".!?" else text + "."


def _rate_limited_note(
    progress: dict[str, Any], *, pending: bool = False, collection: bool = False, clone: bool = False
) -> str:
    if clone and progress.get("deck_id"):
        return _partial_note(progress, clone=True)
    if progress.get("sent_entries") or progress.get("deck_id"):
        note = _partial_note(progress, collection=collection)
        return f"{note} Try the rest again later with a new proposal."
    if progress.get("deck_written"):
        where = "your binder" if collection else "the deck"
        return (
            f"Part of this change had already reached Archidekt, so check {where}. Try the rest again "
            "later with a new proposal."
        )
    kept = f" {progress['backup_note']}" if progress.get("backup_note") else ""
    if pending:
        return (
            f"Nothing was changed on Archidekt.{kept} The proposal is still pending, so it can be "
            "approved again later."
        )
    return f"Nothing was changed on Archidekt.{kept} Try again later with a new proposal."


def next_tag_position(positions: list[Any]) -> str:
    parsed: list[tuple[str, int]] = []
    for p in positions:
        m = re.fullmatch(r"([0-9A-Za-z])-(\d{1,7})", str(p or ""))
        if m:
            parsed.append((m.group(1).upper(), int(m.group(2))))
    if not parsed:
        return "M-500000" if not positions else f"M-{500000 + 10000 * len(positions)}"
    letter, number = max(parsed)
    if number + 10000 < 1000000:
        return f"{letter}-{number + 10000}"
    if letter == "9":
        return "A-0"
    if letter == "Z":
        return f"Z-{min(999999, (number + 1000000) // 2)}"
    return f"{chr(ord(letter) + 1)}-0"


def _cover_is(deck: Deck, uid: str) -> bool:
    chosen = str(deck.raw.get("customFeatured") or "").lower()
    return uid in chosen if uid else not chosen


def _progress_view(progress: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "resolved_cards",
        "of_cards",
        "sent_entries",
        "of_entries",
        "snapshot_id",
        "deck_id",
        "deck_url",
        "waiting_for_archidekt",
    )
    return {k: progress[k] for k in keys if k in progress}


def _partial_note(
    progress: dict[str, Any],
    *,
    collection: bool = False,
    clone: bool = False,
    new_deck: bool = False,
    account: bool = False,
) -> str:
    if clone and progress.get("deck_id"):
        return COPY_MADE.format(deck_id=progress["deck_id"])
    sent = int(progress.get("sent_entries") or 0)
    if not sent and not progress.get("deck_id") and progress.get("answer_lost"):
        return _unanswered_note(
            progress, collection=collection, clone=clone, new_deck=new_deck, account=account
        )
    if not sent and progress.get("deck_id") and progress.get("answer_lost"):
        return (
            f"The new deck {progress['deck_id']} was created on Archidekt, and its cards may have reached "
            "it: look at the deck before you add them again."
        )
    if not sent and progress.get("deck_id"):
        return f"The new deck {progress['deck_id']} was created on Archidekt, but no cards were added."
    if collection:
        if not sent:
            return "No collection records were changed."
        whole = progress.get("of_entries")
        if progress.get("answer_lost") and isinstance(whole, int) and sent + 1 >= whole:
            return (
                f"{sent} of {whole} binder changes had already been sent, and the last one may be in it too, "
                "so your binder may have the whole change. Look before you add it again."
            )
        return (
            f"{sent} of {progress.get('of_entries', '?')} binder changes had already been sent, "
            "so your binder is partly changed."
        ) + (
            " The one being sent when Archidekt stopped answering may be in it too, so look before you add "
            "the rest."
            if progress.get("answer_lost")
            else ""
        )
    if not sent:
        return "No deck rows were changed."
    of = progress.get("of_entries")
    note = (
        (
            "The 1 deck row change had already been sent"
            if sent == 1
            else f"All {sent} deck row changes had already been sent"
        )
        + ", so the deck may have the whole change."
        if isinstance(of, int) and sent >= of
        else f"{sent} of {of if of is not None else '?'} deck row changes had already been sent, "
        "so the deck is partly changed."
    )
    if progress.get("answer_lost") and isinstance(of, int) and sent < of:
        note += (
            " What was being sent when Archidekt stopped answering may be on the deck too, so look at the "
            "deck before you add the rest."
        )
    if progress.get("snapshot_id"):
        note += (
            " You can restore the deck as it was before under History."
            if current_client.get() == BROWSER_CLIENT
            else f" Snapshot {progress['snapshot_id']} holds the deck as it was before; "
            "propose_restore_snapshot puts it back."
        )
    elif progress.get("deck_id"):
        note += f" The new deck is {progress['deck_id']} on Archidekt."
    return note


def _unanswered_note(
    progress: dict[str, Any],
    *,
    collection: bool = False,
    clone: bool = False,
    new_deck: bool = False,
    account: bool = False,
) -> str:
    if clone or new_deck:
        return (
            "Archidekt may have made the new deck before it stopped answering, so check your decks on "
            "Archidekt before trying again."
        )
    if collection or account:
        where = "your binder" if collection else "your Archidekt account"
        return (
            f"Archidekt may have taken this change before it stopped answering, so check {where} "
            "before trying it again."
        )
    missing = [str(m) for m in progress.get("not_on_deck") or []]
    if missing:
        named = ", ".join(f"“{m}”" for m in missing[:5]) + (
            f" and {len(missing) - 5} more" if len(missing) > 5 else ""
        )
        return (
            "Part of this change may have reached Archidekt before it stopped answering; the deck read "
            f"again doesn't show it for {named}."
        )
    return (
        "This change may have reached Archidekt before it stopped answering, so check the deck "
        "before trying it again."
    )


def commander_surprise(row: dict[str, Any], before: Deck, now: Deck) -> list[str]:
    rows = row.get("rows")
    if not isinstance(rows, list) or any(isinstance(r, dict) and r.get("kind") == "commander" for r in rows):
        return []

    def names(deck: Deck) -> set[str]:
        return {c.name for c in deck.cards if deck.in_deck(c) and deck.is_commander(c)}

    return ["which cards are the commanders"] if names(now) - names(before) else []


def _still_filed(
    before: Deck, changes: list[Change], now: Deck, want: dict[int, list[str]]
) -> dict[int, list[str]]:
    here = {c.relation_id for c in now.cards}
    touched = {
        front_face(ch.card_name).casefold()
        for ch in changes
        if ch.action in COUNT_ACTIONS or ch.action == "set_printing"
    }
    replaced = {
        c.relation_id
        for c in before.cards
        if c.relation_id not in here and front_face(c.name).casefold() in touched
    }
    return {rid: cats for rid, cats in want.items() if rid not in replaced}


def _category_mismatched_rows(before: Deck, changes: list[Change], now: Deck) -> set[int]:
    want = _still_filed(before, changes, now, category_plan(before, changes)[0])
    return {rid for rid, cats in want.items() if _category_mismatches(now, {rid: cats})}


def edit_mismatches(
    before: Deck, changes: list[Change], now: Deck, specs: list[dict[str, Any]] | None = None
) -> list[str]:
    _before, after, _rows, _before_side, after_side = plan_zones(before, changes)
    recategorise, _lines = category_plan(before, changes)
    expected = dict(after)
    expected_side = dict(after_side)
    for name, qty in leaving_deck(before, recategorise).items():
        expected[name] = expected.get(name, 0) - qty
        expected_side[name] = expected_side.get(name, 0) + qty
    for name, qty in entering_deck(before, recategorise).items():
        expected[name] = expected.get(name, 0) + qty
        expected_side[name] = expected_side.get(name, 0) - qty
    recategorise = _still_filed(before, changes, now, recategorise)
    return sorted(
        set(_mismatches(now.counts_by_name(), {n: q for n, q in expected.items() if q > 0}))
        | set(_mismatches(now.side_counts_by_name(), {n: q for n, q in expected_side.items() if q > 0}))
        | set(_category_mismatches(now, recategorise))
        | set(_printing_mismatches(now, specs or []))
    )


class _Grown:
    def __init__(self, before: Deck, now: Deck, zone: str, name: str):
        face = front_face(name).casefold()
        had = {c.relation_id: c.quantity for c in before.cards}
        self.rows = [
            [c, c.quantity - had.get(c.relation_id, 0)]
            for c in now.cards_in(zone)
            if front_face(c.name).casefold() == face
        ]

    def take(self, want: int, fits: Callable[[Any], bool], whole: bool = False) -> int:
        got = 0
        for unit in self.rows:
            if unit[1] <= 0 or not fits(unit[0]) or (whole and unit[1] < want):
                continue
            n = min(unit[1], want - got)
            unit[1] -= n
            got += n
            if got == want:
                break
        return got


class _GrownCards:
    def __init__(self, before: Deck, now: Deck):
        self.before, self.now = before, now
        self.cards: dict[tuple[str, str], _Grown] = {}

    def of(self, ch: Change) -> _Grown:
        key = (ch.zone, front_face(ch.card_name).casefold())
        if key not in self.cards:
            self.cards[key] = _Grown(self.before, self.now, *key)
        return self.cards[key]


def _adds_left(
    before: Deck, adds: list[Change], grown: _Grown, placed: list[Placed] | None = None
) -> list[Change]:
    known = {c.relation_id for c in before.cards}
    apart = _added_apart(adds)
    out: dict[int, Change] = {}
    order = sorted(
        range(len(adds)), key=lambda i: -(4 * adds[i].pinned + 2 * _marked(adds[i]) + bool(adds[i].finish))
    )
    zone, face = adds[0].zone, front_face(adds[0].card_name).casefold()
    had = [c for c in before.cards_in(zone) if front_face(c.name).casefold() == face]
    first = _rows_kept_first(before, had)[0].relation_id if had else 0
    placed = placed or adds_placed(before, had, adds)
    here = {unit[0].relation_id for unit in grown.rows}
    for i in order:
        ch = adds[i]
        row = placed[i].row
        own_row = row.relation_id if row is not None else None
        open_finish = ch.pinned and not (ch.finish or ch.back or _marked(ch)) and ch.beside is None

        def fits(
            c: Any, ch: Change = ch, own_row: int | None = own_row, open_finish: bool = open_finish
        ) -> bool:
            if own_row in here and c.relation_id != own_row:
                return False
            return (
                (own_row is not None or c.relation_id not in known or open_finish)
                and (not ch.finish or (c.modifier or "Normal") == ch.finish)
                and (not ch.label or _same_label(c.label, ch.label))
                and (ch.mana_value is None or _same_mana_value(c.custom_cmc, ch.mana_value))
                and (not ch.pinned or _is_printing(c, ch))
                and (
                    not apart
                    or c.relation_id in known
                    or not (own := _all_categories([ch]))
                    or category_key(c.categories) == category_key(own)
                )
            )

        want = ch.quantity or 1
        if (rest := want - grown.take(want, fits)) > 0:
            out[i] = dataclasses.replace(ch, quantity=rest)
    for i, ch in out.items():
        p = placed[i]
        if ch.relation_id or p.row is not None:
            continue
        cats = tuple(p.categories)
        out[i] = dataclasses.replace(
            ch,
            beside=first or 0,
            category=cats[0] if cats else None,
            categories=cats,
            label=ch.label or p.label or None,
            mana_value=ch.mana_value if p.mana_value is None else p.mana_value,
        )
    return [out[i] for i in sorted(out)]


def _is_printing(c: Any, ch: Change) -> bool:
    return (str(c.set_code or "").lower(), str(c.collector_number or "")) == (
        str(ch.set_code or "").lower(),
        str(ch.collector_number or ""),
    )


def _rows_and_adds_left(
    before: Deck, now: Deck, had: list[Any], adds: list[Change], want: int, grown: _Grown
) -> list[Change]:
    then, new = _rows_then(before, had, adds, want)
    here = {c.relation_id: c for c in now.cards}
    of_old = {c.relation_id for c in before.cards}
    apart = copy.copy(grown)
    apart.rows = [unit for unit in grown.rows if unit[0].relation_id not in of_old]
    left = _adds_left(before, [p.change for p in new], apart, new) if new else []
    short = [
        (row, then[i])
        for i, c in enumerate(had)
        if (row := here.get(c.relation_id)) is not None and row.quantity != then[i]
    ]
    return [
        Change(
            "set_quantity",
            row.name,
            quantity=goal,
            zone="main" if now.in_deck(row) else "side",
            relation_id=row.relation_id,
        )
        for row, goal in short
    ] + left


def _counts_left(before: Deck, now: Deck, chs: list[Change], grown: _GrownCards) -> list[Change]:
    if all(ch.action == "add" for ch in chs):
        return _adds_left(before, chs, grown.of(chs[0]))
    zone, name = chs[0].zone, chs[0].card_name
    face = front_face(name).casefold()
    had = [c for c in before.cards_in(zone) if front_face(c.name).casefold() == face]
    want = sum(c.quantity for c in had)
    for ch in chs:
        if ch.action == "add":
            want += ch.quantity or 1
        elif ch.action == "remove":
            want = max(0, want - ch.quantity) if ch.quantity else 0
        else:
            want = ch.quantity or 0
    here = {c.relation_id: c for c in now.cards}
    adds = [ch for ch in chs if ch.action == "add"]
    if adds and _own_rows(before, adds, had):
        return _rows_and_adds_left(before, now, had, adds, want, grown.of(chs[0]))
    if not had:
        have = sum(c.quantity for c in now.cards_in(zone) if front_face(c.name).casefold() == face)
        return [Change("add", name, quantity=want - have, zone=zone)] if have < want else []
    out: list[Change] = []
    for entry in _counted_entries(before, had, want, _all_categories(adds) if zone == "main" else None):
        row = here.get(entry["deckRelationId"])
        goal = int(entry["modifications"]["quantity"])
        if row is None or row.quantity == goal:
            continue
        of_row = {"zone": "main" if now.in_deck(row) else "side", "relation_id": row.relation_id}
        if goal > row.quantity:
            out.append(Change("set_quantity", row.name, quantity=goal, **of_row))
        else:
            less = row.quantity - goal if goal else None
            out.append(Change("remove", row.name, quantity=less, **of_row))
    return out


def _rows_to_reprint(before: Deck, changes: list[Change]) -> list[tuple[int, Change, dict[str, Any], bool]]:
    out = []
    for i, ch in enumerate(changes):
        if ch.action == "set_printing":
            for spec in printing_plan_rows(before, [ch])[0]:
                out += [(i, ch, r, len(spec["rows"]) > 1) for r in spec["rows"]]
    filed = category_plan_rows(before, changes)[0] if out else {}
    return [
        (i, ch, {**r, "categories": filed.get(r["relation_id"], r["categories"])}, several)
        for i, ch, r, several in out
    ]


def _is_new_printing(c: Any, ch: Change, r: dict[str, Any], *, exact: bool) -> bool:
    if not _is_printing(c, ch) or (c.modifier or "Normal") != r["finish"]:
        return False
    return not exact or (
        category_key(c.categories) == category_key(r["categories"])
        and _same_label(c.label, r["label"])
        and _same_mana_value(c.custom_cmc, r["custom_cmc"])
        and bool(c.companion) == bool(r["companion"])
        and bool(c.flipped_default) == bool(r["flipped_default"])
    )


def _printings_left(
    before: Deck, now: Deck, changes: list[Change], grown: _GrownCards
) -> dict[int, list[Change]]:
    here = {c.relation_id for c in now.cards}
    todo = _rows_to_reprint(before, changes)
    done: set[int] = set()
    for gone in (True, False):
        for exact in (True, False):
            for _i, ch, r, _several in todo:
                rid, qty = r["relation_id"], int(r["quantity"])
                if rid in done or (rid not in here) is not gone:
                    continue

                def fits(c: Any, ch: Change = ch, r: dict[str, Any] = r, exact: bool = exact) -> bool:
                    return _is_new_printing(c, ch, r, exact=exact)

                if grown.of(ch).take(qty, fits, whole=True) == qty:
                    done.add(rid)
    out: dict[int, list[Change]] = {}
    for i, ch, r, several in todo:
        rid = r["relation_id"]
        if rid not in here:
            continue
        out.setdefault(i, []).append(
            Change("remove", ch.card_name, zone=ch.zone, relation_id=rid)
            if rid in done
            else dataclasses.replace(ch, relation_id=rid if several else ch.relation_id)
        )
    return out


def _rows_moved(before: Deck, now: Deck, ch: Change) -> bool:
    if ch.relation_id:
        return False
    face, here = front_face(ch.card_name).casefold(), {c.relation_id for c in now.cards}
    known = {c.relation_id for c in before.cards}

    def ids(deck: Deck) -> set[int | None]:
        return {c.relation_id for c in deck.cards_in(ch.zone) if front_face(c.name).casefold() == face}

    return ids(before) & here != ids(now) & known


def _specs_of(before: Deck, ch: Change) -> list[dict[str, Any]]:
    specs, _lines = printing_plan_rows(before, [ch])
    for spec in specs:
        if "finish" in spec:
            spec["modifier"] = spec["finish"]
    return specs


def _row_by_row(now: Deck, ch: Change, wrong: list[int]) -> list[Change]:
    rows = {c.relation_id: c for c in now.cards if c.relation_id is not None}
    return [
        dataclasses.replace(ch, relation_id=rid, zone="main" if now.in_deck(rows[rid]) else "side")
        for rid in wrong
        if rid in rows
    ]


def changes_left(before: Deck, changes: list[Change], now: Deck) -> list[Change]:
    changes = [dataclasses.replace(ch, seen=None) for ch in target_rows(before, changes)]
    rows = {c.relation_id: c for c in now.cards if c.relation_id is not None}
    wrong = _category_mismatched_rows(before, changes, now)
    named: dict[int, set[int]] = {}
    for i, ch in enumerate(changes):
        if ch.action == "set_category":
            named[i] = set(category_plan_rows(before, [ch])[0])
    by_set = set().union(*named.values()) if named else set()
    counts: dict[tuple[str, str], list[Change]] = {}
    for ch in changes:
        if ch.action in COUNT_ACTIONS and not ch.relation_id:
            counts.setdefault((ch.zone, front_face(ch.card_name).casefold()), []).append(ch)
    by_row = row_counts(before, changes)
    grown = _GrownCards(before, now)
    reprinted = _printings_left(before, now, changes, grown)
    out: list[Change] = []
    for i, ch in enumerate(changes):
        if ch.action == "set_category":
            left = [ch] if named[i] & wrong else []
            if left and _rows_moved(before, now, ch):
                left = _row_by_row(now, ch, sorted(named[i] & wrong))
        elif ch.action == "set_commander":
            left = [ch] if wrong - by_set else []
        elif ch.action == "set_printing":
            left = reprinted.get(i, [])
            if _rows_moved(before, now, ch):
                whole = [one for one in left if not one.relation_id]
                old = {c.relation_id for c in before.cards_in(ch.zone) if _has_face(c, ch)}
                left = [one for one in left if one.relation_id]
                left += [n for one in whole for n in _row_by_row(now, one, sorted(old))]
        elif ch.action in PRINTING_ACTIONS:
            specs = _specs_of(before, ch)
            left = [ch] if _printing_mismatches(now, specs) else []
            if left and _rows_moved(before, now, ch):
                ids = [rid for spec in specs for rid in spec["relation_ids"]]
                alone = {rid: dataclasses.replace(ch, relation_id=rid) for rid in ids}
                short = [
                    rid for rid, one in alone.items() if _printing_mismatches(now, _specs_of(before, one))
                ]
                left = _row_by_row(now, ch, short)
        elif ch.relation_id and ch.action != "add":
            n = by_row.pop(ch.relation_id, None)
            have = rows[ch.relation_id].quantity if ch.relation_id in rows else 0
            if n is None or have in (0, n):
                left = []
            elif n == 0:
                left = [dataclasses.replace(ch, action="remove", quantity=None)]
            else:
                left = [dataclasses.replace(ch, action="set_quantity", quantity=n)]
        elif ch.relation_id:
            left = _adds_left(before, [ch], grown.of(ch))
        else:
            group = counts.pop((ch.zone, front_face(ch.card_name).casefold()), None)
            left = _counts_left(before, now, group, grown) if group else []
        out += left
    return out


def printing_not_shown(changes: list[Change], now: Deck) -> list[str]:
    out: list[str] = []
    for ch in changes:
        if ch.action not in ("set_printing", "set_finish"):
            continue
        face = front_face(ch.card_name).casefold()
        rows = [c for c in now.cards_in(ch.zone) if front_face(c.name).casefold() == face]
        if not rows:
            out.append(ch.card_name)
            continue
        if ch.relation_id:
            same = [c for c in rows if c.relation_id == ch.relation_id]
            if ch.action == "set_finish":
                if not same or (same[0].modifier or "Normal") != ch.finish:
                    out.append(ch.card_name)
            elif not any(
                str(c.set_code or "").lower() == str(ch.set_code or "").lower()
                and str(c.collector_number or "") == str(ch.collector_number or "")
                for c in rows
            ):
                out.append(ch.card_name)
            continue
        for c in rows:
            if ch.action == "set_printing" and (
                str(c.set_code or "").lower() != str(ch.set_code or "").lower()
                or str(c.collector_number or "") != str(ch.collector_number or "")
            ):
                out.append(ch.card_name)
                break
            if ch.finish and (c.modifier or "Normal") != ch.finish:
                out.append(ch.card_name)
                break
    return sorted(set(out))


def _mismatches(got: dict[str, int], want: dict[str, int]) -> list[str]:

    def fold(counts: dict[str, int]) -> dict[str, tuple[str, int]]:
        out: dict[str, tuple[str, int]] = {}
        for name, qty in counts.items():
            key = front_face(name).casefold()
            out[key] = (out.get(key, (name, 0))[0], out.get(key, (name, 0))[1] + qty)
        return out

    g, w = fold(got), fold(want)
    out = []
    for key in set(g) | set(w):
        if g.get(key, ("", 0))[1] != w.get(key, ("", 0))[1]:
            out.append((g.get(key) or w.get(key))[0])
    return sorted(out)


NOT_A_DECK_ID = (
    "that is not an Archidekt deck: give the deck's number from its URL, or its archidekt.com link"
)


def _clean_deck_id(deck_id: Any) -> str:
    raw = str(deck_id).strip()
    if len(raw) > 2000:
        raise DeckError("invalid", NOT_A_DECK_ID)
    first = raw.split("/", 1)[0]
    if "://" in raw or "." in first or ":" in first:
        try:
            host = urlparse(raw if "://" in raw else "https://" + raw).hostname or ""
        except ValueError:
            raise DeckError("invalid", "Only archidekt.com deck links are accepted.") from None
        if host.lower() not in ("archidekt.com", "www.archidekt.com"):
            raise DeckError("invalid", "Only archidekt.com deck links are accepted.")
    parts = [p for p in raw.split("/") if p]
    if "decks" in parts and parts.index("decks") + 1 < len(parts):
        raw = parts[parts.index("decks") + 1]
    elif parts:
        raw = parts[-1]
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    if not (raw.isascii() and raw.isdigit()) or len(raw) > 12:
        raise DeckError("invalid", NOT_A_DECK_ID)
    return raw


def clean_target(deck_id: Any) -> str:
    if str(deck_id).strip().casefold() == DeckService.COLLECTION_TARGET:
        return DeckService.COLLECTION_TARGET
    if str(deck_id).strip().casefold() == "lists":
        return "lists"
    return _clean_deck_id(deck_id)


def _needs_press_message(press: str) -> str:
    return (
        f"This proposal {press}, so it needs the user's own press on the proposal card or the review "
        "page, in every approval mode. Nothing was sent to Archidekt; do not retry."
    )


def _needs_user_message(mode: str, why: str) -> str:
    if mode == "auto":
        return (
            f"This proposal {why}, so even in the user's automatic approval mode it needs their own "
            "press on the proposal card or the review page. Nothing was sent to Archidekt; do not retry."
        )
    if mode == "semi":
        return (
            f"This proposal is high risk (it {why}), so in the user's semi-automatic approval mode it "
            "needs their own press on the proposal card or the review page. Nothing was sent to "
            "Archidekt; do not retry."
        )
    return (
        "The user's approval mode asks them every time: this proposal needs their own press on the "
        "proposal card or the review page. Nothing was sent to Archidekt; do not retry."
    )


def formatting_review_only(row: dict[str, Any]) -> str:
    noun = "comment" if row.get("kind") == "action" else "description"
    if formatting.loses_formatting(row):
        return (
            f"It removes all of the {noun}'s formatting (such as bold text, links and pictures), which "
            "only the review page shows, so the user approves it there (review_url), not on a card in "
            "the chat."
        )
    return (
        f"It keeps the formatting already in the {noun} (such as bold text, links or pictures), which "
        "only the review page shows, so the user approves it there (review_url), not on a card in the "
        "chat."
    )


UNCONFIRMED_TEXT = (
    "Sent to Archidekt, but the read-back didn't confirm every change. "
    "See Technical details on the review page."
)


def applied_text(
    kind: str, changes: dict[str, Any] | None, result: dict[str, Any] | None, *, backup_gone: bool = False
) -> str:
    said = _applied_words(kind, changes, result, backup_gone=backup_gone)
    missing = result.get("backup_missing") if isinstance(result, dict) and not backup_gone else None
    if not missing:
        return said
    return f"{said or 'The deck on Archidekt matches this proposal.'} {missing}"


def _applied_words(
    kind: str, changes: dict[str, Any] | None, result: dict[str, Any] | None, *, backup_gone: bool = False
) -> str:
    c = changes if isinstance(changes, dict) else {}
    r = result if isinstance(result, dict) else {}
    if kind == "collection":
        if r.get("verified") is False:
            return UNCONFIRMED_TEXT
        return "Your binder has these changes now."
    if kind == "lists":
        from .account_lists import applied_text as lists_text

        return lists_text(c, r)
    if kind == "clone" and r.get("left_out_custom_cards"):
        return f"The copy exists on Archidekt. {left_out_customs_text(r['left_out_custom_cards'])}"
    if kind == "create_deck" and r.get("package_saved_as"):
        return (
            "The package is made on Archidekt, but Archidekt saved its settings differently: "
            + "; ".join(str(x) for x in r["package_saved_as"])
            + ". Change them under Deck settings › Package."
        )
    if kind in ("edit", "create_deck") and r.get("left_out"):
        names = [str(x.get("name") or "") for x in r["left_out"] if isinstance(x, dict)]
        return (
            (
                "The deck is made on Archidekt, but "
                if kind == "create_deck"
                else "The rest of the change is on Archidekt, but "
            )
            + ", ".join(f"“{n}”" for n in names)
            + (" was" if len(names) == 1 else " were")
            + " left out: Archidekt doesn't have "
            + ("it." if len(names) == 1 else "them.")
        )
    if kind != "action":
        return ""
    action = c.get("action")
    on = c.get("on") is not False
    vote = c.get("vote")
    if action == "create_folder":
        return "The folder is created on Archidekt."
    if action == "deck_vote":
        if vote == VOTE_NONE:
            return "Your vote on the deck is taken back on Archidekt."
        return (
            "The deck is voted down on Archidekt." if vote == VOTE_DOWN else "The deck is liked on Archidekt."
        )
    if action == "deck_bookmark":
        return "The deck is bookmarked on Archidekt." if on else "Your bookmark is removed on Archidekt."
    if action == "follow":
        return "You follow them on Archidekt now." if on else "You no longer follow them on Archidekt."
    if action == "comment_post":
        return (
            "Your reply is posted on Archidekt."
            if c.get("parent")
            else "Your comment is posted on Archidekt."
        )
    if action == "comment_edit":
        return "Your comment is changed on Archidekt."
    if action == "comment_delete":
        return "Your comment is deleted on Archidekt."
    if action == "comment_vote":
        if vote == VOTE_NONE:
            return "Your vote on the comment is taken back on Archidekt."
        return "Your vote on the comment is saved on Archidekt."
    if action == "delete_deck":
        if r.get("backup_deck_id") and not backup_gone:
            return (
                "The deck is deleted on Archidekt. A snapshot was kept, and a backup copy was made in "
                "your backup folder."
            )
        return "The deck is deleted on Archidekt. A snapshot of it was kept."
    if action == "clear_collection":
        if r.get("verified") is False:
            return (
                "Sent to Archidekt, but reading your binder back still showed entries. A copy of it from "
                "just before is kept under History."
            )
        return (
            "Your binder is cleared on Archidekt. A copy of it as it was before is kept under History, "
            "where Restore to my binder puts it back."
        )
    if action == "purge_removed":
        if r.get("verified") is False:
            return (
                "Sent to Archidekt, but reading the deck back still showed the row of the card you removed."
            )
        return "The row of the card you removed is deleted on Archidekt."
    if action == "collaborator_add":
        return "They can edit your deck on Archidekt now."
    if action == "collaborator_remove":
        return "They can no longer edit your deck on Archidekt."
    if action == "deck_help":
        if r.get("verified") is False:
            return "Sent to Archidekt, but reading the deck back didn't show the request as sent."
        return {
            "delist": "Your help request is taken down on Archidekt.",
            "edit": "Your help request is changed on Archidekt.",
        }.get(str(c.get("help_action")), "Your help request is listed on Archidekt for 7 days.")
    if action == "report":
        return "Your report is sent to Archidekt's moderators."
    if r.get("verified") is False:
        return UNCONFIRMED_TEXT
    return ""


def _next_step(
    state: str,
    writes_enabled: bool,
    *,
    may_apply: bool = False,
    mode: str = "manual",
    risk: str = "high",
    risk_reason: str = "",
    in_chat: bool = False,
    partial: bool = False,
    kind: str = "edit",
    closed_by: str | None = None,
    closed_by_app: str | None = None,
    rate_limited: str = "",
    card_may_approve: bool = True,
    press_reason: str = "",
    policy_allows: bool = False,
    opens_first: str = "",
    applied: str = "",
    shows_card: bool = False,
    interrupted: str = "",
) -> str:
    what = (
        "these details"
        if kind == "details"
        else "these category changes"
        if kind == "categories"
        else "these custom card changes"
        if kind == "custom_cards"
        else "this copy"
        if kind == "clone"
        else "this diff"
    )
    card = "Show"
    if state == "pending" and not writes_enabled:
        return "Review only: Archidekt writes are switched off on this gateway, so this can't be applied yet."
    if state == "pending" and rate_limited:
        return rate_limited
    if state == "pending" and may_apply:
        chose = (
            "to apply changes without asking"
            if mode == "auto"
            else f"to apply low-risk changes without asking, and this one is low risk ({risk_reason})"
        )
        return (
            f"The user chose {chose}: tell them {what} in one line and call apply_proposal now. "
            "They can also press Apply on the review page."
        )
    if state == "pending" and opens_first:
        return f"Show the user {what} and the review link. {opens_first} Do not call apply_proposal."
    if state == "pending" and in_chat and shows_card and card_may_approve:
        if risk in modes.MEMBER_ONLY:
            why = (
                " (it takes custom cards out, which a snapshot can't put back)"
                if kind == "custom_cards"
                else " (it acts on their Archidekt account)"
            )
        elif press_reason:
            why = f" (it {press_reason})"
        elif mode == "auto" and not policy_allows and risk_reason:
            why = f" (Full auto still waits for their press: it {risk_reason})"
        elif mode == "semi" and not policy_allows:
            why = f" (high risk: it {risk_reason})"
        else:
            why = " (their approval mode asks every time)" if mode == "manual" else ""
        return (
            f"The user decides on the proposal's card in the chat{why}, and you are told the outcome: "
            "say the change in one line, don't repeat the list, and don't call apply_proposal."
        )
    if state == "pending" and risk in modes.MEMBER_ONLY:
        if not card_may_approve:
            return (
                f"Show the user {what} and the review link: it is approved only on its "
                "review page, in every approval mode (the in-chat card only opens that page). Do "
                "not call apply_proposal."
            )
        if kind == "custom_cards":
            return (
                f"Show the user {what} and the review link: it takes custom cards out of the deck, "
                "which a snapshot can't put back, so they approve it themselves, in every approval "
                "mode, on the proposal card in the chat (where your app shows it) or on the review "
                "page. Do not call apply_proposal."
            )
        return (
            f"Show the user {what} and the review link: this acts on their Archidekt account, so "
            "they approve it themselves, in every approval mode, on the proposal card in the chat "
            "(where your app shows it) or on the review page. Do not call apply_proposal."
        )
    if state == "pending" and press_reason:
        return (
            f"{card} the user {what} and the review link: it {press_reason}, so it waits for the "
            "user's own press in every approval mode (they confirm on the card or the review page). "
            "Do not call apply_proposal."
        )
    if state == "pending" and mode == "auto" and not policy_allows and risk_reason:
        return (
            f"The user's Full auto mode still waits for their own press on this one, because it "
            f"{risk_reason}. {card} the user {what} and the review link. Do not call apply_proposal."
        )
    if state == "pending" and mode == "semi" and not policy_allows:
        return (
            f"This proposal is high risk (it {risk_reason}), so the user's semi-automatic mode needs "
            f"their own press. {card} the user {what} and the review link: they confirm on the "
            "card or the review page. Do not call apply_proposal."
        )
    if state == "pending":
        return (
            f"{card} the user {what} and the review link: they confirm on the review page (Apply). "
            "Do not call apply_proposal"
            + (": the user's approval mode asks them every time." if mode == "manual" else ".")
        )
    if state == "applying":
        return (
            "Archidekt is still being updated (progress shows how far it got; a large change takes "
            "longer because the gateway paces its requests). Tell the user it is under way and check "
            "again with proposal_status later. Do not apply it again or make a new proposal."
        )
    if state == "applied" and applied:
        return f"Done. {applied}"
    if state == "applied" and kind == "details":
        return "Done. The deck's details on Archidekt match this proposal."
    if state == "applied" and kind == "categories":
        return "Done. The deck's categories on Archidekt match this proposal."
    if state == "applied" and kind == "custom_cards":
        return "Done. The deck's custom cards on Archidekt match this proposal."
    if state == "applied" and kind == "clone":
        return "Done. The copy exists on Archidekt (see result.deck_url) and matches the source deck."
    if state == "applied":
        return "Done. The deck on Archidekt matches this proposal."
    if state == "failed" and rate_limited:
        return rate_limited
    if state == "failed" and interrupted:
        return _interrupted_step(interrupted, kind)
    if state == "failed" and partial and kind in ("edit", "restore"):
        return (
            "Part of this change reached Archidekt before it stopped. Tell the user: Propose the rest, "
            "on its card or review page, makes a new proposal of what is still missing (or "
            "propose_restore_snapshot with result.snapshot_id puts the deck back). Don't retry it yourself."
        )
    if state == "failed" and partial:
        return (
            "Part or all of this change may have reached Archidekt before it stopped. Read the deck "
            "(or binder) as it is now before proposing anything for it again, so nothing is made "
            "twice; result.snapshot_id, when there is one, can be restored with propose_restore_snapshot. "
            "Don't retry it yourself."
        )
    if state == "failed":
        return "Nothing further was changed. Create a new proposal if you still want these edits."
    if state == "rejected":
        app = closed_by_app or "a connected app"
        who = {
            "assistant": (
                f"Rejected through {app} (the assistant's reject_proposal), not by the user's own press."
            ),
            "card": "Rejected by the user on the proposal card.",
            "review_page": "Rejected by the user on the review page.",
            "browser": "Rejected by the user in the gateway's web pages.",
            "api": f"Rejected through {app} (the gateway's API).",
            "disconnected": "Rejected when the user disconnected the app that made it.",
        }.get(closed_by or "", "Rejected.")
        return f"{who} Nothing was changed; create a new proposal for different edits."
    return "This proposal is no longer actionable."


def _interrupted_step(outcome: str, kind: str) -> str:
    if outcome == "all":
        return (
            "The gateway stopped before it recorded this change, but the deck read again afterwards "
            "shows the whole change is on the deck, so there is nothing more to do. Tell the user it "
            "is done. Don't apply it again or propose it again."
        )
    if outcome == "none":
        return (
            "The gateway stopped while applying this, and the deck read again afterwards shows none "
            "of it, so nothing was changed on Archidekt. Create a new proposal if you still want these "
            "edits."
        )
    if outcome == "nothing":
        return (
            "Applying stopped when the gateway restarted, before anything was sent to Archidekt. "
            "Nothing was changed on Archidekt. Create a new proposal if you still want these edits."
        )
    if kind in ("edit", "restore") and outcome == "part":
        return (
            "The gateway stopped partway through this change, and the deck read again afterwards shows "
            "part of it. Tell the user: Propose the rest, on its card or review page, makes a new "
            "proposal of what is still missing (or propose_restore_snapshot with result.snapshot_id "
            "puts the deck back). Don't retry it yourself."
        )
    if kind in ("edit", "restore"):
        return (
            "The gateway stopped while this change was being sent to Archidekt, so part or all of it "
            "may be on the deck. Tell the user: Propose the rest, on its card or review page, reads "
            "the deck and proposes only what is still missing (or propose_restore_snapshot with "
            "result.snapshot_id puts the deck back). Don't apply it again yourself."
        )
    return (
        "The gateway stopped while this change was being sent to Archidekt, so part or all of it "
        "may be there. Read the deck (or binder) as it is now before proposing anything for it "
        "again, so nothing is made twice; result.snapshot_id, when there is one, can be restored "
        "with propose_restore_snapshot. Don't retry it yourself."
    )


def _marks_read(i: int, companion: Any, back_face: Any, mana: Any) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if companion is True:
        out["companion"] = True
    if back_face is True:
        out["back_face"] = True
    if mana is not None:
        if isinstance(mana, bool) or not isinstance(mana, int | float) or not 0 <= mana < math.inf:
            raise DeckError("invalid", f"Card {i}: its custom mana value must be a number from 0.")
        out["mana_value"] = mana
    return out


def _settings_words(state: dict[str, Any]) -> str:
    usual = state["name"] not in SIDE_CATEGORIES
    said = [
        "Premier on" if state["isPremier"] and state["name"] != COMMANDER else "",
        *(
            f"{label} {'off' if state[key] else 'on'}" if state[key] is not usual else ""
            for key, label in (("includedInDeck", "Not in deck"), ("includedInPrice", "Not in price"))
        ),
    ]
    return ", ".join(x for x in said if x)


def _settings_read(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            state = {k: v for k, v in category_state(item).items() if k != "id"}
            state["name"] = clean_text(state["name"])
            out[state["name"]] = state
    return out


def _with_settings(cats: list[str], settings: dict[str, dict[str, Any]]) -> dict[str, Any]:
    mine = [settings[c] for c in map(clean_text, cats) if c in settings]
    return {"category_settings": mine} if mine else {}


def _csv_settings(cats: list[str], marks: list[str]) -> dict[str, Any]:
    def read(mark: str) -> tuple[str, set[str]]:
        for cat in sorted(cats, key=len, reverse=True):
            name, flags = flags_of(mark.removeprefix(cat))
            if mark.startswith(cat) and flags and not name:
                return clean_text(cat), flags
        name, flags = flags_of(mark)
        return clean_text(name), flags

    settings = {name: flags_state(name, flags) for name, flags in map(read, marks)}
    first = clean_text(cats[0]) if cats else ""
    counts = settings[first]["includedInDeck"] if first in settings else first not in SIDE_CATEGORIES
    return {**({} if counts else {"in_deck": False}), **_with_settings(cats, settings)}


def _json_read(text: str) -> Any:
    try:
        data = json.loads(text)
        whole = json.dumps(data, ensure_ascii=False)
    except RecursionError as exc:
        raise ValueError("it is nested too deeply") from exc
    if re.search("[\ud800-\udfff]", whole):
        return json.loads(whole.encode("utf-8", "replace"))
    return data


def cards_from_json(text: str) -> list[dict[str, Any]]:
    if len(text) > 4_000_000:
        raise DeckError("invalid", "Deck JSON larger than 4 MB.")
    try:
        data = _json_read(text)
    except ValueError as exc:
        raise DeckError("invalid", f"Deck JSON could not be read: {refusals.sentence(exc)}") from exc
    rows = data.get("cards") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise DeckError(
            "invalid", "Deck JSON must be an object with a cards list (the gateway's .json export)."
        )
    settings = _settings_read(data.get("category_settings")) if isinstance(data, dict) else {}
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise DeckError("invalid", f"Card {i} in the deck JSON must be an object.")
        qty = row.get("quantity", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            raise DeckError(
                "invalid", f"Card {i}: quantity must be a whole number from 1 to {MAX_NEW_CARDS}."
            )
        if qty > MAX_NEW_CARDS:
            raise DeckError("invalid", TOO_MANY_NEW_CARDS)
        cats_raw = row.get("categories") or []
        if not isinstance(cats_raw, list) or not all(isinstance(c, str) for c in cats_raw):
            raise DeckError("invalid", f"Card {i}: categories must be a list of names.")
        name_len = len(str(row.get("name") or ""))
        if name_len > 200 or len(cats_raw) > 10 or any(len(c) > MAX_CATEGORY for c in cats_raw):
            raise DeckError(
                "invalid", f"Card {i}: name (200), categories (10 of up to {MAX_CATEGORY}) too long."
            )
        finish = str(row.get("finish") or "").strip().capitalize()
        set_code = str(row.get("set") or row.get("set_code") or "").strip().lower()
        number = str(row.get("collector_number") or "").strip()
        if (set_code and not _SET_CODE.fullmatch(set_code)) or (
            number and not COLLECTOR_NUMBER.fullmatch(number)
        ):
            raise DeckError("invalid", f"Card {i}: set or collector_number looks wrong.")
        out.append(
            {
                "name": str(row.get("name") or ""),
                "quantity": qty,
                "categories": [str(c) for c in cats_raw],
                "foil": finish in ("Foil", "Etched"),
                "finish": finish if finish in ("Foil", "Etched") else "",
                "set_code": set_code,
                "collector_number": number,
                "label": import_label(row.get("label")),
                **_marks_read(i, row.get("companion"), row.get("back_face"), row.get("custom_mana_value")),
                **_with_settings(cats_raw, settings),
                **({"in_deck": False} if row.get("in_deck") is False else {}),
            }
        )
    return out


SIDE_CATEGORIES = ("Maybeboard", "Sideboard")


def import_label(raw: Any) -> str:
    name, colour = whole_label(clean_text(str(raw or "")))
    if not name and colour in ("", DEFAULT_LABEL_COLOUR):
        return ""
    return f"{name[:MAX_BACK_LABEL]},{colour or DEFAULT_LABEL_COLOUR}"


_card_seq = card_seq_of


def _deck_in_json(json_text: str | None) -> dict[str, Any]:
    try:
        data = _json_read(json_text or "null")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def details_in_json(json_text: str | None) -> tuple[dict[str, Any], int]:
    data = _deck_in_json(json_text)
    out: dict[str, Any] = {}
    said = data.get("description")
    text = plain_text(said) if isinstance(said, str) else ""
    too_long = len(text) if len(text) > MAX_DESCRIPTION else 0
    if text.strip() and not too_long:
        out["description"] = text
    bracket = data.get("edh_bracket")
    if isinstance(bracket, int) and not isinstance(bracket, bool) and 1 <= bracket <= 5:
        out["edh_bracket"] = bracket
    return out, too_long


def customs_named(json_text: str | None) -> list[str]:
    found = _deck_in_json(json_text).get("custom_cards")
    if not isinstance(found, list):
        return []
    names = [clean_text(c.get("name") or "")[:200] for c in found if isinstance(c, dict)]
    return list(dict.fromkeys(name for name in names if name))


def normalise_cards(
    *,
    cards: Any = None,
    decklist_text: str | None = None,
    csv_text: str | None = None,
    json_text: str | None = None,
) -> list[dict[str, Any]]:
    for label, value in (("decklist_text", decklist_text), ("csv_text", csv_text), ("json_text", json_text)):
        if value is not None and not isinstance(value, str):
            raise DeckError("invalid", f"{label} must be a string.")
    given = [x is not None and x != "" and x != [] for x in (cards, decklist_text, csv_text, json_text)]
    if cards == [] and not any(given):
        return []
    if sum(given) != 1:
        raise DeckError("invalid", "Give exactly one of cards, decklist_text, csv_text or json_text.")
    if csv_text and len(csv_text) > 2_000_000:
        raise DeckError("invalid", "CSV export larger than 2 MB.")
    if decklist_text and len(decklist_text) > 200_000:
        raise DeckError("invalid", "Deck list larger than 200 kB.")
    out: list[dict[str, Any]] = []
    if json_text:
        out = cards_from_json(json_text)
    elif csv_text:
        try:
            for c in parse_export(csv_text):
                out.append(
                    {
                        "name": c.name,
                        "quantity": c.quantity,
                        "categories": c.categories,
                        "foil": c.finish in ("Foil", "Etched"),
                        "finish": c.finish if c.finish in ("Foil", "Etched") else "",
                        "set_code": c.set_code,
                        "collector_number": c.collector_number,
                        "label": import_label(c.label + (f",{c.label_color}" if c.label_color else "")),
                        **_marks_read(len(out) + 1, c.companion, c.back_face, c.custom_mana_value),
                        **_csv_settings(c.categories, c.category_settings),
                    }
                )
        except CsvError as exc:
            raise DeckError("invalid", f"CSV export could not be read: {refusals.sentence(exc)}") from exc
    elif decklist_text:
        try:
            for c in parse_decklist(decklist_text, most=MAX_NEW_CARDS):
                out.append(
                    {
                        "name": c.name,
                        "quantity": c.quantity,
                        "categories": c.categories or ([c.board] if c.zone == "side" and c.board else []),
                        "foil": c.foil,
                        "finish": c.finish,
                        "set_code": c.set_code,
                        "collector_number": c.collector_number,
                        "label": import_label(c.label),
                        **({"in_deck": False} if c.zone == "side" else {}),
                        **({"no_price": True} if c.no_price else {}),
                        **_with_settings(c.categories, {n: flags_state(n, f) for n, f in c.flags.items()}),
                    }
                )
        except DecklistError as exc:
            raise DeckError("invalid", f"Deck list could not be read: {refusals.sentence(exc)}") from exc
    else:
        if not isinstance(cards, list):
            raise DeckError("invalid", "cards must be a list of {card_name, quantity, category?}.")
        for i, item in enumerate(cards, 1):
            if not isinstance(item, dict):
                raise DeckError("invalid", f"Card {i} must be an object.")
            name = clean_text(item.get("card_name") or item.get("name") or "")
            qty = item.get("quantity", 1)
            if not name or not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 99:
                raise DeckError("invalid", f"Card {i}: card_name and a quantity from 1 to 99 are required.")
            cat = clean_text(item.get("category") or "")
            if len(name) > 200 or len(cat) > MAX_CATEGORY:
                raise DeckError("invalid", f"Card {i}: card_name (200) or category (60) is too long.")
            set_code = str(item.get("set_code") or item.get("set") or "").strip().lower()
            number = str(item.get("collector_number") or "").strip()
            if (set_code and not _SET_CODE.fullmatch(set_code)) or (
                number and not COLLECTOR_NUMBER.fullmatch(number)
            ):
                raise DeckError("invalid", f"Card {i}: set_code or collector_number looks wrong.")
            finish_raw = str(item.get("finish") or "").strip().lower()
            if finish_raw and finish_raw not in FINISHES:
                raise DeckError("invalid", f"Card {i}: finish must be normal, foil or etched.")
            finish = FINISHES.get(finish_raw, "")
            out.append(
                {
                    "name": name,
                    "quantity": qty,
                    "categories": [cat] if cat else [],
                    "foil": item.get("foil") is True or finish in ("Foil", "Etched"),
                    "finish": finish if finish != "Normal" else "",
                    "set_code": set_code,
                    "collector_number": number,
                }
            )
    for c in out:
        c["name"] = clean_text(c["name"])
        c["categories"] = [cat for cat in (clean_text(x) for x in c["categories"]) if cat]
        if not c["name"]:
            raise DeckError("invalid", "Every card needs a name.")
    if not out:
        raise DeckError("invalid", "No cards to add.")
    if sum(c["quantity"] for c in out) > MAX_NEW_CARDS or len(out) > MAX_NEW_ROWS:
        raise DeckError("invalid", TOO_MANY_NEW_CARDS)
    return out


def mark_gone(snapshots: list[dict[str, Any]], listed: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not listed:
        return snapshots
    ids, read_at = listed["ids"], float(listed["read_at"])
    account = listed.get("account_id")
    for x in snapshots:
        if float(x.get("taken_at") or 0) >= read_at:
            continue
        if account is not None and x.get("account_id") != account:
            continue
        if str(x.get("deck_id") or "") not in ids:
            x["deck_gone"] = True
        if x.get("backup_deck_id") and str(x["backup_deck_id"]) not in ids:
            x["backup_gone"] = True
    return snapshots
