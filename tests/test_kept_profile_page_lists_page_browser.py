from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from . import test_kept_menus_2_browser as base
from .test_kept_menus_2_browser import box, boxes, inner
from .waits import settled

pytest.importorskip("playwright")

at, chromium, site = base.at, base.chromium, base.site

LINES = """e => { const tops = []; const walk = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walk.nextNode())) {
    if (!node.textContent.trim()) continue;
    const range = document.createRange(); range.selectNodeContents(node);
    for (const r of range.getClientRects()) if (r.width > 1) tops.push(r.top);
  }
  tops.sort((a, b) => a - b);
  return tops.filter((t, i) => i === 0 || t - tops[i - 1] > 4).length; }"""


def custom_card_box(page: Any) -> None:
    page.locator("[data-box-open='cc-box']").click()
    page.locator("#cc-box").wait_for(state="visible")
    settled(page)


@pytest.mark.parametrize(("width", "zoom"), [(320, 100), (390, 100), (520, 100), (390, 200)])
def test_a_card_boxs_three_fields_are_three_equal_columns_or_one_a_row_never_two_and_one(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/lists/custom", width, zoom=zoom) as page:
        custom_card_box(page)
        rows = page.eval_on_selector_all(
            "#cc-face-f .lp-three",
            "es => es.map(e => [...e.children].map(c => { const r = c.getBoundingClientRect();"
            " return [Math.round(r.top), r.width]; }))",
        )
        assert len(rows) == 2
        for fields in rows:
            assert len(fields) == 3
            assert len({top for top, _w in fields}) in (1, 3), rows
            assert max(w for _t, w in fields) - min(w for _t, w in fields) <= 1, rows


def test_the_artist_field_stays_clear_of_the_pictures_help_line_in_the_box(at: Callable[..., Any]) -> None:
    with at("/lists/custom", 600) as page:
        custom_card_box(page)
        gap = page.eval_on_selector(
            "#cc-face-f .lp-img .field",
            "e => e.getBoundingClientRect().top - e.previousElementSibling.getBoundingClientRect().bottom",
        )
        assert gap >= 8


def test_the_back_face_switch_is_still_a_44_px_target_in_the_box(at: Callable[..., Any]) -> None:
    with at("/lists/custom", 390) as page:
        custom_card_box(page)
        assert box(page, "#cc-box label.switch")["h"] >= 43.5


@pytest.mark.parametrize(
    ("width", "zoom"), [(360, 100), (360, 200), (600, 200), (673, 200), (1280, 100), (1280, 200)]
)
def test_copies_and_category_share_a_line_at_one_height_or_take_a_line_each(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/lists/custom", width, zoom=zoom) as page:
        page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Add to deck").click()
        page.locator("#cc-add").wait_for(state="visible")
        settled(page)
        copies, category = boxes(page, "#cc-add .lp-copies > .field")
        same = "h" if copies["y"] == category["y"] else "w"
        assert abs(copies[same] - category[same]) <= 1, (copies, category)


@pytest.mark.parametrize(
    ("width", "zoom", "under"), [(1280, 100, False), (390, 100, False), (390, 200, True)]
)
def test_the_category_drops_under_the_copies_when_too_little_is_left_beside_them(
    at: Callable[..., Any], width: int, zoom: int, under: bool
) -> None:
    with at("/lists/custom", width, zoom=zoom) as page:
        page.locator(".lp .ui-table .tr[data-row] .kebab").first.click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Add to deck").click()
        page.locator("#cc-add").wait_for(state="visible")
        settled(page)
        copies, category = boxes(page, "#cc-add .lp-copies > .field")
        assert category["w"] >= 10 * 14 * zoom / 100
        if under:
            assert category["y"] >= copies["b"] - 1
        else:
            assert category["x"] >= copies["r"] and category["y"] < copies["b"]


@pytest.mark.parametrize(("width", "zoom"), [(1280, 100), (390, 100)])
def test_the_narrow_switch_track_has_a_label_that_makes_the_44_px_target(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/account/details/defaults", width, zoom=zoom) as page:
        switches = boxes(page, ".acc .ui-row.sw label.switch")
        tracks = boxes(page, ".acc .ui-row.sw .track")
        assert switches and max(t["w"] for t in tracks) < 43.5
        assert [s for s in switches if s["w"] < 43.5 or s["h"] < 43.5] == []


@pytest.mark.parametrize("js", [True, False], ids=["with-scripts", "without-scripts"])
def test_each_picker_shrinks_with_its_column_at_large_text_on_a_360_px_screen(
    at: Callable[..., Any], js: bool
) -> None:
    with at("/account/details/defaults", 360, zoom=200, js=js) as page:
        column = box(page, ".acc .pr-two")
        pickers = boxes(page, ".acc .pr-two > form, .acc .pr-two select, .acc .pr-two .msel-btn")
        assert column["r"] <= 360 and pickers
        assert [p for p in pickers if p["r"] > column["r"] + 1] == []


@pytest.mark.parametrize(("width", "under"), [(320, True), (360, False), (420, False)])
def test_the_switch_goes_under_its_label_only_where_a_word_would_be_cut(
    at: Callable[..., Any], width: int, under: bool
) -> None:
    with at("/account/details/defaults", width, zoom=200) as page:
        label = box(page, ".acc .ui-row.sw label:not(.switch)")
        switch = box(page, ".acc .ui-row.sw label.switch")
        if under:
            assert switch["y"] >= label["b"] - 1
        else:
            assert switch["x"] >= label["r"] - 1 and switch["y"] < label["b"]
            assert abs(switch["r"] - inner(page, ".acc .ui-row.sw")[1]) <= 1
        words = ".acc .ui-row.sw :is(label:not(.switch), .help)"
        assert (
            page.locator(words).evaluate_all("a => a.filter(e => e.scrollWidth > e.clientWidth + 1).length")
            == 0
        )


@pytest.mark.parametrize(
    ("width", "zoom", "under"), [(1280, 100, False), (700, 100, False), (320, 200, True)]
)
def test_the_visibility_button_goes_under_the_words_only_where_the_row_cannot_hold_both(
    at: Callable[..., Any], width: int, zoom: int, under: bool
) -> None:
    with at("/collection", width, zoom=zoom) as page:
        words = box(page, "#visibility > .t")
        button = box(page, "#visibility > .btn")
        if under:
            assert button["y"] >= words["b"] - 1
        else:
            assert button["x"] >= words["r"] and button["y"] < words["b"] and words["y"] < button["b"]


@pytest.mark.parametrize("width", [320, 390])
def test_a_visibility_button_wrapped_under_the_words_takes_the_whole_line(
    at: Callable[..., Any], width: int
) -> None:
    with at("/collection", width, zoom=200) as page:
        words = box(page, "#visibility > .t")
        button = box(page, "#visibility > .btn")
        left, right = inner(page, "#visibility")
        assert button["y"] >= words["b"] - 1
        assert abs(button["x"] - left) <= 1 and abs(button["r"] - right) <= 1


@pytest.mark.parametrize(("width", "zoom"), [(320, 100), (390, 100), (320, 200), (1280, 100)])
def test_only_you_can_see_it_wraps_with_the_row_and_is_never_dropped(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/collection", width, zoom=zoom) as page:
        note = page.locator("#visibility .t .muted")
        assert note.is_visible()
        left, right = inner(page, "#visibility")
        lines = note.evaluate(
            "e => { const g = document.createRange(); g.selectNodeContents(e);"
            " return [...g.getClientRects()].map(r => [r.left, r.right]); }"
        )
        assert lines and [ln for ln in lines if ln[0] < left - 1 or ln[1] > right + 1] == []


@pytest.mark.parametrize("width", [360, 390])
def test_on_a_phone_the_words_wrap_beside_the_button_so_the_row_stays_one_control_tall(
    at: Callable[..., Any], width: int
) -> None:
    with at("/collection", width) as page:
        row = box(page, "#visibility")
        button = box(page, "#visibility > .btn")
        assert page.eval_on_selector("#visibility > .t", LINES) == 2
        assert button["x"] >= box(page, "#visibility > .t")["r"]
        assert row["h"] - button["h"] <= 16


@pytest.mark.parametrize(("width", "under"), [(440, True), (600, True), (1280, False)])
def test_in_a_narrow_fold_each_value_goes_under_its_key(
    at: Callable[..., Any], width: int, under: bool
) -> None:
    with at("/account/details", width, zoom=200) as page:
        page.locator("#identity > summary").click()
        key = box(page, "#identity dl.meta dt")
        value = box(page, "#identity dl.meta dd")
        if under:
            assert value["y"] >= key["b"] - 1 and abs(value["x"] - key["x"]) <= 1
        else:
            assert value["x"] >= key["r"] and value["y"] < key["b"]
