from __future__ import annotations

import asyncio
import contextlib
import contextvars
import hashlib
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from ..busy import outage
from ..db import Database
from ..decklist import BAD_QUANTITY, NOT_A_CARD, ListCard, _header, to_text
from .art import art_owner
from .bulk import PrintingsCopy
from .misses import MissStore
from .names import NameCatalog, fold
from .scryfall import (
    PRINT_BORDERS,
    PRINT_FINISHES,
    PRINT_FRAMES,
    PRINT_ORDERS,
    PRINT_PAGES,
    ScryfallClient,
    ScryfallError,
    _Cache,
    default_printing,
    good_default,
    same_name,
    summarize,
)
from .scryfall import _prices as card_prices
from .store import MAX_SESSIONS_PER_USER, MemberGone, ScanStore

logger = logging.getLogger(__name__)

MAX_CARDS = 500
MAX_NOTED_SAVES = 200
MAX_RESOLVE_CARDS = 250
MAX_TEXT = 200_000
MAX_LINE = 300
MAX_LINES = 2000
MAX_SUGGESTIONS = 8
MAX_VARIANT_LOOKUPS = 4
MAX_PREFIX_LOOKUPS = 5
MAX_SCRYFALL_PREFIX_LOOKUPS = 2
NOT_FOUND_TTL = 3600
CATALOG_WAIT_SECONDS = 8.0
MAX_CARD_CHECK_LOOKUPS = 5
MAX_RECOVERY_LOOKUPS_PER_CALL = 40
MAX_FRUITLESS_RECOVERIES_WITHOUT_CATALOG = 2
MISS_TTL_WITHOUT_CATALOG = 600
MAX_LOOKUPS_PER_USER = 4
LOOKUP_WAIT_SECONDS = 4.0
MAX_LOOKUP_WAITERS_PER_USER = 16
MAX_RESOLVE_WAITERS_PER_USER = 4
MAX_SESSION_BYTES = 600_000
MAX_CALL_SECONDS = 40.0
RESOLVE_WAIT_SECONDS = 15.0
SUGGESTED_WAIT_SECONDS = 10
MIN_PREFIX = 4
OPTIONS_TTL = 24 * 3600
OPTIONS_RETRY_SECONDS = 60
STATUSES = ("exact", "printing", "fuzzy", "ambiguous", "not_found", "deferred", "error", "conflict")
MAX_NEWER = 3
_SESSION_ID = re.compile(r"scan_[A-Za-z0-9_-]{12,40}")
_CARD_ID = re.compile(r"[0-9A-Za-z-]{1,64}")
_PRINT_SET = re.compile(r"[a-z0-9]{2,6}")
_PRINT_NUMBER = re.compile(r"[A-Za-z0-9★†\-]{1,10}")


@dataclass(frozen=True)
class ScanThresholds:
    fuzzy_min_similarity: float = 0.65
    fuzzy_confident_similarity: float = 0.8
    ambiguity_margin: float = 0.05
    auto_add_confidence: float = 80.0
    foil_star_ink_ratio: float = 0.09
    glare_ratio: float = 0.08
    min_ocr_confidence: float = 50.0

    def as_dict(self) -> dict[str, float]:
        return {
            "fuzzy_min_similarity": self.fuzzy_min_similarity,
            "fuzzy_confident_similarity": self.fuzzy_confident_similarity,
            "ambiguity_margin": self.ambiguity_margin,
            "auto_add_confidence": self.auto_add_confidence,
            "foil_star_ink_ratio": self.foil_star_ink_ratio,
            "glare_ratio": self.glare_ratio,
            "min_ocr_confidence": self.min_ocr_confidence,
        }


ArtMatcher = Callable[["CardInput", dict[str, Any]], Awaitable[dict[str, Any] | None]]

_LINE = re.compile(
    r"""^\s*
    (?:(?P<qty>\d{1,3})\s*[xX×]?\s+)?          # optional quantity
    (?P<name>\S(?:.*?\S)?)                      # name (lazy, cannot end in whitespace)
    (?:\s+[\(\[](?!Used[\)\]])(?P<set>[A-Za-z0-9]{2,6})[\)\]]  # optional (SET) or [SET]
       (?:\s+(?P<num>[A-Za-z0-9★†\-]{1,8}))?)?   # optional collector number
    (?:\s+\*(?P<finish>[FE])\*)?                # optional foil (*F*) or etched (*E*) marker
    \s*$""",
    re.VERBOSE,
)
_SKIP = re.compile(r"^\s*(//|#|$)|^\s*(deck|sideboard|commander|maybeboard|companion)\s*:?\s*$", re.I)


class ScanError(Exception):
    def __init__(self, kind: str, message: str, *, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.kind = kind
        self.extra = dict(extra or {})


@dataclass
class CardInput:
    name: str = ""
    set_code: str = ""
    collector_number: str = ""
    quantity: int = 1
    raw: str = ""
    foil: bool | None = None
    lang: str = ""
    art_hash: str = ""
    etched: bool = False

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"quantity": self.quantity}
        if self.name:
            d["name"] = self.name
        if self.set_code:
            d["set"] = self.set_code
        if self.collector_number:
            d["collector_number"] = self.collector_number
        if self.raw:
            d["raw"] = self.raw
        if self.foil is not None:
            d["foil"] = self.foil
        if self.lang:
            d["lang"] = self.lang
        if self.etched:
            d["finish"] = "etched"
        return d


@dataclass
class Resolution:
    input: CardInput
    status: str
    card: dict[str, Any] | None = None
    note: str = ""
    suggestions: list[str] = field(default_factory=list)
    completions: list[str] = field(default_factory=list)
    conflict: bool = False
    art: dict[str, Any] | None = None
    requested: dict[str, Any] | None = None
    newer: list[dict[str, Any]] = field(default_factory=list)
    printing_not_found: bool = False

    def as_dict(self) -> dict[str, Any]:
        self._note_foil_disagreement()
        out = {
            "input": self.input.as_dict(),
            "quantity": self.input.quantity,
            "status": self.status,
            "card": self.card,
            "note": self.note,
            "suggestions": self.suggestions,
            "foil": self.foil,
            "conflict": self.conflict,
            "art": self.art,
        }
        if self.etched:
            out["finish"] = "etched"
        if self.requested:
            out["requested"] = self.requested
        if self.newer:
            out["newer_printings"] = self.newer
        if self.finish_unavailable:
            out["finish_unavailable"] = True
        if self.printing_not_found:
            out["printing_not_found"] = True
        return out

    @property
    def foil(self) -> bool | None:
        finishes = (self.card or {}).get("finishes") or []
        if finishes == ["foil"]:
            return True
        if finishes == ["nonfoil"]:
            return False
        if self.input.foil and finishes and "foil" not in finishes:
            return False
        return self.input.foil

    @property
    def etched(self) -> bool:
        return self.input.etched and "etched" in ((self.card or {}).get("finishes") or [])

    @property
    def finish_unavailable(self) -> bool:
        if self.card and self.input.etched:
            return not self.etched
        return bool(self.card) and self.input.foil is True and self.foil is False

    def _note_foil_disagreement(self) -> None:
        if self.card and self.input.etched and not self.etched:
            finishes = (self.card or {}).get("finishes") or []
            comes = _finish_words(finishes) or "no listed finish"
            msg = f"this printing has no etched finish (it comes in {comes})"
            if msg not in (self.note or ""):
                self.note = f"{self.note}; {msg}" if self.note else msg
            return
        got = self.foil
        if self.input.foil is not None and got is not None and got != self.input.foil:
            finishes = (self.card or {}).get("finishes") or []
            what = _finish_words(finishes)
            if len(finishes) == 1:
                msg = f"this printing only exists in {what}; the foil read was ignored"
            else:
                msg = f"this printing has no foil (it comes in {what}); the foil read was ignored"
            if msg not in (self.note or ""):
                self.note = f"{self.note}; {msg}" if self.note else msg


_MARKERS = re.compile(r"\s*(\*(?:F|E|CMDR)\*|\^[^^]*\^)", re.I)
_SB = re.compile(r"^\s*SB:\s*", re.I)
_BRACKETS = re.compile(r"\s*\[([^\]]*)\]\s*$")
_SET_CODE = re.compile(r"^[A-Z0-9]{2,6}$")
_PRINTING = re.compile(r"\((?!Used\))[A-Za-z0-9]{2,6}\)")
_FOOTER = re.compile(r"^\s*total\s*:?\s*\d+", re.I)


FINISH_WORDS = {"nonfoil": "Normal", "foil": "Foil", "etched": "Etched"}


