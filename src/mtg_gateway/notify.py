from __future__ import annotations

import asyncio
import base64
import functools
import hashlib
import hmac
import json
import logging
import re
import secrets
import threading
import time
import weakref
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TYPE_CHECKING, Any

import anyio
import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from . import dbwait, page_read
from .busy import outage
from .db import Database
from .decks import DeckError
from .digits import is_digits
from .theme import esc as _esc
from .theme import icon, in_app, offer_android
from .ui import label

if TYPE_CHECKING:
    from .app import AppState

logger = logging.getLogger(__name__)

EVENTS = ("proposals", "reports", "prices", "alerts")
ALERTS_PREF = "notify.alerts"
SUMMARY_CHOICES = ("off", "daily", "weekly")


class Kind:
    __slots__ = ("key", "name", "word", "icon", "default", "hint", "admin")

    def __init__(
        self, key: str, name: str, word: str, icon: str, default: str, hint: str, *, admin: bool = False
    ) -> None:
        self.key, self.name, self.word, self.icon = key, name, word, icon
        self.default, self.hint, self.admin = default, hint, admin


KINDS: dict[str, Kind] = {
    k.key: k
    for k in (
        Kind(
            "waiting",
            "Waiting for you",
            "Review",
            "proposals",
            "push",
            "An assistant left proposals for you to apply or reject (one alert per deck).",
        ),
        Kind(
            "applied",
            "Applied for you",
            "Applied",
            "check",
            "list",
            "An assistant changed a deck without asking, as your approval mode allows.",
        ),
        Kind("report", "Deck reports", "Report ready", "report", "push", "A test or deck report finished."),
        Kind("price", "Price alerts", "Price alert", "stats", "push", "A watched card crossed your alert."),
        Kind(
            "archidekt",
            "From Archidekt",
            "Archidekt",
            "bell",
            "push",
            "A comment, a reply, a new follower or news in your Archidekt alerts.",
        ),
        Kind(
            "account",
            "New assistant",
            "New assistant",
            "shield",
            "push",
            "An assistant connected to your account: each new connection, never a renewal of its access.",
        ),
        Kind("summary", "Summaries", "Summary", "clock", "push", "Your daily or weekly summary."),
        Kind(
            "gateway",
            "Gateway (admins)",
            "Gateway",
            "settings",
            "push",
            "A newer gateway release, or a nightly backup that failed.",
            admin=True,
        ),
    )
}
DELIVERY = ("off", "list", "push")
DELIVERY_WORDS = {"off": "Off", "list": "Alerts only", "push": "Alerts and push"}
DELIVER_PREF = "notify.deliver"
OLD_SWITCHES = {
    "waiting": "on_proposals",
    "report": "on_reports",
    "price": "on_prices",
    "archidekt": "on_alerts",
}
UNTICKED = {"waiting": "list", "report": "off", "price": "off", "archidekt": "list"}
EVENT_KINDS = {
    "proposals": "waiting",
    "reports": "report",
    "prices": "price",
    "alerts": "archidekt",
    "summary": "summary",
}


def kind_of(event: str) -> str:
    return EVENT_KINDS.get(event, event)


def push_title(kind: str, subject: str = "", word: str = "") -> str:
    k = KINDS.get(kind)
    head = word or (k.word if k else "MTG Gateway")
    subject = " ".join(str(subject or "").split())
    return f"{head} · {subject}"[:120] if subject else head


def deliveries(db: Database, sub: str, row: dict[str, Any] | None = None) -> dict[str, str]:
    saved = db.get_pref(sub, DELIVER_PREF)
    saved = saved if isinstance(saved, dict) else {}
    out = {}
    for key, k in KINDS.items():
        v = saved.get(key)
        if v in DELIVERY:
            out[key] = v
            continue
        old = OLD_SWITCHES.get(key)
        if old == "on_alerts":
            was = db.get_pref(sub, ALERTS_PREF)
            out[key] = UNTICKED[key] if was is False else k.default
        elif old and row is not None and not bool(row[old]):
            out[key] = UNTICKED[key]
        else:
            out[key] = k.default
    return out


def save_deliveries(db: Database, sub: str, chosen: dict[str, str]) -> None:
    saved = db.get_pref(sub, DELIVER_PREF)
    kept = {k: v for k, v in saved.items() if k in KINDS and v in DELIVERY} if isinstance(saved, dict) else {}
    new = {k: v for k, v in chosen.items() if k in KINDS and v in DELIVERY}
    if not new:
        return
    db.set_pref(sub, DELIVER_PREF, {**kept, **new})
    save_prefs(db, sub, **{old: new[k] == "push" for k, old in OLD_SWITCHES.items() if k in new})


ACCOUNT_OK = {
    "notify_saved": "Push notifications saved.",
    "notify_off": "Push notifications are off.",
    "notify_topic": "Your phones are disconnected. To connect a phone again, open the Account page in the "
    "gateway's app on that phone and press Get push notifications on this phone.",
    "notify_test_sent": "The test message is sent. Each phone you connected should show it.",
    "summary_saved": "Summary choice saved.",
    "summary_sent": "The summary is sent. Each phone you connected should show it.",
}
ACCOUNT_ERR = {
    "notify_changed": "Your push notification choices were changed in another place after this page was "
    f"opened, so nothing was saved. {page_read.SHOWN_NOW}",
    "summary_changed": "The summary choice was changed in another place after this page was opened, so "
    f"nothing was saved. {page_read.SHOWN_NOW}",
    "notify_test_failed": "The test could not be sent. Check that push notifications are on; if they "
    "are, the notification server did not accept it (the operator can see why in the gateway's log).",
    "notify_test_wait": "A test was just sent. The gateway sends one test a minute, so wait before sending "
    "another.",
    "summary_invalid": "Choose Off, Every day or Every week.",
    "summary_off": "Summaries are sent through push notifications, and this gateway has no notification "
    "server.",
    "summary_send_wait": "A summary was just sent. The gateway sends one a minute, so wait before sending "
    "another.",
    "summary_send_failed": "The summary could not be sent. Check that push notifications are on; if "
    "they are, the notification server did not accept it (the operator can see why in the gateway's log).",
}
TOPIC_RE = re.compile(r"^mtg-[A-Za-z0-9_-]{12,60}$")
STRONG_TOPIC_RE = re.compile(r"^mtg-[A-Za-z0-9_-]{22}$")
_TOPIC_IN_URL_RE = re.compile(r"(?<=[^/]/)mtg-[A-Za-z0-9_-]{12,60}")


