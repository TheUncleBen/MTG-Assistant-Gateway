from __future__ import annotations

import asyncio
import contextlib
import csv
import io
import json
import logging
import re
import secrets
import time
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from typing import TYPE_CHECKING, Annotated, Any
from urllib.parse import urlencode

from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import collection_tags, prefs, refusals, ui
from . import searchpanel as sp
from .approve import CARD_TOOL_META, proposal_tool_result
from .archidekt import (
    COLLECTION_PAGE_SIZE,
    ArchidektError,
    _faces,
    _oracle_text,
    _pt,
    condition_code,
    finish_modifier,
    language_code,
    page_turn,
    printed_types,
)
from .binder_prices import BINDER_PAGE_SIZE, BINDER_READ_PAGES, BinderStore, merged_row
from .busy import area_text, busy_body, busy_headers, busy_plan, held_html, outage, same_url
from .cardsearch_view import CARDS_CSS
from .deckpage import image_url
from .decks import (
    DeckError,
    _writing,
    archidekt_wait,
    current_client,
    may_have_landed,
    no_card_called,
    reloading,
    settled,
)
from .digits import is_digits
from .pages import (
    BROWSER_CLIENT_ID,
    NO_STORE,
    _csrf,
    _safe_next,
    browser_session,
    csrf_form_ok,
    csrf_header_ok,
    login_redirect_here,
    press_stamp,
    read_limited,
)
from .profile_page import COLLECTION_CSS as VISIBILITY_CSS
from .profile_page import collection_visibility, profile_or_none
from .saves import FORM_FIELD, Answers, Forms, form_number
from .schemas import CollectionAdd, CollectionRemove, card_aliases, dumped
from .theme import UNPRICED_TILE_HTML, icon, plural, render, stack_css, stylesheet_link
from .theme import esc as _esc

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState
    from .decks import DeckService
    from .scan.service import ScanService

logger = logging.getLogger(__name__)

