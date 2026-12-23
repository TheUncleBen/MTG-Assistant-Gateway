"""The deck page and the deck list, laid out the way Archidekt lays them out.

Everything here is server-rendered HTML built from the same ``Deck`` the tools and the JSON API
use. The page works without script (every control is a form or a link); ``static/deck.js``
only makes the local filter live and the toolbar submit on change. Card images come from
Scryfall by the card's Scryfall id (the page's CSP allows ``cards.scryfall.io`` only); a card
without an id gets a drawn placeholder frame. No Archidekt asset is loaded.

Layout, in order: banner (featured art blurred behind, name, info rows, tags, actions, owner),
toolbar panel (add card, view as, group by, sort by, local filter), the cards in the chosen
view (text rows, stacks of images, or a grid), deck stats, description.
"""

from __future__ import annotations

import calendar
import json
import math
import re
import time
from collections import Counter
from typing import Any
from urllib.parse import urlencode

from . import searchpanel as sp
from . import ui, waiting_strip
from .archidekt import (
    FORMAT_NAMES,
    VOTE_DOWN,
    VOTE_UP,
    CustomDeckCard,
    Deck,
    DeckCard,
    featured_scryfall_id,
    format_label,
    rich_text,
)
from .bracket_view import banner_bracket_html, checks_bracket_row, deck_card_bracket_text, stats_bracket_html
from .deck_stats import (
    CURVE_BUCKETS,
    PRIMARY_TYPES,
    WUBRG,
    auto_category,
    colour_letter,
    curve_bucket,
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
# The views that show cards as pictures: the card size switch (0.7.29) sits next to View as in these.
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
TYPE_ORDER = list(PRIMARY_TYPES)  # deck_stats owns the order (and primary_type, auto_category)
RARITY_ORDER = {"mythic": 0, "rare": 1, "uncommon": 2, "common": 3, "special": 4}


def image_url(uid: str | None, size: str = "normal", face: str = "front") -> str | None:
    """A Scryfall card image by Scryfall id (the scheme Scryfall's own image URIs use); ``face``
    "back" is the back face's picture, which only the layouts in BACK_FACE_LAYOUTS have."""
    if not uid or not _UUID.fullmatch(uid):
        return None
    return f"https://cards.scryfall.io/{size}/{face}/{uid[0]}/{uid[1]}/{uid}.jpg"


# The layouts whose two faces have a picture each (Scryfall's card_faces with their own image_uris):
# a split, adventure or flip card is two faces on one picture, so it has no back to show.
BACK_FACE_LAYOUTS = frozenset(
    {"transform", "modal_dfc", "double_faced_token", "reversible_card", "art_series"}
)


def print_label(set_code: str | None, number: str | None) -> str:
    """A printing as every screen writes it: "SLD #1074"; the set code alone when the
    number is not known."""
    code = (set_code or "").upper()
    return f"{code} #{number}" if code and number else code


def card_image(card: DeckCard, size: str = "normal") -> str | None:
    return image_url(getattr(card, "scryfall_uid", "") or None, size)


def card_back_image(card: DeckCard, size: str = "normal") -> str | None:
    """The back face's picture, for a card whose layout has one; None otherwise."""
    if getattr(card, "layout", "") not in BACK_FACE_LAYOUTS:
        return None
    return image_url(getattr(card, "scryfall_uid", "") or None, size, "back")


def shown_image(card: DeckCard, size: str = "normal") -> str | None:
    """The picture the deck page draws for the card: its back when Show back face is on and the
    card has one (as archidekt.com does), else its front."""
    if getattr(card, "flipped_default", False):
        back = card_back_image(card, size)
        if back:
            return back
    return card_image(card, size)


def mana_html(cost: str) -> str:
    """Mana pips (mana.py): {2}{G}{U} -> three discs with our own glyphs."""
    return _mana_html(cost)


def money(value: float | None) -> str:
    return "–" if value is None else f"${value:,.2f}"


UNPRICED = "Not priced yet"


def est_cost_html(stats: dict[str, Any], *, tile: bool = False) -> str:
    """The deck's estimated cost: "Not priced yet", muted, while no card has a price (an orange
    dash read as a broken value: polish C7; "unknown" read as a program's value: C14 of the 0.7.48
    round 2, QOL-09)."""
    if not stats.get("priced_cards"):
        if tile:  # a tile's value: the big dash and its caption (owner's pass-4 answer Q9)
            return UNPRICED_TILE_HTML
        return f"<span class='muted unpriced' title='No prices from Archidekt yet'>{UNPRICED}</span>"
    return money(stats.get("price_total"))


def iso_ts(iso: str) -> int | None:
    """An Archidekt ISO timestamp as seconds since the epoch; None when unreadable."""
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
    """The Mana value grouping's stack: the deck's custom mana value when the card has one."""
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


def group_cards(deck: Deck, group: str, sort: str, q: str = "") -> list[tuple[str, list[DeckCard]]]:
    """(group name, cards) in Archidekt's order for the chosen grouping, the cards sorted and
    filtered by the local filter ``q`` (a case-insensitive name or type substring)."""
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
        side = [c for c in cards if not deck.in_deck(c)]
        if side:
            buckets["Maybeboard / Sideboard"] = side
        return [(n, sort_cards(cs, sort)) for n, cs in buckets.items() if cs]
    for c in cards:
        if group == "type":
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


# -- pieces ------------------------------------------------------------------------------------


def avatar_html(name: str, size: str = "lg") -> str:
    initial = (name or "?").strip()[:1].upper() or "?"
    return f"<span class='avatar {size}' aria-hidden='true'>{esc(initial)}</span>"


def featured(deck: Deck) -> DeckCard | None:
    """The card whose art fronts the deck: the cover the owner picked on Archidekt when it is a card
    of the deck, else the first commander, else the first card with art."""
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
    """What keeps the deck from being legal in its format, as archidekt.com's banner counts it:
    every format rule from deck_stats.deck_checks (deck size, command zone, colour identity,
    copies, card legality...), not only the cards' own legality. Computed from the deck as just
    read, so an edit made on Archidekt shows on the next view."""
    stats = stats or {}
    checks = stats.get("checks")
    if isinstance(checks, dict) and "legal_problems" in checks:
        return [str(p) for p in checks["legal_problems"]]
    return [
        f"{p.get('name')} ({p.get('status')})" if isinstance(p, dict) else str(p)
        for p in stats.get("legality_problems") or []
    ]


def legality_chip_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    """The banner's Legality chip: green when the deck meets every rule of its format (the size
    too, as on archidekt.com), red with the number of problems otherwise, nothing for a deck
    without a format. Rendered again by the edit endpoint (api.py) so the page can swap it in
    after a card changes."""
    problems = legal_problems(stats)
    if not deck.format:
        return ""
    if not problems:
        return (
            f"<span class='legal ok' title='Legal in {esc(deck.format or 'this format')}'>"
            f"{icon('check')} Legality</span>"
        )
    # every failing rule with its reason, as archidekt.com's legality list shows them
    title = plural(len(problems), "problem") + ": " + "; ".join(problems)
    return f"<span class='legal bad' title='{esc(title)}'>{icon('x')} Legality</span>"


def deck_title(deck: Deck) -> str:
    """The deck's name in headings, menus and boxes; a deck with no name reads "Unnamed deck"."""
    return deck.name or UNNAMED_DECK


def updated_when(iso: str) -> str:
    """The banner's date in the shared list format (ui.when: relative within 7 days, then the date;
    the full date and time on hover). '' when the stamp is unreadable."""
    if not iso:
        return ""
    try:
        ts = calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return ""
    return ui.when(ts)


def salt_text(stats: dict[str, Any] | None) -> str:
    """The banner's Salt sum, one decimal (the page's script draws an edit's answer the same)."""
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
    """The deck banner: name, facts, the buttons (Clone
    deck, Test and play, More; the same on every screen, the owner 2026-10-25) and the deck menu.
    ``waiting``: the member's proposals waiting on this deck, the count on the Proposals pill.
    ``making``: a new deck whose cards are still going in, with its edits off until done.
    The menu is the shared deck menu (static/deck.js builds it with cardmenu.js's layer, from the
    ⋮ More button, a right-click on the banner or a press and hold). Without scripts it is a
    details drop-down of the items that work as links, and its Export…, Compare with… and Delete
    deck… links go to the old addresses, which open this page with that box open
    (deck_boxes_html)."""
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
    brackets = banner_bracket_html(deck, stats)  # bracket_view.py
    salt = salt_text(stats)
    # the deck's tags; none: no "No deck tags" line (noise, as on the tiles)
    # each tag's title has it whole: from 600 px a long tag is one line ending in "…"
    pills = "".join(f"<span class='pill' title='{esc(t)}'>{esc(t)}</span>" for t in deck.tags)
    tags = f"<div class='tags'>{icon('tag')} {pills}</div>" if deck.tags else ""
    csrf_in = f"<input type='hidden' name='csrf' value='{esc(csrf)}'>" if csrf else ""
    did = esc(deck.id)
    title = deck_title(deck)
    # No Edit deck button: the member's own deck is edited on this page (0.7.48 folded the deck
    # editor in: Add a card in the toolbar, every card's menu, drags between categories)
    primary = ""
    if csrf:
        # Any deck the member can read can be cloned into their own account, as on archidekt.com
        # (its Clone button is on public decks and precons too). The button opens the Clone box
        # (name of the copy, folder); without scripts it submits the box's form with its defaults.
        primary += (
            f"<button type='submit' form='clonef' class='btn' {ui.box_open_attr('clone')} "
            "title='Copy this deck into your own Archidekt account'>"
            f"{icon('clone')} Clone deck</button>"
        )
    # Test and play: the ways to try the deck out, on the gateway and on other sites, in one menu
    # (static/deck.js opens it as the shared menu; without scripts it is this drop-down).
    test = [
        # The gateway's own goldfish: shuffle, mulligan, draw and play turns by hand in this
        # browser, on the deck this page read (static/goldfish.js).
        "<div class='head'>On the gateway</div>"
        f"<a href='/decks/{did}/goldfish' title='Shuffle, draw an opening hand and play turns by hand, "
        f"here on the gateway'>{icon('layers')} Goldfish</a>"
    ]
    if csrf:
        # The same run as the assistant's run_deck_report: statistics, validation and the solo
        # test on the research service, plus Forge games when Forge is on, stored under History.
        # "Solo test", not "goldfish": Goldfish is the item above, where the member plays by hand.
        test.append(
            f"<form method='post' action='/decks/{did}/report' id='fullf'>{csrf_in}"
            "<button type='submit' data-busy-label='Testing…' title='The solo test (300 games, no "
            "opponents), a legality check and the deck statistics, plus Forge games against precons when "
            "Forge is on and the deck has a commander; saved under History. The report opens at once and "
            f"fills in as each part finishes.'>{icon('stats')} Run test"
            "</button></form>"
        )
    if csrf and forge_on:
        # The same run without the Forge games, for a quick result (forge=0, companion_tools.py).
        test.append(
            f"<form method='post' action='/decks/{did}/report' id='solof'>{csrf_in}"
            "<input type='hidden' name='forge' value='0'>"
            "<button type='submit' data-busy-label='Testing…' title='The same run without Forge games: "
            f"the solo test, the legality check and the statistics'>{icon('stats')} "
            "Solo test only</button></form>"
        )
    test.append(
        "<div class='sep'></div><div class='head'>On other sites</div>"
        # Archidekt's own playtester (draw, mulligan, play by hand) in its own tab: a frame
        # inside the gateway never carries the person's Archidekt sign-in, so a private deck stayed
        # empty there. The app opens the link in the phone's browser, where that sign-in lives.
        f"<a href='https://archidekt.com/playtester-v2/{did}' target='_blank' rel='noreferrer noopener' "
        "title='Draw and play this deck by hand in Archidekt&#39;s playtester, in a new tab' "
        f"data-test='playtest'>{icon('play')} Playtest on Archidekt</a>"
        # Play on EDHPlay: EDHPlay is the online table; it has no import by link, so the item
        # opens a short box whose Copy and Open EDHPlay.com copies the whole deck in its import
        # format and opens the site (deck.js). The box asks /decks/{id}/edhplay.json for the list
        # when it opens (companion_tools.py), so the page itself doesn't carry the whole list.
        # Without script the link still opens EDHPlay, and Export has the list.
        f"<a href='{EDHPLAY_URL}' target='_blank' rel='noreferrer noopener' data-edhplay "
        f"data-src='/decks/{did}/edhplay.json' title='Copy this deck list and open EDHPlay to play it "
        f"online'>{icon('play')} Play on EDHPlay</a>"
    )
    primary += (
        f"<details class='dd decktest'><summary class='btn'>{icon('play')} Test and play</summary>"
        f"<div class='menu left'>{''.join(test)}</div></details>"
    )
    # The deck menu without scripts (static/deck.js draws the full one, grouped, from ⋮ More): the
    # items that work as plain links
    more_items = []
    if own and csrf:
        more_items.append(f"<a href='/decks/{did}/settings'>{icon('settings')} Deck settings</a>")
    more_items.append(f"<a href='/decks/{did}#stats'>{icon('report')} Deck stats</a>")
    more_items.append(f"<a href='/reports?deck_id={did}'>{icon('stats')} Deck reports</a>")
    more_items.append(
        f"<a href='/decks/{did}/compare' {ui.box_open_attr('compare')}>{icon('layers')} Compare with…</a>"
    )
    more_items.append(f"<a href='/history?deck_id={did}'>{icon('history')} History and snapshots</a>")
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
    # Without scripts: the drop-down. With them deck.js hides it and puts the ⋮ More button that
    # opens the shared deck menu in its place.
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
    # The facts, in three rows on a wide screen. On a phone (mockup screen 5) the rows flow as
    # one wrapping line beside a 64 px art thumbnail: the long labels (.lg: "72 distinct cards",
    # "Size:", "(Archidekt prices)", "Salt sum:") give way to short ones (.sm: "100 cards",
    # "Est", "Salt"), and the owner's name joins the line, as the avatar is not shown there.
    size = stats.get("card_count", sum(c.quantity for c in deck.main_cards))
    owner_sm = (
        f"<a class='owner-sm sm' href='/users/{esc(deck.owner)}' title='{esc(deck.owner)}: public decks'>"
        f"{esc(deck.owner or 'unknown')}</a>"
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
        f"<span class='fmt'>{esc(format_label(deck.format))}</span>{legality}{brackets}"
        f"<span class='sm'>{plural(size, 'card')}</span>"
        "</div><div class='row'>"
        f"<span class='lg'>Size: {size}</span>"
        # no card priced yet: the cost is left out rather than shown as "Est unknown" (the owner, 0.7.46
        # checklist: every display of information cleaned up); the page's script shows it once a
        # price arrives
        f"<span class='cost'{'' if stats.get('priced_cards') else ' hidden'}>"
        "<span class='lg'>Est cost: </span><span class='sm'>Est </span>"
        f"<b class='orange'>{est_cost_html(stats)}</b><span class='lg'> (Archidekt prices)</span></span>"
        # no salt known, or none at all: left out too ("Salt 0.0" read as a placeholder: 0.7.47 polish)
        f"<span class='salt'{'' if (stats.get('salt_total') or 0) > 0 else ' hidden'}>"
        "<span class='lg'>Salt sum: </span><span class='sm'>Salt </span>"
        f"<b class='orange'>{esc(salt)}</b></span>"
        "</div></div>"
    )
    data = (
        f" data-deck-id='{did}' data-deck-name='{esc(title)}' data-own='{1 if own and csrf else 0}'"
        f" data-can='{1 if csrf else 0}' data-forge='{1 if forge_on and csrf else 0}'"
        + (" data-making='1'" if making else "")
    )
    return (
        f"<section class='banner{'' if art_url else ' noart'}'{style}{data} aria-label='Deck: {esc(title)}'>"
        "<div class='shade'><div class='content'>"
        f"<div class='strip'{style}></div>"
        f"<a class='owner' href='/users/{esc(deck.owner)}' title='{esc(deck.owner)}: public decks'>"
        f"{avatar_html(deck.owner)}<span class='uname'>{esc(deck.owner or 'unknown')}</span></a>"
        "<div class='info'>"
        f"<div class='top'>{thumb}<div class='titles'>"
        f"<h1 class='deckname{'' if deck.name else ' unnamed'}'>{privacy}"
        f"<span title='{esc(title)}'>{esc(title)}</span></h1>"
        f"{rows}</div></div>"
        f"{tags}"
        f"<div class='controls'><div class='primary'>{primary}{more}</div></div>{writes_note}"
        f"{social_html(deck, own=own, writes_enabled=writes_enabled, waiting=waiting) if csrf else ''}"
        "</div>"
        "</div></div></section>"
    )


UNNAMED_DECK = "Unnamed deck"
INDENT = "\u2003"  # an em space per folder level in folder pickers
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


def _export_pane(key: str, title: str, text: str, *, current: bool) -> str:
    """One tab's pane of the Export box: the list in a read-only text box (static/export.js). Its
    Copy button sits in the box's action row (_export_copy). The ids and the status span are what
    the old Export page had."""
    return (
        f"<div class='xpane ui-tafade' data-pane='{key}'{'' if current else ' hidden'}>"
        f"<span class='sr-only' id='{key}-status' role='status' aria-live='polite'></span>"
        f"<textarea id='{key}' rows='{min(18, text.count(chr(10)) + 2)}' readonly aria-label='{title}'>"
        f"{esc(text)}</textarea></div>"
    )


def _export_copy(key: str, *, current: bool) -> str:
    """A pane's Copy, the box's main button at the right end of its action row, after Close
    (owner's pass-4 Q14: a box's buttons at its foot, the main one last; pass 5, P32: Copy no longer
    sits alone on a line over the list). Only the open pane's Copy shows (static/deck.js)."""
    return (
        f"<button type='button' class='primary copybtn' data-copy='{key}' data-pane-btn='{key}' "
        f"aria-describedby='{key}-status'{'' if current else ' hidden'}>{icon('copy')} "
        "<span class='label'>Copy</span></button>"
    )


def export_box_html(deck: Deck, *, open: bool = False, pdf: bool = False) -> str:
    """The Export box (F3): tabs Archidekt text, Plain list, Side and maybe (when the deck has
    rows outside the deck) and Files, with the seven downloads and, on the member's own deck
    (``pdf``), the Registration PDF (mockup screen 2: it is an export format, so the More menu's
    own item for it went; the row opens the Registration PDF box, deck_extras.py). Without
    scripts every pane shows, one under the other."""
    from .decks import deck_to_archidekt_text, deck_to_text
    from .export_formats import to_plain

    did = esc(deck.id)
    main = to_plain(deck)
    side = deck_to_text(deck, zone="side")
    arch = deck_to_archidekt_text(deck)
    tabs = [("exp-arch", "Archidekt text", "Archidekt import text", arch)]
    tabs.append(("exp-main", "Plain list", "Plain decklist", main))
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
        _export_pane(key, long, text, current=i == 0) for i, (key, _short, long, text) in enumerate(tabs)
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
        "<div class='xpane ui-tafade' data-pane='exp-files' hidden>"
        "<p class='muted small'>Downloads are made in this browser from the deck as read now.</p>"
        f"<div class='files'>{files}</div></div>"
    )
    body = f"<div class='hubseg segc xtabs' role='tablist' aria-label='Export'>{tablist}</div>{panes}"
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
    """The typed-name Delete box (F3, M4): what is deleted and what is kept, the name to type, Keep
    it and the solid red Delete this deck (static/deck.js keeps it off until the name matches).
    An unnamed deck is typed as "Unnamed deck"."""
    did = esc(deck.id)
    title = deck_title(deck)
    n = sum(c.quantity for c in deck.cards if deck.in_deck(c))
    # no backup copy on Archidekt for a delete (decks.DELETE_KEEPS_NO_COPY), whatever ``backups`` is
    undo = DELETE_KEPT_NOTE
    body = (
        (ui.notice(error, "error", role="alert") if error else "")
        + f"<form id='delf' method='post' action='/decks/{did}/delete' class='deleteform'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        f"<p>This deletes the deck ({plural(n, 'card')}) from your Archidekt account. {esc(undo)}</p>"
        "<div class='field'><label for='typed'>Type the deck's name to confirm</label>"
        f"<input id='typed' type='text' name='name' autocomplete='off' required maxlength='200' "
        f"{ui.hint_attrs('Deck name|Name')} data-typed='{esc(title)}'></div></form>"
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
        cls="dangerbox",
    )