def _finish_words(finishes: list[str]) -> str:
    return ", ".join(FINISH_WORDS.get(f, f) for f in finishes)


_CARD_AFTER_NUMBER = re.compile(
    r"\D*\d+(?:\s*x)?\s+(?!(?:cards|unique|lands|karten)\b(?!')|"
    r"(?:card|land|main(?:board|\s?deck)?|side(?:board)?|eur|usd)\b\s*(?:$|[\d(),:;./|•·–—-]))[^\W\d_]",
    re.I,
)


def is_heading(line: str) -> bool:
    counted = (_FOOTER.match(line) or NOT_A_CARD.match(line)) and not _CARD_AFTER_NUMBER.match(line)
    return bool(_SKIP.match(line) or counted) or _header(line) is not None


def _card_part(line: str) -> tuple[str, str]:
    marked = re.search(r"\*([FE])\*", line, re.I)
    finish = marked.group(1).upper() if marked else ""
    line = _SB.sub("", _MARKERS.sub("", line))
    m = _BRACKETS.search(line)
    if m and (_PRINTING.search(line[: m.start()]) or not _SET_CODE.match(m.group(1))):
        line = line[: m.start()]
    return line.strip(), finish


def parse_text(text: str, unread: list[str] | None = None) -> list[CardInput]:
    if len(text) > MAX_TEXT:
        raise ScanError("invalid", "text is too long.")
    out: list[CardInput] = []
    lines = text.splitlines()
    if len(lines) > MAX_LINES:
        raise ScanError("invalid", f"At most {MAX_LINES} lines.")
    for raw in lines:
        line = raw.strip()
        if len(line) > MAX_LINE:
            if unread is not None and not line.startswith(("//", "#")):
                unread.append(line[:80])
            continue
        if is_heading(line):
            continue
        card, finish = _card_part(line)
        m = _LINE.match(card)
        if BAD_QUANTITY.match(line) or (m and m.group("name") and int(m.group("qty") or 1) < 1):
            raise ScanError("invalid", f"Copies must be a whole number from 1 to 999: “{line[:80]}”.")
        if not m or not m.group("name"):
            if unread is not None:
                unread.append(line[:80])
            continue
        qty = int(m.group("qty") or 1)
        out.append(
            CardInput(
                name=_clean_name(m.group("name")),
                set_code=(m.group("set") or "").lower(),
                collector_number=_clean_number(m.group("num") or ""),
                quantity=qty,
                raw=line,
                foil=True if finish == "F" else None,
                etched=finish == "E",
            )
        )
    return out


def _too_many(n: int, most: int) -> ScanError:
    return ScanError(
        "invalid",
        f"This list has {n:,} cards, and at most {most} can be looked up at a time. "
        "Send it in smaller parts.",
    )


def parse_cards(raw: Any, skipped: list[int] | None = None) -> list[CardInput]:
    if not isinstance(raw, list):
        raise ScanError("invalid", "cards must be a list.")
    if len(raw) > MAX_CARDS:
        raise _too_many(len(raw), MAX_RESOLVE_CARDS)
    out: list[CardInput] = []
    for i, item in enumerate(raw, 1):
        if isinstance(item, str):
            if len(item) > MAX_LINE:
                raise ScanError(
                    "invalid",
                    f"Line {i} is too long to be a card: “{item[:40]}…”. "
                    f"A line has at most {MAX_LINE} characters.",
                )
            if is_heading(item.strip()):
                if skipped is not None:
                    skipped.append(i - 1)
                continue
            parsed = parse_text(item)
            if not parsed:
                raise ScanError("invalid", f"Line {i} could not be read as a card: “{item[:40]}”.")
            out.extend(parsed)
            continue
        if not isinstance(item, dict):
            raise ScanError("invalid", f"Card {i} must be an object or a string.")
        name = _clean_name(str(item.get("name") or item.get("card_name") or ""))
        set_code = str(item.get("set") or item.get("set_code") or "").strip().lower()
        number = _clean_number(str(item.get("collector_number") or item.get("number") or ""))
        if not name and not (set_code and number):
            raise ScanError("invalid", f"Card {i}: give a name, or a set and collector_number.")
        if len(name) > 200 or len(set_code) > 6 or len(number) > 8:
            raise ScanError("invalid", f"Card {i}: field too long.")
        if not re.fullmatch(r"[a-z0-9]*", set_code):
            raise ScanError("invalid", f"Card {i}: set must be a set code such as cmr.")
        if number and not re.fullmatch(r"[A-Za-z0-9★†\-]+", number):
            raise ScanError("invalid", f"Card {i}: collector_number looks wrong.")
        qty = item.get("quantity", 1)
        if qty is None:
            qty = 1
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 999:
            raise ScanError("invalid", f"Card {i}: quantity must be an integer from 1 to 999.")
        foil = item.get("foil")
        if foil is not None and not isinstance(foil, bool):
            raise ScanError("invalid", f"Card {i}: foil must be true or false.")
        finish = item.get("finish")
        if finish not in (None, "nonfoil", "foil", "etched"):
            raise ScanError("invalid", f"Card {i}: finish must be nonfoil, foil or etched.")
        if finish in ("nonfoil", "foil"):
            foil = finish == "foil"
        lang = str(item.get("lang") or "").strip().lower()
        if lang and not re.fullmatch(r"[a-z]{2}", lang):
            raise ScanError("invalid", f"Card {i}: lang must be a two-letter code such as en.")
        art_hash = str(item.get("art_hash") or "").strip()
        if art_hash and (len(art_hash) > 512 or not re.fullmatch(r"[A-Za-z0-9+/=_\-]+", art_hash)):
            raise ScanError("invalid", f"Card {i}: art_hash looks wrong.")
        raw_line = str(item.get("raw") or "")[:300]
        out.append(
            CardInput(
                name,
                set_code,
                number,
                qty,
                raw_line,
                foil=foil,
                lang=lang,
                art_hash=art_hash,
                etched=finish == "etched",
            )
        )
    return out


def _clean_number(number: str) -> str:
    number = number.strip()
    stripped = number.lstrip("0")
    if number and not stripped:
        return "0"
    return stripped if re.match(r"\d", stripped or "") else number


def _clean_name(name: str) -> str:
    name = re.sub(r"\s+", " ", name).strip().strip("\"'").strip()
    name = re.sub(r"\s*\*[FE]\*$", "", name)
    return name


DATA_DELETED = "Your data on this gateway was deleted, so nothing was saved. Sign in again to start anew."


def decklist_text(items: list[dict[str, Any]]) -> str:
    cards = []
    for it in items:
        card = it.get("card") or {}
        name = card.get("name") or it.get("name") or (it.get("input") or {}).get("name")
        if not name:
            continue
        cards.append(
            ListCard(
                quantity=int(it.get("quantity", 1)),
                name=name,
                set_code=card.get("set") or "",
                collector_number=card.get("collector_number") or "",
                foil=bool(it.get("foil")) or it.get("finish") == "etched",
                finish="Etched" if it.get("finish") == "etched" else ("Foil" if it.get("foil") else ""),
            )
        )
    return to_text(cards)


def as_changes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    piles: dict[tuple[Any, ...], tuple[dict[str, Any], int]] = {}
    for it in items:
        card = it.get("card")
        if not card or not card.get("name"):
            continue
        change: dict[str, Any] = {"action": "add", "card_name": card["name"]}
        printed = it.get("status") == "printing" and card.get("set") and card.get("collector_number")
        if printed:
            change.update(set_code=str(card["set"]), collector_number=str(card["collector_number"]))
        if it.get("finish") == "etched":
            change["finish"] = "etched"
        elif it.get("foil") is True or (
            printed and it.get("foil") is False and "nonfoil" in (card.get("finishes") or ["nonfoil"])
        ):
            change["foil"] = it["foil"]
        key = tuple(change.values())
        piles[key] = (change, piles.get(key, (change, 0))[1] + int(it.get("quantity", 1)))
    out: list[dict[str, Any]] = []
    for pile, n in piles.values():
        while n > 99:
            out.append({**pile, "quantity": 99})
            n -= 99
        out.append({**pile, "quantity": n})
    return out


def ready_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [it for it in items if it.get("card") and it.get("status") != "conflict"]


def change_fields(resolved: list[dict[str, Any]]) -> dict[str, Any]:
    from ..decks import MAX_CHANGES

    changes = as_changes(resolved)
    out: dict[str, Any] = {"changes": changes}
    if len(changes) > MAX_CHANGES:
        out["change_batches"] = [changes[i : i + MAX_CHANGES] for i in range(0, len(changes), MAX_CHANGES)]
        out["changes_note"] = (
            f"{len(changes)} changes: one proposal takes at most {MAX_CHANGES}, so propose each of "
            "change_batches separately, or use propose_new_deck with decklist_text for a new deck."
        )
    return out


