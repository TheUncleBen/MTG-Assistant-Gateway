from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from .test_cardsearch_browser import _chromium
from .test_suggest_browser import Server
from .test_text_zoom_browser import BROWSER_200, ROOT_200
from .test_watchlist_browser import _seed_watchlist
from .waits import open_page, redrawn

pytest.importorskip("playwright")

ZOOM = {"": None, "root": ROOT_200, "browser": BROWSER_200}
LONG_NAME = "Qz" * 32

ROWS = """() => [...document.querySelectorAll('.watch-page .w-t .tr:not(.th):not(.group)')].map(t => {
  const box = e => e && e.getClientRects().length ? e.getBoundingClientRect().toJSON() : null;
  const q = s => box(t.querySelector(s));
  return {row: box(t), chk: q('label.chk'), thumb: q('.thumb'), title: q('.title'), act: q('.act'),
    more: q('.act .more'), menu: q('.act .kebab, .act .w-dd')};
})"""

TOOLS = """() => [...document.querySelectorAll('.watch-page .w-top > .w-select'),
  ...document.querySelector('.watch-page .w-secacts').querySelectorAll('.btn')]
  .map(b => ({text: b.textContent.trim(), box: b.getBoundingClientRect().toJSON(),
    cut: b.scrollWidth - b.clientWidth,
    bar: b.parentElement.getBoundingClientRect().toJSON()}))"""

SECTIONS = """() => [...document.querySelectorAll('.watch-page .w-sec')].map(s => {
  const box = e => e ? e.getBoundingClientRect().toJSON() : null;
  return {sec: box(s), head: box(s.querySelector('.list-head')),
    buttons: [...s.querySelectorAll('.w-secacts > .btn')].map(b => ({...b.getBoundingClientRect().toJSON(),
      cut: b.scrollWidth - b.clientWidth, window: document.documentElement.clientWidth})),
    size: box(s.querySelector('.w-size')), label: box(s.querySelector('.w-size .lbl')),
    switch: box(s.querySelector('.sizeseg'))};
})"""


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(Path(tmp_path_factory.mktemp("watchrows")), watchlists_enabled=True)
    s.app.state.gateway.scan.names.set_names(["Sol Ring", "Opt", *s.sf.catalog])
    s.start()
    try:
        _seed_watchlist(s)
        with s.db.tx() as c:
            c.execute(
                "UPDATE watch_cards SET alert_pct = 12.5, alert_above = 10000, alert_below = 1000 "
                "WHERE id = 'w_one'"
            )
        yield s
    finally:
        s.stop()


@pytest.fixture
def watch(browser: Any, server: Server) -> Iterator[Callable[..., Any]]:
    contexts: list[Any] = []

    def go(width: int, zoom: str = "") -> Any:
        ctx = browser.new_context(viewport={"width": width, "height": 900}, has_touch=width < 600)
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.abort())
        page = ctx.new_page()
        open_page(page, f"{server.base}/watchlist")
        if ZOOM[zoom]:
            page.evaluate(ZOOM[zoom])
            redrawn(page)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


@pytest.mark.parametrize("width", [1280, 700])
def test_the_dot_between_two_status_facts_sits_in_a_gap_of_its_own(
    watch: Callable[..., Any], width: int
) -> None:
    pairs = watch(width).evaluate(
        """() => {
          const facts = [...document.querySelector('.watch-page .w-status').children];
          const lines = e => { const r = document.createRange(); r.selectNodeContents(e);
            return [...r.getClientRects()]; };
          const out = [];
          for (let i = 1; i < facts.length; i++) {
            const before = lines(facts[i - 1]).at(-1), after = lines(facts[i])[0];
            if (Math.abs(before.top - after.top) > 8) continue;
            const mark = getComputedStyle(facts[i - 1], '::after');
            const dot = facts[i - 1].getBoundingClientRect().right + parseFloat(mark.marginLeft);
            out.push({end: facts[i - 1].getBoundingClientRect().right, dot});
          }
          return out;
        }"""
    )
    assert pairs and all(p["dot"] >= p["end"] for p in pairs), pairs