class TopicRedactor(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        line = record.getMessage()
        if "mtg-" in line:
            record.msg, record.args = _TOPIC_IN_URL_RE.sub("mtg-…", line), None
        return True


TIMEOUT = 10.0
PUSH_RETRY_DELAYS = (10.0, 60.0, 300.0)
TEST_COOLDOWN = 60.0

STREAM_PATH = "/app/notifications/stream"
READ_PATH = "/app/notifications/read"
STREAM_EVENTS = frozenset({"open", "keepalive", "message", "message_delete", "message_clear"})
STREAM_FIELDS = ("id", "time", "event", "sequence_id", "title", "message", "click", "tags")
STREAM_KEEPALIVE = 25.0
STREAM_RECHECK = 60.0
STREAM_STALE = 150.0
STREAM_MAX_PER_KEY = 4
STREAM_MAX_TOTAL = 200
SINCE_RE = re.compile(r"^(?:[A-Za-z0-9]{8,24}|\d{9,11})$")
GROUP_RE = re.compile(r"^(?:deck|a)-\d{1,12}$")
NEW_DECKS = "0"

RECOUNT_DELAY = 1.0
KEPT_ALERTS = 200
WITHDRAW_MAX = 100
NOT_KEPT = ("waiting", "test")
ALERT_TYPES = (("", "Every type"),) + tuple((k.key, k.name) for k in KINDS.values())


def waiting_text(count: int, assistant: str = "") -> str:
    what = "1 proposal" if count == 1 else f"{count:,} proposals"
    by = f" from {assistant}" if assistant else " from assistants" if count != 1 else " from an assistant"
    return f"{what}{by} to apply or reject."


def waiting_title(count: int, deck_name: str) -> str:
    name = " ".join(str(deck_name or "").split())[:80] or "Unnamed deck"
    return push_title("waiting", name)


def new_decks_title(count: int) -> str:
    return push_title("waiting", "1 new deck" if count == 1 else f"{count} new decks")


TOPIC_KEY_JOB = "notify_topic_key"
TOPIC_MARK_LEN = 6


_TOPIC_KEYS: weakref.WeakKeyDictionary[Database, bytes] = weakref.WeakKeyDictionary()


def _topic_key(db: Database) -> bytes:
    known = _TOPIC_KEYS.get(db)
    if known is not None:
        return known
    with db.tx() as c:
        row = c.execute("SELECT detail_json FROM job_runs WHERE name = ?", (TOPIC_KEY_JOB,)).fetchone()
        if row is None:
            now = int(time.time())
            key = secrets.token_hex(32)
            c.execute(
                "INSERT INTO job_runs (name, day, at, detail_json) VALUES (?, ?, ?, ?)",
                (TOPIC_KEY_JOB, time.strftime("%Y-%m-%d", time.gmtime(now)), now, json.dumps({"key": key})),
            )
        else:
            key = json.loads(row["detail_json"])["key"]
    _TOPIC_KEYS[db] = bytes.fromhex(key)
    return _TOPIC_KEYS[db]


def _topic_mark(key: bytes, sub: str, body: str) -> str:
    digest = hmac.new(key, f"{sub}\n{body}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode()[:TOPIC_MARK_LEN]


def _new_topic(key: bytes, sub: str) -> str:
    body = secrets.token_urlsafe(12)
    return f"mtg-{body}{_topic_mark(key, sub, body)}"


def _marked(key: bytes, sub: str, topic: str | None) -> bool:
    if not topic or STRONG_TOPIC_RE.fullmatch(topic) is None:
        return False
    body, mark = topic[4:-TOPIC_MARK_LEN], topic[-TOPIC_MARK_LEN:]
    return hmac.compare_digest(mark, _topic_mark(key, sub, body))


def new_topic(db: Database, sub: str) -> str:
    return _new_topic(_topic_key(db), sub)


def _row(db: Database, sub: str) -> dict[str, Any] | None:
    with db._lock:
        row = db._conn.execute("SELECT * FROM notify_prefs WHERE sub = ?", (sub,)).fetchone()
    return None if row is None else dict(row)


def prefs(db: Database, sub: str) -> dict[str, Any]:
    row = _row(db, sub)
    if row is None:
        out: dict[str, Any] = {
            "ntfy_on": False,
            "ntfy_topic": None,
            "summary_every": "off",
            "summary_sent_day": None,
        }
    else:
        out = dict(row)
        out["ntfy_on"] = bool(out["ntfy_on"])
    out["deliver"] = deliveries(db, sub, row)
    for kind, old in OLD_SWITCHES.items():
        out[old] = out["deliver"][kind] == "push"
    return out


def push_members(db: Database) -> list[tuple[str, str]]:
    with db._lock:
        rows = db._conn.execute(
            "SELECT sub, ntfy_topic FROM notify_prefs WHERE ntfy_on = 1 AND ntfy_topic IS NOT NULL "
            "ORDER BY sub"
        ).fetchall()
    return [(r["sub"], r["ntfy_topic"]) for r in rows]


def save_prefs(db: Database, sub: str, **values: Any) -> None:
    allowed = {"ntfy_on", "ntfy_topic", "on_proposals", "on_reports", "on_prices", "summary_every"}
    if "on_alerts" in values:
        db.set_pref(sub, ALERTS_PREF, bool(values["on_alerts"]))
    values = {k: v for k, v in values.items() if k in allowed}
    if "summary_every" in values and values["summary_every"] not in SUMMARY_CHOICES:
        raise ValueError("summary_every must be off, daily or weekly")
    topic = values.get("ntfy_topic")
    if topic is not None and not TOPIC_RE.fullmatch(topic):
        raise ValueError("a topic is mtg- and then 12 to 60 letters, digits, - or _")
    with db.tx() as c:
        if topic is not None:
            taken = c.execute(
                "SELECT 1 FROM notify_prefs WHERE ntfy_topic = ? AND sub != ?", (topic, sub)
            ).fetchone()
            if taken:
                raise ValueError("that topic is taken; choose another")
        c.execute(
            "INSERT INTO notify_prefs (sub, updated_at) SELECT ?, ? WHERE EXISTS "
            "(SELECT 1 FROM users WHERE sub = ?) ON CONFLICT(sub) DO NOTHING",
            (sub, int(time.time()), sub),
        )
        if "summary_every" in values:
            c.execute(
                "UPDATE notify_prefs SET summary_sent_day = NULL WHERE sub = ? AND summary_every != ?",
                (sub, values["summary_every"]),
            )
        for k, v in values.items():
            c.execute(
                f"UPDATE notify_prefs SET {k} = ?, updated_at = ? WHERE sub = ?",
                (int(v) if isinstance(v, bool) else v, int(time.time()), sub),
            )


def replace_old_topics(db: Database) -> int:
    now = int(time.time())
    key = _topic_key(db)
    with db.tx() as c:
        rows = c.execute("SELECT sub, ntfy_topic FROM notify_prefs WHERE ntfy_topic IS NOT NULL").fetchall()
        subs = [r["sub"] for r in rows if not _marked(key, r["sub"], r["ntfy_topic"])]
        for sub in subs:
            c.execute(
                "UPDATE notify_prefs SET ntfy_topic = ?, updated_at = ? WHERE sub = ?",
                (_new_topic(key, sub), now, sub),
            )
    if subs:
        logger.info("notifications: replaced %d topic(s) the gateway didn't make", len(subs))
    return len(subs)


def topic_owner(db: Database, topic: str) -> tuple[str, bool] | None:
    with db._lock:
        row = db._conn.execute(
            "SELECT sub, ntfy_on FROM notify_prefs WHERE ntfy_topic = ?", (topic,)
        ).fetchone()
    return None if row is None else (row["sub"], bool(row["ntfy_on"]))


TAGS = {**{k: k for k in KINDS}, "test": "test"}


def _for_app(line: str) -> bytes | None:
    try:
        ev = json.loads(line)
    except ValueError:
        return None
    if not isinstance(ev, dict) or ev.get("event") not in STREAM_EVENTS:
        return None
    out = {k: ev[k] for k in STREAM_FIELDS if k in ev}
    return (json.dumps(out, separators=(",", ":")) + "\n").encode()


def _message_id(out: bytes | None) -> str | None:
    if out is None or b'"event":"message"' not in out:
        return None
    mid = json.loads(out).get("id")
    return mid if isinstance(mid, str) else None


def _press_allowed(last: dict[str, float], sub: str) -> bool:
    now = time.monotonic()
    if now - last.get(sub, -TEST_COOLDOWN) < TEST_COOLDOWN:
        return False
    if len(last) > 1000:
        for k in [k for k, t in last.items() if now - t >= TEST_COOLDOWN]:
            del last[k]
    last[sub] = now
    return True


class Notifier:
    def __init__(self, ntfy_url: str | None, token: str | None, db: Database, public_url: str, *, http=None):
        self.url = (ntfy_url or "").rstrip("/")
        self._token = token
        self.db = db
        self.public_url = public_url.rstrip("/")
        self._http: httpx.AsyncClient | None = http
        self._tasks: set[asyncio.Task[Any]] = set()
        self.sent = 0
        self._last_test: dict[str, float] = {}
        self._last_summary: dict[str, float] = {}
        self._waiting: dict[tuple[str, str], int] = {}
        self._cleared: set[tuple[str, str]] = set()
        self._streams: dict[str, int] = {}
        self._phone_seen: dict[str, float] = {}
        self._kicks: dict[str, asyncio.Event] = {}
        self._closing: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._count: Callable[[str], dict[str, tuple[str, int, str]]] | None = None
        self._dirty: dict[str, set[str]] = {}
        self._dirty_lock = threading.Lock()
        self.recount_delay = RECOUNT_DELAY
        self._no_retry = asyncio.Event()
        self.admin_check: Callable[[str], bool] | None = None

    def test_allowed(self, sub: str) -> bool:
        return _press_allowed(self._last_test, sub)

    def summary_allowed(self, sub: str) -> bool:
        return _press_allowed(self._last_summary, sub)

    def __repr__(self) -> str:
        return f"Notifier(url={self.url!r})"

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    async def _request(self, method: str, url: str, **kw: Any) -> bool:
        return await self._attempt(method, url, **kw) == "ok"

    async def _attempt(self, method: str, url: str, **kw: Any) -> str:
        http = self._http or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
        try:
            r = await http.request(method, url, **kw)
        except httpx.HTTPError as exc:
            logger.warning("ntfy publish failed: %s", exc.__class__.__name__)
            return "again"
        finally:
            if self._http is None:
                await http.aclose()
            await dbwait.settle()
        if r.status_code >= 300:
            logger.warning("ntfy publish refused: HTTP %d", r.status_code)
            return "again" if r.status_code == 429 or r.status_code >= 500 else "refused"
        return "ok"

    async def _sent(
        self, method: str, url: str, *, retry: bool, still: Callable[[], bool] | None, **kw: Any
    ) -> bool:
        outcome = await self._attempt(method, url, **kw)
        if outcome == "again" and retry:
            self._background(self._again(method, url, still, kw))
        return outcome == "ok"

    async def _again(
        self, method: str, url: str, still: Callable[[], bool] | None, kw: dict[str, Any]
    ) -> None:
        for delay in PUSH_RETRY_DELAYS:
            try:
                await asyncio.wait_for(self._no_retry.wait(), delay)
                return
            except TimeoutError:
                pass
            if still is not None and not still():
                return
            outcome = await self._attempt(method, url, **kw)
            if outcome == "ok":
                if method == "POST":
                    self.sent += 1
                return
            if outcome == "refused":
                return
        logger.warning("ntfy publish given up after %d tries", len(PUSH_RETRY_DELAYS) + 1)

    async def publish(
        self,
        topic: str,
        title: str,
        message: str,
        path: str = "/",
        tags: str = "",
        group: str | None = None,
        *,
        retry: bool = False,
        still: Callable[[], bool] | None = None,
    ) -> bool:
        if not self.enabled or not topic:
            return False
        body: dict[str, Any] = {
            "topic": topic,
            "title": title[:120],
            "message": message[:1000],
            "click": f"{self.public_url}{path}",
        }
        if tags:
            body["tags"] = [tags]
        if group is not None and GROUP_RE.fullmatch(group):
            body["sequence_id"] = group
        ok = await self._sent(
            "POST",
            self.url + "/",
            retry=retry,
            still=still,
            json=body,
            headers={"Content-Type": "application/json", **self._headers()},
        )
        if ok:
            self.sent += 1
        return ok

    async def send(
        self,
        sub: str,
        event: str,
        title: str,
        message: str,
        path: str = "/",
        group: str | None = None,
        *,
        retry: bool = False,
        still: Callable[[], bool] | None = None,
        subject: str = "",
        ukey: str | None = None,
    ) -> bool:
        await dbwait.before_side_effect()
        kind = kind_of(event)
        k = KINDS.get(kind)
        if k is not None and k.admin and not self.is_admin(sub):
            return False
        p = prefs(self.db, sub)
        where = p["deliver"].get(kind, "push")
        if where == "off":
            return False
        if kind not in NOT_KEPT:
            alert_id = await asyncio.to_thread(
                functools.partial(
                    self.db.add_gateway_alert,
                    sub,
                    event,
                    title,
                    message,
                    path,
                    keep=KEPT_ALERTS,
                    kind=kind,
                    subject=subject,
                    ukey=ukey,
                )
            )
            if alert_id is None:
                return False
            path = f"/notifications/open/{alert_id}"
            group = group or f"a-{alert_id}"
        if where != "push" or not self.enabled:
            return False
        if not p["ntfy_on"] or not p["ntfy_topic"]:
            return False
        return await self.publish(
            p["ntfy_topic"],
            title,
            message,
            path,
            tags=TAGS.get(kind, ""),
            group=group,
            retry=retry,
            still=still,
        )

    def is_admin(self, sub: str) -> bool:
        return bool(self.admin_check and self.admin_check(sub))

    def withdraw_alerts(self, sub: str, ids: list[int]) -> None:
        for i in sorted(ids, reverse=True)[:WITHDRAW_MAX]:
            self.withdraw_soon(sub, f"a-{int(i)}")

    async def withdraw(self, sub: str, group: str, *, still: Callable[[], bool] | None = None) -> bool:
        if not self.enabled or not GROUP_RE.fullmatch(group):
            return False
        p = prefs(self.db, sub)
        if not p["ntfy_on"] or not p["ntfy_topic"]:
            return False
        return await self._sent(
            "DELETE",
            f"{self.url}/{p['ntfy_topic']}/{group}",
            retry=True,
            still=still,
            headers=self._headers(),
        )

    def _background(self, work: Any) -> None:
        try:
            task = asyncio.get_running_loop().create_task(work)
        except RuntimeError:
            loop = self._loop
            if loop is not None and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(self._background, work)
                    return
                except RuntimeError:
                    pass
            work.close()
            return
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def soon(
        self,
        sub: str,
        event: str,
        title: str,
        message: str,
        path: str = "/",
        group: str | None = None,
        *,
        still: Callable[[], bool] | None = None,
        subject: str = "",
    ) -> None:
        if self.enabled or kind_of(event) not in NOT_KEPT:
            self._background(
                self.send(sub, event, title, message, path, group, retry=True, still=still, subject=subject)
            )

    def withdraw_soon(self, sub: str, group: str, *, still: Callable[[], bool] | None = None) -> None:
        if self.enabled:
            self._background(self.withdraw(sub, group, still=still))

    def deck_waiting(
        self, sub: str, deck_id: str, deck_name: str, count: int, path: str, *, touched: bool = False
    ) -> None:
        if not self.enabled or not is_digits(str(deck_id)):
            return
        group = f"deck-{int(deck_id)}"
        key = (sub, group)
        if count == 0 and key not in self._waiting and not (touched and key not in self._cleared):
            return
        if count > 0 and self._waiting.get(key) == count:
            return
        if count > 0:
            self._waiting[key] = count
            self._cleared.discard(key)
            title = new_decks_title(count) if deck_id == NEW_DECKS else waiting_title(count, deck_name)
            self.soon(
                sub,
                "proposals",
                title,
                waiting_text(count),
                path,
                group,
                still=lambda: self._waiting.get(key) == count,
            )
        else:
            self._waiting.pop(key, None)
            self._cleared.add(key)
            self.withdraw_soon(sub, group, still=lambda: key not in self._waiting)
        if len(self._waiting) > 5000:
            for k in list(self._waiting)[:1000]:
                self._waiting.pop(k, None)
        if len(self._cleared) > 5000:
            self._cleared.clear()

    def watch_waiting(self, count: Callable[[str], dict[str, tuple[str, int, str]]]) -> None:
        self._count = count

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._closing is None:
            self._closing = asyncio.Event()

    def proposals_changed(self, sub: str, deck_id: str | None) -> None:
        if not self.enabled or self._count is None:
            return
        with self._dirty_lock:
            first = sub not in self._dirty
            decks = self._dirty.setdefault(sub, set())
            if deck_id and len(decks) < 200:
                decks.add(deck_id)
        if not first:
            return
        try:
            loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            loop.call_later(self.recount_delay, self._recount_soon, sub)
        elif self._loop is not None and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(
                self._loop.call_later, self.recount_delay, self._recount_soon, sub
            )
        else:
            with self._dirty_lock:
                self._dirty.pop(sub, None)

    def _recount_soon(self, sub: str) -> None:
        self._background(self.recount(sub))

    async def recount(self, sub: str) -> None:
        with self._dirty_lock:
            touched = self._dirty.pop(sub, set())
        if self._count is None:
            return
        try:
            counted = await asyncio.to_thread(self._count, sub)
        except Exception:
            logger.exception("counting waiting proposals failed")
            return

        def key(deck_id: str) -> str:
            return NEW_DECKS if deck_id == "new" else deck_id

        now = {key(k): v for k, v in counted.items()}
        touched = {key(d) for d in touched}
        shown = {g[len("deck-") :] for (s, g) in self._waiting if s == sub}
        for deck_id in sorted(shown | set(now) | touched):
            name, count, proposal_id = now.get(deck_id, ("", 0, ""))
            if count == 1:
                path = f"/proposals/{proposal_id}"
            else:
                path = "/proposals" if deck_id == NEW_DECKS else f"/decks/{deck_id}"
            self.deck_waiting(sub, deck_id, name, count, path, touched=deck_id in touched)

    async def drain(self) -> None:
        deadline = time.monotonic() + self.recount_delay + 5
        self._no_retry.set()
        try:
            await self._drain(deadline)
        finally:
            self._no_retry.clear()

    async def _drain(self, deadline: float) -> None:
        while True:
            self._tasks.difference_update([t for t in self._tasks if t.done()])
            if not (self._tasks or (self._dirty and time.monotonic() < deadline)):
                return
            if self._tasks:
                await asyncio.gather(*list(self._tasks), return_exceptions=True)
            await asyncio.sleep(0.02 if not self._tasks else 0)

    def kick(self, topic: str | None) -> None:
        if topic and (ev := self._kicks.get(topic)) is not None:
            ev.set()

    def close_streams(self) -> None:
        loop, closing = self._loop, self._closing
        if loop is not None and closing is not None:
            loop.call_soon_threadsafe(closing.set)

    async def open_upstream(self, topic: str, since: str) -> httpx.Response | None:
        params = {"since": since} if since else {}
        http = self._http or httpx.AsyncClient(
            timeout=httpx.Timeout(TIMEOUT, read=None), follow_redirects=False
        )
        try:
            req = http.build_request(
                "GET", f"{self.url}/{topic}/json", params=params, headers=self._headers()
            )
            r = await http.send(req, stream=True)
        except httpx.HTTPError as exc:
            logger.warning("ntfy stream failed: %s", exc.__class__.__name__)
            if self._http is None:
                await http.aclose()
            return None
        if r.status_code != 200:
            logger.warning("ntfy stream refused: HTTP %d", r.status_code)
            await r.aclose()
            if self._http is None:
                await http.aclose()
            return None
        if self._http is None:
            r.extensions["mtg_client"] = http
        return r

    async def relay(
        self,
        topic: str,
        upstream: httpx.Response,
        still_valid: Callable[[], Awaitable[bool]],
        finish: Callable[[], Awaitable[None]],
    ) -> AsyncIterator[bytes]:
        if self._closing is None:
            self.start()
        assert self._closing is not None
        closing = self._closing
        kick = self._kicks.setdefault(topic, asyncio.Event())
        lines = upstream.aiter_lines().__aiter__()
        pending: asyncio.Future[str] | None = None
        stops = [asyncio.ensure_future(closing.wait()), asyncio.ensure_future(kick.wait())]
        last_line = last_check = time.monotonic()
        seen: set[str] = set()
        try:
            while not (closing.is_set() or kick.is_set()):
                if pending is None:
                    pending = asyncio.ensure_future(lines.__anext__())
                done, _ = await asyncio.wait(
                    {pending, *stops}, timeout=STREAM_KEEPALIVE, return_when=asyncio.FIRST_COMPLETED
                )
                now = time.monotonic()
                if pending in done:
                    try:
                        line = pending.result()
                    except (StopAsyncIteration, httpx.HTTPError):
                        break
                    pending = None
                    last_line = now
                    out = _for_app(line)
                    mid = _message_id(out)
                    if out is not None and (mid is None or mid not in seen):
                        if mid is not None:
                            seen.add(mid)
                            if len(seen) > 500:
                                seen.clear()
                        yield out
                elif not done:
                    if now - last_line >= STREAM_STALE:
                        break
                    yield (json.dumps({"event": "keepalive", "time": int(time.time())}) + "\n").encode()
                if now - last_check >= STREAM_RECHECK:
                    last_check = now
                    if not await still_valid():
                        break
        finally:
            for f in (pending, *stops):
                if f is not None:
                    f.cancel()
            await finish()

    def claim(self, topic: str) -> bool:
        if self._streams.get(topic, 0) >= STREAM_MAX_PER_KEY:
            return False
        self._streams[topic] = self._streams.get(topic, 0) + 1
        self._phone_seen[topic] = time.monotonic()
        return True

    def full(self) -> bool:
        return sum(self._streams.values()) >= STREAM_MAX_TOTAL

    def release(self, topic: str) -> None:
        self._phone_seen[topic] = time.monotonic()
        if len(self._phone_seen) > 5000:
            for k in sorted(self._phone_seen, key=self._phone_seen.__getitem__)[:1000]:
                self._phone_seen.pop(k, None)
        left = self._streams.get(topic, 1) - 1
        if left > 0:
            self._streams[topic] = left
        else:
            self._streams.pop(topic, None)
            self._kicks.pop(topic, None)

    @staticmethod
    async def close_upstream(upstream: httpx.Response) -> None:
        await upstream.aclose()
        client = upstream.extensions.get("mtg_client")
        if client is not None:
            await client.aclose()

    def streams(self, topic: str) -> int:
        return self._streams.get(topic, 0)

    def phone_recent(self, topic: str, within: float) -> bool:
        if self._streams.get(topic, 0) > 0:
            return True
        seen = self._phone_seen.get(topic)
        return seen is not None and time.monotonic() - seen <= within


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    return auth[7:].strip() if auth[:7].lower() == "bearer " else ""


def _refuse(status: int, error: str, message: str) -> Response:
    return JSONResponse(
        {"ok": False, "error": error, "message": message}, status, headers={"Cache-Control": "no-store"}
    )


def add_stream_route(state: AppState, server: Any) -> None:
    from .membership import Membership

    @server.custom_route(STREAM_PATH, methods=["GET"], include_in_schema=False)
    async def notifications_stream(request: Request) -> Response:
        n = state.notifier
        if n is None or not n.enabled:
            return _refuse(404, "not_set_up", "This gateway has no notification server.")
        key = _bearer(request)
        owner = topic_owner(state.db, key) if STRONG_TOPIC_RE.fullmatch(key) else None
        if owner is None or not strong_topic(state.db, owner[0], key):
            return _refuse(401, "unknown_key", "This phone's notification key is no longer valid.")
        sub, on = owner
        if not on:
            return _refuse(403, "off", "Push notifications are off for this account.")
        if state.membership is not None:
            outcome = await state.membership.check(sub)
            if outcome is Membership.REVOKED:
                return _refuse(401, "unknown_key", "This phone's notification key is no longer valid.")
            if outcome is Membership.UNAVAILABLE:
                return _refuse(503, "unavailable", outage("unavailable", "The sign-in service", again=True))
            if outcome is Membership.SIGN_IN:
                return _refuse(
                    403, "sign_in_again", "Sign in to the gateway again to keep getting push notifications."
                )
        if n.full():
            return _refuse(503, "busy", "The gateway has too many phones connected. Try again later.")
        if not n.claim(key):
            return _refuse(429, "too_many", "This key already has too many connections open.")
        since = request.query_params.get("since", "")
        try:
            upstream = await n.open_upstream(key, since if SINCE_RE.fullmatch(since) else "")
        except BaseException:
            n.release(key)
            raise
        if upstream is None:
            n.release(key)
            return _refuse(503, "unavailable", outage("unavailable", "The notification server", again=True))
        finished = False

        async def finish() -> None:
            nonlocal finished
            if finished:
                return
            finished = True
            n.release(key)
            await n.close_upstream(upstream)

        async def still_valid() -> bool:
            if topic_owner(state.db, key) != (sub, True):
                return False
            if state.membership is not None:
                outcome = await state.membership.check(sub)
                return outcome is Membership.ALLOWED or outcome is Membership.UNAVAILABLE
            return True

        return _Stream(
            n.relay(key, upstream, still_valid, finish),
            finish,
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )


READ_BODY_MAX = 1024


def add_read_route(state: AppState, server: Any) -> None:
    from .membership import Membership
    from .pages import read_limited

    @server.custom_route(READ_PATH, methods=["POST"], include_in_schema=False)
    async def notifications_read(request: Request) -> Response:
        key = _bearer(request)
        owner = topic_owner(state.db, key) if STRONG_TOPIC_RE.fullmatch(key) else None
        if owner is None or not strong_topic(state.db, owner[0], key):
            return _refuse(401, "unknown_key", "This phone's notification key is no longer valid.")
        sub = owner[0]
        if state.membership is not None and await state.membership.check(sub) is Membership.REVOKED:
            return _refuse(401, "unknown_key", "This phone's notification key is no longer valid.")
        try:
            body = json.loads(await read_limited(request, READ_BODY_MAX) or b"{}")
        except ValueError:
            body = None
        tag = str(body.get("tag") or "") if isinstance(body, dict) else ""
        m = re.fullmatch(r"a-(\d{1,12})", tag)
        if m is None or state.db.alert_owner(int(m.group(1))) != sub:
            return _refuse(404, "not_found", "That alert is not on this account.")
        changed = state.db.set_gateway_alerts_read(sub, [int(m.group(1))])
        if changed and state.notifier is not None:
            state.notifier.withdraw_alerts(sub, changed)
        return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


class _Stream(StreamingResponse):
    def __init__(self, content: AsyncIterator[bytes], finish: Callable[[], Awaitable[None]], **kw: Any):
        super().__init__(content, **kw)
        self._finish = finish

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await self._finish()


ACCOUNT_CSS = """<style>

.nf-card .gh{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .75rem;margin:0 0 .35rem}
.nf-card .gh h2{margin:0}
.nf-card .intro{margin:0 0 .75rem;line-height:1.45}
.nf-card h3{margin:0 0 .35rem}
.nf-card form{margin:0}

.nf-card .ui-checks label{line-height:1.35;padding:.2rem 0}
.nf-card .master label{font-weight:700}

.nf-card .nf-when{margin:.35rem 0 0;padding:0 0 0 1.85rem;border:0;min-width:0}
.nf-card .nf-when legend{padding:0;margin:0 0 .15rem;font-weight:700;color:var(--text-muted);font-size:.86rem;
  text-transform:uppercase;letter-spacing:.03em}

.nf-card .nf-sub{margin:-.2rem 0 .25rem;padding-left:calc(20px + .6rem);font-size:.86rem;line-height:1.45}
.nf-card .part{margin:1rem 0 0;padding:1rem 0 0;border-top:1px solid var(--border-soft)}
.nf-card .part .ui-hint{font-size:.86rem;line-height:1.45;margin:.25rem 0 .5rem}
.nf-card .part p{line-height:1.45}
.nf-card .ui-actions{margin:.6rem 0 .25rem}
.nf-card .nf-open{margin:0 0 1rem}
.nf-card .nf-pair > form{display:flex;flex:0 1 15rem}
.nf-card .nf-pair > form > button{flex:1 1 auto}
.nf-card .notice{margin:0 0 .75rem}

.nf-card .nf-kinds{margin:0;padding:0;border:0;min-width:0}
.nf-card .nf-kinds legend{padding:0;margin:0 0 .25rem;font-weight:700;color:var(--text-muted);
  font-size:.86rem;text-transform:uppercase;letter-spacing:.03em}
.nf-card .nf-kind{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem 1rem;padding:.6rem 0;
  border-top:1px solid var(--border-soft)}
.nf-card .nf-kind:first-of-type{border-top:0}
.nf-card .nf-kind .w{flex:1000 1 16rem;min-width:0}
.nf-card .nf-kind .w label{display:block;margin:0;font-weight:700;overflow-wrap:break-word}
.nf-card .nf-kind .w small{display:block;color:var(--text-muted);font-size:.86rem;line-height:1.4;
  overflow-wrap:break-word}
.nf-card .nf-kind select:not(.msel-native),.nf-card .nf-kind .msel-btn{flex:1 1 16rem;min-width:0}

.nf-card .sum-row{display:flex;flex-wrap:wrap;align-items:flex-end;gap:.5rem}
.nf-card .sum-row .fld{flex:0 1 16rem;min-width:0}
.nf-card .sum-text{margin:.25rem 0;padding:.6rem .8rem;background:var(--surface-2);
  border:1px solid var(--border-soft);border-radius:var(--radius);font-family:inherit;font-size:.92rem;
  white-space:pre-wrap;overflow-wrap:break-word}
@media (max-width:599.98px){
  .nf-card .ui-actions > *{flex:1 1 100%}
  .nf-card .ui-actions form{display:flex}
  .nf-card .ui-actions form button{flex:1 1 100%}
  .nf-card .sum-row .fld,.nf-card .sum-row button{flex:1 1 100%}
  .nf-card .nf-when{padding-left:1rem}
  .nf-card .nf-kind select:not(.msel-native),.nf-card .nf-kind .msel-btn{flex:1 1 100%}
}
</style>"""

NOTIFY_NOTICES = frozenset(
    {
        "notify_saved",
        "notify_off",
        "notify_topic",
        "notify_test_sent",
        "notify_test_failed",
        "notify_test_wait",
        "notify_changed",
    }
)
SUMMARY_NOTICES = frozenset(
    {
        "summary_saved",
        "summary_sent",
        "summary_invalid",
        "summary_off",
        "summary_send_wait",
        "summary_send_failed",
        "summary_changed",
    }
)
CARD_NOTICES = NOTIFY_NOTICES | SUMMARY_NOTICES


def _card_notice(ok: str | None, err: str | None, codes: frozenset[str]) -> str:
    if ok in codes and ok in ACCOUNT_OK:
        return f"<div class='notice ok' role='status'>{_esc(ACCOUNT_OK[ok])}</div>"
    if err in codes and err in ACCOUNT_ERR:
        return f"<div class='notice error' role='alert'>{_esc(ACCOUNT_ERR[err])}</div>"
    return ""


def _summary_html(
    state: AppState, sub: str, p: dict[str, Any], csrf_in: str, *, on: bool, notice: str = ""
) -> str:
    every = p["summary_every"]
    period = "day" if every == "daily" else "week"
    opts = "".join(
        f"<option value='{v}'{' selected' if v == every else ''}>{label}</option>"
        for v, label in (("off", "Off"), ("daily", "Every day"), ("weekly", "Every week (Mondays)"))
    )
    what = (
        "your watched prices, deck values, finished reports and proposals"
        if state.prices is not None
        else "your finished reports and proposals"
    )
    latest = ""
    if every != "off" and state.summaries is not None:
        built = state.summaries.build(sub, period)
        kind = "daily" if period == "day" else "weekly"
        hint = (
            f"Sends this summary to your phones now, as your {kind} summary would. "
            "Like Send test, once a minute."
        )
        if not on:
            hint = (
                "Push notifications are off, so there is nowhere to send it. Tick Send me push "
                "notifications and press Save push notifications first."
            )
        latest = (
            f"<div class='part'><h3>{'Today' if period == 'day' else 'The last 7 days'}</h3>"
            f"<pre class='sum-text'>{_esc(built['text'])}</pre>"
            f"<form method='post' class='ui-actions'>{csrf_in}"
            "<input type='hidden' name='action' value='summary_send'>"
            f"<button class='btn-plain' aria-describedby='s-now'{'' if on else ' disabled'}>"
            f"{icon('send')}Send it now</button></form>"
            f"<p class='ui-hint' id='s-now'>{hint}</p></div>"
        )
    return (
        "<section class='card nf-card' id='summary' aria-labelledby='s-h'>"
        "<div class='gh'><h2 id='s-h'>Summary</h2></div>"
        f"<p class='intro'>A plain summary of {what}, written by the gateway from its own data (no AI) and "
        "sent through your push notifications when they are on. Your assistant can read it too and write you "
        "its own version on a schedule.</p>"
        f"{notice}"
        f"<form method='post' class='sum-row'>{csrf_in}"
        "<input type='hidden' name='action' value='summary_save'>"
        f"{page_read.field({'summary_every': every})}"
        "<span class='fld field'><label for='s-every'>How often</label>"
        f"<select id='s-every' name='summary_every'>{opts}</select></span>"
        f"<button class='primary'>Save summary</button></form>{latest}</section>"
    )


def strong_topic(db: Database, sub: str, topic: str | None) -> bool:
    return _marked(_topic_key(db), sub, topic)


SAMSUNG_STEP = (
    "On a Samsung phone, also add the app to Never sleeping apps (Settings, Battery, Background usage "
    "limits), or the phone can put it to sleep and stop your push notifications."
)


def _phone_html(state: AppState, sub: str, p: dict[str, Any]) -> str:
    topic = p["ntfy_topic"]
    if not strong_topic(state.db, sub, topic):
        topic = new_topic(state.db, sub)
        save_prefs(state.db, sub, ntfy_topic=topic)
    key = _esc(topic)
    return (
        f"<div class='phone' data-native-state='notificationsState' data-native-arg='{key}'>"
        "<h3>This phone</h3>"
        f"<p data-native-show='connected' hidden>{label('Connected', 'green', 'check')} This phone gets your "
        "push notifications, also while the app is closed. While it is connected, Android shows a quiet "
        f"notification called Always connected. {SAMSUNG_STEP}</p>"
        "<p data-native-show='blocked' hidden>Android has push notifications turned off for this app. "
        "Turn them on in Android's settings for the app, then press Get push notifications on this "
        "phone.</p>"
        "<p data-native-show='off' hidden>This phone doesn't get your push notifications yet. Press Get "
        "push notifications on this phone. Android may ask you to allow push notifications and to let "
        "the app run in the background. Allow both so push notifications arrive while the app is "
        f"closed. {SAMSUNG_STEP}</p>"
        "<div class='form-actions' data-native-show='off blocked' hidden>"
        f"<button type='button' class='btn-plain' data-native='startNotifications' data-native-arg='{key}' "
        f"data-native-auto>{icon('bell')}Get push notifications on this phone</button></div>"
        "<p class='ui-hint' data-native-show='' hidden>Update the app to get push notifications on "
        "this phone.</p>"
        "</div>"
    )


def _shown_as(value: str, push: bool) -> str:
    return "list" if value == "push" and not push else value


def shown_choices(p: dict[str, Any], *, push: bool) -> dict[str, str]:
    kinds = {f"deliver_{k.key}": _shown_as(p["deliver"].get(k.key, k.default), push) for k in KINDS.values()}
    return {**kinds, "ntfy_on": "1" if p["ntfy_on"] else ""}


def kinds_html(state: AppState, sub: str, p: dict[str, Any], *, push: bool) -> str:
    admin = state.notifier is not None and state.notifier.is_admin(sub)
    choices = DELIVERY if push else ("off", "list")
    rows = []
    for k in KINDS.values():
        if k.admin and not admin:
            continue
        if k.key == "price" and state.prices is None:
            continue
        now = _shown_as(p["deliver"].get(k.key, k.default), push)
        opts = "".join(
            f"<option value='{v}'{' selected' if v == now else ''}>{_esc(DELIVERY_WORDS[v])}</option>"
            for v in choices
        )
        fid = f"nf-{k.key}"
        rows.append(
            f"<div class='nf-kind'><span class='w'><label for='{fid}'>{_esc(k.name)}</label>"
            f"<small id='{fid}-h'>{_esc(k.hint)}</small></span>"
            f"<select id='{fid}' name='deliver_{k.key}' aria-describedby='{fid}-h'>{opts}</select></div>"
        )
    return "<fieldset class='nf-kinds'><legend>Each type of alert</legend>" + "".join(rows) + "</fieldset>"


def account_card_html(
    state: AppState,
    sub: str,
    csrf_in: str,
    *,
    ok: str | None = None,
    err: str | None = None,
    heading: bool = True,
) -> str:
    n = state.notifier
    h2 = "<h2 id='n-h'>Push notifications</h2>" if heading else ""
    p = prefs(state.db, sub)
    push = n is not None and n.enabled
    alerts = (
        "<p class='ui-hint nf-open'><a href='/notifications'>Open Alerts</a> to read, "
        "mark read or clear them.</p>"
    )
    named = "aria-labelledby='n-h'" if heading else "aria-label='Push notifications'"
    save = (
        "<div class='ui-actions form-save'><button class='primary'>"
        f"{'Save push notifications' if push else 'Save choices'}</button></div>"
    )
    if not push:
        return (
            f"{ACCOUNT_CSS}<section class='card nf-card' id='notifications' {named}>"
            f"<div class='gh'>{h2}</div>"
            "<p class='intro'>Choose which alerts show under Alerts (the bell). This gateway has no "
            "notification server set up, so the Android app can't get push notifications; the person who "
            f"runs this gateway can turn them on.</p>{alerts}"
            f"{_card_notice(ok, err, NOTIFY_NOTICES)}"
            f"<form method='post'>{csrf_in}<input type='hidden' name='action' value='notify_save'>"
            f"{page_read.field(shown_choices(p, push=False))}"
            f"{kinds_html(state, sub, p, push=False)}{save}</form></section>"
        )

    on = p["ntfy_on"] and bool(p["ntfy_topic"])
    if in_app():
        phone = _phone_html(state, sub, p) if on else ""
    else:
        phone = (
            "<p class='ui-hint'>Push notifications arrive in the gateway's Android app, also while it is "
            "closed. To get them, install the app "
            + (
                "from the <a href='/install?for=android'>Android app</a> page"
                if offer_android()
                else "on an Android phone"
            )
            + " and sign in. Then open this page in the app, tick Send me push notifications and press "
            "Save push notifications.</p>"
        )
    test = (
        "<div class='ui-actions nf-pair'>"
        f"<form method='post'>{csrf_in}<input type='hidden' name='action' value='notify_test'>"
        "<button class='btn-plain'>Send test</button></form>"
        f"<form method='post'>{csrf_in}<input type='hidden' name='action' value='notify_new_topic'>"
        "<button class='btn-plain' aria-describedby='n-disc'>Disconnect my phones</button></form></div>"
        "<p class='ui-hint' id='n-disc'>Disconnect my phones: your phones stop getting push notifications "
        "until each one is connected again.</p>"
        if on
        else ""
    )
    head = "" if in_app() else "<h3>Your phones</h3>"
    phones = f"<div class='part'>{head}{phone}{test}</div>" if phone or test else ""
    return (
        f"{ACCOUNT_CSS}<section class='card nf-card' id='notifications' {named}>"
        f"<div class='gh'>{h2}{label('On', 'green', 'check') if on else ''}</div>"
        "<p class='intro'>Every alert shows under Alerts (the bell), where you can read, mark read and clear "
        "it. Choose which types also come to your phone as a push notification. A push names its type and "
        "the deck or card first, and never lists your deck's cards. Reading an alert anywhere takes it off "
        f"your phones.</p>{alerts}"
        f"{_card_notice(ok, err, NOTIFY_NOTICES)}"
        f"<form method='post'>{csrf_in}<input type='hidden' name='action' value='notify_save'>"
        f"{page_read.field(shown_choices(p, push=True))}"
        f"<div class='ui-checks master'>{_master_box(p)}</div>"
        f"{kinds_html(state, sub, p, push=True)}{save}</form>"
        f"{phones}</section>"
        f"{_summary_html(state, sub, p, csrf_in, on=on, notice=_card_notice(ok, err, SUMMARY_NOTICES))}"
    )


def _master_box(p: dict[str, Any]) -> str:
    return (
        "<label><input type='checkbox' name='ntfy_on' value='1' aria-describedby='n-master'"
        f"{' checked' if p['ntfy_on'] else ''}><span>Send me push notifications</span></label>"
        "<p class='ui-hint nf-sub' id='n-master'>Off: nothing comes to your phones; every alert still shows "
        "under Alerts.</p>"
    )


def chosen_deliveries(data: dict[str, str]) -> dict[str, str]:
    if any(k.startswith("deliver_") for k in data):
        return {k: data[f"deliver_{k}"] for k in KINDS if data.get(f"deliver_{k}") in DELIVERY}
    return {kind: "push" if data.get(old) == "1" else UNTICKED[kind] for kind, old in OLD_SWITCHES.items()}


def _merged(data: dict[str, str], now: dict[str, str]) -> dict[str, str] | None:
    seen = page_read.read(data)
    typed = {k: data.get(k) or "" for k in now if seen and (k in data or k == "ntfy_on")}
    try:
        return {**data, **page_read.merged(typed, seen, now, {k: k for k in now})}
    except DeckError:
        return None


async def account_action(state: AppState, sub: str, action: str, data: dict[str, str]) -> str | None:
    if action == "notify_save":
        push = state.notifier is not None and state.notifier.enabled
        shown = shown_choices(prefs(state.db, sub), push=push)
        merged = _merged(data, shown)
        if merged is None:
            return "err=notify_changed"
        data = merged
        chosen = chosen_deliveries(data)
        changed = {k: v for k, v in chosen.items() if v != shown[f"deliver_{k}"]}
        n = state.notifier
        if n is None or not n.enabled:
            save_deliveries(state.db, sub, {k: ("list" if v == "push" else v) for k, v in changed.items()})
            return "ok=notify_saved"
        on = data.get("ntfy_on") == "1"
        alerts = chosen.get("archidekt") == "push"
        before = prefs(state.db, sub)
        current = before["ntfy_topic"]
        if on and alerts and not (before["ntfy_on"] and before["on_alerts"]):
            from .alerts_push import forget

            forget(state.db, sub)
        topic = (
            current if strong_topic(state.db, sub, current) else (new_topic(state.db, sub) if on else None)
        )
        save_prefs(state.db, sub, ntfy_on=on, **({"ntfy_topic": topic} if topic else {}))
        save_deliveries(state.db, sub, changed)
        if not on:
            if state.notifier is not None:
                state.notifier.kick(current)
            return "ok=notify_off"
        return "ok=notify_saved&connect=1" if in_app() else "ok=notify_saved"
    if action == "notify_new_topic":
        old = prefs(state.db, sub)["ntfy_topic"]
        save_prefs(state.db, sub, ntfy_topic=new_topic(state.db, sub))
        state.db.scrub_upgrade_copies(sub, "phone")
        if state.notifier is not None:
            state.notifier.kick(old)
        return "ok=notify_topic"
    if action == "notify_test":
        n = state.notifier
        p = prefs(state.db, sub)
        if n is None or not n.enabled or not p["ntfy_on"] or not p["ntfy_topic"]:
            return "err=notify_test_failed"
        if not n.test_allowed(sub):
            return "err=notify_test_wait"
        ok = await n.send(
            sub,
            "test",
            "Test from your MTG gateway",
            "Push notifications work. This is the only test message.",
            "/account/details/notifications",
        )
        return "ok=notify_test_sent" if ok else "err=notify_test_failed"
    if action == "summary_send":
        n = state.notifier
        p = prefs(state.db, sub)
        if n is None or not n.enabled or state.summaries is None:
            return "err=summary_off"
        if not p["ntfy_on"] or not p["ntfy_topic"] or p["summary_every"] == "off":
            return "err=summary_send_failed"
        if not n.summary_allowed(sub):
            return "err=summary_send_wait"
        ok = await state.summaries.send(sub, "day" if p["summary_every"] == "daily" else "week")
        return "ok=summary_sent" if ok else "err=summary_send_failed"
    if action == "summary_save":
        if state.notifier is None or not state.notifier.enabled:
            return "err=summary_off"
        merged = _merged(data, {"summary_every": prefs(state.db, sub)["summary_every"]})
        if merged is None:
            return "err=summary_changed"
        data = merged
        try:
            save_prefs(state.db, sub, summary_every=data.get("summary_every", "off"))
        except ValueError:
            return "err=summary_invalid"
        return "ok=summary_saved"
    return None
