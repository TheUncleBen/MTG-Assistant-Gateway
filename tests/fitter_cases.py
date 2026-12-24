from __future__ import annotations

from typing import NamedTuple

HYPHEN = "\u2011"
NBSP = "\u00a0"


class Case(NamedTuple):
    name: str
    html: str
    line: str
    spare: float
    lines: tuple[str, ...]
    where: str = "both"


CASES = (
    Case(
        "lone last word takes a word with it",
        "<p id='t'>Every deck keeps its commander here</p>",
        "Every deck keeps its commander",
        2,
        ("Every deck keeps its", "commander here"),
    ),
    Case(
        "a pair half a pixel too wide stays apart",
        "<p id='t'>My Planeswalkers commander</p>",
        "Planeswalkers commander",
        0.3,
        ("My Planeswalkers", "commander"),
    ),
    Case(
        "a pair with half a pixel to spare is kept together",
        "<p id='t'>My Planeswalkers commander</p>",
        "Planeswalkers commander",
        0.9,
        ("My", "Planeswalkers commander"),
    ),
    Case(
        "a long last pair is never broken inside a word",
        "<h2 id='t'>Superfriends Planeswalkers</h2>",
        "Planeswalkers",
        3,
        ("Superfriends", "Planeswalkers"),
    ),
    Case(
        "a hyphenated card name stays whole where it fits",
        "<div id='t'><span data-card='Elder Deep-Fiend'>Elder Deep-Fiend</span></div>",
        "Elder Deep-",
        3,
        ("Elder", "Deep-Fiend"),
        "page",
    ),
    Case(
        "a hyphenated card name wider than its line breaks at the hyphen",
        "<div id='t'><span data-card='Shadow-Superfriend'>Shadow-Superfriend</span></div>",
        "Shadow-Superfriend",
        -1,
        ("Shadow-", "Superfriend"),
        "page",
    ),
    Case(
        "a number keeps its unit",
        "<p id='t'>Archangel has 12 cards</p>",
        "Archangel has 12",
        3,
        ("Archangel has", "12 cards"),
    ),
    Case(
        "a number and unit wider than the line are not glued",
        "<div id='t'><p>1234567 categories</p></div>",
        "1234567 categories",
        -1,
        ("1234567", "categories"),
    ),
    Case(
        "a dot never starts a line",
        "<p id='t'>Commander decks \u00b7 Blue</p>",
        "Commander decks",
        2,
        ("Commander", "decks \u00b7 Blue"),
    ),
    Case(
        "a heading count stays with the last word",
        "<h1 id='t'>Your whole collection <span class='cn'>10</span></h1>",
        "Your whole collection",
        2,
        ("Your whole", "collection 10"),
        "page",
    ),
    Case(
        "a heading count is never broken inside itself",
        "<h1 id='t'>Your collection <span class='cn'>10</span></h1>",
        "collection 10",
        -1,
        ("Your", "collection", "10"),
        "page",
    ),
    Case(
        "a full stop stays with its link",
        "<p id='t'>Open the address <a href='#' style='display:inline-block'>gateway</a>.</p>",
        "Open the address gateway",
        1,
        ("Open the address", "gateway."),
        "page",
    ),
    Case(
        "a card badge follows the last word of the title",
        "<div class='head' id='t'><h1>Sample Commander Deck</h1><span class='badge'>Applied</span></div>",
        "Sample Commander Deck",
        2,
        ("Sample", "Commander DeckApplied"),
        "card",
    ),
    Case(
        "a card badge that does not fit leaves the title whole",
        "<div class='head' id='t'><h1>Superfriends Planeswalkers</h1>"
        "<span class='badge'>Applied</span></div>",
        "Planeswalkers",
        3,
        ("Superfriends", "Planeswalkers", "Applied"),
        "card",
    ),
)
