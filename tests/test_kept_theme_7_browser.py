from __future__ import annotations

import os
from typing import Any

import pytest

from .input_room import INPUT_ROOM
from .test_kept_theme_5_browser import box, browser, show, sideways
from .waits import frame, resize, settled, sized

pytest.importorskip("playwright")
DRAWN = os.environ.get("MTG_CHECK_FONT") or "Lato"

__all__ = ["browser", "show"]

APP = "Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.6.4"
NARROW = {"viewport": {"width": 320, "height": 700}, "has_touch": True, "is_mobile": True}
TABLET = {"viewport": {"width": 800, "height": 900}, "has_touch": True, "is_mobile": True}
LINKS = ".topbar nav.site > a, .topbar nav.site > details"


def mouse(width: int) -> dict[str, Any]:
    return {"viewport": {"width": width, "height": 700}}


def root_size(page: Any, px: int, scripts: bool = True) -> None:
    page.evaluate(
        sized(f"() => document.documentElement.style.setProperty('font-size', '{px}px', 'important')")
    )
    if scripts:
        frame(page)
        settled(page)


def boxes(page: Any, selector: str) -> list[dict[str, float]]:
    return page.eval_on_selector_all(
        selector,
        "els => els.filter(e => e.getClientRects().length).map(e => { const r = e.getBoundingClientRect();"
        " return {x: r.x, y: r.y, right: r.right, bottom: r.bottom, width: r.width}; })",
    )


def inside(inner: dict[str, float], outer: dict[str, float]) -> bool:
    return (
        inner["x"] >= outer["x"] - 0.5
        and inner["right"] <= outer["right"] + 0.5
        and inner["y"] >= outer["y"] - 0.5
        and inner["y"] + 1 < outer["bottom"]
    )


def word_whole(page: Any) -> bool:
    return inside(box(page, ".topbar .brand .word"), box(page, ".topbar .brand"))


def word_gone(page: Any) -> bool:
    brand, word = box(page, ".topbar .brand"), box(page, ".topbar .brand .word")
    return bool(word["y"] >= brand["y"] + brand["height"])


def placeholder_fits(page: Any) -> bool:
    return page.eval_on_selector(
        "#site-q",
        """e => { const s = getComputedStyle(e), c = document.createElement('canvas').getContext('2d');
          c.font = s.fontStyle + ' ' + s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
          const room = """
        + INPUT_ROOM
        + """(e);
          return e.placeholder === 'Cards and decks' && c.measureText(e.placeholder).width <= room; }""",
    )


def test_below_1024px_closer_links_leave_room_for_the_whole_placeholder_and_the_brand(show: Any) -> None:
    page = show("<p>x</p>", how=mouse(1000))
    assert placeholder_fits(page)
    assert word_whole(page) or DRAWN != "Lato" and word_gone(page)
    assert len({b["y"] for b in boxes(page, LINKS)}) == 1


def test_closer_links_stay_past_68em_so_a_wide_fonts_links_do_not_cut_the_brand(show: Any) -> None:
    page = show("<p>x</p>", how=mouse(1090), font="DejaVu Sans")
    assert word_whole(page)


@pytest.mark.parametrize("width", [900, 1000])
def test_the_brands_word_shows_whole_or_not_at_all_never_cut(show: Any, width: int) -> None:
    page = show("<p>x</p>", how=mouse(width), font="DejaVu Sans")
    assert word_gone(page) or word_whole(page)


def test_a_narrow_mouse_window_drops_the_brands_word_and_nothing_runs_under_the_account(show: Any) -> None:
    page = show("<p>x</p>", how=mouse(700))
    assert not page.is_visible(".topbar .brand .word")
    account = min(b["x"] for b in boxes(page, ".topbar .icon-btn"))
    assert all(link["right"] <= account for link in boxes(page, LINKS))
    assert sideways(page) <= 0
    resize(page, {"width": 820, "height": 700})
    frame(page)
    assert page.is_visible(".topbar .brand .word")


def test_links_wrap_last_the_brands_word_gives_way_before_the_bars_right_padding(show: Any) -> None:
    page = show("<p>x</p>", how=mouse(850), font="monospace")
    root_size(page, 20)
    assert len({round(b["y"]) for b in boxes(page, LINKS)}) == 1
    assert not word_whole(page)
    edge = box(page, ".topbar .wrap")["right"]
    assert edge - max(b["right"] for b in boxes(page, ".topbar .icon-btn")) >= 24


def test_enlarged_text_gives_the_links_rows_of_their_own_by_the_bars_own_em(show: Any) -> None:
    page = show("<p>x</p>", how=mouse(700), script_files=False)
    first = boxes(page, LINKS)[0]
    assert boxes(page, ".topbar .icon-btn")[0]["y"] < first["bottom"]
    root_size(page, 32, scripts=False)
    links = boxes(page, LINKS)
    account = boxes(page, ".topbar .icon-btn")
    assert min(b["y"] for b in account) >= max(b["bottom"] for b in links) - 0.5
    assert sideways(page) <= 0


def test_large_text_never_makes_the_top_bars_buttons_overlap(show: Any) -> None:
    page = show("<p>x</p>", how=NARROW)
    root_size(page, 28)
    parts = boxes(page, ".topbar .brand, .topbar .icon-btn")
    assert len(parts) == 4
    parts.sort(key=lambda b: b["x"])
    assert all(a["right"] <= b["x"] + 0.5 for a, b in zip(parts, parts[1:], strict=False)), parts


@pytest.mark.parametrize("how", [TABLET, mouse(1280)], ids=["on-a-tablet", "with-a-mouse"])
def test_the_brands_line_grows_with_the_controls_so_the_mark_stays_in_the_middle(
    show: Any, how: dict[str, Any]
) -> None:
    page = show("<p>x</p>", how=how)
    root_size(page, 28)
    mark, bar = box(page, ".topbar .brand svg"), box(page, ".topbar .wrap")
    assert abs((mark["y"] + mark["height"] / 2) - (bar["y"] + bar["height"] / 2)) <= 2


@pytest.mark.parametrize("agent", ["", APP], ids=["browser", "app"])
def test_the_brand_is_never_narrower_than_its_mark_at_large_text(show: Any, agent: str) -> None:
    page = show("<p>x</p>", how=NARROW, agent=agent)
    root_size(page, 32)
    assert inside(box(page, ".topbar .brand svg"), box(page, ".topbar .brand"))
