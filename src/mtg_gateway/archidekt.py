from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import copy
import datetime
import email.utils
import hashlib
import heapq
import html as html_lib
import http.cookiejar
import json
import logging
import math
import random
import re
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from . import dbwait
from .busy import outage
from .digits import is_digits
from .timing import add_time, archidekt_failures, archidekt_time, pacer_time

logger = logging.getLogger(__name__)
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', re.S)
SITE_PAGE_MAX = 3_000_000

TOKEN_FIELDS = ("access_token", "access", "token", "jwt")
VOTE_NONE, VOTE_UP, VOTE_DOWN = 0, 1, 2
COLLECTION_PAGE_SIZE = 100
CONDITION_IDS = {"NM": 1, "LP": 2, "MP": 3, "HP": 4, "DMG": 5}
LANGUAGE_IDS = {
    "EN": 1,
    "ZHT": 2,
    "DE": 3,
    "FR": 4,
    "IT": 5,
    "JA": 6,
    "KO": 7,
    "PT": 8,
    "RU": 9,
    "ZHS": 10,
    "ES": 11,
}
_CONDITION_CODES = {v: k for k, v in CONDITION_IDS.items()}
_LANGUAGE_CODES = {v: k for k, v in LANGUAGE_IDS.items()}


def condition_code(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return _CONDITION_CODES.get(value, "")
    return str(value or "").strip().upper()


def language_code(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return _LANGUAGE_CODES.get(value, "")
    return str(value or "").strip().upper()


def _condition_id(value: Any) -> int | None:
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    code = str(value).strip().upper()
    if code == "D":
        code = "DMG"
    if code not in CONDITION_IDS:
        raise ArchidektError("invalid", f"Archidekt has no card condition “{code}”.")
    return CONDITION_IDS[code]


def _language_id(value: Any) -> int | None:
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    code = str(value).strip().upper()
    if code not in LANGUAGE_IDS:
        raise ArchidektError("invalid", f"Archidekt has no card language “{code}”.")
    return LANGUAGE_IDS[code]


class QuillDoc(str): ...


def _quill_ops(value: Any) -> list[Any] | None:
    if not isinstance(value, str) or not value.lstrip().startswith("{"):
        return None
    try:
        doc = json.loads(value)
    except ValueError:
        return None
    ops = doc.get("ops") if isinstance(doc, dict) else None
    return ops if isinstance(ops, list) else None


def rich_text(value: Any) -> str:
    ops = _quill_ops(value)
    if ops is None:
        return str(value) if isinstance(value, str) else ""
    parts: list[str] = []
    for op in ops:
        insert = op.get("insert") if isinstance(op, dict) else None
        if isinstance(insert, str):
            parts.append(insert)
        elif isinstance(insert, dict) and isinstance(insert.get("card-link"), str):
            parts.append(insert["card-link"])
    text = "".join(parts)
    return text[:-1] if text.endswith("\n") else text


def plain_text(value: str) -> str:
    text = str(value)
    while _quill_ops(text) is not None:
        text = rich_text(text)
    return text


def _plain_insert(op: Any) -> bool:
    return (
        isinstance(op, dict)
        and isinstance(op.get("insert"), str)
        and set(op) <= {"insert", "attributes"}
        and not op.get("attributes")
    )


def drops_formatting(value: Any) -> bool:
    text = str(value) if isinstance(value, str) else ""
    while (ops := _quill_ops(text)) is not None:
        if not all(_plain_insert(op) for op in ops):
            return True
        text = rich_text(text)
    return False


def words_only_note(noun: str) -> str:
    return (
        f"Only the words of this {noun} are saved: the gateway writes new text as plain text, so the "
        "links, formatting and embeds in what you sent were removed (formatting already on Archidekt "
        "stays where its words did not change). Don't tell the user a link or formatting was added."
    )


def written_text(value: str) -> str:
    return rich_text(value) if isinstance(value, QuillDoc) else str(value)


def rich_doc(value: str) -> str:
    if isinstance(value, QuillDoc) and _quill_ops(value) is not None:
        return str(value)
    value = str(value)
    if not value:
        return value
    text = value if value.endswith("\n") else value + "\n"
    return json.dumps({"ops": [{"insert": text}]}, ensure_ascii=False, separators=(",", ":"))


def same_rich_text(a: Any, b: Any) -> bool:
    return rich_text(a).strip() == rich_text(b).strip()


FORMAT_IDS = {
    "standard": 1,
    "modern": 2,
    "commander": 3,
    "edh": 3,
    "legacy": 4,
    "vintage": 5,
    "pauper": 6,
    "custom": 7,
    "frontier": 8,
    "future": 9,
    "penny": 10,
    "1v1": 11,
    "duel": 12,
    "brawl": 13,
    "oathbreaker": 14,
    "pioneer": 15,
    "historic": 16,
    "paupercommander": 17,
    "alchemy": 18,
    "historicbrawl": 20,
    "gladiator": 21,
    "premodern": 22,
    "predh": 23,
    "timeless": 24,
    "canlander": 25,
    "competitivebrawl": 26,
    "tlr": 27,
}
FORMAT_LABELS = {
    "commander": "Commander",
    "edh": "Commander",
    "1v1": "1v1 Commander",
    "duel": "Duel Commander",
    "brawl": "Standard Brawl",
    "historicbrawl": "Brawl",
    "competitivebrawl": "Competitive Brawl",
    "paupercommander": "Pauper EDH",
    "penny": "Penny Dreadful",
    "future": "Future Standard",
    "oldschool": "Old School",
    "canlander": "Canadian Highlander",
    "predh": "PreDH",
    "tlr": "Tiny Leaders Reborn",
}


def format_label(slug: str | None) -> str:
    if not slug:
        return "No format set"
    return FORMAT_LABELS.get(slug) or slug.capitalize()


def label_field(slug: Any) -> dict[str, str]:
    return {"format_label": format_label(slug)} if isinstance(slug, str) and slug else {}


PRINTED_FIRST = ("tribal", "kindred", "enchantment", "artifact", "land")


def printed_types(types: list[str]) -> list[str]:
    def place(word: str) -> int:
        low = word.casefold()
        return PRINTED_FIRST.index(low) if low in PRINTED_FIRST else len(PRINTED_FIRST)

    return sorted(types, key=place)


FORMAT_NAMES: dict[int, str] = {}
for _name, _fid in FORMAT_IDS.items():
    FORMAT_NAMES.setdefault(_fid, _name)
FORMAT_NAMES[19] = "pioneer"
FORMAT_ID_LABELS = {19: "Pioneer (Prev. Explorer)"}


def format_id_label(format_id: int) -> str:
    return FORMAT_ID_LABELS.get(format_id) or format_label(FORMAT_NAMES[format_id])


GAME_IDS = {"paper": 1, "mtgo": 2, "arena": 3}
GAME_LABELS = {"paper": "Paper", "mtgo": "MTGO", "arena": "Arena"}
REFRESH_FIELDS = ("refresh_token", "refresh")
SEARCH_ORDERS = {
    "-updatedAt": "Updated at",
    "-createdAt": "Created at",
    "-viewCount": "Views",
    "-size": "Size",
    "edhBracket": "EDH bracket",
}
BRACKET_DOWN = "-edhBracket"
BRACKET_UP = "edhBracket"
BRACKETS_DOWN = (5, 4, 3, 2, 1)
BRACKET_PARTS_SECONDS = 300
BRACKET_PARTS_MAX = 16
_ART_UUID = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


def art_url(scryfall_uid: str, image_hash: str = "") -> str:
    uid = str(scryfall_uid or "").lower()
    if not re.fullmatch(r"[0-9a-f-]{36}", uid):
        raise ArchidektError("invalid", "Not a Scryfall card ID.")
    version = str(image_hash or "")
    if not re.fullmatch(r"[0-9A-Za-z]{1,32}", version):
        version = "11"
    return f"https://card-images.archidekt.com/art/front/{uid[0]}/{uid[1]}/{uid}.webp?{version}"


def featured_scryfall_id(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    m = _ART_UUID.search(url)
    return m.group(1) if m else None


def list_row(d: dict[str, Any]) -> dict[str, Any]:
    fmt = d.get("deckFormat")
    colors = d.get("colors") if isinstance(d.get("colors"), dict) else {}
    raw_tags = d.get("tags") if isinstance(d.get("tags"), list) else []
    bracket = d.get("edhBracket")
    size = d.get("size")
    folder = d.get("parentFolderName")
    folder_id = d.get("parentFolderId")
    views = d.get("viewCount")
    return {
        "id": str(d["id"]),
        "name": str(d.get("name", "")),
        "format": fmt,
        "format_name": FORMAT_NAMES.get(fmt) if isinstance(fmt, int) else None,
        **label_field(FORMAT_NAMES.get(fmt) if isinstance(fmt, int) else None),
        "updated_at": str(d.get("updatedAt", "")),
        "created_at": str(d.get("createdAt", "")),
        "private": bool(d.get("private", False)),
        "unlisted": bool(d.get("unlisted", False)),
        "folder": str(folder) if isinstance(folder, str) and folder else None,
        "folder_id": folder_id if isinstance(folder_id, int) and not isinstance(folder_id, bool) else None,
        "colors": {k: v for k, v in colors.items() if k in "WUBRG" and isinstance(v, int)},
        "size": size if isinstance(size, int) and not isinstance(size, bool) else None,
        "bracket": bracket if isinstance(bracket, int) and not isinstance(bracket, bool) else None,
        "tags": [
            str(t.get("name") or t.get("tag"))
            for t in raw_tags
            if isinstance(t, dict) and (t.get("name") or t.get("tag"))
        ],
        "views": views if isinstance(views, int) and not isinstance(views, bool) else None,
        "featured_scryfall_id": featured_scryfall_id(d.get("customFeatured"))
        or featured_scryfall_id(d.get("featured")),
    }


@dataclass
class SearchPage:
    decks: list[dict[str, Any]]
    count: int | None
    more: bool


class ArchidektError(Exception):
    busy_cause: str | None = None

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        retryable: bool = False,
        sent: bool = True,
        retry_after: float | None = None,
        status: int | None = None,
    ):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.retryable = retryable
        self.sent = sent
        self.retry_after = retry_after


BACKUP_FOLDER_NAME = "MTG Gateway Backups"
DECK_ID_RE = re.compile(r"[0-9]{1,12}")
_DIGITS_RE = re.compile(r"(\d+)")


def category_sort_key(name: str) -> tuple[Any, ...]:
    parts = _DIGITS_RE.split(name.casefold())
    return tuple((0, int(p)) if is_digits(p) else (1, p) for p in parts if p), name


def backup_name(deck_name: str, when: float) -> str:
    return f"{deck_name} (backup {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(when))})"


BACKUP_NAME_RE = re.compile(r" \(backup \d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC\)$")


def is_backup_name(name: str) -> bool:
    return bool(BACKUP_NAME_RE.search(name or ""))


@dataclass
class DeckCard:
    relation_id: int | None
    card_id: int | None
    name: str
    quantity: int
    categories: list[str]
    modifier: str
    set_code: str
    collector_number: str
    oracle_name: str = ""
    cmc: float | None = None
    mana_cost: str = ""
    colors: list[str] = field(default_factory=list)
    color_identity: list[str] = field(default_factory=list)
    types: list[str] = field(default_factory=list)
    subtypes: list[str] = field(default_factory=list)
    supertypes: list[str] = field(default_factory=list)
    rarity: str = ""
    price: float | None = None
    legalities: dict[str, str] = field(default_factory=dict)
    edhrec_rank: int | None = None
    salt: float | None = None
    game_changer: bool = False
    tutor: bool = False
    extra_turns: bool = False
    mass_land_denial: bool = False
    mana_production: dict[str, int] | None = None
    two_card_combo_ids: list[str] = field(default_factory=list)
    notes: str = ""
    label: str = ""
    custom_cmc: float | None = None
    companion: bool = False
    flipped_default: bool = False
    layout: str = ""
    image_hash: str = ""
    scryfall_uid: str = ""
    default_category: str = ""
    oracle_text: str = ""
    power: str = ""
    toughness: str = ""
    loyalty: str = ""
    faces: list[dict[str, str]] = field(default_factory=list)
    artist: str = ""
    flavor: str = ""
    keywords: list[str] = field(default_factory=list)
    is_pdh_commander: bool | None = None
    canlander_points: int | None = None
    atomic_combos: list[str] = field(default_factory=list)
    oracle_id: str = ""
    custom: bool = False

    @property
    def type_line(self) -> str:
        head = " ".join([*self.supertypes, *self.types]).strip()
        return head + (" — " + " ".join(self.subtypes) if self.subtypes else "")

    owned: int = 0


@dataclass
class CustomDeckCard:
    relation_id: int | None
    custom_card_id: int | None
    name: str
    quantity: int
    categories: list[str]
    label: str = ""
    modifier: str = ""
    type_line: str = ""
    image_url: str = ""
    back_image_url: str = ""
    custom_cmc: float | None = None
    companion: bool = False
    flipped_default: bool = False
    mana_cost: str = ""
    rules_text: str = ""
    pt: str = ""
    loyalty: str = ""
    artist: str = ""
    set_code: str = ""
    collector_number: str = ""


def _custom_pt(card: dict[str, Any]) -> str:
    p, t = card.get("frontPower"), card.get("frontToughness")
    if p in (None, "") and t in (None, ""):
        return ""
    return f"{p if p not in (None, '') else '?'}/{t if t not in (None, '') else '?'}"


def _custom_type_line(card: dict[str, Any]) -> str:
    head = " ".join(
        str(card.get(k) or "").strip() for k in ("frontSuperTypes", "frontTypes") if card.get(k)
    ).strip()
    sub = str(card.get("frontSubTypes") or "").strip()
    return head + (" — " + sub if sub else "")


def custom_card_name(card: dict[str, Any]) -> str:
    names = [card.get("frontName") or card.get("name"), card.get("backName") if card.get("hasBack") else ""]
    return " // ".join(n.strip() for n in names if isinstance(n, str) and n.strip())


def parse_custom_rows(raw: Any) -> list[CustomDeckCard]:
    out: list[CustomDeckCard] = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or entry.get("deletedAt"):
            continue
        card = entry.get("card") if isinstance(entry.get("card"), dict) else None
        qty = entry.get("quantity", 1)
        if card is None or not isinstance(qty, int) or isinstance(qty, bool) or qty < 1:
            continue
        cid = card.get("id")
        rid = entry.get("id")
        out.append(
            CustomDeckCard(
                relation_id=rid if isinstance(rid, int) and not isinstance(rid, bool) else None,
                custom_card_id=cid if isinstance(cid, int) and not isinstance(cid, bool) else None,
                name=custom_card_name(card) or "?",
                quantity=qty,
                categories=[str(c) for c in (entry.get("categories") or []) if isinstance(c, str)],
                label=str(entry.get("label") or ""),
                modifier=str(entry.get("modifier") or ""),
                type_line=_custom_type_line(card),
                image_url=str(card.get("frontImageUrl") or ""),
                back_image_url=str(card.get("backImageUrl") or "") if card.get("hasBack") else "",
                custom_cmc=_number(entry.get("customCmc")),
                companion=entry.get("companion") is True,
                flipped_default=entry.get("flippedDefault") is True,
                mana_cost=str(card.get("frontManaCost") or "").strip(),
                rules_text=str(card.get("frontText") or "").strip(),
                pt=_custom_pt(card),
                loyalty=str(card.get("frontLoyalty") or "").strip(),
                artist=str(card.get("frontArtistName") or "").strip(),
                set_code=str(card.get("setCode") or "").strip(),
                collector_number=str(card.get("collectorNumber") or "").strip(),
            )
        )
    return out


ROW_FIELDS = ("categories", "modifier", "label", "custom_cmc", "companion", "flipped_default")
FINGERPRINT_MARK = "2:"


@dataclass
class Deck:
    id: str
    name: str
    owner: str
    updated_at: str
    cards: list[DeckCard]
    categories: list[dict[str, Any]]
    raw: dict[str, Any] = field(repr=False)
    description: str = ""
    format_id: int | None = None
    format: str | None = None
    edh_bracket: int | None = None
    private: bool = False
    unlisted: bool = False
    theorycrafted: bool = False
    game: int | None = None
    tags: list[str] = field(default_factory=list)
    tag_relations: list[dict[str, Any]] = field(default_factory=list)
    featured: str = ""
    parent_folder: int | None = None
    created_at: str = ""
    owner_id: str | None = None
    points: int = 0
    user_vote: int = 0
    bookmarked: bool = False
    comment_root: int | None = None
    link_notice: str = field(default="", repr=False, compare=False)
    custom_cards: list[CustomDeckCard] = field(default_factory=list)
    read_began: float = field(default=0.0, repr=False, compare=False)

    def _rows(self) -> list[list[Any]]:
        rows = [
            [getattr(c, name) for name in ("relation_id", "card_id", "name", "quantity", *ROW_FIELDS)]
            for c in self.cards
        ]
        return sorted(rows, key=json.dumps)

    def _marked(self, rows: list[Any], **more: Any) -> str:
        blob = json.dumps({"id": self.id, **more, "rows": rows}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()

    def fingerprint(self) -> str:
        return FINGERPRINT_MARK + self._marked(self._rows(), updated_at=self.updated_at)

    def fingerprint_is(self, kept: Any) -> bool:
        if not isinstance(kept, str) or kept.startswith(FINGERPRINT_MARK):
            return kept == self.fingerprint()
        rows = sorted(
            (c.relation_id or 0, c.card_id or 0, c.name, c.quantity, tuple(sorted(c.categories)), c.modifier)
            for c in self.cards
        )
        return kept == self._marked(rows, updated_at=self.updated_at)

    def rows_fingerprint(self) -> str:
        return self._marked(self._rows())

    def excluded_categories(self) -> set[str]:
        return {
            str(c.get("name"))
            for c in self.categories
            if isinstance(c.get("name"), str) and c.get("includedInDeck") is False
        }

    def counts_in_price(self, card: DeckCard) -> bool:
        if not card.categories:
            return True
        return not any(
            c.get("name") == card.categories[0] and c.get("includedInPrice") is False for c in self.categories
        )

    def premier_categories(self) -> set[str]:
        names = {
            str(c.get("name"))
            for c in self.categories
            if isinstance(c.get("name"), str) and c.get("isPremier")
        }
        names.add("Commander")
        return names

    def premier_keys(self) -> set[str]:
        return {n.casefold() for n in self.premier_categories()}

    def is_commander(self, card: DeckCard) -> bool:
        premier = self.premier_categories()
        return any(cat in premier for cat in card.categories)

    def in_deck(self, card: DeckCard) -> bool:
        return self.categories_count(card.categories)

    def categories_count(self, categories: list[str] | None) -> bool:
        if not categories:
            return True
        return categories[0] != "Sideboard" and categories[0] not in self.excluded_categories()

    @property
    def main_cards(self) -> list[DeckCard]:
        return [c for c in self.cards if self.in_deck(c)]

    @property
    def side_cards(self) -> list[DeckCard]:
        return [c for c in self.cards if not self.in_deck(c)]

    def counts_by_name(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.main_cards:
            out[c.name] = out.get(c.name, 0) + c.quantity
        return out

    def side_counts_by_name(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.side_cards:
            out[c.name] = out.get(c.name, 0) + c.quantity
        return out

    def cards_in(self, zone: str) -> list[DeckCard]:
        return self.side_cards if zone == "side" else self.main_cards

    def side_category(self) -> str:
        excluded = self.excluded_categories()
        if "Maybeboard" in excluded or not excluded:
            counted = not excluded and any(c.get("name") == "Maybeboard" for c in self.categories)
            return "Sideboard" if counted else "Maybeboard"
        return sorted(excluded)[0]


class _NoCookies(http.cookiejar.CookieJar):
    def __init__(self) -> None:
        super().__init__(policy=http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))


def jwt_exp(token: str) -> int | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        exp = claims.get("exp") if isinstance(claims, dict) else None
        if isinstance(exp, bool) or not isinstance(exp, (int, float)):
            return None
        exp = int(exp)
    except (ValueError, TypeError, UnicodeDecodeError, OverflowError):
        return None
    return exp if 946_684_800 <= exp <= 7_258_118_400 else None


def front_face(name: str) -> str:
    return name.split(" // ", 1)[0].strip()


def shown_name(name: str) -> str:
    front, _, back = name.partition(" // ")
    return front if front.strip().casefold() == back.strip().casefold() else name


_SCRYFALL_ID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_SET_CODE_RE = re.compile(r"[A-Za-z0-9]{2,6}")


def _printing(card: dict[str, Any], *, exact: bool) -> dict[str, Any]:
    cid = card.get("id")
    if isinstance(cid, bool) or not isinstance(cid, int):
        raise ArchidektError("contract", "Card search result has no integer ID.")
    edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
    oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
    options = card.get("options")
    return {
        "id": cid,
        "name": str(oracle.get("name", "")),
        "set_code": str(edition.get("editioncode", "") or ""),
        "collector_number": str(card.get("collectorNumber", "") or ""),
        "options": [str(o) for o in options] if isinstance(options, list) else [],
        "exact_printing": exact,
        "oracle_id": oracle.get("id") if isinstance(oracle.get("id"), int) else None,
    }


def finish_modifier(options: list[str], *, foil: bool = False, etched: bool = False) -> str:
    want = "Etched" if etched else "Foil" if foil else "Normal"
    if not options or want in options:
        return want
    return "Normal" if "Normal" in options else options[0]


def _card_matches(card: dict[str, Any], name: str) -> bool:
    oracle = (
        str(card.get("oracleCard", {}).get("name", "")) if isinstance(card.get("oracleCard"), dict) else ""
    )
    want = name.casefold().strip()
    return oracle.casefold() == want or front_face(oracle).casefold() == front_face(name).casefold()


def _released(card: dict[str, Any], today: str) -> bool:
    edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
    date = str(card.get("releasedAt") or edition.get("editiondate") or "")[:10]
    return not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or date <= today


def _prefer_printing(
    hits: list[dict[str, Any]], set_code: str | None, collector_number: str | None
) -> dict[str, Any]:
    today = datetime.datetime.now(datetime.UTC).date().isoformat()

    def score(c: dict[str, Any]) -> tuple[int, bool]:
        edition = c.get("edition") if isinstance(c.get("edition"), dict) else {}
        code = str(edition.get("editioncode", "")).casefold()
        number = str(c.get("collectorNumber", "")).casefold()
        s = 0
        if set_code and code == set_code.casefold():
            s += 2
        if collector_number and number == collector_number.casefold():
            s += 1
        return s, _released(c, today)

    return max(hits, key=score)


def _owner_readable(owner: Any) -> bool:
    if isinstance(owner, dict):
        return owner.get("id") is not None or bool(owner.get("username"))
    return isinstance(owner, str) and bool(owner)


class DeckList(list):
    folder_names_unread = False

    def __init__(
        self, rows: Any = (), *, complete: bool = False, unreadable: int = 0, last_read: float | None = None
    ) -> None:
        super().__init__(rows)
        self.complete = complete
        self.unreadable = unreadable
        self.last_read = last_read


def _owned_by(owner: Any, username: str, user_id: str | None) -> bool:
    if isinstance(owner, dict):
        owner_id = owner.get("id")
        if user_id and owner_id is not None and str(owner_id) != "":
            return str(owner_id) == str(user_id)
        owner = owner.get("username")
    if isinstance(owner, str):
        return bool(owner) and bool(username) and owner.casefold() == username.casefold()
    return False


DEFAULT_RETRY_AFTER = 30.0


def retry_after_seconds(value: str | None, *, now: float | None = None) -> float:
    text = (value or "").strip()
    if not text:
        return DEFAULT_RETRY_AFTER
    if text.isascii() and text.isdigit():
        return float(text)
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return DEFAULT_RETRY_AFTER
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.UTC)
    return max(0.0, when.timestamp() - (time.time() if now is None else now))


page_turn: contextvars.ContextVar[bool] = contextvars.ContextVar("archidekt_page_turn", default=False)
hand_save: contextvars.ContextVar[bool] = contextvars.ContextVar("archidekt_hand_save", default=False)


def searches_paused(retry_after: float, *, sent: bool = True) -> ArchidektError:
    exc = ArchidektError("rate_limited", outage("searches", again=True), sent=sent, retry_after=retry_after)
    exc.busy_cause = "searches"
    return exc


class TurnLock:
    def __init__(self) -> None:
        self._held = False
        self._waiters: list[tuple[int, int, asyncio.Future[None]]] = []
        self._seq = 0

    def locked(self) -> bool:
        return self._held

    async def acquire(self, *, first: bool = False) -> None:
        if not self._held and all(w[2].done() for w in self._waiters):
            self._held = True
            return
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._seq += 1
        entry = (0 if first else 1, self._seq, fut)
        heapq.heappush(self._waiters, entry)
        try:
            await fut
        except BaseException:
            if fut.done() and not fut.cancelled():
                self.release()
            elif entry in self._waiters:
                self._waiters.remove(entry)
                heapq.heapify(self._waiters)
            raise

    def release(self) -> None:
        while self._waiters:
            _line, _seq, fut = heapq.heappop(self._waiters)
            if not fut.done():
                fut.set_result(None)
                return
        self._held = False


MAX_IN_FLIGHT = 2
PAGE_BURST = 5
PAGE_SHARE = 6
UID_PAGE = 60


class Pacer:
    MAX_RETRY_AFTER = 120.0
    WINDOW = 60.0

    def __init__(
        self,
        min_interval: float,
        max_per_minute: int = 0,
        max_in_flight: int = MAX_IN_FLIGHT,
        burst: int = PAGE_BURST,
    ):
        self.min_interval = min_interval
        self.max_per_minute = max(0, int(max_per_minute))
        self.max_in_flight = max(1, int(max_in_flight))
        self.burst = max(1, int(burst))
        self._tokens = float(self.burst)
        self._filled_at = time.monotonic()
        self.page_reserve = self.max_per_minute // PAGE_SHARE
        self._sent: deque[float] = deque()
        self._lock = TurnLock()
        self._next_allowed = 0.0
        self._failures = 0
        self._open_until = 0.0
        self._retry_until = 0.0
        self._search_until = 0.0
        self._in_flight = 0
        self._background_in_flight = 0
        self._waiting = 0
        self._freed: asyncio.Future[None] | None = None

    def turn(self, *, first: bool, page: bool, search: bool = False) -> _PacerTurn:
        return _PacerTurn(self, first=first, page=page, search=search)

    async def __aenter__(self) -> None:
        on_page = page_turn.get()
        await self.enter(first=on_page, page=on_page)

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: Any
    ) -> None:
        self.leave(page=page_turn.get())

    def _refusal(self, now: float, search: bool = False) -> ArchidektError | None:
        if now < self._open_until:
            return ArchidektError(
                "unavailable",
                outage("paused", again=True),
                sent=False,
            )
        if now < self._retry_until:
            return ArchidektError(
                "rate_limited",
                outage("slow_down", again=True),
                sent=False,
                retry_after=self._retry_until - now,
            )
        if search and now < self._search_until:
            return searches_paused(self._search_until - now, sent=False)
        return None

    def _cap_wait(self, now: float, page: bool) -> float:
        if not self.max_per_minute:
            return 0.0
        while self._sent and now - self._sent[0] >= self.WINDOW:
            self._sent.popleft()
        limit = self.max_per_minute - (0 if page else self.page_reserve)
        if len(self._sent) < limit:
            return 0.0
        return max(0.001, self._sent[len(self._sent) - limit] + self.WINDOW - now)

    def _slot_free(self, page: bool) -> bool:
        if page:
            return self._in_flight < max(self.max_in_flight, self.burst)
        if self._in_flight >= self.max_in_flight:
            return False
        return self.max_in_flight == 1 or self._background_in_flight < self.max_in_flight - 1

    def _bucket_wait(self, now: float) -> float:
        if self.min_interval <= 0:
            return 0.0
        self._tokens = min(float(self.burst), self._tokens + (now - self._filled_at) / self.min_interval)
        self._filled_at = now
        return 0.0 if self._tokens >= 1.0 else (1.0 - self._tokens) * self.min_interval

    async def _until_freed(self, timeout: float | None) -> None:
        if self._freed is None or self._freed.done():
            self._freed = asyncio.get_running_loop().create_future()
        await asyncio.wait({self._freed}, timeout=timeout)

    async def enter(self, *, first: bool, page: bool, search: bool = False) -> None:
        started = time.perf_counter()
        try:
            await self._enter(first=first, page=page, search=search)
        finally:
            add_time(pacer_time, time.perf_counter() - started)

    async def _enter(self, *, first: bool, page: bool, search: bool) -> None:
        while True:
            await self._lock.acquire(first=first)
            held = True
            try:
                refused = self._refusal(time.monotonic(), search)
                if refused is not None:
                    raise refused
                wait = self._cap_wait(time.monotonic(), page)
                if page:
                    while not self._slot_free(page):
                        await self._until_freed(None)
                    if wait:
                        await asyncio.sleep(wait)
                elif wait or not self._slot_free(page):
                    self._lock.release()
                    held = False
                    self._waiting += 1
                    try:
                        await self._until_freed(wait or None)
                    finally:
                        self._waiting -= 1
                    continue
                now = time.monotonic()
                gap = 0.0 if page else self._next_allowed - now
                wait = max(gap, self._bucket_wait(now))
                if wait > 0:
                    await asyncio.sleep(wait)
                now = time.monotonic()
                self._bucket_wait(now)
                self._tokens = max(0.0, self._tokens - 1.0)
                if self.max_per_minute:
                    self._sent.append(now)
                self._next_allowed = now + self.min_interval
                self._in_flight += 1
                if not page:
                    self._background_in_flight += 1
            except BaseException:
                if held:
                    self._lock.release()
                raise
            self._lock.release()
            return

    def leave(self, *, page: bool) -> None:
        self._in_flight = max(0, self._in_flight - 1)
        if not page:
            self._background_in_flight = max(0, self._background_in_flight - 1)
        if self._freed is not None and not self._freed.done():
            self._freed.set_result(None)

    def record_search_limit(self, retry_after: float) -> float:
        wait = min(retry_after, self.MAX_RETRY_AFTER)
        self._search_until = max(self._search_until, time.monotonic() + wait)
        return max(0.0, self._search_until - time.monotonic())

    def retry_wait(self) -> float:
        return max(0.0, self._retry_until - time.monotonic())

    def busy(self) -> bool:
        return self._lock.locked() or self._in_flight > 0 or self._waiting > 0

    def paused(self) -> bool:
        now = time.monotonic()
        return now < self._open_until or now < self._retry_until

    def pause_left(self) -> float:
        return max(0.0, max(self._open_until, self._retry_until) - time.monotonic())

    def record(self, ok: bool, retry_after: float | None = None, *, breaker: bool = True) -> None:
        if ok:
            self._failures = 0
            return
        if breaker:
            self._failures += 1
        if retry_after:
            wait = min(retry_after, self.MAX_RETRY_AFTER)
            self._retry_until = max(self._retry_until, time.monotonic() + wait)
        if self._failures >= 5:
            self._open_until = time.monotonic() + 60
            self._failures = 0


class _PacerTurn:
    def __init__(self, pacer: Pacer, *, first: bool, page: bool, search: bool):
        self.pacer, self.first, self.page, self.search = pacer, first, page, search

    async def __aenter__(self) -> None:
        await self.pacer.enter(first=self.first, page=self.page, search=self.search)

    async def __aexit__(self, *exc: Any) -> None:
        self.pacer.leave(page=self.page)


CARD_PATH = "/cards/v2/"
SEARCH_PATH = "/decks/v3/"
CACHE_MAX_ENTRIES = 500
BACKOFF_CAP = 10.0
no_retry: contextvars.ContextVar[bool] = contextvars.ContextVar("archidekt_no_retry", default=False)
RATE_LIMIT_WAITS = 6
RATE_LIMIT_WAIT_TOTAL = 300.0
PATIENCE_SPENT = (
    "Archidekt asked the gateway to slow down for longer than an apply may wait, so the apply stopped."
)


class Patience:
    def __init__(self) -> None:
        self.waits = 0
        self.waited = 0.0

    def left(self) -> float:
        return max(0.0, RATE_LIMIT_WAIT_TOTAL - self.waited)


patient: contextvars.ContextVar[Patience | None] = contextvars.ContextVar("archidekt_patient", default=None)
wait_note: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "archidekt_wait_note", default=None
)
apply_writes: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "archidekt_apply_writes", default=None
)
_backup_write: contextvars.ContextVar[bool] = contextvars.ContextVar("archidekt_backup_write", default=False)
before_apply_write: contextvars.ContextVar[Callable[[], None] | None] = contextvars.ContextVar(
    "archidekt_before_apply_write", default=None
)
NOT_ACTED_ON = frozenset({"rate_limited", "forbidden", "not_found", "auth"})


