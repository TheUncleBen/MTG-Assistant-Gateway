"""The human-facing view of a stored deck report (``/history/reports/{id}``) and its exports.

The research service answers a goldfish run as Markdown ("# Goldfish run", "## Summary",
"## Metrics" with a JSON block, "## Honesty report") and a validation as "# Validation:
PASSED" or "ISSUES FOUND" with the problems under it. This module reads those texts into plain
data (never raising on odd or partial input: a report of a failed run is still a page) and
draws the page from that data: summary tiles with their confidence intervals, small inline-SVG
charts coloured by the theme (no script), a plain-language account of what the simulation
leaves out, the validation verdict, and the raw output folded away. The same data makes
the Markdown and the self-contained HTML exports.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
from collections import OrderedDict
from typing import Any

from . import card_models, ui
from .busy import outage
from .deck_stats import is_basic_land
from .decklist import LINE as DECK_LINE
from .digits import is_digits
from .theme import ICON_DATA_URL, icon, plural, time_html, time_text
from .theme import esc as _esc
from .tool_labels import TOOLS

# The simulator's honesty classes, in plain words.
HONESTY_CLASSES = {
    "interaction_removal": "Removal and other interaction",
    "interaction_wipe": "Board wipes",
    "interaction_counter": "Counterspells",
    "protection": "Protection",
    "political": "Votes and choices for opponents",
    "unmodeled_other": "Other effects the solo test does not model",
}
# Its standing approximations (the "v1 model shortcuts"), in plain words.
APPROXIMATIONS = {
    "any-color": "Treated as producing any color",
    "creature-producer": "Mana creatures can tap for mana the turn they arrive",
    "equipment-extra": "Equipment text beyond its bonus is ignored",
    "fetch": "Fetch lands find a land that enters tapped, in your main phase",
    "hybrid-cost": "Hybrid and Phyrexian costs paid with one color",
    "residual-text": "Extra card text ignored",
    "bounce-land": "Bounce lands give two mana; returning a land is ignored",
    "filter-ignored": "Mana filtering ignored",
    "ramp-widened": "Ramp counted as finding a land",
    "for-each": "Mana that scales is counted as a fixed amount",
    "conditional-tapland": "Lands that sometimes enter tapped enter untapped",
    "dfc-back-face": "Two-faced cards are played as their front face only",
    "lifelink": "Life from lifelink is not counted",
    "unused-option": "Optional costs and other ways to cast (kicker, cycling, miracle, convoke) are not used",
    "graveyard-shuffle": "A graveyard shuffled back into the library is skipped",
    "discount-ignored": "Discounts on an ability are not counted",
    "land-from-hand": "A land put from your hand comes from the library, tapped",
    "library-order": "Scry and surveil do not change the order of the library",
    "no-deaths": "Nothing dies in a solo test, so death triggers never happen",
    "attack-trigger": "Attack triggers happen whenever you attack",
    "anthem-self": "Bonuses for your other creatures count the card itself too",
    "own-life": "Your own life total is not tracked",
    "monarch": "The monarch's extra card is drawn at your upkeep",
}
# Which way each shortcut can push the solo test's numbers, and what it means, in a sentence. The
# direction is read from what each shortcut says it does (not measured): "high" can make the deck
# look better than it would play, "low" worse, "either" a small push either way. A shortcut not
# listed here reads "either".
SHORTCUT_PUSH = {
    "any-color": (
        "high",
        "They can pay for any spell, so the deck casts on curve more often than it might at a table.",
    ),
    "creature-producer": (
        "high",
        "They tap for mana the turn they arrive, a turn earlier than the real rules allow without haste.",
    ),
    "equipment-extra": ("low", "Only the bonus counts; anything else the Equipment does is missing."),
    "fetch": ("either", "Close to a real fetch, but the land always arrives tapped."),
    "hybrid-cost": ("either", "Paid with one of the colors only, never with life or the other color."),
    "residual-text": (
        "low",
        "Only the parts the solo test understands are played; the rest of the card's text does nothing.",
    ),
    "bounce-land": ("either", "They count as two mana, without the land they return."),
    "filter-ignored": ("low", "They can't turn one color of mana into another."),
    "ramp-widened": ("either", "Ramp that would find something more specific finds any land."),
    "for-each": ("either", "Mana that grows or shrinks with the board is a fixed amount."),
    "conditional-tapland": ("high", "Lands that sometimes enter tapped always enter untapped."),
    "dfc-back-face": ("low", "The back face is never used."),
    "lifelink": ("either", "The solo test doesn't count your life, so lifelink adds nothing."),
    "unused-option": ("low", "Kicker, cycling, miracle, convoke and other options are never used."),
    "graveyard-shuffle": ("either", "Shuffling the graveyard back into the library is skipped."),
    "discount-ignored": ("low", "The ability always costs its full price."),
    "land-from-hand": ("either", "The land comes from the library, tapped, instead of your hand."),
    "library-order": ("low", "Scry and surveil don't help find cards."),
    "no-deaths": ("low", "Nothing dies, so “when this dies” and similar triggers never happen."),
    "attack-trigger": ("high", "Triggers that need a certain creature to attack happen whenever you attack."),
    "anthem-self": ("high", "The card's bonus for your other creatures also applies to itself."),
    "own-life": ("high", "Paying life costs nothing."),
    "monarch": ("high", "You stay the monarch all game, so the extra card is never lost."),
}
PUSH_WORDS = {
    "high": ("Results may look better", "orange"),
    "low": ("Results may look worse", "grey"),
    "either": ("Small effect either way", "grey"),
}


def _push(a: dict[str, Any]) -> tuple[str, str]:
    """A shortcut's direction in words, and why (SHORTCUT_PUSH)."""
    push, why = SHORTCUT_PUSH.get(str(a.get("kind")), ("either", ""))
    return PUSH_WORDS[push][0], why


def _by_push(approx: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shortcuts that can flatter the deck first, then those that can hurt it, then the rest."""
    order = {"high": 0, "low": 1, "either": 2}
    return sorted(approx, key=lambda a: order[SHORTCUT_PUSH.get(str(a.get("kind")), ("either", ""))[0]])


def split_card_names(text: str, known: set[str]) -> list[str]:
    """The research service's comma-joined card names ("Lotus Field, Aesi, Tyrant of Gyre Strait")
    as names, a name with a comma kept whole when the deck holds it (``known``: front faces, case
    aside). Without known names nothing is split: the line is one item, never a wrong cut."""
    pieces = [p.strip() for p in str(text or "").split(", ") if p.strip()]
    if not known:
        return [", ".join(pieces)] if pieces else []
    out: list[str] = []
    i = 0
    while i < len(pieces):
        for j in range(len(pieces), i, -1):
            joined = ", ".join(pieces[i:j])
            if j == i + 1 or front_face(joined).casefold() in known:
                out.append(joined)
                i = j
                break
    return out


# The milestones the simulator tracks as "reached by turn N", in plain words and plot order. A
# 60-card game (no commander, 20 life) has no commander milestones and its kill is 20 damage.
COMMANDER_MILESTONES = ("commander_cast", "cmdr21")
MILESTONES = (
    ("commander_cast", "Commander cast"),
    ("table_lethal", "Lethal power on board"),
    ("kill", "40 damage dealt"),
    ("cmdr21", "21 commander damage"),
)
MAX_RAW = 60_000


def _card_name(text: str) -> str:
    """A card name the research service echoed, maybe as the deck's own line ("1 Aesi, Tyrant
    of Gyre Strait (cmr) 365 *F* [Commander]"): the name alone (0.7.46 review F9)."""
    m = DECK_LINE.match(" ".join(text.split()))
    return (m.group("name").strip() if m else "") or text


def front_face(name: Any) -> str:
    """The front face of a double-faced card name ("A // B" -> "A"), other names unchanged."""
    text = str(name or "").strip()
    return text.split(" // ")[0].strip() or text


# The simulator's low-impact heading adds "(only this group supports 'the sim agrees this card
# underperforms')": a goldfish game has no opponent, so it supports no such claim (QA-005).
UNDERPERFORMS = re.compile(r"\s*\(only this group supports 'the sim agrees this card underperforms'\)")


# The research service's validation says its cards were "verified" on Scryfall; the gateway's
# wording never says "verified" (mf_proxy rewrites new answers, plain_words stored ones).
VERIFIED_WORDS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(cards?) verified on Scryfall\b"), r"\1 found on Scryfall"),
    (re.compile(r"\b(\d+ cards?) verified\."), r"\1 found on Scryfall."),
)


def found_not_verified(text: str) -> str:
    for pattern, replacement in VERIFIED_WORDS:
        text = pattern.sub(replacement, text)
    return text


def plain_words(text: str) -> str:
    """The simulator's text without the assistant tool names it mentions (``goldfish_report``,
    ``goldfish_annotate``): the page speaks to a person, not to an assistant."""
    text = found_not_verified(text)
    text = re.sub(r'Full report: goldfish_report\("([^"]*)"\)', r"Run ID: \1", text)
    text = re.sub(r"\s*\(candidates for annotation; see goldfish_annotate\)", " (could be annotated)", text)
    text = re.sub(r"goldfish_report\((\"?)([^)\"]*)\1\)", r"run \2", text)
    text = UNDERPERFORMS.sub("", text)
    text = re.sub(r"\bgoldfish_([a-z_]+)", lambda m: m.group(1).replace("_", " "), text)
    # the gateway's own tool names: a pointer for an assistant ("(get_deck_report)") is dropped,
    # "deck_stats on the deck" points to the deck page's Deck stats, any other becomes its words
    text = _TOOL_NOTE.sub("", text).replace("deck_stats on the deck", "Deck stats, on the deck's page")
    # the research service's "2 card(s)": a real plural, as every page of the gateway
    text = _COUNT_S.sub(lambda m: plural(int(m.group(1)), m.group(2)), text)
    return _TOOL_WORD.sub(lambda m: "“" + TOOLS[m.group(1)].name + "”", text)


_COUNT_S = re.compile(r"\b(\d+) ([a-z]+)\(s\)")


_TOOL_WORD = re.compile(r"\b(" + "|".join(map(re.escape, sorted(TOOLS, key=len, reverse=True))) + r")\b")
_TOOL_NOTE = re.compile(r"\s*\(" + _TOOL_WORD.pattern + r"\)")


# -- reading the simulator's text --------------------------------------------------
def split_sections(text: str) -> tuple[str, dict[str, str]]:
    """The text before the first ``## `` heading and each ``## `` section's body, keyed by the
    heading in lower case (a later duplicate heading wins)."""
    preamble: list[str] = []
    sections: dict[str, str] = {}
    current: str | None = None
    buf: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current = line[3:].strip().lower()
            buf = []
        elif current is None:
            preamble.append(line)
        else:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    return "\n".join(preamble).strip(), sections


def _json_block(body: str) -> Any:
    """The JSON inside a fenced block (or the whole body when it is bare JSON), else None."""
    m = re.search(r"```(?:json)?\s*\n(.*?)\n\s*```", body, re.S)
    raw = m.group(1) if m else body
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _bullets(body: str) -> list[str]:
    out = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith(("- ", "* ")):
            s = s[2:].strip()
        if s:
            out.append(s)
    return out


def _int(value: Any) -> int | None:
    try:
        return int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _rate(value: Any) -> dict[str, Any] | None:
    """A simulator rate ``{"value": 0.57, "ci": [lo, hi]}`` (or a bare number) as a dict with
    floats, else None."""
    if isinstance(value, dict):
        v = _float(value.get("value"))
        if v is None:
            return None
        ci = value.get("ci")
        lo = hi = None
        if isinstance(ci, (list, tuple)) and len(ci) == 2:
            lo, hi = _float(ci[0]), _float(ci[1])
        return {"value": v, "lo": lo, "hi": hi}
    v = _float(value)
    return {"value": v, "lo": None, "hi": None} if v is not None else None


def _cards(items: Any) -> list[dict[str, Any]]:
    """Honesty entries (``{"name", "drawn_pct"}`` dicts or bare names) as name + drawn share."""
    out = []
    if not isinstance(items, list):
        return out
    for it in items:
        if isinstance(it, dict):
            name = it.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            drawn = _rate(it.get("drawn_pct"))
            out.append({"name": name.strip(), "drawn": drawn["value"] if drawn else None})
        elif isinstance(it, str) and it.strip():
            out.append({"name": it.strip(), "drawn": None})
    return out


def _honesty_from_json(h: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"out_of_scope": [], "unrecognized": [], "low_impact": [], "approximations": []}
    if not isinstance(h, dict):
        return out
    oos = h.get("out_of_scope")
    if isinstance(oos, dict):
        for key, items in oos.items():
            cards = _cards(items)
            if cards:
                out["out_of_scope"].append(
                    {"kind": str(key), "label": _class_label(str(key)), "cards": cards}
                )
    out["unrecognized"] = _cards(h.get("unrecognized"))
    out["low_impact"] = [c["name"] for c in _cards(h.get("modeled_low_impact"))]
    return out


def _class_label(key: str) -> str:
    return HONESTY_CLASSES.get(key) or key.replace("_", " ").capitalize()


_DRAWN = re.compile(r"(.+?) \(drawn (\d+(?:\.\d+)?)%\)(?:, |$)")


def _honesty_from_text(body: str) -> dict[str, Any]:
    """The honesty report read from its text, for runs whose JSON lacks it (or is unreadable)."""
    out: dict[str, Any] = {"out_of_scope": [], "unrecognized": [], "low_impact": [], "approximations": []}
    group: str | None = None
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if not s.startswith("- "):
            if low.startswith("out of scope"):
                group = "out_of_scope"
            elif low.startswith("unrecognized") or low.startswith("unrecognised"):
                group = "unrecognized"
            elif low.startswith("modeled, low-impact") or low.startswith("modelled, low-impact"):
                group = "low_impact"
            elif low.startswith("standing approximations"):
                group = "approximations"
            else:
                group = None
            continue
        s = s[2:].strip()
        if group == "out_of_scope":
            key, _, rest = s.partition(": ")
            cards = [
                {"name": m.group(1).strip(), "drawn": float(m.group(2)) / 100} for m in _DRAWN.finditer(rest)
            ]
            if cards:
                out["out_of_scope"].append({"kind": key, "label": _class_label(key), "cards": cards})
        elif group == "unrecognized":
            out["unrecognized"].extend(
                {"name": m.group(1).strip(), "drawn": float(m.group(2)) / 100} for m in _DRAWN.finditer(s)
            )
        elif group == "low_impact":
            out["low_impact"].extend(n.strip() for n in s.split(", ") if n.strip())
        elif group == "approximations":
            key, _, rest = s.partition(": ")
            if rest:
                out["approximations"].append(
                    {
                        "kind": key,
                        "label": APPROXIMATIONS.get(key) or key.replace("-", " ").capitalize(),
                        "cards": rest,
                    }
                )
    return out


def _quantities(value: Any) -> dict[str, int]:
    """The stored copies per card, keyed by the front face in lower case."""
    if not isinstance(value, dict):
        return {}
    return {
        front_face(k).casefold(): v
        for k, v in value.items()
        if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0
    }


# What a page says for a research part that failed as an error (the service down, a timeout, a crash on
# its side): its own words name tools and are kept for the assistant only. A gateway note (a restart
# in the middle, a refusal it caught) is said as it is.
RESEARCH_FAILED = f"The solo test could not run: {outage('unreachable', 'the research service')}"
CHECK_FAILED = f"The legality check could not run: {outage('unreachable', 'the research service')}"
_TOOL_ERROR = re.compile(r"\s*Error executing tool\b", re.IGNORECASE)


def research_failure(block: Any, fallback: str) -> str | None:
    """The page's sentence for a stored research block that failed as an error (``fallback``), or
    with a gateway note (the note); None for any other block, whose text is the story."""
    if not isinstance(block, dict) or block.get("ok"):
        return None
    note = block.get("note")
    if isinstance(note, str) and note.strip():
        return note.strip()
    text = block.get("text") if isinstance(block.get("text"), str) else ""
    if block.get("error") or _TOOL_ERROR.match(text):
        return fallback
    return None


# Parsed simulation blocks by their content: a report page reads its block in several places
# (the header, the tiles, the Markdown copy, the coverage line), and the same report is opened
# again and again; the regex work runs once per block. Bounded, oldest out first.
_PARSED: OrderedDict[str, dict[str, Any]] = OrderedDict()
_PARSED_MAX = 64
_PARSED_LOCK = threading.Lock()


