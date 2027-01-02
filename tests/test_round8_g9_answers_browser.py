from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import SHOWN, show
from .waits import frame, still

pytest.importorskip("playwright")

__all__ = ["server", "show"]

CARD = (
    "() => [...document.querySelectorAll('.cardgrid > .cc')]" + SHOWN + ".map(c => {"
    " const at = q => c.querySelector(q).getBoundingClientRect(), pic = at('.pic'), n = at('.nm > span');"
    " const t = c.querySelector('.nm > span').firstChild, g = document.createRange();"
    " const torn = [...t.data.matchAll(/\\S+/g)].filter(m => { g.setStart(t, m.index);"
    " g.setEnd(t, m.index + m[0].length); return new Set([...g.getClientRects()].map(q => Math.round(q.top)))"
    ".size > 1; }).length, add = at('.add'), box = c.getBoundingClientRect();"
    " return {name: t.data, beside: ['.nm > span', '.ty'].every(q => at(q).left >= pic.right)"
    " && (add.left >= pic.right || add.top >= pic.bottom - 1 && Math.abs(add.left - box.left) < 1),"
    " under: n.top >= pic.bottom - 1, torn, end: box.right - add.right, pic: pic.width,"
    " top: n.top - pic.top, order: [at('.ty').top - n.bottom, add.top - at('.ty').bottom]}; })"
)


@pytest.mark.parametrize("display", ["phone", "app"])
@pytest.mark.parametrize("size", ["s", "m"])
def test_words_stand_beside_the_picture_where_cards_take_one_column(show, display: str, size: str) -> None:
    page = show("/cards?q=s", display, 2)
    page.evaluate("s => { document.documentElement.dataset.cardSize = s; }", size)
    page.evaluate(
        "() => { document.querySelectorAll('.cardgrid > .cc .nm > span:first-child')[1].textContent ="
        " 'Transcendentalism Keeper'; }"
    )
    still(page)
    frame(page)
    got = page.evaluate(CARD)
    long = next(c for c in got if c["name"].startswith("Transcend"))
    assert not long["torn"] and (long["under"] or (size, display) == ("s", "app")), long
    rest = [c for c in got if c is not long]
    assert rest and all(c["beside"] and not c["torn"] and abs(c["end"]) < 1 for c in rest), rest
    assert all(-4 <= c["top"] <= 12 and min(c["order"]) >= -1 for c in rest), rest


def test_cards_side_by_side_keep_their_words_below_the_picture(show) -> None:
    for display, text in (("phone", 1), ("fold-600", 2), ("laptop", 1)):
        assert all(c["under"] for c in show("/cards?q=s", display, text).evaluate(CARD)), display
