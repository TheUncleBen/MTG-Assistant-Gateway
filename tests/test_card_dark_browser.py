# ruff: noqa: E501
from __future__ import annotations

import pytest

from . import dark_pairs as D
from . import ui_cards as C
from . import ui_matrix as M
from .test_card_rows_browser import browser  # noqa: F401
from .waits import frame, settled

SIZES = [d for d in M.DISPLAYS if d.key in ("phone", "fold-673", "laptop")]
FAINT = "() => document.head.insertAdjacentHTML('beforeend', '<style>:root[data-theme=dark] input::placeholder{color:#55544f!important}</style>')"


def _picture(browser, key: str, display: M.Display, theme: str, text: int, plant: str = "") -> bytes:  # noqa: F811
    _, name, result, ready, routes, then = next(c for c in C.cases() if c[0] == key)
    kw = display.context()
    kw["viewport"] = {"width": display.width + 16, "height": display.height}
    ctx = browser.new_context(**kw)
    page = ctx.new_page()
    card = C._open(page, key, name, result, routes, display.width, theme)
    card.locator(ready).first.wait_for(timeout=15_000)
    inner = page.frames[1]
    settled(inner)
    if then:
        then(card)
        settled(inner)
    page.mouse.move(0, 0)
    if plant:
        inner.evaluate(plant)
    if text != 1:
        inner.evaluate(M.TEXT_SCALE, text)
    frame(inner)
    settled(inner)
    C._follow(page)
    png = page.locator("#f").screenshot()
    ctx.close()
    return png


@pytest.mark.parametrize("display", SIZES, ids=lambda d: d.key)
@pytest.mark.parametrize("key", C.CARDS)
def test_nothing_that_reads_in_light_mode_fades_in_dark_mode(browser, key: str, display: M.Display) -> None:  # noqa: F811
    bad = []
    for text in (1, 2):
        light, dark = (_picture(browser, key, display, theme, text) for theme in ("light", "dark"))
        bad += [(text, *hit) for hit in D.faults(light, dark)]
    assert bad == []


def test_the_comparison_sees_a_hint_that_fades_in_dark_mode(browser) -> None:  # noqa: F811
    light = _picture(browser, "deck", SIZES[0], "light", 1, FAINT)
    dark = _picture(browser, "deck", SIZES[0], "dark", 1, FAINT)
    found = D.faults(light, dark)
    assert found and found[0][0] in ("weak", "gone"), found
