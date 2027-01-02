from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .digits import is_digits

COLLECTOR_NUMBER = re.compile(r"[A-Za-z0-9★†Φ-][A-Za-z0-9★†Φ*-]{0,9}")
LINE = re.compile(
    r"^\s*(?:(?P<sb>SB:)\s*)?(?:(?P<qty>\d{1,3})\s*[xX]?\s+)?"
    r"(?P<name>[^(\[\^*]+?(?:\s\([^()]*\))??)"
    r"(?:\s+\((?!Used\))(?P<set>[A-Za-z0-9]{2,6})\)"
    r"(?:\s+(?P<num>[A-Za-z0-9★†Φ-](?:(?!\*[FfEe]\*)[A-Za-z0-9★†Φ*-])*))?)?"
    r"(?:\s*\*(?P<foil>[FfEe])\*)?"
    r"(?:\s+\[(?P<cats>(?:[^\[\]]|\[[^\[\]]*\])*|[^\]]*(?:\]+,(?!\s*\[)[^\]]*)*\]*)\])?"
    r"(?:\s+\^(?P<caret>[^^]*)\^)?(?:\s+#CustomCard)?\s*$"
)
NAME_IN_BRACKETS = re.compile(
    r"(?:(?<=^Hazmat Suit )\(Used\)|(?<=^B\.F\.M\. )\(Big Furry Monster(?:, Right Side)?\)"
    r"|(?<=^Erase )\(Not the Urza['’]s Legacy One\))$",
    re.I,
)
HEADER_WORDS = {
    "commander",
    "commanders",
    "deck",
    "main",
    "mainboard",
    "maindeck",
    "sideboard",
    "maybeboard",
    "companion",
    "lands",
    "creatures",
    "spells",
    "instants",
    "sorceries",
    "artifacts",
    "enchantments",
    "planeswalkers",
    "battles",
    "tokens",
    "considering",
    "main deck",
    "creature",
    "instant",
    "sorcery",
    "artifact",
    "enchantment",
    "planeswalker",
    "land",
    "battle",
}
MAIN_SECTIONS = ("deck", "main", "mainboard", "maindeck", "main deck")
SIDE_ZONES = {"sideboard", "maybeboard", "considering"}
SIDE_CATEGORY = {"sideboard": "Sideboard", "maybeboard": "Maybeboard", "considering": "Maybeboard"}
FINISH_MARKS = {"F": "Foil", "E": "Etched"}
NOT_A_CARD = re.compile(
    r"^(?:total|cards?|count|deck size|main ?deck|sideboard|maybeboard)\b[^A-Za-z]*\d", re.I
)
LINK = re.compile(r"://|^www\.", re.I)
BOLD = re.compile(r"^\*\*(.+)\*\*$")
CMDR_MARK = re.compile(r"\s+\*CMDR\*(?=\s|$)", re.I)
BAD_QUANTITY = re.compile(r"^(?:SB:\s*)?(?:(?:-\d+|\d+[.,]\d+)\s*[xX]?|\d{4,}\s*[xX])\s")
IN_BRACKETS = re.compile(r"(?:[^\[\]]|\[[^\[\]]*\])*")
CATEGORY_FLAG = re.compile(r"\{(top|noDeck|noPrice)\}", re.I)
FLAG_IN_NAME = re.compile(r"\{ (top|noDeck|noPrice) \}", re.I)
FLAG_WRITTEN_SO = re.compile(r"\{ (_*(?:top|noDeck|noPrice)) \}", re.I)
FLAG_SET_APART = re.compile(r"\{ _(_*(?:top|noDeck|noPrice)) \}", re.I)
MAX_LINE_CHARS = 300
MAX_LINES = 5000
MAX_LINE_COPIES = 999
MTGO_FILE = re.compile(r"(?:<\?xml [^<>]{1,200}>\s{0,9})?<Deck\b", re.I)


class DecklistError(Exception):
    pass


@dataclass
class ListCard:
    quantity: int
    name: str
    set_code: str = ""
    collector_number: str = ""
    categories: list[str] = field(default_factory=list)
    foil: bool = False
    zone: str = "main"
    finish: str = ""
    label: str = ""
    board: str = ""
    no_price: bool = False
    flags: dict[str, set[str]] = field(default_factory=dict)


