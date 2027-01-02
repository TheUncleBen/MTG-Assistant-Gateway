from __future__ import annotations

import calendar
import json
import math
import re
import time
import unicodedata
from collections import Counter
from typing import Any
from urllib.parse import urlencode

from . import needs_scripts, ui, waiting_strip
from . import searchpanel as sp
from .archidekt import (
    FORMAT_NAMES,
    VOTE_DOWN,
    VOTE_UP,
    CustomDeckCard,
    Deck,
    DeckCard,
    featured_scryfall_id,
    format_label,
    front_face,
    rich_text,
    shown_label,
)
from .bracket_view import banner_bracket_html, checks_bracket_row, deck_card_bracket_text, stats_bracket_html
from .deck_stats import (
    CURVE_BUCKETS,
    PRIMARY_TYPES,
    WUBRG,
    auto_category,
    colour_letter,
    copies_put_in,
    copies_taken_out,
    curve_bucket,
    custom_cards_line,
    is_basic_land,
    is_land,
    mana_pips,
    mana_value,
    primary_category,
    primary_type,
)
from .decks import DELETE_KEPT_NOTE, category_keys, mana_value_text, split_label
from .export_formats import EDHPLAY_URL
from .mana import mana_html as _mana_html
from .mana import pip_html, rules_html
from .saves import form_number
from .theme import SPINNER, UNPRICED_TILE_HTML, card_size_control, esc, icon, plural
from .views import cards_by_category

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SYMBOL = re.compile(r"\{([^{}]+)\}")

VIEWS = {
    "text": "Text",
    "table": "Table",
    "brewer": "Brewer",
    "stacks": "Stacks",
    "scroll": "Scroll",
    "grid": "Grid",
}
PICTURE_VIEWS = ("stacks", "scroll", "grid")
GROUPS = {
    "category": "Categories",
    "type": "Type",
    "mv": "Mana value",
    "color": "Color",
    "rarity": "Rarity",
    "none": "Full deck",
}
SORTS = {
    "name": "Alphabet",
    "mv": "Mana value",
    "type": "Type",
    "price": "Price",
    "color": "Color",
    "rarity": "Rarity",
    "salt": "Salt",
    "edhrec": "EDHREC rank",
}
COLOUR_NAMES = {"W": "White", "U": "Blue", "B": "Black", "R": "Red", "G": "Green", "C": "Colorless"}
TYPE_ORDER = list(PRIMARY_TYPES)
RARITY_ORDER = {"mythic": 0, "rare": 1, "uncommon": 2, "common": 3, "special": 4}


def image_url(uid: str | None, size: str = "normal", face: str = "front") -> str | None:
    if not uid or not _UUID.fullmatch(uid):
        return None
    return f"https://cards.scryfall.io/{size}/{face}/{uid[0]}/{uid[1]}/{uid}.jpg"


BACK_FACE_LAYOUTS = frozenset(
    {"transform", "modal_dfc", "double_faced_token", "reversible_card", "art_series"}
)


def print_label(set_code: str | None, number: str | None) -> str:
    code = (set_code or "").upper()
    return f"{code} #{number}" if code and number else code


def card_image(card: DeckCard, size: str = "normal") -> str | None:
    return image_url(getattr(card, "scryfall_uid", "") or None, size)


def card_back_image(card: DeckCard, size: str = "normal") -> str | None:
    if getattr(card, "layout", "") not in BACK_FACE_LAYOUTS:
        return None
    return image_url(getattr(card, "scryfall_uid", "") or None, size, "back")


def shown_image(card: DeckCard, size: str = "normal") -> str | None:
    if getattr(card, "flipped_default", False):
        back = card_back_image(card, size)
        if back:
            return back
    return card_image(card, size)


def mana_html(cost: str) -> str:
    return _mana_html(cost)


def money(value: float | None) -> str:
    return "–" if value is None else f"${value:,.2f}"


UNPRICED = "Not priced yet"
NO_PRICE = f"<span class='muted' role='img' aria-label='{UNPRICED}' title='{UNPRICED}'>–</span>"


def est_cost_html(stats: dict[str, Any], *, tile: bool = False) -> str:
    if not stats.get("priced_cards"):
        if tile:
            return UNPRICED_TILE_HTML
        return f"<span class='muted unpriced' title='No prices from Archidekt yet'>{UNPRICED}</span>"
    return money(stats.get("price_total"))


def iso_ts(iso: str) -> int | None:
    if not iso:
        return None
    try:
        return calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def colour_group(card: DeckCard) -> str:
    cols = [c for c in WUBRG if c in {colour_letter(x) for x in card.colors}]
    if not cols:
        return "Colorless" if not is_land(card) else "Land"
    return "Multicolor" if len(cols) > 1 else COLOUR_NAMES[cols[0]]


def mv_group(card: DeckCard) -> str:
    mv = mana_value(card)
    if is_land(card):
        return "Land"
    if mv is None:
        return "No mana value"
    return f"{int(mv) if mv == int(mv) else mv} mana value"


def _mv_or(card: DeckCard, default: float) -> float:
    mv = mana_value(card)
    return default if mv is None else mv


def _colour_rank(card: DeckCard) -> tuple[int, str]:
    cols = [c for c in WUBRG if c in {colour_letter(x) for x in card.colors}]
    if not cols:
        return (6 if not is_land(card) else 7, card.name.lower())
    return (WUBRG.index(cols[0]) if len(cols) == 1 else 5, card.name.lower())


def sort_cards(cards: list[DeckCard], key: str) -> list[DeckCard]:
    if key == "mv":
        return sorted(cards, key=lambda c: (is_land(c), _mv_or(c, 99), c.name.lower()))
    if key == "type":
        rank = {t: i for i, t in enumerate(TYPE_ORDER)}
        return sorted(cards, key=lambda c: (rank.get(primary_type(c), 99), c.name.lower()))
    if key == "price":
        return sorted(cards, key=lambda c: (-(c.price or 0), c.name.lower()))
    if key == "color":
        return sorted(cards, key=_colour_rank)
    if key == "rarity":
        return sorted(cards, key=lambda c: (RARITY_ORDER.get(c.rarity.lower(), 9), c.name.lower()))
    if key == "salt":
        return sorted(cards, key=lambda c: (-(c.salt or 0), c.name.lower()))
    if key == "edhrec":
        return sorted(
            cards, key=lambda c: (c.edhrec_rank if c.edhrec_rank is not None else 10**9, c.name.lower())
        )
    return sorted(cards, key=lambda c: c.name.lower())


SIDE_GROUP = "Maybeboard / Sideboard"


def group_cards(deck: Deck, group: str, sort: str, q: str = "") -> list[tuple[str, list[DeckCard]]]:
    needle = q.strip().lower()

    def keep(c: DeckCard) -> bool:
        if not needle:
            return True
        hay = " ".join([c.name, " ".join(c.types), " ".join(c.subtypes), c.set_code]).lower()
        return needle in hay

    if group == "category":
        groups = [(name, [c for c in cards if keep(c)]) for name, cards in cards_by_category(deck)]
        return [(n, sort_cards(cs, sort)) for n, cs in groups if cs]
    cards = [c for c in deck.cards if keep(c)]
    buckets: dict[str, list[DeckCard]] = {}
    if group == "none":
        buckets["Deck"] = [c for c in cards if deck.in_deck(c)]
        buckets[SIDE_GROUP] = [c for c in cards if not deck.in_deck(c)]
        return [(n, sort_cards(cs, sort)) for n, cs in buckets.items() if cs]
    for c in cards:
        if not deck.in_deck(c):
            key = SIDE_GROUP
        elif group == "type":
            key = primary_type(c)
        elif group == "mv":
            key = mv_group(c)
        elif group == "color":
            key = colour_group(c)
        elif group == "rarity":
            key = (c.rarity or "unknown").capitalize()
        else:
            key = "Deck"
        buckets.setdefault(key, []).append(c)

    def order(name: str) -> tuple[int, Any]:
        if name == SIDE_GROUP:
            return (1000, name)
        if group == "type":
            return (TYPE_ORDER.index(name) if name in TYPE_ORDER else 50, name)
        if group == "mv":
            if name == "Land":
                return (98, name)
            if name == "No mana value":
                return (99, name)
            return (0, float(name.split()[0]))
        if group == "color":
            seq = ["White", "Blue", "Black", "Red", "Green", "Multicolor", "Colorless", "Land"]
            return (seq.index(name) if name in seq else 50, name)
        if group == "rarity":
            return (RARITY_ORDER.get(name.lower(), 9), name)
        return (0, name)

    return [(n, sort_cards(buckets[n], sort)) for n in sorted(buckets, key=order)]


def avatar_html(name: str, size: str = "lg") -> str:
    initial = (name or "?").strip()[:1].upper() or "?"
    return f"<span class='avatar {size}' aria-hidden='true'>{esc(initial)}</span>"


def featured(deck: Deck) -> DeckCard | None:
    chosen = featured_scryfall_id(deck.featured)
    if chosen:
        for c in deck.cards:
            if c.scryfall_uid.lower() == chosen.lower() and card_image(c):
                return c
    for c in deck.cards:
        if "Commander" in c.categories and card_image(c):
            return c
    for c in deck.cards:
        if card_image(c):
            return c
    return None


def legal_problems(stats: dict[str, Any] | None) -> list[str]:
    stats = stats or {}
    checks = stats.get("checks")
    if isinstance(checks, dict) and "legal_problems" in checks:
        return [str(p) for p in checks["legal_problems"]]
    return [
        f"{p.get('name')} ({p.get('status')})" if isinstance(p, dict) else str(p)
        for p in stats.get("legality_problems") or []
    ]


def legality_chip_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    problems = legal_problems(stats)
    if not deck.format or (deck.format == "custom" and not problems):
        return ""
    if not problems:
        return (
            f"<span class='legal ok' title='Legal in {esc(format_label(deck.format))}'>"
            f"{icon('check')} Legality</span>"
        )
    title = plural(len(problems), "problem") + ": " + "; ".join(problems)
    return f"<span class='legal bad' title='{esc(title)}'>{icon('x')} Legality</span>"


def deck_title(deck: Deck) -> str:
    return deck.name or UNNAMED_DECK


def updated_when(iso: str) -> str:
    if not iso:
        return ""
    try:
        ts = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return ""
    return ui.when(ts)


def salt_text(stats: dict[str, Any] | None) -> str:
    salt = (stats or {}).get("salt_total")
    return "–" if salt is None else f"{float(salt):.1f}"


def banner_html(
    deck: Deck,
    stats: dict[str, Any] | None,
    *,
    own: bool,
    csrf: str | None,
    writes_enabled: bool,
    forge_on: bool = False,
    waiting: int = 0,
    making: bool = False,
) -> str:
    stats = stats or {}
    art = featured(deck)
    art_url = card_image(art, "art_crop") if art else None
    style = f" style=\"--art:url('{esc(art_url)}')\"" if art_url else ""
    legality = legality_chip_html(deck, stats)
    privacy = (
        f"<span class='privacy' title='Private deck'>{icon('eye-off')}"
        "<span class='sr-only'>Private deck</span></span>"
        if deck.private
        else f"<span class='privacy' title='Unlisted deck'>{icon('eye-off')}"
        "<span class='sr-only'>Unlisted deck</span></span>"
        if deck.unlisted
        else ""
    )
    brackets = banner_bracket_html(deck, stats)
    salt = salt_text(stats)
    pills = "".join(f"<span class='pill' title='{esc(t)}'>{esc(t)}</span>" for t in deck.tags)
    tags = f"<div class='tags'>{icon('tag')} {pills}</div>" if deck.tags else ""
    csrf_in = f"<input type='hidden' name='csrf' value='{esc(csrf)}'>" if csrf else ""
    did = esc(deck.id)
    title = deck_title(deck)
    primary = ""
    if csrf:
        primary += (
            f"<button type='submit' form='clonef' class='btn' {ui.box_open_attr('clone')} "
            "title='Copy this deck into your own Archidekt account'>"
            f"{icon('clone')} Clone deck</button>"
        )
    test = [
        "<div class='head'>On the gateway</div>"
        f"<a href='/decks/{did}/goldfish' title='Shuffle, draw an opening hand and play turns by hand, "
        f"here on the gateway'>{icon('layers')} Goldfish</a>"
    ]
    if csrf:
        test.append(
            f"<form method='post' action='/decks/{did}/report' id='fullf'>{csrf_in}"
            "<button type='submit' data-busy-label='Testing…' title='The solo test (300 games, no "
            "opponents), a legality check and the deck statistics, plus Forge games against precons when "
            "Forge is on and the deck has a commander; saved under History. The report opens at once and "
            f"fills in as each part finishes.'>{icon('stats')} Run test"
            "</button></form>"
        )
    if csrf and forge_on:
        test.append(
            f"<form method='post' action='/decks/{did}/report' id='solof'>{csrf_in}"
            "<input type='hidden' name='forge' value='0'>"
            "<button type='submit' data-busy-label='Testing…' title='The same run without Forge games: "
            f"the solo test, the legality check and the statistics'>{icon('stats')} "
            "Solo test only</button></form>"
        )
    test.append(
        "<div class='sep'></div><div class='head'>On other sites</div>"
        f"<a href='https://archidekt.com/playtester-v2/{did}' target='_blank' rel='noreferrer noopener' "
        "title='Draw and play this deck by hand in Archidekt&#39;s playtester, in a new tab' "
        f"data-test='playtest'>{icon('play')} Playtest on Archidekt</a>"
        f"<a href='{EDHPLAY_URL}' target='_blank' rel='noreferrer noopener' data-edhplay "
        f"data-src='/decks/{did}/edhplay.json' title='Copy this deck list and open EDHPlay to play it "
        f"online'>{icon('play')} Play on EDHPlay</a>"
    )
    primary += (
        f"<details class='dd decktest'><summary class='btn'>{icon('play')} Test and play</summary>"
        f"<div class='menu left'>{''.join(test)}</div></details>"
    )
    more_items = []
    if own and csrf:
        more_items.append(f"<a href='/decks/{did}/settings'>{icon('settings')} Deck settings</a>")
    more_items.append(f"<a href='/decks/{did}#stats'>{icon('stats')} Deck stats</a>")
    more_items.append(f"<a href='/reports?deck_id={did}'>{icon('report')} Deck reports</a>")
    more_items.append(
        f"<a href='/decks/{did}/compare' {ui.box_open_attr('compare')}>{icon('swap')} Compare with…</a>"
    )
    more_items.append(f"<a href='/history?deck_id={did}'>{icon('history')} History</a>")
    more_items.append(
        f"<a href='/decks/{did}/export' {ui.box_open_attr('export')}>{icon('download')} Export…</a>"
    )
    more_items.append(
        f"<a href='https://archidekt.com/decks/{did}' target='_blank' rel='noreferrer noopener'>"
        f"{icon('external')} Open on Archidekt</a>"
    )
    if own and csrf:
        more_items.append(
            f"<a class='danger' href='/decks/{did}/delete' {ui.box_open_attr('delete')}>{icon('trash')} "
            "Delete deck…</a>"
        )
    more = (
        f"<details class='dd deckmore'><summary class='btn'>{icon('more')} More</summary>"
        f"<div class='menu left'>{''.join(more_items)}</div></details>"
    )
    writes_note = (
        f"<p class='small notags'>{WRITES_OFF_TITLE}; edits can be proposed and reviewed but not applied.</p>"
        if own and not writes_enabled
        else ""
    )
    when = updated_when(deck.updated_at)
    size = stats.get("card_count", sum(c.quantity for c in deck.main_cards))
    owner_sm = (
        f"<a class='owner-sm sm' href='/users/{esc(deck.owner)}' title='{esc(deck.owner)}: public decks'>"
        f"{ui.whole_tokens(deck.owner or 'unknown')}</a>"
    )
    thumb = (
        f"<img class='thumb' src='{esc(art_url)}' alt='' loading='lazy' decoding='async'>" if art_url else ""
    )
    rows = (
        "<div class='rows'><div class='row'>"
        + owner_sm
        + (f"<span>{when}</span>" if when else "")
        + f"<span class='lg'>{plural(stats.get('distinct', 0), 'distinct card')}</span>"
        "</div><div class='row'>"
        f"<span class='fmt{'' if deck.format else ' unset'}'>{esc(format_label(deck.format))}</span>"
        f"{legality}{brackets}"
        f"<span class='sm'>{plural(size, 'card')}</span>"
        "</div><div class='row'>"
        f"<span class='lg'>Size: {size}</span>"
        f"<span class='cost'{'' if stats.get('priced_cards') else ' hidden'}>"
        "<span class='lg'>Est cost: </span><span class='sm'>Est </span>"
        f"<b class='orange'>{est_cost_html(stats)}</b><span class='lg'> (Archidekt prices)</span></span>"
        f"<span class='salt'{'' if (stats.get('salt_total') or 0) > 0 else ' hidden'}>"
        "<span class='lg'>Salt sum: </span><span class='sm'>Salt </span>"
        f"<b class='orange'>{esc(salt)}</b></span>"
        "</div></div>"
    )
    data = (
        f" data-deck-id='{did}' data-deck-name='{esc(title)}' data-own='{1 if own and csrf else 0}'"
        f" data-can='{1 if csrf else 0}' data-forge='{1 if forge_on and csrf else 0}'"
        + (" data-privacy='private'" if deck.private else " data-privacy='unlisted'" if deck.unlisted else "")
        + (" data-making='1'" if making else "")
    )
    return (
        f"<section class='banner{'' if art_url else ' noart'}'{style}{data} aria-label='Deck: {esc(title)}'>"
        "<div class='shade'><div class='content'>"
        f"<div class='strip'{style}></div>"
        f"<a class='owner' href='/users/{esc(deck.owner)}' title='{esc(deck.owner)}: public decks'>"
        f"{avatar_html(deck.owner)}<span class='uname'>{ui.whole_tokens(deck.owner or 'unknown')}</span></a>"
        "<div class='info'>"
        f"<div class='top'>{thumb}<div class='titles'>"
        + ui.title(
            f"{privacy}<span title='{esc(title)}'>{esc(title)}</span>",
            cls="deckname" if deck.name else "deckname unnamed",
        )
        + f"{rows}</div></div>"
        f"{tags}"
        f"<div class='controls'><div class='primary'>{primary}{more}</div></div>{writes_note}"
        f"{social_html(deck, own=own, writes_enabled=writes_enabled, waiting=waiting) if csrf else ''}"
        "</div>"
        "</div></div></section>"
    )


UNNAMED_DECK = "Unnamed deck"
INDENT = "\u2003"
DECK_BOXES = ("export", "delete", "compare", "clone")
EXPORT_FILES = (
    ("export.archidekt.txt", "Archidekt .txt"),
    ("export.txt", "Plain .txt"),
    ("export.csv", ".csv"),
    ("export.json", ".json"),
    ("export.arena.txt", "Arena .txt"),
    ("export.dek", "MTGO .dek"),
    ("export.pdf", "PDF"),
)


EXPORT_LOSES = {
    "exp-arch": "Without the companion mark, notes, own mana values and chosen back faces.",
    "exp-main": "Names and counts only, without the maybeboard.",
    "exp-side": "Without tags, the companion mark, notes, own mana values and chosen back faces.",
}


def _export_pane(key: str, short: str, title: str, text: str, *, current: bool) -> str:
    return (
        f"<div class='xpane ui-tafade' data-pane='{key}'{'' if current else ' hidden'}>"
        f"<noscript><h3>{esc(short)}</h3></noscript>"
        f"<span class='sr-only' id='{key}-status' role='status' aria-live='polite'></span>"
        f"<p class='muted small xlost'>{EXPORT_LOSES[key]}</p>"
        f"<textarea id='{key}' rows='{min(18, text.count(chr(10)) + 2)}' readonly aria-label='{title}'>"
        f"{esc(text)}</textarea></div>"
    )


def _export_copy(key: str, *, current: bool) -> str:
    return (
        f"<button type='button' class='primary copybtn' data-copy='{key}' data-pane-btn='{key}' "
        f"aria-describedby='{key}-status'{'' if current else ' hidden'}>{icon('copy')} "
        "<span class='label'>Copy</span></button>"
    )


def export_box_html(deck: Deck, *, open: bool = False, pdf: bool = False) -> str:
    from .decks import deck_to_archidekt_text, deck_to_text
    from .export_formats import to_plain

    did = esc(deck.id)
    main = to_plain(deck)
    side = deck_to_text(deck, zone="side")
    arch = deck_to_archidekt_text(deck)
    tabs = [("exp-arch", "Archidekt text", "Archidekt import text", arch)]
    tabs.append(("exp-main", "Plain list", "Plain deck list", main))
    if side:
        tabs.append(("exp-side", "Side and maybe", "Sideboard and maybeboard", side))
    tablist = (
        "".join(
            f"<button type='button' role='tab' aria-selected='{'true' if i == 0 else 'false'}' "
            f"aria-controls='{key}-pane' data-tab='{key}'>{esc(short)}</button>"
            for i, (key, short, _long, _text) in enumerate(tabs)
        )
        + "<button type='button' role='tab' aria-selected='false' data-tab='exp-files'>Files</button>"
    )
    panes = "".join(
        _export_pane(key, short, long, text, current=i == 0)
        for i, (key, short, long, text) in enumerate(tabs)
    )
    files = "".join(
        f"<a class='btn' href='/decks/{did}/{path}' download>{icon('download')} {esc(label)}</a>"
        for path, label in EXPORT_FILES
    )
    if pdf:
        files += (
            f"<a class='btn regpdf' href='/decks/{did}/registration' {ui.box_open_attr('pdf')}>"
            f"{icon('pdf')} Registration PDF…</a>"
        )
    panes += (
        "<div class='xpane ui-tafade' data-pane='exp-files' hidden><noscript><h3>Files</h3></noscript>"
        "<p class='muted small'>Each file holds the deck as read now.</p>"
        "<p class='muted small xlost'>Plain .txt and MTGO .dek: names and counts only, without the "
        "maybeboard.</p>"
        "<p class='muted small xlost'>Arena .txt: without categories, finishes, tags, notes, own "
        "mana values, chosen back faces and the maybeboard (a companion stays).</p>"
        f"<p class='muted small xlost'>Archidekt .txt: {EXPORT_LOSES['exp-arch'].lower()}</p>"
        f"<div class='files'>{files}</div></div>"
    )
    body = f"<div class='hubseg segc xtabs' role='tablist' aria-label='Export'>{tablist}</div>"
    customs = custom_cards_line(sum(c.quantity for c in deck.custom_cards), "only in the .json file")
    if customs:
        body += f"<p class='muted small xcustom'>{customs}</p>"
    body += panes
    body += ui.all_panes_without_scripts("export")
    return ui.box(
        "export",
        f"Export “{deck_title(deck)}”",
        body,
        actions=[ui.box_button("Close", cancel=True)]
        + [_export_copy(key, current=i == 0) for i, (key, _short, _long, _text) in enumerate(tabs)],
        wide=True,
        open=open,
        close_href=f"/decks/{did}",
    )


def delete_box_html(
    deck: Deck, csrf: str | None, *, backups: bool, open: bool = False, error: str = ""
) -> str:
    did = esc(deck.id)
    title = deck_title(deck)
    n = sum(c.quantity for c in deck.cards if deck.in_deck(c))
    undo = DELETE_KEPT_NOTE
    hint = "Deck name|Name" if "|" in title else f"{title}|Deck name|Name"
    body = (
        (ui.notice(error, "error", role="alert") if error else "")
        + f"<form id='delf' method='post' action='/decks/{did}/delete' class='deleteform'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        f"<p>This deletes the deck ({plural(n, 'card')}) from your Archidekt account. {esc(undo)}</p>"
        "<div class='field'><label for='typed' id='typed-why'>Type the deck's name to confirm</label>"
        f"<input id='typed' type='text' name='name' autocomplete='off' required maxlength='200' "
        f"{ui.hint_attrs(hint)} data-typed='{esc(title)}'></div></form>"
    )
    return ui.box(
        "delete",
        f"Delete “{title}”?",
        body,
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Delete this deck", kind="danger-solid", form="delf", icon_name="trash"),
        ],
        open=open,
        close_href=f"/decks/{did}",
    )


def compare_box_html(deck: Deck, *, open: bool = False) -> str:
    did = esc(deck.id)
    body = (
        f"<form id='cmpf' method='get' action='/decks/{did}/compare' class='stack' "
        f"data-draft='compare:{did}'>"
        "<div class='field'><label for='cmp-with'>Archidekt deck</label>"
        "<input id='cmp-with' type='text' name='with' "
        + ui.hint_attrs("Archidekt link or deck ID|Link or deck ID|Link or ID")
        + " autocomplete='off'></div>"
        "<details class='fold'><summary class='fold-btn'>Paste a deck list instead</summary>"
        "<textarea name='paste' rows='5' aria-label='Paste a deck list' "
        "placeholder='1 Sol Ring&#10;1 Arcane Signet'></textarea></details></form>"
    )
    return ui.box(
        "compare",
        f"Compare “{deck_title(deck)}” with",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Compare", kind="primary", form="cmpf", icon_name="swap"),
        ],
        open=open,
        close_href=f"/decks/{did}",
    )


def folder_options_html(folders: dict[str, Any] | None, chosen: str) -> str:
    opts = "<option value=''" + (" selected" if not chosen else "") + ">No folder</option>"
    if folders is None and chosen:
        return opts + f"<option value='{esc(chosen)}' selected>The folder you chose</option>"
    for f in (folders or {}).get("folders", []):
        if f.get("backup") or not f.get("depth"):
            continue
        fid = str(f["id"])
        opts += (
            f"<option value='{esc(fid)}'{' selected' if chosen == fid else ''}>"
            f"{esc(INDENT * (int(f['depth']) - 1) + str(f['name']))}</option>"
        )
    return opts


def clone_box_html(
    deck: Deck,
    csrf: str | None,
    folders: dict[str, Any] | None,
    *,
    open: bool = False,
    error: str = "",
    values: dict[str, str] | None = None,
) -> str:
    did = esc(deck.id)
    v = values or {}
    from .deck_extras import quiet_line

    name = v.get("name") if v.get("name") is not None else f"Copy of - {deck_title(deck)}"
    opts = folder_options_html(folders, v.get("folder_id", ""))
    body = (
        (ui.notice(error, "error", role="alert") if error else "")
        + f"<form id='clonef' method='post' action='/decks/{did}/clone' class='stack'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>{form_number()}"
        "<div class='field'><label for='clone-name'>Name of the copy</label>"
        f"<input id='clone-name' type='text' name='name' value='{esc(name)}' maxlength='200' required></div>"
        "<div class='field'><label for='clone-folder'>Folder</label>"
        f"<span class='sel'><select id='clone-folder' name='folder_id'>{opts}</select></span></div>"
        + quiet_line("eye-off", "Private copy in your Archidekt account.")
        + "</form>"
    )
    return ui.box(
        "clone",
        f"Clone “{deck_title(deck)}”",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Clone deck", kind="primary", form="clonef", icon_name="clone"),
        ],
        open=open,
        close_href=f"/decks/{did}",
    )


def deck_boxes_html(
    deck: Deck,
    *,
    own: bool,
    csrf: str | None,
    backups: bool,
    folders: dict[str, Any] | None = None,
    open_box: str = "",
    box_error: str = "",
    box_values: dict[str, str] | None = None,
) -> str:
    if not csrf:
        return ""
    out = export_box_html(deck, open=open_box == "export", pdf=own)
    out += compare_box_html(deck, open=open_box == "compare")
    out += clone_box_html(
        deck,
        csrf,
        folders,
        open=open_box == "clone",
        error=box_error if open_box == "clone" else "",
        values=box_values if open_box == "clone" else None,
    )
    if own:
        out += delete_box_html(
            deck,
            csrf,
            backups=backups,
            open=open_box == "delete",
            error=box_error if open_box == "delete" else "",
        )
    return out


WRITES_OFF_TITLE = "Archidekt writes are switched off on this gateway"
WRITES_OFF_LINE = "Archidekt writes are switched off on this gateway, so these buttons are off."
WRITES_OFF_FOLLOW = "Archidekt writes are switched off on this gateway, so following can't be changed here."


def social_html(deck: Deck, *, own: bool, writes_enabled: bool = True, waiting: int = 0) -> str:
    did = esc(deck.id)

    def title(text: str) -> str:
        return f" title='{text}'" if writes_enabled else f" disabled title='{WRITES_OFF_TITLE}'"

    liked = deck.user_vote == VOTE_UP
    down = deck.user_vote == VOTE_DOWN
    like_tip = (
        "You voted this deck down"
        if down
        else "You like this deck"
        if liked
        else "Like this deck on Archidekt"
    )
    like = (
        f"<button type='button' class='soc{' on' if liked else ''}' data-social='vote' "
        f"data-state='{deck.user_vote}' aria-pressed='{'true' if liked else 'false'}'"
        f"{title(like_tip)}>"
        f"{icon('heart')}<b class='n'{'' if deck.points else ' hidden'}>{deck.points}</b>"
        f"<span>{'Voted down' if down else 'Liked' if liked else 'Like'}</span></button>"
    )
    marked = deck.bookmarked
    bookmark = (
        f"<button type='button' class='soc{' on' if marked else ''}' data-social='bookmark' "
        f"data-state='{1 if marked else 0}' aria-pressed='{'true' if marked else 'false'}'"
        f"{title('Bookmarked on Archidekt' if marked else 'Bookmark this deck on Archidekt')}>"
        f"{icon('bookmark')}<span>{'Bookmarked' if marked else 'Bookmark'}</span></button>"
    )
    follow = (
        f"<button type='button' class='soc' data-social='follow' data-user='{esc(deck.owner_id)}' "
        f"data-name='{esc(deck.owner)}' data-state='unknown'"
        f"{title('Follow ' + esc(deck.owner) + ' on Archidekt')}>"
        f"{icon('follow')}<span>Follow "
        f"{esc(deck.owner).replace('_', '_<wbr>')}</span></button>"
        if deck.owner_id and not own
        else ""
    )
    comments = (
        f"<a class='soc' href='#comments' data-social='comments'>{icon('comment')}<span>Comments</span></a>"
    )
    proposals = (
        f"<a class='soc prop' href='/proposals?deck_id={did}' {ui.box_open_attr('proposals')}>"
        f"{icon('proposals')}<span>Proposals</span>"
        + (f"<b class='nb'>{waiting}</b><span class='sr-only'> waiting</span>" if waiting else "")
        + "</a>"
    )
    off = "" if writes_enabled else " data-writes='off' aria-describedby='social-off'"
    return (
        f"<div class='social' role='group' data-deck='{did}' aria-label='Deck actions'{off}>"
        f"{like}{bookmark}{comments}{proposals}{follow}</div>"
        + (
            ""
            if writes_enabled
            else f"<p class='social-off muted small' id='social-off'>{WRITES_OFF_LINE}</p>"
        )
    )


def public_words(what: str, me_name: str = "") -> str:
    who = f"“{me_name}”" if me_name else "your Archidekt name"
    return f"Public under {who}. An assistant's {what} always waits for you to confirm."


def new_comment_html(
    what: str,
    *,
    draft: str,
    label: str,
    placeholder: str,
    me_name: str = "",
    attrs: str = "",
    csrf: str | None = None,
    tools: str = "",
) -> str:
    token = f"<input type='hidden' name='csrf' value='{esc(csrf)}'>" if csrf is not None else ""
    return (
        f"<form class='newcomment'{attrs} data-draft='{esc(draft)}'>{token}"
        f"<label for='ctext'>{esc(label)}</label>{tools}"
        "<textarea id='ctext' name='text' rows='4' maxlength='2000' "
        f"placeholder='{esc(placeholder)}'></textarea>"
        "<div class='replyto' hidden></div>"
        f"<div class='racts'><span class='pub'>{icon('hand')}"
        f"<span>{esc(public_words(what, me_name))}</span></span>"
        f"<button type='submit' class='btn btn-primary'>{icon('send')} Post {what}</button></div></form>"
    )


