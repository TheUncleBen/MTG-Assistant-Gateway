from __future__ import annotations

import asyncio
import datetime as _dt
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from . import dbwait, notify, refusals, watch_undo
from .binder_prices import BINDER_PAGE_SIZE, PRICED_FOR_DAYS, BinderStore
from .decklist import clean_text
from .decks import DeckError, _clean_deck_id, owns_deck
from .theme import natural_key, plural
from .watch_undo import Receipt, Undone

if TYPE_CHECKING:
    from .config import Settings
    from .db import Database
    from .decks import DeckService
    from .notify import Notifier
    from .scan.scryfall import ScryfallClient

logger = logging.getLogger(__name__)

FINISHES = ("nonfoil", "foil", "etched")
FINISH_NAMES = {"nonfoil": "Normal", "foil": "Foil", "etched": "Etched"}
PRICE_KEYS = ("usd", "usd_foil", "usd_etched", "eur", "eur_foil")
FINISH_KEYS = {
    "nonfoil": ("usd", "eur"),
    "foil": ("usd_foil", "eur_foil"),
    "etched": ("usd_etched", None),
}
SET_RE = re.compile(r"^[a-z0-9]{2,6}$")
NUMBER_RE = re.compile(r"^[A-Za-z0-9★†Φ*-]{1,10}$")
MAX_NAME = 150
LOOP_EVERY = 900.0
FIRST_DELAY = 60.0
CHEAPEST = "min:"
CHANGE_DAYS = (1, 7, 30)
_PRICED_IN = {
    "nonfoil": "coalesce(usd, eur)",
    "foil": "coalesce(usd_foil, eur_foil)",
    "etched": "usd_etched",
}
_USD_IN = "CASE {w}.finish WHEN 'foil' THEN {p}.usd_foil WHEN 'etched' THEN {p}.usd_etched ELSE {p}.usd END"
_EUR_IN = "CASE {w}.finish WHEN 'foil' THEN {p}.eur_foil WHEN 'etched' THEN NULL ELSE {p}.eur END"
SUMMARIES_KEPT = 16
DEFAULT_ALERTS: dict[str, float] = {"drop": 10.0, "rise": 20.0, "floor": 0.5}
ALERT_KINDS = ("pct", "above", "below", "drop", "rise")
DEFAULT_KEYS = (*ALERT_KINDS, "floor")
STOPPED_KEEP = watch_undo.KEEP
NONE_WATCHED = "None of the selected cards is watched any more, so nothing was saved."
ALERT_COLUMNS = {
    "pct": "alert_pct",
    "above": "alert_above",
    "below": "alert_below",
    "drop": "alert_drop_pct",
    "rise": "alert_rise_pct",
}
MAX_LISTS = watch_undo.MAX_LISTS
MOST_DROP = 99
MAX_BULK = 5000
TOO_MANY_PICKED = (
    f"Select changes at most {MAX_BULK:,} cards at a time, so nothing was changed. Select fewer and go on "
    "with the rest after."
)
MAX_LIST_NAME = 40
NO_LIST = ""


def set_line(set_code: str | None, number: str | None) -> str:
    return " ".join(p for p in ((set_code or "").upper(), f"#{number}" if number else "") if p)


def finish_names(finishes: list[str]) -> str:
    order = [*FINISHES, *sorted(set(finishes) - set(FINISHES))]
    return ", ".join(FINISH_NAMES.get(f, f) for f in order if f in finishes)


def now() -> float:
    return time.time()


def day_of(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts, _dt.UTC).date().isoformat()


def days_before(day: str, n: int) -> str:
    return (_dt.date.fromisoformat(day) - _dt.timedelta(days=n)).isoformat()


def finish_of(modifier: str | None) -> str:
    m = (modifier or "").strip().lower()
    return m if m in ("foil", "etched") else "nonfoil"


