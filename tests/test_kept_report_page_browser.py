from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mtg_gateway import report_page, report_view

from .test_kept_topbar_suggest_browser import PAGE, chromium, made_page, rows_of, server
from .test_reports_browser import FORGE_DONE
from .test_suggest_browser import Server
from .waits import frame, open_page

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]


@contextmanager
def report(
    chromium, server: Server, body: str, *, width: int, text: int = 14, phone: bool = False
) -> Iterator[object]:
    style = report_view.REPORT_CSS + report_page.REPORT_PAGE_CSS + f"html{{font-size:{text}px}}"
    wrapped = f"<main><div class='report rv-page'>{body}</div></main>"
    with made_page(chromium, server, wrapped, style=style, width=width, phone=phone) as page:
        frame(page)
        yield page


LONG_GROUP = "Removal and other interaction"
REPORT = {
    "deck_size": 100,
    "quantities": {},
    "honesty": {
        "unrecognized": [{"name": "Sample Card"}, {"name": "Other Card"}, {"name": "Third Card"}],
        "out_of_scope": [
            {"label": LONG_GROUP, "cards": [{"name": "Foe Card"}]},
            {"label": "Counterspells", "cards": [{"name": "Foe Two"}]},
        ],
        "approximations": [{"cards": ["Sample Card"], "label": "Kind", "text": "How it is played"}],
    },
}


def model_html() -> str:
    return report_page.model_section_html(REPORT, "<button type='button'>Ask your assistant</button>")


BOXES = """(sel) => [...document.querySelectorAll(sel)].map(e => {
  const b = e.getBoundingClientRect();
  return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height};
})"""


def boxes(page, selector: str) -> list[dict[str, float]]:
    got = page.evaluate(BOXES, selector)
    assert got, selector
    return got


def test_on_a_narrow_table_the_win_rate_goes_under_the_deck_name(chromium, server: Server) -> None:
    seats = report_page.forge_section_html(FORGE_DONE)
    for width, text, under in ((320, 32, True), (1000, 14, False)):
        with report(chromium, server, seats, width=width, text=text, phone=width < 600) as page:
            name = boxes(page, ".rv-seats .tr:not(.th) .title")[0]
            rate = boxes(page, ".rv-seats .tr:not(.th) .rate")[0]
            assert (rate["t"] >= name["b"] - 1) is under, (width, name, rate)


def test_the_whole_width_of_a_card_row_presses_its_card(chromium, server: Server) -> None:
    with report(chromium, server, model_html(), width=344, phone=True) as page:
        row = boxes(page, ".ig-cards li")[0]
        button = boxes(page, ".ig-cards li .cardlink")[0]
        assert button["w"] >= row["w"] - 34, (row, button)


def test_a_link_inside_a_sentence_adds_no_tap_box_that_would_open_up_its_lines(
    chromium, server: Server
) -> None:
    with report(chromium, server, model_html(), width=344, phone=True) as page:
        size, tallest = page.evaluate(
            "() => [parseFloat(getComputedStyle(document.querySelector('.ig-foot')).fontSize),"
            " Math.max(...[...document.querySelector('.ig-foot a').getClientRects()].map(r => r.height))]"
        )
        assert tallest <= size * 1.5, (tallest, size)


def test_the_count_goes_under_a_group_name_before_it_squeezes_the_name_or_breaks_a_word(
    chromium, server: Server
) -> None:
    with report(chromium, server, model_html(), width=320, text=32, phone=True) as page:
        rows = boxes(page, ".ig-dis > summary")
        names = boxes(page, ".ig-dis > summary .nm")
        counts = boxes(page, ".ig-dis > summary .v")
        chevrons = boxes(page, ".ig-dis > summary svg")
        for row, name, count, chevron in zip(rows, names, counts, chevrons, strict=True):
            assert count["t"] >= name["b"] - 1, (name, count)
            assert chevron["r"] <= row["r"] + 0.5, (row, chevron)
        assert rows_of(page, ".ig-dis:last-child .nm", "Counterspells") == 1
    with report(chromium, server, model_html(), width=1000) as page:
        name = boxes(page, ".ig-dis > summary .nm")[0]
        count = boxes(page, ".ig-dis > summary .v")[0]
        assert count["t"] < name["b"], (name, count)


def test_the_actions_under_a_list_are_as_wide_as_the_list_above(chromium, server: Server) -> None:
    with report(chromium, server, model_html(), width=1000) as page:
        card = boxes(page, "#rv-g-unmodeled .ig")[0]
        button = boxes(page, "#rv-g-unmodeled .ig-actions button")[0]
        assert abs(button["l"] - card["l"]) <= 1 and abs(button["r"] - card["r"]) <= 1, (card, button)


@pytest.mark.parametrize("width", [344, 600, 1000])
def test_without_scripts_the_last_line_of_solo_test_numbers_shares_the_width(
    chromium, server: Server, width: int
) -> None:
    tiles = [{"label": f"Number {i}", "value": str(i)} for i in range(7)]
    goldfish = {"metrics": [1], "honesty": {}}
    solo, _model = report_page.solo_section_html(
        {},
        {
            "goldfish": goldfish,
            "validation": None,
            "constructed": False,
            "tiles": tiles,
            "charts": [],
            "triggers": "",
            "unmodeled": [],
        },
        removable=frozenset(),
        csrf="",
    )
    style = report_view.REPORT_CSS + report_page.REPORT_PAGE_CSS
    body = f"<main><div class='report rv-page'>{solo}</div></main>"
    html = PAGE.format(style=style, cls="", scripts="", body=body)
    ctx = chromium.new_context(viewport={"width": width, "height": 800}, java_script_enabled=False)
    try:
        page = ctx.new_page()
        url = f"{server.base}/kept-page"
        page.route(url, lambda route: route.fulfill(status=200, content_type="text/html", body=html))
        open_page(page, url, idle=False)
        row = boxes(page, ".tiles.rv-stats")[0]
        cells = boxes(page, ".tiles.rv-stats > .tile")
        assert len(cells) == 7
        for line in {round(c["t"]) for c in cells}:
            last = max(c["r"] for c in cells if round(c["t"]) == line)
            assert abs(last - row["r"]) <= 1, (row, cells)
    finally:
        ctx.close()
