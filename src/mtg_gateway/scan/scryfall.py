from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
import unicodedata
from datetime import UTC, datetime
from typing import Any

import httpx

from .. import dbwait
from ..busy import outage
from ..config import USER_AGENT
from ..refusals import sentence

logger = logging.getLogger(__name__)

DEFAULT_BASE = "https://api.scryfall.com"
COLLECTION_MAX = 75


SCRYFALL_UNREACHABLE = outage("unreachable", "Scryfall", again=True)
SCRYFALL_TIMEOUT = outage("timeout", "Scryfall", again=True)
SCRYFALL_FAILING = outage("failing", "Scryfall", again=True)


class ScryfallError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


def collection_ident(ident: dict[str, str]) -> dict[str, str]:
    name = ident.get("name")
    if not isinstance(name, str) or "//" not in name:
        return ident
    front = re.split(r"\s*//\s*", name, maxsplit=1)[0].strip()
    return {**ident, "name": front} if front else ident


def _name_key(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name)
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    for curly, plain in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"')):
        folded = folded.replace(curly, plain)
    return " ".join(folded.lower().split())


def same_name(asked: str, card_name: str) -> bool:
    want = _name_key(asked)
    got = _name_key(card_name)
    if not want:
        return False
    return want == got or want in got.split(" // ") or want.split(" // ")[0] == got


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def is_released(card: dict[str, Any]) -> bool:
    released = card.get("released_at")
    return not isinstance(released, str) or not released or released <= today()


def on_paper(card: dict[str, Any]) -> bool:
    games = card.get("games")
    if isinstance(games, list):
        return "paper" in games
    return card.get("paper") is not False


def good_default(card: dict[str, Any], finish: str | None = None) -> bool:
    return is_released(card) and on_paper(card) and (not finish or finish in (card.get("finishes") or []))


def default_printing(cards: list[dict[str, Any]], finish: str | None = None) -> dict[str, Any] | None:
    return next((c for c in cards if good_default(c, finish)), None)


PRINT_FINISHES = ("nonfoil", "foil", "etched")
PRINT_FRAMES = ("1993", "1997", "2003", "2015", "future")
PRINT_BORDERS = ("black", "white", "borderless", "silver", "gold")
PRINT_ORDERS = {"newest": ("released", "desc"), "oldest": ("released", "asc"), "cheapest": ("usd", "asc")}
PRINT_PAGES = 20
PRINTINGS_PER_SEARCH = 20
PRINTINGS_PAGES = 60
_ORACLE_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def summarize(card: dict[str, Any]) -> dict[str, Any]:
    faces = card.get("card_faces") or []
    image_uris = card.get("image_uris") or (faces[0].get("image_uris") if faces else None) or {}
    mana_cost = card.get("mana_cost")
    if mana_cost is None and faces:
        mana_cost = " // ".join(f.get("mana_cost", "") for f in faces if f.get("mana_cost"))
    out = {
        "name": card.get("name"),
        "scryfall_id": card.get("id"),
        "oracle_id": card.get("oracle_id") or (faces[0].get("oracle_id") if faces else None),
        "set": card.get("set"),
        "set_name": card.get("set_name"),
        "collector_number": card.get("collector_number"),
        "rarity": card.get("rarity"),
        "type_line": card.get("type_line") or (faces[0].get("type_line") if faces else None),
        "mana_cost": mana_cost or "",
        "mana_value": card.get("cmc"),
        "color_identity": card.get("color_identity") or [],
        "layout": card.get("layout"),
        "lang": card.get("lang"),
        "released_at": card.get("released_at"),
        "image_small": image_uris.get("small"),
        "image_normal": image_uris.get("normal"),
        "image_art": image_uris.get("art_crop"),
        "scryfall_uri": card.get("scryfall_uri"),
        "finishes": [f for f in (card.get("finishes") or []) if isinstance(f, str)],
        "prices": _prices(card),
    }
    legal = card.get("legalities") or {}
    if legal:
        out["legal_commander"] = legal.get("commander")
    if not is_released(card):
        out["unreleased"] = True
    if not on_paper(card):
        out["paper"] = False
    return out