def _price(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out >= 0 else None


def point_of(card: dict[str, Any]) -> dict[str, float | None]:
    prices = card.get("prices") if isinstance(card.get("prices"), dict) else {}
    return {k: _price(prices.get(k)) for k in PRICE_KEYS}


def price_for(point: dict[str, Any] | None, finish: str, currency: str = "usd") -> float | None:
    if not point:
        return None
    usd_key, eur_key = FINISH_KEYS.get(finish, FINISH_KEYS["nonfoil"])
    key = usd_key if currency == "usd" else eur_key
    return point.get(key) if key else None


def headline(point: dict[str, Any] | None, finish: str) -> tuple[float | None, str]:
    usd = price_for(point, finish, "usd")
    if usd is not None:
        return usd, "usd"
    return price_for(point, finish, "eur"), "eur"


def money(value: float | None, currency: str = "usd") -> str:
    if value is None:
        return "no price"
    return f"${value:,.2f}" if currency == "usd" else f"€{value:,.2f}"


def pct_change(before: float | None, after: float | None) -> float | None:
    if before is None or after is None or before <= 0:
        return None
    return round((after - before) / before * 100, 1)


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _ident(c: dict[str, Any]) -> dict[str, str] | None:
    if c.get("uid"):
        return {"id": str(c["uid"])}
    if c.get("set") and c.get("cn"):
        return {"set": str(c["set"]), "collector_number": str(c["cn"])}
    if not str(c.get("name") or "").strip():
        return None
    if c.get("set"):
        return {"name": str(c["name"]), "set": str(c["set"])}
    return {"name": str(c["name"])}


def _ident_key(ident: dict[str, str]) -> tuple[str, ...]:
    if "id" in ident:
        return ("id", ident["id"].lower())
    if "collector_number" in ident:
        return ("print", ident["set"].lower(), ident["collector_number"].lower())
    return ("name", _norm(ident["name"]), ident.get("set", "").lower())


def _card_keys(card: dict[str, Any]) -> list[tuple[str, ...]]:
    keys: list[tuple[str, ...]] = [("id", str(card.get("id", "")).lower())]
    s, n = str(card.get("set", "")).lower(), str(card.get("collector_number", "")).lower()
    keys.append(("print", s, n))
    names = {str(card.get("name", ""))}
    names.add(str(card.get("name", "")).split(" // ")[0])
    for name in names:
        keys.append(("name", _norm(name), ""))
        keys.append(("name", _norm(name), s))
    return keys


DECK_VALUE_SOURCE = (
    "Scryfall's daily prices (TCGplayer's, in US dollars) for the printing and finish of each card"
)

FOLLOWS_NAME = (
    "the cheapest printing in this finish at each daily check, which can change; watch a set and "
    "collector number to price one printing"
)


def series_key(w: dict[str, Any]) -> str | None:
    if not w.get("set_code") and w.get("oracle_id"):
        return CHEAPEST + str(w["oracle_id"])
    return w.get("scryfall_id") or None


def _oracle(card: dict[str, Any]) -> str:
    faces = card.get("card_faces") if isinstance(card.get("card_faces"), list) else []
    oid = card.get("oracle_id") or (faces[0].get("oracle_id") if faces and isinstance(faces[0], dict) else "")
    return str(oid or "")


def cheapest_point(cards: list[dict[str, Any]]) -> dict[str, float | None]:
    out: dict[str, float | None] = dict.fromkeys(PRICE_KEYS)
    for card in cards:
        for k, v in point_of(card).items():
            if v is not None and (out[k] is None or v < out[k]):
                out[k] = v
    return out


def cheapest_printing(cards: list[dict[str, Any]], finish: str) -> dict[str, Any] | None:
    for currency in ("usd", "eur"):
        priced = [(v, c) for c in cards if (v := price_for(point_of(c), finish, currency)) is not None]
        if priced:
            return min(priced, key=lambda x: (x[0], str(x[1].get("set")), str(x[1].get("collector_number"))))[
                1
            ]
    return None


class PriceService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        decks: DeckService,
        scryfall: Callable[[], ScryfallClient | None],
        notifier: Notifier | None = None,
    ):
        self.settings = settings
        self.db = db
        self.decks = decks
        self._scryfall = scryfall
        self.notifier = notifier
        self.undos = watch_undo.Kept()
        self._run_lock = asyncio.Lock()
        self.binder = BinderStore(db)
        self._summaries: dict[str, tuple[tuple[int, int, str], list[dict[str, Any]]]] = {}
        self.read_binder: Callable[[str], Awaitable[tuple[list[dict[str, Any]], bool]]] | None = None
        self.first_reads: set[str] = set()
        self.first_read_failed: set[str] = set()
        self._reading: set[asyncio.Task[None]] = set()

    def _limit(self, key: str) -> int:
        live = getattr(self.decks, "live", None)
        return int(live.get(key)) if live is not None else int(getattr(self.settings, key))

    def _rows(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.db._lock:
            return [dict(r) for r in self.db._conn.execute(sql, args).fetchall()]

    def _records(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.db._lock:
            cur = self.db._conn.cursor()
            cur.row_factory = None
            cur.execute(sql, args)
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r, strict=True)) for r in cur.fetchall()]

    def points(self, scryfall_id: str | None, days: int = 365) -> list[dict[str, Any]]:
        if not scryfall_id:
            return []
        since = days_before(day_of(now()), max(1, days) - 1)
        return self._rows(
            "SELECT day, usd, usd_foil, usd_etched, eur, eur_foil FROM price_points "
            "WHERE scryfall_id = ? AND day >= ? ORDER BY day",
            (scryfall_id, since),
        )

    def _changes(self, series: list[tuple[str, float | None]]) -> dict[str, Any]:
        known = [(d, v) for d, v in series if v is not None]
        if not known:
            return {"price": None, "day": None}
        last_day, last = known[-1]
        out: dict[str, Any] = {"price": last, "day": last_day}
        for n in (1, 7, 30):
            cutoff = days_before(last_day, n)
            before = next((v for d, v in reversed(known) if d <= cutoff), None)
            out[f"change_{n}d_pct"] = pct_change(before, last)
        return out

    def _since(self, days: int) -> str:
        return days_before(day_of(now()), max(1, days) - 1)

    def _card_head(self, w: dict[str, Any]) -> dict[str, Any]:
        cheapest = None
        if not w.get("set_code") and w.get("cheapest_set"):
            cheapest = {"set": w["cheapest_set"], "collector_number": w.get("cheapest_cn") or ""}
        return {
            "watch_id": w["id"],
            "name": w["name"],
            "set": w["set_code"] or None,
            "collector_number": w["collector_number"] or None,
            "finish": w["finish"],
            "cheapest": cheapest,
            "alerts": {k: w[c] for k, c in ALERT_COLUMNS.items() if w.get(c) is not None},
            "list": w.get("list_name") or NO_LIST,
            "added_price": w.get("added_price"),
            "added_currency": w.get("added_currency") or "usd",
            "priced": bool(series_key(w)),
            "uses_defaults": bool(w.get("uses_defaults")),
            **({} if w["set_code"] else {"follows": FOLLOWS_NAME}),
        }

    def card_view(self, w: dict[str, Any], days: int = 90) -> dict[str, Any]:
        pts = self.points(series_key(w), days)
        cur = headline(pts[-1], w["finish"])[1] if pts else "usd"
        series = [(p["day"], price_for(p, w["finish"], cur)) for p in pts]
        return {
            **self._card_head(w),
            "floor": float(self.defaults_of(w["sub"]).get("floor") or 0) if w.get("sub") else 0.0,
            "currency": cur,
            **self._changes(series),
            "history": [{"day": d, "price": v} for d, v in series],
        }

    def watched_cards(self, sub: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM watch_cards WHERE sub = ? ORDER BY name, set_code, finish", (sub,))

    def watched_names(self, sub: str) -> list[str]:
        rows = self._rows("SELECT DISTINCT name FROM watch_cards WHERE sub = ?", (sub,))
        return sorted((r["name"] for r in rows), key=natural_key)

    def watched_decks(self, sub: str) -> list[dict[str, Any]]:
        return self._rows("SELECT * FROM watch_decks WHERE sub = ? ORDER BY deck_name, deck_id", (sub,))

    def deck_series(self, sub: str, deck_id: str, days: int = 365) -> list[dict[str, Any]]:
        since = days_before(day_of(now()), max(1, days) - 1)
        return self._rows(
            "SELECT day, usd, eur, cards, priced FROM deck_values WHERE sub = ? AND deck_id = ? AND day >= ? "
            "ORDER BY day",
            (sub, deck_id, since),
        )

    def _deck_head(self, d: dict[str, Any]) -> dict[str, Any]:
        cards = json.loads(d.get("cards_json") or "[]")
        return {
            "deck_id": d["deck_id"],
            "name": d["deck_name"],
            "cards": sum(int(c.get("qty") or 0) for c in cards if isinstance(c, dict)),
            "currency": "usd",
            "price_source": DECK_VALUE_SOURCE,
            "refreshed_at": d.get("refreshed_at"),
        }

    def deck_view(self, sub: str, d: dict[str, Any], days: int = 90) -> dict[str, Any]:
        rows = self.deck_series(sub, d["deck_id"], days)
        return {
            **self._deck_head(d),
            **self._changes([(r["day"], r["usd"]) for r in rows]),
            "history": [{"day": r["day"], "price": r["usd"], "eur": r["eur"]} for r in rows],
        }

    def card_summaries(self, sub: str) -> list[dict[str, Any]]:
        stamp = (*self.db.watchlist_stamp(sub), day_of(now()))
        kept = self._summaries.get(sub)
        floor = float(self.defaults_of(sub).get("floor") or 0)
        if kept is not None and kept[0] == stamp:
            return [dict(v, floor=floor) for v in kept[1]]
        out = self._card_summaries(sub)
        while len(self._summaries) >= SUMMARIES_KEPT:
            self._summaries.pop(next(iter(self._summaries)))
        self._summaries[sub] = (stamp, out)
        return [dict(v, floor=floor) for v in out]

    def _card_summaries(self, sub: str) -> list[dict[str, Any]]:
        span = self._since(366)
        priced = (
            "(CASE {w}.finish "
            + " ".join(f"WHEN '{f}' THEN {col}" for f, col in _PRICED_IN.items())
            + " END) IS NOT NULL"
        )
        usd, eur = _USD_IN.format(w="m", p="p"), _EUR_IN.format(w="m", p="p")
        in_cur = f"CASE WHEN m.u0 IS NOT NULL THEN {usd} ELSE {eur} END"

        def before(n: int) -> str:
            return (
                f"(SELECT {in_cur} FROM price_points p WHERE p.scryfall_id = m.pkey AND p.day <= "
                f"date(m.d0, '-{n} day') AND p.day >= ? AND {priced.format(w='m')} "
                f"ORDER BY p.day DESC LIMIT 1) AS b{n}"
            )

        rows = self._records(
            "WITH w AS MATERIALIZED (SELECT watch_cards.*, CASE WHEN set_code = '' AND oracle_id IS "
            f"NOT NULL THEN '{CHEAPEST}' || oracle_id ELSE scryfall_id END AS pkey FROM watch_cards "
            "WHERE sub = ?), "
            "d AS MATERIALIZED (SELECT w.*, (SELECT p.day FROM price_points p WHERE p.scryfall_id = w.pkey "
            f"AND p.day >= ? AND {priced.format(w='w')} ORDER BY p.day DESC LIMIT 1) AS d0 FROM w), "
            f"m AS MATERIALIZED (SELECT d.*, {_USD_IN.format(w='d', p='q')} AS u0, "
            f"{_EUR_IN.format(w='d', p='q')} AS e0 FROM d LEFT JOIN price_points q ON q.scryfall_id = "
            "d.pkey AND q.day = d.d0) "
            f"SELECT m.*, {', '.join(before(n) for n in CHANGE_DAYS)} FROM m "
            "ORDER BY m.name, m.set_code, m.finish",
            (sub, span, *(span for _ in CHANGE_DAYS)),
        )
        owned = {
            r["n"]: int(r["q"] or 0)
            for r in self._rows(
                "SELECT lower(name) AS n, SUM(quantity) AS q FROM binder_records WHERE sub = ? "
                "GROUP BY lower(name)",
                (sub,),
            )
        }
        out = []
        for r in rows:
            view = self._card_head(r)
            view.update(currency="usd", price=None, day=None, key=r["pkey"], scryfall_id=r.get("scryfall_id"))
            view["owned"] = owned.get(_norm(r["name"]), 0) if owned else 0
            if r["d0"] is not None:
                cur = "usd" if r["u0"] is not None else "eur"
                price = r["u0"] if cur == "usd" else r["e0"]
                view.update(currency=cur, price=price, day=r["d0"])
                for n in CHANGE_DAYS:
                    view[f"change_{n}d_pct"] = pct_change(r[f"b{n}"], price)
            out.append(view)
        return out

    def card_histories(self, views: list[dict[str, Any]], days: int = 30) -> None:
        keys = sorted({v["key"] for v in views if v.get("key")})
        pts: dict[str, list[dict[str, Any]]] = {}
        counts: dict[str, dict[str, int]] = {}
        since, year = self._since(days), self._since(365)
        for i in range(0, len(keys), 500):
            chunk = keys[i : i + 500]
            marks = ",".join("?" * len(chunk))
            for r in self._rows(
                "SELECT scryfall_id, day, usd, usd_foil, usd_etched, eur, eur_foil FROM price_points "
                f"WHERE scryfall_id IN ({marks}) AND day >= ? ORDER BY day",
                (*chunk, since),
            ):
                pts.setdefault(r.pop("scryfall_id"), []).append(r)
            for r in self._rows(
                "SELECT scryfall_id, COUNT(usd) AS usd, COUNT(usd_foil) AS usd_foil, COUNT(usd_etched) AS "
                "usd_etched, COUNT(eur) AS eur, COUNT(eur_foil) AS eur_foil FROM price_points "
                f"WHERE scryfall_id IN ({marks}) AND day >= ? GROUP BY scryfall_id",
                (*chunk, year),
            ):
                counts[r.pop("scryfall_id")] = r
        for v in views:
            cur = v.get("currency") or "usd"
            v["history"] = [
                {"day": p["day"], "price": price_for(p, v["finish"], cur)}
                for p in pts.get(v.get("key") or "", [])
            ]
            usd_key, eur_key = FINISH_KEYS.get(v["finish"], FINISH_KEYS["nonfoil"])
            column = usd_key if cur == "usd" else eur_key
            v["full_days"] = int((counts.get(v.get("key") or "") or {}).get(column or "", 0) or 0)

    def deck_summaries(self, sub: str) -> list[dict[str, Any]]:
        span = self._since(366)

        def nth(n: int) -> str:
            return (
                "(SELECT json_array(v.day, v.usd) FROM deck_values v WHERE v.sub = k.sub AND v.deck_id = "
                "k.deck_id AND v.usd IS NOT NULL AND v.day >= ? AND v.day <= "
                f"date(json_extract(k.p0, '$[0]'), '-{n} day') ORDER BY v.day DESC LIMIT 1)"
            )

        rows = self._rows(
            f"SELECT k.*, {nth(1)} AS p1, {nth(7)} AS p7, {nth(30)} AS p30 FROM (SELECT d.*, "
            "(SELECT json_array(v.day, v.usd) FROM deck_values v WHERE v.sub = d.sub AND "
            "v.deck_id = d.deck_id AND v.usd IS NOT NULL AND v.day >= ? ORDER BY v.day DESC LIMIT 1) "
            "AS p0 FROM watch_decks d WHERE d.sub = ?) k ORDER BY k.deck_name, k.deck_id",
            (span, span, span, span, sub),
        )
        out = []
        for r in rows:
            view = {**self._deck_head(r), "price": None, "day": None}
            if r["p0"]:
                day, price = json.loads(r["p0"])
                view.update(price=price, day=day)
                for n in CHANGE_DAYS:
                    before = json.loads(r[f"p{n}"])[1] if r[f"p{n}"] else None
                    view[f"change_{n}d_pct"] = pct_change(before, price)
            out.append(view)
        return out

    def deck_histories(self, sub: str, views: list[dict[str, Any]], days: int = 30) -> None:
        ids = sorted({str(v["deck_id"]) for v in views})
        if not ids:
            return
        marks = ",".join("?" * len(ids))
        rows = self._rows(
            f"SELECT deck_id, day, usd, eur FROM deck_values WHERE sub = ? AND deck_id IN ({marks}) "
            "AND day >= ? ORDER BY day",
            (sub, *ids, self._since(days)),
        )
        counts = {
            r["deck_id"]: int(r["n"])
            for r in self._rows(
                f"SELECT deck_id, COUNT(usd) AS n FROM deck_values WHERE sub = ? AND deck_id IN ({marks}) "
                "AND day >= ? GROUP BY deck_id",
                (sub, *ids, self._since(365)),
            )
        }
        by: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            by.setdefault(r["deck_id"], []).append({"day": r["day"], "price": r["usd"], "eur": r["eur"]})
        for v in views:
            v["history"] = by.get(str(v["deck_id"]), [])
            v["full_days"] = counts.get(str(v["deck_id"]), 0)

    def owned_history(self, sub: str, scryfall_id: str, finish: str = "nonfoil") -> dict[str, Any] | None:
        where = self.binder.owned_where(sub, scryfall_id)
        if not where:
            return None
        finish = finish if finish in FINISH_KEYS else "nonfoil"
        pts = self.binder.history(scryfall_id, self._since(365))
        cur = headline(pts[-1], finish)[1] if pts else "usd"
        series = [(p["day"], price_for(p, finish, cur)) for p in pts]
        return {
            "where": where,
            "finish": finish,
            "currency": cur,
            **self._changes(series),
            "history": [{"day": d, "price": v} for d, v in series],
        }

    def limits(self) -> dict[str, int]:
        return {"cards": self._limit("watch_max_cards") or None, "decks": self._limit("watch_max_decks")}

    def overview(self, sub: str, days: int = 90, *, history: bool = True) -> dict[str, Any]:
        s = self.settings
        cards, decks = self.card_summaries(sub), self.deck_summaries(sub)
        if history:
            self.card_histories(cards, days)
            self.deck_histories(sub, decks, days)
        for v in cards:
            v.pop("key", None)
            v.pop("scryfall_id", None)
        return {
            "cards": cards,
            "decks": decks,
            "lists": self.lists(sub),
            "limits": self.limits(),
            "checked_daily_at_utc": f"{s.price_hour_utc:02d}:00",
        }

    def find(self, sub: str, ref: str) -> list[dict[str, Any]]:
        ref = (ref or "").strip()
        rows = self._rows("SELECT * FROM watch_cards WHERE sub = ? AND id = ?", (sub, ref))
        if rows:
            return rows
        return [w for w in self.watched_cards(sub) if _norm(w["name"]) == _norm(ref)]

    def _scry(self) -> ScryfallClient:
        client = self._scryfall()
        if client is None:
            raise DeckError("unavailable", "Card lookup is switched off on this gateway.")
        return client

    async def watch_card(
        self,
        sub: str,
        name: str,
        *,
        set_code: str | None = None,
        collector_number: str | None = None,
        finish: str = "nonfoil",
        alert_pct: float | None = None,
        alert_above: float | None = None,
        alert_below: float | None = None,
        alert_drop: float | None = None,
        alert_rise: float | None = None,
        keep_alerts: bool = False,
        clear_alerts: bool = False,
        default_pct: float | None = None,
        defaults: dict[str, Any] | None = None,
        list_name: str | None = None,
        list_picked: bool = False,
    ) -> dict[str, Any]:
        name = clean_text(name or "").strip()[:MAX_NAME]
        set_code = (set_code or "").strip().lower()
        number = (collector_number or "").strip()
        finish = (finish or "nonfoil").strip().lower()
        if finish == "normal":
            finish = "nonfoil"
        if not name and not (set_code and number):
            raise DeckError("invalid", "Give the card's name (and optionally its set code and number).")
        if set_code and not SET_RE.fullmatch(set_code):
            raise DeckError("invalid", "A set code is 2 to 6 letters or digits, such as cmm.")
        if number and (not set_code or not NUMBER_RE.fullmatch(number)):
            raise DeckError("invalid", "A collector number goes with a set code, such as cmm 410.")
        if finish not in FINISHES:
            raise DeckError("invalid", "finish must be nonfoil, foil or etched.")
        if list_name is not None:
            list_name = clean_list_name(list_name)
        alerts = _alerts(alert_pct, alert_above, alert_below, alert_drop, alert_rise)
        fresh_alerts = alerts
        follows = all(a is None for a in alerts) and not clear_alerts
        if follows:
            kept = dict(defaults or {})
            if default_pct is not None:
                kept.setdefault("pct", default_pct)
            fresh_alerts = _alerts(*(kept.get(k) for k in ALERT_KINDS))
        row = {"name": name, "set": set_code, "cn": number}
        card: dict[str, Any] | None = None
        note = ""
        try:
            found, _missing = await self._scry().collection([_ident(row) or {"name": name}])
            card = found[0] if found else None
            if card is None:
                raise DeckError("not_found", f"No card is {self._label(name, set_code, number)}.")
        except DeckError:
            raise
        except Exception as exc:
            if not name:
                raise DeckError(
                    "unavailable",
                    f"Scryfall could not be asked about this printing: {refusals.sentence(exc)}",
                ) from exc
            note = (
                f"Scryfall couldn't be reached, so the name “{name}” is not checked yet and has no price "
                "today; the next daily check prices it."
            )
        if card is not None:
            name = str(card.get("name") or name)
            if set_code and finish not in (card.get("finishes") or ["nonfoil"]):
                raise DeckError(
                    "invalid",
                    f"{name} ({str(card.get('set', '')).upper()}) is not printed in "
                    f"{FINISH_NAMES[finish]}; it comes in "
                    f"{finish_names(card.get('finishes') or ['nonfoil'])}.",
                )
            if set_code:
                number = number or str(card.get("collector_number") or "")
        oracle = _oracle(card) if card is not None else ""
        printings: list[dict[str, Any]] | None = None
        if oracle and not set_code:
            try:
                client = self._scry()
                printings = (await client.printings_of([oracle], interval=client.lookup_interval)).get(oracle)
            except Exception as exc:
                logger.info("cheapest printing waits for the daily check: %s", exc.__class__.__name__)
                note = "Scryfall could not be asked just now; today's price comes with the next daily check."
        if printings and not any(finish in (p.get("finishes") or ["nonfoil"]) for p in printings):
            raise DeckError(
                "invalid",
                f"{name} is not printed in {FINISH_NAMES[finish]}; it comes in "
                f"{finish_names([f for p in printings for f in (p.get('finishes') or ['nonfoil'])])}.",
            )
        existing = self._rows(
            "SELECT * FROM watch_cards WHERE sub = ? AND lower(name) = lower(?) AND lower(set_code) = ? "
            "AND lower(collector_number) = lower(?) AND finish = ?",
            (sub, name, set_code, number, finish),
        )
        if not existing and not set_code:
            existing = [
                w
                for w in self.watched_cards(sub)
                if _norm(w["name"]) == _norm(name) and w["finish"] == finish
            ][:1]
        t = int(now())
        added: tuple[float | None, str | None] = (None, None)
        if printings:
            added = headline(cheapest_point(printings), finish)
        elif card is not None:
            added = headline(point_of(card), finish)
        if added[0] is None:
            added = (None, None)
        with self.db.tx() as c:
            if existing:
                wid = existing[0]["id"]
                look = (
                    f"SELECT {', '.join(ALERT_COLUMNS.values())}, uses_defaults, list_name "
                    "FROM watch_cards WHERE id = ?"
                )
                held_before = tuple(c.execute(look, (wid,)).fetchone())
                if not keep_alerts and (clear_alerts or any(a is not None for a in alerts)):
                    if not clear_alerts:
                        was = c.execute(
                            "SELECT alert_pct, alert_above, alert_below, alert_drop_pct, alert_rise_pct "
                            "FROM watch_cards WHERE id = ?",
                            (wid,),
                        ).fetchone()
                        alerts = tuple(
                            a if a is not None else w for a, w in zip(alerts, tuple(was), strict=True)
                        )
                    if tuple(alerts) != held_before[: len(alerts)] or held_before[len(alerts)]:
                        c.execute(_SET_ALERTS + ", uses_defaults = 0 WHERE id = ?", (*alerts, wid))
                if list_name is not None:
                    self._list_to_use(c, sub, list_name, picked=list_picked)
                    c.execute("UPDATE watch_cards SET list_name = ? WHERE id = ?", (list_name, wid))
                if oracle:
                    c.execute("UPDATE watch_cards SET oracle_id = ? WHERE id = ?", (oracle, wid))
                created = False
                changed = tuple(c.execute(look, (wid,)).fetchone()) != held_before
            else:
                changed = True
                count = c.execute("SELECT COUNT(*) FROM watch_cards WHERE sub = ?", (sub,)).fetchone()[0]
                if (most := self._limit("watch_max_cards")) > 0 and count >= most:
                    raise DeckError(
                        "rate_limited",
                        f"You watch {plural(count, 'card')}; this gateway lets each member watch "
                        f"at most {most}. "
                        f"Remove {count - most + 1} to add another.",
                    )
                wid = "w_" + secrets.token_urlsafe(9)
                if card is not None and set_code:
                    held = c.execute(
                        "SELECT list_name FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                        (sub, str(card.get("id") or ""), finish),
                    ).fetchone()
                    if held is not None:
                        if list_name is None:
                            list_name, list_picked = held[0], False
                        c.execute(
                            "DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                            (sub, str(card.get("id") or ""), finish),
                        )
                self._list_to_use(c, sub, list_name or NO_LIST, picked=list_picked)
                stored = c.execute(
                    "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, "
                    "scryfall_id, alert_pct, alert_above, alert_below, alert_drop_pct, alert_rise_pct, "
                    "created_at, oracle_id, list_name, added_price, added_currency, uses_defaults) "
                    "SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,? "
                    "WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)",
                    (
                        wid,
                        sub,
                        name,
                        set_code,
                        number,
                        finish,
                        card.get("id") if card else None,
                        *fresh_alerts,
                        t,
                        oracle or None,
                        list_name or NO_LIST,
                        *added,
                        1 if follows and default_pct is None else 0,
                        sub,
                    ),
                ).rowcount
                if not stored:
                    raise DeckError("not_found", "No gateway account for this member.")
                created = True
            if card is not None:
                self._store_point(c, str(card["id"]), point_of(card), day_of(t))
            if printings:
                self._store_cheapest(c, oracle, printings, day_of(t))
        out = self.card_view(self._rows("SELECT * FROM watch_cards WHERE id = ?", (wid,))[0])
        now_card = card
        if not set_code and out.get("cheapest"):
            now_card = next(
                (
                    p
                    for p in printings or []
                    if str(p.get("set") or "") == out["cheapest"]["set"]
                    and str(p.get("collector_number") or "") == out["cheapest"]["collector_number"]
                ),
                {"set": out["cheapest"]["set"], "collector_number": out["cheapest"]["collector_number"]},
            )
        if now_card is not None:
            out["printing_now"] = {
                "set": str(now_card.get("set") or "") or None,
                "set_name": str(now_card.get("set_name") or "") or None,
                "collector_number": str(now_card.get("collector_number") or "") or None,
            }
        out["created"] = created
        out["changed"] = changed
        if card is None:
            out["name_checked"] = False
        if note:
            out["note"] = note
        return out

    @staticmethod
    def _label(name: str, set_code: str, number: str) -> str:
        where = " ".join(p for p in (set_code.upper(), number) if p)
        return f"called “{name}”" + (f" in {where}" if where else "") if name else f"numbered {where}"

    def set_alerts(
        self,
        sub: str,
        watch_id: str,
        pct: float | None,
        above: float | None,
        below: float | None,
        drop: float | None = None,
        rise: float | None = None,
        list_name: str | None = None,
        list_picked: bool = False,
    ) -> dict[str, Any]:
        alerts = _alerts(pct, above, below, drop, rise)
        with self.db.tx() as c:
            if list_name is not None and list_picked:
                self._list_to_use(c, sub, list_name, picked=True)
            elif list_name is not None:
                self._room_for_list(c, sub, list_name)
            n = c.execute(
                _SET_ALERTS + ", uses_defaults = 0 WHERE id = ? AND sub = ?", (*alerts, watch_id, sub)
            ).rowcount
            if n and list_name is not None:
                self._ensure_list(c, sub, list_name, int(now()))
                c.execute(
                    "UPDATE watch_cards SET list_name = ? WHERE id = ? AND sub = ?",
                    (list_name, watch_id, sub),
                )
        if not n:
            raise DeckError("not_found", "That card is not on your watchlist.")
        return self.card_view(self._rows("SELECT * FROM watch_cards WHERE id = ?", (watch_id,))[0])

    def set_alerts_many(
        self, sub: str, watch_ids: list[str], *, receipt: Receipt | None = None, **alerts: Any
    ) -> int:
        return self.change_alerts(
            sub, watch_ids, {k: alerts.get(k) for k in ALERT_KINDS}, None, receipt=receipt
        )

    def change_alerts(
        self,
        sub: str,
        watch_ids: list[str],
        typed: dict[str, Any],
        merged: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] | None,
        *,
        receipt: Receipt | None = None,
    ) -> int:
        values = _alerts(*(typed.get(k) for k in ALERT_KINDS))
        ids = _own_ids(watch_ids)
        if not ids:
            raise DeckError("invalid", "Select at least one card first.")
        with self.db.tx() as c, watch_undo.writing(c, sub, receipt, watch=ids):
            if merged is None:
                n = c.executemany(
                    _SET_ALERTS + ", uses_defaults = 0 WHERE id = ? AND sub = ?",
                    [(*values, wid, sub) for wid in ids],
                ).rowcount
            else:
                n = 0
                for wid in ids:
                    row = c.execute(
                        "SELECT * FROM watch_cards WHERE id = ? AND sub = ?", (wid, sub)
                    ).fetchone()
                    if row is None:
                        continue
                    there = {k: row[col] for k, col in ALERT_COLUMNS.items()}
                    got = merged(typed, {"name": row["name"], **there})
                    c.execute(
                        _SET_ALERTS + ", uses_defaults = 0 WHERE id = ? AND sub = ?",
                        (*_alerts(*(got.get(k, there[k]) for k in ALERT_KINDS)), wid, sub),
                    )
                    n += 1
            if not n:
                raise DeckError("not_found", NONE_WATCHED)
        return n

    def defaults_of(self, sub: str) -> dict[str, float]:
        from . import prefs

        return prefs.alert_defaults(self.db, sub)

    def use_defaults_many(self, sub: str, watch_ids: list[str], *, receipt: Receipt | None = None) -> int:
        ids = _own_ids(watch_ids)
        if not ids:
            raise DeckError("invalid", "Select at least one card first.")
        d = self.defaults_of(sub)
        values = _alerts(*(d.get(k) for k in ALERT_KINDS))
        with self.db.tx() as c, watch_undo.writing(c, sub, receipt, watch=ids):
            n = c.executemany(
                _SET_ALERTS + ", uses_defaults = 1 WHERE id = ? AND sub = ?",
                [(*values, wid, sub) for wid in ids],
            ).rowcount
            if not n:
                raise DeckError("not_found", NONE_WATCHED)
        return n

    def apply_defaults(self, sub: str) -> int:
        d = self.defaults_of(sub)
        values = _alerts(*(d.get(k) for k in ALERT_KINDS))
        with self.db.tx() as c:
            return c.execute(_SET_ALERTS + " WHERE sub = ? AND uses_defaults = 1", (*values, sub)).rowcount

    def defaults_split(self, sub: str) -> tuple[int, int]:
        r = self._rows(
            "SELECT COALESCE(SUM(uses_defaults = 1), 0) AS d, COALESCE(SUM(uses_defaults = 0), 0) AS o "
            "FROM watch_cards WHERE sub = ?",
            (sub,),
        )[0]
        return int(r["d"]), int(r["o"])

    def unwatch_card(self, sub: str, ref: str) -> list[str]:
        rows = self.find(sub, ref)
        if not rows:
            raise DeckError("not_found", "That card is not on your watchlist.")
        return [w["name"] for w in self.stop_watching(sub, [w["id"] for w in rows])[1]]

    def unwatch_many(self, sub: str, watch_ids: list[str]) -> int:
        return len(self.stop_watching(sub, watch_ids)[1])

    def stop_watching(
        self, sub: str, watch_ids: list[str], deck_ids: Iterable[str] = ()
    ) -> tuple[str, list[dict[str, Any]]]:
        ids, decks = _own_ids(watch_ids), [_clean_deck_id(d) for d in deck_ids]
        if not ids and not decks:
            raise DeckError("invalid", "Select at least one card first.")
        receipt, rows = Receipt(), []
        t = int(now())
        with self.db.tx() as c:
            for i in range(0, len(ids), 500):
                chunk = ids[i : i + 500]
                rows += c.execute(
                    f"SELECT * FROM watch_cards WHERE sub = ? AND id IN ({','.join('?' * len(chunk))})",
                    (sub, *chunk),
                ).fetchall()
            rows = sorted((dict(r) for r in rows), key=lambda w: (w["name"], w["set_code"], w["finish"]))
            keys = [k for w in rows if (k := watch_undo.owned_key(w)) is not None]
            with watch_undo.writing(c, sub, receipt, watch=[w["id"] for w in rows], owned=keys, decks=decks):
                c.executemany(
                    "DELETE FROM watch_cards WHERE id = ? AND sub = ?", [(w["id"], sub) for w in rows]
                )
                for w in rows:
                    if (
                        w.get("list_name")
                        and w.get("scryfall_id")
                        and c.execute(
                            "SELECT 1 FROM binder_records WHERE sub = ? AND scryfall_id = ? AND finish = ? "
                            "LIMIT 1",
                            (sub, w["scryfall_id"], w["finish"]),
                        ).fetchone()
                    ):
                        c.execute(
                            "INSERT OR IGNORE INTO list_cards "
                            "(sub, scryfall_id, finish, name, list_name, added_at) "
                            "VALUES (?,?,?,?,?,?)",
                            (sub, w["scryfall_id"], w["finish"], w["name"], w["list_name"], t),
                        )
                for did in decks:
                    c.execute("DELETE FROM watch_decks WHERE sub = ? AND deck_id = ?", (sub, did))
                    c.execute("DELETE FROM deck_values WHERE sub = ? AND deck_id = ?", (sub, did))
        return self.undos.keep(sub, receipt), [
            *rows,
            *({"deck_id": d, "name": was["deck_name"]} for d, (was, _m) in receipt.decks.items() if was),
        ]

    def rewatch(self, sub: str, token: str) -> Undone:
        with self.db.tx() as c:
            receipt = self.undos.get(sub, token)
            if receipt is None:
                raise DeckError("not_found", watch_undo.NOT_THERE)
            d = self.defaults_of(sub)
            out = watch_undo.put_back(
                c,
                sub,
                receipt,
                dict(zip(ALERT_COLUMNS.values(), _alerts(*(d.get(k) for k in ALERT_KINDS)), strict=True)),
                most_lists=MAX_LISTS,
                t=int(now()),
            )
        if out.done:
            self.undos.drop(token)
        out.token = self.undos.keep(sub, out.receipt)
        return out

    def forget_stopped(self, now: float | None = None) -> None:
        self.undos.forget(now)

    @staticmethod
    def _ensure_list(c: Any, sub: str, name: str, t: int) -> None:
        if name:
            c.execute(
                "INSERT OR IGNORE INTO watch_lists (sub, name, created_at) "
                "SELECT ?, ?, ? WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)",
                (sub, name, t, sub),
            )

    def lists(self, sub: str) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT l.name, (SELECT COUNT(*) FROM watch_cards w WHERE w.sub = l.sub AND "
            "w.list_name = l.name) + (SELECT COUNT(*) FROM list_cards o WHERE o.sub = l.sub AND "
            "o.list_name = l.name) "
            "AS n FROM watch_lists l WHERE l.sub = ?",
            (sub,),
        )
        return sorted(
            ({"name": r["name"], "count": int(r["n"])} for r in rows), key=lambda r: natural_key(r["name"])
        )

    def create_list(self, sub: str, name: str) -> str:
        name = clean_list_name(name)
        if not name:
            raise DeckError("invalid", "Give the list a name.")
        with self.db.tx() as c:
            self._room_for_list(c, sub, name)
            self._ensure_list(c, sub, name, int(now()))
        return name

    @staticmethod
    def _has_list(c: Any, sub: str, name: str) -> bool:
        return bool(c.execute("SELECT 1 FROM watch_lists WHERE sub = ? AND name = ?", (sub, name)).fetchone())

    @staticmethod
    def _refuse_twin(c: Any, sub: str, name: str, but: str = "") -> None:
        for row in c.execute("SELECT name FROM watch_lists WHERE sub = ?", (sub,)):
            if row[0] != but and row[0].casefold() == name.casefold():
                raise DeckError(
                    "invalid",
                    f"You already have a list called “{row[0]}”. Two names can't differ only in capitals. "
                    "Use that list, or pick another name.",
                )

    def _room_for_list(self, c: Any, sub: str, name: str) -> None:
        if not name or self._has_list(c, sub, name):
            return
        self._refuse_twin(c, sub, name)
        if c.execute("SELECT COUNT(*) FROM watch_lists WHERE sub = ?", (sub,)).fetchone()[0] >= MAX_LISTS:
            raise DeckError("invalid", f"You can have at most {MAX_LISTS} lists. Delete one to add another.")

    def _list_to_use(self, c: Any, sub: str, name: str, *, picked: bool = False) -> None:
        if picked and name and not self._has_list(c, sub, name):
            raise DeckError(
                "not_found",
                f"The list “{name}” was renamed or deleted in another place. Nothing was saved. "
                "Pick a list again.",
            )
        self._room_for_list(c, sub, name)
        self._ensure_list(c, sub, name, int(now()))

    def rename_list(self, sub: str, name: str, new_name: str) -> str:
        new_name = clean_list_name(new_name)
        if not new_name:
            raise DeckError("invalid", "Give the list a name.")
        with self.db.tx() as c:
            if not self._has_list(c, sub, name):
                raise DeckError("not_found", "That list is not on your watchlist.")
            if new_name != name and self._has_list(c, sub, new_name):
                raise DeckError(
                    "invalid",
                    f"You already have a list called “{new_name}”. Pick another name, or move the cards "
                    "there and delete this list.",
                )
            if new_name != name:
                self._refuse_twin(c, sub, new_name, name)
                c.execute("DELETE FROM watch_lists WHERE sub = ? AND name = ?", (sub, name))
                self._ensure_list(c, sub, new_name, int(now()))
                c.execute(
                    "UPDATE watch_cards SET list_name = ? WHERE sub = ? AND list_name = ?",
                    (new_name, sub, name),
                )
                c.execute(
                    "UPDATE list_cards SET list_name = ? WHERE sub = ? AND list_name = ?",
                    (new_name, sub, name),
                )
        self.undos.rename_list(sub, name, new_name)
        return new_name

    def delete_list(self, sub: str, name: str) -> int:
        with self.db.tx() as c:
            if not self._has_list(c, sub, name):
                raise DeckError("not_found", "That list is not on your watchlist.")
            n = c.execute(
                "UPDATE watch_cards SET list_name = ? WHERE sub = ? AND list_name = ?", (NO_LIST, sub, name)
            ).rowcount
            n += c.execute("DELETE FROM list_cards WHERE sub = ? AND list_name = ?", (sub, name)).rowcount
            c.execute("DELETE FROM watch_lists WHERE sub = ? AND name = ?", (sub, name))
        self.undos.delete_list(sub, name)
        return n

    def move_to_list(
        self,
        sub: str,
        watch_ids: list[str],
        name: str,
        *,
        picked: bool = False,
        receipt: Receipt | None = None,
    ) -> int:
        name = clean_list_name(name)
        ids = _own_ids(watch_ids)
        if not ids:
            raise DeckError("invalid", "Select at least one card first.")
        with self.db.tx() as c, watch_undo.writing(c, sub, receipt, watch=ids):
            self._list_to_use(c, sub, name, picked=picked)
            moved = c.executemany(
                "UPDATE watch_cards SET list_name = ? WHERE id = ? AND sub = ?",
                [(name, wid, sub) for wid in ids],
            ).rowcount
            if not moved:
                raise DeckError("not_found", NONE_WATCHED)
        return moved

    def put_owned_in_list(
        self,
        sub: str,
        items: list[dict[str, Any]],
        name: str,
        *,
        picked: bool = False,
        receipt: Receipt | None = None,
    ) -> int:
        name = clean_list_name(name)
        clean = [
            (
                str(i.get("scryfall_id") or "")[:64],
                i.get("finish") if i.get("finish") in FINISHES else "nonfoil",
                clean_text(str(i.get("name") or ""))[:MAX_NAME],
            )
            for i in items
            if i.get("scryfall_id")
        ][:MAX_BULK]
        if not clean:
            raise DeckError("invalid", "Select at least one card first.")
        t = int(now())
        keys = {(sid, finish) for sid, finish, _name in clean}
        with self.db.tx() as c:
            watched = [
                r["id"]
                for r in c.execute("SELECT id, scryfall_id, finish FROM watch_cards WHERE sub = ?", (sub,))
                if (r["scryfall_id"], r["finish"]) in keys
            ]
            with watch_undo.writing(c, sub, receipt, watch=watched, owned=keys):
                self._list_to_use(c, sub, name, picked=picked)
                moved = self._put_owned(c, sub, clean, name, t)
        return moved

    @staticmethod
    def _put_owned(c: Any, sub: str, clean: list[tuple[str, Any, str]], name: str, t: int) -> int:
        for sid, finish, card_name in clean:
            w = c.execute(
                "UPDATE watch_cards SET list_name = ? WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                (name, sub, sid, finish),
            ).rowcount
            if w:
                c.execute(
                    "DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                    (sub, sid, finish),
                )
            elif name:
                c.execute(
                    "INSERT INTO list_cards (sub, scryfall_id, finish, name, list_name, added_at) "
                    "SELECT ?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?) "
                    "ON CONFLICT (sub, scryfall_id, finish) DO UPDATE SET list_name = excluded.list_name",
                    (sub, sid, finish, card_name, name, t, sub),
                )
            else:
                c.execute(
                    "DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                    (sub, sid, finish),
                )
        return len(clean)

    def watch_printings(
        self, sub: str, items: list[dict[str, Any]], *, receipt: Receipt | None = None
    ) -> list[str]:
        d = self.defaults_of(sub)
        alerts = _alerts(*(d.get(k) for k in ALERT_KINDS))
        made: list[str] = []
        full = False
        t = int(now())
        clean = []
        for i in items[:MAX_BULK]:
            sid = str(i.get("scryfall_id") or "")
            set_code = str(i.get("set") or "").strip().lower()
            number = str(i.get("collector_number") or "").strip()
            finish = i.get("finish") if i.get("finish") in FINISHES else "nonfoil"
            name = clean_text(str(i.get("name") or "")).strip()[:MAX_NAME]
            if sid and name and SET_RE.fullmatch(set_code) and NUMBER_RE.fullmatch(number):
                clean.append((sid, name, set_code, number, finish))
        if not clean:
            raise DeckError("invalid", "Select at least one card from your binder first.")
        points = self.binder.latest(sid for sid, *_ in clean)
        keys = {(sid, finish) for sid, _name, _set, _number, finish in clean}
        with self.db.tx() as c, watch_undo.writing(c, sub, receipt, owned=keys) as touched:
            most = self._limit("watch_max_cards")
            count = c.execute("SELECT COUNT(*) FROM watch_cards WHERE sub = ?", (sub,)).fetchone()[0]
            for sid, name, set_code, number, finish in clean:
                if c.execute(
                    "SELECT 1 FROM watch_cards WHERE sub = ? AND lower(name) = lower(?) "
                    "AND lower(set_code) = ? "
                    "AND lower(collector_number) = lower(?) AND finish = ?",
                    (sub, name, set_code, number, finish),
                ).fetchone():
                    continue
                if most > 0 and count >= most:
                    full = True
                    break
                held = c.execute(
                    "SELECT list_name FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                    (sub, sid, finish),
                ).fetchone()
                list_name = held[0] if held else NO_LIST
                c.execute(
                    "DELETE FROM list_cards WHERE sub = ? AND scryfall_id = ? AND finish = ?",
                    (sub, sid, finish),
                )
                price, currency = headline(points.get(sid), finish)
                wid = "w_" + secrets.token_urlsafe(9)
                stored = c.execute(
                    "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, "
                    "scryfall_id, alert_pct, alert_above, alert_below, alert_drop_pct, alert_rise_pct, "
                    "created_at, oracle_id, list_name, added_price, added_currency, uses_defaults) "
                    "SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1 "
                    "WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)",
                    (
                        wid,
                        sub,
                        name,
                        set_code,
                        number,
                        finish,
                        sid,
                        *alerts,
                        t,
                        None,
                        list_name,
                        price,
                        currency if price is not None else None,
                        sub,
                    ),
                ).rowcount
                if not stored:
                    raise DeckError("not_found", "No gateway account for this member.")
                made.append(wid)
                touched.watch.add(wid)
                count += 1
        if full:
            raise DeckError(
                "rate_limited",
                f"This gateway lets each member watch at most {most} cards; "
                f"{len(made)} {'was' if len(made) == 1 else 'were'} watched.",
            )
        return made

    def owned_lists(self, sub: str) -> dict[tuple[str, str], str]:
        return {
            (r["scryfall_id"], r["finish"]): r["list_name"]
            for r in self._rows("SELECT scryfall_id, finish, list_name FROM list_cards WHERE sub = ?", (sub,))
        }

    def watch_count(self, sub: str) -> int:
        return int(
            self._rows(
                "SELECT (SELECT COUNT(*) FROM watch_cards WHERE sub = ?) "
                "+ (SELECT COUNT(*) FROM watch_decks WHERE sub = ?) AS n",
                (sub, sub),
            )[0]["n"]
        )

    def _check_deck_limit(self, sub: str, deck_id: str, c: Any = None) -> None:
        sql, args = "SELECT deck_id FROM watch_decks WHERE sub = ?", (sub,)
        if c is None:
            have = [r["deck_id"] for r in self._rows(sql, args)]
        else:
            have = [r[0] for r in c.execute(sql, args).fetchall()]
        most = self._limit("watch_max_decks")
        if str(deck_id) not in {str(d) for d in have} and len(have) >= most:
            raise DeckError(
                "rate_limited",
                f"You watch {plural(len(have), 'deck')}; this gateway lets each member watch at most {most}. "
                f"Remove {len(have) - most + 1} to add another.",
            )

    async def watch_deck(self, sub: str, deck_ref: str) -> dict[str, Any]:
        deck_id = _clean_deck_id(deck_ref)
        if self._limit("watch_max_decks") <= 0:
            raise DeckError("invalid", "The watchlist for decks is switched off on this gateway.")
        self._check_deck_limit(sub, deck_id)
        kept = getattr(self.decks, "kept_page_deck", None)
        deck = (kept(sub, deck_id) if kept else None) or await self.decks.get_any_deck(sub, deck_id)
        t = int(now())
        with self.db.tx() as c:
            self._check_deck_limit(sub, deck.id, c)
            stored = c.execute(
                "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, refreshed_at, created_at) "
                "SELECT ?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?) "
                "ON CONFLICT(sub, deck_id) DO UPDATE SET deck_name = excluded.deck_name, "
                "cards_json = excluded.cards_json, refreshed_at = excluded.refreshed_at",
                (sub, deck.id, deck.name, json.dumps(_deck_rows(deck)), t, t, sub),
            ).rowcount
        if not stored:
            raise DeckError("not_found", "No gateway account for this member.")
        note = ""
        try:
            await self._price_missing(day_of(t), only_deck=(sub, deck.id), waiting=True)
        except Exception as exc:
            logger.info("pricing a newly watched deck waits for the daily check: %s", exc.__class__.__name__)
            note = "Scryfall could not be asked just now; today's value comes with the next daily check."
        self._store_deck_values(day_of(t), only_deck=(sub, deck.id))
        row = self._rows("SELECT * FROM watch_decks WHERE sub = ? AND deck_id = ?", (sub, deck.id))[0]
        out = self.deck_view(sub, row)
        if note:
            out["note"] = note
        return out

    def unwatch_deck(self, sub: str, deck_ref: str) -> str:
        _token, rows = self.stop_watching(sub, [], [deck_ref])
        if not rows:
            raise DeckError("not_found", "That deck is not on your watchlist.")
        return str(rows[0]["name"])

    def _in_use_since(self) -> float:
        return now() - PRICED_FOR_DAYS * 86400

    def anything_watched(self) -> bool:
        with self.db._lock:
            watched = bool(
                self.db._conn.execute(
                    "SELECT EXISTS (SELECT 1 FROM watch_cards) OR EXISTS (SELECT 1 FROM watch_decks)"
                ).fetchone()[0]
            )
        return watched or self.binder.anything(self._in_use_since())

    async def run_daily(self, day: str | None = None) -> dict[str, Any]:
        day = day or day_of(now())
        async with self._run_lock:
            self.binder.forget_old(self._in_use_since())
            if not self.anything_watched():
                return {"day": day, "watched": False, "requests": 0}
            refreshed = await self._refresh_decks(day)
            read = await self._read_binders(day)
            before = self._scry().requests
            priced = await self._price_missing(day)
            cheapest = await self._price_cheapest(day)
            self._store_deck_values(day)
            self._fill_added_prices()
            alerts = self._alerts_due(day)
        for sub, title, message, path in alerts:
            if self.notifier is not None:
                subject = title.partition(" · ")[2]
                await self.notifier.send(sub, "price", title, message, path, retry=True, subject=subject)
        for row in self._rows("SELECT DISTINCT sub FROM watch_cards"):
            await asyncio.to_thread(self.card_summaries, row["sub"])
        return {
            "day": day,
            "watched": True,
            "decks_refreshed": refreshed,
            "binders_read": read,
            "priced": priced,
            "cheapest": cheapest,
            "requests": self._scry().requests - before,
            "alerts": len(alerts),
        }

    def _fill_added_prices(self) -> None:
        rows = self._rows("SELECT * FROM watch_cards WHERE added_price IS NULL")
        found = []
        for w in rows:
            key = series_key(w)
            if not key:
                continue
            pts = self._rows("SELECT * FROM price_points WHERE scryfall_id = ? ORDER BY day LIMIT 1", (key,))
            price, currency = headline(pts[0], w["finish"]) if pts else (None, "usd")
            if price is not None:
                found.append((price, currency, w["id"]))
        if found:
            with self.db.tx() as c:
                c.executemany(
                    "UPDATE watch_cards SET added_price = ?, added_currency = ? "
                    "WHERE id = ? AND added_price IS NULL",
                    found,
                )

    async def _read_binders(self, day: str) -> int:
        if self.read_binder is None:
            return 0
        budget = getattr(self.decks, "archidekt_budget", None)
        n = 0
        for info in self.binder.in_use(self._in_use_since()):
            sub = info["sub"]
            if info.get("read_at") and day_of(info["read_at"]) == day:
                continue
            pages = int(info.get("records") or 0) // BINDER_PAGE_SIZE + 2
            if budget is not None and budget.room(sub) < pages + budget.per_window // 4:
                logger.info("a Binder is not read today: its member's Archidekt allowance is low")
                continue
            try:
                rows, complete = await self.read_binder(sub)
            except Exception as exc:
                logger.info("a Binder was not read today: %s", exc.__class__.__name__)
                continue
            self.binder.replace(sub, rows, complete=complete, now=now())
            n += 1
        return n

    def note_deck(self, sub: str, deck: Any) -> None:
        if not sub:
            return
        link = self.db.get_link(sub)
        if not link or owns_deck(deck, link) is not True:
            return
        self.binder.note_deck(sub, str(deck.id), str(deck.name or ""), _deck_rows(deck), now=now())

    async def _refresh_decks(self, day: str) -> int:
        n = 0
        for d in self._rows("SELECT sub, deck_id, refreshed_at FROM watch_decks ORDER BY refreshed_at"):
            if d["refreshed_at"] is not None and day_of(d["refreshed_at"]) == day:
                continue
            try:
                deck = await self.decks.get_any_deck(d["sub"], d["deck_id"])
            except Exception as exc:
                logger.info("watched deck %s not read today: %s", d["deck_id"], exc.__class__.__name__)
                continue
            with self.db.tx() as c:
                c.execute(
                    "UPDATE watch_decks SET deck_name = ?, cards_json = ?, refreshed_at = ? "
                    "WHERE sub = ? AND deck_id = ?",
                    (deck.name, json.dumps(_deck_rows(deck)), int(now()), d["sub"], d["deck_id"]),
                )
            n += 1
        return n

    def binder_unread(self, sub: str) -> bool:
        return (self.binder.info(sub) or {}).get("read_at") is None

    def start_first_read(self, sub: str) -> None:
        if sub in self.first_reads:
            return
        self.first_reads.add(sub)
        self.first_read_failed.discard(sub)

        async def run() -> None:
            ok = False
            try:
                ok = await self.first_read(sub)
            finally:
                self.first_reads.discard(sub)
                if not ok:
                    if len(self.first_read_failed) > 10_000:
                        self.first_read_failed.clear()
                    self.first_read_failed.add(sub)

        task = asyncio.create_task(run())
        self._reading.add(task)
        task.add_done_callback(self._reading.discard)

    async def first_read(self, sub: str) -> bool:
        if self.read_binder is None:
            return False
        try:
            rows, complete = await self.read_binder(sub)
        except Exception as exc:
            logger.info("a Binder was not read: %s", exc.__class__.__name__)
            return False
        self.binder.replace(sub, rows, complete=complete, now=now())
        try:
            await self._price_missing(day_of(now()), only_binder=sub)
        except Exception as exc:
            logger.info("a Binder was read but not priced: %s", exc.__class__.__name__)
        return True

    async def _price_missing(
        self,
        day: str,
        *,
        only_deck: tuple[str, str] | None = None,
        only_binder: str | None = None,
        waiting: bool = False,
    ) -> int:
        owned: list[dict[str, Any]] = []
        if only_binder:
            cards, decks = [], []
            owned = self.binder.to_price(self._in_use_since(), sub=only_binder)
        elif only_deck:
            cards = []
            decks = self._rows("SELECT * FROM watch_decks WHERE sub = ? AND deck_id = ?", only_deck)
        else:
            cards = self._rows("SELECT * FROM watch_cards")
            decks = self._rows("SELECT * FROM watch_decks")
            owned = self.binder.to_price(self._in_use_since())
        with self.db._lock:
            have = {
                r[0]
                for r in self.db._conn.execute("SELECT scryfall_id FROM price_points WHERE day = ?", (day,))
            }
        wanted: dict[tuple[str, ...], dict[str, str]] = {}
        for w in cards:
            by_name = not w["set_code"]
            if by_name and w.get("oracle_id"):
                continue
            if w["scryfall_id"] and w["scryfall_id"] in have and not by_name:
                continue
            ident = _ident(
                {
                    "uid": w["scryfall_id"],
                    "name": w["name"],
                    "set": w["set_code"],
                    "cn": w["collector_number"],
                }
            )
            if ident is None:
                logger.warning("price check: skipped watched card %s, which names no card", w["id"])
                continue
            wanted[_ident_key(ident)] = ident
        deck_rows = {d["sub"] + "\0" + d["deck_id"]: json.loads(d["cards_json"] or "[]") for d in decks}
        rows_of_decks = [(key, r) for key, rows in deck_rows.items() for r in rows]
        for key, r in [*rows_of_decks, *(("", r) for r in owned)]:
            if not isinstance(r, dict) or (r.get("uid") and r["uid"] in have):
                continue
            ident = _ident(r)
            if ident is None:
                logger.warning(
                    "price check: skipped a row of %s that names no card",
                    f"watched deck {key.split(chr(0), 1)[1]}" if key else "a Binder or deck",
                )
                continue
            wanted[_ident_key(ident)] = ident
        if not wanted:
            return 0
        client = self._scry()
        found, _missing = await client.collection(
            list(wanted.values()), interval=None if waiting else client.lookup_interval
        )
        by_key: dict[tuple[str, ...], dict[str, Any]] = {}
        for card in found:
            for k in _card_keys(card):
                by_key.setdefault(k, card)
        with self.db.tx() as c:
            for card in found:
                self._store_point(c, str(card["id"]), point_of(card), day)
            for w in cards:
                if w["scryfall_id"] and (w["set_code"] or w.get("oracle_id")):
                    continue
                ident = _ident(
                    {
                        "uid": w["scryfall_id"],
                        "name": w["name"],
                        "set": w["set_code"],
                        "cn": w["collector_number"],
                    }
                )
                hit = by_key.get(_ident_key(ident)) if ident else None
                if hit:
                    c.execute(
                        "UPDATE watch_cards SET scryfall_id = coalesce(scryfall_id, ?), oracle_id = "
                        "CASE WHEN set_code = '' THEN ? ELSE oracle_id END WHERE id = ?",
                        (hit["id"], _oracle(hit) or None, w["id"]),
                    )
            for key, rows in deck_rows.items():
                changed = False
                for r in rows:
                    ident = _ident(r) if isinstance(r, dict) and not r.get("uid") else None
                    if ident is not None:
                        hit = by_key.get(_ident_key(ident))
                        if hit:
                            r["uid"], changed = str(hit["id"]), True
                if changed:
                    sub, deck_id = key.split("\0", 1)
                    c.execute(
                        "UPDATE watch_decks SET cards_json = ? WHERE sub = ? AND deck_id = ?",
                        (json.dumps(rows), sub, deck_id),
                    )
        for r in owned:
            if r.get("rid") is not None and not r.get("uid") and (ident := _ident(r)) is not None:
                hit = by_key.get(_ident_key(ident))
                if hit:
                    self.binder.set_uid(r["sub"], r["rid"], str(hit["id"]))
        return len(found)

    async def _price_cheapest(self, day: str) -> int:
        watches = self._rows("SELECT * FROM watch_cards WHERE set_code = '' AND oracle_id IS NOT NULL")
        if not watches:
            return 0
        with self.db._lock:
            done = {
                r[0]
                for r in self.db._conn.execute(
                    "SELECT scryfall_id FROM price_points WHERE day = ? AND scryfall_id LIKE ?",
                    (day, CHEAPEST + "%"),
                )
            }
        oids = sorted({w["oracle_id"] for w in watches if CHEAPEST + w["oracle_id"] not in done})
        if not oids:
            return 0
        client = self._scry()
        found = await client.printings_of(oids, interval=client.lookup_interval)
        with self.db.tx() as c:
            for oid, cards in found.items():
                self._store_cheapest(c, oid, cards, day)
        return len(found)

    def _store_cheapest(self, c: Any, oracle: str, cards: list[dict[str, Any]], day: str) -> None:
        if not cards:
            return
        self._store_point(c, CHEAPEST + oracle, cheapest_point(cards), day)
        for w in c.execute(
            "SELECT id, finish FROM watch_cards WHERE set_code = '' AND oracle_id = ?", (oracle,)
        ).fetchall():
            best = cheapest_printing(cards, w[1])
            c.execute(
                "UPDATE watch_cards SET cheapest_id = ?, cheapest_set = ?, cheapest_cn = ? WHERE id = ?",
                (
                    str(best["id"]) if best else None,
                    str(best.get("set") or "") if best else None,
                    str(best.get("collector_number") or "") if best else None,
                    w[0],
                ),
            )

    @staticmethod
    def _store_point(c: Any, scryfall_id: str, point: dict[str, Any], day: str) -> None:
        c.execute(
            "INSERT OR REPLACE INTO price_points "
            "(scryfall_id, day, usd, usd_foil, usd_etched, eur, eur_foil) VALUES (?,?,?,?,?,?,?)",
            (scryfall_id, day, *(point[k] for k in PRICE_KEYS)),
        )

    def _store_deck_values(self, day: str, *, only_deck: tuple[str, str] | None = None) -> None:
        decks = self._rows(
            "SELECT * FROM watch_decks" + (" WHERE sub = ? AND deck_id = ?" if only_deck else ""),
            only_deck or (),
        )
        if not decks:
            return
        with self.db._lock:
            points = {
                r["scryfall_id"]: dict(r)
                for r in self.db._conn.execute("SELECT * FROM price_points WHERE day = ?", (day,))
            }
        with self.db.tx() as c:
            for d in decks:
                rows = json.loads(d["cards_json"] or "[]")
                usd = eur = 0.0
                priced = total = 0
                for r in rows:
                    qty = int(r.get("qty") or 0)
                    total += qty
                    if r.get("in_price") is False:
                        priced += qty
                        continue
                    p = points.get(r.get("uid") or "")
                    u = _with_fallback(p, r.get("finish", "nonfoil"), "usd")
                    e = _with_fallback(p, r.get("finish", "nonfoil"), "eur")
                    if u is not None or e is not None:
                        priced += qty
                    usd += (u or 0.0) * qty
                    eur += (e or 0.0) * qty
                c.execute(
                    "INSERT OR REPLACE INTO deck_values (sub, deck_id, day, usd, eur, cards, priced) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (d["sub"], d["deck_id"], day, round(usd, 2), round(eur, 2), total, priced),
                )

    def _alerts_due(self, day: str) -> list[tuple[str, str, str, str]]:
        out = []
        floors: dict[str, float] = {}
        rows = self._rows(
            "SELECT * FROM watch_cards WHERE (scryfall_id IS NOT NULL OR oracle_id IS NOT NULL) AND "
            "(alert_pct IS NOT NULL OR alert_above IS NOT NULL OR alert_below IS NOT NULL OR "
            "alert_drop_pct IS NOT NULL OR alert_rise_pct IS NOT NULL)"
        )
        for w in rows:
            if not (key := series_key(w)):
                continue
            pts = self._rows(
                "SELECT * FROM price_points WHERE scryfall_id = ? AND day <= ? ORDER BY day DESC LIMIT 2",
                (key, day),
            )
            if len(pts) < 2 or pts[0]["day"] != day:
                continue
            cur, currency = headline(pts[0], w["finish"])
            prev = price_for(pts[1], w["finish"], currency)
            if cur is None or prev is None:
                continue
            label = w["name"] + (f" ({w['finish']})" if w["finish"] != "nonfoil" else "")
            moved = pct_change(prev, cur)
            if w["sub"] not in floors:
                floors[w["sub"]] = float(self.defaults_of(w["sub"]).get("floor") or 0)
            floor_amount = floors[w["sub"]]
            reasons = []
            if (
                w["alert_pct"] is not None
                and moved is not None
                and abs(moved) >= w["alert_pct"]
                and abs(cur - prev) >= floor_amount
            ):
                reasons.append(f"{'rose' if moved > 0 else 'fell'} {abs(moved):g}%")
            if w["alert_above"] is not None and prev < w["alert_above"] <= cur:
                reasons.append(f"rose above {money(w['alert_above'], currency)}")
            if w["alert_below"] is not None and prev > w["alert_below"] >= cur:
                reasons.append(f"fell below {money(w['alert_below'], currency)}")
            added = w.get("added_price")
            if added is not None and (w.get("added_currency") or "usd") == currency:
                under, roof = alert_band(
                    added, w.get("alert_drop_pct"), w.get("alert_rise_pct"), floor_amount
                )
                if under is not None:
                    if prev > under >= cur:
                        reasons.append(
                            f"fell under {money(under, currency)}, its alert below the "
                            f"{money(added, currency)} it was added at"
                        )
                if roof is not None:
                    if prev < roof <= cur:
                        reasons.append(
                            f"rose over {money(roof, currency)}, its alert above the "
                            f"{money(added, currency)} it was added at"
                        )
            if reasons:
                word = "Price drop" if cur < prev else "Price rise"
                out.append(
                    (
                        w["sub"],
                        notify.push_title("price", label, word),
                        f"{money(prev, currency)} to {money(cur, currency)}: {' and '.join(reasons)}.",
                        f"/watchlist?open={quote(str(w['id']), safe='')}#wr-{quote(str(w['id']), safe='')}",
                    )
                )
        return out