def comments_html(deck: Deck, *, writes_enabled: bool = True, me_name: str = "") -> str:
    did = esc(deck.id)
    form = (
        needs_scripts.form_html(
            new_comment_html(
                "comment",
                draft=f"comment:{deck.id}",
                label="Add a comment",
                placeholder="Say something about this deck…",
                me_name=me_name,
                attrs=" method='post'",
            ),
            "Posting a comment here needs scripts, and they are off in this browser. “Read the thread on "
            "Archidekt” opens it there.",
        )
        if writes_enabled
        else f"<p class='muted small'>{WRITES_OFF_TITLE}, so comments can be read here but not "
        "posted, changed or voted on.</p>"
    )
    return (
        f"<section class='panel comments' id='comments' data-deck='{did}' "
        f"data-writes='{'on' if writes_enabled else 'off'}' "
        f"data-root='{esc(deck.comment_root or '')}'>"
        f"<div class='panel-head'><h2>Comments <span class='cn' data-count></span></h2></div>"
        f"<div class='thread' data-src='/social/api/decks/{did}/comments'><p class='muted' role='status'>"
        "Loading comments…</p><noscript><style>.comments .thread > [role=status]{display:none}</style>"
        "<p class='muted'>Comments from Archidekt appear here.</p></noscript></div>"
        f"<div class='ui-actions center'><a class='btn btn-plain' href='https://archidekt.com/decks/{did}' "
        f"target='_blank' rel='noreferrer noopener'>{icon('external')}Read the thread on Archidekt</a></div>"
        f"{form}</section>"
    )


DECK_CSS_A = (
    waiting_strip.LIST_CSS
    + """
.banner .social .soc{height:auto;min-height:var(--ctl);max-width:100%}

.banner .social .confirm button:focus,.comments .confirm button:focus,.comments .confirmbar button:focus{
  outline:2px solid var(--focus);outline-offset:2px}
.banner .social .soc span{min-width:0;overflow-wrap:break-word;line-height:1.2;padding:.35rem 0}
.banner .social .soc .as-one{padding:0;text-wrap:balance}
.banner .social[data-writes=off] .soc[disabled]{cursor:not-allowed}
.banner .social-off{display:inline-block;margin:.5rem 0 0;padding:.3rem .65rem;border-radius:6px;
  background:rgba(0,0,0,.72);color:#fff;font-size:.85rem;overflow-wrap:break-word}
.comments .cmt .who{flex-wrap:wrap}
.comments .cmt .who b{min-width:0;overflow-wrap:anywhere}
@media (max-width:599.98px){.comments .cmt .replies{margin-left:.35rem;padding-left:.5rem}}

.banner .deckmenu{display:inline-flex;align-items:center;gap:.4rem;margin:0}
.banner[data-menu-ready] details.deckmore{display:none}
.banner[data-menu-ready] details.decktest{display:none}
.banner .decktestbtn{display:inline-flex;align-items:center;gap:.4rem;margin:0}

.banner .social .soc.prop .nb{display:inline-flex;align-items:center;justify-content:center;
  min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:var(--orange);
  color:var(--on-orange);font-size:.75rem;font-weight:700;line-height:1;box-sizing:border-box}

.sharebox{display:flex;flex-direction:column;border:1px solid var(--border-soft);border-radius:14px;
  overflow:hidden}
.sharebox .sharerow{display:flex;align-items:center;gap:.8rem;width:100%;min-height:48px;margin:0;
  padding:.4rem 1rem;border:0;border-radius:0;background:var(--surface);color:var(--text);font-weight:400;
  justify-content:flex-start;text-align:left;text-decoration:none}
.sharebox .sharerow + .sharerow{border-top:1px solid var(--border-soft)}
.sharebox .sharerow svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);flex:none;
  color:var(--orange-text)}
.sharebox .sharerow .t{flex:1 1 auto;min-width:0}
.sharebox .sharerow small{min-width:0;text-align:right}
@container (max-width:28em){
  .sharebox .sharerow{display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:.8rem;row-gap:0}
  .sharebox .sharerow svg{grid-row:1 / span 2}
  .sharebox .sharerow .t,.sharebox .sharerow small{grid-column:2;text-align:left} }
.sharebox .sharerow small{color:var(--text-muted)}
.sharebox .sharerow:hover{background:var(--surface-2)}
.banner h1.deckname.unnamed > span{color:#cfcfcf;font-style:italic}

.ybox .wbar.inline{border:0;border-top:1px solid var(--border-soft);border-radius:0;background:transparent;
  padding:.6rem 0 .3rem;margin-top:.25rem}

.toolbar .views .hint{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl);
  min-height:var(--ctl);
  color:var(--text-muted);grid-column:auto}
.toolbar .views .hint svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em)}

.mtgbox .body .field + p{margin-top:.75rem}
.mtgbox .body .field label{display:block;margin:0}
.mtgbox .body .field input:not([type=file],[type=checkbox],[type=radio]),
.mtgbox .body .field select{width:100%}

@media (max-width:420px){ html[data-card-size=l] .deckview.stacks{columns:1} }
"""
)


def _select(name: str, options: dict[str, str], current: str, label: str, ic: str) -> str:
    opts = "".join(
        f"<option value='{esc(k)}'{' selected' if k == current else ''}>{esc(v)}</option>"
        for k, v in options.items()
    )
    return (
        f"<div class='field'><label for='f-{name}'>{esc(label)}</label>"
        f"<span class='sel'>{icon(ic)}<select id='f-{name}' name='{name}'>{opts}</select></span></div>"
    )


def toolbar_html(
    deck: Deck,
    *,
    own: bool,
    view: str,
    group: str,
    sort: str,
    q: str,
    making: bool = False,
    scan: bool = False,
    backups: bool = False,
    backup_default: bool = False,
) -> str:
    did = esc(deck.id)
    if own and making:
        return _toolbar_making(toolbar_html(deck, own=own, view=view, group=group, sort=sort, q=q), did)
    add = (
        "<form method='get' action='/cards' class='field add quick' role='search' "
        f"data-scan='{1 if scan else 0}' data-backups='{1 if backups else 0}' "
        f"data-backup-default='{1 if backup_default else 0}'>"
        "<label for='quick'>Add to the deck</label><div class='quickrow'>"
        "<input id='quick' type='text' name='q' placeholder='Add a card' data-ph='Name' data-suggest='cards' "
        "data-suggest-rich data-suggest-qty data-suggest-submit enterkeyhint='search' "
        "autocomplete='off' aria-describedby='quick-help'>"
        "<span id='quick-help' class='sr-only'>Type a card name, or a count and a name such as 3 Sol "
        "Ring. Choosing a card opens its preview, where you pick its category before adding it.</span>"
        f"<a class='btn addways' href='/decks/{{did}}/package' {ui.box_open_attr('package')} "
        "aria-haspopup='menu'>"
        f"{icon('plus')} <span>More ways to add</span></a></div></form>"
        if own
        else ""
    ).replace("{did}", did)
    return (
        "<section class='toolbar panel'><div class='controls'>"
        f"{add}"
        f"<form method='get' action='/decks/{did}' class='views' id='viewform'>"
        + _select("view", VIEWS, view, "View as", "layers")
        + (card_size_control() if view in PICTURE_VIEWS else "")
        + _select("group", GROUPS, group, "Group by", "grid")
        + _select("sort", SORTS, sort, "Sort by", "sort")
        + "<div class='field filter'><label for='q'>Local filter</label>"
        + ui.search_field("q", value=q, placeholder="Find", input_id="q", attrs=" autocomplete='off'")
        + "</div><noscript><button type='submit' class='apply'>Apply</button></noscript>"
        "</form></div></section>"
    )


DRAG_HINT = "Drag a card onto another category to move it; on touch, hold it first."


def _finish_badge(card: DeckCard) -> str:
    if card.modifier and card.modifier != "Normal":
        word = esc(card.modifier)
        return (
            f"<span class='finish' role='img' aria-label='{word}' title='{word}'>"
            f"<span aria-hidden='true'>{esc(card.modifier[:1])}</span></span>"
        )
    return ""


COMPANION_CORNER = "<span class='corner comp' role='img' aria-label='Companion' title='Companion'></span>"
COMPANION_MARK = "<span class='compmark'>Companion</span>"


def _companion_mark(card: DeckCard) -> str:
    return COMPANION_MARK if card.companion else ""


def _label_dot(card: DeckCard) -> str:
    name, colour = split_label(card.label)
    if not name:
        return ""
    style = f" style='background:{colour}'" if colour else ""
    return (
        f"<span class='tagdot'{style} title='Tag: {esc(name)}'>"
        f"<span class='sr-only'>tag {esc(name)}</span></span>"
    )


def _owned_dot(card: DeckCard, owned: dict[str, int] | None) -> str:
    if not owned:
        return ""
    n = owned.get(card.name.lower()) or owned.get(front_name(card.name).lower())
    if not n:
        return ""
    return OWNED_DOT


OWNED_DOT = "<span class='owned' role='img' aria-label='You own a copy' title='You own a copy'></span>"


def front_name(name: str) -> str:
    return name.split(" // ")[0].strip() if " // " in name else name


TABLE_HEAD = (
    "<li class='th' aria-hidden='true'><span class='q'>Qty</span><span>Name</span>"
    "<span class='ty'>Type</span>"
    "<span class='mv'>MV</span><span class='mc'>Cost</span><span class='set'>Set</span>"
    "<span class='price'>Price each</span></li>"
)
ROW_VIEWS = ("text", "table", "brewer")
NOT_KNOWN = "<span class='unknown' role='img' aria-label='Not known' title='Not known'>–</span>"


def _type_words(type_line: str) -> str:
    return esc(type_line).replace(" — ", " —\u00a0")


def _cost(html: str) -> str:
    return f"<span class='mc'>{html}</span>"


def card_row(card: DeckCard, *, deck: Deck, view: str = "text", owned: dict[str, int] | None = None) -> str:
    cls = " side" if not deck.in_deck(card) else ""
    qty = f"<span class='q'>{card.quantity}</span>"
    marks = f"{_label_dot(card)}{_owned_dot(card, owned)}"
    name = f"<span class='name' title='{esc(card.name)}'>{esc(card.name)}</span>{marks}{_finish_badge(card)}"
    cost = _cost(mana_html(card.mana_cost))
    price = f"<span class='price'>{money(card.price) if card.price is not None else NO_PRICE}</span>"
    if view == "brewer":
        img = shown_image(card)
        pic = (
            f"<img class='art' src='{esc(img)}' alt='' loading='lazy'>"
            if img
            else "<span class='art ph' aria-hidden='true'></span>"
        )
        cls = " brew" + cls
        body = (
            f"{pic}<span class='bd'><span class='n'>{qty}<span class='nl'>{name}</span>{cost}</span>"
            f"{_companion_mark(card)}"
            f"<span class='ty'>{_type_words(card.type_line)}</span>"
            + (f"<span class='tx'>{rules_html(card.oracle_text)}</span>" if card.oracle_text else "")
            + f"{price}</span>"
        )
    elif view == "table":
        printing = print_label(card.set_code, card.collector_number)
        mv = mana_value(card)
        printed = (
            f" title='Custom mana value; printed {card.cmc:g}'"
            if card.custom_cmc is not None and card.cmc is not None
            else ""
        )
        body = (
            f"{qty}<span class='n'>{name}</span>{_companion_mark(card)}"
            f"<span class='ty' title='{esc(card.type_line)}'>"
            f"{_type_words(card.type_line) or NOT_KNOWN}</span>"
            f"<span class='mv'{printed}>{f'{mv:g}' if mv is not None else NOT_KNOWN}</span>"
            f"{cost if card.mana_cost or card.type_line else _cost(NOT_KNOWN)}"
            f"<span class='set' title='{esc(printing)}'>{esc(printing)}</span>{price}"
        )
    else:
        img = shown_image(card)
        hover = f"<span class='hover'><img src='{esc(img)}' alt='' loading='lazy'></span>" if img else ""
        body = (
            f"{qty}<span class='n'>{name}{hover}</span>{_companion_mark(card)}{cost}"
            f"<span class='set' title='{esc(print_label(card.set_code, card.collector_number))}'>"
            f"{esc(card.set_code.upper())}</span>{price}"
        )
    return (
        f"<li class='row{cls}' tabindex='0' role='button' data-name='{esc(card.name.lower())}' "
        f"data-card='{esc(card.name)}'{_card_data(card, deck)}>{body}</li>"
    )


def card_view_attrs(card: DeckCard, *, img: str | None = None) -> str:
    pt = f"{card.power}/{card.toughness}" if card.power or card.toughness else ""
    faces = [
        {
            "name": f["name"],
            "mana": f["mana_cost"],
            "type": f["type_line"],
            "text": f["text"],
            "pt": f"{f['power']}/{f['toughness']}" if f["power"] or f["toughness"] else "",
            "loyalty": f["loyalty"],
        }
        for f in card.faces
    ]
    legal = ",".join(sorted(k for k, v in card.legalities.items() if v == "legal"))
    back = card_back_image(card)
    return (
        (f" data-img='{esc(img)}'" if img else "")
        + (f" data-back='{esc(back)}'" if img and back else "")
        + f" data-set='{esc(card.set_code.upper())} {esc(card.collector_number)}'"
        f" data-type='{esc(card.type_line)}'"
        f" data-mana='{esc(card.mana_cost)}'"
        f" data-finish='{esc(card.modifier)}'"
        + (f" data-text='{esc(card.oracle_text)}'" if card.oracle_text else "")
        + (f" data-pt='{esc(pt)}'" if pt else "")
        + (f" data-loyalty='{esc(card.loyalty)}'" if card.loyalty else "")
        + (f" data-faces='{esc(json.dumps(faces, separators=(',', ':')))}'" if faces else "")
        + (f" data-rarity='{esc(card.rarity)}'" if card.rarity else "")
        + (f" data-price='{card.price:.2f}'" if card.price is not None else "")
        + (f" data-artist='{esc(card.artist)}'" if card.artist else "")
        + (f" data-flavor='{esc(card.flavor)}'" if card.flavor else "")
        + (f" data-salt='{card.salt:g}'" if card.salt is not None else "")
        + (f" data-rank='{card.edhrec_rank}'" if card.edhrec_rank is not None else "")
        + (f" data-legal='{esc(legal)}'" if card.legalities else "")
        + (" data-gc='1'" if card.game_changer else "")
    )


def _card_data(card: DeckCard, deck: Deck) -> str:
    zone = "main" if deck.in_deck(card) else "side"
    cat = card.categories[0] if card.categories else ""
    rel = f" data-rel='{card.relation_id}'" if card.relation_id is not None else ""
    allcats = (
        f" data-allcats='{esc(json.dumps(list(card.categories), separators=(',', ':')))}'"
        if len(card.categories) > 1
        else ""
    )
    return (
        card_view_attrs(card, img=card_image(card))
        + f" data-qty='{card.quantity}' data-zone='{zone}' data-cat='{esc(cat)}'{rel}{allcats}"
        + (f" data-label='{esc(card.label)}'" if shown_label(card.label) else "")
        + (f" data-mv='{mana_value_text(card.custom_cmc)}'" if card.custom_cmc is not None else "")
        + (f" data-cmc='{card.cmc:g}'" if card.cmc is not None else "")
        + (f" data-notes='{esc(card.notes)}'" if card.notes else "")
        + (" data-companion='1'" if card.companion else "")
        + (" data-flipped='1'" if card.flipped_default else "")
        + (" data-custom='1'" if card.custom else "")
    )


CUSTOM_WORD = "Custom"
CUSTOM_TITLE = "A custom card, made on Archidekt"


def custom_badge() -> str:
    return f"<span class='custom-badge' title='{esc(CUSTOM_TITLE)}'>{esc(CUSTOM_WORD)}</span>"


def custom_primary_type(card: CustomDeckCard) -> str:
    head = card.type_line.split(" — ", 1)[0]
    words = {w.casefold() for w in head.replace("-", " ").split()}
    return next((t for t in PRIMARY_TYPES if t.casefold() in words), "Other")


def custom_zone(card: CustomDeckCard, deck: Deck) -> str:
    return "main" if deck.categories_count(card.categories) else "side"


def custom_group_name(card: CustomDeckCard, deck: Deck, group: str) -> str:
    if group == "category":
        return card.categories[0] if card.categories else custom_primary_type(card)
    if custom_zone(card, deck) == "side":
        return SIDE_GROUP
    if group == "type":
        return custom_primary_type(card)
    if group == "none":
        return "Deck"
    return "Custom cards"


def custom_picture_url(deck: Deck, card: CustomDeckCard, face: str = "front") -> str:
    return f"/decks/api/custom_picture/{esc(str(deck.id))}/{card.custom_card_id}?face={face}"


def _custom_data(card: CustomDeckCard, deck: Deck) -> str:
    cat = card.categories[0] if card.categories else ""
    rel = f" data-rel='{card.relation_id}'" if card.relation_id is not None else ""
    cid = f" data-custom-id='{card.custom_card_id}'" if card.custom_card_id is not None else ""
    allcats = (
        f" data-allcats='{esc(json.dumps(list(card.categories), separators=(',', ':')))}'"
        if len(card.categories) > 1
        else ""
    )
    return (
        f" data-custom='1'{cid}{rel} data-qty='{card.quantity}' data-zone='{custom_zone(card, deck)}' "
        f"data-cat='{esc(cat)}'{allcats}"
        + (f" data-img='{custom_picture_url(deck, card)}'" if card.custom_card_id is not None else "")
        + (
            f" data-back='{custom_picture_url(deck, card, 'back')}'"
            if card.custom_card_id is not None and card.back_image_url
            else ""
        )
        + f" data-type='{esc(card.type_line)}' data-finish='{esc(card.modifier)}'"
        + (f" data-mana='{esc(card.mana_cost)}'" if card.mana_cost else "")
        + (f" data-text='{esc(card.rules_text)}'" if card.rules_text else "")
        + (f" data-pt='{esc(card.pt)}'" if card.pt else "")
        + (f" data-loyalty='{esc(card.loyalty)}'" if card.loyalty else "")
        + (f" data-artist='{esc(card.artist)}'" if card.artist else "")
        + (
            f" data-set='{esc((card.set_code + ' ' + card.collector_number).strip())}'"
            if card.set_code or card.collector_number
            else ""
        )
        + (f" data-label='{esc(card.label)}'" if shown_label(card.label) else "")
        + (f" data-mv='{mana_value_text(card.custom_cmc)}'" if card.custom_cmc is not None else "")
    )


def custom_card_row(card: CustomDeckCard, *, deck: Deck, view: str = "text") -> str:
    cls = " side" if custom_zone(card, deck) == "side" else ""
    qty = f"<span class='q'>{card.quantity}</span>"
    name = f"<span class='name' title='{esc(card.name)}'>{esc(card.name)}</span>"
    mark = custom_badge()
    cost = _cost(mana_html(card.mana_cost))
    if view == "brewer":
        pic = (
            f"<img class='art' src='{custom_picture_url(deck, card)}' alt='' loading='lazy'>"
            if card.custom_card_id is not None
            else "<span class='art ph' aria-hidden='true'></span>"
        )
        cls = " brew" + cls
        body = (
            f"{pic}<span class='bd'><span class='n'>{qty}<span class='nl'>{name}</span>{cost}</span>{mark}"
            f"<span class='ty'>{_type_words(card.type_line)}</span>"
            f"<span class='price'>{NO_PRICE}</span></span>"
        )
    elif view == "table":
        mv = mana_value_text(card.custom_cmc) if card.custom_cmc is not None else NOT_KNOWN
        land = "land" in card.type_line.casefold()
        body = (
            f"{qty}<span class='n'>{name}</span>{mark}"
            f"<span class='ty' title='{esc(card.type_line)}'>"
            f"{_type_words(card.type_line) or NOT_KNOWN}</span>"
            f"<span class='mv'>{mv}</span>{cost if card.mana_cost or land else _cost(NOT_KNOWN)}"
            f"<span class='set'></span><span class='price'>{NO_PRICE}</span>"
        )
    else:
        hover = (
            f"<span class='hover'><img src='{custom_picture_url(deck, card)}' alt='' loading='lazy'></span>"
            if card.custom_card_id is not None
            else ""
        )
        body = (
            f"{qty}<span class='n'>{name}{hover}</span>{mark}{cost}"
            f"<span class='set'></span><span class='price'>{NO_PRICE}</span>"
        )
    return (
        f"<li class='row custom{cls}' tabindex='0' role='button' data-name='{esc(card.name.lower())}' "
        f"data-card='{esc(card.name)}'{_custom_data(card, deck)}>{body}</li>"
    )


def _count_corner(quantity: int) -> str:
    return f"<span class='qty'{'' if quantity > 1 else ' hidden'}>{quantity}</span>"


def custom_image_card(card: CustomDeckCard, *, deck: Deck) -> str:
    body = (
        "<span class='ph'><span class='t'>"
        f"<span class='nm' title='{esc(card.name)}'>{esc(card.name)}</span></span>"
        f"<span class='ty'>{_type_words(card.type_line)}</span></span>"
    ) + (
        f"<img class='pic' src='{custom_picture_url(deck, card)}' alt='{esc(card.name)}' loading='lazy'>"
        if card.custom_card_id is not None
        else ""
    )
    return (
        f"<div class='c custom' data-name='{esc(card.name.lower())}' data-card='{esc(card.name)}'"
        f"{_custom_data(card, deck)} title='{esc(card.name)} ({CUSTOM_TITLE})' tabindex='0' role='button'>"
        f"{body}{_count_corner(card.quantity)}{custom_badge()}</div>"
    )


def custom_cards_by_group(deck: Deck, group: str, q: str = "") -> dict[str, list[CustomDeckCard]]:
    needle = q.strip().lower()
    out: dict[str, list[CustomDeckCard]] = {}
    for c in deck.custom_cards:
        if needle and needle not in f"{c.name} {c.type_line}".lower():
            continue
        out.setdefault(custom_group_name(c, deck, group), []).append(c)
    for rows in out.values():
        rows.sort(key=lambda c: c.name.lower())
    return out


def image_card(card: DeckCard, *, deck: Deck, owned: dict[str, int] | None = None) -> str:
    img = shown_image(card)
    body = (
        f"<img src='{esc(img)}' alt='{esc(card.name)}' loading='lazy'>"
        if img
        else (
            "<span class='ph'><span class='t'>"
            f"<span class='nm' title='{esc(card.name)}'>{esc(card.name)}</span>"
            f"{mana_html(card.mana_cost)}</span>"
            f"<span class='ty'>{esc(' '.join(card.types) or '')}</span></span>"
        )
    )
    qty = _count_corner(card.quantity)
    extra = ""
    if card.companion:
        extra += COMPANION_CORNER
    if card.game_changer:
        extra += "<span class='corner gc' title='Game changer'></span>"
    return (
        f"<div class='c' data-name='{esc(card.name.lower())}' data-card='{esc(card.name)}'"
        f"{_card_data(card, deck)} "
        f"title='{esc(card.name)}' tabindex='0' role='button'>{body}{qty}{extra}"
        f"{_finish_badge(card)}{_owned_dot(card, owned)}{_label_dot(card)}</div>"
    )


def _cost_room(groups: list[tuple[str, list[DeckCard]]], customs: dict[str, list[CustomDeckCard]]) -> str:
    costs = [c.mana_cost for _, cards in groups for c in cards]
    costs += [c.mana_cost for cards in customs.values() for c in cards]
    widest = max((len(_SYMBOL.findall(c)) + c.count("//") for c in costs), default=0)
    return f"calc({max(3, min(widest, 6))} * max(18px,1.15em + 2px) + 8px)"


def cards_html(
    deck: Deck, *, view: str, group: str, sort: str, q: str, own: bool, owned: dict[str, int] | None = None
) -> str:
    groups = group_cards(deck, group, sort, q)
    customs = custom_cards_by_group(deck, group, q)
    extra = [(n, []) for n in customs if n not in {g for g, _ in groups}]
    excluded = {n for n in [g for g, _ in groups] + [*customs] if not deck.categories_count([n])}
    if group == "category" and extra:
        side = [i for i, (n, _) in enumerate(groups) if n in excluded]
        at = side[0] if side else len(groups)
        groups = [
            *groups[:at],
            *[(n, []) for n, _ in extra if n not in excluded],
            *groups[at:],
            *[(n, []) for n, _ in extra if n in excluded],
        ]
    else:
        groups = [*groups, *extra]
        groups.sort(key=lambda g: g[0] == SIDE_GROUP)
    did = esc(deck.id)
    editable = own and group == "category"
    sections = []
    for name, cards in groups:
        own_customs = customs.get(name, [])
        qty = sum(c.quantity for c in cards) + sum(c.quantity for c in own_customs)
        price = sum((c.price or 0) * c.quantity for c in cards)
        out = name in excluded if group == "category" else name == SIDE_GROUP
        strike = " out" if out else ""
        out_tag = "<span class='ui-tag outtag'>Not in deck</span>" if out else ""
        menu = (
            f"<details class='dd catdd'><summary class='icon-only btn-ghost' "
            f"aria-label='Options for {esc(name)}' title='Category options'>{icon('more')}</summary>"
            "<div class='menu'>"
            f"<a href='/decks/{did}/settings#categories'>{icon('settings')} Category options</a>"
            "</div></details>"
            if editable
            else ""
        )
        unpriced = "not\u00a0priced"
        head = (
            f"<div class='stackhead'><h2><span class='title{strike}' title='{esc(name)}'>{esc(name)}</span>"
            f"{menu}</h2>"
            f"<div class='meta'>{plural(qty, 'card')}"
            + f"\u00a0· {money(price) if price else unpriced}"
            + f"</div>{out_tag}</div>"
        )
        if view in ROW_VIEWS:
            body = (
                "<ul class='plain rows'>"
                + (TABLE_HEAD if view == "table" else "")
                + "".join(card_row(c, deck=deck, view=view, owned=owned) for c in cards)
                + "".join(custom_card_row(c, deck=deck, view=view) for c in own_customs)
                + "</ul>"
            )
        else:
            imgs = "".join(image_card(c, deck=deck, owned=owned) for c in cards) + "".join(
                custom_image_card(c, deck=deck) for c in own_customs
            )
            body = f"<div class='cards'>{imgs}</div>"
        sections.append(f"<section class='stack' data-group='{esc(name)}'>{head}{body}</section>")
    cats = [c["name"] for c in deck.categories if isinstance(c.get("name"), str)]
    excluded |= {name for name in cats if not deck.categories_count([name])}
    droppable = (
        " data-own='1'"
        + (" data-drop='1'" if group == "category" else "")
        + f" data-cats='{esc(json.dumps(cats, separators=(',', ':')))}'"
        f" data-side='{esc(deck.side_category())}'"
        f" data-excluded='{esc(json.dumps(sorted(excluded), separators=(',', ':')))}'"
        if own
        else ""
    )
    icons = (
        "<template class='icons'>"
        + "".join(
            f"<span data-ic='{n}'>{icon(n)}</span>"
            for n in (
                "eye",
                "card",
                "pin",
                "swap",
                "tag",
                "eye-off",
                "x",
                "edit",
                "external",
                "image",
                "check",
                "lock",
                "flag",
                "copy",
                "plus",
                "collection",
                "layers",
                "user",
                "more",
            )
        )
        + "</template>"
    )
    catinfo = (
        f" data-catinfo='{esc(json.dumps(category_info(deck), separators=(',', ':')))}'" if editable else ""
    )
    filtered = " data-filtered='1'" if q else ""
    if q and own:
        counts: Counter[str] = Counter()
        for c in deck.cards:
            counts[f"{'main' if deck.in_deck(c) else 'side'}|{front_face(c.name).lower()}"] += c.quantity
        filtered += f" data-counts='{esc(json.dumps(counts, separators=(',', ':')))}'"
    empty = (
        "<p class='muted deck-empty'>No cards match the filter.</p>"
        if q
        else "<p class='muted deck-empty'>No cards yet. Add one with Add to the deck above.</p>"
        if own
        else "<p class='muted deck-empty'>No cards in this deck yet.</p>"
    )
    addcat = (
        f"<a class='btn addcat' href='/decks/{did}/settings#categories' data-addcat>"
        f"{icon('plus')} Add category</a>"
        if editable
        else ""
    )
    cost_room = f" style='--cost-w:{_cost_room(groups, customs)}'" if view == "table" else ""
    return (
        f"<div class='deckview {esc(view)}' id='cards' data-deck='{esc(deck.id)}' "
        f"data-grouping='{esc(group)}'{droppable}{catinfo}{filtered}{cost_room}>"
        f"{icons}{''.join(sections) or empty}{addcat}</div>"
    )


def category_info(deck: Deck) -> list[dict[str, Any]]:
    return [
        {
            "key": key,
            "id": c["id"],
            "name": c["name"],
            "premier": c["premier"],
            "not_in_deck": c["not_in_deck"],
            "not_in_price": c["not_in_price"],
            "cards": int(c["cards"]),
            "commander": bool(c["commander"]),
            "record": bool(c["record"]),
            "also": [
                [list(card.categories), card.quantity]
                for card in [*deck.cards, *deck.custom_cards]
                if len(card.categories) > 1 and c["name"] in card.categories
            ],
        }
        for key, c in category_keys(deck)
    ]


def _bar(parts: dict[str, float], *, label: str) -> str:
    total = sum(v for v in parts.values() if v) or 0
    if not total:
        return (
            f"<div class='cbar empty' role='img' aria-label='{esc(label)}: no data'>"
            "<span>No mana data</span></div>"
        )
    segs = "".join(
        f"<span class='seg seg-{k}' style='width:{100 * v / total:.1f}%' "
        f"title='{COLOUR_NAMES.get(k, k)}: {v:g}'></span>"
        for k, v in parts.items()
        if v
    )
    return f"<div class='cbar' role='img' aria-label='{esc(label)}'>{segs}</div>"


def _odds_groups(cards: list[DeckCard]) -> dict[str, dict[str, int]]:
    groups: dict[str, Counter] = {
        "Categories": Counter(),
        "Primary category": Counter(),
        "Card name": Counter(),
        "Type": Counter(),
        "Subtype": Counter(),
        "Mana value": Counter(),
    }
    for c in cards:
        for cat in c.categories or [auto_category(c)]:
            groups["Categories"][cat] += c.quantity
        groups["Primary category"][(c.categories or [auto_category(c)])[0]] += c.quantity
        groups["Card name"][c.name] += c.quantity
        for t in c.types or ["Other"]:
            groups["Type"][t] += c.quantity
        for t in c.subtypes:
            groups["Subtype"][t] += c.quantity
        mv = mana_value(c)
        if mv is not None and not is_land(c):
            groups["Mana value"][f"{mv:g}"] += c.quantity
    return {k: dict(sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))) for k, v in groups.items() if v}


def _library_cards(deck: Deck) -> list[DeckCard]:
    return [c for c in deck.main_cards if not deck.is_commander(c)]


def _odds_html(cards: list[DeckCard]) -> str:
    size = sum(c.quantity for c in cards)
    if not size:
        return ""
    groups = _odds_groups(cards)
    data = json.dumps({"size": size, "groups": groups}, separators=(",", ":")).replace("<", "\\u003c")
    options = "".join(f"<option value='{esc(k)}'>{esc(k)}</option>" for k in groups)
    return (
        "<div class='odds' id='odds'><h3>Probability of draw</h3>"
        "<form class='oddsform' action='#odds'>"
        "<span class='by'><label for='odds-by'>Group by</label> "
        f"<select id='odds-by' name='by' aria-label='Group by'>{options}</select></span>"
        "<span class='say'>"
        "<select name='mode' aria-label='At least or exactly'><option value='atleast'>At least</option>"
        "<option value='exact'>Exactly</option></select> "
        "<span class='as-one'><input type='number' name='k' value='1' min='0' max='99' "
        "aria-label='How many'> <span data-plural='k'>card</span></span> of each group in the first "
        f"<span class='as-one'><input type='number' name='n' value='7' min='1' max='{size}' "
        "aria-label='Cards drawn'> <span data-plural='n'>cards</span></span></span>"
        "</form>"
        "<div class='qtyscroll'><table class='qty oddstable'><thead><tr><th>Group</th><th>Qty</th>"
        "<th>Odds</th></tr></thead>"
        "<tbody><tr><td class='muted' colspan='3'>Turn on scripts to see the odds.</td></tr></tbody></table>"
        "</div>"
        f"<script type='application/json' id='odds-data'>{data}</script>"
        "</div>"
    )


