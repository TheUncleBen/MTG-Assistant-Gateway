from __future__ import annotations

import html
from collections.abc import Collection, Mapping
from typing import Any

MODES = ("manual", "semi", "auto")
MEMBER_ONLY = ("consent", "destructive")
UNJUDGED = "unjudged"
NO_ROWS_REASON = "has no list of rows to check"
DEFAULT_MODE = "manual"
DEFAULT_MAX_ROWS = 5
DEFAULT_BIG_EDIT_ROWS = 20
MAX_COPIES_PER_ROW = 4
PACKAGE_LOW_CARDS = 10

LOW_RISK_ROW_WORDS = {
    "add": "added",
    "remove": "removed",
    "change": "quantity",
    "category": "category",
    "finish": "finish",
    "printing": "printing",
    "label": "color tag",
    "mana_value": "custom mana value",
}
LOW_RISK_ROW_KINDS = frozenset(LOW_RISK_ROW_WORDS)


_CHANGED = [w for k, w in LOW_RISK_ROW_WORDS.items() if k not in ("add", "remove")]
LOW_RISK_CHANGES = "a card added or removed, or a new " + ", ".join(_CHANGED[:-1]) + " or " + _CHANGED[-1]
ACCOUNT_ACTIONS_TEXT = (
    "likes, votes, bookmarks, follows, comments, new folders, collaborator changes, deck help requests, "
    "reports to Archidekt's moderators, contest entries, deleting for good the row of a card you removed, "
    "and profile and email settings"
)


def lists_low_text(max_rows: int = DEFAULT_MAX_ROWS) -> str:
    return (
        "a change to your Archidekt lists (category templates, default categories, color tags, pins or "
        f"custom cards) of at most {max_rows} entr{'ies' if max_rows != 1 else 'y'}, with no deletes"
    )


LISTS_DELETE_TEXT = "deleting from your Archidekt lists"
LISTS_PREMIER_TEXT = "Premier in your default categories"
CUSTOM_OUT_TEXT = "taking custom cards out of a deck"
CUSTOM_OUT_REASON = (
    "takes custom cards out of the deck, which a snapshot can't put back, so it waits for your own press"
)
MODE_LABELS = {
    "manual": "Ask me every time",
    "semi": "Apply low-risk changes without asking",
    "auto": "Apply changes without asking",
}
MODE_NAMES = {"manual": "Manual", "semi": "Semi-auto", "auto": "Full auto"}


def _rows(max_rows: int) -> str:
    return f"{max_rows} card row{'s' if max_rows != 1 else ''}"


def _entries(big_rows: int) -> str:
    return f"{big_rows} entr{'ies' if big_rows != 1 else 'y'}"


def low_risk_text(max_rows: int = DEFAULT_MAX_ROWS) -> str:
    return (
        f"A small edit to an existing deck or to your binder: at most {_rows(max_rows)}, each "
        f"{LOW_RISK_CHANGES}, no more than {MAX_COPIES_PER_ROW} copies a row, never a change to which "
        "cards are the commanders or to the categories of a row in the commander zone, and never fewer "
        "copies of a card that has a row in the commander zone and another row, both in the deck or "
        "both in the maybeboard or sideboard; a private copy of a deck (a clone), which changes "
        f"nothing that exists; and {lists_low_text(max_rows)}."
    )


HIGH_RISK_TEXT = (
    "Everything else: more rows than that, adding more than 10 cards from a card package, a commander "
    "change, a new deck, restoring a snapshot, the deck's details (name, format, bracket, description, "
    "visibility, folder, tags and cover), "
    "and its categories (a new category, a new name, Premier, Not in deck or Not in price, or "
    "deleting one)."
)
MEMBER_ONLY_TEXT = (
    f"Actions on your Archidekt account ({ACCOUNT_ACTIONS_TEXT}), {LISTS_DELETE_TEXT}, "
    f"{LISTS_PREMIER_TEXT}, {CUSTOM_OUT_TEXT}, deleting a deck and clearing your binder are never "
    "applied by an assistant: each one waits for your own press, in every mode, on the card in the "
    "chat or on its review page (deleting a deck, clearing your binder, deleting the row of a card "
    "you removed, and an edit of a comment that has formatting: on the review page only). An edit of a "
    "description that has formatting is also approved on its review page only."
)


