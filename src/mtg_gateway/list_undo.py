from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from . import account_lists, merge
from .archidekt_account import CUSTOM_CARD_FIELDS
from .decks import DeckError, DeckService, category_key
from .theme import plural
from .watch_undo import joined, names_or_count

PICTURES = account_lists.PICTURE_FIELDS
PUT_BACK_SECONDS = 20.0
FIELDS = {
    "templates": ("name", "in_deck", "in_price", "premier"),
    "color_tags": ("name", "color"),
    "collection_tags": ("name", "color"),
    "pins": ("quantity", "notes"),
    "default_categories": ("categories",),
    "custom_cards": tuple(CUSTOM_CARD_FIELDS),
}
WORDS = {
    "name": "name",
    "in_deck": account_lists.TEMPLATE_WORDS["in_deck"],
    "in_price": account_lists.TEMPLATE_WORDS["in_price"],
    "premier": account_lists.TEMPLATE_WORDS["premier"],
    "color": "color",
    "notes": "note",
    "categories": "default categories",
    "frontImageUrl": "picture",
    "backImageUrl": "back picture",
    **{k: v for k, v in account_lists.FIELD_WORDS.items() if k != "cmc"},
}
MANY = ("categories", "frontTypes", "frontSubTypes", "frontSuperTypes")
MANY_BACK = ("backTypes", "backSubTypes", "backSuperTypes")
PIN = ("name", "set_code", "collector_number", "finish")
STILL_THERE = "was changed in another place since, so it stays."
GONE = "is not on Archidekt any more."


def shown(kind: str, item: dict[str, Any]) -> dict[str, Any]:
    out = {k: item.get(k) for k in FIELDS[kind]}
    if kind == "default_categories":
        out["categories"] = list(category_key(out["categories"])) if out["categories"] else []
    elif kind == "custom_cards":
        out = {k: (v or None) if isinstance(v, str) else v for k, v in out.items()}
        out["hasBack"] = bool(out.get("hasBack"))
    elif "color" in out:
        out["color"] = str(out["color"] or "").lower()
    return out


def sent(kind: str, op: dict[str, Any]) -> dict[str, Any]:
    was = op.get("was") or {}
    now = {**was, **(op.get("fields") or op)}
    if kind == "custom_cards" and not now.get("hasBack"):
        now["backImageUrl"] = None
    return shown(kind, now)


def whole(kind: str, item: dict[str, Any]) -> dict[str, Any]:
    now = shown(kind, item)
    if kind == "pins":
        now.update({k: item.get(k) for k in PIN})
    elif kind == "custom_cards":
        now = {k: v or None for k, v in now.items()}
    return {k: v for k, v in now.items() if k not in PICTURES}


async def equals(decks: DeckService, sub: str, kind: str, made: dict[str, Any]) -> list[dict[str, Any]]:
    if kind == "custom_cards":
        items = await account_lists.customs_like(decks, sub, str(made["frontName"]))
    else:
        items = (await account_lists.read(decks, sub, kind))["items"]
    return [i for i in items if whole(kind, i) == made]


@dataclass
class Plan:
    change: dict[str, Any] | None
    pictures: dict[str, str] = field(default_factory=dict)
    left: list[str] = field(default_factory=list)
    copies: int | None = None


