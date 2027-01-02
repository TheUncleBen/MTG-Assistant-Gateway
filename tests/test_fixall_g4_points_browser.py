from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_menus_2_browser as base

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site

LINES = """() => [...document.querySelectorAll('.pr-table .tr .sub')].filter(s => s.getClientRects().length)
  .map(s => { const at = q => s.querySelector(q)?.getBoundingClientRect();
    const who = at('.ui-app'), when = at('.ui-when');
    return who && when ? when.top >= who.bottom - 3 : null; }).filter(x => x !== null)"""


@pytest.mark.parametrize(
    ("width", "zoom", "below"),
    [
        (340, 100, False),
        (600, 150, True),
        (320, 200, True),
        (412, 200, True),
        (720, 200, True),
        (884, 200, False),
        (412, 100, False),
    ]
    + [(1280, 100, False), (1280, 200, False)],
)
def test_the_time_stands_alike_beside_every_proposer(
    at: Callable[..., Any], width: int, zoom: int, below: bool
) -> None:
    with at("/proposals", width, zoom=zoom) as page:
        seen = page.evaluate(LINES)
        assert len(seen) > 3 and set(seen) == {below}, seen


@pytest.mark.parametrize("width", [320, 360, 412, 720, 884, 1280])
def test_reject_and_not_now_share_a_row_in_equal_halves_under_apply(
    at: Callable[..., Any], site: tuple[Any, str, str], width: int
) -> None:
    with at(f"/proposals/{site[2]}", width) as page:
        apply = base.box(page, ".apply .choice button[value=apply]")
        reject = base.box(page, ".apply .choice button[value=reject]")
        later = base.box(page, ".apply .choice a.btn")
        assert apply["b"] <= reject["y"] and abs(reject["y"] - later["y"]) <= 1
        assert abs(reject["w"] - later["w"]) <= 1 and abs(reject["h"] - later["h"]) <= 1
        assert apply["w"] >= reject["w"] + later["w"] and reject["r"] < later["x"]


def test_at_twice_the_text_size_they_stack_again(at: Callable[..., Any], site: tuple[Any, str, str]) -> None:
    with at(f"/proposals/{site[2]}", 412, zoom=200) as page:
        found = [
            base.box(page, f".apply .choice {q}")
            for q in ("button[value=apply]", "button[value=reject]", "a.btn")
        ]
        assert found[0]["b"] <= found[1]["y"] and found[1]["b"] <= found[2]["y"]
        assert max(b["w"] for b in found) - min(b["w"] for b in found) <= 1