def legality_panel_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    problems = legal_problems(stats)
    if not deck.format or (deck.format == "custom" and not problems):
        return ""
    if not problems:
        return (
            f"<div class='legality'><h3>Legality</h3><p class='ok'>{icon('check')} Legal in "
            f"{esc(format_label(deck.format))}</p></div>"
        )
    return (
        f"<div class='legality'><h3>Legality</h3><p>{icon('x')} Not legal in "
        f"{esc(format_label(deck.format))}:</p><ul>"
        + "".join(f"<li>{esc(p)}</li>" for p in problems)
        + "</ul></div>"
    )


def checks_panel_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    stats = stats or {}
    checks = stats.get("checks") or {}
    if checks:
        size = checks.get("deck_size") or {}
        zone = checks.get("commander_zone") or {}
        rows = [
            (
                "Deck size",
                f"{size.get('actual', 0)}"
                + (f" of {size['expected']}" if size.get("expected") else "")
                + (" cards" if not size.get("expected") else ""),
                size.get("ok", True) if size.get("expected") or size.get("minimum") else None,
            )
        ]
        family = checks.get("format_family") or "custom"

        def names(items: list[Any], key: str = "name", qty: str | None = None) -> str:
            shown = [
                esc(x[key] if isinstance(x, dict) else x)
                + (f" ×{x[qty]}" if qty and isinstance(x, dict) else "")
                for x in items[:6]
            ]
            return ", ".join(shown) + ("…" if len(items) > 6 else "")

        if family == "commander":
            pairing = zone.get("pairing")
            rows.append(
                (
                    "Commander",
                    f"{zone.get('count', 0)} in the Commander category"
                    + (f" ({esc(pairing)})" if pairing else "")
                    + (
                        " · cannot command: " + names(zone["cannot_command"])
                        if zone.get("cannot_command")
                        else ""
                    )
                    + (
                        f" · not checked: {esc(zone['unverified_note'])}"
                        if zone.get("unverified_note")
                        else ""
                    ),
                    zone.get("ok", True),
                )
            )
            outside = checks.get("color_identity_violations") or []
            rows.append(
                ("Color identity", "all cards inside" if not outside else names(outside), not outside)
            )
        elif family == "highlander" and not zone.get("ok", True):
            rows.append(
                ("Command zone", f"{zone.get('count', 0)} in the Commander category; none expected", False)
            )
        if family in ("commander", "highlander"):
            dupes = checks.get("singleton_violations") or []
            rows.append(
                ("Singleton", "no duplicates" if not dupes else names(dupes, qty="quantity"), not dupes)
            )
        if family == "constructed":
            copies = checks.get("copy_limit_violations") or []
            rows.append(
                (
                    "Copies",
                    "at most four of each" if not copies else names(copies, qty="quantity"),
                    not copies,
                )
            )
            side = checks.get("sideboard") or {}
            rows.append(
                (
                    "Sideboard",
                    f"{side.get('count', 0)} of at most {side.get('maximum', 15)}",
                    side.get("ok", True),
                )
            )
        legal = checks.get("legality") or {}
        if deck.format and deck.format != "custom":
            bad = [f"banned: {names(legal['banned'])}"] if legal.get("banned") else []
            if legal.get("not_legal"):
                bad.append(f"not legal: {names(legal['not_legal'])}")
            if legal.get("restricted_violations"):
                bad.append(
                    f"restricted, more than one copy: {names(legal['restricted_violations'], qty='quantity')}"
                )
            text = "every card legal" if legal.get("ok", True) else "; ".join(bad)
            if legal.get("unknown"):
                text += f" ({plural(legal['unknown'], 'card')} without legality data)"
            rows.append((f"Legal in {esc(format_label(deck.format))}", text, legal.get("ok", True)))
        comp = checks.get("companion") or {}
        if comp.get("count"):
            rows.append(
                (
                    "Companion",
                    f"{comp['count']} marked"
                    + (
                        " · without the ability: " + names(comp["not_companions"])
                        if comp.get("not_companions")
                        else ""
                    ),
                    comp.get("ok", True),
                )
            )
        if bracket_row := checks_bracket_row(checks):
            rows.append(bracket_row)
        uncat = checks.get("uncategorised") or []
        rows.append(
            (
                "Categories",
                "every card has one"
                if not uncat
                else f"{len(uncat)} without a category of their own (shown by card type)",
                not uncat,
            )
        )
        uncat_fold = (
            "<details class='fold chk-list'><summary class='fold-btn'>Show the cards</summary>"
            f"<p>{', '.join(esc(x) for x in uncat)}</p></details>"
            if uncat
            else ""
        )
        checks_html = (
            "<div class='checks'><h3>Deck checks</h3><ul class='ui-lines read'>"
            + "".join(
                f"{_check_mark(ok)} <b>{label}</b> "
                f"<span>{value}</span>{uncat_fold if label == 'Categories' else ''}</li>"
                for label, value, ok in rows
            )
            + "</ul></div>"
        )
    else:
        checks_html = ""
    return checks_html


def _check_mark(ok: bool | None) -> str:
    if ok is None:
        return "<li><i class='nomark' aria-hidden='true'></i>"
    return f"<li class='{'ok' if ok else 'bad'}'>{icon('check' if ok else 'x')}"


CURVE_MODES = (("none", "All cards"), ("type", "Type"), ("category", "Category"))
SERIES_SLOTS = 7


def _focus(cards: list[DeckCard], label: str) -> str:
    names = sorted({c.name.lower() for c in cards})
    return f" data-focus='{esc(json.dumps(names))}' data-focus-label='{esc(label)}'"


def _seg(group: str, label: str, options: list[tuple[str, str]], current: str) -> str:
    return (
        f"<span class='ui-seg' role='group' aria-label='{esc(label)}'>"
        + "".join(
            f"<button type='button' data-set='{group}' data-value='{v}' "
            f"aria-pressed='{'true' if v == current else 'false'}'>{esc(t)}</button>"
            for v, t in options
        )
        + "</span>"
    )


def _qty(cards: list[DeckCard]) -> int:
    return sum(c.quantity for c in cards)


def _curve_variant(cards: list[DeckCard], mode: str) -> str:
    key = {"type": primary_type, "category": primary_category}.get(mode)
    cols: dict[str, list[DeckCard]] = {b: [] for b in CURVE_BUCKETS}
    for c in cards:
        b = curve_bucket(c)
        if b is not None:
            cols[b].append(c)
    top = max([_qty(cs) for cs in cols.values()] + [1])
    slot: dict[str, int] = {}
    if key:
        totals: Counter[str] = Counter()
        for cs in cols.values():
            for c in cs:
                totals[key(c)] += c.quantity
        ordered = [g for g, _ in sorted(totals.items(), key=lambda kv: (-kv[1], kv[0].casefold()))]
        slot = {g: (i + 1 if i < SERIES_SLOTS else 0) for i, g in enumerate(ordered)}

    def group(c: DeckCard) -> str:
        g = key(c) if key else ""
        return g if slot.get(g) else "Other"

    rank = lambda g: (g == "Other", slot.get(g, 0))  # noqa: E731
    groups: dict[str, list[DeckCard]] = {}
    bars, axis, said = [], [], []
    for b, cs in cols.items():
        n = _qty(cs)
        mv = f"mana value {b}"
        if key and cs:
            per: dict[str, list[DeckCard]] = {}
            for c in cs:
                per.setdefault(group(c), []).append(c)
                groups.setdefault(group(c), []).append(c)
            order = sorted(per, key=rank)
            segs = "".join(
                f"<i class='sg k{slot.get(g, 0)}' style='flex-grow:{_qty(per[g])}' "
                f"title='{esc(g)}: {_qty(per[g])}'{_focus(per[g], f'{g} at {mv}')}></i>"
                for g in order
            )
            said.append(f"{b}: {n} (" + ", ".join(f"{_qty(per[g])} {g}" for g in order) + ")")
        else:
            segs = f"<i class='sg'{_focus(cs, mv)}></i>" if cs else ""
            said.append(f"{b}: {n}")
        bars.append(
            f"<div class='bar'><b>{n}</b><span class='col' style='--n:{max(0.02, n / top):.4f}'>"
            f"{segs}</span></div>"
        )
        axis.append(
            f"<button type='button' class='mv'{_focus(cs, mv)} aria-label='Show the "
            f"{plural(n, 'card')} at {mv}'>{esc(b)}</button>"
            if cs
            else f"<span class='mv'>{esc(b)}</span>"
        )
    how = {"type": " by type", "category": " by category"}.get(mode, "")
    legend = ""
    if key:
        legend = (
            f"<ul class='slegend' aria-label='Mana curve{how}: show the cards of'>"
            + "".join(
                f"<li><button type='button'{_focus(groups[g], g)}><i class='sw k{slot.get(g, 0)}'></i>"
                f"{esc(g)} <b>{_qty(groups[g])}</b></button></li>"
                for g in sorted(groups, key=rank)
            )
            + "</ul>"
        )
    return (
        f"<div class='curve' role='img' aria-label='Mana curve{how}, cards per mana value: "
        f"{esc('; '.join(said))}'>{''.join(bars)}</div>"
        f"<div class='curveaxis'>{''.join(axis)}</div>{legend}"
    )


def curve_html(cards: list[DeckCard]) -> str:
    return (
        "<div class='curvebox statbox'>"
        "<div class='statctl' role='group' aria-label='Mana curve by' hidden>"
        "<span class='lbl'>Mana curve by</span>"
        "<span class='ui-chips'>"
        + _seg("curve", "Mana curve by", list(CURVE_MODES), "none")
        + "</span></div>"
        + "".join(
            f"<div data-curve='{v}'{'' if v == 'none' else ' hidden'}>{_curve_variant(cards, v)}</div>"
            for v, _ in CURVE_MODES
        )
        + "</div>"
    )


def _focus_bar(parts: dict[str, float], members: dict[str, list[DeckCard]], *, label: str, what: str) -> str:
    total = sum(v for v in parts.values() if v)
    if not total:
        return _bar(parts, label=label)
    segs = "".join(
        f"<span class='seg seg-{k}' style='width:{100 * v / total:.1f}%' title='{COLOUR_NAMES[k]}: {v:g}'"
        f"{_focus(members.get(k, []), f'{COLOUR_NAMES[k]} {what}')}></span>"
        for k, v in parts.items()
        if v
    )
    said = ", ".join(f"{COLOUR_NAMES[k]} {100 * v / total:.0f}%" for k, v in parts.items() if v)
    return f"<div class='cbar' role='img' aria-label='{esc(label)}: {esc(said)}'>{segs}</div>"


def _arc(cx: float, cy: float, r: float, a0: float, a1: float) -> str:
    if a1 - a0 >= 0.9999:
        return f"M{cx} {cy - r}A{r} {r} 0 1 1 {cx - 0.01} {cy - r}Z"
    x0, y0 = cx + r * math.sin(2 * math.pi * a0), cy - r * math.cos(2 * math.pi * a0)
    x1, y1 = cx + r * math.sin(2 * math.pi * a1), cy - r * math.cos(2 * math.pi * a1)
    return f"M{cx} {cy}L{x0:.2f} {y0:.2f}A{r} {r} 0 {1 if a1 - a0 > 0.5 else 0} 1 {x1:.2f} {y1:.2f}Z"


def _disc(color: str) -> str:
    return f"<span class='mana' aria-hidden='true'>{pip_html(color)}</span>"


def _pie(parts: dict[str, float], members: dict[str, list[DeckCard]], *, title: str, unit: str) -> str:
    shown = {k: v for k, v in parts.items() if v}
    total = sum(shown.values())
    if not total:
        return (
            f"<figure class='pie'><figcaption>{esc(title)}</figcaption>"
            "<p class='muted small'>No data</p></figure>"
        )
    slices, a = [], 0.0
    for k, v in shown.items():
        b = a + v / total
        slices.append(
            f"<path class='seg-{k}' d='{_arc(50, 50, 46, a, b)}'"
            f"{_focus(members.get(k, []), f'{COLOUR_NAMES[k]} {title.lower()}')}>"
            f"<title>{COLOUR_NAMES[k]}: {v:g} ({100 * v / total:.0f}%)</title></path>"
        )
        a = b
    said = ", ".join(f"{COLOUR_NAMES[k]} {v:g} {unit} ({100 * v / total:.0f}%)" for k, v in shown.items())
    legend = "".join(
        f"<li><button type='button'{_focus(members.get(k, []), f'{COLOUR_NAMES[k]} {title.lower()}')}>"
        f"{_disc(k)}{COLOUR_NAMES[k]} <b>{100 * v / total:.0f}%</b>"
        f"<span class='muted'>{v:g}</span></button></li>"
        for k, v in shown.items()
    )
    return (
        f"<figure class='pie'><figcaption>{esc(title)}</figcaption>"
        f"<svg viewBox='0 0 100 100' role='img' aria-label='{esc(title)} by color: {esc(said)}'>"
        f"{''.join(slices)}</svg><ul class='slegend'>{legend}</ul></figure>"
    )


def _colour_cards(
    pips: dict[str, float],
    sources: dict[str, float],
    cost_cards: Counter[str],
    prod_cards: Counter[str],
    members: dict[str, list[DeckCard]],
) -> str:
    pip_total = sum(pips.values()) or 1
    src_total = sum(sources.values()) or 1
    return "".join(
        "<div class='ccard'>"
        f"<div class='cname'><button type='button' class='rowbtn'"
        f"{_focus(members.get(col, []), f'{COLOUR_NAMES[col]} cards and sources')}>"
        f"{_disc(col)} {COLOUR_NAMES[col]}</button></div>"
        f"<div class='lbl'>Cost</div><div class='pbar'><span class='fill seg-{col}' "
        f"style='width:{100 * pips.get(col, 0) / pip_total:.0f}%'></span>"
        f"<b>{100 * pips.get(col, 0) / pip_total:.0f}%</b></div>"
        + "<div class='sub'>"
        + ui.facts([plural(pips.get(col, 0), "pip"), plural(cost_cards.get(col, 0), "card")])
        + "</div>"
        f"<div class='lbl'>Production</div><div class='pbar'><span class='fill seg-{col}' "
        f"style='width:{100 * sources.get(col, 0) / src_total:.0f}%'></span>"
        f"<b>{100 * sources.get(col, 0) / src_total:.0f}%</b></div>"
        + "<div class='sub'>"
        + ui.facts([f"{sources.get(col, 0):g} mana", plural(prod_cards.get(col, 0), "card")])
        + "</div>"
        "</div>"
        for col in WUBRG
        if pips.get(col) or sources.get(col)
    )


def colours_html(deck: Deck, stats: dict[str, Any]) -> str:
    cards = deck.main_cards
    pips = {k: float(v) for k, v in (stats.get("color_pips") or {}).items()}
    cost_members: dict[str, list[DeckCard]] = {}
    cost_cards: Counter[str] = Counter()
    for c in cards:
        for col in mana_pips(c.mana_cost):
            cost_cards[col] += c.quantity
            cost_members.setdefault(col, []).append(c)
    variants = []
    for src, key, only_lands in (("all", "mana_sources", False), ("lands", "mana_sources_lands", True)):
        sources = {k: float(v) for k, v in (stats.get(key) or {}).items() if k in WUBRG}
        prod_members: dict[str, list[DeckCard]] = {}
        prod_cards: Counter[str] = Counter()
        for c in cards:
            if only_lands and not is_land(c):
                continue
            for col in c.mana_production or {}:
                if col in WUBRG:
                    prod_cards[col] += c.quantity
                    prod_members.setdefault(col, []).append(c)
        both = {k: cost_members.get(k, []) + prod_members.get(k, []) for k in WUBRG}
        prod = "Production (lands only)" if only_lands else "Production"
        bar = (
            "<div class='lbl'>Cost</div>"
            + _focus_bar(pips, cost_members, label="Mana cost by color", what="mana cost")
            + f"<div class='lbl'>{prod}</div>"
            + _focus_bar(sources, prod_members, label=f"{prod} by color", what=prod.lower())
            + f"<div class='ccards'>{_colour_cards(pips, sources, cost_cards, prod_cards, both)}</div>"
        )
        pie = (
            "<div class='pies'>"
            + _pie(pips, cost_members, title="Mana cost", unit="pips")
            + _pie(sources, prod_members, title=prod, unit="mana")
            + "</div>"
        )
        variants.append(
            f"<div data-src='{src}'{' hidden' if only_lands else ''}>"
            f"<div data-chart='bar'>{bar}</div><div data-chart='pie' hidden>{pie}</div></div>"
        )
    ctl = (
        "<div class='statctl' role='group' aria-label='Colors' hidden><span class='lbl'>Colors</span>"
        "<span class='ui-chips'>"
        + _seg("chart", "Chart", [("bar", "Bar"), ("pie", "Pie")], "bar")
        + "<button type='button' class='ui-chip' data-set='lands' aria-pressed='false'>"
        "Lands only</button></span></div>"
    )
    return f"<div class='colourbox statbox'>{ctl}{''.join(variants)}{_identity_html(deck, stats)}</div>"


def _identity_html(deck: Deck, stats: dict[str, Any]) -> str:
    ooi = stats.get("out_of_identity")
    if not ooi:
        return ""
    discs = mana_html("".join(f"{{{k}}}" for k in ooi.get("identity") or [])) or "(colorless)"
    word = f"<span class='as-one'>color identity {discs}</span>"
    rows = ooi.get("cards") or []
    if not rows:
        return (
            f"<p class='ooi ok'>{icon('check')} <span>No mana-cost pips outside the commander's "
            f"{word}</span></p>"
        )
    names = {r["name"] for r in rows}
    hit = [c for c in deck.main_cards if c.name in names]
    pips = ooi.get("pips") or {}
    detail = ", ".join(f"{COLOUR_NAMES[k]} {v:g}" for k, v in pips.items())
    return (
        f"<p class='ooi bad'>{icon('x')} <span><b>{plural(sum(pips.values()), 'pip')} outside the "
        f"commander's</b> <span class='as-one'><b>color identity</b> {discs}</span> on "
        f"{plural(len(rows), 'card')} ({esc(detail)}) "
        f"<button type='button' class='rowbtn'{_focus(hit, 'cards with pips outside the identity')}>"
        "Show them</button></span></p>"
    )


def _qty_rows(counts: dict[str, int], cards: list[DeckCard], attr: str, what: str = "") -> str:
    by: dict[str, list[DeckCard]] = {}
    for c in cards:
        for v in getattr(c, attr):
            by.setdefault(v, []).append(c)
    return "".join(
        f"<tr><td><button type='button' class='rowbtn'{_focus(by.get(k, []), f'{k} {what}'.strip())}>"
        f"{esc(k)}</button></td><td>{v}</td></tr>"
        for k, v in counts.items()
    )


def stats_panel_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    if not stats:
        return ""
    cards = deck.main_cards
    mv_total = sum(_mv_or(c, 0) * c.quantity for c in cards if not is_land(c))
    types = stats.get("type_counts") or {}
    rarities = stats.get("rarity_counts") or {}
    type_rows = _qty_rows(types, cards, "types")
    subtypes = stats.get("subtype_counts") or {}
    keywords = stats.get("keyword_counts") or {}
    sub_rows = _qty_rows(subtypes, cards, "subtypes")
    kw_rows = _qty_rows(keywords, cards, "keywords")
    by_rarity: dict[str, list[DeckCard]] = {}
    for c in cards:
        by_rarity.setdefault((c.rarity or "").lower(), []).append(c)
    rarity_rows = "".join(
        f"<tr><td><button type='button' class='rowbtn'{_focus(by_rarity.get(k.lower(), []), k.capitalize())}>"
        f"{esc(k.capitalize())}</button></td><td>{v}</td></tr>"
        for k, v in rarities.items()
    )
    problems_html = legality_panel_html(deck, stats)
    odds_html = _odds_html(_library_cards(deck))
    checks_html = checks_panel_html(deck, stats)
    avg = stats.get("average_mana_value")
    avg_mv = "–" if avg is None else f"{avg:.2f}"
    no_types = "<tr><td class=muted>No type data</td></tr>"
    bracket_html = stats_bracket_html(stats)
    return (
        "<section class='panel stats' id='stats'><div class='head'><h2>Deck stats</h2></div>"
        "<div class='grid'><div>"
        f"{colours_html(deck, stats)}"
        f"<p class='avg'><b>Average mana value: {avg_mv}</b>"
        f"<br><span class='small'>Total mana value: {mana_value_text(mv_total)}</span></p>"
        f"{curve_html(cards)}"
        f"{odds_html}"
        "</div><div class='side'>"
        f"<div class='tiles'><div class='tile'><b>{stats.get('card_count', 0)}</b>"
        "<span>Deck size</span></div>"
        f"<div class='tile'><b>{stats.get('land_count', 0)}</b><span>Lands</span></div>"
        f"<div class='tile'><b>{est_cost_html(stats, tile=True)}</b><span>Est cost (Archidekt)</span></div>"
        f"<div class='tile'><b>{stats.get('priced_cards', 0)} of {stats.get('distinct', 0)}</b>"
        "<span>Different cards priced</span></div></div>"
        f"<h3>Quantity of types</h3><table class='qty'><tbody>{type_rows or no_types}</tbody></table>"
        + (f"<h3>Rarity</h3><table class='qty'><tbody>{rarity_rows}</tbody></table>" if rarity_rows else "")
        + (
            "<h3>Quantity by subtype</h3><div class='qtyscroll'><table class='qty'>"
            f"<tbody>{sub_rows}</tbody></table></div>"
            if sub_rows
            else ""
        )
        + "<h3>Quantity by keyword</h3>"
        + (
            f"<div class='qtyscroll'><table class='qty'><tbody>{kw_rows}</tbody></table></div>"
            if kw_rows
            else "<p class='small muted'>No keyword data: Archidekt sent no keywords for these cards.</p>"
        )
        + checks_html
        + problems_html
        + bracket_html
        + "</div></div></section>"
    )


def description_html(deck: Deck, *, own: bool = False) -> str:
    text = rich_text(getattr(deck, "description", "")).strip()
    if not text:
        why = "Add one in Deck settings." if own else "Its owner has not written one."
        body = f"<div class='ui-empty'><p class='t'>No description yet</p><p class='d'>{why}</p></div>"
    else:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        body = (
            "<div class='ui-fold' id='desc-body' data-fold>"
            + "".join(f"<p>{esc(p).replace(chr(10), '<br>')}</p>" for p in paras)
            + "</div><button type='button' class='disc ui-fold-more' aria-expanded='false' "
            "aria-controls='desc-body' hidden>Show more</button>"
        )
    return f"<section class='panel description'><h2>Description</h2>{body}</section>"


def _toolbar_making(html: str, did: str) -> str:
    opener = (
        f"<a class='btn addways' href='/decks/{did}/package' {ui.box_open_attr('package')} "
        "aria-haspopup='menu'>"
    )
    return html.replace(
        "autocomplete='off' aria-describedby", "autocomplete='off' disabled aria-describedby", 1
    ).replace(
        opener,
        "<a class='btn addways' aria-disabled='true' title='Changes wait until the deck is made'>",
        1,
    )


def deck_page_html(
    deck: Deck,
    stats: dict[str, Any] | None,
    *,
    own: bool,
    csrf: str | None,
    writes_enabled: bool,
    view: str,
    group: str,
    sort: str,
    q: str,
    notice: str = "",
    owned: dict[str, int] | None = None,
    forge_on: bool = False,
    waiting: list[dict[str, Any]] | None = None,
    boxes: str = "",
    before: str = "",
    making: bool = False,
    add_opts: dict[str, bool] | None = None,
    me_name: str = "",
) -> str:
    view = view if view in VIEWS else "text"
    group = group if group in GROUPS else "category"
    sort = sort if sort in SORTS else "name"
    return (
        before
        + banner_html(
            deck,
            stats,
            own=own,
            csrf=csrf,
            writes_enabled=writes_enabled,
            forge_on=forge_on,
            waiting=len(waiting or []),
            making=making,
        )
        + boxes
        + waiting_strip.deck_box_html(waiting or [], csrf=csrf, deck_id=str(deck.id))
        + notice
        + toolbar_html(
            deck, own=own, view=view, group=group, sort=sort, q=q, making=making, **(add_opts or {})
        )
        + cards_html(deck, view=view, group=group, sort=sort, q=q, own=own and not making, owned=owned)
        + stats_panel_html(deck, stats)
        + description_html(deck, own=own)
        + (
            comments_html(deck, writes_enabled=writes_enabled, me_name=me_name or (deck.owner if own else ""))
            if csrf
            else ""
        )
    )


STAT_LABELS = {
    "card_count": "Cards",
    "distinct": "Different cards",
    "land_count": "Lands",
    "nonland_count": "Nonlands",
    "average_mana_value": "Average mana value",
    "price_total": "Price",
    "priced_cards": "Different cards priced",
    "tutors": "Tutors",
    "extra_turns": "Extra turns",
    "mass_land_denial": "Mass land denial",
    "salt_total": "Salt",
}
COMPARE_FORGE_LINE = (
    "The same three precons for both decks, picked for the higher bracket. Each deck gets its own "
    "report under <a href='/reports'>Reports</a>."
)


def _delta_text(key: str, v: float) -> str:
    if key == "price_total":
        return f"${abs(v):,.2f}" if v > 0 else f"-${abs(v):,.2f}"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:.2f}"
    return f"{int(v)}"


def _compare_row(name: str, qty_text: str, cards: dict[str, DeckCard]) -> str:
    card = cards.get(name.split(" // ", 1)[0].strip().casefold())
    kind = esc(card.type_line.split(" — ")[0]) if card is not None and card.type_line else ""
    attrs = card_view_attrs(card, img=card_image(card)) if card is not None else ""
    if card is not None and card.custom:
        attrs += " data-custom='1'"
    return (
        f"<div class='tr{' turn' if '→' in qty_text else ''}'><span class='q'>{esc(qty_text)}</span>"
        f"<button type='button' class='cardlink' data-card='{esc(card.name if card else name)}'{attrs}>"
        f"<span class='nm'>{esc(name)}</span>"
        + (f"<span class='s'>{kind}</span>" if kind else "")
        + "</button>"
        f"<button type='button' class='kebab' aria-label='Menu for {esc(name)}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</button></div>"
    )


def precon_labels(precons: dict[str, list[dict[str, Any]]]) -> list[str]:
    return [
        f"{d['name']} ({set_name})"
        for set_name, rows in precons.items()
        for d in rows
        if d.get("id") and d.get("name")
    ]


def precon_by_label(precons: dict[str, list[dict[str, Any]]], text: str) -> int | None:
    want = " ".join(text.split()).casefold()
    if not want:
        return None
    by_name: list[int] = []
    for set_name, rows in precons.items():
        for d in rows:
            if not (d.get("id") and d.get("name")):
                continue
            if want == f"{d['name']} ({set_name})".casefold():
                return int(d["id"])
            if want == str(d["name"]).casefold():
                by_name.append(int(d["id"]))
    return by_name[0] if len(by_name) == 1 else None


def _compare_table(title: str, n: int, rows: str, empty: str) -> str:
    count = f"\u00a0<span class='n'>{n}</span>" if rows else ""
    body = (
        f"<div class='ui-table cmp-t' role='list'>{rows}</div>" if rows else f"<p class='muted'>{empty}</p>"
    )
    return f"<h2 class='cmp-h'>{title}{count}</h2>{body}"


def _cards(n: int) -> str:
    return "card" if n == 1 else "cards"


def _only_in(rows: list[dict[str, Any]]) -> str:
    return "Nothing but basic lands" if rows else "Nothing"


def compare_page_html(
    deck: Deck,
    *,
    other: Deck | dict[str, int] | None,
    other_name: str,
    other_ref: str,
    paste: str,
    result: dict[str, Any] | None,
    precons: dict[str, list[dict[str, Any]]],
    error: str = "",
    csrf: str | None = None,
    forge_on: bool = False,
    mine: list[dict[str, Any]] | None = None,
    snapshots: list[dict[str, Any]] | None = None,
    ab_on: bool = False,
) -> str:
    did = esc(deck.id)
    name = esc(deck_title(deck))
    options = esc(json.dumps(precon_labels(precons), ensure_ascii=False))
    is_snap = other_ref.startswith("snap_")
    shown = result is not None and other is not None and not error
    forge_html = (
        compare_forge_html(deck, other, other_name, csrf=csrf, forge_on=forge_on)
        if shown and not is_snap
        else ""
    )
    ab_html = (
        compare_ab_html(
            deck,
            other_ref,
            other_name,
            csrf=csrf,
            primary=not forge_html,
            forge=forge_on and isinstance(other, Deck) and _has_commander(deck) and _has_commander(other),
        )
        if shown and ab_on and isinstance(other, Deck)
        else ""
    )
    compare_kind = "" if forge_html or ab_html else "primary"
    form = (
        ui.back_link("Deck", f"/decks/{did}", cls="cmp-back")
        + ui.page_head(
            "Compare decks",
            f"Which cards differ between “{deck_title(deck)}” and another deck or list.",
        )
        + f"<form method='get' action='/decks/{did}/compare' class='panel cmp-form' "
        f"data-draft='compare:{did}'>"
        "<div class='row'><div class='field fld'><label for='cmp-with'>Other deck</label>"
        f"<input id='cmp-with' type='text' name='with' data-suggest='static' data-options='{options}' "
        f"value='{esc('' if is_snap else other_ref)}' "
        + ui.hint_attrs("Archidekt link or deck ID|Link or deck ID|Link or ID")
        + " autocomplete='off'></div>"
        f"<button type='submit' class='{compare_kind}'>{icon('swap')} Compare</button></div>"
        f"<details class='fold'{' open' if paste else ''}><summary class='fold-btn'>Paste a deck list instead"
        "</summary><textarea name='paste' rows='5' aria-label='Paste a deck list' "
        "placeholder='1 Sol Ring&#10;1 Arcane Signet'>"
        f"{esc(paste)}</textarea></details></form>"
    )
    form += compare_picker_html(deck, mine, snapshots, other_ref=other_ref, folded=shown)
    if error:
        return form + ui.notice(error, "error", html=True, role="alert")
    if result is None or other is None:
        return form
    cards: dict[str, DeckCard] = {}
    both = [d for d in (other, deck) if isinstance(d, Deck)]
    for rows in [d.cards for d in both] + [d.main_cards for d in both]:
        cards.update({front_name(c.name).casefold(): c for c in rows})
    sm = result["summary"]
    oq = f"“{other_name}”" if isinstance(other, Deck) else other_name
    oname = esc(oq)
    widgets = ui.widgets(
        [
            ui.widget(f"In {oq}", "decks", str(sm["before_size"]), unit=_cards(sm["before_size"])),
            ui.widget(
                f"In “{deck_title(deck)}”", "decks", str(sm["after_size"]), unit=_cards(sm["after_size"])
            ),
            ui.widget(
                "Taken out",
                "minus",
                str(sm["cut"]),
                unit=_cards(sm["cut"]),
                detail=f"{sm['cut_pct']}% of {oq}, basic lands aside",
            ),
            ui.widget(
                "Put in",
                "plus",
                str(sm["added"]),
                unit=_cards(sm["added"]),
                detail=f"{sm['added_pct']}% of “{deck_title(deck)}”, basic lands aside",
            ),
            ui.widget(
                "Kept",
                "check",
                str(sm["kept"]),
                unit=_cards(sm["kept"]),
                detail="Basic lands aside",
                wide_sm=True,
            ),
        ],
        label="The comparison",
        line="The comparison",
    )
    removed_rows = [r for r in copies_taken_out(result) if not is_basic_land(r["name"])]
    added_rows = [r for r in copies_put_in(result) if not is_basic_land(r["name"])]
    removed = "".join(_compare_row(r["name"], str(r["quantity"]), cards) for r in removed_rows)
    added = "".join(_compare_row(r["name"], str(r["quantity"]), cards) for r in added_rows)
    changed_rows = [r for r in result["changed"] if not is_basic_land(r["name"])]
    changed = "".join(_compare_row(r["name"], f"{r['before']}→{r['after']}", cards) for r in changed_rows)
    basics = "".join(
        _compare_row(b["name"], f"{b['before']}→{b['after']}", cards) for b in sm["basic_land_changes"]
    )
    counts = (
        _compare_table(
            "Changed counts",
            len(changed_rows),
            changed,
            "Only basic lands have a different count." if basics else "No card has a different count.",
        )
        + "<h3 class='cmp-sub'>Basic lands</h3>"
    )
    counts += (
        f"<div class='ui-table cmp-t' role='list'>{basics}</div>"
        if basics
        else "<p class='muted'>No difference in basic lands.</p>"
    )
    sides = [
        (
            removed,
            _compare_table(
                f"Taken out of {oname}",
                sum(r["quantity"] for r in removed_rows),
                removed,
                f"{_only_in(result['removed'])} is only in {oname}.",
            ),
        ),
        (
            added,
            _compare_table(
                f"Put into “{name}”",
                sum(r["quantity"] for r in added_rows),
                added,
                f"{_only_in(result['added'])} is only in this deck.",
            ),
        ),
        (changed or basics, counts),
    ]
    lists = "".join(f"<section class='cmp-none'>{body}</section>" for rows, body in sides if not rows)
    one_list = bool(removed) != bool(added)
    long = " cmp-long" if one_list and len(removed_rows or added_rows) > 1 else ""
    if one_list:
        sides = [sides[2], *sides[:2]]
    filled = "".join(
        f"<section class='cmp-col{long if i else ''}'>{body}</section>"
        for i, (rows, body) in enumerate(sides)
        if rows
    )
    if filled:
        lists += f"<div class='cmp-cols{' one' if one_list else ''}'>{filled}</div>"
    delta_html = ""
    delta = result.get("stats_delta")
    if delta:
        rows = [
            f"<div class='tr'><span class='t'>{esc(STAT_LABELS.get(k, k))}</span>"
            f"<span class='v'>{'+' if v > 0 else ''}{_delta_text(k, v)}</span></div>"
            for k, v in delta.items()
            if isinstance(v, (int, float)) and v != 0
        ]
        if rows:
            half = (len(rows) + 1) // 2
            cols = "".join(
                f"<div class='ui-table cmp-st'>{''.join(part)}</div>"
                for part in (rows[:half], rows[half:])
                if part
            )
        else:
            cols = (
                "<div class='ui-table cmp-st'><div class='tr'>"
                "<span class='muted'>No difference</span></div></div>"
            )
        delta_html = (
            f"<section class='cmp-stats'><h2 class='cmp-h'>Statistics: this deck minus {oname}</h2>"
            f"<div class='cmp-st2'>{cols}</div></section>"
        )
    return form + widgets + lists + delta_html + ab_html + forge_html


