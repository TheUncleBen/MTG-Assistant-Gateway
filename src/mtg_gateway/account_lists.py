from __future__ import annotations

import asyncio
import secrets
import threading
import weakref
from typing import TYPE_CHECKING, Any

from . import page_read, refusals
from .archidekt_account import CUSTOM_CARD_FIELDS, HEX_COLOR_RE
from .binder_prices import BinderStore
from .decklist import clean_text
from .decks import DeckError, _row, category_key, needs_look_error, settled
from .digits import is_digits

if TYPE_CHECKING:
    from .decks import DeckService

LISTS_TARGET = "lists"
LISTS_NAME = "Your Archidekt lists"
KINDS = ("templates", "default_categories", "color_tags", "pins", "custom_cards", "collection_tags")
NOUNS = {
    "templates": "category templates",
    "default_categories": "default categories",
    "color_tags": "color tags",
    "pins": "pinned cards",
    "custom_cards": "custom cards",
    "collection_tags": "binder tags",
}
OPS = {
    "templates": ("create", "edit", "delete"),
    "default_categories": ("set", "clear"),
    "color_tags": ("create", "edit", "delete"),
    "pins": ("pin", "edit", "unpin", "remove_all"),
    "custom_cards": ("create", "edit", "delete"),
    "collection_tags": ("create", "edit", "delete"),
}
DELETES = frozenset(
    {
        ("templates", "delete"),
        ("color_tags", "delete"),
        ("collection_tags", "delete"),
        ("custom_cards", "delete"),
        ("pins", "remove_all"),
        ("pins", "unpin"),
        ("default_categories", "clear"),
    }
)
PREMIER_NOTE = (
    "Premier can make a category's cards count as the deck's commanders, so this waits for your own "
    "press in every approval mode."
)
MAX_CHANGES = 30
TEMPLATE_NAME_MAX = 60
TAG_NAME_MAX = 32
DEFAULT_TAG_COLOR = "#fa890d"
PIN_NOTES_MAX = 256
PIN_MAX_COPIES = 100
MAX_PINS = 150
FINISHES = ("Normal", "Foil", "Etched")
CUSTOM_TEXT_MAX = 2000
CUSTOM_SHORT_MAX = 200
PICTURE_FIELDS = ("frontImageUrl", "backImageUrl")
CUSTOM_LONG_FIELDS = ("frontText", "backText")
DEFAULT_PAGE_SIZE = 100


def _err(text: str) -> DeckError:
    return DeckError("invalid", text)


def _name(value: Any, what: str, limit: int) -> str:
    name = clean_text(str(value or ""))
    if not name:
        raise _err(f"{what} is required.")
    if len(name) > limit:
        raise _err(f"{what} must be at most {limit} characters.")
    return name


def _bool(value: Any, what: str, default: bool | None = None) -> bool:
    if value is None and default is not None:
        return default
    if not isinstance(value, bool):
        raise _err(f"{what} must be true or false.")
    return value


def _color(value: Any, default: str | None = None) -> str:
    if value is None and default is not None:
        return default
    text = str(value or "").strip()
    if not HEX_COLOR_RE.fullmatch(text):
        raise _err("color must be a hex color like #fa890d.")
    return text.lower()


def _same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def _template(t: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": t.get("id"),
        "name": clean_text(str(t.get("name") or "")),
        "in_deck": bool(t.get("includedInDeck")),
        "in_price": bool(t.get("includedInPrice")),
        "premier": bool(t.get("isPremier")),
    }


def _card_parts(card: Any) -> dict[str, Any]:
    card = card if isinstance(card, dict) else {}
    oracle = card.get("oracleCard") if isinstance(card.get("oracleCard"), dict) else {}
    edition = card.get("edition") if isinstance(card.get("edition"), dict) else {}
    return {
        "card_id": card.get("id") if isinstance(card.get("id"), int) else None,
        "name": clean_text(str(oracle.get("name") or card.get("name") or "")),
        "set_code": str(edition.get("editioncode") or "").upper(),
        "set_name": clean_text(str(edition.get("editionname") or "")),
        "collector_number": str(card.get("collectorNumber") or ""),
        "uid": str(card.get("uid") or ""),
    }


def _pin(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": p.get("id"),
        **_card_parts(p.get("card")),
        "notes": str(p.get("notes") or ""),
        "finish": str(p.get("modifier") or "Normal"),
        "quantity": int(p.get("quantity") or 1),
    }


def _default_row(c: dict[str, Any]) -> dict[str, Any]:
    oracle = c.get("oracleCard") if isinstance(c.get("oracleCard"), dict) else {}
    oid = c.get("oracleCardId", oracle.get("id"))
    names = c.get("globalCategories") if isinstance(c.get("globalCategories"), list) else []
    return {
        "oracle_id": oid if isinstance(oid, int) else None,
        "name": clean_text(str(c.get("name") or oracle.get("name") or "")),
        "categories": [clean_text(str(n)) for n in names if str(n).strip()],
    }


def _custom(c: dict[str, Any]) -> dict[str, Any]:
    out = {k: c.get(k) for k in CUSTOM_CARD_FIELDS}
    out["id"] = c.get("id")
    out["name"] = clean_text(str(c.get("frontName") or ""))
    if c.get("backName"):
        out["name"] += " // " + clean_text(str(c["backName"]))
    return out


async def _get(decks: DeckService, sub: str, fn: Any) -> Any:
    return await decks._call(sub, fn)


_COUNTS: dict[str, dict[str, int]] = {}


def counts(sub: str) -> dict[str, int]:
    return dict(_COUNTS.get(sub) or {})


def read_counts_again(sub: str) -> None:
    _COUNTS.pop(sub, None)


def forget_counts(sub: str) -> None:
    _COUNTS.pop(sub, None)
    _COUNT_FAILED.pop(sub, None)


COUNT_RETRY_AFTER = 300.0
_COUNT_FAILED: dict[str, dict[str, float]] = {}


def count_failed(sub: str, kind: str, now: float) -> None:
    _COUNT_FAILED.setdefault(sub, {})[kind] = now + COUNT_RETRY_AFTER


def count_resting(sub: str, now: float) -> set[str]:
    held = _COUNT_FAILED.get(sub)
    if not held:
        return set()
    for kind in [k for k, until in held.items() if until <= now]:
        del held[kind]
    if not held:
        del _COUNT_FAILED[sub]
    return set(held)


