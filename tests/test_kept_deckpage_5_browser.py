from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from .test_kept_binder_hub_browser import chromium
from .test_kept_deckpage_3_browser import LONG_WORD, MANY_WORDS, MIDDLE_WORD, TWO_WORDS, at, box
from .waits import expect

pytest.importorskip("playwright")

__all__ = ["at", "chromium"]

OOZE = f"{LONG_WORD} Ooze"


def tile(page: Any, name: str) -> Any:
    return page.locator(f'.deckview .c[data-card="{name}"]')


def brew(page: Any, name: str) -> Any:
    return page.locator(f'.deckview .row.brew[data-card="{name}"]')


def test_in_a_narrow_brewer_column_the_name_takes_a_line_of_its_own(at: Callable[..., Any]) -> None:
    with at("?view=brewer", 390, zoom=200) as page:
        item = brew(page, OOZE)
        quantity, name = box(item.locator(".n .q")), box(item.locator(".n .name"))
        assert name["y"] >= quantity["b"] - 1, (quantity, name)
        assert name["w"] >= box(item.locator(".bd"))["w"] - 50


@pytest.mark.parametrize("width", [390, 1280])
def test_the_brewer_view_shows_the_whole_rules_text(at: Callable[..., Any], width: int) -> None:
    with at("?view=brewer", width) as page:
        rules = brew(page, "Mulldrifter").locator(".tx")
        expect(rules).to_contain_text("Line 12:")
        assert rules.evaluate("e => e.scrollHeight - e.clientHeight") <= 1


@pytest.mark.parametrize(("width", "zoom"), [(390, 100), (390, 200), (1280, 100)])
def test_a_scroll_view_row_opens_at_its_start_with_its_first_card_whole(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("?view=scroll", width, zoom=zoom) as page:
        rows = page.locator(".deckview.scroll .cards").evaluate_all(
            "es => es.map(e => [e.scrollWidth > e.clientWidth, e.scrollLeft])"
        )
        assert any(over for over, _ in rows)
        assert [left for _, left in rows] == [0] * len(rows)


def test_a_tile_without_a_picture_keeps_the_cards_shape_with_its_words_inside(
    at: Callable[..., Any],
) -> None:
    with at("?view=stacks", 390, zoom=200) as page:
        short, long = box(tile(page, "Forest")), tile(page, MANY_WORDS)
        assert abs(short["h"] / short["w"] - 1.4) < 0.02
        assert abs(box(long)["h"] / box(long)["w"] - 1.4) < 0.02
        assert box(long.locator(".ty"))["b"] <= box(long)["b"] + 1


@pytest.mark.parametrize("view", ["grid", "stacks"])
def test_a_tile_names_keeps_six_letters_width_beside_its_cost_or_the_cost_moves_under(
    at: Callable[..., Any], view: str
) -> None:
    with at(f"?view={view}", 1280, scripts=False) as page:
        card = tile(page, TWO_WORDS)
        name, cost = card.locator(".ph .nm"), card.locator(".ph .t > :not(.nm)")
        font = name.evaluate("e => parseFloat(getComputedStyle(e).fontSize)")
        n, c = box(name), box(cost)
        assert n["w"] >= 6 * font - 1 or c["y"] >= n["b"] - 1, (font, n, c)


def test_a_name_with_a_word_too_wide_beside_its_cost_takes_the_whole_line(at: Callable[..., Any]) -> None:
    with at("?view=stacks", 1280) as page:
        card = tile(page, MIDDLE_WORD)
        line = card.locator(".ph .t")
        expect(line).to_have_class("t wide-word")
        name, cost = card.locator(".ph .nm"), card.locator(".ph .t > :not(.nm)")
        assert box(name)["w"] >= box(line)["w"] - 1
        assert box(cost)["y"] >= box(name)["b"] - 1


def test_a_long_word_stays_whole_beside_the_quantity_corner(at: Callable[..., Any]) -> None:
    with at("?view=stacks", 390, zoom=200) as page:
        card = tile(page, "Stormtide Leviathan")
        name, corner = box(card.locator(".ph .nm")), box(card.locator(".qty"))
        assert name["x"] >= corner["r"] - 1 or name["y"] >= corner["b"] - 8, (name, corner)
        assert name["r"] <= box(card)["r"], (name, box(card))
        words = card.locator(".ph .nm").evaluate(
            "e => { const t = e.firstChild; return [...t.nodeValue.matchAll(/\\S+/g)].map(m => {"
            " const r = document.createRange(); r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);"
            " return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }); }"
        )
        assert words == [1, 1]


@pytest.mark.parametrize(("width", "zoom"), [(390, 200), (884, 200)])
def test_the_next_card_of_a_stack_starts_below_the_whole_name_above_it(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("?view=stacks", width, zoom=zoom) as page:
        pairs = page.locator(".deckview.stacks .c:has(> .ph > .t) + .c").evaluate_all(
            "es => es.map(c => { const above = c.previousElementSibling, n = above.querySelector('.nm');"
            " return [above.dataset.card, c.getBoundingClientRect().top - n.getBoundingClientRect().bottom,"
            " n.getBoundingClientRect().height]; })"
        )
        assert max(h for _, _, h in pairs) > 60
        assert [p for p in pairs if p[1] < -1] == []
