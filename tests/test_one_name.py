"""Issue rule IR-16 (C5 of the 0.7.48 round-2 review): one thing has one name on every page and every
screen (QOL-23; docs/UI-STANDARD.md). The round found the same action, control or place under
several names: "Clone" and "Clone deck", "My Decks" and "My decks", "Sort: Name" inside a box beside
a "Sort by" label elsewhere, "Back to the deck" beside "Deck", "Price alert defaults" and "Watch
settings" for one setting, a second "More filters" in the results bar. This is the static half: the
retired names are not in any page's source. The UI matrix and the every-page eye review hold the
rest."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway"

# each retired wording, with the one name that replaced it
RETIRED = {
    # a way back names its destination only (ui.back_link)
    r"""back_link\(\s*f?["']Back to""": "a back link's destination name",
    r"""back_text=f?["']Back""": "a back link's destination name",
    r"""class='ui-cap ui-back'[^>]*>[^<]*<span>Back to""": "a back link's destination name",
    r"My Decks": "My decks",
    r"""["']Sort: """: "the one sort piece (the sort icon, then the box)",
    r"Watch settings": "Price alert defaults",
    r"data-more-filters": "More filters inside Filters",
    r"Including these colors": "Including these",
    r"Exactly these colors": "Exactly these",
    r"At most these colors": "At most these",
}


def _files() -> list[Path]:
    out = []
    for ext in ("*.py", "*.js", "*.html"):
        out += [p for p in SRC.rglob(ext) if "vendor" not in p.parts and "__pycache__" not in p.parts]
    return sorted(out)


def test_retired_names_are_gone_from_every_page() -> None:
    found = []
    for path in _files():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "EDHPlay" in line:  # another site's own menu names, quoted as that site says them
                continue
            for pattern, now in RETIRED.items():
                if re.search(pattern, line):
                    found.append(f"{path.relative_to(SRC)}:{n}: {pattern!r} (now: {now})")
    assert not found, "\n".join(found)


def test_the_deck_actions_say_the_same_words_on_every_screen() -> None:
    """The deck banner's Clone button said "Clone" on a phone and "Clone deck" on a wider screen."""
    from mtg_gateway import deckpage

    src = Path(deckpage.__file__).read_text(encoding="utf-8")
    assert "Clone deck" in src
    assert not re.search(r""">\s*Clone\s*<|["']Clone["']""", src)
