from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_menus_2_browser as base

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site


@pytest.mark.parametrize("path", ["/proposals", "/history"])
def test_the_proposer_is_as_large_as_the_date(at: Callable[..., Any], path: str) -> None:
    with at(path, 884) as page:
        sizes = page.evaluate(
            """() => [...document.querySelectorAll('.ui-table .sub')].filter(
              s => s.querySelector('.ui-app .nm')).map(s => ['.ui-app .nm', '.ui-when'].map(
              q => getComputedStyle(s.querySelector(q)).fontSize))"""
        )
        assert sizes and all(who == when for who, when in sizes), sizes


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_add_and_remove_are_filled_labels_without_an_outline(
    at: Callable[..., Any], site: tuple[Any, str, str], theme: str
) -> None:
    with at(f"/proposals/{site[2]}", 884, theme=theme) as page:
        seen = page.evaluate(
            """() => [...document.querySelectorAll('.changes .act')].map(e => { const s = getComputedStyle(e);
              return [s.borderTopColor, s.backgroundColor]; })"""
        )
        clear = {"rgba(0, 0, 0, 0)", "transparent"}
        assert seen and all(edge in clear and fill not in clear for edge, fill in seen), seen