async def read(decks: DeckService, sub: str, kind: str, *, page: int = 1, search: str = "") -> dict[str, Any]:
    if kind not in KINDS:
        raise _err(f"which_list must be one of: {', '.join(KINDS)}.")
    got = await _read(decks, sub, kind, page=page, search=search)
    if kind != "custom_cards" or not search:
        _COUNTS.setdefault(sub, {})[kind] = int(got["total"])
    return got


async def _read(decks: DeckService, sub: str, kind: str, *, page: int, search: str) -> dict[str, Any]:
    client = decks.client
    if kind == "templates":
        rows = await _get(decks, sub, lambda token, *_: client.templates(token))
        items = [_template(t) for t in rows]
        return {"list": kind, "items": items, "total": len(items)}
    if kind == "default_categories":
        body = await _get(decks, sub, lambda token, *_: client.default_categories(token, page))
        items = [_default_row(c) for c in body.get("cards") or [] if isinstance(c, dict)]
        cats = body.get("categories") if isinstance(body.get("categories"), list) else []
        return {
            "list": kind,
            "items": items,
            "total": int(body.get("total") or len(items)),
            "page": max(1, int(page)),
            "more": bool(body.get("next")),
            "templates": [_template(t)["name"] for t in cats if isinstance(t, dict)],
            "premier": [
                _template(t)["name"] for t in cats if isinstance(t, dict) and _template(t)["premier"]
            ],
        }
    if kind == "color_tags":
        rows = await _get(decks, sub, lambda token, *_: client.color_tags(token))
        items = [
            {
                "id": t.get("id"),
                "name": clean_text(str(t.get("name") or "")),
                "color": str(t.get("color") or ""),
            }
            for t in rows
        ]
        return {"list": kind, "items": items, "total": len(items)}
    if kind == "collection_tags":
        from . import collection_tags

        items = await collection_tags.read_tags(decks, sub)
        return {"list": kind, "items": items, "total": len(items)}
    if kind == "pins":
        rows = await _get(decks, sub, lambda token, *_: client.pins(token))
        items = [_pin(p) for p in rows]
        return {"list": kind, "items": items, "total": len(items), "limit": MAX_PINS}
    note = {}
    if search:
        items, whole = await _all_customs(decks, sub)
        if whole:
            want = clean_text(search).casefold()
            hits = [c for c in items if want in c["name"].casefold()]
            here = max(1, int(page))
            return {
                "list": kind,
                "items": hits[(here - 1) * FOUND_PAGE : here * FOUND_PAGE],
                "total": len(hits),
                "page": here,
                "more": len(hits) > here * FOUND_PAGE,
            }
        note = {"note": SEARCH_NOTE}
    body = await _get(decks, sub, lambda token, *_: client.custom_cards(token, search, page))
    items = [_custom(c) for c in body.get("results") or [] if isinstance(c, dict)]
    return {
        **note,
        "list": kind,
        "items": items,
        "total": int(body.get("count") or len(items)),
        "page": max(1, int(page)),
        "more": bool(body.get("next")),
    }


CHECK_PAGES = 10
FOUND_PAGE = 50
SEARCH_NOTE = (
    "You have more custom cards than the gateway reads at once, so Archidekt searched them. It knows a "
    "renamed card by its first name only."
)


async def _all_customs(decks: DeckService, sub: str) -> tuple[list[dict[str, Any]], bool]:
    items: list[dict[str, Any]] = []
    for page in range(1, CHECK_PAGES + 1):
        got = await read(decks, sub, "custom_cards", page=page)
        items += got["items"]
        if not got["more"]:
            return items, True
    return items, False


async def _found_on_archidekt(decks: DeckService, sub: str, name: str) -> list[dict[str, Any]]:
    search = name.split(" // ")[0]
    body = await _get(decks, sub, lambda token, *_: decks.client.custom_cards(token, search, 1))
    return [_custom(c) for c in body.get("results") or [] if isinstance(c, dict)]


async def _custom_now(
    decks: DeckService, sub: str, items: list[dict[str, Any]], whole: bool, card_id: Any, name: str
) -> dict[str, Any] | None:
    hit = next((x for x in items if x["id"] == card_id), None)
    if hit is None and not whole:
        found = await _found_on_archidekt(decks, sub, name)
        hit = next((x for x in found if x["id"] == card_id), None)
    return hit


async def custom_now(decks: DeckService, sub: str, card_id: Any, name: str) -> dict[str, Any] | None:
    items, whole = await _all_customs(decks, sub)
    if card_id is not None:
        return await _custom_now(decks, sub, items, whole, card_id, name)
    try:
        return await _custom_by_name(decks, sub, {"name": name}, {"items": items, "whole": whole})
    except DeckError as exc:
        if exc.kind == "not_found":
            return None
        raise


async def customs_like(decks: DeckService, sub: str, name: str) -> list[dict[str, Any]]:
    items, whole = await _all_customs(decks, sub)
    return items if whole else await _found_on_archidekt(decks, sub, name)


def _one(items: list[dict[str, Any]], name: Any, what: str, *, key: str = "name") -> dict[str, Any]:
    want = clean_text(str(name or ""))
    if not want:
        raise _err(f"Name the {what}.")
    hits = [i for i in items if _same(str(i.get(key) or ""), want)]
    if not hits:
        listed = ", ".join(f"“{i[key]}”" for i in items[:20]) or "none"
        raise DeckError("not_found", f"There is no {what} called “{want}” (yours: {listed}).")
    return hits[0]


def _flags_text(t: dict[str, Any]) -> str:
    said = [
        w
        for k, w in (
            ("in_deck", "counts in the deck"),
            ("in_price", "counts in the price"),
            ("premier", "Premier"),
        )
        if t[k]
    ]
    return ", ".join(said) if said else "not in the deck or the price"


async def _resolve(decks: DeckService, sub: str, c: dict[str, Any]) -> dict[str, Any]:
    name = _name(c.get("card"), "card", 200)
    try:
        return await decks._call(
            sub,
            lambda token, *_: decks.client.resolve_card(
                token,
                name,
                set_code=c.get("set_code") or None,
                collector_number=str(c.get("collector_number") or "") or None,
            ),
        )
    except DeckError as exc:
        if exc.kind == "not_found":
            raise DeckError("not_found", f"Archidekt has no card called “{name}”.") from exc
        raise


TEMPLATE_WORDS = {
    "in_deck": "“Counts in the deck”",
    "in_price": "“Counts in the price”",
    "premier": "“Premier”",
}
PRESS_AGAIN = "The page shows it now: press again if you still want to change it."


