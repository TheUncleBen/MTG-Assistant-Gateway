from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server

pytest.importorskip("playwright")

KINDS = {
    "menu-clip",
    "menu-covers",
    "menu-detached",
    "menu-misaligned",
    "menu-items",
    "menu-none",
    "loose-button",
}


@pytest.mark.parametrize("screen", ["phone", "laptop"])
def test_menus_open_at_their_buttons_and_lone_buttons_fit_their_column(
    server: Server,  # noqa: F811
    screen: str,
) -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    displays = [d for d in M.DISPLAYS if d.key == screen]
    paths = ["/", "/decks", "/decks/42", "/collection?view=list", "/account/assistants"]
    res = M.sweep(server, sid, paths, displays=displays, themes=("light",), texts=(1, 2), kinds=KINDS)
    lines = [f.line() for f in res.findings]
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:40])