MAX_ITEMS_PER_CALL = 100
MAX_QUANTITY = 9_999
MAX_BULK_ROWS = 200
PUT_BACK_SECONDS = 20.0
STOP_KINDS = ("not_linked", "auth", "writes_disabled", "unavailable", "rate_limited", "busy")
BULK_UNDO_TTL = 15 * 60
LEFT_OUT_SHOWN = 20
LEFT_OUT_TTL = 15 * 60
LEFT_OUT_FILES_MAX = 200
LEFT_OUT_FILES_EACH = 5
MAX_PAGES_FOR_EXPORT = 100
WHOLE_READ_SIZE = 200
WHOLE_READ_AGAIN = 4
FILTERED_PAGES = 5
PAGE_SIZE = COLLECTION_PAGE_SIZE
HELD_ADDED_ROWS = COLLECTION_PAGE_SIZE
_ADD_ONLY = ("previous_quantity", "added_quantity", "went_to", "index", "not_back", "asked_finish")
FIRST_PAGE_TTL = 60.0
WHOLE_TTL = 60.0
IMPORT_PAUSE_POLL = 5.0
FINISHES = ("nonfoil", "foil", "etched")
MODIFIERS = {"nonfoil": "Normal", "foil": "Foil", "etched": "Etched"}
CONDITIONS = ("", "NM", "LP", "MP", "HP", "DMG")
CONDITION_NAMES = {
    "NEAR MINT": "NM",
    "LIGHTLY PLAYED": "LP",
    "MODERATELY PLAYED": "MP",
    "HEAVILY PLAYED": "HP",
    "DAMAGED": "DMG",
}
_CONDITIONS_TOGETHER = {k.replace(" ", ""): v for k, v in CONDITION_NAMES.items()}
SORTS = {"added": "Recently added", "edition": "Set release", "price": "Price"}
COLLECTION_CSP = (
    "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "manifest-src 'self'; connect-src 'self'; "
    "img-src 'self' https://cards.scryfall.io; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
log = logging.getLogger(__name__)
BINDER_TURN = "binder"
_own_writes: ContextVar[list[str] | None] = ContextVar("collection_own_writes", default=None)
_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


BINDER_CLEARED = "/collection/cleared"


class CollectionError(Exception):
    def __init__(self, kind: str, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.in_flight: dict[str, Any] | None = None
        self.whole_binder = False
        self.accepted = False
        self.quantity: int | None = None
        self.record: dict[str, Any] | None = None


def _clean(value: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u2011", "-")).strip()[:limit]


def _wrap(exc: Exception) -> CollectionError:
    if isinstance(exc, CollectionError):
        return exc
    if isinstance(exc, (DeckError, ArchidektError)):
        kind = exc.kind
        if kind == "not_found":
            return CollectionError("not_found", "Archidekt has no such collection record.")
        if kind == "auth":
            return CollectionError("auth", str(exc))
        if kind == "contract":
            return CollectionError("unavailable", "Archidekt answered in an unexpected way; try again.")
        err = CollectionError(kind, str(exc), retry_after=archidekt_wait(exc))
        err.busy_cause = getattr(exc, "busy_cause", None)
        return err
    raise exc


def _finish_of(modifier: Any) -> str:
    m = str(modifier or "Normal").strip().lower()
    return "foil" if m == "foil" else "etched" if m == "etched" else "nonfoil"


async def _finish_warnings(adds: list[dict[str, Any]], scan: Any) -> list[str]:
    pinned = [a for a in adds if a.get("set") and a.get("collector_number")]
    if not pinned or scan is None:
        return []
    idents = list({(a["set"], a["collector_number"]): None for a in pinned})
    try:
        found, _missing = await scan.scryfall.collection(
            [{"set": s, "collector_number": n} for s, n in idents]
        )
    except Exception:
        logger.warning("finish check of a collection add failed", exc_info=True)
        return []
    finishes = {
        (str(c.get("set") or "").lower(), str(c.get("collector_number") or "")): c.get("finishes") or []
        for c in found
    }
    out = []
    for a in pinned:
        made = finishes.get((a["set"], a["collector_number"]))
        if made and a.get("finish") not in made:
            out.append(
                f"{a.get('name') or 'A card'} ({a['set'].upper()} #{a['collector_number']}) is not made in "
                f"{MODIFIERS.get(a['finish'], a['finish'])}; Scryfall lists "
                f"{', '.join(MODIFIERS.get(f, f) for f in made)}. Amend the finish, or the binder "
                "will hold a printing that does not exist."
            )
    return out


def normalise_items(
    items: Any, *, limit: int = MAX_ITEMS_PER_CALL, trusted: bool = False
) -> list[dict[str, Any]]:
    if not isinstance(items, list) or not items:
        raise CollectionError("invalid", "Give a non-empty list of cards.")
    if len(items) > limit:
        raise CollectionError(
            "invalid",
            f"This list has {len(items)} cards, and at most {limit} can be sent at a time. "
            "Send it in smaller parts.",
        )
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(items):
        if isinstance(raw, str):
            raw = {"name": raw}
        if not isinstance(raw, dict):
            raise CollectionError("invalid", f"Card {i + 1} must be an object.")
        card = raw.get("card") if isinstance(raw.get("card"), dict) else raw
        opts = _item_options(raw, i)
        sid = str(card.get("scryfall_id") or "").strip().lower()
        spec = {
            "name": _clean(card.get("name"), 200),
            "set": _clean(card.get("set") or card.get("set_code"), 10).lower(),
            "collector_number": _clean(card.get("collector_number"), 20),
            "scryfall_id": sid if _ID.fullmatch(sid) else "",
        }
        if not spec["name"] and not spec["scryfall_id"] and not (spec["set"] and spec["collector_number"]):
            raise CollectionError("invalid", f"Card {i + 1}: give a name, or a set and collector number.")
        if not spec["name"] and spec["scryfall_id"]:
            spec["name"] = "?"
        if trusted:
            cid = raw.get("card_id")
            if isinstance(cid, int) and not isinstance(cid, bool) and cid > 0:
                spec["card_id"] = cid
            spec["tag_ids"] = [t for t in raw.get("tag_ids") or [] if isinstance(t, int) and t > 0]
            spec["tag_names"] = [str(t) for t in raw.get("tags") or []] if spec["tag_ids"] else []
            price = raw.get("purchase_price")
            if isinstance(price, (int, float)) and not isinstance(price, bool):
                spec["purchase_price"] = float(price)
        out.append({**spec, **opts})
    return out


MAX_IMPORT_ROWS = 5_000
IMPORT_FORM_BYTES = 6_500_000
IMPORT_RESULT_TTL = 300.0
IMPORT_RESULTS_MAX = 2_000
QUOTED_CELL_CHARS = 20
REFUSAL_CHARS = 300
_IMPORT_COLUMNS = {
    "quantity": ("quantity", "count", "qty"),
    "name": ("name", "card name", "card"),
    "finish": ("finish", "modifier", "foil", "printing"),
    "condition": ("condition",),
    "set": ("edition code", "set code", "set", "edition"),
    "collector_number": ("collector number", "collector_number", "card number", "number"),
    "scryfall_id": ("scryfall id", "scryfall_id", "scryfall uuid"),
    "language": ("language", "lang"),
    "tags": ("tags", "tag", "labels", "label"),
    "price": ("price paid", "purchase price", "purchase_price", "price bought"),
}


_NORMAL_WORDS = {
    "",
    "normal",
    "nonfoil",
    "non foil",
    "no foil",
    "not foil",
    "regular",
    "none",
    "no",
    "false",
    "n",
    "0",
}
_FOIL_WORDS = {"f", "true", "yes", "y", "1"}
_FOIL = {"foil", "foiled"}
_WITHOUT = {"non", "not", "no", "without"}
_FOIL_KINDS = {
    "ampersand",
    "and",
    "chocobo",
    "cold",
    "compleat",
    "confetti",
    "cosmic",
    "cosmos",
    "double",
    "dragonscale",
    "embossed",
    "first",
    "fracture",
    "galaxy",
    "gilded",
    "glass",
    "gloss",
    "glossy",
    "halo",
    "ink",
    "invisible",
    "japan",
    "mana",
    "neon",
    "oil",
    "place",
    "rainbow",
    "raised",
    "ripple",
    "scroll",
    "sealed",
    "serialized",
    "shattered",
    "showcase",
    "silver",
    "singularity",
    "slick",
    "step",
    "surge",
    "textured",
    "thick",
    "track",
    "traditional",
}
_ENDS = {"foil", "foiled", "etched", "nonfoil"}


def finish_word(text: str) -> str | None:
    word = " ".join(re.sub(r"[\s_*-]+", " ", text.casefold()).split())
    if word in _NORMAL_WORDS:
        return "nonfoil"
    words = set(word.split())
    if "etched" in words and words & _WITHOUT and not words & _FOIL:
        return "nonfoil"
    if word == "e" or "etched" in words:
        return "etched"
    if words & _FOIL and words & _WITHOUT:
        return "nonfoil"
    if word in _FOIL_WORDS or (words & _FOIL and "normal" not in words):
        return "foil"
    return None


def _finishes(given: list[str]) -> tuple[str | None, str, list[str]]:
    filled = [g for g in given if g.strip()]
    read = {g: f for g in filled if (f := finish_word(g))}
    found = set(read.values())
    finish = next((f for f in ("etched", "foil", "nonfoil") if f in found), None)
    if not filled:
        return "nonfoil", "", []
    unread = "" if finish in ("foil", "etched") else next((g for g in filled if g not in read), "")
    return finish, unread, list(read) if "nonfoil" in found and len(found) > 1 else []


def _split_condition(text: str) -> tuple[str, str]:
    words = text.replace("_", " ").replace("-", " ").split()
    ends = len(words)
    while ends and words[ends - 1].casefold() in _ENDS:
        ends -= 1
    if ends < len(words):
        while ends and words[ends - 1].casefold() in _WITHOUT:
            ends -= 1
    if 0 < ends < len(words):
        return " ".join(words[:ends]), " ".join(words[ends:])
    return text, ""


_NOT_A_MARK = {"", "true", "yes", "y", "1", "none", "no", "false", "n", "0"}


def _mark(word: str) -> str | None:
    return None if word.strip().casefold() in _NOT_A_MARK else finish_word(word)


_TREATMENTS = {
    "alt art",
    "alternate art",
    "alternative art",
    "borderless",
    "extended art",
    "extendedart",
    "full art",
    "full art land",
    "full art lands",
    "fullart",
    "old border",
    "old frame",
    "retro frame",
    "showcase",
    "showcase frame",
    "textless",
}
_TREATMENT_WORDS = {w for t in _TREATMENTS for w in t.split()} | {"foils"}
_NO_KIND = {"a", "buy", "for", "i", "in", "my", "need", "the", "tin", "to", "trade", "want", "wanted", "wish"}


def _plain_words(category: str) -> list[str]:
    return re.sub(r"[\s/()_-]+", " ", category.casefold()).split()


def _names_foil(category: str) -> bool:
    words = _plain_words(category)
    marks = [w for w in words if w in _ENDS or w == "foils" or (w[-4:] == "foil" and w[:-4] in _FOIL_KINDS)]
    if not marks or set(words) & _NO_KIND or finish_word(" ".join(words)) == "nonfoil":
        return False
    return words[-1] in marks or set(words) <= _ENDS | _FOIL_KINDS | _TREATMENT_WORDS


def _names_treatment(category: str) -> bool:
    return " ".join(_plain_words(category)) in _TREATMENTS


_ROUND_FOIL = re.compile(
    r"(?im)\(((?=[^()\n]*(?:\b(?:foil|etched)|nonfoil)\b)[^()\n]{1,60})\)(?=(?:[ \t]*\[[^\]\n]*\])?[ \t\r]*$)"
)


def _round_foil(found: re.Match[str]) -> str:
    finish = _mark(found[1])
    return {"foil": "*F*", "etched": "*E*", "nonfoil": ""}.get(finish or "", found[0])


def _category_mark(word: str) -> str | None:
    words = set(re.split(r"[\s_-]+", word.strip().casefold()))
    known = _ENDS | _FOIL_KINDS | _WITHOUT | {"normal"}
    return _mark(word) if words <= known or len(word.strip()) == 1 else None


def _typed_mark(text: str) -> tuple[str, str, str] | None:
    whole = text.rstrip()
    body, end = whole[:-1], whole[-1:]
    at = body.rfind("*") if end == "*" else max(body.rfind("("), body.rfind("[")) if end in (")", "]") else -1
    word = body[at + 1 :]
    if not end or at < 0 or (end == "*" and not word) or ")" in word or "]" in word:
        return None
    return body[:at].rstrip(), word, whole[at:]


def typed_finish(text: str) -> tuple[str, str | None, str]:
    from .scan.service import _PRINTING, _SET_CODE

    finish: str | None = None
    unread = ""
    while found := _typed_mark(text):
        before, word, mark = found
        starred, listed = mark.startswith("*"), mark.startswith("[")
        if starred and word.strip().upper() == "CMDR":
            text = before
            continue
        read = _category_mark(word) if listed else _mark(word)
        if read is None:
            dropped = listed and (_PRINTING.search(before) or not _SET_CODE.match(word))
            if not (dropped or starred):
                break
            unread = unread or mark
        elif finish is None:
            finish = read
        text = before
    return text.strip(), finish, unread


COPIES_RANGE = "Copies must be a whole number from 1 to 9,999."


def _quoted(value: str) -> str:
    if len(value) > QUOTED_CELL_CHARS:
        value = value[:QUOTED_CELL_CHARS] + "…"
    return f"“{value}”"


def _separator(line: str) -> str:
    key, _equals, value = line.strip(' "\r\n').partition("=")
    value = value.strip(' "')
    if key.strip().casefold() != "sep" or not value:
        return ""
    return "\t" if value.casefold() in ("tab", "\\t") else value[0] if value[0] in ",;|\t" else ""


def parse_collection_import(text: str) -> list[dict[str, Any]]:
    text = text.lstrip("\ufeff")
    if not text.strip():
        raise CollectionError("invalid", "Paste or choose a CSV or a card list first.")
    if len(text) > 2_000_000:
        raise CollectionError("invalid", "That file is larger than 2 MB.")
    items: list[dict[str, Any]] = []
    told = _separator(text.lstrip()[:40].partition("\n")[0])
    reader = csv.reader(io.StringIO(text), delimiter=told or ",")
    first: list[str] = []
    try:
        for row in reader:
            if any(c.strip() for c in row):
                first = [c.strip().lower() for c in row]
                if not told or first[0].partition("=")[0].strip() != "sep":
                    break
    except csv.Error:
        pass
    is_csv = any(n in first for n in _IMPORT_COLUMNS["name"])
    if is_csv:
        _read_csv_rows(reader, first, items)
    else:
        from .decklist import DecklistError, parse_decklist

        try:
            parsed = parse_decklist(_ROUND_FOIL.sub(_round_foil, text.strip()))
        except DecklistError as exc:
            raise CollectionError("invalid", f"The list could not be read: {refusals.sentence(exc)}") from exc
        for c in parsed:
            marks = [_mark(c.finish), *(_category_mark(name) for name in c.categories)]
            set_code = c.set_code.lower()
            if set_code in ("foil", "etched") and not c.collector_number:
                marks.append(set_code)
                set_code = ""
            items.append(
                {
                    "name": c.name,
                    "set": set_code,
                    "collector_number": c.collector_number,
                    "quantity": c.quantity,
                    "finish": next((mark for mark in marks if mark), "nonfoil"),
                    "condition": "",
                }
            )
            if not any(marks) and (
                given := next((n for n in c.categories if _names_foil(n) or _names_treatment(n)), "")
            ):
                items[-1]["foil_category"] = given.strip()[:40]
    if not items:
        raise CollectionError("invalid", "No cards were found in that text.")
    if len(items) > MAX_IMPORT_ROWS:
        raise CollectionError(
            "invalid",
            f"That is {len(items):,} rows; an import adds at most {MAX_IMPORT_ROWS:,} at a time. Split the "
            "file and import the rest after.",
        )
    out = normalise_items(items, limit=MAX_IMPORT_ROWS)
    for item, raw in zip(out, items, strict=True):
        for key in (
            "line",
            "language_given",
            "condition_given",
            "finish_given",
            "finishes_given",
            "foil_category",
            "not_read",
        ):
            if key in raw:
                item[key] = raw[key]
    return out


def _read_csv_rows(reader: Any, first: list[str], items: list[dict[str, Any]]) -> None:
    keys: dict[str, int] = {}
    for key, names in _IMPORT_COLUMNS.items():
        for n in names:
            if n in first and key not in keys:
                keys[key] = first.index(n)
    finish_at = [first.index(n) for n in _IMPORT_COLUMNS["finish"] if n in first]
    if "name" not in keys:
        raise CollectionError("invalid", "The CSV needs a Name column.")

    def cell(row: list[str], key: str) -> str:
        i = keys.get(key)
        return _unguarded(row[i].strip()) if i is not None and i < len(row) else ""

    while True:
        n = reader.line_num + 1
        try:
            row = next(reader, None)
        except csv.Error as exc:
            raise CollectionError(
                "invalid",
                f"Line {n}: a cell is longer than {csv.field_size_limit():,} characters; "
                'check for a quotation mark (") that is not closed.',
            ) from exc
        if row is None:
            break
        if not any(c.strip() for c in row):
            continue
        name = cell(row, "name")
        if not name:
            raise CollectionError("invalid", f"Line {n}: no card name.")
        qty = cell(row, "quantity") or "1"
        if not qty.isascii() or not qty.isdigit():
            raise CollectionError("invalid", f"Line {n}: quantity {_quoted(qty)} is not a number.")
        if len(qty.lstrip("0")) > len(str(MAX_QUANTITY)) or not 1 <= int(qty) <= MAX_QUANTITY:
            raise CollectionError(
                "invalid", f"Line {n}: quantity {_quoted(qty)} is not from 1 to {MAX_QUANTITY:,}."
            )
        condition, named = _split_condition(cell(row, "condition").upper())
        given = [_unguarded(row[i].strip()) for i in finish_at if i < len(row)]
        finish, finish_raw, finishes = _finishes([*given, named.capitalize()])
        if condition == "D":
            condition = "DMG"
        condition = _CONDITIONS_TOGETHER.get(re.sub(r"[\s_-]+", "", condition), condition)
        items.append(
            {
                "name": name,
                "set": cell(row, "set").lower(),
                "collector_number": cell(row, "collector_number"),
                "scryfall_id": cell(row, "scryfall_id"),
                "quantity": int(qty),
                "finish": finish or "nonfoil",
                "condition": condition if condition in CONDITIONS else "NM",
                "language": _import_language(cell(row, "language")) or "EN",
                "line": n,
            }
        )
        if _import_language(cell(row, "language")) is None:
            items[-1]["language_given"] = cell(row, "language")[:40]
        if condition not in CONDITIONS:
            items[-1]["condition_given"] = cell(row, "condition")[:40]
        if finish_raw:
            items[-1]["finish_given"] = finish_raw[:40]
        if finishes:
            items[-1]["finishes_given"] = [f[:40] for f in finishes]
        if not_read := [key for key in ("tags", "price") if cell(row, key)]:
            items[-1]["not_read"] = not_read


def _import_language(value: str) -> str | None:
    code = value.strip().upper()
    if not code:
        return "EN"
    code = ARCHIDEKT_TO_LANGUAGE.get(code, code)
    if code in LANGUAGES:
        return code
    by_name = {name.casefold(): c for c, name in LANGUAGE_NAMES.items()}
    return by_name.get(value.strip().casefold())


def row_out(rec: dict[str, Any]) -> dict[str, Any]:
    card = rec.get("card") if isinstance(rec.get("card"), dict) else {}
    oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
    edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
    uid = str(card.get("uid") or "")
    types = printed_types([str(t) for t in (oracle.get("types") or []) if isinstance(t, str)])
    subtypes = [str(t) for t in (oracle.get("subTypes") or []) if isinstance(t, str)]
    type_line = " ".join(types) + (" — " + " ".join(subtypes) if subtypes else "")
    cmc = oracle.get("cmc")
    qty = rec.get("quantity")
    return {
        "id": rec.get("id"),
        "archidekt_card_id": card.get("id"),
        "name": str(oracle.get("name") or card.get("displayName") or ""),
        "quantity": qty if isinstance(qty, int) and not isinstance(qty, bool) else 0,
        "finish": _finish_of(rec.get("modifier")),
        "condition": condition_code(rec.get("condition")),
        "lang": language_code(rec.get("language")),
        "set": str(edition.get("editioncode") or "").lower(),
        "set_name": str(edition.get("editionname") or ""),
        "collector_number": str(card.get("collectorNumber") or ""),
        "rarity": str(card.get("rarity") or ""),
        "type_line": type_line.strip(),
        "oracle_text": _oracle_text(oracle),
        "power": _pt(oracle.get("power")),
        "toughness": _pt(oracle.get("toughness")),
        "loyalty": _pt(oracle.get("loyalty")),
        "faces": _faces(oracle),
        "mana_cost": str(oracle.get("manaCost") or ""),
        "mana_value": cmc if isinstance(cmc, (int, float)) and not isinstance(cmc, bool) else None,
        "color_identity": [str(c) for c in (oracle.get("colorIdentity") or []) if isinstance(c, str)],
        "scryfall_id": uid if _ID.fullmatch(uid) else "",
        "image_small": image_url(uid, "small"),
        "image": image_url(uid, "normal"),
        "tags": [str(t.get("name") if isinstance(t, dict) else t) for t in (rec.get("tags") or [])],
        "purchase_price": rec.get("purchasePrice"),
        "added_at": str(rec.get("createdAt") or ""),
    }


def front_name(name: str) -> str:
    return str(name or "").split(" // ")[0].strip()


def record_key(rec: dict[str, Any]) -> tuple[Any, str, str, str]:
    card = rec.get("card") if isinstance(rec.get("card"), dict) else {}
    return (
        card.get("id"),
        _finish_of(rec.get("modifier")),
        condition_code(rec.get("condition")) or "",
        language_code(rec.get("language")) or "EN",
    )


def in_flight(index: int, name: str, key: tuple[Any, ...], before: int, target: int) -> dict[str, Any]:
    return {"index": index, "name": name, "key": list(key), "before": before, "target": target}


def with_writes(
    rows: list[dict[str, Any]], noted: list[tuple[Any, dict[str, Any] | None, tuple[str, ...]]]
) -> list[dict[str, Any]]:
    held = {r.get("id"): r for r in rows}
    for rid, row, fields in noted:
        if row is None or int(row.get("quantity") or 0) <= 0:
            held.pop(rid, None)
        elif rid in held:
            held[rid] = merged_row(held[rid], row, fields)
        elif isinstance(rid, int):
            held[rid] = row
    return list(held.values())


def _may_have_landed(exc: CollectionError) -> bool:
    cause = exc.__cause__
    return exc.accepted or (isinstance(cause, (DeckError, ArchidektError)) and may_have_landed(cause))


LOOKS_FIRST = "Undo looks first and puts it back only if it is gone."


def unsure_words(sent: dict[str, Any]) -> str:
    where = "its count may have gone up" if sent["before"] else "it may be in your binder"
    return (
        f"“{sent['name']}” was being sent when it stopped, so {where} already; check before you add it again."
    )


def limit_words(exc: CollectionError) -> str:
    plan = busy_plan(exc)
    if plan is not None and plan.kind == "rate_limited":
        return area_text(plan.text, "binder")
    return refusals.sentence(exc) if exc.kind == "busy" else ""


def _refused(exc: CollectionError) -> bool:
    cause = exc.__cause__
    status = getattr(cause, "http_status", None) or getattr(cause, "status", None) or 0
    return getattr(cause, "kind", "") == "contract" and 400 <= int(status) < 500


class _Found:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self._ids: set[Any] = set()
        self.existing: dict[tuple[Any, str, str, str], dict[str, Any]] = {}
        self.names: set[str] = set()
        self.tried_whole = False
        self.whole = False
        self.stamp: int | None = None
        self.printings: dict[tuple[str, str, str, str], dict[str, Any]] = getattr(self, "printings", {})

    def take(self, results: Any) -> None:
        for rec in results if isinstance(results, list) else []:
            if not isinstance(rec, dict) or rec.get("id") in self._ids:
                continue
            self._ids.add(rec.get("id"))
            self.records.append(rec)
            self.existing[record_key(rec)] = rec


TAGS_READ_BY_NAME = 5
TAGS_UNREAD = (
    "Archidekt took the change, but your binder could not be read back to check the tags. Reload the page "
    "to see them."
)


def tags_missing(sent: dict[int, list[int]], seen: dict[int, list[int]]) -> set[int]:
    return {rid for rid, ids in sent.items() if rid not in seen or sorted(seen[rid]) != sorted(ids)}


class CollectionService:
    def __init__(self, decks: DeckService, scan: ScanService | None):
        self.decks = decks
        self.client = decks.client
        self.scan = scan
        self._first_pages: dict[str, dict[str, tuple[float, dict[str, Any]]]] = {}
        self.first_page_ttl = FIRST_PAGE_TTL
        self._writes: dict[str, int] = {}
        self.bulk_undos: dict[str, tuple[str, float, list[dict[str, Any]]]] = {}
        self._while_read: dict[str, list[list[tuple[Any, dict[str, Any] | None, tuple[str, ...]]]]] = {}
        self._whole: dict[str, tuple[float, list[dict[str, Any]], list[dict[str, Any]], bool]] = {}
        decks.write_hooks.append(self._on_write)
        self.binder = BinderStore(decks.db)

    def _on_write(self, sub: str, path: str) -> None:
        if not path or path.startswith("/collection"):
            self._first_pages.pop(sub, None)
            self._whole.pop(sub, None)
            self._writes[sub] = self._writes.get(sub, 0) + 1
            own = _own_writes.get()
            if own is not None:
                own.append(path)
        if path == BINDER_CLEARED:
            self.leave_undos(sub)

    def leave_undos(self, sub: str, rid: Any = None) -> None:
        for token, (owner, at, items) in list(self.bulk_undos.items()):
            if owner == sub:
                left = [i for i in items if "if_gone" not in i or rid not in (None, i["if_gone"])]
                self.bulk_undos[token] = (owner, at, left)

    def _wrote(
        self,
        sub: str,
        rid: Any,
        row: dict[str, Any] | None,
        fields: tuple[str, ...] = ("quantity",),
        *,
        new: bool = False,
    ) -> None:
        if row is None:
            self.binder.drop(sub, rid)
            self.leave_undos(sub, rid)
        else:
            self.binder.put(sub, row, named=fields)
        for noted in self._while_read.get(sub, []):
            noted.append((rid, dict(row) if row is not None else None, fields))
        if not isinstance(rid, int):
            return
        changed = {k: row[k] for k in fields if k in row} if row is not None else None

        def amend(held: Any) -> None:
            if not isinstance(held, dict):
                return
            got = held.get("got") if isinstance(held.get("got"), dict) else {}
            out = got.get("out") if isinstance(got.get("out"), dict) else {}
            whole = held.get("whole") if isinstance(held.get("whole"), dict) else {}
            hit = False
            for where in (got, out, whole):
                rows = where.get("rows")
                if not isinstance(rows, list):
                    continue
                mine = [r for r in rows if isinstance(r, dict) and r.get("id") == rid]
                for r in mine:
                    hit = True
                    if changed is None:
                        rows.remove(r)
                    else:
                        r.update(changed)
                        if r.get("price") is not None:
                            self.binder.with_prices([r])
                if mine and changed is None and where is got:
                    for k in ("total", "shown"):
                        if isinstance(got.get(k), int):
                            got[k] = max(0, got[k] - len(mine))
            added = held.get("added") if isinstance(held.get("added"), dict) else None
            if changed is None and not (added is not None and rid in added["ids"]):
                gone = held.setdefault("removed", [])
                if rid not in gone:
                    gone.append(rid)
            if added is not None and rid in added["ids"]:
                if changed is None:
                    added["ids"].remove(rid)
                    added["rows"].pop(str(rid), None)
                elif str(rid) in added["rows"]:
                    added["rows"][str(rid)].update(changed)
            elif new and row is not None and not hit:
                added = held.setdefault("added", {"ids": [], "rows": {}})
                added["ids"].append(rid)
                added["rows"][str(rid)] = {k: v for k, v in row.items() if k not in _ADD_ONLY}
                while len(added["rows"]) > HELD_ADDED_ROWS:
                    added["rows"].pop(next(iter(added["rows"])))
            if hit:
                held["amended"] = True

        self.decks.short_reads.amend_last(sub, "binder", amend)

    def _user_id(self, sub: str) -> str:
        link = self.decks.db.get_link(sub)
        if link is None:
            raise CollectionError("not_linked", refusals.not_linked(self.decks.settings.public_url))
        uid = link.get("archidekt_user_id")
        if not uid or not is_digits(str(uid)):
            raise CollectionError("not_linked", refusals.no_user_id(self.decks.settings.public_url))
        return str(uid)

    def _writes_on(self) -> None:
        try:
            self.decks._writes_switch()
        except DeckError as exc:
            raise CollectionError(exc.kind, str(exc)) from exc

    async def _run(self, sub: str, fn: Any, *, progress: dict[str, Any] | None = None) -> Any:
        try:
            out = await _writing(progress, self.decks._call(sub, fn))
        except (DeckError, ArchidektError) as exc:
            raise _wrap(exc) from exc
        if progress is not None:
            progress["sent_entries"] = int(progress.get("sent_entries") or 0) + 1
        return out

    async def page(
        self,
        sub: str,
        *,
        page: int = 1,
        q: str = "",
        sort: str = "added",
        page_size: int = PAGE_SIZE,
        descending: bool = True,
    ) -> dict[str, Any]:
        uid = self._user_id(sub)
        cacheable = page == 1 and not q and page_size == PAGE_SIZE and self.first_page_ttl > 0
        key = sort if descending else f"{sort}:asc"
        if cacheable and not reloading((id(self), sub, key)):
            hit = self._first_pages.get(sub, {}).get(key)
            if hit is not None and time.monotonic() - hit[0] < self.first_page_ttl:
                return {**hit[1], "rows": list(hit[1]["rows"])}
        order = "editionDate" if sort == "edition" else ""
        body = await self._run(
            sub,
            lambda token: self.client.collection_page(
                token, uid, page=page, page_size=page_size, card_name=q, order_by=order, descending=descending
            ),
        )
        records = [r for r in body["results"] if isinstance(r, dict)]
        rows = [row_out(r) for r in records]
        tags = collection_tags.tag_list(body)
        collection_tags.name_rows(rows, records, tags)
        self.binder.fill(sub, rows)
        count = body.get("count")
        total_pages = body.get("totalPages")
        out = {
            "rows": rows,
            "tags": tags,
            "count": count if isinstance(count, int) else len(rows),
            "page": body.get("page") if isinstance(body.get("page"), int) else page,
            "total_pages": total_pages if isinstance(total_pages, int) else 1,
            "has_next": bool(body.get("next")),
        }
        if cacheable:
            if len(self._first_pages) > 10_000:
                self._first_pages.clear()
            self._first_pages.setdefault(sub, {})[key] = (time.monotonic(), out)
            return {**out, "rows": list(rows)}
        return out

    async def _raw_rows(
        self, sub: str, *, max_pages: int, page_size: int = PAGE_SIZE, whole: bool = False
    ) -> list[dict[str, Any]]:
        uid = self._user_id(sub)
        rows: list[dict[str, Any]] = []
        page = 1
        while page <= max_pages:
            body = await self._run(
                sub,
                lambda token, page=page: self.client.collection_page(
                    token, uid, page=page, page_size=page_size
                ),
            )
            rows += [r for r in body["results"] if isinstance(r, dict)]
            if not body.get("next"):
                return rows
            page += 1
        if whole:
            raise CollectionError(
                "invalid",
                f"Your binder has more than {max_pages * page_size:,} entries, too many for one file, so "
                "no file was made.",
            )
        return rows

    async def all_rows(self, sub: str, *, max_pages: int = MAX_PAGES_FOR_EXPORT) -> list[dict[str, Any]]:
        size = collection_tags.WHOLE_PAGE_SIZE
        return [
            row_out(r) for r in await self._raw_rows(sub, max_pages=max_pages, page_size=size, whole=True)
        ]

    async def read_whole(self, sub: str) -> tuple[list[dict[str, Any]], bool]:
        noted: list[tuple[Any, dict[str, Any] | None, tuple[str, ...]]] = []
        reads = self._while_read.setdefault(sub, [])
        reads.append(noted)
        try:
            before = self._writes.get(sub, 0)
            rows, complete, steady, count = await self._read_all(sub)
            if steady and self._writes.get(sub, 0) != before:
                with contextlib.suppress(CollectionError):
                    now = await self._read_all(sub)
                    rows, complete, steady, count = now if now[2] else (rows, complete, True, count)
            seen: dict[Any, dict[str, Any]] = {}
            for _again in range(WHOLE_READ_AGAIN):
                seen.update((r.get("id"), r) for r in rows)
                if not steady and noted and len(with_writes(list(seen.values()), noted)) == count:
                    rows, steady = list(seen.values()), True
                if steady:
                    break
                ids = [r.get("id") for r in rows]
                rows, complete, steady, count = await self._read_all(sub)
                steady = steady or ids == [r.get("id") for r in rows]
            if not steady:
                raise CollectionError("unavailable", "Your binder changed each time it was read.")
        finally:
            self._while_read[sub] = [n for n in reads if n is not noted]
            if not self._while_read[sub]:
                del self._while_read[sub]
        return with_writes(rows, noted), complete

    async def fill_added(self, sub: str, added: int) -> None:
        for page in range(1, -(-added // WHOLE_READ_SIZE) + 1):
            if not self.binder.unfilled(sub):
                return
            out = await self.page(sub, page=page, page_size=WHOLE_READ_SIZE)
            if not out["has_next"]:
                return

    async def _read_all(self, sub: str) -> tuple[list[dict[str, Any]], bool, bool, int]:
        uid = self._user_id(sub)
        rows: list[dict[str, Any]] = []
        tags: list[dict[str, Any]] = []
        counts: list[int] = []
        first: list[Any] = []

        async def read(page: int) -> dict[str, Any]:
            body = await self._run(
                sub,
                lambda token: self.client.collection_page(token, uid, page=page, page_size=BINDER_PAGE_SIZE),
            )
            if isinstance(body.get("count"), int):
                counts.append(body["count"])
            return dict(body, results=[r for r in body["results"] if isinstance(r, dict)])

        for page in range(1, BINDER_READ_PAGES + 1):
            body = await read(page)
            if page == 1:
                tags = collection_tags.tag_list(body)
                first = [r.get("id") for r in body["results"]]
            got = [row_out(r) for r in body["results"]]
            collection_tags.name_rows(got, body["results"], tags)
            rows += got
            if not body.get("next"):
                again = first if page == 1 else [r.get("id") for r in (await read(1))["results"]]
                held = len({r.get("id") for r in rows})
                return rows, True, again == first and set(counts) <= {held}, counts[-1] if counts else held
        return rows, False, True, 0

    async def summary(self, sub: str) -> dict[str, Any]:
        out = await self.page(sub, page=1)
        totals: dict[str, Any] = {"rows": out["count"]}
        if out["total_pages"] <= 1:
            totals["cards"] = sum(int(r["quantity"]) for r in out["rows"])
        return totals

    async def tags(self, sub: str) -> list[dict[str, Any]]:
        return list((await self.page(sub))["tags"])

    async def whole(self, sub: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
        hit = self._whole.get(sub)
        fresh = hit is not None and time.monotonic() - hit[0] < WHOLE_TTL
        if hit is not None and fresh and not reloading((id(self), sub, "whole")):
            return hit[1], hit[2], hit[3]
        before = self._writes.get(sub, 0)
        try:
            records, tags, complete = await collection_tags.whole_records(self.decks, sub)
        except (DeckError, ArchidektError) as exc:
            raise _wrap(exc) from exc
        if len(self._whole) > 1_000:
            self._whole.clear()
        if self._writes.get(sub, 0) == before:
            self._whole[sub] = (time.monotonic(), records, tags, complete)
        return records, tags, complete

    async def tagged(
        self, sub: str, tag: str, *, q: str = "", offset: int = 0, limit: int = PAGE_SIZE
    ) -> dict[str, Any]:
        records, tags, complete = await self.whole(sub)
        want = next((t for t in tags if collection_tags.same_name(t["name"], tag)), None)
        if want is None:
            return {"rows": [], "total": 0, "complete": complete, "tags": tags, "known": False}
        by_id = {t["id"]: t for t in tags}
        needle = q.casefold()
        hits = []
        for rec in records:
            names = collection_tags.record_tag_names(rec, by_id)
            if not any(collection_tags.same_name(n, want["name"]) for n in names):
                continue
            row = row_out(rec)
            row["tags"] = names
            if needle and needle not in row["name"].casefold():
                continue
            hits.append(row)
        return {
            "rows": hits[offset : offset + limit],
            "total": len(hits),
            "complete": complete,
            "tags": tags,
            "known": True,
        }

    async def find_by_name(self, sub: str, name: str) -> list[dict[str, Any]]:
        want = _clean(name, 200).casefold()
        out = await self.page(sub, q=want[:80], page_size=200)
        return [r for r in out["rows"] if r["name"].casefold() == want]

    async def add(
        self,
        sub: str,
        items: Any,
        *,
        source: str,
        progress: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        on_item: Callable[[int], None] | None = None,
        retry: Callable[[CollectionError], Awaitable[bool]] | None = None,
        before_item: Callable[[], Awaitable[None]] | None = None,
        found: _Found | None = None,
        limit: int = MAX_ITEMS_PER_CALL,
        trusted: bool = False,
        first_index: int = 0,
        before_write: Callable[[dict[str, Any]], None] | None = None,
        skip_refused: bool = False,
    ) -> dict[str, Any]:
        self._writes_on()
        wanted = [
            (it, {k: it[k] for k in ("quantity", "finish", "condition", "language")})
            for it in normalise_items(items, limit=limit, trusted=trusted)
        ]
        self._user_id(sub)
        found = found if found is not None else _Found()
        out = result if result is not None else {}
        out.setdefault("added", [])
        out.setdefault("skipped", [])
        start = len(out["added"])
        for n, (spec, opts) in enumerate(wanted):
            index = first_index + n
            while True:
                if before_item is not None:
                    await before_item()
                try:
                    await self._add_one(sub, index, spec, opts, found, out, progress, before_write)
                    break
                except CollectionError as exc:
                    if skip_refused and exc.in_flight is None and not exc.whole_binder and _refused(exc):
                        out["skipped"].append(
                            {"input": spec, "status": "refused", "note": str(exc), "index": index}
                        )
                        break
                    if retry is not None and await retry(exc):
                        continue
                    raise
            if on_item is not None:
                on_item(n + 1)
        added = out["added"][start:]
        self.decks.db.audit(
            "collection_added",
            sub=sub,
            detail={"rows": len(added), "cards": sum(int(r["quantity"]) for r in added), "source": source},
        )
        return out

    async def _records_for(self, sub: str, name: str, found: _Found) -> None:
        uid = self._user_id(sub)
        if found.stamp is not None and found.stamp != self._writes.get(sub, 0):
            found.__init__()
        if found.stamp is None:
            found.stamp = self._writes.get(sub, 0)
        if found.whole:
            return
        if not found.tried_whole:
            found.tried_whole = True
            try:
                body = await self._run(
                    sub,
                    lambda token: self.client.collection_page(token, uid, page=1, page_size=WHOLE_READ_SIZE),
                )
            except CollectionError as exc:
                exc.whole_binder = True
                raise
            found.take(body["results"])
            if not body.get("next"):
                found.whole = True
                return
        key = front_name(name).casefold()
        if not key or key in found.names:
            return
        found.names.add(key)
        for page in range(1, FILTERED_PAGES + 1):
            body = await self._run(
                sub,
                lambda token, page=page: self.client.collection_page(
                    token, uid, page=page, page_size=WHOLE_READ_SIZE, card_name=front_name(name)[:80]
                ),
            )
            found.take(body["results"])
            if not body.get("next"):
                break

    async def _add_one(
        self,
        sub: str,
        index: int,
        spec: dict[str, Any],
        opts: dict[str, Any],
        found: _Found,
        out: dict[str, Any],
        progress: dict[str, Any] | None,
        before_write: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        ident = (spec["name"].casefold(), spec["set"], spec["collector_number"], spec["scryfall_id"])
        printing = found.printings.get(ident)
        if printing is None and spec.get("card_id"):
            printing = {
                "id": spec["card_id"],
                "name": spec["name"],
                "set_code": spec["set"],
                "collector_number": spec["collector_number"],
                "options": [],
            }
        if printing is None:
            try:
                printing = await self._run(
                    sub,
                    lambda token: self.client.resolve_card(
                        token,
                        spec["name"],
                        set_code=spec["set"] or None,
                        collector_number=spec["collector_number"] or None,
                        scryfall_id=spec["scryfall_id"] or None,
                    ),
                )
            except CollectionError as exc:
                if exc.kind in ("not_found", "invalid"):
                    out["skipped"].append(
                        {"input": spec, "status": "not_found", "note": str(exc), "index": index}
                    )
                    return
                raise
            if len(found.printings) < 5_000:
                found.printings[ident] = printing
        finish = opts["finish"]
        options = printing.get("options") or []
        if options and MODIFIERS[finish] not in options:
            finish = _finish_of(finish_modifier(options))
        async with self.decks.write_turn(sub, BINDER_TURN):
            await self._add_to_binder(
                sub, index, spec, opts, finish, printing, found, out, progress, before_write
            )

    async def _add_to_binder(
        self,
        sub: str,
        index: int,
        spec: dict[str, Any],
        opts: dict[str, Any],
        finish: str,
        printing: dict[str, Any],
        found: _Found,
        out: dict[str, Any],
        progress: dict[str, Any] | None,
        before_write: Callable[[dict[str, Any]], None] | None,
    ) -> None:
        await self._records_for(sub, str(printing.get("name") or spec["name"]), found)
        cond, lang = opts["condition"], opts["language"]
        keys = [(printing["id"], finish, c, lang) for c in ((cond,) if cond else ("NM", ""))]
        key = next((k for k in keys if k in found.existing), keys[0])
        have = found.existing.get(key)
        before = int(have.get("quantity") or 0) if have is not None else 0
        qty = min(MAX_QUANTITY, before + opts["quantity"]) if have is not None else opts["quantity"]
        card = in_flight(index, str(printing.get("name") or spec["name"]), key, before, qty)
        if before_write is not None:
            before_write(card)
        own: list[str] = []
        mark = _own_writes.set(own)
        try:
            rec = await self._write_one(sub, have, qty, printing, spec, opts, finish, progress)
        except CollectionError as exc:
            if progress is not None or not _may_have_landed(exc):
                raise
            try:
                landed = await self.read_back(sub, card)
            except Exception as again:
                exc.in_flight = card
                raise exc from again
            if landed is None:
                raise
            rec = (
                landed
                if isinstance(landed.get("card"), dict)
                else self._landed_stub(have, printing, spec, qty)
            )
        finally:
            _own_writes.reset(mark)
            found.stamp = (found.stamp or 0) + len(own)
        found.existing[record_key(rec)] = rec
        row = row_out(rec)
        if have is None:
            row["tags"] = list(spec.get("tag_names") or [])
        row["previous_quantity"] = before
        row["added_quantity"] = int(row["quantity"]) - before
        row["went_to"] = "existing" if have is not None else "new"
        row["index"] = index
        if have is not None and (lost := _own_left_out(spec, have)):
            row["not_back"] = lost
        if finish != opts["finish"]:
            row["asked_finish"] = opts["finish"]
        if spec["scryfall_id"] and not row.get("scryfall_id"):
            row["scryfall_id"] = spec["scryfall_id"]
            row["image_small"] = image_url(spec["scryfall_id"], "small")
            row["image"] = image_url(spec["scryfall_id"], "normal")
        self._wrote(sub, row.get("id"), row, new=have is None)
        out["added"].append(row)

    async def read_back(self, sub: str, card: dict[str, Any]) -> dict[str, Any] | None:
        return await settled(lambda: self._landed(sub, card), lambda rec: rec is None)

    async def _landed(self, sub: str, card: dict[str, Any]) -> dict[str, Any] | None:
        found = _Found()
        found.tried_whole = True
        await self._records_for(sub, str(card["name"]), found)
        key = tuple(card["key"])
        rec = found.existing.get(key)
        qty = int(rec.get("quantity") or 0) if rec is not None else 0
        if qty == int(card["before"]):
            return None
        return rec if rec is not None else {"quantity": card["target"]}

    def _landed_stub(
        self, have: dict[str, Any] | None, printing: dict[str, Any], spec: dict[str, Any], qty: int
    ) -> dict[str, Any]:
        if have is not None:
            return {**have, "quantity": qty}
        return {"quantity": qty, "card": self._card_stub(printing, spec, {})}

    async def _write_one(
        self,
        sub: str,
        have: dict[str, Any] | None,
        qty: int,
        printing: dict[str, Any],
        spec: dict[str, Any],
        opts: dict[str, Any],
        finish: str,
        progress: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if have is not None:
            written = await self._run(
                sub,
                lambda token: self.client.collection_set(token, have, quantity=qty),
                progress=progress,
            )
            return {**have, **written, "card": have.get("card")}
        written = await self._run(
            sub,
            lambda token: self.client.collection_add(
                token,
                printing["id"],
                opts["quantity"],
                modifier=MODIFIERS[finish],
                condition=opts["condition"] or "NM",
                language=opts["language"],
                tags=spec.get("tag_ids") or None,
                purchase_price=spec.get("purchase_price"),
            ),
            progress=progress,
        )
        return {
            "condition": opts["condition"] or "NM",
            "language": opts["language"],
            **written,
            "modifier": MODIFIERS[finish],
            "card": self._card_stub(printing, spec, written),
        }

    @staticmethod
    def _card_stub(printing: dict[str, Any], spec: dict[str, Any], rec: dict[str, Any]) -> dict[str, Any]:
        card = rec.get("card") if isinstance(rec.get("card"), dict) else {}
        return {
            **card,
            "id": card.get("id") or printing["id"],
            "uid": card.get("uid") or spec["scryfall_id"],
            "collectorNumber": card.get("collectorNumber") or printing.get("collector_number"),
            "edition": card.get("edition") or {"editioncode": printing.get("set_code") or ""},
            "oracleCard": card.get("oracleCard") or {"name": printing.get("name") or spec["name"]},
        }

    async def _record(self, sub: str, rid: int, name: str = "") -> dict[str, Any]:
        uid = self._user_id(sub)
        if name.strip():
            found = _Found()
            found.tried_whole = True
            await self._records_for(sub, name, found)
            for rec in found.records:
                if rec.get("id") == rid:
                    return rec
            raise CollectionError("not_found", "Your binder has no card with that ID.")
        page = 1
        while page <= 10:
            body = await self._run(
                sub, lambda token, page=page: self.client.collection_page(token, uid, page=page)
            )
            for rec in body["results"]:
                if isinstance(rec, dict) and rec.get("id") == rid:
                    return rec
            if not body.get("next"):
                break
            page += 1
        raise CollectionError("not_found", "Your binder has no card with that ID.")

    async def _write_known(
        self,
        sub: str,
        rec: dict[str, Any],
        name: str,
        fn: Any,
        landed: Callable[[dict[str, Any] | None], bool],
        progress: dict[str, Any] | None = None,
    ) -> Any:
        try:
            return await self._run(sub, fn, progress=progress)
        except CollectionError as exc:
            if progress is not None or not _may_have_landed(exc):
                raise
            who = name or str(row_out(rec)["name"])

            async def look() -> dict[str, Any] | None:
                try:
                    return await self._record(sub, rec["id"], who)
                except CollectionError as again:
                    if again.kind != "not_found":
                        raise
                    return None

            try:
                now = await settled(look, lambda r: not landed(r))
            except CollectionError as again:
                told = CollectionError(
                    "unavailable",
                    "Archidekt stopped answering, so this change may or may not be saved. Reload the page "
                    "to see what your binder holds before you try again.",
                )
                told.accepted = True
                raise told from again
            if not landed(now):
                raise
            return now

    async def set_quantity(
        self, sub: str, rid: int, quantity: int | None = None, *, delta: int = 0, name: str = ""
    ) -> dict[str, Any]:
        self._writes_on()
        async with self.decks.write_turn(sub, BINDER_TURN):
            rec = await self._record(sub, rid, name)
            if quantity is None:
                quantity = min(MAX_QUANTITY, int(rec.get("quantity") or 0) + delta)
            if quantity <= 0:
                try:
                    await self._write_known(
                        sub,
                        rec,
                        name,
                        lambda token: self.client.collection_delete(token, [rid]),
                        lambda r: r is None,
                    )
                except CollectionError as exc:
                    if _may_have_landed(exc):
                        exc.record = rec
                    raise
                self._wrote(sub, rid, None)
                self.decks.db.audit("collection_removed", sub=sub, detail={"id": rid})
                return {"row": None, "removed": await self.removed_out(sub, rec)}
            was = int(rec.get("quantity") or 0)
            out = await self._write_known(
                sub,
                rec,
                name,
                lambda token: self.client.collection_set(token, rec, quantity=quantity),
                lambda r: r is not None and int(r.get("quantity") or 0) != was,
            )
            row = row_out({**rec, **out, "card": rec.get("card")})
            self._wrote(sub, rid, row)
            return {"row": row}

    async def update(
        self,
        sub: str,
        rid: int,
        data: dict[str, Any],
        *,
        name: str = "",
        progress: dict[str, Any] | None = None,
        check_tags: bool = True,
    ) -> dict[str, Any]:
        self._writes_on()
        was = data.get("was")
        if was is not None:
            data = _pressed(data, was)
        async with self.decks.write_turn(sub, BINDER_TURN):
            rec = await self._record(sub, rid, name)
            tags: list[dict[str, Any]] = []
            tag_ids: list[int] | None = None
            if was is not None and "tags" in data:
                tags = await self.tags(sub)
                data["tags"] = _tags_pressed(
                    collection_tags.record_tag_names(rec, {int(t["id"]): t for t in tags if "id" in t}),
                    data["tags"],
                    was.get("tags"),
                )
            if "add_tags" in data and "tags" not in data:
                tags = await self.tags(sub)
                have = collection_tags.record_tag_names(rec, {int(t["id"]): t for t in tags if "id" in t})
                data = {**data, "tags": have + [n for n in data["add_tags"] if n not in have]}
            if "tags" in data:
                try:
                    names = collection_tags.clean_names(data["tags"])
                except DeckError as exc:
                    raise CollectionError("invalid", str(exc)) from exc
                tags = await self.tags(sub)
                tag_ids, missing = collection_tags.ids_for(names, tags)
                if missing:
                    raise CollectionError(
                        "not_found",
                        f"You have no binder tag called “{missing[0]}”. Make it first under Archidekt lists, "
                        "Binder tags.",
                    )
                if sorted(tag_ids) == sorted(collection_tags.record_tag_ids(rec)):
                    tag_ids = None
            opts = _item_options({k: v for k, v in data.items() if k in ("finish", "foil", "condition")}, 0)
            changes: dict[str, Any] = {}
            if "finish" in data or "foil" in data:
                if opts["finish"] != _finish_of(rec.get("modifier")):
                    await self._finish_listed(sub, rec, opts["finish"])
                changes["modifier"] = MODIFIERS[opts["finish"]]
            if "condition" in data:
                changes["condition"] = opts["condition"] or None
            if "language" in data or "lang" in data:
                changes["language"] = _language(data.get("language", data.get("lang")))
            if "purchase_price" in data:
                changes["purchasePrice"] = _price(data["purchase_price"])
            if tag_ids is not None:
                changes["tags"] = tag_ids
            if not changes:
                if "tags" in data or was is not None:
                    tags = tags or await self.tags(sub)
                    row = row_out(rec)
                    collection_tags.name_rows([row], [rec], tags)
                    return {"row": row}
                raise CollectionError(
                    "invalid", "Nothing to change: give finish, condition, language or price."
                )
            if not tags and rec.get("tags"):
                tags = await self.tags(sub)

            def kept(r: dict[str, Any], k: str) -> Any:
                if k == "purchasePrice":
                    return _price(r.get(k))
                if k == "condition":
                    return condition_code(r.get(k)) or None
                if k == "language":
                    return language_code(r.get(k))
                return sorted(collection_tags.record_tag_ids(r)) if k == "tags" else r.get(k)

            asked = {k: sorted(v) if k == "tags" else v for k, v in changes.items()}
            out = await self._write_known(
                sub,
                rec,
                name,
                lambda token: self.client.collection_set(token, rec, **changes),
                lambda r: r is not None and all(kept(r, k) == v for k, v in asked.items()),
                progress,
            )
            merged = {**rec, **out, "card": rec.get("card")}
            unread = False
            if tag_ids is not None:
                merged["tags"] = tag_ids
                if check_tags:
                    try:
                        seen, _whole = await self._tags_seen(
                            sub, {rid: tag_ids}, {rid: name or row_out(rec)["name"]}
                        )
                        merged["tags"] = seen.get(rid, [])
                    except CollectionError:
                        unread = True
            row = row_out(merged)
            collection_tags.name_rows([row], [merged], tags)
            self._wrote(sub, rid, row, ("finish", "condition", "lang", "purchase_price", "tags"))
            wrong = [k for k, want in asked.items() if kept(merged if k == "tags" else out, k) != want]
            later = tag_ids is not None and not check_tags
            self.decks.db.audit(
                "collection_updated",
                sub=sub,
                detail={
                    "id": rid,
                    "fields": sorted(changes),
                    "verified": None if later and not wrong else not wrong and not unread,
                },
            )
            if unread or wrong:
                told = CollectionError(
                    "unavailable",
                    TAGS_UNREAD
                    if not wrong
                    else "Archidekt accepted the change but answered with other values for: "
                    + ", ".join(CHANGE_WORDS.get(k, k) for k in wrong)
                    + ".",
                )
                told.accepted = True
                raise told
            if later:
                return {"row": row, "wrong": wrong, "sent_tags": tag_ids}
            return {"row": row, "wrong": wrong}

    async def _finish_listed(self, sub: str, rec: dict[str, Any], finish: str) -> None:
        card = rec.get("card") if isinstance(rec.get("card"), dict) else {}
        options = card.get("options")
        row = row_out(rec)
        if not isinstance(options, list):
            try:
                found = await self._run(
                    sub,
                    lambda token: self.client.resolve_card(
                        token,
                        row["name"],
                        set_code=row["set"] or None,
                        collector_number=row["collector_number"] or None,
                        scryfall_id=row["scryfall_id"] or None,
                    ),
                )
            except CollectionError as exc:
                if exc.kind not in ("not_found", "invalid"):
                    raise
                return
            options = found.get("options") if found.get("id") == card.get("id") else None
        if options and MODIFIERS[finish] not in options:
            has = ", ".join(str(o) for o in options)
            raise CollectionError(
                "invalid",
                f"Archidekt does not list this printing of “{row['name']}” in {MODIFIERS[finish]}, only in "
                f"{has}. Nothing was changed.",
            )

    async def _tags_seen(
        self, sub: str, sent: dict[int, list[int]], names: dict[int, str]
    ) -> tuple[dict[int, list[int]], bool]:
        uid = self._user_id(sub)

        async def look() -> tuple[dict[int, list[int]], bool]:
            seen: dict[int, list[int]] = {}
            if len(sent) <= TAGS_READ_BY_NAME:
                for rid in sent:
                    try:
                        rec = await self._record(sub, rid, names[rid])
                    except CollectionError as exc:
                        if exc.kind != "not_found":
                            raise
                        continue
                    seen[rid] = collection_tags.record_tag_ids(rec)
                return seen, True
            for page in range(1, collection_tags.WHOLE_PAGES + 1):
                body = await self._run(
                    sub,
                    lambda token, page=page: self.client.collection_page(
                        token, uid, page=page, page_size=collection_tags.WHOLE_PAGE_SIZE
                    ),
                )
                for rec in body["results"]:
                    if isinstance(rec, dict) and rec.get("id") in sent:
                        seen[rec["id"]] = collection_tags.record_tag_ids(rec)
                if len(seen) == len(sent) or not body.get("next"):
                    return seen, True
            return seen, False

        def off(got: tuple[dict[int, list[int]], bool]) -> set[int]:
            seen, whole = got
            return tags_missing(sent if whole else {rid: sent[rid] for rid in seen}, seen)

        return await settled(look, off)

    async def put_tag_back(self, sub: str, tag: str, entries: list[tuple[int, str]]) -> list[tuple[int, str]]:
        left: list[tuple[int, str]] = []
        until = time.monotonic() + PUT_BACK_SECONDS
        for n, (rid, name) in enumerate(entries):
            if n >= MAX_BULK_ROWS or (n and time.monotonic() >= until):
                return left + entries[n:]
            try:
                await self.update(sub, rid, {"add_tags": [tag]}, name=name, check_tags=False)
            except CollectionError as exc:
                if exc.kind in STOP_KINDS:
                    return left + entries[n:]
                if exc.kind != "not_found":
                    left.append((rid, name))
        return left

    async def check_tags(
        self, sub: str, sent: dict[int, list[int]], rows: dict[int, dict[str, Any]]
    ) -> tuple[set[int], set[int]]:
        if not sent:
            return set(), set()
        seen, whole = await self._tags_seen(sub, sent, {rid: str(rows[rid]["name"]) for rid in sent})
        unread = set() if whole else sent.keys() - seen.keys()
        off = tags_missing(sent, seen) - unread
        if off:
            tags = await self.tags(sub)
            for rid in off:
                collection_tags.name_rows([rows[rid]], [{"tags": seen.get(rid, [])}], tags)
                self._wrote(sub, rid, rows[rid], ("tags",))
        return off, unread

    async def remove(
        self,
        sub: str,
        rid: int,
        quantity: int | None = None,
        *,
        progress: dict[str, Any] | None = None,
        name: str = "",
        seen: int | None = None,
    ) -> dict[str, Any]:
        self._writes_on()
        async with self.decks.write_turn(sub, BINDER_TURN):
            rec = await self._record(sub, rid, name)
            have = int(rec.get("quantity") or 0)
            if seen is not None and seen != have:
                row = row_out(rec)
                self._wrote(sub, rid, row)
                told = CollectionError(
                    "changed",
                    f"Your binder holds {have} {'copy' if have == 1 else 'copies'} of {row['name']} now, not "
                    f"{seen}, so nothing was removed. Press Remove again to take all of them out.",
                )
                told.quantity = have
                raise told
            if quantity is None or quantity >= have:
                try:
                    await self._write_known(
                        sub,
                        rec,
                        name,
                        lambda token: self.client.collection_delete(token, [rid]),
                        lambda r: r is None,
                        progress,
                    )
                except CollectionError as exc:
                    if _may_have_landed(exc):
                        exc.record = rec
                    raise
                self._wrote(sub, rid, None)
                left = None
            else:
                out = await self._write_known(
                    sub,
                    rec,
                    name,
                    lambda token: self.client.collection_set(token, rec, quantity=have - max(1, quantity)),
                    lambda r: r is not None and int(r.get("quantity") or 0) != have,
                    progress,
                )
                left = row_out({**rec, **out, "card": rec.get("card")})
                self._wrote(sub, rid, left)
            self.decks.db.audit("collection_removed", sub=sub, detail={"id": rid, "quantity": quantity})
            return {"removed": await self.removed_out(sub, rec), "row": left}

    async def removed_out(self, sub: str, rec: dict[str, Any]) -> dict[str, Any]:
        row = row_out(rec)
        if rec.get("tags"):
            try:
                collection_tags.name_rows([row], [rec], await self.tags(sub))
            except (CollectionError, DeckError):
                row["tags"] = []
                row["tags_unread"] = True
        return row

    async def export_csv(self, sub: str) -> str:
        records = await self._raw_rows(
            sub, max_pages=MAX_PAGES_FOR_EXPORT, page_size=collection_tags.WHOLE_PAGE_SIZE, whole=True
        )
        rows = [row_out(r) for r in records]
        if any(r.get("tags") for r in records):
            collection_tags.name_rows(rows, records, await self.tags(sub))
        return binder_csv(rows)


_FORMULA_SIGNS = ("=", "+", "-", "@", "\t", "\r")


def _guarded(value: str) -> str:
    return "'" + value if value.lstrip("'").startswith(_FORMULA_SIGNS) else value


def _unguarded(value: str) -> str:
    marked = value.startswith("'") and value.lstrip("'").startswith(_FORMULA_SIGNS)
    return value[1:] if marked else value


def binder_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([column for column, _kind in EXPORT_COLUMN_TYPES])
    for r in rows:
        finish = str(r.get("finish") or "nonfoil")
        condition = str(r.get("condition") or "")
        lang = str(r.get("lang") or r.get("language") or "EN")
        price = r.get("purchase_price")
        w.writerow(
            [
                int(r.get("quantity") or 0),
                _guarded(str(r.get("name") or "")),
                MODIFIERS.get(finish, "Normal"),
                _guarded(ARCHIDEKT_CONDITION.get(condition, condition)),
                _guarded(LANGUAGE_TO_ARCHIDEKT.get(lang, lang)),
                _guarded(str(r.get("set") or "").upper()),
                _guarded(str(r.get("set_name") or "")),
                _guarded(str(r.get("collector_number") or "")),
                str(r.get("scryfall_id") or ""),
                str(r.get("added_at") or "")[:10],
                _guarded(",".join(str(t) for t in r.get("tags") or [])),
                f"{float(price):.2f}" if _is_amount(price) else "",
            ]
        )
    return out.getvalue()


def _is_amount(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _item_options(raw: dict[str, Any], i: int) -> dict[str, Any]:
    qty = raw.get("quantity", 1)
    if isinstance(qty, str) and is_digits(qty.strip()):
        qty = int(qty)
    if not isinstance(qty, int) or isinstance(qty, bool) or qty < 1 or qty > MAX_QUANTITY:
        raise CollectionError(
            "invalid", f"Card {i + 1}: quantity must be a whole number from 1 to {MAX_QUANTITY}."
        )
    finish = _clean(raw.get("finish"), 10).lower()
    if not finish:
        finish = "foil" if raw.get("foil") is True else "nonfoil"
    if finish == "normal":
        finish = "nonfoil"
    if finish not in FINISHES:
        raise CollectionError("invalid", f"Card {i + 1}: finish must be one of {', '.join(FINISHES)}.")
    condition = _clean(raw.get("condition"), 4).upper()
    if condition == "D":
        condition = "DMG"
    if condition not in CONDITIONS:
        raise CollectionError(
            "invalid", f"Card {i + 1}: condition must be one of NM, LP, MP, HP, DMG or empty."
        )
    language = _clean(raw.get("language"), 3).upper() or "EN"
    language = ARCHIDEKT_TO_LANGUAGE.get(language, language)
    if language not in LANGUAGES:
        raise CollectionError(
            "invalid", f"Card {i + 1}: language must be one of " + ", ".join(LANGUAGES) + "."
        )
    return {"quantity": qty, "finish": finish, "condition": condition, "language": language}


LANGUAGES = ("EN", "ES", "FR", "DE", "IT", "PT", "JA", "KO", "RU", "ZHS", "ZHT")
LANGUAGE_TO_ARCHIDEKT = {"JA": "JP", "KO": "KR", "ES": "SP", "ZHS": "CS", "ZHT": "CT"}
ARCHIDEKT_TO_LANGUAGE = {v: k for k, v in LANGUAGE_TO_ARCHIDEKT.items()}
LANGUAGE_NAMES = {
    "EN": "English",
    "ES": "Spanish",
    "FR": "French",
    "DE": "German",
    "IT": "Italian",
    "PT": "Portuguese",
    "JA": "Japanese",
    "KO": "Korean",
    "RU": "Russian",
    "ZHS": "Chinese (Simplified)",
    "ZHT": "Chinese (Traditional)",
}
OTHER_LANGUAGE_NAMES = {
    "PH": "Phyrexian",
    "HE": "Hebrew",
    "LA": "Latin",
    "AR": "Arabic",
    "SA": "Sanskrit",
    "GRC": "Ancient Greek",
}
ARCHIDEKT_CONDITION = {"DMG": "D"}
EXPORT_COLUMN_TYPES = (
    ("Quantity", "Quantity"),
    ("Name", "Card name"),
    ("Finish", "Foil/Variant"),
    ("Condition", "Condition"),
    ("Language", "Language"),
    ("Edition Code", "Edition code"),
    ("Edition Name", "Edition name"),
    ("Collector Number", "Collector number"),
    ("Scryfall ID", "Scryfall ID"),
    ("Date Added", "Ignore"),
    ("Tags", "Labels (CSV)"),
    ("Price Paid", "Purchase Price"),
)


def _language_name(code: str) -> str:
    code = code.strip()
    return LANGUAGE_NAMES.get(code.upper()) or OTHER_LANGUAGE_NAMES.get(code.upper()) or code


def import_result(items: list[dict[str, Any]], out: dict[str, Any]) -> dict[str, Any]:

    def where(i: int) -> str:
        item = items[i] if 0 <= i < len(items) else {}
        return f"line {item['line']}" if isinstance(item.get("line"), int) else f"row {i + 1}"

    def name(i: int) -> str:
        return str(items[i].get("name") or "?") if 0 <= i < len(items) else "?"

    skipped = [s for s in out.get("skipped") or [] if isinstance(s.get("index"), int)]
    missing = sorted({int(s["index"]) for s in skipped})
    refused = {int(s["index"]) for s in skipped if s.get("status") == "refused"}
    kept: dict[str, list[dict[str, str]]] = {}
    for i, item in enumerate(items):
        if item.get("language_given") and i not in missing:
            lang = _language_name(str(item["language_given"]))
            kept.setdefault(lang, []).append({"where": where(i), "name": name(i)})
    near_mint: dict[str, list[dict[str, str]]] = {}
    for i, item in enumerate(items):
        if item.get("condition_given") and i not in missing:
            given = str(item["condition_given"]).strip()
            near_mint.setdefault(given, []).append({"where": where(i), "name": name(i)})
    normal: dict[str, list[dict[str, str]]] = {}
    for i, item in enumerate(items):
        if item.get("finish_given") and i not in missing:
            given = str(item["finish_given"]).strip()
            normal.setdefault(given, []).append({"where": where(i), "name": name(i)})
    several: dict[str, list[dict[str, str]]] = {}
    for i, item in enumerate(items):
        if item.get("finishes_given") and i not in missing:
            said = f"{MODIFIERS[item['finish']]}\n" + " and ".join(f"“{f}”" for f in item["finishes_given"])
            several.setdefault(said, []).append({"where": where(i), "name": name(i)})
    categories: dict[str, list[dict[str, str]]] = {}
    for i, item in enumerate(items):
        if item.get("foil_category") and i not in missing:
            categories.setdefault(str(item["foil_category"]), []).append({"where": where(i), "name": name(i)})
    joined = [
        {"where": where(int(a["index"])), "name": name(int(a["index"]))}
        for a in out.get("added") or []
        if a.get("went_to") == "existing" and isinstance(a.get("index"), int)
    ]
    unread = [set(item.get("not_read") or ()) for i, item in enumerate(items) if i not in missing]
    return {
        "not_read": {key: n for key in ("tags", "price") if (n := sum(key in u for u in unread))},
        "not_read_lines": sum(bool(u) for u in unread),
        "cards": sum(int(it.get("quantity") or 0) for i, it in enumerate(items) if i not in missing),
        "added": bool(out.get("added")),
        "kept": [{"language": k, "rows": v} for k, v in kept.items()],
        "kept_condition": [{"condition": k, "rows": v} for k, v in near_mint.items()],
        "kept_finish": [{"finish": k, "rows": v} for k, v in normal.items()],
        "foil_categories": [{"category": k, "rows": v} for k, v in categories.items()],
        "two_finishes": [
            {"finish": k.split("\n")[0], "given": k.split("\n")[1], "rows": v} for k, v in several.items()
        ],
        "joined": joined,
        "finishes": {
            asked: [
                {"where": where(int(a["index"])), "name": name(int(a["index"]))}
                for a in out.get("added") or []
                if a.get("asked_finish") == asked and isinstance(a.get("index"), int)
            ]
            for asked in FINISHES
        },
        "not_back": [
            {"where": where(int(a["index"])), "name": name(int(a["index"]))}
            for a in out.get("added") or []
            if a.get("not_back") and isinstance(a.get("index"), int)
        ],
        "missing": [{"where": where(i), "name": name(i)} for i in missing if i not in refused],
        "missing_csv": left_out_csv(items, [i for i in missing if i not in refused]),
        "refused_rows": [{"where": where(i), "name": name(i)} for i in sorted(refused)],
        "refused_csv": left_out_csv(items, sorted(refused)),
    }


class LeftOutFiles:
    def __init__(self) -> None:
        self._files: dict[str, tuple[str, float, str]] = {}

    def keep(self, sub: str, text: str) -> str:
        now = time.monotonic()
        late = [k for k, (_, t, _) in self._files.items() if now - t > LEFT_OUT_TTL]
        own = [k for k, (who, _, _) in self._files.items() if who == sub and k not in late]
        for k in late + own[: max(0, len(own) - LEFT_OUT_FILES_EACH + 1)]:
            self._files.pop(k)
        while len(self._files) >= LEFT_OUT_FILES_MAX:
            self._files.pop(next(iter(self._files)))
        token = secrets.token_urlsafe(12)
        self._files[token] = (sub, now, text)
        return f"/collection/not-imported/{token}.csv"

    def read(self, sub: str, token: str) -> str | None:
        who, kept_at, text = self._files.get(token, ("", 0.0, ""))
        return text if who == sub and time.monotonic() - kept_at <= LEFT_OUT_TTL else None


def left_out_csv(items: list[dict[str, Any]], left_out: list[int]) -> str:
    if len(left_out) <= LEFT_OUT_SHOWN:
        return ""
    out = io.StringIO()
    w = csv.writer(out)
    columns = ("Quantity", "Name", "Finish", "Condition", "Language", "Edition Code", "Collector Number")
    w.writerow([*columns, "Scryfall ID", "Line"])
    for i in left_out:
        item = items[i] if 0 <= i < len(items) else {}
        condition = str(item.get("condition") or "")
        lang = str(item.get("language") or "EN")
        w.writerow(
            [
                int(item.get("quantity") or 1),
                _guarded(str(item.get("name") or "")),
                _guarded(
                    str(item.get("finish_given") or "")
                    or MODIFIERS.get(str(item.get("finish") or "nonfoil"), "Normal")
                ),
                _guarded(ARCHIDEKT_CONDITION.get(condition, condition)),
                _guarded(LANGUAGE_TO_ARCHIDEKT.get(lang, lang)),
                _guarded(str(item.get("set") or "").upper()),
                _guarded(str(item.get("collector_number") or "")),
                _guarded(str(item.get("scryfall_id") or "")),
                item.get("line") if isinstance(item.get("line"), int) else i + 1,
            ]
        )
    return out.getvalue()


def import_result_html(result: dict[str, Any], keep_file: Callable[[str], str] | None = None) -> str:
    if result.get("refused"):
        reason = str(result["refused"]).strip().rstrip(".")
        if reason[1:2].islower():
            reason = reason[:1].lower() + reason[1:]
        return f"<p class='notice error'>{_esc(f'Nothing was imported: {reason}.')}</p>"

    def rows(entries: list[dict[str, str]], extra: str = "") -> str:
        return ", ".join(f"{e['where']} ({e['name']}{(', ' + e[extra]) if extra else ''})" for e in entries)

    notes: list[str] = []
    for group in result.get("kept") or []:
        lang = group["language"]
        said = lang if lang in OTHER_LANGUAGE_NAMES.values() else f"“{lang}”"
        notes.append(
            f"Kept as English, because {said} is not a language Archidekt stores for collection cards: "
            f"{rows(group['rows'])}."
        )
    for group in result.get("kept_condition") or []:
        notes.append(
            f"Kept as Near Mint, because “{group['condition']}” is not a condition Archidekt stores for "
            f"collection cards: {rows(group['rows'])}."
        )
    for group in result.get("kept_finish") or []:
        notes.append(
            f"Kept as Normal, because “{group['finish']}” is not a finish Archidekt stores for "
            f"collection cards: {rows(group['rows'])}."
        )
    for group in result.get("foil_categories") or []:
        instead = (
            "To choose the printing, add its set and number."
            if _names_treatment(group["category"])
            else "For a finish, use round brackets."
        )
        notes.append(
            f"Added as Normal, because “{group['category']}” in square brackets was read as a category: "
            f"{rows(group['rows'])}. {instead}"
        )
    for group in result.get("two_finishes") or []:
        notes.append(
            f"Added as {group['finish']}, because the file gives more than one finish, {group['given']}: "
            f"{rows(group['rows'])}."
        )
    joined = result.get("joined") or []
    if joined:
        notes.append(
            f"Added to {'an entry' if len(joined) == 1 else 'entries'} you already had, with the same "
            f"printing, finish, condition and language: {rows(joined)}."
        )
    for asked, changed in (result.get("finishes") or {}).items():
        if changed:
            notes.append(finish_text(asked, rows(changed)))
    if result.get("not_back"):
        notes.append(not_back_text(rows(result["not_back"])))
    if result.get("not_read"):
        notes.append(not_read_text(set(result["not_read"]), int(result["not_read_lines"])))
    items = [f"<li>{_esc(n)}</li>" for n in notes]
    for lead, key, file in (
        ("Not found, so not imported", "missing", "missing_csv"),
        ("Not imported, because Archidekt did not take them", "refused_rows", "refused_csv"),
    ):
        left_out = result.get(key) or []
        if not left_out:
            continue
        said, link = f"{lead}: {rows(left_out)}.", ""
        if keep_file is not None and result.get(file):
            more = len(left_out) - LEFT_OUT_SHOWN
            said = f"{lead}: {rows(left_out[:LEFT_OUT_SHOWN])} and {more:,} more."
            link = (
                f" <a class='tlink' href='{_esc(keep_file(result[file]))}' download>"
                f"Download all {len(left_out):,} as CSV</a>"
            )
        items.append(f"<li>{_esc(said)}{link}</li>")
    restore = bool(result.get("restore"))
    if result.get("stopped"):
        n = int(result.get("cards") or 0)
        where = "entry" if restore else "line"
        lead = (
            f"{'Put back' if restore else 'Imported'} {n:,} {'card' if n == 1 else 'cards'}, then the "
            f"{'restore' if restore else 'import'} stopped at {where} "
            f"{int(result.get('stopped_at') or 0):,} of {int(result.get('of') or 0):,}: "
            f"{str(result['stopped']).rstrip('.')}. Nothing after that {where} was added"
            + ("." if restore else "; import the rest of the list again.")
        )
        if result.get("unsure"):
            lead += (
                f" “{result['unsure']}” of that {where} was being sent when it stopped, so it may be in your "
                "binder already: look for it there before you add it again."
            )
        cls = "error"
    elif result.get("added"):
        n = int(result.get("cards") or 0)
        lead = (
            f"Put {n:,} {'card' if n == 1 else 'cards'} back into your binder."
            if restore
            else f"Imported {n:,} {'card' if n == 1 else 'cards'} into your binder."
        )
        cls = "ok"
    else:
        lead = "Nothing was imported" + (
            "." if result.get("refused_rows") else ": no card in the list was found."
        )
        cls = "error"
    return (
        f"<div class='notice {cls} importres' role='status'><p>{_esc(lead)}</p>"
        + (f"<ul>{''.join(items)}</ul>" if items else "")
        + "</div>"
    )


def export_help_html() -> str:
    rows = "".join(
        f"<tr><th scope='row'>{_esc(col)}</th><td>{_esc(kind)}</td></tr>" for col, kind in EXPORT_COLUMN_TYPES
    )
    return (
        f"<details class='csvhelp'><summary class='fold-btn'>"
        "<span class='t'>Importing the CSV on archidekt.com: column types</span></summary>"
        "<section class='panel'>"
        "<p>Archidekt does not read the column names. When you import the file on archidekt.com, pick "
        "each column's type as below and leave <strong>Skip first line</strong> on.</p>"
        "<div class='tbl'><table><thead><tr><th scope='col'>Column in this file</th>"
        "<th scope='col'>Type to pick on archidekt.com</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div>"
        "<p class='muted small'>The file writes Condition and Language in Archidekt's own codes. "
        "Condition: NM Near Mint, LP Lightly Played, MP Moderately Played, HP Heavily Played and "
        "D Damaged. Language: EN English, DE German, FR French, IT Italian, PT Portuguese, "
        "RU Russian, JP Japanese, KR Korean, SP Spanish, CS Chinese (Simplified) and "
        "CT Chinese (Traditional).</p>"
        "<p class='muted small'>Archidekt puts on only the tags it already has. Make the others first, or "
        "the card comes in without them. Its page lists each tag it did not find.</p></section></details>"
    )


MAX_PRICE = 99999.0


CHANGE_WORDS = {"modifier": "finish", "purchasePrice": "price paid"}


def _language(value: Any) -> str:
    code = _clean(value, 3).upper()
    if code not in LANGUAGES:
        raise CollectionError("invalid", "language must be one of " + ", ".join(LANGUAGES) + ".")
    return code


def _price(value: Any) -> float | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        price = round(float(str(value).strip().lstrip("$").replace(",", ".")), 2)
    except ValueError as exc:
        raise CollectionError("invalid", "Price paid must be a number.") from exc
    if price < 0 or price > MAX_PRICE or price != price:
        raise CollectionError("invalid", f"Price paid must be between 0 and {int(MAX_PRICE)}.")
    return price


_STATUS = {
    "invalid": 400,
    "still_there": 409,
    "not_found": 404,
    "not_linked": 409,
    "auth": 409,
    "forbidden": 403,
    "writes_disabled": 403,
    "unavailable": 503,
    "rate_limited": 503,
    "busy": 429,
}


def _fail(exc: CollectionError, **extra: Any) -> JSONResponse:
    return JSONResponse(
        {
            "ok": False,
            "error": "accepted" if exc.accepted else exc.kind,
            "message": str(exc),
            **({"busy_text": said} if (said := limit_words(exc)) else {}),
            **({"may_have_changed": True} if exc.in_flight is not None else {}),
            **extra,
        },
        _STATUS.get(exc.kind, 400),
        headers=NO_STORE,
    )


def _finish_label(f: str) -> str:
    return {"foil": "Foil", "etched": "Etched"}.get(f, "")


def _rid(value: Any) -> int:
    s = str(value or "").strip()
    if not is_digits(s) or len(s) > 12:
        raise CollectionError("invalid", "That is not a collection record ID.")
    return int(s)


SHOWN = 24
DIRECTION_WORDS = {"desc": "newest set first", "asc": "oldest set first"}
PRICE_WORDS = {"desc": "highest first", "asc": "lowest first"}
CONDITION_WORDS = {
    "NM": "Near Mint",
    "LP": "Lightly Played",
    "MP": "Moderately Played",
    "HP": "Heavily Played",
    "DMG": "Damaged",
}
CONDITION_LABELS = {"": "Not set", **CONDITION_WORDS}
PURPOSE = "The cards you own (your Archidekt collection)."
TABLE_COLS = "minmax(0,1fr) 9rem 5.5rem 10.5rem 6.5rem 7.5rem 8.5rem var(--ctl)"
TABLE_MD = "minmax(0,1fr) max-content var(--ctl)"
TABLE_COLS_NO_PRICE = "minmax(0,1fr) 9rem 5.5rem 10.5rem 6.5rem 8.5rem var(--ctl)"
TABLE_SM = "minmax(0,1fr) var(--ctl)"
ARCHIDEKT_COLLECTION = "https://archidekt.com/collection/v2/"


def _view_attrs(r: dict[str, Any]) -> str:
    pt = f"{r.get('power') or ''}/{r.get('toughness') or ''}" if r.get("power") or r.get("toughness") else ""
    faces = [
        {
            "name": f["name"],
            "mana": f["mana_cost"],
            "type": f["type_line"],
            "text": f["text"],
            "pt": f"{f['power']}/{f['toughness']}" if f["power"] or f["toughness"] else "",
            "loyalty": f["loyalty"],
        }
        for f in r.get("faces") or []
    ]
    return (
        f" data-card='{_esc(r['name'])}'"
        + (f" data-img='{_esc(r['image_small'])}'" if r.get("image_small") else "")
        + f" data-set='{_esc((r.get('set') or '').upper())} {_esc(r.get('collector_number'))}'"
        f" data-type='{_esc(r.get('type_line') or '')}' data-mana='{_esc(r.get('mana_cost') or '')}'"
        f" data-finish='{_esc(_finish_label(r.get('finish')))}'"
        + (f" data-text='{_esc(r['oracle_text'])}'" if r.get("oracle_text") else "")
        + (f" data-pt='{_esc(pt)}'" if pt else "")
        + (f" data-loyalty='{_esc(r['loyalty'])}'" if r.get("loyalty") else "")
        + (f" data-faces='{_esc(json.dumps(faces, separators=(',', ':')))}'" if faces else "")
        + (f" data-rarity='{_esc(r['rarity'])}'" if r.get("rarity") else "")
        + (
            f" data-price='{r['price']['unit']:.2f}'"
            if r.get("price") and r["price"].get("currency") == "usd"
            else ""
        )
    )


def money(value: float | None, currency: str = "usd") -> str:
    return "" if value is None else (f"${value:,.2f}" if currency == "usd" else f"€{value:,.2f}")


def price_text(r: dict[str, Any]) -> str:
    p = r.get("price")
    if not p:
        return ""
    unit = money(p["unit"], p["currency"])
    qty = int(r.get("quantity") or 0)
    return unit if qty <= 1 else f"{money(p['value'], p['currency'])} · {qty} × {unit}"


def price_cell(r: dict[str, Any]) -> str:
    p = r.get("price")
    if not p:
        return ""
    qty = int(r.get("quantity") or 0)
    unit = money(p["unit"], p["currency"])
    if qty <= 1:
        return _esc(unit)
    return f"{_esc(money(p['value'], p['currency']))}<span class='s'>{qty} × {_esc(unit)}</span>"


def where_words(r: dict[str, Any]) -> str:
    parts = [
        _set_line(r),
        _finish_label(r.get("finish") or ""),
        CONDITION_WORDS.get((r.get("condition") or "").upper(), ""),
        _language_name((r.get("lang") or "EN").upper()),
    ]
    return ", ".join(p for p in parts if p)


DETAILS = ("finish", "condition", "language", "purchase_price")


def _detail(key: str, value: Any) -> Any:
    if key == "purchase_price":
        return _price(value)
    text = str(value or "").strip()
    return text.lower() if key == "finish" else text.upper()


def _pressed(data: dict[str, Any], was: Any) -> dict[str, Any]:
    if not isinstance(was, dict):
        raise CollectionError("invalid", "What the page showed (was) could not be read. Reload the page.")
    out = {k: v for k, v in data.items() if k != "was"}
    for key in DETAILS:
        if key in out and key in was and _detail(key, out[key]) == _detail(key, was[key]):
            del out[key]
    return out


def _tags_pressed(have: list[str], asked: Any, was: Any) -> list[str]:
    low = str.casefold
    wanted, shown = [str(t) for t in asked or []], {low(str(t)) for t in was or []}
    gone = shown - {low(t) for t in wanted}
    held = {low(t) for t in have}
    return [t for t in have if low(t) not in gone] + [
        t for t in wanted if low(t) not in shown and low(t) not in held
    ]


def _own_left_out(spec: dict[str, Any], have: dict[str, Any]) -> list[str]:
    out = []
    if set(spec.get("tag_ids") or []) - set(collection_tags.record_tag_ids(have)):
        out.append("tags")
    paid = spec.get("purchase_price")
    if paid is not None and _price(paid) != _price(have.get("purchasePrice")):
        out.append("price paid")
    return out


def not_back_text(names: str) -> str:
    return (
        "Joined to an entry with the same printing, finish, condition and language, which keeps its own "
        f"tags and price paid; the tags or price of these copies are not back: {names}."
    )


def not_read_text(what: set[str], lines: int) -> str:
    said = {"tags": "tags", "price": "price paid"}
    named = " and ".join(word for key, word in said.items() if key in what)
    return (
        f"The {named} of {plural(lines, 'line')} in the file "
        f"{'was' if what == {'price'} else 'were'} not imported. Set {'it' if what == {'price'} else 'them'} "
        "in your binder."
    )


def finish_text(asked: str, names: str) -> str:
    return (
        f"Not saved as {MODIFIERS[asked]}, because Archidekt does not list the printing in that finish; "
        f"it was added in a finish it has: {names}."
    )


def finishes_changed(rows: list[dict[str, Any]]) -> list[str]:
    by_finish: dict[str, list[str]] = {}
    for r in rows:
        if r.get("asked_finish"):
            by_finish.setdefault(r["asked_finish"], []).append(f"{r['name']} ({_set_line(r)})")
    return [finish_text(asked, ", ".join(names)) for asked, names in by_finish.items()]


def added_text(rows: list[dict[str, Any]]) -> str:
    return " ".join([t for t in (_added_text(rows), *finishes_changed(rows)) if t])


def _added_text(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    if len(rows) == 1:
        r = rows[0]
        n = int(r.get("added_quantity") or 0)
        if r.get("went_to") == "existing":
            q = int(r.get("quantity") or 0)
            return (
                f"Added {n:,} {'copy' if n == 1 else 'copies'} to the “{r['name']}” entry you already had "
                f"({where_words(r)}): now {q:,} {'copy' if q == 1 else 'copies'}."
            )
        return f"Added “{r['name']}” as a new entry ({where_words(r)})" + (
            f", {n:,} copies." if n > 1 else "."
        )
    old = sum(1 for r in rows if r.get("went_to") == "existing")
    new = len(rows) - old
    said = []
    if old:
        said.append(f"{old} to {'an entry' if old == 1 else 'entries'} you already had")
    if new:
        said.append(f"{new} as {'a new entry' if new == 1 else 'new entries'}")
    return f"Added {len(rows)} cards: " + " and ".join(said) + "."


def _set_line(r: dict[str, Any]) -> str:
    number = r.get("collector_number") or ""
    return " ".join(p for p in ((r.get("set") or "").upper(), f"#{number}" if number else "") if p)


def _price_value(r: dict[str, Any]) -> str:
    price = r.get("purchase_price")
    if price is None or price == "":
        return ""
    return f"{float(price):.2f}" if isinstance(price, (int, float)) else str(price)


def _row_data(r: dict[str, Any]) -> str:
    tags = [str(t) for t in (r.get("tags") or [])[:8]]
    return (
        f" data-fin='{_esc(r.get('finish') or 'nonfoil')}'"
        f" data-cond='{_esc((r.get('condition') or '').upper())}'"
        f" data-lang='{_esc((r.get('lang') or 'EN').upper())}' data-paid='{_esc(_price_value(r))}'"
        f" data-setline='{_esc(_set_line(r))}'"
        + (f" data-setname='{_esc(r['set_name'])}'" if r.get("set_name") else "")
        + (f" data-tags='{_esc(json.dumps(tags, separators=(',', ':')))}'" if tags else "")
    )


def _kebab(name: str, rid: str) -> str:
    return (
        f"<a class='kebab' href='/collection?details={rid}' aria-label='Menu for {_esc(name)}' "
        f"aria-haspopup='menu' title='Menu'>{icon('more')}</a>"
    )


def _stepper(r: dict[str, Any], csrf_in: str, rid: str) -> str:
    name, copies = _esc(r["name"]), str(int(r["quantity"]))
    digits = f" data-digits='{len(copies)}'" if len(copies) > 1 else ""
    return (
        f"<form method='post' action='/collection' class='qty ui-step' data-id='{rid}'>{csrf_in}"
        f"{form_number()}"
        f"<button name='action' value='dec' aria-label='One fewer {name}' title='One fewer'>{icon('minus')}"
        f"</button><output aria-label='Copies'{digits}>{copies}</output>"
        f"<button name='action' value='inc' aria-label='One more {name}' title='One more'>{icon('plus')}"
        "</button></form>"
    )


def _shims(r: dict[str, Any], csrf_in: str) -> str:
    name = _esc(r["name"])
    return (
        f"<form method='post' action='/collection' class='rm' hidden>{csrf_in}{form_number()}"
        f"<input type='hidden' name='seen' value='{int(r['quantity'])}'><button name='action' "
        f"value='remove' aria-label='Remove {name} from your binder'>Remove</button></form>"
        "<details class='rowmenu' hidden><summary>Details</summary></details>"
    )


BULK_FORM = "col-bulk"


def _tick(r: dict[str, Any]) -> str:
    name = str(r.get("name") or "")
    return ui.check_cell(
        "sel", f"{r['id']}:{int(r.get('quantity') or 0)} {name}", f"Select {name}", form=BULK_FORM
    )


def tag_colors_of(tags: list[dict[str, Any]] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for t in tags or []:
        name, color = str(t.get("name") or ""), str(t.get("color") or "")
        if name and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            out[name] = color.lower()
    return out


def _tag_color(name: str, colors: dict[str, str] | None) -> str:
    for k, v in (colors or {}).items():
        if collection_tags.same_name(k, name):
            return v
    return ""


def tag_chip(name: str, colors: dict[str, str] | None) -> str:
    color = _tag_color(name, colors)
    style = f" style='--tagc:{color}'" if color else ""
    return (
        f"<span class='pill tag'{style} title='{_esc(name)}'><i class='sw' aria-hidden='true'></i>"
        f"<span class='t'>{_esc(name)}</span></span>"
    )


def tag_chips(names: list[str], colors: dict[str, str] | None) -> str:
    shown = [str(t) for t in names[:TAG_CHIPS]]
    more = len(names) - len(shown)
    out = "".join(tag_chip(t, colors) for t in shown)
    if more > 0:
        rest = _esc(", ".join(str(t) for t in names[TAG_CHIPS:]))
        out += f"<span class='pill tag more' title='{rest}'>+{more}</span>"
    return f"<span class='tagrow'>{out}</span>" if out else ""


TAG_CHIPS = 4


def row_html(r: dict[str, Any], csrf: str, *, view: str, tag_colors: dict[str, str] | None = None) -> str:
    img = r.get("image_small") or ""
    rid = _esc(r["id"])
    name = _esc(r["name"])
    attrs = _view_attrs(r) + _row_data(r)
    finish = _finish_label(r["finish"])
    cond = (r.get("condition") or "").upper()
    lang = (r.get("lang") or "EN").upper()
    csrf_in = (
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'><input type='hidden' name='id' value='{rid}'>"
        f"<input type='hidden' name='name' value='{name}'>"
    )
    stepper = _stepper(r, csrf_in, rid)
    shims = _shims(r, csrf_in)
    set_line = _esc(_set_line(r))
    if view == "grid":
        badges = f"<span class='fin'>{finish}</span>" if finish else ""
        body = (
            f"<img src='{_esc(img)}' alt='' data-name='{name}' loading='lazy' decoding='async'>"
            if img
            else f"<span class='ph'>{name}</span>"
        )
        parts = (
            set_line,
            _esc(CONDITION_LABELS.get(cond, cond)) if cond else "",
            _esc(_language_name(lang)) if lang != "EN" else "",
            "Added since" if r.get("held_added") else "",
        )
        said = [p for p in parts if p]
        facts = [f"{p}&nbsp;·" for p in said[:-1]] + said[-1:]
        sub = " ".join(facts[:1] + [f"<span class='brk'>{p}</span>" for p in facts[1:]])
        price = price_text(r)
        chips = tag_chips([str(t) for t in (r.get("tags") or [])], tag_colors)
        return (
            f"<li class='cc c col' data-name='{_esc(r['name'].lower())}' data-id='{rid}'{attrs}>"
            f"<button type='button' class='pic thumbbtn' aria-label='Show {name}' title='Show the card'>"
            f"{body}{badges}</button>"
            f"<div class='side'><div class='meta'><span class='nm'>{_tick(r)}"
            f"<span class='name' title='{name}'>{name}</span>"
            f"{_kebab(r['name'], rid)}</span><span class='ty'>{sub}</span>"
            + (f"<span class='pr'>{_esc(price)}</span>" if price else "")
            + chips
            + f"</div><div class='act'>{stepper}</div></div>{shims}</li>"
        )
    fin_word = finish or "Normal"
    cond_word = _esc(CONDITION_LABELS.get(cond, cond or "Not set"))
    lang_word = _esc(_language_name(lang))
    set_name = _esc(r.get("set_name") or "")
    thumb = (
        f"<img class='thumb' src='{_esc(img)}' alt='' loading='lazy'>"
        if img
        else "<span class='thumb'></span>"
    )
    price = _esc(price_text(r))
    sub_md = ui.facts((set_line, set_name, fin_word, cond_word, lang_word), html=True)
    sub_sm = ui.facts(
        (
            set_line,
            fin_word,
            cond_word,
            lang_word,
            price and f"<span class='pr'>{price}</span>",
        ),
        html=True,
    )
    sub_md += f"<span class='pr lgh'>{price}</span>"
    types = _esc(r.get("type_line") or "").replace(" — ", "&nbsp;— ")
    return (
        f"<li class='tr row' role='row' data-name='{_esc(r['name'].lower())}' data-id='{rid}'{attrs}>"
        f"<span class='cardc' role='cell'>{_tick(r)}<button type='button' class='thumbbtn' "
        f"aria-label='Show {name}' "
        f"title='Show the card'>{thumb}</button><span class='tx'><span class='name' title='{name}'>{name}"
        "</span>"
        + ("<span class='s'>Added since</span>" if r.get("held_added") else "")
        + (f"<span class='s lg'>{types}</span>" if types else "")
        + tag_chips([str(t) for t in (r.get("tags") or [])], tag_colors)
        + f"<span class='sub'>{sub_md}</span><span class='s smline'>{sub_sm}</span>"
        + "</span></span>"
        + ui.cell(
            "Set",
            set_line + (f"<span class='s'>{set_name}</span>" if set_name else ""),
            cls="md-hide setc",
            attrs="role='cell'",
        )
        + ui.cell("Finish", fin_word, cls="md-hide", attrs="role='cell'")
        + ui.cell("Condition", cond_word, cls="md-hide", attrs="role='cell'")
        + ui.cell("Language", lang_word, cls="md-hide", attrs="role='cell'")
        + ui.cell("Price", price_cell(r), cls="md-hide prc", attrs="role='cell'")
        + ui.cell("Copies", stepper, cls="qc", attrs="role='cell'")
        + f"<span class='act' role='cell'>{_kebab(r['name'], rid)}</span>{shims}</li>"
    )


def table_head_html() -> str:
    cells = (
        ("Card", ""),
        ("Set", "md-hide cel"),
        ("Finish", "md-hide cel"),
        ("Condition", "md-hide cel"),
        ("Language", "md-hide cel"),
        ("Price", "md-hide prc cel"),
        ("Copies", "qc cel"),
        ("", "act"),
    )
    spans = "".join(
        f"<span role='columnheader'{' class=' + chr(39) + c + chr(39) if c else ''}>{t}</span>"
        for t, c in cells
    )
    return f"<li class='tr th' role='row'>{spans}</li>"


def _tag_colors_attr(tag_colors: dict[str, str] | None) -> str:
    return f" data-tag-colors='{_esc(json.dumps(tag_colors, separators=(',', ':')))}'" if tag_colors else ""


def list_html(
    rows: list[dict[str, Any]], csrf: str, *, view: str, tag_colors: dict[str, str] | None = None
) -> str:
    items = "".join(row_html(r, csrf, view=view, tag_colors=tag_colors) for r in rows)
    colors = _tag_colors_attr(tag_colors)
    if view == "list":
        priced = any(r.get("price") for r in rows)
        cols = TABLE_COLS if priced else TABLE_COLS_NO_PRICE
        style = _esc(f"--cols:{cols};--cols-md:{TABLE_MD};--cols-sm:{TABLE_SM}")
        return (
            f"<ul class='ui-table stk colllist{'' if priced else ' noprice'}' id='cards' role='table' "
            f"aria-label='Your binder' style='{style}'{colors}>{table_head_html()}{items}</ul>"
        )
    return f"<ul class='cardgrid collgrid' id='cards'{colors}>{items}</ul>"


def _opts(values: Iterable[str], current: str, labels: dict[str, str] | None = None) -> str:
    return "".join(
        f"<option value='{_esc(v)}'{' selected' if v == current else ''}>"
        f"{_esc((labels or {}).get(v, v))}</option>"
        for v in values
    )


def _lang_opts(current: str) -> str:
    langs = LANGUAGES if not current or current in LANGUAGES else (current, *LANGUAGES)
    return _opts(langs, current or "EN", {k: _language_name(k) for k in langs})


def tag_tick(name: str, colors: dict[str, str] | None, *, field: str, checked: bool, form: str = "") -> str:
    color = _tag_color(name, colors)
    style = f" style='--tagc:{color}'" if color else ""
    f = f" form='{_esc(form)}'" if form else ""
    value = "1" if field.startswith("tag:") else _esc(name)
    return (
        f"<label class='ui-chip tagck'{style}><input type='checkbox' name='{_esc(field)}' value='{value}' "
        f"data-tag='{_esc(name)}'{f}{' checked' if checked else ''}><i class='sw' aria-hidden='true'></i>"
        f"<span class='t'>{_esc(name)}</span></label>"
    )


def _tag_boxes(all_tags: list[str], on: list[str], colors: dict[str, str] | None = None) -> str:
    if not all_tags:
        return (
            "<div class='field tags'><span>Tags</span><span class='muted small'>No binder tags yet. "
            + ui.text_link("Make one", "/lists/btags")
            + "</span></div>"
        )
    ticks = "".join(
        tag_tick(t, colors, field=f"tag:{t}", checked=any(collection_tags.same_name(t, x) for x in on))
        for t in all_tags
    )
    return (
        "<fieldset class='tags'><legend><strong class='lbl'>Tags</strong> "
        "<a class='small tlink' href='/lists/btags'>Manage tags</a>"
        "</legend><input type='hidden' name='tags_shown' value='1'>"
        f"<span class='tagline ticks'>{ticks}</span></fieldset>"
    )


def _shown_details(r: dict[str, Any], finish: str, cond: str, lang: str) -> str:
    return json.dumps(
        {
            "finish": finish,
            "condition": cond,
            "language": lang,
            "purchase_price": _price_value(r),
            "tags": [str(t) for t in r.get("tags") or []],
        }
    )


def details_box_html(
    r: dict[str, Any] | None,
    csrf: str,
    *,
    open: bool = False,
    all_tags: list[str] | None = None,
    tag_colors: dict[str, str] | None = None,
) -> str:
    r = r or {}
    rid = _esc(r.get("id", ""))
    finish = r.get("finish") or "nonfoil"
    cond = (r.get("condition") or "").upper()
    lang = (r.get("lang") or "EN").upper()
    tags = [str(t) for t in (r.get("tags") or [])[:8]]
    tagline = "".join(tag_chip(t, tag_colors) for t in tags)
    sub = ui.facts((_set_line(r), r.get("set_name") or ""))
    body = (
        f"<form method='post' action='/collection' id='col-detailsform' class='detailsform' data-id='{rid}'>"
        "<button type='submit' name='action' value='details' hidden></button>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'><input type='hidden' name='id' value='{rid}'>"
        f"<input type='hidden' name='name' value='{_esc(r.get('name', ''))}'>"
        f"<input type='hidden' name='was' value='{_esc(_shown_details(r, finish, cond, lang))}'>"
        f"<p class='muted small dsub'>{sub}</p><div class='fl'>"
        "<label class='field'><span class='lbl'>Finish</span>"
        f"<select name='finish'>{_opts(FINISHES, finish, MODIFIERS)}"
        "</select></label>"
        f"<label class='field'><span class='lbl'>Condition</span><select name='condition'>"
        f"{_opts(CONDITIONS, cond, CONDITION_LABELS)}</select></label>"
        f"<label class='field'><span class='lbl'>Language</span>"
        f"<select name='language'>{_lang_opts(lang)}</select></label>"
        "<label class='field'><span class='lbl'>Price paid</span>"
        "<input type='number' name='purchase_price' min='0' "
        f"max='{int(MAX_PRICE)}' step='0.01' inputmode='decimal' value='{_esc(_price_value(r))}' "
        "placeholder='None'></label>"
        + (
            _tag_boxes(all_tags, [str(t) for t in (r.get("tags") or [])], tag_colors)
            if all_tags is not None
            else f"<div class='field tags'{'' if tags else ' hidden'}><span>Tags</span>"
            f"<span class='tagline'>{tagline}</span></div>"
        )
        + "</div></form>"
    )
    title = f"Details: {r['name']}" if r.get("name") else "Details"
    return ui.box(
        "col-details",
        title,
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Remove from binder",
                kind="danger",
                form="col-detailsform",
                name="action",
                value="remove",
                icon_name="trash",
            ),
            ui.box_button(
                "Save",
                kind="primary",
                form="col-detailsform",
                name="action",
                value="details",
                icon_name="check",
            ),
        ],
        open=open,
        close_href="/collection",
    )


def send_again_html(data: dict[str, str], csrf: str, back: str) -> str:
    imported = data.get("action") == "import"
    shown = ("text",) if imported else ("name", "quantity", "finish", "condition", "language")
    unseen = ("csrf", "next", FORM_FIELD, *shown)
    kept = {k: v for k, v in data.items() if (k not in unseen if imported else k in ("action", "remember"))}
    hidden = "".join(
        f"<input type='hidden' name='{_esc(k)}' value='{_esc(v)}'>" for k, v in {**kept, "next": back}.items()
    )
    if imported:
        fields = (
            "<label class='lbl' for='againtext'>Your list</label><textarea id='againtext' class='cardlines' "
            f"name='text' rows='12'>\n{_esc(data.get('text', ''))}</textarea>"
        )
    else:
        fields = (
            "<div class='fl'><label class='field span'><span class='lbl'>Name</span><input type='text' "
            f"name='name' value='{_esc(data.get('name', ''))}' autocomplete='off' required></label>"
            "<label class='field'><span class='lbl'>Copies</span><input type='number' name='quantity' "
            f"value='{_esc(data.get('quantity', '1'))}' min='1' max='{MAX_QUANTITY}'></label>"
            "<label class='field'><span class='lbl'>Finish</span><select name='finish'>"
            f"{_opts(FINISHES, data.get('finish', 'nonfoil'), MODIFIERS)}</select></label>"
            "<label class='field'><span class='lbl'>Condition</span><select name='condition'>"
            f"{_opts(CONDITIONS[1:], data.get('condition', 'NM'), CONDITION_LABELS)}</select></label>"
            "<label class='field'><span class='lbl'>Language</span><select name='language'>"
            f"{_lang_opts(data.get('language', 'EN'))}</select></label></div>"
        )
    return (
        "<form method='post' action='/collection' class='panel sendagain'>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}{hidden}{fields}"
        "<div class='ui-actions form-save'>"
        "<a class='btn' href='/collection?draft=1' target='_blank' rel='noopener'>Look at your binder</a>"
        f"<button class='btn-primary'>{'Import' if imported else 'Add'}</button></div></form>"
    )


def add_box_html(
    csrf: str, *, tab: str = "add", open: bool = False, defaults: dict[str, Any] | None = None
) -> str:
    imp = tab == "import"
    d = defaults or {}
    finish = d.get("finish") if d.get("finish") in FINISHES else "nonfoil"
    cond = d.get("condition") if d.get("condition") in CONDITIONS[1:] else "NM"
    lang = d.get("language") if d.get("language") in LANGUAGES else "EN"
    tabs = (
        "<div class='hubseg segc coltabs' role='tablist' aria-label='Add cards'>"
        "<button type='button' role='tab' id='col-tab-add' data-coltab='add' "
        f"aria-selected='{str(not imp).lower()}' "
        f"aria-controls='col-addform'>{icon('plus')}Add a card</button>"
        "<button type='button' role='tab' id='col-tab-import' data-coltab='import' "
        f"aria-selected='{str(imp).lower()}' "
        f"aria-controls='col-importform'>{icon('list')}Import a list</button></div>"
    )
    add_form = (
        f"<form method='post' action='/collection' id='col-addform' class='addcard' role='tabpanel' "
        f"aria-labelledby='col-tab-add' data-pane='add'{' hidden' if imp else ''}>"
        "<noscript><h3>Add a card</h3></noscript>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        "<input type='hidden' name='action' value='add'>"
        "<div class='fl'><div class='field span'><label class='lbl' for='addname'>Name</label>"
        "<input id='addname' type='text' name='name' data-suggest='cards' "
        "placeholder='Name' autocomplete='off' required aria-describedby='addname-help'>"
        "<p class='muted small' id='addname-help'>“Name (SET) 123” adds one printing.</p></div>"
        "<label class='field'><span class='lbl'>Copies</span>"
        "<input id='addqty' type='number' name='quantity' value='1' "
        f"min='1' max='{MAX_QUANTITY}'></label>"
        f"<label class='field'><span class='lbl'>Finish</span><select id='addfinish' name='finish'>"
        f"{_opts(FINISHES, finish, MODIFIERS)}</select></label>"
        f"<label class='field'><span class='lbl'>Condition</span><select id='addcond' name='condition'>"
        f"{_opts(CONDITIONS[1:], cond, CONDITION_LABELS)}</select></label>"
        f"<label class='field'><span class='lbl'>Language</span><select id='addlang' name='language'>"
        f"{_lang_opts(lang)}</select></label>"
        "<label class='check span'><input type='checkbox' name='remember' value='1' checked>"
        "<span>Use this finish, condition and language next time</span></label></div>"
        "<p class='muted small'>Copies join an entry you already have only when its printing, finish, "
        "condition and language all match; anything else becomes a new entry.</p>"
        "<p class='muted small'>Scanning a pile is quicker: open "
        + ui.text_link("Scan", "/scan")
        + ", then choose "
        "<strong>Save to binder</strong>. Cards you add here go to your binder.</p>"
        "</form>"
    )
    import_form = (
        f"<form method='post' action='/collection' id='col-importform' class='importform' role='tabpanel' "
        f"aria-labelledby='col-tab-import' data-pane='import'{'' if imp else ' hidden'} "
        "data-draft='binder-import'><noscript><h3>Import a list</h3></noscript>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        "<input type='hidden' name='action' value='import'>"
        "<p class='muted small'>A collection CSV or a card list, one card per line, "
        f"up to {MAX_IMPORT_ROWS:,} rows "
        "at a time. Copies join an entry you already have only when its printing, finish, condition and "
        "language all match.</p>"
        "<div class='field filepick'><span class='lbl'>From a file</span><label class='filebtn'>"
        "<input id='importfile' type='file' accept='.csv,.txt,text/csv,text/plain' data-fill='importtext'>"
        "<span class='btn'>Choose a file</span></label>"
        "<span class='fname' aria-live='polite'>No file chosen</span>"
        "</div><div class='field'><label class='lbl' for='importtext'>Or paste a list</label>"
        "<textarea id='importtext' class='cardlines' name='text' rows='6' "
        "placeholder='Quantity,Name,Finish,Edition Code&#10;2,Card name,Normal,SET'></textarea></div></form>"
    )
    return ui.box(
        "col-add",
        "Add cards",
        tabs + add_form + import_form + ui.all_panes_without_scripts("col-add"),
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Add",
                kind="primary",
                form="col-addform",
                icon_name="plus",
                attrs="data-pane-btn='add'" + (" hidden" if imp else ""),
            ),
            ui.box_button(
                "Import",
                kind="primary",
                form="col-importform",
                icon_name="plus",
                attrs="data-pane-btn='import'" + ("" if imp else " hidden"),
            ),
        ],
        open=open,
        close_href="/collection",
    )


def _archidekt_link(arch_user: str) -> str:
    if not arch_user:
        return ""
    return (
        f"<a class='btn btn-plain ext' href='{ARCHIDEKT_COLLECTION}{_esc(arch_user)}' target='_blank' "
        f"rel='noreferrer noopener'>{icon('external')}Open on Archidekt</a>"
    )


def _added_within(row: dict[str, Any], since: float) -> bool:
    raw = str(row.get("added_at") or "")
    if not raw:
        return False
    try:
        import datetime as dt

        when = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=dt.UTC)
        return when.timestamp() >= since
    except ValueError:
        return False


def added_this_week(rows: list[dict[str, Any]], total: int, since: float, *, large: bool) -> int | str:
    if not large and total <= PAGE_SIZE:
        return sum(1 for r in rows if _added_within(r, since))
    newest = rows[:PAGE_SIZE]
    week = sum(1 for r in newest if _added_within(r, since))
    if total <= len(newest) or (newest and not _added_within(newest[-1], since)):
        return week
    return f"{week:,}+"


def _day_words(day: str | None, now: float) -> str:
    if not day:
        return ""
    import datetime as dt

    today = dt.datetime.fromtimestamp(now, dt.UTC).date()
    try:
        d = dt.date.fromisoformat(day)
    except ValueError:
        return day
    if d == today:
        return "today"
    if d == today - dt.timedelta(days=1):
        return "yesterday"
    return ui.day_text(day, today.isoformat())


def value_widget(
    value: dict[str, Any] | None, *, reading: bool, now: float, csrf: str = "", failed: bool = False
) -> str:
    if value is None:
        if reading:
            return ui.widget(
                "Value",
                "stats",
                "…",
                detail_html=(
                    "<span class='value-reading' data-value-reading role='status'>"
                    "<span class='ui-spin' aria-hidden='true'></span>Reading your whole binder to work "
                    "out its value. This updates by itself.</span>"
                ),
                actions=[ui.button_link("Refresh", "/collection", icon_name="refresh")],
            )
        now_btn = (
            "<form method='post' action='/collection' class='inline'>"
            f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>"
            "<input type='hidden' name='action' value='value'>"
            f"<button type='submit' class='btn btn-plain'>{icon('refresh')}Work it out now</button></form>"
        )
        return ui.widget(
            "Value",
            "stats",
            "",
            big_html=UNPRICED_TILE_HTML,
            detail=(
                "Archidekt could not be asked for your whole binder just now. Try again later; the "
                "daily price check tries again too."
                if failed
                else "Worked out from your whole binder with the daily price check."
            ),
            actions=[now_btn] if csrf else [],
        )
    priced = int(value.get("entries") or 0) > int(value.get("unpriced") or 0)
    usd = ", in US dollars" if priced else ""
    parts = []
    if value.get("day"):
        when = _day_words(value["day"], now)
        parts.append(("Today's prices" if when == "today" else f"Prices of {when}") + usd)
    elif priced:
        parts.append("In US dollars")
    n = int(value.get("unpriced") or 0)
    if n:
        parts.append(f"{n:,} {'entry has' if n == 1 else 'entries have'} no price")
    if not value.get("complete"):
        parts.append(f"your first {value['entries']:,} entries")
    big = (money(value["usd"]) or "$0.00") if priced else ""
    if n and not priced and not value.get("day"):
        parts.append("Prices come with the daily price check.")
    return ui.widget(
        "Value", "stats", big, big_html="" if priced else UNPRICED_TILE_HTML, detail_html=ui.facts(parts)
    )


def widgets_html(
    whole: dict[str, Any],
    arch_user: str,
    *,
    now: float | None = None,
    value: dict[str, Any] | None = None,
    reading: bool = False,
    priced: bool = True,
    csrf: str = "",
    failed: bool = False,
) -> str:
    now = time.time() if now is None else now
    rows = whole["rows"]
    total = int(whole["count"])
    large = int(whole.get("total_pages") or 1) > 1 or bool(whole.get("has_next"))
    open_link = [_archidekt_link(arch_user)] if arch_user else []
    since = now - 7 * 86400
    windowed = large or total > PAGE_SIZE
    week = added_this_week(rows, total, since, large=large)
    since_day = ui.day_text(time.strftime("%Y-%m-%d", time.gmtime(int(since))))
    copies = None if large else sum(int(r.get("quantity") or 0) for r in rows)
    if copies is None and value is not None and value.get("complete"):
        copies = int(value["copies"])
    items = [
        ui.widget(
            "Entries",
            "collection",
            total,
            detail=f"{copies:,} {'copy' if copies == 1 else 'copies'}" if copies is not None else "",
            actions=open_link,
        )
    ]
    if priced:
        items.append(value_widget(value, reading=reading, now=now, csrf=csrf, failed=failed))
    items.append(
        ui.widget(
            "Added this week",
            "clock",
            week,
            detail=f"Counted from your newest {PAGE_SIZE:,} entries" if windowed else f"Since {since_day}",
            actions=[
                ui.button_link("Scan cards", "/scan", icon_name="camera"),
                ui.box_opener(
                    "Import a list", "/collection?add=import", "col-add", icon_name="list", cls="imp"
                ),
            ],
            wide_sm=large,
        )
    )
    if not large:
        foils = sum(1 for r in rows if (r.get("finish") or "nonfoil") != "nonfoil")
        items.append(ui.widget("Foils", "sun", foils, detail="Foil or etched entries"))
    line = f"{total:,} {'entry' if total == 1 else 'entries'} · {week} added this week"
    return ui.widgets(items, line=line)


def bulk_html(csrf: str, back: str, tags: list[str], tag_colors: dict[str, str] | None = None) -> str:
    csrf_in = (
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>"
        f"<input type='hidden' name='next' value='{_esc(back)}'>"
    )
    form = (
        f"<form method='post' action='/collection' id='{BULK_FORM}' class='col-bulkform'>"
        f"{ui.NO_ENTER}{csrf_in}"
        f"{form_number()}"
        "<input type='hidden' name='action' value='bulk'></form>"
    )
    actions = ["<button type='button' class='btn col-all'>Select all</button>"]
    more = [
        ui.menu_opener("Condition…", "/collection", "col-bulk-cond", icon_name="check"),
        ui.menu_opener("Finish…", "/collection", "col-bulk-finish", icon_name="sun"),
        ui.menu_opener("Tags…", "/collection", "col-bulk-tags", icon_name="tag"),
    ]
    end = [
        f"<button type='submit' class='btn btn-outline-danger' form='{BULK_FORM}' name='do' value='remove'"
        f" aria-label='Remove' title='Remove'>{icon('trash')}<span class='lbl'>Remove</span></button>"
    ]
    bar = ui.selection_bar(
        "0 selected", actions, label="Selected cards", hidden=True, cancel_cls="col-clear", more=more, end=end
    )
    cond = ui.box(
        "col-bulk-cond",
        "Set the condition",
        "<p><span data-bulk-count>The selected cards</span> get this condition on Archidekt.</p>"
        f"<label class='field'><span class='lbl'>Condition</span><select name='condition' form='{BULK_FORM}'>"
        f"{_opts(CONDITIONS, 'NM', CONDITION_LABELS)}</select></label>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Set condition", kind="primary", form=BULK_FORM, name="do", value="condition"),
        ],
        label="Set the condition",
    )
    fin = ui.box(
        "col-bulk-finish",
        "Set the finish",
        "<p><span data-bulk-count>The selected cards</span> get this finish on Archidekt. A card that "
        "doesn't come in this finish stays as it is, and you are told.</p>"
        f"<label class='field'><span class='lbl'>Finish</span><select name='finish' form='{BULK_FORM}'>"
        f"{_opts(FINISHES, 'nonfoil', MODIFIERS)}</select></label>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Set finish", kind="primary", form=BULK_FORM, name="do", value="finish"),
        ],
        label="Set the finish",
    )
    if tags:
        ticks = "".join(tag_tick(t, tag_colors, field="tags", checked=False, form=BULK_FORM) for t in tags)
        tag_body = (
            "<p><span data-bulk-count>The selected cards</span> get these tags, and no others. "
            "Tick none to clear all tags.</p>"
            f"<div class='tagline ticks'>{ticks}</div>"
        )
    else:
        tag_body = (
            "<p>You have no binder tags yet. Make one under "
            + ui.text_link("Archidekt lists, Binder tags", "/lists/btags")
            + ", then tag cards here.</p>"
        )
    tag_box = ui.box(
        "col-bulk-tags",
        "Set the tags",
        tag_body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Set tags", kind="primary", form=BULK_FORM, name="do", value="tags", disabled=not tags
            ),
        ],
        label="Set the tags",
    )
    return form + bar + cond + fin + tag_box