class _Budget:
    def __init__(self, lookups: int, deadline: float):
        self.lookups = lookups
        self.deadline = deadline
        self.recovery: int | None = None

    @property
    def expired(self) -> bool:
        return time.monotonic() >= self.deadline

    def spend(self) -> bool:
        if self.lookups <= 0 or self.expired:
            return False
        self.lookups -= 1
        return True

    def spend_recovery(self) -> bool:
        if self.recovery is not None and self.recovery <= 0:
            return False
        if not self.spend():
            return False
        if self.recovery is not None:
            self.recovery -= 1
        return True


class ScanService:
    def __init__(
        self,
        db: Database,
        scryfall: ScryfallClient,
        *,
        call_seconds: float = MAX_CALL_SECONDS,
        thresholds: ScanThresholds | None = None,
        art_matcher: ArtMatcher | None = None,
    ):
        self.db = db
        self.scryfall = scryfall
        self.call_seconds = call_seconds
        self.names = NameCatalog(lambda: self.scryfall, local=self._copy_names)
        self.not_found = _Cache(ttl=NOT_FOUND_TTL, max_items=2000)
        self.down_misses = _Cache(ttl=MISS_TTL_WITHOUT_CATALOG, max_items=2000)
        self.t = thresholds or ScanThresholds()
        self.art_matcher = art_matcher
        self.copy: PrintingsCopy | None = None
        self.pictures: Any = None
        self.misses = MissStore(db)
        self._identifying: set[str] = set()
        self.store = ScanStore(db)
        self._saves: dict[str, dict[tuple[str, str], str]] = {}
        self._in_flight: set[str] = set()
        self.queue_wait = RESOLVE_WAIT_SECONDS
        self._lookups: dict[str, int] = {}
        self._lookup_waiting: dict[str, int] = {}
        self._resolve_waiting: dict[str, int] = {}
        self._options: dict[str, Any] | None = None
        self._options_error: ScanError | None = None
        self._options_at = 0.0
        self._options_next_try = 0.0
        self._options_task: asyncio.Task[None] | None = None

    def pictures_ready(self) -> bool:
        return self.pictures is not None and self.copy is not None and self.pictures.ready()

    def pictures_status(self) -> dict[str, Any]:
        if self.pictures is None:
            return {"state": "off", "have": 0, "want": None}
        st = dict(self.pictures.status)
        if not self.pictures.enabled:
            st["state"] = "off"
        st["ready"] = self.pictures_ready()
        return st

    async def identify(self, data: bytes, *, owner: str) -> dict[str, Any]:
        from . import picture as pic

        if not self.pictures_ready():
            raise ScanError("unavailable", "Finding cards by their picture isn't ready on this gateway yet.")
        if len(data) > pic.MAX_UPLOAD:
            raise ScanError("invalid", "The picture is too large.")
        if owner in self._identifying:
            raise ScanError("busy", "Still looking at the last picture.")
        self._identifying.add(owner)
        try:
            image = await asyncio.to_thread(pic.decode_picture, data)
            if image is None:
                raise ScanError("invalid", "That isn't a picture the scanner can read.")
            found = await asyncio.to_thread(self.pictures.identify, image)
            if not found.get("sure"):
                from PIL import Image

                turned = await asyncio.to_thread(
                    self.pictures.identify, image.transpose(Image.Transpose.ROTATE_180)
                )
                if turned.get("best") and (
                    not found.get("best") or turned.get("margin", 0.0) > found.get("margin", 0.0)
                ):
                    found = turned
        finally:
            self._identifying.discard(owner)
        best = found.get("best")
        if not best:
            return {"card": None, "sure": False, "margin": 0.0, "same_art": [], "others": []}
        copy = self.copy
        assert copy is not None

        def rows() -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
            card = copy.printing_now(best["set"], best["collector_number"])
            same = [
                r
                for a in found["same_art"]
                if (r := copy.printing_now(a["set"], a["collector_number"])) is not None
            ]
            others = []
            for o in found["others"]:
                r = copy.printing_now(o["set"], o["collector_number"])
                if r is not None:
                    others.append({**r, "similarity": o["similarity"]})
            return card, same, others

        card, same, others = await asyncio.to_thread(rows)
        if card is None:
            return {"card": None, "sure": False, "margin": 0.0, "same_art": [], "others": []}
        same.sort(key=lambda r: str(r.get("released_at") or ""), reverse=True)
        return {
            "card": card,
            "sure": bool(found["sure"]),
            "margin": found["margin"],
            "similarity": best["similarity"],
            "same_art": same,
            "others": others,
        }

    async def resolve(
        self, inputs: list[CardInput], *, owner: str | None = None, waited: list[float] | None = None
    ) -> list[Resolution]:
        if not inputs:
            raise ScanError("invalid", "Nothing to resolve.")
        if len(inputs) > MAX_RESOLVE_CARDS:
            raise _too_many(len(inputs), MAX_RESOLVE_CARDS)
        if owner is None:
            return await self._resolve(inputs)
        start = time.monotonic()
        if owner in self._in_flight and self._resolve_waiting.get(owner, 0) < MAX_RESOLVE_WAITERS_PER_USER:
            self._resolve_waiting[owner] = self._resolve_waiting.get(owner, 0) + 1
            try:
                while owner in self._in_flight and time.monotonic() - start < self.queue_wait:
                    await asyncio.sleep(0.05)
            finally:
                left = self._resolve_waiting.get(owner, 1) - 1
                if left > 0:
                    self._resolve_waiting[owner] = left
                else:
                    self._resolve_waiting.pop(owner, None)
        if owner in self._in_flight:
            raise ScanError(
                "busy",
                "Another card lookup for your account is still running after a short wait; try again "
                "when it has finished.",
                extra={"suggested_wait": SUGGESTED_WAIT_SECONDS},
            )
        if waited is not None and time.monotonic() - start >= 0.05:
            waited.append(time.monotonic() - start)
        self._in_flight.add(owner)
        token = art_owner.set(owner)
        try:
            return await self._resolve(inputs)
        finally:
            art_owner.reset(token)
            self._in_flight.discard(owner)

    @contextlib.contextmanager
    def _lookup_slot(self, owner: str | None) -> Iterator[None]:
        if owner is None:
            yield
            return
        if self._lookups.get(owner, 0) >= MAX_LOOKUPS_PER_USER:
            raise ScanError("busy", "Other card lookups for your account are still running; wait for them.")
        self._lookups[owner] = self._lookups.get(owner, 0) + 1
        try:
            yield
        finally:
            left = self._lookups.get(owner, 1) - 1
            if left > 0:
                self._lookups[owner] = left
            else:
                self._lookups.pop(owner, None)

    async def _free_slot(self, owner: str | None) -> None:
        if owner is None or self._lookups.get(owner, 0) < MAX_LOOKUPS_PER_USER:
            return
        if self._lookup_waiting.get(owner, 0) >= MAX_LOOKUP_WAITERS_PER_USER:
            return
        end = time.monotonic() + LOOKUP_WAIT_SECONDS
        self._lookup_waiting[owner] = self._lookup_waiting.get(owner, 0) + 1
        try:
            while self._lookups.get(owner, 0) >= MAX_LOOKUPS_PER_USER and time.monotonic() < end:
                await asyncio.sleep(0.05)
        finally:
            left = self._lookup_waiting.get(owner, 1) - 1
            if left > 0:
                self._lookup_waiting[owner] = left
            else:
                self._lookup_waiting.pop(owner, None)

    async def _resolve(self, inputs: list[CardInput]) -> list[Resolution]:
        budget = _Budget(MAX_RECOVERY_LOOKUPS_PER_CALL, time.monotonic() + self.call_seconds)
        results: list[Resolution | None] = [None] * len(inputs)
        for i, inp in enumerate(inputs):
            if (missed := self._missed(inp) or self._missed_while_down(inp)) is not None:
                results[i] = missed

        idents: list[dict[str, str]] = []
        owners: list[int] = []
        for i, inp in enumerate(inputs):
            if results[i] is not None:
                continue
            if inp.set_code and inp.collector_number:
                idents.append({"set": inp.set_code, "collector_number": inp.collector_number})
            elif inp.name and inp.set_code:
                idents.append({"name": inp.name, "set": inp.set_code})
            else:
                idents.append({"name": inp.name})
            owners.append(i)
        try:
            async with asyncio.timeout(max(0.0, budget.deadline - time.monotonic())):
                found, missing = await self.scryfall.collection(idents, cached=True)
        except TimeoutError:
            return [r or self._deferred(inp, "budget") for r, inp in zip(results, inputs, strict=True)]
        except ScryfallError as exc:
            if exc.kind == "rate_limited":
                return [
                    r or self._deferred(inp, "rate_limited") for r, inp in zip(results, inputs, strict=True)
                ]
            if exc.kind == "unavailable":
                raise ScanError(exc.kind, str(exc)) from exc
            found, missing = [], idents
        missing_keys = {_ident_key(m) for m in missing}
        checks: dict[int, dict[str, Any]] = {}
        fi = 0
        for i, ident in zip(owners, idents, strict=True):
            if _ident_key(ident) in missing_keys or fi >= len(found):
                continue
            card = found[fi]
            if not _matches_ident(card, ident):
                continue
            fi += 1
            inp = inputs[i]
            status = "printing" if "collector_number" in ident else "exact"
            if status == "printing" and inp.name and not _same_name(inp.name, card["name"]):
                checks[i] = card
                continue
            results[i] = Resolution(inp, status, summarize(card))

        if any(r is None and inp.name for r, inp in zip(results, inputs, strict=True)):
            await self.names.ready(min(CATALOG_WAIT_SECONDS, max(0.0, budget.deadline - time.monotonic())))

        fruitless = 0
        for i, inp in enumerate(inputs):
            if results[i] is not None:
                continue
            if budget.expired:
                for j in range(i, len(inputs)):
                    if results[j] is None:
                        results[j] = self._deferred(inputs[j], "budget")
                break
            if i in checks:
                inp = replace(inp, set_code="", collector_number="")
            before = budget.lookups
            try:
                async with asyncio.timeout(max(0.0, budget.deadline - time.monotonic())):
                    res = await self._resolve_one(inp, budget)
            except TimeoutError:
                for j in range(i, len(inputs)):
                    if results[j] is None:
                        results[j] = self._deferred(inputs[j], "budget")
                break
            except ScanError as exc:
                if exc.kind != "rate_limited":
                    raise
                for j in range(i, len(inputs)):
                    if results[j] is None:
                        results[j] = self._deferred(inputs[j], "rate_limited")
                break
            if i in checks:
                res = self._settle_printing(inputs[i], checks[i], res)
            elif res.status == "not_found" and inp.name:
                if budget.recovery != 0:
                    self.not_found.put(_miss_key(inp), res)
                elif not self.names.loaded:
                    self.down_misses.put(_miss_key(inp), res)
                if budget.lookups < before and not self.names.loaded:
                    fruitless += 1
                    if fruitless >= MAX_FRUITLESS_RECOVERIES_WITHOUT_CATALOG:
                        budget.recovery = 0
            results[i] = res
        for i, inp in enumerate(inputs):
            res = results[i]
            if res is None or budget.expired or not _wants_default(inp, res):
                continue
            try:
                async with asyncio.timeout(max(0.0, budget.deadline - time.monotonic())):
                    results[i] = await self._prefer_released(inp, res)
            except TimeoutError:
                break
            except ScanError as exc:
                if exc.kind != "rate_limited":
                    raise
                break
        if self.art_matcher is not None:
            for i, inp in enumerate(inputs):
                res = results[i]
                if (
                    res is not None
                    and res.card
                    and inp.art_hash
                    and res.status in ("exact", "fuzzy", "printing")
                ):
                    if not budget.spend():
                        break
                    results[i] = await self._apply_art_match(inp, res, budget)
        return [r for r in results if r is not None]

    def _settle_printing(self, inp: CardInput, printed: dict[str, Any], by_name: Resolution) -> Resolution:
        where = f"{inp.set_code.upper()} {inp.collector_number}"
        if by_name.card and _same_card(by_name.card, printed):
            return Resolution(inp, "printing", summarize(printed), f"title read as “{inp.name}”")
        if by_name.card is None and _unique_completion(inp.name, by_name.completions, printed["name"]):
            return Resolution(inp, "printing", summarize(printed), f"title read as “{inp.name}”")
        confident = by_name.card is not None and (
            by_name.status == "exact"
            or _similarity(inp.name, by_name.card["name"]) >= self.t.fuzzy_confident_similarity
        )
        if confident:
            assert by_name.card is not None
            note = f"{where} is {printed['name']}, which does not match “{inp.name}”; matched by name instead"
            if by_name.note:
                note += f"; {by_name.note}"
            requested = {
                "set": inp.set_code,
                "collector_number": inp.collector_number,
                "name": printed["name"],
            }
            return Resolution(
                inp, "conflict", by_name.card, note, by_name.suggestions, conflict=True, requested=requested
            )
        names = [printed["name"]] + ([by_name.card["name"]] if by_name.card else []) + by_name.suggestions
        sugg: list[str] = []
        for n in names:
            if n not in sugg:
                sugg.append(n)
        return Resolution(
            inp,
            "ambiguous",
            note=f"{where} is {printed['name']} but the title read “{inp.name}”; pick the right card",
            suggestions=sugg[:MAX_SUGGESTIONS],
            conflict=True,
        )

    async def _prefer_released(self, inp: CardInput, res: Resolution) -> Resolution:
        card = res.card
        assert card is not None
        try:
            prints = (await self.scryfall.prints(str(card["oracle_id"])))["cards"]
        except ScryfallError as exc:
            if exc.kind == "rate_limited":
                raise ScanError("rate_limited", str(exc)) from exc
            logger.info("printings lookup for a default printing failed: %s", exc.kind)
            return res
        finish = "foil" if inp.foil else None
        pick = default_printing(prints, finish)
        notes: list[str] = []
        if pick is None and finish:
            have = ", ".join(sorted({f for c in prints for f in c.get("finishes") or []})) or "none listed"
            notes.append(f"no printing of {card['name']} comes in foil (finishes: {have})")
            pick = default_printing(prints)
        if pick is None:
            if not good_default(card):
                notes.append(f"{card['name']} has no printing out on paper yet; kept {_where(card)}")
        elif pick.get("scryfall_id") != card.get("scryfall_id"):
            newer: list[dict[str, Any]] = []
            for c in prints:
                if c is pick:
                    break
                if not good_default(c):
                    row = {k: c[k] for k in ("set", "collector_number", "released_at") if c.get(k)}
                    row.update({k: c[k] for k in ("unreleased", "paper") if k in c})
                    newer.append(row)
            res.newer = newer[:MAX_NEWER]
            if card.get("unreleased"):
                notes.append(
                    f"Scryfall's newest printing {_where(card)} is not out until {card.get('released_at')}; "
                    f"using {_where(pick)}"
                )
            elif not good_default(card):
                notes.append(f"{_where(card)} is not sold on paper; using {_where(pick)}")
            else:
                notes.append(f"using {_where(pick)}, the newest printing in foil")
            res.card = pick
        res.note = "; ".join(n for n in [res.note, *notes] if n)
        return res

    async def _apply_art_match(self, inp: CardInput, res: Resolution, budget: _Budget) -> Resolution:
        assert self.art_matcher is not None and res.card is not None
        try:
            async with asyncio.timeout(max(0.0, budget.deadline - time.monotonic())):
                chosen = await self.art_matcher(inp, res.card)
        except TimeoutError:
            logger.warning("art matcher ran out of this call's time budget")
            return res
        except Exception:
            logger.exception("art matcher failed")
            return res
        if not chosen:
            return res
        if chosen.get("name") and res.status != "printing" and _same_name(chosen["name"], res.card["name"]):
            res.card = summarize(chosen)
            res.note = (res.note + "; " if res.note else "") + "printing chosen by artwork"
        if isinstance(chosen.get("art"), dict):
            res.art = chosen["art"]
            if chosen["art"].get("note"):
                res.note = (res.note + "; " if res.note else "") + str(chosen["art"]["note"])
        return res

    def _deferred(self, inp: CardInput, why: str) -> Resolution:
        if why == "budget":
            note = "not looked up yet; this call's lookup time is used up, resolve the remaining names again"
        else:
            n = max(1, self.scryfall.retry_in())
            note = (
                f"Not looked up yet. {outage('slow_down', 'Scryfall')} Its lookups wait {n} "
                f"second{'' if n == 1 else 's'}; try again after that."
            )
        return Resolution(inp, "deferred", note=note)

    async def _resolve_one(self, inp: CardInput, budget: _Budget | None = None) -> Resolution:
        if budget is None:
            budget = _Budget(MAX_RECOVERY_LOOKUPS_PER_CALL, time.monotonic() + self.call_seconds)
        if inp.set_code and inp.collector_number and not inp.name:
            return Resolution(inp, "not_found", note=f"No card {inp.set_code.upper()} {inp.collector_number}")
        if not inp.name:
            return Resolution(inp, "not_found", note="no name given")
        note = ""
        try:
            card = await self.scryfall.named(inp.name, fuzzy=True, set_code=inp.set_code or None)
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited"):
                raise ScanError(exc.kind, str(exc)) from exc
            if exc.kind == "ambiguous":
                sugg = await self._suggest(inp.name)
                if not sugg:
                    recovered = await self._recover(inp, "", budget)
                    if recovered is not None:
                        return recovered
                return Resolution(
                    inp, "ambiguous", note=str(exc), suggestions=sugg[:MAX_SUGGESTIONS], completions=sugg
                )
            card = None
            if inp.set_code:
                try:
                    card = await self.scryfall.named(inp.name, fuzzy=True)
                    note = f"not in {inp.set_code.upper()}; "
                except ScryfallError as exc2:
                    if exc2.kind == "rate_limited":
                        raise ScanError("rate_limited", str(exc2)) from exc2
                    card = None
            if card is None:
                sugg = await self._suggest(inp.name)
                if not sugg:
                    recovered = await self._recover(inp, note, budget)
                    if recovered is not None:
                        return recovered
                return Resolution(
                    inp, "not_found", note=str(exc), suggestions=sugg[:MAX_SUGGESTIONS], completions=sugg
                )
        summary = summarize(card)
        missed = bool(inp.set_code) and not (
            str(card.get("set") or "").lower() == inp.set_code
            and inp.collector_number in ("", str(card.get("collector_number") or ""))
        )
        if missed and not note:
            wanted = f"{inp.set_code.upper()} {inp.collector_number}".strip()
            note = (
                f"{wanted} is no printing of {card['name']}; "
                f"matched {str(card.get('set') or '').upper()} {card.get('collector_number')} instead; "
            )
        if _same_name(inp.name, card["name"]):
            res = Resolution(inp, "exact", summary, note.rstrip("; "))
            res.printing_not_found = missed
            return res
        score = _similarity(inp.name, card["name"])
        if score >= self.t.fuzzy_confident_similarity:
            return Resolution(inp, "fuzzy", summary, f"{note}matched “{card['name']}” from “{inp.name}”")
        suggestions = await self._suggest(inp.name)
        best_sugg = max(suggestions, key=lambda n: _similarity(inp.name, n), default=None)
        if best_sugg and _similarity(inp.name, best_sugg) > max(score, 0.6) and best_sugg != card["name"]:
            try:
                card = await self.scryfall.named(best_sugg)
                summary = summarize(card)
                score = _similarity(inp.name, card["name"])
            except ScryfallError as exc:
                if exc.kind == "rate_limited":
                    raise ScanError("rate_limited", str(exc)) from exc
        if score < self.t.fuzzy_min_similarity:
            sugg = [card["name"]] + [s for s in suggestions if s != card["name"]]
            return Resolution(
                inp,
                "ambiguous",
                note=f"“{inp.name}” is not close enough to any card name",
                suggestions=sugg[:MAX_SUGGESTIONS],
                completions=suggestions,
            )
        return Resolution(
            inp,
            "fuzzy",
            summary,
            f"{note}matched “{card['name']}” from “{inp.name}”",
            [s for s in suggestions if s != card["name"]][:MAX_SUGGESTIONS],
            completions=suggestions,
        )

    async def _recover(self, inp: CardInput, note: str, budget: _Budget) -> Resolution | None:
        name = inp.name
        spend = budget.spend_recovery
        bases = [name, *trimmed_starts(name)]

        variants = ocr_variants(name, MAX_VARIANT_LOOKUPS)
        for base in bases[1:]:
            variants += [base, *ocr_variants(base, MAX_VARIANT_LOOKUPS)]
        for variant in dict.fromkeys(variants):
            if variant not in bases and self.names.known(variant) is False:
                continue
            if not spend():
                return None
            try:
                card = await self.scryfall.named(variant, fuzzy=True)
            except ScryfallError as exc:
                if exc.kind in ("unavailable", "rate_limited"):
                    raise ScanError(exc.kind, str(exc)) from exc
                continue
            if _similarity(name, card["name"]) >= self.t.fuzzy_min_similarity:
                return Resolution(
                    inp,
                    "fuzzy",
                    summarize(card),
                    f"{note}matched “{card['name']}” from “{name}” after correcting likely scan errors",
                )
        for base in bases:
            found = await self._recover_prefix(inp, base, note, budget)
            if found is not None:
                return found
        return None

    async def _recover_prefix(
        self, inp: CardInput, base: str, note: str, budget: _Budget
    ) -> Resolution | None:
        name = inp.name
        spend = budget.spend_recovery
        tried: set[str] = set()
        lookups = 0
        for cut in range(len(base) - 1, MIN_PREFIX - 1, -1):
            prefix = base[:cut].rstrip()
            if len(prefix) < MIN_PREFIX or prefix in tried:
                continue
            tried.add(prefix)
            most = MAX_PREFIX_LOOKUPS if self.names.loaded else MAX_SCRYFALL_PREFIX_LOOKUPS
            if lookups >= most or not spend():
                break
            lookups += 1
            try:
                names = await self._complete(prefix)
            except ScryfallError as exc:
                if exc.kind in ("unavailable", "rate_limited"):
                    raise ScanError(exc.kind, str(exc)) from exc
                continue
            ranked = _rank_candidates(name, names, self.t.fuzzy_min_similarity)
            if not ranked:
                continue
            suggestions = [n for _, n in ranked][:MAX_SUGGESTIONS]
            if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < self.t.ambiguity_margin:
                return Resolution(
                    inp,
                    "ambiguous",
                    note=f"“{name}” could be any of several cards",
                    suggestions=suggestions,
                )
            if not spend():
                return None
            try:
                card = await self.scryfall.named(ranked[0][1])
            except ScryfallError as exc:
                if exc.kind in ("unavailable", "rate_limited"):
                    raise ScanError(exc.kind, str(exc)) from exc
                continue
            return Resolution(
                inp,
                "fuzzy",
                summarize(card),
                f"{note}matched “{card['name']}” from “{name}” by its first letters",
                suggestions[1:],
            )
        return None

    def _copy_names(self) -> list[str]:
        return self.copy.card_names_now() if self.copy is not None else []

    def _missed(self, inp: CardInput) -> Resolution | None:
        if not inp.name:
            return None
        kept = self.not_found.get(_miss_key(inp))
        return replace(kept, input=inp) if kept is not None else None

    def _missed_while_down(self, inp: CardInput) -> Resolution | None:
        if not inp.name or not len(self.down_misses):
            return None
        if self.names.loaded:
            self.down_misses.clear()
            return None
        kept = self.down_misses.get(_miss_key(inp))
        return replace(kept, input=inp) if kept is not None else None

    async def _complete(self, text: str) -> list[str]:
        self.names.ensure()
        local = self.names.suggest(text)
        if local is not None:
            return local
        return await self.scryfall.autocomplete(text)

    async def _suggest(self, name: str) -> list[str]:
        try:
            return await self._complete(name)
        except ScryfallError as exc:
            if exc.kind == "rate_limited":
                raise ScanError("rate_limited", str(exc)) from exc
            return []

    async def printings(
        self,
        oracle_id: str,
        *,
        owner: str | None = None,
        page: int | str | None = 1,
        finish: str | None = None,
        frame: str | None = None,
        border: str | None = None,
        order: str | None = None,
        set_code: str | None = None,
        number: str | None = None,
    ) -> dict[str, Any]:
        oid = str(oracle_id or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", oid):
            raise ScanError("invalid", "oracle_id must be a Scryfall oracle ID.")
        num = str(page if page not in (None, "") else 1).strip()
        if not (num.isascii() and num.isdigit()) or not 1 <= int(num) <= PRINT_PAGES:
            raise ScanError("invalid", f"page must be a whole number from 1 to {PRINT_PAGES}.")
        picks: dict[str, str | None] = {}
        for key, value, allowed in (
            ("finish", finish, PRINT_FINISHES),
            ("frame", frame, PRINT_FRAMES),
            ("border", border, PRINT_BORDERS),
            ("order", order, tuple(PRINT_ORDERS)),
        ):
            v = str(value or "").strip().lower() or None
            if v is not None and v not in allowed:
                raise ScanError("invalid", f"{key} must be one of: {', '.join(allowed)}.")
            picks[key] = v
        sort = picks.pop("order") or "newest"
        code = str(set_code or "").strip().lower()
        cn = str(number or "").strip()
        if code or cn:
            if not (_PRINT_SET.fullmatch(code) and _PRINT_NUMBER.fullmatch(cn)) or num != "1":
                raise ScanError("invalid", "Set and number must name one printing, on page 1.")
            picks.update(set_code=code, number=cn)
        await self._free_slot(owner)
        try:
            with self._lookup_slot(owner):
                try:
                    out = await self.scryfall.prints(oid, page=int(num), order=sort, **picks)
                except ScryfallError as exc:
                    kept = await self._from_copy(exc, oid, page=int(num), order=sort, **picks)
                    if kept is None:
                        raise
                    out = kept
                if sort != "newest":
                    return out
                return {**out, "cards": sorted(out["cards"], key=lambda c: not good_default(c))}
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited", "not_found"):
                raise ScanError(exc.kind, str(exc)) from exc
            raise ScanError("unavailable", str(exc)) from exc

    async def _from_copy(self, exc: ScryfallError, oracle_id: str, **kw: Any) -> dict[str, Any] | None:
        if self.copy is None or exc.kind not in ("unavailable", "rate_limited"):
            return None
        try:
            return await self.copy.prints(oracle_id, **kw)
        except Exception:
            logger.warning("the local copy of Scryfall's printings could not be read", exc_info=True)
            return None

    async def oracle_from_copy(self, name: str) -> tuple[str, str] | None:
        if self.copy is None:
            return None
        try:
            return await self.copy.oracle_of(name)
        except Exception:
            logger.warning("the local copy of Scryfall's printings could not be read", exc_info=True)
            return None

    async def printing(self, set_code: str, number: str, *, owner: str | None = None) -> dict[str, Any]:
        code = str(set_code or "").strip().lower()
        cn = str(number or "").strip()
        if not (_PRINT_SET.fullmatch(code) and _PRINT_NUMBER.fullmatch(cn)):
            raise ScanError("invalid", "Set and number must name one printing.")
        key = f"print:{code}:{cn.lower()}"
        if (hit := self.scryfall.cards.get(key)) is not None:
            return hit
        await self._free_slot(owner)
        try:
            with self._lookup_slot(owner):
                found, _ = await self.scryfall.collection([{"set": code, "collector_number": cn}])
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited"):
                raise ScanError(exc.kind, str(exc)) from exc
            raise ScanError("unavailable", str(exc)) from exc
        if not found:
            raise ScanError("not_found", f"Scryfall has no printing {code.upper()} {cn}.")
        summary = summarize(found[0])
        self.scryfall.cards.put(key, summary)
        return summary

    async def named_raw(self, name: str, *, owner: str | None = None) -> dict[str, Any]:
        try:
            with self._lookup_slot(owner):
                return await self.scryfall.named_raw(name)
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited", "not_found"):
                raise ScanError(exc.kind, str(exc)) from exc
            raise ScanError("unavailable", str(exc)) from exc

    async def rulings(self, card_id: str, *, owner: str | None = None) -> list[dict[str, str]]:
        try:
            with self._lookup_slot(owner):
                return await self.scryfall.rulings(card_id)
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited", "not_found"):
                raise ScanError(exc.kind, str(exc)) from exc
            raise ScanError("unavailable", str(exc)) from exc

    async def suggest(self, query: str, *, owner: str | None = None) -> list[str]:
        query = query.strip()
        if len(query) < 2 or len(query) > 100:
            return []
        self.names.ensure()
        local = self.names.suggest(query)
        if local is not None:
            return local
        try:
            with self._lookup_slot(owner):
                return (await self.scryfall.autocomplete(query))[:20]
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited"):
                raise ScanError(exc.kind, str(exc)) from exc
            return []

    async def peek(self, names: list[str], *, owner: str | None = None) -> list[dict[str, Any]]:
        wanted: list[str] = []
        seen: set[str] = set()
        for n in names:
            n = " ".join(n.split())
            k = _norm(n)
            if n and 2 <= len(n) <= 150 and k not in seen:
                seen.add(k)
                wanted.append(n)
        wanted = wanted[:20]
        out: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        for n in wanted:
            hit = self.scryfall.cards.get(f"peek:{_norm(n)}")
            if hit is not None and same_name(n, str(hit.get("name") or "")):
                out[_norm(n)] = hit
            else:
                missing.append(n)
        if missing:
            try:
                with self._lookup_slot(owner):
                    found, _ = await self.scryfall.collection([{"name": n} for n in missing])
            except ScryfallError as exc:
                if exc.kind in ("unavailable", "rate_limited"):
                    raise ScanError(exc.kind, str(exc)) from exc
                if exc.kind == "contract":
                    raise ScanError("unavailable", str(exc)) from exc
                found = []
            for card in found:
                summary = summarize(card)
                got = str(summary.get("name") or "")
                for n in missing:
                    if _norm(n) not in out and same_name(n, got):
                        out[_norm(n)] = summary
                        self.scryfall.cards.put(f"peek:{_norm(n)}", summary)
            left = [n for n in missing if _norm(n) not in out]
            if 0 < len(left) <= PEEK_EXTRAS:
                for n in left:
                    try:
                        with self._lookup_slot(owner):
                            card = await self.scryfall.exact_card(n)
                    except ScryfallError as exc:
                        if exc.kind in ("unavailable", "rate_limited"):
                            raise ScanError(exc.kind, str(exc)) from exc
                        continue
                    summary = summarize(card)
                    out[_norm(n)] = summary
                    self.scryfall.cards.put(f"peek:{_norm(n)}", summary)
        return [out[_norm(n)] for n in wanted if _norm(n) in out]

    async def search_cards(
        self,
        query: str,
        *,
        order: str = "name",
        direction: str = "auto",
        page: int = 1,
        owner: str | None = None,
    ) -> dict[str, Any]:
        try:
            with self._lookup_slot(owner):
                return await self.scryfall.search(query, order=order, direction=direction, page=page)
        except ScryfallError as exc:
            if exc.kind in ("unavailable", "rate_limited", "invalid"):
                raise ScanError(exc.kind, str(exc)) from exc
            raise ScanError("unavailable", str(exc)) from exc

    TYPE_CATALOGS = (
        ("card-types", "Types"),
        ("supertypes", "Supertypes"),
        ("artifact-types", "Artifact types"),
        ("enchantment-types", "Enchantment types"),
        ("land-types", "Land types"),
        ("spell-types", "Spell types"),
        ("planeswalker-types", "Planeswalker types"),
        ("creature-types", "Creature types"),
        ("battle-types", "Battle types"),
    )

    def ensure_search_options(self) -> None:
        if self._options_task is not None and not self._options_task.done():
            return
        fresh = self._options is not None and not self._options["partial"]
        if fresh and time.monotonic() - self._options_at < OPTIONS_TTL:
            return
        if time.monotonic() < self._options_next_try:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._options_next_try = time.monotonic() + OPTIONS_RETRY_SECONDS
        self._options_task = loop.create_task(self._read_search_options(), context=contextvars.Context())

    async def search_options(self) -> dict[str, Any]:
        self.ensure_search_options()
        if self._options is None and self._options_task is not None:
            await asyncio.shield(self._options_task)
        if self._options is None:
            raise self._options_error or ScanError("unavailable", "Scryfall's lists could not be read.")
        return self._options

    def close(self) -> None:
        self.names.close()
        if self.copy is not None:
            self.copy.close()
        if self._options_task is not None and not self._options_task.done():
            self._options_task.cancel()
        self._options_task = None

    async def _read_search_options(self) -> None:
        try:
            await self._read_search_options_now()
        except Exception as exc:
            logger.warning("card search lists not read (%s)", exc)
            self._options_error = ScanError("unavailable", "Scryfall's lists could not be read.")

    async def _read_search_options_now(self) -> None:
        partial = False
        sets: list[dict[str, Any]] = []
        groups: list[dict[str, Any]] = []
        try:
            sets = await self.scryfall.sets_list()
        except ScryfallError as exc:
            if exc.kind == "rate_limited":
                self._options_error = ScanError(exc.kind, str(exc))
                return
            partial = True
        for name, label in self.TYPE_CATALOGS:
            try:
                values = await self.scryfall.catalog(name)
            except ScryfallError as exc:
                partial = True
                if exc.kind == "rate_limited":
                    break
                continue
            groups.append({"label": label, "values": values})
        blocks: dict[str, str] = {}
        for row in sets:
            if row["block_code"] and row["block_code"] not in blocks:
                blocks[row["block_code"]] = row["block"] or row["block_code"].upper()
        out = {
            "sets": [{k: row[k] for k in ("code", "name", "type", "released", "digital")} for row in sets],
            "blocks": [{"code": code, "name": name} for code, name in blocks.items()],
            "types": groups,
            "partial": partial,
        }
        if self._options is None or not partial or self._options["partial"]:
            self._options, self._options_at, self._options_error = out, time.monotonic(), None

    def describe(self, results: list[Resolution]) -> dict[str, Any]:
        items = [r.as_dict() for r in results]
        counts = {s: 0 for s in STATUSES}
        for r in results:
            counts[r.status] = counts.get(r.status, 0) + 1
        resolved = ready_items(items)
        deferred = counts.get("deferred", 0)
        conflicts = counts.get("conflict", 0)
        out = {
            "complete": deferred == 0 and conflicts == 0,
            "card_count": sum(it["quantity"] for it in resolved),
            "distinct": len(resolved),
            "needs_review": [
                i
                for i, r in enumerate(results)
                if r.status not in ("exact", "printing") or r.finish_unavailable or r.printing_not_found
            ],
            "status_counts": {k: v for k, v in counts.items() if v},
            "cards": items,
            "decklist_text": decklist_text(resolved),
            **change_fields(resolved),
        }
        if conflicts:
            out["conflicts"] = conflicts
            out["conflicts_note"] = (
                f"{conflicts} of {len(results)} lines name a printing that is a different card. They are "
                "left out of decklist_text and changes until the user says which card they mean."
            )
        if deferred:
            n = self.scryfall.retry_in()
            out["deferred"] = deferred
            out["retry_in"] = n
            head = f"{deferred} of {len(results)} names were not looked up"
            if n:
                out["message"] = (
                    f"{head}. {outage('slow_down', 'Scryfall')} Keep the resolved cards and resolve "
                    f"the deferred names again in about {n} s."
                )
            else:
                out["message"] = (
                    f"{head}: this call's lookup time was used up. Keep the resolved cards and resolve "
                    "the deferred names again now."
                )
        return out

    async def prices(self, cards: Any, *, owner: str) -> dict[str, dict[str, str]]:
        if not isinstance(cards, list) or len(cards) > MAX_CARDS:
            raise ScanError("invalid", f"Prices are read for at most {MAX_CARDS} cards at a time.")
        wanted: dict[str, str] = {}
        for card in cards:
            row = card if isinstance(card, dict) else {}
            sid, oid = str(row.get("id") or ""), str(row.get("oracle_id") or "")
            if _CARD_ID.fullmatch(sid):
                wanted[sid] = oid if _CARD_ID.fullmatch(oid) else ""
        if not wanted:
            return {}
        await self._free_slot(owner)
        with self._lookup_slot(owner):
            try:
                found, _ = await self.scryfall.collection([{"id": sid} for sid in wanted], cached=True)
            except ScryfallError as exc:
                kept = await self._copy_prices(wanted)
                if not kept:
                    raise ScanError(exc.kind, str(exc)) from exc
                return kept
        return {str(c["id"]): card_prices(c) for c in found if c.get("id")}

    async def _copy_prices(self, wanted: dict[str, str]) -> dict[str, dict[str, str]]:
        if self.copy is None:
            return {}
        rows = await asyncio.to_thread(self.copy.printings_of_now, [oid for oid in wanted.values() if oid])
        return {str(r["id"]): card_prices(r) for many in rows.values() for r in many if r["id"] in wanted}

    def _store(self, row: dict[str, Any], *, known_only: bool = False) -> bool:
        try:
            return self.store.save(row, known_only=known_only)
        except MemberGone as exc:
            raise ScanError("not_found", DATA_DELETED) from exc

    def new_session(
        self, sub: str, name: str, items: list[dict[str, Any]], *, source: str, sid: Any = None, **sent: Any
    ) -> dict[str, Any]:
        wanted = sid if isinstance(sid, str) and _SESSION_ID.fullmatch(sid) else ""
        if wanted and self.store.get(wanted, sub):
            return self.update_session(sub, wanted, name=name, items=items, rev="new", **sent)
        name = _clean_session_name(name)
        items = _clean_items(items)
        sid = wanted if wanted and not self.store.taken(wanted) else "scan_" + secrets.token_urlsafe(9)
        now = int(time.time())
        row = {
            "id": sid,
            "owner_sub": sub,
            "name": name,
            "status": "open",
            "source": source,
            "items": items,
            "created_at": now,
            "updated_at": now,
        }
        if not self._store(row):
            raise ScanError(
                "full",
                f"You have {MAX_SESSIONS_PER_USER} saved scans, the most this gateway keeps. Delete one "
                "under Sessions on the Scan page, then save again.",
            )
        self._note_save(sub, sid, items, sent.get("save"))
        self.db.audit(
            "scan_session_created", sub=sub, detail={"id": sid, "items": len(items), "source": source}
        )
        return self.describe_session(row)

    def update_session(self, sub: str, sid: str, **fields: Any) -> dict[str, Any]:
        row = self.store.get(sid, sub)
        if not row:
            raise ScanError("not_found", "No such scan session for your account.")
        if "name" in fields and fields["name"] is not None:
            row["name"] = _clean_session_name(str(fields["name"]))
        if "items" in fields and fields["items"] is not None:
            items = _clean_items(fields["items"])
            if items != row["items"]:
                self._refuse_older(sub, row, fields.get("rev"), fields.get("sends"))
            row["items"] = items
        if "status" in fields and fields["status"] is not None:
            if fields["status"] not in ("open", "done"):
                raise ScanError("invalid", "Status must be open or done.")
            row["status"] = fields["status"]
        row["updated_at"] = int(time.time())
        if not self._store(row, known_only=True):
            raise ScanError("not_found", "No such scan session for your account.")
        self._note_save(sub, sid, row["items"], fields.get("save"))
        return self.describe_session(row)

    def _note_save(self, sub: str, sid: str, items: list[dict[str, Any]], save: Any) -> None:
        if isinstance(save, str) and 0 < len(save) <= 64:
            own = self._saves.setdefault(sub, {})
            own[(sid, save)] = _rev(items)
            while len(own) > MAX_NOTED_SAVES:
                own.pop(next(iter(own)))

    def _refuse_older(self, sub: str, row: dict[str, Any], rev: Any, sends: Any) -> None:
        if not rev:
            return
        own = [s for s in sends if isinstance(s, str)][:8] if isinstance(sends, list) else []
        noted = self._saves.get(sub, {})
        if _rev(row["items"]) not in {str(rev), *(noted.get((row["id"], s)) for s in own)}:
            raise ScanError("changed", "This scan was changed in another place since it was opened.")

    def delete_session(self, sub: str, sid: str, rev: Any = None, sends: Any = None) -> None:
        row = self.store.get(sid, sub) if rev else None
        if row:
            self._refuse_older(sub, row, rev, sends)
        if not self.store.delete(sid, sub):
            raise ScanError("not_found", "No such scan session for your account.")
        self.db.audit("scan_session_deleted", sub=sub, detail={"id": sid})

    def get_session(self, sub: str, sid: str) -> dict[str, Any]:
        row = self.store.get(sid, sub)
        if not row:
            raise ScanError("not_found", "No such scan session for your account.")
        return self.describe_session(row)

    def find_session(self, sub: str, ref: str) -> dict[str, Any]:
        ref = ref.strip()
        row = self.store.get(ref, sub) if ref.startswith("scan_") else None
        if row is None:
            for r in self.store.list(sub, MAX_SESSIONS_PER_USER):
                if r["name"].lower() == ref.lower():
                    row = self.store.get(r["id"], sub)
                    break
        if row is None:
            raise ScanError("not_found", f"No scan session named or numbered “{ref[:40]}” for your account.")
        return self.describe_session(row)

    def list_sessions(self, sub: str) -> list[dict[str, Any]]:
        return self.store.list(sub, MAX_SESSIONS_PER_USER)

    async def are_cards(self, names: list[str]) -> dict[str, bool | None]:
        out: dict[str, bool | None] = {}
        asked = 0
        for name in names:
            found = self.names.known(name)
            if found is False:
                if asked >= MAX_CARD_CHECK_LOOKUPS:
                    found = None
                else:
                    asked += 1
                    try:
                        await self.scryfall.named(name)
                        found = True
                    except ScryfallError as exc:
                        found = False if exc.kind == "not_found" else None
            out[name] = found
        return out

    async def did_you_mean(self, names: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in names[:MAX_CARD_CHECK_LOOKUPS]:
            try:
                card = await self.scryfall.named(name, fuzzy=True)
            except ScryfallError as exc:
                if exc.kind != "not_found":
                    continue
                budget = _Budget(MAX_RECOVERY_LOOKUPS_PER_CALL, time.monotonic() + self.call_seconds)
                try:
                    res = await self._recover(CardInput(name=name), "", budget)
                except ScanError:
                    res = None
                if res is None or not res.card:
                    continue
                card = res.card
            found = str(card.get("name") or "")
            if found and found.casefold() != name.casefold():
                out[name] = found
        return out

    def guessed_names(self, sub: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for listed in self.store.list(sub):
            row = self.store.get(listed["id"], sub)
            for it in (row or {}).get("items", []):
                card = it.get("card") or {}
                read = str((it.get("input") or {}).get("name") or "")
                if it.get("status") == "fuzzy" and card.get("name") and read:
                    out.setdefault(str(card["name"]).lower(), read)
        return out

    @staticmethod
    def describe_session(row: dict[str, Any]) -> dict[str, Any]:
        items = row["items"]
        found = [it for it in items if it.get("card")]
        resolved = ready_items(items)
        return {
            "id": row["id"],
            "name": row["name"],
            "status": row["status"],
            "source": row["source"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "item_count": len(items),
            "card_count": sum(int(it.get("quantity", 1)) for it in items),
            "unresolved": len(items) - len(found),
            "items": items,
            "rev": _rev(items),
            "decklist_text": decklist_text(resolved),
            **change_fields(resolved),
        }


def _wants_default(inp: CardInput, res: Resolution) -> bool:
    card = res.card
    if not card or res.status == "printing" or not card.get("oracle_id"):
        return False
    if inp.set_code and str(card.get("set") or "").lower() == inp.set_code:
        return False
    return not good_default(card, "foil" if inp.foil else None)


def _where(card: dict[str, Any]) -> str:
    return f"{str(card.get('set') or '').upper()} #{card.get('collector_number')}"


def _matches_ident(card: dict[str, Any], ident: dict[str, Any]) -> bool:
    if "collector_number" in ident:
        return (
            str(card.get("set", "")).lower() == ident["set"].lower()
            and str(card.get("collector_number", "")).lower() == ident["collector_number"].lower()
        )
    if "set" in ident and str(card.get("set", "")).lower() != ident["set"].lower():
        return False
    return _same_name(ident.get("name", ""), str(card.get("name", "")))


def _ident_key(ident: dict[str, Any]) -> str:
    return "|".join(f"{k}={str(v).lower()}" for k, v in sorted(ident.items()))


PEEK_EXTRAS = 2


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


_DIGITS_TO_L = str.maketrans({"0": "o", "1": "l", "5": "s", "8": "B"})
_DIGITS_TO_I = str.maketrans({"0": "o", "1": "i", "5": "s", "8": "B"})
_SWAPS = (("l", "i"), ("i", "l"), ("I", "l"), ("rn", "m"), ("m", "rn"))


def _miss_key(inp: CardInput) -> str:
    return f"{fold(inp.name)}|{inp.set_code.lower()}|{inp.collector_number.lower()}"


def ocr_variants(name: str, limit: int) -> list[str]:
    out: list[str] = []

    def add(v: str) -> None:
        if v != name and v not in out and len(out) < limit:
            out.append(v)

    folded = name.translate(_DIGITS_TO_L)
    add(folded)
    add(name.translate(_DIGITS_TO_I))
    for a, b in _SWAPS:
        start = 0
        while (pos := folded.find(a, start)) != -1:
            add(folded[:pos] + b + folded[pos + len(a) :])
            start = pos + 1
    return out


def trimmed_starts(name: str) -> list[str]:
    out: list[str] = []
    first, _, rest = name.partition(" ")
    if len(first) == 1 and first.islower() and rest.strip():
        out.append(rest.strip())
    if len(name) > 2 and (name[0].islower() or (name[0] in "Il1" and name[1].isupper())):
        out.append(name[1:].lstrip())
    return [v for v in dict.fromkeys(out) if len(_norm(v)) >= MIN_PREFIX]


def _rank_candidates(name: str, names: list[str], min_similarity: float) -> list[tuple[float, str]]:
    seen: set[str] = set()
    ranked: list[tuple[float, str]] = []
    for n in names:
        key = _norm(n.split("//")[0])
        if key in seen:
            continue
        seen.add(key)
        score = _similarity(name, n)
        if score >= min_similarity:
            ranked.append((score, n))
    ranked.sort(key=lambda t: -t[0])
    return ranked


def _similarity(a: str, b: str) -> float:
    import difflib

    na, nb = _norm(a), _norm(b)
    front = _norm(b.split("//")[0])
    return max(
        difflib.SequenceMatcher(None, na, nb).ratio(), difflib.SequenceMatcher(None, na, front).ratio()
    )


def _same_name(a: str, b: str) -> bool:
    return _norm(a) == _norm(b) or _norm(a) == _norm(b.split("//")[0])


def _front(name: str) -> str:
    return _norm(name.split("//")[0])


def _unique_completion(title: str, completions: list[str], name: str) -> bool:
    t = _norm(title)
    if not t or not _front(name).startswith(t):
        return False
    starts = {_front(s) for s in completions if _front(s).startswith(t)}
    return starts == {_front(name)}


def _same_card(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("oracle_id") and b.get("oracle_id"):
        return a["oracle_id"] == b["oracle_id"]
    return _same_name(str(a.get("name", "")), str(b.get("name", "")))


def _clean_session_name(name: str) -> str:
    name = re.sub(r"\s+", " ", str(name or "")).strip()
    if not name:
        name = time.strftime("Scan %Y-%m-%d %H:%M", time.gmtime())
    return name[:80]


_ITEM_CARD_KEYS = (
    "name",
    "scryfall_id",
    "oracle_id",
    "set",
    "set_name",
    "collector_number",
    "rarity",
    "type_line",
    "mana_cost",
    "mana_value",
    "color_identity",
    "layout",
    "lang",
    "released_at",
    "image_small",
    "image_normal",
    "image_art",
    "scryfall_uri",
    "legal_commander",
    "finishes",
)


def _rev(items: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()[:16]


def _binder_mark(mark: Any) -> dict[str, Any]:
    if not isinstance(mark, dict) or not isinstance(mark.get("of"), str):
        return {}
    n = mark.get("n")
    if not isinstance(n, int) or isinstance(n, bool) or not 0 < n <= 999_999:
        return {}
    return {"in_binder": {"of": mark["of"][:80], "n": n}}


def _clean_items(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise ScanError("invalid", "Items must be a list.")
    if len(raw) > MAX_CARDS:
        raise ScanError(
            "invalid",
            f"A scan holds at most {MAX_CARDS} rows, and this one has {len(raw):,}. Save them as two scans.",
        )
    out: list[dict[str, Any]] = []
    for i, it in enumerate(raw, 1):
        if not isinstance(it, dict):
            raise ScanError("invalid", f"Item {i} must be an object.")
        qty = it.get("quantity", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > 999:
            raise ScanError("invalid", f"Item {i}: quantity must be an integer from 1 to 999.")
        card = it.get("card")
        clean_card = None
        if card is not None:
            if not isinstance(card, dict) or not isinstance(card.get("name"), str):
                raise ScanError("invalid", f"Item {i}: card must be an object with a name.")
            clean_card = {}
            for k in _ITEM_CARD_KEYS:
                v = card.get(k)
                if isinstance(v, str):
                    if k.startswith("image_") or k == "scryfall_uri":
                        if not (
                            v.startswith("https://cards.scryfall.io/")
                            or v.startswith("https://scryfall.com/")
                        ):
                            continue
                    clean_card[k] = v[:200]
                elif isinstance(v, int | float) and not isinstance(v, bool):
                    clean_card[k] = v
                elif isinstance(v, list) and all(isinstance(x, str) for x in v):
                    clean_card[k] = [x[:40] for x in v[:10]]
        status = str(it.get("status") or ("exact" if clean_card else "not_found"))
        if status not in STATUSES:
            status = "exact" if clean_card else "not_found"
        clean = {
            "quantity": qty,
            "name": str(it.get("name") or (clean_card or {}).get("name") or "")[:200],
            "status": status,
            "note": str(it.get("note") or "")[:300],
            "card": clean_card,
        }
        if isinstance(it.get("foil"), bool):
            clean["foil"] = it["foil"]
        if it.get("finish") == "etched":
            clean["finish"] = "etched"
        if it.get("printing_not_found") is True:
            clean["printing_not_found"] = True
        if isinstance(it.get("set_named"), bool):
            clean["set_named"] = it["set_named"]
        clean.update(_binder_mark(it.get("in_binder")))
        out.append(clean)
    if len(json.dumps(out, separators=(",", ":"))) > MAX_SESSION_BYTES:
        raise ScanError("invalid", f"This scan session is too large (over {MAX_SESSION_BYTES // 1000} KB).")
    return out