def compare_box_html(deck: Deck, *, open: bool = False) -> str:
    """The Compare with box (M8): the other deck (a precon's name, a deck link or id, or a pasted
    list in the fold), then the Compare page with both decks. static/deck.js adds the member's
    own decks as a list to pick from."""
    did = esc(deck.id)
    body = (
        f"<form id='cmpf' method='get' action='/decks/{did}/compare' class='stack' "
        f"data-draft='compare:{did}'>"
        "<div class='field'><label for='cmp-with'>Other deck</label>"
        "<input id='cmp-with' type='text' name='with' placeholder='Link or ID' "
        "autocomplete='off'></div>"
        "<details class='fold'><summary class='fold-btn'>Paste a decklist instead</summary>"
        "<textarea name='paste' rows='5' aria-label='Paste a decklist' "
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
    """A folder picker's choices (the Clone box, the New deck and New package boxes): the top
    level, then the member's folders indented by depth, the backup folder left out. ``folders``:
    decks.folders' flattened tree, or None when it could not be read (the top level is then the
    only choice). ``chosen``: the picked folder's id, "" for the top level."""
    opts = "<option value=''" + (" selected" if not chosen else "") + ">No folder</option>"
    for f in (folders or {}).get("folders", []):
        if f.get("backup") or not f.get("depth"):
            continue  # the backup folder is no place for a new deck; the root is the top level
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
    """The Clone box: the name of the copy (today's default "Copy of - {deck}") and the folder it
    goes in, then the copy is made (POST /decks/{id}/clone, decks.propose_clone with folder_id).
    ``folders``: decks.folders' flattened tree, or None when it could not be read (the top level
    is then the only choice)."""
    did = esc(deck.id)
    v = values or {}
    name = v.get("name") if v.get("name") is not None else f"Copy of - {deck_title(deck)}"
    opts = folder_options_html(folders, v.get("folder_id", ""))
    body = (
        (ui.notice(error, "error", role="alert") if error else "")
        + f"<form id='clonef' method='post' action='/decks/{did}/clone' class='stack'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        "<div class='field'><label for='clone-name'>Name of the copy</label>"
        f"<input id='clone-name' type='text' name='name' value='{esc(name)}' maxlength='200' required></div>"
        "<div class='field'><label for='clone-folder'>Folder</label>"
        f"<span class='sel'><select id='clone-folder' name='folder_id'>{opts}</select></span></div>"
        f"<p class='muted small'>{icon('eye-off')} Private copy in your Archidekt account.</p></form>"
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
    """The boxes the deck page holds (hidden until the menu or a button opens them): Export, Compare
    with, Clone and, on the member's own deck, Delete. ``open_box`` names the one the page comes
    with open (the old /export and /delete addresses, or a refused clone or delete, whose
    ``box_error`` shows in it)."""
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
# shown under the greyed buttons too: a phone shows no tooltip
WRITES_OFF_LINE = "Archidekt writes are switched off on this gateway, so these buttons are off."
WRITES_OFF_FOLLOW = "Archidekt writes are switched off on this gateway, so following can't be changed here."


def social_html(deck: Deck, *, own: bool, writes_enabled: bool = True, waiting: int = 0) -> str:
    """Like, Bookmark, Follow and Comments, as Archidekt's deck page offers them, and Proposals
    (the owner, 2026-10-25): the member's proposals for this deck, with the count waiting, in a box
    (waiting_strip.deck_box_html; the deck's Proposals list without scripts). The buttons are
    the person's own clicks: social.js asks for a confirmation and posts to /social/api; without
    script they are inert and the More menu's "Open on Archidekt" link is the way. With Archidekt
    writes switched off they show their state but are disabled, saying why (social review)."""
    did = esc(deck.id)

    def title(text: str) -> str:
        # writes switched off: the button shows its state but is disabled, and says why
        return f" title='{text}'" if writes_enabled else f" disabled title='{WRITES_OFF_TITLE}'"

    liked = deck.user_vote == VOTE_UP
    # A down vote (cast through the assistant; the page has no down button) shows
    # as such, and the button takes it back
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
        # no likes yet: no "0" beside the heart (0.7.47 polish: a zero read as noise)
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
        f"{icon('follow')}<span>Follow {esc(deck.owner)}</span></button>"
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
        f"{like}{bookmark}{follow}{comments}{proposals}</div>"
        + (
            ""
            if writes_enabled
            else f"<p class='social-off muted small' id='social-off'>{WRITES_OFF_LINE}</p>"
        )
    )


def comments_html(deck: Deck, *, writes_enabled: bool = True) -> str:
    """The deck's comment thread (loaded by social.js when the section scrolls into view) and the
    form to add one; a post is confirmed before it goes out, under the member's Archidekt name.
    With Archidekt writes switched off the thread is read-only: no form, no Reply, votes or edits."""
    did = esc(deck.id)
    form = (
        f"<form class='newcomment' data-draft='comment:{did}'><label for='ctext'>Add a comment</label>"
        "<textarea id='ctext' name='text' rows='3' maxlength='2000' "
        "placeholder='Say something about this deck…'></textarea>"
        "<div class='replyto' hidden></div>"
        f"<button type='submit' class='btn'>{icon('comment')} Post comment</button>"
        "<p class='muted small'>Posted publicly on Archidekt under your Archidekt name, after you "
        "confirm.</p>"
        "</form>"
        if writes_enabled
        else f"<p class='muted small'>{WRITES_OFF_TITLE}, so comments can be read here but not "
        "posted, changed or voted on.</p>"
    )
    return (
        f"<section class='panel comments' id='comments' data-deck='{did}' "
        f"data-writes='{'on' if writes_enabled else 'off'}' "
        f"data-root='{esc(deck.comment_root or '')}'>"
        # the count in the heading, kept beside its word (static/topbar.js) as every heading's count
        # (loop pass 5, P33: "0 comments" stood alone under "Comments")
        f"<div class='panel-head'><h2>Comments <span class='cn' data-count></span></h2></div>"
        # the thread reads as loading until it has loaded (static/social.js, when the panel comes into
        # view), and the link to the whole thread sits under it in every state: one look on every
        # screen (loop pass 5, P37: the panel read "Comments from Archidekt appear here" with the
        # link on a computer, "0 comments, No comments yet" without it on a phone)
        f"<div class='thread' data-src='/social/api/decks/{did}/comments'><p class='muted' role='status'>"
        "Loading comments…</p></div>"
        # the card's main action: its own button under the sentence (owner's pass-4 answer Q6)
        f"<div class='ui-actions center'><a class='btn btn-plain' href='https://archidekt.com/decks/{did}' "
        f"target='_blank' rel='noreferrer noopener'>{icon('external')}Read the thread on Archidekt</a></div>"
        f"{form}</section>"
    )


# The deck page's styles for the banner, social actions and the waiting changes strip: DECK_CSS
# ends with this, so these rules need no edit inside DECK_CSS.
DECK_CSS_A = (
    waiting_strip.LIST_CSS  # the "Waiting changes" strip
    # comments and social actions: a long name wraps instead of running off a phone screen, replies
    # indent less on a phone, and a button disabled because writes are off says so by its cursor
    + """
.banner .social .soc{height:auto;min-height:var(--ctl);max-width:100%}
/* focus moves to Yes by script after a click, which :focus-visible may not mark: always ring it
   (the banner's chips, a comment's vote, edit and delete, and posting) */
.banner .social .confirm button:focus,.comments .confirm button:focus,.comments .confirmbar button:focus{
  outline:2px solid var(--focus);outline-offset:2px}
.banner .social .soc span{min-width:0;overflow-wrap:break-word;line-height:1.2;padding:.35rem 0}
.banner .social[data-writes=off] .soc[disabled]{cursor:not-allowed}
.banner .social-off{display:inline-block;margin:.5rem 0 0;padding:.3rem .65rem;border-radius:6px;
  background:rgba(0,0,0,.72);color:#fff;font-size:.85rem;overflow-wrap:break-word}
.comments .cmt .who{flex-wrap:wrap}
.comments .cmt .who b{overflow-wrap:break-word}
@media (max-width:600px){.comments .cmt .replies{margin-left:.35rem;padding-left:.5rem}}
/* the deck menu (deck.js): the ⋮ More button replaces the no-script drop-down once the script runs */
.banner .deckmenu{display:inline-flex;align-items:center;gap:.4rem;margin:0}
.banner[data-menu-ready] details.deckmore{display:none}
.banner[data-menu-ready] details.decktest{display:none}
.banner .decktestbtn{display:inline-flex;align-items:center;gap:.4rem;margin:0}
/* the Proposals pill's count: a small orange disc, as the nav's badge */
.banner .social .soc.prop .nb{display:inline-flex;align-items:center;justify-content:center;
  min-width:20px;height:20px;padding:0 6px;border-radius:10px;background:var(--orange);
  color:var(--on-orange);font-size:.75rem;font-weight:700;line-height:1;box-sizing:border-box}
/* Share's box (a browser without the app): one row per way out, its note muted at the end */
.sharebox{display:flex;flex-direction:column;border:1px solid var(--border-soft);border-radius:14px;
  overflow:hidden}
.sharebox .sharerow{display:flex;align-items:center;gap:.8rem;width:100%;min-height:48px;margin:0;
  padding:0 1rem;border:0;border-radius:0;background:var(--surface);color:var(--text);font-weight:400;
  justify-content:flex-start;text-align:left;text-decoration:none}
.sharebox .sharerow + .sharerow{border-top:1px solid var(--border-soft)}
.sharebox .sharerow svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em);flex:none;
  color:var(--orange-text)}
.sharebox .sharerow .t{flex:1 1 auto;min-width:0}
.sharebox .sharerow small{min-width:0}
@container (max-width:17em){
  .sharebox .sharerow{display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:.8rem;row-gap:0}
  .sharebox .sharerow svg{grid-row:1 / span 2}
  .sharebox .sharerow .t,.sharebox .sharerow small{grid-column:2} }
.sharebox .sharerow small{color:var(--text-muted)}
.sharebox .sharerow:hover{background:var(--surface-2)}
.banner h1.deckname.unnamed > span{color:#cfcfcf;font-style:italic}
/* the Proposals box: Apply plain, Reject a red outline, a divider line instead of a nested
   bordered bar (the markup is waiting_strip.py's) */
.ybox .wbar.inline{border:0;border-top:1px solid var(--border-soft);border-radius:0;background:transparent;
  padding:.6rem 0 .3rem;margin-top:.25rem}
.ybox .wbar button.btn-primary{background:transparent;border:1px solid var(--control-border);
  color:var(--text);font-weight:700}
.ybox .wbar button.btn-primary:hover:not(:disabled){background:var(--surface-2)}
.ybox .wbar button.danger{background:transparent;color:var(--danger-text);
  border:1px solid var(--danger-text)}
.ybox .wbar button.danger:hover:not(:disabled){background:var(--red-tint);color:var(--danger-text)}
/* the drag hint is the grip icon's hover text */
.toolbar .views .hint{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl);
  min-height:var(--ctl);
  color:var(--text-muted);grid-column:auto}
.toolbar .views .hint svg{width:max(20px, 1.4286em);height:max(20px, 1.4286em)}
/* the Export box: tabs over one pane at a time (every pane without scripts), Copy at the top right */
.mtgbox .xtabs [role=tab]{flex:1 1 auto}
.mtgbox .xpane[hidden]{display:none}
.mtgbox .xpane textarea{min-height:12rem;margin:0;display:block}
.mtgbox .xpane + .xpane{margin-top:1rem}
/* a phone's full-screen sheet: the text fills the height instead of leaving a void above Close */
@media (max-width:599.98px){ #export.mtgbox .body{display:flex;flex-direction:column}
  #export.mtgbox .body > .xpane:not([hidden]){flex:1 1 auto;display:flex;flex-direction:column;min-height:0}
  #export.mtgbox .xpane textarea{flex:1 1 auto;min-height:8rem} }
.mtgbox .body .fold textarea{min-height:7rem;margin-top:.5rem}
.mtgbox .body .field label{display:block;font-weight:700;margin:0 0 .25rem}
.mtgbox .body .field input:not([type=file]),.mtgbox .body .field select{width:100%}
/* a phone at card size L: one stack a row (S and M stay two a row) */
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
    """The toolbar panel. Two separate forms: Add a card and the view controls. They must never
    nest: HTML has no nested forms, the parser would end the outer form at the inner one's close
    tag and the View / Group / Sort selects would submit nothing. ``making``: a new deck whose
    cards are still going in, whose Add a card and More ways to add are off meanwhile.

    Add a card (the deck editor's add box, folded into the deck page in 0.7.48): the suggestions
    show each card's picture, mana cost, type and price; picking one (or Enter on a typed name,
    "3 sol ring" for three) opens the card's preview (static/deck.js), where its count, category,
    printing and finish are chosen before it goes in. More ways to add: Paste a list, Add from a
    scan (``scan``: the scanner is on) and Add a package. ``backups``: the admin's Archidekt
    backup copies are on, so the Paste and scan review offers the tick (``backup_default`` ticked
    or not). Without scripts the box looks the name up on the card search page."""
    did = esc(deck.id)
    if own and making:
        return _toolbar_making(toolbar_html(deck, own=own, view=view, group=group, sort=sort, q=q), did)
    add = (
        "<form method='get' action='/cards' class='field add quick' role='search' "
        f"data-scan='{1 if scan else 0}' data-backups='{1 if backups else 0}' "
        f"data-backup-default='{1 if backup_default else 0}'>"
        "<label for='quick'>Add to the deck</label><div class='quickrow'>"
        # "3 sol ring" sets the count; the full name of the control is its label
        "<input id='quick' type='text' name='q' placeholder='Name' data-suggest='cards' "
        "data-suggest-rich data-suggest-qty data-suggest-submit enterkeyhint='search' "
        "autocomplete='off' aria-describedby='quick-help'>"
        "<span id='quick-help' class='sr-only'>Type a card name, or a count and a name such as 3 Sol "
        "Ring. Choosing a card opens its preview, where you pick its category before adding it.</span>"
        # the other ways cards go in (deck.js opens this as the shared menu); without scripts the
        # package box's own address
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
        # the site's one search field (ui.search_field): it filters as you type (deck.js), and Enter
        # submits the form, which the script keeps on the page; without scripts Apply sends it
        + "<div class='field filter'><label for='q'>Local filter</label>"
        + ui.search_field("q", value=q, placeholder="Find", input_id="q", attrs=" autocomplete='off'")
        + "</div><noscript><button type='submit' class='apply'>Apply</button></noscript>"
        "</form></div></section>"
    )


DRAG_HINT = "Drag a card onto another category to move it; on touch, hold it first."


def _finish_badge(card: DeckCard) -> str:
    """The finish's letter on the card (F: Foil, the one foil mark; E: Etched), named for a screen
    reader and on hover (owner's pass-4 answer Q8); the card viewer says it in words."""
    if card.modifier and card.modifier != "Normal":
        word = esc(card.modifier)
        return (
            f"<span class='finish' role='img' aria-label='{word}' title='{word}'>"
            f"<span aria-hidden='true'>{esc(card.modifier[:1])}</span></span>"
        )
    return ""


# The companion's mark: the pink corner on a grid tile (with its words for a screen reader, as
# colour never carries the meaning alone) and the word itself on a list row; deck.js adds and
# removes both as the card menu's Companion switch is pressed.
COMPANION_CORNER = "<span class='corner comp' role='img' aria-label='Companion' title='Companion'></span>"
COMPANION_MARK = "<span class='compmark'>Companion</span>"


def _companion_mark(card: DeckCard) -> str:
    return COMPANION_MARK if card.companion else ""


def _label_dot(card: DeckCard) -> str:
    """Archidekt's colour tag: a dot in the tag's colour, its name for screen readers and on hover
    (a tag with no name, Archidekt's empty one, shows nothing)."""
    name, colour = split_label(card.label)
    if not name:
        return ""
    style = f" style='background:{colour}'" if colour else ""  # split_label lets only #rrggbb through
    return (
        f"<span class='tagdot'{style} title='Tag: {esc(name)}'>"
        f"<span class='sr-only'>tag {esc(name)}</span></span>"
    )


def _owned_dot(card: DeckCard, owned: dict[str, int] | None) -> str:
    """Archidekt's green collection dot: the member owns a copy of this card (by name), named "You
    own a copy" for a screen reader and on hover (owner's pass-4 answer Q8); the card viewer says
    it in words. Never on the Binder's own cards, which are all the member's."""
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
    "<span class='price'>Price</span></li>"
)
ROW_VIEWS = ("text", "table", "brewer")


def card_row(card: DeckCard, *, deck: Deck, view: str = "text", owned: dict[str, int] | None = None) -> str:
    """One card as a row of the list views, from the same data as Archidekt's: Text (count, name,
    cost, set, price, the picture on hover), Table (the Text row with the type line, mana value
    and collector number in columns of their own) and Brewer (a small picture beside the name and
    cost, the type line and the rules text, so a deck can be read without opening every card,
    as read from Archidekt's site code). The Table's mana value is the deck's custom one when the
    card has one, the printed one on hover."""
    cls = " side" if not deck.in_deck(card) else ""
    qty = f"<span class='q'>{card.quantity}</span>"
    marks = f"{_label_dot(card)}{_owned_dot(card, owned)}"  # the Companion word follows the name cell
    name = f"<span class='name' title='{esc(card.name)}'>{esc(card.name)}</span>{_finish_badge(card)}"
    cost = f"<span class='mc'>{mana_html(card.mana_cost)}</span>"
    price = f"<span class='price'>{money(card.price) if card.price is not None else ''}</span>"
    if view == "brewer":
        img = shown_image(card)
        pic = (
            f"<img class='art' src='{esc(img)}' alt='' loading='lazy'>"
            if img
            else "<span class='art ph' aria-hidden='true'></span>"
        )
        cls = " brew" + cls
        body = (
            f"{pic}<span class='bd'><span class='n'>{qty}{marks}{name}{cost}</span>{_companion_mark(card)}"
            f"<span class='ty'>{esc(card.type_line)}</span>"
            + (f"<span class='tx'>{esc(card.oracle_text)}</span>" if card.oracle_text else "")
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
            f"{qty}<span class='n'>{marks}{name}</span>{_companion_mark(card)}"
            f"<span class='ty' title='{esc(card.type_line)}'>{esc(card.type_line)}</span>"
            f"<span class='mv'{printed}>{f'{mv:g}' if mv is not None else ''}</span>{cost}"
            f"<span class='set' title='{esc(printing)}'>{esc(printing)}</span>{price}"
        )
    else:
        img = shown_image(card)
        hover = f"<span class='hover'><img src='{esc(img)}' alt='' loading='lazy'></span>" if img else ""
        body = (
            f"{qty}<span class='n'>{marks}{name}{hover}</span>{_companion_mark(card)}{cost}"
            f"<span class='set' title='{esc(print_label(card.set_code, card.collector_number))}'>"
            f"{esc(card.set_code.upper())}</span>{price}"
        )
    return (
        f"<li class='row{cls}' tabindex='0' role='button' data-name='{esc(card.name.lower())}' "
        f"data-card='{esc(card.name)}'{_card_data(card, deck)}>{body}</li>"
    )


def card_view_attrs(card: DeckCard, *, img: str | None = None) -> str:
    """Data attributes ``static/cardview.js`` reads to show the whole card: image (the front;
    ``data-back`` is the back face's picture when the card has one), printing, finish, mana cost,
    type line, rules text, power and toughness or loyalty, and every face."""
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
    """Data attributes the page script reads for the card viewer and for its own edits (the card
    menu, the viewer's quantity buttons, dragging between stacks): the row's count, zone (main
    or side), first category (empty when Archidekt has none) and relation id, which pick the row
    an edit targets when the same card sits in the deck and on the maybeboard. A row in more than
    one category lists them all in data-allcats, so an Undo of its removal puts every one back.
    data-cmc is the printed mana value, which a cleared custom one (data-mv) goes back to.
    data-companion and data-flipped mark a companion and a card set to show its back, which an
    Undo of its removal puts back too."""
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
        + (f" data-label='{esc(card.label)}'" if split_label(card.label)[0] else "")
        + (f" data-mv='{mana_value_text(card.custom_cmc)}'" if card.custom_cmc is not None else "")
        + (f" data-cmc='{card.cmc:g}'" if card.cmc is not None else "")
        + (f" data-notes='{esc(card.notes)}'" if card.notes else "")
        + (" data-companion='1'" if card.companion else "")
        + (" data-flipped='1'" if card.flipped_default else "")
        + (" data-custom='1'" if card.custom else "")
    )


# -- the member's own custom cards in the deck (Deck.custom_cards, parity release 2) -------------
# Drawn in the stacks beside the cards, by their categories, marked "Custom" (the mockup's
# screens/21-deck-page.js), with the row's own data for the card menu (static/deck.js): a count
# change, a move and a removal go through the deck page's custom card save (api.py), and
# Report card… reports it as a custom card. They are never in Deck.cards, so no card edit, the
# selection bar, Buy cards or the deck's stats read them.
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
    """The stack a custom card sits in for the chosen grouping: its first category (else its
    type, as an uncategorised card's auto category), its type, the deck, or a Custom cards stack
    for the groupings a custom card has no data for (mana value, color, rarity)."""
    if group == "category":
        return card.categories[0] if card.categories else custom_primary_type(card)
    if group == "type":
        return custom_primary_type(card)
    if group == "none":
        return "Deck" if custom_zone(card, deck) == "main" else "Maybeboard / Sideboard"
    return "Custom cards"


def custom_picture_url(deck: Deck, card: CustomDeckCard, face: str = "front") -> str:
    """The custom card's picture through the gateway's own route (same origin, so the deck page's
    picture sources stay as they are): the bytes, or 404 when the card has none. The page draws
    the card's name and type in its place until the picture is there, and keeps them when it
    is not (static/deck.js takes a failed picture off)."""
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
        # the card's own text and printing, for the viewer (cardview.js draws what it has)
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
        + (f" data-label='{esc(card.label)}'" if split_label(card.label)[0] else "")
        + (f" data-mv='{mana_value_text(card.custom_cmc)}'" if card.custom_cmc is not None else "")
    )


def custom_card_row(card: CustomDeckCard, *, deck: Deck, view: str = "text") -> str:
    """A custom card as a row of the list views: its count, name and type, marked Custom once at
    every width: the mark sits on its own line under the name (the Companion word's place, so the
    name keeps its room), and the Set cell, hidden on a phone, is left blank rather than saying
    Custom a second time where it shows."""
    cls = " side" if custom_zone(card, deck) == "side" else ""
    qty = f"<span class='q'>{card.quantity}</span>"
    name = f"<span class='name' title='{esc(card.name)}'>{esc(card.name)}</span>"
    mark = custom_badge()
    if view == "brewer":
        pic = (
            f"<img class='art' src='{custom_picture_url(deck, card)}' alt='' loading='lazy'>"
            if card.custom_card_id is not None
            else "<span class='art ph' aria-hidden='true'></span>"
        )
        cls = " brew" + cls
        body = (
            f"{pic}<span class='bd'><span class='n'>{qty}{name}</span>{mark}"
            f"<span class='ty'>{esc(card.type_line)}</span><span class='price'></span></span>"
        )
    elif view == "table":
        mv = mana_value_text(card.custom_cmc) if card.custom_cmc is not None else ""
        body = (
            f"{qty}<span class='n'>{name}</span>{mark}"
            f"<span class='ty' title='{esc(card.type_line)}'>{esc(card.type_line)}</span>"
            f"<span class='mv'>{mv}</span>"
            "<span class='mc'></span><span class='set'></span><span class='price'></span>"
        )
    else:
        hover = (
            f"<span class='hover'><img src='{custom_picture_url(deck, card)}' alt='' loading='lazy'></span>"
            if card.custom_card_id is not None
            else ""
        )
        body = (
            f"{qty}<span class='n'>{name}{hover}</span>{mark}<span class='mc'></span>"
            "<span class='set'></span><span class='price'></span>"
        )
    return (
        f"<li class='row custom{cls}' tabindex='0' role='button' data-name='{esc(card.name.lower())}' "
        f"data-card='{esc(card.name)}'{_custom_data(card, deck)}>{body}</li>"
    )


def custom_image_card(card: CustomDeckCard, *, deck: Deck) -> str:
    """A custom card in the picture views: its picture over the name-and-type placeholder, which
    shows until the picture is there and stays when there is none."""
    body = (
        "<span class='ph'><span class='t'>"
        f"<span class='nm' title='{esc(card.name)}'>{esc(card.name)}</span></span>"
        f"<span class='ty'>{esc(card.type_line)}</span></span>"
    ) + (
        f"<img class='pic' src='{custom_picture_url(deck, card)}' alt='{esc(card.name)}' loading='lazy'>"
        if card.custom_card_id is not None
        else ""
    )
    return (
        f"<div class='c custom' data-name='{esc(card.name.lower())}' data-card='{esc(card.name)}'"
        f"{_custom_data(card, deck)} title='{esc(card.name)} ({CUSTOM_TITLE})' tabindex='0' role='button'>"
        f"{body}<span class='qty'>{card.quantity}</span>{custom_badge()}</div>"
    )


def custom_cards_by_group(deck: Deck, group: str, q: str = "") -> dict[str, list[CustomDeckCard]]:
    """The deck's custom cards by the stack each sits in (``custom_group_name``), filtered by the
    local filter ``q`` as the cards are."""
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
    qty = f"<span class='qty'>{card.quantity}</span>"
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


def cards_html(
    deck: Deck, *, view: str, group: str, sort: str, q: str, own: bool, owned: dict[str, int] | None = None
) -> str:
    groups = group_cards(deck, group, sort, q)
    customs = custom_cards_by_group(deck, group, q)
    # a stack only custom cards sit in (a category of theirs, or "Custom cards") goes after the
    # cards' stacks, before the maybeboard's when the grouping is by category
    extra = [(n, []) for n in customs if n not in {g for g, _ in groups}]
    if group == "category" and extra:
        side = [i for i, (n, _) in enumerate(groups) if n in deck.excluded_categories()]
        at = side[0] if side else len(groups)
        groups = [
            *groups[:at],
            *[(n, []) for n, _ in extra if n not in deck.excluded_categories()],
            *groups[at:],
            *[(n, []) for n, _ in extra if n in deck.excluded_categories()],
        ]
    else:
        groups = [*groups, *extra]
    did = esc(deck.id)
    excluded = deck.excluded_categories()
    # the member's own deck grouped by its categories: each stack's ⋮ edits that category on the
    # page (deck.js: Rename…, Add category…, Add from template…, the Premier / In deck / In price
    # switches, Add a card here and Delete…; mockup screen 4, review F8), and "+ Add
    # category" follows the last stack. Without scripts the ⋮ is this drop-down to Deck
    # settings, where the same changes are made with forms.
    editable = own and group == "category"
    sections = []
    for name, cards in groups:
        own_customs = customs.get(name, [])
        qty = sum(c.quantity for c in cards) + sum(c.quantity for c in own_customs)
        price = sum((c.price or 0) * c.quantity for c in cards)
        # a category kept out of the deck (the maybeboard): its name muted and a "Not in deck" tag,
        # never struck through (a struck heading reads as deleted)
        out = name in excluded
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
        head = (
            f"<div class='stackhead'><h2><span class='title{strike}' title='{esc(name)}'>{esc(name)}</span>"
            f"{menu}</h2>"
            # "4 cards · $12.30": the count and the price as words, not "Qty: 4 · Price: $12.30"
            f"<div class='meta'>{plural(qty, 'card')}"
            + (f" · {money(price)}" if price else "")
            # under the count, so a narrow stack's heading keeps its whole row for the name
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
    # data-own marks the member's own deck (the card menu and the viewer offer edits); data-drop
    # the category grouping on it, where cards drag between stacks. Every one of those edits is
    # saved to Archidekt at once (the edit endpoint), with Undo and Redo. The card menu's "Move to" list
    # (deck.js) names the deck's own categories whatever the grouping, and knows the maybeboard.
    cats = [c["name"] for c in deck.categories if isinstance(c.get("name"), str)]
    droppable = (
        " data-own='1'"
        + (" data-drop='1'" if group == "category" else "")
        + f" data-cats='{esc(json.dumps(cats, separators=(',', ':')))}'"
        f" data-side='{esc(deck.side_category())}'"
        f" data-excluded='{esc(json.dumps(sorted(excluded), separators=(',', ':')))}'"
        if own
        else ""
    )
    # The card menu (deck.js) draws these icons; a template keeps them out of the page's flow.
    icons = (
        "<template class='icons'>"
        + "".join(
            f"<span data-ic='{n}'>{icon(n)}</span>"
            for n in (
                "eye",
                "bookmark",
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
            )
        )
        + "</template>"
    )
    # What each category is (deck.js draws the ⋮ menu from it and sends the change as Deck
    # settings' form would, with the same ``was_`` baseline): its form key, record id, name, the
    # three switches, how many copies it holds, and whether it touches the commander
    catinfo = (
        f" data-catinfo='{esc(json.dumps(category_info(deck), separators=(',', ':')))}'" if editable else ""
    )
    filtered = " data-filtered='1'" if q else ""
    # an empty deck (or a filter that matches nothing) keeps the #cards container, so the add
    # row, More ways to add and the ?add= / ?scan_session= deep links still run (deck.js)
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
    return (
        f"<div class='deckview {esc(view)}' id='cards' data-deck='{esc(deck.id)}' "
        f"data-grouping='{esc(group)}'{droppable}{catinfo}{filtered}>"
        f"{icons}{''.join(sections) or empty}{addcat}</div>"
    )


def category_info(deck: Deck) -> list[dict[str, Any]]:
    """The deck's categories for the deck page's category menus (``data-catinfo``): one entry per
    category as Deck settings lists them (decks.deck_categories), with ``key``, the form key its
    fields carry there (decks.category_keys)."""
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
    """Card counts per group, the way Archidekt's "Probability of draw" tab groups them."""
    groups: dict[str, Counter] = {
        "Categories": Counter(),
        "Primary category": Counter(),
        "Card name": Counter(),
        "Types": Counter(),
        "Sub types": Counter(),
        "Mana value": Counter(),
    }
    for c in cards:
        # a card without a category of its own sits under its auto category, as the page groups it
        for cat in c.categories or [auto_category(c)]:
            groups["Categories"][cat] += c.quantity
        groups["Primary category"][(c.categories or [auto_category(c)])[0]] += c.quantity
        groups["Card name"][c.name] += c.quantity
        for t in c.types or ["Other"]:
            groups["Types"][t] += c.quantity
        for t in c.subtypes:
            groups["Sub types"][t] += c.quantity
        mv = mana_value(c)  # the deck's custom mana value when it has one, as the curve counts it
        if mv is not None and not is_land(c):
            groups["Mana value"][f"{mv:g}"] += c.quantity
    return {k: dict(sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))) for k, v in groups.items() if v}


def _odds_html(cards: list[DeckCard]) -> str:
    """The "Probability of draw" calculator: a form plus the counts as a JSON data block the page
    script reads (a data block is not executed, so the page's script policy allows it)."""
    size = sum(c.quantity for c in cards)
    if not size:
        return ""
    groups = _odds_groups(cards)
    # every "<" escaped (still valid JSON): neither "</script>" nor "<!--" from a name ends the block
    data = json.dumps({"size": size, "groups": groups}, separators=(",", ":")).replace("<", "\\u003c")
    options = "".join(f"<option value='{esc(k)}'>{esc(k)}</option>" for k in groups)
    return (
        "<div class='odds' id='odds'><h3>Probability of draw</h3>"
        # no inline handler (the CSP blocks it): static/deck.js keeps Enter from sending the form
        "<form class='oddsform' action='#odds'>"
        "<select name='mode' aria-label='At least or exactly'><option value='atleast'>At least</option>"
        "<option value='exact'>Exactly</option></select>"
        "<input type='number' name='k' value='1' min='0' max='99' aria-label='How many'> "
        "<span data-plural='k'>card</span> by "
        f"<select name='by' aria-label='Group by'>{options}</select> having drawn "
        f"<input type='number' name='n' value='7' min='1' max='{size}' aria-label='Cards drawn'> "
        "<span data-plural='n'>cards</span>"
        "</form>"
        "<div class='qtyscroll'><table class='qty oddstable'><thead><tr><th>Group</th><th>Qty</th>"
        "<th>Odds</th></tr></thead>"
        "<tbody><tr><td class='muted' colspan='3'>Turn on scripts to see the odds.</td></tr></tbody></table>"
        "</div>"
        f"<script type='application/json' id='odds-data'>{data}</script>"
        "</div>"
    )


def legality_panel_html(deck: Deck, stats: dict[str, Any] | None) -> str:
    """The stats panel's Legality block: every rule of the deck's format it does not meet, each
    with its reason and cards (as archidekt.com's legality list gives them), or one green line.
    Re-rendered by the edit endpoint after a card changes."""
    if not deck.format:
        return ""
    problems = legal_problems(stats)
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
    """The stats panel's Deck checks block (deck_stats.deck_checks rendered as Archidekt's
    checklist). Re-rendered by the edit endpoint after a card changes."""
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
                size.get("ok", True),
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
        if bracket_row := checks_bracket_row(checks):  # bracket_view.py
            rows.append(bracket_row)
        uncat = checks.get("uncategorised") or []
        rows.append(
            (
                "Categories",
                "every card has one" if not uncat else f"{len(uncat)} without one",
                not uncat,
            )
        )
        # the cards without a category, every one, in a fold under the line: the line was cut to six
        # names and "…" (loop pass 4, A2.4)
        uncat_fold = (
            "<details class='fold chk-list'><summary class='fold-btn'>Show the cards</summary>"
            f"<p>{', '.join(esc(x) for x in uncat)}</p></details>"
            if uncat
            else ""
        )
        checks_html = (
            "<div class='checks'><h3>Deck checks</h3><ul>"
            + "".join(
                f"<li class='{'ok' if ok else 'bad'}'>{icon('check' if ok else 'x')} <b>{label}</b> "
                f"<span>{value}</span>{uncat_fold if label == 'Categories' else ''}</li>"
                for label, value, ok in rows
            )
            + "</ul></div>"
        )
    else:
        checks_html = ""
    return checks_html


# -- stats panel: Archidekt's extra controls (curve by type or category, bar or pie, lands only,
# out-of-identity pips, quantities by subtype and keyword; a click on a chart part focuses its
# cards). Every variant is drawn here; static/deckstats.js only shows one and filters the list.

CURVE_MODES = (("none", "All cards"), ("type", "Type"), ("category", "Category"))
SERIES_SLOTS = 7  # categorical colours k1..k7; any further group folds into "Other" (k0)


def _focus(cards: list[DeckCard], label: str) -> str:
    """Attributes that let a click on a chart part show just these cards in the deck list (the
    names match the list's lower-case ``data-name``)."""
    names = sorted({c.name.lower() for c in cards})
    return f" data-focus='{esc(json.dumps(names))}' data-focus-label='{esc(label)}'"