def restore_box_html(snap_id: str, csrf: str, *, now: int, copies: int) -> str:
    entries = f"{now:,} {'entry' if now == 1 else 'entries'}"
    cards = f"{copies:,} {'card' if copies == 1 else 'cards'}"
    words = (
        f"<p>It holds {entries} now. Restoring adds the {cards} of this copy to them: a card already "
        "there gets more copies, nothing is replaced or removed.</p>"
        if now
        else f"<p>Restoring puts the {cards} of this copy back into your empty binder.</p>"
    )
    body = (
        words + "<p class='small muted'>The restore runs here on the Binder page, where you can follow it; "
        "each card goes back with its finish, condition, language, tags and price paid.</p>"
        f"<form method='post' action='/collection/restore' id='col-restoref'>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
        f"<input type='hidden' name='snapshot_id' value='{_esc(snap_id)}'>"
        "<input type='hidden' name='confirm' value='1'></form>"
    )
    return ui.box(
        "col-restore",
        "Your binder is not empty" if now else "Put this copy back?",
        body,
        actions=[
            "<a class='btn btn-plain' href='/history?type=snapshots'>Keep my binder as it is</a>",
            ui.box_button(
                "Add them to my binder" if now else "Put them back",
                kind="primary",
                form="col-restoref",
                icon_name="plus",
            ),
        ],
        open=True,
        close_href="/collection",
    )


