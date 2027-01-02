from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .archidekt import Deck, DeckCard, format_label, label_field
from .decklist import DecklistError, ListCard, parse_decklist

WUBRG = "WUBRG"
COLOR_LETTERS = {
    "w": "W",
    "white": "W",
    "u": "U",
    "blue": "U",
    "b": "B",
    "black": "B",
    "r": "R",
    "red": "R",
    "g": "G",
    "green": "G",
}
COMMANDER_FORMATS = {"commander", "edh"}
_SYMBOL_RE = re.compile(r"\{([^{}]+)\}")
_NUMERIC_STATS = (
    "card_count",
    "distinct",
    "land_count",
    "nonland_count",
    "average_mana_value",
    "price_total",
    "priced_cards",
    "tutors",
    "extra_turns",
    "mass_land_denial",
    "salt_total",
)


PRICE_SOURCE = (
    "Archidekt's prices: Card Kingdom's for each card (TCGplayer's when Card Kingdom has none), the "
    "normal finish, in US dollars"
)


def colour_letter(value: str) -> str | None:
    return COLOR_LETTERS.get(value.strip().casefold())


def colour_identity(cards: list[DeckCard]) -> list[str]:
    letters = {colour_letter(c) for card in cards for c in card.color_identity}
    return [c for c in WUBRG if c in letters]


def mana_pips(mana_cost: str) -> dict[str, float]:
    pips: dict[str, float] = {}
    for sym in _SYMBOL_RE.findall(mana_cost or ""):
        colours = [c for c in (colour_letter(p) for p in sym.split("/")) if c]
        if not colours:
            continue
        share = 1.0 / len(colours)
        for c in colours:
            pips[c] = pips.get(c, 0.0) + share
    return pips


def is_land(card: DeckCard) -> bool:
    return any(t.casefold() == "land" for t in card.types)


def _curve_bucket(cmc: float) -> str:
    n = int(cmc)
    return "7+" if n >= 7 else str(max(n, 0))


def _round(value: float) -> float:
    return round(value + 0.0, 2)


PRIMARY_TYPES = (
    "Creature", "Planeswalker", "Battle", "Instant", "Sorcery", "Artifact", "Enchantment", "Land",
)  # fmt: skip
CURVE_BUCKETS = ("0", "1", "2", "3", "4", "5", "6", "7+")
_TYPE_WORD = re.compile(r"[\s,/]+")


def primary_type(card: DeckCard) -> str:
    have = {w.casefold() for t in card.types for w in _TYPE_WORD.split(t) if w}
    return next((t for t in PRIMARY_TYPES if t.casefold() in have), "Other")


def auto_category(card: DeckCard) -> str:
    return card.default_category or primary_type(card)


def primary_category(card: DeckCard) -> str:
    return card.categories[0] if card.categories else auto_category(card)


def mana_value(card: DeckCard) -> float | None:
    custom = getattr(card, "custom_cmc", None)
    return card.cmc if custom is None else custom


def curve_bucket(card: DeckCard) -> str | None:
    mv = mana_value(card)
    if is_land(card) or mv is None:
        return None
    return _curve_bucket(mv)


def curve_by(cards: list[DeckCard], key: Any) -> dict[str, dict[str, int]]:
    out: dict[str, Counter[str]] = {b: Counter() for b in CURVE_BUCKETS}
    for c in cards:
        bucket = curve_bucket(c)
        if bucket is not None:
            out[bucket][key(c)] += c.quantity
    return {b: dict(n.most_common()) for b, n in out.items()}


def outside_pips(card: DeckCard, identity: set[str]) -> dict[str, float]:
    return {k: v for k, v in mana_pips(card.mana_cost).items() if k not in identity}


def out_of_identity(cards: list[DeckCard], commanders: list[DeckCard]) -> dict[str, Any] | None:
    if not commanders:
        return None
    identity = {colour_letter(x) for c in commanders for x in c.color_identity} - {None}
    pips: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    for c in cards:
        out = outside_pips(c, identity)
        if not out:
            continue
        rows.append({"name": c.name, "colors": [k for k in WUBRG if k in out]})
        for k, v in out.items():
            pips[k] = pips.get(k, 0.0) + v * c.quantity
    return {
        "identity": [k for k in WUBRG if k in identity],
        "pips": {k: _round(pips[k]) for k in WUBRG if k in pips},
        "cards": rows,
    }


def counts_of(cards: list[DeckCard], field_name: str) -> dict[str, int]:
    n: Counter[str] = Counter()
    for c in cards:
        for v in dict.fromkeys(getattr(c, field_name)):
            n[v] += c.quantity
    return dict(sorted(n.items(), key=lambda kv: (-kv[1], kv[0].casefold())))


def sideboard_rows(deck: Deck) -> list[DeckCard]:
    return [c for c in deck.cards if c.categories and c.categories[0] == "Sideboard"]


ARCHIDEKT_COMBO_NOTE = "If this is a late-game combo, your deck may be a Bracket: Upgraded"
ARCHIDEKT_TURNS_NOTE = "If your deck chains extra turns, your deck should be Optimized or cEDH"


