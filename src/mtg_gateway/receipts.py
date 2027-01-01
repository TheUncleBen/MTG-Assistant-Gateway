from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .archidekt import DEFAULT_LABEL_COLOUR, front_face, split_label
from .decks import MAX_CHANGES, back_already, category_key, is_outside_category, parse_changes
from .merge import put_back

if TYPE_CHECKING:
    from .archidekt import Deck
    from .db import Database

KEY = "receipt"
LOOK = ("categories", "printing", "finish", "label", "mana_value", "companion", "back_face")


def face_of(name: str) -> str:
    return front_face(name).casefold()


def row_of(card: Any, deck: Deck) -> dict[str, Any]:
    return {
        "name": card.name,
        "qty": card.quantity,
        "side": not deck.in_deck(card),
        "categories": list(card.categories),
        "printing": [card.set_code, str(card.collector_number)],
        "finish": card.modifier or "Normal",
        "label": card.label or "",
        "mana_value": card.custom_cmc,
        "companion": bool(card.companion),
        "back_face": bool(card.flipped_default),
    }


def _plain(name: str, value: Any) -> Any:
    if name == "categories":
        return category_key(value)
    if name == "label":
        text, colour = split_label(value or "")
        return text, colour or DEFAULT_LABEL_COLOUR
    if name == "printing":
        return tuple(str(part).casefold() for part in value)
    if name == "mana_value":
        return None if value is None else float(value)
    return value


def look_of(row: Mapping[str, Any]) -> dict[str, Any]:
    return {name: _plain(name, row[name]) for name in LOOK}