def _block_key(block: dict[str, Any]) -> str:
    """What parse_goldfish reads from a block, as one short digest."""
    h = hashlib.blake2b(digest_size=16)
    for part in (
        block.get("text") if isinstance(block.get("text"), str) else "",
        json.dumps(block.get("data"), sort_keys=True, default=str) if block.get("data") is not None else "",
        json.dumps(block.get("quantities"), sort_keys=True, default=str) if block.get("quantities") else "",
        json.dumps(block.get("mana_cards"), default=str) if block.get("mana_cards") else "",
        json.dumps(block.get("error"), default=str) if block.get("error") else "",
        # a failed block's reason (research_failure): two failures with different notes are two parses
        block.get("note") if isinstance(block.get("note"), str) else "",
        str(bool(block.get("ok"))),
    ):
        h.update(part.encode("utf-8", "surrogatepass"))
        h.update(b"\0")
    return h.hexdigest()


def parse_goldfish(block: Any, *, deck_size: int | None = None) -> dict[str, Any] | None:
    """The simulation block of a stored report (``{"tool","ok","data"?,"text"?}``) as plain
    data. None for no block; never raises. ``deck_size`` (the deck's card count from the
    statistics) backs the share-of-deck figures when the text does not say the deck size.
    Each call returns its own copy (callers mark the cards up); the parse itself is kept."""
    if not isinstance(block, dict):
        return None
    key = _block_key(block)
    with _PARSED_LOCK:  # held through the parse: a second reader of the same block waits for it
        hit = _PARSED.get(key)
        if hit is not None:
            _PARSED.move_to_end(key)
            out = copy.deepcopy(hit)
        else:
            # parsed once whatever the caller's deck size: the text's own size wins, and a text
            # without one takes the caller's below
            out = _parse_goldfish(block, deck_size=None)
            _PARSED[key] = copy.deepcopy(out)
            while len(_PARSED) > _PARSED_MAX:
                _PARSED.popitem(last=False)
    if out["deck_size"] is None:
        out["deck_size"] = deck_size
    return out


def _parse_goldfish(block: dict[str, Any], *, deck_size: int | None) -> dict[str, Any]:
    text = block.get("text")
    text = text if isinstance(text, str) else ""
    data = block.get("data") if isinstance(block.get("data"), dict) else None
    ok = bool(block.get("ok"))
    preamble, sections = split_sections(text)
    out: dict[str, Any] = {
        "ok": ok,
        "commander": None,
        "format": None,  # "constructed" for a 60-card game
        "deck_size": deck_size,
        "games": None,
        "seed": None,
        "until_turn": None,
        "run_id": None,
        "warnings": [],
        "summary": [],
        "metrics": {},
        "honesty": {"out_of_scope": [], "unrecognized": [], "low_impact": [], "approximations": []},
        "message": None,
        "raw": plain_words(text[:MAX_RAW]),
        # copies of each card in the simulated deck (reports._keep_quantities; none before 0.7.30)
        "quantities": _quantities(block.get("quantities")),
    }
    for line in preamble.splitlines():
        s = line.strip()
        if s.lower().startswith("warning"):
            # "Warning — not recognized by Scryfall, skipped: A // B, C": one sentence, back faces
            # dropped (names may hold commas, so the list is not split into cards here).
            body = re.sub(r"^warning\s*[—:-]\s*", "", s, flags=re.I)
            body = re.sub(r" // [^,]*", "", body)
            body = re.sub(
                r"^not recognized by scryfall, skipped:",
                "not found on Scryfall, so the solo test played without them:",
                body,
                flags=re.I,
            )
            out["warnings"].append(body[:1].upper() + body[1:])
            continue
        for part in s.split("|"):
            part = part.strip()
            if not part or part.startswith("#"):
                continue
            key, _, val = part.partition(":")
            key, val = key.strip().lower(), val.strip()
            if key == "deck" and val:
                out["deck_size"] = _int(val.split()[0]) or out["deck_size"]
            elif key == "commander" and val:
                out["commander"] = _card_name(val)
            elif key == "format" and val:
                # "Format: 60-card (no commander, 20 life, on the play)"
                out["format"] = "constructed" if val.startswith("60-card") else val
            elif key == "run_id" and val:
                out["run_id"] = val
            else:
                m = re.search(r"(\d+)\s+games", part)
                if m:
                    out["games"] = _int(m.group(1))
                m = re.search(r"seed\s+(-?\d+)", part)
                if m:
                    out["seed"] = _int(m.group(1))
                m = re.search(r"through turn\s+(\d+)", part)
                if m:
                    out["until_turn"] = _int(m.group(1))
    out["summary"] = _bullets(sections.get("summary", ""))
    metrics = _json_block(sections["metrics"]) if "metrics" in sections else None
    if not isinstance(metrics, dict) and data is not None:
        metrics = data
    if isinstance(metrics, dict):
        for key in ("n", "seed", "until_turn", "run_id"):
            if key in metrics and metrics[key] is not None:
                target = "games" if key == "n" else key
                out[target] = out[target] if out[target] is not None else metrics[key]
        inner = metrics.get("metrics")
        out["metrics"] = inner if isinstance(inner, dict) else metrics
    m = out["metrics"]
    if isinstance(m.get("n"), int) and out["games"] is None:
        out["games"] = m["n"]
    if isinstance(m.get("until_turn"), int) and out["until_turn"] is None:
        out["until_turn"] = m["until_turn"]
    honesty = _honesty_from_json(m.get("honesty"))
    from_text = _honesty_from_text(sections.get("honesty report", ""))
    if not (honesty["out_of_scope"] or honesty["unrecognized"] or honesty["low_impact"]):
        honesty.update({k: from_text[k] for k in ("out_of_scope", "unrecognized", "low_impact")})
    honesty["approximations"] = from_text["approximations"]
    if out["quantities"]:
        for card in [*honesty["unrecognized"], *(c for grp in honesty["out_of_scope"] for c in grp["cards"])]:
            card["copies"] = out["quantities"].get(front_face(card["name"]).casefold())
    # Lands and mana makers (reports._research "mana_cards", and the basic lands of a report made
    # before it) are left out of "never mattered": their effect is the mana the test counts.
    mana = {front_face(n).casefold() for n in block.get("mana_cards") or [] if isinstance(n, str)}
    honesty["low_impact"] = [
        n for n in honesty["low_impact"] if front_face(n).casefold() not in mana and not is_basic_land(n)
    ]
    out["honesty"] = honesty
    if not out["metrics"] and not out["summary"]:
        # A refusal or an outage: the simulator's sentence is the whole story.
        out["message"] = plain_words(preamble or text)[:600] or (
            "The solo test did not run for this report." if not ok else ""
        )
    failure = research_failure(block, RESEARCH_FAILED)
    if failure:
        out["message"], out["raw"] = failure, ""
    return out


def parse_validation(block: Any) -> dict[str, Any] | None:
    """The validation block as a verdict (``passed``, ``issues``, ``failed`` or None when the text
    gives none), a headline and the lines under it. None for no block; never raises."""
    if not isinstance(block, dict):
        return None
    failure = research_failure(block, CHECK_FAILED)
    if failure:
        return {"verdict": "failed", "headline": failure, "lines": [], "groups": [], "raw": ""}
    text = block.get("text")
    if not isinstance(text, str) or not text.strip():
        data = block.get("data")
        text = json.dumps(data, indent=1) if data is not None else ""
    lines = [ln.rstrip() for ln in text.strip().splitlines()]
    verdict: str | None = None
    headline = ""
    rest: list[str] = []
    # The same lines as the text's own sections (``groups``, for the exports): a heading ("" for
    # the lines before the first one) and its items, each with the indented items under it.
    groups: list[dict[str, Any]] = [{"heading": "", "items": []}]
    for ln in lines:
        s = ln.strip()
        if not s:
            continue
        if not headline and s.startswith("#"):
            headline = s.lstrip("# ").strip()
            low = headline.lower()
            if "passed" in low or low.endswith("ok"):
                verdict = "passed"
            elif "issue" in low or "fail" in low or "problem" in low:
                verdict = "issues"
            continue
        heading = s.startswith("#")
        if heading:  # a later section ("## Gateway checks") reads as a plain line
            s = s.lstrip("# ").strip()
        s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
        bullet = s.startswith(("- ", "* "))
        if bullet:
            s = s[2:].strip()
        if re.fullmatch(r"[^:]+ // [^:]+", s):
            s = front_face(s)
        rest.append(s)
        items = groups[-1]["items"]
        if len(rest) > 200:  # as many as ``lines`` keeps
            continue
        if heading:
            groups.append({"heading": plain_words(s), "items": []})
        elif bullet and ln[:1].isspace() and items and items[-1]["text"].endswith(":"):
            items[-1]["sub"].append(plain_words(s))
        else:
            items.append({"text": plain_words(s), "sub": []})
    if not headline and rest:
        headline, rest = rest[0], rest[1:]
    if not block.get("ok"):
        verdict = "failed"
    return {
        "verdict": verdict,
        "headline": plain_words(headline),
        "lines": [plain_words(x) for x in rest[:200]],
        "groups": [grp for grp in groups if grp["items"]],
        "raw": plain_words(text[:MAX_RAW]),
    }


# -- numbers ---------------------------------------------------------------------
def _pct(v: float | None, digits: int = 0) -> str:
    return "–" if v is None else f"{100 * v:.{digits}f}%"


def _num(v: Any, digits: int = 1) -> str:
    f = _float(v)
    if f is None:
        return "–"
    return f"{f:.{digits}f}" if digits else f"{round(f)}"


def _ci_text(rate: dict[str, Any] | None) -> str:
    if not rate or rate.get("lo") is None or rate.get("hi") is None:
        return ""
    return f"{100 * rate['lo']:.0f}–{100 * rate['hi']:.0f}%"


def _cumulative(hist: Any, turns: int) -> list[float | None]:
    """Share of games that reached a milestone by each turn 1..turns, from the simulator's
    turn histogram (counts of games by the turn they first reached it)."""
    if not isinstance(hist, dict):
        return []
    counts: dict[int, int] = {}
    for k, v in hist.items():
        t, n = _int(k), _int(v)
        if t is not None and n is not None:
            counts[t] = counts.get(t, 0) + n
    return [sum(n for t, n in counts.items() if t <= turn) for turn in range(1, turns + 1)]  # type: ignore[misc]


def kill_damage(g: dict[str, Any]) -> int:
    """The damage the simulation's kill stands for: the opponent's starting life."""
    return 20 if g.get("format") == "constructed" else 40


def tiles_for(g: dict[str, Any]) -> list[dict[str, Any]]:
    """The headline numbers: label, value, interval, note."""
    m = g.get("metrics") or {}
    turns = g.get("until_turn") or 10
    out: list[dict[str, Any]] = []
    cc = m.get("commander_cast") if isinstance(m.get("commander_cast"), dict) else {}
    reached = _rate(cc.get("reached_pct"))
    med = cc.get("median_among_reached")
    if (med is not None or reached) and g.get("format") != "constructed":
        out.append(
            {
                "label": "Commander cast (median turn)",
                "value": f"Turn {med}" if med is not None else "–",
                "rate": None,
                "note": f"cast in {_pct(reached['value'])} of games by turn {turns}" if reached else "",
            }
        )
    for key, label in (("kill", f"{kill_damage(g)} damage dealt"), ("table_lethal", "Lethal power on board")):
        d = m.get(key) if isinstance(m.get(key), dict) else {}
        r = _rate(d.get("reached_pct"))
        if r:
            med = d.get("median_among_reached")
            out.append(
                {
                    "label": f"{label} by turn {turns}",
                    "value": _pct(r["value"]),
                    "rate": r,
                    "note": f"median turn {med} when reached" if med is not None else "",
                }
            )
    dmg = m.get("damage") if isinstance(m.get("damage"), dict) else {}
    if _float(dmg.get("avg_total")) is not None:
        combat = (dmg.get("combat") or {}).get("avg_total") if isinstance(dmg.get("combat"), dict) else None
        out.append(
            {
                "label": f"Damage by turn {turns} (average)",
                "value": _num(dmg.get("avg_total")),
                "rate": None,
                "note": f"{_num(combat)} of it in combat" if combat is not None else "",
            }
        )
    mull = m.get("mulligans") if isinstance(m.get("mulligans"), dict) else {}
    r = _rate(mull.get("pct_mulliganed"))
    if r:
        out.append(
            {
                "label": "Games with a mulligan",
                "value": _pct(r["value"]),
                "rate": r,
                "note": f"kept {_num(mull.get('avg_kept_hand_size'))} cards with "
                f"{_num(mull.get('avg_kept_lands'))} lands",
            }
        )
    oc = m.get("on_curve") if isinstance(m.get("on_curve"), dict) else {}
    r = _rate(oc.get("pct_all_drops_through_t5"))
    # The simulator names this "through turn 5" whatever the last turn played; a shorter run
    # never got that far, so the tile would claim turns that were not played.
    if r and (not isinstance(g.get("until_turn"), int) or g["until_turn"] >= 5):
        out.append(
            {"label": "Every land drop through turn 5", "value": _pct(r["value"]), "rate": r, "note": ""}
        )
    lands = oc.get("avg_lands_by_turn")
    if isinstance(lands, list) and len(lands) >= 5:
        expect = sum(f for f in (_float(x) for x in lands[:5]) if f is not None)
        mana = oc.get("avg_mana_by_turn")
        mana5 = _float(mana[4]) if isinstance(mana, list) and len(mana) >= 5 else None
        out.append(
            {
                "label": "Lands on turn 5 (average)",
                "value": _num(expect),
                "rate": None,
                "note": f"{_num(mana5)} mana available" if mana5 is not None else "",
            }
        )
    return out


def speed_numbers(block: Any) -> dict[str, Any]:
    """The simulation's speed numbers a deck's report trend follows (reports.TREND_METRICS):
    the commander's median cast turn, the median turn lethal damage (40, or 20 in a 60-card game)
    was dealt when it was, and the
    share of games (in percent) that dealt it by the last simulated turn (``until_turn``). Only
    what a successful simulation stored; a missing number is None, never guessed."""
    g = parse_goldfish(block)
    out: dict[str, Any] = {
        "commander_cast_median_turn": None,
        "kill_median_turn": None,
        "kill_pct": None,
        "until_turn": None,
    }
    if not g or not g["ok"]:
        return out
    m = g.get("metrics") or {}
    cc = m.get("commander_cast") if isinstance(m.get("commander_cast"), dict) else {}
    kill = m.get("kill") if isinstance(m.get("kill"), dict) else {}
    out["commander_cast_median_turn"] = _float(cc.get("median_among_reached"))
    out["kill_median_turn"] = _float(kill.get("median_among_reached"))
    rate = _rate(kill.get("reached_pct"))
    out["kill_pct"] = round(100 * rate["value"], 1) if rate else None
    out["until_turn"] = g.get("until_turn") if isinstance(g.get("until_turn"), int) else None
    return out


def goldfish_settings(block: Any) -> dict[str, Any]:
    """How a stored simulation was run, as its result says: games, seed, last simulated turn and
    whether it was a 60-card game (``constructed``). Only what a successful run stated; a missing
    value is None."""
    g = parse_goldfish(block)
    if not g or not g["ok"]:
        return {}
    return {
        "games": g["games"] if isinstance(g.get("games"), int) else None,
        "seed": g["seed"] if isinstance(g.get("seed"), int) else None,
        "until_turn": g["until_turn"] if isinstance(g.get("until_turn"), int) else None,
        "constructed": g.get("format") == "constructed",
    }


# -- drawing -----------------------------------------------------------------------
def _tile(t: dict[str, Any]) -> str:
    rate = t.get("rate")
    ci = ""
    if rate and rate.get("lo") is not None and rate.get("hi") is not None:
        lo, hi = max(0.0, rate["lo"]), min(1.0, rate["hi"])
        text = t.get("ci_text") or _ci_text(rate)  # the Forge card writes it as its table does
        ci = (
            f"<span class='ci' title='95% interval {_esc(text)}'>"
            f"<i style='left:{100 * lo:.1f}%;width:{max(1.0, 100 * (hi - lo)):.1f}%'></i></span>"
            f"<span>95% interval {_esc(text)}</span>"
        )
    note = f"<span>{_esc(t['note'])}</span>" if t.get("note") else ""
    return f"<div class='tile'><b>{_esc(t['value'])}</b><span>{_esc(t['label'])}</span>{ci}{note}</div>"