def bracket_estimate(
    cards: list[DeckCard], deck_format: str | None = None, side: list[DeckCard] | None = None
) -> dict[str, Any]:
    if deck_format is not None and deck_format not in COMMANDER_FORMATS:
        return {"bracket": None, "kind": "estimate", "basis": [f"not a Commander deck ({deck_format})"]}
    if not cards:
        return {"bracket": None, "kind": "estimate", "basis": ["no cards"]}
    pool = [*cards, *(side or [])]
    ids = {c.oracle_id for c in pool if c.oracle_id}

    def copies(flagged: list[DeckCard]) -> int:
        return sum(c.quantity for c in flagged)

    changers = [c for c in pool if c.game_changer]
    mld = [c for c in pool if c.mass_land_denial]
    turns = [c for c in pool if c.extra_turns]
    combo = [c for c in pool if any(i in ids for i in c.atomic_combos)]
    tutors = [c for c in pool if c.tutor]
    n_changers, n_mld, n_turns, n_combo = copies(changers), copies(mld), copies(turns), copies(combo)
    distinct = len({c.name for c in pool})
    if not n_changers and not n_mld and not n_combo and n_turns < 2:
        bracket = 1 if distinct < 30 else 2
    elif n_changers < 4 and not n_mld and not n_combo:
        bracket = 3
    else:
        bracket = 4

    def listed(flagged: list[DeckCard]) -> str:
        return ", ".join(sorted({c.name for c in flagged}, key=str.casefold))

    basis: list[str] = []
    basis.append(f"{n_changers} game changer(s): {listed(changers)}" if changers else "no game changers")
    if mld:
        basis.append(f"mass land denial: {listed(mld)}")
    if turns:
        basis.append(f"{n_turns} extra-turn card(s): {listed(turns)}")
    if combo:
        basis.append(f"two-card combo pieces: {listed(combo)}")
    if bracket == 1:
        basis.append(f"fewer than 30 different cards ({distinct})")
    if tutors:
        basis.append(f"{copies(tutors)} tutor(s), which Archidekt's estimate does not count")
    notes = []
    if combo:
        notes.append(ARCHIDEKT_COMBO_NOTE)
    if n_turns >= 2:
        notes.append(ARCHIDEKT_TURNS_NOTE)
    return {
        "bracket": bracket,
        "kind": "estimate",
        "source": "archidekt",
        "basis": basis,
        "notes": notes,
        "counts": {
            "game_changers": n_changers,
            "mass_land_denial": n_mld,
            "extra_turns": n_turns,
            "combo_pieces": n_combo,
            "different_cards": distinct,
        },
    }


_RARITIES = ("common", "uncommon", "rare", "mythic")


def _rarity_place(name: str) -> tuple[int, str]:
    low = name.lower()
    return (_RARITIES.index(low) if low in _RARITIES else len(_RARITIES), low)


def compute(deck: Deck) -> dict[str, Any]:
    cards = deck.main_cards
    lands = [c for c in cards if is_land(c)]
    nonlands = [c for c in cards if not is_land(c)]
    qty = sum(c.quantity for c in cards)

    valued = [(c, mv) for c in nonlands if (mv := mana_value(c)) is not None]
    mv_total = sum(mv * c.quantity for c, mv in valued)
    mv_count = sum(c.quantity for c, _mv in valued)
    curve: Counter[str] = Counter({**{str(i): 0 for i in range(7)}, "7+": 0})
    for c, mv in valued:
        curve[_curve_bucket(mv)] += c.quantity

    pips: dict[str, float] = {}
    for c in cards:
        for colour, n in mana_pips(c.mana_cost).items():
            pips[colour] = pips.get(colour, 0.0) + n * c.quantity
    sources: dict[str, int] = {}
    land_sources: dict[str, int] = {}
    commanders = [c for c in cards if deck.is_commander(c)]
    makes = None
    if deck.format in _COMMANDER_FORMATS and commanders:
        makes = {colour_letter(x) for c in commanders for x in c.color_identity} | {"C"}
    for c in cards:
        for colour, n in (c.mana_production or {}).items():
            if makes is not None and colour not in makes:
                continue
            sources[colour] = sources.get(colour, 0) + n * c.quantity
            if is_land(c):
                land_sources[colour] = land_sources.get(colour, 0) + n * c.quantity
    order = lambda kv: (WUBRG + "C").find(kv[0])  # noqa: E731

    types: Counter[str] = Counter()
    rarities: Counter[str] = Counter()
    for c in cards:
        for t in c.types:
            types[t] += c.quantity
        if c.rarity:
            rarities[c.rarity] += c.quantity

    priced = [c for c in cards if c.price is not None]
    left_out = [c for c in priced if not deck.counts_in_price(c)]
    price_total = sum(c.price * c.quantity for c in priced if c.price is not None and c not in left_out)

    checks = deck_checks(deck, cards, commanders, qty)
    customs = sum(c.quantity for c in deck.custom_cards if deck.categories_count(c.categories))

    out: dict[str, Any] = {
        "card_count": qty,
        "distinct": len({c.name for c in cards}),
        "land_count": sum(c.quantity for c in lands),
        "nonland_count": sum(c.quantity for c in nonlands),
        "average_mana_value": _round(mv_total / mv_count) if mv_count else None,
        "mana_curve": dict(curve),
        "color_pips": {k: _round(pips[k]) for k in WUBRG if pips.get(k)},
        "mana_sources": dict(sorted(sources.items(), key=order)),
        "mana_sources_lands": dict(sorted(land_sources.items(), key=order)),
        "mana_curve_by_type": curve_by(cards, primary_type),
        "mana_curve_by_category": curve_by(cards, primary_category),
        "type_counts": dict(types.most_common()),
        "rarity_counts": dict(sorted(rarities.items(), key=lambda kv: (-kv[1], _rarity_place(kv[0])))),
        "subtype_counts": counts_of(cards, "subtypes"),
        "keyword_counts": counts_of(cards, "keywords"),
        "price_total": _round(price_total),
        "priced_cards": len({c.name for c in priced}),
        **({"not_in_price_cards": len(left_out)} if left_out else {}),
        **({"custom_cards_left_out": customs} if customs else {}),
        "price_source": PRICE_SOURCE,
        "format": deck.format,
        **label_field(deck.format),
        "legality_unknown": int((checks.get("legality") or {}).get("unknown") or 0),
        "game_changers": sorted({c.name for c in cards if c.game_changer}),
        "tutors": sum(c.quantity for c in cards if c.tutor),
        "extra_turns": sum(c.quantity for c in cards if c.extra_turns),
        "mass_land_denial": sum(c.quantity for c in cards if c.mass_land_denial),
        "salt_total": _round(sum(c.salt * c.quantity for c in cards if c.salt is not None)),
        "commanders": list(dict.fromkeys(c.name for c in commanders)),
        "color_identity": colour_identity(commanders) if commanders else colour_identity(cards),
        "cards_color_identity": colour_identity(cards),
        "out_of_identity": out_of_identity(cards, commanders),
        "bracket_estimate": bracket_estimate(cards, deck.format, sideboard_rows(deck)),
        "archidekt_bracket": deck.edh_bracket,
        "checks": checks,
    }
    out["checks"]["bracket"]["estimate"] = out["bracket_estimate"].get("bracket")
    return out


