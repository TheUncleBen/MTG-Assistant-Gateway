from __future__ import annotations

import logging
from typing import Any

from .db import HOLDING_STATES, hold_reason, replaced_hold_reason

logger = logging.getLogger(__name__)

SOFT_PER_DECK = 20
WHAT_CHANGED_MAX = 400

_VERBS = {
    "add": lambda r: f"adds {r.get('qty') or 1}",
    "remove": lambda r: "removes it",
    "change": lambda r: f"changes its count from {r.get('before')} to {r.get('after')}",
    "category": lambda r: "moves its category",
    "finish": lambda r: "changes its finish",
    "printing": lambda r: "changes its printing",
    "label": lambda r: "changes its color tag",
    "mana_value": lambda r: "changes its custom mana value",
    "companion": lambda r: "switches its companion",
    "back_face": lambda r: "switches its back face",
    "commander": lambda r: "changes the commander",
}


def _verb(r: dict[str, Any]) -> str:
    f = _VERBS.get(str(r.get("kind")))
    return f(r) if f else "changes it"


def _cards(rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in rows or []:
        name = str(r.get("name") or "").strip()
        if name and r.get("kind") in _VERBS:
            out.setdefault(name.casefold(), r)
    return out


def overlaps(
    waiting: list[dict[str, Any]], rows: list[dict[str, Any]] | None, numbers: dict[str, Any]
) -> list[str]:
    mine = _cards(rows)
    my_cats, my_moves = _deck_categories(rows), _filed(rows)
    out: list[str] = []
    for note in waiting:
        theirs = _cards(note.get("rows"))
        no = numbers.get(note["id"])
        label = f"#{no}" if no else "another waiting change"
        for key, r in mine.items():
            other = theirs.get(key)
            if other is None:
                continue
            out.append(f"{r.get('name')}: {label} {_verb(other)}; this request {_verb(r)}.")
        their_cats, their_moves = _deck_categories(note.get("rows")), _filed(note.get("rows"))
        for key, cat in my_cats.items():
            for card in their_moves.get(key, []):
                where = f"“{cat.get('name')}”"
                out.append(f"{where}: this request {_cat_verb(cat)}; {label} moves {card} in or out of it.")
        for key, cat in their_cats.items():
            for card in my_moves.get(key, []):
                where = f"“{cat.get('name')}”"
                out.append(f"{where}: {label} {_cat_verb(cat)}; this request moves {card} in or out of it.")
    return out


def _deck_categories(rows: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    return {
        str(r["name"]).casefold(): r
        for r in rows or []
        if r.get("kind") == "deck_category" and str(r.get("name") or "").strip()
    }


def _filed(rows: list[dict[str, Any]] | None) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for r in rows or []:
        if r.get("kind") != "category" or not r.get("name"):
            continue
        before = {c.strip() for part in str(r.get("before") or "").split(" / ") for c in part.split(", ")}
        after = {c.strip() for part in str(r.get("after") or "").split(" / ") for c in part.split(", ")}
        for cat in (before ^ after) - {""}:
            cards = out.setdefault(cat.casefold(), [])
            if r["name"] not in cards:
                cards.append(str(r["name"]))
    return out


def _cat_verb(r: dict[str, Any]) -> str:
    if r.get("delete"):
        return "deletes it"
    if r.get("rename_to"):
        return f"renames it to “{r['rename_to']}”"
    return "changes it"


def member_arrows(text: Any) -> str:
    return str(text or "").replace(" -> ", " → ")


def what_changed(old_rows: list[dict[str, Any]] | None, new_rows: list[dict[str, Any]] | None) -> str:
    from .decks import row_line

    def clean(rows: list[dict[str, Any]] | None) -> list[tuple[str, str]]:
        out = []
        for r in rows or []:
            r = {
                k: v
                for k, v in r.items()
                if k not in ("guessed_from", "missing", "unchecked", "breaks", "not_made", "row")
            }
            out.append((row_line(r), _in_words(r)))
        return out

    old, new = clean(old_rows), clean(new_rows)
    was = {line for line, _ in old}
    now = {line for line, _ in new}

    def low(line: str) -> str:
        return line[:1].lower() + line[1:] if line.startswith(("Add ", "Remove ")) else line

    gone = [f"no longer {words or low(line)}" for line, words in old if line not in now]
    also = "" if gone else "also "
    bits = [f"now {also}{words}" if words else f"now {low(line)}" for line, words in new if line not in was]
    bits += gone
    text = member_arrows("; ".join(bits)) or "the same changes"
    return text if len(text) <= WHAT_CHANGED_MAX else text[: WHAT_CHANGED_MAX - 3] + "..."


def _in_words(r: dict[str, Any]) -> str:
    verb = {"add": "adds", "remove": "takes out"}.get(str(r.get("kind")))
    if not verb or not r.get("name"):
        return ""
    try:
        qty = int(r.get("qty") or 1)
    except (TypeError, ValueError):
        qty = 1
    return f"{verb} {qty} {r['name']}" if qty > 1 else f"{verb} {r['name']}"


CAUSES_SEP = "|"


def hold_causes(reason: Any) -> list[str]:
    return [c for c in str(reason or "").split(CAUSES_SEP) if c]


def _cause_key(cause: str) -> str:
    kind, _, rest = cause.partition(":")
    return kind + ":" + rest.split(":", 1)[0]


def add_hold(db: Any, sub: str, proposal_id: str, cause: str) -> None:
    row = db.get_proposal(proposal_id, sub)
    if row is None or row.get("state") != "pending":
        return
    causes = hold_causes(row.get("status_reason")) if row.get("status") == "held" else []
    if cause in causes:
        return
    causes = [c for c in causes if _cause_key(c) != _cause_key(cause)] + [cause]
    db.set_hold(proposal_id, sub, CAUSES_SEP.join(causes))


def settle(svc: Any, sub: str, proposal_id: str, state: str) -> None:
    try:
        db = svc.db
        if state in HOLDING_STATES:
            for dep in db.dependents(sub, proposal_id):
                note = db.get_proposal(proposal_id, sub) or {}
                add_hold(
                    db,
                    sub,
                    dep,
                    hold_reason({"id": proposal_id, "board_no": note.get("board_no"), "state": state}),
                )
            if state in ("rejected", "withdrawn"):
                for link in db.proposal_links(sub, [proposal_id]):
                    if link["proposal_id"] == proposal_id and link["kind"] == "replaces":
                        old = db.get_proposal(link["other_id"], sub)
                        if old is not None and old["state"] == "replaced":
                            if db.reopen_proposal(old["id"], sub, max_pending=svc.max_pending()):
                                settle(svc, sub, old["id"], "pending")
        elif state in ("applied", "pending"):
            if state == "applied":
                close_replaced_on_apply(svc, sub, proposal_id)
                hold_replacing(svc, sub, proposal_id)
            for dep in db.dependents(sub, proposal_id):
                row = db.get_proposal(dep, sub)
                if row and row.get("status") == "held" and not _still_blocked(db, sub, dep):
                    causes = hold_causes(row.get("status_reason"))
                    rest = [c for c in causes if not c.startswith("depends:")]
                    if rest != causes:
                        db.set_hold(dep, sub, CAUSES_SEP.join(rest) if rest else None)
    except Exception:
        logger.exception("settling the links of a proposal failed")


def close_replaced_on_apply(svc: Any, sub: str, proposal_id: str) -> None:
    db = svc.db
    no = db.proposal_board_numbers(sub, [proposal_id]).get(proposal_id)
    for link in db.proposal_links(sub, [proposal_id]):
        if link["proposal_id"] != proposal_id or link["kind"] != "replaces":
            continue
        old = db.get_proposal(link["other_id"], sub)
        if (
            old is not None
            and old["state"] == "pending"
            and db.close_proposal(old["id"], sub, "replaced", f"replaced by #{no}" if no else "replaced")
        ):
            settle(svc, sub, old["id"], "withdrawn")


def hold_replacing(svc: Any, sub: str, proposal_id: str) -> None:
    db = svc.db
    for link in db.proposal_links(sub, [proposal_id]):
        if link["other_id"] != proposal_id or link["kind"] != "replaces":
            continue
        new = db.get_proposal(link["proposal_id"], sub)
        if new is not None and new["state"] == "pending":
            add_hold(db, sub, new["id"], replaced_hold_reason(proposal_id))


REPLACED_BY_WAITING = "{new} would replace this. Apply one of them, not both."
REPLACES_WAITING = "This replaces {old}, which still waits."
REPLACED_BY = "Replaced by {new}."


def number(row: dict[str, Any]) -> str:
    return f"#{row['board_no']}" if row.get("board_no") else "another change"


def replaced_by_waiting(db: Any, sub: str, proposal_id: str) -> dict[str, Any] | None:
    for link in db.proposal_links(sub, [proposal_id]):
        if link["other_id"] == proposal_id and link["kind"] == "replaces":
            other = db.get_proposal(link["proposal_id"], sub)
            if other is not None and other["state"] == "pending":
                return other
    return None


def replace_note(db: Any, sub: str, row: dict[str, Any]) -> str | None:
    pid = row["id"]
    if row.get("state") == "pending":
        later = replaced_by_waiting(db, sub, pid)
        if later is not None:
            return REPLACED_BY_WAITING.format(new=number(later))
        olds = [
            db.get_proposal(lk["other_id"], sub) or {}
            for lk in db.proposal_links(sub, [pid])
            if lk["proposal_id"] == pid and lk["kind"] == "replaces"
        ]
        olds = [o for o in olds if o.get("state") == "pending"]
        if olds:
            return REPLACES_WAITING.format(old=", ".join(number(o) for o in olds))
    elif row.get("state") == "replaced":
        for lk in db.proposal_links(sub, [pid]):
            if lk["other_id"] == pid and lk["kind"] == "replaces":
                new = db.get_proposal(lk["proposal_id"], sub)
                if new is not None:
                    return REPLACED_BY.format(new=number(new))
    return None


WAITS_FOR = "Waits for {first}, which is not applied."


def first_step_not_applied(db: Any, sub: str, proposal_id: str) -> dict[str, Any] | None:
    for link in db.proposal_links(sub, [proposal_id]):
        if link["proposal_id"] == proposal_id and link["kind"] == "depends_on":
            other = db.get_proposal(link["other_id"], sub)
            if other is not None and other["state"] != "applied":
                return other
    return None


def link_note(db: Any, sub: str, row: dict[str, Any]) -> str:
    note = replace_note(db, sub, {**row, "state": "pending"})
    if note:
        return note
    if row.get("status") == "held":
        return ""
    first = first_step_not_applied(db, sub, row["id"])
    return WAITS_FOR.format(first=number(first)) if first is not None else ""


def _cause_text(db: Any, sub: str, cause: str) -> str:
    if cause.startswith("depends:"):
        _tag, other, closed = (cause.split(":", 2) + ["", ""])[:3]
        no = db.proposal_board_numbers(sub, [other]).get(other)
        words = {
            "rejected": "you rejected",
            "withdrawn": "was withdrawn",
            "failed": "failed",
            "expired": "expired",
        }
        which = f"#{no}" if no else "another change"
        return f"It depends on {which}, which {words.get(closed, closed)}."
    other = cause.split(":", 2)[1] if cause.count(":") >= 1 else ""
    no = db.proposal_board_numbers(sub, [other]).get(other)
    return f"It would replace {f'#{no}' if no else 'a change'}, which was applied."


def status_text(db: Any, sub: str, row: dict[str, Any]) -> str:
    from . import recheck

    status = row.get("status")
    reason = str(row.get("status_reason") or "")
    if (
        status == "held"
        and hold_causes(reason)
        and all(c.startswith(("depends:", "replaces:")) for c in hold_causes(reason))
    ):
        return " ".join(_cause_text(db, sub, c) for c in hold_causes(reason))
    if status == "updated":
        return "The deck changed since this was made; it still does exactly what was reviewed."
    return recheck.reason_text(reason)


def _still_blocked(db: Any, sub: str, proposal_id: str) -> bool:
    for link in db.proposal_links(sub, [proposal_id]):
        if link["proposal_id"] == proposal_id and link["kind"] == "depends_on":
            other = db.get_proposal(link["other_id"], sub)
            if other is not None and other["state"] in HOLDING_STATES:
                return True
    return False


def links_text(db: Any, sub: str, proposal_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    links = db.proposal_links(sub, [proposal_id])
    others = {lk["other_id"] if lk["proposal_id"] == proposal_id else lk["proposal_id"] for lk in links}
    numbers = db.proposal_board_numbers(sub, sorted(others))
    for lk in links:
        mine = lk["proposal_id"] == proposal_id
        other = lk["other_id"] if mine else lk["proposal_id"]
        kind = lk["kind"] if mine else {"depends_on": "needed_by", "replaces": "replaced_by"}[lk["kind"]]
        row = db.get_proposal(other, sub) or {}
        out.append(
            {"kind": kind, "proposal_id": other, "board_no": numbers.get(other), "state": row.get("state")}
        )
    return out
