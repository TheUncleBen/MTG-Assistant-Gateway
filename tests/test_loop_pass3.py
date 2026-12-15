"""0.7.48 loop pass 3 (release/2026-12-15-0.7.48-pass3/FIX-BRIEF.md): F2 and R3.

F2 (IR-51): the deck-row relayout budget is read against the runner's load, as every other budget
in tests/test_responsiveness_browser.py: at 390 px (one column) the change costs about what it
costs unclipped, so a share of the unclipped time could not allow for a busy runner (CI on 34e3c79:
27 ms, budget 25, unclipped 29). R3: a card's condition has one name on every line and screen
(UI-STANDARD: "One thing has one name on every page and screen"): the phone's line said "NM", the
wide table "Near Mint (NM)", the grid a "NM" badge.
"""

from __future__ import annotations

import re

import pytest

from mtg_gateway import collection as C

pytest.importorskip("playwright")

from .test_responsiveness_browser import MAX_LOAD, RELAYOUT_MS, relayout_over  # noqa: E402


def test_the_row_relayout_budget_allows_for_a_busy_runner() -> None:
    # CI on 34e3c79, 390 px: 27 ms against 25 with the unclipped change at 29; the runner busy
    assert relayout_over(390, 27, 29, load=1.3) == []
    # an idle runner still holds the page to the budget, and no load excuses MAX_LOAD times it
    assert relayout_over(390, 27, 29, load=1.0)
    assert relayout_over(390, RELAYOUT_MS * MAX_LOAD + 1, 200, load=10.0)
    # several columns: the fix (a stack relaid alone) shows as a small share of the unclipped change
    assert relayout_over(1366, 10, 39, load=1.0) == []
    # the old layout back (the row as costly as every column), however busy the runner
    assert any("unclipped" in o for o in relayout_over(1366, 36, 39, load=3.0))


ROW = {
    "id": 7,
    "name": "Sol Ring",
    "quantity": 1,
    "set_code": "cmr",
    "collector_number": "472",
    "set_name": "Commander Legends",
    "finish": "",
    "lang": "EN",
}


@pytest.mark.parametrize("code", ["NM", "LP", "MP", "HP", "DMG"])
def test_a_condition_has_one_name_on_every_line(code: str) -> None:
    name = C.CONDITION_WORDS[code]
    assert C.CONDITION_LABELS[code] == name and "(" not in name
    row = C.row_html({**ROW, "condition": code}, "t", view="list")
    sub = row.split("<span class='sub'>")[1].split("</span><span class='s smline'>")[0]
    small = row.split("<span class='s smline'>")[1].split("</span></span>")[0]
    cell = re.findall(r"<span class='md-hide' role='cell'>([^<]*)</span>", row)
    for where, html in (("wide line", sub), ("phone line", small), ("columns", " ".join(cell))):
        assert f">{name}<" in html or name in cell, (where, html)
        assert not re.search(rf">\s*{code}\s*<", html), (where, html)
    grid = C.row_html({**ROW, "condition": code}, "t", view="grid")
    assert "class='cond'" not in grid and f"· {name}" in grid
