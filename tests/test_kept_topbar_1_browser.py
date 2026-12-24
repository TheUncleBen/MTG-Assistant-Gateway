from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mtg_gateway import waiting_strip

from .test_kept_topbar_suggest_browser import chromium, made_page, rows_of, server
from .test_suggest_browser import Server
from .waits import frame, open_page, poll

pytest.importorskip("playwright")

__all__ = ["chromium", "server"]

PHONE = {"viewport": {"width": 390, "height": 844}, "has_touch": True, "is_mobile": True}
RAIL = {"viewport": {"width": 800, "height": 900}, "has_touch": True, "is_mobile": True}
TAB = "<a href='#'><svg class='i' viewBox='0 0 24 24'></svg><span class='lbl'>{}</span>{}</a>"
PADDING = "() => parseFloat(getComputedStyle(document.documentElement).scrollPaddingBottom)"


@contextmanager
def real_page(chromium, server: Server, path: str, **context) -> Iterator[object]:
    ctx = chromium.new_context(reduced_motion="reduce", **context)
    try:
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}{path}", idle=False)
        frame(page)
        yield page
    finally:
        ctx.close()


def tabbar(*labels: str, count: str = "") -> str:
    tabs = "".join(
        TAB.format(label, f"<span class='nb'>{count}</span>" if count and i == 1 else "")
        for i, label in enumerate(labels)
    )
    return f"<header class='topbar'><div class='wrap'></div></header><nav class='tabbar'>{tabs}</nav>"


def test_a_taller_top_bar_never_covers_what_is_jumped_to(chromium, server: Server) -> None:
    body = (
        "<header class='topbar'><div class='wrap'><div id='tall' style='height:120px'>links</div></div>"
        "</header><main><div style='height:900px'></div><input id='to'>"
        "<div style='height:900px'></div></main>"
    )
    jumped = (
        "() => { const t = document.getElementById('to'); window.scrollTo(0, 0);"
        " t.scrollIntoView({block: 'start'}); return t.getBoundingClientRect().top"
        " - document.querySelector('.topbar').getBoundingClientRect().bottom; }"
    )
    with made_page(chromium, server, body) as page:
        for height in (120, 190):
            page.evaluate("h => { document.getElementById('tall').style.height = h + 'px'; }", height)
            frame(page)
            frame(page)
            assert page.evaluate(jumped) >= 0, height


def test_room_is_kept_for_back_to_top_while_it_is_still_hidden(chromium, server: Server) -> None:
    with real_page(chromium, server, "/guide", **PHONE) as page:
        topic = page.locator("main a[href^='/guide/']").first.get_attribute("href")
        open_page(page, f"{server.base}{topic}", idle=False)
        frame(page)
        assert page.locator(".gtop").is_hidden()
        taken = page.evaluate(
            "() => { const g = document.querySelector('.gtop'); g.classList.remove('hide');"
            " const h = innerHeight - g.getBoundingClientRect().top; g.classList.add('hide'); return h; }"
        )
        assert page.evaluate(PADDING) >= taken


def test_the_side_rail_takes_no_room_at_the_foot_of_the_window(chromium, server: Server) -> None:
    with real_page(chromium, server, "/decks", **RAIL) as page:
        bar = page.evaluate("() => getComputedStyle(document.querySelector('.tabbar')).flexDirection")
        assert bar == "column"
        assert page.evaluate(PADDING) < 900 / 3


def test_the_apply_bar_sits_right_on_the_phones_tab_bar_at_large_text(chromium, server: Server) -> None:
    with real_page(chromium, server, "/decks", **PHONE) as page:
        page.add_style_tag(content=waiting_strip.LIST_CSS + "html{font-size:28px !important}")
        page.evaluate(
            "() => { const m = document.querySelector('main');"
            " m.insertAdjacentHTML('beforeend', \"<div style='height:1500px'></div>"
            "<div class='wbar'><span class='count'>2 waiting</span></div>\"); }"
        )
        gap = (
            "() => document.querySelector('.tabbar').getBoundingClientRect().top"
            " - document.querySelector('.wbar').getBoundingClientRect().bottom"
        )
        poll(page, lambda: abs(page.evaluate(gap)) <= 1)


@pytest.mark.parametrize("when", ["from-the-start", "after-the-text-size-changes-in-place"])
def test_the_rail_widens_so_no_label_breaks_inside_a_word(chromium, server: Server, when: str) -> None:
    body = tabbar("Home", "Collectiontracking", "Decks")
    big = "body{--tab-label:24px}"
    style = big if when == "from-the-start" else ""
    with made_page(chromium, server, body, style=style, cls="has-tabbar", width=1000, phone=True) as page:
        if not style:
            page.add_style_tag(content=big)
        lbl = ".tabbar > a:nth-child(2) .lbl"
        fits = (
            "s => { const l = document.querySelector(s); const r = l.getBoundingClientRect();"
            " const b = document.querySelector('.tabbar').getBoundingClientRect();"
            " return l.scrollWidth <= l.clientWidth && r.left >= b.left && r.right <= b.right; }"
        )
        poll(page, lambda: page.evaluate(fits, lbl))
        assert page.evaluate("() => getComputedStyle(document.querySelector('.tabbar')).flexDirection") == (
            "column"
        )
        assert rows_of(page, lbl, "Collectiontracking") == 1


def test_a_tabs_count_grows_only_while_it_stays_beside_the_icon_and_inside_its_tab(
    chromium, server: Server
) -> None:
    body = tabbar("Home", "Decks", "Cards", "Scan", "More", count="99+")
    with made_page(
        chromium,
        server,
        body,
        style="html{font-size:28px !important}",
        cls="has-tabbar",
        width=320,
        phone=True,
    ) as page:
        got = page.evaluate(
            "() => { const nb = document.querySelector('.tabbar .nb'),"
            " a = nb.closest('a').getBoundingClientRect(), b = nb.getBoundingClientRect();"
            " return {mid: a.left + a.width / 2, end: a.right, left: b.left, right: b.right}; }"
        )
        assert got["mid"] <= got["left"] and got["right"] <= got["end"], got