_COMMANDER_FORMATS = {
    "commander",
    "1v1",
    "duel",
    "brawl",
    "oathbreaker",
    "paupercommander",
    "historicbrawl",
    "predh",
    "competitivebrawl",
    "tlr",
}
_NO_COMMANDER = {"canlander", "gladiator"}
_SINGLETON_FORMATS = _COMMANDER_FORMATS | _NO_COMMANDER
_DECK_SIZES = {
    "commander": 100,
    "1v1": 100,
    "duel": 100,
    "paupercommander": 100,
    "predh": 100,
    "historicbrawl": 100,
    "competitivebrawl": 100,
    "gladiator": 100,
    "brawl": 60,
    "oathbreaker": 60,
    "tlr": 50,
}
_MIN_SIZES = {"canlander": 100}
_CANLANDER_POINTS = 10
_CONSTRUCTED_FORMATS = {
    "standard",
    "modern",
    "legacy",
    "vintage",
    "pauper",
    "pioneer",
    "historic",
    "alchemy",
    "timeless",
    "premodern",
    "future",
    "frontier",
    "penny",
    "explorer",
}
_RESTRICTED_FORMATS = {"vintage", "timeless"}
_MIN_SIZE = 60
_MAX_COPIES = 4
_SIDEBOARD_MAX = 15
_TLR_SIDEBOARD_MAX = 10
_ANY_NUMBER = "any number of cards named"
_ANY_NUMBER_NAMES = {
    n.casefold()
    for n in (
        "Relentless Rats", "Rat Colony", "Shadowborn Apostle", "Persistent Petitioners",
        "Dragon's Approach", "Slime Against Humanity", "Templar Knight", "Hare Apparent",
        "Tempest Hawk", "Cid, Timeless Artificer", "Sphinx's Approach",
    )
}  # fmt: skip
_UP_TO = {"seven dwarves": 7, "nazgûl": 9}
_EXTRA_COMMANDERS = {"Grist, the Hunger Tide"}
_COMPANIONS = {
    "Gyruda, Doom of Depths", "Jegantha, the Wellspring", "Kaheera, the Orphanguard",
    "Keruga, the Macrosage", "Lurrus of the Dream-Den", "Lutri, the Spellchaser",
    "Obosh, the Preypiercer", "Umori, the Collector", "Yorion, Sky Nomad", "Zirda, the Dawnwaker",
}  # fmt: skip
_PERMANENT_TYPES = ("Artifact", "Creature", "Enchantment", "Land", "Planeswalker")
_KAHEERA_TYPES = {"Cat", "Elemental", "Nightmare", "Dinosaur", "Beast"}
_ZIRDA_WORDS = (
    "Cycling", "Basic landcycling", "Plainscycling", "Islandcycling", "Swampcycling", "Mountaincycling",
    "Forestcycling", "Transfigure", "Unearth", "Level up", "Outlast", "Crew", "Ninjutsu",
    "Commander ninjutsu", "Transmute", "Forecast", "Aura swap", "Reinforce", "Scavenge", "Embalm",
    "Eternalize", "Fortify", "Reconfigure", "Encore", "Craft", "Saddle", "Station",
)  # fmt: skip
_BASIC_LAND_TYPES = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}
_ONE_MORE_COLOUR = {"The Prismatic Piper", "Faceless One", "Clara Oswald"}


def _is_basic(card: DeckCard) -> bool:
    return any(t.lower() == "basic" for t in card.supertypes)


def _identity_exempt(commanders: set[str], card: DeckCard) -> bool:
    text = card.oracle_text
    if "Seluma, Light of Aysen" in commanders:
        return (
            _is_basic(card)
            or "Angel" in card.subtypes
            or "Changeling" in text
            or card.name == "Mistform Ultimus"
        )
    if "Valko Indorian" in commanders:
        return (
            _is_basic(card)
            or "Phyrexian" in card.subtypes
            or "Changeling" in text
            or card.name == "Mistform Ultimus"
        )
    if "The Unluckiest Planeswalker" in commanders:
        return _is_basic(card) or "Aura" in card.subtypes
    if "Maular, the Next Evolution" in commanders:
        return _is_basic(card) or ("Creature" in card.types and (card.cmc or 0) >= 7)
    if "Grizzlegom, Hurloon Hero" in commanders:
        return "Land" in card.types
    if "The Everforger" in commanders:
        return (
            _is_basic(card)
            or ("Creature" in card.types and "Artifact" in card.types)
            or "Equipment" in card.subtypes
        )
    return False


def _cards(qty: int) -> str:
    return f"{qty} card" if qty == 1 else f"{qty} cards"


