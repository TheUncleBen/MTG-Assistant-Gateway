from __future__ import annotations

import re

import pytest

from .test_consent_browser import _chromium_or_skip, _launch
from .test_overflow_sweep_browser import _seed, server
from .ui_matrix import DISPLAYS, TEXT_SCALE
from .waits import frame, open_page, resize, still

pytest.importorskip("playwright")

__all__ = ["server"]

BOX = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
SHOWN = ".filter(e => e.getClientRects().length)"


@pytest.fixture
def show(server):
    from playwright.sync_api import sync_playwright

    sid, _pending = _seed(server)
    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)

        def go(path: str, display: str, text: int = 1):
            d = next(d for d in DISPLAYS if d.key == display)
            ctx = browser.new_context(**d.context())
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda r: r.abort())
            page = ctx.new_page()
            r = open_page(page, server.base + path)
            assert r is not None and r.status == 200
            if text > 1:
                page.evaluate(TEXT_SCALE, text)
            still(page)
            frame(page)
            return page

        go.base = server.base
        yield go
        browser.close()


def near(*values: float, by: float = 1) -> bool:
    return max(values) - min(values) <= by


def test_the_first_line_of_an_empty_group_stands_close_under_its_heading(show) -> None:
    page = show("/decks/50/settings", "laptop")
    gaps = page.evaluate(
        "() => [...document.querySelectorAll('.ds-list > li.none')]" + SHOWN + ".map(li => {"
        " const g = document.createRange(); g.selectNodeContents(li);"
        " return g.getBoundingClientRect().top - li.parentElement.getBoundingClientRect().top; })"
    )
    assert gaps and max(gaps) <= 4, gaps


def test_every_settings_row_has_the_same_room_above_and_below(show) -> None:
    page = show("/decks/42/settings", "laptop")
    rows = page.evaluate(
        "() => [...document.querySelectorAll('ul.ds-cats > li')].slice(0, 3).map(li => {"
        " const R = e => e.getBoundingClientRect(), r = R(li);"
        " const all = [...li.querySelectorAll('input:not([type=hidden]), .ds-sw .switch span')]" + SHOWN + ";"
        " return [Math.min(...all.map(e => R(e).top)) - r.top,"
        " r.bottom - Math.max(...all.map(e => R(e).bottom))]; })"
    )
    assert len(rows) == 3
    for above, below in rows:
        assert above >= 8 and below >= 8 and near(above, below, by=4), rows
    name = page.evaluate(
        "() => { const f = document.querySelector('textarea#name');"
        " const r = f.closest('.ui-row').getBoundingClientRect();"
        " const q = f.getBoundingClientRect(); return [q.top - r.top, r.bottom - q.bottom]; }"
    )
    assert near(*name, by=5), name


def test_stacked_switches_keep_one_distance_on_every_width(show) -> None:
    steps = []
    for display in ("phone", "fold-600", "fold-720", "tablet"):
        page = show("/decks/42/settings", display, 2)
        tops = page.evaluate(
            "() => [...document.querySelector('ul.ds-cats > li').querySelectorAll('.ds-sw .switch')]"
            ".map(e => e.getBoundingClientRect().top)"
        )
        steps += [b - a for a, b in zip(tops, tops[1:], strict=False)]
    assert len(steps) >= 8 and near(*steps), steps


@pytest.mark.parametrize("display", ["fold-600", "laptop"])
def test_a_lone_add_template_button_has_its_own_width_at_the_right(show, display: str) -> None:
    page = show("/decks/42/settings", display)
    lone, create = (
        page.evaluate(
            "t => { const b = [...document.querySelectorAll('button, a.btn')]"
            + SHOWN
            + ".find(e => e.textContent.trim().startsWith(t)), r = b.getBoundingClientRect();"
            " return [r.width, r.right]; }",
            words,
        )
        for words in ("Add template", "Create category")
    )
    assert lone[0] < 250 and near(lone[1], create[1]), (lone, create)


@pytest.mark.parametrize("display", ["laptop", "desktop"])
def test_the_two_boxes_of_home_start_on_one_line(show, display: str) -> None:
    page = show("/", display)
    decks = page.locator(".home-decks > .panel").first.evaluate(BOX)
    needs = page.locator(".needs > ul").first.evaluate(BOX)
    first = page.locator(".needs > ul > li").first.evaluate(BOX)
    assert near(decks[1], needs[1], first[1], by=0.5), (decks, needs, first)