def _with_fallback(point: dict[str, Any] | None, finish: str, currency: str) -> float | None:
    for f in (finish, "nonfoil", "foil"):
        v = price_for(point, f, currency)
        if v is not None:
            return v
    return None


def _deck_rows(deck: Any) -> list[dict[str, Any]]:
    merged: dict[tuple[str, ...], dict[str, Any]] = {}
    for c in deck.main_cards:
        row = {
            "uid": c.scryfall_uid or "",
            "name": c.name,
            "set": (c.set_code or "").lower(),
            "cn": c.collector_number or "",
            "finish": finish_of(c.modifier),
            **({} if deck.counts_in_price(c) else {"in_price": False}),
        }
        key = tuple(row.values())
        if key in merged:
            merged[key]["qty"] += c.quantity
        else:
            merged[key] = {**row, "qty": c.quantity}
    return list(merged.values())


_SET_ALERTS = (
    "UPDATE watch_cards SET alert_pct = ?, alert_above = ?, alert_below = ?, alert_drop_pct = ?, "
    "alert_rise_pct = ?"
)


def _alerts(
    pct: Any, above: Any, below: Any, drop: Any = None, rise: Any = None
) -> tuple[float | None, float | None, float | None, float | None, float | None]:

    def num(v: Any, what: str, hi: float) -> float | None:
        if v is None or v == "":
            return None
        try:
            out = float(v)
        except (TypeError, ValueError) as exc:
            raise DeckError("invalid", f"{what} must be a number.") from exc
        if not 0 < out <= hi:
            raise DeckError("invalid", f"{what} must be more than 0 and at most {hi:g}.")
        return round(out, 2)

    return (
        num(pct, "The alert percentage", 1000),
        num(above, "The price to alert above", 1_000_000),
        num(below, "The price to alert below", 1_000_000),
        num(drop, "The drop percentage", MOST_DROP),
        num(rise, "The rise percentage", 1000),
    )


