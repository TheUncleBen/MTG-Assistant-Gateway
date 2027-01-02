from __future__ import annotations

from typing import Any

import pytest

from .kept_browser import one_browser  # noqa: F401
from .test_round8_g7_pages_browser import (
    APP,
    BETWEEN,
    F600,
    F673,
    F720,
    F800,
    F884,
    LAPTOP,
    OPEN,
    PHONE,
    boxes,
    lines,
    show,
    site,
)

pytest.importorskip("playwright")

__all__ = ["show", "site"]

EVERY = [PHONE, APP, F600, F673, F720, F800, F884, BETWEEN, OPEN, LAPTOP, 1920]


@pytest.mark.parametrize("width", EVERY)
@pytest.mark.parametrize("large", [False, True])
def test_the_row_of_admin_pages_ends_in_the_words_of_a_tab(show: Any, width: int, large: bool) -> None:
    page = show("/admin", width, large)
    seen = page.evaluate(
        """() => { const nav = document.querySelector('.adm-nav'), box = nav.getBoundingClientRect();
          const words = [...nav.children].map((a) => { const g = document.createRange();
            g.selectNodeContents(a); const r = g.getBoundingClientRect();
            return [r.left - box.left, r.right - box.left]; });
          return {over: nav.scrollWidth > nav.clientWidth + 1, end: nav.clientWidth, words}; }"""
    )
    if not seen["over"]:
        return
    cut = [w for w in seen["words"] if w[0] <= seen["end"] - 12 and w[1] >= seen["end"] + 4]
    assert len(cut) == 1, seen


@pytest.mark.parametrize("width", [OPEN, LAPTOP, 1920])
def test_the_last_of_five_tiles_fills_the_row(show: Any, width: int) -> None:
    tiles = boxes(show("/admin/users", width, True), ".ui-widgets > .wdg")
    assert len(tiles) == 5
    last = lines(tiles)[-1]
    assert max(tiles, key=lambda t: t["w"])["t"] == last[-1]["t"]
    assert max(t["w"] for t in tiles[:4]) - min(t["w"] for t in tiles[:4]) <= 1.5


def test_a_sheet_with_a_heading_does_not_repeat_it_in_its_rows(show: Any) -> None:
    page = show("/history", PHONE)
    page.locator(".msel-btn", has_text="Group by").first.click()
    rows = page.locator(".msel-list [role=option]")
    assert page.locator(".msel-list .head.title").inner_text().casefold() == "group by"
    assert rows.all_inner_texts() == ["Day", "Deck"]
    page.keyboard.press("Escape")
    page = show("/history", LAPTOP)
    page.locator(".msel-btn", has_text="Group by").first.click()
    assert page.locator(".msel-list [role=option]").all_inner_texts() == ["Group by day", "Group by deck"]
    page.keyboard.press("Escape")
