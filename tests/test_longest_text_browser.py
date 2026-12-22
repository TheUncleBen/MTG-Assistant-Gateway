"""The owner's pass-4 answer Q3: reading text and names always show in full and wrap, never cut with
"…", so the longest real text is laid out at every phone and tablet size, at 100% and 200% text,
and must neither overlap, be cut off, nor make the page scroll sideways. The seed
(tests/test_overflow_sweep_browser.py) holds the longest real card name (141 characters), the
longest single-word card name, a long member name, long folder, tag and deck names; these pages
show them. The whole matrix (tests/ui_matrix.py) runs the same kinds on every page."""

from __future__ import annotations

import pytest

from . import fake_archidekt as FA
from . import test_overflow_sweep_browser as OS
from . import ui_matrix as M
from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import FOLDERS, LONGEST_REAL, server  # noqa: F401
from .test_suggest_browser import Server

pytest.importorskip("playwright")

# every phone and tablet screen the matrix draws (laptop and desktop are wider than either)
SCREENS = [d.key for d in M.DISPLAYS if d.key not in ("laptop", "desktop")]
# the pages that show the longest names: the collection's rows, the watchlist's cards, the deck
# tiles (folder names, the long deck names) and the folder view with its long heading
PAGES = [
    "/collection?view=list",
    "/collection?view=grid",
    "/watchlist",
    "/decks",
    "/precons",
    f"/decks?folder={FOLDERS[0]}",
]
KINDS = {"overlap", "cut-short", "clipped", "overflow"}


def test_the_seed_holds_the_longest_real_card_name() -> None:
    assert len(LONGEST_REAL) == 141 and LONGEST_REAL.endswith("Longest Card Name Ever Elemental")
    assert len(SCREENS) == 10, SCREENS


@pytest.mark.parametrize("screen", SCREENS)
def test_the_longest_real_text_fits_at_100_and_200_percent(
    server: Server,  # noqa: F811
    screen: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the seed's collection holds the longest real card name too (its watchlist and decks as ever)
    FA.CARD_DB.setdefault(LONGEST_REAL.lower(), {"id": 9803, "oracleCard": {"name": LONGEST_REAL}})
    monkeypatch.setattr(OS, "CARDS", [*OS.CARDS[:-2], LONGEST_REAL, *OS.CARDS[-2:]])
    res = _sweep(server, PAGES, [screen], (1, 2), kinds=KINDS)
    assert res.errors == [], "\n".join(res.errors)
    assert [f.line() for f in res.findings] == []