def auto_waits_points(big_rows: int = DEFAULT_BIG_EDIT_ROWS) -> list[str]:
    return [
        "restoring a snapshot",
        "a commander or companion change",
        "a new deck",
        f"an edit of more than {_rows(big_rows)}",
        f"a change to your lists of more than {_entries(big_rows)}",
        "making a deck public or unlisted",
        "a category change that touches the commander or which cards count in the deck",
        "any edit of a description that has formatting, such as bold text, links or pictures",
    ]


def auto_waits_line(big_rows: int = DEFAULT_BIG_EDIT_ROWS) -> str:
    *most, last = auto_waits_points(big_rows)
    return f"{', '.join(most)} and {last}"


def auto_waits_text(big_rows: int = DEFAULT_BIG_EDIT_ROWS) -> str:
    return (
        "Restoring a snapshot, a commander or companion change, a new deck, an edit of more than "
        f"{_rows(big_rows)} or a change to your lists of more than {_entries(big_rows)}, making a deck "
        "public or unlisted, a category change that touches the "
        "commander or which cards count in the deck, and any edit of a description that has "
        "formatting, such as bold text, links or pictures, still wait for your press. So does a held "
        "change, a change waiting for another change first, one another app had a hand in, one that "
        "replaces another app's change, or one that another app's waiting change would replace."
    )


def mode_help(mode: str, *, max_rows: int = DEFAULT_MAX_ROWS, big_rows: int = DEFAULT_BIG_EDIT_ROWS) -> str:
    if mode == "manual":
        return (
            "Every change waits for your own press on the card in the chat or on the review page, "
            "actions on your Archidekt account too (deleting a deck, clearing your binder, deleting the "
            "row of a card you removed, and any edit of a description or comment that has formatting: on the "
            "review page only). The safest choice, and the default."
        )
    if mode == "semi":
        return (
            "Your assistant applies low-risk changes itself: a small edit to a deck or your binder "
            f"(at most {_rows(max_rows)}, each {LOW_RISK_CHANGES}, no more than {MAX_COPIES_PER_ROW} "
            "copies each, never a change to which cards are the commanders or to the categories of a "
            "row in the commander zone, or fewer copies of a card that has a row in the commander zone "
            "and another row, both in the deck or both in the maybeboard or sideboard) and a private "
            "copy of a deck (a clone, which "
            f"changes nothing that exists), and {lists_low_text(max_rows)}. A new deck built from a list, "
            "restores, deck details and categories, commander "
            f"changes, bigger edits, and anything on your Archidekt account ({ACCOUNT_ACTIONS_TEXT}), "
            f"{LISTS_DELETE_TEXT}, {LISTS_PREMIER_TEXT}, {CUSTOM_OUT_TEXT}, deleting a deck or clearing "
            "your binder still wait for "
            "your press. "
            "So does a held change, a change waiting for another change first, one another app had a "
            "hand in, one that replaces another app's change, or one that another app's waiting change "
            "would replace."
        )
    return (
        "Your assistant applies the deck, collection and list changes it proposes, without asking you. "
        + auto_waits_text(big_rows)
        + " "
        + MEMBER_ONLY_TEXT
    )


def assistant_note(
    mode: str, *, max_rows: int = DEFAULT_MAX_ROWS, big_rows: int = DEFAULT_BIG_EDIT_ROWS
) -> str:
    if mode == "manual":
        first = "Every change waits for the user's press on the card or the review page."
    elif mode == "semi":
        first = (
            f"You may apply a small low-risk edit (at most {_rows(max_rows)}) or a private copy of a "
            "deck yourself; everything else waits for the user's press."
        )
    else:
        first = (
            f"You may apply most changes you propose yourself; bigger edits (more than {_rows(big_rows)}), "
            "new decks, restores and account actions wait for the user's press."
        )
    return first + " Each proposal's assistant_may_apply says which, so never guess."