def _header(line: str) -> str | None:
    s = line.strip()
    heading = re.match(r"^(#+)\s*(.*)$", s)
    level = len(heading.group(1)) if heading else 0
    s = heading.group(2) if heading else re.sub(r"^//\s*", "", s)
    s = s.strip().strip("*_").strip().strip(":").strip()
    s = re.sub(r"\s*\(\d+(?:\s+cards?)?\)$", "", s, flags=re.I)
    if s.lower() in HEADER_WORDS:
        return s
    if level >= 2 and s and not is_digits(s[0]):
        return s
    if line.strip().endswith(":") and " " not in s and s:
        return s
    return None


def parse_decklist(
    text: str, unread: list[str] | None = None, *, most: int = MAX_LINE_COPIES
) -> list[ListCard]:
    cards: list[ListCard] = []
    section: str | None = None
    no_deck: set[str] = set()
    no_price: set[str] = set()
    top: set[str] = set()
    if MTGO_FILE.match(text.lstrip("\ufeff \t\r\n")):
        raise DecklistError("an MTGO .dek file can't be read here. Use the deck's text list instead")
    lines = text.replace("\r", "").replace("\u2011", "-").split("\n")
    if len(lines) > MAX_LINES:
        raise DecklistError(f"this list has more than {MAX_LINES:,} lines")
    for raw in lines:
        if len(raw) > MAX_LINE_CHARS:
            raise DecklistError(f"line longer than {MAX_LINE_CHARS} characters: {raw[:80]}")
        line = " ".join(raw.split())
        if not line:
            continue
        header = _header(line)
        if header is not None:
            section = header
            continue
        if line.startswith("#") or line.startswith("//"):
            if unread is not None and len(unread) < 50:
                unread.append(line[:120])
            continue
        shown = line
        line = BOLD.sub(r"\1", line).strip()
        if BAD_QUANTITY.match(line):
            raise DecklistError(f"bad quantity on line (a whole number from 1 to {most}): {line[:80]}")
        line, commander_marks = CMDR_MARK.subn("", line)
        m = LINE.match(line)
        if (
            not m
            or not m.group("name").strip()
            or ("(" in NAME_IN_BRACKETS.sub("", m["name"]) and not (m["qty"] or m["set"]))
        ):
            raise DecklistError(f"could not read line: {line[:80]}")
        name = m.group("name").strip().rstrip(",")
        if LINK.search(line) or " | " in line or (not m.group("qty") and NOT_A_CARD.match(line)):
            if unread is not None and len(unread) < 50:
                unread.append(shown[:120])
            continue
        qty = int(m.group("qty")) if m.group("qty") else 1
        if qty <= 0 or qty > most:
            raise DecklistError(f"bad quantity on line (a whole number from 1 to {most}): {line[:80]}")
        cats: list[str] = []
        if m.group("cats"):
            for raw_cat in m.group("cats").split(","):
                cat, flags = flags_of(raw_cat)
                if not cat:
                    continue
                cats.append(cat)
                if "nodeck" in flags:
                    no_deck.add(cat)
                if "noprice" in flags:
                    no_price.add(cat)
                if "top" in flags:
                    top.add(cat)
        if commander_marks:
            cats = ["Commander", *(c for c in cats if c != "Commander")]
        label = (m.group("caret") or "").strip()
        board = ""
        finish = FINISH_MARKS.get((m.group("foil") or "").upper(), "")
        zone = "main"
        if m.group("sb") or (section and section.lower() in SIDE_ZONES):
            zone = "side"
            board = SIDE_CATEGORY.get((section or "").lower(), "Sideboard")
        elif section and section.lower() not in MAIN_SECTIONS and not cats:
            cats = [section]
            if section.lower() in ("commander", "commanders"):
                cats = ["Commander"]
        cards.append(
            ListCard(
                quantity=qty,
                name=name,
                set_code=(m.group("set") or "").lower(),
                collector_number=m.group("num") or "",
                categories=cats,
                foil=bool(finish),
                zone=zone,
                finish=finish,
                label=label,
                board=board,
            )
        )
    if not cards:
        raise DecklistError("no cards found in the text")
    marked = {"nodeck": no_deck, "noprice": no_price, "top": top}
    for c in cards:
        c.flags = {
            cat: {flag for flag, names in marked.items() if cat in names}
            for cat in c.categories
            if any(cat in names for names in marked.values())
        }
        if c.zone == "main" and c.categories and c.categories[0] in no_deck:
            c.zone, c.board = "side", c.categories[0]
        c.no_price = any(cat in no_price for cat in c.categories[:1])
    return merge(cards)


