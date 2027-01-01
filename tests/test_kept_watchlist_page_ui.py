from __future__ import annotations

import asyncio
import re

import pytest

from mtg_gateway import theme, ui, watchlist_page

from .conftest import Stack
from .test_scan_browser import _chromium_path
from .test_watchlist import _browser, _post, stack_options  # noqa: F401
from .test_watchlist_rows import PAGE, _many, _priced_many

pytest.importorskip("playwright")


async def _drawn(body: str, width: int, probe: str) -> object:
    from playwright.async_api import async_playwright

    executable = await asyncio.to_thread(_chromium_path)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=executable)
        page = await browser.new_page(viewport={"width": width, "height": 700})
        await page.set_content(f"<!doctype html><style>{theme.CSS}</style>{body}")
        out = await page.evaluate(probe)
        await browser.close()
        return out


async def test_the_rails_pages_join_the_top_bar_only_when_it_is_wide(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(theme, "WAITING_COUNT", None)
    html = theme.render("T", "<p>x</p>", site="S", signed_in=True, csrf="c", sub="u").body.decode()
    html = re.sub(r"<script[^>]*></script>|<link[^>]*>", "", html)
    hrefs = [href for href, _label, _ic in theme.rail_extra()]
    probe = f"""() => {hrefs!r}.map(h => {{
        const a = document.querySelector(`nav.site > a[href="${{h}}"]`);
        return getComputedStyle(a).display !== "none"; }})"""
    assert hrefs
    assert await _drawn(html, 800, probe) == [False] * len(hrefs)
    assert await _drawn(html, 1600, probe) == [True] * len(hrefs)


async def test_a_dotted_lines_outer_box_never_reaches_past_the_edge_it_sits_on() -> None:
    body = f"<div id='at' style='width:300px'>{ui.facts(['one', 'two'])}</div>"
    probe = """() => {
        const at = document.getElementById("at");
        const left = e => e.getBoundingClientRect().left - at.getBoundingClientRect().left;
        return [left(at.firstElementChild), left(at.querySelector(".ui-dots"))]; }"""
    outer, strip = await _drawn(body, 800, probe)
    assert outer >= 0 and strip < 0


async def test_a_long_name_moves_to_the_next_line_whole_before_it_breaks() -> None:
    text = "Please set MTG_WATCHLISTS_ENABLED"
    body = f"<div id='at' style='font:16px monospace;width:270px'>{ui.breakable(text)}</div>"
    probe = """() => {
        const at = document.getElementById("at");
        const walk = document.createTreeWalker(at, NodeFilter.SHOW_TEXT);
        const tops = [];
        for (let n; (n = walk.nextNode()); ) {
            if (!/MTG_|WATCHLISTS_|ENABLED/.test(n.data)) continue;
            const r = document.createRange();
            r.selectNodeContents(n);
            for (const box of r.getClientRects()) tops.push(Math.round(box.top));
        }
        return [new Set(tops).size, tops[0] > at.getBoundingClientRect().top + 10]; }"""
    assert await _drawn(body, 800, probe) == [1, True]


@pytest.mark.parametrize("name", ["MTG_WATCHLISTS_ENABLED", "a@example.test", "/data/gateway.sqlite"])
def test_names_addresses_and_paths_can_break_after_their_marks(name: str) -> None:
    out = ui.breakable(f"Use {name} now")
    assert "<wbr>" in out
    assert re.sub(r"<[^>]*>", "", out) == f"Use {name} now"


async def _watchlist(stack: Stack, query: str, setup) -> str:
    b = await _browser(stack)
    try:
        setup()
        return (await b.http.get(f"/watchlist{query}")).text
    finally:
        await b.aclose()


async def test_an_old_page_link_still_shows_the_rows_it_pointed_at(stack: Stack) -> None:
    page = await _watchlist(stack, f"?offset={PAGE}", lambda: _many(stack, 60))
    assert f"id='wr-w{PAGE:03d}'" in page and page.count("id='wr-w") == 2 * PAGE


def test_periods_with_no_history_are_left_out() -> None:
    labels = [label for label, _key in watchlist_page.CHANGE_KEYS]
    first_key = watchlist_page.CHANGE_KEYS[0][1]
    out = watchlist_page.changes_html({first_key: 2.0})
    assert labels[0] in out
    assert not any(label in out for label in labels[1:])
    assert "unknown" not in watchlist_page.changes_html({})


async def test_the_phone_line_shows_the_prices_day_and_every_period(stack: Stack) -> None:
    page = await _watchlist(stack, "", lambda: _priced_many(stack, 1, days=31))
    sub = page.split("<span class='sub'>", 1)[1].split("<span class='md-hide", 1)[0]
    for label, _key in watchlist_page.CHANGE_KEYS:
        assert f"in {label}<" in sub, label
    day = re.search(r"<b class='px'>.*?</b><span class='kv'>([^<]+)</span>", sub)
    assert day and page.count(day.group(1)) >= 2, sub


async def test_an_alert_saved_without_a_list_field_leaves_the_card_in_its_list(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        _many(stack, 1)
        with stack.gw.db.tx() as c:
            c.execute("UPDATE watch_cards SET list_name = 'Trades' WHERE id = 'w000'")
        r = await _post(b, "/watchlist", {"action": "alerts", "watch_id": "w000", "alert_above": "5"})
        assert r.status_code == 303, r.text
        row = stack.gw.db._one("SELECT list_name FROM watch_cards WHERE id = 'w000'")
        assert row["list_name"] == "Trades"
    finally:
        await b.aclose()


def _box(page: str, box_id: str) -> str:
    return page.split(f"id='{box_id}'", 1)[1].split("<div class='ui-box", 1)[0]


async def test_the_bulk_alert_fields_are_sent_with_the_bulk_form(stack: Stack) -> None:
    page = await _watchlist(stack, "", lambda: _many(stack, 2))
    fields = re.findall(r"<(?:input|select)\b[^>]*name='alert_[^>]*>", _box(page, "w-alerts"))
    assert fields
    assert all("form='w-bulk'" in f for f in fields), fields


async def test_the_sort_and_the_finish_filter_wrap_together(stack: Stack) -> None:
    page = await _watchlist(stack, "", lambda: _many(stack, 2))
    tools = re.search(r"<form class='ui-tools w-top'.*?</form>", page, re.S).group(0)
    group = re.search(r"<span class='ui-fgrp'>(.*)</span><noscript>", tools, re.S)
    assert group and "name='sort'" in group.group(1) and "name='finish'" in group.group(1)
    assert re.search(r"\.ui-tools \.ui-fgrp\{display:flex;flex-wrap:nowrap", theme.CSS)


async def test_stop_watching_does_not_wear_cancels_cross(stack: Stack) -> None:
    page = await _watchlist(stack, "", lambda: _many(stack, 2))
    stop = re.search(r"<a class='btn btn-outline-danger'[^>]*aria-label='Stop watching'.*?</a>", page, re.S)
    cancel = re.search(r"<button[^>]*\bw-clear\b.*?</button>", page, re.S)
    mark = r"<svg[^>]*>(.*?)</svg>"
    assert re.search(mark, stop.group(0), re.S).group(1) != re.search(mark, cancel.group(0), re.S).group(1)