def svg_lines(series: list[tuple[str, list[float | None]]], *, turns: int, label: str) -> str:
    """A line chart of shares (0..1) by turn, one polyline per series, as inline SVG. The y axis
    is 0–100%, gridlines every 25%; colours come from the theme through the ``s1..s4`` classes."""
    series = [(name, pts) for name, pts in series if any(isinstance(p, (int, float)) for p in pts)]
    if not series or turns < 1:
        return ""
    w, h, left, top, right, bottom = 320, 170, 34, 8, 8, 24
    pw, ph = w - left - right, h - top - bottom
    step = pw / max(1, turns - 1)

    def x(i: int) -> float:
        return left + i * step

    def y(v: float) -> float:
        return top + ph - min(1.0, max(0.0, v)) * ph

    parts = [
        f"<svg viewBox='0 0 {w} {h}' role='img' aria-label='{_esc(label)}' xmlns='http://www.w3.org/2000/svg'>"
    ]
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        yy = y(frac)
        parts.append(f"<line class='grid' x1='{left}' y1='{yy:.1f}' x2='{w - right}' y2='{yy:.1f}'/>")
        # centred on its gridline, whatever its size (static/topbar.js sizes the labels)
        parts.append(
            f"<text class='y' x='{left - 4}' y='{yy:.1f}' text-anchor='end' dominant-baseline='central'>"
            f"{int(frac * 100)}%</text>"
        )
    parts.append(f"<line class='axis' x1='{left}' y1='{y(0):.1f}' x2='{w - right}' y2='{y(0):.1f}'/>")
    every = 1 if turns <= 12 else 2
    for i in range(turns):
        if (i + 1) % every == 0 or i == 0:
            # the last turn's label ends at the chart's edge (centred, it ran past it), and the
            # first starts at the axis, clear of "0%" beside it
            anchor = "end" if i == turns - 1 and turns > 1 else "start" if i == 0 else "middle"
            parts.append(
                f"<text class='x' x='{x(i):.1f}' y='{y(0) + 4:.1f}' text-anchor='{anchor}' "
                f"dominant-baseline='text-before-edge'>T{i + 1}</text>"
            )
    for n, (name, pts) in enumerate(series[:4], start=1):
        coords = [f"{x(i):.1f},{y(p):.1f}" for i, p in enumerate(pts[:turns]) if isinstance(p, (int, float))]
        if len(coords) >= 2:
            parts.append(
                f"<polyline class='s{n}' points='{' '.join(coords)}'><title>{_esc(name)}</title></polyline>"
            )
        last = [(i, p) for i, p in enumerate(pts[:turns]) if isinstance(p, (int, float))]
        if last:
            i, p = last[-1]
            parts.append(f"<circle class='s{n}' cx='{x(i):.1f}' cy='{y(p):.1f}' r='3'/>")
    parts.append("</svg>")
    legend = "".join(
        f"<li><i class='s{n}'></i>{_esc(name)}</li>" for n, (name, _pts) in enumerate(series[:4], start=1)
    )
    return "".join(parts) + f"<ul class='legend'>{legend}</ul>"


def svg_columns(
    values: list[tuple[str, float | None]], *, label: str, unit: str = "", digits: int = 1
) -> str:
    """A column chart (one column per turn or bucket) as inline SVG, values printed above the
    columns; the column colour is the theme's orange through the ``col`` class."""
    vals = [(k, _float(v)) for k, v in values]
    if not vals or not any(v is not None for _k, v in vals):
        return ""
    top_v = max([v for _k, v in vals if v is not None] + [0.0]) or 1.0
    w, h, left, top, right, bottom = 320, 170, 8, 18, 8, 24
    pw, ph = w - left - right, h - top - bottom
    n = len(vals)
    slot = pw / n
    bar_w = max(4.0, slot * 0.62)
    parts = [
        f"<svg viewBox='0 0 {w} {h}' role='img' aria-label='{_esc(label)}' xmlns='http://www.w3.org/2000/svg'>",
        f"<line class='axis' x1='{left}' y1='{top + ph}' x2='{w - right}' y2='{top + ph}'/>",
    ]
    every = 1 if n <= 12 else 2
    for i, (k, v) in enumerate(vals):
        cx = left + slot * i + slot / 2
        if v is not None:
            bh = max(1.0, v / top_v * ph) if v > 0 else 0.0
            parts.append(
                f"<rect class='col' x='{cx - bar_w / 2:.1f}' y='{top + ph - bh:.1f}' width='{bar_w:.1f}' "
                f"height='{bh:.1f}' rx='2'><title>{_esc(k)}: {_num(v, digits)}{_esc(unit)}</title></rect>"
            )
            if n <= 12 or i % every == 0:
                parts.append(
                    f"<text class='v' x='{cx:.1f}' y='{top + ph - bh - 3:.1f}' text-anchor='middle' "
                    "dominant-baseline='text-after-edge'>"
                    f"{_num(v, digits)}</text>"
                )
        if (i + 1) % every == 0 or i == 0 or n <= 12:
            # under the axis line, whatever its size (static/topbar.js sizes the labels)
            parts.append(
                f"<text class='x' x='{cx:.1f}' y='{top + ph + 4:.1f}' text-anchor='middle' "
                f"dominant-baseline='text-before-edge'>{_esc(k)}</text>"
            )
    parts.append("</svg>")
    return "".join(parts)


