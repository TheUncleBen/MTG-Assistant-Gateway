from __future__ import annotations

from typing import Any

from . import deck_stats
from .archidekt import Deck, DeckCard, category_sort_key, label_field, rich_text
from .decks import deck_to_archidekt_text, deck_to_text

_FINISHES = {"normal": "nonfoil", "nonfoil": "nonfoil", "foil": "foil", "etched": "etched"}
_COLOR_LETTERS = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G", "colorless": "C"}


def finish_of(modifier: Any) -> str:
    word = str(modifier or "").strip().lower()
    return _FINISHES.get(word, word or "nonfoil")


def color_letters(colors: list[Any]) -> list[str]:
    return [_COLOR_LETTERS.get(str(c).strip().lower(), str(c)) for c in colors]


def card_out(deck: Deck, c: DeckCard) -> dict[str, Any]:
    out: dict[str, Any] = {
        "name": c.name,
        "quantity": c.quantity,
        "categories": c.categories,
        "set": c.set_code,
        "collector_number": c.collector_number,
        "finish": finish_of(c.modifier),
        "in_deck": deck.in_deck(c),
    }
    if not c.categories:
        out["shown_under"] = deck_stats.primary_category(c)
    for key in (
        "cmc",
        "mana_cost",
        "colors",
        "color_identity",
        "types",
        "subtypes",
        "rarity",
        "price",
        "edhrec_rank",
        "salt",
        "game_changer",
        "notes",
        "label",
        "companion",
        "image_hash",
        "scryfall_uid",
    ):
        value = getattr(c, key, None)
        if key in ("colors", "color_identity") and isinstance(value, list):
            value = color_letters(value)
        if value not in (None, [], "", False):
            out[key] = value
    if getattr(c, "custom_cmc", None) is not None:
        out["custom_mana_value"] = c.custom_cmc
    if getattr(c, "flipped_default", False):
        out["back_face"] = True
    return out


DECK_VIEWS = ("summary", "text", "cards", "export", "full")
_FULL_ONLY_CARD_FIELDS = (
    "image_hash",
    "scryfall_uid",
    "label",
    "edhrec_rank",
    "salt",
    "colors",
    "types",
    "subtypes",
)


def deck_out(
    deck: Deck,
    *,
    with_cards: bool = True,
    with_stats: bool = True,
    include_text: bool = False,
    view: str = "full",
) -> dict[str, Any]:
    if view not in DECK_VIEWS:
        view = "full"
    if include_text and view in ("summary", "text", "export"):
        view = "cards"
    out: dict[str, Any] = {
        "ok": True,
        "id": deck.id,
        "name": deck.name,
        "owner": deck.owner,
        "updated_at": deck.updated_at,
        "url": f"https://archidekt.com/decks/{deck.id}",
        "format": getattr(deck, "format", None),
        **label_field(getattr(deck, "format", None)),
        "description": rich_text(getattr(deck, "description", None)),
        "edh_bracket": getattr(deck, "edh_bracket", None),
        "private": getattr(deck, "private", None),
        "tags": getattr(deck, "tags", None) or [],
        "card_count": sum(c.quantity for c in deck.main_cards),
        **({"link_notice": deck.link_notice} if getattr(deck, "link_notice", "") else {}),
        "side_count": sum(c.quantity for c in deck.side_cards),
        "commanders": [c.name for c in deck.cards if "Commander" in c.categories],
        "categories": [c.get("name") for c in deck.categories if isinstance(c.get("name"), str)],
        "empty_categories": [
            c["name"]
            for c in deck.categories
            if isinstance(c.get("name"), str) and not any(c["name"] in card.categories for card in deck.cards)
        ],
        "custom_cards": [
            {"id": c.custom_card_id, "name": c.name, "quantity": c.quantity, "categories": list(c.categories)}
            for c in getattr(deck, "custom_cards", None) or []
        ],
    }
    if view != "full":
        out["view"] = view
    if with_cards and view in ("cards", "full"):
        cards = [card_out(deck, c) for c in deck.cards]
        for row, c in zip(cards, deck.cards, strict=True):
            row["type_line"] = c.type_line
            if c.power or c.toughness:
                row["power"], row["toughness"] = c.power, c.toughness
            if c.loyalty:
                row["loyalty"] = c.loyalty
            if include_text:
                row["oracle_text"] = c.oracle_text
                if c.faces:
                    row["faces"] = c.faces
                if c.flavor and view == "full":
                    row["flavor_text"] = c.flavor
                if c.artist and view == "full":
                    row["artist"] = c.artist
        if view == "cards":
            cards = [{k: v for k, v in row.items() if k not in _FULL_ONLY_CARD_FIELDS} for row in cards]
        out["cards"] = cards
    if with_cards and view in ("text", "full"):
        out["decklist_text"] = deck_to_text(deck)
        out["sideboard_text"] = deck_to_text(deck, zone="side")
    if with_cards and view in ("export", "full"):
        out["archidekt_text"] = deck_to_archidekt_text(deck)
    if with_stats and view != "export":
        try:
            stats = deck_stats.compute(deck)
        except Exception:
            stats = None
        if view in ("text", "cards"):
            out["stats_brief"] = deck_stats.brief(stats)
        else:
            out["stats"] = stats
    return out


def deck_brief(deck: Deck) -> dict[str, Any]:
    return {
        "id": deck.id,
        "name": deck.name,
        "owner": deck.owner,
        "updated_at": deck.updated_at,
        "url": f"https://archidekt.com/decks/{deck.id}",
        "format": getattr(deck, "format", None),
        **label_field(getattr(deck, "format", None)),
        "card_count": sum(c.quantity for c in deck.main_cards),
        "commanders": [c.name for c in deck.cards if "Commander" in c.categories],
    }


auto_category = deck_stats.auto_category


def cards_by_category(deck: Deck) -> list[tuple[str, list[DeckCard]]]:
    excluded = deck.excluded_categories()
    premier = deck.premier_categories()
    groups: dict[str, list[DeckCard]] = {}
    for card in deck.cards:
        cats = card.categories or [auto_category(card)]
        groups.setdefault(cats[0], []).append(card)

    def key(name: str) -> tuple[int, tuple[Any, ...]]:
        if name == "Sideboard":
            run = 3
        elif name in excluded:
            run = 4
        elif name in premier:
            run = 0
        elif name == "Other":
            run = 2
        else:
            run = 1
        return (run, category_sort_key(name))

    return [(name, sorted(groups[name], key=lambda c: c.name.lower())) for name in sorted(groups, key=key)]


__all__ = [
    "DECK_VIEWS",
    "auto_category",
    "card_out",
    "cards_by_category",
    "category_sort_key",
    "deck_brief",
    "deck_out",
]