def panel_html(
    *,
    q: str,
    sort: str,
    direction: str,
    view: str,
    count: int,
    priced: bool = True,
    tags: list[str] | None = None,
    tag: str = "",
) -> str:
    sorts = {k: v for k, v in SORTS.items() if priced or k != "price"}
    sort_opts = "".join(
        f"<option value='{k}'{' selected' if k == sort else ''}>{v}</option>" for k, v in sorts.items()
    )
    dir_html = ""
    if sort in ("edition", "price"):
        flip = "asc" if direction == "desc" else "desc"
        words = (PRICE_WORDS if sort == "price" else DIRECTION_WORDS)[direction]
        dir_html = (
            f"<input type='hidden' name='dir' value='{direction}'>"
            f"<button type='submit' class='icob dirbtn' name='dir' value='{flip}' "
            f"aria-label='Direction: {words}' title='Direction: {words}'>{icon('sort')}</button>"
        )
    combined = (
        ("added", "Recently added", sort == "added"),
        ("edition:desc", "Set release ↓", sort == "edition" and direction == "desc"),
        ("edition:asc", "Set release ↑", sort == "edition" and direction == "asc"),
        ("price:desc", "Price ↓", sort == "price" and direction == "desc"),
        ("price:asc", "Price ↑", sort == "price" and direction == "asc"),
    )
    sortc = "".join(
        f"<option value='{v}'{' selected' if on else ''}>{t}</option>"
        for v, t, on in combined
        if priced or not v.startswith("price")
    )
    sort_html = (
        "<span class='g sort'><label class='lbl' for='col-sort'>Sort by</label><span class='sortw'>"
        f"<select class='sortf' id='col-sort' name='sort'>{sort_opts}</select></span>{dir_html}"
        f"<span class='sortcw'><select class='sortc' aria-label='Sort by'>{sortc}</select></span></span>"
    )
    groups = []
    if tags:
        chosen = next((t for t in tags if collection_tags.same_name(t, tag)), "")
        groups.append(
            sp.select_group(
                label="Tag",
                name="tag",
                options=[("", "All cards"), *((t, t) for t in tags)],
                value=chosen,
                input_id="col-tag",
                cls="tagg",
            )
        )
    sheet_word = "Filters" if groups else "View"
    sheet = sp.filters_sheet(
        sp.filter_grid(groups) if groups else "",
        title=sheet_word,
        show_html="<button type='submit' class='btn-primary sp-show'>Show cards</button>",
        clear_html="<a class='btn sp-clear' href='/collection'>Clear filters</a>",
    )
    count_text = f"{count:,} {'entry' if count == 1 else 'entries'}"
    select = (
        "<button type='button' class='btn col-select' aria-pressed='false' hidden>"
        f"{icon('check')}Select</button>"
    )
    bar = sp.results_bar(
        count_html=sp.count_html(count_text, count_id="col-count") + select,
        sort_html=sort_html,
        view_html=sp.view_group(view),
        clear_html="<a class='btn sp-clear clr' href='/collection'>Clear filters</a>",
    )
    return (
        "<section class='panel spanel'>"
        "<form id='listform' method='get' action='/collection' autocomplete='off'>"
        + sp.name_row(
            label="Filter by name",
            name="q",
            value=q,
            placeholder="Name|",
            input_id="col-q",
            search_label="Filter",
            filters_word=sheet_word,
        )
        + sheet
        + bar
        + "<noscript><button type='submit' class='btn apply'>Apply</button></noscript></form></section>"
    )


