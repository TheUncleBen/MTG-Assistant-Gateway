from __future__ import annotations

import datetime as _dt
import logging
from typing import TYPE_CHECKING, Any, Literal

from . import notify
from . import prices as _prices
from .forge import FINAL_STATES
from .prices import day_of, days_before, money, pct_change

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .db import Database
    from .notify import Notifier
    from .prices import PriceService

logger = logging.getLogger(__name__)

SENT = "-sent"
PERIODS = {"day": 1, "week": 7}


def _start_ts(day: str) -> int:
    return int(_dt.datetime.combine(_dt.date.fromisoformat(day), _dt.time(), tzinfo=_dt.UTC).timestamp())


class Summaries:
    def __init__(self, db: Database, prices: PriceService | None, notifier: Notifier | None, public_url: str):
        self.db = db
        self.prices = prices
        self.notifier = notifier
        self.public_url = public_url.rstrip("/")
        self.unsent = 0
        self._round_day = ""

    def build(self, sub: str, period: str = "week") -> dict[str, Any]:
        if period not in PERIODS:
            period = "week"
        today = day_of(_prices.now())
        since = days_before(today, PERIODS[period])
        since_ts = _start_ts(since)
        cards = []
        watched = self.prices is not None
        views = self.prices.card_summaries(sub) if self.prices is not None else []
        if views:
            self.prices.card_histories(views, PERIODS[period] + 31)
        for view in views:
            w = view
            hist = [h for h in view["history"] if h["price"] is not None]
            if not hist:
                continue
            before = next((h["price"] for h in reversed(hist) if h["day"] <= since), hist[0]["price"])
            cards.append(
                {
                    "name": w["name"],
                    "watch_id": w.get("watch_id"),
                    "set": w.get("set"),
                    "collector_number": w.get("collector_number"),
                    "finish": w["finish"],
                    "currency": view["currency"],
                    "from": before,
                    "to": hist[-1]["price"],
                    "change_pct": pct_change(before, hist[-1]["price"]),
                }
            )
        cards.sort(key=lambda c: -abs(c["change_pct"] or 0))
        decks = []
        for d in self.prices.watched_decks(sub) if self.prices is not None else []:
            rows = [r for r in self.prices.deck_series(sub, d["deck_id"], PERIODS[period] + 31) if r["usd"]]
            if not rows:
                continue
            before = next((r["usd"] for r in reversed(rows) if r["day"] <= since), rows[0]["usd"])
            decks.append(
                {
                    "deck_id": d["deck_id"],
                    "name": d["deck_name"],
                    "from": before,
                    "to": rows[-1]["usd"],
                    "change_pct": pct_change(before, rows[-1]["usd"]),
                }
            )
        finals = tuple(FINAL_STATES)
        with self.db._lock:
            c = self.db._conn
            present = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            reports = (
                [
                    dict(r)
                    for r in c.execute(
                        "SELECT id AS report_id, deck_id, deck_name, taken_at FROM reports "
                        "WHERE owner_sub = ? AND taken_at >= ? AND (forge_state IS NULL OR forge_state IN "
                        f"({','.join('?' * len(finals))})) ORDER BY taken_at DESC LIMIT 20",
                        (sub, since_ts, *finals),
                    )
                ]
                if "reports" in present
                else []
            )
            waiting = c.execute(
                "SELECT COUNT(*) FROM proposals WHERE owner_sub = ? AND state = 'pending' "
                "AND expires_at >= ?",
                (sub, int(_prices.now())),
            ).fetchone()[0]
            applied = c.execute(
                "SELECT COUNT(*) FROM proposals WHERE owner_sub = ? AND state = 'applied' "
                "AND applied_at >= ?",
                (sub, since_ts),
            ).fetchone()[0]
        out: dict[str, Any] = {
            "period": period,
            "from_day": since,
            "to_day": today,
            "cards": cards,
            "decks": decks,
            "reports_finished": [
                {**r, "url": f"{self.public_url}/history/reports/{r['report_id']}"} for r in reports
            ],
            "proposals_waiting": waiting,
            "proposals_applied": applied,
            "watchlists": watched,
            "account_url": f"{self.public_url}/account/details/notifications#summary",
            "written_by": "the gateway, from its own data (no AI)",
        }
        out["text"] = text(out)
        return out

    async def send(self, sub: str, period: str, *, ukey: str | None = None) -> bool:
        if self.notifier is None or not self.notifier.enabled:
            return False
        today = day_of(_prices.now())
        if ukey is None and self._round_day == today and self._alert(sub, [today]) is None:
            ukey = _ukey(today)
        summary = self.build(sub, period)
        ok = await self.notifier.send(
            sub,
            "summary",
            push_title(summary),
            short_text(summary),
            "/account/details/notifications#summary",
            ukey=ukey,
        )
        if ok:
            self._through(sub, ukey or _ukey(today))
        return ok

    def _through(self, sub: str, ukey: str) -> None:
        with self.db.tx() as c:
            c.execute(
                "UPDATE gateway_alerts SET ukey = ? WHERE sub = ? AND ukey = ?", (ukey + SENT, sub, ukey)
            )

    def _alert(self, sub: str, days: list[str]) -> dict[str, Any] | None:
        keys = [_ukey(d) + end for d in days for end in ("", SENT)]
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT id, title, message, ukey, read_at, dismissed_at FROM gateway_alerts WHERE sub = ? "
                f"AND ukey IN ({','.join('?' * len(keys))}) ORDER BY id DESC LIMIT 1",
                (sub, *keys),
            ).fetchone()
        return None if row is None else dict(row)

    async def _delivered(self, sub: str, period: str, day: str) -> bool | None:
        prefs = notify.prefs(self.db, sub)
        made = self._alert(sub, [day])
        if made is None:
            ok = await self.send(sub, period, ukey=_ukey(day))
            return True if ok else None if prefs["deliver"].get("summary", "push") != "push" else False
        done = str(made["ukey"]).endswith(SENT)
        if (
            done
            or made["read_at"]
            or made["dismissed_at"]
            or prefs["deliver"].get("summary", "push") != "push"
        ):
            return None
        ok = await self.notifier.publish(
            prefs["ntfy_topic"],
            made["title"],
            made["message"],
            f"/notifications/open/{made['id']}",
            tags=notify.TAGS.get("summary", ""),
            group=f"a-{made['id']}",
        )
        if ok:
            self._through(sub, made["ukey"])
        return ok

    async def send_due(self, day: str) -> int:
        self.unsent = 0
        self._round_day = day
        if self.notifier is None or not self.notifier.enabled:
            return 0
        today = _dt.date.fromisoformat(day)
        monday = (today - _dt.timedelta(days=today.weekday())).isoformat()
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT sub, summary_every, summary_sent_day FROM notify_prefs "
                "WHERE ntfy_on = 1 AND ntfy_topic IS NOT NULL "
                "AND summary_every != 'off' AND (summary_sent_day IS NULL OR summary_sent_day != ?)",
                (day,),
            ).fetchall()
        sent = 0
        for r in rows:
            if r["summary_every"] == "weekly":
                last = r["summary_sent_day"]
                if (last is None and today.weekday() != 0) or (last is not None and last >= monday):
                    continue
                earlier = [(today - _dt.timedelta(days=n + 1)).isoformat() for n in range(today.weekday())]
                if earlier and self._alert(r["sub"], earlier) is not None:
                    continue
            period = "day" if r["summary_every"] == "daily" else "week"
            try:
                ok = await self._delivered(r["sub"], period, day)
            except Exception:
                logger.exception("summary failed for one member")
                self.unsent += 1
                continue
            if ok is False:
                self.unsent += 1
                continue
            with self.db.tx() as c:
                c.execute("UPDATE notify_prefs SET summary_sent_day = ? WHERE sub = ?", (day, r["sub"]))
            sent += bool(ok)
        return sent