@pytest.mark.parametrize("display", ["fold-600", "fold-673", "fold-800", "tablet"])
def test_the_decks_on_home_are_equally_high_in_every_row(show, display: str) -> None:
    page = show("/", display)
    heights = page.evaluate(
        "() => [...document.querySelectorAll('.home .recent > *')]"
        + SHOWN
        + ".map(e => e.getBoundingClientRect().height)"
    )
    assert len(heights) >= 3 and near(*heights), heights


def test_card_results_hold_no_empty_line(show) -> None:
    page = show("/cards?q=sol", "phone")
    gaps = page.evaluate(
        "() => [...document.querySelectorAll('.cardgrid .cc')]" + SHOWN + ".slice(0, 3).map(c => {"
        " const line = s => { const g = document.createRange(); g.selectNodeContents(c.querySelector(s));"
        " return g.getBoundingClientRect(); }, add = c.querySelector('.add').getBoundingClientRect();"
        " return [line('.ty').top - line('.nm > span').bottom, add.top - line('.ty').bottom]; })"
    )
    assert gaps and max(g[1] for g in gaps) < 18, gaps


def test_the_hint_shows_the_picture_of_a_button_without_words(show) -> None:
    page = show("/cards?q=sol", "phone")
    hint = page.locator("#cs-hint")
    assert hint.locator(".h-pic svg").is_visible()
    page = show("/cards?q=sol", "laptop")
    assert not page.locator("#cs-hint .h-pic").is_visible()


def test_games_does_not_stand_alone_on_a_line(show, server) -> None:
    page = show("/cards", "phone")
    source = page.context.request.get(server.base + "/cards").text()
    assert "Paper cards only, unless you change\u00a0Games." in source


@pytest.mark.parametrize("display", ["fold-600", "fold-720", "fold-884", "laptop"])
def test_the_dots_of_a_folder_stand_at_one_place(show, display: str) -> None:
    page = show("/decks", display)
    places = page.evaluate(
        "() => [...document.querySelectorAll('ul.folderlist .folder')].map(f => {"
        " const k = f.querySelector('.kebab').getBoundingClientRect();"
        " const i = f.querySelector('.ic').getBoundingClientRect();"
        " return [f.getBoundingClientRect().right - k.right, (k.top + k.bottom - i.top - i.bottom) / 2]; })"
    )
    assert len(places) == 2
    for right, middle in places:
        assert 4 <= right <= 8 and abs(middle) <= 1, places


@pytest.mark.parametrize("display", ["laptop", "desktop"])
def test_including_these_reaches_the_edge_of_the_fields(show, display: str) -> None:
    page = show("/decks", display)
    slot = page.locator(".spanel .colors .slot").first.evaluate(BOX)
    row = page.locator(".spanel .colors .in").first.evaluate(BOX)
    assert near(slot[2], row[2]), (slot, row)


@pytest.mark.parametrize("display", ["laptop", "tablet"])
def test_the_small_lines_of_a_new_package_are_level(show, display: str) -> None:
    page = show("/decks", display)
    page.evaluate("() => document.querySelector('[data-box-open=newpkg]').click()")
    page.locator("#newpkg").wait_for(state="visible")
    still(page)
    tops = page.evaluate(
        "() => [...document.querySelectorAll('#newpkg .dx-n, #newpkg .dx-under > span')]"
        + SHOWN
        + ".map(e => {"
        " const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect().top; })"
    )
    assert len(tops) >= 2 and near(tops[0], tops[1], by=0.6), tops


@pytest.mark.parametrize(("display", "order"), [("fold-720", "last"), ("laptop", "last"), ("phone", "first")])
def test_the_three_buttons_of_decks_share_one_width_and_the_main_one_stands_right(
    show, display: str, order: str
) -> None:
    page = show("/decks", display)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.dkrow > .acts > .btn')]" + SHOWN + ".map(e => {"
        " const r = e.getBoundingClientRect(); return [e.textContent.trim(), r.left, r.top, r.width]; })"
    )
    assert len(got) == 3
    main = next(g for g in got if g[0] == "New deck")
    rest = [g for g in got if g is not main]
    if order == "last":
        assert near(*(g[3] for g in got)) and near(*(g[2] for g in got)), got
        assert all(main[1] > g[1] for g in rest), got
    else:
        assert all(main[2] < g[2] for g in rest) and near(*(g[3] for g in rest)), got