def charts_for(g: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(title, blurb, svg) for each chart the metrics support."""
    m = g.get("metrics") or {}
    turns = g.get("until_turn") if isinstance(g.get("until_turn"), int) and g["until_turn"] > 0 else None
    games = g.get("games") if isinstance(g.get("games"), int) and g["games"] > 0 else None
    out: list[tuple[str, str, str]] = []
    if turns is None:
        for key in ("avg_mana_by_turn", "avg_lands_by_turn"):
            seq = (m.get("on_curve") or {}).get(key) if isinstance(m.get("on_curve"), dict) else None
            if isinstance(seq, list) and seq:
                turns = len(seq)
                break
    if turns and games:
        series = []
        for key, label in MILESTONES:
            if g.get("format") == "constructed" and key in COMMANDER_MILESTONES:
                continue
            if key == "kill":
                label = f"{kill_damage(g)} damage dealt"
            d = m.get(key) if isinstance(m.get(key), dict) else None
            if d and isinstance(d.get("histogram"), dict):
                counts = _cumulative(d["histogram"], turns)
                series.append((label, [c / games for c in counts]))  # type: ignore[operator]
        svg = svg_lines(series, turns=turns, label="Share of games that reached each milestone, by turn")
        if svg:
            out.append(
                (
                    "Reaching the milestones",
                    "Share of games in which each had happened by the end of a turn.",
                    svg,
                )
            )
    cc = m.get("commander_cast") if isinstance(m.get("commander_cast"), dict) else {}
    if isinstance(cc.get("histogram"), dict) and games:
        hist = {
            t: n for t, n in ((_int(k), _int(v)) for k, v in cc["histogram"].items()) if t and n is not None
        }
        if hist:
            first, last = min(hist), max(hist)
            cols = [(f"T{t}", 100 * hist.get(t, 0) / games) for t in range(first, last + 1)]
            svg = svg_columns(
                cols, label="Turn the commander was first cast, share of games", unit="%", digits=0
            )
            if svg:
                out.append(
                    ("When the commander comes down", "Share of games by the turn it was first cast.", svg)
                )
    oc = m.get("on_curve") if isinstance(m.get("on_curve"), dict) else {}
    mana = oc.get("avg_mana_by_turn")
    if isinstance(mana, list) and mana:
        cols = [(f"T{i + 1}", _float(v)) for i, v in enumerate(mana[: turns or len(mana)])]
        svg = svg_columns(cols, label="Average mana available by turn")
        if svg:
            out.append(
                ("Mana available", "Average mana the deck could spend on each turn (lands and rocks).", svg)
            )
    dmg = m.get("damage") if isinstance(m.get("damage"), dict) else {}
    by_turn = dmg.get("avg_by_turn")
    if isinstance(by_turn, list) and by_turn:
        cols = [(f"T{i + 1}", _float(v)) for i, v in enumerate(by_turn[: turns or len(by_turn)])]
        svg = svg_columns(cols, label="Average damage dealt per turn")
        if svg:
            out.append(("Damage per turn", "Average damage dealt to the opponent on each turn.", svg))
    return out


def _share(count: int, deck_size: int | None) -> str:
    if not deck_size or deck_size <= 0:
        return f"{count} card{'s' if count != 1 else ''}"
    return f"{count} of {deck_size} cards ({100 * count / deck_size:.0f}% of the deck)"


def _names(cards: list[dict[str, Any]], *, menu: bool = False) -> str:
    """The names as a list; ``menu`` (the signed-in page) makes each a card the shared card menu
    opens on (static/menus.js: ``button.cardlink[data-card]``), never in the scriptless export."""
    items = []
    for c in cards:
        copies = f"{c['copies']}× " if isinstance(c.get("copies"), int) and c["copies"] > 1 else ""
        drawn = f" <i>drawn {_pct(c['drawn'])}</i>" if c.get("drawn") is not None else ""
        drawn = " <i>commander</i>" if c.get("commander") else drawn
        name = front_face(c["name"])
        shown = (
            f"<button type='button' class='cardlink' data-card='{_esc(name)}'>{_esc(name)}</button>"
            if menu
            else _esc(name)
        )
        items.append(f"<li>{copies}{shown}{drawn}</li>")
    return f"<ul class='names'>{''.join(items)}</ul>"


def _md_name(c: dict[str, Any]) -> str:
    """A card in a Markdown list, the commander marked as the page marks it."""
    copies = f"{c['copies']}× " if isinstance(c.get("copies"), int) and c["copies"] > 1 else ""
    return copies + front_face(c["name"]) + (" (commander)" if c.get("commander") else "")


def _copies(cards: list[dict[str, Any]]) -> int:
    """How many copies the listed cards are (each counts once without a stored quantity)."""
    return sum(c["copies"] if isinstance(c.get("copies"), int) else 1 for c in cards)


def coverage(g: dict[str, Any]) -> dict[str, Any] | None:
    """How much of the deck the simulator modeled, counted in copies: ``modeled``, the deck's cards
    less those it played without their effect and those out of its scope (set aside on purpose),
    and ``known``, those less only the ones played without their effect. The honesty report
    names each card once; the copies come from the quantities kept with the run (0.7.30). A
    60-card game stored before that has several copies per card and no quantities, so no figure."""
    h = g.get("honesty") or {}
    size = g.get("deck_size")
    if not isinstance(size, int) or size <= 0:
        return None
    if g.get("format") == "constructed" and not g.get("quantities"):
        return None
    blanks = _copies(h.get("unrecognized") or [])
    aside = _copies([c for grp in h.get("out_of_scope") or [] for c in grp["cards"]])
    modeled = max(0, size - blanks - aside)
    known = max(0, size - blanks)
    return {
        "modeled": modeled,
        "deck_size": size,
        "pct": round(100 * modeled / size),
        "known": known,
        "known_pct": round(100 * known / size),
    }


def coverage_text(g: dict[str, Any]) -> str:
    c = coverage(g)
    if c is None:
        return ""
    # both figures, as scripts/measure_recognition.py prints them (measured now on precons and test
    # decks, on real decks at deploy)
    return (
        f"Played with their effect: {c['modeled']} of {c['deck_size']} cards ({c['pct']}% of the deck). "
        f"Known: {c['known']} of {c['deck_size']} cards ({c['known_pct']}% of the deck), counting the "
        "cards played with their effect and those that need opponents. The rest are listed below."
    )


# The cards the simulator plays without their effect (its "unrecognized" group), in plain words.
UNMODELED_HEADING = "Played without their effect"
# An assistant can describe only some of these (about 6 to 8 of Liesa's 33), so the
# text says so; the sentence on saving shows only when the gateway can save (the schema 14 table).
UNMODELED_TEXT = (
    "The solo test found these cards and their exact text, but has no card model for them (a short "
    "description of what a card does, in the solo test's own terms), so it drew and cast them without "
    "their effect. Whatever they would do in a real game is missing from the numbers above. Your "
    "assistant may be able to write card models for some of them from their exact text. Many cards "
    "need things the solo test does not model, such as opponents to interact with."
)
# Said only when the report has a finished Forge solo test (Forge plays nearly every card).
UNMODELED_FORGE_TEXT = (
    "The Forge solo test above played them with their real rules, except any it lists under "
    "“Cards Forge left out”."
)
# The other groups' explanations, shared by the signed-in page and the export.
OUT_OF_SCOPE_TEXT = (
    "The solo test plays against opponents who do nothing, so removal, board wipes, counterspells and "
    "protection have nothing to act on. Spells that only do that stayed in hand. Creatures and other "
    "permanents among them were still cast, and played the parts of their text the solo test can read."
)
LOW_IMPACT_HEADING = "Played with their effect but never mattered"
LOW_IMPACT_TEXT = (
    "These cards were understood, drawn and played, and nothing they do changed a solo test game. A "
    "solo test game has no opponent and no interaction, so this says nothing about how the card does at "
    "a real table."
)
APPROX_HEADING = "Shortcuts the solo test takes"
# always shown above the shortcuts (the owner 2026-11-11 did not follow "which way it can push the
# numbers"): what a shortcut is and what its label means, in one line; Details has the example
APPROX_LEAD = (
    "To play fast, the solo test bends a few rules, such as letting a mana creature tap for mana "
    "the turn it arrives. Each one says whether it may make your results look better or worse "
    "than real games."
)
APPROX_TEXT = (
    "To play hundreds of games quickly, the solo test bends a few rules. For example, it lets a "
    "mana creature tap for mana the turn it arrives, which the real rules don't allow. A shortcut "
    "like that makes the deck look a little better than it would play at a table; others make it "
    "look a little worse. Each shortcut below says which, why, and which of your cards it touched. "
    "Which way each one leans is our best judgment from what the shortcut does, not a measurement."
)
UNMODELED_SAVED_TEXT = (
    "The gateway keeps up to 200 card models for you once they pass its check, and your later solo "
    "tests play those cards with them. Only you see and use your card models."
)
OUT_OF_SCOPE_HEADING = "Needs opponents"
MODEL_HEADING = "What the quick solo test leaves out"
KEPT_HEADING = "Played with your card models"
KEPT_TEXT = (
    "Your assistant wrote a card model for each of these cards, and the gateway checked and saved it. "
    "This run played these cards with their card models."
)


def kept_models(r: dict[str, Any]) -> list[dict[str, Any]]:
    """The kept card models a report's solo test played: card, model hash, when it last
    changed; only the member's own play. None while kept models
    are switched off, even for a report made while they were on."""
    if not card_models.SWITCHED_ON:
        return []
    block = r.get("goldfish") if isinstance(r.get("goldfish"), dict) else {}
    used = block.get("kept_models") if isinstance(block.get("kept_models"), list) else []
    return [u for u in used if isinstance(u, dict) and isinstance(u.get("name"), str)]


def _kept_who(u: dict[str, Any]) -> str:
    # every saved description is the member's own, so only its date is said
    when = time_text(u.get("changed_at"))[:10]
    return f"last changed {when}" if when else ""


REMOVE_MODEL_LABEL = "Remove"
# What the report page says after a Remove (?models=…)
MODEL_NOTICES = {
    "removed": "The card model was removed. Later solo tests play that card without its effect "
    "again, until a new card model is saved.",
    "gone": "That card model was already removed, or an admin removed it.",
    "error": "The card model could not be removed. Try again later.",
}


# Put before a Play more games run's reason when its games did not start (the report page and the
# play_more_games tool).
MORE_DID_NOT_START = "The extra games did not start. "


def more_games_html(f: Any, csrf: str, report_id: str) -> str:
    """The Play more games button under the Forge card, when the report can take more games (the
    Forge view's ``more_games``). Always present as an empty holder, so forge-live.js can fill it in
    once a run ends."""
    games = f.get("more_games") if isinstance(f, dict) else None
    if not (isinstance(games, int) and games > 0 and csrf and report_id):
        return "<div id='forge-more'></div>"
    word = "game" if games == 1 else "games"
    other = f.get("more_with")
    if isinstance(other, str) and other:  # a comparison: both decks get as many
        line = (
            f"Plays {games} more Forge {word} for this deck and {games} for {_esc(other)}, the other deck "
            "of this comparison, against the same opponents, so the two stay even. Each report's win "
            "rates and their 95% intervals then count every game."
        )
    else:
        line = (
            f"Plays {games} more Forge {word} against the same opponents and adds "
            f"{'it' if games == 1 else 'them'} to the results above, so the win rates and their 95% "
            "intervals count every game."
        )
    return (
        "<div id='forge-more' class='card more-games'>"
        f"<form method='post' action='/history/reports/{_esc(report_id)}/forge/more'>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>"
        "<button type='submit' class='btn' data-busy-label='Starting…'>"
        f"{icon('play')} Play more games</button>"
        "</form>"
        f"<p class='muted small'>{line}</p>"
        "</div>"
    )


def model_box_id(prefix: str, name: str) -> str:
    """The id of the confirm box for one saved description (letters, digits and dashes only)."""
    slug = re.sub(r"[^a-z0-9]+", "-", front_face(name).casefold()).strip("-") or "card"
    return f"{prefix}-{slug}"


def _remove_form(
    u: dict[str, Any], csrf: str, report_id: str, button: str = "btn small", box_prefix: str = ""
) -> str:
    """The adder's Remove button for a saved description (``button``: its classes). With
    ``box_prefix`` the button opens the page's confirm box for this card first (ui.box; the box
    holds the form that removes); without scripts it submits as before."""
    card = front_face(u["name"])
    opener = f" {ui.box_open_attr(model_box_id(box_prefix, u['name']))}" if box_prefix else ""
    return (
        f"<form method='post' action='/history/reports/{_esc(report_id)}/models/remove' class='inline'>"
        f"<input type='hidden' name='csrf' value='{_esc(csrf)}'>"
        f"<input type='hidden' name='card' value='{_esc(u['name'])}'>"
        f"<button type='submit' class='{button}'{opener} aria-label='Remove the card model of "
        f"{_esc(card)}'>{REMOVE_MODEL_LABEL}</button></form>"
    )


def kept_models_html(
    used: list[dict[str, Any]],
    *,
    removable: frozenset[str] = frozenset(),
    csrf: str = "",
    report_id: str = "",
    button: str = "btn small",
    box_prefix: str = "",
) -> str:
    """The saved descriptions this run played. ``removable`` holds the cards (front face, case
    aside) whose saved description is now the member's own: those get a Remove button
    (``button``: its classes; the signed-in page draws it as a red outline that opens a confirm
    box, ``box_prefix``)."""
    if not used:
        return ""
    items = "".join(
        f"<li>{_esc(front_face(u['name']))}"
        + (f" <i>{_esc(_kept_who(u))}</i>" if _kept_who(u) else "")
        + (
            " " + _remove_form(u, csrf, report_id, button, box_prefix)
            if csrf and report_id and front_face(u["name"]).casefold() in removable
            else ""
        )
        + "</li>"
        for u in sorted(used, key=lambda u: u["name"].casefold())
    )
    return (
        f"<div class='kept'><h3>{KEPT_HEADING} <small>{len(used)}</small></h3>"
        f"<p class='muted small'>{KEPT_TEXT}</p><ul class='names'>{items}</ul></div>"
    )


ASK_LABEL = "Copy a request for your assistant"


def _ask_context(honesty: dict[str, Any] | None) -> str:
    """The request's closing context: the solo test's other groups (need opponents, played
    but never mattered, shortcuts), so the assistant can say where any of those cards matters."""
    h = honesty if isinstance(honesty, dict) else {}
    parts: list[str] = []
    left = [front_face(c["name"]) for grp in h.get("out_of_scope") or [] for c in grp.get("cards") or []]
    if left:
        parts.append(f"These cards need opponents, which the solo test does not have: {', '.join(left)}.")
    low = [front_face(n) for n in h.get("low_impact") or []]
    if low:
        parts.append(f"These were played with their effect but never mattered: {', '.join(low)}.")
    approx = [f"{a['label']} ({a['cards']})" for a in h.get("approximations") or [] if a.get("cards")]
    if approx:
        parts.append(f"The test took these shortcuts: {'; '.join(approx)}.")
    if not parts:
        return ""
    return (
        " For context, from the same solo test: "
        + " ".join(parts)
        + " Tell me where any of these cards would play differently in a real game, again from their exact "
        "Oracle text."
    )


def ask_prompt(
    deck_name: str,
    deck_url: str,
    cards: list[dict[str, Any]],
    *,
    models: bool = False,
    honesty: dict[str, Any] | None = None,
) -> str:
    """What the member pastes into Claude or ChatGPT to have these cards modeled (the same words
    for both): the assistant reads each card's exact text and passes its models to a new run.
    ``models``: the gateway keeps card models, so the request asks which it kept. ``honesty``:
    the solo test's other groups, added as context (_ask_context)."""
    names = ", ".join(front_face(c["name"]) for c in cards)
    # the last clause only while kept models are switched on
    told = (
        ", which cards you could not describe, and which models the gateway kept, if any."
        if models
        else " and which cards you could not describe."
    )
    return (
        f'In the solo test of my deck "{deck_name}" ({deck_url}), these cards '
        f"are played without their effect: {names}. Use the gateway's annotation tool on the "
        "deck to see what each one needs, and write each model only from the card's exact Oracle text "
        "(the gateway's card text and rules tools), never from memory. Then run a new deck report for "
        f"the deck with your models as its annotations, and tell me what changed{told}"
        + _ask_context(honesty)
    )


def ask_html(
    r: dict[str, Any],
    cards: list[dict[str, Any]],
    honesty: dict[str, Any] | None = None,
    *,
    cls: str = "btn small",
    button: str = "",
) -> str:
    """The copy button and its hidden text for the request above (export.js copies it). ``honesty``:
    the parsed solo test's honesty groups, which the request adds as context. ``cls`` and
    ``button``: the button's classes and its inside (its words by default)."""
    if not cards:
        return ""
    g = r.get("goldfish") if isinstance(r.get("goldfish"), dict) else {}
    models = card_models.SWITCHED_ON and bool(g.get("models_saved"))
    text = ask_prompt(
        str(r.get("deck_name") or r.get("deck_id") or ""),
        str(r.get("deck_url") or ""),
        cards,
        models=models,
        honesty=honesty,
    )
    return (
        f"<div class='ask'><button type='button' class='{cls} copybtn' data-copy='ask-model'>"
        f"{button or _esc(ASK_LABEL)}</button><span id='ask-model-status' class='small muted' role='status' "
        "aria-live='polite'></span>"
        f"<textarea id='ask-model' class='sr-only' readonly aria-label='{_esc(ASK_LABEL)}'>{_esc(text)}"
        "</textarea></div>"
    )


# The 300 automatic games are the "solo test"; "Goldfish" is the page where the member
# plays a hand. Forge's games always seat bundled precons (forge.start_run).
SOLO_NAME = "Quick solo test"
FORGE_HEADING = "Forge games (against precons)"


def solo_heading(g: dict[str, Any] | None) -> str:
    """The solo test's heading, with its game count when the run says it."""
    games = (g or {}).get("games")
    if isinstance(games, int) and not isinstance(games, bool) and games > 0:
        return f"{SOLO_NAME} ({games} games, no opponents)"
    return f"{SOLO_NAME} (no opponents)"


def honesty_groups(
    g: dict[str, Any], ask: str = "", *, menu: bool = False, forge_full: bool = False
) -> list[tuple[str, str, str, str]]:
    """The groups of the "what the quick solo test leaves out" panel, in order, as (key, heading,
    count words, body): the cards played without their effect (with ``ask`` under their names),
    those that need opponents, those played but never mattered, and the model's shortcuts. The
    export draws them as headed blocks (honesty_html); the signed-in page has its own inset lists
    (report_page.model_section_html), with the card
    menu on every name (``menu``). ``forge_full``: the report has a finished Forge solo test,
    which plays the cards the quick test has no model for."""
    h = g.get("honesty") or {}
    size = g.get("deck_size")
    out: list[tuple[str, str, str, str]] = []
    unrec = h.get("unrecognized") or []
    if unrec:
        # The simulator found these cards (their exact text comes from Scryfall; a name it cannot
        # find is a warning above); "unrecognized" is its word for "no effect model yet".
        out.append(
            (
                "unmodeled",
                UNMODELED_HEADING,
                _share(_copies(unrec), size),
                f"<p>{UNMODELED_TEXT}"
                + (f" {UNMODELED_FORGE_TEXT}" if forge_full else "")
                + (f" {UNMODELED_SAVED_TEXT}" if g.get("models_saved") and card_models.SWITCHED_ON else "")
                + "</p>"
                + _names(unrec, menu=menu)
                + ask,
            )
        )
    oos = h.get("out_of_scope") or []
    if oos:
        total = _copies([c for grp in oos for c in grp["cards"]])
        groups = "".join(
            f"<h4>{_esc(grp['label'])} <small>{_copies(grp['cards'])}</small></h4>"
            + _names(grp["cards"], menu=menu)
            for grp in oos
        )
        out.append(
            (
                "",
                OUT_OF_SCOPE_HEADING,
                _share(total, size),
                f"<p>{OUT_OF_SCOPE_TEXT}</p>" + groups,
            )
        )
    low = h.get("low_impact") or []
    if low:
        out.append(
            (
                "",
                LOW_IMPACT_HEADING,
                _share(len(low), size),
                f"<p>{LOW_IMPACT_TEXT}</p>" + _names([{"name": n} for n in low], menu=menu),
            )
        )
    approx = [a for a in h.get("approximations") or [] if a.get("cards")]
    if approx:
        rows = "".join(
            f"<dt>{_esc(a['label'])} <small>({_esc(_push(a)[0])})</small></dt>"
            f"<dd>{_esc(_push(a)[1] + ' ' if _push(a)[1] else '')}{_esc(a['cards'])}</dd>"
            for a in _by_push(approx)
        )
        out.append(
            (
                "approx",
                APPROX_HEADING,
                str(len(approx)),
                f"<p>{APPROX_TEXT}</p><dl class='meta approx'>{rows}</dl>",
            )
        )
    return out


def forge_solo_done(r: dict[str, Any]) -> bool:
    """The report has a finished Forge solo test, which plays the cards the quick test cannot."""
    fs = r.get("forge_solo")
    return isinstance(fs, dict) and fs.get("state") == "done"


def honesty_html(g: dict[str, Any], ask: str = "", *, forge_full: bool = False) -> str:
    """The "what the quick solo test leaves out" panel body, or '' when there is nothing to say.
    ``ask`` is the copy-a-request block (ask_html) the signed-in page puts under the cards played
    without their effect."""
    h = g.get("honesty") or {}
    parts: list[str] = []
    if (h.get("unrecognized") or h.get("out_of_scope")) and coverage_text(g):
        parts.append(f"<p class='b coverage'>{_esc(coverage_text(g))}</p>")
    for key, heading, count, body in honesty_groups(g, ask, forge_full=forge_full):
        cls = "group unmodeled" if key == "unmodeled" else "group"
        # the shortcuts' count is the page's fold summary only
        small = f" <small>{_esc(count)}</small>" if count and key != "approx" else ""
        parts.append(f"<div class='{cls}'><h3>{heading}{small}</h3>{body}</div>")
    return "".join(parts)


CONSTRUCTED_VALIDATION = (
    "Not checked: the research service's check is for Commander decks (100 cards and a commander), so "
    "it does not apply to a constructed deck (60 cards or more)."
)


def _validation_badge(v: dict[str, Any] | None) -> str:
    """The validation's label in the export: the live page's words, colours and icons."""
    if v is None:
        return ""
    return {
        "passed": ui.label("Passed", "green", "check"),
        "issues": ui.label("Issues found", "orange", "triangle"),
        "failed": ui.label("Not run", "red", "alert"),
    }.get(v["verdict"] or "", ui.label("Checked", "grey", "check"))


def validation_html(v: dict[str, Any] | None) -> str:
    if v is None:
        return "<p class='muted'>The decklist was not validated: the research service was not configured.</p>"
    body = f"<p class='b'>{_esc(v['headline'])}</p>" if v.get("headline") else ""
    if v["lines"]:
        body += "<ul class='vlines'>" + "".join(f"<li>{_esc(ln)}</li>" for ln in v["lines"]) + "</ul>"
    return body or "<p class='muted'>No details.</p>"


def _when(ts: Any) -> str:
    return time_html(ts)


def _triggers_html(g: dict[str, Any]) -> str:
    m = g.get("metrics") or {}
    fires = m.get("trigger_fires") if isinstance(m.get("trigger_fires"), dict) else {}
    rows = []
    for key, rate in sorted(fires.items(), key=lambda kv: -(_float(kv[1]) or 0)):
        name, _, rest = str(key).partition("|")
        what = rest.replace("|", " → ").replace("_", " ")
        rows.append(
            f"<tr><td>{_esc(front_face(name))}</td><td class='muted'>{_esc(what)}</td>"
            f"<td>{_num(rate, 2)}</td></tr>"
        )
    combos = m.get("combos") if isinstance(m.get("combos"), list) else []
    out = ""
    if rows:
        out += (
            "<h3>Cards whose effect fired</h3><p class='muted small'>Only annotated cards fire; the number "
            "is "
            "fires per game.</p><table class='qty trig'><thead><tr><th>Card</th><th>Effect</th>"
            f"<th>Per game</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
        )
    if combos:
        out += (
            "<h3>Combos</h3><ul>"
            + "".join(f"<li>{_esc(json.dumps(c) if not isinstance(c, str) else c)}</li>" for c in combos[:20])
            + "</ul>"
        )
    return out


FORGE_STATE_TEXT = {
    "queued": "Waiting for Forge.",
    "waiting": "Waiting for your earlier Forge run to finish.",
    "starting": "Handing the games to Forge.",
    "running": "Games are going now.",
    "failed": "The games could not run.",
    "timeout": "The games ran out of time before finishing.",
    "cancelled": "The games were stopped.",
    "lost": "Forge lost this run.",
    "skipped": "No Forge games for this report.",
    "busy": "Forge is busy with other runs. This one waits in the queue.",
}
# A report without Forge games (Forge off, or left out of this report) says so where Forge's games
# would be (reports.PREFLIGHT_ONLY).
PREFLIGHT_ONLY = "Preflight only (no rules engine)"
# The overall status (reports.report_status) in words, for the page head and the Markdown.
STATUS_TEXT = {
    "complete": "complete",
    "running": "running: Forge games are going",
    "queued": "queued: Forge games are waiting to start",
    "partial": "partial: some parts did not run or did not finish",
    "failed": "failed: nothing beyond the deck statistics came back",
}


# How a game ended (forge.summarise "ended") and how a seat lost (forge.LOSS_KINDS), in words.
ENDED_TEXT = {
    "won": "Won by a player",
    "draw": "Draw",
    "time_limit": "Stopped at the time limit (counted as a draw)",
    "unread": "Result not read",
}
LOSS_TEXT = {
    "life": "life total",
    "commander damage": "commander damage",
    "poison": "poison",
    "empty library": "drew from an empty library",
    "conceded": "conceded",
    "other": "another way",
}


def _seconds_text(seconds: Any) -> str:
    if _float(seconds) is None:
        return "–"
    seconds = float(seconds)
    # a number keeps its unit on a phone's narrow tile (no space to wrap at)
    if seconds < 90:
        return f"{seconds:g}\u00a0s"
    minutes, rest = divmod(round(seconds), 60)
    return f"{minutes}\u00a0min {rest:02d}\u00a0s"


def _losses_text(losses: Any) -> str:
    if not isinstance(losses, dict) or not losses:
        return ""
    parts = [
        f"{LOSS_TEXT.get(k, str(k))} {v}"
        for k, v in sorted(losses.items(), key=lambda kv: (-(_int(kv[1]) or 0), str(kv[0])))
    ]
    return ", ".join(parts)


def forge_results_html(f: dict[str, Any]) -> str:
    """Forge's games laid out: headline tiles, one row per seat with its wins, win rate, 95%
    interval and how it lost, how the games ended, and each game in a folded table. '' before any
    game has finished."""
    res = f.get("result") if isinstance(f.get("result"), dict) else {}
    seats = [s for s in res.get("seats") or [] if isinstance(s, dict)]
    games = _int(res.get("games")) or 0
    if not games or not seats:
        return ""
    mine = seats[0]
    low, high = (mine.get("win_rate_95") or [None, None])[:2]
    tiles = [
        {"label": "Games played", "value": f"{games} of {_int(res.get('games_requested')) or games}"},
        {
            "label": "Your deck won",
            "value": _pct(_float(mine.get("win_rate"))),
            "rate": {"lo": _float(low), "hi": _float(high)},
            "ci_text": _interval([low, high]),
        },
        # runs stored before 0.7.30 have only the average, and say so
        {"label": "Median game time", "value": _seconds_text(res["median_game_seconds"])}
        if res.get("median_game_seconds") is not None
        else {"label": "Average game time", "value": _seconds_text(res.get("average_game_seconds"))},
    ]
    if res.get("median_turn") is not None:
        span = res.get("turns_range") if isinstance(res.get("turns_range"), list) else []
        note = f"from turn {span[0]} to {span[1]}" if len(span) == 2 else ""
        tiles.append(
            {"label": "Median game length", "value": f"turn {_turn(res['median_turn'])}", "note": note}
        )
    tiles_html = "<div class='tiles forge-tiles'>" + "".join(_tile(t) for t in tiles) + "</div>"
    any_losses = any(s.get("losses") for s in seats)
    rows = []
    for seat in seats:
        rate = seat.get("win_rate")
        width = max(0, min(100, round(100 * rate))) if _float(rate) is not None else 0
        you = " " + ui.label("your deck", "grey", "user") if seat is mine else ""
        name = _esc(front_face(seat.get("deck")))
        mark = " class='mine'" if seat is mine else ""
        rows.append(
            f"<tr{mark}><th scope='row'>{name}{you}</th>"
            f"<td class='num' data-label='Wins'>{_int(seat.get('wins')) or 0}</td>"
            "<td class='num rate' data-label='Win rate'>"
            f"<span class='meter' aria-hidden='true'><span style='width:{width}%'></span></span>"
            f"{_esc(_pct(rate))}</td><td class='num' data-label='95% interval'>"
            f"{_esc(_interval(seat.get('win_rate_95')) or '–')}</td>"
            + (
                f"<td data-label='How it lost'>{_esc(_losses_text(seat.get('losses')) or '–')}</td>"
                if any_losses
                else ""
            )
            + "</tr>"
        )
    table = (
        "<div class='scroll'><table class='qty seats stack'><caption class='sr-only'>Results for each deck "
        "at the table</caption><thead><tr><th scope='col'>Deck</th><th scope='col' class='num'>Wins</th>"
        "<th scope='col' class='num'>Win rate</th><th scope='col' class='num'>95% interval</th>"
        + ("<th scope='col'>How it lost</th>" if any_losses else "")
        + f"</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
    )
    ended = res.get("ended") if isinstance(res.get("ended"), dict) else {}
    if not ended and f.get("state") not in ("queued", "running"):
        # a run stored before 0.7.30 counted only draws and games stopped at the limit (never worked
        # out while the run still plays: the games not yet finished are not wins)
        draws, slow = _int(res.get("draws")) or 0, _int(res.get("stopped_slow")) or 0
        ended = {"won": games - draws, "draw": draws - slow, "time_limit": slow}
    ended_rows = "".join(
        f"<li><span>{_esc(ENDED_TEXT[k])}</span><b>{_int(ended.get(k)) or 0}</b></li>"
        for k in ENDED_TEXT
        if _int(ended.get(k))
    )
    ended_html = (
        "<h3>How the games ended</h3><ul class='ended'>"
        + ended_rows
        + "</ul>"
        + (
            "<p class='muted small'>Forge counts a game that reaches its time limit as a draw. If many "
            "games end this way, Forge had too little time for these decks, and the win rates say "
            "less.</p>"
            if _int(ended.get("time_limit"))
            else ""
        )
        if ended_rows
        else ""
    )
    listed = [g for g in res.get("game_list") or [] if isinstance(g, dict)]
    games_html = ""
    if listed:
        names = {i + 1: front_face(s.get("deck")) for i, s in enumerate(seats)}
        body = "".join(
            f"<tr><th scope='row' class='num'>Game {_int(g.get('game')) or ''}</th>"
            f"<td data-label='Winner'>{_esc(names.get(g.get('winner'), '–'))}</td>"
            f"<td class='num' data-label='Turn'>{_esc(_turn(g.get('turn')))}</td>"
            f"<td class='num' data-label='Time'>{_esc(_seconds_text(g.get('seconds')))}</td>"
            f"<td data-label='Ended'>{_esc(ENDED_TEXT.get(str(g.get('ended')), '–'))}</td></tr>"
            for g in listed
        )
        games_html = (
            f"<details class='games'><summary class='fold-btn'>Each game ({len(listed)})</summary>"
            "<div class='scroll'>"
            "<table class='qty stack'><thead><tr><th scope='col' class='num'>Game</th>"
            "<th scope='col'>Winner</th>"
            "<th scope='col' class='num'>Turn</th><th scope='col' class='num'>Time</th>"
            f"<th scope='col'>Ended</th></tr></thead><tbody>{body}</tbody></table></div></details>"
        )
    return "<div class='forge-results'>" + tiles_html + table + ended_html + games_html + "</div>"


def _turn(value: Any) -> str:
    f = _float(value)
    return "–" if f is None else (f"{f:.0f}" if f == int(f) else f"{f:.1f}")


def _interval(pair: Any) -> str:
    low, high = pair if isinstance(pair, (list, tuple)) and len(pair) == 2 else (None, None)
    return f"{_pct(low)} to {_pct(high)}" if _float(low) is not None and _float(high) is not None else ""


# No replay promise: the seed is for the record only, and every report, the
# page and every export, says how to compare runs instead.
FORGE_DRIFT_NOTE = (
    "Forge does not always replay the same games from the same seed, so compare runs by their win "
    "rates and 95% intervals, not game by game."
)


# Below this many Forge games the win rates are said to be rough (a 95% interval wider than about
# 40 points), in words beside the numbers.
FEW_FORGE_GAMES = 20
FEW_GAMES_TEXT = (
    "Only {n} game{s}: that tells you very little, and the win rates could change a lot with more games "
    "(see the 95% intervals)."
)


def forge_lines(f: dict[str, Any], *, results: bool = True) -> list[str]:
    """Forge's result as plain sentences, shared by the page and the Markdown export. The page
    draws the results themselves as a table (forge_results_html) and passes ``results=False``."""
    res = f.get("result") or {}
    out: list[str] = []
    ahead = f.get("waiting_for") if isinstance(f.get("waiting_for"), dict) else None
    if f.get("engine_busy") and f.get("state") == "queued":
        every = f" every {f['retry_after']} seconds" if f.get("retry_after") else ""
        out.append(f"The gateway asks Forge again{every} and starts the games when Forge has room.")
    elif f.get("waiting") and f.get("state") == "queued":
        place = f"Waiting: number {f['position']} in line" if f.get("position") else "Waiting in line"
        behind = (
            f", behind your report of {front_face(ahead.get('deck_name')) or 'another deck'}" if ahead else ""
        )
        out.append(f"{place}{behind}. It starts by itself when the run ahead of it ends.")
    elif f.get("state") == "running" and f.get("games_requested") and not (res.get("games") and not results):
        # the page's results show "Games played" as a tile once a game has finished
        out.append(f"Games finished so far: {res.get('games') or 0} of {f['games_requested']}.")
    seats = res.get("seats") or []
    if res.get("games") and results:
        asked = res.get("games_requested") or f.get("games_requested")
        out.append(f"Games played: {res['games']} of {asked}." if asked else f"Games played: {res['games']}.")
        if res["games"] < FEW_FORGE_GAMES:
            out.append(FEW_GAMES_TEXT.format(n=res["games"], s="" if res["games"] == 1 else "s"))
        for seat in seats:
            low, high = (seat.get("win_rate_95") or [None, None])[:2]
            ci = (
                f" (95% interval {_pct(low)} to {_pct(high)})" if low is not None and high is not None else ""
            )
            lost = _losses_text(seat.get("losses"))
            out.append(
                f"{front_face(seat.get('deck'))}: {seat.get('wins', 0)} "
                f"{'win' if seat.get('wins', 0) == 1 else 'wins'}, "
                f"{_pct(seat.get('win_rate'))}{ci}." + (f" Lost by: {lost}." if lost else "")
            )
        if res.get("draws"):
            slow = (
                f", {res['stopped_slow']} of them stopped at the time limit"
                if res.get("stopped_slow")
                else ""
            )
            out.append(f"Draws: {res['draws']}{slow}.")
        if res.get("average_game_seconds") is not None:
            median = (
                f", median {res['median_game_seconds']} seconds"
                if res.get("median_game_seconds") is not None
                else ""
            )
            out.append(f"Average game: {res['average_game_seconds']} seconds{median}.")
        if res.get("median_turn") is not None:
            span = res.get("turns_range") if isinstance(res.get("turns_range"), list) else []
            out.append(
                f"Median game length: turn {_turn(res['median_turn'])}"
                + (f" (from turn {span[0]} to {span[1]})" if len(span) == 2 else "")
                + "."
            )
    # Why these opponents (forge.pick_opponents): the deck's bracket, where it came from, and
    # each precon's bracket, or the fallback to the newest precons.
    choice = f.get("opponent_choice") if isinstance(f.get("opponent_choice"), dict) else {}
    if choice.get("note"):
        rated = choice.get("opponent_brackets") if isinstance(choice.get("opponent_brackets"), dict) else {}
        seated = ", ".join(f"{front_face(n)} (bracket {b})" for n, b in rated.items())
        out.append(f"Opponents: {choice['note']}" + (f" Seated: {seated}." if seated else ""))
    if f.get("seed") is not None:
        # The seed is kept for the record only, never as a way to replay the games,
        # and every report says why, the page and the export alike.
        whose = {
            "gateway": " (chosen by the gateway, kept for the record)",
            "request": " (set when this report was asked for, kept for the record)",
        }
        out.append(f"Seed: {f['seed']}{whose.get(str(f.get('seed_source')), ' (kept for the record)')}.")
        out.append(FORGE_DRIFT_NOTE)
    elif f.get("state") in ("done", "running") and f.get("job_id"):
        out.append("Seed: none recorded (this run was started without one).")
    return out


def forge_html(f: Any, *, live: bool = False, report_id: Any = None) -> str:
    """The Forge card: real games against precons (forge.py), or why there are none yet. ``live``
    (the signed-in page, not an export) marks an unfinished run for forge-live.js, which refreshes
    the card until the run ends; the signed-in page draws it as its Forge section
    (report_page.forge_section_html)."""
    if not isinstance(f, dict):
        return ""
    if live:
        from .report_page import forge_section_html

        return forge_section_html(f, live=True, report_id=report_id)
    state = str(f.get("state") or "")
    if state == "skipped":
        return preflight_html(f)
    badge = {
        "done": "",
        "queued": " " + ui.label("Queued", "orange", "clock"),
        "running": " " + ui.label("Running", "orange", "spinner"),
    }
    not_run = " " + ui.label("Not run", "red", "alert")
    stopped = forge_stopped_text(f)
    if stopped:
        # every game played: the notice says the run did not end cleanly, and no label
        not_run = " " + ui.label("Stopped early", "orange", "triangle") if forge_stopped_early(f) else ""
    head = f"<h2>{FORGE_HEADING}{badge.get(state, not_run)}</h2>"
    parts = [
        head,
        "<p class='muted small'>Forge, an open-source rules engine, plays the deck against the "
        "opponent decks below, with combat, the stack and every player's interaction, all piloted by "
        "Forge's AI. Treat the result as a test of the deck against these opponents, "
        "not a prediction for your table.</p>",
    ]
    pending = state in ("queued", "running")
    if f.get("more_note"):
        parts.append(f"<p class='notice warn'>{_esc(MORE_DID_NOT_START + str(f['more_note']))}</p>")
    if state != "done":
        msg = stopped or f.get("error") or FORGE_STATE_TEXT.get(_forge_key(f), "")
        if msg and pending:
            msg += (
                " This section updates by itself when the games finish."
                if live
                else " See the gateway for the result."
            )
        if msg:
            parts.append(
                f"<p class='notice{' warn' if state not in ('queued', 'running') else ''}'>{_esc(msg)}</p>"
            )
    elif stopped:  # done, with games Forge gave no result for
        parts.append(f"<p class='notice warn'>{_esc(stopped)}</p>")
    parts.append(forge_results_html(f))
    lines = forge_lines(f, results=False)
    if lines:
        parts.append("<ul class='sumlines'>" + "".join(f"<li>{_esc(ln)}</li>" for ln in lines) + "</ul>")
    if f.get("not_played"):
        parts.append(
            f"<div class='honesty'><h3>Cards Forge left out <small>{len(f['not_played'])}</small></h3>"
            "<p class='muted small'>Not counted above.</p>"
            # one card per capsule, as the solo test's groups, never a comma-joined line
            + _names([{"name": n} for n in f["not_played"]])
            + "</div>"
        )
    ahead = f.get("waiting_for") if isinstance(f.get("waiting_for"), dict) else None
    if live and pending and ahead and ahead.get("report_id"):
        parts.append(
            f"<p class='small'><a href='/history/reports/{_esc(ahead['report_id'])}'>Open the report "
            "it is waiting for</a></p>"
        )
    # A run seated with another report's opponents links that report (the live page only;
    # an export has no gateway pages to link to).
    choice = f.get("opponent_choice") if isinstance(f.get("opponent_choice"), dict) else {}
    pair = choice.get("shared_with") or f.get("shared_with")
    if live and isinstance(pair, dict) and isinstance(pair.get("report_id"), str):
        name = str(pair.get("deck_name") or "the other deck")
        parts.append(
            f"<p class='small'><a href='/history/reports/{_esc(pair['report_id'])}'>Open {_esc(name)}'s "
            "report, which met the same opponents</a></p>"
        )
    # the report's id lets forge-live.js ask the JSON status route (api.py) for this card alone
    rid = f" data-report-id='{_esc(report_id)}'" if isinstance(report_id, str) and report_id else ""
    attrs = f" data-forge-live aria-live='polite'{rid}" if live and pending else ""
    return f"<div class='card forge'{attrs}>" + "".join(parts) + "</div>"


# A run that ended early but played some games (one group failed, the time limit, a cancel, or the
# gateway losing track of it): the card reports what did play, never "not run".
FORGE_STOPPED_WHY = {
    "failed": "because the rest of the games failed",
    "timeout": "because the run reached its time limit",
    "cancelled": "because the run was stopped",
}


def _forge_stop(f: dict[str, Any]) -> tuple[int, int | None] | None:
    """(games played, games asked for or None) for a run that ended without "done" after playing
    some games, else None."""
    if str(f.get("state") or "") not in (*FORGE_STOPPED_WHY, "lost"):
        return None
    result = f.get("result") if isinstance(f.get("result"), dict) else {}
    played = result.get("games")
    if not isinstance(played, int) or isinstance(played, bool) or played <= 0:
        return None
    total = f.get("games_requested") or result.get("games_requested")
    return played, total if isinstance(total, int) and total >= played else None


# The Forge solo test (reports._start_solo): the deck alone on Forge, by the full rules.
FORGE_SOLO_HEADING = "Forge solo test (full rules, opponents who do nothing)"
SOLO_STATE_TEXT = {
    "queued": "Waiting for Forge.",
    "running": "Games are going now.",
    "failed": "The Forge solo test could not run.",
    "timeout": "The Forge solo test ran out of time before finishing.",
    "cancelled": "The Forge solo test was stopped.",
    "lost": "Forge lost this solo test.",
    "skipped": "No Forge solo test for this report.",
}


def _per_turn_text(values: Any) -> str:
    nums = [v for v in values if isinstance(v, (int, float))] if isinstance(values, list) else []
    return ", ".join(f"{v:g}" for v in nums)


def _turn_text(v: Any) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) else "–"