def _ukey(day: str) -> str:
    return f"summary-{day}"


def _day(day: str, today: str) -> str:
    d = _dt.date.fromisoformat(day)
    shown = f"{d.strftime('%b')} {d.day}"
    return shown if d.year == _dt.date.fromisoformat(today).year else f"{shown}, {d.year}"


def _signed(pct: float | None) -> str:
    return "no change" if not pct else f"{pct:+g}%"


def text(s: dict[str, Any]) -> str:
    span = "today" if s["period"] == "day" else "this week"
    lines = [f"Summary for {_day(s['from_day'], s['to_day'])} to {_day(s['to_day'], s['to_day'])}."]
    if s.get("watchlists") is False:
        pass
    elif s["cards"]:
        moves = [c for c in s["cards"] if c["change_pct"]]
        lines.append(f"Watched cards: {len(s['cards'])}, {len(moves)} changed price {span}.")
        twice = _names_twice(s["cards"])
        for c in s["cards"][:5]:
            if c["change_pct"]:
                lines.append(
                    f"- {c['name']}{_which(c) if c['name'] in twice else ''}"
                    f"{'' if c['finish'] == 'nonfoil' else ' (' + c['finish'] + ')'}: "
                    f"{money(c['from'], c['currency'])} to {money(c['to'], c['currency'])} "
                    f"({_signed(c['change_pct'])})"
                )
    else:
        lines.append("Watched cards: none priced yet.")
    for d in s["decks"]:
        lines.append(
            f"Deck {d['name']}: {money(d['from'])} to {money(d['to'])} ({_signed(d['change_pct'])})."
        )
    n = len(s["reports_finished"])
    lines.append(f"Deck reports finished: {n}.")
    lines.append(f"Proposals waiting for you: {s['proposals_waiting']}. Applied: {s['proposals_applied']}.")
    return "\n".join(lines)