def _seg(group: str, label: str, options: list[tuple[str, str]], current: str) -> str:
    """A chart's choice (Mana curve by, Bar / Pie): the site's compact segmented switch (.ui-seg,
    docs/UI-STANDARD.md [Switches] "a chart's range"), not choice chips (pass 4, item 16)."""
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
    """One mana curve: plain bars ("none") or bars stacked by primary type or primary category,
    with a legend. The bars are a picture (role=img, every number in its label and on the bar);
    the mana value buttons under them and the legend's buttons focus the cards."""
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
            f"<div class='bar'><b>{n}</b><span class='col' style='--p:{max(2, round(100 * n / top))}%'>"
            f"{segs}</span></div>"
        )
        # a bar with no cards is a plain axis label, not a button that can never do anything (C6)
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
    """The mana curve with Archidekt's "Mana curve by" choice: None, Type or Category."""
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
    """``_bar`` with each colour's segment focusing its cards on a click."""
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
    """An SVG path for a pie slice from a0 to a1 (fractions of a turn, clockwise from the top)."""
    if a1 - a0 >= 0.9999:
        return f"M{cx} {cy - r}A{r} {r} 0 1 1 {cx - 0.01} {cy - r}Z"
    x0, y0 = cx + r * math.sin(2 * math.pi * a0), cy - r * math.cos(2 * math.pi * a0)
    x1, y1 = cx + r * math.sin(2 * math.pi * a1), cy - r * math.cos(2 * math.pi * a1)
    return f"M{cx} {cy}L{x0:.2f} {y0:.2f}A{r} {r} 0 {1 if a1 - a0 > 0.5 else 0} 1 {x1:.2f} {y1:.2f}Z"


def _pie(parts: dict[str, float], members: dict[str, list[DeckCard]], *, title: str, unit: str) -> str:
    """A colour pie (inline SVG, role=img with every share in its label) and a legend of buttons
    with the numbers that focus each colour's cards."""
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
        f"<i class='pip pip-{k}'></i>{COLOUR_NAMES[k]} <b>{100 * v / total:.0f}%</b>"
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
        f"<i class='pip pip-{col}'></i> {COLOUR_NAMES[col]}</button></div>"
        f"<div class='lbl'>Cost</div><div class='pbar'><span class='fill seg-{col}' "
        f"style='width:{100 * pips.get(col, 0) / pip_total:.0f}%'></span>"
        f"<b>{100 * pips.get(col, 0) / pip_total:.0f}%</b></div>"
        # (the shared facts line: the dot goes with the fact after it, never alone at a line's start)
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
    """The colour panel with Archidekt's toggles: Bar or Pie, Lands only (production counted from
    the lands alone), and the mana-cost pips outside the commander's colour identity."""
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
    """Mana-cost pips outside the commander's colour identity (only for a deck with one)."""
    ooi = stats.get("out_of_identity")
    if not ooi:
        return ""
    ident = "".join(
        f"<i class='pip pip-{k}' title='{COLOUR_NAMES[k]}'></i>" for k in ooi.get("identity") or []
    )
    rows = ooi.get("cards") or []
    if not rows:
        return (
            f"<p class='ooi ok'>{icon('check')} <span>No mana-cost pips outside the commander's color "
            f"identity {ident or '(colorless)'}</span></p>"
        )
    names = {r["name"] for r in rows}
    hit = [c for c in deck.main_cards if c.name in names]
    pips = ooi.get("pips") or {}
    detail = ", ".join(f"{COLOUR_NAMES[k]} {v:g}" for k, v in pips.items())
    return (
        f"<p class='ooi bad'>{icon('x')} <span><b>{plural(sum(pips.values()), 'pip')} outside the "
        f"commander's color identity</b> {ident} on {plural(len(rows), 'card')} ({esc(detail)}) "
        f"<button type='button' class='rowbtn'{_focus(hit, 'cards with pips outside the identity')}>"
        "Show them</button></span></p>"
    )


def _qty_rows(counts: dict[str, int], cards: list[DeckCard], attr: str, what: str = "") -> str:
    """Rows of a quantity table whose names focus the cards they count."""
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
    # a rarity's name picks out its cards as a type's does: one row look, one height in the panel
    # (C14 of the 0.7.48 round 2: plain rarity rows were half the height of the type rows)
    by_rarity: dict[str, list[DeckCard]] = {}
    for c in cards:
        by_rarity.setdefault((c.rarity or "").lower(), []).append(c)
    rarity_rows = "".join(
        f"<tr><td><button type='button' class='rowbtn'{_focus(by_rarity.get(k.lower(), []), k.capitalize())}>"
        f"{esc(k.capitalize())}</button></td><td>{v}</td></tr>"
        for k, v in rarities.items()
    )
    problems_html = legality_panel_html(deck, stats)
    odds_html = _odds_html(cards)
    checks_html = checks_panel_html(deck, stats)
    avg_mv = stats.get("average_mana_value") if stats.get("average_mana_value") is not None else "–"
    no_types = "<tr><td class=muted>No type data</td></tr>"
    bracket_html = stats_bracket_html(stats)  # bracket_view.py
    return (
        "<section class='panel stats' id='stats'><div class='head'><h2>Deck stats</h2></div>"
        "<div class='grid'><div>"
        f"{colours_html(deck, stats)}"
        f"<p class='avg'><b>Avg Mana Value: {esc(avg_mv)}</b>"
        f"<br><span class='small'>Total Mana Value: {mv_total:.2f}</span></p>"
        f"{curve_html(cards)}"
        f"{odds_html}"
        "</div><div class='side'>"
        f"<div class='tiles'><div class='tile'><b>{stats.get('card_count', 0)}</b>"
        "<span>Deck size</span></div>"
        f"<div class='tile'><b>{stats.get('land_count', 0)}</b><span>Lands</span></div>"
        f"<div class='tile'><b>{est_cost_html(stats, tile=True)}</b><span>Est cost (Archidekt)</span></div>"
        f"<div class='tile'><b>{stats.get('priced_cards', 0)}</b><span>Priced cards</span></div></div>"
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


def description_html(deck: Deck) -> str:
    text = rich_text(getattr(deck, "description", "")).strip()  # Archidekt keeps a Quill document
    if not text:
        body = "<p class='muted empty'><i>This deck has no description</i></p>"
    else:
        paras = [p.strip() for p in re.split(r"\n\s*\n", text[:8000]) if p.strip()]
        # the whole description, folded to its first lines with Show more under it where it is
        # longer (owner's pass-4 answer Q12: "full precon description with Show more"; loop pass 5,
        # P41): the shared fold, static/topbar.js; without scripts it shows whole
        body = (
            "<div class='ui-fold' id='desc-body' data-fold>"
            + "".join(f"<p>{esc(p).replace(chr(10), '<br>')}</p>" for p in paras)
            + "</div><button type='button' class='disc ui-fold-more' aria-expanded='false' "
            "aria-controls='desc-body' hidden>Show more</button>"
        )
    return f"<section class='panel description'><h2>Description</h2>{body}</section>"


def _toolbar_making(html: str, did: str) -> str:
    """The toolbar with Add a card and More ways to add off (the deck is still being made)."""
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
) -> str:
    # ``add_opts``: the toolbar's More ways to add (toolbar_html's scan, backups, backup_default);
    # ``making``: a new deck whose cards are still going in (decks.being_made): its edits are off;
    # ``waiting``: the member's waiting proposals for the deck (waiting_strip.py), behind the
    # banner's Proposals pill; ``boxes``: the page's boxes (deck_boxes_html), hidden until opened; ``before``:
    # a strip above the banner (the deck help listing, deck_extras.py)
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
        + description_html(deck)
        + (comments_html(deck, writes_enabled=writes_enabled) if csrf else "")
    )


# -- compare page ---------------------------------------------------------------------------------

STAT_LABELS = {
    "card_count": "Cards",
    "distinct": "Distinct cards",
    "land_count": "Lands",
    "nonland_count": "Nonlands",
    "average_mana_value": "Average mana value",
    "price_total": "Price",
    "priced_cards": "Priced cards",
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
    """A statistics difference, rounded: money for the price, two decimals for averages."""
    if key == "price_total":
        return f"${abs(v):,.2f}" if v > 0 else f"-${abs(v):,.2f}"
    if isinstance(v, float) and not v.is_integer():
        return f"{v:.2f}"
    return f"{int(v)}"


def _compare_row(name: str, qty_text: str, cards: dict[str, DeckCard]) -> str:
    """One card of a comparison list, a 44 px table row: the count, the card (a button that opens
    the card viewer, static/compare.js), its type and the row's ⋮. Every row has the shared card
    menu (static/menus.js's cardLinkOf: right-click, press and hold, ⋮, Shift+F10), a pasted card
    too."""
    card = cards.get(name.split(" // ", 1)[0].strip().casefold())
    kind = esc(card.type_line.split(" — ")[0]) if card is not None and card.type_line else ""
    attrs = card_view_attrs(card, img=card_image(card)) if card is not None else ""
    return (
        f"<div class='tr'><span class='q'>{esc(qty_text)}</span>"
        f"<button type='button' class='cardlink' data-card='{esc(card.name if card else name)}'{attrs}>"
        f"<span class='nm'>{esc(name)}</span>"
        + (f"<span class='s'>{kind}</span>" if kind else "")
        + "</button>"
        f"<button type='button' class='kebab' aria-label='Menu for {esc(name)}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</button></div>"
    )


def precon_labels(precons: dict[str, list[dict[str, Any]]]) -> list[str]:
    """'Deck name (Set)' for every preconstructed deck, the labels the compare box suggests."""
    return [
        f"{d['name']} ({set_name})"
        for set_name, rows in precons.items()
        for d in rows
        if d.get("id") and d.get("name")
    ]


def precon_by_label(precons: dict[str, list[dict[str, Any]]], text: str) -> int | None:
    """The deck id of the precon whose label is ``text`` (case-insensitive), or whose bare name is
    when exactly one precon carries that name; None otherwise."""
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


def _compare_table(title: str, n: int, rows: str) -> str:
    empty = "<div class='tr'><span class='muted'>None</span></div>"
    return (
        f"<section class='cmp-col'><h2 class='cmp-h'>{title} <span class='n'>{n}</span></h2>"
        f"<div class='ui-table cmp-t' role='list'>{rows or empty}</div></section>"
    )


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
    """Compare decks: a heading with a back link and one purpose line, a compact form (the other
    deck and Compare on one row, the pasted list in a fold), the member's own decks and this deck's
    snapshots to pick from (``mine``, ``snapshots``: owner decision C7), then widgets, three tables
    of card rows with the shared card menu, the statistics' differences, the paired solo test of
    both (``ab_on``: the research service is set up) and the Forge panel (not for a snapshot: Forge
    pairs are two decks). One orange button: Compare until results show, then the Forge panel's
    (or, without it, the paired test's) (F5: no card size control here, the rows are text)."""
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
            # Forge games too, as compare_decks plays them with its A/B: two Commander decks
            forge=forge_on and isinstance(other, Deck) and _has_commander(deck) and _has_commander(other),
        )
        if shown and ab_on and isinstance(other, Deck)
        else ""
    )
    compare_kind = "" if forge_html or ab_html else "primary"
    form = (
        ui.back_link("Deck", f"/decks/{did}", cls="cmp-back")
        + ui.page_head(
            # page_head escapes its words: the raw title (name is escaped already)
            "Compare decks",
            f"Which cards differ between “{deck_title(deck)}” and another deck or list.",
        )
        + f"<form method='get' action='/decks/{did}/compare' class='panel cmp-form' "
        f"data-draft='compare:{did}'>"
        "<div class='row'><div class='field fld'><label for='cmp-with'>Other deck</label>"
        f"<input id='cmp-with' type='text' name='with' data-suggest='static' data-options='{options}' "
        f"value='{esc('' if is_snap else other_ref)}' placeholder='Link or ID' "
        "autocomplete='off'></div>"
        f"<button type='submit' class='{compare_kind}'>{icon('swap')} Compare</button></div>"
        f"<details class='fold'{' open' if paste else ''}><summary class='fold-btn'>Paste a decklist instead"
        "</summary><textarea name='paste' rows='5' aria-label='Paste a decklist' "
        "placeholder='1 Sol Ring&#10;1 Arcane Signet'>"
        f"{esc(paste)}</textarea></details></form>"
    )
    form += compare_picker_html(deck, mine, snapshots, other_ref=other_ref, folded=shown)
    if error:
        return form + ui.notice(error, "error", html=True, role="alert")
    if result is None or other is None:
        return form
    cards: dict[str, DeckCard] = {}
    if isinstance(other, Deck):
        cards.update({front_name(c.name).casefold(): c for c in other.cards})
    cards.update({front_name(c.name).casefold(): c for c in deck.cards})
    sm = result["summary"]
    # a deck's name in curly quotes; "the pasted list" is a phrase, not a name
    oq = f"“{other_name}”" if isinstance(other, Deck) else other_name
    oname = esc(oq)
    widgets = ui.widgets(
        [
            ui.widget(f"In {oq}", "decks", str(sm["before_size"]), unit="cards"),
            ui.widget(f"In “{deck_title(deck)}”", "decks", str(sm["after_size"]), unit="cards"),
            ui.widget("Taken out", "minus", str(sm["cut"]), unit="cards", detail=f"{sm['cut_pct']}% of {oq}"),
            ui.widget(
                "Put in",
                "plus",
                str(sm["added"]),
                unit="cards",
                detail=f"{sm['added_pct']}% of “{deck_title(deck)}”",
            ),
            ui.widget(
                "Kept", "check", str(sm["kept"]), unit="cards", detail="Basic lands aside", wide_sm=True
            ),
        ],
        label="The comparison",
    )
    # Basic lands are listed once, under "Basic lands", so the two card lists and their counts
    # agree with the widgets above them.
    removed_rows = [r for r in result["removed"] if not is_basic_land(r["name"])]
    added_rows = [r for r in result["added"] if not is_basic_land(r["name"])]
    removed = "".join(_compare_row(r["name"], f"{r['quantity']}x", cards) for r in removed_rows)
    added = "".join(_compare_row(r["name"], f"{r['quantity']}x", cards) for r in added_rows)
    changed = "".join(
        _compare_row(r["name"], f"{r['before']}→{r['after']}", cards) for r in result["changed"]
    )
    basics = "".join(
        _compare_row(b["name"], f"{b['before']}→{b['after']}", cards) for b in sm["basic_land_changes"]
    )
    empty = "<div class='tr'><span class='muted'>None</span></div>"
    lists = (
        "<div class='cmp-cols'>"
        # each list's count is its cards, as the widgets above count them ("3 put in" over a list of
        # 1 Arcane Signet and 2 Cultivate said 2: item 12, T6)
        + _compare_table(f"Taken out of {oname}", sum(r["quantity"] for r in removed_rows), removed)
        + _compare_table(f"Put into “{name}”", sum(r["quantity"] for r in added_rows), added)
        + "<section class='cmp-col'><h2 class='cmp-h'>Changed counts "
        f"<span class='n'>{len(result['changed'])}</span></h2>"
        f"<div class='ui-table cmp-t' role='list'>{changed or empty}</div>"
        f"<h3 class='cmp-sub'>Basic lands</h3><div class='ui-table cmp-t' role='list'>{basics or empty}</div>"
        "</section>"
        "</div>"
    )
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


PICK_MOST = 12  # decks shown before "Show N more"


def compare_picker_html(
    deck: Deck,
    mine: list[dict[str, Any]] | None,
    snapshots: list[dict[str, Any]] | None,
    *,
    other_ref: str,
    folded: bool,
) -> str:
    """The member's other decks and this deck's snapshots, each a chip that compares with it
    (audit D-31). Folded once a comparison shows. ``mine`` None: the deck list is still being read
    (a cold start) or Archidekt could not be asked, so My decks is drawn as a loading box that
    compare.js fills from /api/decks/mine?shape=pick, with the same chips. Nothing when there is
    nothing to pick."""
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
            "<details class='fold cmp-mine'><summary class='fold-btn'>Compare with another of yours</summary>"
            f"{inner}</details>"
        )
    return f"<section class='cmp-mine' aria-label='Your decks and snapshots'>{inner}</section>"


def _compare_chip(did: str, ref: str, text: str, sub: str = "", *, other_ref: str) -> str:
    """One deck or snapshot to compare with: a row of the inset grouped list (its name, its card
    count at the end, a chevron), not a pill (C11 of the 0.7.48 round 2: long names made uneven
    wrapping pills; HIG and M3 pick a long-labelled choice from a list)."""
    cur = " aria-current='true'" if ref == other_ref else ""
    val = ui.row_value(sub)
    href = f"/decks/{did}/compare?with={esc(ref)}"
    return (
        f"<a class='yrow cmp-pick' href='{href}'{cur}><span class='lbl'>{esc(text)}</span>{val}"
        f"<span class='ch'>{icon('chev')}</span></a>"
    )


def compare_mine_html(deck_id: str, mine: list[dict[str, Any]], *, other_ref: str) -> str:
    """The member's other decks as chips, newest first, the rest after PICK_MOST folded; the one
    renderer for the page and for /api/decks/mine?shape=pick. Empty when there is no other deck."""
    did = esc(deck_id)
    decks_ = [d for d in mine if str(d.get("id")) != str(deck_id) and d.get("id")]
    decks_.sort(key=lambda d: str(d.get("updated_at") or ""), reverse=True)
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
    """The paired solo test of this deck (A) against the other (B), kept as a comparison report
    (POST /decks/<id>/compare/ab). ``forge``: Forge is on and both are Commander decks, so the
    form offers both decks' Forge games against the same precons too, ticked as compare_decks
    plays them with its A/B."""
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
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"<input type='hidden' name='with' value='{esc(other_ref)}'>{tick}"
        f"<button type='submit' class='{kind}' data-busy-label='Starting…'>{icon('swap')} Solo test "
        f"“{esc(deck_title(deck))}” against “{esc(other_name)}”</button></form>"
        "</section>"
    )


def _has_commander(deck: Deck) -> bool:
    return any(deck.in_deck(c) and deck.is_commander(c) for c in deck.cards)


def compare_forge_html(deck: Deck, other: Any, other_name: str, *, csrf: str | None, forge_on: bool) -> str:
    """Forge games of both decks against the same three precons, picked for the higher
    of the two decks' brackets, from the Compare page (POST /decks/<id>/compare/forge).
    Only when Forge is set up and both sides are Archidekt Commander decks: Forge plays nothing
    else, and a pasted list has no report to keep its games. Its button is the page's orange one
    once results show."""
    if not (forge_on and csrf and isinstance(other, Deck) and _has_commander(deck) and _has_commander(other)):
        return ""
    return (
        "<section class='ui-card cmp-forge'><h2>Forge games against the same opponents</h2>"
        f"<p class='muted small'>{COMPARE_FORGE_LINE}</p>"
        f"<form method='post' action='/decks/{esc(deck.id)}/compare/forge'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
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
/* the field keeps room for its words (12em): where the button no longer fits beside it, the button
   takes the line under it, whole (loop pass 1: "Link or ID" squeezed to "Li" at 200% text) */
.cmp-form .row{display:flex;flex-wrap:wrap;gap:.5rem;align-items:flex-end}
/* a row, never the phone's column of a generic .row: as a column the field's 12em basis became its
   height, a 100 px empty band under Other deck (loop pass 4, A32) */
.cmp-form .row:is(.row){flex-direction:row}
.cmp-form .row .fld{flex:1000 1 12em;min-width:0;margin:0}
.cmp-form .fld label{display:block;font-weight:700;margin:0 0 .25rem}
.cmp-form .fld input{width:100%}
.cmp-form .row button{margin:0;flex:1 0 auto;justify-content:center}
.cmp-form .fold{margin-top:.5rem}
.cmp-form textarea{width:100%;min-height:6rem;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;
  font-size:.9rem}
.cmp-cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:1rem;
  align-items:start;margin:0 0 1rem}
.cmp-h{display:flex;align-items:baseline;gap:.35rem;margin:0 0 .5rem;overflow-wrap:break-word}
.cmp-h .n{color:var(--text-muted);font-weight:400}
.cmp-sub{margin-top:1rem}
.cmp-t{--cols:4rem minmax(0,1fr) 44px;--cols-md:4rem minmax(0,1fr) 44px;--cols-sm:3.6rem minmax(0,1fr) 44px}
.cmp-t .tr{min-height:var(--ctl);align-items:center}
.cmp-t .q{font-weight:900;color:var(--text-muted);white-space:nowrap;font-variant-numeric:tabular-nums}
.cmp-t .cardlink{display:flex;flex-direction:column;align-items:flex-start;min-height:var(--ctl);
  justify-content:center;
  width:100%;color:var(--text);text-align:left;cursor:pointer;user-select:none;-webkit-touch-callout:none}
.cmp-t .cardlink .nm{color:var(--link);font-weight:700;overflow-wrap:break-word}
.cmp-t .cardlink .s{display:block;font-size:.86rem;color:var(--text-muted)}
.cmp-t .cardlink:hover .nm{text-decoration:underline}
.cmp-stats{margin:0 0 1rem}
.cmp-st2{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:1rem;align-items:start}
.cmp-st{--cols:minmax(0,1fr) 8rem;--cols-md:minmax(0,1fr) 8rem;--cols-sm:minmax(0,1fr) 7rem}
.cmp-st .v{text-align:right;font-weight:900;font-variant-numeric:tabular-nums}
.cmp-forge button.btn-primary{white-space:normal;text-align:left;line-height:1.2;margin:0}
.cmp-forge > p{margin:0 0 .75rem}
.cmp-forge button{white-space:normal;text-align:left;line-height:1.2;margin:0}
.cmp-ab{margin:0 0 1rem}
.cmp-mine{margin:0 0 1rem}
.cmp-mine .cmp-sub:first-child{margin-top:0}
/* the decks and snapshots to compare with: the inset grouped list (account_hub.HUB_CSS), the one
   compared now marked as a chosen row; the folded rest is a second list under Show more */
.cmp-list{margin:0 0 1rem}
.cmp-list details.fold{margin-top:.5rem}
.ygrp .yrow.cmp-pick[aria-current]{font-weight:700;background:var(--orange-tint)}
/* My decks while the list is read: three row-shaped blanks (the site's skeleton) */
.cmp-chips.skeleton{display:grid;gap:2px}
.cmp-chips.skeleton>span{height:50px;border-radius:var(--radius)}
@media (max-width:599.98px){ .cmp-form .row{flex-direction:column;align-items:stretch}
  .cmp-form .row button{width:100%} }