def size_problem(fmt: str, qty: int) -> str | None:
    fmt = "commander" if fmt == "edh" else fmt
    minimum = _MIN_SIZES.get(fmt) or (_MIN_SIZE if fmt in _CONSTRUCTED_FORMATS else None)
    if minimum is not None:
        return (
            None
            if qty >= minimum
            else f"deck has {_cards(qty)}; {format_label(fmt)} wants at least {minimum}"
        )
    expected = _DECK_SIZES.get(fmt)
    return (
        None
        if expected is None or qty == expected
        else f"deck has {_cards(qty)}; {format_label(fmt)} wants {expected}"
    )


def _power_toughness(card: DeckCard) -> bool:
    front = card.faces[0] if card.faces else {}
    return bool(card.power or front.get("power")) and bool(card.toughness or front.get("toughness"))


def _is_type(card: DeckCard, *names: str) -> bool:
    have = {t.lower() for t in card.types + card.subtypes + card.supertypes}
    return any(n in have for n in names)


def _can_lead(card: DeckCard, *, brawl: bool = False, paired: bool = False) -> bool:
    if _is_type(card, "creature") and (_power_toughness(card) or not (card.power or card.faces)):
        return True
    if _power_toughness(card) and ("Vehicle" in card.subtypes or "Spacecraft" in card.subtypes):
        return True
    if brawl and _is_type(card, "planeswalker"):
        return True
    return (
        "can be your commander" in card.oracle_text
        or (paired and "Background" in card.subtypes)
        or card.name in _EXTRA_COMMANDERS
    )


_PARTNER_KINDS = ("Partner—Survivors", "Partner—Father & son", "Partner—Character select", "Friends forever")


def _pair_problem(a: DeckCard, b: DeckCard) -> str | None:
    ta, tb = a.oracle_text, b.oracle_text
    if any(k in ta and k in tb for k in _PARTNER_KINDS):
        return None
    if ("Choose a Background" in ta or "Choose a Background" in tb) and (
        "Background" in a.subtypes or "Background" in b.subtypes
    ):
        return None
    doctor = any("Doctor" in c.subtypes and "Time Lord" in c.subtypes for c in (a, b))
    if doctor and ("Doctor's companion" in ta or "Doctor's companion" in tb):
        return None
    plain = all("Partner" in t and "Partner—" not in t for t in (ta, tb))
    if not plain:
        return f"{a.name} and {b.name} cannot be commanders together (only partner commanders can be paired)"
    wa, wb = _PARTNER_WITH_RE.search(ta), _PARTNER_WITH_RE.search(tb)
    if (wa or wb) and not (wa and wb and wa.group(1).strip() == b.name and wb.group(1).strip() == a.name):
        return (
            f"{a.name} and {b.name} cannot be commanders together (Partner with pairs only the card it names)"
        )
    return None


_PARTNER_WITH_RE = re.compile(r"Partner with ([^\n(]+)")


def _names(rows: list[Any], limit: int = 10) -> str:
    shown = [
        f"{r['name']} ×{r['quantity']}"
        if isinstance(r, dict) and "quantity" in r
        else str(r["name"] if isinstance(r, dict) else r)
        for r in rows[:limit]
    ]
    more = f" and {len(rows) - limit} more" if len(rows) > limit else ""
    return ", ".join(shown) + more


def _companion_misses(name: str, pool: list[DeckCard], size: dict[str, Any]) -> list[str]:
    nonland = [c for c in pool if "Land" not in c.types]
    if name == "Gyruda, Doom of Depths":
        return [c.name for c in pool if int(c.cmc or 0) % 2]
    if name == "Obosh, the Preypiercer":
        return [c.name for c in nonland if int(c.cmc or 0) % 2 == 0]
    if name == "Keruga, the Macrosage":
        return [c.name for c in nonland if (c.cmc or 0) < 3]
    if name == "Lurrus of the Dream-Den":
        return [c.name for c in pool if (c.cmc or 0) > 2 and any(t in _PERMANENT_TYPES for t in c.types)]
    if name == "Jegantha, the Wellspring":
        out = []
        for c in pool:
            symbols = _SYMBOL_RE.findall(c.mana_cost.replace(" // ", ""))
            if len(set(symbols)) != len(symbols):
                out.append(c.name)
        return out
    if name == "Kaheera, the Orphanguard":
        return [
            c.name
            for c in pool
            if "Creature" in c.types
            and not _KAHEERA_TYPES & set(c.subtypes)
            and "Changeling" not in c.oracle_text
            and c.name != "Mistform Ultimus"
        ]
    if name == "Lutri, the Spellchaser":
        return [c.name for c in nonland if c.quantity > 1]
    if name == "Umori, the Collector":
        counts: Counter[str] = Counter()
        total = 0
        for c in nonland:
            total += c.quantity
            types = set(c.types) | ({"Creature"} if c.name == "Grist, the Hunger Tide" else set())
            for t in types:
                counts[t] += c.quantity
        if not counts or max(counts.values()) == total:
            return []
        shared = counts.most_common(1)[0][0]
        return [
            c.name
            for c in nonland
            if shared not in c.types and not (shared == "Creature" and c.name == "Grist, the Hunger Tide")
        ]
    if name == "Yorion, Sky Nomad":
        if size.get("expected"):
            return ["it cannot be used in a format with an exact deck size"]
        minimum = size.get("minimum")
        if minimum and size["actual"] < minimum + 20:
            return [f"the deck needs at least {minimum + 20} cards"]
        return []
    if name == "Zirda, the Dawnwaker":
        out = []
        for c in pool:
            if c.name == "Fluctuator":
                out.append(c.name)
                continue
            if (
                _is_basic(c)
                or _BASIC_LAND_TYPES & set(c.subtypes)
                or not any(t in _PERMANENT_TYPES for t in c.types)
            ):
                continue
            text = re.sub(r'"[^"]+"', "", re.sub(r"(?<! ) *\([^()]*\) *", "", c.oracle_text))
            bare = text.replace("Equipment", "").replace("Equipped", "")
            if not (any(w in text for w in _ZIRDA_WORDS) or "Equip" in bare or ":" in text):
                out.append(c.name)
        return out
    return []