COLLLIST_STACKED = """
  ul.colllist.stk > .tr.row:not(.wide-word) > .cardc{flex-wrap:nowrap}
  ul.colllist.stk > .tr.row:not(.wide-word) > .cardc > .tx{flex-basis:auto}
  ul.colllist.stk.stk.stk.stk > .tr.row.wide-word > .cardc{flex-basis:100%}
  ul.colllist.stk > .tr.row.wide-word > .act{order:2}
  ul.colllist.stk > .tr.row > .cardc{align-items:flex-start}
  ul.colllist.stk.stk.stk > .tr.row.roomy > .cardc{align-self:flex-start}
  ul.colllist.stk.stk.stk.stk.stk > .tr.row.roomy > .cardc .name.name{margin-right:0}
  ul.colllist.stk.stk.stk.stk.stk > .tr.row.wide-word > .cardc > .thumbbtn{margin-bottom:0}
  ul.colllist.stk.stk.stk.stk > .tr.row.wide-word.roomy > .cardc{flex-basis:0;min-width:min-content;
    max-width:100%}
  ul.colllist.stk.stk.stk.stk > .tr.row.wide-word.roomy > .cardc > .tx{min-width:min-content}
  ul.colllist.stk.stk.stk.stk > .tr.row.wide-word.roomy > .cardc > .tx > :not(.name){width:0;min-width:100%}
  ul.colllist.stk > .tr.row.wide-word.roomy > .act{order:0;align-self:flex-start}
  ul.colllist.stk > .tr.row > .qc.qc{margin:0;padding:0;align-items:center}
  ul.colllist.stk > .tr.row.wide-word > .qc.qc{flex:1 1 calc(100% - var(--ctl-icon) - 2em);min-width:0;
    padding:0}
  ul.colllist.stk > .tr.row > .cardc .lg{display:block}"""
COLLECTION_CSS = """
.collection .ui-widgets .wdg .go .btn{max-width:100%;white-space:normal}
.value-reading .ui-spin{margin-right:.35em}
.collection .ui-head .acts{margin-left:auto;display:inline-grid;grid-auto-flow:column;grid-auto-columns:1fr;
  gap:.5rem;align-items:center}
.collection .ui-head .acts details.colmore > summary.btn{width:100%;box-sizing:border-box;
  justify-content:center}
.collection .ui-head .acts .btn{margin:0}
.collection .ui-head .acts details.colmore{margin:0;order:2}
.collection .ui-head .acts details.colmore > summary.btn{margin:0;display:inline-flex;align-items:center;
  gap:.35rem}
.collection .ui-head .acts details.colmore .menu{min-width:min(12rem,calc(100vw - 16px))}
.collection .ui-head .acts details.colmore form.clearf{margin:0}
.collection .ui-head .acts details.colmore form.clearf button{width:100%}
.mtgbox .body fieldset.tags{grid-column:1/-1}
.collection .ui-head.phead{align-items:center}
@media (max-width:599.98px){ .collection .ui-head .acts{display:flex;margin-left:0;width:100%;flex-wrap:wrap}
  .collection .ui-head .acts > :is(.btn,details.colmore){flex:1 1 40%;justify-content:center;
    min-width:max-content} }
.pill.tag{display:inline-flex;align-items:baseline}
.pill.tag > .t{min-width:0}
.pill.tag .sw{margin-right:.3rem}
.pill.tag .sw,.tagck .sw{display:inline-block;width:.65rem;height:.65rem;border-radius:50%;flex:none;
  background:var(--tagc,var(--text-muted));
  box-shadow:inset 0 0 0 1px rgba(0,0,0,.2),0 0 0 1px var(--dot-ring,transparent)}
.tagrow{display:flex;flex-wrap:wrap;gap:.25rem;margin-top:.3rem;min-width:0}
ul.collgrid .meta .tagrow{margin-top:.2rem}
ul.colllist .cardc .tagrow{margin-top:.25rem}
.mtgbox .body .tagline.ticks{gap:.4rem;margin-top:.5rem}
#col-notes .notice{display:flex;align-items:flex-start;gap:7px;margin:0 0 .75rem;padding-left:12px;
  padding-right:12px;overflow-wrap:break-word}
#col-notes .notice .nx{all:unset;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;
  width:44px;height:var(--ctl);margin:-.5rem 0 -.5rem -5px;border-radius:50%;color:inherit;flex:none}
#col-notes .notice .nx:hover{background:rgba(0,0,0,.08)}
#col-notes .notice .nx:focus-visible{outline:2px solid var(--focus)}
#col-notes .notice .nx svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);fill:none;stroke:currentColor;
  stroke-width:2;
  stroke-linecap:round}
#col-notes .notice .nt{flex:1 1 0;min-width:0}
#col-notes .notice p{margin:0}
#col-notes .own-notes:has(> .notice ~ .notice){max-height:50vh;max-height:50dvh;overflow-y:auto;
  overscroll-behavior:contain;margin-bottom:.75rem}
#col-notes .own-notes > .notice:last-child:not(:first-child){margin-bottom:0}
#col-notes .notice a.nt{display:block;box-sizing:border-box;color:inherit;text-decoration:none;
  min-height:var(--ctl);margin:-.7rem 0;padding:.7rem 0;border-radius:4px}
#col-notes .notice a.nt .u{text-decoration:underline}
#col-notes .notice a.nt:hover .u{text-decoration-thickness:2px}
#col-notes .notice a.nt:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
#col-notes .notice ul{margin:.45rem 0 0;padding-left:1.2rem;font-weight:400;line-height:1.45}
#col-notes .notice li+li{margin-top:.3rem}
.collection .ui-widgets{margin:0 0 1rem}
.collection .ui-widgets a.ext{display:inline-flex;align-items:center}
.collection .spanel .rbar .dirbtn{margin:0;width:var(--ctl);height:var(--ctl);padding:0;display:inline-flex;
  align-items:center;justify-content:center;border:1px solid var(--control-border);
  border-radius:var(--radius);
  background:var(--surface);color:var(--text)}
.collection .spanel .rbar .dirbtn:hover{background:var(--surface-2)}
.collection .spanel .rbar .dirbtn svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);fill:none;
  stroke:currentColor;stroke-width:2}
.collection .spanel .rbar .sortcw select{min-width:0}
.collection .spanel .apply{margin:.5rem 0 0}
@media (min-width:720px){
  .collection .spanel:has(.tagg){display:grid;column-gap:12px;
    grid-template-columns:minmax(0,2fr) minmax(10rem,1fr)}
  .collection .spanel:has(.tagg) > :is(form,noscript) > :is(.rbar,noscript){grid-column:1 / -1} }
.collection .spanel .rbar .sort:has(.sortcw) .dirbtn{display:none}
@media (max-width:599.98px){
  .collection .spanel .rbar .brka{display:block} }
ul.collgrid{margin:0 0 1rem}
ul.collgrid > li[hidden],ul.colllist > li[hidden]{display:none}
ul.collgrid .nm{grid-template-rows:auto}
ul.collgrid .nm .name{min-height:2.5em;margin-bottom:var(--nm-gap,0px);min-width:0;overflow-wrap:break-word}
ul.collgrid .pic .fin{position:absolute;bottom:6px;right:6px;font-size:.72rem;font-weight:700;
  line-height:1.5;padding:0 .4rem;border-radius:4px;background:rgba(0,0,0,.72);color:#fff}
ul.collgrid .act{display:flex;align-items:center;min-width:0}
ul.collgrid > li.cc{display:flex;flex-direction:column}
ul.collgrid > li.cc[hidden]{display:none}
ul.collgrid > li.cc > .side > .meta{flex:1 1 auto}
ul.collgrid > li.cc > .side > .act{margin-top:auto}
@media (max-width:420px){
  html:not([data-card-size=l]) ul.collgrid{
    grid-template-columns:repeat(auto-fill,minmax(min(100%,128px),1fr))}
  @container (max-width:20em){
    html:not([data-card-size=l]) ul.collgrid{grid-template-columns:minmax(0,1fr);--pic-w:calc(50% - 6.3px);
      --tile-max:none} }
  html:not([data-card-size=l]) ul.collgrid > li.cc > .pic{width:min(var(--pic-w,100%),var(--m))}
  ul.collgrid .cc .kebab{width:var(--ctl-icon)}
}
.collection .col-bulkform{display:none}
.collection.selectable:not(.selecting) .chk{display:none}
ul.collgrid .nm{grid-template-columns:auto minmax(0,1fr) auto;align-items:center;column-gap:0}
ul.collgrid .nm .chk{grid-column:1;grid-row:1;margin-left:-.4rem}
ul.collgrid .nm .name{grid-column:2;grid-row:1}
ul.collgrid .nm .kebab{grid-column:3;grid-row:1;align-self:start;margin-top:calc((1.25em - var(--ctl)) / 2)}
@media (max-width:420px){
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta{
    display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;align-content:start}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta > .nm{
    display:contents}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta > :not(.nm){
    grid-column:1 / -1}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta > .ty{
    grid-column:2 / -1;grid-row:2}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .nm .name{
    grid-column:1 / -1;grid-row:1}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .nm .chk{
    grid-column:1;grid-row:2}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .nm .kebab{
    grid-column:3;grid-row:2} }
ul.collgrid > li.cc{container-type:inline-size}
@media (max-width:420px){
  @container page (max-width:20em){
    html:not([data-card-size=l]) ul.collgrid > li.cc{flex-flow:row wrap;gap:.5rem var(--g);
      align-items:flex-start;max-width:none;container-type:normal}
    html:not([data-card-size=l]) ul.collgrid > li.cc > :first-child{margin-bottom:0}
    html:not([data-card-size=l]) ul.collgrid > li.cc > .side{display:flex;flex-direction:column;flex:1 1 auto;
      width:min-content;min-width:0;max-width:100%;gap:.5rem}
    html:not([data-card-size=l]) ul.collgrid .side > .act > .ui-step{flex:1 1 auto}
    html:not([data-card-size=l]) ul.collgrid .act .ui-step.ui-step.ui-step.ui-step > button{
      flex:1 1 44px;width:44px;max-width:var(--ctl-icon)}
    html:not([data-card-size=l]) ul.collgrid > li.cc > .side > :is(.meta,.act){margin:0;padding-top:0}
    html:not([data-card-size=l]) ul.collgrid > li.cc > .side > .meta{display:grid;
      grid-template-columns:auto minmax(min-content,1fr) auto;align-items:center;align-content:start;
      column-gap:0}
    html:not([data-card-size=l]) ul.collgrid .meta > .nm{display:contents}
    html:not([data-card-size=l]) ul.collgrid .meta > :not(.nm){grid-column:1 / -1}
    html:not([data-card-size=l]) ul.collgrid .meta :is(.name,.ty,.pr){max-width:100cqw}
    html:not([data-card-size=l]) ul.collgrid .meta > .tagrow{width:0;min-width:100%}
    html:not([data-card-size=l]) ul.collgrid .nm .chk{margin-left:0}
    html:not([data-card-size=l]) ul.collgrid .meta > .ty{grid-column:2 / -1;grid-row:2;min-height:0;
      overflow-wrap:normal}
    html:not([data-card-size=l]) ul.collgrid .meta > .ty::before{content:"";float:right;
      width:var(--ctl-icon);height:calc((44px + 1.3em) / 2);margin-left:.25rem}
    html:not([data-card-size=l]) ul.collgrid .nm:not(.roomy) .name{
      margin-bottom:calc(var(--nm-gap,0px) + max(0px,(44px - 1.3em) / 2))}
    html:not([data-card-size=l]) ul.collgrid .nm .name{grid-column:1 / -1;grid-row:1;min-height:0}
    html:not([data-card-size=l]) ul.collgrid .nm .chk{grid-column:1;grid-row:2}
    html:not([data-card-size=l]) ul.collgrid .nm .kebab{grid-column:3;grid-row:2;align-self:start;height:44px;
      min-height:44px;margin-top:calc((1.3em - 44px) / 2);position:relative;z-index:1}
    html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid
      .meta:has(> .nm:not(.roomy)) > .ty{grid-column:1 / -1;grid-row:3}
    html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid
      .meta:has(> .nm:not(.roomy)) > .ty::before{content:none}
    html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid
      .nm:not(.roomy) .kebab{margin-top:0;align-self:center} } }
ul.collgrid .ui-step{max-width:100%}
ul.collgrid .ui-step.ui-step.ui-step.ui-step > button{flex:0 1 var(--ctl-icon);min-width:44px}
.collection .ui-step > :is(output,.n){flex:none;padding:0 .25rem}
ul.collgrid output[data-digits='3']{font-size:min(1em,(100cqi - 92px) / 1.76)}
ul.collgrid output[data-digits='4']{font-size:min(1em,(100cqi - 92px) / 2.34)}
.collection ul.collgrid .ui-step > output:is([data-digits='3'],[data-digits='4']){
  padding:0 min(.25rem,max(1px,(100cqi - 88px - 2.4em) / 2))}
.collection ul.collgrid .ui-step > output[data-digits='2']{
  padding:0 min(.25rem,max(1px,(100cqi - 88px - 1.2em) / 2))}
@container (max-width:10.5em){
  ul.collgrid .meta > .ty{overflow-wrap:normal}
  ul.collgrid .meta{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;
    align-content:start}
  ul.collgrid .meta > .nm{display:contents}
  ul.collgrid .meta > :not(.nm){grid-column:1 / -1}
  ul.collgrid .meta > .ty{grid-column:2 / -1;grid-row:2}
  ul.collgrid .nm .name{grid-column:1 / -1;grid-row:1}
  ul.collgrid .nm:not(.roomy) .name{margin-bottom:calc(var(--nm-gap,0px) + max(0px,(44px - 1.3em) / 2))}
  ul.collgrid .nm .chk{grid-column:1;grid-row:2}
  ul.collgrid .nm .kebab{grid-column:3;grid-row:2;align-self:start;height:44px;min-height:44px;
    margin-top:calc((1.3em - 44px) / 2);
    position:relative;z-index:1}
  ul.collgrid .meta > .ty::before{content:"";float:right;width:var(--ctl-icon);
  height:calc((44px + 1.3em) / 2);margin-left:.25rem} }
@container (max-width:10.5em){ ul.collgrid .meta{column-gap:0} }
@container (max-width:4.6em){
  .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta.meta.meta > .ty{
    grid-column:1 / -1;grid-row:3;overflow-wrap:anywhere}
  .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta.meta.meta > .ty::before{content:none} }
ul.collgrid .meta:has(> .nm.wide-word){display:grid;grid-template-columns:auto minmax(0,1fr) auto;
  align-items:center;align-content:start;column-gap:0}
ul.collgrid .meta > .nm.wide-word{display:contents}
ul.collgrid .meta:has(> .nm.wide-word) > :not(.nm){grid-column:1 / -1}
ul.collgrid .meta:has(> .nm.wide-word) > .ty{grid-column:2 / -1;grid-row:2}
ul.collgrid .nm.wide-word .name{grid-column:1 / -1;grid-row:1}
ul.collgrid .nm.wide-word:not(.roomy) .name{
  margin-bottom:calc(var(--nm-gap,0px) + max(0px,(44px - 1.3em) / 2))}
ul.collgrid .nm.wide-word .chk{grid-column:1;grid-row:2}
ul.collgrid .nm.wide-word .kebab{grid-column:3;grid-row:2}
ul.collgrid .meta:has(> .nm.wide-word) > .ty::before{content:"";float:right;width:var(--ctl-icon);
  height:calc((44px + 1.3em) / 2);margin-left:.25rem}
ul.collgrid .nm.wide-word .kebab{align-self:start;height:44px;min-height:44px;
    margin-top:calc((1.3em - 44px) / 2);
    position:relative;z-index:1}
@media (max-width:420px){
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .meta > .ty::before{
    content:"";float:right;width:var(--ctl-icon);
    height:calc((44px + 1.3em) / 2);margin-left:.25rem}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .nm .kebab{
    align-self:start;height:44px;min-height:44px;
    margin-top:calc((1.3em - 44px) / 2);
    position:relative;z-index:1}
  html:not([data-card-size=l]) .collection:is(.selecting,:not(.selectable)) ul.collgrid .nm:not(.roomy) .name{
    margin-bottom:calc(var(--nm-gap,0px) + max(0px,(44px - 1.3em) / 2))} }
html ul.collgrid.collgrid.collgrid .meta > .nm.roomy > .name.name{grid-column:1 / 3;grid-row:1}
html ul.collgrid.collgrid.collgrid .meta > .nm.roomy > .kebab.kebab{grid-column:3;grid-row:1;align-self:start}
html:not([data-card-size]) ul.collgrid .meta:has(> .nm.roomy) > .ty::before,
html[data-card-size] .collection.collection.collection ul.collgrid .meta:has(> .nm.roomy) > .ty::before{
  content:none}
.collection .ui-bar .count .unseen{display:block;font-size:.85em;font-weight:400}
#col-notes .notice .nt{display:flow-root}
#col-notes .notice .nt > :is(form.inline,.btn){float:right;margin:0 0 0 .5rem}
#col-notes .notice:not(.importing) form.inline{display:inline-flex}
#col-notes .notice form.inline .btn{margin:0}
ul.collgrid .cc.sel .pic,ul.colllist li.sel{outline:3px solid var(--orange-ctl);outline-offset:-3px}
ul.colllist .cardc .chk{margin-left:-.4rem}
.collection .col-select[aria-pressed=true]{background:var(--orange-tint);color:var(--orange-text)}
ul.colllist{list-style:none;margin:0 0 1rem;padding:0;container-type:inline-size}
@container (max-width:69.5rem){
  ul.colllist.noprice .tr{grid-template-columns:var(--cols-md)}
  ul.colllist.noprice .md-hide{display:none}
  ul.colllist.noprice .sub{display:block}
  ul.colllist.noprice .cardc .lg{display:none}
  ul.colllist.noprice .cardc .sub .lgh{display:block} }
@container (max-width:77.75rem){
  ul.colllist:not(.noprice) .tr{grid-template-columns:var(--cols-md)}
  ul.colllist:not(.noprice) .md-hide{display:none}
  ul.colllist:not(.noprice) .sub{display:block}
  ul.colllist:not(.noprice) .cardc .lg{display:none}
  ul.colllist:not(.noprice) .cardc .sub .lgh{display:block} }
ul.colllist .cardc{display:flex;align-items:center;gap:.6rem;min-width:0}
ul.colllist .cardc > .tx{display:flex;flex-direction:column;min-width:0;flex:1 1 auto}
ul.colllist .wide-word > .cardc{flex-wrap:wrap}
ul.colllist .wide-word > .cardc > .tx{flex-basis:min-content}
ul.colllist .wide-word.far > .cardc{flex-wrap:nowrap}
ul.colllist .wide-word.far > .cardc > .tx{flex-basis:0}
ul.colllist .cardc .name{font-weight:700;overflow-wrap:break-word}
ul.colllist .s{display:block;color:var(--text-muted);font-size:.84rem;overflow-wrap:break-word}
ul.colllist .smline{display:none}
ul.colllist .thumbbtn{all:unset;cursor:pointer;display:flex;align-items:center;justify-content:flex-start;
  flex:none;min-width:44px;min-height:48px}
ul.colllist .thumbbtn:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
ul.collgrid .meta .pr{display:block;font-size:.86rem;font-weight:700;font-variant-numeric:tabular-nums;
  color:var(--text);overflow-wrap:break-word}
ul.colllist .prc{font-variant-numeric:tabular-nums;font-weight:700;overflow-wrap:break-word}
ul.colllist.noprice .prc{display:none}
ul.colllist .pr{font-variant-numeric:tabular-nums}
ul.colllist .sub .lgh{display:block;font-weight:700}
ul.colllist .prc .s{font-weight:400}
@media (min-width:900px){ ul.colllist .sub .lgh{display:none} }
.collection .wdg form.inline{display:inline;margin:0}
.collection .wdg form.inline .btn{margin:0}
.notice.importing{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .75rem}
.notice.importing .itext{flex:1 1 14rem;min-width:0}
.notice.importing .btn{flex:0 0 auto;margin:0 0 0 auto}
.notice.importing .iprog{flex:1 1 100%;width:100%;height:8px;margin:0;border:0;border-radius:4px;
  appearance:none;-webkit-appearance:none;background:var(--surface-3);overflow:hidden;display:block}
.notice.importing .iprog::-webkit-progress-bar{background:transparent}
.notice.importing .iprog::-webkit-progress-value{background:var(--orange);border-radius:4px;
  transition:width .4s ease}
.notice.importing .iprog::-moz-progress-bar{background:var(--orange);border-radius:4px}
.notice.importing .iacts{display:flex;flex-wrap:wrap-reverse;justify-content:flex-end;gap:.5rem;flex:1 1 100%}
@media (scripting:none){ .notice.importing .iacts{flex-wrap:wrap} }
.notice.importing .iacts form{margin:0;display:flex;flex:1 1 17em;max-width:18em}
.notice.importing .iacts .btn{margin:0;flex:1 1 auto;justify-content:center}
ul.colllist .thumb{width:34px;height:48px;border-radius:3px;object-fit:cover;background:var(--surface-3);
  display:block}
ul.colllist .setc{min-width:0;overflow-wrap:break-word}
ul.colllist .qc{justify-self:start}
ul.colllist .tr.row{--qc-in:calc(max(44px,34px * var(--thumb-scale,1)) + .6rem)}
ul.colllist .th .qc{justify-self:start}
@media (max-width:899.98px){ ul.colllist .cardc .lg{display:none} }
@media (max-width:599.98px){
  ul.colllist .tr.row{grid-template-columns:var(--cols-sm);grid-template-rows:auto auto;align-items:start}
  ul.colllist .cardc{grid-column:1;grid-row:1;align-items:flex-start}
  ul.colllist .act{grid-column:2;grid-row:1}
  ul.colllist .tr.row:is(:not(.wide-word),.roomy) > .act{margin-bottom:-1rem}
  ul.colllist .cardc > .thumbbtn{margin-bottom:-1rem}
  ul.colllist .qc{grid-column:1 / span 2;grid-row:2;margin-top:.35rem;
    padding-left:var(--qc-in)}
  ul.colllist .qc.cel{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .6rem}
  ul.colllist .qc > .cl.cl.cl{display:inline;color:var(--text-muted);font-size:.9rem}
  ul.colllist.colllist.colllist .sub{display:none} ul.colllist .smline{display:block} }
@container (max-width:38em){
  ul.colllist .qc.cel{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .6rem}
  ul.colllist .qc > .cl.cl.cl{display:inline;color:var(--text-muted);font-size:.9rem} }
@container (max-width:22em){
  ul.colllist .tr.row{--qc-in:0px;grid-template-columns:minmax(0,1fr) var(--ctl-icon)}
  ul.colllist .cardc{grid-column:1 / -1;align-items:flex-start}
  ul.colllist .act{grid-column:2;grid-row:2;align-self:end}
  ul.colllist .qc{grid-column:1;padding-left:0}
  ul.colllist.colllist.colllist .tr.row.roomy.roomy > .cardc{grid-column:1 / -1}
  ul.colllist.colllist .tr.row.roomy{--dots-up:max(-.5rem,(1.4rem - var(--ctl)) / 2)}
  ul.colllist .tr.row.roomy.roomy > .cardc .name{margin-right:calc(var(--ctl-icon) + .4rem);
    padding-bottom:calc(var(--ctl) + 2px + var(--dots-up) - 1.4rem)}
  ul.colllist.colllist .tr.row.roomy.roomy > .act{grid-row:1;align-self:start;
    margin-top:var(--dots-up)}
  ul.colllist .tr.row.roomy.roomy.roomy > .qc{grid-column:1 / -1} }
@container (max-width:69.5rem){
  ul.colllist.noprice:has(> .wide-word) > .th{display:none}
  ul.colllist.noprice .tr.row.wide-word{grid-template-columns:minmax(0,1fr) var(--ctl-icon)}
  ul.colllist.noprice .tr.row.wide-word .cardc{grid-column:1 / -1;align-items:flex-start}
  ul.colllist.noprice .tr.row.wide-word .act{grid-column:2;grid-row:2;align-self:end}
  ul.colllist.noprice .tr.row.wide-word.roomy .cardc{grid-column:1}
  ul.colllist.noprice .tr.row.wide-word.roomy .act{grid-row:1;align-self:start}
  ul.colllist.noprice .tr.row.wide-word .qc{grid-column:1;grid-row:2;margin-top:.35rem;
    padding-left:var(--qc-in)}
  ul.colllist.noprice .tr.row.wide-word .cardc > .thumbbtn{margin-bottom:-1rem}
  ul.colllist.noprice .tr.row.wide-word .qc.cel{display:flex;flex-wrap:wrap;
    align-items:center;gap:.25rem .6rem}
  ul.colllist.noprice .tr.row.wide-word .qc > .cl.cl.cl{display:inline;
    color:var(--text-muted);font-size:.9rem} }
@container (max-width:77.75rem){
  ul.colllist:not(.noprice):has(> .wide-word) > .th{display:none}
  ul.colllist:not(.noprice) .tr.row.wide-word{grid-template-columns:minmax(0,1fr) var(--ctl-icon)}
  ul.colllist:not(.noprice) .tr.row.wide-word .cardc{grid-column:1 / -1;align-items:flex-start}
  ul.colllist:not(.noprice) .tr.row.wide-word .act{grid-column:2;grid-row:2;align-self:end}
  ul.colllist:not(.noprice) .tr.row.wide-word.roomy .cardc{grid-column:1}
  ul.colllist:not(.noprice) .tr.row.wide-word.roomy .act{grid-row:1;align-self:start}
  ul.colllist:not(.noprice) .tr.row.wide-word .qc{grid-column:1;grid-row:2;margin-top:.35rem;
    padding-left:var(--qc-in)}
  ul.colllist:not(.noprice) .tr.row.wide-word .cardc > .thumbbtn{margin-bottom:-1rem}
  ul.colllist:not(.noprice) .tr.row.wide-word .qc.cel{display:flex;flex-wrap:wrap;
    align-items:center;gap:.25rem .6rem}
  ul.colllist:not(.noprice) .tr.row.wide-word .qc > .cl.cl.cl{display:inline;
    color:var(--text-muted);font-size:.9rem} }
@container (max-width:22em){
  ul.colllist.colllist.colllist.colllist .cardc > .thumbbtn{margin-bottom:0}
  ul.colllist.colllist.colllist .tr.row:not(.roomy) > .act{margin-bottom:0} }
.loadmore{display:flex;flex-direction:column;align-items:center;gap:.4rem;margin:.5rem 0 1.25rem}
.loadmore .btn{margin:0;min-width:min(12rem,calc(100vw - 2rem))}
.loadmore p{margin:0}
.col-nomatch[hidden]{display:none}
.coll-empty{text-align:center;padding:2rem 1rem}
.coll-empty .actions{justify-content:center}
.coll-empty .actions .btn{margin:0}
.mtgbox .body .coltabs [role=tab] svg{margin-right:.3rem}
.mtgbox .body .fl{display:grid;grid-template-columns:1fr 1fr;gap:.6rem .75rem}
.mtgbox .body .fl > .field.field{margin:0}
.mtgbox .body .fl .span,.mtgbox .body .fl .tags{grid-column:1 / -1}
.mtgbox .body .fl .check{margin:0 0 .5rem}
.fl .tags > legend{padding:0}
.mtgbox .body .tagline{display:flex;flex-wrap:wrap;gap:.3rem}
.mtgbox .body .dsub{margin:0 0 .6rem}
.mtgbox .body .importform{display:grid;gap:.6rem}
.mtgbox .body .importform p{margin:0}
.mtgbox .body .filepick{display:flex;flex-wrap:wrap;align-items:baseline;gap:.5rem}
.mtgbox .body .filepick .btn{margin:0}
@media (max-width:420px){ .mtgbox .body .fl{grid-template-columns:1fr} }
.collection details.csvhelp{margin:0 0 1rem;container-type:inline-size}
.collection details.csvhelp > summary .t{min-width:0;overflow-wrap:break-word}
.csvhelp .tbl{overflow-x:auto;max-width:min(100%,40rem)}
.csvhelp table{border-collapse:collapse;width:100%;font-size:.95rem}
.csvhelp th,.csvhelp td{text-align:left;vertical-align:top;padding:.4rem .5rem;overflow-wrap:break-word;
  border-bottom:1px solid var(--border-soft)}
.csvhelp thead th{background:var(--surface-2)}
.csvhelp tbody th{font-weight:700}
"""
COLLECTION_CSS += stack_css("ul.colllist:not(.noprice)", 77.75, 46, 38, extra=COLLLIST_STACKED) + stack_css(
    "ul.colllist.noprice", 69.5, 46, 38, extra=COLLLIST_STACKED
)