def forge_solo_lines(f: dict[str, Any]) -> list[str]:
    """A report's Forge solo test in short lines: its state while it isn't done, then its numbers
    and the cards Forge could not play."""
    lines: list[str] = []
    state = str(f.get("state") or "")
    if state != "done":
        lines.append(str(f.get("error") or SOLO_STATE_TEXT.get(state, "")))
    r = f.get("result") if isinstance(f.get("result"), dict) else {}
    games, until = r.get("games"), r.get("until_turn")
    if isinstance(games, int) and games > 0:
        lines.append(f"Games: {games}, each counted up to your turn {until}")
        rate = r.get("won_rate_95") or [None, None]
        ci = _ci_text({"lo": rate[0], "hi": rate[1]}) if len(rate) == 2 else ""
        lines.append(
            f"Won by turn {until}: {r.get('won', 0)} of {games} ({_pct(r.get('won_rate'))}"
            + (f", 95% interval {ci}" if ci else "")
            + ")"
        )
        if r.get("median_won_turn") is not None:
            low, high = (r.get("won_turn_range") or [None, None])[:2]
            lines.append(f"Median winning turn: {_turn_text(r['median_won_turn'])} (turns {low} to {high})")
        if r.get("median_commander_turn") is not None:
            lines.append(f"Commander cast (median turn): {_turn_text(r['median_commander_turn'])}")
        if r.get("median_first_out_turn") is not None:
            lines.append(f"First opponent out (median turn): {_turn_text(r['median_first_out_turn'])}")
        lines.append(f"Mulligans: {r.get('mulligans', 0)} of {games} {'game' if games == 1 else 'games'}")
        for key, label in (
            ("lands_by_turn", "Lands played"),
            ("casts_by_turn", "Spells cast"),
            ("damage_by_turn", "Damage dealt"),
        ):
            if _per_turn_text(r.get(key)):
                lines.append(f"{label} each turn (average, from turn 1): {_per_turn_text(r.get(key))}")
    unfinished = r.get("unfinished")
    if isinstance(unfinished, int) and unfinished > 0:
        lines.append(
            f"Left out: {unfinished} {'game' if unfinished == 1 else 'games'} that Forge's time limit "
            f"stopped before turn {until} or a win."
        )
    if f.get("not_played"):
        lines.append(NOT_PLAYED_LEAD + ", ".join(str(n) for n in f["not_played"]))
    return [ln for ln in lines if ln]