@contextlib.contextmanager
def backup_writes() -> Iterator[None]:
    token = _backup_write.set(True)
    try:
        yield
    finally:
        _backup_write.reset(token)


def answer_lost(exc: Any) -> bool:
    if not getattr(exc, "sent", True) or exc.kind in NOT_ACTED_ON:
        return False
    if exc.kind == "contract":
        status = getattr(exc, "status", None)
        if status is None:
            status = getattr(exc, "http_status", None)
        return status is None or not 400 <= int(status) < 500
    return exc.kind in ("unavailable", "unreachable", "temporarily_unavailable", "upstream")


def _note_write(exc: ArchidektError | None) -> None:
    progress = apply_writes.get()
    if progress is None or _backup_write.get():
        return
    if exc is not None and (not exc.sent or exc.kind in NOT_ACTED_ON):
        return
    progress["deck_written"] = True
    if exc is None:
        progress["writes_landed"] = int(progress.get("writes_landed") or 0) + 1
    elif answer_lost(exc):
        progress["answer_lost"] = True


NO_SIGN_IN_TEXT = "Archidekt asked for a sign-in, and this request was made without one"
MAX_LIST_PAGES = 4


def _wait_named(resp: httpx.Response) -> float | None:
    try:
        body = resp.json()
    except ValueError:
        return None
    named = body.get("retry_after") if isinstance(body, dict) else None
    return float(min(named, 10**9)) if _is_number(named) and 0 < named < math.inf else None