def test_a_section_button_that_wraps_under_its_heading_fills_the_line(
    watch: Callable[..., Any],
) -> None:
    decks = watch(320).evaluate(SECTIONS)[1]
    [button] = decks["buttons"]
    assert button["top"] >= decks["head"]["bottom"], decks
    assert abs(button["width"] - decks["sec"]["width"]) <= 1, decks


def test_a_section_buttons_words_wrap_inside_it_at_320_px_and_200_percent(
    watch: Callable[..., Any],
) -> None:
    spill = watch(320, "browser").evaluate(
        """() => [...document.querySelectorAll('.watch-page .w-secacts > .btn')].map(b => {
          const words = document.createRange(); words.selectNodeContents(b);
          const parts = [...words.getClientRects(), b.querySelector('svg').getBoundingClientRect()];
          const box = b.getBoundingClientRect(), pad = getComputedStyle(b);
          return [b.textContent.trim(),
            box.left + parseFloat(pad.paddingLeft) - Math.min(...parts.map(r => r.left)),
            Math.max(...parts.map(r => r.right)) - box.right + parseFloat(pad.paddingRight)];
        })"""
    )
    assert len(spill) == 3 and all(left <= 1 and right <= 1 for _text, left, right in spill), spill


def test_a_card_size_switch_on_its_own_line_fills_it(watch: Callable[..., Any]) -> None:
    cards = watch(320).evaluate(SECTIONS)[0]
    assert cards["size"]["top"] >= cards["head"]["bottom"], cards
    assert abs(cards["size"]["width"] - cards["sec"]["width"]) <= 1, cards


@pytest.mark.parametrize("width,zoom", [(320, ""), (700, "root")])
def test_the_card_size_switch_ends_its_line_and_on_a_phone_reaches_from_its_label(
    watch: Callable[..., Any], width: int, zoom: str
) -> None:
    cards = watch(width, zoom).evaluate(SECTIONS)[0]
    assert abs(cards["switch"]["right"] - cards["size"]["right"]) <= 1, cards
    if width < 600:
        assert cards["switch"]["left"] - cards["label"]["right"] <= 16, cards


@pytest.mark.parametrize("width", [900, 1280])
def test_a_rows_details_button_is_the_same_size_as_the_pages_other_buttons(
    watch: Callable[..., Any], width: int
) -> None:
    page = watch(width)
    look = "e => { const c = getComputedStyle(e); return [c.fontSize, c.paddingLeft, c.paddingRight]; }"
    row = page.locator(".watch-page .w-t .act .more").first.evaluate(look)
    other = page.locator(".watch-page .w-secacts > .btn").first.evaluate(look)
    assert row == other


def test_a_tool_button_too_wide_for_half_the_row_takes_a_row_of_its_own_uncut(
    watch: Callable[..., Any],
) -> None:
    tools = watch(375, "root").evaluate(TOOLS)
    assert len(tools) == 3 and all(t["cut"] <= 1 for t in tools), tools
    assert all(b["box"]["top"] >= a["box"]["bottom"] for a, b in zip(tools, tools[1:], strict=False)), tools


def test_tool_buttons_wider_than_the_row_wrap_their_words_inside_it(
    watch: Callable[..., Any],
) -> None:
    buttons = watch(320, "browser").evaluate(TOOLS)
    assert len(buttons) == 3
    assert all(b["cut"] <= 1 and b["box"]["right"] <= b["bar"]["right"] + 1 for b in buttons), buttons


def test_large_text_on_a_phone_gives_each_picker_its_own_line_and_the_rows_end_goes_under_the_name(
    watch: Callable[..., Any],
) -> None:
    page = watch(375, "root")
    pickers = page.evaluate(
        "() => [...document.querySelectorAll('.watch-page .w-top .f')].map(f =>"
        " [f.getBoundingClientRect().width, f.parentElement.getBoundingClientRect().width])"
    )
    assert len(pickers) == 2 and all(abs(own - line) <= 1 for own, line in pickers), pickers
    rows = page.evaluate(ROWS)
    assert rows and all(r["act"]["top"] >= r["title"]["bottom"] - 1 for r in rows), rows


@pytest.mark.parametrize("width", [320, 375])
def test_the_chevron_and_the_menu_stand_side_by_side_and_the_name_keeps_a_controls_width(
    watch: Callable[..., Any], width: int
) -> None:
    rows = watch(width).evaluate(ROWS)
    assert rows
    for r in rows:
        assert r["menu"]["left"] >= r["more"]["right"] - 1 and r["menu"]["top"] < r["more"]["bottom"], r
        assert r["title"]["width"] >= 44, r