PICK_MOST = 12


def compare_picker_html(
    deck: Deck,
    mine: list[dict[str, Any]] | None,
    snapshots: list[dict[str, Any]] | None,
    *,
    other_ref: str,
    folded: bool,
) -> str:
    did = esc(deck.id)
    snaps = [x for x in snapshots or [] if x.get("snapshot_id")]
    decks_html = (
        compare_mine_html(str(deck.id), mine, other_ref=other_ref)
        if mine is not None
        else (
            "<div class='cmp-chips skeleton' aria-busy='true' aria-label='Reading your decks' "
            f"data-pick-src='/api/decks/mine?shape=pick&amp;deck={did}&amp;with={esc(other_ref)}'>"
            "<span></span><span></span><span></span></div>"
        )
    )
    if not decks_html and not snaps:
        return ""
    parts = []
    if snaps:
        parts.append(
            "<section class='ygrp cmp-list'><h3 class='ui-group cmp-sub'>Snapshots of this deck</h3>"
            "<div class='rows'>"
            + "".join(
                _compare_chip(
                    did,
                    f"snap_{x['snapshot_id']}",
                    ui.when_text(x.get("taken_at")),
                    plural(int(x["card_count"]), "card") if x.get("card_count") else "",
                    other_ref=other_ref,
                )
                for x in snaps
            )
            + "</div></section>"
        )
    if decks_html:
        parts.append(
            f"<section class='ygrp cmp-list'><h3 class='ui-group cmp-sub' data-pick-head>My decks</h3>"
            f"{decks_html}</section>"
        )
    inner = "".join(parts)
    if folded:
        return (
            "<details class='fold cmp-mine'><summary class='fold-btn'>Compare with another deck or snapshot"
            "</summary>"
            f"{inner}</details>"
        )
    return f"<section class='cmp-mine' aria-label='Your decks and snapshots'>{inner}</section>"


def _compare_chip(did: str, ref: str, text: str, sub: str = "", *, other_ref: str) -> str:
    cur = " aria-current='true'" if ref == other_ref else ""
    val = ui.row_value(sub)
    href = f"/decks/{did}/compare?with={esc(ref)}"
    return (
        f"<a class='yrow cmp-pick' href='{href}'{cur}><span class='lbl'>{esc(text)}</span>{val}"
        f"<span class='ch'>{icon('chev')}</span></a>"
    )


def compare_mine_html(deck_id: str, mine: list[dict[str, Any]], *, other_ref: str) -> str:
    did = esc(deck_id)
    decks_ = [d for d in mine if str(d.get("id")) != str(deck_id) and d.get("id")]
    decks_.sort(key=lambda d: str(d.get("name") or "").casefold())
    if not decks_:
        return ""

    def named(d: dict[str, Any]) -> str:
        return _compare_chip(did, str(d["id"]), str(d.get("name") or f"Deck {d['id']}"), other_ref=other_ref)

    first = "".join(named(d) for d in decks_[:PICK_MOST])
    rest = decks_[PICK_MOST:]
    more = (
        f"<details class='fold'><summary class='fold-btn'>Show {len(rest)} more</summary>"
        "<div class='rows'>" + "".join(named(d) for d in rest) + "</div></details>"
        if rest
        else ""
    )
    return f"<div class='rows'>{first}</div>{more}"


COMPARE_AB_LINE = (
    "Plays both decks alone, game for game under the same seeds, and keeps the result as a report. It "
    "changes nothing on Archidekt."
)


COMPARE_AB_FORGE = "Forge games too: both decks against the same opponents"


def compare_ab_html(
    deck: Deck, other_ref: str, other_name: str, *, csrf: str | None, primary: bool, forge: bool = False
) -> str:
    if not csrf or not other_ref:
        return ""
    kind = "btn-primary" if primary else "btn-plain"
    tick = (
        "<label class='check cmp-ab-forge'><input type='checkbox' name='forge' value='1' checked> "
        f"{COMPARE_AB_FORGE}</label>"
        if forge
        else ""
    )
    return (
        "<section class='ui-card cmp-forge cmp-ab'><h2>Solo test both (A/B)</h2>"
        f"<p class='muted small'>{COMPARE_AB_LINE}</p>"
        f"<form method='post' action='/decks/{esc(deck.id)}/compare/ab'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>{form_number()}"
        f"<input type='hidden' name='with' value='{esc(other_ref)}'>{tick}"
        f"<button type='submit' class='{kind}' data-busy-label='Starting…'>{icon('swap')} Solo test "
        f"“{esc(deck_title(deck))}” against “{esc(other_name)}”</button></form>"
        "</section>"
    )


def _has_commander(deck: Deck) -> bool:
    return any(deck.in_deck(c) and deck.is_commander(c) for c in deck.cards)


def compare_forge_html(deck: Deck, other: Any, other_name: str, *, csrf: str | None, forge_on: bool) -> str:
    if not (forge_on and csrf and isinstance(other, Deck) and _has_commander(deck) and _has_commander(other)):
        return ""
    return (
        "<section class='ui-card cmp-forge'><h2>Forge games against the same opponents</h2>"
        f"<p class='muted small'>{COMPARE_FORGE_LINE}</p>"
        f"<form method='post' action='/decks/{esc(deck.id)}/compare/forge'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>{form_number()}"
        f"<input type='hidden' name='with' value='{esc(other.id)}'>"
        "<button type='submit' class='btn-primary' data-busy-label='Starting…' "
        "title='Makes both reports and starts or queues their Forge games, then opens the second report'>"
        f"{icon('stats')} Test both "
        f"in Forge against the same opponents</button></form>"
        "</section>"
    )


COMPARE_CSS = """
.cmp-ab .cmp-ab-forge{display:flex;width:100%;min-height:var(--ctl);margin:.25rem 0 .75rem}
.cmp-form{margin:0 0 1rem}

.cmp-form .row{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end}

.cmp-form .row:is(.row){flex-direction:row}
.cmp-form .row .fld{flex:1000 1 12em;min-width:0;margin:0}
.cmp-form .fld label{display:block;font-weight:700;margin:0 0 .25rem}
.cmp-form .fld input{width:100%}
.cmp-form .row button{margin:0;flex:1 0 auto;justify-content:center}
.cmp-form .fold{margin-top:.5rem}
.cmp-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:1rem;
  align-items:start;margin:0 0 1rem}
.cmp-cols.one{grid-template-columns:minmax(0,1fr)}
.cmp-long .cmp-t{columns:18rem 2;column-gap:0;column-rule:1px solid var(--border-soft)}
.cmp-long .cmp-t .tr{break-inside:avoid}
.cmp-long .cmp-t .tr:first-child{border-top:1px solid transparent}
.cmp-h{margin:0 0 .5rem;text-wrap:balance;overflow-wrap:break-word}
.cmp-h .n{color:var(--text-muted);font-weight:400}
.cmp-sub{margin-top:1rem} .cmp-none{margin:0 0 1rem} .cmp-none p{margin:0}
.cmp-t{--cols:4rem minmax(0,1fr) var(--ctl-icon);--cols-md:4rem minmax(0,1fr) var(--ctl-icon);
  --cols-sm:3.6rem minmax(0,1fr) var(--ctl-icon)}
.cmp-t .tr{align-items:center}
@container (max-width:16em){
  .cmp-t .tr:has(> .kebab){grid-template-columns:minmax(1.3em,auto) minmax(0,1fr) var(--ctl-icon)}
  .cmp-t .tr.turn > .q{grid-column:1 / span 2}
  .cmp-t .tr.turn > .cardlink{grid-column:1 / span 2;grid-row:2}
  .cmp-t .tr.turn > .kebab{grid-column:3;grid-row:1 / span 2} }
.cmp-t .q{font-weight:900;color:var(--text-muted);white-space:nowrap;font-variant-numeric:tabular-nums}
.cmp-t .cardlink{display:flex;flex-direction:column;align-items:flex-start;min-height:var(--ctl);
  justify-content:center;
  width:100%;color:var(--text);text-align:left;cursor:pointer;user-select:none;-webkit-touch-callout:none}
.cmp-t .cardlink .nm{color:var(--link);font-weight:700;overflow-wrap:break-word}
.cmp-t .cardlink > :is(.nm,.s){max-width:100%}
.cmp-t .cardlink .s{display:block;font-size:.86rem;color:var(--text-muted)}
.cmp-t .cardlink:hover .nm{text-decoration:underline}
.cmp-stats{margin:0 0 1rem}
.cmp-st2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:0 1rem;
  align-items:start}
.cmp-st{--cols:minmax(0,1fr) 8rem;--cols-md:minmax(0,1fr) 8rem;--cols-sm:minmax(0,1fr) fit-content(7rem)}
.cmp-st .v{text-align:right;font-weight:900;font-variant-numeric:tabular-nums}
.cmp-forge button.btn-primary{white-space:normal;text-align:left;margin:0}
.cmp-forge > p{margin:0 0 .75rem}
.cmp-forge button{white-space:normal;text-align:left;margin:0}
.cmp-forge form{display:flex;flex-wrap:wrap;justify-content:flex-end}
.cmp-ab-forge{flex:1 1 100%}
.ui-widgets > .wdg > .lab{min-height:var(--lab-h,0px)}
.cmp-ab{margin:0 0 1rem}
.cmp-mine{margin:0 0 1rem}
.cmp-mine .cmp-sub:first-child{margin-top:0}

.cmp-list{margin:0 0 1rem}
.cmp-list details.fold{margin-top:.5rem}


.cmp-chips.skeleton{display:grid;gap:2px}
.cmp-chips.skeleton>span{height:50px;border-radius:var(--radius)}
@media (max-width:599.98px){ .cmp-form .row{flex-direction:column;align-items:stretch}
  .cmp-form .row button{width:100%} }
"""


def goldfish_data(deck: Deck, owned: dict[str, int] | None = None) -> dict[str, Any]:

    def have(card: DeckCard) -> bool:
        if owned is None:
            return bool(card.owned)
        return bool(owned.get(card.name.lower()) or owned.get(front_name(card.name).lower()))

    def entry(card: DeckCard) -> dict[str, Any]:
        out = {
            "name": card.name,
            "qty": card.quantity,
            "img": card_image(card) or "",
            "set": f"{card.set_code.upper()} {card.collector_number}".strip(),
            "finish": (card.modifier or "Normal").lower(),
            "rarity": card.rarity,
            "price": "" if card.price is None else card.price,
            "type": card.type_line,
            "mana": card.mana_cost,
            "text": card.oracle_text,
            "pt": f"{card.power}/{card.toughness}" if card.power or card.toughness else "",
            "loyalty": card.loyalty,
            "faces": [
                {
                    "name": f["name"],
                    "mana": f["mana_cost"],
                    "type": f["type_line"],
                    "text": f["text"],
                    "pt": f"{f['power']}/{f['toughness']}" if f["power"] or f["toughness"] else "",
                    "loyalty": f["loyalty"],
                }
                for f in card.faces
            ],
            "land": "Land" in card.types,
            "custom": card.custom,
            "owned": have(card),
        }
        return {k: v for k, v in out.items() if v not in ("", [], False)}

    main = [c for c in deck.cards if deck.in_deck(c) and c.quantity > 0]
    commanders = [c for c in main if deck.is_commander(c)]
    return {
        "commanders": [{**entry(c), "qty": 1} for c in commanders],
        "library": [
            entry(c) if not deck.is_commander(c) else {**entry(c), "qty": c.quantity - 1}
            for c in main
            if not deck.is_commander(c) or c.quantity > 1
        ],
    }


GOLDFISH_GUIDE_PREF = "goldfish_guide"
GOLDFISH_GUIDE_STEPS = (
    (
        "hand",
        "Look at your seven cards. Press Keep hand, or Mulligan for seven new ones. You are on the play: "
        "no draw on your first turn.",
    ),
    (
        "bottom",
        "After a mulligan, press Keep hand. If the game asks for cards to go on the bottom, select them, "
        "then press the button that puts them on the bottom.",
    ),
    ("land", "Play a land: select it in your hand and choose Play to the battlefield."),
    ("cast", "Tap lands for mana: select a land and choose Tap. Then play what you could pay for."),
    ("next", "Press Next turn: everything untaps and you draw a card."),
    ("again", "Keep going until the deck does what it was built to do. New game starts over."),
)
GOLDFISH_GUIDE_HIDE = "Hide the guide"
GOLDFISH_GUIDE_SHOW = "How to play"
GOLDFISH_GUIDE_ALL = "Show all steps"
GOLDFISH_GUIDE_CURRENT = "Show the current step only"
GOLDFISH_NOTE = "Nothing goes to Archidekt"
GOLDFISH_NO_SOLO = "No solo test yet."


def goldfish_guide_html(*, hidden: bool = False) -> str:
    steps = "".join(
        f"<li data-step='{key}'><span class='gf-step-n' aria-hidden='true'>{i}</span>"
        f"<span>{esc(text)}</span></li>"
        for i, (key, text) in enumerate(GOLDFISH_GUIDE_STEPS, start=1)
    )
    return (
        "<section class='panel gf-guide' id='gf-guide' aria-labelledby='gf-guide-h'"
        f"{' hidden' if hidden else ''}>"
        "<div class='gf-guide-head'><h2 id='gf-guide-h'>How to play</h2>"
        "<span class='gf-guide-btns'>"
        "<button type='button' class='disc gf-allsteps' aria-expanded='false' aria-controls='gf-steps' "
        f"data-all='{esc(GOLDFISH_GUIDE_ALL)}' data-current='{esc(GOLDFISH_GUIDE_CURRENT)}'>"
        f"{esc(GOLDFISH_GUIDE_ALL)}</button>"
        f"<button type='button' class='ui-cap' data-guide='hide'>{esc(GOLDFISH_GUIDE_HIDE)}</button>"
        "</span></div>"
        f"<ol class='gf-steps' id='gf-steps'>{steps}</ol>"
        "</section>"
    )


def goldfish_intro(size: int, *, commander: bool, customs: int = 0) -> str:
    rule = "First mulligan free" if commander else "No commander"
    facts = [plural(size, "card"), custom_cards_line(customs, "not played"), rule, GOLDFISH_NOTE]
    return " · ".join(x for x in facts if x)


def forge_solo_line(deck: Deck, solo: dict[str, Any] | None, *, csrf: str | None) -> str:
    did = esc(deck.id)
    if not solo:
        run = (
            f"<form method='post' action='/decks/{did}/report' class='inline'>"
            f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
            f"<button type='submit' class='run' data-busy-label='Testing…'>{icon('stats')} Run test</button>"
            "</form>"
            if csrf
            else ""
        )
        return (
            f"<div class='notice info gf-solo'><span>{GOLDFISH_NO_SOLO}</span>"
            f"<span class='gf-acts'>{run}</span></div>"
        )
    games = int(solo.get("games") or 0)
    rate = solo.get("won_rate")
    pct = (
        f"{round(float(rate) * 100) if float(rate) <= 1 else round(float(rate))}%"
        if rate is not None
        else "–"
    )
    turn = solo.get("median_won_turn")
    turn_text = f", median win turn {esc(turn)}" if turn is not None else ""
    finished = ui.when(solo.get("finished_at")) if solo.get("finished_at") else ""
    rid = esc(solo.get("report_id") or "")
    return (
        "<div class='notice info gf-solo' role='status'><span>Forge's solo test of this deck: won "
        f"{pct} of {plural(games, 'game')}{turn_text}.</span>"
        + (f"<span>{finished}</span>" if finished else "")
        + (f"<a href='/history/reports/{rid}'>Open the report</a>" if rid else "")
        + "</div>"
    )


_NO_SOLO_LINE = object()


def goldfish_page_html(
    deck: Deck,
    *,
    guide_hidden: bool = False,
    forge_solo: Any = _NO_SOLO_LINE,
    csrf: str | None = None,
    extra_head: str = "",
    models: str = "",
    owned: dict[str, int] | None = None,
) -> str:
    did = esc(deck.id)
    name = esc(deck_title(deck))
    data = goldfish_data(deck, owned)
    commander = bool(data["commanders"])
    size = sum(c["qty"] for c in data["library"]) + len(data["commanders"])
    zone = (
        "<section class='gf-zone' id='gf-{id}' aria-labelledby='gf-{id}-h'>"
        "<h2 id='gf-{id}-h'>{label} <span class='gf-n'></span></h2><div class='gf-row'></div></section>"
    )
    customs = sum(c.quantity for c in deck.custom_cards if custom_zone(c, deck) == "main")
    intro = goldfish_intro(size, commander=commander, customs=customs)
    js_data = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    solo = "" if forge_solo is _NO_SOLO_LINE else forge_solo_line(deck, forge_solo, csrf=csrf)
    if models and solo.endswith("</span></div>") and "gf-acts" in solo:
        solo, models = solo[: -len("</span></div>")] + models + "</span></div>", ""
    elif models and solo.endswith("</div>"):
        solo, models = solo[: -len("</div>")] + models + "</div>", ""
    return (
        ui.back_link("Deck", f"/decks/{did}", cls="gf-crumbs")
        + "<div class='ui-head'>"
        + ui.title("Goldfish")
        + "</div>"
        f"<p class='gf-deck'>{name}</p><p class='ui-sub gf-intro ui-dots'>"
        + "".join(f"<span>{esc(x)}</span>" for x in intro.split(" · "))
        + "</p>"
        "<section class='panel gf-head'>"
        + solo
        + extra_head
        + "<p class='gf-status ui-dots balanced' id='gf-status'></p>"
        "<p class='gf-hint' id='gf-hint'></p>"
        "<div class='gf-controls' role='group' aria-label='Game'>"
        "<button type='button' class='btn-primary' data-act='keep' hidden>Keep hand</button>"
        "<button type='button' data-act='mulligan' hidden>Mulligan</button>"
        "<button type='button' class='btn-primary' data-act='bottom' hidden>Put on bottom</button>"
        "<button type='button' class='btn-primary' data-act='draw' hidden>Draw a card</button>"
        "<button type='button' data-act='next' hidden>Next turn</button>"
        "<button type='button' data-act='untap' hidden>Untap all</button>"
        f"<button type='button' data-act='reset'>{icon('refresh')} New game</button>"
        f"<button type='button' class='gf-guide-show' data-guide='show'{'' if guide_hidden else ' hidden'}>"
        f"{icon('guide')} {esc(GOLDFISH_GUIDE_SHOW)}</button>"
        + models
        + f"<div class='gf-size'>{card_size_control()}</div>"
        "</div>"
        "<p class='sr-only' id='gf-live' aria-live='polite'></p>"
        "<noscript><p class='notice error'>The goldfish needs JavaScript.</p></noscript>"
        "</section>"
        + goldfish_guide_html(hidden=guide_hidden)
        + (zone.format(id="command", label="Command zone") if commander else "")
        + zone.format(id="battlefield", label="Battlefield")
        + zone.format(id="hand", label="Hand")
        + "<div class='gf-piles'>"
        + zone.format(id="graveyard", label="Graveyard")
        + zone.format(id="exile", label="Exile")
        + "</div>"
        + f"<script type='application/json' id='goldfish-data'>{js_data}</script>"
    )


GOLDFISH_CSS = """
.gf-deck{margin:0 0 .15rem;font-weight:700;overflow-wrap:break-word}
.gf-solo{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .75rem;margin:0}
.gf-solo form.inline{display:contents} .gf-solo button{margin:0}
.gf-solo > span{flex:1000 1 auto;min-width:0}
.gf-solo :is(button,.btn){margin:0;flex:1 1 auto;justify-content:center}
.gf-solo .gf-acts{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:.5rem;
  flex:0 1 auto;margin-left:auto;max-width:100%}
.gf-solo .gf-acts:empty{display:none}
@media (max-width:599.98px){ .notice.gf-solo{padding-inline:min(.75rem,11px)} }
.gf-solo .gf-acts .run{order:1}
.gf-head{container:gfhead / inline-size}
@container gfhead (max-width:27em){
  .gf-solo .gf-acts{grid-auto-flow:row;grid-auto-columns:auto}
  .gf-solo .gf-acts .run{order:-1} }
.gf-status{font-weight:700;margin:.6rem 0 .25rem}
.gf-hint{margin:0 0 .5rem} .gf-hint:empty{display:none}
.gf-controls{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.gf-controls [hidden]{display:none}
.gf-controls button{margin:0}
.gf-size{margin-left:auto}
@media (max-width:559.98px){
  .gf-controls > button{flex:1 1 8.4em;min-width:max-content}
  .gf-controls > .btn-primary{flex:1 1 100%;grid-column:1 / -1} }
.gf-size .cardsize{display:flex;flex-direction:row;flex-wrap:wrap;align-items:center;gap:.25rem .5rem;
  margin:0}
.gf-size .cardsize .lbl{color:var(--text-muted)}
.gf-size .sizeseg{max-width:100%}
.gf-size .sizeseg button{flex:0 1 auto;min-width:var(--ctl)}
.gf-controls:is(.even-rows,.fill-lines) .gf-size .sizeseg{flex:1 1 auto}
.gf-controls:is(.even-rows,.fill-lines) .gf-size .sizeseg button{flex:1 1 0}
.gf-controls .gf-size{flex:1 1 auto;order:2}
.gf-controls .gf-size .cardsize{justify-content:space-between}
@media (min-width:560px){
  .gf-controls > button{flex:0 1 7.4em;min-width:max-content;justify-content:center}
  .gf-controls > .btn-primary{order:1}
  .gf-controls .gf-size .cardsize{justify-content:flex-end}
  .gf-controls .gf-size.even-span{margin-left:0}
  .gf-controls .gf-size.even-span .cardsize{justify-content:space-between}
  @container gfhead (27em < width <= 37.5em){
    .gf-controls{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))} }
  @container gfhead (27em < width <= 46em){
    .gf-controls:has(> [data-act=untap]:not([hidden])){display:grid;
      grid-template-columns:repeat(3,minmax(0,1fr))}
    .gf-controls:has(> [data-act=untap]:not([hidden])) > .gf-size{grid-column:span 2} }
  @container gfhead (max-width:27em){ .gf-controls > .btn-primary{order:-1;flex:1 1 100%} } }
@media (min-width:560px) and (max-width:1279.98px){ .gf-controls > button{padding-inline:.5rem} }
@media (min-width:560px) and (max-width:599.98px){ .gf-controls > button{flex-grow:1} }
@media (min-width:1280px){ .gf-controls > button{flex-basis:8.5em} }
.gf-zone{background:var(--surface);border:1px solid var(--card-border);border-radius:var(--radius-panel);
  padding:1rem;margin:0 0 1rem;min-width:0}
.gf-zone h2{margin:0 0 .5rem}
.gf-zone .gf-n{color:var(--text-muted);font-weight:400}
.gf-row{--gw:130px;display:grid;
  grid-template-columns:repeat(auto-fill,minmax(var(--gw),calc(var(--gw) * 1.1)));
  gap:.5rem;align-items:start;min-height:2rem}
html[data-card-size=s] .gf-row{--gw:92px} html[data-card-size=l] .gf-row{--gw:180px}
.gf-row:has(.ph){--gw:130px} html[data-card-size=s] .gf-row:has(.ph){--gw:92px}
html[data-card-size=l] .gf-row:has(.ph){--gw:180px}
.gf-row + .gf-row{margin-top:.75rem;padding-top:.75rem;border-top:1px dashed var(--border)}
.gf-empty{margin:0;padding:.5rem 0}
.gf-row:has(> .gf-empty){display:block}
.gf-piles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:0 1rem}
.gf-c{display:flex;flex-direction:column;align-items:center;gap:2px;min-width:0}
.gf-c .kebab{flex:none}
html[data-card-size=s] .gf-c .kebab{display:none}
.gf-card{position:relative;width:100%;aspect-ratio:63/88;height:auto;
  min-height:0;padding:0;border:1px solid var(--card-border);border-radius:4.5%/3.2%;
  background:var(--surface-2);color:var(--text);overflow:hidden;display:block;cursor:pointer;
  user-select:none;-webkit-touch-callout:none;transition:transform .15s}
.gf-card img{width:100%;height:100%;object-fit:cover;display:block}
.gf-card .ph{display:flex;flex-direction:column;justify-content:space-between;min-height:100%;padding:.35rem;
  font-size:.78rem;text-align:left;line-height:1.2;min-width:0;max-width:100%;box-sizing:border-box}
.gf-card .ph .nm{min-width:0;overflow-wrap:break-word}
.gf-card .ph .ty{color:var(--text);min-width:0;overflow-wrap:break-word}
.gf-card:has(> .ph){min-height:auto;overflow:visible;display:flex;flex-direction:column}
.gf-card:has(> .ph) > .ph{flex:1 1 auto;align-self:stretch;width:100%}
.gf-card:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.gf-card.tapped{transform:rotate(90deg) scale(.72)}
.gf-card .tag{position:absolute;left:0;right:0;bottom:0;padding:.15rem .25rem;font-size:.75rem;
  font-weight:700;background:var(--orange);color:var(--on-orange);text-align:center}
.gf-card[aria-pressed=true]{outline:3px solid var(--orange-ctl);outline-offset:2px}
.gf-card[aria-pressed=true]:focus-visible{outline-color:var(--focus)}
@media (prefers-reduced-motion:reduce){.gf-card{transition:none}}
.gf-guide[hidden],.gf-guide-show[hidden]{display:none}
.gf-guide-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem}
.gf-guide h2{margin:0}
.gf-steps{list-style:none;margin:.5rem 0 0;padding:0;display:grid;gap:.1rem 1.5rem;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,22rem),1fr))}
.gf-steps li{display:flex;gap:.6rem;align-items:flex-start;padding:.35rem 0}
.gf-steps .gf-step-n{flex:none;display:inline-flex;align-items:center;justify-content:center;width:1.6rem;
  height:1.6rem;border-radius:50%;background:var(--surface-2);color:var(--text);font-weight:900;font-size:.85rem}
.gf-steps li[aria-current=step]{font-weight:700}
.gf-steps li[aria-current=step] .gf-step-n{background:var(--orange);color:var(--on-orange)}
.gf-steps li.done{color:var(--text-muted)}
.gf-guide-btns{display:flex;flex-wrap:wrap;gap:.4rem}
.gf-allsteps{display:none}
@media (max-width:599.98px){
  .gf-row{gap:4px;grid-template-columns:repeat(4,minmax(0,1fr))}
  html[data-card-size=s] .gf-row{grid-template-columns:repeat(7,minmax(0,1fr))}
  html[data-card-size=l] .gf-row{grid-template-columns:repeat(3,minmax(0,1fr))}
  .gf-row:has(.ph){grid-template-columns:repeat(auto-fill,minmax(calc((100% - 12px) / 4),1fr))}
  html[data-card-size=s] .gf-row:has(.ph){
    grid-template-columns:repeat(auto-fill,minmax(calc((100% - 24px) / 7),1fr))}
  html[data-card-size=l] .gf-row:has(.ph){
    grid-template-columns:repeat(auto-fill,minmax(calc((100% - 8px) / 3),1fr))}
  .gf-card .ph{padding:3px;font-size:.6rem}
}
@media (max-width:599.98px){
  .gf-allsteps{display:inline-flex}
  .gf-steps:not(.all):has(li[aria-current=step]) li:not([aria-current=step]){display:none}
  .gf-size{margin-left:0;flex-basis:100%}
  .gf-size .sizeseg{flex:1 1 auto} .gf-size .sizeseg button{flex:1 1 0}
}
"""

DECK_CSS_C = ""


LIST_ORDERS = {"updated": "Updated at", "created": "Created at", "name": "Name", "format": "Deck format"}


def colour_bar_html(colors: dict[str, Any] | None) -> str:
    parts = {k: float(v) for k, v in (colors or {}).items() if k in WUBRG and v}
    return _bar(parts, label="Color identity") if parts else "<div class='cbar empty'></div>"


TURNING_SIGNS = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}


def name_box_html(name: str, dotted: bool) -> str:
    name = "".join(c for c in name if unicodedata.bidirectional(c) not in TURNING_SIGNS)
    turned = any(unicodedata.bidirectional(c) in ("R", "AL") for c in name)
    first, space, last = ("", "", name) if turned else name.rstrip().rpartition(" ")
    lead = ui.whole_tokens(first, "_") + space
    if not dotted:
        return f"{lead}<span class='brk'>{esc(last).replace('_', '_<wbr>').removesuffix('<wbr>')}</span>"
    cut = len(last) - 1
    while cut > 0 and unicodedata.combining(last[cut]):
        cut -= 1
    words = esc(last[:cut]).replace("_", "_<wbr>")
    tail = f"<span class='tail'>{esc(last[cut:])}<span class='hang'>\u00a0·</span></span>"
    return f"{lead}<span class='brk'>{words}{tail}</span><span class='gap'> </span>"