def plan(kind: str, was: dict[str, Any], made: dict[str, Any], stored: dict[str, Any]) -> Plan:
    now = shown(kind, stored)
    got = merge.put_back(was, made, now, counts=("quantity",) if kind == "pins" else ())
    left = [WORDS[k] for k in got.clashes if k in WORDS]
    back = {k: got.values.get(k) for k in got.changed}
    copies = None
    if kind == "pins" and "quantity" in back:
        back["quantity"] = max(1, back["quantity"])
        copies = back["quantity"] if back["quantity"] != was["quantity"] else None
        if back["quantity"] == now["quantity"]:
            del back["quantity"]
    if kind == "custom_cards":
        if "frontManaCost" not in back or back.get("cmc") is None:
            back.pop("cmc", None)
        pictures = {k: back.pop(k) for k in PICTURES if back.get(k)}
        back = {k: v for k, v in back.items() if k not in PICTURES}
        if not back and not pictures:
            return Plan(None, left=left)
        fields = {"fields": back} if back else {}
        return Plan({"op": "edit", "name": stored["name"], **fields}, pictures, left)
    if not back:
        return Plan(None, left=left, copies=copies)
    if kind == "pins":
        return Plan({"op": "edit", "pin_id": stored["id"], **back}, left=left, copies=copies)
    if kind == "default_categories":
        card = {"card": stored["name"]}
        if not back["categories"]:
            return Plan({"op": "clear", **card}, left=left)
        return Plan({"op": "set", **card, "categories": back["categories"]}, left=left)
    if "name" in back:
        back["new_name"] = back.pop("name")
    return Plan({"op": "edit", "name": stored["name"], **back}, left=left)


def left_words(left: list[str], name: str) -> str:
    if not left:
        return ""
    one = len(left) == 1 and left[0] not in {WORDS[k] for k in (*MANY, *MANY_BACK)}
    what = joined([w if w.startswith("“") else f"the {w}" for w in left])
    return (
        f"{what[:1].upper()}{what[1:]} of “{name}” {'was' if one else 'were'} changed in another place since "
        f"and {'stays as it is' if one else 'stay as they are'}."
    )


def copies_words(copies: int | None, name: str) -> str:
    if copies is None:
        return ""
    return (
        f"“{name}” has {plural(copies, 'copy', 'copies')} now, because the number of copies was changed in "
        "another place too."
    )


async def all_defaults(decks: DeckService, sub: str) -> tuple[list[dict[str, Any]], bool]:
    items: list[dict[str, Any]] = []
    for page in range(1, account_lists.CHECK_PAGES + 1):
        got = await account_lists.read(decks, sub, "default_categories", page=page)
        items += got["items"]
        if not got["more"]:
            return items, True
    return items, False


async def cards_with(decks: DeckService, sub: str, template: str) -> list[dict[str, Any]] | None:
    try:
        items, whole = await all_defaults(decks, sub)
    except DeckError:
        return None
    if not whole:
        return None
    return [
        {
            "oracle_id": i["oracle_id"],
            "name": i["name"],
            "was": list(i["categories"]),
            "made": [n for n in i["categories"] if n.casefold() != template.casefold()],
        }
        for i in items
        if i["oracle_id"] is not None and any(n.casefold() == template.casefold() for n in i["categories"])
    ]


async def give_cards_back(
    decks: DeckService, sub: str, cards: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        items, whole = await all_defaults(decks, sub)
    except DeckError:
        return cards, []
    now = {i["oracle_id"]: i["categories"] for i in items}
    todo: list[dict[str, Any]] = []
    other: list[str] = []
    rest: list[dict[str, Any]] = []
    for card in cards:
        if card["oracle_id"] not in now and not whole:
            rest.append(card)
            continue
        there = category_key(now.get(card["oracle_id"]))
        if there == category_key(card["was"]):
            continue
        if there == category_key(card["made"]):
            todo.append(card)
        else:
            other.append(card["name"])
    until = time.monotonic() + PUT_BACK_SECONDS
    size = account_lists.MAX_CHANGES
    for at in range(0, len(todo), size):
        part = todo[at : at + size]
        if at and time.monotonic() >= until:
            return [*rest, *todo[at:]], other
        try:
            p = await account_lists.propose(
                decks,
                sub,
                "default_categories",
                [{"op": "set", "card": c["name"], "categories": c["was"]} for c in part],
                cards={c["name"]: c["oracle_id"] for c in part},
            )
            await decks.apply(sub, p["proposal_id"], via="browser")
        except DeckError:
            return [*rest, *todo[at:]], other
    return rest, other


def other_words(names: list[str]) -> str:
    if not names:
        return ""
    return (
        f"The default categories of {names_or_count(names)} were changed in another place since and stay "
        "as they are."
    )
