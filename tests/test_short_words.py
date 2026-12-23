"""The owner's approved short words (12-23): the only labels that may show a short text, each only
on its own page, and the checks allow exactly these pairs."""

import re
from pathlib import Path

import mtg_gateway
from tests import ui_matrix

STATIC = Path(mtg_gateway.__file__).resolve().parent / "static"

APPROVED = {
    ("Read the thread on Archidekt", "Read on Archidekt"),
    ("Post comment", "Post"),
    ("Apply these changes to Archidekt", "Apply changes"),
    ("Reject this proposal", "Reject"),
    ("Download the ChatGPT plugin (ZIP)", "Download plugin (ZIP)"),
    ("Download the icon (PNG)", "Download icon (PNG)"),
    ("Download the skill (ZIP)", "Download skill (ZIP)"),
    ("New thread on Archidekt", "New thread"),
    ("Save Archidekt and Scryfall pacing", "Save pacing"),
    ("Save deck sync", "Save sync"),
    ("Copy a request for your assistant", "Copy request"),
    ("Ask your assistant to change it", "Ask your assistant"),
    ("Copy as Markdown", "Copy Markdown"),
    ("Paste a decklist instead", "Paste a list"),
    ("Make it public\u2026", "Make public\u2026"),
    ("Test a pasted list", "Test a list"),
    ("Remove from deck", "Remove"),
    ("See its card model", "Card model"),
    ("Review the cards", "Review cards"),
    ("Open the deck", "Open deck"),
    ("See the cards", "See cards"),
    ("Set in your stack", "In your stack"),
}
REFUSED = (
    "Keep the package's categories",
    "Email and alerts on Archidekt",
    "Save watchlists and prices",
    "Recently added",
    "Automatic (Archidekt picks)",
    "Results may look better",
    "Results may look worse",
    "Small effect either way",
    "High when it adds more than 10 cards.",
    "The solo test's own summary",
)


def _page_pairs() -> list[tuple[str, str, str]]:
    js = (STATIC / "topbar.js").read_text(encoding="utf-8")
    block = js[js.index("var SHORT = [") : js.index("];", js.index("var SHORT = ["))]
    out = []
    for a, b, c in re.findall(r'\["(.*?)", "(.*?)", "(.*?)"\]', block):
        out.append((a.replace("\\\\", "\\"), b.replace("\\u2026", "\u2026"), c.replace("\\u2026", "\u2026")))
    return out


def test_the_page_labels_are_exactly_the_approved_pairs() -> None:
    pairs = _page_pairs()
    assert {(b, c) for _, b, c in pairs} == APPROVED
    assert len(pairs) == len(APPROVED)


def test_the_matrix_check_allows_the_same_pairs_on_the_same_pages() -> None:
    assert list(ui_matrix.SHORT_WORDS) == _page_pairs()
    assert ui_matrix.HINT_SHORT_WORDS == (("Filter by set name or code", "Set or code"),)


def test_refused_labels_have_no_short_text() -> None:
    for full in REFUSED:
        assert full not in {b for _, b, _ in _page_pairs()}


def test_the_printings_hint_names_its_approved_short_text() -> None:
    html = (STATIC / "cards" / "printings-card.html").read_text(encoding="utf-8")
    assert 'placeholder="Filter by set name or code" data-short-ph="Set or code"' in html
    assert html.count("data-short-ph=") == 1