def same_row(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    return a["qty"] == b["qty"] and look_of(a) == look_of(b)


def _rows(deck: Deck, faces: set[str]) -> dict[str, dict[int, dict[str, Any]]]:
    out: dict[str, dict[int, dict[str, Any]]] = {face: {} for face in faces}
    for card in deck.cards:
        face = face_of(card.name)
        if face in faces and card.relation_id is not None:
            out[face][card.relation_id] = row_of(card, deck)
    return out


def _stands(
    wants: Iterable[Mapping[str, Any]], new: dict[int, dict[str, Any]], grown: set[int]
) -> tuple[dict[int, int], bool]:
    numbers: dict[int, int] = {}
    joined = False
    left = dict(new)
    for want in wants:
        fits = [rel for rel, row in left.items() if row["qty"] == want["qty"]] or list(left)
        same = [rel for rel in fits if look_of(left[rel]) == look_of(want)] or fits
        if same:
            numbers[want["rel"]] = same[0]
            left.pop(same[0])
            continue
        joined = True
        place = next(iter(new or grown), None)
        if place is not None:
            numbers[want["rel"]] = place
    return numbers, joined


def make(
    before: Deck,
    after: Deck,
    changes: list[Any],
    *,
    wants: Iterable[Mapping[str, Any]] = (),
    adds: Iterable[int] = (),
) -> dict[str, Any]:
    faces = {face_of(ch.card_name) for ch in changes}
    had, has = _rows(before, faces), _rows(after, faces)
    of_adds = set(adds)
    wants = list(wants)
    out: dict[str, Any] = {"rows": [], "had": {}, "has": {}, "numbers": {}, "joined": []}
    for face in sorted(faces):
        was, now = had[face], has[face]
        own = [ch for ch in changes if face_of(ch.card_name) == face]
        added = any(ch.action == "add" for ch in own)
        taken = {ch.relation_id for ch in own if ch.action in ("remove", "set_quantity")}
        gone = [rel for rel in was if rel not in now]
        new = {rel: row for rel, row in now.items() if rel not in was}
        if not added:
            for old in [rel for rel in gone if rel not in taken and None not in taken]:
                fits = [rel for rel, row in new.items() if row["qty"] == was[old]["qty"]]
                if len(fits) == 1:
                    out["numbers"][str(old)] = fits[0]
                    out["rows"].append({"rel": fits[0], "was": was[old], "made": new.pop(fits[0])})
                    gone.remove(old)
        grown = {rel for rel in was if rel in now and now[rel]["qty"] > was[rel]["qty"]}
        mine = [w for w in wants if face_of(w["name"]) == face]
        if mine and (new or grown):
            numbers, joined = _stands(mine, new, grown)
            out["numbers"].update({str(old): rel for old, rel in numbers.items()})
            if joined:
                out["joined"].append(mine[0]["name"])
        for rel in was:
            if rel not in now or (
                was[rel]["qty"] == now[rel]["qty"] and look_of(was[rel]) == look_of(now[rel])
            ):
                continue
            row = {"rel": rel, "was": was[rel], "made": now[rel]}
            if rel in grown and added or rel in of_adds:
                row["add"] = True
            out["rows"].append(row)
        out["rows"] += [{"rel": rel, "was": None, "made": row} for rel, row in new.items()]
        out["rows"] += [{"rel": rel, "was": was[rel], "made": None} for rel in gone]
        out["had"][face] = {str(rel): row["qty"] for rel, row in was.items()}
        out["has"][face] = [*now]
    return out


def keep(db: Database, sub: str, proposal_id: str, receipt: dict[str, Any]) -> None:
    with db.tx() as c:
        c.execute(
            "UPDATE proposals SET result_json = json_set(COALESCE(result_json, '{}'), ?, json(?)) "
            "WHERE id = ? AND owner_sub = ?",
            (f"$.{KEY}", json.dumps(receipt), proposal_id, sub),
        )


def is_all(receipt: Mapping[str, Any], changes: list[Any]) -> bool:
    asked: dict[str, int] = {}
    for ch in changes:
        if ch.action != "add":
            return bool(receipt["rows"])
        face = face_of(ch.card_name)
        asked[face] = asked.get(face, 0) + (ch.quantity or 1)
    for row in receipt["rows"]:
        was, made = row["was"] or {}, row["made"] or {}
        face = face_of((was or made)["name"])
        asked[face] = asked.get(face, 0) - made.get("qty", 0) + was.get("qty", 0)
    return not any(asked.values())


def plain_change(change: Mapping[str, Any], deck: Deck) -> dict[str, Any]:
    out = {k: v for k, v in change.items() if k not in ("rows_left", "back", "row")}
    if out["action"] == "remove":
        out["seen"] = next((c.quantity for c in deck.cards if c.relation_id == out["relation_id"]), 1)
    return out


def load(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    result = (row or {}).get("result")
    kept = result.get(KEY) if isinstance(result, dict) else None
    return kept if isinstance(kept, dict) else None


def _stored(db: Database, sub: str, deck_id: str) -> list[tuple[str, dict[str, Any]]]:
    with db.tx() as c:
        rows = c.execute(
            "SELECT id, json_extract(result_json, ?) FROM proposals WHERE owner_sub = ? AND deck_id = ? "
            "AND kind = 'edit' AND json_type(result_json, ?) = 'object' "
            "ORDER BY COALESCE(applied_at, created_at), rowid",
            (f"$.{KEY}", sub, deck_id, f"$.{KEY}"),
        ).fetchall()
    return [(str(row[0]), json.loads(row[1])) for row in rows]


def of_deck(db: Database, sub: str, deck_id: str) -> list[dict[str, Any]]:
    return [receipt for _, receipt in _stored(db, sub, deck_id)]


def older_undos(db: Database, sub: str, deck_id: str, proposal_id: str) -> list[dict[str, Any]]:
    undos: set[str] = set()
    past, out = False, []
    for pid, receipt in _stored(db, sub, deck_id):
        if pid == proposal_id:
            past = True
            continue
        if past and pid not in undos:
            continue
        undos.update(receipt.get("begun") or [])
        if past:
            out.append(receipt)
    return out


def taken_out(db: Database, sub: str, deck_id: str) -> set[int]:
    stored = _stored(db, sub, deck_id)
    undos = {pid for _, receipt in stored for pid in receipt.get("begun") or []}
    out: set[int] = set()
    for pid, receipt in stored:
        out -= {int(old) for old in receipt.get("numbers") or {}}
        for row in receipt["rows"]:
            if row["made"]:
                out.discard(row["rel"])
            elif pid in undos:
                out.add(row["rel"])
    return out


def _moves(receipts: Iterable[Mapping[str, Any]], numbers: Numbers) -> dict[int, int]:
    moves: dict[int, int] = {}
    for receipt in receipts:
        for row in receipt["rows"]:
            by = (row["made"] or {}).get("qty", 0) - (row["was"] or {}).get("qty", 0)
            if by:
                rel = numbers.now(row["rel"])
                moves[rel] = moves.get(rel, 0) + by
    return moves


class Numbers:
    def __init__(self, receipts: Iterable[dict[str, Any]]):
        self.to: dict[int, int] = {}
        self.known: dict[str, set[int]] = {}
        self.last: dict[int, dict[str, Any]] = {}
        for receipt in receipts:
            self.learn(receipt)

    def learn(self, receipt: Mapping[str, Any]) -> None:
        for row in receipt.get("rows") or []:
            rel = (receipt.get("numbers") or {}).get(str(row["rel"]))
            if rel is not None:
                self.known.setdefault(face_of((row["was"] or row["made"])["name"]), set()).add(rel)
        for old, rel in (receipt.get("numbers") or {}).items():
            if int(old) != rel:
                self.to.pop(rel, None)
                self.to[int(old)] = rel
                if int(old) in self.last:
                    self.last[rel] = self.last[int(old)]
        for row in receipt.get("rows") or []:
            if row["made"] is not None:
                self.last[self.now(row["rel"])] = row["made"]
        for face, rels in (receipt.get("had") or {}).items():
            self.known.setdefault(face, set()).update(int(rel) for rel in rels)
        for face, rels in (receipt.get("has") or {}).items():
            self.known.setdefault(face, set()).update(rels)

    def now(self, rel: int) -> int:
        seen = {rel}
        while rel in self.to and self.to[rel] not in seen:
            rel = self.to[rel]
            seen.add(rel)
        return rel


@dataclass
class Plan:
    steps: list[list[dict[str, Any]]] = field(default_factory=list)
    wants: list[dict[str, Any]] = field(default_factory=list)
    adds: list[int] = field(default_factory=list)
    targets: dict[str, int] = field(default_factory=dict)
    numbers: dict[str, int] = field(default_factory=dict)
    moved: list[dict[str, Any]] = field(default_factory=list)
    extra: list[dict[str, Any]] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    there: list[str] = field(default_factory=list)
    short: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)
    took: bool = False

    def said(self, begun: bool) -> dict[str, Any]:
        names = {
            key: list(dict.fromkeys(getattr(self, key))) for key in ("changed", "gone", "there", "before")
        }
        once = (
            {"moved": [], "extra": [], "there": []} if begun else {"moved": self.moved, "extra": self.extra}
        )
        return {**names, **once, "nothing": not self.steps and not begun}


def _tag(label: str) -> dict[str, Any]:
    text, colour = split_label(label)
    if not text and colour in ("", DEFAULT_LABEL_COLOUR):
        return {"label": ""}
    return {"label": text, "back": True, **({"color": colour} if colour else {})}


def _put_in(row: Mapping[str, Any], side: bool, left: list[int]) -> dict[str, Any]:
    change: dict[str, Any] = {
        "action": "add",
        "card_name": row["name"],
        "quantity": row["qty"],
        "back": True,
        "rows_left": left,
    }
    if row["categories"]:
        change.update(category=row["categories"][0], categories=row["categories"])
    if all(row["printing"]):
        change.update(set_code=str(row["printing"][0]).lower(), collector_number=row["printing"][1])
    if row["finish"] != "Normal":
        change["finish"] = row["finish"].lower()
    for name, key in (("companion", "companion"), ("back_face", "flipped_default")):
        if row[name]:
            change[key] = True
    tag = _tag(row["label"])
    if tag["label"] or "color" in tag:
        change.update(tag)
    if row["mana_value"] is not None:
        change["mana_value"] = row["mana_value"]
    if side:
        change["zone"] = "side"
    return change


def _look_back(was: Mapping[str, Any], fields: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if "categories" in fields:
        cats = was["categories"]
        more = {"categories": cats} if len(cats) > 1 else {}
        out.append({"action": "set_category", **({"category": cats[0], **more} if cats else {"back": True})})
    if "printing" in fields and all(was["printing"]):
        change = {"action": "set_printing", "set_code": str(was["printing"][0]).lower()}
        change["collector_number"] = was["printing"][1]
        if "finish" in fields:
            change["finish"] = was["finish"].lower()
        out.append(change)
    elif "finish" in fields:
        out.append({"action": "set_finish", "finish": was["finish"].lower()})
    if "label" in fields:
        out.append({"action": "set_label", **_tag(was["label"])})
    if "mana_value" in fields:
        out.append({"action": "set_mana_value", "mana_value": was["mana_value"]})
    if "companion" in fields:
        out.append({"action": "set_companion", "companion": was["companion"]})
    if "back_face" in fields:
        out.append({"action": "set_back_face", "back_face": was["back_face"]})
    return out


def _in_steps(changes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    steps: list[list[dict[str, Any]]] = []
    for change in changes:
        face, rel = face_of(change["card_name"]), change.get("relation_id")
        for step in steps:
            if len(step) < MAX_CHANGES and not any(
                face_of(o["card_name"]) == face and (rel is None or o.get("relation_id") in (None, rel))
                for o in step
            ):
                step.append(change)
                break
        else:
            steps.append([change])
    return steps


def _renumbered(
    receipt: Mapping[str, Any], face: str, now: dict[int, dict[str, Any]], numbers: Numbers
) -> dict[int, int]:
    kept = [numbers.now(rel) for rel in (receipt.get("has") or {}).get(face, [])]
    missing = [rel for rel in kept if rel not in now]
    strange = [rel for rel in now if rel not in numbers.known.get(face, set())]
    made = {
        numbers.now(row["rel"]): row["made"]
        for row in receipt["rows"]
        if row["made"] is not None and face_of(row["made"]["name"]) == face
    }
    if len(missing) != 1 or missing[0] not in made:
        return {}
    want = numbers.last.get(missing[0]) or made[missing[0]]
    return {missing[0]: strange[0]} if len(strange) == 1 and same_row(now[strange[0]], want) else {}


def record(
    db: Database,
    sub: str,
    proposal_id: str,
    before: Deck,
    after: Deck,
    changes: list[Any],
    *,
    wants: Iterable[Mapping[str, Any]] = (),
    adds: Iterable[int] = (),
) -> dict[str, Any]:
    earlier = of_deck(db, sub, before.id)
    numbers = Numbers(earlier)
    made = make(before, after, changes, wants=wants, adds=adds)
    now = _rows(before, {face_of(ch.card_name) for ch in changes})
    for receipt in reversed(earlier):
        for face in set(now) & set(receipt.get("has") or {}):
            found = _renumbered(receipt, face, now[face], numbers)
            numbers.learn({"numbers": found})
            made["numbers"] = {**{str(old): rel for old, rel in found.items()}, **made["numbers"]}
    keep(db, sub, proposal_id, made)
    return made


def _name_moved(
    plan: Plan,
    receipt: Mapping[str, Any],
    face: str,
    now: dict[int, dict[str, Any]],
    numbers: Numbers,
    took: dict[int, int],
    added: int,
) -> int:
    known = {numbers.now(int(rel)): qty for rel, qty in receipt["had"].get(face, {}).items()}
    more = sum(max(0, row["qty"] - took.get(rel, 0) - known.get(rel, 0)) for rel, row in now.items())
    n = min(added - sum(took.values()), more)
    if n > 0:
        plan.moved.append({"name": next(iter(now.values()))["name"], "n": n})
    return max(0, n)


def plan_undo(
    receipt: dict[str, Any],
    deck: Deck,
    numbers: Numbers,
    *,
    renamed: Callable[[str], str] = str,
    older: Iterable[Mapping[str, Any]] = (),
    own: Iterable[Mapping[str, Any]] = (),
    out: Iterable[int] = (),
) -> Plan:
    plan = Plan()
    changes: list[dict[str, Any]] = []
    tried = receipt.get("targets") or {}
    begun = bool(receipt.get("begun"))
    taken = {numbers.now(rel) for rel in out}
    moves, counted = _moves(older, numbers), _moves(own, numbers)
    faces: dict[str, list[dict[str, Any]]] = {}
    for row in receipt["rows"]:
        faces.setdefault(face_of((row["was"] or row["made"])["name"]), []).append(row)
    rows_now = _rows(deck, set(faces))

    def side_of(row: Mapping[str, Any], cats: list[str]) -> bool:
        return is_outside_category(deck, cats[0]) if cats else bool(row["side"])

    def kept_cats(row: Mapping[str, Any]) -> dict[str, Any]:
        cats = list(dict.fromkeys(new for c in row["categories"] if (new := renamed(c))))
        return {**row, "categories": cats}

    for face, rows in faces.items():
        now = rows_now[face]
        found = _renumbered(receipt, face, now, numbers)
        if found:
            plan.numbers.update({str(old): rel for old, rel in found.items()})
            numbers.learn({"numbers": found})
        took: dict[int, int] = {}
        over = added = 0
        for row in rows:
            rel = numbers.now(row["rel"])
            cur = now.get(rel)
            was = kept_cats(row["was"]) if row["was"] else None
            made = kept_cats(row["made"]) if row["made"] else None
            if made is None and was is not None:
                want = {**was, "rel": row["rel"], "qty": was["qty"]}
                if cur is not None:
                    plan.there.append(was["name"])
                    continue
                left = sorted(numbers.known.get(face, set()))
                side = side_of(was, was["categories"])
                changes.append({**_put_in(was, side, left), "row": row["rel"]})
                plan.wants.append(want)
                continue
            assert made is not None
            target = {"card_name": made["name"], "relation_id": rel}
            if cur is not None and cur["side"]:
                target["zone"] = "side"
            if was is None:
                if rel in counted or cur is not None and cur["qty"] == tried.get(str(rel)):
                    plan.took = True
                    if begun and rel not in counted:
                        plan.before.append(made["name"])
                    continue
                added += made["qty"]
                if cur is None:
                    plan.short.append(made["name"])
                    continue
                took[rel] = min(cur["qty"], made["qty"])
                over += max(0, cur["qty"] - made["qty"])
                rest = cur["qty"] - made["qty"]
                plan.targets[str(rel)] = max(0, rest)
                how = {"action": "set_quantity", "quantity": rest} if rest > 0 else {"action": "remove"}
                changes.append({**how, **target, "seen": cur["qty"]})
                continue
            by = made["qty"] - was["qty"]
            if by and rel in counted:
                by = 0
                plan.took = True
            if by > 0 and row.get("add"):
                added += by
                plan.adds.append(rel)
                if cur is None:
                    plan.short.append(made["name"])
                    continue
                moved = moves.get(rel, 0)
                if cur["qty"] < made["qty"] + moved:
                    if cur["qty"] != was["qty"] + moved:
                        (plan.changed if begun else plan.short).append(made["name"])
                    elif begun or str(rel) in tried:
                        plan.took = True
                    else:
                        plan.before.append(made["name"])
                    continue
                took[rel] = by
                over += cur["qty"] - made["qty"]
            if by:
                if cur is None and by < 0 and rel in taken:
                    mine = set(numbers.to.values()) - {numbers.now(r["rel"]) for r in rows}
                    alike = [at for at, one in now.items() if at in mine and look_of(one) == look_of(was)]
                    if len(alike) == 1:
                        new = alike[0]
                        seen = now[new]["qty"]
                        plan.numbers[str(row["rel"])] = new
                        plan.targets[str(new)] = seen - by
                        add = {"action": "set_quantity", "quantity": seen - by, "seen": seen}
                        zone = {"zone": "side"} if now[new]["side"] else {}
                        changes.append({**add, "card_name": made["name"], "relation_id": new, **zone})
                        continue
                    left = sorted(numbers.known.get(face, set()))
                    back_in = {**was, "qty": -by}
                    change = _put_in(back_in, side_of(was, was["categories"]), left)
                    changes.append({**change, "row": row["rel"]})
                    plan.wants.append({**back_in, "rel": row["rel"]})
                    continue
                if cur is None:
                    plan.gone.append(made["name"])
                    continue
                qty = cur["qty"] - by
                floor = was["qty"] + moves.get(rel, 0)
                if by > 0:
                    qty = max(0, min(cur["qty"], floor), qty)
                same = cur["qty"] == was["qty"] and by < 0 and row.get("add")
                if same or cur["qty"] == tried.get(str(rel)):
                    qty = cur["qty"]
                    plan.there += [made["name"]] if by < 0 else []
                    plan.took = True
                    if begun:
                        plan.before.append(made["name"])
                elif qty == cur["qty"] == floor:
                    plan.before.append(made["name"])
                elif qty == cur["qty"]:
                    plan.changed.append(made["name"])
                else:
                    plan.targets[str(rel)] = qty
                    how = {"action": "set_quantity", "quantity": qty} if qty else {"action": "remove"}
                    changes.append({**how, **target, "seen": cur["qty"]})
                if not qty:
                    continue
            merged = put_back(look_of(was), look_of(made), look_of(cur or made))
            if merged.changed and cur is None:
                plan.gone.append(made["name"])
                continue
            if not merged.changed and not merged.clashes:
                if look_of(was) != look_of(made):
                    if begun or by:
                        plan.took = True
                    else:
                        plan.before.append(made["name"])
            if merged.clashes:
                plan.changed.append(made["name"])
            changes += [{**change, **target} for change in _look_back(was, set(merged.changed))]
        if added:
            moved = _name_moved(plan, receipt, face, now, numbers, took, added)
            if over > moved:
                plan.extra.append({"name": (rows[0]["made"] or rows[0]["was"])["name"], "n": over - moved})
    asked = [one for change in changes for one in parse_changes([change], row_flags=True)]
    back = back_already(deck, asked)
    for at, rel in back.items():
        plan.there.append(changes[at]["card_name"])
        of_face = [i for i, ch in enumerate(changes) if ch["action"] == "add"]
        want = plan.wants[of_face.index(at)]
        plan.numbers[str(want["rel"])] = rel
        want["there"] = True
    plan.wants = [want for want in plan.wants if not want.pop("there", False)]
    left_over = [ch for i, ch in enumerate(changes) if i not in back]
    for ch in left_over:
        if ch["action"] == "add":
            ch["rows_left"] = sorted({*ch["rows_left"], *back.values()})
    plan.steps = _in_steps(left_over)
    return plan