def _names_twice(cards: list[dict[str, Any]]) -> set[str]:
    seen: dict[str, int] = {}
    for c in cards:
        seen[c["name"]] = seen.get(c["name"], 0) + 1
    return {n for n, k in seen.items() if k > 1}


def _which(c: dict[str, Any]) -> str:
    if c.get("set") and c.get("collector_number"):
        return f" {str(c['set']).upper()} {c['collector_number']}"
    return " cheapest printing"


def push_title(s: dict[str, Any]) -> str:
    return notify.push_title(
        "summary", f"{'Daily' if s['period'] == 'day' else 'Weekly'}, {_day(s['to_day'], s['to_day'])}"
    )


def _count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def short_text(s: dict[str, Any]) -> str:
    parts = []
    if s["cards"]:
        top = s["cards"][0]
        parts.append(_count(len(s["cards"]), "watched card"))
        if top["change_pct"]:
            parts.append(f"Biggest move: {top['name']} {_signed(top['change_pct'])}")
    if s["decks"]:
        start = sum(d["from"] or 0 for d in s["decks"])
        end = sum(d["to"] or 0 for d in s["decks"])
        decks = _count(len(s["decks"]), "watched deck")
        parts.append(f"{decks} worth {money(end)} ({_signed(pct_change(start, end))})")
    if s["reports_finished"]:
        parts.append(f"{_count(len(s['reports_finished']), 'report')} finished")
    waiting, applied = s["proposals_waiting"], s["proposals_applied"]
    if waiting and applied:
        parts.append(f"{_count(waiting, 'proposal')} waiting, {applied} applied")
    elif waiting:
        parts.append(f"{_count(waiting, 'proposal')} waiting")
    elif applied:
        parts.append(f"{_count(applied, 'proposal')} applied")
    return ". ".join(parts) + "." if parts else "Nothing new."


def add_summary_tool(server: MCPServer, state: AppState) -> None:
    from mcp.server.auth.middleware.auth_context import get_access_token

    @server.tool(
        name="get_summary",
        title="Get my summary",
        description=(
            "The member's plain summary of the last day or week (period): watched card prices that "
            "moved (cards; cards_unchanged counts the rest), watched deck values, reports finished, "
            "proposals waiting and applied, and the same as sentences in text, written by the gateway "
            "without AI. Put it in your own words. Read-only."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": False},
    )
    async def get_summary(period: Literal["day", "week"] = "week") -> dict[str, object]:
        token = get_access_token()
        if token is None or not token.subject:
            raise RuntimeError("no authenticated user on this request")
        return {"ok": True, **tool_view(state.summaries.build(token.subject, period))}


def tool_view(s: dict[str, Any]) -> dict[str, Any]:
    moved = [c for c in s["cards"] if c["change_pct"]]
    return {**s, "cards": moved, "cards_unchanged": len(s["cards"]) - len(moved)}


__all__ = ["PERIODS", "Summaries", "add_summary_tool", "short_text", "text", "tool_view"]