_STILL_WAITS = (
    "a held change, a change waiting for another change first, one another app had a hand in, one "
    "that replaces another app's change, or one that another app's waiting change would replace"
)


def options_html(
    name: str,
    words: Mapping[str, str],
    current: str | None,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    big_rows: int = DEFAULT_BIG_EDIT_ROWS,
    off: Collection[str] = (),
) -> str:
    out = []
    for mode, label_html in words.items():
        body = ""
        for lead, points in mode_points(mode, max_rows=max_rows, big_rows=big_rows):
            cls = " class='warn'" if lead == AUTO_WARNING else ""
            body += f"<p{cls}>{html.escape(lead)}</p>"
            if points:
                body += "<ul>" + "".join(f"<li>{html.escape(p)}</li>" for p in points) + "</ul>"
        out.append(
            f"<div class='mode-opt{' off' if mode in off else ''}'><label class='mode-pick'>"
            f"<input type='radio' name='{name}' value='{mode}'{' checked' if mode == current else ''}"
            f"{' disabled' if mode in off else ''}><span>{label_html}</span></label>"
            f"<details class='mode-info'><summary title='What this mode does'>"
            "<span class='disc round'></span>"
            f"<span class='sr-only'>What this mode does: {html.escape(MODE_LABELS[mode])}</span></summary>"
            f"<div class='mode-body'>{body}</div></details></div>"
        )
    return "".join(out)


def mode_points(
    mode: str, *, max_rows: int = DEFAULT_MAX_ROWS, big_rows: int = DEFAULT_BIG_EDIT_ROWS
) -> list[tuple[str, list[str]]]:
    if mode == "manual":
        return [
            ("Every change waits for your own press, on the card in the chat or on the review page.", []),
            ("Actions on your Archidekt account wait too.", []),
            (
                "Deleting a deck, and any edit of a description or comment that has formatting, are "
                "approved on the review page only.",
                [],
            ),
            ("The safest choice, and the default.", []),
        ]
    if mode == "semi":
        return [
            (
                "Your assistant applies low-risk changes itself:",
                [
                    f"a small edit to a deck or your binder: at most {_rows(max_rows)}, each "
                    f"{LOW_RISK_CHANGES}, no more than {MAX_COPIES_PER_ROW} copies each",
                    "a private copy of a deck (a clone), which changes nothing that exists",
                    lists_low_text(max_rows),
                ],
            ),
            (
                "A small edit never changes which cards are the commanders or the categories of a row in "
                "the commander zone, and never takes copies from a card that has a row in the commander "
                "zone and another row, both in the deck or both in the maybeboard or sideboard.",
                [],
            ),
            (
                "These still wait for your press:",
                [
                    "a new deck built from a list",
                    "restores",
                    "deck details and categories",
                    "commander changes and bigger edits",
                    f"anything on your Archidekt account ({ACCOUNT_ACTIONS_TEXT}), {LISTS_DELETE_TEXT}, "
                    f"{LISTS_PREMIER_TEXT}, {CUSTOM_OUT_TEXT}, deleting a deck or clearing your binder",
                    _STILL_WAITS,
                ],
            ),
            (AUTO_WARNING, []),
        ]
    return [
        ("Your assistant applies the deck, collection and list changes it proposes, without asking you.", []),
        (
            "These still wait for your press:",
            [
                *auto_waits_points(big_rows),
                _STILL_WAITS,
            ],
        ),
        (MEMBER_ONLY_TEXT, []),
        (AUTO_WARNING, []),
    ]


