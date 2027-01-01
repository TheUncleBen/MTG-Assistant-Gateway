from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server

pytest.importorskip("playwright")

PAGES = ["/decks/42", "/decks/42?view=grid", "/decks/42/settings", "/history/reports/r1"]


@pytest.mark.parametrize("screen", ["fold-600", "fold-884"])
def test_an_open_fold_between_600_and_900_px(server: Server, screen: str) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    displays = [d for d in M.DISPLAYS if d.key == screen]
    res = M.sweep(
        server,
        sid,
        PAGES,
        displays=displays,
        themes=("light",),
        texts=(1, 2),
        kinds={"stranded", "mid-word", "overflow", "loose-button"},
        menus=False,
    )
    lines = [f.line() for f in res.findings]
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:40])


def test_a_wrapped_row_of_buttons_never_leaves_one_alone_at_any_width(server: Server) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    displays = [M.Display(f"w{w}", f"{w} px", w, 1000, True, M.FOLD_UA) for w in range(520, 901, 20)]
    res = M.sweep(
        server,
        sid,
        ["/history/reports/r1", "/decks/42"],
        displays=displays,
        themes=("light",),
        texts=(1, 2),
        kinds={"stranded"},
        menus=False,
    )
    lines = [f.line() for f in res.findings]
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:40])
