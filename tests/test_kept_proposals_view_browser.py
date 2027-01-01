from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_menus_2_browser as base
from .input_room import INPUT_ROOM
from .test_kept_menus_2_browser import box, boxes, inner
from .test_kept_profile_page_lists_page_browser import LINES

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site

ROW = ".pr-table .tr:not(.th):not(.group)"


@pytest.mark.parametrize(("width", "zoom"), [(320, 200), (412, 200)])
def test_a_list_narrow_in_its_own_text_puts_review_under_the_change_which_keeps_the_width(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/proposals", width, zoom=zoom) as page:
        row = box(page, ROW)
        title = box(page, f"{ROW} .title")
        review = box(page, f"{ROW} .act > a.btn")
        assert review["y"] >= title["b"] - 5
        assert title["r"] >= inner(page, ROW)[1] - 1, (title, row)


def test_a_roomy_list_keeps_review_beside_the_change(at: Callable[..., Any]) -> None:
    with at("/proposals", 1280) as page:
        title = box(page, f"{ROW} .title")
        review = box(page, f"{ROW} .act > a.btn")
        assert review["x"] >= title["r"] and review["y"] < title["b"]


@pytest.mark.parametrize(("width", "zoom"), [(320, 200), (412, 200)])
def test_under_the_change_review_and_the_menu_sit_side_by_side_on_one_line(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/proposals", width, zoom=zoom) as page:
        review = box(page, f"{ROW} .act > a.btn")
        menu = box(page, f"{ROW} .act > .kebab")
        assert menu["x"] >= review["r"] - 1
        assert abs((menu["y"] + menu["b"]) - (review["y"] + review["b"])) <= 2


def test_the_pinned_bar_takes_no_room_until_a_change_is_ticked(at: Callable[..., Any]) -> None:
    with at("/proposals", 390) as page:
        bar = page.locator(".ui-bar")
        pick = page.locator(".pr-table input[name=pick]").first
        assert not bar.is_visible()
        pick.check()
        bar.wait_for(state="visible", timeout=5000)
        pick.uncheck()
        bar.wait_for(state="hidden", timeout=5000)


@pytest.mark.parametrize("width", [344, 360])
def test_reject_and_apply_stay_side_by_side_on_a_narrow_phone_at_large_text(
    at: Callable[..., Any], width: int
) -> None:
    with at("/proposals", width, zoom=200) as page:
        page.locator(".pr-table input.all[data-all='*']").check()
        page.locator(".ui-bar").wait_for(state="visible")
        reject = box(page, ".ui-bar button[value=reject]")
        apply = box(page, ".ui-bar button[value=apply]")
        assert abs(reject["y"] - apply["y"]) <= 1 and abs(reject["h"] - apply["h"]) <= 1
        assert reject["r"] <= apply["x"]


def test_answers_that_wrap_fill_each_line_so_no_button_is_stranded(
    at: Callable[..., Any], site: tuple[Any, str, str]
) -> None:
    with at(f"/proposals/{site[2]}", 884, zoom=200) as page:
        choice = ".ui-drawer .apply .choice"
        answers = boxes(page, f"{choice} > button, {choice} > a.btn, {choice} > form, {choice} > details")
        left, right = inner(page, choice)
        lines = {round(a["y"]) for a in answers}
        assert len(answers) == 3 and len(lines) == 2
        for top in lines:
            line = [a for a in answers if round(a["y"]) == top]
            assert abs(min(a["x"] for a in line) - left) <= 1, answers
            assert abs(max(a["r"] for a in line) - right) <= 1, answers


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_panels_change_number_takes_the_themes_muted_token(
    at: Callable[..., Any], site: tuple[Any, str, str], theme: str
) -> None:
    with at(f"/proposals/{site[2]}", 1280, theme=theme) as page:
        number = page.locator(".ui-drawer .dh .no")
        assert number.is_visible()
        token = page.evaluate(
            "() => { const e = document.createElement('i'); e.style.color = 'var(--text-muted)';"
            " document.body.appendChild(e); const c = getComputedStyle(e).color; e.remove(); return c; }"
        )
        assert number.evaluate("e => getComputedStyle(e).color") == token


def test_the_review_pages_toggles_are_44_px_tall(at: Callable[..., Any], site: tuple[Any, str, str]) -> None:
    with at(f"/proposals/{site[2]}", 390) as page:
        toggles = boxes(page, "main details > summary")
        assert toggles
        assert [t for t in toggles if t["h"] < 43.5] == []


@pytest.mark.parametrize(("width", "zoom"), [(360, 100), (360, 200)])
def test_the_reports_actions_keep_each_buttons_words_on_one_line_inside_the_phone(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/history/reports/r1", width, zoom=zoom) as page:
        page.locator(".rv-page .rv-acts summary").click()
        buttons = page.locator(".rv-page .rv-acts").locator(":scope > a.btn, summary, .menu > :not(.sep)")
        assert buttons.count() == 7
        for button in buttons.all():
            words = button.inner_text()
            in_menu = button.evaluate("(e) => !!e.closest('.menu')")
            assert button.evaluate(LINES) <= (2 if in_menu and zoom == 200 else 1), words
            assert button.bounding_box()["x"] + button.bounding_box()["width"] <= width, words


@pytest.mark.parametrize("width", [320, 360])
def test_the_history_search_hint_stays_whole_on_a_narrow_phone_at_large_text(
    at: Callable[..., Any], width: int
) -> None:
    with at("/history", width, zoom=200) as page:
        shown, full, room, needed = page.eval_on_selector(
            ".ui-tools .search input",
            "i => { const s = getComputedStyle(i), g = document.createElement('canvas').getContext('2d');"
            " g.font = s.font;"
            " return [i.placeholder, i.dataset.phFull, " + INPUT_ROOM + "(i),"
            " g.measureText(i.dataset.phFull).width]; }",
        )
        assert shown == full
        assert needed <= room


@pytest.mark.parametrize("width", [1280, 1440])
def test_home_stays_one_column_when_large_text_leaves_no_room_for_two(
    at: Callable[..., Any], width: int
) -> None:
    grid = ".home .home-grid.side"
    with at("/", width, zoom=200) as page:
        parts = boxes(page, f"{grid} > *")
        whole = box(page, grid)
        assert len(parts) == 3
        assert [p for p in parts if abs(p["w"] - whole["w"]) > 1] == []
    with at("/", width) as page:
        covers = box(page, f"{grid} > .home-decks")
        beside = box(page, f"{grid} > .needs")
        assert beside["x"] >= covers["r"]