def _main_first(names: list[Any]) -> str:
    said = [str(n) for n in names]
    return ", ".join([*(f"{n} (main)" for n in said[:1]), *sorted(said[1:])])


async def _plan(
    decks: DeckService,
    sub: str,
    kind: str,
    changes: list[Any],
    now: dict[str, Any],
    picture: dict[str, str] | None = None,
    was: dict[str, Any] | None = None,
    cards: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items = now["items"]
    ops: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(op: dict[str, Any], text: str, **extra: Any) -> None:
        key = (op["op"], str(op.get("id") or op.get("oracle_id") or op.get("name") or ""))
        if op["op"] != "pin" and key in seen:
            raise _err(f"The same {NOUNS[kind][:-1]} is changed twice: give one change per entry.")
        seen.add(key)
        ops.append(op)
        destructive = (kind, op["op"]) in DELETES or bool(extra.pop("premier", False))
        rows.append(_row("list", list=kind, op=op["op"], text=text, destructive=destructive or None, **extra))

    for c in changes:
        if not isinstance(c, dict):
            raise _err("Each change must be an object with an op.")
        op = str(c.get("op") or "")
        if op not in OPS[kind]:
            raise _err(f"Each change's op for {NOUNS[kind]} must be one of: {', '.join(OPS[kind])}.")
        if kind == "templates":
            if op == "create":
                name = _name(c.get("name"), "name", TEMPLATE_NAME_MAX)
                if any(_same(t["name"], name) for t in items):
                    raise _err(f"You already have a template called “{name}”.")
                t = {
                    "name": name,
                    "in_deck": _bool(c.get("in_deck"), "in_deck", True),
                    "in_price": _bool(c.get("in_price"), "in_price", True),
                    "premier": _bool(c.get("premier"), "premier", False),
                }
                add(
                    {"op": op, **t},
                    f"New category template “{name}” ({_flags_text(t)})",
                    **({"premier": True, "note": PREMIER_NOTE} if t["premier"] else {}),
                )
                continue
            t = _one(items, c.get("name"), "category template")
            if op == "delete":
                add(
                    {"op": op, "id": t["id"], "name": t["name"]},
                    f"Delete the category template “{t['name']}”",
                    note=(
                        "“" + t["name"] + "” is also removed from every card's default categories. "
                        "Cards already in decks keep their categories."
                    ),
                )
                continue
            c = page_read.merged(c, was, t, TEMPLATE_WORDS)
            new = {
                "name": _name(c["new_name"], "new_name", TEMPLATE_NAME_MAX)
                if c.get("new_name")
                else t["name"],
                "in_deck": _bool(c.get("in_deck"), "in_deck", t["in_deck"]),
                "in_price": _bool(c.get("in_price"), "in_price", t["in_price"]),
                "premier": _bool(c.get("premier"), "premier", t["premier"]),
            }
            if not _same(new["name"], t["name"]) and any(_same(x["name"], new["name"]) for x in items):
                raise _err(f"You already have a template called “{new['name']}”.")
            said = [f"renamed “{new['name']}”"] if new["name"] != t["name"] else []
            said += [
                f"{w} {'on' if new[k] else 'off'}"
                for k, w in (
                    ("in_deck", "Counts in the deck"),
                    ("in_price", "Counts in the price"),
                    ("premier", "Premier"),
                )
                if new[k] != t[k]
            ]
            if not said:
                raise _err(f"That changes nothing on the template “{t['name']}”.")
            add(
                {"op": op, "id": t["id"], "was": t, **new},
                f"Category template “{t['name']}”: " + ", ".join(said),
                note=(
                    "Cards with this name in their default categories follow the change. "
                    "Cards already in decks don't change."
                    + (" " + PREMIER_NOTE if new["premier"] and not t["premier"] else "")
                ),
                premier=new["premier"] and not t["premier"],
            )
        elif kind == "default_categories":
            known = (cards or {}).get(str(c.get("card") or ""))
            printing = {"oracle_id": known, "name": c["card"]} if known else await _resolve(decks, sub, c)
            oid = printing.get("oracle_id")
            if not isinstance(oid, int):
                raise DeckError("unavailable", f"Archidekt did not say which card “{printing['name']}” is.")
            name = printing["name"]
            if op == "clear":
                add(
                    {"op": op, "oracle_id": oid, "name": name, "categories": []},
                    f"Clear the default categories of “{name}”",
                )
                continue
            raw = c.get("categories")
            if not isinstance(raw, list) or not raw:
                raise _err(
                    "categories must list at least one of your category templates (the first is the main "
                    "one); use clear to remove them all."
                )
            names = now["templates"]
            picked: list[str] = []
            for n in raw:
                hit = next((t for t in names if _same(t, clean_text(str(n)))), None)
                if hit is None:
                    raise DeckError(
                        "not_found",
                        f"“{clean_text(str(n))}” is not one of your category templates. Default categories "
                        f"can only be template names (yours: {', '.join(names) or 'none'}).",
                    )
                if hit not in picked:
                    picked.append(hit)
            held = next((x for x in items if x.get("oracle_id") == oid), None)
            if was and held and isinstance(was.get("categories"), list):
                told = {"categories": _main_first(was["categories"])}
                there = {"categories": _main_first(held["categories"])}
                words = {"categories": "the list of categories"}
                got = page_read.merged({"categories": _main_first(picked)}, told, there, words)
                if got == there:
                    picked = list(held["categories"])
            premier = [n for n in picked if any(_same(n, x) for x in now.get("premier") or [])]
            add(
                {"op": op, "oracle_id": oid, "name": name, "categories": picked},
                f"Default categories of “{name}”: " + ", ".join(picked) + " (main: " + picked[0] + ")",
                **({"premier": True, "note": f"{', '.join(premier)}: " + PREMIER_NOTE} if premier else {}),
            )
        elif kind in ("color_tags", "collection_tags"):
            what = "color tag" if kind == "color_tags" else "binder tag"
            if op == "create":
                name = _name(c.get("name"), "name", TAG_NAME_MAX)
                if any(_same(t["name"], name) for t in items):
                    raise _err(f"You already have a {what} called “{name}”.")
                color = _color(c.get("color"), DEFAULT_TAG_COLOR)
                add({"op": op, "name": name, "color": color}, f"New {what} “{name}” ({color})")
                continue
            t = _one(items, c.get("name"), what)
            if op == "delete":
                add(
                    {"op": op, "id": t["id"], "name": t["name"]},
                    f"Delete the {what} “{t['name']}”",
                    note="Cards already tagged keep their color and name; the tag only leaves your list."
                    if kind == "color_tags"
                    else await _binder_tag_note(decks, sub, t),
                )
                continue
            c = page_read.merged(c, was, t, {"color": "the color"})
            name = _name(c["new_name"], "new_name", TAG_NAME_MAX) if c.get("new_name") else t["name"]
            color = _color(c.get("color"), (t["color"] or DEFAULT_TAG_COLOR).lower())
            if not _same(name, t["name"]) and any(_same(x["name"], name) for x in items):
                raise _err(f"You already have a {what} called “{name}”.")
            if name == t["name"] and color == (t["color"] or DEFAULT_TAG_COLOR).lower():
                raise _err(f"That changes nothing on the {what} “{t['name']}”.")
            said = ([f"renamed “{name}”"] if name != t["name"] else []) + (
                [f"color {t['color']} -> {color}"] if color != (t["color"] or "").lower() else []
            )
            add(
                {"op": op, "id": t["id"], "was": t, "name": name, "color": color},
                f"{what.capitalize()} “{t['name']}”: " + ", ".join(said),
                note="Cards already tagged keep their old name and color."
                if kind == "color_tags"
                else "Every entry with this tag shows the new name and color.",
            )
        elif kind == "pins":
            if op == "remove_all":
                if not items:
                    raise _err("You have no pinned cards.")
                add(
                    {"op": op},
                    "Remove your pinned card" if len(items) == 1 else f"Remove all {len(items)} pinned cards",
                )
                continue
            if op == "pin":
                printing = await _resolve(decks, sub, c)
                finish = str(c.get("finish") or "Normal")
                if finish not in FINISHES:
                    raise _err("finish must be Normal, Foil or Etched.")
                qty = _copies(c.get("quantity"), 1)
                notes = _notes(c.get("notes"), "")
                if len(items) + sum(1 for o in ops if o["op"] == "pin") >= MAX_PINS:
                    raise _err(f"You already have {len(items)} pinned cards, Archidekt's most is {MAX_PINS}.")
                where = (
                    f" ({printing['set_code'].upper()} {printing['collector_number']})"
                    if printing.get("set_code")
                    else ""
                )
                add(
                    {
                        "op": op,
                        "card_id": printing["id"],
                        "name": printing["name"],
                        "finish": finish,
                        "quantity": qty,
                        "notes": notes,
                    },
                    f"Pin “{printing['name']}”{where}"
                    + (f", {qty} copies" if qty != 1 else "")
                    + (f", {finish}" if finish != "Normal" else ""),
                )
                continue
            p = _pinned(items, c)
            if op == "unpin":
                add({"op": op, "id": p["id"], "name": p["name"]}, f"Unpin “{p['name']}”")
                continue
            if was and "notes" in c and "notes" in was:
                typed, told, there = (
                    {**x, "notes": clean_text(str(x.get("notes") or ""))} for x in (c, was, p)
                )
                page_read.merged(typed, told, there, {"notes": "the note"})
                if typed["notes"] == told["notes"]:
                    c = {k: v for k, v in c.items() if k != "notes"}
            if was and not page_read.same(was.get("quantity", p["quantity"]), p["quantity"]):
                stepped = c.get("quantity") is not None and not page_read.same(c["quantity"], was["quantity"])
                if stepped and page_read.same(c["quantity"], p["quantity"]):
                    held = f"“{p['name']}” has {p['quantity']} copies now, changed in another place."
                    raise DeckError("invalid", f"{held} {PRESS_AGAIN}", now=dict(p))
            c = page_read.merged(c, was, p, {"quantity": "the number of copies"}, then=PRESS_AGAIN)
            new = {
                "quantity": _copies(c.get("quantity"), p["quantity"]),
                "notes": _notes(c.get("notes"), p["notes"]),
                "finish": str(c.get("finish") or p["finish"]),
                "card_id": p["card_id"],
            }
            if new["finish"] not in FINISHES:
                raise _err("finish must be Normal, Foil or Etched.")
            if c.get("set_code"):
                printing = await _resolve(decks, sub, {**c, "card": p["name"]})
                new["card_id"] = printing["id"]
            said = []
            if new["quantity"] != p["quantity"]:
                said.append(f"copies {p['quantity']} -> {new['quantity']}")
            if new["notes"] != p["notes"]:
                said.append(f"note “{new['notes']}”" if new["notes"] else "note cleared")
            if new["finish"] != p["finish"]:
                said.append(f"finish {p['finish']} -> {new['finish']}")
            if new["card_id"] != p["card_id"]:
                said.append("another printing")
            if not said:
                raise _err(f"That changes nothing on the pin “{p['name']}”.")
            add(
                {"op": op, "id": p["id"], "name": p["name"], "was": p, **new},
                f"Pin “{p['name']}”: " + ", ".join(said),
            )
        else:
            if op == "create":
                fields = _custom_fields(c.get("fields"), {})
                add(
                    {"op": op, "fields": fields, "name": fields["frontName"]},
                    f"New custom card “{fields['frontName']}”",
                )
                continue
            found = await _custom_by_name(decks, sub, c, now)
            if op == "delete":
                add(
                    {"op": op, "id": found["id"], "name": found["name"]},
                    f"Delete the custom card “{found['name']}”",
                    note="It is also blanked in every deck that holds it, on Archidekt.",
                )
                continue
            given = c.get("fields")
            if was and isinstance(given, dict):
                given = page_read.merged(
                    given, was, found, {k: v for k, v in FIELD_WORDS.items() if k != "cmc"}
                )
                if page_read.same(given.get("frontManaCost"), found.get("frontManaCost")):
                    given.pop("cmc", None)
            fields = _custom_fields(given or ({} if picture else None), found)
            fields.update(picture or {})
            changed = [
                k
                for k in CUSTOM_CARD_FIELDS
                if (k not in PICTURE_FIELDS or k in (picture or {})) and fields.get(k) != found.get(k)
            ]
            if not changed:
                raise _err(f"That changes nothing on the custom card “{found['name']}”.")
            add(
                {
                    "op": op,
                    "id": found["id"],
                    "name": found["name"],
                    "fields": fields,
                    "was": found,
                    "pictures": sorted(picture or {}),
                },
                f"Custom card “{found['name']}”: " + ", ".join(FIELD_WORDS.get(k, k) for k in changed),
            )
    if not ops:
        raise _err("Nothing to change: give at least one change.")
    return ops, rows


FIELD_WORDS = {
    "cmc": "mana value",
    "frontName": "name",
    "frontManaCost": "mana cost",
    "frontText": "rules text",
    "frontPower": "power",
    "frontToughness": "toughness",
    "frontLoyalty": "loyalty",
    "frontTypes": "types",
    "frontSubTypes": "subtypes",
    "frontSuperTypes": "supertypes",
    "frontArtistName": "artist",
    "hasBack": "back face",
    "backName": "back name",
    "backManaCost": "back mana cost",
    "backText": "back rules text",
    "backPower": "back power",
    "backToughness": "back toughness",
    "backLoyalty": "back loyalty",
    "backTypes": "back types",
    "backSubTypes": "back subtypes",
    "backSuperTypes": "back supertypes",
    "backArtistName": "back artist",
    "setCode": "set code",
    "collectorNumber": "collector number",
}


async def _binder_tag_note(decks: DeckService, sub: str, tag: dict[str, Any]) -> str:
    from . import collection_tags

    try:
        records, _tags, complete = await collection_tags.whole_records(decks, sub)
    except DeckError:
        return "Every entry with this tag loses it. (The gateway could not count them just now.)"
    n = sum(1 for r in records if tag["id"] in collection_tags.record_tag_ids(r))
    entries = f"{n:,} {'entry' if n == 1 else 'entries'}" + ("" if complete else " or more")
    return f"{entries} in your binder carry this tag and lose it. The entries themselves stay."


def _copies(value: Any, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= PIN_MAX_COPIES:
        raise _err(f"quantity must be a whole number from 1 to {PIN_MAX_COPIES} (unpin to remove it).")
    return value


def _notes(value: Any, default: str) -> str:
    if value is None:
        return default
    text = clean_text(str(value))
    if len(text) > PIN_NOTES_MAX:
        raise _err(f"Notes must be at most {PIN_NOTES_MAX} characters.")
    return text


def _pinned(items: list[dict[str, Any]], c: dict[str, Any]) -> dict[str, Any]:
    pid = c.get("pin_id")
    if pid is not None:
        hit = next((p for p in items if p["id"] == pid), None)
        if hit is None:
            raise DeckError("not_found", "That pin is not in your pinned cards.")
        return hit
    want = clean_text(str(c.get("card") or ""))
    hits = [p for p in items if _same(p["name"], want)]
    if not hits:
        raise DeckError("not_found", f"“{want}” is not in your pinned cards.")
    if len(hits) > 1:
        raise _err(
            f"“{want}” is pinned {len(hits)} times (pin IDs "
            + ", ".join(str(p["id"]) for p in hits)
            + "): give pin_id to pick one."
        )
    return hits[0]


async def _custom_by_name(
    decks: DeckService, sub: str, c: dict[str, Any], now: dict[str, Any]
) -> dict[str, Any]:
    want = clean_text(str(c.get("name") or ""))
    if not want:
        raise _err("Name the custom card.")

    def named(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [x for x in items if _same(x["name"], want) or _same(str(x.get("frontName") or ""), want)]

    if "whole" not in now:
        now["items"], now["whole"] = await _all_customs(decks, sub)
    hits = named(now["items"])
    if not hits and not now["whole"]:
        hits = named(await _found_on_archidekt(decks, sub, want))
    if not hits:
        raise DeckError("not_found", f"You have no custom card called “{want}”.")
    if len(hits) > 1:
        raise _err(
            f"You have {len(hits)} custom cards called “{want}”: change it under Archidekt lists, "
            "Custom cards."
        )
    return hits[0]


def _custom_fields(raw: Any, base: dict[str, Any]) -> dict[str, Any]:
    if raw == {} and base:
        return {k: base.get(k) for k in CUSTOM_CARD_FIELDS}
    if not isinstance(raw, dict) or not raw:
        raise _err(
            "Fields must give the card's fields ("
            + ", ".join(k for k in CUSTOM_CARD_FIELDS if k not in PICTURE_FIELDS)
            + ")."
        )
    unknown = [k for k in raw if k not in CUSTOM_CARD_FIELDS]
    if unknown:
        raise _err(f"Unknown custom card field “{unknown[0]}”.")
    if any(k in PICTURE_FIELDS for k in raw):
        raise _err(
            "A custom card's picture is uploaded under Archidekt lists, Custom cards, only, by the member."
        )
    out = {k: base.get(k) for k in CUSTOM_CARD_FIELDS}
    for k, v in raw.items():
        if k == "hasBack":
            out[k] = _bool(v, "hasBack")
        elif k == "cmc":
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1000:
                raise _err("Cmc must be a number from 0.")
            out[k] = v
        elif v is None:
            out[k] = None
        else:
            text = str(v).replace("\r\n", "\n").strip() if k in CUSTOM_LONG_FIELDS else clean_text(str(v))
            if len(text) > (CUSTOM_TEXT_MAX if k in CUSTOM_LONG_FIELDS else CUSTOM_SHORT_MAX):
                raise _err(f"{k} is too long.")
            out[k] = text or None
    if not out.get("frontName"):
        raise _err("FrontName is required: the card's name.")
    if not any(out.get(k) for k in ("frontTypes", "frontSubTypes", "frontSuperTypes")):
        raise _err("A custom card needs at least one type (frontTypes, such as Creature).")
    if out.get("backName") and not out.get("hasBack"):
        out["hasBack"] = True
    return out


def risk_of(rows: list[dict[str, Any]] | None, *, max_rows: int) -> tuple[str, str]:
    rows = rows or []
    if any(r.get("destructive") and (r.get("note") or "").endswith(PREMIER_NOTE) for r in rows):
        return (
            "destructive",
            "a Premier category in your Archidekt lists; an assistant never applies this by itself",
        )
    if any(r.get("destructive") for r in rows):
        return "destructive", "deletes from your Archidekt lists; an assistant never applies this by itself"
    if len(rows) > max_rows:
        return "high", f"changes {len(rows)} entries, more than the {max_rows} a low-risk change may have"
    return "low", f"{len(rows)} change{'s' if len(rows) != 1 else ''} to your Archidekt lists, no deletes"


async def _renamed_since(
    decks: DeckService, sub: str, kind: str, c: Any, seen: dict[str, Any], items: list[dict[str, Any]]
) -> Any:
    if not isinstance(c, dict) or c.get("op") != "edit" or not c.get("name"):
        return c
    if kind == "custom_cards":
        there = await custom_now(decks, sub, seen["id"], str(c["name"]))
    else:
        there = next((i for i in items if i.get("id") == seen["id"]), None)
    if there is None or _same(there["name"], str(seen.get("name") or "")):
        return c
    wanted = str(c.get("new_name") or "")
    if wanted and not _same(wanted, there["name"]):
        page_read.merged(
            {"name": wanted}, {"name": seen.get("name")}, {"name": there["name"]}, {"name": "the name"}
        )
    return {**{k: v for k, v in c.items() if k != "new_name"}, "name": there["name"]}


async def propose(
    decks: DeckService,
    sub: str,
    kind: str,
    changes: Any,
    *,
    picture: dict[str, str] | None = None,
    seen: dict[str, Any] | None = None,
    cards: dict[str, int] | None = None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise _err(f"which_list must be one of: {', '.join(KINDS)}.")
    if not isinstance(changes, list) or not changes:
        raise _err("changes must be a list of at least one change.")
    if len(changes) > MAX_CHANGES:
        raise _err(f"At most {MAX_CHANGES} changes in one proposal.")
    decks._room_for_proposal(sub)
    now = await read(decks, sub, kind) if kind != "custom_cards" else {"items": []}
    if seen and seen.get("id") is not None and len(changes) == 1:
        changes = [await _renamed_since(decks, sub, kind, changes[0], seen, now["items"])]
    ops, rows = await _plan(decks, sub, kind, changes, now, picture, seen, cards)
    pid = secrets.token_urlsafe(12)
    decks._save_proposal(
        {
            "id": pid,
            "owner_sub": sub,
            "kind": "lists",
            "deck_id": LISTS_TARGET,
            "deck_name": LISTS_NAME,
            "baseline_fingerprint": "",
            "changes": {"list": kind, "ops": ops},
        },
        rows,
    )
    decks._audit("proposal_created", sub=sub, detail={"proposal_id": pid, "kind": "lists", "list": kind})
    return decks.describe(sub, pid)


def _stale(text: str) -> DeckError:
    return needs_look_error(text)


async def _send(decks: DeckService, sub: str, fn: Any) -> Any:
    return await decks._call_unslotted(sub, fn)


async def apply(
    decks: DeckService, sub: str, row: dict[str, Any], progress: dict[str, Any]
) -> dict[str, Any]:
    c = row.get("changes") or {}
    kind = c.get("list")
    ops = c.get("ops") or []
    if kind not in KINDS or not isinstance(ops, list):
        raise DeckError("invalid", "This proposal names a list this gateway does not know.")
    client = decks.client
    before: list[dict[str, Any]] = []
    if kind == "custom_cards":
        known = [op for op in ops if op["op"] != "create"]
        mine, whole = await _all_customs(decks, sub) if known else ([], True)
        for op in known:
            hit = await _custom_now(decks, sub, mine, whole, op["id"], str(op["name"]))
            if hit is None:
                raise _stale(f"The custom card “{op['name']}” is no longer on Archidekt.")
            if op["op"] == "edit" and any(
                hit.get(k) != op["was"].get(k) for k in CUSTOM_CARD_FIELDS if k not in PICTURE_FIELDS
            ):
                raise _stale(f"The custom card “{op['name']}” changed on Archidekt since this was reviewed.")
            before.append(hit)
    elif kind != "default_categories":
        now = await read(decks, sub, kind)
        items = now["items"]
        by_id = {i["id"]: i for i in items}
        for op in ops:
            if op["op"] in ("create", "pin", "remove_all"):
                if op["op"] == "create" and any(_same(i["name"], op["name"]) for i in items):
                    raise _stale(f"There is already an entry called “{op['name']}” on Archidekt.")
                continue
            hit = by_id.get(op["id"])
            if hit is None:
                raise _stale(f"“{op['name']}” is no longer in your {NOUNS[kind]} on Archidekt.")
            if op["op"] == "edit" and {k: hit.get(k) for k in op["was"]} != op["was"]:
                raise _stale(f"“{op['name']}” changed on Archidekt since this was reviewed.")
        if kind == "pins" and any(o["op"] == "pin" for o in ops):
            if len(items) + sum(1 for o in ops if o["op"] == "pin") > MAX_PINS:
                raise _stale(f"That would be more than Archidekt's {MAX_PINS} pinned cards.")
        before = items
    else:
        before = [{"oracle_id": o["oracle_id"], "name": o["name"]} for o in ops]
    progress["before"] = before
    made: dict[int, Any] = {}
    for n, op in enumerate(ops):
        kind_op = op["op"]
        try:
            if kind == "templates":
                fields = {
                    "name": op.get("name"),
                    "includedInDeck": op.get("in_deck"),
                    "includedInPrice": op.get("in_price"),
                    "isPremier": op.get("premier"),
                }
                if kind_op == "create":
                    made[n] = await _send(
                        decks, sub, lambda token, *_, f=fields: client.create_template(token, f)
                    )
                elif kind_op == "edit":
                    await _send(
                        decks,
                        sub,
                        lambda token, *_, i=op["id"], f=fields: client.update_template(token, i, f),
                    )
                else:
                    await _send(decks, sub, lambda token, *_, i=op["id"]: client.delete_template(token, i))
            elif kind == "default_categories":
                await _send(
                    decks,
                    sub,
                    lambda token, *_, o=op: client.set_default_categories(
                        token, o["oracle_id"], list(o["categories"])
                    ),
                )
            elif kind == "collection_tags":
                if kind_op == "create":
                    made[n] = await _send(
                        decks,
                        sub,
                        lambda token, *_, o=op: client.create_collection_tag(token, o["name"], o["color"]),
                    )
                elif kind_op == "edit":
                    tag = {"id": op["id"], "name": op["name"], "color": op["color"]}
                    await _send(decks, sub, lambda token, *_, t=tag: client.update_collection_tag(token, t))
                else:
                    await _send(
                        decks, sub, lambda token, *_, i=op["id"]: client.delete_collection_tag(token, i)
                    )
            elif kind == "color_tags":
                if kind_op == "create":
                    made[n] = await _send(
                        decks,
                        sub,
                        lambda token, *_, o=op: client.create_color_tag(token, o["name"], o["color"]),
                    )
                elif kind_op == "edit":
                    tag = {"id": op["id"], "name": op["name"], "color": op["color"]}
                    await _send(decks, sub, lambda token, *_, t=tag: client.update_color_tag(token, t))
                else:
                    await _send(decks, sub, lambda token, *_, i=op["id"]: client.delete_color_tag(token, i))
            elif kind == "pins":
                if kind_op == "pin":
                    pin = {
                        "cardId": op["card_id"],
                        "notes": op["notes"],
                        "modifier": op["finish"],
                        "quantity": op["quantity"],
                    }
                    made[n] = await _send(decks, sub, lambda token, *_, p=pin: client.pin_cards(token, [p]))
                elif kind_op == "edit":
                    await _send(
                        decks,
                        sub,
                        lambda token, *_, o=op: client.update_pin(
                            token,
                            o["id"],
                            card_id=o["card_id"],
                            quantity=o["quantity"],
                            notes=o["notes"],
                            modifier=o["finish"],
                        ),
                    )
                elif kind_op == "unpin":
                    await _send(decks, sub, lambda token, *_, i=op["id"]: client.delete_pin(token, i))
                else:
                    await _send(decks, sub, lambda token, *_: client.delete_all_pins(token))
            else:
                owner = _owner(decks, sub)
                if kind_op == "create":
                    made[n] = await _send(
                        decks,
                        sub,
                        lambda token, *_, f=op["fields"], u=owner: client.create_custom_card(token, f, u),
                    )
                elif kind_op == "edit":
                    hit = next(b for b in before if b["id"] == op["id"])
                    keep = {k: hit.get(k) for k in PICTURE_FIELDS if k not in (op.get("pictures") or [])}
                    fields = {**op["fields"], **keep}
                    await _send(
                        decks,
                        sub,
                        lambda token, *_, i=op["id"], f=fields, u=owner: client.update_custom_card(
                            token, i, f, u
                        ),
                    )
                else:
                    await _send(decks, sub, lambda token, *_, i=op["id"]: client.delete_custom_card(token, i))
        except DeckError as exc:
            progress["done"] = n
            if exc.kind == "contract":
                raise DeckError(
                    "rejected",
                    f"Archidekt refused “{op.get('name') or kind_op}”: {str(exc).rstrip('.')}. "
                    + (
                        f"The {n} change{'s' if n != 1 else ''} before it were made."
                        if n
                        else "Nothing was changed."
                    ),
                ) from exc
            raise
        if kind == "collection_tags" and kind_op in ("edit", "delete"):
            held = next((i for i in before if i["id"] == op["id"]), None)
            if held is not None:
                BinderStore(decks.db).rename_tag(
                    sub, str(held["name"]), str(op["name"]) if kind_op == "edit" else ""
                )
        progress["done"] = n + 1
    mismatches = await settled(
        lambda: _check(decks, sub, kind, ops, made),
        lambda found: any(NOT_CHECKED not in m for m in found),
    )
    result = {
        "list": kind,
        "done": len(ops),
        "before": before,
        "verified": not mismatches,
        "mismatches": mismatches,
        "snapshot_id": None,
    }
    decks.record_applied(row["id"], result, progress)
    return decks.describe(sub, row["id"])


def _owner(decks: DeckService, sub: str) -> int:
    link = decks.db.get_link(sub)
    uid = str((link or {}).get("archidekt_user_id") or "")
    if not is_digits(uid):
        if link is None:
            raise DeckError("not_linked", refusals.not_linked(decks.settings.public_url))
        raise DeckError("not_linked", refusals.no_user_id(decks.settings.public_url))
    return int(uid)


NOT_CHECKED = "” was not checked: your "


def _not_reached(name: str, what: str) -> str:
    return f"“{name}{NOT_CHECKED}{what} list is too long to read back whole"


async def _check(
    decks: DeckService, sub: str, kind: str, ops: list[dict[str, Any]], made: dict[int, Any]
) -> list[str]:
    out: list[str] = []
    if kind == "default_categories":
        rows: dict[int, list[str]] = {}
        page = 1
        whole = False
        while page <= CHECK_PAGES and not whole:
            got = await read(decks, sub, kind, page=page)
            rows.update({r["oracle_id"]: r["categories"] for r in got["items"] if r["oracle_id"] is not None})
            page += 1
            whole = not got["more"]
        for op in ops:
            if op["oracle_id"] not in rows and not whole:
                out.append(_not_reached(op["name"], "default categories"))
            elif category_key(rows.get(op["oracle_id"])) != category_key(op["categories"]):
                out.append(f"“{op['name']}” does not show the categories that were sent")
        return out
    if kind == "custom_cards":
        mine, whole = await _all_customs(decks, sub)
        for n, op in enumerate(ops):
            cid = op.get("id") or (made.get(n) or {}).get("id")
            hit = await _custom_now(decks, sub, mine, whole, cid, str(op["name"]))
            if hit is None and not whole:
                out.append(_not_reached(op["name"], "custom cards"))
            elif op["op"] == "delete":
                if hit is not None:
                    out.append(f"“{op['name']}” is still there")
            elif hit is None or any(
                hit.get(k) != op["fields"].get(k) for k in ("frontName", "frontTypes", "frontText")
            ):
                out.append(f"“{op['name']}” does not read back as sent")
        return out
    items = (await read(decks, sub, kind))["items"]
    by_id = {i["id"]: i for i in items}
    for op in ops:
        name = op.get("name") or ""
        if op["op"] in ("delete", "unpin"):
            if op["id"] in by_id:
                out.append(f"“{name}” is still there")
        elif op["op"] == "remove_all":
            if items:
                out.append(f"{len(items)} pinned card{'s are' if len(items) != 1 else ' is'} still there")
        elif op["op"] == "pin":
            if not any(i["card_id"] == op["card_id"] for i in items):
                out.append(f"“{name}” is not pinned")
        elif kind == "templates":
            want = {
                "name": op["name"],
                "in_deck": op["in_deck"],
                "in_price": op["in_price"],
                "premier": op["premier"],
            }
            hit = (
                by_id.get(op.get("id"))
                if op["op"] == "edit"
                else next((i for i in items if _same(i["name"], op["name"])), None)
            )
            if hit is None or {k: hit[k] for k in want} != want:
                out.append(f"“{name}” does not read back as sent")
        elif kind in ("color_tags", "collection_tags"):
            hit = (
                by_id.get(op.get("id"))
                if op["op"] == "edit"
                else next((i for i in items if _same(i["name"], op["name"])), None)
            )
            if hit is None or hit["name"] != op["name"] or hit["color"].lower() != op["color"]:
                out.append(f"“{name}” does not read back as sent")
        elif kind == "pins":
            hit = by_id.get(op["id"])
            if hit is None or (hit["quantity"], hit["notes"], hit["finish"]) != (
                op["quantity"],
                op["notes"],
                op["finish"],
            ):
                out.append(f"“{name}” does not read back as sent")
    return out


def applied_text(changes: dict[str, Any], result: dict[str, Any]) -> str:
    if result.get("verified") is False:
        return (
            "Sent to Archidekt, but the read-back didn't confirm every change. "
            "See Technical details on the review page."
        )
    return f"Your {NOUNS.get(str(changes.get('list')), 'lists')} on Archidekt have these changes now."


PICTURE_MAX_BYTES = 1_500_000
PICTURE_SIZE = (500, 700)
PICTURE_FORMATS = ("JPEG", "PNG", "WEBP")
PICTURE_MAX_PIXELS = 8_000_000
DECODE_LOCK = threading.Lock()
_TURNS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = weakref.WeakKeyDictionary()


def decode_turn() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    turn = _TURNS.get(loop)
    if turn is None:
        turn = _TURNS[loop] = asyncio.Lock()
    return turn


def jpeg_scale(img: Any, want: tuple[int, int]) -> tuple[float, float]:
    w, h = img.size
    if img.format == "JPEG":
        img.draft("RGB", (max(1, want[0]), max(1, want[1])))
    return w / img.size[0], h / img.size[1]


def redraw_picture(raw: bytes, crop: tuple[int, int, int, int] | None = None) -> bytes:
    with DECODE_LOCK:
        return _redraw(raw, crop)


async def redraw_picture_async(raw: bytes, crop: tuple[int, int, int, int] | None = None) -> bytes:
    async with decode_turn():
        return await asyncio.to_thread(redraw_picture, raw, crop)


TOO_MANY_PIXELS = "The picture has too many pixels. Choose a smaller one."
NOT_A_PICTURE = "That file is not a picture the gateway can read. Use JPEG, PNG or WebP."


def _redraw(raw: bytes, crop: tuple[int, int, int, int] | None) -> bytes:
    import io

    from PIL import Image, UnidentifiedImageError

    if not raw:
        raise _err("Choose a picture first.")
    if len(raw) > PICTURE_MAX_BYTES:
        raise _err("The picture is larger than 1.5 MB, Archidekt's limit. Choose a smaller one.")
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as probe:
            fmt = probe.format
            w, h = probe.size
    except Image.DecompressionBombError as exc:
        raise _err(TOO_MANY_PIXELS) from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise _err(NOT_A_PICTURE) from exc
    if fmt not in PICTURE_FORMATS:
        raise _err("Use a JPEG, PNG or WebP picture.")
    if crop is None:
        cw = min(w, h * PICTURE_SIZE[0] // PICTURE_SIZE[1])
        ch = min(h, w * PICTURE_SIZE[1] // PICTURE_SIZE[0])
        crop = ((w - cw) // 2, (h - ch) // 2, cw, ch)
    left, top, cw, ch = crop
    if min(cw, ch) < 1 or left < 0 or top < 0 or left + cw > w or top + ch > h:
        raise _err("The crop is outside the picture. Crop it again.")
    try:
        with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as img:
            fx, fy = jpeg_scale(img, (w * PICTURE_SIZE[0] // cw, h * PICTURE_SIZE[1] // ch))
            if img.size[0] * img.size[1] > PICTURE_MAX_PIXELS:
                raise _err(TOO_MANY_PIXELS)
            dw, dh = img.size
            x0, y0 = min(dw - 1, round(left / fx)), min(dh - 1, round(top / fy))
            x1 = max(x0 + 1, min(dw, round((left + cw) / fx)))
            y1 = max(y0 + 1, min(dh, round((top + ch) / fy)))
            box = (x0, y0, x1, y1)
            art = img.crop(box).convert("RGBA").resize(PICTURE_SIZE, Image.LANCZOS)
    except Image.DecompressionBombError as exc:
        raise _err(TOO_MANY_PIXELS) from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise _err(NOT_A_PICTURE) from exc
    art.info.clear()
    out = io.BytesIO()
    art.save(out, format="PNG", optimize=True)
    return out.getvalue()


async def hand_change(
    decks: DeckService, sub: str, kind: str, change: dict[str, Any], seen: dict[str, Any] | None = None
) -> dict[str, Any]:
    p = await decks.propose_lists(sub, kind, [change], seen=seen)
    return await decks.apply(sub, p["proposal_id"], via="browser")


async def set_picture(
    decks: DeckService,
    sub: str,
    name: str,
    face: str,
    raw: bytes,
    crop: tuple[int, int, int, int] | None = None,
) -> dict[str, Any]:
    if face not in ("front", "back"):
        raise _err("Pick the front or the back.")
    png = await redraw_picture_async(raw, crop)
    found = await _custom_by_name(decks, sub, {"name": name}, {})
    if face == "back" and not found.get("hasBack"):
        raise _err("Switch on Has a back face and save the card first.")
    decks._writes_switch()
    url = await decks._call(sub, lambda token, *_: decks.client.upload_image(token, png))
    decks._audit("custom_card_picture_uploaded", sub=sub, detail={"face": face})
    p = await decks.propose_lists(
        sub, "custom_cards", [{"op": "edit", "name": found["name"]}], picture={f"{face}ImageUrl": url}
    )
    return await decks.apply(sub, p["proposal_id"], via="browser")


async def from_templates(decks: DeckService, sub: str, changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = (await read(decks, sub, "templates"))["items"]
    out = []
    for c in changes:
        want = c.get("from_template")
        if not want:
            out.append(c)
            continue
        if c.get("action") not in (None, "create"):
            raise _err("From_template goes with action create.")
        extra = sorted(set(c) - {"action", "category", "from_template"})
        if extra:
            raise _err(f"from_template takes the template's switches, so leave out {', '.join(extra)}.")
        t = _one(names, want, "category template")
        out.append(
            {
                "action": "create",
                "category": c.get("category") or t["name"],
                "premier": t["premier"],
                "not_in_deck": not t["in_deck"],
                "not_in_price": not t["in_price"],
            }
        )
    return out