def _bracket_mismatches(bracket: int | None, pool: list[DeckCard]) -> list[str]:
    if bracket not in (1, 2, 3):
        return []
    ids = {c.oracle_id for c in pool if c.oracle_id}
    changers = sorted({c.name for c in pool if c.game_changer})
    mld = sorted({c.name for c in pool if c.mass_land_denial})
    turns = sorted({c.name for c in pool if c.extra_turns})
    combos = sorted({c.name for c in pool if any(i in ids for i in c.atomic_combos)})
    out = []
    if changers and (bracket < 3 or len(changers) > 3):
        out.append(
            f"game changers ({_names(changers)})"
            if bracket < 3
            else f"more than three game changers ({_names(changers)})"
        )
    if mld:
        out.append(f"mass land denial ({_names(mld)})")
    if turns and bracket == 1:
        out.append(f"extra-turn cards ({_names(turns)})")
    if combos and bracket < 3:
        out.append(f"two-card infinite combos ({_names(combos)})")
    return out


def custom_cards_line(count: int, where: str) -> str:
    if not count:
        return ""
    return f"1 custom card is {where}" if count == 1 else f"{count:,} custom cards are {where}"


def customs_not_played(stats: dict[str, Any] | None) -> str:
    return custom_cards_line(int((stats or {}).get("custom_cards_left_out") or 0), "not played")