"""


# -- goldfish page --------------------------------------------------------------------------------


def goldfish_data(deck: Deck) -> dict[str, Any]:
    """The deck as static/goldfish.js plays it: the commanders (they start in the command zone)
    and the rest of the main deck, one entry per row with its count. The sideboard and
    maybeboard are left out. Each card carries what the shared card viewer shows."""

    def entry(card: DeckCard) -> dict[str, Any]:
        out = {
            "name": card.name,
            "qty": card.quantity,
            "img": card_image(card) or "",
            "set": f"{card.set_code.upper()} {card.collector_number}".strip(),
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
        }
        return {k: v for k, v in out.items() if v not in ("", [], False)}

    main = [c for c in deck.cards if deck.in_deck(c) and c.quantity > 0]
    commanders = [c for c in main if deck.is_commander(c)]
    return {
        "commanders": [{**entry(c), "qty": 1} for c in commanders],
        # A commander row with more than one copy (it should not have) keeps the rest in the library.
        "library": [
            entry(c) if not deck.is_commander(c) else {**entry(c), "qty": c.quantity - 1}
            for c in main
            if not deck.is_commander(c) or c.quantity > 1
        ],
    }


# The Goldfish page's own guide: its steps, in order. goldfish.js marks the step the game is at;
# the member can hide the guide, and the choice follows the account (account_prefs
# GOLDFISH_GUIDE_PREF).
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
        "then press the Put … on the bottom button.",
    ),
    ("land", "Play a land: select it in your hand and choose Play to the battlefield."),
    ("cast", "Tap lands for mana: select a land and choose Tap. Then play what you could pay for."),
    ("next", "Press Next turn: everything untaps and you draw a card."),
    ("again", "Keep going until the deck does what it was built to do. New game starts over."),
)
GOLDFISH_GUIDE_HIDE = "Hide the guide"
GOLDFISH_GUIDE_SHOW = "How to play"
# Phones show the step the game is at; this opens all six
GOLDFISH_GUIDE_ALL = "Show all steps"
GOLDFISH_GUIDE_CURRENT = "Show the current step only"
# (the intro is two lines at most on a phone, UI-STD Purpose line: loop pass 1, P10)
GOLDFISH_NOTE = "Nothing goes to Archidekt"
GOLDFISH_NO_SOLO = "No solo test yet."


def goldfish_guide_html(*, hidden: bool = False) -> str:
    """The guide panel: a numbered list, no box around each step; the step the game is at has an
    orange number and bold text. Hidden (the member hid it) it stays in the page, so "How to play"
    brings it back without a reload."""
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


def goldfish_intro(size: int, *, commander: bool) -> str:
    """The one intro line: the rules as a few words, and that nothing leaves the browser. (Being on
    the play is the guide's first step: the line keeps to two lines on a 360 px phone, loop pass 1,
    P10.)"""
    rule = "first mulligan free" if commander else "No commander"
    return f"{plural(size, 'card')} · {rule} · {GOLDFISH_NOTE}"


def forge_solo_line(deck: Deck, solo: dict[str, Any] | None, *, csrf: str | None) -> str:
    """The line under the Goldfish intro about the deck's newest Forge solo test
    (ReportService.newest_forge_solo: report_id, finished_at, won_rate, games, median_won_turn):
    the win rate and median win turn with Open the report, or, with no report yet, a plain Run
    full test. The games count is the report's own."""
    did = esc(deck.id)
    if not solo:
        run = (
            f"<form method='post' action='/decks/{did}/report' class='inline'>"
            f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
            f"<button type='submit' data-busy-label='Testing…'>{icon('stats')} Run test</button></form>"
            if csrf
            else ""
        )
        # the buttons are one group (Card models joins it): they wrap together and share their
        # line evenly, never one beside the words and one alone under them (pass 4, item 15)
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
) -> str:
    """Goldfish by hand: shuffle, an opening hand with London mulligans, then draw, play, tap and
    pass turns, all in the browser (static/goldfish.js) on the deck already read for the page.
    Nothing is sent anywhere and nothing is kept, except whether the member hid the guide.
    ``forge_solo``: the newest Forge solo test's figures, None for none yet; left out when the
    gateway has no such results (no line then). ``extra_head``: markup under the solo line (the
    notice after a Card models removal). ``models``: the Card models opener, which rides on the
    solo line's row beside Run test or Open the report, or with no solo line on the game's row
    (loop pass 1, P1.2: it sat alone on a row of its own)."""
    did = esc(deck.id)
    name = esc(deck_title(deck))
    data = goldfish_data(deck)
    commander = bool(data["commanders"])
    size = sum(c["qty"] for c in data["library"]) + len(data["commanders"])
    zone = (
        "<section class='gf-zone' id='gf-{id}' aria-labelledby='gf-{id}-h'>"
        "<h2 id='gf-{id}-h'>{label} <span class='gf-n'></span></h2><div class='gf-row'></div></section>"
    )
    js_data = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    solo = "" if forge_solo is _NO_SOLO_LINE else forge_solo_line(deck, forge_solo, csrf=csrf)
    if models and solo.endswith("</span></div>") and "gf-acts" in solo:
        solo, models = solo[: -len("</span></div>")] + models + "</span></div>", ""
    elif models and solo.endswith("</div>"):
        solo, models = solo[: -len("</div>")] + models + "</div>", ""
    return (
        # the page's head as on Compare (no panel around it): the way back, the title, and the facts
        # line led by the deck's name; the game's panel follows
        ui.back_link("Deck", f"/decks/{did}", cls="gf-crumbs")
        + "<div class='ui-head'><h1>Goldfish</h1></div>"
        f"<p class='ui-sub gf-intro ui-dots'><span class='gf-deck'>{name}</span>"
        + "".join(f"<span>{esc(x)}</span>" for x in goldfish_intro(size, commander=commander).split(" · "))
        + "</p>"
        "<section class='panel gf-head'>"
        + solo
        + extra_head
        # the game's facts line (static/goldfish.js fills it): balanced lines, the dots in the gaps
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
        # the card size every page with card pictures follows (theme.card_size_control, prefs.js),
        # at the end of the game buttons' row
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
.gf-intro .gf-deck{font-weight:700;color:var(--text);overflow-wrap:break-word}
.gf-solo{display:flex;flex-wrap:wrap;align-items:center;gap:.25rem .75rem;margin:0}
.gf-solo form.inline{display:contents} .gf-solo button{margin:0}
/* the line's words take the spare width of a shared line; buttons that wrap under them (Run test,
   Card models) share their own line edge to edge, none alone at its start (loop pass 1, P1.2) */
.gf-solo > span{flex:1000 1 auto;min-width:0}
.gf-solo :is(button,.btn){margin:0;flex:1 1 auto;justify-content:center}
.gf-solo .gf-acts{display:flex;flex-wrap:wrap;gap:.5rem;flex:1 1 auto}
.gf-solo .gf-acts:empty{display:none}
.gf-solo .gf-acts :is(button,.btn){flex:1 1 max-content}
.gf-status{font-weight:700;margin:.6rem 0 .25rem}
.gf-hint{margin:0 0 .5rem} .gf-hint:empty{display:none}
.gf-controls{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.gf-controls [hidden]{display:none}
.gf-controls button{margin:0}
.gf-size{margin-left:auto}
/* a phone: the game's buttons share their lines evenly instead of one a line (0.7.47 polish) */
@media (max-width:599.98px){.gf-controls > button{flex:1 1 auto}}
.gf-size .cardsize{display:flex;flex-direction:row;flex-wrap:wrap;align-items:center;gap:.25rem .5rem;
  margin:0}
.gf-size .cardsize .lbl{color:var(--text-muted)}
/* at 200% text the three buttons' 2.75rem minimum is wider than a folded Fold leaves the switch:
   let them shrink, down to 44px, instead of the switch cutting off L */
.gf-size .sizeseg{max-width:100%}
.gf-size .sizeseg button{flex:0 1 auto;min-width:min(2.75rem,44px)}
.gf-size .sizeseg button{min-width:var(--ctl)}
/* Card size ends the game buttons' row at its own width; where it has a line or a cell of its own
   (a phone, large text: static/feedback.js lays the row out in even lines) its switch fills it,
   as the results bars' do, rather than sit at the start of an empty line (loop pass 2, Q1) */
.gf-controls:is(.even-rows,.fill-lines) .gf-size .sizeseg{flex:1 1 auto}
.gf-controls:is(.even-rows,.fill-lines) .gf-size .sizeseg button{flex:1 1 0}
/* ... and where the switch keeps its own width (loop pass 4, A19), Card size takes the rest of its
   line, its label leading and the switch ending it, as a settings row's does, so neither sits alone
   beside an empty part */
.gf-controls .gf-size{flex:1 1 auto}
.gf-controls .gf-size .cardsize{justify-content:space-between}
/* each zone is a panel in the site's one look (.panel: the card edge, 1rem inside) */
.gf-zone{background:var(--surface);border:1px solid var(--card-border);border-radius:var(--radius-panel);
  padding:1rem;margin:0 0 1rem;min-width:0}
.gf-zone h2{margin:0 0 .5rem}
.gf-zone .gf-n{color:var(--text-muted);font-weight:400}
/* the cards wrap at every size: a grid of columns the card's width (--gw), never a sideways scroll */
/* a column grows to 1.7 times the card size's width at most (220 px at M), and the card fills it,
   so a card never sits centred in a wide cell with wide gaps around it (pass 4, item 15: two a
   row with wide gaps on a tablet at 200%) */
.gf-row{--gw:130px;display:grid;
  grid-template-columns:repeat(auto-fill,minmax(var(--gw),calc(var(--gw) * 1.1)));
  gap:.5rem;align-items:start;min-height:2rem}
html[data-card-size=s] .gf-row{--gw:92px} html[data-card-size=l] .gf-row{--gw:180px}
/* a row with a card shown without its picture: as wide as above at the usual text size, wider
   at large text (200%), so a long word in a card's name or type stays whole (0.7.47 join: "Reclamation"
   broke inside the word on an open Fold and a laptop) */
.gf-row:has(.ph){--gw:130px} html[data-card-size=s] .gf-row:has(.ph){--gw:92px}
html[data-card-size=l] .gf-row:has(.ph){--gw:180px}
.gf-row + .gf-row{margin-top:.75rem;padding-top:.75rem;border-top:1px dashed var(--border)}
.gf-empty{margin:0;padding:.5rem 0;grid-column:1 / -1}
.gf-piles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:0 1rem}
/* a card's cell: the card and its ⋮ (hidden at the small size, where the cell is a thumbnail) */
.gf-c{display:flex;flex-direction:column;align-items:center;gap:2px;min-width:0}
.gf-c .kebab{flex:none}
html[data-card-size=s] .gf-c .kebab{display:none}
.gf-card{position:relative;width:100%;aspect-ratio:63/88;height:auto;
  min-height:0;padding:0;border:1px solid var(--card-border);border-radius:4.5%/3.2%;
  background:var(--surface-2);color:var(--text);overflow:hidden;display:block;cursor:pointer;
  user-select:none;-webkit-touch-callout:none;transition:transform .15s}
.gf-card img{width:100%;height:100%;object-fit:cover;display:block}
/* a card without a picture keeps its words inside the card at every size and text size: a word
   wider than the card breaks rather than pushing the placeholder past the card (and, on the last
   card of a row at 344 px with 200% text, past the window) */
.gf-card .ph{display:flex;flex-direction:column;justify-content:space-between;min-height:100%;padding:.35rem;
  font-size:.78rem;text-align:left;line-height:1.2;min-width:0;max-width:100%;box-sizing:border-box}
.gf-card .ph .nm{min-width:0;overflow-wrap:break-word}
.gf-card .ph .ty{color:var(--text);min-width:0;overflow-wrap:break-word}
/* a placeholder tile (no picture) grows taller than the card's ratio when its words need it
   (200% text), instead of clipping them (final polish P-12) */
.gf-card:has(> .ph){min-height:auto;overflow:visible;display:flex;flex-direction:column}
.gf-card:has(> .ph) > .ph{flex:1 1 auto;align-self:stretch;width:100%}
.gf-card:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
/* a tapped permanent turns sideways inside its cell */
.gf-card.tapped{transform:rotate(90deg) scale(.72)}
.gf-card .tag{position:absolute;left:0;right:0;bottom:0;padding:.15rem .25rem;font-size:.75rem;
  font-weight:700;background:var(--orange);color:var(--on-orange);text-align:center}
.gf-card[aria-pressed=true]{outline:3px solid var(--orange-ctl);outline-offset:2px}
.gf-card[aria-pressed=true]:focus-visible{outline-color:var(--focus)}
@media (prefers-reduced-motion:reduce){.gf-card{transition:none}}
/* the guide: a numbered list without boxes; the step the game is at has an orange number and bold text */
.gf-guide[hidden],.gf-guide-show[hidden]{display:none}
.gf-guide-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:.5rem}
.gf-guide h2{margin:0}
.gf-steps{list-style:none;margin:.5rem 0 0;padding:0;display:grid;gap:.1rem 1.5rem;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,22rem),1fr))}
.gf-steps li{display:flex;gap:.6rem;align-items:flex-start;padding:.35rem 0;line-height:1.4}
.gf-steps .gf-step-n{flex:none;display:inline-flex;align-items:center;justify-content:center;width:1.6rem;
  height:1.6rem;border-radius:50%;background:var(--surface-2);color:var(--text);font-weight:900;font-size:.85rem}
.gf-steps li[aria-current=step]{font-weight:700}
.gf-steps li[aria-current=step] .gf-step-n{background:var(--orange);color:var(--on-orange)}
.gf-steps li.done{color:var(--text-muted)}
/* phones: only the step the game is at, so the hand stays near the top; seven cards a row at S,
   four at M, three at L */
.gf-guide-btns{display:flex;flex-wrap:wrap;gap:.4rem}
.gf-allsteps{display:none}
@media (max-width:600px){
  .gf-allsteps{display:inline-flex}
  .gf-steps:not(.all):has(li[aria-current=step]) li:not([aria-current=step]){display:none}
  .gf-row{gap:4px;grid-template-columns:repeat(4,minmax(0,1fr))}
  html[data-card-size=s] .gf-row{grid-template-columns:repeat(7,minmax(0,1fr))}
  html[data-card-size=l] .gf-row{grid-template-columns:repeat(3,minmax(0,1fr))}
  /* a row with a card shown without its picture: the same 7, 4 or 3 a row at the usual text size,
     fewer when the text is larger (200%), so the card's words keep whole syllables rather than two
     letters a line */
  .gf-row:has(.ph){grid-template-columns:repeat(auto-fill,minmax(calc((100% - 12px) / 4),1fr))}
  html[data-card-size=s] .gf-row:has(.ph){
    grid-template-columns:repeat(auto-fill,minmax(calc((100% - 24px) / 7),1fr))}
  html[data-card-size=l] .gf-row:has(.ph){
    grid-template-columns:repeat(auto-fill,minmax(calc((100% - 8px) / 3),1fr))}
  .gf-card .ph{padding:3px;font-size:.6rem}
  .gf-size{margin-left:0;flex-basis:100%}
  .gf-size .sizeseg{flex:1 1 auto} .gf-size .sizeseg button{flex:1 1 0}
}
"""

# The deck page's styles for the bracket display and the simulator: DECK_CSS ends with this, so
# these rules need no edit inside DECK_CSS.
DECK_CSS_C = ""


# -- deck list ------------------------------------------------------------------------------------

LIST_ORDERS = {"updated": "Updated at", "created": "Created at", "name": "Name", "format": "Deck format"}


def colour_bar_html(colors: dict[str, Any] | None) -> str:
    parts = {k: float(v) for k, v in (colors or {}).items() if k in WUBRG and v}
    return _bar(parts, label="Color identity") if parts else "<div class='cbar empty'></div>"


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
    """One deck tile: a link to the deck, and after it the tile's ⋮ (static/menus.js opens the
    deck's menu from it, a right-click, a press and hold or Shift+F10). ``own``: the member's own
    deck, whose menu has Rename, Move to folder, Delete deck and the rest. ``plain``:
    a precon tile, without the owner's picture and the deck tags (as deck search's tiles).
    ``tick``: My decks' Select tick box before the link (deck_bulk.py)."""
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
    line = (fmt or "Custom") + deck_card_bracket_text(d.get("bracket"))  # bracket_view.py
    # the deck's tags, when it has any (no "No deck tags" line: noise on a list that is the
    # member's own, 0.7.46 audit D-24); the owner's picture only on other people's decks
    tags = d.get("tags") or []
    pills = "".join(f"<span class='pill' title='{esc(t)}'>{esc(t)}</span>" for t in tags[:6])
    tags_html = f"<span class='tags'>{pills}</span>" if pills and not plain else ""
    initial = esc((d.get("name") or "?")[:1].upper())
    size = d.get("size")
    sub_bits = []
    if show_owner and d.get("owner"):
        sub_bits.append(f"by {d['owner']}")
    elif d.get("folder"):
        sub_bits.append(str(d["folder"]))
    if d.get("views") and show_owner:
        sub_bits.append(f"{d['views']:,} views")
    sub_text = " · ".join(sub_bits)
    when = ui.when(iso_ts(d.get("updated_at") or ""))  # the one list date (feedback.js keeps it current)
    sub_html = esc(sub_text) + (f"{' · ' if sub_text else ''}{when}" if when else "")
    return (
        f"<li class='deck{' selected' if selected else ''}'{data}>{check}<a href='/decks/{did}'>"
        f"<span class='thumb{' noart' if not art else ''}'{style}><span class='ini'>{initial}</span>"
        + (f"<span class='views'>{plural(size, 'card')}</span>" if size else "")
        + colour_bar_html(d.get("colors"))
        + "</span>"
        f"<span class='info{' plain' if plain else ''}'>"
        + (avatar_html(d.get("owner") or "", "sm") if show_owner and not plain else "")
        + f"<span class='text'><span class='name' title='{esc(name)}'>{esc(name)}</span>"
        f"<span class='fmt' title='{esc(line)}'>{esc(line)}</span>"
        f"<span class='sub' title='{esc(sub_text)}'>{sub_html}</span>"
        "</span></span>"
        f"{tags_html}</a>{kebab}</li>"
    )