AUTO_WARNING = (
    "An assistant can be tricked by text it reads (a web page, a deck description, a pasted "
    "list) into making changes you did not ask for. If you let your assistant apply changes "
    "without asking, such a change can land on Archidekt without your press. A change to one of "
    "your decks still keeps a snapshot you can restore from the History page; a binder change "
    "keeps none. Restoring a snapshot does not put back a deck's folder, tags, cover or custom cards."
)


def valid_mode(mode: Any) -> bool:
    return isinstance(mode, str) and mode in MODES


def rank(mode: str) -> int:
    return MODES.index(mode)


def effective_mode(chosen: str | None, *, default: str, cap: str) -> str:
    mode = chosen if valid_mode(chosen) else default
    if not valid_mode(mode):
        mode = DEFAULT_MODE
    if not valid_mode(cap):
        cap = "auto"
    return mode if rank(mode) <= rank(cap) else cap


CATEGORY_COMMANDER_REASON = "changes the commander"
CATEGORY_COUNTS_REASON = "changes which cards count in the deck"
CATEGORY_REASON = "changes the deck's categories"
CATEGORY_COMMANDER_CONFIRM = (
    "Cards in a Premier category are the deck's commanders. Changing it can change which cards "
    "Archidekt treats as the commander, the deck's legality and its colors."
)
CATEGORY_COUNTS_CONFIRM = (
    "Cards in a Not in deck category, or in one named Sideboard or Maybeboard, don't count in the "
    "deck. Changing it can change the deck's card count and its legality."
)
CATEGORY_DELETE_CONFIRM = (
    "Deleting a category takes it off the deck on Archidekt. A snapshot of the deck as it was before is kept "
    "under History, and Restore there makes it again."
)
CATEGORY_DELETING = {
    text: text.replace("Changing it can change", "Deleting it can change")
    for text in (CATEGORY_COMMANDER_CONFIRM, CATEGORY_COUNTS_CONFIRM)
}
CATEGORY_CONFIRM_TITLES = {
    CATEGORY_COMMANDER_CONFIRM: "Change the commander category?",
    CATEGORY_COUNTS_CONFIRM: "Change which cards count in the deck?",
    CATEGORY_DELETE_CONFIRM: "Delete the category?",
}
CATEGORY_WORDS = {
    "delete_title": "Delete “{name}”?",
    "unused_title": "Delete {n} unused categories?",
    "unused_title_one": "Delete the unused category “{name}”?",
    "unused_ok": "Delete {n} categories",
    "unused_ok_one": "Delete “{name}”",
    "deletes": "Deletes {names}.",
    "create_commander_title": "Create “{name}” as a Premier category?",
    "create_commander": (
        "Cards in a Premier category are the deck's commanders. Cards you put in it later count as "
        "commanders, which can change the deck's legality and its colors."
    ),
    "create_counts_title": "Create “{name}” as a category that doesn't count?",
    "create_counts": (
        "Cards in a Not in deck category, or in one named Sideboard or Maybeboard, don't count in the deck."
    ),
    "move_commander": (
        "Cards in a Premier category are the deck's commanders. Moving these {n} cards there makes "
        "them commanders, which can change the deck's legality and its colors."
    ),
    "move_commander_one": (
        "Cards in a Premier category are the deck's commanders. Moving this card there makes it a "
        "commander, which can change the deck's legality and its colors."
    ),
    "move_counts": (
        "Moving these {n} cards there changes whether they count in the deck, so its card count and "
        "its legality can change."
    ),
    "move_counts_one": (
        "Moving this card there changes whether it counts in the deck, so its card count and its "
        "legality can change."
    ),
    "keep": "Keep it",
    "pick_target": "Pick the category its cards move to.",
}


def category_names_line(names: list[str]) -> str:
    quoted = [f"“{n}”" for n in names]
    joined = (
        quoted[0] if len(quoted) == 1 else ", ".join(quoted[:-1]) + " and " + quoted[-1] if quoted else ""
    )
    return CATEGORY_WORDS["deletes"].format(names=joined)