NOT_PLAYED_LEAD = "Cards Forge could not play: "


def forge_stopped_text(f: dict[str, Any]) -> str:
    """The sentence for a run that ended without "done" after playing some games, or that ended
    "done" with games Forge gave no result for, else ""."""
    stop = _forge_stop(f)
    missing = f.get("no_result_games")
    if stop is None and f.get("state") == "done" and isinstance(missing, list) and missing:
        total = f.get("games_requested")
        played = (f.get("result") or {}).get("games") if isinstance(f.get("result"), dict) else None
        named = ", ".join(str(g) for g in missing[:-1]) + (" and " if len(missing) > 1 else "")
        named += str(missing[-1])
        which = f"game {named}" if len(missing) == 1 else f"games {named}"
        did = "the one game that did" if played == 1 else f"the {played} games that did"
        return (
            f"Forge finished, but {which} of the {total} gave no result, so the results below count "
            f"only {did}."
        )
    if stop is None:
        return ""
    played, total = stop
    games = "game" if played == 1 else "games"
    those = "that one game" if played == 1 else f"those {played} games"
    of = f"{played} of {total} games" if total is not None else f"{played} {games}"
    if total is not None and played >= total:
        # every game asked for played, then one group still ended badly
        text = (
            "Forge played the one game asked for, but the run did not end cleanly. "
            "The results below count it."
            if played == 1
            else f"Forge played all {played} {games}, but the run did not end cleanly. "
            f"The results below count all {played}."
        )
    elif f.get("state") == "lost":
        # a lost run keeps what the last check saw; Forge may have played on
        text = f"The gateway lost track of this run after {of}. The results below count only {those}."
    else:
        counted = "that one game" if played == 1 else f"the {played} games played"
        mine = f.get("stopped_by") == "member"
        why = "because you stopped the test" if mine else FORGE_STOPPED_WHY[str(f["state"])]
        text = f"Forge stopped after {of}, {why}. The results below count only {counted}."
        if mine:
            return text
    error = str(f.get("error") or "")
    return f"{text} {error}" if error else text


def forge_stopped_early(f: dict[str, Any]) -> bool:
    """Whether the card carries the "stopped early" badge: some games played, but not all."""
    stop = _forge_stop(f)
    return stop is not None and (stop[1] is None or stop[0] < stop[1])


def _forge_key(f: dict[str, Any]) -> str:
    if f.get("engine_busy"):
        return "busy"
    if f.get("starting") and not f.get("job_id"):
        return "starting"
    return "waiting" if f.get("waiting") else str(f.get("state"))


def preflight_html(f: dict[str, Any] | None) -> str:
    """The card in Forge's place when a report has no rules-engine games: Forge off on this
    gateway (``f`` None) or left out of this report (a "skipped" section, with its reason)."""
    if f is None:
        why = (
            "Forge, the rules engine, was not set up on this gateway, or not asked for, when this report ran."
        )
        warn = ""
    else:
        why = str(f.get("note") or "")
        warn = str(f.get("error") or "")
    body = (
        f"<p class='muted small'>{_esc(why)} The report holds the deck statistics and, when the research "
        "service ran, the solo test and the validation.</p>"
        if why
        else ""
    )
    if warn:
        body += f"<p class='notice warn'>{_esc(warn)}</p>"
    return f"<div class='card forge preflight'><h2>{PREFLIGHT_ONLY}</h2>{body}</div>"


def engine_html(r: dict[str, Any], *, live: bool = False) -> str:
    """The Forge card of a report, or the preflight-only card when it has no Forge games."""
    f = r.get("forge")
    if not isinstance(f, dict):
        return preflight_html(None)
    return forge_html(f, live=live, report_id=r.get("report_id"))


def status_inner(status: Any) -> str:
    """The badge and words inside the head's status (``#rep-status``), or '' for no status."""
    if not isinstance(status, str) or status not in STATUS_TEXT:
        return ""
    from .reports_page import status_label

    return (
        f"{status_label(status)} "
        f"<span class='muted small'>{_esc(STATUS_TEXT[status].partition(': ')[2])}</span>"
    )


def status_html(status: Any) -> str:
    inner = status_inner(status)
    return f"<dt>Status</dt><dd id='rep-status'>{inner}</dd>" if inner else ""


def _live_forge_html(r: dict[str, Any]) -> str:
    from .report_page import forge_section_html

    return forge_section_html(r.get("forge"), live=True, report_id=r.get("report_id"))


def _live_status_html(status: Any, research: Any = None) -> str:
    from .report_page import status_label_html

    return status_label_html(status, research)


def forge_status(r: dict[str, Any]) -> dict[str, Any]:
    """What the report page's live view needs while the Forge games play: the run's state
    and section, the report's overall status, and the Forge card and the status as the page draws
    them, so forge-live.js swaps them in without fetching the whole page again."""
    from .report_page import forge_solo_pending, forge_solo_section_html, progress_html, testing_section_html

    f = r.get("forge") if isinstance(r.get("forge"), dict) else None
    state = str((f or {}).get("state") or "") or None
    fs = r.get("forge_solo") if isinstance(r.get("forge_solo"), dict) else None
    out = {
        "report_id": r.get("report_id"),
        "status": r.get("status"),
        "state": state,
        # the page polls while any part is unfinished: the research service's solo test, the Forge
        # games or the solo test by Forge
        "live": state in ("queued", "running") or forge_solo_pending(fs) or r.get("research") == "running",
        "forge": f,
        "forge_html": _live_forge_html(r),
        "status_html": _live_status_html(r.get("status"), r.get("research")),
        # the quick solo test's section while it runs; once it is done the page is read again whole
        "research": r.get("research"),
        "research_html": testing_section_html(r, live=r.get("research") == "running"),
        # where the test stands (the step, games played, the time so far) and its panel
        "progress": r.get("progress"),
        "progress_html": progress_html(r),
    }
    if fs:
        out["forge_solo"] = fs
        out["forge_solo_html"] = forge_solo_section_html(fs, live=True, report_id=r.get("report_id"))
    return out


def _mark_commanders(g: dict[str, Any], names: list[Any]) -> None:
    """Mark the commanders among the honesty groups' cards: a commander starts in the command zone,
    so it is never drawn, and its row says "commander" instead of "drawn 0%"."""
    cmd = {front_face(n).casefold() for n in names if isinstance(n, str) and n}
    h = g.get("honesty") or {}
    aside = [c for grp in h.get("out_of_scope") or [] for c in grp["cards"]]
    cards = list(h.get("unrecognized") or []) + aside
    for c in cards:
        if isinstance(c, dict) and front_face(c.get("name")).casefold() in cmd:
            c["commander"] = True


def report_sections(r: dict[str, Any]) -> dict[str, Any]:
    """Everything the page, the Markdown and the HTML export share, computed once."""
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    g = parse_goldfish(r.get("goldfish"), deck_size=_int(stats.get("card_count")))
    settings = r.get("settings") if isinstance(r.get("settings"), dict) else {}
    constructed = (g or {}).get("format") == "constructed" or settings.get("mode") == "constructed"
    # The research service's validation is a Commander check (100 cards, a commander): a 60-card
    # deck is not sent to it, and one an older report sent is not shown.
    v = None if constructed else parse_validation(r.get("validation"))
    # the deck's commander as the gateway read it first, then the research service's header
    commander = ((stats.get("commanders") or [None])[0] if stats else None) or (g or {}).get("commander")
    if g:
        _mark_commanders(g, [g.get("commander"), *(stats.get("commanders") or [])])
    return {
        "goldfish": g,
        "validation": v,
        "constructed": constructed,
        "commander": commander,
        "tiles": tiles_for(g) if g else [],
        "charts": charts_for(g) if g else [],
        "honesty": honesty_html(g, forge_full=forge_solo_done(r)) if g else "",
        "unmodeled": ((g or {}).get("honesty") or {}).get("unrecognized") or [],
        "triggers": _triggers_html(g) if g else "",
    }


def report_body_html(
    r: dict[str, Any],
    *,
    stats_html: str = "",
    actions_html: str = "",
    reused: bool = False,
    standalone: bool = False,
    removable: frozenset[str] = frozenset(),
    csrf: str = "",
    report_url: str = "",
) -> str:
    """The report's body. ``stats_html`` is the deck statistics strip (companion.stats_strip)
    and ``actions_html`` the export buttons row. The signed-in page is report_page.report_page_html;
    ``standalone`` (the HTML export) draws the exports' outline (report_markdown's), without
    anything that needs the live site: its only links are the deck on Archidekt and
    ``report_url``, the report's own address."""
    if not standalone:
        from .report_page import report_page_html

        return report_page_html(
            r, stats_html=stats_html, actions_html=actions_html, reused=reused, removable=removable, csrf=csrf
        )
    s = report_sections(r)
    g, v = s["goldfish"], s["validation"]
    meta = "".join(
        f"<dt>{_esc(label)}</dt><dd>"
        + (f"<a href='{_esc(href)}'>{_esc(text)}</a>" if href else _esc(text))
        + "</dd>"
        for label, text, href in export_meta(r, s, report_url)
        if label != "Status"
    ) + status_html(r.get("status"))
    head = (
        "<div class='card report-head'>"
        f"<h1>{_esc(r.get('deck_name') or r.get('deck_id'))}</h1>"
        f"<dl class='meta'>{meta}</dl></div>"
    )
    summary = export_summary(r, s)
    body = head
    if summary:
        body += (
            "<div class='card'><h2>Summary</h2><ul class='sumlines'>"
            + "".join(f"<li>{_esc(ln)}</li>" for ln in summary)
            + "</ul></div>"
        )
    if g is None and v is None and not s["constructed"]:
        body += (
            f"<div class='card'><h2>{_esc(solo_heading(g))}</h2><p class='muted'>The research service "
            "was not configured when this report ran, so there is no solo test and no validation: only "
            "the deck statistics below.</p></div>"
        )
    elif g is None:
        body += (
            f"<div class='card'><h2>{_esc(solo_heading(g))}</h2>"
            "<p class='muted'>The solo test did not run for this report.</p></div>"
        )
    elif g.get("message") and not g.get("metrics"):
        body += (
            f"<div class='card'><h2>{_esc(solo_heading(g))} {ui.label('Not run', 'red', 'alert')}</h2>"
            f"<p class='notice warn'>{_esc(g['message'])}</p></div>"
        )
    else:
        warn = "".join(f"<p class='notice warn'>{_esc(w)}</p>" for w in g.get("warnings") or [])
        tiles = "".join(_tile(t) for t in s["tiles"])
        charts = "".join(
            f"<div class='chart'><h3>{_esc(t)}</h3><p class='muted small'>{_esc(b)}</p>{svg}</div>"
            for t, b, svg in s["charts"]
        )
        own = ""
        if g.get("summary"):
            own = (
                "<details class='disclosure'><summary class='fold-btn'>The solo test's own summary</summary>"
                "<ul class='sumlines'>"
                + "".join(f"<li>{_esc(plain_words(ln))}</li>" for ln in g["summary"])
                + "</ul></details>"
            )
        body += (
            f"<div class='card'><h2>{_esc(solo_heading(g))}</h2>"
            "<p class='muted small'>Each solo test game is played alone, with no opponent to interact: "
            "the deck draws, plays lands, casts what it can and attacks. The numbers say how fast the "
            "deck does its own thing, not how it fares against interaction, so they usually look faster "
            "than the deck plays at a table.</p>"
            + warn
            + (f"<div class='tiles wide'>{tiles}</div>" if tiles else "")
            + (f"<div class='charts'>{charts}</div>" if charts else "")
            + s["triggers"]
            + kept_models_html(
                kept_models(r), removable=frozenset(), csrf="", report_id=str(r.get("report_id") or "")
            )
            + own
            + "</div>"
        )
    body += engine_html(r)
    solo = r.get("forge_solo") if isinstance(r.get("forge_solo"), dict) else None
    if solo and forge_solo_lines(solo):
        items = ""
        for ln in forge_solo_lines(solo):
            if ln.startswith(NOT_PLAYED_LEAD) and solo.get("not_played"):
                # a capsule per card, never a comma-joined line
                left_out = _names([{"name": n} for n in solo["not_played"]])
                items += f"<li>{_esc(NOT_PLAYED_LEAD.rstrip())}{left_out}</li>"
            else:
                items += f"<li>{_esc(ln)}</li>"
        body += (
            f"<div class='card'><h2>{_esc(FORGE_SOLO_HEADING)}</h2><ul class='sumlines'>{items}</ul></div>"
        )
    if g and s["honesty"]:
        body += (
            f"<div class='card honesty'><h2>{MODEL_HEADING}</h2>"
            "<p class='muted small'>Read the numbers above with this in mind: the more of the deck sits "
            "here, the less the solo test says about it.</p>" + s["honesty"] + "</div>"
        )
    if s["constructed"]:
        body += (
            f"<div class='card'><h2>Validation</h2><p class='muted'>{_esc(CONSTRUCTED_VALIDATION)}</p></div>"
        )
    elif v is not None:
        groups = "".join(
            (f"<h3>{_esc(grp['heading'])}</h3>" if grp["heading"] else "")
            + "<ul class='vlines'>"
            + "".join(
                f"<li>{_esc(item['text'])}"
                + (
                    "<ul>" + "".join(f"<li>{_esc(sub)}</li>" for sub in item["sub"]) + "</ul>"
                    if item["sub"]
                    else ""
                )
                + "</li>"
                for item in grp["items"]
            )
            + "</ul>"
            for grp in _validation_groups(v)
        )
        lead = f"<p class='b'>{_esc(_validation_lead(v))}</p>" if _validation_lead(v) else ""
        body += (
            f"<div class='card'><h2>Validation {_validation_badge(v)}</h2>"
            + (lead + groups or "<p class='muted'>No details.</p>")
            + "</div>"
        )
    elif g is not None:
        body += f"<div class='card'><h2>Validation</h2>{validation_html(None)}</div>"
    if stats_html:
        body += f"<div class='card'><h2>Deck statistics</h2>{stats_html}</div>"
    if paired_lines(r.get("paired")):
        body += (
            f"<div class='card'><h2>{_esc(PAIRED_HEADING)}</h2><ul class='sumlines'>"
            + "".join(f"<li>{_esc(ln)}</li>" for ln in paired_lines(r.get("paired")))
            + "</ul></div>"
        )
    if r.get("tested_list"):
        body += (
            f"<details class='card disclosure'><summary class='fold-btn'>{TESTED_HEADING}</summary>"
            f"<pre>{_esc(r['tested_list'])}</pre></details>"
        )
    raw = ""
    if g and g.get("raw"):
        raw += f"<h3>Solo test output</h3><pre>{_esc(g['raw'])}</pre>"
    if v and v.get("raw"):
        raw += f"<h3>Validation output</h3><pre>{_esc(v['raw'])}</pre>"
    if raw:
        body += (
            f"<details class='card raw disclosure'><summary class='fold-btn'>{RAW_HEADING}</summary>"
            + raw
            + "</details>"
        )
    return f"<div class='report'>{body}</div>"


# -- exports -----------------------------------------------------------------------
# Both downloads follow one outline: the title, what was tested (a table), Summary, the solo
# test, Forge, what the test leaves out, Validation, Deck statistics, and the research service's
# raw output last (a fold in the HTML file, a link to the report in the Markdown).
RAW_HEADING = "Research service output"


def export_meta(r: dict[str, Any], s: dict[str, Any], report_url: str = "") -> list[tuple[str, str, str]]:
    """The table at the head of an export: ``(label, text, link)`` rows, link "" for none."""
    g = s["goldfish"]
    rows: list[tuple[str, str, str]] = []
    name = str(r.get("deck_name") or r.get("deck_id") or "")
    if is_digits(str(r.get("deck_id") or "")):
        rows.append(("Deck", name, f"https://archidekt.com/decks/{r.get('deck_id')}"))
    source = r.get("source") if isinstance(r.get("source"), dict) else None
    if source and source.get("label"):
        # a pasted list, a proposal or a comparison: named for what it is
        rows.append(("Source", str(source["label"]), ""))
    if s["commander"]:
        rows.append(("Commander", front_face(s["commander"]), ""))
    rows.append(("Run", time_text(r.get("taken_at")), ""))
    if r.get("status") in STATUS_TEXT:
        status = STATUS_TEXT[r["status"]]
        rows.append(("Status", f"{status[:1].upper()}{status[1:]}", ""))
    if g and g.get("games"):
        extra = f", through turn {g['until_turn']}" if g.get("until_turn") else ""
        rows.append(("Games", f"{g['games']}{extra}", ""))
    if report_url:
        rows.append(("Report", "Open the report", report_url))
    return rows


