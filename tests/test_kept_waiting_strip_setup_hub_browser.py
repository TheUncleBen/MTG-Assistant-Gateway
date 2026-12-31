from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.setup_hub import INSTALL_CSS, copy_field

from .test_cardsearch_browser import _chromium
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

THREE_ROWS = "one\ntwo\nsix"

CHANGES = """() => [...document.querySelectorAll('.propbox .wrow')].map(r => ({
  pick: r.querySelector('.pick').getBoundingClientRect().toJSON(),
  review: r.querySelector('.review').getBoundingClientRect().toJSON(),
  row: r.getBoundingClientRect().toJSON(),
  list: r.closest('.ylist').querySelector('.pick.all').getBoundingClientRect().toJSON()}))"""

FIELDS = """() => [...document.querySelectorAll('.copyline > code.copyval')].map(v => {
  const range = document.createRange(); range.selectNodeContents(v);
  const tops = [...range.getClientRects()].map(r => r.top).sort((a, b) => a - b);
  const half = parseFloat(getComputedStyle(v).lineHeight) / 2;
  return {id: v.id, lines: 1 + tops.filter((t, i) => i && t - tops[i - 1] > half).length,
    value: v.getBoundingClientRect().toJSON(), line: v.parentElement.clientWidth,
    whole: (() => { const old = v.style.cssText; v.style.cssText +=
      ';flex:none;max-width:none;width:max-content;white-space:nowrap';
      const w = v.getBoundingClientRect().width; v.style.cssText = old; return w; })(),
    copy: v.parentElement.querySelector('.btn').getBoundingClientRect().toJSON()};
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
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    s = Server(Path(tmp_path_factory.mktemp("deckbox")), writes_enabled=True)
    s.start()
    try:
        sid = _link(s)
        decks = s.app.state.gateway.decks

        async def propose() -> None:
            for name in ("Opt", "Arcane Signet"):
                await decks.propose("user-1", "42", [{"action": "add", "card_name": name}])

        with ThreadPoolExecutor(1) as other:
            other.submit(asyncio.run, propose()).result()
        yield s, sid
    finally:
        s.stop()


@pytest.fixture
def open_at(browser: Any, server: tuple[Server, str]) -> Iterator[Callable[..., Any]]:
    contexts: list[Any] = []
    s, sid = server

    def go(path: str, width: int, large: bool = False) -> Any:
        ctx = browser.new_context(viewport={"width": width, "height": 900})
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(s.base) else r.abort())
        page = ctx.new_page()
        open_page(page, f"{s.base}{path}")
        if large:
            page.evaluate(ROOT_200)
            redrawn(page)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def deck_box(open_at: Callable[..., Any], width: int, large: bool) -> Any:
    page = open_at("/decks/42", width)
    page.click("a.soc.prop")
    page.locator(".propbox .wrow").first.wait_for()
    if large:
        page.evaluate(ROOT_200)
        redrawn(page)
    return page


@pytest.mark.parametrize("width", [320, 390])
def test_with_large_text_review_goes_under_its_change_and_stays_44_px_high(
    open_at: Callable[..., Any], width: int
) -> None:
    rows = deck_box(open_at, width, True).evaluate(CHANGES)
    assert len(rows) == 2
    for r in rows:
        assert r["review"]["top"] >= r["pick"]["bottom"] - 1, r
        assert r["review"]["height"] >= 44, r


def test_with_plain_text_review_sits_beside_its_change(open_at: Callable[..., Any]) -> None:
    rows = deck_box(open_at, 390, False).evaluate(CHANGES)
    assert len(rows) == 2
    assert all(r["review"]["left"] >= r["pick"]["right"] - 1 for r in rows), rows


@pytest.mark.parametrize("width", [390, 1280])
def test_the_boxes_changes_line_up_with_its_tick_all_line_without_a_list_indent(
    open_at: Callable[..., Any], width: int
) -> None:
    rows = deck_box(open_at, width, False).evaluate(CHANGES)
    assert len(rows) == 2
    assert all(abs(r["row"]["left"] - r["list"]["left"]) <= 1 for r in rows), rows


def test_apply_and_reject_take_a_row_each_when_both_words_do_not_fit_one_at_320_px_and_200_percent(
    open_at: Callable[..., Any],
) -> None:
    page = deck_box(open_at, 320, True)
    for box in page.locator(".propbox input[name=pick]").all():
        box.check()
    buttons = page.evaluate(
        "() => [...document.querySelectorAll('.propbox .wbar button[name=action]')].map(b => {"
        " const r = document.createRange(); r.selectNodeContents(b); const x = b.getBoundingClientRect();"
        " return [b.textContent, r.getClientRects().length, x.top, x.bottom]; })"
    )
    [reject, apply] = buttons
    assert apply[1] == 1 and reject[1] == 1, buttons
    assert apply[2] >= reject[3], buttons


@pytest.mark.parametrize("width,large", [(320, False), (390, False), (390, True)])
def test_copy_stays_beside_a_value_that_fits_on_one_line_of_the_full_width(
    open_at: Callable[..., Any], width: int, large: bool
) -> None:
    fields = open_at("/install?for=chatgpt", width, large).evaluate(FIELDS)
    assert len(fields) == 2
    for f in fields:
        under = f["copy"]["top"] >= f["value"]["bottom"]
        assert under is (f["whole"] > f["line"] + 1), f


def test_copy_sits_beside_a_one_line_value_on_a_wide_screen(open_at: Callable[..., Any]) -> None:
    fields = open_at("/install?for=chatgpt", 1280).evaluate(FIELDS)
    assert len(fields) == 2
    assert all(f["copy"]["left"] >= f["value"]["right"] and f["lines"] == 1 for f in fields), fields


def test_a_text_of_several_short_rows_takes_the_whole_row_with_copy_under_it(browser: Any) -> None:
    ctx = browser.new_context(viewport={"width": 700, "height": 600})
    try:
        page = ctx.new_page()
        page.set_content(f"<style>{INSTALL_CSS}</style>{copy_field('k', 'Text', THREE_ROWS, rows=3)}")
        line = page.locator(".copyline").bounding_box()
        text = page.locator(".copytext").bounding_box()
        copy = page.locator(".copyline > .btn").bounding_box()
        assert line and text and copy
        assert abs(text["width"] - line["width"]) <= 1, (line, text)
        assert copy["y"] >= text["y"] + text["height"], (text, copy)
    finally:
        ctx.close()