def alert_band(
    added: float | None, drop: float | None, rise: float | None, floor: float | None
) -> tuple[float | None, float | None]:
    if added is None:
        return None, None
    f = float(floor or 0)
    under = round(min(added * (1 - drop / 100), added - f), 2) if drop is not None else None
    over = round(max(added * (1 + rise / 100), added + f), 2) if rise is not None else None
    if under is not None and under <= 0:
        under = None
    return under, over


def _own_ids(watch_ids: Any) -> list[str]:
    out: list[str] = []
    for raw in watch_ids or []:
        wid = str(raw or "").strip()[:64]
        if wid.startswith("w") and wid not in out:
            out.append(wid)
    return out[:5000]


def clean_list_name(name: Any) -> str:
    return re.sub(r"\s+", " ", clean_text(str(name or ""))).strip()[:MAX_LIST_NAME]


class DailyJobs:
    def __init__(self, prices: PriceService | None, summaries: Any, hour_utc: int):
        self.prices = prices
        self.summaries = summaries
        self.hour = hour_utc
        self.db = prices.db if prices is not None else summaries.db

    def _last_day(self, name: str) -> str | None:
        with self.db._lock:
            row = self.db._conn.execute("SELECT day FROM job_runs WHERE name = ?", (name,)).fetchone()
        return row[0] if row else None

    def _mark(self, name: str, day: str, detail: dict[str, Any]) -> None:
        with self.db.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO job_runs (name, day, at, detail_json) VALUES (?,?,?,?)",
                (name, day, int(now()), json.dumps(detail)),
            )

    async def run_due(self) -> dict[str, Any]:
        with dbwait.job(self.db):
            return await self._run_due()

    async def _run_due(self) -> dict[str, Any]:
        t = now()
        day = day_of(t)
        if _dt.datetime.fromtimestamp(t, _dt.UTC).hour < self.hour:
            return {}
        out: dict[str, Any] = {}
        if self.prices is not None and self._last_day("prices") != day:
            try:
                out["prices"] = await self.prices.run_daily(day)
            except Exception as exc:
                logger.warning("daily price check failed, trying again later: %s", exc.__class__.__name__)
                out["prices"] = {"error": exc.__class__.__name__}
            else:
                await dbwait.settle()
                self._mark("prices", day, out["prices"])
        if self.summaries is not None and self._last_day("summaries") != day:
            out["summaries"] = await self.summaries.send_due(day)
            await dbwait.settle()
            if not self.summaries.unsent:
                self._mark("summaries", day, {"sent": out["summaries"]})
        return out

    async def loop(self) -> None:
        await asyncio.sleep(FIRST_DELAY)
        while True:
            try:
                await self.run_due()
            except Exception:
                logger.exception("daily jobs failed")
            await asyncio.sleep(LOOP_EVERY)
