from __future__ import annotations

from typing import Any

from . import decks as d
from .archidekt import Deck, format_label

REASON_CHANGED = "changed"
REASON_DURING_APPLY = "during_apply"
REASON_ARRIVED = "arrived"
RENAMED = "renamed:"
PLANNED = "planned:"
PLAN_CHANGED = "The deck or the gateway changed since this was made."
NOTE_STAYS_END = d.NOTE_STAYS.removeprefix("{name}")


def renamed_reason(row: dict[str, Any], renamed: dict[str, str]) -> str | None:
    if row.get("kind", "edit") != "edit" or not renamed:
        return None
    olds = {o.casefold(): (o, n) for o, n in renamed.items()}
    for ch in row.get("changes") or []:
        if not isinstance(ch, dict):
            continue
        for cat in [ch.get("category"), *(ch.get("categories") or [])]:
            hit = olds.get(str(cat or "").casefold())
            if hit:
                return f"{RENAMED}{hit[0]}|{hit[1]}"
    return None


ORGANISE_ROW_FIELDS = ("folder", "tags", "cover")


def organise_was(deck: Deck) -> dict[str, Any]:
    return {
        "folder": deck.parent_folder,
        "tags": sorted(str(r.get("name") or "").casefold() for r in deck.tag_relations),
        "cover": str(deck.raw.get("customFeatured") or "").lower(),
    }


NOT_COMPARED = ("guessed_from", "names", "breaks", "missing", "unchecked", "not_made", "deck_rows")


