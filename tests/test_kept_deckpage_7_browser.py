from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .test_deck_stats_browser import ORACLE
from .test_kept_deckpage_6_browser import BOX, WHOLE_WORDS, box, chromium, opener, seed
from .test_printing_picker_browser import Server
from .waits import settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

DECK = "/decks/42?view=text"
LONG_GROUP = "Rampandmanafixingforthelongwintergames" * 2
BOXES = "els => els.map(" + BOX + ")"


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = Server(tmp_path_factory.mktemp("vd04b"))
    seed(s)
    rows = s.ark.decks[42]["cards"]
    for row in rows:
        oracle = row["card"]["oracleCard"]
        oracle.update(ORACLE.get(oracle["name"], {}))
        if oracle["name"] == "Beast Within":
            oracle["manaCost"], oracle["colorIdentity"] = "{2}{G}", ["Green"]
        row["card"]["prices"] = {"ck": 120.78} if oracle["name"] == "Coiling Oracle" else {}
    s.ark.decks[42]["categories"].append({"name": LONG_GROUP, "isPremier": False, "includedInDeck": True})
    next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")["categories"] = [LONG_GROUP]
    s.start()
    try:
        yield opener(chromium, s, s.sign_in_and_link())
    finally:
        s.stop()


def boxes(page: Any, selector: str) -> list[dict[str, float]]:
    return page.locator(selector).evaluate_all(BOXES)


def test_on_the_narrowest_phone_at_large_text_type_names_get_the_panels_whole_width_and_stay_whole(
    at: Callable[..., Any],
) -> None:
    with at(DECK, 320, zoom=200, touch=True) as page:
        names = ".stats .side table.qty td:first-child"
        assert page.locator(names, has_text="Enchantment").count()
        assert page.evaluate(WHOLE_WORDS, names) == []
        table = box(page, ".stats .side table.qty")
        start = page.locator(names).first.evaluate(
            "e => { const g = document.createRange(); g.selectNodeContents(e);"
            " return g.getBoundingClientRect().left; }"
        )
        assert abs(start - table["x"]) <= 1, (start, table)


def test_two_colour_cards_share_the_whole_row(at: Callable[..., Any]) -> None:
    with at(DECK, 1366) as page:
        row, cards = box(page, "[data-src=all] .ccards"), boxes(page, "[data-src=all] .ccards .ccard")
        assert len(cards) == 2 and cards[0]["y"] == cards[1]["y"], cards
        assert cards[0]["x"] <= row["x"] + 1 and cards[1]["r"] >= row["r"] - 1, (row, cards)


def test_at_large_text_a_percentage_bar_grows_to_hold_its_figure_uncut(at: Callable[..., Any]) -> None:
    with at(DECK, 320, zoom=200, touch=True) as page:
        bars = boxes(page, "[data-src=all] .ccards .pbar")
        figures = boxes(page, "[data-src=all] .ccards .pbar b")
        assert figures and all(
            f["y"] >= b["y"] - 0.5 and f["b"] <= b["b"] + 0.5 for b, f in zip(bars, figures, strict=True)
        ), (bars, figures)


CURVE = ".curvebox [data-curve=none]"