def _prices(card: dict[str, Any]) -> dict[str, str]:
    prices = card.get("prices") if isinstance(card.get("prices"), dict) else {}
    return {
        k: str(prices[k])
        for k in ("usd", "usd_foil", "usd_etched", "eur", "eur_foil", "tix")
        if isinstance(prices.get(k), str) and prices[k]
    }


def _cn(number: str) -> str:
    return number if re.fullmatch(r"[A-Za-z0-9]+", number) else f'"{number}"'


def browse_row(card: dict[str, Any]) -> dict[str, Any]:
    out = summarize(card)
    faces = [f for f in card.get("card_faces") or [] if isinstance(f, dict)]
    front = faces[0] if faces else {}
    for key in ("power", "toughness", "loyalty"):
        value = card.get(key, front.get(key))
        if isinstance(value, str) and value:
            out[key] = value
    out["frame"] = str(card.get("frame") or "")
    out["border"] = str(card.get("border_color") or "")
    out["frame_effects"] = [e for e in card.get("frame_effects") or [] if isinstance(e, str)]
    out["full_art"] = bool(card.get("full_art"))
    out["promo"] = bool(card.get("promo"))
    out["digital"] = bool(card.get("digital"))
    out["set_type"] = str(card.get("set_type") or "")
    art = card.get("illustration_id") or front.get("illustration_id")
    if isinstance(art, str) and art:
        out["illustration_id"] = art
    rank = card.get("edhrec_rank")
    if isinstance(rank, int) and not isinstance(rank, bool):
        out["edhrec_rank"] = rank
    return out


_CARD_KEYS = (
    "object",
    "id",
    "oracle_id",
    "name",
    "set",
    "set_name",
    "collector_number",
    "rarity",
    "type_line",
    "mana_cost",
    "cmc",
    "color_identity",
    "layout",
    "lang",
    "released_at",
    "scryfall_uri",
    "finishes",
    "games",
)
_FACE_KEYS = ("name", "mana_cost", "type_line", "oracle_id")
_IMAGE_KEYS = ("small", "normal", "art_crop")


def slim(card: dict[str, Any]) -> dict[str, Any]:
    out = {k: card[k] for k in _CARD_KEYS if k in card}
    if isinstance(card.get("image_uris"), dict):
        out["image_uris"] = {k: card["image_uris"][k] for k in _IMAGE_KEYS if k in card["image_uris"]}
    faces = card.get("card_faces")
    if isinstance(faces, list):
        out["card_faces"] = []
        for f in faces:
            if not isinstance(f, dict):
                continue
            face = {k: f[k] for k in _FACE_KEYS if k in f}
            if isinstance(f.get("image_uris"), dict):
                face["image_uris"] = {k: f["image_uris"][k] for k in _IMAGE_KEYS if k in f["image_uris"]}
            out["card_faces"].append(face)
    legal = card.get("legalities")
    if isinstance(legal, dict) and "commander" in legal:
        out["legalities"] = {"commander": legal["commander"]}
    out["prices"] = _prices(card)
    return out


def _retry_after(value: str | None, default: float = 5.0, cap: float = 120.0) -> float:
    try:
        return min(max(float(value or default), 1.0), cap)
    except ValueError:
        return default


def _collection_key(ident: dict[str, Any]) -> str:
    asked = {str(k): str(v).strip().lower() for k, v in collection_ident(ident).items()}
    return "coll:" + json.dumps(asked, sort_keys=True)


def _answers(card: dict[str, Any], ident: dict[str, Any]) -> bool:
    if ident.get("id"):
        return str(card.get("id") or "") == str(ident["id"])
    if ident.get("set") and str(card.get("set") or "").lower() != str(ident["set"]).strip().lower():
        return False
    if ident.get("collector_number"):
        return (
            str(card.get("collector_number") or "").lower() == str(ident["collector_number"]).strip().lower()
        )
    want = re.sub(r"[^a-z0-9]", "", str(ident.get("name") or "").lower())
    names = [str(card.get("name") or "")] + [str(f.get("name") or "") for f in card.get("card_faces") or []]
    names.append(names[0].split(" // ")[0])
    return bool(want) and any(re.sub(r"[^a-z0-9]", "", n.lower()) == want for n in names)


