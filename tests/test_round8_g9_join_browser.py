from __future__ import annotations

import pytest

from .test_overflow_sweep_browser import server
from .test_round8_g9_look_browser import show

pytest.importorskip("playwright")

__all__ = ["server", "show"]

HEAD = (
    "() => { const p = document.querySelector('section.profile'), R = e => e.getBoundingClientRect();"
    " const b = [...p.querySelectorAll('.social > *')].filter(e => e.getClientRects().length);"
    " return { name: R(p.querySelector('h1')).bottom, tops: b.map(e => R(e).top),"
    " widths: b.map(e => R(e).width), all: R(p).width }; }"
)


@pytest.mark.parametrize("display", ["phone", "app"])
def test_one_button_of_a_member_page_stands_beside_a_short_name(show, display: str) -> None:
    got = show("/users/alice", display).evaluate(HEAD)
    assert len(got["tops"]) == 1 and got["tops"][0] < got["name"], got


@pytest.mark.parametrize("display", ["phone", "fold-600", "fold-720", "tablet"])
def test_the_buttons_of_a_member_page_go_below_a_name_that_needs_the_line(show, display: str) -> None:
    got = show("/users/alice", display, 2).evaluate(HEAD)
    below = [t >= got["name"] for t in got["tops"]]
    assert all(below) or not any(below), got
    assert not all(below) or abs(got["widths"][0] - got["all"]) <= 1, got


@pytest.mark.parametrize(("display", "text"), [("fold-600", 2), ("fold-673", 2), ("fold-720", 2)])
def test_filters_comes_before_the_way_to_another_search(show, display: str, text: int) -> None:
    page = show("/cards?q=sol", display, text)
    filters, other = (
        page.locator(s).first.evaluate("e => e.getBoundingClientRect().top")
        for s in (".srow .fbtn", ".srow .xlink")
    )
    assert filters < other