def category_words(key: str, *, name: str = "", n: int = 0) -> str:
    if n == 1 and f"{key}_one" in CATEGORY_WORDS:
        key = f"{key}_one"
    return CATEGORY_WORDS[key].format(name=name, n=n)


def category_wait(rows: list[dict[str, Any]] | None) -> str | None:
    if rows is None:
        return "has no list of rows to check"
    rows = [r for r in rows if isinstance(r, dict)]
    if any(r.get("commander") or "premier_after" in r for r in rows):
        return CATEGORY_COMMANDER_REASON
    if any(r.get("counts") or "not_in_deck_after" in r for r in rows):
        return CATEGORY_COUNTS_REASON
    return None


BREAKS_RULES_REASON = "would make the deck break its format's rules ({rules})"
COMMANDER_COPIES_REASON = "changes the commander's copies"
COMPANION_REASON = "changes the deck's companion"
BACK_FACE_REASON = "changes which face of a two-faced card the deck shows"
OTHER_ROW_REASON = "changes more than the cards, their counts and how they are filed"
COMMANDER_ZONE_REASON = "adds or changes a row with a commander-zone category"
ZONE_COPIES_REASON = "changes the copies of a card with a row in the commander zone"


def commander_reason(rows: list[dict[str, Any]]) -> str:
    rows_c = [r for r in rows if r.get("kind") == "commander"]
    if not rows_c or any(not (r.get("stays") or r.get("moved")) for r in rows_c):
        return "changes the commander"
    if any(r.get("moved") for r in rows_c):
        return COMMANDER_ZONE_REASON
    stays = [x for r in rows_c for x in r.get("stays") or [] if isinstance(x, dict)]
    if stays and all(x.get("zone") == "side" for x in stays):
        return ZONE_COPIES_REASON
    return COMMANDER_COPIES_REASON


def rows_touched(rows: list[dict[str, Any]]) -> int:
    counted = [r.get("deck_rows") for r in rows if r.get("kind") != "package"]
    return sum(1 if n is None else int(n) for n in counted)


def risk_of(
    kind: str, rows: list[dict[str, Any]] | None, *, max_rows: int = DEFAULT_MAX_ROWS
) -> tuple[str, str]:
    if kind == "clone":
        return "low", "copies a deck and changes nothing that exists"
    if kind == "action":
        from .actions import risk_of as action_risk

        return action_risk(rows)
    if kind == "lists":
        from .account_lists import risk_of as lists_risk

        return lists_risk(rows, max_rows=max_rows)
    if kind == "create_deck":
        return "high", "creates a new deck"
    if kind == "restore":
        return "high", "restores a snapshot"
    if kind == "details":
        return "high", "changes the deck's details"
    if kind == "categories":
        return "high", category_wait(rows) or CATEGORY_REASON
    if kind == "custom_cards":
        return custom_cards_risk(rows, max_rows=max_rows)
    if kind not in ("edit", "collection"):
        return "high", "not a plain deck or binder edit"
    if rows is None:
        return "high", NO_ROWS_REASON
    from_package = any(r.get("kind") == "package" for r in rows)
    rows = [r for r in rows if r.get("kind") != "package"]
    kinds = [str(r.get("kind")) for r in rows]
    if any(k == "commander" for k in kinds):
        return "high", commander_reason(rows)
    broken = [str(b) for r in rows for b in r.get("breaks") or []]
    if broken:
        return "high", BREAKS_RULES_REASON.format(rules="; ".join(dict.fromkeys(broken)))
    missing = [str(r.get("name")) for r in rows if r.get("missing")]
    if missing:
        return "high", "adds a card Archidekt doesn't have: " + ", ".join(missing)
    unchecked = [str(r.get("name")) for r in rows if r.get("unchecked")]
    if unchecked:
        return "high", "adds a card name that couldn't be checked: " + ", ".join(unchecked)
    if any(r.get("companion_card") for r in rows) or "companion" in kinds:
        return "high", COMPANION_REASON
    if "back_face" in kinds:
        return "high", BACK_FACE_REASON
    if "card_note" in kinds:
        return "high", "a card loses its note on Archidekt"
    if any(k not in LOW_RISK_ROW_KINDS for k in kinds):
        return "high", OTHER_ROW_REASON
    touched = rows_touched(rows)
    if touched > max_rows:
        return "high", f"changes {touched} rows, more than the {max_rows} a low-risk edit may have"
    cards = sum(_copies_moved(r) for r in rows)
    if from_package and cards > PACKAGE_LOW_CARDS:
        return "high", f"adds {cards} cards from a card package, more than {PACKAGE_LOW_CARDS}"
    for r in rows:
        if _copies_moved(r) > MAX_COPIES_PER_ROW:
            return (
                "high",
                f"moves {_copies_moved(r)} copies of {r.get('name')}, more than {MAX_COPIES_PER_ROW}",
            )
    return "low", f"{touched} card row{'s' if touched != 1 else ''}, no commander change"