def deck_checks(deck: Deck, cards: list[DeckCard], commanders: list[DeckCard], qty: int) -> dict[str, Any]:
    problems: list[str] = []
    fmt = deck.format or ""
    commander_fmt = fmt in _COMMANDER_FORMATS
    zone_cards = commanders if commander_fmt else []
    in_zone = {id(c) for c in zone_cards}
    rest = [c for c in cards if id(c) not in in_zone]
    side = [c for c in deck.cards if c.categories and c.categories[0] == "Sideboard"]
    names = {c.name for c in zone_cards}

    expected = _DECK_SIZES.get(fmt)
    minimum = _MIN_SIZES.get(fmt) or (_MIN_SIZE if fmt in _CONSTRUCTED_FORMATS else None)
    if expected and "Whtz, the Bibliophile" in names:
        expected, minimum = None, expected
    if minimum:
        size: dict[str, Any] = {"actual": qty, "minimum": minimum, "ok": qty >= minimum}
        if not size["ok"]:
            problems.append(f"deck has {_cards(qty)}; {format_label(fmt)} wants at least {minimum}")
    else:
        size = {"actual": qty, "expected": expected, "ok": expected is None or qty == expected}
        if not size["ok"]:
            problems.append(f"deck has {_cards(qty)}; {format_label(fmt)} wants {expected}")

    zone: dict[str, Any] = {"count": sum(c.quantity for c in commanders), "ok": True}
    zone_problems: list[str] = []
    allowed_ident = {x for c in zone_cards for x in c.color_identity}
    if commander_fmt and fmt == "oathbreaker":
        breakers = [
            c for c in zone_cards if _is_type(c, "planeswalker") or "can be your commander" in c.oracle_text
        ]
        spells = [c for c in zone_cards if _is_type(c, "instant", "sorcery")]
        allowed_ident = {x for c in breakers for x in c.color_identity}
        if not breakers:
            zone_problems.append(
                "Oathbreaker wants an oathbreaker (a planeswalker) in the Commander category"
            )
        elif len(breakers) > 2:
            zone_problems.append("more than one oathbreaker: " + _names([c.name for c in breakers]))
        elif len(breakers) == 2 and (why := _pair_problem(*breakers)):
            zone_problems.append(why)
        if not spells:
            zone_problems.append(
                "Oathbreaker wants a signature spell (an instant or sorcery) in the Commander category"
            )
        elif breakers and len(spells) != len(breakers):
            zone_problems.append(
                f"{len(spells)} signature spells for {len(breakers)} oathbreaker(s); each oathbreaker has one"
            )
        zone["pairing"] = "oathbreaker and signature spell" if breakers and spells else "invalid"
    elif commander_fmt:
        brawl = fmt in ("brawl", "historicbrawl", "competitivebrawl", "tlr")
        if not commanders:
            zone_problems.append(
                "no card in the Commander category"
                + (
                    f" ({format_label(fmt)} wants a creature or planeswalker there)"
                    if brawl and fmt != "tlr"
                    else ""
                )
            )
        elif too_many := _zone_count_problem(zone["count"]):
            zone_problems.append(too_many)
        elif fmt == "brawl" and len(commanders) > 1:
            zone_problems.append("Standard Brawl allows one commander")
        if fmt == "competitivebrawl":
            cannot = [c.name for c in commanders if not _is_type(c, "creature", "planeswalker")]
        else:
            cannot = [
                c.name for c in commanders if not _can_lead(c, brawl=brawl, paired=len(commanders) == 2)
            ]
        if cannot:
            zone["cannot_command"] = cannot
            zone_problems.append("not a legal commander: " + ", ".join(cannot))
        if fmt != "paupercommander":
            plain = [
                c.name
                for c in commanders
                if c.name not in cannot and not any(t.lower() == "legendary" for t in c.supertypes)
            ]
            if plain:
                zone_problems.append("a commander must be legendary: " + ", ".join(plain))
        if len(commanders) == 2:
            why = _pair_problem(*commanders)
            zone["pairing"] = "invalid" if why else "partners"
            if why:
                zone_problems.append(why)
        if fmt == "duel":
            banned = [c.name for c in commanders if c.legalities.get(fmt) == "restricted"]
            if banned:
                zone_problems.append("banned as a commander in Duel Commander: " + ", ".join(banned))
        if fmt == "paupercommander":
            invalid = [c.name for c in commanders if c.is_pdh_commander is False and c.name not in cannot]
            if invalid:
                zone_problems.append(
                    "not a valid Pauper EDH commander (it must be a creature printed at uncommon): "
                    + ", ".join(invalid)
                )
            other = [
                f"{c.name} ({c.rarity.lower()} printing)"
                for c in commanders
                if c.is_pdh_commander is None and c.rarity and c.rarity.lower() != "uncommon"
            ]
            if other:
                zone["unverified"] = other
                zone["unverified_note"] = (
                    "Pauper EDH lets a creature lead if any printing of it is uncommon; "
                    "this deck uses another printing, so check the card's printings: " + ", ".join(other)
                )
    if zone_problems:
        zone["ok"] = False
        problems.extend(zone_problems)

    identity: list[dict[str, Any]] = []
    if commander_fmt and zone_cards:
        extra: set[str] = set()
        if names & _ONE_MORE_COLOUR or "Tolabow, Loch Rascal" in names:
            for c in [*cards, *side]:
                if _is_basic(c):
                    continue
                outside = set(c.color_identity) - allowed_ident
                if len(outside) == 1 and not extra:
                    extra = outside
                elif outside - extra and extra:
                    problems.append(
                        "the commander lets in one extra color only; more than one is used (" + c.name + ")"
                    )
                    break
        tolabow = "Tolabow, Loch Rascal" in names
        for c in cards:
            if _identity_exempt(names, c) or (tolabow and _is_basic(c)):
                continue
            ident = allowed_ident | (extra if not tolabow or _is_type(c, "instant", "sorcery") else set())
            outside = sorted(set(c.color_identity) - ident)
            if outside:
                identity.append({"name": c.name, "outside": outside})
        if identity:
            problems.append(
                "outside the commander's color identity: "
                + _names([f"{r['name']} ({', '.join(r['outside'])})" for r in identity])
            )

    copies_by_name: Counter[str] = Counter()
    for c in [*cards, *side]:
        copies_by_name[c.name] += c.quantity

    def over_limit(pool: list[DeckCard], limit: int) -> list[dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for c in pool:
            if _over_copy_limit(c.name, copies_by_name[c.name], limit, c.oracle_text):
                out.setdefault(c.name, {"name": c.name, "quantity": copies_by_name[c.name]})
        return list(out.values())

    singleton: list[dict[str, Any]] = []
    copies: list[dict[str, Any]] = []
    if fmt in _SINGLETON_FORMATS:
        singleton = over_limit(rest if fmt in _NO_COMMANDER else cards, 1)
        if singleton:
            problems.append("more than one copy in a singleton format: " + _names(singleton))
    elif fmt in _CONSTRUCTED_FORMATS:
        copies = over_limit([*cards, *side], _MAX_COPIES)
        if copies:
            problems.append(f"more than {_MAX_COPIES} copies: " + _names(copies))

    legality: dict[str, Any] = {"banned": [], "not_legal": [], "restricted_violations": [], "unknown": 0}
    if fmt and fmt != "custom":
        pool = rest if fmt in _NO_COMMANDER else [*cards, *side] if fmt in _CONSTRUCTED_FORMATS else cards
        seen: set[str] = set()
        for c in pool:
            status = c.legalities.get(fmt)
            if fmt == "paupercommander" and id(c) in in_zone:
                if status == "banned":
                    legality["banned"].append(c.name)
                continue
            if status is None:
                legality["unknown"] += c.quantity
            elif c.name in seen:
                continue
            elif status == "banned":
                legality["banned"].append(c.name)
            elif status == "not_legal":
                legality["not_legal"].append(c.name)
            elif status == "restricted" and fmt in _RESTRICTED_FORMATS and copies_by_name[c.name] > 1:
                legality["restricted_violations"].append({"name": c.name, "quantity": copies_by_name[c.name]})
            seen.add(c.name)
        if legality["banned"]:
            problems.append("banned: " + _names(legality["banned"]))
        if legality["not_legal"]:
            problems.append(f"not legal in {format_label(fmt)}: " + _names(legality["not_legal"]))
        if legality["restricted_violations"]:
            problems.append("restricted, more than one copy: " + _names(legality["restricted_violations"]))
    legality["ok"] = not (legality["banned"] or legality["not_legal"] or legality["restricted_violations"])

    sideboard: dict[str, Any] | None = None
    side_max = _SIDEBOARD_MAX if fmt in _CONSTRUCTED_FORMATS else _TLR_SIDEBOARD_MAX if fmt == "tlr" else None
    if side_max is not None:
        side_qty = sum(c.quantity for c in side)
        sideboard = {"count": side_qty, "maximum": side_max, "ok": side_qty <= side_max}
        if not sideboard["ok"]:
            problems.append(f"sideboard has {side_qty} cards; at most {side_max}")
    points: dict[str, Any] | None = None
    if fmt == "canlander":
        total = sum(c.canlander_points or 0 for c in rest)
        points = {"total": total, "maximum": _CANLANDER_POINTS, "ok": total <= _CANLANDER_POINTS}
        if not points["ok"]:
            problems.append(f"{total} Canadian Highlander points; at most {_CANLANDER_POINTS}")

    companions = [c for c in deck.cards if c.companion]
    companion: dict[str, Any] = {"count": len(companions), "ok": True}
    if fmt and fmt != "custom" and fmt != "gladiator":
        not_companions = [c.name for c in companions if c.name not in _COMPANIONS]
        if not_companions:
            companion["not_companions"] = not_companions
            problems.append("marked as companion but not a companion: " + ", ".join(not_companions))
        for c in companions:
            if c.name not in _COMPANIONS:
                continue
            why: list[str] = []
            if commander_fmt:
                if set(c.color_identity) - allowed_ident:
                    why.append("outside the commander's color identity")
                if copies_by_name[c.name] > 1:
                    why.append("more than one copy")
                if c.name == "Lutri, the Spellchaser":
                    why.append("banned as a companion")
            misses = _companion_misses(c.name, [*rest, *zone_cards], size)
            if misses:
                why.append("its condition is not met: " + _names(sorted(set(misses))))
            if why:
                companion.setdefault("problems", []).append({"name": c.name, "reasons": why})
                problems.append(f"companion {c.name}: " + "; ".join(why))
        companion["ok"] = not not_companions and not companion.get("problems")

    uncategorised = sorted({c.name for c in cards if not c.categories})
    family = (
        "commander"
        if commander_fmt
        else "highlander"
        if fmt in _NO_COMMANDER
        else "constructed"
        if fmt in _CONSTRUCTED_FORMATS
        else "custom"
    )
    out = {
        "format_family": family,
        "deck_size": size,
        "commander_zone": zone,
        "color_identity_violations": identity,
        "singleton_violations": singleton,
        "copy_limit_violations": copies,
        "legality": legality,
        "companion": companion,
        "uncategorised": uncategorised,
        "problems": problems,
        "ok": not problems,
        "legal": bool(fmt) and not problems,
        "legal_problems": list(problems),
    }
    if sideboard is not None:
        out["sideboard"] = sideboard
    if points is not None:
        out["canlander_points"] = points
    mismatches = (
        _bracket_mismatches(deck.edh_bracket, [*commanders, *rest, *side]) if fmt == "commander" else []
    )
    out["bracket"] = {"set": deck.edh_bracket, "ok": not mismatches}
    if mismatches:
        out["bracket"]["mismatches"] = mismatches
        problems.append(f"bracket set to {deck.edh_bracket} but the deck has " + "; ".join(mismatches))
        out["ok"] = False
    return out


def _over_copy_limit(name: str, copies: int, limit: int, oracle_text: str = "") -> bool:
    key = _match_key(name)
    if key in _BASIC_KEYS or key in _ANY_NUMBER_NAMES or _ANY_NUMBER in (oracle_text or "").lower():
        return False
    return copies > max(limit, _UP_TO.get(key, 0))


def _zone_count_problem(count: int) -> str | None:
    return f"{count} cards in the Commander category (expected 1 or 2)" if count > 2 else None


def card_legality_problems(checks: dict[str, Any] | None) -> list[dict[str, str]]:
    legality = (checks or {}).get("legality") or {}
    return (
        [{"name": str(n), "status": "banned"} for n in legality.get("banned") or []]
        + [{"name": str(n), "status": "not_legal"} for n in legality.get("not_legal") or []]
        + [
            {"name": str(r.get("name")), "status": "restricted"}
            for r in legality.get("restricted_violations") or []
            if isinstance(r, dict)
        ]
    )


def brief(stats: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(stats, dict):
        return None
    checks = stats.get("checks") if isinstance(stats.get("checks"), dict) else {}
    out = {
        "card_count": stats.get("card_count"),
        "commanders": stats.get("commanders") or [],
        "land_count": stats.get("land_count"),
        "average_mana_value": stats.get("average_mana_value"),
        "color_identity": stats.get("color_identity"),
        "price_total": stats.get("price_total"),
        "priced_cards": stats.get("priced_cards"),
        "legal": checks.get("legal"),
        "problems": list(checks.get("problems") or []),
        "bracket": (checks.get("bracket") or {}).get("set"),
        "bracket_estimate": (stats.get("bracket_estimate") or {}).get("bracket"),
        "more": "deck_stats has the curve, mana sources, type counts and every check",
    }
    if stats.get("card_data"):
        out["card_data"] = stats["card_data"]
    return out


RENAMED_KEYS = {"colour_pips": "color_pips", "colour_identity": "color_identity"}
RENAMED_KEYS["cards_colour_identity"] = "cards_color_identity"
RENAMED_CHECK_KEYS = {"colour_identity_violations": "color_identity_violations"}


def stored(stats: Any) -> Any:
    if not isinstance(stats, dict):
        return stats
    out = {RENAMED_KEYS.get(k, k): v for k, v in stats.items()}
    if isinstance(out.get("checks"), dict):
        out["checks"] = {RENAMED_CHECK_KEYS.get(k, k): v for k, v in out["checks"].items()}
    ooi = out.get("out_of_identity")
    if isinstance(ooi, dict) and isinstance(ooi.get("cards"), list):
        cards = [
            {("colors" if k == "colours" else k): v for k, v in r.items()} if isinstance(r, dict) else r
            for r in ooi["cards"]
        ]
        out["out_of_identity"] = {**ooi, "cards": cards}
    return out


def legality_problems_of(stats: dict[str, Any] | None) -> list[Any]:
    stats = stats or {}
    checks = stats.get("checks")
    if isinstance(checks, dict) and isinstance(checks.get("legality"), dict):
        return card_legality_problems(checks)
    return list(stats.get("legality_problems") or [])


def compute_from_text(cards: list[ListCard]) -> dict[str, Any]:
    main = [c for c in cards if c.zone == "main"]
    side = [c for c in cards if c.zone != "main"]
    commanders = [c.name for c in main if "Commander" in c.categories]
    qty = sum(c.quantity for c in main)
    problems: list[str] = []
    dupes = singleton_from_counts(counts_from_text(cards))
    if commanders and dupes:
        problems.append("more than one copy in a singleton format: " + _names(dupes))
    if commanders and (size := size_problem("commander", qty)):
        problems.append(size)
    if too_many := _zone_count_problem(len(commanders)):
        problems.append(too_many)
    uncategorised = sorted({c.name for c in main if not c.categories})
    return {
        "card_count": qty,
        "distinct": len({c.name for c in main}),
        "sideboard_count": sum(c.quantity for c in side),
        "commanders": list(dict.fromkeys(commanders)),
        "card_data": "unavailable",
        "checks": {
            "deck_size": {
                "actual": qty,
                "expected": 100 if commanders else None,
                "ok": not commanders or qty == 100,
            },
            "commander_zone": {"count": len(commanders), "ok": len(commanders) <= 2},
            "singleton_violations": dupes if commanders else [],
            "uncategorised": uncategorised,
            "problems": problems,
            "ok": not problems,
        },
    }


def counts_from_text(cards: list[ListCard]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cards:
        if c.zone == "main":
            out[c.name] = out.get(c.name, 0) + c.quantity
    return out


def singleton_from_counts(counts: dict[str, int]) -> list[dict[str, Any]]:
    return [{"name": name, "quantity": n} for name, n in counts.items() if _over_copy_limit(name, n, 1)]


def validation_gateway_checks(decklist: str) -> tuple[list[dict[str, Any]], str] | None:
    try:
        cards = parse_decklist(decklist)
    except (DecklistError, ValueError):
        return None
    dupes = singleton_from_counts(counts_from_text(cards))
    body = (
        "**more than one copy (singleton):** " + _names(dupes, 30)
        if dupes
        else "Singleton: no card has more than one copy."
    )
    return dupes, (
        "## Gateway checks\n"
        + body
        + "\nCopies are counted by name over every line; basic lands and the cards a deck may hold "
        "any number of are exempt. Banned cards and the other format rules: deck_stats on the deck."
    )


def _counts(deck: Deck | dict[str, int]) -> dict[str, int]:
    return deck.counts_by_name() if isinstance(deck, Deck) else dict(deck)


_BASIC_KEYS = {
    n.casefold()
    for n in (
        "Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes",
        "Snow-Covered Plains", "Snow-Covered Island", "Snow-Covered Swamp",
        "Snow-Covered Mountain", "Snow-Covered Forest", "Snow-Covered Wastes",
    )
}  # fmt: skip


def _match_key(name: str) -> str:
    return name.split(" // ", 1)[0].strip().casefold()


def is_basic_land(name: str) -> bool:
    return _match_key(name) in _BASIC_KEYS


def _one_name_per_card(counts: dict[str, int]) -> tuple[dict[str, str], dict[str, int]]:
    names: dict[str, str] = {}
    out: dict[str, int] = {}
    for name, n in counts.items():
        shown = names.setdefault(_match_key(name), name)
        out[shown] = out.get(shown, 0) + n
    return names, out


def copies_taken_out(result: dict[str, Any]) -> list[dict[str, Any]]:
    fewer = [
        {"name": r["name"], "quantity": r["before"] - r["after"]}
        for r in result["changed"]
        if r["before"] > r["after"]
    ]
    return sorted(result["removed"] + fewer, key=lambda r: _match_key(r["name"]))


def copies_put_in(result: dict[str, Any]) -> list[dict[str, Any]]:
    more = [
        {"name": r["name"], "quantity": r["after"] - r["before"]}
        for r in result["changed"]
        if r["after"] > r["before"]
    ]
    return sorted(result["added"] + more, key=lambda r: _match_key(r["name"]))


def compare(before: Deck | dict[str, int], after: Deck | dict[str, int]) -> dict[str, Any]:
    ka, a = _one_name_per_card(_counts(before))
    kb, b = _one_name_per_card(_counts(after))
    added = [{"name": kb[k], "quantity": b[kb[k]]} for k in sorted(kb) if k not in ka]
    removed = [{"name": ka[k], "quantity": a[ka[k]]} for k in sorted(ka) if k not in kb]
    changed = [
        {"name": kb[k], "before": a[ka[k]], "after": b[kb[k]]}
        for k in sorted(ka)
        if k in kb and a[ka[k]] != b[kb[k]]
    ]
    out: dict[str, Any] = {"added": added, "removed": removed, "changed": changed}
    before_size, after_size = sum(a.values()), sum(b.values())
    cut_cards = sum(r["quantity"] for r in copies_taken_out(out) if not is_basic_land(r["name"]))
    add_cards = sum(r["quantity"] for r in copies_put_in(out) if not is_basic_land(r["name"]))
    pct = lambda n, size: round(n / size * 100) if size else 0  # noqa: E731
    out["summary"] = {
        "before_size": before_size,
        "after_size": after_size,
        "cut": cut_cards,
        "added": add_cards,
        "kept": sum(min(a[ka[k]], b[kb[k]]) for k in ka if k in kb and k not in _BASIC_KEYS),
        "cut_pct": pct(cut_cards, before_size),
        "added_pct": pct(add_cards, after_size),
        "basic_land_changes": [
            {
                "name": (kb.get(k) or ka[k]),
                "before": a.get(ka.get(k, ""), 0),
                "after": b.get(kb.get(k, ""), 0),
            }
            for k in sorted(set(ka) | set(kb))
            if k in _BASIC_KEYS and a.get(ka.get(k, ""), 0) != b.get(kb.get(k, ""), 0)
        ],
    }
    if isinstance(before, Deck) and isinstance(after, Deck):
        sb, sa = compute(before), compute(after)
        delta: dict[str, float | int | None] = {}
        for key in _NUMERIC_STATS:
            x, y = sb.get(key), sa.get(key)
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                d = y - x
                delta[key] = d if isinstance(d, int) else _round(d)
            else:
                delta[key] = None
        out["stats_delta"] = delta
    return out