# -- what the test kept and how it compares (owner decision C7) ---------------------------------------
# Forge games lead the report only once their 95% interval is at most this wide (30 points): before
# that a win rate of a few games says little, and the solo test leads.
FORGE_ENOUGH_WIDTH = 0.30
TOO_FEW_TEXT = "Too few games to tell yet"


def forge_enough(f: Any) -> bool:
    """Whether a report's Forge games are enough to lead it: some games, and a 95% interval for the
    member's deck at most FORGE_ENOUGH_WIDTH wide."""
    res = f.get("result") if isinstance(f, dict) and isinstance(f.get("result"), dict) else {}
    seats = [x for x in res.get("seats") or [] if isinstance(x, dict)]
    if not (_int(res.get("games")) and seats):
        return False
    low, high = (seats[0].get("win_rate_95") or [None, None])[:2]
    lo, hi = _float(low), _float(high)
    return lo is not None and hi is not None and hi - lo <= FORGE_ENOUGH_WIDTH


def export_summary(r: dict[str, Any], s: dict[str, Any]) -> list[str]:
    """The Summary: one line for each part of the report that has a result."""
    g, v = s["goldfish"], s["validation"]
    out: list[str] = []
    if s["tiles"]:
        out.append(f"{SOLO_NAME} — " + "; ".join(f"{t['label']}: {t['value']}" for t in s["tiles"][:2]) + ".")
    elif g and g.get("message"):
        out.append(f"{SOLO_NAME}: not run.")
    forge = r.get("forge") if isinstance(r.get("forge"), dict) else None
    seats = ((forge or {}).get("result") or {}).get("seats") or []
    games = ((forge or {}).get("result") or {}).get("games")
    if seats and games:
        mine = seats[0]
        wins = mine.get("wins", 0)
        out.append(
            f"Forge games: {front_face(mine.get('deck'))} won {wins} of {games} "
            f"({_pct(_float(mine.get('win_rate')))})." + ("" if forge_enough(forge) else f" {TOO_FEW_TEXT}.")
        )
    solo = r.get("forge_solo") if isinstance(r.get("forge_solo"), dict) else None
    res = (solo or {}).get("result") if isinstance((solo or {}).get("result"), dict) else {}
    if res.get("games"):
        out.append(
            f"Forge solo test: won by turn {res.get('until_turn')} in {res.get('won', 0)} of "
            f"{res['games']} games ({_pct(_float(res.get('won_rate')))})."
        )
    paired = ab_verdict(ab_deltas(r.get("paired")))
    if paired:
        out.append(f"Against the deck now: {paired}")
    if s["constructed"]:
        out.append("Validation: not checked (a constructed deck).")
    elif v is not None:
        word = {"passed": "passed", "issues": "issues found", "failed": "not run"}.get(v["verdict"] or "")
        out.append(f"Validation: {word or 'checked'}.")
    return out


def _md_cell(text: str) -> str:
    return " ".join(str(text).replace("|", "\\|").split())


def _validation_groups(v: dict[str, Any]) -> list[dict[str, Any]]:
    """Validation's sections for the exports, without a lead line that only repeats the verdict
    ("Validation: ISSUES FOUND")."""
    return v.get("groups") or [{"heading": "", "items": [{"text": ln, "sub": []} for ln in v["lines"]]}]


def _validation_lead(v: dict[str, Any]) -> str:
    head = v.get("headline") or ""
    return "" if head.casefold().startswith("validation") else head


