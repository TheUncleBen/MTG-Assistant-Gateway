from __future__ import annotations

import re

import pytest

from mtg_gateway import collection as C

from .table_cells import cells

pytest.importorskip("playwright")

from .test_responsiveness_browser import MAX_LOAD, RELAYOUT_MS, relayout_over


def test_the_row_relayout_budget_allows_for_a_busy_runner() -> None:
    assert relayout_over(390, 27, 29, load=1.3) == []
    assert relayout_over(390, 27, 29, load=1.0)
    assert relayout_over(390, RELAYOUT_MS * MAX_LOAD + 1, 200, load=10.0)
    assert relayout_over(1366, 10, 39, load=1.0) == []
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
    cell = cells(row, "md-hide")
    for where, html in (("wide line", sub), ("phone line", small), ("columns", " ".join(cell))):
        assert f">{name}<" in html or name in cell, (where, html)
        assert not re.search(rf">\s*{code}\s*<", html), (where, html)
    grid = C.row_html({**ROW, "condition": code}, "t", view="grid")
    assert "class='cond'" not in grid and f"·</span> <span class='brk'>{name}</span>" in grid