def test_no_templates_are_told_once(show) -> None:
    page = show("/decks/42/settings", "phone", 2)
    page.evaluate(
        "() => [...document.querySelectorAll('button, a.btn')]"
        ".find(b => b.textContent.trim().startsWith('Add template')).click()"
    )
    box = page.locator(".mtgbox:visible")
    box.locator("a[href*='lists']").first.wait_for()
    still(page)
    assert box.locator("a[href*='lists']:visible").count() == 1, box.inner_text()
    assert "A snapshot" not in box.inner_text()


@pytest.mark.parametrize("display", ["phone", "app"])
def test_the_bar_of_the_scan_page_reaches_under_the_menu(show, display: str) -> None:
    page = show("/scan", display)
    page.locator(".scan .controls").wait_for()
    page.evaluate("() => window.scrollTo(0, 0)")
    still(page)
    bar = page.locator(".scan .controls").evaluate(BOX)
    menu = page.locator(".tabbar").evaluate(BOX)
    assert page.locator(".scan .controls").evaluate("e => getComputedStyle(e).position") == "sticky"
    assert bar[3] <= menu[1] - 20 or 0.5 <= bar[3] - menu[1] <= 1.5, (bar, menu)


def test_the_focus_ring_of_a_found_card_has_the_shared_color(show) -> None:
    page = show("/cards?q=sol", "laptop")
    page.locator("#cs-q, input[type=search]").first.focus()
    pic = page.locator(".cardgrid .cc button.pic").first
    for _ in range(40):
        page.keyboard.press("Tab")
        if pic.evaluate("e => e === document.activeElement"):
            break
    ring, focus = pic.evaluate(
        "e => { const d = document.createElement('i'); d.style.color = 'var(--focus)'; e.append(d);"
        " const c = getComputedStyle(d).color; d.remove(); return [getComputedStyle(e).outlineColor, c]; }"
    )
    assert ring == focus


def test_the_main_button_of_decks_is_last_where_three_stand_in_a_row(show) -> None:
    page = show("/decks", "fold-open", 2)
    acts = page.locator(".dkrow > .acts")
    boxes = {b.inner_text().strip(): b.evaluate(BOX) for b in acts.locator(".btn").all()}
    tops = [b[1] for b in boxes.values()]
    main = boxes["New deck"]
    if near(*tops):
        assert main[0] == max(b[0] for b in boxes.values()), boxes
    assert main[2] <= page.locator(".spanel:visible").first.evaluate(BOX)[2] + 0.5


def test_the_list_shows_the_picture_of_its_watch_button_in_the_hint(show) -> None:
    page = show("/cards?q=sol&view=list", "laptop")
    assert page.locator("#cs-hint .h-pic svg").is_visible()


def test_a_card_without_a_cost_keeps_no_line_for_it_in_one_column(show) -> None:
    page = show("/cards?q=sol", "phone", 2)
    gaps = page.evaluate(
        "() => [...document.querySelectorAll('.cardgrid .cc')]"
        + SHOWN
        + ".filter(c => c.querySelector('.nm > .mana:empty')).map(c =>"
        " c.querySelector('.ty').getBoundingClientRect().top"
        " - c.querySelector('.nm > span').getBoundingClientRect().bottom)"
    )
    assert gaps and max(gaps) < 24, gaps


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("fold-600", 1), ("laptop", 1)])
def test_add_template_and_delete_unused_share_one_look(show, display: str, text: int) -> None:
    page = show("/decks/50/settings", display, text)
    add = page.locator("#catform a.btn", has_text="Add template").evaluate(BOX)
    drop = page.locator("#catform .ds-unused .btn").evaluate(BOX)
    assert near(add[2] - add[0], drop[2] - drop[0]), (add, drop)
    assert near(drop[2], page.locator("#catnew .btn").evaluate(BOX)[2])
    assert near(add[1], drop[1]) is (display == "laptop")


def test_add_template_fills_its_panel_on_a_phone(show) -> None:
    page = show("/decks/42/settings", "phone")
    add = page.locator("#catform a.btn", has_text="Add template").evaluate(BOX)
    create = page.locator("#catnew .btn").evaluate(BOX)
    assert near(add[0], create[0]) and near(add[2], create[2])