@pytest.mark.parametrize(("width", "zoom"), [(390, 100), (390, 200)], ids=["phone", "large-text"])
def test_in_a_narrow_box_the_curve_turns_sideways_so_every_bar_and_full_button_shows(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(DECK, width, zoom=zoom, touch=True) as page:
        panel = box(page, ".curvebox")
        values, bars = boxes(page, f"{CURVE} .curveaxis .mv"), boxes(page, f"{CURVE} .curve .bar")
        assert len(values) == 8 and len(bars) == 8
        assert all(v["w"] >= 44 - 0.5 and v["h"] >= 44 - 0.5 for v in values), values
        assert all(b["x"] >= panel["x"] - 1 and b["r"] <= panel["r"] + 1 for b in bars + values), (
            bars,
            values,
        )


@pytest.mark.parametrize("width", [320, 390])
def test_where_lands_only_does_not_fit_beside_the_chart_switch_it_takes_the_next_line_in_view(
    at: Callable[..., Any], width: int
) -> None:
    with at(DECK, width, zoom=200, touch=True) as page:
        chips = boxes(page, ".statctl[aria-label=Colors] .ui-chips > *")
        panel = box(page, "#stats")
        assert len(chips) == 2
        switch, lands = chips
        assert lands["y"] >= switch["b"] - 1 and abs(lands["x"] - switch["x"]) <= 1, chips
        assert lands["r"] <= panel["r"] + 1, (lands, panel)


def test_the_colour_names_button_is_never_pulled_left_of_its_cards_edge(
    at: Callable[..., Any],
) -> None:
    with at(DECK, 390, zoom=200, touch=True) as page:
        head, button = box(page, ".ccard .cname"), box(page, ".ccard .cname .rowbtn")
        assert button["x"] >= head["x"] - 0.5, (button, head)


def tile_rows(page: Any) -> tuple[dict[str, float], list[list[dict[str, float]]]]:
    grid, tiles = box(page, ".panel.stats .tiles"), boxes(page, ".panel.stats .tiles > *")
    rows: dict[int, list[dict[str, float]]] = {}
    for tile in tiles:
        rows.setdefault(round(tile["y"]), []).append(tile)
    assert len(tiles) == 4
    return grid, list(rows.values())


@pytest.mark.parametrize(("width", "zoom"), [(1366, 100), (884, 100), (700, 100), (884, 200)])
def test_before_scripts_the_four_tiles_go_four_or_two_and_two_and_each_line_fills_its_width(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(DECK, width, zoom=zoom, scripts=False) as page:
        grid, rows = tile_rows(page)
        assert [len(r) for r in rows] in ([4], [2, 2], [1, 1, 1, 1])
        for row in rows:
            assert abs(row[0]["x"] - grid["x"]) <= 1 and abs(row[-1]["r"] - grid["r"]) <= 1, (grid, row)


@pytest.mark.parametrize("width", [320, 390])
def test_before_scripts_tiles_go_one_a_row_where_two_leave_a_value_no_room(
    at: Callable[..., Any], width: int
) -> None:
    with at(DECK, width, zoom=200, touch=True, scripts=False) as page:
        _, rows = tile_rows(page)
        assert [len(r) for r in rows] == [1, 1, 1, 1]
        lines = page.locator(".panel.stats .tile b", has_text="$").evaluate(
            "e => { const g = document.createRange(); g.selectNodeContents(e);"
            " return new Set([...g.getClientRects()].map(r => Math.round(r.top))).size; }"
        )
        assert lines == 1


@pytest.mark.parametrize("width", [700, 1366])
def test_a_tables_number_column_is_only_as_wide_as_its_numbers_so_names_get_the_rest(
    at: Callable[..., Any], width: int
) -> None:
    with at(DECK, width) as page:
        spare = page.evaluate(
            "() => [...document.querySelectorAll('.stats .side table.qty td:last-child')].map(td => {"
            " const g = document.createRange(); g.selectNodeContents(td); const s = getComputedStyle(td);"
            " return td.getBoundingClientRect().width - g.getBoundingClientRect().width"
            " - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight); })"
        )
        widest = page.evaluate(
            "() => Math.max(...[...document.querySelectorAll('.stats .side table.qty')].map(t => {"
            " const w = [...t.querySelectorAll('td:last-child')].map(td => {"
            " const g = document.createRange();"
            " g.selectNodeContents(td); return g.getBoundingClientRect().width; });"
            " return Math.max(...w) - Math.min(...w); }))"
        )
        assert spare and max(spare) <= widest + 1, (spare, widest)


@pytest.mark.parametrize("width", [280, 320])
def test_on_a_narrow_phone_at_large_text_a_long_group_by_choice_stays_inside_the_panel(
    at: Callable[..., Any], width: int
) -> None:
    with at(DECK, width, zoom=200) as page:
        choice = page.locator(".odds .oddsform .by .msel-btn")
        choice.click()
        page.locator(".msel-list [role=option]", has_text="Primary category").click()
        settled(page)
        assert "Primary category" in choice.inner_text()
        panel = box(page, ".odds")
        assert choice.evaluate(BOX)["r"] <= panel["r"] + 1, (choice.evaluate(BOX), panel)


def test_before_scripts_a_panel_too_narrow_for_the_sentence_gives_both_choices_whole_lines(
    at: Callable[..., Any],
) -> None:
    with at(DECK, 320, zoom=200, touch=True, scripts=False) as page:
        form, choices = box(page, ".odds .oddsform"), boxes(page, ".odds .oddsform select")
        assert len(choices) == 2
        assert all(c["r"] <= form["r"] + 1 and c["x"] >= form["x"] - 1 for c in choices), (form, choices)


@pytest.mark.parametrize(("width", "zoom"), [(1366, 100), (884, 100), (390, 100), (320, 200)])
def test_a_long_group_name_wraps_and_qty_and_odds_stay_in_view(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(DECK, width, zoom=zoom, touch=width < 900) as page:
        name = page.locator(".odds .oddstable td:first-child", has_text=LONG_GROUP[:12])
        assert name.count() == 1
        frame_box = box(page, ".odds .qtyscroll")
        cells = boxes(page, ".odds .oddstable tr > :nth-child(n+2)")
        assert cells and all(c["r"] <= frame_box["r"] + 1 for c in cells), (frame_box, cells[:4])
        assert page.locator(".odds .qtyscroll").evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        assert name.evaluate("e => e.scrollWidth <= e.clientWidth + 1")


@pytest.mark.parametrize("width", [280, 320])
def test_on_a_narrow_phone_at_large_text_a_checks_value_goes_under_its_label(
    at: Callable[..., Any], width: int
) -> None:
    with at(DECK, width, zoom=200) as page:
        line = page.locator(".checks li", has_text="Deck size").first
        label, value = line.locator(":scope > b"), line.locator(":scope > span")
        under, over, whole = value.evaluate(BOX), label.evaluate(BOX), line.evaluate(BOX)
        assert under["y"] >= over["b"] - 1 and under["r"] <= whole["r"] + 1, (over, under, whole)
