from __future__ import annotations

import re
import zlib
from dataclasses import dataclass
from xml.sax.saxutils import quoteattr

from .archidekt import Deck, DeckCard, format_label
from .theme import plural


def _sorted(cards: list[DeckCard]) -> list[DeckCard]:
    return sorted(cards, key=lambda c: (c.name.lower(), c.set_code, c.collector_number))


def _arena_line(c: DeckCard) -> str:
    line = f"{c.quantity} {c.name}"
    if c.set_code:
        line += f" ({c.set_code.upper()})"
        if c.collector_number:
            line += f" {c.collector_number}"
    return line


def side_rows(deck: Deck) -> list[DeckCard]:
    return [c for c in deck.side_cards if "Maybeboard" not in c.categories]


def _summed(cards: list[DeckCard]) -> list[tuple[str, int]]:
    out: dict[str, list] = {}
    for c in cards:
        if c.name.strip() and c.quantity > 0:
            out.setdefault(c.name.casefold(), [c.name, 0])[1] += c.quantity
    return [(name, n) for _key, (name, n) in sorted(out.items())]


def to_arena(deck: Deck) -> str:
    commanders = [c for c in deck.main_cards if deck.is_commander(c)]
    companions = [
        c for c in deck.cards if (c.companion or "Companion" in c.categories) and not deck.is_commander(c)
    ]
    main = [c for c in deck.main_cards if c not in commanders and c not in companions]
    side = [c for c in side_rows(deck) if c not in companions]
    blocks: list[str] = []
    for title, rows in (
        ("Commander", commanders),
        ("Companion", companions),
        ("Deck", main),
        ("Sideboard", side),
    ):
        if rows:
            blocks.append(title + "\n" + "\n".join(_arena_line(c) for c in _sorted(rows)))
    return "\n\n".join(blocks) + "\n"


EDHPLAY_URL = "https://edhplay.com/decks"


_EDH_SET = re.compile(r"[A-Za-z0-9]+")
_EDH_NUMBER = re.compile(r"[A-Za-z0-9-]+")
_EDH_TOKEN_CATEGORIES = {"token", "tokens"}
EDHPLAY_SIDEBOARD_MAX = 15


@dataclass
class EdhplayList:
    text: str
    commanders: list[str]
    left_out: list[tuple[int, str]]
    companion: bool = False


def _edh_line(c: DeckCard, *, commander: bool = False, quantity: int | None = None) -> str:
    name = " ".join(c.name.replace("[", "(").replace("]", ")").split())
    line = f"{c.quantity if quantity is None else quantity} {name}"
    if c.set_code and c.collector_number and _EDH_SET.fullmatch(c.set_code):
        if _EDH_NUMBER.fullmatch(c.collector_number):
            line += f" ({c.set_code.upper()}) {c.collector_number}"
    return line + (" [Commander{top}]" if commander else "")


def _edh_lead(c: DeckCard) -> int:
    if c.quantity > 1:
        return 0
    can_be = "can be your commander" in c.oracle_text.casefold()
    if "Land" in c.types and "Creature" not in c.types and not can_be:
        return 1
    if "Legendary" in c.supertypes or can_be or not c.types:
        return 4
    if "Creature" not in c.types and "Planeswalker" not in c.types:
        return 2
    return 3


def _edh_companion(c: DeckCard) -> bool:
    return c.companion or any(cat.strip().casefold() == "companion" for cat in c.categories)


def to_edhplay(deck: Deck) -> EdhplayList:
    commanders: list[str] = []
    head: list[str] = []
    main: list[tuple[DeckCard, str]] = []
    first: list[DeckCard] = []
    for c in sorted(deck.cards, key=lambda c: (c.name.casefold(), c.set_code, c.collector_number)):
        if not c.name.strip() or c.quantity <= 0:
            continue
        if deck.in_deck(c) and deck.is_commander(c):
            head.append(_edh_line(c, commander=True))
            if c.name not in commanders:
                commanders.append(c.name)
        elif _edh_companion(c):
            first.append(c)
        elif deck.in_deck(c):
            main.append((c, _edh_line(c)))
        elif any(cat.strip().casefold() in _EDH_TOKEN_CATEGORIES for cat in c.categories):
            continue
        elif c.categories and c.categories[0].casefold() == "sideboard":
            first.append(c)
    side: list[str] = []
    left_out: list[tuple[int, str]] = []
    room = EDHPLAY_SIDEBOARD_MAX
    first.sort(key=lambda c: not _edh_companion(c))
    for c in first:
        fits = min(c.quantity, room)
        if fits:
            side.append(_edh_line(c, quantity=fits))
            room -= fits
        if fits < c.quantity:
            left_out.append((c.quantity - fits, c.name))
    if not head and main:
        lead = min(range(len(main)), key=lambda i: _edh_lead(main[i][0]))
        main.insert(0, main.pop(lead))
    deck_lines = head + [line for _c, line in main]
    text = "\n".join(deck_lines) + "\n" if deck_lines or not side else ""
    if side:
        text += ("\n" if deck_lines else "") + "Sideboard\n" + "\n".join(side) + "\n"
    companion = any(_edh_companion(c) for c in first)
    return EdhplayList(text, commanders, left_out, companion)


