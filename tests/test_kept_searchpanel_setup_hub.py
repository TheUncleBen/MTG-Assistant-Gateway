from __future__ import annotations

import re

import httpx
import pytest

from mtg_gateway import searchpanel as sp
from mtg_gateway import setup_hub, theme

from .test_cardsearch_browser import _chromium, _page
from .test_settings_page_browser import _admin, server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn, resize

pytest.importorskip("playwright")

__all__ = ["server"]

LINES = """([box, word]) => {
  const el = document.querySelector(box);
  const texts = [], walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) texts.push(walk.currentNode);
  const all = texts.map(t => t.data).join(""), from = all.indexOf(word), tops = new Set();
  let at = 0;
  for (const t of texts) {
    for (let i = 0; i < t.data.length; i++, at++) {
      if (at < from || at >= from + word.length) continue;
      const r = document.createRange();
      r.setStart(t, i);
      r.setEnd(t, i + 1);
      tops.add(Math.round(r.getClientRects()[0].top));
    }
  }
  return tops.size;
}"""


def _doc(body: str) -> str:
    return (
        "<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<style>{theme.CSS}</style><main>{body}</main>"
    )


@pytest.fixture
def browser():
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            yield b
        finally:
            b.close()


def _panel(sheet: str) -> str:
    return _doc(f"<form class='panel spanel'>{sheet}</form>")


def _sheet(inner: str) -> str:
    return sp.filters_sheet(inner, show_html="<button>Show</button>", clear_html="")


def test_without_scripts_the_filter_groups_show_though_nothing_can_open_the_sheet(browser) -> None:
    html = _panel(_sheet(sp.filter_grid([sp.group("Rarity", "<input name='r'>")])))
    for scripts, seen in ((True, False), (False, True)):
        page = browser.new_page(viewport={"width": 390, "height": 800}, java_script_enabled=scripts)
        page.set_content(html)
        assert page.locator("input[name=r]").is_visible() is seen, scripts
        page.close()


def test_the_sheet_with_only_the_card_size_is_a_short_one_at_the_bottom(browser) -> None:
    page = browser.new_page(viewport={"width": 390, "height": 800})
    boxes = {}
    for name, inner in (("groups", sp.filter_grid([sp.group("Rarity", "<input>")])), ("none", "")):
        page.set_content(_panel(_sheet(inner)))
        page.evaluate("document.getElementById('sp-filters').classList.add('open')")
        boxes[name] = page.locator("#sp-filters").bounding_box()
    assert boxes["groups"]["height"] == 800
    assert boxes["none"]["height"] < 400 and boxes["none"]["y"] + boxes["none"]["height"] == 800, boxes


def test_the_results_bar_breaks_after_sort_so_nothing_is_alone_on_a_row_at_small_widths(browser) -> None:
    bar = sp.results_bar(
        count_html=sp.count_html("1,234 cards", count_id="c"),
        sort_html=sp.sort_group(
            order_name="o", orders=[("n", "Name")], order="n", order_id="o", dir_name="d"
        ),
        view_html=sp.view_group("grid"),
        clear_html="<a class='btn sp-clear clr' href='?'>Clear filters</a>",
    )
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_content(_panel(bar))
    alone = []
    for width in range(600, 690, 10):
        resize(page, {"width": width, "height": 800})
        rows: dict[int, list[str]] = {}
        for name in (".cnt", ".sort", ".view", ".cardsize", ".clr"):
            box = page.locator(f".rbar {name}").bounding_box()
            assert box, (width, name)
            rows.setdefault(round((box["y"] + box["height"] / 2) / 20), []).append(name)
        alone += [(width, r) for r in rows.values() if len(r) == 1]
    assert alone == []