def custom_cards_risk(
    rows: list[dict[str, Any]] | None, *, max_rows: int = DEFAULT_MAX_ROWS
) -> tuple[str, str]:
    if rows is None:
        return "high", NO_ROWS_REASON
    if any(_custom_fewer(r) for r in rows):
        return "destructive", CUSTOM_OUT_REASON
    if any(r.get("commander_zone") for r in rows):
        return "high", COMMANDER_ZONE_REASON
    if len(rows) > max_rows:
        return "high", f"changes {len(rows)} rows, more than the {max_rows} a low-risk edit may have"
    for r in rows:
        if _custom_copies(r) > MAX_COPIES_PER_ROW:
            return (
                "high",
                f"moves {_custom_copies(r)} copies of {r.get('name')}, more than {MAX_COPIES_PER_ROW}",
            )
    return "low", f"{len(rows)} custom card row{'s' if len(rows) != 1 else ''}, no commander change"


def _custom_fewer(row: dict[str, Any]) -> bool:
    try:
        return int(row.get("after") or 0) < int(row.get("before") or 0)
    except (TypeError, ValueError):
        return True


def _custom_copies(row: dict[str, Any]) -> int:
    try:
        return abs(int(row.get("after") or 0) - int(row.get("before") or 0))
    except (TypeError, ValueError):
        return MAX_COPIES_PER_ROW + 1


HAND_EDIT_CONFIRM_COPIES = 10
HAND_EDIT_CONFIRM_ROWS = 8


def hand_edit_confirm(kind: str, rows: list[dict[str, Any]] | None) -> str | None:
    if kind == "categories":
        wait = category_wait(rows or [])
        if wait == CATEGORY_COMMANDER_REASON:
            return CATEGORY_COMMANDER_CONFIRM
        if wait:
            return CATEGORY_COUNTS_CONFIRM
        deletes = any(isinstance(r, dict) and r.get("delete") for r in rows or [])
        return CATEGORY_DELETE_CONFIRM if deletes else None
    if kind == "custom_cards":
        if any(isinstance(r, dict) and r.get("commander_zone") for r in rows or []):
            return "This adds or changes a row with a commander-zone category."
        gone = sum(
            max(0, int(r.get("before") or 0) - int(r.get("after") or 0))
            for r in rows or []
            if isinstance(r, dict)
        )
        return f"This removes {gone} cards from the deck." if gone > HAND_EDIT_CONFIRM_COPIES else None
    if kind != "edit" or not rows:
        return None
    if any(r.get("kind") == "commander" for r in rows):
        why = commander_reason(rows)
        if why == COMMANDER_ZONE_REASON:
            return "This adds or changes a row with a commander-zone category."
        if why == COMMANDER_COPIES_REASON:
            return "This changes the copies of the deck's commander."
        if why == ZONE_COPIES_REASON:
            return "This changes the copies of a card with a row in the commander zone."
        return "This changes the deck's commander."
    removed_rows = [r for r in rows if r.get("kind") == "remove" or _removes(r)]
    copies = sum(_removes(r) for r in rows)
    if len(removed_rows) >= HAND_EDIT_CONFIRM_ROWS:
        return f"This removes {len(removed_rows)} different cards from the deck."
    if copies > HAND_EDIT_CONFIRM_COPIES:
        return f"This removes {copies} cards from the deck."
    return None