def _price_clock() -> float:
    from . import prices

    return prices.now()


def add_collection(server: MCPServer, state: AppState) -> CollectionService:
    service = CollectionService(state.decks, getattr(state, "scan", None))
    state.collection = service
    add_collection_routes(server, state, service)
    add_collection_tools(server, service)
    return service


def add_collection_routes(server: MCPServer, state: AppState, service: CollectionService) -> None:
    s = state.settings

    def page(
        title: str,
        body: str,
        *,
        sub: str,
        sid: str | None,
        status: int = 200,
        scripts: bool = False,
        heading: bool = True,
    ) -> Response:
        user = state.db.get_user(sub) or {}
        admin = bool(s.admin_group and s.admin_group in (user.get("groups") or []))
        resp = render(
            title,
            body,
            site=s.server_name,
            status=status,
            signed_in=True,
            csrf=_csrf(s, sid),
            admin=admin,
            sub=sub,
            wide=True,
            heading=heading,
            body_class="collection",
            current="/collection",
            head_extra=f"{stylesheet_link('deck.css')}<style>{CARDS_CSS}{COLLECTION_CSS}{VISIBILITY_CSS}</style>"
            + (
                "<script src='/static/cardview.js' defer></script>"
                "<script src='/static/searchpanel.js' defer></script>"
                "<script src='/static/deck.js' defer></script><script "
                "src='/static/collection.js' defer></script>"
                "<script src='/static/filepick.js' defer></script>"
                "<script src='/static/form-number.js' defer></script>"
                if scripts
                else ""
            ),
        )
        resp.headers["Content-Security-Policy"] = COLLECTION_CSP
        return resp

    async def form(request: Request) -> dict[str, str]:
        from urllib.parse import parse_qs

        raw = await read_limited(request, IMPORT_FORM_BYTES)
        if raw is None:
            return {"too_long": "1"}
        fields = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
        return {k: ("\n".join(v) if k in ("sel", "tags") else v[0]) for k, v in fields.items()}

    def check_csrf(sid: str | None, data: dict[str, str]) -> bool:
        return csrf_form_ok(s, sid, data)

    answers = Answers()
    forms = Forms()

    def api_user(request: Request, *, write: bool) -> tuple[str, str] | Response:
        sub, sid = browser_session(state, request)
        if not sub or not sid:
            return JSONResponse(
                {"ok": False, "error": "unauthenticated", "login": "/login?next=/collection"},
                401,
                headers=NO_STORE,
            )
        if write:
            if not csrf_header_ok(s, sid, request):
                return JSONResponse(
                    {"ok": False, "error": "csrf", "message": "Reload the page and try again."},
                    403,
                    headers=NO_STORE,
                )
        elif not prefs.from_this_site(request):
            return JSONResponse({"ok": False, "error": "cross_site"}, 403, headers=NO_STORE)
        return sub, sid

    async def json_body(request: Request) -> dict[str, Any] | Response:
        raw = await read_limited(request, 2_000_000)
        if raw is None:
            return JSONResponse({"ok": False, "error": "too_large"}, 413, headers=NO_STORE)
        try:
            data = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "bad JSON"}, 400, headers=NO_STORE
            )
        if not isinstance(data, dict):
            return JSONResponse(
                {"ok": False, "error": "invalid", "message": "expected an object"}, 400, headers=NO_STORE
            )
        return data

    results: dict[str, tuple[str, float, dict[str, Any]]] = {}

    def keep_result(sub: str, result: dict[str, Any]) -> str:
        now = time.monotonic()
        for k in [k for k, (_, t, _) in results.items() if now - t > IMPORT_RESULT_TTL]:
            results.pop(k, None)
        while len(results) >= IMPORT_RESULTS_MAX:
            results.pop(next(iter(results)))
        token = secrets.token_urlsafe(12)
        results[token] = (sub, now, result)
        return token

    def take_result(sub: str, token: str | None) -> dict[str, Any] | None:
        hit = results.get(token or "")
        if hit is None or hit[0] != sub:
            return None
        results.pop(token or "", None)
        return hit[2] if time.monotonic() - hit[1] <= IMPORT_RESULT_TTL else None

    left_out_files = LeftOutFiles()

    bulk_undos = service.bulk_undos
    BULK_DOES = ("condition", "finish", "tags", "addtag", "remove")
    BULK_SAID = {
        "condition": "Condition set",
        "finish": "Finish set",
        "tags": "Tags set",
        "addtag": "Tag added",
    }

    def bulk_rows(data: dict[str, str]) -> list[tuple[int, str, int | None]]:
        rows: list[tuple[int, str, int | None]] = []
        for line in (data.get("sel") or "").split("\n"):
            which, _, name = line.strip().partition(" ")
            rid, _, seen = which.partition(":")
            if is_digits(rid) and 0 < int(rid) < 10**12:
                shown = int(seen) if is_digits(seen) and len(seen) < 8 else None
                rows.append((int(rid), _clean(name, 200), shown))
        return rows

    def bulk_notice(
        sub: str,
        kind: str,
        message: str,
        *,
        undo: str = "",
        left: list[tuple[int, str, int | None]] | None = None,
    ) -> str:
        lines = [f"{rid}{'' if shown is None else f':{shown}'} {name}" for rid, name, shown in left or []]
        token = keep_result(sub, {"message": message, "kind": kind, "undo": undo, "left": lines})
        return f"{'ok' if kind == 'ok' else 'err'}=bulk&t={token}"

    def _cards(n: int) -> str:
        return f"{n} card" if n == 1 else f"{n} cards"

    def _keep_undo(sub: str, items: list[dict[str, Any]]) -> str:
        now = time.monotonic()
        for k in [k for k, (_, t, _) in bulk_undos.items() if now - t > BULK_UNDO_TTL]:
            bulk_undos.pop(k, None)
        while len(bulk_undos) >= IMPORT_RESULTS_MAX:
            bulk_undos.pop(next(iter(bulk_undos)))
        for item in items:
            if "if_gone" in item:
                service.leave_undos(sub, item["if_gone"])
        token = secrets.token_urlsafe(18)
        bulk_undos[token] = (sub, now, items)
        return token

    def not_done(
        sub: str, exc: CollectionError, left: list[tuple[int, str, int | None]] | None = None
    ) -> str:
        said = limit_words(exc)
        if not said and not left:
            return "err=lookup"
        return bulk_notice(sub, "error", said or outage("unavailable", again=True), left=left)

    def to_put_back(row: dict[str, Any], tags: list[dict[str, Any]]) -> dict[str, Any]:
        ids, _missing = collection_tags.ids_for([str(t) for t in row.get("tags") or []], tags)
        return {
            "name": row["name"],
            "set": row.get("set") or "",
            "collector_number": row.get("collector_number") or "",
            "scryfall_id": row.get("scryfall_id") or "",
            "card_id": row.get("archidekt_card_id"),
            "quantity": row.get("quantity") or 1,
            "finish": row.get("finish") or "nonfoil",
            "condition": row.get("condition") or "",
            "language": row.get("lang") or "EN",
            "tag_ids": ids,
            "tags": list(row.get("tags") or []),
            "purchase_price": row.get("purchase_price"),
        }

    async def removed_notice(sub: str, row: dict[str, Any]) -> str:
        text = f"“{row['name']}” removed from your binder."
        tags: list[dict[str, Any]] = []
        if row.get("tags"):
            try:
                tags = await service.tags(sub)
            except CollectionError:
                row = {**row, "tags_unread": True}
        if row.get("tags_unread"):
            text += " Undo brings it back without its tags, because they could not be read from Archidekt."
        return bulk_notice(sub, "ok", text, undo=_keep_undo(sub, [to_put_back(row, tags)]))

    async def unsure_notice(sub: str, rid: int, exc: CollectionError) -> str:
        if exc.record is None:
            return bulk_notice(sub, "error", str(exc))
        row = await service.removed_out(sub, exc.record)
        try:
            tags = await service.tags(sub) if row.get("tags") else []
        except CollectionError:
            tags = []
        item = {**to_put_back(row, tags), "if_gone": rid}
        text = f"“{row['name']}”: {exc} {LOOKS_FIRST}"
        return bulk_notice(sub, "error", text, undo=_keep_undo(sub, [item]))

    async def bulk_change(sub: str, data: dict[str, str]) -> str:
        doing = data.get("do", "")
        rows = bulk_rows(data)
        if doing not in BULK_DOES:
            return "err=invalid"
        if not rows:
            return bulk_notice(sub, "error", "Tick a card first.")
        if len(rows) > MAX_BULK_ROWS:
            return bulk_notice(
                sub,
                "error",
                f"Select changes at most {MAX_BULK_ROWS} cards at a time. Tick fewer and go on with "
                "the rest after.",
                left=rows,
            )
        fields: dict[str, Any] = {}
        if doing == "condition":
            if data.get("condition", "") not in CONDITIONS:
                return "err=invalid"
            fields["condition"] = data.get("condition", "")
        elif doing == "finish":
            if data.get("finish") not in FINISHES:
                return "err=invalid"
            fields["finish"] = data["finish"]
        elif doing == "tags":
            fields["tags"] = [t for t in (data.get("tags") or "").split("\n") if t.strip()]
        elif doing == "addtag":
            fields["add_tags"] = [t for t in (data.get("tags") or "").split("\n") if t.strip()]
            if not fields["add_tags"]:
                return bulk_notice(sub, "error", "Choose a tag first.", left=rows)
        done = 0
        failed: list[str] = []
        kept: list[dict[str, Any]] = []
        tags: list[dict[str, Any]] = await service.tags(sub) if doing == "remove" else []
        sent: dict[int, list[int]] = {}
        changed: dict[int, dict[str, Any]] = {}

        def undo_token() -> str:
            return _keep_undo(sub, kept) if kept else ""

        async def tags_checked() -> str:
            nonlocal done
            try:
                off, unread = await service.check_tags(sub, sent, changed)
            except CollectionError:
                return f" {TAGS_UNREAD}"
            done -= len(off)
            failed.extend(
                f"{changed[rid]['name']} (Archidekt does not show the tags that were sent)" for rid in off
            )
            return f" {TAGS_UNREAD}" if unread else ""

        for n, (rid, name, shown) in enumerate(rows):
            try:
                if doing == "remove":
                    out = await service.remove(sub, rid, name=name, seen=shown)
                    kept.append(to_put_back(out["removed"], tags))
                else:
                    got = await service.update(sub, rid, fields, name=name, check_tags=False)
                    changed[rid] = got["row"]
                    if "sent_tags" in got:
                        sent[rid] = got["sent_tags"]
                done += 1
            except CollectionError as exc:
                if exc.kind == "changed" and exc.quantity is not None:
                    failed.append(f"{name or rid} (your binder holds {exc.quantity} now, not {shown})")
                    continue
                if exc.kind in STOP_KINDS:
                    unsure = _may_have_landed(exc)
                    if not (done or failed or unsure):
                        raise
                    unread = await tags_checked()
                    text = (
                        f"{_cards(done)} {'removed' if doing == 'remove' else 'changed'}, then it stopped: "
                    )
                    text += refusals.sentence(exc)
                    if unsure:
                        text += (
                            f" “{name or rid}” was being sent when it stopped, so it may have gone "
                            "through too."
                        )
                        if exc.record is not None:
                            row = row_out(exc.record)
                            collection_tags.name_rows([row], [exc.record], tags)
                            kept.append({**to_put_back(row, tags), "if_gone": rid})
                            text += f" {LOOKS_FIRST}"
                    return bulk_notice(
                        sub,
                        "error",
                        text + unread + refusals.could_not_change(failed),
                        undo=undo_token(),
                        left=rows[n:],
                    )
                failed.append(f"{name or rid} ({str(exc).removesuffix(' Nothing was changed.').rstrip('.')})")
        if doing == "remove":
            text = f"{_cards(done)} removed from your binder."
            undo = undo_token()
        else:
            unread = await tags_checked()
            said = "Tags cleared" if doing == "tags" and not fields["tags"] else BULK_SAID[doing]
            text = f"{said} on {_cards(done)}.{unread}"
            undo = ""
        text += refusals.could_not_change(failed)
        return bulk_notice(sub, "ok" if done else "error", text, undo=undo)

    async def still_there(sub: str, item: dict[str, Any]) -> bool:
        try:
            await service._record(sub, int(item["if_gone"]), str(item["name"]))
        except CollectionError as exc:
            if exc.kind != "not_found":
                raise
            return False
        return True

    async def bulk_restore(sub: str, token: str | None) -> str:
        hit = bulk_undos.pop(token or "", None)
        if hit is None or hit[0] != sub or time.monotonic() - hit[1] > BULK_UNDO_TTL:
            return bulk_notice(sub, "error", "That Undo is no longer available.")
        out: dict[str, Any] = {}
        gone = 0
        items, still = [], []
        try:
            for item in hit[2]:
                if "if_gone" not in item or not await still_there(sub, item):
                    items.append({k: v for k, v in item.items() if k != "if_gone"})
                else:
                    still.append(str(item["name"]))
        except CollectionError as exc:
            text = f"Nothing was put back: {limit_words(exc) or refusals.sentence(exc)}"
            return bulk_notice(sub, "error", text, undo=_keep_undo(sub, hit[2]))
        stayed = f" {', '.join(still)} never left your binder." if still else ""
        if not items:
            return bulk_notice(sub, "ok", f"Nothing was put back.{stayed}")

        def count(n: int) -> None:
            nonlocal gone
            gone = n

        try:
            await service.add(
                sub,
                items,
                source="manual",
                trusted=True,
                limit=MAX_BULK_ROWS,
                result=out,
                on_item=count,
                skip_refused=True,
            )
        except CollectionError as exc:
            n = len(out.get("added") or [])
            unsure = exc.in_flight is not None
            refused = [items[int(s["index"])] for s in out.get("skipped") or []]
            rest = refused + items[gone + unsure :]
            text = f"{_cards(n)} put back in your binder, then it stopped: {refusals.sentence(exc)}"
            if unsure:
                text += (
                    f" “{items[gone]['name']}” was being sent when it stopped, so it may be back already; "
                    "check your binder for it."
                )
            if rest:
                text += f" Undo puts back the {'last one' if len(rest) == 1 else f'other {len(rest)}'}."
            return bulk_notice(sub, "error", text + stayed, undo=_keep_undo(sub, rest) if rest else "")
        n = len(out["added"])
        text = f"{_cards(n)} are back in your binder." if n != 1 else "1 card is back in your binder."
        undo = ""
        if out["skipped"]:
            text += refusals.could_not_change(
                [f"{items[int(s['index'])]['name']} ({str(s['note']).rstrip('.')})" for s in out["skipped"]],
                "put back",
            )
            text += " Undo tries again."
            undo = _keep_undo(sub, [items[int(s["index"])] for s in out["skipped"]])
        if own := [str(a["name"]) for a in out["added"] if a.get("not_back")]:
            text += " " + not_back_text(", ".join(own))
        return bulk_notice(sub, "error" if undo or not n else "ok", text + stayed, undo=undo)

    from . import collection_bulk

    jobs = collection_bulk.BulkJobs(service)
    state.collection_jobs = jobs

    def import_text(job: dict[str, Any]) -> str:
        done, of = int(job["done"]), int(job["total"])
        what = (
            "Putting your binder back" if job["kind"] == "restore" else "Importing your list into your binder"
        )
        noun = "entries" if job["kind"] == "restore" else "lines"
        if job["state"] == "paused":
            return (
                f"Paused at {done:,} of {of:,} {noun}: your account has used most of its Archidekt actions "
                f"for now, or {outage('slow_down')} It goes on by itself when there is room, and keeps some "
                "back for your own changes."
            )
        if job["state"] == "stopped":
            reason = str((job.get("result") or {}).get("stopped") or "it could not go on").rstrip(".")
            restore = job["kind"] == "restore"
            n = int(job_result(job).get("cards") or 0)
            line = "entry" if restore else "line"
            said = (
                f"{'Put back' if restore else 'Imported'} {n:,} {'card' if n == 1 else 'cards'}, then the "
                f"{'restore' if restore else 'import'} stopped at {line} {done + 1:,} of {of:,}: {reason}."
            )
            if (job.get("result") or {}).get("in_flight"):
                return (
                    f"{said} That {line}'s card was being sent when it stopped, so it may already be "
                    "in your binder; everything before it is. Resume checks your binder for it first, "
                    "so it is never added twice."
                )
            return f"{said} Everything before that is in your binder. Resume carries on from there."
        if job["state"] == "done":
            return f"Finished: {done:,} of {of:,} {noun} done."
        return f"{what}: {done:,} of {of:,} {noun} done. You can leave this page; it goes on."

    def import_strip(job: dict[str, Any], csrf: str) -> str:
        jid = _esc(job["id"])
        done, of = int(job["done"]), max(1, int(job["total"]))
        bar = (
            f"<progress class='iprog' max='{of}' value='{done}' aria-label='Lines done'>"
            f"{done} of {of}</progress>"
        )
        if job["state"] == "stopped":
            hidden = (
                f"<input type='hidden' name='csrf' value='{_esc(csrf)}'><input type='hidden' name='job' "
                f"value='{jid}'>"
            )
            return (
                f"<div class='notice warn importing stopped' role='alert' data-import-stopped='{jid}'>"
                f"<span class='itext'>{_esc(import_text(job))}</span>{bar}"
                "<span class='iacts' data-keep-order>"
                f"<form method='post' action='/collection' class='inline'>{hidden}"
                "<button type='submit' name='action' value='import_done' class='btn'>"
                "Stop here and show what went in</button></form>"
                f"<form method='post' action='/collection' class='inline'>{hidden}"
                "<button type='submit' name='action' value='import_resume' class='btn btn-primary'>"
                f"{icon('refresh')}Resume</button></form></span></div>"
            )
        return (
            f"<div class='notice ok importing' role='status' data-import='{jid}'>"
            f"<span class='ui-spin' aria-hidden='true'></span><span class='itext'>{_esc(import_text(job))}"
            f"</span>{bar} "
            + ui.button_link("Refresh", f"/collection?import={jid}", icon_name="refresh")
            + "</div>"
        )

    def job_result(job: dict[str, Any]) -> dict[str, Any]:
        items = job["items"]
        result = job.get("result") or {}
        done = int(job["done"])
        got = import_result(items[:done], result)
        if job["state"] != "done":
            if isinstance(sent := result.get("in_flight"), dict):
                got["unsure"] = str(sent.get("name") or "")
            got.update(
                stopped=str(result.get("stopped") or "you stopped it"),
                stopped_at=done + 1,
                of=int(job["total"]),
            )
        if job["kind"] == "restore":
            got["restore"] = True
        return got

    def held_view(held: dict[str, Any], lq: dict[str, Any], view: str | None) -> dict[str, Any]:
        got, whole = dict(held["got"]), dict(held["whole"])
        added = held.get("added") if isinstance(held.get("added"), dict) else {}
        have = {r.get("id") for r in got.get("rows") or [] if isinstance(r, dict)}
        ids = [i for i in added.get("ids") or [] if i not in have]
        kept = added.get("rows") or {}
        removed = len(held.get("removed") or [])
        binder = max(0, int(whole.get("count") or 0) - removed + len(ids))
        filtered = bool(lq["q"] or lq["tag"])
        needle = lq["q"].casefold()

        def fits(r: dict[str, Any]) -> bool:
            if needle and needle not in str(r.get("name") or "").casefold():
                return False
            return not lq["tag"] or any(
                collection_tags.same_name(str(t), lq["tag"]) for t in r.get("tags") or []
            )

        fallback = lq["sort"] == "price" and got.get("out") is not None and not lq["tag"]
        newest_order = bool(lq["tag"]) or (lq["dir"] == "desc" and (lq["sort"] == "added" or fallback))
        newest = newest_order and not lq["offset"]
        rows_kept = [kept[str(i)] for i in reversed(ids) if str(i) in kept]
        matching = [r for r in rows_kept if fits(r)]
        unknown = len(ids) - len(rows_kept)
        shown_rows: list[dict[str, Any]] = []
        if newest:
            shown_rows = [{**r, "held_added": True} for r in matching]
            for r in shown_rows:
                r.pop("price", None)
            if priced():
                service.binder.with_prices(shown_rows)
            out_n = unknown
        else:
            out_n = len(matching) + unknown
        got["rows"] = shown_rows + list(got.get("rows") or [])
        if isinstance(got.get("shown"), int):
            got["shown"] += len(shown_rows)
        got["total"] = int(got.get("total") or 0) + len(shown_rows) if filtered else binder
        rows_now = [{**r, "held_added": True} for r in rows_kept] + list(whole.get("rows") or [])
        whole["count"] = binder
        whole["rows"] = rows_now
        if len(rows_now) < binder:
            whole["has_next"] = True
        line = ""
        if out_n:
            cards = f"{out_n:,} {'card' if out_n == 1 else 'cards'} you added"
            verb = "isn\u2019t" if out_n == 1 else "aren\u2019t"
            if newest:
                text = f"{cards} since {verb} shown here: the newest {HELD_ADDED_ROWS:,} are."
                line = strip(text, "info")
            else:
                where = "on this page" if newest_order else "in this order"
                from urllib.parse import urlencode

                qs = {k: lq[k] for k in ("q", "tag") if lq[k]} | {"sort": "added", "dir": "desc"}
                first = "/collection?" + urlencode(qs | ({"view": view} if view else {}))
                line = strip(
                    f"{_esc(cards)} {verb} shown {where}. <span class='u'>Show them first</span>",
                    "info",
                    html=True,
                    link=first,
                )
        return {"got": got, "whole": whole, "added": shown_rows, "line": line, "binder": binder}

    def strip(text: str, kind: str, *, html: bool = False, remember: str = "", link: str = "") -> str:
        x = (
            "<button type='button' class='nx' aria-label='Close' title='Close' data-dismiss>"
            f"{icon('x')}</button>"
        )
        body = text if html else _esc(text)
        if link:
            body = f"<a class='nt' href='{_esc(link)}'>{body}</a>"
        else:
            body = f"<div class='nt'>{body}</div>"
        out = ui.notice(
            f"{x}{body}",
            kind,
            html=True,
            role="alert" if kind == "error" else "status",
        )
        if remember:
            out = out.replace("<div class='notice", f"<div data-remember='{_esc(remember)}' class='notice", 1)
        return out

    def page_address(qp: Any) -> str:
        keep = [(k, v) for k, v in qp.multi_items() if k not in ("ok", "err", "t", "r", "add")]
        return "/collection" + (f"?{urlencode(keep)}" if keep else "")

    def notice(
        code: str | None, *, sub: str = "", token: str | None = None, csrf: str = "", back: str = ""
    ) -> str:
        if code == "bulk" and token:
            said = take_result(sub, token)
            if said is None or not said.get("message"):
                return ""
            text = _esc(str(said["message"]))
            undo = str(said.get("undo") or "")
            if undo and csrf:
                text += (
                    f" <form method='post' action='/collection' class='inline'>"
                    f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>{form_number()}"
                    "<input type='hidden' name='action' value='bulk_restore'>"
                    f"<input type='hidden' name='token' value='{_esc(undo)}'>"
                    f"<input type='hidden' name='next' value='{_esc(back or '/collection')}'>"
                    "<button type='submit' class='btn small'>Undo</button></form>"
                )
            if said.get("left"):
                text += f"<span hidden data-left='{_esc(json.dumps(said['left']))}'></span>"
            return strip(text, "ok" if said.get("kind") == "ok" else "error", html=True)
        if code == "added" and token:
            said = take_result(sub, token)
            if said is not None and said.get("message"):
                return strip(str(said["message"]), "ok")
        if code in ("imported", "nothingimported", "toomany", "unreadable") and token:
            result = take_result(sub, token)
            if result is not None:
                html = import_result_html(result, lambda text: left_out_files.keep(sub, text))
                kind = "error" if "notice error" in html[:40] else "ok"
                inner = re.sub(r"^<(p|div)[^>]*>", "", html.rstrip())
                inner = re.sub(r"</(p|div)>$", "", inner)
                return strip(inner, kind, html=True)
        msgs = {
            "added": "Added to your binder.",
            "removed": "Removed from your binder.",
            "updated": "Card details saved to your binder.",
            "nothing": "Nothing was added: no card matched. Check the name or pick a suggestion.",
            "nothingimported": "Nothing was imported: no card in the list was found.",
            "imported": "Imported into your binder.",
            "toomany": f"An import adds at most {MAX_IMPORT_ROWS:,} rows at a time. Split the file and "
            "import the rest after.",
            "busyimport": "One import runs at a time. This one goes on (or waits for Resume); start the "
            "next when it has ended.",
            "empty": "Your binder is already empty.",
            "unreadable": "That text is not a collection CSV or a card list the gateway can read.",
            "expired": "This form expired. Reload the page and try again.",
            "invalid": "That was not a valid request.",
            "lookup": outage("unavailable", again=True),
            "link": "Link your Archidekt account on the Account page first.",
            "writes": refusals.WRITES_OFF,
        }
        if not code or code not in msgs:
            return ""
        return strip(msgs[code], "ok" if code in ("added", "removed", "updated", "imported") else "error")

    state.collection_notice = notice

    def head(actions_html: str = "", *, sub: str = "", total: int | None = None) -> str:
        badges: dict[str, int] = {}
        if total is not None:
            badges["/collection"] = total
        if sub and priced():
            badges["/watchlist"] = state.prices.watch_count(sub)
        return ui.binder_head(
            "/collection", "Binder: Cards", PURPOSE, actions_html=actions_html, badges=badges
        )

    def problem(exc: CollectionError) -> str:
        if exc.kind in ("not_linked", "auth"):
            return (
                "<section class='panel coll-empty'><h2>Your binder lives on Archidekt</h2>"
                "<p>Link your Archidekt account to see it here. Your cards stay on Archidekt (your "
                "Archidekt collection).</p><div class='actions'>"
                + ui.button_link(
                    "Link Archidekt", "/account/details/archidekt", kind="primary", icon_name="account"
                )
                + "</div></section>"
            )
        return (
            f"<div id='col-notes'>{strip(str(exc), 'error')}</div>"
            "<section class='panel'><p class='muted'>Your binder is read live from Archidekt; when "
            "Archidekt is slow or down the page cannot show it.</p></section>"
        )

    def listing_query(qp: Any, request: Request | None = None, sub: str | None = None) -> dict[str, Any]:
        q = _clean(qp.get("q"), 80)
        if request is not None and sub:
            sort, direction = prefs.sort_choice(
                state.db,
                sub,
                request,
                "collection",
                sorts=SORTS,
                default="added",
                dirs=DIRECTION_WORDS,
                default_dir="desc",
            )
        else:
            sort = qp.get("sort") if qp.get("sort") in SORTS else "added"
            direction = qp.get("dir") if qp.get("dir") in DIRECTION_WORDS else "desc"
        try:
            offset = max(0, min(int(qp.get("offset") or 0), 1_000_000))
        except ValueError:
            offset = 0
        if not offset and qp.get("page"):
            try:
                offset = (max(1, min(int(qp.get("page")), 10_000)) - 1) * PAGE_SIZE
            except ValueError:
                offset = 0
        tag = _clean(qp.get("tag"), collection_tags.TAG_NAME_MAX)
        return {"q": q, "sort": sort, "dir": direction, "offset": offset, "tag": tag}

    def link_to(lq: dict[str, Any], view: str | None, offset: int, *, api: bool = False) -> str:
        from urllib.parse import urlencode

        qs: dict[str, Any] = {}
        if lq["q"]:
            qs["q"] = lq["q"]
        if lq.get("tag"):
            qs["tag"] = lq["tag"]
        if lq["sort"] != "added":
            qs["sort"] = lq["sort"]
            if lq["dir"] != "desc":
                qs["dir"] = lq["dir"]
        if view:
            qs["view"] = view
        if offset:
            qs["offset"] = offset
        base = "/collection/api/rows" if api else "/collection"
        return f"{base}?{urlencode(qs)}" if qs else base

    def priced() -> bool:
        return getattr(state, "prices", None) is not None

    def by_price(sub: str, lq: dict[str, Any]) -> bool:
        if lq["sort"] != "price" or not priced():
            return False
        info = service.binder.info(sub)
        return info is not None and info.get("read_at") is not None

    async def listing(sub: str, lq: dict[str, Any]) -> dict[str, Any]:
        offset = lq["offset"]
        if lq.get("tag"):
            got = await service.tagged(sub, lq["tag"], q=lq["q"], offset=offset, limit=SHOWN)
            rows = service.binder.with_prices([dict(r) for r in got["rows"]]) if priced() else got["rows"]
            shown = offset + len(rows)
            return {
                "out": None,
                "rows": rows,
                "total": got["total"],
                "shown": shown,
                "has_more": shown < got["total"],
                "tag": got,
            }
        if by_price(sub, lq):
            if service.binder.unfilled(sub):
                with contextlib.suppress(CollectionError):
                    await service.page(sub)
            got = service.binder.listing(
                sub, q=lq["q"], offset=offset, limit=SHOWN, descending=lq["dir"] == "desc"
            )
            total = got["total"]
            shown = offset + len(got["rows"])
            return {
                "out": None,
                "rows": got["rows"],
                "total": total,
                "shown": shown,
                "has_more": shown < total,
            }
        if lq["sort"] == "price":
            lq = {**lq, "sort": "added"}
        page_no = offset // PAGE_SIZE + 1
        start = offset % PAGE_SIZE
        out = await service.page(
            sub, page=page_no, q=lq["q"], sort=lq["sort"], descending=lq["dir"] == "desc"
        )
        rows = out["rows"][start : start + SHOWN]
        if priced():
            rows = service.binder.with_prices([dict(r) for r in rows])
        total = int(out["count"])
        shown = offset + len(rows)
        has_more = start + SHOWN < len(out["rows"]) or bool(out["has_next"])
        return {"out": out, "rows": rows, "total": total, "shown": shown, "has_more": has_more}

    def more_html(lq: dict[str, Any], view: str | None, got: dict[str, Any]) -> str:
        total = got["total"]
        if got["has_more"]:
            return ui.load_more(
                link_to(lq, view, got["shown"]), text="Load more cards", shown=got["shown"], total=total
            )
        return ui.load_more("", done=ui.all_shown(total, "entry", "entries"))

    @server.custom_route("/collection", methods=["GET"], include_in_schema=False)
    async def collection_page(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/collection")
        qp = request.query_params
        lq = listing_query(qp, request, sub)
        view, remember = prefs.view_choice(state.db, sub, request, "collection", ("grid", "list"), "grid")
        view_in_link = view if qp.get("view") in ("grid", "list") else None
        csrf = _csrf(s, sid) or ""
        result = qp.get("ok") or qp.get("err")
        add_tab = (
            "import"
            if qp.get("add") == "import"
            or result
            in (
                "nothingimported",
                "imported",
                "toomany",
                "unreadable",
            )
            else "add"
        )
        open_add = bool(qp.get("add")) or result in (
            "added",
            "nothing",
            "nothingimported",
            "imported",
            "toomany",
            "unreadable",
        )
        notes = notice(result, sub=sub, token=qp.get("r") or qp.get("t"), csrf=csrf, back=page_address(qp))
        if priced():
            service.binder.seen(sub, _price_clock())
            value = service.binder.value(sub)
            reading = sub in state.prices.first_reads
            if lq["sort"] == "price" and value is None:
                notes += strip(
                    "Price sort starts after the daily price check; until then, newest first.",
                    "ok",
                    remember="price-sort",
                )
        else:
            value, reading = None, False
        job = jobs.job(sub)
        if job is not None and job["state"] == "done":
            jobs.finish(sub)
            said = job_result(job)
            code = "ok=imported" if said.get("added") else "err=nothingimported"
            return RedirectResponse(f"/collection?{code}&r={keep_result(sub, said)}", status_code=303)
        if job is not None:
            notes = import_strip(job, _csrf(s, sid) or "") + notes
        elif qp.get("import"):
            notes = (
                strip("That import is no longer running. The cards it added are in your binder.", "ok")
                + notes
            )
        profile_read = asyncio.ensure_future(profile_or_none(state.decks, sub))
        last_key = ("binder", json.dumps(lq, sort_keys=True, default=str))
        held: tuple[float, Any] | None = None
        added_rows: list[dict[str, Any]] = []
        added_line = ""
        try:
            got = await listing(sub, lq)
            whole = (
                got["out"]
                if got["out"] is not None
                and not lq["q"]
                and lq["sort"] in ("added", "price")
                and not lq["offset"]
                else await service.page(sub)
            )
        except CollectionError as exc:
            notes_html = f"<div id='col-notes'>{notes}</div>" if notes else ""
            if (plan := busy_plan(exc)) is not None and (held := state.decks.short_reads.last(sub, last_key)):
                got, whole = held[1]["got"], held[1]["whole"]
                amended = bool(held[1].get("amended"))
                seen = held_view(held[1], lq, view_in_link)
                got, whole = seen["got"], seen["whole"]
                added_rows, added_line = seen["added"], seen["line"]
                notes = (
                    held_html(
                        exc,
                        held[0],
                        "your binder",
                        same_url(request),
                        amended=amended,
                        added=bool(added_rows),
                    )
                    + added_line
                    + notes
                )
            elif plan is not None:
                busy = page(
                    "Binder",
                    head() + notes_html + busy_body(plan, same_url(request), "your binder"),
                    sub=sub,
                    sid=sid,
                    status=plan.status,
                    heading=False,
                )
                busy.headers.update(busy_headers(plan))
                return busy
            else:
                status = 200 if exc.kind in ("not_linked", "auth") else _STATUS.get(exc.kind, 400)
                return page(
                    "Binder",
                    head() + notes_html + problem(exc),
                    sub=sub,
                    sid=sid,
                    status=status,
                    heading=False,
                )
        else:
            state.decks.short_reads.keep_last(sub, last_key, {"got": got, "whole": whole})
        rows = got["rows"]
        tag_names = [str(t["name"]) for t in whole.get("tags") or [] if t.get("name")]
        tag_colors = tag_colors_of(whole.get("tags"))
        if got.get("tag") is not None and not got["tag"]["known"]:
            notes += strip(f"You have no binder tag called “{lq['tag']}”.", "error")
        elif got.get("tag") is not None and not got["tag"]["complete"]:
            most = collection_tags.WHOLE_PAGES * collection_tags.WHOLE_PAGE_SIZE
            notes += strip(
                "Your binder is larger than the gateway reads at once: the tag filter shows the "
                f"tagged cards among your newest {most:,}.",
                "ok",
            )
        link = state.db.get_link(sub) or {}
        arch_user = str(link.get("archidekt_user_id") or "")
        live = "<p class='sr-only' id='live' role='status' aria-live='polite'></p>"
        details_row: dict[str, Any] | None = None
        if qp.get("details"):
            try:
                rid = _rid(qp.get("details"))
                details_row = next((r for r in rows if int(r["id"]) == rid), None)
                if details_row is None:
                    rec = await service._record(sub, rid)
                    details_row = row_out(rec)
                    collection_tags.name_rows([details_row], [rec], list(whole.get("tags") or []))
            except CollectionError:
                details_row = None
        details_box = details_box_html(
            details_row, csrf, open=details_row is not None, all_tags=tag_names, tag_colors=tag_colors
        )
        restore_box = ""
        if qp.get("restore"):
            snap = binder_copy(sub, str(qp.get("restore")))
            if snap is None:
                notes += strip("That copy of your binder is no longer kept.", "error")
            else:
                copies = sum(int(i["quantity"]) for i in collection_bulk.restore_items(snap))
                restore_box = restore_box_html(str(snap["id"]), csrf, now=int(whole["count"]), copies=copies)
        add_box = add_box_html(
            csrf, tab=add_tab, open=open_add, defaults=prefs.choices(state.db, sub, prefs.BINDER_ADD)
        )
        vis = collection_visibility(
            await profile_read,
            csrf,
            sub,
            stamp=press_stamp(state.settings, sub),
            open_box=bool(qp.get("visibility")),
            ok=qp.get("ok") or "",
        )
        if not rows and not lq["q"] and not lq["offset"] and not lq["tag"] and not added_line:
            body = (
                head(sub=sub, total=0)
                + vis
                + f"<div id='col-notes'>{notes}</div>"
                + "<section class='panel coll-empty'><h2>No cards yet</h2>"
                "<p>Scan a pile, or add cards by name.</p><div class='actions'>"
                + ui.button_link("Scan cards", "/scan", kind="primary", icon_name="camera")
                + ui.box_opener("Add by name", "/collection?add=1", "col-add", icon_name="plus")
                + ui.box_opener(
                    "Import a list", "/collection?add=import", "col-add", icon_name="list", cls="imp"
                )
                + "</div></section>"
                + live
                + export_help_html()
                + add_box
                + restore_box
            )
        else:
            clear_form = (
                "<form method='post' action='/collection' class='clearf'>"
                f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>"
                f"<button type='submit' class='danger' name='action' value='clear'>{icon('trash')} "
                "Clear binder…</button></form>"
            )
            more = (
                "<details class='dd colmore'><summary class='btn' aria-haspopup='menu'>"
                f"{icon('more')} More</summary><div class='menu'>"
                f"<a href='/collection/export.csv'>{icon('download')} Export CSV</a>{clear_form}"
                "</div></details>"
            )
            acts = (
                ui.box_opener("Add cards", "/collection?add=1", "col-add", kind="primary", icon_name="plus")
                + more
            )
            cards = (
                list_html(rows, csrf, view=view, tag_colors=tag_colors)
                if rows
                else (
                    f"<ul class='{'cardgrid collgrid' if view == 'grid' else 'ui-table colllist'}' "
                    "id='cards' hidden></ul>"
                )
            )
            body = (
                head(acts, sub=sub, total=int(whole["count"]))
                + vis
                + f"<div id='col-notes'>{notes}</div>"
                + widgets_html(
                    whole,
                    arch_user,
                    value=value,
                    reading=reading,
                    priced=priced(),
                    csrf=csrf,
                    failed=priced() and sub in state.prices.first_read_failed,
                )
                + panel_html(
                    q=lq["q"],
                    sort=lq["sort"],
                    direction=lq["dir"],
                    view=view,
                    count=got["total"],
                    priced=priced(),
                    tags=tag_names,
                    tag=lq["tag"],
                )
                + live
                + cards
                + f"<p class='muted col-nomatch'{' hidden' if rows or added_line else ''}>"
                "No cards match that filter.</p>"
                + more_html(lq, view_in_link, got)
                + bulk_html(csrf, same_url(request), tag_names, tag_colors)
                + export_help_html()
                + add_box
                + details_box
                + restore_box
            )
        resp = page("Binder", body, sub=sub, sid=sid, scripts=True, heading=False)
        if remember:
            prefs.remember_view(
                state.db, sub, resp, "collection", view, secure=s.public_url.startswith("https://")
            )
        return resp

    @server.custom_route("/collection/api/rows", methods=["GET"], include_in_schema=False)
    async def api_rows(request: Request) -> Response:
        who = api_user(request, write=False)
        if isinstance(who, Response):
            return who
        sub, sid = who
        qp = request.query_params
        lq = listing_query(qp, request, sub)
        view = qp.get("view") if qp.get("view") in ("grid", "list") else "grid"
        try:
            got = await listing(sub, lq)
        except CollectionError as exc:
            return _fail(exc)
        csrf = _csrf(s, sid) or ""
        try:
            tags = got["out"]["tags"] if got["out"] is not None else await service.tags(sub)
        except CollectionError:
            tags = []
        colors = tag_colors_of(tags)
        html = "".join(row_html(r, csrf, view=view, tag_colors=colors) for r in got["rows"])
        total = got["total"]
        return JSONResponse(
            {
                "ok": True,
                "html": html,
                "shown": got["shown"],
                "total": total,
                "has_more": got["has_more"],
                "next": link_to(lq, view, got["shown"]) if got["has_more"] else "",
                "count_text": f"{total:,} {'entry' if total == 1 else 'entries'}",
                "more": more_html(lq, view if qp.get("view") in ("grid", "list") else None, got),
                "done": "" if got["has_more"] else ui.all_shown(total, "entry", "entries"),
            },
            headers=NO_STORE,
        )

    def remember_add(sub: str, data: dict[str, Any]) -> None:
        choice = {
            "finish": data.get("finish") if data.get("finish") in FINISHES else "nonfoil",
            "condition": data.get("condition") if data.get("condition") in CONDITIONS[1:] else "NM",
            "language": data.get("language") if data.get("language") in LANGUAGES else "EN",
        }
        prefs.save(state.db, sub, prefs.BINDER_ADD, choice)

    def with_defaults(sub: str, items: Any) -> Any:
        kept = prefs.choices(state.db, sub, prefs.BINDER_ADD)
        if not kept or not isinstance(items, list):
            return items
        out = []
        for item in items:
            if isinstance(item, dict):
                skip = {"finish"} if "foil" in item else set()
                item = {**{k: v for k, v in kept.items() if k not in skip and not item.get(k)}, **item}
            out.append(item)
        return out

    @server.custom_route("/collection", methods=["POST"], include_in_schema=False)
    async def collection_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/collection")
        data = await form(request)
        back = _safe_next(data.get("next") or "/collection")
        if not back.startswith(("/collection", "/binder")):
            back = "/collection"
        if data.get("too_long"):
            return RedirectResponse("/collection?err=toomany", status_code=303)
        if not check_csrf(sid, data):
            return RedirectResponse(f"{back}{'&' if '?' in back else '?'}err=expired", status_code=303)
        if data.get("action") not in ("add", "import"):
            made, _before = await forms.once(
                sub,
                data,
                lambda: collection_change(sub, data, back),
                lambda r: "err=" not in r.headers.get("location", ""),
            )
            if made is not None:
                return made
            said = bulk_notice(
                sub,
                "error",
                "The gateway started again after this page was opened, so it is not known whether this was "
                "saved already. Nothing was changed now: this page shows what your binder holds.",
            )
            return RedirectResponse(f"{back}{'&' if '?' in back else '?'}{said}", status_code=303)
        made, before = await forms.once(
            sub, data, lambda: collection_change(sub, data, back), lambda r: form_went_in(r) is not None
        )
        if not before:
            return made
        what = "this list" if data["action"] == "import" else f"“{_clean(data.get('name'), 200)}”"
        sep = "&" if "?" in back else "?"
        if made is None:
            text = (
                f"The gateway started again after this page was opened, so it is not known whether {what} "
                "was added already. Nothing was added now, and what you sent is below: look at your binder, "
                "then send it again."
            )
            return page(
                "Add to binder",
                ui.notice(text, "error", role="alert") + send_again_html(data, _csrf(s, sid) or "", back),
                status=409,
                sub=sub,
                sid=sid,
            )
        went = form_went_in(made)
        if went is None:
            return made
        text = f"{what[:1].upper()}{what[1:]} was already added from this page, so nothing was added twice."
        return RedirectResponse(
            f"/collection?import={went}&{bulk_notice(sub, 'ok', text)}"
            if went and (jobs.job(sub) or {}).get("id") == went
            else f"{back}{sep}{bulk_notice(sub, 'ok', text)}",
            status_code=303,
        )

    def form_went_in(response: Response) -> str | None:
        to = response.headers.get("location", "")
        if to.startswith("/collection?import="):
            return to.split("=", 1)[1]
        return "" if "ok=added" in to else None

    async def collection_change(sub: str, data: dict[str, str], back: str) -> Response:
        action = data.get("action", "")
        try:
            if action == "add":
                from .scan.service import ScanError, parse_text

                text = _clean(data.get("name"), 200)
                qty = str(data.get("quantity", "1")).strip()
                if not is_digits(qty) or len(qty) > 9 or not 1 <= int(qty) <= MAX_QUANTITY:
                    said = bulk_notice(sub, "error", f"{COPIES_RANGE} Nothing was added.")
                    return RedirectResponse(f"{back}{'&' if '?' in back else '?'}{said}", status_code=303)
                copies = int(qty)
                text, marked, unread = typed_finish(text)
                try:
                    parsed = parse_text(text) if text else []
                except ScanError as exc:
                    said = bulk_notice(sub, "error", f"{exc} Nothing was added.")
                    return RedirectResponse(f"{back}{'&' if '?' in back else '?'}{said}", status_code=303)
                if not parsed:
                    return RedirectResponse(
                        f"{back}{'&' if '?' in back else '?'}err=invalid", status_code=303
                    )
                p = parsed[0]
                if copies == 1:
                    copies = p.quantity
                out = await service.add(
                    sub,
                    [
                        {
                            "name": p.name,
                            "set": p.set_code,
                            "collector_number": p.collector_number,
                            "quantity": copies,
                            "finish": marked or data.get("finish", "nonfoil"),
                            "condition": data.get("condition", ""),
                            "language": data.get("language", "EN"),
                        }
                    ],
                    source="manual",
                )
                if data.get("remember") == "1":
                    remember_add(sub, data)
                code = "ok=added" if out["added"] else "err=nothing"
                if out["added"]:
                    said = added_text(out["added"])
                    if unread:
                        said += f" “{unread}” is not a finish or a set code, so it was not used."
                    code += "&r=" + keep_result(sub, {"message": said})
            elif action == "value":
                if priced():
                    service.binder.seen(sub, _price_clock())
                    state.prices.start_first_read(sub)
                code = ""
            elif action == "import":
                try:
                    items = parse_collection_import(data.get("text", ""))
                except CollectionError as exc:
                    code = "err=toomany" if "at most" in str(exc) else "err=unreadable"
                    code += "&r=" + keep_result(sub, {"refused": str(exc)[:REFUSAL_CHARS]})
                    return RedirectResponse(f"{back}{'&' if '?' in back else '?'}{code}", status_code=303)
                service._user_id(sub)
                service._writes_on()
                have = jobs.job(sub)
                if have is not None and have["state"] in ("running", "paused", "stopped"):
                    return RedirectResponse(
                        f"/collection?err=busyimport&import={have['id']}", status_code=303
                    )
                job = jobs.start(sub, items)
                return RedirectResponse(f"/collection?import={job['id']}", status_code=303)
            elif action in ("import_resume", "import_done"):
                have = jobs.job(sub)
                if have is None or have["id"] != data.get("job"):
                    code = ""
                elif action == "import_resume":
                    service._writes_on()
                    jobs.resume(sub)
                    return RedirectResponse(f"/collection?import={have['id']}", status_code=303)
                else:
                    ended = jobs.finish(sub)
                    code = ""
                    if ended is not None:
                        if went_in := (ended.get("result") or {}).get("added"):
                            with contextlib.suppress(CollectionError, DeckError):
                                await service.fill_added(sub, len(went_in))
                        code = "err=imported&r=" + keep_result(sub, job_result(ended))
            elif action == "clear":
                current_client.set(BROWSER_CLIENT_ID)
                try:
                    made = await service.decks.propose_action(sub, "clear_collection")
                except DeckError as exc:
                    if "already empty" in str(exc):
                        return RedirectResponse("/collection?err=empty", status_code=303)
                    raise CollectionError(exc.kind, str(exc)) from exc
                return RedirectResponse(f"/proposals/{made['proposal_id']}", status_code=303)
            elif action == "details":
                rid = _rid(data.get("id"))
                fields: dict[str, Any] = {
                    "finish": data.get("finish", "nonfoil"),
                    "condition": data.get("condition", ""),
                    "language": data.get("language", "EN"),
                    "purchase_price": data.get("purchase_price", ""),
                }
                with contextlib.suppress(ValueError):
                    fields["was"] = json.loads(data.get("was") or "null")
                if data.get("tags_shown") == "1":
                    fields["tags"] = [k[4:] for k, v in data.items() if k.startswith("tag:") and v]
                await service.update(sub, rid, fields, name=_clean(data.get("name"), 200))
                code = "ok=updated"
            elif action == "bulk":
                code = await bulk_change(sub, data)
            elif action == "bulk_restore":
                code = await bulk_restore(sub, data.get("token"))
            elif action in ("inc", "dec", "remove"):
                rid = _rid(data.get("id"))
                name = _clean(data.get("name"), 200)
                if action == "remove":
                    seen = str(data.get("seen") or "")
                    out = await service.remove(
                        sub, rid, name=name, seen=int(seen) if is_digits(seen) else None
                    )
                else:
                    out = await service.set_quantity(sub, rid, delta=1 if action == "inc" else -1, name=name)
                code = await removed_notice(sub, out["removed"]) if out.get("removed") else ""
            else:
                code = "err=invalid"
        except CollectionError as exc:
            if exc.in_flight is not None:
                said = f"{refusals.sentence(exc)} {unsure_words(exc.in_flight)}"
                code = bulk_notice(sub, "error", said)
            elif exc.accepted and action in ("dec", "remove"):
                code = await unsure_notice(sub, _rid(data.get("id")), exc)
            elif exc.accepted or exc.kind == "changed":
                code = bulk_notice(sub, "error", str(exc))
            elif exc.kind in ("not_linked", "auth"):
                code = "err=link"
            elif exc.kind in ("unavailable", "rate_limited", "busy"):
                code = not_done(sub, exc, bulk_rows(data) if action == "bulk" else [])
            elif exc.kind == "writes_disabled":
                code = "err=writes"
            elif action == "details":
                code = bulk_notice(sub, "error", str(exc))
            else:
                code = "err=invalid"
        sep = "&" if "?" in back else "?"
        return RedirectResponse(f"{back}{sep}{code}" if code else back, status_code=303)

    @server.custom_route("/collection/export.csv", methods=["GET"], include_in_schema=False)
    async def export_csv(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/collection")
        try:
            text = await service.export_csv(sub)
        except CollectionError as exc:
            if exc.kind == "invalid":
                return RedirectResponse("/collection?" + bulk_notice(sub, "error", str(exc)), status_code=303)
            return RedirectResponse(
                "/collection?" + ("err=link" if exc.kind in ("not_linked", "auth") else not_done(sub, exc)),
                status_code=303,
            )
        return Response(
            text,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="collection.csv"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @server.custom_route("/collection/not-imported/{token}.csv", methods=["GET"], include_in_schema=False)
    async def left_out_file(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/collection")
        kept = left_out_files.read(sub, request.path_params["token"])
        if kept is None:
            said = f"That file is gone. It is kept for {LEFT_OUT_TTL // 60} minutes."
            return RedirectResponse("/collection?" + bulk_notice(sub, "error", said), status_code=303)
        return Response(
            kept,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="not-imported.csv"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def binder_copy(sub: str, snap_id: str) -> dict[str, Any] | None:
        snap = state.db.get_snapshot(snap_id[:60], sub) if snap_id else None
        return snap if collection_bulk.is_binder_snapshot(snap) else None

    def restore_refused(sub: str, sid: str | None, text: str, status: int = 400) -> Response:
        return page(
            "Restore not started",
            f"<div class='card'><p class='notice error'>{_esc(text)}</p><div class='actions'>"
            "<a class='btn btn-primary' href='/history?type=snapshots'>Back to History</a>"
            "<a class='btn' href='/collection'>Open your binder</a></div></div>",
            sub=sub,
            sid=sid,
            status=status,
        )

    @server.custom_route("/collection/restore", methods=["POST"], include_in_schema=False)
    async def restore_binder(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        data = await form(request)
        if not check_csrf(sid, data):
            return restore_refused(sub, sid, "This form expired. Reload History and try again.", 403)
        made, before = await forms.once(
            sub,
            data,
            lambda: start_restore(sub, sid, data),
            lambda r: r.headers.get("location", "").startswith("/collection?import="),
        )
        if made is None:
            return restore_refused(
                sub,
                sid,
                "The gateway started again after this page was opened, so it is not known whether this copy "
                "was put back already. Nothing was added now: look at your binder, and start the restore "
                "from History again if its cards are missing.",
                409,
            )
        went = made.headers.get("location", "")
        if not before or not went.startswith("/collection?import="):
            return made
        text = "This copy was already put back from this page, so nothing was added twice."
        here = (jobs.job(sub) or {}).get("id") == went.split("=", 1)[1]
        said = bulk_notice(sub, "ok", text)
        return RedirectResponse(f"{went}&{said}" if here else f"/collection?{said}", status_code=303)

    async def start_restore(sub: str, sid: str | None, data: dict[str, str]) -> Response:
        snap_id = str(data.get("snapshot_id") or "")
        snap = binder_copy(sub, snap_id)
        if snap is None:
            return restore_refused(sub, sid, "That copy of your binder is no longer kept.", 404)
        try:
            service._user_id(sub)
            service._writes_on()
            have = jobs.job(sub)
            if have is not None and have["state"] in ("running", "paused", "stopped"):
                return RedirectResponse(f"/collection?err=busyimport&import={have['id']}", status_code=303)
            items = collection_bulk.restore_items(snap)
            if not items:
                return restore_refused(sub, sid, "That copy of your binder holds no cards.")
            if data.get("confirm") != "1":
                now = int((await service.page(sub))["count"])
                if now:
                    return RedirectResponse(f"/collection?restore={snap_id}", status_code=303)
        except CollectionError as exc:
            if exc.kind == "writes_disabled":
                return restore_refused(sub, sid, refusals.WRITES_OFF, 503)
            return restore_refused(sub, sid, str(exc), _STATUS.get(exc.kind, 400))
        job = jobs.start(sub, items, kind="restore", snapshot_id=snap_id)
        return RedirectResponse(f"/collection?import={job['id']}", status_code=303)

    @server.custom_route("/collection/snapshots/{snap_id}.csv", methods=["GET"], include_in_schema=False)
    async def binder_copy_csv(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/history")
        snap = binder_copy(sub, str(request.path_params["snap_id"]))
        if snap is None:
            return Response("That copy of your binder is no longer kept.", status_code=404)
        day = time.strftime("%Y-%m-%d", time.gmtime(int(snap.get("taken_at") or 0)))
        return Response(
            collection_bulk.snapshot_csv(snap),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="binder-before-clear-{day}.csv"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @server.custom_route("/collection/api/add", methods=["POST"], include_in_schema=False)
    async def api_add(request: Request) -> Response:
        who = api_user(request, write=True)
        if isinstance(who, Response):
            return who
        return await answers.once(who[0], request, lambda: add_cards(request, who[0]))

    async def add_cards(request: Request, sub: str) -> Response:
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        source = data.get("source") if data.get("source") in ("scan", "manual", "assistant") else "manual"
        out: dict[str, Any] = {}
        try:
            items = data.get("items") or data.get("cards")
            if source == "manual":
                items = with_defaults(sub, items)
            if "if_gone" in data and isinstance(items, list) and items and isinstance(items[0], dict):
                name = _clean(items[0].get("name"), 200)
                if await still_there(sub, {"if_gone": _rid(data["if_gone"]), "name": name}):
                    said = f"“{name}” never left your binder, so nothing was put back."
                    raise CollectionError("still_there", said)
            await service.add(sub, items, source=source, result=out)
            out["message"] = added_text(out.get("added") or [])
            if changed := finishes_changed(out.get("added") or []):
                out["finish_note"] = " ".join(changed)
            if source == "scan" and service.scan is not None and isinstance(data.get("scan_session"), str):
                service.scan.store.delete(data["scan_session"][:60], sub)
        except CollectionError as exc:
            unsure = exc.in_flight
            if out.get("added") or unsure is not None:
                said = refusals.sentence(exc)
                if out.get("added"):
                    said = f"{added_text(out['added'])} Then it stopped: {said}"
                if unsure is not None:
                    said += " " + unsure_words(unsure)
                exc.args = (said,)
                return _fail(exc, may_have_changed=True, added=out.get("added") or [])
            return _fail(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/collection/api/rows/{rid}", methods=["POST"], include_in_schema=False)
    async def api_update(request: Request) -> Response:
        who = api_user(request, write=True)
        if isinstance(who, Response):
            return who
        return await answers.once(who[0], request, lambda: change_row(request, who[0]))

    async def change_row(request: Request, sub: str) -> Response:
        data = await json_body(request)
        if isinstance(data, Response):
            return data
        try:
            rid = _rid(request.path_params["rid"])
            name = _clean(data.get("name"), 200)
            if "delta" in data:
                delta = data.get("delta")
                if not isinstance(delta, int) or isinstance(delta, bool) or abs(delta) > MAX_QUANTITY:
                    raise CollectionError("invalid", "Delta must be a whole number.")
                out = await service.set_quantity(sub, rid, delta=delta, name=name)
            elif "quantity" in data:
                qty = data.get("quantity")
                if not isinstance(qty, int) or isinstance(qty, bool) or qty < 0 or qty > MAX_QUANTITY:
                    raise CollectionError("invalid", "quantity must be a whole number.")
                out = await service.set_quantity(sub, rid, qty, name=name)
            else:
                out = await service.update(
                    sub, rid, {k: v for k, v in data.items() if k != "name"}, name=name
                )
        except CollectionError as exc:
            return await not_known(sub, exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/collection/api/rows/{rid}", methods=["DELETE"], include_in_schema=False)
    async def api_delete(request: Request) -> Response:
        who = api_user(request, write=True)
        if isinstance(who, Response):
            return who
        return await answers.once(who[0], request, lambda: remove_row(request, who[0]))

    async def not_known(sub: str, exc: CollectionError) -> Response:
        if not exc.accepted or exc.record is None:
            return _fail(exc)
        removed = await service.removed_out(sub, exc.record)
        exc.args = (f"{exc} {LOOKS_FIRST}",)
        return _fail(exc, removed=removed)

    async def remove_row(request: Request, sub: str) -> Response:
        try:
            name = _clean(request.query_params.get("name"), 200)
            seen = request.query_params.get("seen", "")
            out = await service.remove(
                sub, _rid(request.path_params["rid"]), name=name, seen=int(seen) if is_digits(seen) else None
            )
        except CollectionError as exc:
            if exc.kind == "changed":
                return JSONResponse(
                    {"ok": False, "error": exc.kind, "message": str(exc), "quantity": exc.quantity},
                    409,
                    headers=NO_STORE,
                )
            return await not_known(sub, exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)

    @server.custom_route("/collection/api/import/{jid}", methods=["GET"], include_in_schema=False)
    async def api_import(request: Request) -> Response:
        who = api_user(request, write=False)
        if isinstance(who, Response):
            return who
        job = jobs.job(who[0])
        if job is None or job["id"] != request.path_params["jid"]:
            return JSONResponse({"ok": False, "error": "not_found", "message": "no such import"}, 404)
        nxt = "/collection" if job["state"] == "stopped" else ""
        if job["state"] == "done":
            jobs.finish(who[0])
            said = job_result(job)
            code = "ok=imported" if said.get("added") else "err=nothingimported"
            nxt = f"/collection?{code}&r={keep_result(who[0], said)}"
        return JSONResponse(
            {
                "ok": True,
                "state": "failed" if job["state"] == "stopped" else job["state"],
                "done": job["done"],
                "of": job["total"],
                "text": import_text(job),
                "next": nxt,
            },
            headers=NO_STORE,
        )

    @server.custom_route("/collection/api/value", methods=["GET"], include_in_schema=False)
    async def api_value(request: Request) -> Response:
        who = api_user(request, write=False)
        if isinstance(who, Response):
            return who
        sub = who[0]
        if not priced():
            return JSONResponse({"ok": True, "reading": False, "html": ""}, headers=NO_STORE)
        reading = sub in state.prices.first_reads
        html_out = value_widget(
            service.binder.value(sub),
            reading=reading,
            now=time.time(),
            csrf=_csrf(s, who[1]) or "",
            failed=priced() and sub in state.prices.first_read_failed,
        )
        return JSONResponse({"ok": True, "reading": reading, "html": html_out}, headers=NO_STORE)

    @server.custom_route("/collection/api/summary", methods=["GET"], include_in_schema=False)
    async def api_summary(request: Request) -> Response:
        who = api_user(request, write=False)
        if isinstance(who, Response):
            return who
        try:
            out = await service.summary(who[0])
        except CollectionError as exc:
            return _fail(exc)
        return JSONResponse({"ok": True, **out}, headers=NO_STORE)


def add_collection_tools(server: MCPServer, service: CollectionService) -> None:
    from mcp.server.auth.middleware.auth_context import get_access_token

    def _sub() -> str:
        token = get_access_token()
        if token is None or not token.subject:
            raise RuntimeError("no authenticated user on this request")
        current_client.set(token.client_id)
        page_turn.set(False)
        return token.subject

    def _err(exc: CollectionError) -> dict[str, Any]:
        out: dict[str, Any] = {"ok": False, "error": exc.kind, "message": str(exc)}
        if exc.retry_after:
            out["retry_after"] = exc.retry_after
        return out

    @server.tool(
        name="list_collection",
        title="List the cards I own",
        description=(
            "The user's binder, their linked Archidekt collection: one row per printing and finish "
            "with a quantity, 100 a page, newest first. query filters by card name; sort: added, "
            "edition or price (highest first, from the daily price check, once the member opened their "
            "Binder); page; tag: one binder tag's cards. Returns cards, count, total_pages and tags. "
            "Read-only."
        ),
        annotations={"readOnlyHint": True, "openWorldHint": True},
    )
    async def list_collection(
        query: str | None = None, sort: str = "added", page: int = 1, tag: str | None = None
    ) -> dict[str, Any]:
        sub = _sub()
        page_no = max(1, min(int(page or 1), 10_000))
        if tag and _clean(tag, 64):
            try:
                got = await service.tagged(
                    sub, _clean(tag, 64), q=_clean(query, 80), offset=(page_no - 1) * PAGE_SIZE
                )
            except CollectionError as exc:
                return _err(exc)
            if not got["known"]:
                names = ", ".join(f"“{t['name']}”" for t in got["tags"]) or "none"
                return {
                    "ok": False,
                    "error": "not_found",
                    "message": f"No binder tag “{tag}” (yours: {names}).",
                }
            pages = max(1, -(-got["total"] // PAGE_SIZE))
            return {
                "ok": True,
                "cards": got["rows"],
                "count": got["total"],
                "page": page_no,
                "total_pages": pages,
                "has_next": page_no < pages,
                "tags": got["tags"],
                **(
                    {}
                    if got["complete"]
                    else {"note": "Your binder is larger than one whole read; counted so far."}
                ),
            }
        info = service.binder.info(sub) if sort == "price" else None
        if info is not None and info.get("read_at") is not None:
            got = service.binder.listing(
                sub, q=_clean(query, 80), offset=(page_no - 1) * PAGE_SIZE, limit=PAGE_SIZE
            )
            pages = max(1, -(-got["total"] // PAGE_SIZE))
            return {
                "ok": True,
                "cards": got["rows"],
                "count": got["total"],
                "page": page_no,
                "total_pages": pages,
                "has_next": page_no < pages,
                "read_at": info["read_at"],
            }
        try:
            out = await service.page(
                sub,
                page=page_no,
                q=_clean(query, 80),
                sort=sort if sort in ("added", "edition") else "added",
            )
        except CollectionError as exc:
            return _err(exc)
        return {"ok": True, "cards": out["rows"], **{k: v for k, v in out.items() if k != "rows"}}

    async def _removals(sub: str, remove: Any) -> list[dict[str, Any]]:
        if remove is None:
            return []
        if not isinstance(remove, list) or len(remove) > 100:
            raise CollectionError("invalid", "remove must be a list of up to 100 entries.")
        out: list[dict[str, Any]] = []
        for entry in remove:
            if isinstance(entry, str):
                entry = {"name": entry}
            if not isinstance(entry, dict):
                raise CollectionError("invalid", "Each remove entry is {id | name, quantity?}.")
            qty = entry.get("quantity")
            if qty is not None and (not isinstance(qty, int) or isinstance(qty, bool) or qty < 1):
                raise CollectionError("invalid", "quantity must be a whole number of 1 or more.")
            if entry.get("id") is not None and str(entry["id"]).strip():
                rec = row_out(await service._record(sub, _rid(entry["id"]), _clean(entry.get("name"), 200)))
                rows = [rec]
            elif entry.get("name"):
                rows = await service.find_by_name(sub, str(entry["name"]))
                if not rows:
                    raise CollectionError(
                        "not_found", f"Your binder has no card called “{_clean(str(entry['name']), 60)}”."
                    )
            else:
                raise CollectionError("invalid", "Each remove entry needs id or name.")
            left = qty
            for r in rows:
                if left is not None and left <= 0:
                    break
                take = int(r["quantity"]) if left is None else min(left, int(r["quantity"]))
                out.append(
                    {
                        "id": int(r["id"]),
                        "name": r["name"],
                        "quantity": take,
                        "printing": f"({r['set'].upper()} {r['collector_number']}"
                        f"{', Foil' if r.get('finish') and r['finish'] != 'nonfoil' else ''})"
                        if r.get("set")
                        else None,
                    }
                )
                if left is not None:
                    left -= take
        return out

    async def _tagging(sub: str, tag: Any) -> list[dict[str, Any]]:
        if tag is None:
            return []
        if not isinstance(tag, list) or len(tag) > MAX_ITEMS_PER_CALL:
            raise CollectionError("invalid", f"tag must be a list of up to {MAX_ITEMS_PER_CALL} entries.")
        have = await service.tags(sub)
        out: list[dict[str, Any]] = []
        for entry in tag:
            if not isinstance(entry, dict):
                raise CollectionError("invalid", "Each tag entry is {id | name, tags}.")
            try:
                names = collection_tags.clean_names(entry.get("tags"))
            except DeckError as exc:
                raise CollectionError("invalid", str(exc)) from exc
            if entry.get("id") is not None and str(entry["id"]).strip():
                recs = [await service._record(sub, _rid(entry["id"]), _clean(entry.get("name"), 200))]
            elif entry.get("name"):
                want = _clean(entry["name"], 200).casefold()
                found = _Found()
                found.tried_whole = True
                await service._records_for(sub, want, found)
                recs = [r for r in found.records if row_out(r)["name"].casefold() == want]
                if not recs:
                    raise CollectionError(
                        "not_found", f"Your binder has no card called “{_clean(str(entry['name']), 60)}”."
                    )
            else:
                raise CollectionError("invalid", "Each tag entry needs id or name.")
            by_id = {t["id"]: t for t in have}
            for rec in recs:
                r = row_out(rec)
                before = collection_tags.record_tag_names(rec, by_id)
                if [n.casefold() for n in before] == [n.casefold() for n in names]:
                    continue
                out.append(
                    {
                        "id": int(r["id"]),
                        "name": r["name"],
                        "printing": f"({r['set'].upper()} {r['collector_number']})" if r.get("set") else None,
                        "tags": names,
                        "before": before,
                        "new": collection_tags.ids_for(names, have)[1],
                    }
                )
        if tag and not out:
            raise CollectionError("invalid", "Those entries already have exactly those binder tags.")
        return out

    async def _apply_tags(
        sub: str, entries: list[dict[str, Any]], progress: dict[str, Any], result: dict[str, Any]
    ) -> list[str]:
        from .account_lists import DEFAULT_TAG_COLOR

        wanted = {n.casefold(): n for e in entries for n in e.get("tags") or []}
        have = await collection_tags.read_tags(service.decks, sub)
        made: list[str] = []
        for key, name in wanted.items():
            if any(t["name"].casefold() == key for t in have):
                continue
            await service._run(
                sub,
                lambda token, n=name: service.client.create_collection_tag(token, n, DEFAULT_TAG_COLOR),
                progress=progress,
            )
            made.append(name)
        result["tags_made"] = made
        sent: dict[int, list[int]] = {}
        rows: dict[int, dict[str, Any]] = {}
        for e in entries:
            got = await service.update(
                sub,
                _rid(e["id"]),
                {"tags": list(e.get("tags") or [])},
                name=str(e.get("name") or ""),
                progress=progress,
                check_tags=False,
            )
            rid = _rid(e["id"])
            rows[rid] = got["row"]
            if "sent_tags" in got:
                sent[rid] = got["sent_tags"]
            result["tagged"].append({"id": e["id"], "name": got["row"]["name"], "tags": got["row"]["tags"]})
        try:
            off, unread = await service.check_tags(sub, sent, rows)
        except CollectionError as exc:
            return [f"the tags were sent, but the binder could not be read back to check them: {exc}"]
        for told in result["tagged"]:
            told["tags"] = rows[_rid(told["id"])]["tags"]
        return [
            f"{rows[rid]['name']}: Archidekt's binder does not show the tags that were sent" for rid in off
        ] + [f"{rows[rid]['name']}: too far down the binder to check its tags" for rid in unread]

    async def apply_changes(sub: str, changes: dict[str, Any], progress: dict[str, Any]) -> dict[str, Any]:
        adds = changes.get("add") or []
        tag_entries = changes.get("tag") or []
        result: dict[str, Any] = {"added": [], "skipped": [], "removed": [], "tagged": []}
        expected: dict[Any, int | None] = {}
        progress["of_entries"] = len(adds) + len(changes.get("remove") or []) + len(tag_entries)
        tag_wrong: list[str] = []
        try:
            if adds:
                source = str(changes.get("source") or "assistant")
                out = await service.add(sub, adds, source=source, progress=progress)
                result["added"], result["skipped"] = out["added"], out["skipped"]
                for row in out["added"]:
                    expected[row["id"]] = int(row["quantity"])
                session_id = changes.get("scan_session_id")
                if session_id and service.scan is not None and not out["skipped"]:
                    service.scan.store.delete(str(session_id), sub)
            for r in changes.get("remove") or []:
                gone = await service.remove(
                    sub, _rid(r["id"]), int(r["quantity"]), progress=progress, name=str(r.get("name") or "")
                )
                left = int(gone["row"]["quantity"]) if gone.get("row") else None
                before = int(gone["removed"]["quantity"])
                result["removed"].append(
                    {
                        **gone["removed"],
                        "quantity": left or 0,
                        "previous_quantity": before,
                        "removed_quantity": before - (left or 0),
                    }
                )
                expected[_rid(r["id"])] = left
            if tag_entries:
                tag_wrong = await _apply_tags(sub, tag_entries, progress, result)
        except CollectionError as exc:
            raise DeckError(exc.kind, str(exc), retry_after=archidekt_wait(exc)) from exc
        result["verified"], result["mismatches"] = await settled(
            lambda: _read_back(sub, expected), lambda seen: any(OTHER_COUNT in m for m in seen[1])
        )
        if tag_wrong:
            result["verified"] = False
            result["mismatches"] = list(result["mismatches"]) + tag_wrong
        return result

    OTHER_COUNT = ": expected "

    async def _read_back(sub: str, expected: dict[Any, int | None]) -> tuple[bool, list[str]]:
        if not expected:
            return True, []
        try:
            rows = await service._raw_rows(sub, max_pages=10)
        except CollectionError as exc:
            return False, [f"could not read the binder back: {exc}"]
        have = {r.get("id"): r for r in rows}
        all_read = len(rows) < 10 * COLLECTION_PAGE_SIZE
        wrong: list[str] = []
        for rid, want in expected.items():
            rec = have.get(rid)
            if rec is None and not all_read:
                wrong.append(f"record {rid}: past the first 10 pages, not read back")
                continue
            got = int(rec.get("quantity") or 0) if rec is not None else None
            if got != want:
                name = row_out(rec)["name"] if rec is not None else f"record {rid}"
                wrong.append(
                    f"{name}{OTHER_COUNT}{want if want is not None else 'gone'}, found {got or 'none'}"
                )
        return not wrong, wrong

    service.decks.collection_apply = apply_changes

    in_chat = bool(getattr(service.decks.settings, "apply_in_chat", False))

    def _result(data: dict[str, Any]) -> Any:
        return proposal_tool_result(data, decks=service.decks, sub=_sub(), in_chat=in_chat, drawn=in_chat)

    @server.tool(
        name="propose_collection_changes",
        title="Propose changes to my binder",
        description=(
            "Propose adding cards to, or removing them from, the user's binder (their Archidekt "
            "collection): its diff and review_url; the user applies it, or you do with apply_proposal "
            "when assistant_may_apply is true. add: cards or names (no set_code and collector_number: "
            "Archidekt picks the printing); text: one per line, e.g. '2 Sol Ring (CMR) 472 *F*'; "
            "scan_session: a scan's matched cards (removed once applied); remove: {id "
            "(list_collection) | name, quantity?} (no quantity: every copy); tag: {id | name, tags} "
            "sets those rows' binder tags. At most 100 cards each way. Applied rows have quantity, "
            "previous_quantity and added_ or removed_quantity. clear: true, alone, proposes clearing "
            "the whole binder."
        ),
        annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
        meta=dict(CARD_TOOL_META) if in_chat else None,
    )
    async def propose_collection_changes(
        add: list[CollectionAdd | str] | None = None,
        text: Annotated[str | None, Field(description="Or cards to add as text, one per line.")] = None,
        scan_session: Annotated[
            str | None, Field(description="Or a scan session's ID or name to add.")
        ] = None,
        remove: list[CollectionRemove | str] | None = None,
        tag: list[dict[str, Any]] | None = None,
        clear: bool = False,
    ) -> Any:
        sub = _sub()
        if clear:
            if add or text or scan_session or remove or tag:
                return _result(
                    {
                        "ok": False,
                        "error": "invalid",
                        "message": "clear goes alone: propose other changes apart",
                    }
                )
            try:
                return _result({"ok": True, **(await service.decks.propose_action(sub, "clear_collection"))})
            except DeckError as exc:
                return _result({"ok": False, "error": exc.kind, "message": str(exc), **exc.extra})
        tag_in = tag
        items: list[Any] = [card_aliases(dumped(a)) for a in add or []]
        remove = [dumped(r) for r in remove] if remove is not None else None
        source = "assistant"
        session_id = None
        warnings: list[str] = []
        try:
            service.decks._token(sub)
        except DeckError as exc:
            return _result({"ok": False, "error": exc.kind, "message": str(exc)})
        try:
            if text:
                from .scan.service import ScanError, parse_text

                try:
                    read = parse_text(text)
                except ScanError as exc:
                    raise CollectionError(exc.kind, f"{exc} Nothing was changed.") from exc
                items += [
                    {
                        "name": c.name,
                        "set": c.set_code,
                        "collector_number": c.collector_number,
                        "quantity": c.quantity,
                        "foil": c.foil is True,
                    }
                    for c in read
                ]
            if scan_session:
                if service.scan is None:
                    raise CollectionError("unavailable", "Scanning is not available on this gateway.")
                from .scan.service import ScanError

                try:
                    sess = service.scan.find_session(sub, scan_session)
                except ScanError as exc:
                    raise CollectionError(exc.kind, str(exc)) from exc
                items += [
                    {**it, "card": it["card"], "foil": it.get("foil") is True}
                    for it in sess.get("items", [])
                    if it.get("card")
                ]
                warnings += [
                    f"{it.get('note') or it['card'].get('name')}; confirm it with the user"
                    for it in sess.get("items", [])
                    if it.get("card") and it.get("status") == "fuzzy"
                ]
                source = "scan"
                session_id = sess.get("id")
            adds = normalise_items(items) if items else []
            removals = await _removals(sub, remove)
            tagging = await _tagging(sub, tag_in)
        except CollectionError as exc:
            return _result(_err(exc))
        warnings += await _finish_warnings(adds, service.scan)
        names = await service.decks.check_new_names(
            sub, [str(a.get("name") or "") for a in adds if not a.get("scryfall_id")]
        )
        if names["unknown"]:
            return _result(
                {
                    "ok": False,
                    "error": "unknown_cards",
                    "message": no_card_called(names["unknown"], meant=names["meant"])
                    + " Nothing was proposed.",
                    "unknown_cards": names["unknown"],
                    **({"did_you_mean": names["meant"]} if names["meant"] else {}),
                }
            )
        note: dict[str, Any] = {}
        if names["missing"]:
            note["missing_on_archidekt"] = names["missing"]
            warnings.append(
                "Archidekt doesn't have "
                + ", ".join(f"“{n}”" for n in names["missing"])
                + (
                    ", so applying leaves it out."
                    if len(names["missing"]) == 1
                    else ", so applying leaves them out."
                )
            )
        if names["unchecked"]:
            note["unchecked_names"] = names["unchecked"]
            warnings.append(
                "Couldn't check that "
                + ", ".join(f"“{n}”" for n in names["unchecked"])
                + (" is a card" if len(names["unchecked"]) == 1 else " are cards")
                + ", so this change waits for the user."
            )
        try:
            p = await service.decks.propose_collection(
                sub,
                adds,
                removals,
                extra={"source": source, "scan_session_id": session_id},
                tags=tagging,
                missing=names["missing"],
                unchecked=names["unchecked"],
            )
        except DeckError as exc:
            return _result({"ok": False, "error": exc.kind, "message": str(exc), **exc.extra})
        made = {"ok": True, **p, **note, **({"warnings": warnings} if warnings else {})}
        return _result(made)