def test_a_word_of_a_copy_box_stays_whole_where_it_fits_a_line(browser) -> None:
    words = ("claude.ai", "mtg-gateway")
    value = "Connect claude.ai to the mtg-gateway and ask claude.ai about mtg-gateway decks"
    page = browser.new_page(viewport={"width": 800, "height": 800})
    page.set_content(_doc(f"<div id='w'>{setup_hub.copy_field('k', 'Text', value, rows=3)}</div>"))
    split = []
    for width in range(180, 520, 4):
        page.evaluate("w => document.getElementById('w').style.width = w + 'px'", width)
        split += [(width, w) for w in words if page.evaluate(LINES, ["#k", w]) != 1]
    assert split == []


def test_a_long_identifier_breaks_only_at_its_parts_so_all_of_a_copy_box_shows(server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    with httpx.Client(base_url=server.base) as c:
        guide = c.get("/install", headers={"Sec-Fetch-Mode": "navigate"}).text
    styles = "".join(re.findall(r"<style[^>]*>.*?</style>", guide, re.S))
    word = "set_quantity_of_every_card_in_the_whole_deck"
    box = setup_hub.copy_field("k", "Text", f"Call {word} once", rows=3)
    parts = ("set_", "quantity_", "every_", "card_", "whole_", "deck")
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 800, "height": 800})
        page.set_content(_doc(f"{styles}<div id='w'>{box}</div>"))
        cut, wrapped = [], False
        for width in range(180, 460, 7):
            page.evaluate("w => document.getElementById('w').style.width = w + 'px'", width)
            over = page.evaluate(
                "() => { const e = document.getElementById('k'); return e.scrollWidth - e.clientWidth; }"
            )
            cut += [(width, "hidden", over)] if over > 0 else []
            cut += [(width, part) for part in parts if page.evaluate(LINES, ["#k", part]) != 1]
            wrapped = wrapped or page.evaluate(LINES, ["#k", word]) > 1
        b.close()
    assert wrapped and cut == []


def test_a_narrow_settings_switch_floats_beside_the_first_line_of_its_name(server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = _admin(server)
    with sync_playwright() as p:
        b, page, errors = _page(p, server, sid, 320, "light", None)
        open_page(page, f"{server.base}/admin/settings")
        page.evaluate(ROOT_200)
        redrawn(page)
        rows = page.evaluate(
            """() => [...document.querySelectorAll('.set-row.sw')]
              .filter(r => r.getBoundingClientRect().height && !r.classList.contains('wide-word'))
              .map(r => {
                const sw = () => r.querySelector('.set-sw').getBoundingClientRect().top;
                const label = r.querySelector('.set-label'), over = r.classList.contains('name-over');
                const lines = () => { const g = document.createRange(); g.selectNodeContents(label);
                  return new Set([...g.getClientRects()].map(q => Math.round(q.top))).size; };
                const now = label.getBoundingClientRect(), at = sw(), under = lines();
                const width = label.style.maxWidth;
                label.style.maxWidth = ''; r.classList.remove('name-over');
                const beside = lines();
                if (over) r.classList.add('name-over');
                label.style.maxWidth = width;
                return [r.id, over, at, now.top, now.bottom, label.getClientRects()[0].bottom, beside, under];
              })"""
        )
        b.close()
    assert rows and errors == []
    beside = [r for r in rows if not r[1]]
    assert beside and [r for r in beside if r[2] >= r[5]] == [], beside
    over = [r for r in rows if r[1]]
    assert [r for r in over if r[2] < r[4] - 1 or r[6] <= 2 or r[7] >= r[6]] == [], over


def test_a_long_text_setting_wraps_so_the_whole_value_shows(server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = _admin(server)
    with sync_playwright() as p:
        b, page, errors = _page(p, server, sid, 320, "light", None)
        open_page(page, f"{server.base}/admin/settings")
        box = page.locator("[name=v_archidekt_backup_folder]")
        box.fill("Weekly copies of every deck and the whole collection kept by the gateway")
        size = box.evaluate("e => [e.scrollWidth, e.clientWidth, e.scrollHeight, e.clientHeight]")
        b.close()
    assert errors == []
    assert size[0] <= size[1] + 1 and size[2] <= size[3] + 1, size
