from __future__ import annotations

import pytest

from . import fake_archidekt as FA
from . import test_overflow_sweep_browser as OS
from . import ui_matrix as M
from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import FOLDERS, LONGEST_REAL, server  # noqa: F401
from .test_suggest_browser import Server

pytest.importorskip("playwright")

SCREENS = [d.key for d in M.DISPLAYS if d.key not in ("laptop", "desktop")]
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
    FA.CARD_DB.setdefault(LONGEST_REAL.lower(), {"id": 9803, "oracleCard": {"name": LONGEST_REAL}})
    monkeypatch.setattr(OS, "CARDS", [*OS.CARDS[:-2], LONGEST_REAL, *OS.CARDS[-2:]])
    res = _sweep(server, PAGES, [screen], (1, 2), kinds=KINDS)
    assert res.errors == [], "\n".join(res.errors)
    assert [f.line() for f in res.findings] == []