def report_markdown(r: dict[str, Any], *, report_url: str = "") -> str:
    """The report as Markdown, in the exports' outline (above). The research service's raw
    output is not copied in: the last section links to the report, where it is kept."""
    s = report_sections(r)
    g, v = s["goldfish"], s["validation"]
    stats = r.get("stats") if isinstance(r.get("stats"), dict) else {}
    lines = [f"# Deck report: {r.get('deck_name') or r.get('deck_id')}", "", "| | |", "|---|---|"]
    for label, text, href in export_meta(r, s, report_url):
        cell = f"[{_md_cell(text)}]({href})" if href else _md_cell(text)
        lines.append(f"| {label} | {cell} |")
    lines.append("")
    summary = export_summary(r, s)
    if summary:
        lines += ["## Summary", "", *[f"- {ln}" for ln in summary], ""]
    if s["tiles"]:
        lines += [f"## {solo_heading(g)}", ""]
        for t in s["tiles"]:
            ci = f" (95% interval {_ci_text(t['rate'])})" if t.get("rate") and _ci_text(t["rate"]) else ""
            note = f" — {t['note']}" if t.get("note") else ""
            lines.append(f"- {t['label']}: {t['value']}{ci}{note}")
        lines.append("")
    elif g and g.get("message"):
        lines += [f"## {solo_heading(g)}", "", g["message"], ""]
    if kept_models(r):
        used = sorted(kept_models(r), key=lambda u: u["name"].casefold())
        lines += [f"**{KEPT_HEADING}:**", ""]
        lines += [f"- {front_face(u['name'])}" + (f" ({_kept_who(u)})" if _kept_who(u) else "") for u in used]
        lines.append("")
    forge = r.get("forge") if isinstance(r.get("forge"), dict) else None
    if forge is None or forge.get("state") == "skipped":
        why = (
            "Forge, the rules engine, was not set up on this gateway, or not asked for, when this report ran."
            if forge is None
            else " ".join(str(x) for x in (forge.get("note"), forge.get("error")) if x)
        )
        lines += [f"## {PREFLIGHT_ONLY}", "", why or "No Forge games for this report.", ""]
    elif forge:
        lines += [f"## {FORGE_HEADING}", ""]
        if forge.get("state") != "done":
            text = (
                forge_stopped_text(forge) or forge.get("error") or FORGE_STATE_TEXT.get(_forge_key(forge), "")
            )
            lines += [str(text), ""]
        elif forge_stopped_text(forge):
            lines += [forge_stopped_text(forge), ""]
        lines += [f"- {ln}" for ln in forge_lines(forge)]
        if forge.get("not_played"):
            lines.append("- Cards Forge could not play:")
            lines += [f"  - {front_face(n)}" for n in forge["not_played"]]
        lines.append("")
    solo = r.get("forge_solo") if isinstance(r.get("forge_solo"), dict) else None
    if solo and forge_solo_lines(solo):  # a heading with nothing under it is left out
        lines += [f"## {FORGE_SOLO_HEADING}", ""]
        for ln in forge_solo_lines(solo):
            if ln.startswith(NOT_PLAYED_LEAD) and solo.get("not_played"):
                # one card per line, so a name with a comma in it is never read as two
                lines.append(f"- {NOT_PLAYED_LEAD.rstrip()}")
                lines += [f"  - {front_face(n)}" for n in solo["not_played"]]
            else:
                lines.append(f"- {ln}")
        lines.append("")
    if g:
        h = g["honesty"]
        size = g.get("deck_size")
        approx = [a for a in h.get("approximations") or [] if a.get("cards")]
        if h["unrecognized"] or h["out_of_scope"] or h["low_impact"] or approx:
            lines += [f"## {MODEL_HEADING}", ""]
            if (h["unrecognized"] or h["out_of_scope"]) and coverage_text(g):
                lines += [coverage_text(g), ""]
        # each group is its own paragraphs: its count in bold, what it means, then its cards
        # one card per line in every group: a name with a comma in it ("Ajani, Caller of the
        # Pride") is never mistaken for two
        if h["unrecognized"]:
            lines += [f"**{UNMODELED_HEADING}: {_share(_copies(h['unrecognized']), size)}.**", ""]
            lines += [UNMODELED_TEXT, ""]
            lines += [f"- {_md_name(c)}" for c in h["unrecognized"]]
            lines.append("")
        if h["out_of_scope"]:
            total = _copies([c for grp in h["out_of_scope"] for c in grp["cards"]])
            lines += [f"**{OUT_OF_SCOPE_HEADING}: {_share(total, size)}.**", ""]
            lines += [OUT_OF_SCOPE_TEXT, ""]
            for grp in h["out_of_scope"]:
                lines.append(f"- {grp['label']}:")
                lines += [f"  - {_md_name(c)}" for c in grp["cards"]]
            lines.append("")
        if h["low_impact"]:
            lines += [f"**{LOW_IMPACT_HEADING}: {_share(len(h['low_impact']), size)}.**", ""]
            lines += [LOW_IMPACT_TEXT, ""]
            lines += [f"- {front_face(n)}" for n in h["low_impact"]]
            lines.append("")
        if approx:
            lines += [f"**{APPROX_HEADING}: {len(approx)}.**", "", APPROX_TEXT, ""]
            # each shortcut's names are the research service's own comma-joined line
            lines += [
                f"- {a['label']} ({_push(a)[0]}): {a['cards']}" + (f". {_push(a)[1]}" if _push(a)[1] else "")
                for a in _by_push(approx)
            ]
            lines.append("")
    if s["constructed"]:
        lines += ["## Validation", "", CONSTRUCTED_VALIDATION, ""]
    elif v is not None:
        verdict = {"passed": "passed", "issues": "issues found", "failed": "not run"}.get(
            v["verdict"] or "", ""
        )
        lines += ["## Validation" + (f": {verdict}" if verdict else ""), ""]
        if _validation_lead(v):
            lines += [_validation_lead(v), ""]
        for grp in _validation_groups(v):
            if grp["heading"]:
                lines += [f"### {grp['heading']}", ""]
            for item in grp["items"]:
                lines.append(f"- {item['text']}")
                lines += [f"  - {sub}" for sub in item["sub"]]
            lines.append("")
    if stats:
        lines += ["## Deck statistics", ""]
        for key, label in (
            ("card_count", "Cards"),
            ("land_count", "Lands"),
            ("average_mana_value", "Average mana value"),
        ):
            if stats.get(key) is not None:
                lines.append(f"- {label}: {stats[key]}")
        price = _float(stats.get("price_total"))
        if price:  # 0 is a deck with no prices read, not a free deck
            lines.append(f"- Price: ${price:,.2f}")
        curve = stats.get("mana_curve")
        if isinstance(curve, dict) and curve:
            lines.append("- Mana curve: " + ", ".join(f"{k}: {val}" for k, val in curve.items()))
        lines.append("")
    ab = r.get("comparison") if isinstance(r.get("comparison"), dict) else None
    if ab and ab.get("text"):
        lines += ["## Comparison", "", *_md_fenced(plain_words(str(ab["text"]))), ""]
    lines += _md_paired(r.get("paired"))
    if r.get("tested_list"):
        lines += [f"## {TESTED_HEADING}", "", *_md_fenced(str(r["tested_list"])), ""]
    if (g and g.get("raw")) or (v and v.get("raw")):
        where = f": {report_url}" if report_url else " under History."
        lines += [
            f"## {RAW_HEADING}",
            "",
            f"The research service's own output is kept with the report{where}",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


TESTED_HEADING = "Tested list"
PAIRED_HEADING = "Against the deck now: paired solo test"


def paired_lines(block: Any) -> list[str]:
    """A proposal's paired test as plain lines: the verdict, then one line per number."""
    rows = ab_deltas(block)
    if not rows:
        return []
    out = [ab_verdict(rows)] if ab_verdict(rows) else []
    for x in rows:
        clear = {True: " (clear difference)", False: " (could be chance)"}.get(x["clear"], "")
        out.append(f"{x['label']}: {x['words']}{clear}")
    return out


def _md_paired(block: Any) -> list[str]:
    lines = paired_lines(block)
    if not lines:
        return []
    return [
        f"## {PAIRED_HEADING}",
        "",
        "The deck after the change against the deck as it was, game for game under the same seeds.",
        "",
        *[f"- {ln}" for ln in lines],
        "",
    ]


def _md_fenced(text: str) -> list[str]:
    """``text`` as a fenced block, its fence longer than any run of backticks inside it."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(4, longest + 1)
    return [f"{fence}text", text.rstrip("\n"), fence]


# The HTML export's own page styles. Its colours are the site's (export_css() puts the theme's
# light and dark sets in front, following the reader's system setting), and so are its labels.
EXPORT_CSS = """
*{box-sizing:border-box}
html{font-size:14px;-webkit-text-size-adjust:100%;line-height:1.15;
  font-family:Lato,"Helvetica Neue",Arial,Helvetica,sans-serif}
body{margin:0;padding:min(1rem, 4vw);background:var(--bg);color:var(--text);font-size:1rem;line-height:1.35}
.report{max-width:52rem;margin:0 auto;overflow-wrap:break-word}
/* words for screen readers only (a table's caption, the copy box's label), as the site's: without
   it the file showed the results table's caption as text, one word a line (polish AI3) */
.sr-only{position:absolute;width:1px;height:1px;min-height:0;padding:0;margin:-1px;overflow:hidden;
  clip:rect(0,0,0,0);white-space:nowrap;border:0}
/* a link (the deck on Archidekt, the report on the gateway) is the text's own colour with a quiet
   underline, as the site's pages: never bare blue text */
a{color:var(--text);text-decoration:underline;text-decoration-color:var(--text-muted);text-underline-offset:.18em}
a:hover{color:var(--orange-text);text-decoration-color:currentColor}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
svg.i{width:1em;height:1em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;
  stroke-linejoin:round;vertical-align:-.15em;flex:none}
/* the big headings keep their size until the text is large for the window, then come down towards
   the body's size, so a long word ("opponents") keeps its line at 320 px and 200% (polish AI2), but
   never below the next level: h1 1.3, h2 1.2, h3 1.1 and h4 1 times the text at the least (AK1) */
h1{font-size:min(2rem, max(1.3rem, 10vw));margin:.25rem 0 .75rem;overflow-wrap:break-word}
h2{font-size:min(1.5rem, max(1.2rem, 7.5vw));margin:0 0 .6rem}
h3{font-size:1.1rem;margin:.75rem 0 .4rem} h4{font-size:1rem;margin:.6rem 0 .2rem} p{margin:.5rem 0}
h3 small,h4 small{font-weight:400;color:var(--text-muted);font-size:.86rem;margin-left:.4rem}
.muted{color:var(--text-muted)} .small{font-size:.86rem} .b{font-weight:700}
/* a price nobody knows: the site's muted word, normal weight, between the label and a value */
.tile b .unpriced{font-weight:400;font-size:1rem}
.card{background:var(--surface);border:1px solid var(--card-border);border-radius:var(--radius-panel);
  padding:min(1rem, 4vw);margin:0 0 1rem;min-width:0}
/* the page's, a card's and a list's indents are capped by the window's width, not the text's size:
   at 320 px with 200% text they left a list's words about 150 px and broke "Commander" (polish AI2) */
ul,ol{padding-left:min(1.25rem, 6vw)}
.card > :first-child{margin-top:0} .card > :last-child{margin-bottom:0}
.meta{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.3rem 1rem;margin:0 0 1rem;
  font-size:.93rem}
.meta dt{color:var(--text-muted);font-weight:700} .meta dd{margin:0;overflow-wrap:break-word}
h2 .ui-lbl{margin-left:.35rem}
.notice{border:1px solid var(--card-border);border-left:4px solid var(--text-muted);background:var(--surface);
  border-radius:var(--radius-panel);padding:.7rem .9rem;margin:0 0 1rem;font-weight:700}
.notice.warn{border-left-color:var(--orange);background:var(--orange-tint);color:var(--orange-text)}
pre{font-size:.86rem;line-height:1.5;background:var(--bg);border:1px solid var(--border-soft);
  border-radius:var(--radius);padding:.75rem .9rem;overflow:auto;white-space:pre-wrap;
    overflow-wrap:break-word}
/* a fold is the site's grey capsule with its chevron (theme.py .disc, summary.fold-btn) */
details > summary{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:8px;
  max-width:100%;min-height:var(--ctl);margin:0 0 0 -4px;padding:6px 14px;border:4px solid transparent;
  border-radius:22px;background:var(--surface-2) padding-box;color:var(--text);font-weight:600;
  font-size:.9rem;line-height:1.2}
details > summary::-webkit-details-marker{display:none}
details > summary::after{content:"";flex:none;width:max(6px, .36em);height:max(6px, .36em);margin-left:auto;
  border:solid currentColor;border-width:0 max(2px, .12em) max(2px, .12em) 0;
  transform:translateY(min(-2px, -.15em)) rotate(45deg)}
details[open] > summary::after{transform:translateY(max(2px, .15em)) rotate(-135deg)}
details > summary:hover{background:var(--surface-3) padding-box}
/* a saved file never updates, so a run that was going when it was saved keeps a still ring */
.ui-spin{display:inline-block;box-sizing:border-box;width:14px;height:14px;flex:none;border-radius:50%;
  border:2px solid currentColor;border-right-color:transparent}
"""

# After the page styles shared with the signed-in page (REPORT_CSS): the site's table headings,
# its capsules for the card names, and room for the tables on a phone.
EXPORT_THEME_CSS = """
.report .forge-results thead th,.report table.trig th{text-transform:uppercase;letter-spacing:.03em;
  font-size:.76rem;font-weight:700;color:var(--text-muted)}
.report .forge-results tr.mine th,.report .forge-results tr.mine td{background:var(--orange-tint)}
.report .names li{border-radius:999px;border-color:var(--control-border);background:transparent;
  padding:.2rem .7rem}
.report .tiles{min-width:0} .report .chart,.report .chart svg{max-width:100%}
/* a phone at large text: the head's rows stack, and a stacked results table keeps to the window */
@media (max-width:480px){ .meta{grid-template-columns:minmax(0,1fr)} .meta dd{margin-bottom:.35rem}
  .meta .ui-lbl{white-space:normal;height:auto;min-height:24px} }
@media (max-width:600px){ .report .forge-results table.stack,.report .forge-results table.stack tbody{
  display:block;width:100%} }
"""


# after the site's disclosure rules: their list indent grew with the text (1.25rem), which at 320 px
# and 200% left a list's words too little room (AI2); and a fold that is a card of the file keeps
# the card's own frame (the fold's rule above it would recolour the card's top edge and take its
# padding and gap)
DISCLOSURE_FILE_RULES = (
    ".disclosure ul{padding-left:min(1.25rem, 6vw)}\n"
    "details.card.disclosure{margin:0 0 1rem;border-top:1px solid var(--card-border);"
    "padding-top:min(1rem, 4vw)}\n"
)


def export_css() -> str:
    """The theme's colour sets (dark, the light one for a light system setting) and its label
    rules, then the export's own page styles: the HTML export follows the site's look."""
    from . import theme

    tokens = theme.CSS[theme.CSS.index(":root{") : theme.CSS.index("*{box-sizing:border-box}")]
    labels = "\n".join(re.findall(r"(?m)^\.ui-lbl[^{]*\{[^}]*\}", theme.UI_CSS))
    # the site's rules for a disclosure's content (its headings, lists, lines, and the fold's
    # rule above it), the same in the file; its list keeps the file's indent, capped by the window
    disclosure = "\n".join(re.findall(r"(?m)^(?:details)?\.disclosure(?: [^{]*)?\{[^}]*\}", theme.CSS))
    return tokens + EXPORT_CSS + labels + "\n" + disclosure + "\n" + DISCLOSURE_FILE_RULES


def report_export_html(
    r: dict[str, Any], *, stats_html: str = "", theme_css: str = "", report_url: str = ""
) -> str:
    """A self-contained HTML file of the report: inline CSS, inline SVG, no scripts, nothing
    fetched. Its links are full addresses: the deck on Archidekt and ``report_url``, the report on
    the gateway. ``theme_css`` is the shared chart/tile CSS (theme.REPORT_SHARED_CSS)."""
    body = report_body_html(r, stats_html=stats_html, standalone=True, report_url=report_url)
    title = _esc(f"Deck report: {r.get('deck_name') or r.get('deck_id')}")
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<meta name='color-scheme' content='light dark'>"
        f"<link rel='icon' href='{ICON_DATA_URL}' type='image/svg+xml'>"
        f"<title>{title}</title><style>{export_css()}{theme_css}{REPORT_CSS}{EXPORT_THEME_CSS}"
        f"{print_css()}</style>"
        "</head>"
        f"<body>{body}</body></html>"
    )


def print_css() -> str:
    """Paper: the theme's light colours whatever the screen's setting, no panel fills, a panel
    kept whole on a page where it fits, links spelled out, and the raw output's fold left out
    (it is on the report's page)."""
    from . import theme

    return (
        "@media print{:root{" + theme._LIGHT.strip() + "}"
        "body{background:#fff;padding:0} .card{background:#fff;break-inside:avoid}"
        ".report{max-width:none} details.raw{display:none}"
        "a[href^='http']::after{content:' (' attr(href) ')';font-size:.86rem;color:var(--text-muted);"
        "overflow-wrap:break-word}}\n"
    )


# Page-only styles (the shared tiles, charts and badges live in theme.py).
REPORT_CSS = """
.report .crumbs{margin:0 0 .25rem} .report h1{margin:.25rem 0 .75rem}
.report h1 a{text-decoration:none;color:inherit}
.report h1 a:hover{color:var(--orange)}
.report .form-actions{margin-top:.75rem} .report .form-actions > *{margin:0}
.report .honesty .group{margin:1rem 0 0;padding-top:.75rem;border-top:1px solid var(--border-soft)}
.report .honesty .group:first-of-type{border-top:0;padding-top:0}
.report .honesty h3 small,.report .honesty h4 small{font-weight:400;color:var(--text-muted);font-size:.86rem;
  margin-left:.4rem}
.report .honesty h4{margin:.75rem 0 .25rem}
.report .names{list-style:none;margin:.25rem 0 0;padding:0;display:flex;flex-wrap:wrap;gap:.35rem}
/* a name keeps its words whole (break-word, not anywhere, which let the flex box squeeze a name beside
   its nowrap share to one word a line, broken: polish AI2); the share goes under it where it has no room */
.report .names li{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:0 .35rem;padding:.2rem .55rem;
  border-radius:3px;background:var(--surface-2);border:1px solid var(--border-soft);font-size:.9rem;
  overflow-wrap:break-word;max-width:100%;box-sizing:border-box}
.report .names li i{font-style:normal;color:var(--text-muted);font-size:.8rem;white-space:nowrap}
.report .approx{grid-template-columns:minmax(10rem,max-content) 1fr} .report .approx dd{font-size:.93rem}
@media (max-width:480px){ .report .approx{grid-template-columns:1fr} }
.report .kept{margin:1rem 0 0;padding-top:.75rem;border-top:1px solid var(--border-soft)}
.report .kept h3 small{font-weight:400;color:var(--text-muted);font-size:.86rem;margin-left:.4rem}
.report .kept .names li{flex-wrap:wrap;align-items:center}
.report .kept .names li i{white-space:normal}
.report .kept .names form{margin:0}
.report .kept .names button{min-height:var(--ctl)}
.report .vlines{margin:.25rem 0 0;padding-left:min(1.25rem, 6vw)}
.report .vlines li{margin:.2rem 0;overflow-wrap:break-word}
.report .sumlines{margin:.5rem 0 0;padding-left:min(1.25rem, 6vw)}
.report .sumlines li{margin:.25rem 0;overflow-wrap:break-word}
.report details.raw{margin-top:1rem} .report details.raw > summary{margin:0}
.report details.raw[open] > summary{margin-bottom:.5rem}
.report table.trig{width:100%;border-collapse:collapse;font-size:.93rem;margin-top:.25rem}
.report table.trig th{text-align:left;font-size:.86rem;color:var(--text-muted);padding:.2rem .25rem}
.report table.trig td{padding:.3rem .25rem;border-top:1px solid var(--surface-2);overflow-wrap:break-word}
.report table.trig td:last-child,.report table.trig th:last-child{text-align:right;
  font-variant-numeric:tabular-nums}
/* Forge's games (forge_results_html): a row per deck at the table, how the games ended, each game */
.report .forge-results{margin:.75rem 0 0}
.report .forge-results .scroll{overflow-x:auto;max-width:100%}
.report .forge-results table{width:100%;border-collapse:collapse;font-size:.93rem}
.report .forge-results th,.report .forge-results td{padding:.35rem .4rem;
  border-top:1px solid var(--border-soft);text-align:left;vertical-align:baseline;overflow-wrap:break-word}
.report .forge-results thead th{border-top:0;font-size:.86rem;color:var(--text-muted);font-weight:600}
.report .forge-results .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.report .forge-results tr.mine th,.report .forge-results tr.mine td{background:var(--surface-2)}
.report .forge-results tbody th{font-weight:600}
.report .forge-results .badge{margin-left:.35rem;vertical-align:baseline}
.report .forge-results .meter{display:inline-block;width:3.5rem;height:6px;margin-right:.4rem;
  border-radius:3px;background:var(--surface-3);overflow:hidden;vertical-align:middle}
.report .forge-results .meter span{display:block;height:100%;background:var(--orange)}
.report .forge-results h3{margin:1rem 0 .4rem}
.report .forge-results .ended{list-style:none;margin:0;padding:0;border:1px solid var(--border-soft);
  border-radius:3px;max-width:32rem}
.report .forge-results .ended li{display:flex;justify-content:space-between;gap:.75rem;padding:.35rem .6rem;
  border-top:1px solid var(--border-soft)}
.report .forge-results .ended li:first-child{border-top:0}
.report .forge-results .ended b{font-variant-numeric:tabular-nums}
.report .forge-results details.games{margin-top:.75rem}

/* phones: each row of a results table becomes a small block, every value with its column's name */
@media (max-width:600px){
  .report .forge-results table.stack thead{position:absolute;width:1px;height:1px;overflow:hidden;
    clip:rect(0 0 0 0);white-space:nowrap}
  .report .forge-results table.stack tr{display:block;padding:.45rem .5rem;
    border-top:1px solid var(--border-soft)}
  /* a stacked cell: its label, then its value beside it or under it when there is no room, both
     from the left as the site's cards are; it was a value pushed right that ran past the card at
     320 px and 200% text ("life to commander damage" cut, polish AI4) */
  .report .forge-results table.stack th,.report .forge-results table.stack td{display:flex;flex-wrap:wrap;
    justify-content:flex-start;align-items:baseline;gap:0 .75rem;border:0;padding:.15rem 0;text-align:left;
    white-space:normal;overflow-wrap:break-word}
  .report .forge-results table.stack tbody th{display:block;font-size:1rem}
  .report .forge-results table.stack td::before{content:attr(data-label);color:var(--text-muted);
    font-size:.86rem;font-weight:400;flex:none}
}
"""

__all__ = [
    "REPORT_CSS",
    "front_face",
    "parse_goldfish",
    "parse_validation",
    "plain_words",
    "report_body_html",
    "report_export_html",
    "report_markdown",
    "report_sections",
    "speed_numbers",
    "svg_columns",
    "svg_lines",
    "tiles_for",
]


# -- comparing tests (owner decision C7) -----------------------------------------------------------
# The numbers a test is compared on with the one before it ("since your last test") and the words
# for their moves: key, label, unit ("turn" or "%") and which way is better (-1: lower).
COMPARED = (
    ("commander_turn", "Commander cast", "turn", -1),
    ("kill_turn", "Lethal damage", "turn", -1),
    ("kill_pct", "Games dealing lethal damage", "%", 1),
    ("mulligan_pct", "Games with a mulligan", "%", -1),
    ("on_curve_pct", "Every land drop through turn 5", "%", 1),
)


def compared_numbers(block: Any) -> dict[str, float | None]:
    """A stored solo test's numbers that COMPARED follows (None when it has none)."""
    g = parse_goldfish(block)
    out: dict[str, float | None] = {k: None for k, *_ in COMPARED}
    if not g or not g["ok"]:
        return out
    m = g.get("metrics") or {}

    def part(key: str) -> dict[str, Any]:
        return m.get(key) if isinstance(m.get(key), dict) else {}

    out["commander_turn"] = _float(part("commander_cast").get("median_among_reached"))
    out["kill_turn"] = _float(part("kill").get("median_among_reached"))
    for key, rate in (
        ("kill_pct", _rate(part("kill").get("reached_pct"))),
        ("mulligan_pct", _rate(part("mulligans").get("pct_mulliganed"))),
        ("on_curve_pct", _rate(part("on_curve").get("pct_all_drops_through_t5"))),
    ):
        out[key] = round(100 * rate["value"], 1) if rate else None
    if isinstance(g.get("until_turn"), int) and g["until_turn"] < 5:
        out["on_curve_pct"] = None  # a shorter run never reached turn 5 (as the tile says)
    return out


def move_words(unit: str, better: int, change: float) -> tuple[str, str]:
    """(the move in words, "better", "worse" or "same") for a change of one COMPARED number."""
    if abs(change) < (0.05 if unit == "turn" else 0.5):
        return "no change", "same"
    good = (change > 0) == (better > 0)
    if unit == "turn":
        n = abs(change)
        size = f"{n:.0f}" if n == int(n) else f"{n:.1f}"
        return f"{size} turn{'' if n == 1 else 's'} {'later' if change > 0 else 'sooner'}", (
            "better" if good else "worse"
        )
    n = abs(change)
    size = f"{n:.0f}" if n == int(n) else f"{n:.1f}"
    return f"{size} point{'' if n == 1 else 's'} {'more' if change > 0 else 'fewer'}", (
        "better" if good else "worse"
    )


def since_rows(now: dict[str, float | None], before: dict[str, float | None]) -> list[dict[str, Any]]:
    """The COMPARED numbers both tests hold: label, value now, value before, the move in words and
    whether it is better, worse or the same."""
    out = []
    for key, label, unit, better in COMPARED:
        a, b = now.get(key), before.get(key)
        if a is None or b is None:
            continue
        words, way = move_words(unit, better, a - b)
        out.append(
            {"key": key, "label": label, "unit": unit, "now": a, "before": b, "words": words, "way": way}
        )
    return out


def _payload(block: dict[str, Any]) -> dict[str, Any] | None:
    """The JSON a research answer carries: its structured data, else its fenced json block."""
    data = block.get("data")
    if isinstance(data, dict):
        return data
    text = block.get("text") if isinstance(block.get("text"), str) else ""
    m = re.search(r"```json\s*(\{.*?\})\s*```", text, re.S)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(1))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


# A paired A/B's delta names, read loosely (the research service names them): pattern, label, unit,
# which way is better (-1: lower; 0: not said).
_AB_NAMES = (
    (r"commander", "Commander cast", "turn", -1),
    (
        r"(kill|lethal).*(pct|rate|reached|share)|(pct|rate|reached|share).*(kill|lethal)",
        "Games dealing lethal damage",
        "%",
        1,
    ),
    (r"kill|lethal", "Lethal damage", "turn", -1),
    (r"mulligan", "Games with a mulligan", "%", -1),
    (r"on_curve|curve", "Every land drop through turn 5", "%", 1),
    (r"damage", "Damage dealt", "", 1),
)


def ab_deltas(block: Any) -> list[dict[str, Any]]:
    """A paired A/B's deltas (deck A minus deck B, game for game) as rows: label, the change, its
    95% interval when given, whether the difference is clear (the interval leaves out zero, or the
    service says it is significant; None when neither is said) and, for a number whose good
    direction is known, whether deck A did better. [] when the answer holds no deltas."""
    if not isinstance(block, dict) or not block.get("ok"):
        return []
    payload = _payload(block) or {}
    deltas = payload.get("deltas")
    if not isinstance(deltas, dict):
        return []
    rows = []
    for key, d in deltas.items():
        if not isinstance(key, str):
            continue
        mean = _float(d.get("mean") if isinstance(d, dict) else d)
        if mean is None:
            continue
        ci = None
        if isinstance(d, dict):
            for name in ("ci95", "ci", "ci_95", "interval"):
                v = d.get(name)
                if isinstance(v, (list, tuple)) and len(v) == 2 and all(_float(x) is not None for x in v):
                    ci = (float(v[0]), float(v[1]))
                    break
        clear = (
            d.get("significant") if isinstance(d, dict) and isinstance(d.get("significant"), bool) else None
        )
        if clear is None and ci is not None:
            clear = ci[0] > 0 or ci[1] < 0
        label, unit, better = key.replace("_", " ").capitalize(), "", 0
        for pattern, name, u, b in _AB_NAMES:
            if re.search(pattern, key, re.I):
                label, unit, better = name, u, b
                break
        scale = 100.0 if unit == "%" and abs(mean) <= 1 and (ci is None or max(map(abs, ci)) <= 1) else 1.0
        change = mean * scale
        if better and unit:
            words, way = move_words(unit, better, change)
        else:
            n = abs(change)
            words = "no change" if n < 0.005 else f"{'+' if change > 0 else '−'}{n:.2f}"
            way = "same" if n < 0.005 else ""
        rows.append(
            {
                "key": key,
                "label": label,
                "change": round(change, 2),
                "ci": [round(ci[0] * scale, 2), round(ci[1] * scale, 2)] if ci else None,
                "clear": clear,
                "words": words,
                "way": way,
            }
        )
    return rows


def ab_verdict(rows: list[dict[str, Any]]) -> str:
    """One line for a paired test's rows: the clear moves, else that no difference was clear."""
    clear = [r for r in rows if r.get("clear") and r.get("way") in ("better", "worse")]
    if clear:
        return "; ".join(f"{r['label']}: {r['words']}" for r in clear[:3]) + "."
    if any(r.get("clear") is False for r in rows):
        return "No clear difference: every change is within what chance alone gives."
    return ""