def to_plain(deck: Deck) -> str:
    commanders = [c for c in deck.main_cards if deck.is_commander(c)]
    main = [c for c in deck.main_cards if c not in commanders]
    blocks = [
        title + "\n" + "\n".join(f"{n} {name}" for name, n in _summed(rows))
        for title, rows in (("Commander", commanders), ("Deck", main), ("Sideboard", side_rows(deck)))
        if _summed(rows)
    ]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_mtgo_dek(deck: Deck) -> str:
    rows = []
    for zone, cards in (("false", deck.main_cards), ("true", side_rows(deck))):
        for name, n in _summed(cards):
            rows.append(
                f"  <Cards Quantity={quoteattr(str(n))} Sideboard={quoteattr(zone)} "
                f'Name={quoteattr(name)} Annotation="0" />'
            )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<Deck xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema">\n'
        "  <NetDeckID>0</NetDeckID>\n"
        "  <PreconstructedDeckID>0</PreconstructedDeckID>\n" + "\n".join(rows) + "\n</Deck>\n"
    )


_PAGE_W, _PAGE_H = 612, 792
_MARGIN = 54
_LINE = 14
_TITLE_SIZE, _BODY_SIZE = 16, 11


def _pdf_text(s: str) -> str:
    raw = s.encode("cp1252", errors="replace").decode("cp1252")
    return "(" + raw.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def pdf_lines(deck: Deck) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = [("title", deck.name)]
    meta = []
    if deck.format:
        meta.append(format_label(deck.format))
    meta.append(plural(sum(c.quantity for c in deck.main_cards), "card"))
    meta.append(f"archidekt.com/decks/{deck.id}")
    out.append(("row", " · ".join(meta)))
    groups: dict[str, list[DeckCard]] = {}
    for c in deck.cards:
        key = "Commander" if deck.is_commander(c) else (c.categories[0] if c.categories else "Uncategorized")
        if not deck.in_deck(c):
            key = c.categories[0] if c.categories else "Sideboard"
        groups.setdefault(key, []).append(c)
    order = sorted(groups, key=lambda k: (k != "Commander", k.lower()))
    for key in order:
        rows = groups[key]
        out.append(("blank", ""))
        out.append(("head", f"{key} ({sum(c.quantity for c in rows)})"))
        for c in _sorted(rows):
            text = f"{c.quantity}  {c.name}"
            if c.set_code:
                text += f"  ({c.set_code.upper()}{' ' + c.collector_number if c.collector_number else ''})"
            if c.modifier.lower() in ("foil", "etched"):
                text += f"  {c.modifier.capitalize()}"
            out.append(("row", text))
    return out


def to_pdf(deck: Deck) -> bytes:
    lines = pdf_lines(deck)
    per_page = (_PAGE_H - 2 * _MARGIN) // _LINE
    pages: list[list[tuple[str, str]]] = [lines[i : i + per_page] for i in range(0, len(lines), per_page)]
    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    pages_obj = add(b"")
    page_ids: list[int] = []
    for n, chunk in enumerate(pages):
        ops = ["BT"]
        y = _PAGE_H - _MARGIN
        for kind, text in chunk:
            size = _TITLE_SIZE if kind == "title" else _BODY_SIZE
            name = "/F2" if kind in ("title", "head") else "/F1"
            if kind != "blank":
                ops.append(f"{name} {size} Tf 1 0 0 1 {_MARGIN} {y - size} Tm {_pdf_text(text)} Tj")
            y -= _LINE if kind != "title" else _LINE + 6
        footer = f"{deck.name} · page {n + 1} of {len(pages)}"
        ops.append(f"/F1 8 Tf 1 0 0 1 {_MARGIN} {_MARGIN // 2} Tm {_pdf_text(footer)} Tj")
        ops.append("ET")
        stream = zlib.compress("\n".join(ops).encode("cp1252", errors="replace"))
        content = add(
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream"
        )
        page_ids.append(
            add(
                (
                    f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 {_PAGE_W} {_PAGE_H}] "
                    f"/Resources << /Font << /F1 {font} 0 R /F2 {bold} 0 R >> >> /Contents {content} 0 R >>"
                ).encode()
            )
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_obj - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode()
    catalog = add(f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode())
    title = _pdf_text(deck.name)
    info = add(f"<< /Title {title} /Producer (MTG Assistant Gateway) >>".encode("cp1252", errors="replace"))

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)