def covers_for(
    decks: list[dict[str, Any]], stored: dict[str, dict[str, Any]] | None = None
) -> dict[str, dict[str, Any]]:
    """Cover art per deck id for a listing: the cover chosen on Archidekt (its ``featured`` art, a
    Scryfall id) wins over the card the gateway remembered from the deck page."""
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
    """The deck tiles. ``own``: the member's own decks (My decks, Home), whose tiles' menus carry
    the owner's actions; a listing of other members' decks leaves it off. ``plain``: precon tiles
    (no owner picture, no tags). ``tick``: My decks' Select tick boxes."""
    if not decks:
        if folder:
            return (
                f"<div class='panel'><p>No decks in the folder “{esc(folder)}”"
                + (f" matching “{esc(q)}”" if q else "")
                + ".</p>"
                + f"<div class='ui-actions center'>{ui.button_link('Show every folder', '/decks')}</div>"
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


# Archidekt's deck list came back with entries whose owner couldn't be read, so they were
# left out. Shown like the gateway's other "couldn't load" answers (busy.busy_body): the reason in
# a panel and a Try again button that loads the page again with reread=1, which reads the list
# again (a list like this is otherwise kept for a minute: decks.DECK_LIST_PARTIAL).
DECKS_UNREADABLE = "Your deck list couldn't be read from Archidekt. Try again."
DECKS_PARTLY_UNREADABLE = (
    "Part of your deck list couldn't be read from Archidekt, so some decks may be missing here. Try again."
)


def decks_unreadable_text(*, some_shown: bool) -> str:
    """The words of the notice that the deck list couldn't be read: none of the list read, or only
    part of it."""
    return DECKS_PARTLY_UNREADABLE if some_shown else DECKS_UNREADABLE


REREAD_KEEPS = ("q", "order", "view", "folder")  # the deck list's own query, kept by Try again


def reread_href(path: str, query: Any = ()) -> str:
    """Where Try again on the notice that the deck list couldn't be read goes: ``path`` with the
    list's own query (REREAD_KEEPS, from ``query``) and ``reread=1``. The page reads the list again
    and sends the browser back to the address without ``reread``."""
    kept = [(k, v) for k, v in dict(query).items() if k in REREAD_KEEPS and v]
    return f"{path}?{urlencode([*kept, ('reread', '1')])}"


def decks_unreadable_html(*, some_shown: bool, panel: bool = True, again: str = "") -> str:
    """The notice over (or instead of) the deck list when entries couldn't be read;
    ``panel=False`` for a notice inside a panel already (the home page's My decks). ``again``:
    the Try again link (``reread_href``); empty loads the same address again."""
    text = decks_unreadable_text(some_shown=some_shown)
    return (
        f"<div class='{'panel ' if panel else ''}decks-unreadable' role='alert'><p>{esc(text)}</p>"
        f"<div class='actions'><a class='btn btn-primary' href='{esc(again)}'>Try again</a></div></div>"
    )


def deck_list_held_text(read_at: float, *, now: float | None = None) -> str:
    """What My decks and Home say over a deck list shown as last read (DeckService.last_deck_list)."""
    seconds = max(0, int((time.time() if now is None else now) - read_at))
    # spelled out in a sentence (waiting_strip._age's "min" and "h" are for list columns)
    n, unit = (max(1, seconds // 60), "minute") if seconds < 3600 else (seconds // 3600, "hour")
    age = f"{n} {unit}{'' if n == 1 else 's'}"
    return f"Your deck list can't be read from Archidekt right now; this is how it was {age} ago."


def deck_list_held_html(read_at: float) -> str:
    """The one notice line over a deck list shown as last read."""
    return f"<p class='notice warn' role='status'>{esc(deck_list_held_text(read_at))}</p>"


def _age_words(read_at: float, now: float | None = None) -> str:
    seconds = max(0, int((time.time() if now is None else now) - read_at))
    n, unit = (max(1, seconds // 60), "minute") if seconds < 3600 else (seconds // 3600, "hour")
    return f"{n} {unit}{'' if n == 1 else 's'}"


def deck_held_text(read_at: float, why: str, *, now: float | None = None) -> str:
    """What the deck page says over a deck shown as last read because Archidekt can't be asked
    (DeckService.page_deck_view's ``held_at``); ``why`` is the busy page's title for the refusal."""
    return (
        f"{why.rstrip('.')}, so this is the deck as it was read {_age_words(read_at, now)} ago. "
        "Changes are off until Archidekt can be asked again."
    )


def deck_held_html(read_at: float, why: str, url: str) -> str:
    """The deck page's strip over a held copy, with Try again (a fresh read of the page)."""
    return (
        f"<p class='notice warn held' role='status'>{esc(deck_held_text(read_at, why))} "
        f"<a class='btn' href='{esc(url)}'>Try again</a></p>"
    )


def deck_check_html(deck_id: str, read_at: float | None, *, reload: bool) -> str:
    """A deck shown as last read while it is read again (DeckService.page_deck_view's
    ``checking``): static/feedback.js asks /decks/{id}/check what that read found. On a Reload
    the strip says so and the page is loaded again when the deck changed; on another view it stays
    hidden unless the deck changed or Archidekt could not be asked."""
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
    """The strip while an apply on the deck runs (DeckService.deck_saving), after a reload too:
    static/deck.js asks /decks/{id}/busy now and then and loads the page again once it ends, so
    the rows show what Archidekt took (0.7.46 audit D-06)."""
    what = "1 change" if changes == 1 else f"{changes} changes"
    return (
        f"<p class='notice saving' role='status' data-busy='/decks/{esc(deck_id)}/busy'>"
        f"{SPINNER} Saving {what}…</p>"
    )


def deck_count_text(total: int | None, *, pending: bool = False, in_folders: int = 0) -> str:
    """The count in the deck list's results bar ("5 decks · 2 in folders": every deck, as Home
    counts them, and how many sit in folders at this level: polish C5); blank while the list is
    being read."""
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
    """The filter panel over the deck list (searchpanel.py, the panel the search pages share):
    the name box, Colors and Format
    (static/decks.js filters the list as they change), and the
    results bar with the count, Sort by and its direction, Grid or List, the card size and Clear
    filters. ``folder``: the open folder's id ("" at the top level), kept so the sort and the view
    stay in that folder (a name, colour or format filter searches every folder). ``show``: the
    switch over the page, "" for My decks or "packages" (static/decks.js tells the member's card
    packages apart after the list is drawn, from the Packages page's own listing, so the deck
    list's cold load stays one Archidekt listing); it rides in the form so a filter keeps it.
    ``pending``: the list is still being read (no count yet; decks.js fills it). ``total`` None:
    the list couldn't be read, so no count. ``count_extra``: markup after the count (My decks'
    Select button)."""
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
                # a link from before the drop-down sent slugs may carry the format's name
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
/* deck banner (cardBanner / deckHeaderInfo) */
.banner{position:relative;margin:0 calc(-1 * var(--gutter)) 1rem;color:#fff;isolation:isolate;z-index:2}
/* the banner meets the top bar at every width (the 0.7.46 Fold mockup): it takes back the page's
   top padding (on a phone too: a 14 px band of the page's colour sat above it, confirmation P-16) */
.banner{margin-top:calc(-1 * var(--main-top,1rem))}
/* the toolbar below is positioned too; while a banner menu is open the banner must win */
.banner:has(details[open]){z-index:6}
/* no featured art: no empty grey band on phones */
@media (max-width:600px){ .banner.noart .strip{height:0} }
/* the blurred art sits on a pseudo-element clipped to the banner, so the banner itself can stay
   overflow:visible and its More menu is never cut off */
.banner::before{content:'';position:absolute;inset:0;z-index:-1;background:var(--surface-2) var(--art,
  none) center 30%/cover no-repeat;
  border-radius:0;overflow:hidden}
.banner .shade{background:linear-gradient(112deg,var(--banner-a),var(--banner-a) 25%,var(--banner-b) 76%,
  var(--banner-a));backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);padding:1rem}
.banner .controls details.dd .menu{z-index:40}
.banner .content{display:flex;justify-content:space-between;gap:1rem;max-width:2300px;margin:0 auto}
.banner .info{min-width:0;flex:1}
.banner h1.deckname{display:flex;align-items:center;gap:.5rem;margin:0 0 .5rem;font-size:min(2rem,5vw);
  font-weight:700;color:#fff;overflow-wrap:break-word;line-height:1.2}
.banner h1.deckname > span{min-width:0}
/* the banner's grey text: #d6d6d6 reads at 4.5:1 over the whole shade (theme.py --banner-a/b)
   in both themes; the list date in the first row takes this colour, not its muted grey */
.banner .privacy{color:#d6d6d6;display:inline-flex}
.banner .row{display:flex;flex-wrap:wrap;column-gap:1rem;row-gap:.2rem;font-size:1.143rem;color:#d6d6d6;
  margin:.15rem 0;align-items:center}
.banner .row b.orange{color:#ffa94d;font-weight:700}  /* 4.5:1 on the banner's grey (audit D14) */
.banner .row > .cost[hidden]{display:none}
/* muted words on the banner ("unknown" for a price nobody knows): the page's muted grey is 1.5:1
   on the shade in the light theme (polish R2), so the banner's white at reduced opacity, which
   follows the shade and keeps 4.5:1 across the whole gradient as the row's #d6d6d6 does */
.banner .row .muted{color:rgba(255,255,255,.72)}
.banner .row .ui-when{color:inherit;font-size:inherit}  /* the list date's muted grey: faint here */
.banner .legal{display:inline-flex;align-items:center;gap:.3rem}
.banner .legal.ok svg{color:#1ebb6c} .banner .legal.bad svg{color:#f21b3f}
.banner .tags{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin-top:1rem;color:#d6d6d6}
.banner .tags .pill{background:var(--toolbar-bg);color:var(--toolbar-text)}
.banner .notags{opacity:.8}
.banner .controls{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:.5rem;
  margin-top:1rem}
.banner .controls .primary{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center}
.banner .controls .btn,.banner .controls button{margin:0}
.banner .controls form.inline{display:contents}
.cardlink{background:none;border:0;padding:0;margin:0;color:var(--link);cursor:pointer;font:inherit;text-align:left}
.cardlink:hover{text-decoration:underline}
h3 .count{font-weight:400;color:var(--text-muted);font-size:.9rem}
.deltatable{border-collapse:collapse}
.deltatable th{text-align:left;font-weight:500;padding:.3rem 1rem .3rem 0}
.deltatable td{text-align:right;font-variant-numeric:tabular-nums}
.banner .social{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.9rem}
/* the buttons share every line they take, so a wrapped one is never left alone (C4 of the 0.7.48
   round 2: Proposals or Comments alone on the Fold) */
.banner .social > *{flex:1 1 auto}
/* a phone: two to a row, each with its icon and its word (an icon alone did not say which was
   which; 0.7.48 review), one to a row when large text leaves no room for two words side by side;
   a confirmation (social.js) takes the row under them. A button the confirmation stands in for is
   hidden and the others share the row (a grid's columns did not: with the confirmation across them
   the buttons fell on top of each other) */
@media (max-width:599.98px){
  /* the buttons share each line, whole; a line's buttons grow to fill it, so the last one never
     sits alone beside empty room (C4 of the 0.7.48 round 2: Proposals alone on a third row) */
  .banner .social{display:flex;flex-wrap:wrap;gap:.4rem;
    margin:0;flex:1 1 auto;order:5;align-items:stretch;min-width:0}
  .banner .social > *{flex:1 1 8.5rem;min-width:0}
  /* a button of one fixed word (Comments, Like) keeps it whole: a line that cannot hold it moves
     it to the next line (pass-4 answer Q3: no "…"; it broke as "Comment / s" at 412 px); only
     Follow and the owner's name, which can be longer than any line, may break inside */
  .banner .social > .soc:not([data-social=follow]){min-width:min-content}
  .banner .social .soc{justify-content:center;min-width:0;padding:0 .6rem;gap:.35rem}
  /* a long word (Follow and the owner's name) ends in "…" rather than breaking mid-word; the
     button's title has it whole */
  .banner .social .soc > span:not(.nb){overflow-wrap:break-word;min-width:0}
  .banner .social .soc svg{flex:none}
  /* the count stands alone beside the heart here: its box is trimmed to the digit's cap height, so
     centring the box centres the ink (a digit's ink sits above its line box's centre: polish B1) */
  .banner .social .soc .n{text-box:trim-both cap alphabetic}
  .banner .social .confirm{flex:1 1 100%;grid-column:1 / -1} }
/* Like, Bookmark, Follow, Comments and Proposals are standard buttons, as Clone deck, Test and play
   and More beside them (UI-STANDARD Buttons; loop pass 4 A16: they were dark round pills, a second
   look); a chosen one (liked, bookmarked) is filled orange */
.banner .social .soc{display:inline-flex;align-items:center;justify-content:center;gap:.4rem;
  min-height:var(--ctl);height:auto;padding:0 1rem;border-radius:var(--radius);
  border:1px solid var(--control-border);background:var(--surface);color:var(--text);
  font-weight:700;font-size:1rem;text-decoration:none;cursor:pointer;margin:0;line-height:1.2}
.banner .social .soc:hover,.banner .social .soc:focus-visible{background:var(--surface-2);color:var(--text)}
/* dark text on orange (white on Archidekt's orange is 2.4:1) */
.banner .social .soc.on{background:var(--orange);border-color:var(--orange);color:var(--on-orange)}
.banner .social .soc.on:hover{color:var(--on-orange);filter:brightness(1.08)}
.banner .social .soc svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em)}
.banner .social .soc[disabled]{opacity:.6;cursor:progress}
.banner .social .soc[hidden]{display:none}
.banner .social .confirm{display:inline-flex;align-items:center;flex-wrap:wrap;gap:.4rem;background:#fff;
  color:#111;border-radius:17px;padding:.25rem .35rem .25rem .85rem;min-height:34px;max-width:100%;
  font-size:.9rem;font-weight:700;box-sizing:border-box}
.banner .social .confirm button{margin:0;height:26px;padding:0 .7rem;border-radius:13px;font-size:.85rem}
.banner .social .note{flex-basis:100%;grid-column:1 / -1;color:#ffd9b3;font-size:.9rem}
.banner .social .note a{color:#fff}
.comments .panel-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;
  gap:0 1rem}
.comments .panel-head [data-count]:empty{display:none}
.comments .panel-head h2 .cn{font-size:.65em;font-weight:600;color:var(--text-muted);white-space:nowrap}
.comments .panel-head h2{margin:0}
/* one-word headings can't wrap whole: with large text on a narrow phone they stop growing at 8% of the
   screen width (min(), so 100% text and wider screens are unchanged); a longer word still breaks */
.panel.description > h2,.comments .panel-head h2{min-width:0;overflow-wrap:break-word}
/* the View as / Group by / Sort by boxes on a phone without scripts: one a row (the longest choice
   used to push the page 39 px wide) */
/* a phone: two a row (each box at least half the row, so never three), one a row on the
   narrowest phones and when large text makes a box wider than half the row */
@media (max-width:599.98px){ .toolbar form.views{
    grid-template-columns:repeat(auto-fit,minmax(min(100%,max(7.5rem,calc(50% - .5rem))),1fr))}
  .toolbar form.views > .field{grid-column:auto!important;grid-row:auto!important}
  @container (max-width:18em){ .toolbar form.views{grid-template-columns:minmax(0,1fr)} } }
.toolbar form.views .field,.toolbar form.views .sel,.toolbar form.views select{min-width:0}
.comments .thread{margin:.75rem 0 1rem}
.comments .cmt{border-top:1px solid var(--border);padding:.6rem 0 .4rem}
.comments .cmt .who{display:flex;gap:.5rem;align-items:center;font-size:.85rem;color:var(--text-muted);
  min-height:var(--ctl)}
.comments .cmt .who b{color:var(--text)}
/* the comment's ⋮ (social.js): at the row's right edge, 44 px, here and on the forum's thread page */
.comments .cmt .who .kebab{display:inline-flex;align-items:center;justify-content:center;
  width:var(--ctl-icon);
  height:var(--ctl);margin:-8px 0 -8px auto;padding:0;border:0;background:transparent;border-radius:50%;
  color:var(--text-muted);cursor:pointer}
.comments .cmt .who .kebab:hover,.comments .cmt .who .kebab:focus-visible{background:var(--surface-2);
  color:var(--text)}
.comments .cmt .who .kebab svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em);fill:currentColor;
  stroke:currentColor}
.comments .cmt p{margin:.3rem 0;white-space:pre-wrap;overflow-wrap:break-word}
.comments .cmt .replies{margin-left:1rem;border-left:2px solid var(--border);padding-left:.75rem}
.comments .cmt .acts .del{color:var(--danger-text)}
.comments .cmt form.editcomment{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.3rem 0}
.comments .cmt form.editcomment textarea{flex:1 1 100%;min-height:4rem}
.comments .cmt .confirmbar{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.3rem 0}
.comments .cmt .acts button{margin:0;height:28px;padding:0 .6rem;font-size:.8rem}
.comments .cmt .acts{display:flex;flex-wrap:wrap;gap:.25rem;align-items:center}
/* the footer's points: a ▲ button that votes (and takes the vote back) on someone else's comment,
   plain words on your own (social.js) */
.comments .cmt .acts .pts{font-size:.85rem;color:var(--text-muted);padding:0 .3rem}
.comments .cmt .acts button.vote{display:inline-flex;align-items:center;gap:.3rem;
  font-variant-numeric:tabular-nums}
.comments .cmt .acts button.vote svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em)}
.comments .cmt .acts button.vote[aria-pressed=true]{color:var(--orange-text);font-weight:700}
  .comments .cmt .acts button{min-height:var(--ctl);height:auto;padding:0 .75rem}
.comments .cmt .acts .confirm{display:inline-flex;flex-wrap:wrap;gap:.4rem;align-items:center;min-width:0;
  font-size:.85rem}
.comments .cmt .acts .confirm > span{min-width:0;overflow-wrap:break-word}
.comments .cmt .acts .notice{flex-basis:100%;margin:.25rem 0 0}
.comments form.newcomment{display:flex;flex-direction:column;gap:.5rem}
.comments form.newcomment textarea{width:100%;resize:vertical;min-height:4.5rem}
/* Post comment at the form's right, as a form's Save (owner's pass-4 answer Q14; loop pass 5, P29/P32) */
.comments form.newcomment > button{align-self:flex-end;margin:0}
.comments form.newcomment .replyto{display:flex;gap:.5rem;align-items:center;font-size:.9rem}
.comments form.newcomment .replyto button{margin:0;height:26px;padding:0 .6rem;font-size:.8rem}
.comments .confirmbar{display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;padding:.5rem .75rem;
  background:var(--surface-2);border-radius:var(--radius)}
.comments .confirmbar button{margin:0}
.comments .notice button{margin:0 0 0 .5rem;min-height:30px;padding:0 .7rem;font-size:.9rem}
.banner .owner{display:flex;flex-direction:column;align-items:center;gap:.35rem;color:#fff;
  text-decoration:none;font-weight:700;max-width:160px;flex:none;order:1}
.banner .owner:hover{color:var(--orange)}
/* from 600 px the owner's picture and name float at the right: the title and facts wrap beside it,
   and the rows of buttons under them take the banner's whole width once they are past it, not a
   column beside an empty one (loop pass 5, P32: Clone deck, Test and play, More each alone on a
   line at 200% on the Fold, the owner's column empty beside them) */
@media (min-width:600px){ .banner .content{display:flow-root}
  .banner .owner{float:right;margin:0 0 .5rem 1rem}
  .banner .info{min-width:0} }
.banner .strip{display:none}
.banner .owner .uname{overflow-wrap:break-word;min-width:0;max-width:160px}
/* initials in the page's text colour on surface-3: 6.5:1 light, 6.8:1 dark (white was 1.8:1 in light) */
.avatar{display:inline-flex;align-items:center;justify-content:center;border-radius:50%;
  background:var(--surface-3);color:var(--text);font-weight:900;border:1px solid var(--border);flex:none}
.banner .avatar{background:#3a3a3a;color:#fff;border-color:rgba(255,255,255,.4)}
.avatar.lg{width:2.55em;height:2.55em;font-size:1.4rem} .avatar.sm{width:2.6em;height:2.6em;font-size:1.1rem}
.avatar.xl{width:2.86em;height:2.86em;font-size:2rem}
/* the wide banner: no thumbnail, the long labels, the three fact rows as they were */
.banner .thumb,.banner .sm{display:none}
.banner .top,.banner .titles,.banner .rows{display:contents}
/* a phone (mockup screen 5): a slim header. A 64 px art thumbnail beside the name and one
   wrapping line of facts (the short labels), the owner's name in it; Edit / Clone / Test / More
   as four equal buttons; the social chips on one row with the deck's tags at its end. The cards
   start at about 300 px instead of 1100. */
@media (max-width:599.98px){
  .banner{margin-bottom:.5rem}
  .banner .shade{padding:0}
  .banner .content{flex-direction:column;gap:0}
  .banner .strip,.banner .owner{display:none}
  .banner .info{padding:.65rem .75rem .6rem;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem .6rem}
  .banner .top{display:flex;gap:.7rem;align-items:flex-start;flex-basis:100%;min-width:0;max-width:100%}
  .banner .thumb{display:block;width:64px;height:64px;border-radius:8px;object-fit:cover;flex:none;
    background:var(--surface-2);border:1px solid rgba(255,255,255,.25)}
  .banner .titles{display:block;min-width:0;flex:1 1 auto}
  .banner h1.deckname{font-size:min(1.357rem,6vw);margin:0 0 .15rem;line-height:1.25}
  /* the facts flow as one wrapping text (inline rows, each part spaced by a margin), so 200% text
     wraps rather than widens the page; each row keeps a box of its own (the contrast checks) */
  .banner .rows{display:block;font-size:.929rem;color:#d6d6d6;line-height:1.5;min-width:0}
  .banner .rows .row{display:inline;margin:0}
  /* each part its own inline block: a line can break between parts that the markup does not
     separate with a space */
  .banner .rows .row > :not(.lg):not(.legal){display:inline-block;margin-right:.6rem}
  .banner .rows .row > .legal{margin-right:.6rem}
  .banner .rows .fmt,.banner .rows .owner-sm{font-weight:700;color:#fff}
  /* an owner's name can be one long word (Archidekt allows 64 letters): it breaks inside the
     line rather than widen the page */
  .banner .rows .owner-sm{text-decoration:none;max-width:100%;overflow-wrap:break-word}
  /* a 44 px tap target on the facts line without a taller line: the padding makes the box, the
     negative margins keep the line box as it is (review 2, L8) */
  .banner .rows .owner-sm{padding:10px 0;margin-top:-10px;margin-bottom:-10px;min-width:var(--ctl)}
  .banner .rows .owner-sm:hover,.banner .rows .owner-sm:focus-visible{color:var(--orange);
    text-decoration:underline}
  .banner .lg{display:none} .banner .sm{display:inline}
  .banner .tags{margin:0 0 0 auto;order:6;font-size:.929rem}
  .banner .controls{flex-basis:100%;margin:0;order:4}
  /* Clone deck, Test and play and More: the same words as on every screen (C5 of the 0.7.48
     round 2), one row while they fit whole, each growing to share it; with large text whole
     buttons wrap and a line's buttons fill it, never one alone beside empty room (C4) */
  .banner .controls .primary{display:flex;flex-wrap:wrap;width:100%;gap:.4rem}
  .banner .controls .primary .btn,.banner .controls .primary button,.banner .controls details.dd{width:100%;
    min-width:0}
  /* each piece as wide as its words, growing to share its line: a piece given the line's whole
     width (width:100%) took a line of its own, three rows on a 360 px phone */
  .banner .controls .primary > :is(.btn,button,details.dd,form){flex:1 1 auto;width:auto;min-width:0}
  .banner .controls .primary .btn,.banner .controls .primary button{padding-left:.6rem;padding-right:.6rem;
    white-space:nowrap;text-align:center;min-height:var(--ctl);gap:.3rem;justify-content:center}
  .banner .controls .primary form.inline{display:contents}
  .banner .controls details.dd > summary.btn{width:100%}
  .banner .social-off{flex-basis:100%;margin:0;order:7}
}

/* toolbar panel (filterBar) */
.toolbar{padding:.5rem 1rem 1rem;position:relative;z-index:1}
.toolbar .controls{display:grid;grid-template-columns:minmax(0,1fr);gap:1rem;align-items:end}
/* One layout whatever the view: the add row on top, the view's boxes in the row under it, sharing
   it and wrapping whole boxes. The picture views' Card size is one box more in the same row, so
   switching View as to a picture view no longer moves the add row or the boxes onto other rows
   (0.7.48 round 2: at 1280 px the toolbar went from one row to two) */
/* a deck that is not the member's own has no Quick add, so the view controls take the whole row:
   the first child, not the only one, because static/deck.js adds the phone's View and More
   buttons after the form (with :only-child the form sat in the 1.2fr column at 1280 px and at
   200% text Group by, Sort by and the filter ran over each other; final polish item 3) */
.toolbar .controls > form.views:first-child{grid-column:1 / -1}
.toolbar form.quick{margin:0} .toolbar .quickrow{display:flex;gap:.5rem}
.toolbar .quickrow input{min-width:0;flex:1}
.toolbar .quickrow button{margin:0;flex:none}
.toolbar .quickrow{flex-wrap:wrap} .toolbar .quickrow input{flex:1 1 10rem}
/* suggest.js wraps the box in span.suggest: that span is the row's growing part, the box fills it */
.toolbar .quickrow > .suggest{flex:1 1 10rem;min-width:min(10rem,100%)}
.toolbar .quickrow > .suggest > input{width:100%}
.toolbar .quickrow .addways{margin:0;flex:none;white-space:nowrap}
/* Select cards, Undo and Redo ride on the add row (static/deck.js). The name box takes nearly all
   the spare width of a shared row; buttons that wrap under it share their own line from edge to
   edge, so none is left alone at its start (loop pass 1, P1.2) */
.toolbar .quickrow > :is(.suggest,input){flex-grow:1000}
.toolbar .quickrow > :is(.addways,.pickstart){flex:1 0 auto;justify-content:center;margin:0;
  white-space:nowrap}
.toolbar .quickrow > .histtools{flex:1 0 auto;display:inline-flex;gap:.5rem}
.toolbar .quickrow > .histtools > button{flex:1 0 auto;margin:0;justify-content:center}
.toolbar .quickrow > .histtools:not(:has(> :not([hidden]))){display:none}
.bulkbar:not(.on):not(:has(> .pickstart)):not(:has(> .status:not(:empty))){display:none}
@media (max-width:599.98px){ .toolbar .quickrow > :is(.pickstart,.histtools){display:none} }
/* Add a card here: the category chip in front of the name box, which the next adds start in */
/* (its name, not the chip, is capped: a chip that wraps onto a line of its own, a phone or large
   text, fills that line rather than sit alone at its start; loop pass 1, P1.2) */
.toolbar .quickrow .addto{flex:1 0 auto;max-width:100%;min-height:var(--ctl);margin:0;justify-content:center}
.toolbar .quickrow .addto .t{overflow-wrap:break-word;min-width:0;max-width:12rem}
.toolbar form.quick.looking input{cursor:progress}
/* View as, Group by and Sort by share the first row in thirds; the filter takes the next row, and in
   a picture view Card size ends that row in the last third, so both views have the same rows */
.toolbar .views{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:end;gap:.5rem 1rem;
  margin:0}
.toolbar .views > .field{margin:0;min-width:0}
.toolbar .views > .field.filter{grid-column:1 / -1;grid-row:2}
.toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1 / 3}
.toolbar .views > .field.cardsize{grid-column:3;grid-row:2}
.toolbar .views > .field.cardsize .sizeseg{width:100%}
.toolbar .views > .field.cardsize .sizeseg button{flex:1 1 0}
.toolbar .views .hint{margin:0;color:var(--text-muted);font-size:.9rem;align-self:center}
/* a wide toolbar: every box on one row under the add row. View as, Group by and Sort by take a
   share of the row's own width each, so they keep their place and width whichever view is chosen
   (pass 1, P2.4); the filter takes the room left, and Card size, in the views that have it, ends
   the row at its own width (UI-STD Switches). Loop pass 2, Q2: the filter's and Card size's
   second-row rules above outweighed a plain grid-row:1 here, which left a hole in row 1 */
@container (min-width:62em){
  .toolbar .views{grid-template-columns:repeat(3,minmax(0,18%)) minmax(0,1fr) auto}
  .toolbar .views > .field,.toolbar .views > .field:is(.filter,.cardsize){grid-row:1}
  .toolbar .views > .field.filter{grid-column:4 / 6}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:4}
  .toolbar .views > .field.cardsize{grid-column:5}
  .toolbar .views > .field.cardsize .sizeseg{width:auto} }
/* one select a row where three do not fit their words (a narrow window at large text); the filter
   and Card size still share the last row, so both views keep the same rows there too. Up to 31em
   once the bar is wider than a phone's (400 px): the open Fold at 200% text beside the rail (28em)
   cut "Categories" to its first letters three a row (loop pass 1 neighbour run) */
@container (max-width:26em) or ((max-width:31em) and (min-width:400px)){
  .toolbar .views{grid-template-columns:minmax(0,1fr) auto;column-gap:.5rem}
  .toolbar .views > .field{grid-column:1 / -1}
  .toolbar .views > .field.filter{grid-column:1 / -1;grid-row:4}
  .toolbar .views:has(> .field.cardsize) > .field.filter{grid-column:1}
  .toolbar .views > .field.cardsize{grid-column:2;grid-row:4}
  /* S, M and L take one letter's room each, so the filter beside them keeps room for its words
     (loop pass 1: "Find" squeezed to nothing at 200% text on an open Fold) */
  .toolbar .views > .field.cardsize .sizeseg{width:auto}
  .toolbar .views > .field.cardsize .sizeseg button{flex:none;padding-inline:0;min-width:max(44px,1.6em)} }
/* a phone (mockup screen 5): one row, Quick add with its +, View and ⋮. View opens a sheet with
   Layout, Group by, Sort by, Filter and Select cards (deck.js); ⋮ holds the ways to add, Undo and
   Redo. The server's View as / Group by / Sort by form and the More ways to add button stay for
   wider screens and for a page without scripts. */
.toolbar .viewbtn,.toolbar .toolmore{display:none}
/* View and its ⋮ (deck.js .vgrp): one piece of the phone's row, so they wrap together and fill
   their line; outside the phone layout the group is not a box at all */
.toolbar .vgrp{display:contents}
@media (max-width:599.98px){
  .toolbar.compact{padding:.5rem .75rem}
  .toolbar.compact .controls{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem}
  /* the row's spare width goes to the text field (its placeholder reads whole), not to View,
     which keeps its own width; under 360 px the field has the first row to itself and View fills
     the next one beside ⋮ */
  .toolbar.compact form.quick{flex:1 1 9rem;min-width:0;margin:0}
  /* the label is for a screen reader here (shown, it set the field's row apart from View and ⋮);
     a + at the field's start says it adds (a mid grey: 3:1 or more on both themes' fields; a
     file of the gateway's own, as the page's img-src allows no data: picture) */
  .toolbar.compact form.quick > label{position:absolute;width:1px;height:1px;overflow:hidden;
    clip:rect(0 0 0 0)}
  .toolbar.compact #quick{padding-left:32px;background-repeat:no-repeat;background-position:10px center;
    background-size:16px 16px;background-image:url(/static/plus.svg)}
  .toolbar.compact .quickrow{flex-wrap:nowrap}
  /* Add a card here's chip on a phone: the form takes the row and the box wraps under the chip
     when both don't fit, so the box keeps room to type in */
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
  .toolbar.compact .controls > .viewbtn:first-child{flex:1 1 auto;justify-content:center}
  .toolbar.compact .toolmore{display:inline-flex;flex:0 0 auto;margin:0;width:var(--ctl);min-width:var(--ctl);
    min-height:var(--ctl);padding:0;justify-content:center}
  .toolbar.compact .vgrp{display:inline-flex;flex-wrap:wrap;gap:.5rem;flex:1 1 auto;min-width:0;
    max-width:100%}
  .toolbar.compact .vgrp > .viewbtn{flex:1000 1 auto;
    justify-content:center}
  .toolbar.compact .vgrp > .toolmore{flex:1 0 auto}
  /* the select bar shows while cards are being selected (the View sheet's switch) */
  .bulkbar:not(.on){display:none}
  /* the one "hold a card to move it" line, at the top (deck.js), instead of one under every category */
  .movehint{margin:-.25rem 0 .4rem;font-size:.85rem;color:var(--text-muted)}
  .deckview[data-drop][data-hint-top] .stackhead .meta::after{content:none}
}
/* the View sheet's rows */
.viewsheet .vrow{display:flex;align-items:center;justify-content:space-between;gap:.75rem;min-height:52px;
  border-top:1px solid var(--border-soft)}
.viewsheet .vrow:first-child{border-top:0}
.viewsheet .vrow > label,.viewsheet .vrow > .lbl{font-weight:600;flex:0 0 auto}
.viewsheet .vrow select,.viewsheet .vrow input[type=search]{width:auto;max-width:58%;min-width:0;margin:0;
  min-height:var(--ctl)}
.viewsheet .vrow .sizeseg{margin:0}
/* the sheet is for a phone: its size buttons are as tall as its selects (44 px), mouse or touch */
.viewsheet .vrow .sizeseg button{min-height:var(--ctl);min-width:var(--ctl)}
.viewsheet .vrow .switch{margin:0}
/* with the card size switch (0.7.29) next to View as: it takes only its own width. Above 1200 px the
   boxes share one row while they fit and wrap onto the next row when large text makes them wider
   (one grid row let Group by and Sort by run over each other at 200% text) */
/* (the box's leading icon is the site's .sel, theme.py: its padding grows with the icon; loop pass 1,
   P4.3 removed this page's own fixed 20 px copy) */
.field .search{margin:0}
.toolbar .apply{margin-top:.5rem}
.toolbar{container-type:inline-size}
@media (max-width:600px){ .toolbar{padding:.5rem .75rem .75rem}
  .toolbar .quickrow .addways{flex:1 1 100%;justify-content:center;min-width:0;white-space:normal;
    text-align:center;height:auto;min-height:var(--ctl)} }

/* Add a card's preview (deck.js openPreview, in the shared box): the picture beside what to add;
   on a phone, or at large text, the picture shrinks above the fields */
.addpreview{display:grid;grid-template-columns:minmax(0,15rem) minmax(0,1fr);gap:1rem;align-items:start}
/* the card's shape while the picture loads (or when it can't): the frame never collapses */
.addpreview .appic img{display:block;width:100%;height:auto;aspect-ratio:63 / 88;object-fit:cover;
  border-radius:4.75% / 3.5%;background:var(--surface-2)}
/* a picture that fails (feedback.js swaps in its name tile): the tile keeps the card's shape */
.addpreview .appic .img-fallback{width:100%;height:auto;aspect-ratio:63 / 88;border-radius:4.75% / 3.5%}
.addpreview .apph{aspect-ratio:63 / 88;display:flex;align-items:center;justify-content:center;padding:1rem;
  text-align:center;border:1px dashed var(--border);border-radius:.75rem;color:var(--text-muted)}
.addpreview .aphead{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem .6rem;margin:0 0 .5rem;
  font-weight:600}
.addpreview .aptext{margin:0 0 .75rem;white-space:pre-line;overflow-wrap:break-word}
.addpreview .aphave{margin:0 0 .75rem}
.addpreview .apfields{display:grid;gap:.6rem}
.addpreview .afrow{display:grid;grid-template-columns:minmax(6rem,auto) minmax(0,1fr);gap:.25rem .75rem;
  align-items:center}
.addpreview .afrow > label{font-weight:600}
.addpreview .afctl{min-width:0}
.addpreview .afctl > .sel,.addpreview .afctl select{width:100%;margin:0}
.addpreview .apstep{display:inline-flex;align-items:center;gap:.5rem}
.addpreview .apstep .btn{width:var(--ctl);min-width:var(--ctl);min-height:var(--ctl);padding:0;
  justify-content:center;margin:0}
.addpreview .apstep .n{min-width:2ch;text-align:center;font-weight:700;font-variant-numeric:tabular-nums}
.addpreview .apprint{display:flex;width:100%;justify-content:space-between;gap:.5rem;margin:0;text-align:left;
  min-height:var(--ctl);height:auto;flex-wrap:wrap}
.addpreview .apprint .pl{min-width:0;overflow-wrap:break-word}
.addpreview .apprint .chg{color:var(--orange);font-weight:600}
.newcat{display:flex;gap:.35rem;align-items:center;width:100%}
.newcat input{flex:1 1 auto;min-width:0;margin:0}
.newcat .btn{flex:none;width:var(--ctl);min-width:var(--ctl);min-height:var(--ctl);padding:0;
  justify-content:center;margin:0}
@container (max-width:34em){ .addpreview{grid-template-columns:1fr}
  .addpreview .appic{width:min(100%,11rem,50vw);margin:0 auto} }
@media (max-width:599.98px){ .addpreview{grid-template-columns:1fr}
  .addpreview .appic{width:min(100%,11rem,50vw);margin:0 auto} }
@media (max-width:420px){ .addpreview .afrow{grid-template-columns:1fr} }
/* Paste a list / Add from a scan (deck.js openBatch): the list, the review of what was found,
   each card with its category, and the lines left out */
.batch textarea{width:100%;min-height:6rem;height:8rem;margin:.25rem 0 .75rem;font-family:inherit}
/* once checked, the list is the box's subject: the text shrinks to a few lines (it grows back on
   typing), so the results stay in view at 200% text too */
.batch.checked textarea{min-height:0;height:4.5em}
.batch .batchall{margin:.5rem 0 .75rem}
.mtgbox .batch .batchlist{list-style:none;margin:0;padding:0;border-top:1px solid var(--border-soft)}
.batch .batchlist li{display:grid;grid-template-columns:3ch minmax(0,1fr) minmax(9rem,14rem);
  gap:.25rem .75rem;align-items:center;padding:.4rem 0;border-bottom:1px solid var(--border-soft)}
.batch .batchlist .q{font-weight:700;font-variant-numeric:tabular-nums}
.batch .batchlist .nm{min-width:0;overflow-wrap:break-word}
.batch .batchlist .sel select{width:100%;margin:0}
.batch .batchlist li.miss{grid-template-columns:3ch minmax(0,1fr) auto;color:var(--text-muted)}
.batch .batchlist li.miss .btn{margin:0}
.batch .batchsum{margin:.5rem 0 0}
.batch .batchbackup{display:flex;gap:.5rem;align-items:center;min-height:var(--ctl);margin:.5rem 0 0}
@media (max-width:599.98px){
  .batch .batchlist li,.batch .batchlist li.miss{grid-template-columns:3ch minmax(0,1fr)}
  .batch .batchlist li > .sel,.batch .batchlist li > .btn{grid-column:2} }
/* the card that just went in: marked for a moment (none when the system asks for less motion) */
.c.justadded,.row.justadded{outline:3px solid var(--orange);outline-offset:2px;transition:outline-color .6s}
@media (prefers-reduced-motion:reduce){ .c.justadded,.row.justadded{transition:none} }

/* category (stack) headers */
.stackhead{padding-top:.5rem;margin-bottom:.25rem}
.stackhead h2{display:flex;align-items:center;justify-content:space-between;gap:.5rem;font-size:1rem;
  font-weight:700;min-height:28px;margin:0}
/* a category heading wraps between its words, never cut (loop pass 4, A2.2: "Enchantm…"); min-width
   0 with break-word: a word longer than the stack's width breaks rather than widen the stack */
.stackhead .title{min-width:0;overflow-wrap:break-word}
/* a category kept out of the deck (the maybeboard) has the same heading as the others, marked by its
   "Not in deck" tag (owner's pass-4 answer Q7), the tag clear of the first card under it */
/* a heading whose longest word is wider than the room beside the ⋮ takes a line of its own under
   the grip and the ⋮, as at card size S (static/topbar.js; loop pass 4, A1: "Enchantment" at 200%) */
.stackhead h2.wide-word{flex-wrap:wrap;row-gap:0}
.stackhead h2.wide-word .title{order:2;flex:1 0 100%}
.stackhead h2.wide-word .kebab{margin-left:auto}  /* at the end of the first line (A24) */
/* a stack narrower than the tag's words (large text beside the rail) wraps them, never cutting them */
.stackhead .outtag{margin:.3rem 0 .4rem;white-space:normal;overflow:visible;max-width:100%;line-height:1.25}
.stackhead .meta{font-size:.857rem;color:var(--text-muted);display:block}
.stackhead summary.icon-only{min-width:28px;min-height:28px;width:auto;height:auto;border:0;
  background:transparent;
  color:var(--text-muted)}
.stackhead summary.icon-only:hover{color:var(--orange)}
/* the category's ⋮ (deck.js puts it in place of the no-script drop-down): a finger-sized button
   that sits in the 28 px head (negative margins), the icon muted until hovered or focused */
.stackhead .kebab{display:inline-flex;align-items:center;justify-content:center;flex:none;width:32px;
  height:32px;min-height:0;margin:-2px 0;padding:0;border:0;border-radius:50%;background:transparent;
  color:var(--text-muted);cursor:pointer}
.stackhead .kebab svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);fill:none;stroke:currentColor;
  stroke-width:2}
.stackhead .kebab:hover,.stackhead .kebab:focus-visible{color:var(--orange-text);background:var(--surface-2)}
.stackhead .kebab{width:var(--ctl-icon);height:var(--ctl);margin:-8px -6px -8px 0}
/* a press and hold on a category's head opens its menu: no text selection under the finger */
.deckview[data-catinfo] .stackhead h2{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none}
/* "+ Add category" after the last stack: the site's plain button (.btn), the width of a stack */
.deckview .addcat{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:.4rem;
  width:100%;min-height:var(--ctl);margin:.5rem 0 0;
  break-inside:avoid;page-break-inside:avoid}
.deckview.text .addcat,.deckview.brewer .addcat{display:inline-flex;width:100%}
/* ... and where a stack is narrower than its words (large text), the whole row, its words on one
   line (static/feedback.js marks it; UI-STD Buttons, loop pass 2, Q6.3) */
.deckview .addcat.whole-span{column-span:all;grid-column:1 / -1;max-width:100%}
/* the panel under the stacks (Deck stats) keeps the panels' 1rem gap from "+ Add category" (loop pass 4,
   A33: the link sat on the panel's top border) */
.deckview + .panel{margin-top:1rem}
/* the category boxes (Rename, Add category, Add from template, Delete; deck.js): the switches
   in one row, each a finger-sized label; the template list one tick per line */
.mtgbox .catform .ds-sw{display:flex;flex-wrap:wrap;gap:0 1rem;margin-top:.5rem}
.mtgbox .catform label.sw{display:inline-flex;align-items:center;gap:.45rem;min-height:var(--ctl);
  font-weight:700;cursor:pointer}
.mtgbox .catform label.sw input{margin:0}
.mtgbox .tplform .tree{display:flex;flex-direction:column;max-height:40vh;overflow:auto}
.mtgbox .tplform .tree label.sw{font-weight:400}

.stats .pip,.ccard .pip{width:18px;height:18px}

/* text view rows (textViewCard: 30px, bold name, mana column): the categories flow down
   columns like a newspaper, so a short category leaves no hole under it */
.deckview.text{columns:max(300px,21.4286em);column-gap:2rem}  /* 300px at 14px: wider with the text */
.deckview.text .stack{break-inside:avoid;page-break-inside:avoid;margin-bottom:.75rem}
/* each stack clips its own overflow, which makes it one unbreakable piece for the column layout
   (it never split across columns anyway: break-inside): a change to one row (the Companion word,
   a count) then relays out that stack alone, not every row of every column, 10-20x less work
   (measured: 45-145 ms down to 4-8 ms at 4x CPU; review 2, L13). The row's hover picture
   escapes the clip as a fixed box, placed by deck.js. */
.deckview.text .stack,.deckview.brewer .stack{overflow:hidden;padding:0 12px;margin-left:-12px;
  margin-right:-12px}  /* room for the stackhead's ⋮ (it overhangs 6px on touch) and the focus rings */
/* a row's focus ring draws inside the row, so the clip never cuts it at the stack's bottom edge */
.deckview.text li.row:focus-visible,.deckview.brewer li.row:focus-visible{outline-offset:-2px}
ul.rows{list-style:none;margin:0;padding:0}
/* --rowh: the row's one line (44 px on touch, theme.py); a row with a second line (the Companion
   word) keeps that first line and grows under it */
ul.rows .row{display:grid;grid-template-columns:1.6rem minmax(0,1fr) auto 3rem 4.5rem;align-items:center;
  gap:.4rem;--rowh:30px;min-height:var(--rowh);grid-template-rows:minmax(var(--rowh),auto);
  border-top:1px solid var(--surface-2);position:relative;font-size:1rem}
ul.rows .row:hover{background:var(--surface-2)}
/* a sideboard or maybeboard row is quieter by its colour, not by fading the whole row (faded set
   codes fell under 4.5:1; audit D14) */
ul.rows .row.side .name,ul.rows .row.side .ty{color:var(--text-muted)}
ul.rows .q{color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
ul.rows .n{display:flex;align-items:center;gap:.35rem;min-width:0}
/* the category and owned dots follow the name, so every name starts at the same x (polish B2) */
ul.rows .n > .tagdot,ul.rows .n > .owned{order:1}
ul.rows .n .name{font-weight:700;overflow-wrap:break-word;min-width:0}
ul.rows .mc{min-width:0}
ul.rows .set{font-size:.78rem;color:var(--text-muted);text-align:center}
ul.rows .price{font-size:.86rem;color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
.finish{display:inline-flex;align-items:center;justify-content:center;min-width:16px;min-height:16px;
  width:auto;height:auto;padding:0 .15em;border-radius:3px;
  font-size:.714rem;font-weight:900;background:linear-gradient(135deg,#f6d365,#b7e3ff 50%,#f6a5c0);
  color:#111;flex:none}
/* one of the member's custom cards in the deck (deckpage.custom_card_row): a small Custom mark */
.custom-badge{display:inline-flex;align-items:center;min-height:16px;height:auto;padding:0 .35rem;
  border-radius:3px;
  font-size:.714rem;font-weight:900;letter-spacing:.02em;text-transform:uppercase;flex:none;
  background:var(--orange-tint);color:var(--orange-text);border:1px solid var(--orange-text)}
.deckview .c .custom-badge{position:absolute;right:6px;bottom:6px;background:#fff3e0;color:#7a3d00;
  border-color:#7a3d00}
.deckview .c.custom .ph .ty{padding-right:4.2rem}  /* the type line stops short of the Custom mark */
/* the custom card's picture sits over its placeholder (the count, the tag and the mark above both) */
.deckview .c.custom{isolation:isolate}  /* the order below is the card's own, under the next stacked card */
.deckview .c.custom img.pic{position:absolute;inset:0;z-index:0}
.deckview .c.custom .ph{z-index:0}
.deckview .c.custom .qty,.deckview .c.custom .tagdot,.deckview .c.custom .custom-badge{z-index:1}
ul.rows .hover:empty,ul.rows .row:hover .hover:empty{display:none}  /* a custom card without a picture */
.tagdot{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--orange);flex:none}
.compmark{display:inline-flex;align-items:center;flex:none;min-height:18px;padding:0 .4rem;
  border-radius:999px;font-size:.72rem;font-weight:700;line-height:1;color:#fff;background:#b8236f}
/* the word sits on its own line under the name, in the name's column, so the name keeps every
   pixel it had without it (0.7.43: beside the name it cut "Delver of Se…" at 390 px) */
ul.rows .row > .compmark{grid-column:2;grid-row:2;justify-self:start;margin:-.2rem 0 .35rem}
ul.rows .row.brew .compmark{align-self:flex-start}
/* a custom card's mark takes the same line under the name in every list view (the Set cell, hidden
   on a phone, is blank for custom rows: the word is said once at every width) */
ul.rows .row > .custom-badge{grid-column:2;grid-row:2;justify-self:start;margin:-.2rem 0 .35rem}
ul.rows .row.brew .custom-badge{align-self:flex-start}
.deckview .c .tagdot{position:absolute;right:8px;top:8px;width:14px;height:14px;box-shadow:0 0 0 2px #fff}
/* the owned dot grows with the text (UI-STANDARD Icons; pass-4 finding 21: it stayed 12 px) */
.owned{display:inline-block;width:max(9px,.643rem);height:max(9px,.643rem);border-radius:50%;background:#1ebb6c;
  flex:none;box-shadow:0 0 0 2px var(--bg)}
.deckview .c .owned{position:absolute;left:8px;bottom:8px;width:max(12px,.857rem);height:max(12px,.857rem);
  box-shadow:0 0 0 2px #fff}
ul.rows .hover{display:none;position:absolute;left:2rem;top:30px;z-index:12;width:223px;aspect-ratio:5/7;
  border-radius:4.5%;overflow:hidden;box-shadow:var(--shadow);background:var(--surface-2);pointer-events:none}
ul.rows .hover img{width:100%;height:100%;display:block}
@media (hover:hover) and (min-width:700px){ ul.rows .row:hover .hover{display:block} }
@media (max-width:600px){ ul.rows .row{grid-template-columns:1.6rem minmax(0,1fr) auto}
  ul.rows .set,ul.rows .price{display:none} }
/* a list narrow in its own text (200% text on a phone): the mana cost goes under the name, which
   keeps the row's width, so a name wraps between words and never inside one (re-audit, 320 px) */
ul.rows{container-type:inline-size}
@container (max-width:22em){
  /* the set code and the price go, as on a phone: in two columns they took the name's line (loop
     pass 1, P7.2) */
  ul.rows .set,ul.rows .price{display:none}
  ul.rows .row:not(.brew){grid-template-columns:minmax(1.6rem,max-content) minmax(0,1fr)}
  ul.rows .row:not(.brew) > .mc{grid-column:2;grid-row:2;justify-self:start;margin:-.1rem 0 .3rem}
  ul.rows .row:not(.brew) > .mc:empty{display:none}
  /* the name first, the category and owned dots after it: a name wider than the cell takes the
     cell whole and the dots go under it, instead of the name losing their width */
  ul.rows .row:not(.brew) > .n{flex-wrap:wrap;row-gap:.1rem}
  /* ... only where a word of the name would break: a name of several words wraps beside them first,
     so nothing drops under a short name's last line (loop pass 5: the owned dot and F under "Aesi,
     Tyrant of Gyre Strait" at 600 px and 200% once the rail kept its labels whole) */
  ul.rows .row:not(.brew) > .n > .name{flex:1 1 0;max-width:max-content}
  ul.rows .row:not(.brew) > .n.wide-word > .name{flex-basis:100%;max-width:none}
  ul.rows .row:not(.brew) > .n > .tagdot,ul.rows .row:not(.brew) > .n > .owned{order:1}
  ul.rows .row:not(.brew) > .compmark,ul.rows .row:not(.brew) > .custom-badge{grid-row:3} }

/* no opacity here or on a dragged row: in the text and Brewer views' columns a change of opacity
   lays every column out again, which takes as long as moving the stack itself */
/* a card slid by a finger moves by transform only; no row's hover picture or stack fan opens
   under the pointer meanwhile (deck.js): the fan would cover the top of the stack directly below */
.deckview.carddrag ul.rows .row:hover .hover{display:none}
/* at once, not after the fan's 0.3 s slide: a quick drag reaches the lower stack before that */
.deckview.carddrag.stacks .c:hover ~ .c{transform:none;transition:none}
.dragghost{position:fixed;left:0;top:0;pointer-events:none;will-change:transform;margin:0;z-index:70;
  opacity:.92;box-shadow:var(--shadow);background:var(--surface);border-radius:4.5%}
.dragghost .row{border-top:0;padding:0 .25rem}
/* select several cards (own deck): the bar above the cards, and the chosen cards ringed */
.bulkbar{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;margin:0 0 .75rem}
.bulkbar .bulktools{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}
.bulkbar .bulktools[hidden],.bulkbar .btn[hidden]{display:none}
.bulkbar select:not(.msel-native){width:auto;max-width:100%;min-width:0;min-height:36px}
.bulkbar .msel-btn{max-width:100%;min-width:0}
.bulkbar .count{font-weight:600}
.bulkbar .histtools{display:inline-flex;gap:.5rem}
.bulkbar .tagform{display:flex;align-items:center;gap:.5rem;flex-wrap:wrap;flex-basis:100%}
.bulkbar .tagform[hidden]{display:none}
.bulkbar .tagform input[type=text]{width:auto;flex:1 1 10rem;min-width:0;max-width:18rem}
.bulkbar .tagform input[type=color]{width:var(--ctl);min-width:var(--ctl);height:36px;padding:2px;
  border-radius:6px}
.bulkbar .status{margin:0;flex-basis:100%} .bulkbar .status:empty{display:none}
.deckview.picking .c,.deckview.picking .row{cursor:pointer}
.deckview.picking .c.picked{outline:3px solid var(--orange);outline-offset:2px}
/* a check mark, so a chosen card differs from the focused one (same orange ring) */
.deckview.picking .c.picked::after{content:'✓';position:absolute;left:50%;top:50%;
  transform:translate(-50%,-50%);
  width:var(--ctl);height:var(--ctl);border-radius:50%;background:var(--orange);color:#000;font-size:26px;font-weight:700;
  display:flex;align-items:center;justify-content:center;box-shadow:0 0 0 3px var(--bg)}
.deckview.picking .row.picked{background:var(--surface-2);box-shadow:inset 4px 0 0 var(--orange)}
.deckview.picking .row.picked .name{font-weight:700}
/* Table view: one full-width list per group, a column each for type, mana value, cost, printing */
.deckview.table .stack{margin-bottom:1rem}
/* one set of columns for the whole list (subgrid): a row's cost no longer sizes its own last column,
   so every value sits under its heading (loop pass 4, A28: MV under COST on a phone) */
.deckview.table ul.rows{display:grid;column-gap:.4rem;
  grid-template-columns:2rem minmax(0,2fr) minmax(0,1.6fr) 2.5rem minmax(4rem,auto) 5.5rem 4.5rem}
.deckview.table ul.rows > :is(.row,.th){grid-column:1 / -1;grid-template-columns:subgrid}
.deckview.table ul.rows .th{display:grid;align-items:center;gap:.4rem;height:28px;font-size:.78rem;
  font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--text-muted)}
.deckview.table ul.rows .ty{font-size:.86rem;color:var(--text-muted);overflow-wrap:break-word;min-width:0}
.deckview.table ul.rows .mv{text-align:center;font-variant-numeric:tabular-nums}
.deckview.table ul.rows .set{text-align:left;overflow-wrap:break-word;min-width:0}
@media (max-width:700px){
  .deckview.table ul.rows{grid-template-columns:1.6rem minmax(0,1fr) 2rem auto}
  .deckview.table ul.rows .ty,.deckview.table ul.rows .set,.deckview.table ul.rows .price{display:none} }
/* the same fold by the list's own width in its text (under 47.7em: a 668 px list at 14px, 1336 px at
   200%), so the rem-sized columns never leave the name 157 px at 900 px with large text */
@container (max-width:47.7em){
  .deckview.table ul.rows{grid-template-columns:1.6rem minmax(0,1fr) 2rem auto}
  .deckview.table ul.rows .ty,.deckview.table ul.rows .set,.deckview.table ul.rows .price{display:none} }
/* the table narrow in its own text (200% text on a phone): the header and the MV column stay
   (loop pass 5, P34: both were dropped under 22em); the cost moves under the name, in the name's
   column, so the name keeps its room and its words whole */
@container (max-width:22em){
  .deckview.table ul.rows{grid-template-columns:auto minmax(0,1fr) auto}
  .deckview.table ul.rows .th .mc{display:none}
  .deckview.table ul.rows > .row{grid-template-rows:auto auto;row-gap:0}
  .deckview.table ul.rows > .row .mc{grid-column:2;grid-row:2;justify-self:start} }
/* narrower still (a 320 px phone with the browser's text doubled), the MV column would leave the name
   too narrow for its words: the MV value moves under the name too, at the end of the cost's line,
   named "MV" there, and the header keeps Qty and Name */
@container (max-width:10em){
  .deckview.table ul.rows{grid-template-columns:auto minmax(0,1fr)}
  .deckview.table ul.rows .th .mv{display:none}
  .deckview.table ul.rows > .row .mv{grid-column:2;grid-row:2;justify-self:end}
  .deckview.table ul.rows > .row .mv:not(:empty)::before{content:"MV\\00a0"} }
/* Scroll view: each group one row of whole cards, scrolled sideways inside its own strip */
/* brewer view: each card's picture, name and cost, type line and rules text, in columns */
.deckview.brewer{columns:340px;column-gap:1.5rem}
.deckview.brewer .stack{break-inside:avoid;page-break-inside:avoid;margin-bottom:1rem}
ul.rows .row.brew{display:flex;align-items:flex-start;gap:.6rem;height:auto;padding:.4rem 0}
.row.brew .art{width:56px;aspect-ratio:63/88;border-radius:4px;object-fit:cover;flex:none;
  background:var(--surface-2)}
.row.brew .bd{display:flex;flex-direction:column;gap:.15rem;min-width:0;flex:1;
  container-type:inline-size}
/* a column too narrow for the quantity and the cost beside a long name (a phone at 200% text):
   the name takes a line of its own, whole words */
@container (max-width:12em){ .row.brew .n{flex-wrap:wrap} .row.brew .n .name{flex:1 1 100%} }
.row.brew .n .q{min-width:1.6rem;text-align:right}
.row.brew .n .mc{margin-left:auto;flex:none}
.row.brew .ty{font-size:.82rem;color:var(--text-muted)}
.row.brew .tx{font-size:.82rem;white-space:pre-line}  /* the whole rules text (Q3) */
.row.brew .price{text-align:left}
.deckview.scroll .stack{margin-bottom:1rem;min-width:0}
/* (the snap keeps the row's own start padding: snapped to the edge, a row opened 1-3 px scrolled
   with its first card cut; loop pass 5, P35) */
.deckview.scroll .cards{display:flex;gap:.75rem;overflow-x:auto;overscroll-behavior-x:contain;
  scroll-snap-type:x proximity;padding:.25rem .1rem .75rem;scroll-padding-inline:.1rem}
/* a card grows with the text (7.2em, as the grid's columns), so a type line's longest word
   ("Enchantment") stays whole at 200% */
.deckview.scroll .c{flex:0 0 clamp(140px,22vw,200px);scroll-snap-align:start}
/* image cards: stacks and grid (basicCard 5:7, 4.5% radius, 2px border, corner quantity) */
.deckview.grid{display:grid;gap:1rem;align-items:start}
/* stacks flow down columns like the text view's categories (a newspaper), so a short stack (the
   one-card Commander) leaves no hole under it beside a long one; a column grows with the text, as
   the grid's do (7.2em), so a type line's longest word ("Enchantment") stays whole at 200% */
/* (8.2em: the name and type lines start clear of the quantity corner, which grows with the text,
   so at large text a column keeps room for "Enchantment" after it; 170 px rules at 100%) */
.deckview.stacks{display:block;columns:max(170px, var(--head-w,0px));column-gap:1rem}
.deckview.stacks > *{break-inside:avoid;page-break-inside:avoid;margin:0 auto 1rem}
/* a stack never widens its column for a long unbroken category name (its heading shortens with …) */
.deckview .stack{min-width:0}
.deckview.grid{grid-template-columns:1fr}
.deckview .c{position:relative;aspect-ratio:5/7;border-radius:4.5%;border:2px solid var(--card-border);
  overflow:hidden;background:var(--surface-2);transition:transform .3s ease-in-out}
.deckview .c img{width:100%;height:100%;display:block;object-fit:cover}
.deckview .c .qty{position:absolute;top:0;left:0;width:3.17em;height:3.17em;
  clip-path:polygon(0 0,0 100%,100% 0);
  border-radius:11px 0 0 0;background:#3a3a3a;color:#fff;font-size:.857rem;font-weight:700;
  padding:.42em 0 0 .58em}
.deckview .c .finish{position:absolute;right:6px;bottom:6px}
.deckview .c .corner{position:absolute;top:0;right:0;width:30px;height:30px;
  clip-path:polygon(100% 0,0 0,100% 100%)}
.deckview .c .corner.comp{background:#e03997} .deckview .c .corner.gc{background:#fa890d}
/* a tile without a picture: its name starts below the 38 px quantity corner (and clear of the
   30 px companion corner), and its type line sits above the owned dot and the finish badge in the
   bottom corners, at every card size (0.7.43: the dot sat on "Artifact") */
.deckview .c .ph{position:relative;min-height:100%;min-width:0;max-width:100%;box-sizing:border-box;
  display:flex;flex-direction:column;
  justify-content:space-between;
  padding:max(12%,3.04em) 8% max(8%,2.33em);
  background:linear-gradient(160deg,var(--surface-3),var(--surface-2));
  font-size:.8rem}
/* a tile without a picture is as tall as the card's ratio, or taller when its words need more
   (200% text): the ratio's automatic minimum height applies only with overflow visible */
.deckview .c:has(> .ph){overflow:visible;display:flex;flex-direction:column}
.deckview .c:has(> .ph) > .ph{flex:1 1 auto}
.deckview .c .ph .t{display:flex;justify-content:space-between;gap:.3rem;align-items:flex-start}
/* the name keeps at least 6em beside the mana cost; where the tile cannot give it that (a stack at
   200% text left "Stormtide Leviathan" 15 px, a letter a line), the cost moves under the name
   (loop pass 4, A1) */
.deckview .c .ph .t{flex-wrap:wrap}
.deckview .c .ph .nm{font-weight:700;overflow-wrap:break-word;min-width:0;flex:1 1 6em}
/* ... and a name whose longest word is wider than the room beside the cost takes the line whole
   (static/topbar.js marks the row; loop pass 4, A1: "Sporemound", "Wickerbough" at 200%) */
.deckview .c .ph .t.wide-word > .nm{flex-basis:100%}
/* the type line wraps between words only: a word too long for a narrow tile (a stack at 200%
   text) ends in "…" instead of breaking in two */
.deckview .c .ph .ty{color:var(--text);font-size:.72rem;overflow-wrap:break-word;min-width:0}
.deckview.stacks .cards{display:flex;flex-direction:column}
.deckview.stacks .c + .c{margin-top:-123%}
/* the name starts clear of the quantity corner, which grows with the text (3.17em of .857rem: 38 px
   at 100%), so at 200% the corner never covers its first letters (loop pass 1, P7.1) */
.deckview.stacks .c .ph{padding:3% 6% max(8%,26px) max(42px,calc(2.717rem + 4px))}
/* a name whose longest word does not fit beside the quantity corner (static/topbar.js marks it
   wide-word) takes the full width under the corner, not the narrow band beside it ("Terramorphic"
   broke in two at 125% on a phone, loop pass 4, A1): the first line keeps the corner's room */
.deckview.stacks .c .ph:has(> .t.wide-word){padding-left:6%}
.deckview.stacks .c .ph > .t.wide-word::before{content:"";flex:0 0 100%;
  height:max(34px,calc(2.717rem - 4px))}
.deckview{container-type:inline-size}
.deckview > .deck-empty{grid-column:1 / -1;margin:0}
.deckview.stacks .c:has(.corner) .ph .t{padding-right:26px}
.deckview.stacks .c .ph .t{align-items:center;min-height:0}
/* a name is shown whole, on as many lines as it takes (owner's pass-4 answer Q3), and the card under
   it starts below it: static/topbar.js sets --above, the height the name's line needs, on the next
   card (loop pass 4, A2.1: "Beast Wit…" where two cards could not be told apart) */
.deckview.stacks .c .ph .nm{flex:1 1 6em;min-width:0;overflow-wrap:break-word}
.deckview.stacks .c:has(> .ph) + .c{margin-top:calc(-140% + max(17%, calc(3% + 2.5rem), var(--above, 0px)))}
.deckview.stacks .cards.fanned .c:has(> .ph) + .c{
  margin-top:calc(-140% + max(32%, calc(3% + 2.5rem), var(--above, 0px)))}
.deckview.stacks .c .ph .mana{flex:none}
.deckview .c{cursor:pointer}
.deckview .c:focus-visible{outline:3px solid var(--orange);outline-offset:2px}
/* a stack fans out below the card under the pointer (Archidekt's hover); on touch screens a tap on the
   stack toggles the fan instead, and a tap on a fanned card opens it */
@media (hover:hover){ .deckview.stacks .c:hover ~ .c{transform:translateY(90%)} }
.deckview.stacks .cards.fanned .c + .c{margin-top:-108%}
.deckview.stacks .cards.fanned .c{transform:none}
.deckview .c.dragging{opacity:.4}
.deckview .row.dragging{outline:2px dashed var(--orange);outline-offset:-2px;background:var(--surface-2)}
.deckview .stack.dropping{outline:3px dashed var(--orange);outline-offset:4px;border-radius:5px}
/* card viewer: a tapped card, large, with what can be done with it. A dialog over a blurred,
   darkened page; the image column grows with the window, the text column scrolls on its own as
   one piece (0.7.48, the owner's Fold: a column that did not scroll squeezed its parts to fit, the
   rules text cut to a line and the last rows of each group clipped). Nothing in it scrolls inside
   it and nothing in it shrinks. */
.cardview{position:fixed;inset:0;z-index:60;display:none;align-items:center;justify-content:center;
  background:var(--scrim-strong,rgba(0,0,0,.78));padding:1.5rem;
  /* it starts below the top bar at every text size (loop pass 5, P14: its top and × ran under the
     bar on the Fold open, a tablet and a laptop) */
  padding-top:max(1.5rem,var(--bar-room,60px));
  -webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
.cardview.open{display:flex}
html.cardview-open{overflow:hidden}
.cardview .box{display:grid;grid-template-columns:minmax(196px,336px) minmax(16rem,1fr);
  grid-template-rows:auto minmax(0,1fr);grid-template-areas:'pic head' 'pic info';gap:.75rem 1.25rem;
  width:min(100%,58rem);max-height:100%;background:var(--surface);color:var(--text);
  border:1px solid var(--border);border-radius:var(--radius-panel);padding:1.25rem;
  box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:hidden;animation:cardin .16s ease-out}
@keyframes cardin{from{opacity:0;transform:translateY(8px) scale(.985)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){ .cardview .box{animation:none} }
.cardview .pane{grid-area:pic;min-width:0;align-self:start}
.cardview img,.cardview .ph{width:100%;aspect-ratio:5/7;border-radius:4.5%;object-fit:cover;
  background:var(--surface-2);display:block}
.cardview .ph{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:.35rem;
  color:var(--text);padding:1rem;text-align:center;font-weight:700;font-size:1rem;overflow-wrap:break-word}
.cardview .ph .ty{font-weight:400;color:var(--text-muted);font-size:.9rem}
.cardview .ph .custom-badge{margin-top:.25rem}
.cardview .info{grid-area:info;min-width:0;display:flex;flex-direction:column;gap:.75rem;min-height:0;
  overflow:auto;overscroll-behavior:contain}
.cardview .info > *{flex:none}
.cardview .head{grid-area:head;display:flex;align-items:flex-start;justify-content:space-between;gap:.75rem;
  min-width:0}
.cardview h3{margin:0;font-size:1.35rem;line-height:1.25;display:flex;align-items:center;gap:.6rem;
  flex-wrap:wrap;overflow-wrap:break-word;min-width:0}
.cardview .close{flex:none;margin:0;width:2.4rem;min-height:2.4rem;height:2.4rem;font-size:1.5rem;
  line-height:1;font-weight:400;border-radius:50%}
/* "In this test" (a report's card: report_page.py _ctx, cardview.js ctxBlock) */
.cardview .cv-ctx{border:1px solid var(--border-soft);border-left:3px solid var(--orange);
  border-radius:var(--radius);background:var(--surface-2);padding:.6rem .8rem;margin:0 0 .75rem}
.cardview .cv-ctx p{margin:0;overflow-wrap:break-word}
.cardview .cv-ctx .k{font-size:.78rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;
  color:var(--text-muted)}
.cardview .cv-ctx .t{font-weight:700;margin:.1rem 0 .2rem}
.cardview .cv-ctx .d{color:var(--text-muted);font-size:.93rem;line-height:1.45}
.cardview .cv-ctx .d+.d{margin-top:.35rem}
.cardview .cv-ctx .btn{margin:.5rem 0 0;min-height:var(--ctl)}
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
/* the card's marks in words (cardview.js marksBlock; owner's pass-4 answer Q8) */
.cardview .pv-marks{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:.4rem 1rem}
.cardview .pv-marks li{display:inline-flex;align-items:center;gap:.45rem}
.cardview .pv-marks .finish{position:static}
.cardview .facts{display:grid;grid-template-columns:max-content minmax(0,1fr);gap:.45rem 1rem;margin:0;
  font-size:.9rem;line-height:1.4;border-top:1px solid var(--border-soft);padding-top:.75rem;
  align-items:baseline}
/* Legal in: the label level with the first line of chips, the chips evenly spaced both ways */
.cardview .facts dd.legal{padding-top:0}
.cardview .facts dt{color:var(--text-muted);font-weight:700}
.cardview .facts dd{margin:0;min-width:0;overflow-wrap:break-word}
.cardview .facts dd.notes{white-space:pre-wrap}
.cardview .facts .gc{color:var(--orange-text);font-weight:700}
.cardview .chips{display:flex;flex-wrap:wrap;gap:.3rem}
/* a format the card is legal in: words, not a control, so as tall as its line on every screen */
.cardview .chip{display:inline-flex;align-items:center;padding:.1rem .6rem;border-radius:1rem;
  background:var(--surface-2);border:1px solid var(--border-soft);font-size:.82rem;line-height:1.4;
  white-space:nowrap}
.cardview .pane .flip{display:flex;margin:.5rem auto 0;min-height:40px}
.cardview .pane .flip[hidden]{display:none}
.cardview .more{display:flex;flex-wrap:wrap;gap:.4rem}
.cardview .more .btn{margin:0;min-height:40px}
.cardview .rulings{font-size:.9rem;border-top:1px solid var(--border-soft);padding-top:.5rem}
.cardview .rulings ul{list-style:none;margin:0;padding:0;display:grid;gap:.6rem}
.cardview .rulings time{font-weight:700;color:var(--text-muted);font-size:.82rem;display:block}
.cardview .rulings p{margin:.1rem 0;line-height:1.45;overflow-wrap:break-word}
.cardview .rulings .src{font-size:.8rem}
.cardview .prices table{border-collapse:collapse;font-variant-numeric:tabular-nums;margin:.3rem 0}
.cardview .prices th,.cardview .prices td{padding:.15rem .6rem .15rem 0;text-align:left;
  border-bottom:1px solid var(--border-soft)}
/* the Printing row: a button the width of the text column that opens the Printings sheet */
.cardview .printrow{display:flex;align-items:center;gap:.6rem;width:100%;min-height:var(--ctl);margin:0;
  padding:.5rem .85rem;text-align:left;font:inherit;color:var(--text);border:1px solid var(--border);
  border-radius:var(--radius);background:var(--surface-2);cursor:pointer}
.cardview .printrow:hover,.cardview .printrow:focus-visible{border-color:var(--orange)}
.cardview .printrow .pic{display:inline-flex;flex:none;color:var(--orange-text)}
.cardview .printrow .pic svg{width:max(18px,1.15em);height:max(18px,1.15em)}
.cardview .printrow .lbl{flex:none;color:var(--text-muted);font-weight:700}
.cardview .printrow .val{flex:1 1 auto;min-width:0;overflow-wrap:break-word}
.cardview .printrow .chev{flex:none;color:var(--text-muted);font-size:1.4rem;line-height:1}
/* the action rows: [− n +] [Move to…] [Remove], then (after .br) [Add to binder] */
.cardview .acts{display:flex;flex-wrap:wrap;gap:.5rem;padding-top:.25rem}
.cardview .acts .btn,.cardview .acts button{margin:0;flex:1 1 auto;justify-content:center;text-align:center}
.cardview .acts .br{flex-basis:100%;height:0;margin:-.5rem 0 0}
@media (max-width:700px){
  /* the viewer's sheet ends above the bottom bar and starts below the top bar (loop pass 5,
     P13/P14) */
  .cardview{padding:0 0 var(--tab-room,0px);align-items:flex-end;-webkit-backdrop-filter:none;
    backdrop-filter:none}
  .cardview .box{grid-template-columns:minmax(0,44%) minmax(0,1fr);grid-template-rows:auto auto;
    grid-template-areas:'pic head' 'info info';gap:.75rem;width:100%;
    max-height:calc(100vh - var(--tab-room,0px) - var(--bar-room,60px));
    max-height:calc(100dvh - var(--tab-room,0px) - var(--bar-room,60px));
    border-radius:var(--radius-panel) var(--radius-panel) 0 0;border-bottom:0;
    padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom));overflow:auto;animation-name:cardup}
  @keyframes cardup{from{transform:translateY(12px)}to{transform:none}}
  .cardview .head{flex-direction:column-reverse;align-items:flex-end;justify-content:flex-end;gap:.5rem}
  .cardview .head h3{align-self:stretch;font-size:1.2rem}
  .cardview .info{overflow:visible}
  .cardview .acts .btn,.cardview .acts button{min-height:var(--ctl)}
  .cardview .more .btn{min-height:var(--ctl)} }
@media (min-width:1400px){
  .cardview .box{width:min(100%,66rem);grid-template-columns:minmax(224px,378px) minmax(0,1fr)} }
/* beside the text, the picture is never taller than the window leaves it (a laptop at 200% text cut
   its foot off): narrower instead, in the middle of its column */
@media (min-width:701px){
  .cardview .pane > img,.cardview .pane > .ph{width:min(100%,calc((100vh - 6rem) * 5 / 7));
    width:min(100%,calc((100dvh - 6rem) * 5 / 7));margin-inline:auto}
  .cardview .pane:has(.flip:not([hidden])) > :is(img,.ph){
    width:min(100%,calc((100dvh - 9.5rem) * 5 / 7))} }
/* the card menu (deck.js): its base is theme.CARD_MENU_CSS */
/* the menu's head: the card's name, and on your own deck its count with − and + at the end */
/* the head row (mockup screen 3): the card's name with its count and − and + beside it */
.ctxmenu .headrow{display:flex;align-items:center;gap:.5rem;padding:0 .5rem .35rem 0;margin-bottom:.25rem;
  border-bottom:1px solid var(--border)}
.ctxmenu .headrow .head{flex:1 1 auto;min-width:0;overflow-wrap:break-word;font-weight:700;border-bottom:0;
  margin-bottom:0;padding-bottom:0}
.ctxmenu .qtyrow{display:flex;align-items:center;gap:.35rem;flex:none;min-height:var(--ctl);cursor:default}
/* a name whose longest word does not fit beside the count takes the line, the count under it at the
   end (static/topbar.js; loop pass 4, A1: "Tyrant" broke at 200% on a phone) */
.ctxmenu .headrow.wide-word{flex-wrap:wrap}
.ctxmenu .headrow.wide-word .head{flex-basis:100%}
.ctxmenu .headrow.wide-word .qtyrow{margin-left:auto}
.ctxmenu .qtyrow .lbl{flex:1}
.ctxmenu .mvform{display:flex;flex-direction:column;gap:.4rem;padding:.25rem .75rem .5rem}
.ctxmenu .mvform label{font-weight:600}
.ctxmenu .mvform input{width:6rem;min-height:38px}
/* the custom card's colour tag form (deck.js customTagForm): the name wide, the colour a swatch */
.ctxmenu .mvform input[type=text]{width:100%;max-width:14rem}
.ctxmenu .mvform input[type=color]{width:var(--ctl);min-width:var(--ctl);height:38px;padding:2px;
  border-radius:6px}
.ctxmenu .mvform .hint{margin:0;font-size:.85rem;color:var(--text-muted)}
.ctxmenu .mvform .acts{display:flex;gap:.4rem;flex-wrap:wrap}
.ctxmenu .mvform .acts .btn{min-height:38px;justify-content:center}
.ctxmenu .mvform .status{margin:0;font-size:.9rem}
.ctxmenu .mvform .status.err{color:var(--red-text)}
.ctxmenu .qtyrow .step{width:var(--ctl);min-width:var(--ctl);height:var(--ctl);min-height:var(--ctl);
  padding:0;justify-content:center;
  border:1px solid var(--border);border-radius:var(--radius);background:var(--surface);font-size:1.15rem;
  font-weight:700;line-height:1}
.ctxmenu .qtyrow .step:hover:not(:disabled){background:var(--border)}
.ctxmenu .qtyrow .n{min-width:1.6rem;text-align:center;font-variant-numeric:tabular-nums}
/* a folded group (More on a phone): its name as a row that opens it, the chevron turning */
.ctxmenu button.ghead.fold{display:flex;align-items:center;gap:.5rem;width:100%;padding:.35rem 1rem;
  font-size:.75rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--menu-head);
  min-height:var(--ctl)}
.ctxmenu .grp{display:flex;flex-direction:column}
.ctxmenu .grp[hidden]{display:none}
.ctxmenu .fold .chev,.ctxmenu .more .chev,.ctxmenu .finbtn .chev{margin-left:auto;color:var(--text-muted);
  font-size:1.2rem;line-height:1}
.ctxmenu .fold[aria-expanded=true] .chev,.ctxmenu .more[aria-expanded=true] .chev,
.ctxmenu .finbtn[aria-expanded=true] .chev{transform:rotate(90deg)}
.ctxmenu .sub,.ctxmenu .finsub{display:flex;flex-direction:column;background:var(--surface);
  border-top:1px solid var(--border);
  border-bottom:1px solid var(--border);max-height:40vh;overflow:auto}
.ctxmenu .sub[hidden],.ctxmenu .finsub[hidden]{display:none}
.ctxmenu .sub button,.ctxmenu .finsub button{padding-left:2.4rem;min-height:34px;font-size:.95rem}
.ctxmenu .sub .on:disabled,.ctxmenu .finsub .on:disabled{color:var(--toolbar-active);font-weight:700}
.ctxmenu .off[aria-disabled=true]{color:var(--text-muted);cursor:default}
/* finger-sized on touch screens: every row, the − and + steps and the Move to list's rows */
  .ctxmenu .qtyrow{min-height:var(--ctl)}
  .ctxmenu .qtyrow .step{width:var(--ctl);min-width:var(--ctl);height:var(--ctl);min-height:var(--ctl)}
  .ctxmenu .sub button,.ctxmenu .finsub button{min-height:var(--ctl)}
  .ctxmenu .mvform input,.ctxmenu .mvform .acts .btn{min-height:var(--ctl)}
  /* the viewer's × and its − / + steppers: finger-sized (set after their own rules, so this wins) */
  .cardview .close{width:max(44px,2.4rem);height:max(44px,2.4rem);min-height:var(--ctl)}
  .cardview .acts .qtyctl button{width:var(--ctl);min-width:var(--ctl);min-height:var(--ctl)}
.deckview .c.held,.deckview .row.held{outline:3px solid var(--orange);outline-offset:2px}
/* the toast after a save (theme .toast, bottom right): the message, Undo and History */
.deck-toast{display:flex;align-items:center;gap:.75rem;flex-wrap:wrap;padding:.75rem 1rem;z-index:59;
  border-left:4px solid var(--text-muted);color:var(--text)}
.deck-toast.error{border-left-color:var(--red)} .deck-toast.warn{border-left-color:var(--orange)}
/* the note of a save sits above the card menu, which stays open for more quantity steps; a
   question ("Save anyway?") and an error sit above the card viewer too */
.deck-toast[role=alertdialog],.deck-toast.error{z-index:66}
/* a note that was there before the card menu opened goes under it (deck.js) */
.deck-toast.under-menu{z-index:57}
.deck-toast .msg{flex:1 1 10rem;min-width:0;overflow-wrap:break-word}
.deck-toast .acts{display:inline-flex;align-items:center;gap:.5rem;flex-wrap:wrap}
.deck-toast .acts button,.deck-toast .acts .btn{margin:0;min-height:34px;padding:0 .75rem}
.deck-toast .acts a:not(.btn){color:var(--orange-text);font-weight:700;text-decoration:underline}
.deck-toast .close{width:2rem;min-height:2rem;height:2rem;padding:0;top:.5rem;border:0;
  background:transparent;font-size:1.3rem;line-height:1;color:var(--text-muted)}
.deck-toast .close:hover{color:var(--text)}
/* Play on EDHPlay's note: one line per point (deck.js) */
.edhplay-toast .msg > span{display:block} .edhplay-toast .msg > span+span{margin-top:.3rem}
/* its box: the editor's printing picker (.picker below), narrow and in the middle of the
   window on a phone too (the picker is a bottom sheet there), with the import steps folded in */
.picker.edhplay-dialog{padding:1rem;align-items:center}
.picker.edhplay-dialog .pickbox{width:min(100%,30rem);max-height:100%;overflow:auto;padding:1rem 1.15rem;
  border-radius:var(--radius-panel);border-bottom:1px solid var(--border)}
.edhplay-dialog details.disclosure{margin:0;padding-top:.15rem}
/* finger-sized (44 px): the fold's summary and the box's x */
.edhplay-dialog details.disclosure > summary{min-height:var(--ctl)}
.picker.edhplay-dialog .pickbox .close{width:max(44px,2.4rem);min-height:var(--ctl);height:max(44px,2.4rem);
  margin:-.2rem -.35rem 0 0}
.edhplay-dialog .steps{margin:.15rem 0 .2rem;padding-left:1.4rem;display:flex;flex-direction:column;gap:.4rem}
.edhplay-dialog p{margin:0}
.edhplay-dialog .edhplay-state{display:flex;flex-direction:column;gap:.5rem}
.edhplay-dialog .acts{display:flex;margin-top:.25rem}
.edhplay-dialog .acts .btn{margin:0;flex:1;justify-content:center}
/* the list could not be had: the reason, and Try again beside it (a wrapped line on a phone) */
.edhplay-dialog .notice.error{display:flex;flex-wrap:wrap;align-items:center;gap:.35rem .75rem;margin:0}
.edhplay-dialog .notice.error span{flex:1 1 12rem}
.edhplay-dialog .notice.error .btn{margin:0}
@media (max-width:600px){ .deck-toast{right:.5rem;left:.5rem;bottom:.5rem;width:auto;max-width:none}
  /* while a card menu sheet is open the toast moves to the top: Undo stays in reach, and the
     sheet's own rows and forms (Mana value, Finish) are never under it */
  body:has(.ctxmenu.cs-menu) .deck-toast{bottom:auto!important;
    top:calc(50px + .5rem + env(safe-area-inset-top))} }
@media (max-width:900px){ .has-tabbar .deck-toast{bottom:calc(64px + env(safe-area-inset-bottom))} }
/* the viewer's own copies control: one fewer, the count, one more */
.cardview .acts .qtyctl{display:inline-flex;align-items:center;gap:.4rem;flex:0 0 auto}
.cardview .acts .qtyctl button{flex:0 0 auto;width:2.6rem;padding:0;font-size:1.2rem;font-weight:700}
.cardview .acts .qtyctl .n{min-width:2rem;text-align:center;font-size:1.1rem;
  font-variant-numeric:tabular-nums}
/* grid view: cards about 170 to 230 px wide, as many per row as fit (five in a 1366 px window) */
/* a column grows with the text (7.2em is under 170 px at the normal size), so at 200% a tile without
   a picture still holds a one-word name ("Terramorphic") whole (884 px, audit AU2) */
.deckview.grid .cards{--tile-max:187px;display:grid;gap:1rem;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,170px),1fr))}
@media (max-width:600px){ .deckview.grid .cards{grid-template-columns:repeat(2,minmax(0,1fr))}
  /* two a row, one when large text makes a stack too narrow for its heading's word whole (6.5em:
     "Enchantment" broke in a 155 px column at 175%, loop pass 5); a card keeps the width it has
     two a row, so the pictures keep their size (owner's Q10 B) */
  .deckview.stacks{columns:max(100px, 6.5em, var(--head-w,0px)) 2;column-gap:.75rem}
  .deckview.stacks{container-type:inline-size}
  .deckview.stacks .cards{max-width:min(calc(var(--stack-w,170px) * 1.1), calc(50cqw - .375rem))}
  .deckview.stacks > *{margin-bottom:.75rem} }
/* a stack never widens its column past the window (its header's name ellipsises; 0.7.29 fix: at
   360 px a stack's Options button sat 11 px outside the window) */
.deckview.stacks .stack{min-width:0}

/* deck stats panel */
.stats{container:stats/inline-size}
.stats .head{display:flex;justify-content:space-between;align-items:center;gap:1rem}
.stats .grid{display:grid;grid-template-columns:minmax(0,2fr) minmax(16rem,1fr);gap:1.5rem}
/* the narrowest phones at large text (a 320 px phone at 200% text leaves the panel 7em inside its
   padding): the side tables drop their cells' side padding, so a type name ("Enchantment") wraps
   whole rather than inside the word; the panel keeps its 1rem inside at every width (loop pass 4,
   A27: the stats took half of it) */
@container stats (max-width:16em){
  .stats .side table.qty td{padding-left:0;padding-right:0} .stats .side .rowbtn{margin-left:0}
  .stats .side table.qty td:last-child{padding-left:.5rem} }
.stats .lbl{font-weight:700;margin:.75rem 0 .25rem}
.cbar{display:flex;height:36px;border-radius:3px;overflow:hidden;background:var(--surface-2);gap:2px}
.cbar .seg{display:block;height:100%;clip-path:polygon(0 0,100% 0,calc(100% - 7px) 100%,0 100%);min-width:6px}
.cbar.empty{align-items:center;justify-content:center;font-size:.8rem;color:var(--text-muted)}
.seg-W{background:#f8f6d8} .seg-U{background:#92c5de} .seg-B{background:#8a8a8a} .seg-R{background:#e6948a}
.seg-G{background:#a6d8a0} .seg-C{background:#cbc2bf}
/* the colour cards share the row (auto-fit): two colours left a third of the panel empty */
.ccards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:1rem;margin-top:1rem}
.ccard{border:1px solid var(--border);border-radius:3px;padding:.75rem;background:var(--bg)}
.ccard .cname{font-weight:700;display:flex;align-items:center;gap:.4rem;margin-bottom:.25rem}
.ccard .lbl{margin:.5rem 0 .25rem;font-size:.93rem}
/* the bar holds its figure's whole line as the text grows (loop pass 4: "46%" cut at 320 px,
   root 200%) */
.pbar{position:relative;height:max(26px,calc(.8rem * 1.35 + 4px));border-radius:3px;
  background:var(--surface-2);overflow:hidden}
.pbar .fill{position:absolute;left:0;top:0;bottom:0}
.pbar b{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);font-size:.8rem;
  background:var(--surface);color:var(--text);padding:0 .35rem;border-radius:3px;
  border:1px solid var(--border)}
.ccard .sub{font-size:.8rem;color:var(--text-muted);text-align:center;margin-top:.2rem}
.stats .avg{margin:1rem 0 .25rem}
.curve{display:flex;align-items:flex-end;gap:min(.5rem,2.1vw);height:9rem;padding:.25rem 0;
  border-bottom:1px solid var(--border)}
.curve .bar{flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;
  justify-content:flex-end;height:100%;font-size:.75rem}
.curve .bar .col{display:flex;flex-direction:column-reverse;width:70%;height:var(--p);gap:2px;
  border-radius:2px 2px 0 0;overflow:hidden}
/* a box too narrow for eight control-wide columns (25.15rem: 352 px at 100%, 704 px at 200%;
   a phone; 200% text): the curve turns on its side, one
   44 px row a mana value, its button at the left and its bar growing to the right, so every bar
   and count shows and every button keeps its 44 px (loop pass 4 A3: the curve scrolled sideways
   with no cue and the 7+ bar, the tallest, was out of sight) */
.curvebox{container:curvebox/inline-size}
@container curvebox (max-width:25.15rem){
  .curvebox [data-curve]:not([hidden]){display:grid;grid-template-columns:max-content minmax(0,1fr);
    column-gap:.5rem;overflow:visible}
  .curvebox .curve,.curvebox .curveaxis{display:contents}
  .curvebox .curve .bar{grid-column:2;flex-direction:row-reverse;justify-content:flex-end;
    align-items:center;gap:.4rem;height:auto;min-height:var(--ctl);font-size:.86rem;
    border-left:1px solid var(--border)}
  .curvebox .curve .bar b{margin:0}
  .curvebox .curve .bar .col{flex-direction:row;width:var(--p);height:max(16px,1.1em);
    max-width:calc(100% - 3em);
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
/* stats controls (static/deckstats.js): Mana curve by, Bar / Pie, Lands only; a click on a chart part
   or a legend, axis or table button shows just those cards in the list above */
.statbox{min-width:0}
/* the label sits above its group at every size, never beside it on one screen and under it on
   another (pass 4, item 16: "Colors" below the chips) */
.statctl{display:flex;flex-direction:column;align-items:stretch;gap:.35rem;margin:.75rem 0 .25rem;
  font-size:.9rem}
.statctl[hidden]{display:none}
.statctl > .lbl{font-weight:700}
/* the chart's choice (the compact switch) and Lands only (a choice chip) in the shared chip row
   (.ui-chips): one row that scrolls sideways when it does not fit, never a control alone on a
   second line (UI-STANDARD; loop pass 1). Lands only sits a gap apart (polish B5) */
/* where the switch and Lands only do not fit side by side (a phone at 200% text), Lands only takes
   the next line, at the left under the switch, never hidden under a fade (loop pass 5, P39) */
.statctl > .ui-chips{flex:none;min-width:0;margin:0;align-items:center;gap:.5rem .75rem;flex-wrap:wrap;
  overflow:visible;-webkit-mask-image:none;mask-image:none}
.statctl .ui-chips > *{flex:none}
.sg{display:block;flex:1 1 0;min-height:2px;background:var(--orange);cursor:pointer}
.k1{background:#3987e5} .k2{background:#eb6834} .k3{background:#1baf7a} .k4{background:#eda100}
.k5{background:#e87ba4} .k6{background:#9085e9} .k7{background:#e34948} .k0{background:#8a8a8a}
/* the counts and the axis can't wrap: with large text on a narrow phone their gaps and type stop
   growing at a share of the screen width (min(), so 100% text is unchanged) */
.curveaxis{display:flex;gap:min(.5rem,2.1vw)}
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
/* the colour's name heads its card: the whole head line is its button (loop pass 4, A20: a
   button pulled 4 px left of its card's edge, alone on its line) */
.ccard .cname .rowbtn{font-weight:700;flex:1 1 auto;margin:0}
[data-focus].on{outline:2px solid var(--focus);outline-offset:1px}
.ooi{display:flex;gap:.4rem;align-items:baseline;margin:.75rem 0 0;font-size:.93rem}
.ooi svg{flex:none} .ooi.ok svg{color:var(--green-text)} .ooi.bad svg{color:var(--red-text)}
.ooi .pip{width:16px;height:16px;vertical-align:-3px}
.ooi .rowbtn{color:var(--link);text-decoration:underline;margin:0}
.qtyscroll{max-height:16rem;overflow:auto}
.statfocus{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;margin:.5rem 0;padding:.5rem .75rem;
  border:1px solid var(--border);border-radius:3px;background:var(--surface)}
.statfocus span{flex:1 1 12rem;min-width:0;overflow-wrap:break-word}
.statfocus button{min-height:32px}
/* .tiles/.tile/.spark: theme.py (shared with the report and history pages) */
/* the deck's tiles wrap as a row whose last line shares its width (0.7.47 polish: a grid's columns
   left a hole beside the last tiles at large text) */
.panel.stats .tiles{display:flex;flex-wrap:wrap}
.panel.stats .tiles > *{flex:1 1 min(100%,6.5rem);min-width:0}
/* four tiles go four a row, or two and two: never three and one stretched under them (loop pass 1,
   P6.2); measured in the row's own em (4 x 6.5em and three .5rem gaps) */
.panel.stats .tiles{container-type:inline-size}
@container (max-width:27.5em){ .panel.stats .tiles:has(> :nth-child(4):last-child) > *{
  flex-basis:calc(50% - .25rem)} }
/* where two tiles a row leave a value no room ("$120.78" at 200% text on a phone broke as
   "$120. / 78"), the tiles go one a row (loop pass 4, A1/A14) */
@container (max-width:16em){ .panel.stats .tiles > *, .panel.stats .tiles:has(> :nth-child(4):last-child) > *{
  flex-basis:100%} }
/* fixed columns: the numbers' column is narrow, the names have the rest, and a name breaks between
   its words ("Enchantment" stays whole at large text); only a word longer than the whole column
   (an unbroken category name) breaks inside */
table.qty{width:100%;border-collapse:collapse;font-size:.93rem}
table.qty td{padding:.3rem .25rem;border-top:1px solid var(--surface-2);overflow-wrap:break-word}
table.qty td:last-child{text-align:right;font-variant-numeric:tabular-nums;font-weight:700}
table.qty td:last-child,table.qty th:last-child{width:1%;white-space:nowrap}
/* the type and rarity tables sit in the stats panel's side without a scroller: a row's name wraps
   anywhere rather than widening the page (a 320 px phone at 200% text leaves "Enchantment" no
   room), while the odds table's scroller keeps its words whole */
.stats .side table.qty td{overflow-wrap:break-word}
.legality ul{margin:.25rem 0 0;padding-left:1.2rem} .legality .ok{color:var(--green-text);font-weight:700}
.odds{margin-top:1.25rem} .odds h3{margin:0 0 .4rem}
.odds .oddsform{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;font-size:.9rem;
  color:var(--text-muted)}
.odds .oddsform select:not(.msel-native),.odds .oddsform .msel-btn,.odds .oddsform input{height:2rem;
  padding:.25em .4rem;
  font-size:1rem;width:auto;min-width:6rem;flex:none}
.odds .oddsform .msel-btn{padding-right:1.5rem;background-position:right .5rem center}
/* a long choice (Group by) never runs past the panel on a narrow phone with large text; the hidden
   native select behind a script-drawn one keeps the theme's 1 px size (it used to get 6rem here) */
.odds .oddsform select:not(.msel-native),.odds .oddsform .msel,.odds .oddsform .msel-btn{max-width:100%}
.odds .oddsform input{width:4rem;min-width:4rem}
.odds .qtyscroll{margin-top:.5rem}
/* a panel too narrow for the sentence's first words on one line (320 px at 200% text: "At least"
   alone on its line, the rest of it empty) gives its two choices whole lines of their own, the
   words and numbers between them on the lines between (loop pass 2, found by the width sweep) */
.odds{container-type:inline-size}
@container (max-width:16em){
  .odds .oddsform > :is(.msel,select:not(.msel-native)){flex:1 1 100%}
  .odds .oddsform .msel-btn{width:100%} }
.odds .oddstable th{text-align:left;padding:.3rem .25rem;font-size:.85rem;color:var(--text-muted)}
.odds .oddstable td:nth-child(2),.odds .oddstable td:nth-child(3),
.odds .oddstable th:nth-child(2),.odds .oddstable th:nth-child(3){text-align:right;white-space:nowrap;
  width:1%}
.odds .oddstable th{text-align:left;font-weight:600;color:var(--text-muted);font-size:.8rem}
.odds .oddstable th:last-child{text-align:right}
/* the group's name wraps, as the category's heading does for the same name (loop pass 4, A2: it
   ended in "…"), and Qty and Odds always stay in view: no sideways scroller here (loop pass 2,
   Q7.3: a long unbroken name pushed them out of the table's box); a word longer than the cell
   breaks rather than widen it */
.odds .qtyscroll{overflow-x:hidden}
/* Qty and Odds as wide as their numbers (width 1%, no wrap), the name the rest of the row: its
   max-width 0 lets the cell give way instead of widening the table */
.odds .oddstable{width:100%}
.odds .oddstable td:first-child{white-space:normal;overflow-wrap:break-word;max-width:0;width:100%}
/* a panel too narrow for a type name ("Enchantment") beside Qty and Odds (a phone at 200% text):
   each row's name takes its own line and its numbers go under it, at the right, so the name wraps
   whole (the owner's pass-4 answer Q4: no break inside a word); only a longer unbroken name breaks */
@container stats (max-width:16em){
  .odds .oddstable{display:grid;grid-template-columns:minmax(0,1fr) auto auto;column-gap:.5rem}
  .odds .oddstable :is(thead,tbody,tr){display:contents}
  .odds .oddstable :is(td,th):first-child{grid-column:1 / -1;max-width:none;width:auto}
  .odds .oddstable :is(td,th):nth-child(2){grid-column:2}
  .odds .oddstable :is(td,th):nth-child(n+2){width:auto} }
.checks ul{list-style:none;margin:.25rem 0 0;padding:0} .checks li{display:flex;gap:.4rem;
  align-items:baseline;
  padding:.2rem 0;border-top:1px solid var(--border)} .checks li:first-child{border-top:0}
.checks li b{flex:none} .checks li span{color:var(--text-muted);overflow-wrap:break-word;min-width:0}
.checks li:has(> .chk-list){flex-wrap:wrap}
.checks li > .chk-list{flex-basis:100%;margin:.15rem 0 0}
.checks li > .chk-list p{margin:.35rem 0 0;color:var(--text-muted);overflow-wrap:break-word}
/* large text on a narrow phone: the value goes under its label instead of past the panel, and the
   label stays beside its icon (it breaks inside a word only if that word alone is too wide). The
   value keeps its place beside the label, wrapping inside it, while at least 6rem is left there */
.checks li{flex-wrap:wrap;column-gap:min(.4rem,2vw)} .checks li svg{flex:none}
.checks li span{flex:1 1 6rem}
.checks li b{flex:0 1 auto;min-width:0;overflow-wrap:break-word}
.checks li.ok svg{color:var(--green-text)} .checks li.bad svg{color:var(--red-text,#d33)}
@media (max-width:1000px){ .stats .grid{grid-template-columns:minmax(0,1fr)} }
/* at a large text size the two columns end far apart (533 px of empty side column on a laptop at
   200%): the panel takes one column below 48em of its own text (pass 4, item 23) */
@container stats (max-width:48em){ .stats .grid{grid-template-columns:minmax(0,1fr)} }

.description{font-size:1.143rem} .description .empty{color:var(--text-muted)}

/* deck list (deckLink grid: thumbnail with colour bar, info block, tags strip) */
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
@media (max-width:600px){ .listbar .controls{grid-template-columns:minmax(0,1fr)} }
/* the list couldn't be read: the reason and Try again, a full-size touch target */
.decks-unreadable p{margin:0}
.decks-unreadable .actions .btn{min-height:var(--ctl)}
/* minmax(0,1fr), never 1fr: a long deck name (the "Copy of - …" names the app itself makes) must shrink
   and ellipsise inside its tile, not widen the track and scroll the page sideways. */
ul.decklist.grid{--tile-max:242px;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,220px),1fr));gap:25px;
  margin-bottom:1.25rem}
@media (max-width:600px){ ul.decklist.grid{gap:1rem} }
ul.decklist .deck,ul.decklist .deck a,ul.decklist .info{min-width:0}
ul.decklist .deck a{display:flex;flex-direction:column;color:var(--text);text-decoration:none;
  border-radius:5px;overflow:hidden;border:1px solid var(--border);background:var(--surface)}
ul.decklist .deck.selected a{outline:2px solid var(--orange)}
/* the picture's height, S 140, M 175, L 220 px (theme.py); the ⋮ is placed under it (menus.py) */
ul.decklist{--deck-thumb:175px}
ul.decklist .thumb{position:relative;display:block;height:var(--deck-thumb);container-type:size;
  background:var(--surface-3) center/cover no-repeat;
  overflow:hidden;transition:transform .2s ease}
ul.decklist .thumb::after{content:'';position:absolute;inset:0;
  background:linear-gradient(to bottom,rgba(0,0,0,0) 55%,var(--surface) 100%)}
ul.decklist .deck a:hover .thumb{transform:scale(1.02)}
ul.decklist .thumb .ini{display:none;position:absolute;inset:0;align-items:center;justify-content:center;
  font-size:min(4rem,60cqb);font-weight:900;color:rgba(255,255,255,.6)}
ul.decklist .thumb.noart .ini{display:flex}
ul.decklist .thumb.noart{background:linear-gradient(135deg,#3a3a3a,#1f1f1f)}
/* the initial and the card count read at 4.5:1 or better over both ends of the gradient and over
   a white picture (0.7.46 full review, D, F11: .25 and .55 were under it). On a no-art tile the
   fade to the page starts lower, under the initial: in the light theme it fades to near white,
   and the initial's lower half sat on it */
ul.decklist .thumb.noart::after{background:linear-gradient(to bottom,rgba(0,0,0,0) 72%,var(--surface) 100%)}
ul.decklist .thumb .views{position:absolute;left:.5rem;top:.5rem;font-size:.857rem;color:#fff;
  background:rgba(0,0,0,.65);padding:.1rem .4rem;border-radius:3px;z-index:1}
ul.decklist .thumb .cbar{position:absolute;left:0;right:0;bottom:0;height:15px;border-radius:0;z-index:1;
  gap:0}
ul.decklist .thumb .cbar.empty{display:none}
ul.decklist .info{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;min-height:75px;
  padding:.5rem .75rem}
ul.decklist .info .text{display:flex;flex-direction:column;min-width:0;gap:.1rem;flex:1 1 8rem}
/* a deck's name: up to two lines, then an ellipsis (one line cut "Meren Graveyard Value" to
   "Meren Grave…" on a computer's tiles) */
ul.decklist .info .name{font-size:1.143rem;font-weight:700;overflow-wrap:break-word}  /* whole (Q3) */
ul.decklist .deck a:hover .name{text-decoration:underline}
ul.decklist .info .fmt,ul.decklist .info .sub{font-size:.86rem;color:var(--text-muted);
  overflow-wrap:break-word;min-width:0;max-width:100%}
ul.decklist .info .name{overflow-wrap:break-word}
/* the ⋮ is drawn one way on every screen: beside the name, or on its own line under it where the
   name's longest word needs the room (static/topbar.js wide-word), never moved onto the picture in
   narrow tiles (loop pass 5, P19: a round ⋮ on the picture at fold-600 to 720 at 200%, beside the
   name elsewhere; COHESION "the same function never has two looks") */
ul.decklist{container:dlist / inline-size}
ul.decklist.grid .deck{container:dtile / inline-size}
ul.decklist .tags{display:flex;flex-wrap:wrap;gap:.35rem;padding:.4rem .75rem;min-width:0;
  border-top:1px solid var(--border-soft);
  font-size:.86rem;color:var(--text-muted);min-height:2rem;align-items:center}
/* a tag longer than the row goes on more lines, whole: never cut at the row's edge (final audit
   N13) nor with an ellipsis (polish, check on c246456a) */
ul.decklist .tags .pill{max-width:100%;white-space:normal;overflow-wrap:break-word;
  display:inline-block;vertical-align:middle}
ul.decklist.list .deck a{flex-direction:row;align-items:center}
ul.decklist.list .thumb{width:90px;height:60px;flex:none}
ul.decklist.list .thumb .ini{font-size:min(1.5rem,55cqb)} ul.decklist.list .thumb .views{display:none}
/* the words ask for 12 em of their own text: at 200% text on a phone they go under the picture
   and keep the row's width, so a deck's name wraps between words (re-audit, 320 px) */
ul.decklist.list .info{flex:1 1 12em;min-height:0}
/* beside a wide row the tags are a column of their own, 40% wide (30% wrapped a 56-letter tag at
   1280 px), its chips starting at the column's left edge on every row (polish AJ1: it was as wide
   as its chips, so a row with short tags started them further right) */
ul.decklist.list .tags{border-top:0;flex:0 0 40%;max-width:40%;justify-content:flex-start}
@media (max-width:600px){ ul.decklist.list .deck a{flex-wrap:wrap}
  ul.decklist.list .tags{max-width:none;flex-basis:100%;border-top:1px solid var(--border-soft)}
  ul.decklist.list .tags:empty{display:none} }
/* the same where the row is narrow for its text (a Fold, a small computer window or large text):
   the tags under the name, the whole row wide, so the name and the tags' words keep their lines
   (polish, check on c246456a: tags show whole names on more lines; a 30% column left a tag a
   quarter of a 609 px row, three lines for one name, on 2995cc23) */
ul.decklist.list .deck{container-type:inline-size}
@container dlist (max-width:64em){ ul.decklist.list .deck a{flex-wrap:wrap}
  ul.decklist.list .tags{max-width:none;flex-basis:100%;border-top:1px solid var(--border-soft)}
  ul.decklist.list .tags:empty{display:none} }
ul.decklist.list .deck{margin-bottom:.5rem}

.picker{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;
  background:rgba(0,0,0,.78);padding:1.5rem;-webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
.picker[hidden]{display:none}
.picker .pickbox{width:min(100%,64rem);max-height:100%;display:flex;flex-direction:column;gap:.5rem;
  background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-panel);padding:1.25rem;
  box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:hidden}
.picker .pickbox .head{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem}
.picker .pickbox .head h2{margin:0;font-size:1.3rem;overflow-wrap:break-word}
.picker .pickbox .close{flex:none;margin:0;width:2.4rem;min-height:2.4rem;height:2.4rem;font-size:1.5rem;
  line-height:1;font-weight:400;border-radius:50%}
.picker .status{margin:0}
@media (max-width:700px){
  .picker{padding:0;align-items:flex-end;-webkit-backdrop-filter:none;backdrop-filter:none}
  .picker .pickbox{width:100%;max-height:94vh;border-radius:var(--radius-panel) var(--radius-panel) 0 0;
    border-bottom:0;padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom))} }
/* The printing picker (static/printpick.js), shared by the deck page's card menu and the deck
   editor: a dialog themed like the card viewer, a bottom sheet on a phone. The list of tiles
   scrolls on its own; beside it on a wide screen the preview shows the pointed-at printing
   whole, and below 900px the preview is a sheet over the list, opened by a tap. */
.printpick{position:fixed;inset:0;z-index:62;display:none;align-items:center;justify-content:center;
  background:var(--scrim-strong,rgba(0,0,0,.78));padding:1.5rem;
  padding-top:max(1.5rem,var(--bar-room,60px));  /* below the top bar, as the viewer (P14) */
  -webkit-backdrop-filter:blur(3px);backdrop-filter:blur(3px)}
/* opened from a box (the Add a card preview's Printing): over the box and its scrim (theme.py) */
body:has(.mtgbox-scrim) .printpick{z-index:98}
.printpick.open{display:flex}
html.printpick-open{overflow:hidden}
.printpick .ppbox{position:relative;width:min(100%,76rem);height:min(100%,56rem);display:flex;
  flex-direction:column;gap:.6rem;background:var(--surface);color:var(--text);border:1px solid var(--border);
  border-radius:var(--radius-panel);padding:1.25rem;box-shadow:0 12px 40px rgba(0,0,0,.5);overflow:auto;
  animation:cardin .16s ease-out;container-type:inline-size}
@media (prefers-reduced-motion:reduce){ .printpick .ppbox{animation:none} }
.printpick .pphead{display:flex;justify-content:space-between;align-items:flex-start;gap:1rem;min-width:0;
  flex:none}
/* the heading shrinks towards 1rem (never under it) where the box is narrow for its words (a
   phone at 200% text), so a word such as Printings stays whole beside the × */
.printpick .pphead h2{margin:0;font-size:min(1.3rem,max(1rem,8cqi));line-height:1.25;overflow-wrap:break-word;
  min-width:0}
.printpick .close{flex:none;margin:0;width:2.4rem;min-height:2.4rem;height:2.4rem;font-size:1.5rem;
  line-height:1;font-weight:400;border-radius:50%}
.printpick .pptools{display:flex;flex-direction:column;gap:.5rem;flex:none;min-width:0}
/* the set filter's hint whole at large text on a phone (confirmation P-5, P-19) */
.printpick .pptools #pp-q{padding-left:.5em;padding-right:.5em}
.printpick .ppsearch{display:flex;gap:.5rem;min-width:0}
.printpick .ppsearch input{flex:1 1 auto;min-width:0;width:auto;margin:0}
/* the filter box: a filter icon inside it, on the left */
.printpick .ppq{position:relative;display:flex;flex:1 1 10rem;min-width:0}
.printpick .ppq svg.i{position:absolute;left:.75rem;top:50%;transform:translateY(-50%);
  width:max(18px, 1.2857em);height:max(18px, 1.2857em);
  color:var(--text-muted);pointer-events:none}
.printpick .ppq input{width:100%;padding-left:calc(.75rem + max(18px, 1.2857em) + .4rem)}
.printpick .ppfiltbtn{display:none;margin:0;flex:none}
/* the chips: All, Different art, In my binder (mockup screen 3); on a phone the row scrolls sideways */
.printpick .ppscope{display:flex;gap:.5rem;min-width:0;overflow-x:auto;padding:1px 0}
.printpick .ppscope .ui-chip{margin:0;min-width:var(--ctl);justify-content:center}
/* the card size switch (0.7.29) keeps its size; on a narrow phone it wraps under the search */
.printpick .ppsearch{flex-wrap:wrap}
.printpick .ppsearch input{flex-basis:10rem}
.printpick .ppsearch .sizeseg{flex:none}
.printpick .ppfilters{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,8em),1fr));gap:.5rem;
  align-items:center;min-width:0}
.printpick .ppfilters select,.printpick .ppfilters .msel-btn{width:100%;min-width:0;margin:0}
.printpick .ppall{margin:0;font-size:.93rem;line-height:1.3}
.printpick .ppstatus{margin:0;font-size:.93rem;color:var(--text-muted);flex:none;display:flex;flex-wrap:wrap;
  align-items:center;gap:.5rem}
.printpick .ppstatus.error{color:var(--text)}
.printpick .ppstatus .btn{margin:0}
/* the as-of note of an answer from the gateway's copy of the printings: the notice strip, its
   words muted and plain (a date, not a warning); hidden with a live answer */
.printpick .ppasof{margin:0;flex:none;font-size:.93rem;font-weight:400;color:var(--text-muted);
  padding:.5rem .75rem}
.printpick .ppasof[hidden]{display:none}
.printpick .ppmain{flex:1 1 auto;min-height:0;display:grid;grid-template-columns:minmax(0,1fr) 21rem;
  grid-template-rows:minmax(0,1fr);gap:1rem;min-height:12rem}
.printpick .ppscroll{overflow:auto;min-height:0;overscroll-behavior:contain;padding:3px}
.printpick .ppgrid{--tile-max:165px;list-style:none;margin:0;padding:0;display:grid;
  grid-template-columns:repeat(auto-fill,minmax(min(100%,150px),1fr));gap:.75rem}
.printpick .ppgrid li{min-width:0;display:flex}
.pptile{position:relative;display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;
  gap:.4rem;width:100%;height:auto;min-width:0;margin:0;padding:.4rem;border:2px solid var(--border-soft);
  border-radius:8px;background:var(--surface-2);color:var(--text);text-align:left;font-weight:400;
  cursor:pointer}
.pptile:hover{border-color:var(--orange);background:var(--surface-2);color:var(--text)}
.pptile:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.pptile.current,.pptile.picked{border-color:var(--orange)}
.pptile.on{border-color:var(--orange);box-shadow:0 0 0 2px var(--orange)}
.pptile .ppimg{display:block;width:100%;aspect-ratio:5/7;border-radius:4.5%;overflow:hidden;
  background:var(--surface-3)}
.pptile .ppimg img{display:block;width:100%;height:100%;object-fit:cover}
.pptile .ph,.pppreview .ph{display:flex;align-items:center;justify-content:center;width:100%;height:100%;
  padding:.5rem;text-align:center;font-weight:700;color:var(--text-muted);overflow-wrap:break-word}
/* (in one column as wide as the box: a word wider than the picture, which keeps its size at 200%
   text, breaks inside it, never cut at its edge) */
.pptile .ph,.pppreview .ph{display:grid;grid-template-columns:minmax(0,1fr);align-content:center;
  box-sizing:border-box}
.pptile .ppcap{display:flex;flex-direction:column;gap:.2rem;min-width:0}
.pptile .ppsetname{font-weight:700;font-size:.9rem;line-height:1.25;overflow-wrap:break-word}
.pptile .ppcode{font-size:.82rem;color:var(--text-muted);font-variant-numeric:tabular-nums;
  overflow-wrap:break-word}
.pptile .ppprice{font-weight:700;font-size:.9rem;font-variant-numeric:tabular-nums}
.pptile .ppprice.none{font-weight:400;color:var(--text-muted)}
.pptile .ppmark{position:absolute;top:.7rem;left:.7rem;padding:.1rem .55rem;border-radius:1rem;
  background:var(--orange);color:var(--on-orange);font-size:.78rem;font-weight:700;box-shadow:var(--shadow)}
.ppchips{display:flex;flex-wrap:wrap;gap:.25rem}
.ppchip{display:inline-block;padding:.05rem .45rem;border-radius:1rem;border:1px solid var(--border);
  background:var(--surface);color:var(--text);font-size:.76rem;line-height:1.45}
.ppchip.ppflag{border-color:var(--orange);color:var(--orange-text);font-weight:700}
.ppchip.ppmine{border-color:var(--orange);font-weight:700}
.pptile.compact{padding:.2rem;gap:.15rem;border-radius:6px;border-color:transparent}
.pptile.compact.current{border-color:var(--orange)}
.pptile.compact .ppcode{font-size:.7rem;overflow-wrap:break-word;
  text-align:center}
.printpick .ppempty{display:flex;flex-direction:column;align-items:flex-start;gap:.5rem;padding:1rem 0}
.printpick .ppempty p{margin:0}
.printpick .ppempty .btn{margin:0}
.printpick .ppempty[hidden],.printpick .ppmore[hidden]{display:none}
.printpick .ppmore{display:flex;justify-content:center;padding:1rem 0 .5rem}
.printpick .ppmore .btn{margin:0}
.printpick .pppreview{min-height:0;overflow:auto;overscroll-behavior:contain;display:flex;
  flex-direction:column;
  gap:.75rem;border-left:1px solid var(--border-soft);padding:0 .25rem 0 1rem}
.pppreview .ppbig{width:100%;max-width:18rem;align-self:center;flex:none}
.pppreview .ppbig img,.pppreview .ppbig .ph{display:flex;width:100%;aspect-ratio:5/7;border-radius:4.5%;
  object-fit:cover;background:var(--surface-2)}
.pppreview .ppinfo{display:flex;flex-direction:column;gap:.4rem;min-width:0}
.pppreview h3{margin:0;font-size:1.15rem;line-height:1.25;overflow-wrap:break-word}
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
.pppreview .ppfin{display:inline-flex;align-items:center;gap:.4rem;min-height:var(--ctl);cursor:pointer}
.pppreview .ppfin input{margin:0;width:1.1rem;height:1.1rem;accent-color:var(--orange)}
.pppreview .ppacts{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.5rem}
.pppreview .ppacts button{margin:0;flex:1 1 auto}
.pppreview .ppback{display:none}
.pppreview .pphint{margin:0}
@media (max-width:899.98px){
  .printpick .ppmain{grid-template-columns:minmax(0,1fr);position:relative}
  /* the preview covers the list (the heading and its Close button stay); the search and filters
     step aside meanwhile */
  .printpick .pppreview{display:none;position:absolute;inset:0;z-index:2;background:var(--surface);
    border:0;border-radius:0;padding:.25rem .25rem env(safe-area-inset-bottom)}
  .printpick .ppbox.previewing .pppreview{display:flex}
  .printpick .ppbox.previewing .pptools,.printpick .ppbox.previewing .ppstatus,
  .printpick .ppbox.previewing .ppasof{display:none}
  .printpick .pppreview .ppback{display:inline-flex}
  .pppreview .ppbig{max-width:min(20rem,72%)}
  .printpick .ppfilters{grid-template-columns:repeat(2,minmax(0,1fr))}
  .printpick .ppall{grid-column:1 / -1} }
@media (max-width:700px){
  .printpick{padding:0;align-items:flex-end;-webkit-backdrop-filter:none;backdrop-filter:none}
  .printpick .ppbox{width:100%;height:94vh;height:94dvh;
    border-radius:var(--radius-panel) var(--radius-panel) 0 0;
    border-bottom:0;padding:.75rem .75rem calc(.75rem + env(safe-area-inset-bottom))}
  .printpick .ppgrid{--tile-max:153px;grid-template-columns:repeat(auto-fill,minmax(min(100%,139px),1fr));
    gap:.5rem} }
@media (max-width:599.98px){
  .printpick .ppfiltbtn{display:inline-flex}
  .printpick .ppfilters:not(.open){display:none} }
/* finger-sized on a touch screen (44 px) */
  /* the stats panel's buttons that pick out cards (colours, types, keywords), the curve's axis
     buttons, the legend and the dialog strip's buttons: 44 px, set here, after their own rules
     above, so the touch size wins */
  .rowbtn,.curveaxis .mv,.slegend button{min-height:var(--ctl)}
  .rowbtn{min-width:var(--ctl)}
  /* the curve's eight axis buttons share the box's width with no gap, each at least 44 px wide; a
     box narrower than that turns the curve on its side (above), never a sideways scroll */
  .curveaxis{gap:0}
  .curveaxis .mv{min-width:var(--ctl)}

  /* the curve's axis buttons share the box's width (a phone's 320 px holds no eight 44 px
     columns without a sideways scroll): 44 px high, as wide as the box lets them; the stack
     handle keeps its 28 px drawing inside the 44 px finger area its ::before draws */
  .deck-toast .acts button,.deck-toast .acts .btn{min-height:var(--ctl)}
  .deck-toast .close{width:var(--ctl-icon);height:var(--ctl);min-height:var(--ctl)}
  .printpick .close{width:max(44px,2.4rem);min-height:var(--ctl);height:max(44px,2.4rem)}
  .printpick input[type=search],.printpick select{height:auto;min-height:var(--ctl)}
  .printpick .msel-btn{min-height:var(--ctl)}
  .printpick .ppfiltbtn,.printpick .ppacts button,.printpick .ppmore .btn,.printpick .ppempty .btn,
  .printpick .ppstatus .btn{min-height:var(--ctl)}
  .printpick .ppall{min-height:var(--ctl)}
  .bulkbar .histtools button,.bulkbar .btn-ghost.small{min-height:var(--ctl)}
/* The card viewer's actions and links as grouped lists, the Account page's iOS rows (the owner, 0.7.46
   checklist: the menu a tap on a card opens "needs a revision with all of our current UI
   standards"): Printings, then the deck's actions (Copies − n +, Move to…, Add to binder,
   Remove from deck last in red), then Rulings, Price history and the sites. Each row
   is 48 px, its words at the left; no pile of bordered buttons. */
.cardview .printrow,.cardview .more,.cardview .acts{border:1px solid var(--border-soft);border-radius:14px;
  background:var(--surface-2)}
.cardview .printrow{min-height:48px;padding:.35rem 1rem}
.cardview .printrow .txt{flex:1 1 auto;min-width:0;display:flex;flex-wrap:wrap;align-items:baseline;
  gap:.15rem .6rem}
/* large text: the printing's set and rarity go under the label rather than one letter a line */
.cardview .printrow .val{flex:1 1 7em}
.cardview .printrow:hover,.cardview .printrow:focus-visible{border-color:var(--border-soft);
  background:var(--surface-3)}
.cardview .more,.cardview .acts{display:flex;flex-direction:column;flex-wrap:nowrap;gap:0;padding:0;
  overflow:hidden}
.cardview .more > *,.cardview .acts > *{display:flex;align-items:center;justify-content:flex-start;gap:.6rem;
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
/* each row 48 px (44 px at least on a touch screen): the viewer's own .btn.small rules (40 px) must
   not win over the row's height */
.cardview .more > :is(a,button,.btn),.cardview .acts > :is(a,button,.btn){min-height:48px;height:auto}
/* large text (the window under 22 of its own ems: 200% on a phone, a narrow window at 150%; or
   a viewer 600 px or wider but under 36 rem, where the picture's 14 and the text's 16 rem columns
   do not fit beside each other: an open Fold at 200% ran the text column off the viewer's right
   edge, 0.7.48. The viewer is the window less its 3 rem of padding above 700 px, so the bound is
   600 px, not 701; at 100% text 36 rem is 576 px and this never fires. A laptop at 200% kept two
   columns with the formats one a line (pass 4, item 24): a viewer of 653 px and up (wider than
   any window of 700 px or less at 100%)
   under 44 rem too, which 100% text never reaches either): the picture, the
   name and the rows one under another, each the full width, so no word breaks in two beside the
   picture (0.7.47 UI sweep: "Tyrant", "Creature", "Mythic") */
.cardview{container-type:inline-size}
/* a sheet wide enough for the card's words beside its picture (an open Fold's 600-700 px at the
   usual size): the marks and the card's text sit beside the picture under the name, not a band of
   empty room there with the text under the picture (pass 4, item 24); Printings and the rows below
   take the full width */
@media (max-width:700px){
  /* (never where the sheet stacks below: both at once put the picture in a 0 px column, 125% text
     on a 600 px split Fold) */
  @container (min-width:30em) and (not ((min-width:600px) and (max-width:36rem)))
      and (not ((min-width:653px) and (max-width:44rem))){
    .cardview .info{display:contents}
    .cardview .pane{grid-column:1;grid-row:1 / span 4}
    .cardview .head{grid-column:2;grid-row:1}
    .cardview .info > .pv-marks,.cardview .info > .cardtext{grid-column:2}
    .cardview .info > :not(.pv-marks):not(.cardtext){grid-column:1 / -1}
    /* the picture's spare height goes to an empty fourth row, not between the name and the text */
    .cardview .box{grid-template-rows:min-content min-content min-content auto;grid-template-areas:none;
      align-content:start} } }
@container (max-width:22em) or ((min-width:600px) and (max-width:36rem))
  or ((min-width:653px) and (max-width:44rem)){
  .cardview .box{grid-template-columns:minmax(0,1fr);grid-template-rows:auto;
    grid-template-areas:'head' 'pic' 'info';overflow:auto;overscroll-behavior:contain}
  .cardview .info{overflow:visible}
  /* Legal in under its label, the full width, rather than one format a line beside it */
  .cardview .facts dd.legal{grid-column:1 / -1}
  .cardview .pane{width:min(100%,224px);justify-self:center}
  /* on a phone the picture keeps the width it has beside the name at 100% (44% of the sheet less
     its 10.5 px sides), so only the words grow (loop pass 5, P3; owner's answer Q10) */
  @media (max-width:700px){ .cardview .pane{width:min(100%,calc((100vw - 21px) * .44))} }
  /* the name starts at the left edge, Close at the right end, as at every other size (loop pass 4,
     A36: the phone sheet's flex-end pushed a short name right at 200%) */
  .cardview .head{flex-direction:row;align-items:flex-start;justify-content:space-between}
  .cardview .head h3{flex:1 1 auto;align-self:auto} }
/* (the grid keeps its columns at any text size: a card's picture keeps its size, loop pass 5, P3;
   a name word longer than its whole line may break, UI-STANDARD Text) */
.deckview.grid{container-type:inline-size}
/* what can be done with the card comes before where to read more about it */
.cardview .info > .acts{order:1}.cardview .info > .more,.cardview .info > .rulings,
.cardview .info > .prices{order:2}
.cardview .acts .btn-outline-danger{order:99;color:var(--danger-text);font-weight:700}
/* the red row lights up rather than darkens: red on the grey hover face was 3.6:1 (a tap leaves
   the row hovered on a phone) */
.cardview .acts .btn-outline-danger:hover,.cardview .acts .btn-outline-danger:focus-visible{
  color:var(--danger-text);background:var(--surface)}
/* Copies: the word at the left, − n + at the right of its row */
.cardview .acts .qtyctl{display:flex;flex:none;flex-wrap:wrap;align-items:center;gap:.5rem;max-width:100%}
.cardview .acts .qtyctl::before{content:"Copies";flex:1 1 auto}
/* − n + stay together; where the row has no room beside "Copies" they take the next line at its
   right end, whole (loop pass 5, P15: the + was cut at the viewer's edge at 360 px, 200%) */
.cardview .acts .qtyctl > .steps{display:inline-flex;align-items:center;gap:.4rem;flex:none;margin-left:auto}
.cardview .acts .qtyctl button{display:inline-flex;align-items:center;justify-content:center;width:var(--ctl);
  min-width:var(--ctl);height:var(--ctl);min-height:var(--ctl);padding:0;border:1px solid var(--border);
    border-radius:10px;
  background:var(--surface);font-size:1.2rem;font-weight:700}
/* 44 x 44 on every screen, a mouse's too (loop pass 4, A29: 44 x 36 at a laptop) */
.cardview .rulings{border-top:0}
/* Rulings and Price history open under their own row, inside the group (0.7.48: the answer showed
   at the bottom of the viewer, away from the row the owner tapped), with a chevron that turns */
.cardview .more > .rulings{display:block;min-height:0;padding:.6rem 1rem .75rem;background:var(--surface);
  color:var(--text);font-size:.92rem}
.cardview .more > .rulings[hidden]{display:none}
.cardview .more > .rulings p{margin:.15rem 0}
.cardview .more > .rulings .btn{min-height:var(--ctl);margin:.4rem 0 0}
.cardview .more > .cv-disc::after{content:"";flex:none;margin-left:auto;width:.5rem;height:.5rem;
  border:solid var(--text-muted);border-width:0 2px 2px 0;transform:rotate(-45deg);
  transition:transform .15s ease}
.cardview .more > .cv-disc[aria-expanded=true]::after{transform:rotate(45deg)}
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