def _compared_rows(rows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [
        r
        for r in rows or []
        if r.get("kind") != "package" and not str(r.get("text") or "").endswith(NOTE_STAYS_END)
    ]


def _clean(rows: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [{k: v for k, v in r.items() if k not in NOT_COMPARED} for r in _compared_rows(rows)]


def _compared(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row and row.get("kind") == "restore":
        return {k: v for k, v in row.items() if k != "changes"}
    if not row or row.get("kind") != "detail" or row.get("field") != "format":
        return row
    return {**row, **{k: format_label(str(row.get(k))).lower() for k in ("before", "after")}}


def _same(was: dict[str, Any] | None, now: dict[str, Any] | None) -> bool:
    if was and now:
        leave = {"row", *({"row_is"} - (was.keys() & now.keys())), *({"row_ids", "there"} - was.keys())}
        was, now = ({k: v for k, v in r.items() if k not in leave} for r in (was, now))
    return _compared(was) == _compared(now)


def _all_same(was: list[dict[str, Any]], now: list[dict[str, Any]]) -> bool:
    return len(was) == len(now) and all(_same(a, b) for a, b in zip(was, now, strict=True))


def rows_now(svc: Any, sub: str, row: dict[str, Any], deck: Deck) -> list[dict[str, Any]] | None:
    kind = row.get("kind") or "edit"
    if kind == "edit":
        changes = d.stored_changes(row["changes"])
        return d.plan_rows(deck, changes)[2]
    if kind == "restore":
        snap = svc.db.get_snapshot(str(row["changes"]["snapshot_id"]), sub)
        if snap is None:
            raise d.DeckError("not_found", "The snapshot this proposal restores no longer exists.")
        wanted = d.parse_deck(snap["deck"])
        payload, lines = d.restore_rows(wanted, deck)
        _details, detail_lines = d.details_rows(deck, d.snapshot_details(wanted))
        head = next((r for r in row.get("rows") or [] if r.get("kind") == "restore"), None)
        first = dict(head or {})
        if "rows" in first:
            first["rows"] = len(payload)
        else:
            first["changes"] = d.changes_in([*lines, *detail_lines])
        return [first, *lines, *detail_lines]
    if kind == "details":
        stored = dict(row["changes"])
        organise = stored.pop("organise", None) or {}
        if organise and "was" not in organise:
            return None
        wanted = d.parse_details(stored) if stored else {}
        _changes, rows = d.details_rows(deck, wanted)
        if organise and organise_was(deck) != organise["was"]:
            raise d.DeckError("stale", "The deck's folder, tags or cover changed since.")
        kept = [r for r in row.get("rows") or [] if r.get("field") in ORGANISE_ROW_FIELDS]
        return [*rows, *kept]
    if kind == "custom_cards":
        stored = row["changes"]
        names = {int(k): str(v) for k, v in (stored.get("names") or {}).items()}
        return d.custom_card_rows(deck, list(stored.get("custom_cards") or []), names)[1]
    return None


def check(svc: Any, sub: str, row: dict[str, Any], deck: Deck) -> tuple[str | None, str | None]:
    if row.get("status") == "needs_look" and str(row.get("status_reason") or "").startswith(RENAMED):
        return "needs_look", str(row["status_reason"])
    if _arrived_late(svc, sub, row, deck):
        return "needs_look", REASON_ARRIVED
    if deck.fingerprint_is(row.get("baseline_fingerprint")):
        return _planned_as_reviewed(svc, sub, row, deck)
    try:
        now = rows_now(svc, sub, row, deck)
    except d.DeckError as exc:
        return "needs_look", f"refused:{exc}"
    if now is None:
        return "needs_look", REASON_CHANGED
    was = _clean(row.get("rows"))
    now = _clean(now)
    if _all_same(was, now):
        return "updated", None
    return "needs_look", "rows:" + first_difference(was, now)


def _arrived_late(svc: Any, sub: str, row: dict[str, Any], deck: Deck) -> bool:
    sent = (row.get("result") or {}).get(d.UNANSWERED)
    if (row.get("kind") or "edit") != "edit" or not sent or sent.get("version") != row.get("version"):
        return False
    try:
        before = d.parse_deck(svc.snapshot(sub, str(sent["snapshot_id"]))["deck"])
        return svc.read_back_outcome(sub, row, before, deck) == "all"
    except d.DeckError:
        return False


def words_now(svc: Any, sub: str, row: dict[str, Any], deck: Deck) -> list[dict[str, Any]] | None:
    kept = row.get("rows") or []
    if (row.get("kind") or "edit") != "edit" or not kept:
        return None
    try:
        shown = _compared_rows(rows_now(svc, sub, row, deck))
    except d.DeckError:
        return None
    now = _clean(shown)
    if not _all_same(_clean(kept), now):
        return None
    left = iter(shown)
    out = []
    for r in kept:
        said = next(left) if _compared_rows([r]) else r
        new = {k: said.get(k) for k in ("row", "deck_rows") if said.get(k) != r.get(k)}
        out.append({k: v for k, v in {**r, **new}.items() if v is not None or k not in new} if new else r)
    return out if out != kept else None


def _planned_as_reviewed(
    svc: Any, sub: str, row: dict[str, Any], deck: Deck
) -> tuple[str | None, str | None]:
    was = _clean(row.get("rows"))
    if (row.get("kind") or "edit") != "edit" or not was:
        return None, None
    try:
        now = _clean(rows_now(svc, sub, row, deck))
    except d.DeckError as exc:
        return "needs_look", f"refused:{exc}"
    if _all_same(was, now):
        return None, None
    return "needs_look", PLANNED + first_difference(was, now)


def first_difference(was: list[dict[str, Any]], now: list[dict[str, Any]]) -> str:
    for i in range(max(len(was), len(now))):
        a = was[i] if i < len(was) else None
        b = now[i] if i < len(now) else None
        if not _same(a, b):
            return f"{_line(a) if a else ''} | {_line(b) if b else ''}"
    return " | "


def _line(row: dict[str, Any]) -> str:
    line = d.row_line(row)
    if row.get("there"):
        line += f", with {row['there']} of that printing in the deck already"
    before, after = row.get("seen_before"), row.get("seen_after")
    if not before or not after:
        return line
    return line + (
        f", so the deck stays {after}" if before == after else f", so the deck goes from {before} to {after}"
    )


def reason_text(reason: str | None) -> str:
    r = str(reason or "")
    if r.startswith(RENAMED):
        old, _sep, new = r[len(RENAMED) :].partition("|")
        return (
            f"The category “{old}” was renamed to “{new}” since this was made. Applied as it stands, "
            f"it would make a new category “{old}”."
        )
    if r == REASON_CHANGED:
        return "The deck changed on Archidekt since this was made."
    if r == REASON_ARRIVED:
        return (
            "Archidekt took this change after all, though it didn't answer then. The deck has all of it "
            "now, so this one can be rejected."
        )
    if r == REASON_DURING_APPLY:
        return "The deck changed on Archidekt while this was being applied."
    if r.startswith("refused:"):
        return "It no longer fits the deck: " + r[len("refused:") :].strip()
    if r.startswith(PLANNED):
        was, _sep, now = (x.strip().removesuffix(".") for x in r[len(PLANNED) :].partition(" | "))
        if was and now:
            return f"{PLAN_CHANGED} Reviewed: {was}. Now it would be: {now}."
        if was:
            return f"{PLAN_CHANGED} Reviewed: {was}. Now that line is left out."
        return f"{PLAN_CHANGED} Now it would also: {now}."
    if r.startswith("rows:"):
        was, _sep, now = r[len("rows:") :].partition(" | ")
        was, now = was.strip().removesuffix("."), now.strip().removesuffix(".")
        if was and now:
            return f"The deck changed. Reviewed: {was}. Now it would be: {now}."
        if was:
            return f"The deck changed. Reviewed: {was}. Now that line would not change anything."
        return f"The deck changed. Now it would also: {now}."
    return r