def _removes(row: dict[str, Any]) -> int:
    try:
        if row.get("kind") == "remove":
            return abs(int(row.get("qty") or 0))
        if row.get("kind") == "change":
            return max(0, int(row.get("before") or 0) - int(row.get("after") or 0))
    except (TypeError, ValueError):
        return HAND_EDIT_CONFIRM_COPIES + 1
    return 0


def _copies_moved(row: dict[str, Any]) -> int:
    try:
        if row.get("kind") in ("add", "remove"):
            return abs(int(row.get("qty") or 0))
        if row.get("kind") == "change":
            return abs(int(row.get("after") or 0) - int(row.get("before") or 0))
    except (TypeError, ValueError):
        return MAX_COPIES_PER_ROW + 1
    return 0


def auto_waits(
    kind: str,
    rows: list[dict[str, Any]] | None,
    *,
    big_rows: int = DEFAULT_BIG_EDIT_ROWS,
    changes: dict[str, Any] | None = None,
) -> str | None:
    if kind == "restore":
        return "restores a snapshot"
    if kind == "create_deck":
        return "creates a new deck"
    if kind in ("edit", "collection"):
        if rows is None:
            return "has no list of rows to check"
        if any(str(r.get("kind")) == "commander" for r in rows):
            return commander_reason(rows)
        if any(str(r.get("kind")) == "companion" or r.get("companion_card") for r in rows):
            return COMPANION_REASON
        if (touched := rows_touched(rows)) > big_rows:
            return f"changes {touched} rows, more than the {big_rows} Full auto applies by itself"
        return None
    if kind == "custom_cards":
        if rows is None:
            return NO_ROWS_REASON
        if any(r.get("commander_zone") for r in rows):
            return COMMANDER_ZONE_REASON
        if len(rows) > big_rows:
            return f"changes {len(rows)} rows, more than the {big_rows} Full auto applies by itself"
        return None
    if kind == "lists":
        if rows is not None and len(rows) > big_rows:
            return f"changes {len(rows)} entries, more than the {big_rows} Full auto applies by itself"
        return None
    if kind == "details":
        wanted = changes if isinstance(changes, dict) else {}
        rank = {"private": 0, "unlisted": 1, "public": 2}
        seen = next(
            (
                r
                for r in rows or []
                if isinstance(r, dict) and r.get("seen_after") in rank and r.get("seen_before") in rank
            ),
            None,
        )
        if seen is not None:
            if seen["seen_after"] != "private" and seen["seen_after"] != seen["seen_before"]:
                return f"makes the deck {seen['seen_after']}"
        elif wanted.get("private") is False or wanted.get("unlisted") is False:
            return "may let more people see the deck"
        elif wanted.get("unlisted") is True:
            return "makes the deck unlisted"
        if any(isinstance(r, dict) and r.get("after_doc") for r in rows or []):
            return (
                "keeps the description's formatting, such as bold text, links or pictures, so you see how "
                "it will look first"
            )
        if any(isinstance(r, dict) and r.get("formatting_lost") for r in rows or []):
            return "removes all of the description's formatting, such as bold text, links and pictures"
        return None
    if kind == "categories":
        return category_wait(rows)
    if kind == "clone":
        return None
    return "is not a deck or binder change"


def assistant_may_apply(mode: str, risk: str, *, auto_wait: str | None = None) -> bool:
    if risk in MEMBER_ONLY:
        return False
    return (mode == "auto" and not auto_wait) or (mode == "semi" and risk == "low")