@pytest.mark.parametrize("width", [320, 375])
def test_large_text_keeps_the_picture_beside_the_name_and_the_card_size_switch(
    watch: Callable[..., Any], width: int
) -> None:
    page = watch(width, "root")
    rows = page.evaluate(ROWS)
    assert rows
    for r in rows:
        assert r["thumb"] and r["thumb"]["right"] <= r["title"]["left"] + 1, r
    assert page.locator(".watch-page .w-size").is_visible()


@pytest.mark.parametrize("width", [320, 375])
def test_large_text_puts_the_tick_box_under_the_picture_so_the_name_gets_the_row(
    watch: Callable[..., Any], width: int
) -> None:
    rows = watch(width, "root").evaluate(ROWS)
    assert rows
    for r in rows:
        chk, thumb = r["chk"], r["thumb"]
        assert chk["top"] >= thumb["bottom"] - 1, r
        assert abs((chk["left"] + chk["right"]) - (thumb["left"] + thumb["right"])) <= 4, r


def test_a_name_with_no_space_breaks_inside_its_row(watch: Callable[..., Any], server: Server) -> None:
    with server.db.tx() as c:
        c.execute("UPDATE watch_cards SET name = ? WHERE id = 'w_two'", (LONG_NAME,))
    try:
        ends = (
            watch(320)
            .locator("#wr-w_two .title .t a")
            .evaluate(
                "a => { const r = document.createRange(); r.selectNodeContents(a);"
                " return [Math.max(...[...r.getClientRects()].map(x => x.right)),"
                " a.closest('.title').getBoundingClientRect().right]; }"
            )
        )
    finally:
        with server.db.tx() as c:
            c.execute("UPDATE watch_cards SET name = 'Opt' WHERE id = 'w_two'")
    assert ends[0] <= ends[1] + 1, ends


def test_a_label_wider_than_its_cell_wraps_inside_it_at_320_px_and_200_percent(
    watch: Callable[..., Any],
) -> None:
    labels = watch(320, "browser").evaluate(
        "() => [...document.querySelectorAll('#wr-w_one .sub .ui-lbl')].map(l =>"
        " [l.textContent.trim(), l.scrollWidth - l.clientWidth])"
    )
    assert len(labels) >= 3 and all(over <= 1 for _text, over in labels), labels


def test_a_wide_price_table_never_widens_the_open_panel_at_320_px_and_200_percent(
    watch: Callable[..., Any], server: Server
) -> None:
    with server.db.tx() as c:
        c.execute("UPDATE price_points SET usd = usd * 10000 WHERE scryfall_id = 's-one'")
    try:
        parts = open_price_table(watch(320, "browser"))
    finally:
        with server.db.tx() as c:
            c.execute("UPDATE price_points SET usd = usd / 10000 WHERE scryfall_id = 's-one'")
    assert len(parts) >= 3 and all(over <= 1 for _name, over in parts), parts


def open_price_table(page: Any) -> list[Any]:
    page.locator("#wr-w_one .kebab").click()
    page.get_by_role("menuitem", name="Details", exact=True).click()
    page.locator("#wx-w_one .wx-tbl summary").click()
    return page.locator("#wx-w_one").evaluate(
        "x => { const end = x.getBoundingClientRect().right - parseFloat(getComputedStyle(x).paddingRight);"
        " return [...x.children].filter(k => k.getClientRects().length)"
        ".map(k => [k.className, k.getBoundingClientRect().right - end]); }"
    )


@pytest.mark.parametrize("width", [360, 884, 1280])
def test_a_list_stands_clear_of_the_heading_and_buttons_above_it(watch, width: int) -> None:
    gaps = watch(width).evaluate(
        """() => [...document.querySelectorAll('.watch-page .w-sec')].map(s =>
          s.nextElementSibling.getBoundingClientRect().top -
          Math.max(...[...s.querySelectorAll('.list-head, .btn, .sizeseg')]
            .map(e => e.getBoundingClientRect().bottom)))"""
    )
    assert gaps
    assert all(6.5 <= g <= 7.5 for g in gaps), gaps
