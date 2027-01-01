from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pytest

from mtg_gateway import lists_page

from . import test_kept_menus_2_browser as base

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site

HISTORY = """() => [...document.querySelectorAll('.hy-table .tr .sub')].filter(s => s.getClientRects().length)
  .map(s => { const at = q => s.querySelector(q)?.getBoundingClientRect();
    const who = at('.ui-app'), when = at('.ui-when');
    return who && when ? when.top >= who.bottom - 3 : null; }).filter(x => x !== null)"""


@pytest.mark.parametrize("bad", ["red", "red;position:fixed", "#fff", "", "#12345g"])
def test_p26_only_a_plain_color_reaches_the_pages_style(bad: str) -> None:
    assert "background:#656565'" in lists_page.swatch(bad)
    assert "background:#fa890d'" in lists_page.swatch("#FA890D")


@pytest.mark.parametrize(("width", "zoom", "below"), [(412, 200, True), (720, 200, True), (412, 100, False)])
def test_p137_the_time_stands_alike_on_history(
    at: Callable[..., Any], width: int, zoom: int, below: bool
) -> None:
    with at("/history", width, zoom=zoom) as page:
        seen = page.evaluate(HISTORY)
        assert len(seen) > 3 and set(seen) == {below}, seen


@pytest.mark.parametrize("path", ["/proposals", "/history"])
def test_p141_the_proposer_is_as_large_as_the_date(at: Callable[..., Any], path: str) -> None:
    with at(path, 884) as page:
        sizes = page.evaluate(
            """() => [...document.querySelectorAll('.ui-table .sub')].filter(
              s => s.querySelector('.ui-app .nm')).map(s => ['.ui-app .nm', '.ui-when'].map(
              q => getComputedStyle(s.querySelector(q)).fontSize))"""
        )
        assert sizes and all(who == when for who, when in sizes), sizes


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_p142_add_and_remove_are_filled_labels_without_an_outline(
    at: Callable[..., Any], site: tuple[Any, str, str], theme: str
) -> None:
    with at(f"/proposals/{site[2]}", 884, theme=theme) as page:
        seen = page.evaluate(
            """() => [...document.querySelectorAll('.changes .act')].map(e => { const s = getComputedStyle(e);
              return [s.borderTopColor, s.backgroundColor]; })"""
        )
        clear = {"rgba(0, 0, 0, 0)", "transparent"}
        assert seen and all(edge in clear and fill not in clear for edge, fill in seen), seen


def test_p122_the_number_of_a_change_is_joined_to_its_words_in_the_apply_box(
    at: Callable[..., Any],
) -> None:
    with at("/proposals", 412, zoom=200) as page:
        page.locator(".pr-table input.all[data-all='*']").check()
        page.locator(".ui-bar button[value=apply]").click()
        page.locator("ol.order li").first.wait_for(timeout=15000)
        said = page.locator("ol.order li").evaluate_all("l => l.map(e => e.textContent)")
        assert said and all(re.match(r"#\d+\u00a0\S", x) for x in said), said


@pytest.mark.parametrize("width", [320, 344, 360, 384, 412])
def test_p122_the_number_never_stands_alone_in_the_apply_box(at: Callable[..., Any], width: int) -> None:
    from .test_fixall_g4_left_browser import ALONE

    with at("/proposals", width, zoom=200) as page:
        page.locator(".pr-table input.all[data-all='*']").check()
        page.locator(".ui-bar button[value=apply]").click()
        page.locator("ol.order li").first.wait_for(timeout=15000)
        assert page.evaluate(ALONE, ["ol.order li", ["Transcendence:"]]) == []


def test_the_watchlist_shows_a_card_with_two_equal_faces_once() -> None:
    from mtg_gateway import watchlist, watchlist_page

    twice = "Command Tower // Command Tower"
    assert watchlist.watched_text({"name": twice}) == "“Command Tower” is on your watchlist."
    view = {"name": twice, "price": 1.0, "currency": "usd", "alerts": {"below": 2.0}}
    assert watchlist_page.due_line(view).startswith("Command Tower is below")
    assert watchlist.watched_text({"name": "Fire // Ice"}) == "“Fire // Ice” is on your watchlist."