def deck_card_html(
    d: dict[str, Any],
    *,
    cover: dict[str, Any] | None,
    selected: bool,
    show_owner: bool = False,
    own: bool = False,
    plain: bool = False,
    tick: bool = False,
) -> str:
    did = esc(d["id"])
    name = d.get("name") or "Unnamed deck"
    check = ""
    if tick and own:
        check = ui.check_cell("deck_id", str(d["id"]), f"Select {name}", form="decks-bulk")
    folder_id = d.get("folder_id")
    data = f" data-deck-id='{did}' data-deck-name='{esc(name)}' data-own='{1 if own else 0}'" + (
        f" data-folder='{esc(str(folder_id))}'" if folder_id is not None else ""
    )
    kebab = (
        f"<button type='button' class='kebab' aria-label='Menu for {esc(name)}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</button>"
    )
    art = image_url((cover or {}).get("scryfall_uid"), "art_crop")
    style = f" style=\"background-image:url('{esc(art)}')\"" if art else ""
    fmt = format_label(d.get("format_name")) if d.get("format_name") else ""
    if not fmt and isinstance(d.get("format"), str):
        fmt = format_label(d["format"])
    line = (fmt or format_label(None)) + deck_card_bracket_text(d.get("bracket"))
    tags = d.get("tags") or []
    pills = "".join(f"<span class='pill' title='{esc(t)}'>{esc(t)}</span>" for t in tags[:6])
    tags_html = f"<span class='tags'>{pills}</span>" if pills and not plain else ""
    initial = esc((d.get("name") or "?")[:1].upper())
    size = d.get("size")
    sub_bits: list[tuple[str, str]] = []
    named = show_owner and not d.get("owner_page")
    if named and d.get("owner"):
        sub_bits.append(("by ", str(d["owner"])))
    elif d.get("folder") and not d.get("owner_page"):
        sub_bits.append(("", str(d["folder"])))
    if d.get("views") and show_owner:
        sub_bits.append((f"{d['views']:,} views", ""))
    sub_text = " · ".join(lead + word for lead, word in sub_bits)
    when = ui.when(iso_ts(d.get("updated_at") or "")).replace(",\u00a0", ", ")
    sub_html = ""
    for i, (lead, word) in enumerate(sub_bits):
        dotted = bool(when) or i < len(sub_bits) - 1
        if word:
            sub_html += lead + name_box_html(word, dotted)
        else:
            sub_html += lead + ("\u00a0· " if dotted else "")
    sub_html += when
    return (
        f"<li class='deck{' selected' if selected else ''}'{data}>{check}<a href='/decks/{did}'>"
        f"<span class='thumb{' noart' if not art else ''}'{style}><span class='ini'>{initial}</span>"
        + (f"<span class='views'>{plural(size, 'card')}</span>" if size else "")
        + colour_bar_html(d.get("colors"))
        + "</span>"
        f"<span class='info{' plain' if plain else ''}'>"
        + (avatar_html(d.get("owner") or "", "sm") if named and not plain else "")
        + f"<span class='text'><span class='name' title='{esc(name)}'>{esc(name)}</span>"
        f"<span class='fmt' title='{esc(line)}'>{esc(line)}</span>"
        f"<span class='sub' title='{esc(sub_text)}'>{sub_html}</span>"
        "</span></span>"
        f"{tags_html}</a>{kebab}</li>"
    )


def covers_for(
    decks: list[dict[str, Any]], stored: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, Any]]:
    out = dict(stored or {})
    for d in decks:
        uid = d.get("featured_scryfall_id")
        if uid:
            out[str(d["id"])] = {"scryfall_uid": uid, "card_name": ""}
    return out


def deck_list_html(
    decks: list[dict[str, Any]],
    *,
    covers: dict[str, dict[str, Any]] | None = None,
    selected: str | None = None,
    q: str = "",
    view: str = "grid",
    show_owner: bool = False,
    folder: str = "",
    own: bool = False,
    plain: bool = False,
    tick: bool = False,
) -> str:
    if not decks:
        if folder:
            return (
                f"<div class='panel'><p>No decks in the folder “{esc(folder)}”"
                + (f" matching “{esc(q)}”" if q else "")
                + ".</p>"
                + f"<div class='ui-actions end'>{ui.button_link('Show every folder', '/decks')}</div>"
                + "</div>"
            )
        return (
            "<div class='panel'><p>No decks yet"
            + (f" matching “{esc(q)}”" if q else "")
            + ". Create one with New deck, or ask your assistant to propose a new deck.</p></div>"
        )
    items = "".join(
        deck_card_html(
            d,
            cover=(covers or {}).get(str(d["id"])),
            selected=bool(selected and str(d["id"]) == str(selected)),
            show_owner=show_owner,
            own=own,
            plain=plain,
            tick=tick,
        )
        for d in decks
    )
    return f"<ul class='plain decklist {esc(view)}'>{items}</ul>"


DECKS_UNREADABLE = "Your deck list couldn't be read from Archidekt. Try again."
DECKS_PARTLY_UNREADABLE = (
    "Part of your deck list couldn't be read from Archidekt, so some decks may be missing here. Try again."
)


def decks_unreadable_text(*, some_shown: bool) -> str:
    return DECKS_PARTLY_UNREADABLE if some_shown else DECKS_UNREADABLE


REREAD_KEEPS = ("q", "order", "view", "folder")


def reread_href(path: str, query: Any = ()) -> str:
    kept = [(k, v) for k, v in dict(query).items() if k in REREAD_KEEPS and v]
    return f"{path}?{urlencode([*kept, ('reread', '1')])}"


def decks_unreadable_html(*, some_shown: bool, panel: bool = True, again: str = "") -> str:
    text = decks_unreadable_text(some_shown=some_shown)
    return (
        f"<div class='{'panel ' if panel else ''}decks-unreadable' role='alert'><p>{esc(text)}</p>"
        f"<div class='actions'><a class='btn btn-primary' href='{esc(again)}'>Try again</a></div></div>"
    )