class _Cache:
    def __init__(self, ttl: float, max_items: int):
        self.ttl = ttl
        self.max_items = max_items
        self._items: dict[str, tuple[float, Any]] = {}

    def get(self, key: str) -> Any | None:
        hit = self._items.get(key)
        if hit is None:
            return None
        if hit[0] < time.monotonic():
            self._items.pop(key, None)
            return None
        return hit[1]

    def put(self, key: str, value: Any) -> None:
        if len(self._items) >= self.max_items:
            oldest = sorted(self._items.items(), key=lambda kv: kv[1][0])[: self.max_items // 10 or 1]
            for k, _ in oldest:
                self._items.pop(k, None)
        self._items[key] = (time.monotonic() + self.ttl, value)

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)


class ScryfallClient:
    def __init__(
        self,
        base: str = DEFAULT_BASE,
        *,
        user_agent: str = USER_AGENT,
        min_interval: float = 0.1,
        lookup_interval: float | None = None,
        timeout: float = 15.0,
        http: httpx.AsyncClient | None = None,
    ):
        self.base = base.rstrip("/")
        self._own_http = http is None
        self.http = http or httpx.AsyncClient(timeout=timeout)
        self.headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self.min_interval = min_interval
        slow = min_interval if lookup_interval is None else lookup_interval
        self.lookup_interval = max(min_interval, slow)
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._retry_until = 0.0
        self.cards = _Cache(ttl=24 * 3600, max_items=5000)
        self.names = _Cache(ttl=6 * 3600, max_items=5000)
        self.misses = _Cache(ttl=600, max_items=2000)
        self.prints_cache = _Cache(ttl=3600, max_items=60)
        self.search_cache = _Cache(ttl=900, max_items=40)
        self.catalogs = _Cache(ttl=24 * 3600, max_items=20)
        self.requests = 0

    async def aclose(self) -> None:
        if self._own_http:
            await self.http.aclose()

    def retry_in(self) -> int:
        return max(0, math.ceil(self._retry_until - time.monotonic()))

    def _rate_limited(self) -> ScryfallError:
        n = max(1, self.retry_in())
        return ScryfallError(
            "rate_limited",
            f"{outage('slow_down', 'Scryfall')} Its lookups wait {n} second{'' if n == 1 else 's'}; "
            "try again after that.",
        )

    async def _request(
        self, method: str, path: str, *, interval: float | None = None, **kw: Any
    ) -> httpx.Response:
        try:
            return await self._request_now(method, path, interval=interval, **kw)
        finally:
            await dbwait.settle()

    async def _request_now(
        self, method: str, path: str, *, interval: float | None = None, **kw: Any
    ) -> httpx.Response:
        async with self._lock:
            if self._retry_until > time.monotonic():
                raise self._rate_limited()
            wait = self._last + (self.min_interval if interval is None else interval) - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                resp = await self.http.request(method, f"{self.base}{path}", headers=self.headers, **kw)
            except httpx.HTTPError as exc:
                logger.warning("Scryfall %s %s failed: %s", method, path, exc.__class__.__name__)
                words = SCRYFALL_TIMEOUT if isinstance(exc, httpx.TimeoutException) else SCRYFALL_UNREACHABLE
                raise ScryfallError("unavailable", words) from exc
            finally:
                self._last = time.monotonic()
                self.requests += 1
        if resp.status_code == 429:
            self._retry_until = time.monotonic() + _retry_after(resp.headers.get("retry-after"))
            logger.warning("Scryfall 429 on %s; pausing all lookups for %d s", path, self.retry_in())
            raise self._rate_limited()
        if resp.status_code >= 500:
            logger.warning("Scryfall answered %d on %s", resp.status_code, path)
            raise ScryfallError("unavailable", SCRYFALL_FAILING)
        return resp

    @staticmethod
    def _json(resp: httpx.Response) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError as exc:
            raise ScryfallError("contract", "Scryfall returned a non-JSON body.") from exc
        if not isinstance(data, dict):
            raise ScryfallError("contract", "Scryfall returned an unexpected body.")
        return data

    def _card_or_error(self, resp: httpx.Response, what: str) -> dict[str, Any]:
        data = self._json(resp)
        if resp.status_code == 404:
            kind = "ambiguous" if data.get("type") == "ambiguous" else "not_found"
            if kind == "ambiguous":
                raise ScryfallError(kind, f"“{what}” could be any of several cards; give more of its name.")
            raise ScryfallError(kind, f"No card is called “{what}”.")
        if resp.status_code >= 400 or data.get("object") == "error":
            logger.warning("Scryfall answered %d for %s", resp.status_code, what)
            raise ScryfallError("unavailable", SCRYFALL_FAILING)
        if data.get("object") != "card" or not data.get("name"):
            raise ScryfallError("contract", "Scryfall returned something that is not a card.")
        return data

    async def named(self, name: str, *, fuzzy: bool = False, set_code: str | None = None) -> dict[str, Any]:
        key = f"named:{'f' if fuzzy else 'e'}:{(set_code or '').lower()}:{name.strip().lower()}"
        if (hit := self.cards.get(key)) is not None:
            return hit
        if (missed := self.misses.get(key)) is not None:
            raise ScryfallError("not_found", missed)
        params = {"fuzzy" if fuzzy else "exact": name.strip()}
        if set_code:
            params["set"] = set_code.lower()
        resp = await self._request("GET", "/cards/named", params=params, interval=self.lookup_interval)
        try:
            raw = self._card_or_error(resp, name)
            if not fuzzy and not same_name(name, str(raw.get("name") or "")):
                raw = await self.exact_card(name, set_code)
        except ScryfallError as exc:
            if exc.kind == "not_found" and not fuzzy:
                self.misses.put(key, str(exc))
            raise
        card = slim(raw)
        self.cards.put(key, card)
        return card

    async def named_raw(self, name: str) -> dict[str, Any]:
        resp = await self._request(
            "GET", "/cards/named", params={"exact": name.strip()}, interval=self.lookup_interval
        )
        try:
            raw = self._card_or_error(resp, name)
        except ScryfallError as exc:
            if exc.kind != "not_found":
                raise
            return await self.exact_card(name)
        if same_name(name, str(raw.get("name") or "")):
            return raw
        return await self.exact_card(name)

    async def exact_card(self, name: str, set_code: str | None = None) -> dict[str, Any]:
        q = name.strip().replace('"', "")
        code = (set_code or "").strip().lower()
        if code and not re.fullmatch(r"[a-z0-9]{2,8}", code):
            code = ""
        unknown = f"Scryfall does not know a card named \u201c{name.strip()}\u201d."
        resp = await self._request(
            "GET",
            "/cards/search",
            params={
                "q": f'!"{q}"' + (f" set:{code}" if code else ""),
                "include_extras": "true",
                "unique": "cards",
                "order": "released",
                "dir": "desc",
            },
            interval=self.lookup_interval,
        )
        data = self._json(resp)
        rows = data.get("data") if data.get("object") == "list" else None
        if resp.status_code == 404 or not isinstance(rows, list):
            if resp.status_code not in (200, 404) or data.get("object") not in ("list", "error"):
                raise ScryfallError("unavailable", SCRYFALL_FAILING)
            raise ScryfallError("not_found", unknown)
        hits = [
            c
            for c in rows
            if isinstance(c, dict)
            and c.get("layout") != "art_series"
            and same_name(name, str(c.get("name") or ""))
        ]
        if not hits:
            raise ScryfallError("not_found", unknown)
        hits.sort(key=lambda c: "token" in str(c.get("layout") or "") or c.get("layout") == "emblem")
        return hits[0]

    async def rulings(self, card_id: str) -> list[dict[str, str]]:
        if not re.fullmatch(r"[0-9a-f-]{36}", card_id or ""):
            raise ScryfallError("not_found", "Scryfall has no card with that ID.")
        resp = await self._request("GET", f"/cards/{card_id}/rulings", interval=self.lookup_interval)
        data = self._json(resp)
        if resp.status_code == 404 or data.get("object") == "error":
            raise ScryfallError("not_found", sentence(data.get("details") or "No rulings were found."))
        rows = data.get("data")
        if data.get("object") != "list" or not isinstance(rows, list):
            raise ScryfallError("contract", "Scryfall rulings returned an unexpected body.")
        return [
            {
                "date": str(r.get("published_at") or ""),
                "text": str(r.get("comment") or ""),
                "source": "Wizards of the Coast" if r.get("source") == "wotc" else "Scryfall",
            }
            for r in rows
            if isinstance(r, dict) and r.get("comment")
        ]

    async def autocomplete(self, query: str) -> list[str]:
        q = query.strip()
        if len(q) < 2:
            return []
        key = f"ac:{q.lower()}"
        if (hit := self.names.get(key)) is not None:
            return hit
        resp = await self._request(
            "GET", "/cards/autocomplete", params={"q": q}, interval=self.lookup_interval
        )
        data = self._json(resp)
        names = data.get("data")
        if data.get("object") != "catalog" or not isinstance(names, list):
            raise ScryfallError("contract", "Scryfall autocomplete returned an unexpected body.")
        out = [n for n in names if isinstance(n, str)]
        self.names.put(key, out)
        return out

    async def catalog_card_names(self) -> list[str]:
        resp = await self._request("GET", "/catalog/card-names", interval=self.lookup_interval)
        data = self._json(resp)
        names = data.get("data")
        if data.get("object") != "catalog" or not isinstance(names, list):
            raise ScryfallError("contract", "Scryfall's card-name catalog has an unexpected shape.")
        out = [n for n in names if isinstance(n, str) and n]
        if len(out) < 1000:
            raise ScryfallError("contract", f"Scryfall's card-name catalog is too short ({len(out)}).")
        return out

    async def prints(
        self,
        oracle_id: str,
        *,
        page: int = 1,
        finish: str | None = None,
        frame: str | None = None,
        border: str | None = None,
        order: str = "newest",
        set_code: str | None = None,
        number: str | None = None,
    ) -> dict[str, Any]:
        if order not in PRINT_ORDERS:
            raise ScryfallError("invalid", "order must be newest, oldest or cheapest.")
        terms = " ".join(
            t
            for t in (
                f"is:{finish}" if finish else "",
                f"frame:{frame}" if frame else "",
                f"border:{border}" if border else "",
                f"set:{set_code} cn:{_cn(number)}" if set_code and number else "",
            )
            if t
        )
        key = oracle_id.lower()
        if page != 1 or terms or order != "newest":
            key = f"{key}|{page}|{terms}|{order}"
        if (hit := self.prints_cache.get(key)) is not None:
            return hit
        sort, direction = PRINT_ORDERS[order]
        params: dict[str, Any] = {
            "order": sort,
            "dir": direction,
            "q": f"oracleid:{oracle_id}" + (f" {terms}" if terms else ""),
            "unique": "prints",
            "include_extras": "true",
        }
        if page > 1:
            params["page"] = page
        resp = await self._request("GET", "/cards/search", params=params, interval=self.lookup_interval)
        data = self._json(resp)
        if resp.status_code == 404 or data.get("object") == "error":
            if resp.status_code == 404 and (terms or page > 1):
                empty: dict[str, Any] = {"cards": [], "has_more": False, "total_cards": 0, "page": page}
                self.prints_cache.put(key, empty)
                return empty
            raise ScryfallError("not_found", sentence(data.get("details") or "No printings were found."))
        if data.get("object") != "list" or not isinstance(data.get("data"), list):
            raise ScryfallError("contract", "Scryfall search returned an unexpected body.")
        cards = [browse_row(c) for c in data["data"] if isinstance(c, dict) and c.get("object") == "card"]
        total = data.get("total_cards")
        out = {
            "cards": cards,
            "has_more": bool(data.get("has_more")) and page < PRINT_PAGES,
            "total_cards": total if isinstance(total, int) else len(cards),
            "page": page,
        }
        self.prints_cache.put(key, out)
        return out

    async def printings_of(
        self, oracle_ids: list[str], *, interval: float | None = None
    ) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        ids = sorted({o.strip().lower() for o in oracle_ids if _ORACLE_RE.fullmatch(o.strip().lower())})
        for i in range(0, len(ids), PRINTINGS_PER_SEARCH):
            chunk = ids[i : i + PRINTINGS_PER_SEARCH]
            params: dict[str, Any] = {
                "q": " or ".join(f"oracleid:{o}" for o in chunk),
                "unique": "prints",
                "include_extras": "true",
                "order": "released",
                "dir": "desc",
            }
            for page in range(1, PRINTINGS_PAGES + 1):
                if page > 1:
                    params["page"] = page
                resp = await self._request("GET", "/cards/search", params=params, interval=interval)
                data = self._json(resp)
                if resp.status_code == 404:
                    break
                if data.get("object") != "list" or not isinstance(data.get("data"), list):
                    raise ScryfallError(
                        "contract",
                        sentence(data.get("details") or "Scryfall's search answer was not readable."),
                    )
                for c in data["data"]:
                    if not isinstance(c, dict) or c.get("object") != "card":
                        continue
                    faces = c.get("card_faces") if isinstance(c.get("card_faces"), list) else []
                    oid = c.get("oracle_id") or (faces[0].get("oracle_id") if faces else None)
                    if not isinstance(oid, str):
                        continue
                    out.setdefault(oid, []).append(
                        {
                            "id": c.get("id"),
                            "oracle_id": oid,
                            "name": c.get("name"),
                            "set": c.get("set"),
                            "collector_number": c.get("collector_number"),
                            "finishes": [f for f in c.get("finishes") or [] if isinstance(f, str)],
                            "prices": c.get("prices") if isinstance(c.get("prices"), dict) else {},
                        }
                    )
                if not data.get("has_more"):
                    break
        return out

    async def search(
        self, query: str, *, order: str = "name", direction: str = "auto", page: int = 1
    ) -> dict[str, Any]:
        q = query.strip()
        if not q:
            raise ScryfallError("invalid", "Nothing to search for.")
        key = f"{order}|{direction}|{page}|{q}"
        if (hit := self.search_cache.get(key)) is not None:
            return hit
        params: dict[str, Any] = {"q": q, "order": order, "dir": direction}
        if page > 1:
            params["page"] = page
        resp = await self._request("GET", "/cards/search", params=params, interval=self.lookup_interval)
        data = self._json(resp)
        if data.get("object") == "error":
            if resp.status_code == 404:
                out: dict[str, Any] = {"cards": [], "has_more": False, "total_cards": 0, "warnings": []}
                self.search_cache.put(key, out)
                return out
            raise ScryfallError(
                "invalid", sentence(data.get("details") or "Scryfall could not read that search.")
            )
        if data.get("object") != "list" or not isinstance(data.get("data"), list):
            raise ScryfallError("contract", "Scryfall search returned an unexpected body.")
        total = data.get("total_cards")
        warnings = data.get("warnings")
        out = {
            "cards": [
                browse_row(c) for c in data["data"] if isinstance(c, dict) and c.get("object") == "card"
            ],
            "has_more": bool(data.get("has_more")),
            "total_cards": total if isinstance(total, int) else None,
            "warnings": [str(w) for w in warnings if isinstance(w, str)]
            if isinstance(warnings, list)
            else [],
        }
        self.search_cache.put(key, out)
        return out

    async def sets_list(self) -> list[dict[str, Any]]:
        if (hit := self.catalogs.get("sets")) is not None:
            return hit
        resp = await self._request("GET", "/sets", interval=self.lookup_interval)
        data = self._json(resp)
        rows = data.get("data")
        if data.get("object") != "list" or not isinstance(rows, list):
            raise ScryfallError("contract", "Scryfall's set list has an unexpected shape.")
        out = [
            {
                "code": str(r["code"]).lower(),
                "name": str(r.get("name") or r["code"]),
                "type": str(r.get("set_type") or ""),
                "released": str(r.get("released_at") or ""),
                "block_code": str(r.get("block_code") or "").lower(),
                "block": str(r.get("block") or ""),
                "digital": bool(r.get("digital")),
            }
            for r in rows
            if isinstance(r, dict) and isinstance(r.get("code"), str) and r["code"]
        ]
        self.catalogs.put("sets", out)
        return out

    async def catalog(self, name: str) -> list[str]:
        if not re.fullmatch(r"[a-z-]{3,40}", name):
            raise ScryfallError("invalid", "No such catalog.")
        key = f"catalog:{name}"
        if (hit := self.catalogs.get(key)) is not None:
            return hit
        resp = await self._request("GET", f"/catalog/{name}", interval=self.lookup_interval)
        data = self._json(resp)
        values = data.get("data")
        if data.get("object") != "catalog" or not isinstance(values, list):
            raise ScryfallError("contract", f"Scryfall's {name} catalog has an unexpected shape.")
        out = [v for v in values if isinstance(v, str) and v]
        self.catalogs.put(key, out)
        return out

    async def commander_names(self, query: str, *, limit: int = 10) -> list[str]:
        q = " ".join(query.replace('"', " ").split())[:120]
        if len(q) < 2:
            return []
        key = f"cmd:{q.lower()}"
        if (hit := self.names.get(key)) is not None:
            return hit[:limit]
        resp = await self._request(
            "GET",
            "/cards/search",
            params={"q": f'is:commander name:"{q}"', "order": "name", "unique": "cards"},
            interval=self.lookup_interval,
        )
        data = self._json(resp)
        if resp.status_code == 404 or data.get("object") == "error":
            out: list[str] = []
        elif data.get("object") != "list" or not isinstance(data.get("data"), list):
            raise ScryfallError("contract", "Scryfall search returned an unexpected body.")
        else:
            out = [
                str(c["name"]) for c in data["data"] if isinstance(c, dict) and isinstance(c.get("name"), str)
            ]
        self.names.put(key, out)
        return out[:limit]

    async def collection(
        self, identifiers: list[dict[str, str]], *, interval: float | None = None, cached: bool = False
    ) -> tuple[list[dict[str, Any]], list[dict]]:
        if not cached:
            return await self._collection(identifiers, interval=interval)
        keys = [_collection_key(ident) for ident in identifiers]
        held: dict[int, dict[str, Any]] = {}
        for n, key in enumerate(keys):
            if (hit := self.cards.get(key)) is not None:
                held[n] = hit
        ask = [n for n in range(len(identifiers)) if n not in held]
        got: dict[int, dict[str, Any]] = {}
        missing: list[dict[str, Any]] = []
        for i in range(0, len(ask), COLLECTION_MAX):
            part = ask[i : i + COLLECTION_MAX]
            found, lost = await self._collection([identifiers[n] for n in part], interval=interval)
            missing += lost
            lost_keys = {_collection_key(m) for m in lost}
            cards = iter(found)
            for n in part:
                if keys[n] in lost_keys:
                    continue
                card = next(cards, None)
                if card is None:
                    break
                got[n] = card
                if _answers(card, identifiers[n]):
                    self.cards.put(keys[n], slim(card))
        out = [held.get(n) or got[n] for n in range(len(identifiers)) if n in held or n in got]
        return out, missing

    async def _collection(
        self, identifiers: list[dict[str, str]], *, interval: float | None = None
    ) -> tuple[list[dict[str, Any]], list[dict]]:
        found: list[dict[str, Any]] = []
        missing: list[dict[str, Any]] = []
        for i in range(0, len(identifiers), COLLECTION_MAX):
            asked = identifiers[i : i + COLLECTION_MAX]
            chunk = [collection_ident(ident) for ident in asked]
            sent = {json.dumps(c, sort_keys=True): a for c, a in zip(chunk, asked, strict=True)}
            resp = await self._request(
                "POST", "/cards/collection", json={"identifiers": chunk}, interval=interval
            )
            data = self._json(resp)
            if data.get("object") != "list" or not isinstance(data.get("data"), list):
                raise ScryfallError(
                    "contract", sentence(data.get("details") or "Scryfall's card answer was not readable.")
                )
            for card in data["data"]:
                if isinstance(card, dict) and card.get("object") == "card":
                    found.append(card)
            for ident in data.get("not_found") or []:
                if isinstance(ident, dict):
                    missing.append(sent.get(json.dumps(ident, sort_keys=True), ident))
        return found, missing