def _wait_asked(resp: httpx.Response) -> float:
    header = resp.headers.get("Retry-After")
    named = None if header else _wait_named(resp)
    return retry_after_seconds(header) if named is None else named


def _refusal_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return ""
    if isinstance(body, dict):
        keys = ("detail", "error", "message", "non_field_errors", "tagname", "tagcolor")
        body = next((body[k] for k in keys if k in body), "")
    if isinstance(body, list):
        body = body[0] if body and isinstance(body[0], str) else ""
    if not isinstance(body, str):
        return ""
    return " ".join(body.split())[:200]


from .archidekt_account import AccountRequests  # noqa: E402


class _ReaderGone(Exception): ...


class ArchidektClient(AccountRequests):
    def __init__(
        self,
        base_url: str,
        user_agent: str,
        pacer: Pacer,
        *,
        http: httpx.AsyncClient | None = None,
        retries: int = 0,
        backoff_base: float = 1.0,
        cache_seconds: float = 0.0,
        card_cache_seconds: float = 0.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self.pacer = pacer
        self.retries = max(0, int(retries))
        self.backoff_base = max(0.0, float(backoff_base))
        self.cache_seconds = max(0.0, float(cache_seconds))
        self.card_cache_seconds = max(0.0, float(card_cache_seconds))
        self._cache: dict[str, tuple[float, Any]] = {}
        self._flights: dict[str, tuple[int, asyncio.Future[Any]]] = {}
        self._bracket_parts: dict[str, tuple[float, dict[tuple[int | None, int], SearchPage]]] = {}
        self._writes_begun = 0
        self._writes_out = 0
        self.stats = {
            "requests": 0,
            "cache_hits": 0,
            "retries": 0,
            "rate_limited": 0,
            "rate_limit_waits": 0,
            "failures": 0,
            "shared": 0,
        }
        self.write_listeners: list[Callable[[str], None]] = []
        self.failed_write_listeners: list[Callable[[str], None]] = []
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(20.0), cookies=_NoCookies())

    async def aclose(self) -> None:
        await self._http.aclose()

    def _cache_key(
        self, method: str, path: str, token: str | None, params: dict[str, Any] | None
    ) -> str | None:
        if method != "GET":
            return None
        if path.startswith(CARD_PATH):
            ttl = self.card_cache_seconds
        elif token is None and path.startswith("/decks/"):
            ttl = self.cache_seconds
        else:
            return None
        if ttl <= 0:
            return None
        key = path + "?" + json.dumps(sorted((params or {}).items()), default=str)
        if token is not None:
            key += "#" + hashlib.sha256(token.encode()).hexdigest()[:32]
        return key

    def _cache_get(self, key: str, path: str) -> tuple[bool, Any]:
        hit = self._cache.get(key)
        if hit is None:
            return False, None
        ttl = self.card_cache_seconds if path.startswith(CARD_PATH) else self.cache_seconds
        if time.monotonic() - hit[0] >= ttl:
            self._cache.pop(key, None)
            return False, None
        return True, hit[1]

    def _cache_put(self, key: str, value: Any) -> None:
        if len(self._cache) >= CACHE_MAX_ENTRIES:
            for old in sorted(self._cache, key=lambda k: self._cache[k][0])[: CACHE_MAX_ENTRIES // 5]:
                self._cache.pop(old, None)
        self._cache[key] = (time.monotonic(), value)

    def forget_deck_reads(self) -> None:
        self._cache = {k: v for k, v in self._cache.items() if k.startswith(CARD_PATH)}

    def limits(self) -> dict[str, Any]:
        return {
            "min_interval_seconds": self.pacer.min_interval,
            "max_per_minute": self.pacer.max_per_minute,
            "retries": self.retries,
            "backoff_base_seconds": self.backoff_base,
            "cache_seconds": self.cache_seconds,
            "card_cache_seconds": self.card_cache_seconds,
            **self.stats,
        }

    def _backoff(self, attempt: int) -> float:
        return random.uniform(0, min(BACKOFF_CAP, self.backoff_base * (2**attempt)))

    async def _request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        scheme: str = "JWT",
        json_body: Any | None = None,
        params: dict[str, Any] | None = None,
        fresh: bool = False,
        upload: tuple[bytes, str] | None = None,
    ) -> Any:
        key = self._cache_key(method, path, token, params)
        if key is not None and not fresh:
            found, value = self._cache_get(key, path)
            if found:
                self.stats["cache_hits"] += 1
                logger.debug("archidekt cache hit %s", path)
                return copy.deepcopy(value)
        if key is not None and not fresh:
            flight = self._flights.get(key)
            if flight is not None and flight[0] == self._writes_begun and not self._writes_out:
                started = time.perf_counter()
                try:
                    value = await asyncio.shield(flight[1])
                except _ReaderGone:
                    pass
                else:
                    self.stats["shared"] += 1
                    return copy.deepcopy(value)
                finally:
                    add_time(archidekt_time, time.perf_counter() - started)
        if method != "GET":
            await dbwait.before_side_effect()
        is_write = method != "GET" and not path.startswith("/rest-auth/")
        writes_seen = self._writes_begun
        if key is not None and key not in self._flights:
            return await self._first_reader(method, path, key, writes_seen, token, scheme, params)
        if is_write and apply_writes.get() is not None and not _backup_write.get():
            note = before_apply_write.get()
            if note is not None:
                note()
        if is_write:
            self._writes_begun += 1
            self._writes_out += 1
            self.forget_deck_reads()
            self._bracket_parts = {}
            for listener in self.write_listeners:
                listener(path)
        try:
            return await self._attempts(
                method,
                path,
                key,
                is_write,
                writes_seen,
                token=token,
                scheme=scheme,
                json_body=json_body,
                params=params,
                upload=upload,
            )
        except BaseException:
            for listener in self.failed_write_listeners if is_write else ():
                listener(path)
            raise
        finally:
            if is_write:
                self._writes_out -= 1
                self._writes_begun += 1

    async def _first_reader(
        self,
        method: str,
        path: str,
        key: str,
        writes_seen: int,
        token: str | None,
        scheme: str,
        params: dict[str, Any] | None,
    ) -> Any:
        answer: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._flights[key] = (writes_seen, answer)
        try:
            value = await self._attempts(
                method,
                path,
                key,
                False,
                writes_seen,
                token=token,
                scheme=scheme,
                json_body=None,
                params=params,
                upload=None,
            )
        except asyncio.CancelledError:
            answer.set_exception(_ReaderGone())
            raise
        except BaseException as exc:
            answer.set_exception(exc)
            raise
        else:
            answer.set_result(copy.deepcopy(value))
            return value
        finally:
            if answer.done():
                answer.exception()
            if self._flights.get(key, (0, None))[1] is answer:
                del self._flights[key]

    async def _attempts(
        self,
        method: str,
        path: str,
        key: str | None,
        is_write: bool,
        writes_seen: int,
        *,
        token: str | None,
        scheme: str,
        json_body: Any | None,
        params: dict[str, Any] | None,
        upload: tuple[bytes, str] | None,
    ) -> Any:
        attempts = 1 + (self.retries if method == "GET" and not no_retry.get() else 0)
        attempt = 0
        while True:
            try:
                value = await self._send(
                    method,
                    path,
                    token=token,
                    scheme=scheme,
                    json_body=json_body,
                    params=params,
                    upload=upload,
                )
            except ArchidektError as exc:
                if exc.kind == "rate_limited":
                    self.stats["rate_limited"] += 1
                    allowance = patient.get()
                    if allowance is not None:
                        asked = max(exc.retry_after or 0.0, self.pacer.retry_wait(), 1.0)
                        left = allowance.left()
                        if allowance.waits >= RATE_LIMIT_WAITS or asked > left:
                            self.stats["failures"] += 1
                            raise ArchidektError(
                                "rate_limited", PATIENCE_SPENT, sent=exc.sent, retry_after=exc.retry_after
                            ) from exc
                        wait = min(asked + random.uniform(0, 1.0), left)
                        allowance.waits += 1
                        allowance.waited += wait
                        self.stats["rate_limit_waits"] += 1
                        await self._wait_out(wait)
                        continue
                retryable = exc.kind == "unavailable" and exc.retryable
                if not retryable or attempt + 1 >= attempts:
                    self.stats["failures"] += 1
                    if is_write:
                        _note_write(exc)
                    raise
                self.stats["retries"] += 1
                await asyncio.sleep(self._backoff(attempt))
                attempt += 1
                continue
            except BaseException:
                if is_write:
                    _note_write(None)
                raise
            if is_write:
                _note_write(None)
            if key is not None:
                if writes_seen == self._writes_begun and not self._writes_out:
                    self._cache_put(key, copy.deepcopy(value))
            elif is_write:
                for listener in self.write_listeners:
                    listener(path)
            return value

    async def _wait_out(self, seconds: float) -> None:
        note = wait_note.get()
        if note is not None:
            note["waiting_for_archidekt"] = int(seconds) + 1
        try:
            await asyncio.sleep(seconds)
        finally:
            if note is not None:
                note.pop("waiting_for_archidekt", None)

    async def _send(
        self,
        method: str,
        path: str,
        *,
        token: str | None,
        scheme: str,
        json_body: Any | None,
        params: dict[str, Any] | None,
        upload: tuple[bytes, str] | None = None,
    ) -> Any:
        headers = {"Accept": "application/json", "User-Agent": self.user_agent}
        if token:
            headers["Authorization"] = f"{scheme} {token}"
        if upload is not None:
            headers["Content-Disposition"] = f'attachment; filename="{upload[1]}"'
        started = time.perf_counter()
        try:
            return await self._paced_send(method, path, headers, json_body, params, upload)
        except ArchidektError as exc:
            if exc.kind in ("unavailable", "rate_limited"):
                add_time(archidekt_failures, 1)
            raise
        finally:
            add_time(archidekt_time, time.perf_counter() - started)
            await dbwait.settle()

    async def _paced_send(
        self,
        method: str,
        path: str,
        headers: dict[str, str],
        json_body: Any | None,
        params: dict[str, Any] | None,
        upload: tuple[bytes, str] | None = None,
    ) -> Any:
        on_page = page_turn.get()
        reading = on_page and ((method == "GET" and patient.get() is None) or hand_save.get())
        search = method == "GET" and path == SEARCH_PATH
        async with self.pacer.turn(first=on_page, page=reading, search=search):
            self.stats["requests"] += 1
            try:
                if upload is not None:
                    resp = await self._http.request(
                        method, f"{self.base_url}{path}", headers=headers, content=upload[0], params=params
                    )
                else:
                    resp = await self._http.request(
                        method, f"{self.base_url}{path}", headers=headers, json=json_body, params=params
                    )
            except httpx.HTTPError as exc:
                self.pacer.record(False)
                words = outage("timeout" if isinstance(exc, httpx.TimeoutException) else "unreachable")
                raise ArchidektError("unavailable", words, retryable=True) from exc
            if resp.status_code == 429:
                asked = _wait_asked(resp)
                if search:
                    left = self.pacer.record_search_limit(asked)
                    raise searches_paused(max(asked, left))
                self.pacer.record(False, asked, breaker=patient.get() is None)
                raise ArchidektError(
                    "rate_limited",
                    outage("slow_down", again=True),
                    retry_after=max(asked, self.pacer.pause_left()),
                )
            if resp.status_code == 401:
                self.pacer.record(True)
                if "Authorization" not in headers:
                    raise ArchidektError("auth", NO_SIGN_IN_TEXT)
                raise ArchidektError("auth", "Archidekt rejected the stored session; relink your account.")
            if resp.status_code == 403:
                self.pacer.record(True)
                why = _refusal_detail(resp)
                raise ArchidektError(
                    "forbidden", "Archidekt refused this request" + (f": {why}" if why else ".")
                )
            if resp.status_code == 404:
                self.pacer.record(True)
                raise ArchidektError("not_found", "Archidekt could not find that deck.")
            if resp.status_code >= 500:
                self.pacer.record(False)
                raise ArchidektError("unavailable", outage("failing"), retryable=True)
            if resp.status_code >= 400:
                self.pacer.record(True)
                raise ArchidektError(
                    "contract", "Archidekt did not accept this request.", status=resp.status_code
                )
            self.pacer.record(True)
            if resp.status_code == 204 or not resp.content:
                return None
            try:
                return resp.json()
            except ValueError as exc:
                raise ArchidektError(
                    "contract", "Archidekt returned a non-JSON body.", status=resp.status_code
                ) from exc

    async def login(self, username_or_email: str, password: str) -> dict[str, Any]:
        key = "email" if "@" in username_or_email else "username"
        body = await self._request(
            "POST", "/rest-auth/login/", json_body={key: username_or_email, "password": password}
        )
        if not isinstance(body, dict):
            raise ArchidektError("contract", "Unexpected login response shape.")
        access = next((body[k] for k in TOKEN_FIELDS if isinstance(body.get(k), str) and body[k]), None)
        if access is None:
            raise ArchidektError("contract", "Archidekt login did not return a recognized token field.")
        refresh = next((body[k] for k in REFRESH_FIELDS if isinstance(body.get(k), str)), None)
        user = body.get("user") if isinstance(body.get("user"), dict) else {}
        return {
            "access": access,
            "refresh": refresh,
            "user_id": str(user.get("id")) if user.get("id") is not None else None,
            "username": str(user.get("username") or username_or_email),
        }

    async def refresh(self, refresh_token: str) -> str:
        try:
            body = await self._request(
                "POST", "/rest-auth/token/refresh/", json_body={"refresh": refresh_token}
            )
        except ArchidektError as exc:
            if exc.kind == "auth" or (exc.kind == "contract" and getattr(exc, "status", None) == 400):
                raise ArchidektError("auth", "Archidekt rejected the stored refresh token; relink.") from exc
            if exc.kind in ("forbidden", "contract"):
                raise ArchidektError("unavailable", outage("failing"), retryable=True) from exc
            raise
        if not isinstance(body, dict):
            raise ArchidektError("contract", "Unexpected token refresh response shape.")
        access = next((body[k] for k in TOKEN_FIELDS if isinstance(body.get(k), str) and body[k]), None)
        if access is None:
            raise ArchidektError("contract", "Archidekt token refresh did not return an access token.")
        return access

    async def list_decks(
        self,
        token: str,
        username: str,
        user_id: str | None = None,
        *,
        backup_folder: str | None = None,
    ) -> DeckList:
        flt: dict[str, Any] = {"ownerId": user_id} if user_id else {"ownerUsername": username}
        decks: list[dict[str, Any]] = []
        seen: set[str] = set()
        dropped = unreadable = 0
        counts: set[int] = set()
        cut_off = repeated = False
        for page in range(1, MAX_LIST_PAGES + 1):
            params = {**flt, "orderBy": "-updatedAt", "pageSize": 50}
            if page > 1:
                params["page"] = page
            body = await self._request("GET", SEARCH_PATH, token=token, params=params)
            results = body.get("results") if isinstance(body, dict) else None
            if not isinstance(results, list):
                raise ArchidektError("contract", "Unexpected deck list shape.")
            count = body.get("count")
            if isinstance(count, int) and not isinstance(count, bool):
                counts.add(count)
            for d in results:
                if not isinstance(d, dict) or "id" not in d:
                    raise ArchidektError("contract", "Unexpected deck entry shape.")
                if not _owned_by(d.get("owner"), username, user_id):
                    dropped += 1
                    unreadable += not _owner_readable(d.get("owner"))
                    continue
                deck_id = str(d["id"])
                if deck_id in seen:
                    repeated = True
                    continue
                seen.add(deck_id)
                row = list_row(d)
                if (backup_folder and row["folder"] == backup_folder) or is_backup_name(row["name"]):
                    row["backup"] = True
                row["owner"] = username
                decks.append(row)
            if not body.get("next") or len(results) < 50:
                break
        else:
            cut_off = True
        if dropped:
            logger.info(
                "deck list: dropped %d entries not owned by the linked account (%d with no readable owner)",
                dropped,
                unreadable,
            )
        decks.sort(key=lambda d: d["updated_at"], reverse=True)
        short = any(len(seen) < n for n in counts)
        complete = not dropped and not cut_off and not repeated and not short and len(counts) <= 1
        return DeckList(decks, complete=complete, unreadable=unreadable)

    async def search_decks(
        self,
        *,
        name: str = "",
        commander: str = "",
        owner: str = "",
        deck_format: int | None = None,
        colors: str = "",
        order_by: str = "-updatedAt",
        page: int = 1,
    ) -> dict[str, Any]:
        known = {k.lstrip("-") for k in SEARCH_ORDERS}
        params: dict[str, Any] = {"orderBy": order_by if order_by.lstrip("-") in known else "-updatedAt"}
        if name:
            params["name"] = name[:120]
        if commander:
            params["commanderName"] = commander[:120]
            if deck_format is None:
                deck_format = 3
        if owner:
            params["ownerUsername"] = owner[:120]
        if deck_format is not None:
            params["deckFormat"] = int(deck_format)
        if colors:
            params["colors"] = ",".join(c for c in "WUBRG" if c in colors.upper())
            params["colorIdentity"] = "true"
        read = self._brackets_down if params["orderBy"] == BRACKET_DOWN else self._search_page
        found = await read(params, page)
        rows = []
        for d in found.decks:
            if d.get("private"):
                continue
            row = list_row(d)
            owner_obj = d.get("owner") if isinstance(d.get("owner"), dict) else {}
            row["owner"] = str(owner_obj.get("username") or "")
            row["owner_id"] = str(owner_obj["id"]) if owner_obj.get("id") is not None else None
            rows.append(row)
        return {"decks": rows, "count": found.count, "has_more": found.more, "page": page}

    async def _search_page(self, params: dict[str, Any], page: int) -> SearchPage:
        if page > 1:
            params = {**params, "page": int(page)}
        body = await self._request("GET", SEARCH_PATH, params=params)
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            raise ArchidektError("contract", "Unexpected deck search shape.")
        if any(not isinstance(d, dict) or "id" not in d for d in results):
            raise ArchidektError("contract", "Unexpected deck entry shape.")
        count = body.get("count") if isinstance(body.get("count"), int) and body["count"] >= 0 else None
        return SearchPage(results, count, bool(body.get("next")))

    async def _brackets_down(self, params: dict[str, Any], page: int) -> SearchPage:
        parts = self._parts_of(json.dumps(params, sort_keys=True))
        up = {**params, "orderBy": BRACKET_UP}

        async def ask(which: int | None, number: int) -> SearchPage:
            if (which, number) in parts:
                return parts[which, number]
            query = up if which is None else {**params, "edhBracket": which} if which else params
            got = await self._search_page(query, number)
            if which and any(_int(d.get("edhBracket")) != which for d in got.decks):
                raise ArchidektError("contract", "A deck search by bracket listed another bracket.")
            for old in [k for k in parts if k[1] != 1]:
                del parts[old]
            parts[which, number] = got
            return got

        whole = await ask(None, 1)
        size = len(whole.decks)
        start, end = (page - 1) * size, page * size
        ranked = [d for d in whole.decks if d.get("edhBracket")]
        ranked.sort(key=lambda d: _int(d["edhBracket"]), reverse=True)
        if not whole.more:
            unset = [d for d in whole.decks if not d.get("edhBracket")]
            return SearchPage(ranked + unset if page == 1 else [], whole.count, False)
        out: list[dict[str, Any]] = []
        before = 0

        async def part(which: int, total: int) -> list[dict[str, Any]]:
            taken: list[dict[str, Any]] = []
            low, high = max(start - before, 0), min(end - before, total)
            for number in range(low // size + 1, -(-high // size) + 1) if low < high else ():
                got = await ask(which, number)
                skip = (number - 1) * size
                taken += got.decks[max(low - skip, 0) : high - skip]
            return taken

        if len(ranked) < size:
            out += ranked[start:end]
            before = len(ranked)
        else:
            for bracket in BRACKETS_DOWN:
                first = await ask(bracket, 1)
                if first.count is None and first.more:
                    raise ArchidektError("contract", "A deck search by bracket has no count.")
                total = first.count if first.count is not None else len(first.decks)
                out += await part(bracket, total)
                before += total
                if before >= end:
                    break
        if before < end:
            out += [d for d in await part(0, end - before) if not d.get("edhBracket")]
        more = end < whole.count if whole.count is not None else len(out) == size
        return SearchPage(out, whole.count, more)

    def _parts_of(self, query: str) -> dict[tuple[int | None, int], SearchPage]:
        now = time.monotonic()
        kept = {k: v for k, v in self._bracket_parts.items() if now - v[0] < BRACKET_PARTS_SECONDS}
        if query not in kept:
            kept = dict(list(kept.items())[-(BRACKET_PARTS_MAX - 1) :])
            kept[query] = (now, {})
        self._bracket_parts = kept
        return kept[query][1]

    async def user_profile(self, username: str) -> dict[str, Any] | None:
        found = await self.search_decks(owner=username, order_by="-updatedAt")
        first = found["decks"][0] if found["decks"] else None
        if first is not None and str(first.get("owner") or "").casefold() == username.casefold():
            return {"username": first["owner"], "id": first.get("owner_id"), "decks": found}
        user = await self.user_by_page(username)
        if user is None:
            return None
        return {
            **user,
            "id": str(user["id"]),
            "decks": {"decks": [], "count": 0, "has_more": False, "page": 1},
        }

    async def get_deck(self, token: str | None, deck_id: str, *, fresh: bool = False) -> Deck:
        body = await self._request("GET", f"/decks/{deck_id}/", token=token, fresh=fresh)
        return parse_deck(body)

    async def create_deck(
        self,
        token: str,
        *,
        name: str,
        format_id: int,
        description: str = "",
        private: bool = True,
        unlisted: bool = False,
        theorycrafted: bool = False,
        game: int | None = None,
        folder_id: int | None = None,
    ) -> Deck:
        body = await self._request(
            "POST",
            "/decks/v2/",
            token=token,
            json_body={
                "name": name,
                "description": rich_doc(description),
                "deckFormat": format_id,
                "edhBracket": None,
                "parentFolder": folder_id,
                "private": private,
                "unlisted": unlisted,
                "theorycrafted": bool(theorycrafted),
                "game": game if game in GAME_IDS.values() else None,
                "cardPackage": None,
                "extras": {
                    "decksToInclude": [],
                    "commandersToAdd": [],
                    "forceCardsToSingleton": False,
                    "ignoreCardsOutOfCommanderIdentity": True,
                },
            },
        )
        if isinstance(body, dict) and isinstance(body.get("cards"), list) and "id" in body:
            return parse_deck(body)
        new_id = body.get("id") if isinstance(body, dict) else None
        if (
            isinstance(new_id, bool)
            or not isinstance(new_id, (int, str))
            or not DECK_ID_RE.fullmatch(str(new_id))
        ):
            keys = sorted(body)[:20] if isinstance(body, dict) else type(body).__name__
            raise ArchidektError("contract", f"Deck create response has no deck ID (fields: {keys}).")
        return Deck(id=str(new_id), name=name, owner="", updated_at="", cards=[], categories=[], raw=body)

    async def find_folder(self, token: str, name: str = BACKUP_FOLDER_NAME) -> dict[str, str] | None:
        return (await self._find_folder(token, name))[1]

    async def _find_folder(self, token: str, name: str) -> tuple[dict[str, Any], dict[str, str] | None]:
        tree = await self._request("GET", "/decks/folderTree/", token=token)
        if not isinstance(tree, dict) or not isinstance(tree.get("id"), int):
            raise ArchidektError("contract", "Unexpected folder tree shape.")
        found = [
            c
            for c in tree.get("children") or []
            if isinstance(c, dict)
            and isinstance(c.get("name"), str)
            and c["name"].casefold() == name.casefold()
            and isinstance(c.get("id"), int)
        ]
        if not found:
            return tree, None
        child = next((c for c in found if c["name"] == name), found[0])
        return tree, {"id": str(child["id"]), "name": child["name"]}

    async def ensure_folder(self, token: str, name: str = BACKUP_FOLDER_NAME) -> dict[str, str]:
        tree, child = await self._find_folder(token, name)
        if child is not None:
            return child
        made = await self._request(
            "POST",
            "/decks/folders/",
            token=token,
            json_body={"name": name, "private": True, "parentFolder": tree["id"]},
        )
        if not isinstance(made, dict) or not isinstance(made.get("id"), int):
            raise ArchidektError("contract", "Unexpected folder create response.")
        return {"id": str(made["id"]), "name": name}

    async def backup_deck(
        self, token: str, deck: Deck, *, name: str, folder_id: str, description: str = ""
    ) -> dict[str, str]:
        if not DECK_ID_RE.fullmatch(str(folder_id)):
            raise ArchidektError("contract", "Backup folder ID is not a number.")
        body = await self._request(
            "POST",
            "/decks/copy/",
            token=token,
            json_body={
                "name": name,
                "deckFormat": deck.raw.get("deckFormat") or 3,
                "edhBracket": None,
                "description": rich_doc(description),
                "featured": "",
                "playmat": "",
                "copyId": int(deck.id),
                "private": True,
                "unlisted": False,
                "theorycrafted": False,
                "game": None,
                "parent_folder": int(folder_id),
                "cardPackage": None,
                "extras": {},
            },
        )
        new_id = body.get("id") if isinstance(body, dict) else None
        if isinstance(new_id, bool) or not isinstance(new_id, int):
            raise ArchidektError("contract", "Deck copy response has no deck ID.")
        fields = {"description": rich_doc(description)} if description else {}
        if deck.raw.get("edhBracket") is not None:
            fields["edhBracket"] = deck.raw["edhBracket"]
        for body in copy_details(fields):
            try:
                await self._request("PATCH", f"/decks/{new_id}/update/", token=token, json_body=body)
                break
            except ArchidektError as exc:
                logger.info("backup %s: %s not set (%s)", new_id, ", ".join(body), exc.kind)
        return {"id": str(new_id), "url": f"https://archidekt.com/decks/{new_id}", "name": name}

    async def copy_deck(
        self, token: str, deck: Deck, *, name: str, private: bool = True, folder_id: str | None = None
    ) -> dict[str, str]:
        if folder_id is None:
            tree = await self._request("GET", "/decks/folderTree/", token=token)
            if not isinstance(tree, dict) or not isinstance(tree.get("id"), int):
                raise ArchidektError("contract", "Unexpected folder tree shape.")
            folder_id = str(tree["id"])
        if not DECK_ID_RE.fullmatch(str(folder_id)):
            raise ArchidektError("contract", "Folder ID is not a number.")
        body = await self._request(
            "POST",
            "/decks/copy/",
            token=token,
            json_body={
                "name": name,
                "deckFormat": deck.raw.get("deckFormat") or 3,
                "edhBracket": deck.raw.get("edhBracket"),
                "description": deck.description or "",
                "featured": "",
                "playmat": "",
                "copyId": int(deck.id),
                "private": private,
                "unlisted": False,
                "theorycrafted": False,
                "game": None,
                "parent_folder": int(folder_id),
                "cardPackage": None,
                "extras": {},
            },
        )
        new_id = body.get("id") if isinstance(body, dict) else None
        if isinstance(new_id, bool) or not isinstance(new_id, int):
            raise ArchidektError("contract", "Deck copy response has no deck ID.")
        return {"id": str(new_id), "url": f"https://archidekt.com/decks/{new_id}", "name": name}

    async def resolve_card(
        self,
        token: str,
        name: str,
        *,
        set_code: str | None = None,
        collector_number: str | None = None,
        scryfall_id: str | None = None,
        require_printing: bool = False,
    ) -> dict[str, Any]:
        if require_printing:
            return await self._require_printing(token, name, set_code, collector_number)
        if scryfall_id and _SCRYFALL_ID_RE.fullmatch(scryfall_id.strip().lower()):
            hits = [
                c
                for c in await self._cards(token, {"uids": scryfall_id.strip().lower()})
                if _card_matches(c, name)
            ]
            if hits:
                return _printing(hits[0], exact=True)
        if set_code and _SET_CODE_RE.fullmatch(set_code.strip()):
            params: dict[str, Any] = {"name": name, "edition": set_code.strip().lower(), "pageSize": 50}
            number = (collector_number or "").strip()
            if number:
                hits = [
                    c
                    for c in await self._cards(token, {**params, "collectorNumber": number})
                    if _card_matches(c, name)
                ]
                if hits:
                    return _printing(hits[0], exact=True)
            hits = [c for c in await self._cards(token, params) if _card_matches(c, name)]
            if hits:
                return _printing(_prefer_printing(hits, set_code, collector_number), exact=not number)
        exact = await self._card_search(token, name, exact=True, page_size=25)
        hits = [c for c in exact if _card_matches(c, name)]
        if not hits:
            loose = await self._card_search(token, name, exact=False, page_size=50)
            hits = [c for c in loose if _card_matches(c, name)]
        if not hits:
            raise ArchidektError("not_found", f"Archidekt doesn't have “{name}”.")
        return _printing(_prefer_printing(hits, set_code, collector_number), exact=False)

    async def printings_by_uids(self, token: str, wanted: dict[str, str]) -> dict[str, dict[str, Any]]:
        names = {
            u.strip().lower(): n for u, n in wanted.items() if _SCRYFALL_ID_RE.fullmatch(u.strip().lower())
        }
        uids = sorted(names)
        out: dict[str, dict[str, Any]] = {}
        for start in range(0, len(uids), UID_PAGE):
            part = uids[start : start + UID_PAGE]
            for c in await self._cards(token, {"uids": ",".join(part), "pageSize": UID_PAGE}):
                uid = str(c.get("uid") or "").lower()
                if uid in names and uid not in out and _card_matches(c, names[uid]):
                    with contextlib.suppress(ArchidektError):
                        out[uid] = _printing(c, exact=True)
        return out

    async def _require_printing(
        self, token: str, name: str, set_code: str | None, collector_number: str | None
    ) -> dict[str, Any]:
        code, number = (set_code or "").strip(), (collector_number or "").strip()
        label = f"{code.upper()} #{number}"
        if not _SET_CODE_RE.fullmatch(code) or not number or len(number) > 10:
            raise ArchidektError(
                "not_found", f"“{name}”: a set code and collector number are needed, got “{label}”."
            )
        params = {"edition": code.lower(), "collectorNumber": number, "pageSize": 10}
        found = await self._cards(token, params)
        hits = [c for c in found if _card_matches(c, name)]
        if hits:
            return _printing(hits[0], exact=True)
        others = sorted({_printing(c, exact=True)["name"] for c in found if isinstance(c.get("id"), int)})
        if others:
            raise ArchidektError(
                "not_found", f"{label} is {', '.join(others)}, not “{name}”; nothing was added."
            )
        raise ArchidektError(
            "not_found", f"Archidekt doesn't have “{name}” in that printing ({label}), so nothing was added."
        )

    async def _cards(self, token: str, params: dict[str, Any]) -> list[dict]:
        body = await self._request("GET", "/cards/v2/", token=token, params=params)
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            raise ArchidektError("contract", "Unexpected card search shape.")
        return [c for c in results if isinstance(c, dict)]

    async def _card_search(self, token: str, name: str, *, exact: bool, page_size: int) -> list[dict]:
        params: dict[str, Any] = {"name": name, "pageSize": page_size}
        if exact:
            params["exact"] = "true"
        body = await self._request("GET", "/cards/v2/", token=token, params=params)
        results = body.get("results") if isinstance(body, dict) else None
        if not isinstance(results, list):
            raise ArchidektError("contract", "Unexpected card search shape.")
        return [c for c in results if isinstance(c, dict)]

    async def modify_cards(self, token: str, deck_id: str, entries: list[dict[str, Any]]) -> Any:
        return await self._request(
            "PATCH", f"/decks/{deck_id}/modifyCards/v2/", token=token, json_body={"cards": list(entries)}
        )

    async def modify_card(self, token: str, deck_id: str, entry: dict[str, Any]) -> Any:
        return await self._request(
            "PATCH", f"/decks/{deck_id}/modifyCards/v2/", token=token, json_body={"cards": [entry]}
        )

    async def collection_page(
        self,
        token: str,
        user_id: str,
        *,
        page: int = 1,
        page_size: int = COLLECTION_PAGE_SIZE,
        card_name: str = "",
        order_by: str = "",
        descending: bool = True,
    ) -> dict[str, Any]:
        if not is_digits(str(user_id)):
            raise ArchidektError("contract", "The linked account has no Archidekt user ID; relink.")
        params: dict[str, Any] = {"page": max(1, int(page)), "pageSize": max(1, min(int(page_size), 500))}
        if card_name:
            params["cardName"] = card_name
        if order_by:
            params["collectionOrderBy"] = order_by
            params["orderDirection"] = "descending" if descending else "ascending"
        body = await self._request("GET", f"/collection/{user_id}/v2/", token=token, params=params)
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise ArchidektError("contract", "Unexpected collection listing shape.")
        return body

    async def collection_add(
        self,
        token: str,
        card_id: int,
        quantity: int,
        *,
        modifier: str = "Normal",
        condition: str | None = None,
        language: str | None = None,
        tags: list[int] | None = None,
        purchase_price: float | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "game": 1,
            "quantity": int(quantity),
            "card": int(card_id),
            "modifier": modifier,
        }
        if condition:
            body["condition"] = _condition_id(condition)
        if language:
            body["language"] = _language_id(language)
        if tags:
            body["tags"] = [int(t) for t in tags]
        if purchase_price is not None:
            body["purchasePrice"] = purchase_price
        resp = await self._request("POST", "/collection/v2/", token=token, json_body=body)
        if not isinstance(resp, dict):
            raise ArchidektError("contract", "Unexpected collection create response shape.")
        return resp

    async def collection_set(self, token: str, record: dict[str, Any], **changes: Any) -> dict[str, Any]:
        rid = record.get("id")
        if isinstance(rid, bool) or not isinstance(rid, int):
            raise ArchidektError("contract", "Collection record has no integer ID.")
        card = record.get("card") if isinstance(record.get("card"), dict) else {}
        card_id = card.get("id", record.get("card"))
        if isinstance(card_id, bool) or not isinstance(card_id, int):
            raise ArchidektError("contract", "Collection record has no card ID.")
        body: dict[str, Any] = {
            "game": record.get("game") or 1,
            "id": rid,
            "quantity": record.get("quantity", 1),
            "card": card_id,
            "modifier": record.get("modifier") or "Normal",
        }
        if record.get("purchasePrice") is not None:
            body["purchasePrice"] = record["purchasePrice"]
        if isinstance(record.get("tags"), list):
            body["tags"] = [
                t.get("id") if isinstance(t, dict) else t
                for t in record["tags"]
                if isinstance(t.get("id") if isinstance(t, dict) else t, int)
            ]
        for key, to_id in (("language", _language_id), ("condition", _condition_id)):
            stored = record.get(key)
            if stored is None:
                continue
            try:
                body[key] = to_id(stored)
            except ArchidektError:
                logger.info("collection record %s: unknown stored %s left out", rid, key)
        changed = {k: v for k, v in changes.items() if v is not None or k in ("purchasePrice", "condition")}
        if "condition" in changed:
            changed["condition"] = _condition_id(changed["condition"])
        if "language" in changed:
            changed["language"] = _language_id(changed["language"])
        body.update(changed)
        resp = await self._request("PATCH", f"/collection/v2/{rid}/", token=token, json_body=body)
        if not isinstance(resp, dict):
            raise ArchidektError("contract", "Unexpected collection update response shape.")
        return resp

    async def collection_delete(self, token: str, ids: list[int]) -> None:
        clean = [int(i) for i in ids if isinstance(i, int) and not isinstance(i, bool)]
        if not clean:
            return
        await self._request("DELETE", "/collection/bulk/", token=token, json_body={"ids": clean})

    async def vote_deck(self, token: str, deck_id: str, *, up: bool, remove: bool = False) -> Any:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        return await self._request(
            "PUT", f"/decks/{deck_id}/vote/", token=token, json_body={"up": up, "remove": remove}
        )

    async def vote_comment(self, token: str, comment_id: int, *, up: bool, remove: bool = False) -> Any:
        return await self._request(
            "PUT", f"/comments/vote/{int(comment_id)}/", token=token, json_body={"up": up, "remove": remove}
        )

    async def bookmark_deck(self, token: str, deck_id: str, *, on: bool) -> Any:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        if on:
            return await self._request("POST", f"/decks/{deck_id}/bookmarks/", token=token, json_body={})
        return await self._request("DELETE", f"/decks/{deck_id}/bookmarks/", token=token)

    async def follow_user(self, token: str, user_id: int, *, on: bool) -> Any:
        return await self._request(
            "POST", "/users/follow/", token=token, json_body={"followId": int(user_id), "unfollow": not on}
        )

    async def user_by_page(self, username: str) -> dict[str, Any] | None:
        try:
            props = await self.site_page_data(f"/u/{quote(username, safe='')}")
        except ArchidektError as exc:
            if exc.kind == "not_found":
                return None
            raise
        return find_user(props, username)

    async def deck_logs(self, token: str, deck_id: str) -> dict[str, Any]:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        body = await self._request("GET", f"/decks/{deck_id}/logs/", token=token, fresh=True)
        rows = body.get("results") if isinstance(body, dict) else body
        if not isinstance(rows, list):
            raise ArchidektError(
                "changed", "Archidekt's change log came back in a layout the gateway can't read."
            )
        return {
            "entries": [log_entry(r) for r in rows if isinstance(r, dict)],
            "has_more": bool(body.get("next")) if isinstance(body, dict) else False,
        }

    async def delete_deck_relation(self, token: str, relation_id: int) -> Any:
        return await self._request("DELETE", f"/decks/relations/{int(relation_id)}/", token=token)

    async def deck_editors(self, token: str, deck_id: str) -> list[dict[str, Any]]:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        body = await self._request("GET", f"/decks/{deck_id}/editors/", token=token)
        rows = body.get("results") if isinstance(body, dict) else body
        if not isinstance(rows, list):
            raise ArchidektError("contract", "Unexpected collaborator list shape.")
        return [r for r in rows if isinstance(r, dict)]

    async def add_deck_editor(self, token: str, deck_id: str, user_id: int) -> Any:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        return await self._request(
            "POST", f"/decks/{deck_id}/editors/", token=token, json_body={"user": int(user_id)}
        )

    async def remove_deck_editor(self, token: str, editor_id: int) -> Any:
        return await self._request("DELETE", f"/decks/editors/{int(editor_id)}/", token=token)

    async def following(self, token: str, user_id: str, page: int = 1) -> dict[str, Any]:
        if not is_digits(str(user_id)):
            raise ArchidektError("contract", "User ID is not a number.")
        body = await self._request(
            "GET", f"/users/{user_id}/following/", token=token, params={"page": max(1, int(page))}
        )
        if not isinstance(body, dict) or not isinstance(body.get("results"), list):
            raise ArchidektError("contract", "Unexpected following list shape.")
        return body

    async def comment_thread(
        self, token: str | None, comment_root: int, *, page: int = 1, order_by: str = "-points"
    ) -> dict[str, Any]:
        body = await self._request(
            "GET",
            f"/comments/{int(comment_root)}/",
            token=token,
            params={"page": max(1, int(page)), "orderBy": order_by},
        )
        if not isinstance(body, dict):
            raise ArchidektError("contract", "Unexpected comment thread shape.")
        return body

    async def site_page_data(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        origin = self.base_url.removesuffix("/api")
        headers = {"Accept": "text/html", "User-Agent": self.user_agent}
        body = bytearray()
        too_big = False
        on_page = page_turn.get()
        async with self.pacer.turn(first=on_page, page=on_page):
            self.stats["requests"] += 1
            try:
                async with self._http.stream(
                    "GET", f"{origin}{path}", headers=headers, params=params
                ) as resp:
                    if resp.status_code < 400:
                        async for chunk in resp.aiter_bytes():
                            body += chunk
                            if len(body) > SITE_PAGE_MAX:
                                too_big = True
                                break
            except httpx.HTTPError as exc:
                self.pacer.record(False)
                words = outage("timeout" if isinstance(exc, httpx.TimeoutException) else "unreachable")
                raise ArchidektError("unavailable", words, retryable=True) from exc
            self.pacer.record(resp.status_code < 500 and resp.status_code != 429)
        if resp.status_code == 404:
            raise ArchidektError("not_found", "Archidekt has no such forum page.")
        if resp.status_code == 429:
            raise ArchidektError(
                "rate_limited",
                outage("slow_down", again=True),
                retry_after=retry_after_seconds(resp.headers.get("Retry-After")),
            )
        if resp.status_code >= 400:
            status = resp.status_code
            words = outage("failing") if status >= 500 else "Archidekt did not show that page."
            raise ArchidektError("unavailable", words, retryable=status >= 500)
        if too_big:
            raise ArchidektError("changed", "The forum page is larger than the gateway reads.")
        m = NEXT_DATA_RE.search(body.decode(resp.encoding or "utf-8", errors="replace"))
        try:
            props = json.loads(html_lib.unescape(m.group(1)) if m else "")["props"]["pageProps"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ArchidektError("changed", "The forum page has no page data the gateway knows.") from exc
        if not isinstance(props, dict):
            raise ArchidektError("changed", "The forum page has no page data the gateway knows.")
        return props

    async def comment_create(self, token: str, parent: int, text: str) -> dict[str, Any]:
        resp = await self._request(
            "POST",
            "/comments/createComment/",
            token=token,
            json_body={"parent": int(parent), "text": rich_doc(text)},
        )
        if not isinstance(resp, dict):
            raise ArchidektError("contract", "Unexpected comment create response shape.")
        return resp

    async def update_deck(self, token: str, deck_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        allowed = (
            "name",
            "description",
            "deckFormat",
            "edhBracket",
            "private",
            "unlisted",
            "theorycrafted",
            "game",
            "customFeatured",
        )
        body = {k: fields[k] for k in allowed if k in fields}
        if not body:
            raise ArchidektError("contract", "No deck details to update.")
        if isinstance(body.get("description"), str):
            body["description"] = rich_doc(body["description"])
        resp = await self._request("PATCH", f"/decks/{deck_id}/update/", token=token, json_body=body)
        if not isinstance(resp, dict):
            raise ArchidektError("contract", "Unexpected deck update response shape.")
        return resp

    async def update_category(self, token: str, deck_id: str, category: dict[str, Any]) -> Any:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        cid = category.get("id")
        if isinstance(cid, bool) or not isinstance(cid, int) or cid <= 0:
            raise ArchidektError("contract", "Category ID is not a number.")
        name = category.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ArchidektError("contract", "Category name is empty.")
        flags = ("includedInDeck", "includedInPrice", "isPremier")
        if any(not isinstance(category.get(k), bool) for k in flags):
            raise ArchidektError("contract", "Category flags must be true or false.")
        body = {
            "name": name,
            "includedInDeck": category["includedInDeck"],
            "includedInPrice": category["includedInPrice"],
            "isPremier": category["isPremier"],
            "id": cid,
        }
        return await self._request("PATCH", f"/decks/category/{cid}/", token=token, json_body=body)

    async def create_category(self, token: str, deck_id: str, category: dict[str, Any]) -> dict[str, Any]:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        name = category.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ArchidektError("contract", "Category name is empty.")
        flags = ("includedInDeck", "includedInPrice", "isPremier")
        if any(not isinstance(category.get(k), bool) for k in flags):
            raise ArchidektError("contract", "Category flags must be true or false.")
        body = {
            "name": name,
            "includedInDeck": category["includedInDeck"],
            "includedInPrice": category["includedInPrice"],
            "isPremier": category["isPremier"],
            "id": None,
            "deck": int(deck_id),
        }
        resp = await self._request("POST", "/decks/createCategory/", token=token, json_body=body)
        return resp if isinstance(resp, dict) else {}

    async def delete_category(self, token: str, deck_id: str, category_id: int) -> None:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        if isinstance(category_id, bool) or not isinstance(category_id, int) or category_id <= 0:
            raise ArchidektError("contract", "Category ID is not a number.")
        await self._request("DELETE", f"/decks/category/{category_id}/", token=token)

    async def delete_deck(self, token: str, deck_id: str) -> None:
        if not DECK_ID_RE.fullmatch(str(deck_id)):
            raise ArchidektError("contract", "Deck ID is not a number.")
        await self._request("DELETE", f"/decks/{deck_id}/", token=token)

    async def folder_tree(self, token: str) -> dict[str, Any]:
        tree = await self._request("GET", "/decks/folderTree/", token=token)
        if not isinstance(tree, dict) or not isinstance(tree.get("id"), int):
            raise ArchidektError("contract", "Unexpected folder tree shape.")
        return tree

    async def create_folder(
        self, token: str, name: str, parent_id: int, *, private: bool = False
    ) -> dict[str, Any]:
        made = await self._request(
            "POST",
            "/decks/folders/",
            token=token,
            json_body={"name": name, "private": private, "parentFolder": int(parent_id)},
        )
        if not isinstance(made, dict) or not isinstance(made.get("id"), int):
            raise ArchidektError("contract", "Unexpected folder create response.")
        return made

    async def mass_update(self, token: str, items: list[dict[str, Any]]) -> Any:
        return await self._request("PATCH", "/massUpdate/", token=token, json_body={"items": items})

    async def folder_details(self, token: str, folder_id: int, page: int = 1) -> dict[str, Any]:
        params = {"page": int(page)} if page > 1 else None
        body = await self._request("GET", f"/decks/folders/{int(folder_id)}/", token=token, params=params)
        if (
            not isinstance(body, dict)
            or not isinstance(body.get("decks"), list)
            or not all(isinstance(d, dict) and "id" in d for d in body["decks"])
        ):
            raise ArchidektError("contract", "Unexpected folder shape.")
        return body

    async def delete_folders(self, token: str, folder_ids: list[int]) -> Any:
        if not folder_ids:
            raise ArchidektError("contract", "No folder to delete.")
        items = [{"id": int(f), "type": "folder"} for f in folder_ids]
        return await self._request(
            "POST", "/decks/folders/deleteItems/", token=token, json_body={"items": items}
        )

    async def search_tags(self, token: str, query: str) -> list[dict[str, Any]]:
        body = await self._request("GET", "/decks/tags/v2/", token=token, params={"q": query[:60]})
        results = body.get("results") if isinstance(body, dict) else body
        if not isinstance(results, list):
            raise ArchidektError("contract", "Unexpected tag search shape.")
        return [r for r in results if isinstance(r, dict)]

    async def add_deck_tag(self, token: str, deck_id: str, tag_id: int, position: str) -> dict[str, Any]:
        made = await self._request(
            "POST",
            "/decks/tagRelations/",
            token=token,
            json_body={"deck": int(deck_id), "tag": int(tag_id), "position": position},
        )
        if not isinstance(made, dict):
            raise ArchidektError("contract", "Unexpected tag relation response.")
        return made

    async def remove_deck_tag(self, token: str, relation_id: int) -> None:
        await self._request("DELETE", f"/decks/tagRelations/{int(relation_id)}/", token=token)

    async def comment_update(self, token: str, comment_id: int, text: str) -> dict[str, Any]:
        resp = await self._request(
            "PATCH", f"/comments/{int(comment_id)}/", token=token, json_body={"text": rich_doc(text)}
        )
        if not isinstance(resp, dict):
            raise ArchidektError("contract", "Unexpected comment update response shape.")
        return resp

    async def comment_delete(self, token: str, comment_id: int) -> None:
        await self._request("DELETE", f"/comments/{int(comment_id)}/", token=token)

    async def precons(self) -> dict[str, list[dict[str, Any]]]:
        body = await self._request("GET", "/decks/precons/", token=None)
        if not isinstance(body, dict) or not all(isinstance(v, list) for v in body.values()):
            raise ArchidektError("contract", "Unexpected precon listing shape.")
        return {str(k): [d for d in v if isinstance(d, dict) and "id" in d] for k, v in body.items()}


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _str_list(value: Any) -> list[str]:
    return [str(v) for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _card_price(prices: Any) -> float | None:
    if not isinstance(prices, dict):
        return None
    for key in ("ck", "tcg"):
        p = _number(prices.get(key))
        if p is not None and p > 0:
            return p
    return None


def _mana_production(value: Any) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    out = {str(k): int(v) for k, v in value.items() if isinstance(v, int) and not isinstance(v, bool) and v}
    return out or None


def _pt(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _type_line_of(face: dict[str, Any]) -> str:
    head = " ".join(
        [*_str_list(face.get("superTypes")), *printed_types(_str_list(face.get("types")))]
    ).strip()
    subs = _str_list(face.get("subTypes"))
    return head + (" — " + " ".join(subs) if subs else "")


def _faces(oracle: dict[str, Any]) -> list[dict[str, str]]:
    faces = oracle.get("faces")
    out: list[dict[str, str]] = []
    for face in faces if isinstance(faces, list) else []:
        if not isinstance(face, dict):
            continue
        out.append(
            {
                "name": str(face.get("name") or ""),
                "mana_cost": str(face.get("manaCost") or ""),
                "type_line": _type_line_of(face),
                "text": str(face.get("text") or "").strip(),
                "power": _pt(face.get("power")),
                "toughness": _pt(face.get("toughness")),
                "loyalty": _pt(face.get("loyalty")),
            }
        )
    return out


def _oracle_text(oracle: dict[str, Any]) -> str:
    text = oracle.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    faces = oracle.get("faces")
    parts: list[str] = []
    for face in faces if isinstance(faces, list) else []:
        if not isinstance(face, dict):
            continue
        head = " ".join(x for x in (str(face.get("name") or ""), str(face.get("manaCost") or "")) if x)
        body = str(face.get("text") or "").strip()
        parts.append(f"{head}: {body}" if head and body else head or body)
    return " // ".join(x for x in parts if x)


_CARD_FACTS = (
    "cmc",
    "mana_cost",
    "colors",
    "color_identity",
    "types",
    "subtypes",
    "supertypes",
    "legalities",
    "oracle_text",
    "power",
    "toughness",
    "loyalty",
    "keywords",
)


def _without_facts(card: DeckCard) -> bool:
    return not card.custom and card.cmc is None and not (card.types or card.mana_cost)


def _facts_by_name(cards: list[DeckCard]) -> None:
    known = {c.oracle_name: c for c in reversed(cards) if c.types and not c.custom}
    for card in cards:
        if _without_facts(card) and (same := known.get(card.oracle_name)):
            for key in _CARD_FACTS:
                setattr(card, key, getattr(card, key) or getattr(same, key))


def parse_deck(body: Any) -> Deck:
    if not isinstance(body, dict) or "id" not in body or not isinstance(body.get("cards"), list):
        raise ArchidektError("contract", "Unexpected deck shape.")
    cards: list[DeckCard] = []
    for entry in body["cards"]:
        if not isinstance(entry, dict):
            raise ArchidektError("contract", "Unexpected card entry shape.")
        if entry.get("deletedAt"):
            continue
        card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
        oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
        edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
        qty = entry.get("quantity", 1)
        if not isinstance(qty, int):
            raise ArchidektError("contract", "Card quantity is not an integer.")
        legalities = oracle.get("legalities") if isinstance(oracle.get("legalities"), dict) else {}
        rank = oracle.get("edhrecRank")
        combos = oracle.get("twoCardComboIds") if isinstance(oracle.get("twoCardComboIds"), list) else []
        atomic = oracle.get("atomicCombos") if isinstance(oracle.get("atomicCombos"), list) else []
        pdh = oracle.get("isPDHCommander")
        cards.append(
            DeckCard(
                relation_id=entry.get("id") if isinstance(entry.get("id"), int) else None,
                card_id=card.get("id") if isinstance(card.get("id"), int) else None,
                name=str(oracle.get("name", "?")),
                quantity=qty,
                categories=[str(c) for c in (entry.get("categories") or []) if isinstance(c, str)],
                modifier=str(entry.get("modifier", "") or ""),
                set_code=str(edition.get("editioncode", "") or ""),
                collector_number=str(card.get("collectorNumber", "") or ""),
                oracle_name=str(oracle.get("name", "") or ""),
                cmc=_number(oracle.get("cmc")),
                mana_cost=str(oracle.get("manaCost", "") or ""),
                colors=_str_list(oracle.get("colors")),
                color_identity=_str_list(oracle.get("colorIdentity")),
                types=printed_types(_str_list(oracle.get("types"))),
                subtypes=_str_list(oracle.get("subTypes")),
                supertypes=_str_list(oracle.get("superTypes")),
                rarity=str(card.get("rarity", "") or ""),
                price=_card_price(card.get("prices")),
                legalities={str(k): str(v) for k, v in legalities.items() if isinstance(v, str)},
                edhrec_rank=rank if isinstance(rank, int) and not isinstance(rank, bool) else None,
                salt=_number(oracle.get("salt")),
                game_changer=oracle.get("gameChanger") is True,
                tutor=oracle.get("tutor") is True,
                extra_turns=oracle.get("extraTurns") is True,
                mass_land_denial=oracle.get("massLandDenial") is True,
                mana_production=_mana_production(oracle.get("manaProduction")),
                two_card_combo_ids=[str(i) for i in combos if i is not None],
                notes=str(entry.get("notes") or ""),
                label=str(entry.get("label") or ""),
                custom_cmc=_number(entry.get("customCmc")),
                companion=entry.get("companion") is True,
                flipped_default=entry.get("flippedDefault") is True,
                layout=str(oracle.get("layout") or ""),
                image_hash=str(card.get("scryfallImageHash") or ""),
                scryfall_uid=str(card.get("uid") or ""),
                default_category=str(oracle.get("defaultCategory") or ""),
                oracle_text=_oracle_text(oracle),
                power=_pt(oracle.get("power")),
                toughness=_pt(oracle.get("toughness")),
                loyalty=_pt(oracle.get("loyalty")),
                faces=_faces(oracle),
                artist=str(card.get("artist") or ""),
                flavor=str(card.get("flavor") or ""),
                keywords=_str_list(oracle.get("keywords")),
                owned=_int(card.get("owned")),
                is_pdh_commander=pdh if isinstance(pdh, bool) else None,
                canlander_points=_int(oracle.get("canlanderPoints")) or None,
                atomic_combos=[str(i) for i in atomic if isinstance(i, (int, str))],
                oracle_id=str(oracle.get("id") or ""),
                custom=bool(entry.get("customCard")),
            )
        )
    _facts_by_name(cards)
    owner = body.get("owner") if isinstance(body.get("owner"), dict) else {}
    fmt = body.get("deckFormat")
    format_id = fmt if isinstance(fmt, int) and not isinstance(fmt, bool) else None
    bracket = body.get("edhBracket")
    tags: list[str] = []
    relations: list[dict[str, Any]] = []
    raw_tags = body.get("deckTags")
    for t in raw_tags if isinstance(raw_tags, list) else []:
        if isinstance(t, str):
            tags.append(t)
        elif isinstance(t, dict) and isinstance(t.get("name"), str):
            tags.append(t["name"])
            relations.append({k: t.get(k) for k in ("id", "tag", "name", "position") if k in t})
    featured = body.get("customFeatured") or body.get("featured")
    return Deck(
        id=str(body["id"]),
        name=str(body.get("name", "")),
        owner=str(owner.get("username") or ""),
        updated_at=str(body.get("updatedAt", "")),
        cards=cards,
        categories=[c for c in (body.get("categories") or []) if isinstance(c, dict)],
        raw=body,
        description=body.get("description") if isinstance(body.get("description"), str) else "",
        format_id=format_id,
        format=FORMAT_NAMES.get(format_id) if format_id is not None else None,
        edh_bracket=bracket if isinstance(bracket, int) and not isinstance(bracket, bool) else None,
        private=body.get("private") is True,
        unlisted=body.get("unlisted") is True,
        theorycrafted=body.get("theorycrafted") is True,
        game=body["game"]
        if body.get("game") in GAME_IDS.values() and not isinstance(body.get("game"), bool)
        else None,
        tags=tags,
        tag_relations=relations,
        featured=str(featured) if isinstance(featured, str) else "",
        parent_folder=body["parentFolder"]
        if isinstance(body.get("parentFolder"), int) and not isinstance(body.get("parentFolder"), bool)
        else None,
        created_at=str(body.get("createdAt") or ""),
        owner_id=str(owner["id"]) if owner.get("id") is not None else None,
        points=_int(body.get("points")),
        user_vote=_int(body.get("userInput")) if _int(body.get("userInput")) in (0, 1, 2) else 0,
        bookmarked=body.get("bookmarked") is True,
        comment_root=_int(body.get("commentRoot")) or None,
        custom_cards=parse_custom_rows(body.get("customCards")),
    )


def copy_details(fields: dict[str, Any]) -> list[dict[str, Any]]:
    if len(fields) < 2:
        return [fields] if fields else []
    return [fields, {"description": fields["description"]}]


LABEL_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
DEFAULT_LABEL_COLOUR = "#656565"


def tag_colour(colour: Any) -> str:
    text = str(colour or "")
    return text.lower() if LABEL_COLOUR.fullmatch(text) else DEFAULT_LABEL_COLOUR


def split_label(label: str) -> tuple[str, str]:
    name, _, colour = (label or "").rpartition(",") if "," in (label or "") else (label or "", "", "")
    colour = colour.strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3}", colour):
        colour = "#" + "".join(c * 2 for c in colour[1:])
    return name.strip(), colour.lower() if LABEL_COLOUR.fullmatch(colour) else ""


def shown_label(label: str) -> str:
    name, colour = split_label(label)
    return label if name or colour not in ("", DEFAULT_LABEL_COLOUR) else ""


def whole_label(label: str) -> tuple[str, str]:
    name, colour = split_label(label)
    tail = (label or "").rpartition(",")[2].strip()
    return ((label or "").strip(), "") if "," in (label or "") and tail and not colour else (name, colour)


def label_text(label: str) -> str:
    name, colour = split_label(label)
    if not name:
        return "no tag" if colour in ("", DEFAULT_LABEL_COLOUR) else f"without a name ({colour})"
    return f"{name} ({colour})" if colour else name


def mana_value_text(value: float | None) -> str:
    return "none" if value is None else str(int(value)) if float(value).is_integer() else str(value)


LOG_TEXT_MAX = 500
LOG_ROWS_MAX = 100


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _log_changes(data: dict[str, Any]) -> list[str]:
    out = []
    if _is_number(data.get("quantity")):
        out.append(f"quantity now {data['quantity']}")
    if isinstance(data.get("categories"), list):
        out.append(f"category now {', '.join(_str_list(data['categories'])) or 'none'}")
    if isinstance(data.get("modifier"), str) and data["modifier"]:
        out.append(f"finish now {data['modifier']}")
    if isinstance(data.get("label"), str):
        name, _colour = split_label(data["label"])
        out.append(f"color tag now {name or 'none'}")
    if "customCmc" in data and (data["customCmc"] is None or _is_number(data["customCmc"])):
        out.append(f"custom mana value now {mana_value_text(data['customCmc'])}")
    for key, words in (("companion", "companion"), ("flippedDefault", "show back face")):
        if isinstance(data.get(key), bool):
            out.append(f"{words} now {'on' if data[key] else 'off'}")
    return out


def _log_what(raw: dict[str, Any]) -> str:
    card = raw.get("card") if isinstance(raw.get("card"), dict) else {}
    oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
    custom = raw.get("customCard") if isinstance(raw.get("customCard"), dict) else {}
    named = next((n for n in (oracle.get("name"), custom_card_name(custom)) if isinstance(n, str) and n), "")
    name = named or "A card"
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    action = raw["action"] if isinstance(raw.get("action"), str) else ""
    if action in ("add", "remove"):
        qty = f"{data['quantity']} " if _is_number(data.get("quantity")) else ""
        finish = data.get("modifier")
        foil = f" ({finish})" if isinstance(finish, str) and finish not in ("", "Normal") else ""
        cats = ", ".join(_str_list(data.get("categories")))
        if action == "remove":
            return f"Removed {qty}{name}{foil}"
        return f"Added {qty}{name}{foil}" + (f" to {cats}" if cats else "")
    changes = _log_changes(data)
    if action == "modify" or changes:
        return f"{name}: {'; '.join(changes) or 'changed'}"
    return f"{name}: {action}" if named and action else action


def log_entry(raw: dict[str, Any]) -> dict[str, Any]:
    when = next((raw[k] for k in ("createdAt", "updatedAt") if isinstance(raw.get(k), str) and raw[k]), "")
    member = raw.get("updatedBy") if isinstance(raw.get("updatedBy"), dict) else {}
    who = member["username"] if isinstance(member.get("username"), str) else ""
    return {
        "when": when[:40],
        "who": " ".join(who.split())[:60],
        "what": " ".join(_log_what(raw).split())[:LOG_TEXT_MAX],
    }


def removed_rows(deck: Deck) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    raw_cards = deck.raw.get("cards") if isinstance(deck.raw, dict) else None
    for entry in raw_cards if isinstance(raw_cards, list) else []:
        if not isinstance(entry, dict) or not entry.get("deletedAt"):
            continue
        rid = entry.get("id")
        if not isinstance(rid, int) or isinstance(rid, bool):
            continue
        card = entry.get("card") if isinstance(entry.get("card"), dict) else {}
        oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
        custom = entry.get("customCard") if isinstance(entry.get("customCard"), dict) else {}
        name = str(oracle.get("name") or custom_card_name(custom)).strip() or "A card"
        qty = entry.get("quantity")
        out.append(
            {
                "relation_id": rid,
                "name": name,
                "quantity": qty if isinstance(qty, int) and not isinstance(qty, bool) else None,
                "categories": [str(c) for c in (entry.get("categories") or []) if isinstance(c, str)],
                "removed_at": str(entry.get("deletedAt")),
            }
        )
    out.sort(key=lambda r: r["removed_at"], reverse=True)
    return out


def find_user(data: Any, username: str) -> dict[str, Any] | None:
    want = username.casefold()
    level = [data]
    for _ in range(6):
        nxt: list[Any] = []
        for node in level:
            if isinstance(node, dict):
                name, uid = node.get("username"), node.get("id")
                if (
                    isinstance(name, str)
                    and name.casefold() == want
                    and isinstance(uid, int)
                    and not isinstance(uid, bool)
                    and uid > 0
                ):
                    return {"username": name, "id": uid}
                nxt.extend(v for v in node.values() if isinstance(v, (dict, list)))
            elif isinstance(node, list):
                nxt.extend(v for v in node[:200] if isinstance(v, (dict, list)))
        level = nxt
        if not level:
            break
    return None