def merge(cards: list[ListCard]) -> list[ListCard]:
    out: dict[tuple[Any, ...], ListCard] = {}
    for c in cards:
        finish = c.finish or ("Foil" if c.foil else "")
        key = (
            c.name.lower(),
            c.set_code,
            c.collector_number,
            c.zone,
            c.board,
            finish,
            c.label,
            tuple(c.categories),
        )
        if key in out:
            out[key].quantity += c.quantity
        else:
            out[key] = ListCard(**{**c.__dict__, "categories": list(c.categories)})
    return list(out.values())


def to_text(cards: list[ListCard], *, with_categories: bool = True, zone: str = "main") -> str:
    chosen = [c for c in cards if c.zone == zone]
    commanders = [c for c in chosen if "Commander" in c.categories]
    rest = [c for c in chosen if c not in commanders]
    lines = [_line(c, with_categories=with_categories) for c in commanders]
    lines += [_line(c, with_categories=with_categories) for c in rest]
    return "\n".join(lines) + ("\n" if lines else "")


_FACE_SPLIT = re.compile(
    r"^(\d+x?\s+)(.+?)((?:\s+\([^)]*\)(?:[^\[\*]|(?<=\S)\*(?=\s|$))*)?(?:\s+\*[FE]\*)?(?:\s+\[.*\])?\s*)$"
)


def split_faces(line: str) -> tuple[str, str, str] | None:
    if " // " not in line:
        return None
    cut = line.find(" [") if line.rstrip().endswith("]") else -1
    head, tail = (line[:cut], line[cut:]) if cut > 0 else (line, "")
    if len(head) > MAX_LINE_CHARS:
        return None
    m = _FACE_SPLIT.match(head)
    if m is None or " // " not in m.group(2):
        return None
    return m.group(1), m.group(2), m.group(3) + tail


def front_faces(text: str) -> str:
    out = []
    for line in text.splitlines():
        parts = split_faces(line)
        if parts is not None:
            line = parts[0] + parts[1].split(" // ", 1)[0] + parts[2]
        out.append(line)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def clean_text(value: Any) -> str:
    s = "".join(" " if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch for ch in str(value))
    return " ".join(s.split())


FLAG_FIELDS = (
    ("top", "isPremier", True),
    ("noDeck", "includedInDeck", False),
    ("noPrice", "includedInPrice", False),
)


def flags_text(state: dict[str, Any]) -> str:
    return "".join(f"{{{flag}}}" for flag, key, on in FLAG_FIELDS if state[key] is on)


def flags_state(name: str, flags: set[str]) -> dict[str, Any]:
    return {"name": name, **{key: on if flag.lower() in flags else not on for flag, key, on in FLAG_FIELDS}}


def flags_of(text: str) -> tuple[str, set[str]]:
    name = FLAG_IN_NAME.sub(r"{\1}", CATEGORY_FLAG.sub("", text))
    name = FLAG_SET_APART.sub(r"{ \1 }", name).strip()
    return name, {f.lower() for f in CATEGORY_FLAG.findall(text)}


def marked_category(name: str, state: dict[str, Any] | None) -> str:
    name = FLAG_WRITTEN_SO.sub(r"{ _\1 }", name)
    return CATEGORY_FLAG.sub(r"{ \1 }", name) + (flags_text(state) if state else "")


def clean_category(value: Any) -> str:
    name = re.sub(r"[,^]", " ", clean_text(value))
    if not IN_BRACKETS.fullmatch(name):
        name = re.sub(r"[\[\]]", " ", name)
    return clean_text(name)


def _line(c: ListCard, *, with_categories: bool) -> str:
    s = f"{c.quantity} {clean_text(c.name)}"
    if c.set_code:
        s += f" ({clean_text(c.set_code)})"
        if c.collector_number:
            s += f" {clean_text(c.collector_number)}"
    if c.finish == "Etched":
        s += " *E*"
    elif c.foil:
        s += " *F*"
    cats = (
        [x for x in (marked_category(clean_category(cat), None) for cat in c.categories) if x]
        if with_categories
        else []
    )
    if cats:
        s += " [" + ",".join(cats) + "]"
    return s
