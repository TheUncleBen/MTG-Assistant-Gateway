from __future__ import annotations

import re

import pytest

from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_small_faults_browser import _large, _tab, chromium  # noqa: F401
from .waits import open_page, redrawn, resize

pytest.importorskip("playwright")

PAGES = (
    "/",
    "/activity",
    "/proposals",
    "/history",
    "/collection",
    "/binder",
    "/cards",
    "/decks",
    "/decks/42",
    "/lists/templates",
    "/account",
    "/reports",
    "/watchlist",
    "/admin",
    "/admin/users",
    "/admin/activity",
    "/admin/metrics",
    "/admin/models",
)


def test_a_binder_row_says_its_facts_once(chromium, server) -> None:  # noqa: F811
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 390)
    for width in (320, 390, 480, 599, 700, 899, 1280):
        for large in (False, True):
            resize(page, {"width": width, "height": 860})
            open_page(page, f"{server.base}/collection?view=list")
            if large:
                _large(page)
            got = page.evaluate(
                """() => [...document.querySelectorAll('ul.colllist .tr.row')].map(t =>
                [...t.querySelectorAll('.sub, .smline')].filter(e => e.checkVisibility()).length)"""
            )
            assert got and max(got) == 1 if width < 900 else max(got) <= 1, (width, large, got)
    page.context.close()


def test_no_tab_stop_is_an_invisible_tick_box(chromium, server) -> None:  # noqa: F811
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 1280)
    bad, glance = {}, set()
    for path in PAGES:
        open_page(page, f"{server.base}{path}")
        for width in (390, 700, 1280):
            resize(page, {"width": width, "height": 860})
            redrawn(page)
            got = page.evaluate(
                """() => [...document.querySelectorAll('input')].filter(i => {
                  if (!/checkbox|radio/.test(i.type) || !i.checkVisibility()) return false;
                  if (i.disabled || i.tabIndex < 0) return false;
                  const r = i.getBoundingClientRect();
                  if (getComputedStyle(i).opacity !== '0' && r.width > 2) return false;
                  return ![...i.labels].some(l =>
                    l.checkVisibility() && l.getBoundingClientRect().width > 2); })
                .map(i => i.className || i.name)"""
            )
            if got:
                bad[path, width] = got
            if page.locator(".glance-lbl").first.is_visible():
                glance.add((path, width))
    assert not bad, bad
    assert ("/activity", 390) in glance and all(w == 390 for _, w in glance), glance
    page.context.close()


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("width", [320, 344, 390, 599])
def test_the_second_list_of_a_filter_row_fills_the_row(
    chromium,  # noqa: F811
    server,  # noqa: F811
    width: int,
    large: bool,
) -> None:
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, width, is_mobile=True, has_touch=True)
    open_page(page, f"{server.base}/cards")
    if large:
        _large(page)
    if not page.locator("[data-add-row]").first.is_visible():
        page.locator("button, summary").filter(has_text=re.compile("filter", re.I)).first.click()
    page.locator("[data-add-row]").first.wait_for(state="visible")
    page.evaluate("() => document.querySelectorAll('[data-add-row]').forEach(b => b.click())")
    redrawn(page)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.cs .rows > :is(.row2,.row3)')].flatMap(r => {
          const b = [...r.children].filter(k => k.matches('.msel-btn') && k.checkVisibility());
          if (b.length < 2) return [];
          const q = b.map(k => k.getBoundingClientRect()), w = r.getBoundingClientRect();
          return [[q[1].top > q[0].bottom - 1, q[1].width, w.width]]; })"""
    )
    assert got and (width == 599 or any(under for under, _, _ in got)), got
    assert all(abs(second - row) < 1.5 for under, second, row in got if under), got
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    page.context.close()


@pytest.mark.parametrize(
    "path", ["/proposals?deck_id=42", "/history?deck_id=42", "/activity", "/admin/activity"]
)
def test_filter_buttons_in_one_row_are_equally_tall(chromium, server, path: str) -> None:  # noqa: F811
    name = "The long and winding story of Teysa Karlov and her many loyal advocates"
    sid, _ = _seed(server)
    page = _tab(chromium, server.base, sid, 390, is_mobile=True, has_touch=True)

    def longer(route) -> None:
        got = route.fetch()
        body = re.sub(r"(<option value='42'[^>]*>)[^<]*", lambda m: m.group(1) + name, got.text())
        route.fulfill(response=got, body=body)

    page.route(re.compile(r"/(proposals|history)\?"), longer)
    for width in (320, 360, 390, 599, 700, 1280):
        for large in (False, True):
            resize(page, {"width": width, "height": 860})
            open_page(page, f"{server.base}{path}")
            if large:
                _large(page)
            rows = page.evaluate(
                """() => [...document.querySelectorAll('.ui-tools .f > .msel-btn')]
                .filter(b => b.checkVisibility())
                .map(b => { const f = b.parentElement.getBoundingClientRect(), r = b.getBoundingClientRect();
                  return [Math.round(f.top), Math.round(r.top), Math.round(r.bottom),
                    b.textContent.trim()]; })"""
            )
            assert rows, (width, large)
            for top in {r[0] for r in rows}:
                line = {(r[1], r[2]) for r in rows if r[0] == top}
                assert len(line) == 1, (width, large, rows)
    page.context.close()