def deck_list_held_text(read_at: float, *, now: float | None = None) -> str:
    seconds = max(0, int((time.time() if now is None else now) - read_at))
    n, unit = (max(1, seconds // 60), "minute") if seconds < 3600 else (seconds // 3600, "hour")
    age = f"{n} {unit}{'' if n == 1 else 's'}"
    return f"Your deck list can't be read from Archidekt right now; this is how it was {age} ago."


def deck_list_held_html(read_at: float) -> str:
    return f"<p class='notice warn' role='status'>{esc(deck_list_held_text(read_at))}</p>"


def _age_words(read_at: float, now: float | None = None) -> str:
    seconds = max(0, int((time.time() if now is None else now) - read_at))
    n, unit = (max(1, seconds // 60), "minute") if seconds < 3600 else (seconds // 3600, "hour")
    return f"{n} {unit}{'' if n == 1 else 's'}"


def deck_held_text(read_at: float, why: str, *, now: float | None = None) -> str:
    return (
        f"{why.rstrip('.')}, so this is the deck as it was read {_age_words(read_at, now)} ago. "
        "Changes are off until Archidekt can be asked again."
    )


def deck_held_html(read_at: float, why: str, url: str) -> str:
    return (
        f"<p class='notice warn held' role='status'>{esc(deck_held_text(read_at, why))} "
        f"<a class='btn' href='{esc(url)}'>Try again</a></p>"
    )


def deck_check_html(deck_id: str, read_at: float | None, *, reload: bool) -> str:
    age = _age_words(read_at) if read_at else ""
    failed = (
        f"Archidekt can't be reached right now, so this is the deck as it was read {age} ago."
        if age
        else "Archidekt can't be reached right now, so this is the deck as it was last read."
    )
    return (
        f"<p class='notice deck-check' role='status' data-check='/decks/{esc(deck_id)}/check'"
        f" data-reload='{'1' if reload else '0'}' data-failed='{esc(failed)}'"
        f"{'' if reload else ' hidden'}>{'Checking Archidekt for changes…' if reload else ''}</p>"
    )


def deck_saving_html(deck_id: str, changes: int) -> str:
    what = "1 change" if changes == 1 else f"{changes} changes"
    return (
        f"<p class='notice saving' role='status' data-busy='/decks/{esc(deck_id)}/busy'>"
        f"{SPINNER} Saving {what}…</p>"
    )


def deck_count_text(total: int | None, *, pending: bool = False, in_folders: int = 0) -> str:
    if pending or total is None:
        return "Decks"
    text = f"{total} deck{'' if total == 1 else 's'}"
    return f"{text} · {in_folders} in folders" if in_folders else text


def deck_list_controls_html(
    *,
    q: str,
    order: str,
    view: str,
    folder: str,
    total: int | None,
    pending: bool = False,
    direction: str = "auto",
    colors: str = "",
    colour_mode: str = "incl",
    fmt: str = "",
    show: str = "",
    count_extra: str = "",
    in_folders: int = 0,
) -> str:
    keep = [("folder", folder)] if folder else []
    if show == "packages":
        keep.append(("show", show))
    here = f"/decks?{urlencode(keep)}" if keep else "/decks"
    formats = sorted({(n, format_label(n)) for n in FORMAT_NAMES.values()}, key=lambda f: f[1].lower())
    groups = sp.filter_grid(
        [
            sp.colours_group(
                label="Colors",
                name="c",
                chosen=colors,
                mode_name="cm",
                mode_options=sp.DECK_COLOUR_MODES,
                mode_value=colour_mode,
            ),
            sp.select_group(
                label="Format",
                name="format",
                options=[("", "Any format"), *formats],
                value=next((n for n, label in formats if fmt.casefold() in (n, label.casefold())), fmt),
                input_id="f-format",
            ),
        ]
    )
    bar = sp.results_bar(
        count_html=sp.count_html(
            deck_count_text(total, pending=pending, in_folders=in_folders), count_id="decks-total"
        )
        + count_extra,
        sort_html=sp.sort_group(
            order_name="order",
            orders=LIST_ORDERS.items(),
            order=order,
            order_id="f-order",
            dir_name="dir",
            direction=direction,
        ),
        view_html=sp.view_group(view),
        clear_html=f"<a class='btn sp-clear clr' href='{esc(here)}'>Clear filters</a>",
    )
    return (
        "<section class='panel spanel'><form method='get' action='/decks' id='listform' autocomplete='off' "
        "data-live>"
        + (f"<input type='hidden' name='folder' value='{esc(folder)}'>" if folder else "")
        + ("<input type='hidden' name='show' value='packages'>" if show == "packages" else "")
        + sp.name_row(
            label="Filter package name" if show == "packages" else "Filter deck name",
            name="q",
            value=q,
            placeholder="Package name|Name" if show == "packages" else "Deck name|Name",
            input_id="q",
            search_label="Filter",
            attrs=" maxlength='80'",
        )
        + sp.filters_sheet(
            groups,
            show_html=(
                "<button type='submit' class='btn-primary sp-show'>"
                f"Show {'packages' if show == 'packages' else 'decks'}</button>"
            ),
            clear_html=f"<a class='btn sp-clear' href='{esc(here)}'>Clear filters</a>",
        )
        + bar
        + "</form></section>"
    )


DECK_CSS = (
    """
.banner{position:relative;margin:0 calc(-1 * var(--gutter)) 1rem;color:#fff;isolation:isolate;z-index:2}
.banner{margin-top:calc(-1 * var(--main-top,1rem))}
.banner:has(details[open]){z-index:6}
@media (max-width:599.98px){ .banner.noart .strip{height:0} }
.banner::before{content:'';position:absolute;inset:0;z-index:-1;background:var(--surface-2) var(--art,
  none) center 30%/cover no-repeat;
  border-radius:0;overflow:hidden}
.banner .shade{background:linear-gradient(112deg,var(--banner-a),var(--banner-a) 25%,var(--banner-b) 76%,
  var(--banner-a));backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);padding:1rem}
.banner .controls details.dd .menu{z-index:40}
.banner .content{display:flex;justify-content:space-between;gap:1rem;max-width:2300px;margin:0 auto}
.banner .info{min-width:0;flex:1}
.banner h1.deckname{display:flex;align-items:center;gap:.5rem;margin:0 0 .5rem;
  font-size:max(var(--size-section),min(2rem,5vw));
  overflow-wrap:break-word}
.banner h1.deckname > span{min-width:0}
.banner .privacy{color:#d6d6d6;display:inline-flex}
.banner .row{display:flex;flex-wrap:wrap;column-gap:1rem;row-gap:.2rem;font-size:1.143rem;color:#d6d6d6;
  margin:.15rem 0;align-items:center}
.banner .row b.orange{color:#ffa94d;font-weight:700}
.banner .row > .cost[hidden]{display:none}
.banner .row .muted{color:rgba(255,255,255,.72)}
.banner .row .ui-when{color:inherit;font-size:inherit}
.banner .legal{display:inline-flex;align-items:center;gap:.3rem}
.banner .legal.ok svg{color:#1ebb6c} .banner .legal.bad svg{color:#f21b3f}
.banner .tags{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-top:1rem;color:#d6d6d6}

.banner .notags{opacity:.8}
.banner .controls{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:.5rem;
  margin-top:1rem}
.banner .controls .primary{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;flex:1 1 100%}
.banner .controls .primary > *,.banner .controls .primary > form.inline > button{flex:1 1 7.6em;
  min-width:max-content}
.banner .controls .primary :is(.btn,button){padding-inline:.35rem}
.banner .controls .primary > details.dd > summary.btn{width:100%}
.banner .controls .primary:is(.even-rows,.fill-lines){flex:1 1 100%}
.banner .controls .primary:is(.even-rows,.fill-lines) > *{flex:1 1 auto;min-width:0}
.banner .controls .btn,.banner .controls button{margin:0}
.banner .controls form.inline{display:contents}
.cardlink{background:none;border:0;padding:0;margin:0;color:var(--link);cursor:pointer;font:inherit;text-align:left}
.cardlink:hover{text-decoration:underline}
h3 .count{font-weight:400;color:var(--text-muted);font-size:.9rem}
.deltatable{border-collapse:collapse}
.deltatable th{text-align:left;font-weight:500;padding:.3rem 1rem .3rem 0}
.deltatable td{text-align:right;font-variant-numeric:tabular-nums}
.banner .social{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.5rem}
.banner .social > *{flex:1 1 auto}
@media (min-width:600px){
  .banner .social{--one-row:40rem;--part:calc(25% - .375rem)}
  .banner .social > .soc{flex:1 1 clamp(var(--part),calc((var(--one-row) - 100%) * 999),calc(50% - .25rem));
    min-width:0}
  .banner .social > .soc.soc{padding-inline:.4rem}
  .banner .social > .soc[data-social$=follow]{min-width:fit-content}
  .banner .social > .soc[data-social$=follow] > span{overflow-wrap:anywhere} }
@media (max-width:599.98px){
  .banner .social{display:flex;flex-wrap:wrap;gap:.4rem;
    margin:0;flex:1 1 auto;order:5;align-items:stretch;min-width:0}
  .banner .social > *{flex:1 1 max(0px,min(40%,(20rem - 100%) * 999));min-width:0}
  .banner .social > .soc:not([data-social$=follow]){min-width:min-content}
  .banner .social > .soc[data-social$=follow]{flex:1 1 100%;flex-wrap:wrap;
    padding-inline:min(1rem,6vw)}
  .banner .social > .soc[data-social=follow] > span{flex:1 1 min-content;max-width:max-content}
  .banner .social .soc{justify-content:center;min-width:0;padding:0 .6rem;gap:.35rem}
  .banner .social > .soc:not([data-social$=follow]){flex-wrap:wrap;align-content:center;gap:.1rem .3rem;
    padding:.4rem .1rem .3rem;font-size:.929rem}
  .banner .social > .soc:not([data-social$=follow]) > span:not(.sr-only){order:1;flex:1 0 100%;padding:0;
    text-align:center}
  .banner .social .soc > span:not(.nb){overflow-wrap:break-word;min-width:0}
  .banner .social .soc svg{flex:none}
  .banner .social .soc .n{text-box:trim-both cap alphabetic;margin-top:1px}
  .banner .social .confirm{flex:1 1 100%;grid-column:1 / -1} }
.banner .social .soc{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;
  min-height:var(--ctl);height:auto;padding:0 1rem;border-radius:var(--radius);
  border:1px solid var(--control-border);background:var(--surface);color:var(--text);
  font-weight:700;font-size:1rem;text-decoration:none;cursor:pointer;margin:0;line-height:1.2}
.banner .social .soc:hover,.banner .social .soc:focus-visible{background:var(--surface-2);color:var(--text)}
.banner .social .soc.on{background:var(--orange);border-color:var(--orange);color:var(--on-orange)}
.banner .social .soc.on:hover{color:var(--on-orange);filter:brightness(1.08)}
.banner .social .soc svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em)}
.banner .social .soc[disabled]{opacity:.6;cursor:progress}
.banner .social .soc[hidden]{display:none}
.banner .social .confirm{display:inline-flex;align-items:center;flex-wrap:wrap;gap:.4rem;background:#fff;
  color:#111;border-radius:17px;padding:.25rem .35rem .25rem .85rem;min-height:34px;max-width:100%;
  font-size:.9rem;font-weight:700;box-sizing:border-box}
.banner .social .confirm button{margin:0}
.banner .social .note{flex-basis:100%;grid-column:1 / -1;color:#ffd9b3;font-size:.9rem}
.banner .social .note a{color:#fff}
.comments .panel-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;
  gap:0 1rem}
.comments .panel-head [data-count]:empty{display:none}
.comments .panel-head h2 .cn{font-size:.65em;font-weight:600;color:var(--text-muted);white-space:nowrap}
.comments .panel-head h2{margin:0}
.panel.description > h2,.comments .panel-head h2{min-width:0;overflow-wrap:break-word}
@media (max-width:599.98px){ .toolbar form.views{
    grid-template-columns:repeat(auto-fit,minmax(min(100%,max(7.5rem,calc(50% - .5rem))),1fr))}
  .toolbar form.views > .field{grid-column:auto!important;grid-row:auto!important}
  @container (max-width:18.2em){ .toolbar form.views{grid-template-columns:minmax(0,1fr)} } }
.toolbar form.views .field,.toolbar form.views .sel,.toolbar form.views select{min-width:0}
.comments .thread{margin:.75rem 0 1rem}
.comments .thread:last-child,.comments .thread:last-child > :last-child{margin-bottom:0}
.comments .cmt{border-top:1px solid var(--border);padding:.6rem 0 .4rem}
.comments .cmt .who{display:flex;gap:.5rem;align-items:center;font-size:.85rem;color:var(--text-muted);
  min-height:var(--ctl);position:relative}
.comments .cmt .who:has(> .kebab){padding-right:max(48px,2.9rem)}
.comments .cmt .who b{color:var(--text)}
.comments .cmt .who .kebab{position:absolute;right:0;top:0;margin:0}
.comments .cmt p{margin:.3rem 0;white-space:pre-wrap;overflow-wrap:break-word}
.comments .cmt .replies{margin-left:1rem;border-left:2px solid var(--border);padding-left:.75rem}
.comments .cmt .acts .del{color:var(--danger-text)}
.comments .cmt form.editcomment{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.3rem 0}
.comments .cmt form.editcomment textarea{flex:1 1 100%}
.comments .cmt .confirmbar{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.3rem 0}
.comments .cmt .acts{display:flex;flex-wrap:wrap;gap:.25rem;align-items:center}
.comments .cmt .acts .pts{font-size:.85rem;color:var(--text-muted);padding:0 .3rem}
.comments .cmt .acts button.vote{gap:.3rem;font-variant-numeric:tabular-nums}
.comments .cmt .acts button.vote svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em)}
.comments .cmt .acts button.vote[aria-pressed=true]{color:var(--orange-text);font-weight:700}

.comments .cmt .acts .confirm{display:inline-flex;flex-wrap:wrap;gap:.4rem;align-items:center;min-width:0;
  font-size:.85rem}
.comments .cmt .acts .confirm > span{min-width:0;overflow-wrap:break-word}
.comments .cmt .acts .notice{flex-basis:100%;margin:.25rem 0 0}
.comments form.newcomment{display:flex;flex-direction:column;gap:.5rem}
.comments form.newcomment .racts{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.comments form.newcomment .racts .pub{flex:1 1 16rem;min-width:0;overflow-wrap:anywhere;
  color:var(--text-muted);font-size:.9rem;
  display:inline-flex;gap:.35rem;align-items:center}
.comments form.newcomment .racts .pub svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em);flex:none}
.comments form.newcomment .racts button{margin:0 0 0 auto;align-self:auto}
@media (max-width:599.98px){ .comments form.newcomment .racts button{flex:1 1 auto} }
.comments form.newcomment .replyto{display:flex;gap:.5rem;align-items:center;font-size:.9rem}
.comments form.newcomment .replyto button{margin:0}
.comments .confirmbar{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;padding:.5rem .75rem;
  background:var(--surface-2);border-radius:var(--radius)}
.comments .confirmbar button{margin:0}
.comments .confirmbar > .acts{display:flex;flex-wrap:wrap-reverse;gap:.5rem;margin:0 0 0 auto}
.comments .confirmbar > .acts > button{flex:1 1 5.5rem;min-width:5.5rem}
.comments .newcomment > .racts > [hidden]{display:none}
.comments .notice button{margin:0 0 0 .5rem}
.banner .owner{display:flex;flex-direction:column;align-items:center;gap:.35rem;color:#fff;
  text-decoration:none;font-weight:700;text-align:center;max-width:11.43rem;flex:none;order:1}
.banner .owner:hover{color:var(--orange)}
@media (min-width:600px){ .banner .content{display:flow-root}
  .banner .owner{float:right;margin:0 0 .5rem 1rem}
  .banner .content:has(h1.long-word) .owner{float:none;flex-direction:row;width:fit-content;
    max-width:100%;margin-left:0;text-align:start}
  .banner .info{min-width:0} }
.banner .strip{display:none}
.banner .owner .uname{overflow-wrap:break-word;min-width:0;max-width:100%}
.avatar{display:inline-flex;align-items:center;justify-content:center;border-radius:50%;
  background:var(--surface-3);color:var(--text);font-weight:900;border:1px solid var(--border);flex:none}
.banner .avatar{background:#3a3a3a;color:#fff;border-color:rgba(255,255,255,.4)}
.avatar.lg{width:2.55em;height:2.55em;font-size:1.4rem} .avatar.sm{width:2.6em;height:2.6em;font-size:1.1rem}
.avatar.xl{width:2.86em;height:2.86em;font-size:2rem}
.banner .thumb,.banner .sm{display:none}
.banner .top,.banner .titles,.banner .rows{display:contents}
@media (max-width:599.98px){
  .banner{margin-bottom:1rem}
  .banner .shade{padding:0}
  .banner .content{flex-direction:column;gap:0}
  .banner .strip,.banner .owner{display:none}
  .banner .info{padding:.65rem 1rem .6rem;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .6rem}
  .banner .top{display:flex;gap:.7rem;align-items:flex-start;flex-basis:100%;min-width:0;max-width:100%}
  .banner .thumb{display:block;width:64px;height:64px;border-radius:8px;object-fit:cover;flex:none;
    background:var(--surface-2);border:1px solid rgba(255,255,255,.25)}
  .banner .titles{display:block;min-width:0;flex:1 1 auto}
  .banner h1.deckname{margin:0 0 .15rem;font-size:max(1rem,min(1.357rem,6vw));line-height:1.25}
  .banner .rows{display:block;font-size:.929rem;color:#d6d6d6;line-height:1.5;min-width:0}
  .banner .rows .row{display:inline;margin:0}
  .banner .rows .row > :not(.lg):not(.legal){display:inline-block;margin-right:.6rem}
  .banner .rows .row > .legal{margin-right:.6rem}
  .banner .rows .fmt:not(.unset),.banner .rows .owner-sm{font-weight:700;color:#fff}
  .banner .rows .owner-sm{text-decoration:none;max-width:100%;overflow-wrap:break-word}
  .banner .rows .owner-sm{position:relative;padding:10px 0;margin-top:-10px;margin-bottom:-10px}
  .banner .rows .owner-sm::after{content:'';position:absolute;inset:0 0 0 min(0px,100% - var(--ctl))}
  .banner .rows .owner-sm:hover,.banner .rows .owner-sm:focus-visible{color:var(--orange);
    text-decoration:underline}
  .banner .lg{display:none} .banner .sm{display:inline}
  .banner .tags{margin:0 0 0 auto;order:6;font-size:.929rem}
  .banner .controls{flex-basis:100%;margin:0;order:4}
  .banner .controls .primary{display:flex;flex-wrap:wrap;width:100%;gap:.4rem}
  .banner .controls .primary :is(.btn,button){white-space:nowrap;gap:.3rem}
  .banner .controls .primary form.inline{display:contents}
  .banner .controls details.dd > summary.btn{width:100%}
  .banner .social-off{flex-basis:100%;margin:0;order:7}
}
.toolbar{padding:.5rem 1rem 1rem;position:relative;z-index:1}
.toolbar .controls{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem;align-items:end}
.toolbar .controls > form.views:first-child{grid-column:1 / -1}
.toolbar form.quick{margin:0} .toolbar .quickrow{display:flex;gap:.5rem}
.toolbar .quickrow input{min-width:0;flex:1}
.toolbar .quickrow button{margin:0;flex:none}
.toolbar .quickrow{flex-wrap:wrap} .toolbar .quickrow input{flex:1 1 10rem}
.toolbar .quickrow > .suggest{flex:1 1 10rem;min-width:min(10rem,100%)}
.toolbar .quickrow > .suggest > input{width:100%}
.toolbar .quickrow .addways{margin:0;flex:none;white-space:nowrap}
.toolbar .quickrow > :is(.suggest,input){flex-grow:1000}
.toolbar .quickrow > :is(.addways,.pickstart){flex:1 0 auto;justify-content:center;margin:0;
  white-space:nowrap}
.toolbar .quickrow > .histtools{flex:1 0 auto;display:inline-flex;gap:.5rem}
.toolbar .quickrow > .histtools > button{flex:1 0 auto;margin:0;justify-content:center}
.toolbar .quickrow > .histtools:not(:has(> :not([hidden]))){display:none}
.bulkbar:not(.on):not(:has(> .pickstart)):not(:has(> .status:not(:empty))){display:none}
@media (max-width:599.98px){ .toolbar .quickrow > :is(.pickstart,.histtools){display:none} }
.toolbar .quickrow .addto{flex:1 1 auto;max-width:100%;min-height:var(--ctl);margin:0;justify-content:center;
  padding-block:.35rem;border-radius:calc(var(--ctl) / 2);white-space:normal}
.toolbar .quickrow .addto .t{overflow-wrap:break-word;min-width:0;text-wrap:balance}
.toolbar .quickrow .addto svg.i{flex:none}
.toolbar form.quick.looking input{cursor:progress}
.toolbar .views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:end;gap:.5rem 1rem;
  margin:0}
.toolbar .views > .field{margin:0;min-width:0}
.toolbar .views > .field.filter{grid-column:1 / -1;grid-row:2}
.toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1 / 3}
.toolbar .views > .field.cardsize{grid-column:3;grid-row:2;justify-self:end;width:max-content;max-width:100%}
.toolbar .views > .field.cardsize .sizeseg{width:100%}
.toolbar .views > .field.cardsize .sizeseg button{flex:1 1 0}
.toolbar .views .hint{margin:0;color:var(--text-muted);font-size:.9rem;align-self:center}
@container (min-width:62em){
  .toolbar .views{grid-template-columns:repeat(3,minmax(0,18%)) minmax(0,1fr) auto}
  .toolbar .views > .field,.toolbar .views > .field:is(.filter,.cardsize){grid-row:1}
  .toolbar .views > .field.filter{grid-column:4 / 6}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:4}
  .toolbar .views > .field.cardsize{grid-column:5}
  .toolbar .views > .field.cardsize .sizeseg{width:auto} }
@container (min-width:31.01em) and (max-width:61.99em){
  .toolbar .views:has(> .field.cardsize){
    grid-template-columns:repeat(2,calc((100% - 2rem) / 3)) minmax(0,1fr) auto}
  .toolbar .views:has(> .field.cardsize) > .field:has([name=sort]){grid-column:3 / 5}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1 / 4}
  .toolbar .views:has(> .field.cardsize) > .field.cardsize{grid-column:4} }
@container (max-width:26em) or ((max-width:31em) and (min-width:400px)){
  .toolbar .views{grid-template-columns:minmax(0,1fr) auto;column-gap:.5rem}
  .toolbar .views > .field{grid-column:1 / -1}
  .toolbar .views > .field.filter{grid-column:1 / -1;grid-row:4}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1}
  .toolbar .views > .field.cardsize{grid-column:2;grid-row:4}
  .toolbar .views > .field.cardsize .sizeseg{width:auto}
  .toolbar .views > .field.cardsize .sizeseg button{flex:none} }
@container (min-width:520px) and (max-width:31em){
  .toolbar .views,.toolbar .views:has(> .field.cardsize){
    grid-template-columns:calc(50% - .25rem) minmax(0,1fr) auto;column-gap:.5rem}
  .toolbar .views > .field:has([name=view]){grid-column:1;grid-row:1}
  .toolbar .views > .field:has([name=group]){grid-column:2 / -1;grid-row:1}
  .toolbar .views > .field:has([name=sort]),
  .toolbar .views:has(> .field.cardsize) > .field:has([name=sort]){grid-column:1 / -1;grid-row:2}
  .toolbar .views > .field.filter{grid-column:1 / -1;grid-row:3}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1 / 3;grid-row:3}
  .toolbar .views > .field.cardsize{grid-column:3;grid-row:3} }
@container (min-width:520px) and (max-width:31em){
  .toolbar .quickrow > :is(.suggest,input){flex-basis:100%} }
@container (max-width:380px){
  .toolbar .views > .field.cardsize .sizeseg button{padding-inline:0;min-width:max(44px,1.6em)} }
.toolbar .viewbtn,.toolbar .toolmore{display:none}
.toolbar .vgrp{display:contents}
@media (max-width:599.98px){
  .toolbar.compact{padding:.5rem var(--gutter)}
  .toolbar.compact .controls{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem}
  .toolbar.compact form.quick{flex:1 1 9rem;min-width:0;margin:0}
  .toolbar.compact form.quick > label{position:absolute;width:1px;height:1px;overflow:hidden;
    clip:rect(0 0 0 0)}
  .toolbar.compact #quick{--plus:max(16px,1.1429rem);padding-left:calc(var(--plus) + 16px);
    background-repeat:no-repeat;background-position:10px center;background-size:var(--plus) var(--plus);
    background-image:url(/static/plus.svg)}
  .toolbar.compact .quickrow{flex-wrap:nowrap}
  .toolbar.compact form.quick:has(.addto){flex-basis:100%}
  .toolbar.compact .quickrow:has(.addto){flex-wrap:wrap}
  .toolbar.compact .quickrow .addto{max-width:100%}
  .toolbar.compact .quickrow .addways,.toolbar.compact form.views{display:none}
  .toolbar.compact .viewbtn{display:inline-flex;flex:0 0 auto;margin:0;min-height:var(--ctl);gap:.35rem;
    justify-content:center;max-width:100%}
  @media (max-width:359.98px){
    .toolbar.compact form.quick{flex-basis:100%}
    .toolbar.compact .viewbtn{flex:1 0 auto}
  }
  .toolbar.compact .viewbtn > .chev{flex:none;color:var(--orange-text)}
  .toolbar.compact .controls > .viewbtn{margin-left:auto}
  .toolbar.compact .toolmore{display:inline-flex;flex:0 0 auto;margin:0;width:var(--ctl);min-width:var(--ctl);
    min-height:var(--ctl);padding:0;justify-content:center}
  .toolbar.compact .vgrp{display:inline-flex;flex-wrap:wrap;gap:.5rem;flex:1 1 auto;min-width:0;
    max-width:100%}
  .toolbar.compact .vgrp > .viewbtn{flex:1000 1 auto;
    justify-content:center}
  .toolbar.compact .vgrp > .toolmore{flex:1 0 auto}
  .bulkbar:not(.on){display:none}
  .movehint{margin:-.25rem 0 .4rem;font-size:.85rem;color:var(--text-muted)}
  .deckview[data-drop][data-hint-top] .stackhead .meta::after{content:none}
}
.viewsheet .vrow{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .75rem;min-height:52px;
  padding-block:.25rem;
  border-top:1px solid var(--border-soft)}
.viewsheet .vrow:first-child{border-top:0}
.viewsheet .vrow > label,.viewsheet .vrow > .lbl{font-weight:600;flex:0 0 auto;margin:0}
.viewsheet .vrow > .msel-btn{width:auto;max-width:100%}
.viewsheet .vrow > :is(label,.lbl) ~ *{margin-left:auto}
.viewsheet .vrow select,.viewsheet .vrow .ui-search{width:auto;max-width:58%;min-width:0;margin-block:0}
.viewsheet .vrow .ui-search input{width:100%;max-width:none;margin:0}
.viewsheet .vrow .sizeseg{margin-block:0}
.viewsheet .vrow .sizeseg button{min-width:var(--ctl)}
.viewsheet .vrow .switch{margin-block:0}
.field .search{margin:0}
.toolbar .apply{margin-top:.5rem}
.toolbar{container-type:inline-size}
@media (max-width:599.98px){ .toolbar{padding:.5rem var(--gutter) .75rem}
  .toolbar .quickrow .addways{flex:1 1 100%;justify-content:center;min-width:0;white-space:normal;
    text-align:center;height:auto;min-height:var(--ctl)} }
.addpreview{display:grid;grid-template-columns:minmax(0,210px) minmax(0,1fr);gap:1rem;align-items:start}
.addpreview .appic img{display:block;width:100%;height:auto;aspect-ratio:63 / 88;object-fit:cover;
  border-radius:4.75% / 3.5%;background:var(--surface-2)}
.addpreview .appic .img-fallback{width:100%;height:auto;aspect-ratio:63 / 88;border-radius:4.75% / 3.5%}
.addpreview .apph{aspect-ratio:63 / 88;display:flex;align-items:center;justify-content:center;padding:1rem;
  text-align:center;border:1px dashed var(--border);border-radius:.75rem;color:var(--text-muted)}
.addpreview .aphead{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem .6rem;margin:0 0 .5rem;
  font-weight:600}
.mtgbox .addpreview .aptext{margin:0 0 .75rem;white-space:pre-line;overflow-wrap:break-word}
.mtgbox .addpreview .aphave{margin:0 0 .75rem}
.addpreview .apfields{display:grid;gap:.6rem}
.addpreview .afrow{display:grid;grid-template-columns:minmax(6rem,auto) minmax(0,1fr);gap:.25rem .75rem;
  align-items:center}
.addpreview .afrow > label{font-weight:600;margin:0}
.addpreview .afctl{min-width:0}
.addpreview .afctl > .sel,.addpreview .afctl select{width:100%;margin:0}
.addpreview .apprint{display:flex;width:100%;justify-content:space-between;gap:.5rem;margin:0;text-align:left;
  min-height:var(--ctl);height:auto;flex-wrap:wrap;padding-inline:var(--field-x);font-weight:400}
.addpreview .apprint .pl{min-width:0;overflow-wrap:break-word}
.addpreview .apprint .chg{color:var(--orange-text);font-weight:600}
.newcat{display:flex;gap:.35rem;align-items:center;width:100%}
.newcat input{flex:1 1 auto;min-width:0;margin:0}
.newcat .btn{flex:none;width:var(--ctl);min-width:var(--ctl);
  justify-content:center;margin:0}
@container (max-width:34em){
  .addpreview{grid-template-columns:minmax(0,min(210px,40%)) minmax(0,1fr)}
  .addpreview .afrow{grid-template-columns:minmax(0,1fr)} }
@container (max-width:24em){ .addpreview{grid-template-columns:1fr}
  .addpreview .appic{width:min(100%,210px,50vw);margin:0 auto} }
@media (max-width:599.98px){ .addpreview{grid-template-columns:1fr}
  .addpreview .appic{width:min(100%,154px,50vw);margin:0 auto} }
@media (max-width:420px){ .addpreview .afrow{grid-template-columns:1fr} }
.batch textarea{margin:.25rem 0 .75rem}
.batch .batchall{margin:.5rem 0 .75rem}
.batch .batchlist li{display:grid;grid-template-columns:3ch minmax(0,1fr) minmax(9rem,14rem);
  gap:.25rem .75rem}
.batch .batchlist .q{font-weight:700;font-variant-numeric:tabular-nums}
.batch .batchlist .nm{min-width:0;overflow-wrap:break-word}
.batch .batchlist .sel select{width:100%;margin:0}
.batch .batchlist li.miss{grid-template-columns:3ch minmax(0,1fr) auto}
.batch .batchsum{margin:.5rem 0 0}
.batch .batchbackup{display:flex;gap:.5rem;align-items:center;min-height:var(--ctl);margin:.5rem 0 0}
@media (max-width:599.98px){
  .batch .batchlist li,.batch .batchlist li.miss{grid-template-columns:3ch minmax(0,1fr)}
  .batch .batchlist li > .sel,.batch .batchlist li > .btn{grid-column:2} }
.c.justadded,.row.justadded{outline:3px solid var(--orange);outline-offset:2px;transition:outline-color .6s}
@media (prefers-reduced-motion:reduce){ .c.justadded,.row.justadded{transition:none} }
.stackhead{padding-top:.5rem;margin-bottom:.25rem}
.stackhead h2{display:flex;align-items:center;justify-content:space-between;gap:.5rem;font-size:1rem;margin:0}
.stackhead .title{min-width:0;overflow-wrap:break-word}
.stackhead h2:has(> .kebab){align-items:flex-start}
.stackhead h2:has(> .kebab) > .title{padding-block:max(0px,(var(--ctl) - 16px - 1lh) / 2)}
.stackhead h2.wide-word{flex-wrap:wrap;row-gap:0}
.stackhead h2.wide-word .title{order:2;flex:1 0 100%}
.stackhead h2.wide-word .kebab{margin-left:auto}
.stackhead .ww-trail{padding-top:max(0px,.25rem - 7px)}
.stackhead .outtag{display:inline-flex;vertical-align:middle;align-items:center;width:max-content;
  margin:0 0 .7rem;white-space:normal;
  overflow:visible;max-width:100%;line-height:1.25}
.stackhead .meta{font-size:.857rem;color:var(--text-muted);display:block}
.stackhead .meta:has(+ .outtag){margin-bottom:.7rem}
.stackhead .meta:not(.ww-room):has(+ .outtag){display:inline-block;width:max-content;max-width:100%;
  margin:0 .6rem .7rem 0;vertical-align:middle}
.stackhead summary.icon-only{min-width:28px;min-height:28px;width:auto;height:auto;border:0;
  background:transparent;
  color:var(--text-muted)}
.stackhead summary.icon-only:hover{color:var(--orange)}
.stackhead .kebab{--press:max(44px,var(--ctl) - 8px);flex:none;height:var(--press);min-height:0;
  padding-top:calc(var(--ctl) - var(--press));margin:-8px -6px calc(var(--ctl) - 8px - var(--press)) 0}
.stackhead:has(.outtag) .kebab,.stackhead h2.wide-word .kebab,
html[data-card-size=s] .deckview.stacks .stackhead .kebab{margin-bottom:0}
.stackhead .kebab.ww-trail{top:calc(var(--ww-t,0px) + max(8px,.28rem))!important;padding-block:0 16px}
.stackhead:has(.ww-trail){padding-bottom:5px}
.stackhead:has(> h2.wide-word + .meta:not(.ww-room,.ww-below,.ww-last)) .ww-trail{
  height:max(44px,1.6rem)}
.stackhead > h2.wide-word:has(.ww-trail) + .meta:not(.ww-room,.ww-below,.ww-last){padding-top:12px}
.deckview.stacks .stackhead .kebab{width:44px}

.deckview[data-catinfo] .stackhead h2{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
.deckview .addcat{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:.4rem;
  width:100%;min-height:var(--ctl);margin:.5rem 0 0;
  break-inside:avoid;page-break-inside:avoid}
.deckview .addcat.whole-span{column-span:all;grid-column:1 / -1;max-width:100%}
.deckview:is(.stacks,.text,.brewer) > .addcat{column-span:all;max-width:100%;margin:1rem 0 0}
.deckview + .panel{margin-top:1rem}
.mtgbox .catform{container-type:inline-size}
.mtgbox .catform .ds-sw{display:flex;flex-wrap:wrap;gap:0 1rem;margin-top:.5rem}
@container (max-width:17.9em){ .mtgbox .catform .ds-sw{flex-direction:column;align-items:flex-start} }
.mtgbox .tplform .tree{display:flex;flex-direction:column;max-height:40vh;overflow:auto}

.stats .pip,.ccard .pip{width:max(18px,1.2857em);height:max(18px,1.2857em)}
.deckview.text{columns:max(300px,21.4286em);column-gap:2rem}
.deckview.text .stack{break-inside:avoid;page-break-inside:avoid;margin-bottom:.75rem}
.deckview.text .stack,.deckview.brewer .stack{overflow:hidden;padding:0 12px;margin-left:-12px;
  margin-right:-12px}
.deckview.text li.row:focus-visible,.deckview.brewer li.row:focus-visible{outline-offset:-2px}
ul.rows{list-style:none;margin:0;padding:0}
ul.rows .row{display:grid;grid-template-columns:1.6rem minmax(0,1fr) auto 3rem 4.5rem;align-items:center;
  gap:.4rem;--rowh:30px;min-height:var(--rowh);grid-template-rows:minmax(var(--rowh),auto);
  border-top:1px solid var(--surface-2);position:relative}
ul.rows .row:hover{background:var(--surface-2)}
ul.rows .row.side .name,ul.rows .row.side .ty{color:var(--text-muted)}
ul.rows .q{color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
ul.rows :is(.row > .n,.nl){display:block;min-width:0;white-space:nowrap}
ul.rows .name ~ :is(.tagdot,.owned,.finish){margin-left:.35rem;vertical-align:middle}
ul.rows .unknown{color:var(--text-muted)}
ul.rows .n .name{font-weight:700;overflow-wrap:break-word;white-space:normal}
ul.rows .mc{min-width:0}
ul.rows .set{font-size:.78rem;color:var(--text-muted);text-align:center}
ul.rows .price{font-size:.86rem;color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
.finish{display:inline-flex;align-items:center;justify-content:center;min-width:max(16px,.857rem);
  min-height:16px;width:auto;height:auto;padding:0 .15em;border-radius:3px;line-height:1.2;
  font-size:.714rem;font-weight:900;background:linear-gradient(135deg,#f6d365,#b7e3ff 50%,#f6a5c0);
  color:#111;flex:none}
.custom-badge{display:inline-flex;align-items:center;min-height:16px;height:auto;padding:0 .35rem;
  border-radius:3px;
  font-size:.714rem;font-weight:900;letter-spacing:.02em;text-transform:uppercase;flex:none;
  background:var(--orange-tint);color:var(--orange-text);border:1px solid var(--orange-text)}
.deckview .c .custom-badge{position:absolute;right:6px;bottom:min(6px,3cqi);background:#fff3e0;color:#7a3d00;
  border-color:#7a3d00;line-height:1.2;padding:0 .4em;
  transform:scale(min(1,tan(atan2(64cqi,5.5em))));transform-origin:100% 100%}
.deckview .c.custom{isolation:isolate}
.deckview .c.custom img.pic{position:absolute;inset:0;z-index:0}
.deckview .c.custom .ph{z-index:0}
.deckview .c.custom .qty,.deckview .c.custom .tagdot,.deckview .c.custom .custom-badge{z-index:1}
ul.rows .hover:empty,ul.rows .row:hover .hover:empty{display:none}
.tagdot{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--orange);flex:none}
.tagdot{box-shadow:0 0 0 1px var(--dot-ring,transparent)}
.compmark{display:inline-flex;align-items:center;flex:none;min-height:18px;padding:0 .4rem;
  border-radius:999px;font-size:.72rem;font-weight:700;line-height:1;color:#fff;background:#b8236f}
ul.rows .row > .compmark{grid-column:2;grid-row:2;justify-self:start;margin:-.2rem 0 .35rem}
ul.rows .row.brew .compmark{align-self:flex-start}
ul.rows .row > .custom-badge{grid-column:2;grid-row:2;justify-self:start;margin:-.2rem 0 .35rem}
ul.rows .row.brew .custom-badge{align-self:flex-start}
.deckview .c .tagdot{position:absolute;right:8px;top:8px;width:14px;height:14px;box-shadow:0 0 0 2px #fff}
.owned{display:inline-block;width:max(9px,.643rem);height:max(9px,.643rem);border-radius:50%;background:#1ebb6c;
  flex:none;box-shadow:0 0 0 2px var(--bg)}
.deckview .c .owned{position:absolute;left:8px;bottom:8px;width:max(12px,.857rem);height:max(12px,.857rem);
  box-shadow:0 0 0 2px #fff}
ul.rows .hover{display:none;position:absolute;left:2rem;top:30px;z-index:12;width:223px;aspect-ratio:5/7;
  border-radius:4.5%;overflow:hidden;box-shadow:var(--shadow);background:var(--surface-2);pointer-events:none}
ul.rows .hover img{width:100%;height:100%;display:block}
@media (hover:hover) and (min-width:700px){ ul.rows .row:hover .hover{display:block} }
ul.rows{container-type:inline-size}
@container (22em < width <= 22.6em){
  .deckview:not(.table) ul.rows .row:not(.brew) > .n{grid-column:2 / span 2}
  .deckview:not(.table) ul.rows .row:not(.brew) > .mc{grid-column:2 / span 2;grid-row:2;justify-self:start;
    margin:-.1rem 0 .3rem}
  .deckview:not(.table) ul.rows .row:not(.brew) > .mc:empty{display:none}
  .deckview:not(.table) ul.rows .row:not(.brew) > .set{grid-column:4}
  .deckview:not(.table) ul.rows .row:not(.brew) > .price{grid-column:5}
  ul.rows .row:not(.brew) > .compmark,ul.rows .row:not(.brew) > .custom-badge{grid-row:3} }
@container (max-width:22em){
  ul.rows .row:not(.brew){grid-template-columns:minmax(1.6rem,max-content) minmax(0,1fr)}
  ul.rows .row:not(.brew) > .mc{grid-column:2;grid-row:2;justify-self:start;margin:-.1rem 0 .3rem}
  ul.rows .row:not(.brew) > .mc:empty{display:none}
  ul.rows .row:not(.brew) > .compmark,ul.rows .row:not(.brew) > .custom-badge{grid-row:3} }
@container (max-width:22em){
  .deckview:not(.table) ul.rows .row:not(.brew){grid-template-columns:
    minmax(1.6rem,max-content) minmax(0,1fr) auto auto}
  .deckview:not(.table) ul.rows .row:not(.brew) > .n{grid-column:2 / -1}
  .deckview:not(.table) ul.rows .row:not(.brew) > :is(.mc,.set,.price){grid-row:2;align-self:start}
  .deckview:not(.table) ul.rows .row:not(.brew) > .set{grid-column:3}
  .deckview:not(.table) ul.rows .row:not(.brew) > .price{grid-column:4;min-width:3.7em} }
@media (max-width:599.98px){ @container (max-width:26em){
  .deckview:not(.table) ul.rows .row:not(.brew){--rowh:0px;padding-top:.3rem;grid-template-columns:
    minmax(1.6rem,max-content) minmax(0,1fr) auto auto}
  .deckview:not(.table) ul.rows .row:not(.brew) > .n{grid-column:2 / -1}
  .deckview:not(.table) ul.rows .row:not(.brew) > :is(.mc,.set,.price){grid-row:2;align-self:start}
  .deckview:not(.table) ul.rows .row:not(.brew) > .mc{grid-column:2;justify-self:start;margin:-.1rem 0 .3rem}
  .deckview:not(.table) ul.rows .row:not(.brew) > .set{grid-column:3}
  .deckview:not(.table) ul.rows .row:not(.brew) > .price{grid-column:4;min-width:3.7em}
  ul.rows .row:not(.brew) > .compmark,ul.rows .row:not(.brew) > .custom-badge{grid-row:3} } }
@container (15em <= width <= 22em){
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)) > .n{
    grid-column:2 / span 1}
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)) > :is(.set,.price){
    grid-row:1;align-self:center} }
@media (max-width:599.98px){ @container (15em <= width <= 26em){
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)){
    --rowh:44px;padding-top:0}
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)) > .n{
    grid-column:2 / span 1}
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)) > .mc{display:none}
  .deckview:not(.table) ul.rows .row:has(> .mc:empty):not(.brew):not(:has(> .wide-word)) > :is(.set,.price){
    grid-row:1;align-self:center} } }
@container (max-width:13em){
  .deckview:not(.table) ul.rows .row:not(.brew){--qty:1.6rem;display:flex;flex-wrap:wrap;
    gap:0 .4rem;padding-left:calc(var(--qty) + .4rem)}
  .deckview:not(.table) ul.rows .row:not(.brew) > .q{flex:none;width:var(--qty);
    margin-left:calc(-1 * (var(--qty) + .4rem))}
  .deckview:not(.table) ul.rows .row:not(.brew) > .n{flex:1 1 0}
  .deckview:not(.table) ul.rows .row:not(.brew)::before{content:"";flex:0 0 100%;order:1}
  .deckview:not(.table) ul.rows .row:not(.brew) > :is(.mc,.set,.price){order:2;align-self:center}
  .deckview:not(.table) ul.rows .row:not(.brew) > .mc{margin:.2rem 0}
  .deckview:not(.table) ul.rows .row:not(.brew) > .set{flex:1 0 auto;text-align:right;padding-right:4.2em}
  .deckview:not(.table) ul.rows .row:not(.brew) > .price{min-width:4em;margin-left:calc(-4.2em - .2rem)}
  ul.rows .row:not(.brew) > :is(.compmark,.custom-badge){order:3;margin:0 0 .35rem} }
.deckview.carddrag ul.rows .row:hover .hover{display:none}
.deckview.carddrag.stacks .c:hover ~ .c{transform:none;transition:none}
.dragghost{position:fixed;left:0;top:0;pointer-events:none;will-change:transform;margin:0;z-index:70;
  opacity:.92;box-shadow:var(--shadow);background:var(--surface);border-radius:4.5%}
.dragghost .row{border-top:0;padding:0 .25rem}
.bulkbar{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;margin:0 0 .75rem}
.bulkbar .bulktools{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
.bulkbar .bulktools[hidden],.bulkbar .btn[hidden]{display:none}
.bulkbar select:not(.msel-native){width:auto;max-width:100%;min-width:0}
.bulkbar .msel-btn{max-width:100%;min-width:0}
.bulkbar .count{font-weight:600}
.bulkbar .histtools{display:inline-flex;gap:.5rem}
.bulkbar .tagform{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;flex-basis:100%;min-width:0}
.bulkbar .tagform[hidden]{display:none}
.bulkbar .tagform input[type=text]{width:auto;flex:1 1 10rem;min-width:0;max-width:18rem}
.bulkbar .tagform input[type=color]{width:var(--ctl);min-width:var(--ctl);height:var(--ctl);padding:2px}
.bulkbar .status{margin:0;flex-basis:100%} .bulkbar .status:empty{display:none}
.deckview.picking .c,.deckview.picking .row{cursor:pointer}
.deckview.picking .c.picked{outline:3px solid var(--orange);outline-offset:2px}
.deckview.picking .c.picked::after{content:'✓';position:absolute;left:50%;top:50%;
  transform:translate(-50%,-50%);
  width:var(--ctl);height:var(--ctl);border-radius:50%;background:var(--orange);color:#000;font-size:26px;font-weight:700;
  display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 3px var(--bg)}
.deckview.picking .row.picked{background:var(--surface-2);box-shadow:inset 4px 0 0 var(--orange)}
.deckview.picking .row.picked .name{font-weight:700}
.deckview.table .stack{margin-bottom:1rem}
.deckview.table ul.rows{display:grid;column-gap:.4rem;
  grid-template-columns:minmax(2rem,max-content) minmax(0,2fr) minmax(0,1.6fr) 2.5rem
  minmax(var(--cost-w,4rem),auto) 5.5rem minmax(4.5rem,max-content)}
.deckview.table ul.rows > :is(.row,.th){grid-column:1 / -1;grid-template-columns:subgrid}
.deckview.table ul.rows .th{display:grid;align-items:end;gap:.4rem;min-height:28px;padding:.25rem 0;
  font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--text-muted)}
@container (max-width:47.7em){
  .deckview.table ul.rows{grid-template-columns:minmax(1.6rem,max-content) minmax(0,3fr) minmax(5.2em,1.2fr)
    1.8rem min(var(--cost-w,3.5rem),calc(4 * max(18px,1.15em + 2px) + 8px)) 4.6rem 4.1rem}
  .deckview.table ul.rows .mc .mana{flex-wrap:wrap} }
.deckview.table ul.rows .ty{font-size:.86rem;color:var(--text-muted);overflow-wrap:break-word;min-width:0}
.deckview.table ul.rows > .th > *{font-size:inherit}
.deckview.table ul.rows .mv{text-align:center;font-variant-numeric:tabular-nums}
.deckview.table ul.rows .set{text-align:left;overflow-wrap:break-word;min-width:0}
@container (max-width:599.9px) or (max-width:35em) or ((max-width:47.7em) and (max-width:899.9px)){
  .deckview.table ul.rows{grid-template-columns:minmax(1.6rem,max-content) minmax(0,1fr)
    minmax(4.2em,auto) minmax(max(3.7em,var(--cost-w,0px)),auto)}
  .deckview.table ul.rows .th{height:auto;padding:.25rem 0}
  .deckview.table ul.rows > :is(.row,.th){grid-template-rows:auto auto;row-gap:0}
  .deckview.table ul.rows .ty{grid-column:2;grid-row:2}
  .deckview.table ul.rows .mv{grid-column:3;grid-row:1}
  .deckview.table ul.rows .mc{grid-column:4;grid-row:1}
  .deckview.table ul.rows .set{grid-column:3;grid-row:2}
  .deckview.table ul.rows .price{grid-column:4;grid-row:2}
  .deckview.table ul.rows .row > :is(.compmark,.custom-badge){grid-row:3;margin-top:.15rem} }
@container (max-width:22em) and ((max-width:599.9px) or (max-width:16em)){
  .deckview.table ul.rows{grid-template-columns:auto minmax(0,1fr) auto}
  .deckview.table ul.rows .th{height:auto;padding:.25rem 0}
  .deckview.table ul.rows > :is(.row,.th){grid-template-rows:auto auto auto;row-gap:0}
  .deckview.table ul.rows > :is(.row,.th) .mc{grid-column:2;grid-row:2;justify-self:start}
  .deckview.table ul.rows > :is(.row,.th) .price{grid-column:3;grid-row:2}
  .deckview.table ul.rows > .th .price{width:min-content;justify-self:end}
  .deckview.table ul.rows > :is(.row,.th) .ty{grid-column:2;grid-row:3}
  .deckview.table ul.rows > :is(.row,.th) .set{grid-column:3;grid-row:3;text-align:right}
  .deckview.table ul.rows > :is(.row,.th) .mv{text-align:right}
  .deckview.table ul.rows > .row:has(> .mc:empty) .ty{grid-row:2 / span 2;align-self:start}
  .deckview.table ul.rows .row > :is(.compmark,.custom-badge){grid-row:6;margin-top:.15rem} }
@container (max-width:13em){
  .deckview.table ul.rows{grid-template-columns:auto minmax(min-content,1fr) auto}
  .deckview.table ul.rows > :is(.row,.th) > :is(.n,.ty){grid-column:2 / -1}
  .deckview.table ul.rows > :is(.row,.th) .mv{grid-column:3;grid-row:2;justify-self:end}
  .deckview.table ul.rows > :is(.row,.th) .price{grid-column:3;grid-row:4}
  .deckview.table ul.rows > :is(.row,.th) .ty{grid-row:3}
  .deckview.table ul.rows > :is(.row,.th) .set{grid-column:2;grid-row:4;text-align:left}
  .deckview.table ul.rows > .row:has(> .mc:empty) .ty{grid-column:2;grid-row:2}
  .deckview.table ul.rows > .row:has(> .mc:empty) :is(.set,.price){grid-row:3} }
@container (max-width:13em){
  ul.rows .mc .mana{flex-wrap:wrap}
  .deckview.table ul.rows > .row .mc{padding-right:1.6em} }
.deckview.brewer{columns:340px;column-gap:1.5rem}
.deckview.brewer .stack{break-inside:avoid;page-break-inside:avoid;margin-bottom:1rem}
.deckview.brewer .stack:has(.row:nth-child(11)){break-inside:auto;page-break-inside:auto;overflow:clip}
.deckview.brewer .stackhead{break-inside:avoid;break-after:avoid}
.deckview.brewer .row{break-inside:avoid;page-break-inside:avoid}
ul.rows .row.brew{display:flex;align-items:flex-start;gap:.6rem;--rowh:0px;padding:.4rem 0}
.deckview:is(.text,.brewer) ul.rows .row{padding-right:3px}
.row.brew .art{width:56px;aspect-ratio:63/88;border-radius:4px;object-fit:cover;flex:none;
  background:var(--surface-2)}
.row.brew .bd{display:flex;flex-direction:column;gap:.15rem;min-width:0;flex:1;
  container-type:inline-size}
.row.brew .bd > .n{--qty:1.6rem;display:flow-root;min-width:0;
  padding-left:calc(var(--qty) + .35rem)}
.row.brew .n > .q{display:inline-block;margin-right:.35rem;
  min-width:var(--qty);text-align:left;margin-left:calc(-1 * (var(--qty) + .35rem))}
.row.brew .n > .nl{display:inline}
.row.brew .n > .mc{float:right;max-width:100%;margin-left:.35rem}
.row.brew .n > .mc:empty{display:none}
.row.brew .n > .mc .mana{flex-wrap:wrap;justify-content:flex-end}
@container (max-width:17em){ .row.brew .bd > .n{--qty:1.1rem} }
@container (max-width:10em){ .row.brew .bd > .n{--qty:.6rem} }
.row.brew .ty{font-size:.82rem;color:var(--text-muted)}
.row.brew .tx{font-size:.82rem;white-space:pre-line}
.row.brew .price{text-align:left}
.deckview.scroll .stack{margin-bottom:1rem;min-width:0}
.deckview.scroll .cards{display:flex;gap:min(.75rem,11px);overflow-x:auto;overscroll-behavior-x:contain;
  scroll-snap-type:x proximity;padding:.25rem .1rem .75rem;margin-inline:-.1rem;
  scroll-padding-inline:2.5rem .1rem}
.deckview.scroll .c{flex:0 0 clamp(140px,22vw,200px);scroll-snap-align:start}
.deckview.grid{display:grid;gap:1rem;align-items:start}
.deckview.stacks{display:block;columns:max(170px, var(--head-w,0px));column-gap:1rem}
.deckview.stacks > *{break-inside:avoid;page-break-inside:avoid;margin:0 auto 1rem}
.deckview .stack{min-width:0}
.deckview.grid{grid-template-columns:1fr}
.deckview .c{position:relative;aspect-ratio:5/7;border-radius:4.5%;border:2px solid var(--card-border);
  overflow:hidden;background:var(--surface-2);transition:transform .3s ease-in-out}
.deckview .c img{width:100%;height:100%;display:block;object-fit:cover}
.deckview .c .qty{position:absolute;top:0;left:0;width:2.764em;height:2.764em;box-sizing:border-box;
  clip-path:polygon(0 0,0 100%,100% 0);
  border-radius:.727em 0 0 0;background:#3a3a3a;color:#fff;font-size:5.5cqi;font-weight:700;line-height:1;
  padding:.364em 0 0 .4em;transform:scale(tan(atan2(5.5cqi,1em)));transform-origin:0 0}
.deckview .c .finish{position:absolute;left:6px;bottom:6px;box-shadow:0 0 0 1px #fff}
.deckview .c:has(> .owned) > .finish{left:calc(14px + max(12px,.857rem))}
.deckview .c .corner{position:absolute;top:0;right:0;width:30px;height:30px;
  clip-path:polygon(100% 0,0 0,100% 100%)}
.deckview .c .corner.comp{background:#e03997} .deckview .c .corner.gc{background:#fa890d}
.deckview .c .ph{position:relative;min-height:100%;min-width:0;max-width:100%;box-sizing:border-box;
  display:flex;flex-direction:column;
  justify-content:space-between;
  padding:12% 8% max(8%,2.33em);
  background:linear-gradient(160deg,var(--surface-3),var(--surface-2));
  font-size:.8rem}
.deckview .c:has(> .ph){overflow:visible;display:flex;flex-direction:column}
.deckview .c:has(> .ph) > .ph{flex:1 1 auto;border-radius:calc(4.5% - 2px)}
.deckview .c .ph .t{display:flex;justify-content:space-between;gap:.3rem;align-items:flex-start}
.deckview .c .ph .t{flex-wrap:wrap}
.deckview .c .ph .nm{font-weight:700;overflow-wrap:break-word;flex:1 1 min-content;
  min-width:clamp(0px,calc((1rem - 14.5px) * 1000),100%)}
.deckview.stacks .c .ph .nm{min-width:clamp(0px,calc((1rem - 14.5px) * 1000),min(5em,100%))}
.deckview .c .ph .t.wide-word > .nm{flex-basis:100%}
.deckview .c .ph .mana{gap:2px;padding:0}
.deckview .c .ph .mana .pip{box-shadow:0 0 0 1px rgba(0,0,0,.5)}
.deckview .c .ph .ty{color:var(--text);font-size:.72rem;overflow-wrap:break-word;min-width:0}
.deckview.stacks .cards{display:flex;flex-direction:column}
.deckview.stacks .c + .c{margin-top:-123%}
.deckview.stacks .c .ph{padding:3% 6% max(8%,26px) 15.2%}
.deckview.stacks .c .ph > .t.wide-word::before{content:"";flex:0 0 100%}
@container (width >= 5.9rem){
  html .deckview.stacks .stack .c > .ph:has(> .t.wide-word){padding-left:calc(15.2cqi / var(--shown));
    padding-right:2%}
  html .deckview.stacks .stack .c:not(:has(> .corner)) > .ph > .t.wide-word::before{content:none} }
.deckview{container-type:inline-size}
.deckview > .deck-empty{grid-column:1 / -1;margin:0}
.deckview.stacks .c:has(.corner) .ph .t{padding-right:26px}
.deckview.stacks .c .ph .t{align-items:center;min-height:0}
.deckview.stacks .c .ph .nm{flex:1 1 5.6em;min-width:0;overflow-wrap:break-word}
.deckview.stacks .c:has(> .ph) + .c{margin-top:calc(-140% + max(17%, calc(3% + 2.5rem), var(--above, 0px)))}
.deckview.stacks .cards.fanned .c:has(> .ph) + .c{
  margin-top:calc(-140% + max(32%, calc(18% + 2.5rem), calc(var(--above, 0px) + 15%)))}
.deckview.stacks .c[style*="display: none"]:has(> .ph) + .c{margin-top:-123%}
.deckview.stacks .cards.fanned .c[style*="display: none"]:has(> .ph) + .c{margin-top:-108%}
.deckview.stacks .c:has(> .ph):has(+ .c[style*="display: none"]):not(
  :nth-last-child(1 of :not([style*="display: none"]))){
  margin-bottom:calc(max(17%, var(--name-low, calc(3% + var(--strip-marks,0px) + 5rem))) - 17%)}
.deckview.stacks .c .ph .mana{flex:none}
.deckview.stacks .c{--foil-mark:max(16px,.857rem)}
.deckview.stacks .c:has(> :is(.owned,.finish)){--strip-marks:max(1.7rem,20px)}
.deckview.stacks .c:has(> .owned){--own-mark:max(12px,.857rem)}
.deckview.stacks .c:not(:has(> .ph)) > .finish{top:calc(15cqi + 1px);bottom:auto}
.deckview.stacks .c:not(:has(> .ph)) > .owned{top:calc(15cqi + 3px);bottom:auto}
.deckview.stacks .c:not(:has(> .ph)):has(> .owned):not(:last-child){
  margin-bottom:max(0px,calc(var(--own-mark) + 6px - var(--strip-spare,2%)))}
.deckview.stacks .c:not(:has(> .ph)):has(> .finish):not(:last-child){
  margin-bottom:max(0px,calc(var(--foil-mark) + 4px - var(--strip-spare,2%)))}
.deckview.stacks .cards.fanned .c{--strip-spare:10%}
@container (width > 0px){
  html .deckview.stacks .stack .cards .c:has(> :is(.owned,.finish)){
    --mark-strip:max(12.2cqi,var(--foil-mark) + 4px);
    --mark-mid:calc(var(--name-low,17cqi + var(--mark-strip) + 4px) - 4px - var(--mark-strip) / 2)}
  html .deckview.stacks .stack .cards .c:has(> :is(.owned,.finish)) > .ph > .t::after{
    content:"";flex:0 0 100%;height:calc(var(--mark-strip) / var(--shown))}
  html .deckview.stacks .stack .c:has(> .ph) > :is(.owned,.finish){
    left:calc(15.2cqi + 4px);top:calc(var(--mark-mid) - var(--own-mark) / 2);bottom:auto}
  html .deckview.stacks .stack .c:has(> .ph) > .finish{top:calc(var(--mark-mid) - var(--foil-mark) / 2)}
  html .deckview.stacks .stack .c:has(> .ph):has(> .owned) > .finish{
    left:calc(15.2cqi + 12px + var(--own-mark))} }
.deckview .c{cursor:pointer}
.deckview .c:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
@media (hover:hover){ .deckview.stacks .c:hover ~ .c{transform:translateY(90%)} }
.deckview.stacks .cards.fanned .c + .c{margin-top:-108%}
.deckview.stacks .cards.fanned .c{transform:none}
.deckview.stacks .cards.cards > .c:nth-child(1 of :not([style*="display: none"])):is(.c,:has(> .ph) + .c){
  margin-top:0}
.deckview .c.dragging{opacity:.4}
.deckview .row.dragging{outline:2px dashed var(--orange);outline-offset:-2px;background:var(--surface-2)}
.deckview .stack.dropping{outline:3px dashed var(--orange);outline-offset:4px;border-radius:5px}
.cardview{position:fixed;inset:0;z-index:60;display:none;align-items:center;justify-content:center;
  background:var(--scrim-strong,rgba(0,0,0,.78));padding:1.5rem;
  padding-top:max(1.5rem,var(--bar-room,60px));
  -webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
.cardview.open{display:flex}
html.cardview-open{overflow:hidden}
.cardview .box{display:grid;grid-template-columns:minmax(196px,336px) minmax(min(16rem,340px),1fr);
  grid-template-rows:auto minmax(0,1fr);grid-template-areas:'pic head' 'pic info';gap:.75rem 1.25rem;
  width:min(100%,58rem);max-height:100%;background:var(--surface);color:var(--text);
  border:1px solid var(--border);border-radius:var(--radius-panel);padding:1.25rem;
  box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:hidden;animation:cardin .16s ease-out;position:relative;
  --shut-w:2.4rem;--shut-h:2.4rem;--shut-top:1.25rem;--shut-in:1.25rem;
  --shut-gap:.75rem}
.cardview .shut{position:absolute;z-index:3;top:0;right:var(--shut-in);padding-top:var(--shut-top);
  pointer-events:none}
.cardview .hold{position:sticky;top:0;pointer-events:auto;background:var(--surface)}
@keyframes cardin{from{opacity:0;transform:translateY(8px) scale(.985)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){ .cardview .box{animation:none} }
.cardview .pane{grid-area:pic;min-width:0;align-self:start}
.cardview img,.cardview .ph{width:100%;aspect-ratio:5/7;border-radius:4.5%;object-fit:cover;
  background:var(--surface-2);display:block}
.cardview .ph{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.35rem;
  color:var(--text);padding:1rem;text-align:center;font-weight:700;font-size:1rem;overflow-wrap:break-word}
.cardview .pane > .ph{justify-content:safe center;align-content:safe center}
.cardview .ph .ty{font-weight:400;color:var(--text-muted);font-size:.9rem;text-wrap:balance}
.cardview .ph .custom-badge{margin-top:.25rem}
.cardview .info{grid-area:info;min-width:0;display:flex;flex-direction:column;gap:.75rem;min-height:0;
  overflow:auto;overscroll-behavior:contain}
.cardview .info > *{flex:none}
.cardview .head{grid-area:head;min-width:0;min-height:var(--shut-h);
  padding-right:calc(var(--shut-w) + var(--shut-gap))}
.cardview h3{margin:0;padding-top:max(0px,(var(--shut-h) - 1lh) / 2);font-size:var(--size-popup);
  line-height:1.3;display:flex;align-items:center;gap:.6rem;
  flex-wrap:wrap;overflow-wrap:break-word;min-width:0}
.cardview .close{display:flex;margin:0;width:var(--shut-w);min-height:var(--shut-h);height:var(--shut-h);
  font-size:1.5rem;line-height:1;font-weight:400;border-radius:50%}
.cardview .cv-ctx{border:1px solid var(--border-soft);border-left:3px solid var(--orange);
  border-radius:var(--radius);background:var(--surface-2);padding:.6rem .8rem;margin:0}
.cardview .cv-ctx p{margin:0;overflow-wrap:break-word}
.cardview .cv-ctx .k{font-size:.78rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  color:var(--text-muted)}
.cardview .cv-ctx .t{font-weight:700;margin:.1rem 0 .2rem}
.cardview .cv-ctx .d{color:var(--text-muted);font-size:.93rem;line-height:1.45}
.cardview .cv-ctx .d+.d{margin-top:.35rem}
.cardview .cv-ctx .ui-actions{justify-content:flex-end;margin:.5rem 0 0}
.cardview h4{margin:.9rem 0 .2rem;font-size:1.05rem;display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
.cardview .face:first-child h4{margin-top:0}
.cardview .typeline{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .75rem;margin:0 0 .5rem;
  font-weight:700;font-size:.95rem}
.cardview .typeline .pt{padding:0 .5rem;border:1px solid var(--border);border-radius:var(--radius);
  background:var(--bg)}
.cardview .rules{white-space:pre-line;font-size:1rem;line-height:1.5;margin:0 0 .6rem;
  overflow-wrap:break-word}
.cardview .flavor{font-style:italic;color:var(--text-muted);font-size:.93rem;white-space:pre-line;
  margin:0 0 .6rem;overflow-wrap:break-word}
.cardview .pv-marks{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:.4rem 1rem}
.cardview .pv-marks:empty{display:none}
.cardview .pv-marks li{display:inline-flex;align-items:center;gap:.45rem}
.cardview .pv-marks .finish{position:static;min-width:max(16px,1.6em);min-height:max(16px,1.6em)}
.cardview .facts{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.45rem 1rem;margin:0;
  font-size:.9rem;line-height:1.4;border-top:1px solid var(--border-soft);padding-top:.75rem;
  align-items:baseline}
.cardview .facts dd.legal{padding-top:0}
.cardview .facts dt{color:var(--text-muted);font-weight:700}
.cardview .facts dd{margin:0;min-width:0;overflow-wrap:break-word}
.cardview .facts dd.notes{white-space:pre-wrap}
.cardview .facts .gc{color:var(--orange-text);font-weight:700}
.cardview .chips{display:flex;flex-wrap:wrap;gap:.3rem}
.cardview .pane .flip{display:flex;margin:.5rem auto 0;min-height:40px}
.cardview .pane .flip[hidden]{display:none}
.cardview .more{display:flex;flex-wrap:wrap;gap:.4rem}
.cardview .more .btn{margin:0}
.cardview .rulings{font-size:.9rem;border-top:1px solid var(--border-soft);padding-top:.5rem}
.cardview .rulings ul{list-style:none;margin:0;padding:0;display:grid;gap:.6rem}
.cardview .rulings time{font-weight:700;color:var(--text-muted);font-size:.82rem;display:block}
.cardview .rulings p{margin:.1rem 0;line-height:1.45;overflow-wrap:break-word}
.cardview .rulings .src{font-size:.8rem}
.cardview .prices table{border-collapse:collapse;font-variant-numeric:tabular-nums;margin:.3rem 0}
.cardview .prices th,.cardview .prices td{padding:.15rem .6rem .15rem 0;text-align:left;
  border-bottom:1px solid var(--border-soft)}
.cardview .prices tr > :last-child{padding-right:0}
@container (max-width:22em){
  .cardview .prices table{display:block}
  .cardview .prices tr{display:flex;flex-wrap:wrap;column-gap:.6rem;
    border-bottom:1px solid var(--border-soft)}
  .cardview .prices :is(th,td){padding-right:0;border-bottom:0}
  .cardview .prices tr > :first-child{flex:0 0 min(100%,6.8em)} }
.cardview .printrow{display:flex;align-items:center;gap:.6rem;width:100%;min-height:var(--ctl);margin:0;
  padding:.5rem .85rem;text-align:left;font:inherit;color:var(--text);border:1px solid var(--border);
  border-radius:var(--radius);background:var(--surface-2);cursor:pointer}
.cardview .printrow:hover{border-color:var(--orange)}
.cardview .printrow:focus-visible{border-color:var(--focus)}
.cardview .printrow .pic{display:inline-flex;flex:none;color:var(--orange-text)}
.cardview .printrow .pic svg{width:max(18px,1.15em);height:max(18px,1.15em)}
.cardview .printrow .lbl{flex:none;color:var(--text-muted);font-weight:700}
.cardview .printrow .val{flex:1 1 auto;min-width:0;overflow-wrap:break-word}
.cardview .acts{display:flex;flex-wrap:wrap;gap:.5rem;padding-top:.25rem}
.cardview .acts .btn,.cardview .acts button{margin:0;flex:1 1 auto;justify-content:center;text-align:center}
.cardview .acts .br{flex-basis:100%;height:0;margin:-.5rem 0 0}
@media (max-width:700px){
  .cardview{padding:0 0 var(--tab-room,0px);align-items:flex-end;-webkit-backdrop-filter:none;
    backdrop-filter:none}
  .cardview .box{grid-template-columns:minmax(0,44%) minmax(0,1fr);grid-template-rows:auto auto;
    grid-template-areas:'pic head' 'info info';gap:.75rem;width:100%;
    max-height:calc(100vh - var(--tab-room,0px) - var(--bar-room,60px));
    max-height:calc(100dvh - var(--tab-room,0px) - var(--bar-room,60px));
    border-radius:var(--radius-panel) var(--radius-panel) 0 0;border-bottom:0;
    padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom));overflow:auto;animation-name:cardup;
    --shut-top:.75rem;--shut-in:.75rem;--shut-gap:.5rem}
  @keyframes cardup{from{transform:translateY(12px)}to{transform:none}}
  @media (max-width:599.98px){
    .cardview .head{padding:calc(var(--shut-h) + .5rem) 0 0}
    .cardview h3{padding-top:0} }
  .cardview .info{overflow:visible}
  .cardview .box.more-start{--shut-size:100% calc(var(--shut-top) + var(--shut-h) + .25rem)}
  .cardview .box.more-start .hold::before{width:200vw}

 }
@media (min-width:1400px){
  .cardview .box{width:min(100%,66rem);grid-template-columns:minmax(224px,378px) minmax(0,1fr)} }
@media (min-width:701px){
  .cardview{--pic-out:calc(max(1.5rem,var(--bar-room,60px)) + 4rem + 2px + var(--toast-room,0px))}
  .cardview .pane:has(.flip:not([hidden])){--pic-out:calc(max(1.5rem,var(--bar-room,60px)) + 4.5rem + 2px
    + max(44px,var(--ctl)) + var(--toast-room,0px))}
  .cardview .pane > img,.cardview .pane > .ph{width:min(100%,calc((100vh - var(--pic-out)) * 5 / 7));
    width:min(100%,calc((100dvh - var(--pic-out)) * 5 / 7));margin-inline:auto} }
.ctxmenu .headrow{display:flex;align-items:center;gap:.5rem;margin-bottom:.25rem;
  border-bottom:1px solid var(--border)}
.ctxmenu .headrow .head{flex:1 1 auto;min-width:0;border-bottom:0;margin-bottom:0}
.ctxmenu .headrow:has(> .qtyrow) .head{padding-block:0}
.ctxmenu .qtyrow{display:flex;align-items:center;gap:0;flex:none;cursor:default;
  margin:.2rem .5rem .35rem 0}
.ctxmenu .headrow.wide-word{flex-wrap:wrap}
.ctxmenu .headrow.wide-word .head{flex-basis:100%}
.ctxmenu .headrow.wide-word .qtyrow{margin-left:auto}
.ctxmenu .qtyrow .lbl{flex:1;margin-right:.5rem}
.mtgbox .body .mvform input[type=color]{width:var(--ctl);min-width:var(--ctl);height:var(--ctl);padding:2px}
.ctxmenu .qtyrow .n{min-width:max(24px,2ch);text-align:center;font-variant-numeric:tabular-nums}
.ctxmenu button.ghead.fold{display:flex;align-items:center;gap:.6rem;width:100%}
.ctxmenu .grp{display:flex;flex-direction:column}
.ctxmenu .grp[hidden]{display:none}
.ctxmenu .chev{margin-left:auto;transform:rotate(-90deg)}
.ctxmenu [aria-expanded=true] > .chev{transform:none}
.ctxmenu .sub,.ctxmenu .finsub{display:flex;flex-direction:column;background:var(--surface);
  border-top:1px solid var(--border);
  border-bottom:1px solid var(--border)}
.ctxmenu .sub[hidden],.ctxmenu .finsub[hidden]{display:none}
.ctxmenu .sub button,.ctxmenu .finsub button{padding-block:.35rem;padding-left:min(2.4rem,10cqi + 2px)}
.ctxmenu .sub .on:disabled,.ctxmenu .finsub .on:disabled{color:var(--toolbar-active);font-weight:700;
  opacity:1}
.ctxmenu .off[aria-disabled=true]{opacity:.65;cursor:default}
  .cardview .box{--shut-w:max(44px,2.5rem);--shut-h:max(44px,2.5rem)}
.deckview .c.held,.deckview .row.held{outline:3px solid var(--orange);outline-offset:2px}
.toast.deck-toast{z-index:201}
.deck-toast .acts a:not(.btn){color:var(--orange-text);font-weight:700;text-decoration:underline}
.edhplay-toast .msg > span{display:block} .edhplay-toast .msg > span+span{margin-top:.3rem}
.xcustom,.mtgbox .body .xcustom{margin:0 0 .5rem}
.mtgbox .body .xlost{margin:0 0 .5rem}
#export .xpane{margin-top:0}
.mtgbox .body .xpane > .small:has(+ .xlost){margin-bottom:.35rem}
.xtabs.hubseg.seg-col{display:grid !important;grid-template-columns:repeat(2,minmax(0,1fr));width:100%}
.xtabs.hubseg.seg-col:has(> :last-child:nth-child(odd)){grid-template-columns:minmax(0,1fr)}
.xtabs.hubseg.seg-col > *{justify-content:center !important;text-align:center;white-space:normal !important;
  padding-inline:.25rem}
.edhplay-dialog details.disclosure{margin:0;padding-top:.15rem}
.edhplay-dialog details.disclosure > summary{min-height:var(--ctl)}
.edhplay-dialog p{margin:0}
.edhplay-dialog .edhplay-state{display:flex;flex-direction:column;gap:.5rem}
.deckview.grid .cards{--tile-max:187px;display:grid;gap:1rem;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,170px),1fr))}
@media (max-width:599.98px){
  .deckview.stacks{columns:max(100px, 6.5em, var(--head-w,0px)) 2;column-gap:.75rem}
  .deckview.stacks{container-type:inline-size}
  .deckview.stacks .cards{
    max-width:min(calc(var(--stack-w,170px) * 1.1), calc(var(--full-w,100cqw) / 2 - .375rem))}
  .deckview.stacks > *{margin-bottom:.75rem} }
.deckview.stacks .stack{min-width:0}
.stats{container:stats/inline-size}
.stats .head{display:flex;justify-content:space-between;align-items:center;gap:1rem}
.stats .grid{display:grid;grid-template-columns:minmax(0,2fr) minmax(16rem,1fr);gap:1.5rem}
@container stats (max-width:16em){
  .stats .side table.qty td{padding-left:0;padding-right:0} .stats .side .rowbtn{margin-left:0}
  .stats .side table.qty td:last-child{padding-left:.5rem;padding-right:.25rem}
  .stats table.oddstable :is(td,th):is(:is(td,th)){padding-inline:0}
  .stats table.oddstable :is(td,th):not(:first-child){padding-left:.4rem} }
.stats .lbl{font-weight:700;margin:.75rem 0 .25rem}
.cbar{display:flex;height:36px;border-radius:3px;overflow:hidden;background:var(--surface-2);gap:2px}
.cbar .seg{display:block;height:100%;clip-path:polygon(0 0,100% 0,calc(100% - 7px) 100%,0 100%);min-width:6px}
.cbar.empty{align-items:center;justify-content:center;font-size:.8rem;color:var(--text-muted)}
.seg-W{background:#f8f6d8} .seg-U{background:#92c5de} .seg-B{background:#8a8a8a} .seg-R{background:#e6948a}
.seg-G{background:#a6d8a0} .seg-C{background:#cbc2bf}
.ccards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:1rem;margin-top:1rem}
.ccard{border-radius:3px;padding:.75rem;
  background:color-mix(in srgb,var(--surface-2) 35%,var(--surface))}
.ccard .cname{font-weight:700;display:flex;align-items:center;gap:.4rem;margin-bottom:.25rem}
.ccard .lbl{margin:.5rem 0 .25rem;font-size:.93rem}
.pbar{position:relative;height:max(26px,calc(.8rem * 1.35 + 4px));border-radius:3px;
  background:var(--surface-2);overflow:hidden}
.pbar .fill{position:absolute;left:0;top:0;bottom:0}
.pbar b{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);font-size:.8rem;
  background:var(--surface);color:var(--text);padding:0 .35rem;border-radius:3px;
  border:1px solid var(--border)}
.ccard .sub{font-size:.8rem;color:var(--text-muted);text-align:center;margin-top:.2rem}
.stats .avg{margin:1rem 0 .25rem}
.curve{display:flex;align-items:flex-end;height:9rem;padding:.25rem 0;
  border-bottom:1px solid var(--border)}
.curve .bar{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;
  justify-content:flex-end;height:100%;font-size:.75rem}
.curve .bar .col{display:flex;flex-direction:column-reverse;flex:none;width:70%;
  height:calc((100% - 1.4rem) * var(--n));gap:2px;
  border-radius:2px 2px 0 0;overflow:hidden}
.curvebox{container:curvebox/inline-size}
@container curvebox (max-width:25.15rem){
  .curvebox [data-curve]:not([hidden]){display:grid;grid-template-columns:max-content minmax(0,1fr);
    column-gap:.5rem;overflow:visible}
  .curvebox .curve,.curvebox .curveaxis{display:contents}
  .curvebox .curve .bar{grid-column:2;flex-direction:row-reverse;justify-content:flex-end;
    align-items:center;gap:.4rem;height:auto;min-height:var(--ctl);font-size:.86rem;
    border-left:1px solid var(--border)}
  .curvebox .curve .bar b{margin:0}
  .curvebox .curve .bar .col{flex-direction:row;width:calc((100% - 3em) * var(--n));
    height:max(16px,1.1em);
    border-radius:0 2px 2px 0}
  .curvebox .curveaxis .mv{grid-column:1;min-width:var(--ctl);min-height:var(--ctl);padding:0 .25rem}
  .curvebox .slegend{grid-column:1 / -1}
  .curvebox .curve .bar:nth-child(1),.curvebox .curveaxis .mv:nth-child(1){grid-row:1}
  .curvebox .curve .bar:nth-child(2),.curvebox .curveaxis .mv:nth-child(2){grid-row:2}
  .curvebox .curve .bar:nth-child(3),.curvebox .curveaxis .mv:nth-child(3){grid-row:3}
  .curvebox .curve .bar:nth-child(4),.curvebox .curveaxis .mv:nth-child(4){grid-row:4}
  .curvebox .curve .bar:nth-child(5),.curvebox .curveaxis .mv:nth-child(5){grid-row:5}
  .curvebox .curve .bar:nth-child(6),.curvebox .curveaxis .mv:nth-child(6){grid-row:6}
  .curvebox .curve .bar:nth-child(7),.curvebox .curveaxis .mv:nth-child(7){grid-row:7}
  .curvebox .curve .bar:nth-child(8),.curvebox .curveaxis .mv:nth-child(8){grid-row:8}
  .curvebox .slegend{grid-row:9}
}
.curve .bar b{font-variant-numeric:tabular-nums;margin-bottom:.15rem}
.statbox{min-width:0}
.statctl{display:flex;flex-direction:column;align-items:stretch;gap:.35rem;margin:.75rem 0 .25rem;
  font-size:.9rem}
.statctl[hidden]{display:none}
.statctl > .lbl{font-weight:700}
.statctl > .ui-chips{flex:none;min-width:0;margin:0;align-items:center;gap:.5rem .75rem;flex-wrap:wrap;
  overflow:visible;-webkit-mask-image:none;mask-image:none}
.statctl .ui-chips > *{flex:none}
.sg{display:block;flex:1 1 0;min-height:2px;background:var(--orange);cursor:pointer}
.k1{background:#3987e5} .k2{background:#eb6834} .k3{background:#1baf7a} .k4{background:#eda100}
.k5{background:#e87ba4} .k6{background:#9085e9} .k7{background:#e34948} .k0{background:#8a8a8a}
.curveaxis{display:flex}
.curveaxis .mv{flex:1;min-width:0;min-height:28px;padding:0;border:0;background:none;font-weight:700;
  font-size:.8rem;color:var(--text)}
.curveaxis span.mv{display:flex;align-items:center;justify-content:center;color:var(--text-muted)}
.curveaxis .mv:hover:not(:disabled),.slegend button:hover,.rowbtn:hover{background:var(--surface-2)}
.slegend{list-style:none;display:flex;flex-wrap:wrap;gap:.25rem .5rem;margin:.5rem 0 0;padding:0}
.slegend button{min-height:28px;padding:0 .4rem;border:0;background:none;font-size:.85rem;gap:.35rem;
  color:var(--text);font-weight:400;max-width:100%;overflow-wrap:break-word;text-align:left}
.slegend button b{font-variant-numeric:tabular-nums}
.slegend .sw{display:inline-block;flex:none;width:.8rem;height:.8rem;border-radius:2px}
.cbar .seg[data-focus],.pie path[data-focus]{cursor:pointer}
.pies{display:flex;flex-wrap:wrap;gap:1rem 2rem;margin-top:.5rem}
.pie{margin:0;flex:1 1 12rem;min-width:0;display:flex;flex-direction:column;align-items:flex-start}
.pie figcaption{font-weight:700;margin-bottom:.35rem}
.pie svg{width:9rem;height:9rem;max-width:100%}
.pie path{stroke:var(--surface);stroke-width:1.5;stroke-linejoin:round}
.pie .seg-W{fill:#f8f6d8} .pie .seg-U{fill:#92c5de} .pie .seg-B{fill:#8a8a8a} .pie .seg-R{fill:#e6948a}
.pie .seg-G{fill:#a6d8a0} .pie .seg-C{fill:#cbc2bf}
.pie .slegend{flex-direction:column;gap:0}
.pie .slegend .muted{font-size:.8rem}
.rowbtn{min-height:24px;padding:0 .25rem;margin:0 0 0 -.25rem;border:0;background:none;color:var(--text);
  font:inherit;text-align:left;overflow-wrap:break-word;justify-content:flex-start;gap:.4rem;max-width:100%}
.ccard .cname .rowbtn{font-weight:700;flex:1 1 auto;margin:0}
[data-focus].on{outline:2px solid var(--focus);outline-offset:1px}
.ooi{display:flex;gap:.4rem;align-items:baseline;margin:.75rem 0 0;font-size:.93rem}
.ooi svg{flex:none} .ooi.ok > svg{color:var(--green-text)} .ooi.bad > svg{color:var(--red-text)}
.ooi .pip{width:max(16px,1.23em);height:max(16px,1.23em);vertical-align:-.23em}
.ooi .mana{margin-left:.25em}
.ooi .rowbtn{color:var(--link);text-decoration:underline;margin:0}
.qtyscroll{max-height:16rem;overflow:auto}
.statfocus{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin:.5rem 0;padding:.5rem .75rem;
  border:1px solid var(--border);border-radius:3px;background:var(--surface)}
.statfocus span{flex:1 1 12rem;min-width:0;overflow-wrap:break-word}

.panel.stats .tiles{display:flex;flex-wrap:wrap;--cell-min:9rem}
.panel.stats .tiles > *{flex:1 1 min(100%,8.5rem);min-width:0}
.panel.stats .tiles{container-type:inline-size}
@container (max-width:35.5em){ .panel.stats .tiles:has(> :nth-child(4):last-child) > *{
  flex-basis:calc(50% - .25rem)} }
@container (max-width:16em){ .panel.stats .tiles > *, .panel.stats .tiles:has(> :nth-child(4):last-child) > *{
  flex-basis:100%} }
table.qty{width:100%;border-collapse:collapse;font-size:.93rem}
table.qty td{height:var(--ctl);padding:0 .25rem;border-top:1px solid var(--surface-2);
  overflow-wrap:break-word}
table.oddstable td{box-sizing:border-box;padding-block:.35rem}
table.qty td:last-child{text-align:right;font-variant-numeric:tabular-nums;font-weight:700}
table.qty td:last-child,table.qty th:last-child{width:1%;white-space:nowrap}
.stats .side table.qty td{overflow-wrap:break-word}
.stats .side{display:flex;flex-direction:column}
.stats .side > *{flex:none}
.stats .side > h3{margin:0 0 .4rem}
.stats .side > :not(h3){margin:0 0 1.75rem}
.stats .side > :last-child{margin-bottom:0}
.stats .side > .tiles ~ div > h3{margin-top:0}
@supports (max-height:calc-size(max-content,size + 1rem)){
  .stats .side{max-height:calc-size(max-content,size + 12rem)}
  .stats .side > h3,.stats .side > .tiles ~ div:has(> h3){margin-top:auto} }
.legality ul{margin:.25rem 0 0;padding-left:1.2rem} .legality .ok{color:var(--green-text);font-weight:700}
.odds{margin-top:1.25rem} .odds h3{margin:0 0 .4rem}
.odds .oddsform{display:flex;flex-wrap:wrap;gap:.5rem 1.5rem;font-size:.9rem;color:var(--text-muted)}
.odds .oddsform .by{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .5rem}
.odds .oddsform .by,.odds .oddsform .by select{min-width:0;max-width:100%}
.odds .oddsform .by label{margin:0;font-weight:700}
.odds .oddsform .say .msel-native{display:inline-block}
.odds .oddsform .say .msel-btn{display:inline-flex}
.odds .oddsform .say :is(input,.msel-btn,select){vertical-align:baseline}
.odds .oddsform .say :is(input,.msel-btn,select){margin:.2rem 0}
.odds .oddsform select:not(.msel-native),.odds .oddsform .msel-btn{width:auto;min-width:6rem;flex:none}
.odds .oddsform select:not(.msel-native),.odds .oddsform .msel,.odds .oddsform .msel-btn{max-width:100%}
.odds .oddsform input{width:4rem;flex:none}
.odds .oddsform .as-one{white-space:nowrap}
.odds .qtyscroll{margin-top:.5rem;max-height:none}
.odds{container-type:inline-size}
@container (max-width:16em){
  .odds .oddsform .by{flex:1 1 100%}
  .odds .oddsform .by > :is(.msel,select:not(.msel-native)){flex:1 1 100%}
  .odds .oddsform .msel-btn{width:100%} }
.odds .oddstable th{text-align:left;padding:.3rem .25rem;font-size:.85rem;color:var(--text-muted)}
.odds .oddstable td:nth-child(2),.odds .oddstable td:nth-child(3),
.odds .oddstable th:nth-child(2),.odds .oddstable th:nth-child(3){text-align:right;white-space:nowrap;
  width:1%}
.odds .oddstable th{text-align:left;font-weight:600;color:var(--text-muted);font-size:.8rem}
.odds .oddstable th:last-child{text-align:right}
.odds .qtyscroll{overflow-x:hidden}
.odds .oddstable{width:100%}
.odds .oddstable td:first-child{white-space:normal;overflow-wrap:break-word;max-width:0;width:100%}
@container stats (max-width:16em) and (max-width:339.9px){
  .odds .oddstable :is(td,th){padding-inline:.15rem} }
@container stats (max-width:16em) and (max-width:max(279.9px,10.5rem)){
  .odds .oddstable{display:grid;grid-template-columns:minmax(0,1fr) auto auto;column-gap:.5rem}
  .odds .oddstable :is(thead,tbody,tr){display:contents}
  .odds .oddstable td{height:auto}
  .odds .oddstable :is(td,th):first-child{grid-column:1 / -1;max-width:none;width:auto}
  .odds .oddstable :is(td,th):nth-child(2){grid-column:2}
  .odds .oddstable :is(td,th):nth-child(n+2){width:auto}
  .odds .oddstable td:first-child{padding-bottom:0}
  .odds .oddstable td:nth-child(n+2){border-top:0;padding-top:0} }
.checks ul{margin:.25rem 0 0;--line-y:.2rem}
.checks li > span{color:var(--text-muted);overflow-wrap:break-word;min-width:0}
.checks li > .chk-list{flex-basis:100%;margin:.15rem 0 0}
.checks li > .chk-list p{margin:.35rem 0 0;color:var(--text-muted);overflow-wrap:break-word}
.checks li{column-gap:min(.4rem,2vw)}
.checks li > span{flex:1 1 6rem}
.checks li b{flex:0 1 auto;min-width:0;overflow-wrap:break-word}
.checks li > :is(.nomark,svg.i){flex:none;align-self:flex-start;width:max(16px,1.1429em);height:1lh}
@container stats (max-width:16em){
  .checks li > span{flex:1 1 100%;padding-left:calc(max(16px,1.1429em) + min(.4rem,2vw))}
  .checks li b{flex:1 1 0} }
.checks li.ok svg{color:var(--green-text)} .checks li.bad svg{color:var(--red-text,#d33)}
@media (max-width:1000px){ .stats .grid{grid-template-columns:minmax(0,1fr)} }
@container stats (max-width:48em){ .stats .grid{grid-template-columns:minmax(0,1fr)} }
.description{font-size:1.143rem} .description .ui-empty{padding:0;margin:0;font-size:1rem}
.description .ui-fold{line-height:1.5;overflow-wrap:break-word}
.description .ui-fold > p{margin:0 0 1.5em}
.description .ui-fold > p:last-child{margin-bottom:0}
.description button.ui-fold-more:not([hidden]){display:flex;width:fit-content;margin:.75rem auto 0}
.listbar .controls{display:grid;grid-template-columns:1fr repeat(2,minmax(140px,auto)) auto;gap:1rem;
  align-items:end}
.listbar .field.grow{min-width:12rem}
.listbar .field .btn{margin:0}
.listbar .apply{margin-top:.5rem}
@media (max-width:1000px){ .listbar .controls{grid-template-columns:minmax(0,1fr) minmax(0,1fr);
    align-items:start}
  .listbar .field:last-of-type{grid-column:1 / -1;display:flex;flex-direction:row;flex-wrap:wrap;gap:.5rem;
    align-items:center}
  .listbar .field:last-of-type .lbl{margin-right:auto} .listbar .field.grow{min-width:0} }
@media (max-width:599.98px){ .listbar .controls{grid-template-columns:minmax(0,1fr)} }
.decks-unreadable p{margin:0}
.decks-unreadable .actions{justify-content:flex-end}

ul.decklist.grid{--tile-max:242px;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr));gap:25px;
  margin-bottom:1.25rem}
@media (max-width:599.98px){ ul.decklist.grid{gap:1rem} }
ul.decklist.grid .ui-when{white-space:normal}
ul.decklist .deck,ul.decklist .deck a,ul.decklist .info{min-width:0}
ul.decklist .deck a{display:flex;flex-direction:column;color:var(--text);text-decoration:none;
  border-radius:5px;overflow:hidden;border:1px solid var(--border);background:var(--surface)}
ul.decklist .deck.selected a{outline:2px solid var(--orange)}
ul.decklist{--deck-thumb:175px}
ul.decklist .thumb{position:relative;display:block;height:var(--deck-thumb);container-type:size;
  background:var(--surface-3) center/cover no-repeat;
  overflow:hidden;transition:transform .2s ease}
ul.decklist .thumb::after{content:'';position:absolute;inset:0;
  background:linear-gradient(to bottom,rgba(0,0,0,0) 55%,var(--surface) 100%)}
ul.decklist .deck a:hover .thumb{transform:scale(1.02)}
ul.decklist .thumb .ini{display:none;position:absolute;inset:0;top:max(0px,calc((2rem - 42.5px) * 2));
  align-items:center;justify-content:center;line-height:1;
  font-size:min(var(--deck-letter,4rem),60cqb,calc(83cqb - 2rem));
  font-weight:900;color:rgba(255,255,255,.6)}
ul.decklist .thumb.noart .ini{display:flex}
ul.decklist .thumb.noart{background:linear-gradient(135deg,#3a3a3a,#1f1f1f)}
ul.decklist .thumb.noart::after{background:linear-gradient(to bottom,rgba(0,0,0,0) 72%,var(--surface) 100%)}
ul.decklist .thumb .views{position:absolute;left:.5rem;top:.5rem;font-size:.857rem;color:#fff;
  background:rgba(0,0,0,.65);padding:.1rem .4rem;border-radius:3px;z-index:1}
ul.decklist .thumb .cbar{position:absolute;left:0;right:0;bottom:0;height:15px;border-radius:0;z-index:1;
  gap:0}
ul.decklist .thumb .cbar.empty{display:none}
ul.decklist .info{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;min-height:75px;
  padding:.5rem .75rem}
ul.decklist .info .text{display:flex;flex-direction:column;min-width:0;gap:.1rem;flex:1 1 8rem}
ul.decklist .info .name{font-size:1.143rem;font-weight:700;overflow-wrap:break-word}
ul.decklist .deck a:hover .name{text-decoration:underline}
ul.decklist .info .fmt,ul.decklist .info .sub{font-size:.86rem;color:var(--text-muted);
  overflow-wrap:break-word;min-width:0;max-width:100%}
ul.decklist .info .name{overflow-wrap:break-word}
ul.decklist .info .sub{--hang:min(.5em, 11px)}
ul.decklist .info .sub .brk:has(.hang){box-sizing:border-box;max-width:calc(100% + var(--hang));
  padding-right:var(--hang);margin-right:calc(-1 * var(--hang))}
ul.decklist .info .sub .tail{white-space:nowrap}
ul.decklist .info .sub .hang{margin-left:calc(-1 * var(--hang));position:relative;left:var(--hang)}
ul.decklist .info .sub .gap{word-spacing:var(--hang)}
ul.decklist{container:dlist / inline-size}
ul.decklist.grid .deck{container:dtile / inline-size}
ul.decklist .tags{display:flex;flex-wrap:wrap;gap:.35rem;padding:.4rem .75rem;min-width:0;
  border-top:1px solid var(--border-soft);
  font-size:.86rem;color:var(--text-muted);min-height:2rem;align-items:center}
ul.decklist .tags .pill{max-width:100%;white-space:normal;overflow-wrap:break-word;
  display:inline-block;vertical-align:middle}
ul.decklist.list .deck a{flex-direction:row;align-items:center;padding-left:.85rem}
ul.decklist.list .thumb{width:90px;height:60px;flex:none}
ul.decklist.list .thumb .ini{top:0;font-size:min(1.3rem,55cqb);bottom:15px}
ul.decklist.list .thumb .views{display:none}
ul.decklist.list .info{flex:1 1 9em;min-height:0}
ul.decklist.list .tags{border-top:0;flex:0 0 40%;max-width:40%;justify-content:flex-start}
@media (max-width:599.98px){ ul.decklist.list .deck a{flex-wrap:wrap}
  ul.decklist.list .tags{max-width:none;flex-basis:100%}
  ul.decklist.list .tags:empty{display:none} }
ul.decklist.list .deck{container-type:inline-size}
@container (width < calc(94px + 9em + 3.85rem)){
  html ul.decklist.list .deck.deck.deck > .kebab{top:0;transform:none}
  html ul.decklist.list .deck a{padding-right:0}
  ul.decklist.list .info{flex-basis:100%}
  html ul.decklist.list .deck.deck.deck .tags{flex-basis:100%;margin-right:0} }
@container dlist (max-width:64em){ ul.decklist.list .deck a{flex-wrap:wrap}
  ul.decklist.list .tags{max-width:none;flex-basis:100%}
  ul.decklist.list .tags:empty{display:none} }
ul.decklist.list .deck{margin-bottom:.5rem}
.picker{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;
  background:rgba(0,0,0,.78);padding:1.5rem;-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
.picker[hidden]{display:none}
.picker .pickbox{width:min(100%,64rem);max-height:100%;display:flex;flex-direction:column;gap:.5rem;
  background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-panel);padding:1.25rem;
  box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:hidden}
.picker .pickbox .head{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem}
.picker .pickbox .head h2{margin:0;font-size:1.25rem;overflow-wrap:break-word}
.picker .pickbox .close{flex:none;margin:0;width:2.4rem;min-height:2.4rem;height:2.4rem;font-size:1.5rem;
  line-height:1;font-weight:400;border-radius:50%}
.picker .status{margin:0}
@media (max-width:700px){
  .picker{padding:0;align-items:flex-end;-webkit-backdrop-filter:none;backdrop-filter:none}
  .picker .pickbox{width:100%;max-height:94vh;border-radius:var(--radius-panel) var(--radius-panel) 0 0;
    border-bottom:0;padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom))} }
.printpick{position:fixed;inset:0;z-index:62;display:none;align-items:center;justify-content:center;
  background:var(--scrim-strong,rgba(0,0,0,.78));padding:1.5rem;
  padding-top:max(1.5rem,var(--bar-room,60px));
  -webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
body:has(.mtgbox-scrim) .printpick{z-index:98}
.printpick.open{display:flex}
html.printpick-open{overflow:hidden}
.printpick .ppbox{position:relative;width:min(100%,76rem);height:100%;display:flex;
  flex-direction:column;gap:.6rem;background:var(--surface);color:var(--text);border:1px solid var(--border);
  border-radius:var(--radius-box);padding:1.25rem;box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:auto;
  animation:cardin .16s ease-out;container:ppbox / inline-size;
  --xg:.6rem;--xw:var(--ctl-icon);--xh:var(--ctl);--xp:1.25rem;--xi:1.25rem}
@media (prefers-reduced-motion:reduce){ .printpick .ppbox{animation:none} }
.printpick .pphead{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;min-width:0;
  flex:none;min-height:var(--xh);padding-right:calc(var(--xw) + 1rem)}
.printpick .pphead h2{margin:0;line-height:1.3;
  padding-top:max(0px,calc((var(--ctl) - 1.3 * var(--size-popup)) / 2));font-size:var(--size-popup);
  overflow-wrap:break-word;min-width:0}
.printpick .pptools{display:flex;flex-direction:column;gap:.5rem;flex:none;min-width:0}
.printpick .ppsearch{display:flex;gap:.5rem;min-width:0}
.printpick .ppq{flex:999 1 10rem}
.printpick .ppfiltbtn{display:none;margin:0;flex:1 0 auto;align-items:center;justify-content:center;gap:.4rem}
.printpick .ppscope{display:flex;margin:0;gap:.5rem;min-width:0;overflow-x:auto;padding:1px 0}
.printpick .ppscope .ui-chip{margin:0;min-width:var(--ctl);justify-content:center}
.printpick .ppsearch{flex-wrap:wrap}
.printpick .ppcount{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:.25rem .5rem;
  flex:none;min-width:0}
.printpick .ppcount > .sizeseg{margin-left:auto}
.printpick .ppcount > .ppstatus{flex:1 1 9em;margin:0;min-width:0}
.printpick .ppcount > .ppstatus.notice{flex-basis:100%}
.printpick :is(.ppsearch,.ppcount) .sizeseg{flex:none}
.printpick .ppcount:has(> .ppstatus.sr-only){justify-content:flex-end}
.printpick .ppfilters{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;min-width:0}
.printpick .ppfilters > .msel-btn{flex:1 1 8em}
.printpick .ppfilters > .ui-sort{flex:1 1 calc(8em + 1.65em);min-width:0}
.printpick .ppfilters > .ppall{flex:0 1 auto}
.printpick .ppfilters select,.printpick .ppfilters .msel-btn{width:100%;min-width:0;margin:0}
.printpick .ppall{margin:0;font-size:.93rem;line-height:1.3}
.printpick .ppstatus:not(.notice){color:var(--text-muted)}
.printpick .ppstatus{margin:0;font-size:.93rem;flex:none;display:flex;flex-wrap:wrap;
  align-items:center;gap:.5rem}
.printpick .ppstatus:focus{outline:0}
.printpick .ppstatus .btn{margin:0}
.printpick .ppstatus > .pperr{flex:1 1 100%;min-width:0}
.printpick .ppstatus > .pperr + .btn{margin-left:auto}
.printpick .ppasof{margin:0;flex:none;font-size:.93rem;font-weight:400;color:var(--text-muted);
  padding:.5rem .75rem}
.printpick .ppasof[hidden]{display:none}
.printpick .ppmain{flex:1 1 auto;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) min(21rem,45%);
  grid-template-rows:minmax(0,1fr);gap:1rem;min-height:12rem}
.printpick .ppscroll{overflow:auto;min-height:0;overscroll-behavior:contain;padding:3px;margin-inline:-3px}
.printpick .ppgrid{--tile-max:165px;list-style:none;margin:0;padding:0;display:grid;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,max(150px,7.25em)),1fr));gap:.75rem}
.printpick .ppgrid li{min-width:0;display:flex}
.pptile{position:relative;display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;
  gap:.4rem;width:100%;height:auto;min-width:0;margin:0;padding:5.6px;border:2px solid var(--border-soft);
  border-radius:8px;background:var(--surface-2);color:var(--text);text-align:left;font-weight:400;
  cursor:pointer}
.pptile:hover{border-color:var(--orange);background:var(--surface-2);color:var(--text)}
.pptile:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.pptile.current,.pptile.picked{border-color:var(--orange-ctl)}
.pptile.on{border-color:var(--orange);box-shadow:0 0 0 2px var(--orange)}
.printpick .ppgrid > li{max-width:max(var(--tile-max),7.5em)}
.pptile .ppimg{display:block;width:100%;max-width:calc(var(--tile-max) - 15.2px);margin-inline:auto;
  aspect-ratio:5/7;border-radius:4.5%;overflow:hidden;
  background:var(--surface-3)}
.pptile .ppimg img{display:block;width:100%;height:100%;object-fit:cover}
.pptile .ph,.pppreview .ph{display:flex;align-items:center;justify-content:center;width:100%;height:100%;
  padding:.5rem;text-align:center;font-weight:700;color:var(--text-muted);overflow-wrap:break-word}
.pptile .ph,.pppreview .ph{display:grid;grid-template-columns:minmax(0,1fr);align-content:center;
  box-sizing:border-box}
.pptile:has(> .ppmark) .ph{padding-block:0;align-content:stretch;
  grid-template-rows:minmax(calc(1.6rem / var(--shown,1)),1fr) auto minmax(0,1fr)}
.pptile:has(> .ppmark) .ph::before{content:""}
.pptile .ppcap{display:flex;flex:1 1 auto;flex-direction:column;gap:.2rem;min-width:0}
.pptile .ppsetname{font-weight:700;font-size:.9rem;line-height:1.25;overflow-wrap:break-word}
.pptile .ppcode{font-size:.82rem;color:var(--text-muted);font-variant-numeric:tabular-nums;
  overflow-wrap:break-word}
.pptile .ppprice{margin-top:auto;padding-top:.3rem;font-weight:700;font-size:.9rem;
  font-variant-numeric:tabular-nums}
.pptile .ppprice.none{font-weight:400;color:var(--text-muted)}
.pptile .ppprice.none .unpriced-big{font-size:1.25rem;font-weight:700;color:var(--text)}
.pptile .ppmark{position:absolute;top:.7rem;left:.7rem;padding:.1rem .55rem;border-radius:1rem;
  background:var(--orange);color:var(--on-orange);font-size:.78rem;font-weight:700;box-shadow:var(--shadow)}
.ppchips{display:flex;flex-wrap:wrap;gap:.25rem}
.pptile .ppchip{background:var(--surface-3)}
.pptile .ppchip.ppflag{background:var(--surface)}
.ppchip.ppflag{color:var(--orange-text);font-weight:700}
.ppchip.ppmine{font-weight:700}
.pptile.compact{padding:2.8px;gap:.15rem;border-radius:6px;border-color:transparent}
.pptile.compact.current{border-color:var(--orange)}
.pptile.compact .ppcode{font-size:.7rem;overflow-wrap:break-word;
  text-align:center}
.printpick .ppempty{display:flex;flex-direction:column;align-items:flex-start;gap:.5rem;padding:1rem 0}
.printpick .ppempty p{margin:0}
.printpick .ppempty .btn{margin:0}
.printpick .ppempty[hidden],.printpick .ppmore[hidden]{display:none}
.printpick .ppmore{display:flex;justify-content:center;padding:1rem 0 .5rem}
.printpick .ppmore .btn{margin:0}
.printpick .pppreview{container:ppside / inline-size;min-height:0;overflow:auto;
  overscroll-behavior:contain;display:flex;flex-direction:column;
  gap:.75rem;border-left:1px solid var(--border-soft);padding:0 3px 0 1rem;margin-right:-3px}
.pppreview .ppbig{width:100%;
  max-width:clamp(180px,calc((100vh - 46.43rem) * .714),252px);align-self:center;flex:none}
.pppreview .ppbig img,.pppreview .ppbig .ph{display:flex;width:100%;aspect-ratio:5/7;border-radius:4.5%;
  object-fit:cover;background:var(--surface-2)}
.pppreview .ppinfo{display:flex;flex:none;flex-direction:column;gap:.4rem;min-width:0}
.pppreview h3{margin:0;overflow-wrap:break-word}
.pppreview .ppline{margin:0;color:var(--text-muted);font-size:.9rem;font-variant-numeric:tabular-nums}
.pppreview .ppprices{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.2rem .9rem;
  margin:.25rem 0 0;font-variant-numeric:tabular-nums}
.pppreview .ppprices dt{color:var(--text-muted);font-weight:700}
.pppreview .ppprices dd{margin:0}
.pppreview .ppnote{margin:.25rem 0 0;padding:.5rem .65rem;border-left:3px solid var(--orange);
  background:var(--surface-2);font-size:.9rem;color:var(--text)}
.pppreview .ppfinish{display:flex;flex-wrap:wrap;gap:.25rem .9rem;margin:.25rem 0 0;padding:0;border:0;
  min-width:0}
.pppreview .ppfinish legend{padding:0;font-weight:700;color:var(--text-muted);font-size:.9rem;float:left;
  margin-right:.9rem;line-height:var(--ctl)}
.pppreview .ppfin{display:inline-flex;align-items:center;gap:.4rem;min-height:var(--ctl);margin:0;
  cursor:pointer}
.pppreview .ppacts{display:grid;grid-template-columns:minmax(0,1fr);gap:.5rem;position:sticky;bottom:0;
  z-index:1;padding-block:.5rem 4px;background:var(--surface)}
.pppreview .ppacts button{margin:0}
.pppreview{scroll-padding-bottom:var(--pinned,0px)}
.pppreview .ppacts > *{scroll-margin-bottom:calc(-1 * var(--pinned,0px))}
.pppreview .ppback{display:none}
.pppreview.low .ppinfo > :is(.ppprices,.ppnote){order:1}
.pppreview.low .ppfin{min-height:44px}
.pppreview.low .ppacts > *{min-height:44px;padding-block:0}
.pppreview.low .ppacts:has(.ppwatched){grid-template-columns:repeat(2,minmax(0,1fr))}
.pppreview.low .ppacts:has(.ppwatched) > *{padding-inline:.3rem}
.pppreview.low .ppacts:has(.ppwatched) > .ppuse{order:-1;grid-column:1 / -1}
.pppreview.low .ppacts:has(.ppwatched) > .ppwatch svg{display:none}
.pppreview .ppacts .btn-primary{order:-1}
@container ppside (min-width:22.5em){
  .pppreview .ppacts{grid-template-columns:repeat(2,minmax(0,1fr))}
  .pppreview .ppacts .btn-primary{order:1}
  .pppreview .ppacts:has(.ppwatch):has(.ppuse) .ppuse{order:-1;grid-column:1 / -1}
  .pppreview .ppacts:not(:has(.ppuse)) .ppwatched{grid-column:1 / -1}
  @media (min-width:900px){
    .pppreview .ppacts:has(.ppwatch):has(.ppuse):not(:has(.ppwatched)) .ppuse{order:1;grid-column:auto}
    .pppreview .ppacts:not(:has(.ppuse)) .ppwatched{grid-column:auto} } }
@media (min-width:900px){ @container ppside (min-width:500px) and (min-width:19em) and (max-width:22.49em){
  .pppreview .ppacts:has(.ppwatch):has(.ppuse){grid-template-columns:repeat(2,minmax(0,1fr))}
  .pppreview .ppacts:has(.ppwatch):has(.ppuse) > *{padding-inline:.4rem}
  .pppreview .ppacts:has(.ppwatch) .ppuse{order:1}
  .pppreview .ppacts:has(.ppwatched) .ppuse{order:-1;grid-column:1 / -1}
  .pppreview .ppacts:has(.ppwatched) > *{min-height:max(44px,2rem);padding-block:0} } }
@container ppside (min-width:46em){
  .pppreview .ppacts{grid-template-columns:none;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr)}
  .pppreview .ppacts:has(.ppwatch):has(.ppuse) .ppuse,.pppreview .ppacts:not(:has(.ppuse)) .ppwatched{
    order:1;grid-column:auto} }
.printpick .ppbox.failed{height:auto;max-height:min(100%,94vh)}
.printpick .ppbox.failed :is(.ppmain,.pptools){display:none}
.printpick .ppbox.failed .ppcount .sizeseg{display:none!important}
.pppreview .pphint{margin:0}
.pppreview{--least:130px}
@media (max-height:899.98px){ .pppreview{--least:112px} }
@media (min-width:900px) and (max-height:899.98px){ .pppreview .ppbig{max-width:112px} }
@media (min-width:900px) and (min-height:900px){ @container ppside (min-width:18em){
  .pppreview .ppbig{flex:0 1 352.8px;width:auto;min-height:157px;max-width:252px;aspect-ratio:5/7}
  .pppreview .ppbig :is(img,.ph){height:100%} } }
@media (min-width:900px) and (max-height:899.98px){ @container ppside (min-width:18em){
  .pppreview .ppbig{position:absolute;align-self:flex-start;width:112px;max-width:none}
  .pppreview .ppinfo{padding-left:124px;min-height:157px}
  .pppreview .ppfinish legend{float:none;width:100%;margin:0;line-height:1.35} } }
@media (min-width:900px){ @container ppside (min-width:330px) and (max-width:20em){
  .pppreview :is(.ppbig,.ppinfo){--pw:clamp(var(--least),(100vh - 820px) * 5 / 7,40cqi)}
  .pppreview.tight:has(.ppwatched):has(.ppuse) :is(.ppbig,.ppinfo){
    --pw:clamp(var(--least),(100vh - 890px) * 5 / 7,40cqi)}
  .pppreview .ppbig{position:absolute;align-self:flex-start;width:var(--pw);max-width:none}
  .pppreview .ppinfo{padding-left:calc(var(--pw) + 18px);min-height:calc(var(--pw) * 1.4);gap:0}
  .pppreview :is(.ppline,.ppprices){line-height:1.15}
  .pppreview .ppinfo > .ppchips{margin-top:.3rem}
  .pppreview .ppfinish legend{float:none;width:100%;margin:0;line-height:1.35}
  .pppreview .ppacts{gap:.3rem} }
  @container ppside (min-width:330px) and (max-width:15em){
    .pppreview .ppinfo{display:grid;grid-template-columns:var(--pw) minmax(0,1fr);column-gap:18px;
      grid-template-rows:auto 1fr;grid-auto-rows:auto;padding-left:0;min-height:0}
    .pppreview .ppinfo::before{content:"";grid-column:1;grid-row:1 / span 2;height:calc(var(--pw) * 1.4)}
    .pppreview .ppinfo > *{grid-column:1 / -1}
    .pppreview .ppinfo > :is(h3,.ppline){grid-column:2}
    .pppreview .ppacts:has(> :not(.ppback) ~ :not(.ppback)) > *{
      min-height:max(44px,1.75rem);padding-block:0} } }
@media (min-width:1800px) and (min-height:900px){ @container ppside (min-width:330px) and (max-width:20em){
  .pppreview:not(:has(.ppacts > :not(.ppback) ~ :not(.ppback))) :is(.ppbig,.ppinfo){
    --pw:clamp(130px,(100vh - 730px) * 5 / 7,min(252px,47cqi))} } }
@media (max-width:899.98px){
  .printpick .ppmain{grid-template-columns:minmax(0,1fr);position:relative}
  .printpick .pppreview{display:none;position:absolute;inset:0;z-index:2;background:var(--surface);
    border:0;border-radius:0;inset-inline:-3px;margin:0;padding:.25rem 3px env(safe-area-inset-bottom)}
  .printpick .ppbox.previewing .pppreview{display:flex}
  .printpick .ppbox.previewing .pptools,.printpick .ppbox.previewing :is(.ppcount,.ppstatus),
  .printpick .ppbox.previewing .ppasof{display:none}
  .printpick .pppreview .ppback{display:inline-flex}
  .pppreview .ppbig{max-width:min(280px,calc(72vw - 21.6px))}
  .printpick .ppfilters{display:grid;grid-template-columns:minmax(0,1fr)}
  .printpick .ppall{grid-column:1 / -1}
  @container (min-width:19em){ .printpick .ppfilters{grid-template-columns:repeat(2,minmax(0,1fr))} }
  @container (min-width:41.5em){ .printpick .ppfilters{grid-template-columns:repeat(4,minmax(0,1fr))} } }
@media (max-width:700px){
  .printpick{padding:0;align-items:flex-end;-webkit-backdrop-filter:none;backdrop-filter:none}
  .printpick .ppbox{width:100%;height:94vh;height:94dvh;
    border-radius:var(--radius-box) var(--radius-box) 0 0;
    border-bottom:0;padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom));--xp:.75rem;--xi:.75rem}
  .printpick .ppgrid{--tile-max:153px;
    grid-template-columns:repeat(auto-fill,minmax(min(100%,max(139px,7.25em)),1fr));gap:.5rem} }
@media (max-width:899.98px){
  .printpick .ppbox.whole:not(.previewing){height:auto;min-height:min(100%,var(--whole-h,0px));
    max-height:100%} }
@media (max-width:700px){ .printpick .ppbox.whole:not(.previewing){max-height:94vh;max-height:94dvh} }
@media (max-width:899.98px){ @container (max-width:22em) or ((min-width:560px) and (max-width:36em)){
  .printpick .ppbox:not(.previewing) .ppmain{flex:none;grid-template-rows:auto}
  .printpick .ppbox:not(.previewing) .ppscroll{overflow:visible} } }
@media (max-width:599.98px){
  .printpick .ppfiltbtn{display:inline-flex}
  .printpick .ppfilters:not(.open){display:none} }
@media (min-width:900px){ @container ppbox (max-width:55em) or ((min-width:1500px) and (max-width:66em)){
  .printpick .ppmain{flex:none;grid-template-rows:auto;min-height:0;
    grid-template-columns:minmax(0,1fr) max(min(21rem,45%),335px + 1rem)}
  .printpick .ppscroll{overflow:visible}
  .printpick :is(.pptools,.ppcount,.ppasof){margin-right:calc(max(min(21rem,45%),335px + 1rem) + 1rem)}
  .printpick .ppbox:has(> .ppmain[hidden]) :is(.pptools,.ppcount,.ppasof){margin-right:0}
  .printpick .pppreview{position:sticky;top:calc(var(--xh) + .6rem);align-self:start;overscroll-behavior:auto;
    max-height:calc(100vh - 10.1rem);margin-top:calc(-1 * var(--lift,0px))} } }
@media (min-width:900px) and (max-height:999.98px){ @container (max-width:55em){
  .printpick .ppfiltbtn{display:inline-flex}
  .printpick .ppfilters:not(.open){display:none} } }
@media (min-width:900px){ @container (max-width:34em){
  .printpick .pptools{flex-flow:row wrap}
  .printpick :is(.ppsearch,.ppscope){display:contents}
  .printpick :is(.ppq,.ppfilters){flex:1 0 100%}
  .printpick :is(.ppscope > *,.ppfiltbtn){flex:none}
  .printpick .ppfiltbtn{order:2;margin-left:auto}
  .printpick .ppfilters{order:3}
  @container ppbox (max-width:28em){ .printpick .ppfiltbtn{padding-inline:.4rem} } } }
@container ppbox (max-width:17em){ .printpick .ppcount > .ppstatus{flex-basis:auto} }
@media (min-width:900px){ @container ppbox (max-width:37em){
  .printpick .ppcount > .ppstatus{flex-basis:auto} } }
@media (min-width:900px) and (max-height:729.98px){
  @container ppbox (max-width:55em){
    .printpick .ppacts > *{padding:0 .4rem;min-height:max(44px,1.75rem)} }
  @container ppbox (max-width:28em){
    .printpick .pppreview{max-height:calc(100vh - 8.8rem);margin-bottom:-1.3rem} }
  @container ppbox (max-width:26em){
    .printpick .ppscope{display:flex;flex:1 1 0} } }
@media (min-width:900px){ @container (max-width:32em){
  .printpick .ppfiltbtn{display:inline-flex}
  .printpick .ppfilters:not(.open){display:none} } }
  .rowbtn,.curveaxis .mv,.slegend button{min-height:var(--ctl)}
  .rowbtn{min-width:var(--ctl)}
  .curveaxis .mv{min-width:var(--ctl)}

  .printpick .ppall{min-height:var(--ctl)}
.cardview .printrow,.cardview .more,.cardview .acts{border:1px solid var(--border-soft);border-radius:14px;
  background:var(--surface-2)}
.cardview .printrow{min-height:48px;padding:.35rem 1rem}
.cardview .printrow .txt{flex:1 1 auto;min-width:0;display:flex;flex-wrap:wrap;align-items:center;
  gap:.15rem .6rem}
.cardview .printrow .val{flex:1 1 7em}
.cardview .printrow:hover,.cardview .printrow:focus-visible{border-color:var(--border-soft);
  background:var(--surface-3)}
.cardview .more,.cardview .acts{display:flex;flex-direction:column;flex-wrap:nowrap;gap:0;padding:0;
  overflow:hidden}
.cardview .more > *,.cardview .acts > :where(:not(.notice)){display:flex;align-items:center;
  justify-content:flex-start;gap:.6rem;
  width:100%;min-height:48px;margin:0;padding:.4rem 1rem;border:0;border-radius:0;background:transparent;
  color:var(--text);font:inherit;font-weight:400;text-align:left;text-decoration:none;box-shadow:none;
  flex:none}
.cardview .more > * + *,.cardview .acts > * + *{border-top:1px solid var(--border-soft)}
.cardview .more > :is(a,button):hover,.cardview .acts > :is(a,button):hover,
.cardview .more > :is(a,button):focus-visible,.cardview .acts > :is(a,button):focus-visible{
  background:var(--surface-3);color:var(--text)}
.cardview .acts > .btn,.cardview .acts > button,.cardview .acts > a{justify-content:flex-start;
  text-align:left}
.cardview .acts .br{display:none}
.cardview .acts > .notice{margin:.5rem}

.cardview{container-type:inline-size}
@media (max-width:700px){
  @container (min-width:30em) and (not ((min-width:600px) and (max-width:30rem))){
    .cardview .info{display:contents}
    .cardview .pane{grid-column:1;grid-row:1 / span 4}
    .cardview .head{grid-column:2;grid-row:1}
    .cardview .info > :is(.cv-ctx,.pv-marks,.cardtext){grid-column:2}
    .cardview .info > :not(.cv-ctx,.pv-marks,.cardtext){grid-column:1 / -1}
    .cardview .box{grid-template-rows:min-content min-content min-content auto;grid-template-areas:none;
      align-content:start} } }
@container (max-width:22em) or ((min-width:600px) and (max-width:30rem)){
  .cardview .box{grid-template-columns:minmax(0,1fr);grid-template-rows:auto;
    grid-template-areas:'head' 'pic' 'info';overflow:auto;overscroll-behavior:contain}
  .cardview .info{overflow:visible}
  .cardview .box.more-start{--shut-size:100% calc(var(--shut-top) + var(--shut-h) + .25rem)}
  .cardview .box.more-start .hold::before{width:200vw}
  .cardview .pane{--pic-out:6rem;width:min(100%,336px);justify-self:center}
  .cardview .pane:has(.flip:not([hidden])){--pic-out:9.5rem}
  @media (min-width:1400px){ .cardview .pane{width:min(100%,378px)} }
  @media (max-width:700px){ .cardview .pane{width:min(100%,calc((100vw - 23px) * .44))} }
  .cardview .head{padding:0 calc(var(--shut-w) + var(--shut-gap)) 0 0}
  .cardview h3{padding-top:max(0px,(var(--shut-h) - 1lh) / 2)} }
@container (max-width:14em){ .cardview .facts dd.legal:has(.chips > :nth-child(2)){grid-column:1 / -1} }
@container (max-width:13.6em){ .cardview .facts dd.legal{grid-column:1 / -1} }
.deckview.grid{container-type:inline-size}
.cardview .info > .acts{order:1}.cardview .info > .more,.cardview .info > .rulings,
.cardview .info > .prices{order:2}
@container (min-width:900px) and (max-width:61em){ .cardview .info > .facts{order:2} }
.cardview .acts .btn-outline-danger{order:99;color:var(--danger-text)}
.cardview .acts .btn-outline-danger:hover,.cardview .acts .btn-outline-danger:focus-visible{
  color:var(--danger-text);background:var(--surface)}
.cardview .acts .qtyctl{display:flex;flex:none;flex-wrap:wrap;align-items:center;gap:.5rem;max-width:100%}
.cardview .acts .qtyctl::before{content:"Copies";flex:1 1 auto}
.cardview .acts .qtyctl > .ui-step{margin-left:auto}
.cardview .rulings{border-top:0}
.cardview .more > .rulings{display:block;min-height:0;padding:.6rem 1rem .75rem;background:var(--surface);
  color:var(--text);font-size:.92rem}
.cardview .more > .rulings[hidden]{display:none}
.cardview .more > .rulings p{margin:.15rem 0}
.cardview .more > .rulings .ui-actions{margin:.4rem 0 0}
.cardview .rulings > :first-child,.cardview .rulings > .pv-owned:first-child > h4{margin-top:0}
.ui-actions.end{justify-content:flex-end}

.cardview .more > .cv-disc::after,.cardview .printrow .chev{content:"";flex:none;box-sizing:content-box;
  margin:0 .11rem 0 auto;
  width:.5rem;height:.5rem;
  border:solid var(--text-muted);border-width:0 2px 2px 0;transform:rotate(-45deg);
  transition:transform .15s ease}
.cardview .more > .cv-disc[aria-expanded=true]::after{transform:translateY(-25%) rotate(45deg)}
@media (prefers-reduced-motion:reduce){ .cardview .more > .cv-disc::after{transition:none} }
"""
    + DECK_CSS_A
    + DECK_CSS_C
)

__all__ = [
    "DECK_CSS",
    "GROUPS",
    "SORTS",
    "VIEWS",
    "card_image",
    "covers_for",
    "deck_list_controls_html",
    "deck_list_html",
    "deck_page_html",
    "featured",
    "group_cards",
    "image_url",
    "mana_html",
]