def test_add_template_and_delete_unused_stay_inside_their_form(show) -> None:
    page = show("/decks/50/settings", "fold-600", 2)
    form = page.locator("#catform").evaluate(BOX)
    for button in page.locator("#catform .acts .btn").all():
        if button.is_visible():
            box = button.evaluate(BOX)
            assert box[0] >= form[0] - 1 and box[2] <= form[2] + 1, (box, form)


@pytest.mark.parametrize("display", ["phone", "app"])
def test_no_line_of_the_start_of_card_search_holds_one_word(show, display: str) -> None:
    page = show("/cards", display, 2)
    lines = page.evaluate(
        "() => { const p = [...document.querySelectorAll('p')]"
        ".find(e => e.textContent.includes('Paper cards'));"
        " const t = [...p.childNodes].find(n => n.nodeType === 3), lines = {};"
        " const g = document.createRange();"
        " let at = 0; for (const w of p.textContent.split(/\\s/)) {"
        " g.setStart(t, at); g.setEnd(t, at + w.length); at += w.length + 1;"
        " const y = Math.round(g.getBoundingClientRect().top); (lines[y] = lines[y] || []).push(w); }"
        " return Object.values(lines); }"
    )
    assert len(lines) > 1 and all(len(x) > 1 for x in lines), lines


@pytest.mark.parametrize("width", [600, 640, 655, 680, 700, 760])
def test_add_template_and_delete_unused_stay_inside_their_form_in_a_window(show, width: int) -> None:
    page = show("/decks/50/settings", "laptop")
    resize(page, {"width": width, "height": 800})
    page.evaluate(TEXT_SCALE, 2)
    still(page)
    frame(page)
    form = page.locator("#catform").evaluate(BOX)
    boxes = [b.evaluate(BOX) for b in page.locator("#catform .acts .btn").all() if b.is_visible()]
    assert len(boxes) >= 2
    for box in boxes:
        assert form[0] - 0.5 <= box[0] and box[2] <= form[2] + 0.5, (box, form)
    assert near(*(b[2] - b[0] for b in boxes)), boxes


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("app", 2), ("fold-600", 2)])
def test_large_card_results_in_one_column_hold_no_empty_line_under_a_name(
    show, display: str, text: int
) -> None:
    page = show("/cards?q=s", display, text)
    page.evaluate("() => { document.documentElement.dataset.cardSize = 'l'; }")
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    still(page)
    frame(page)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.cardgrid .nm > span:first-child')]" + SHOWN + ".map(e => {"
        " const g = document.createRange(); g.selectNodeContents(e);"
        " return e.getBoundingClientRect().bottom - g.getBoundingClientRect().bottom; })"
    )
    lefts = page.evaluate(
        "() => new Set([...document.querySelectorAll('.cardgrid .cc')]" + SHOWN + ".map(e =>"
        " Math.round(e.getBoundingClientRect().left))).size"
    )
    assert lefts == 1 and got and max(got) < 12, (lefts, got)


@pytest.mark.parametrize("width", [600, 645, 700])
def test_the_buttons_of_the_categories_are_equally_wide_without_scripts(show, width: int) -> None:
    page = show("/decks/50/settings", "laptop")
    plain = page.context.browser.new_context(
        java_script_enabled=False, viewport={"width": width, "height": 800}
    )
    plain.add_cookies(page.context.cookies())
    page = plain.new_page()
    open_page(page, show.base + "/decks/50/settings", idle=False)
    page.evaluate(TEXT_SCALE, 2)
    form = page.locator("#catform").evaluate(BOX)
    boxes = [b.evaluate(BOX) for b in page.locator("#catform .acts > .btn").all()]
    assert len(boxes) >= 2, boxes
    assert near(*(b[2] - b[0] for b in boxes)), boxes
    assert all(form[0] - 0.5 <= b[0] and b[2] <= form[2] + 0.5 for b in boxes), (boxes, form)


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("app", 2)])
def test_a_large_card_result_without_a_cost_holds_no_empty_cost_line(show, display: str, text: int) -> None:
    page = show("/cards?q=sol", display, text)
    page.evaluate("() => { document.documentElement.dataset.cardSize = 'l'; }")
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    still(page)
    frame(page)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.cardgrid .nm > .mana:empty')].map(e =>"
        " e.getBoundingClientRect().height)"
    )
    assert got and max(got) == 0, got
