from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from mtg_gateway import report_page as rp
from mtg_gateway.companion import stats_strip

from .test_guide_forum_reports_pages_browser import LINES, REPORT, at, chromium
from .test_kept_topbar_suggest_browser import server
from .test_report_heading_order_browser import _live, _report

pytest.importorskip("playwright")

__all__ = ["at", "chromium", "server"]

LAST_ALONE = """h => { const w = document.createTreeWalker(h, 4), at = []; let n;
  while ((n = w.nextNode())) for (const m of n.data.matchAll(/[^\\s\\u00a0]+/g)) {
    const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
    at.push(r.getBoundingClientRect()); }
  return at.length > 2 && at.at(-1).top >= at.at(-2).bottom - 2; }"""


@pytest.mark.parametrize("width,text", [(320, 28), (360, 28), (360, 21), (600, 28), (360, 14)])
def test_the_list_of_games_stays_inside_the_page(chromium: Any, server: Any, width: int, text: int) -> None:
    r = _report("forge")
    body = rp.report_page_html(r, stats_html=stats_strip(r["stats"]))
    with _live(chromium, server, body, width, text) as page:
        page.evaluate("() => { document.querySelector('.rv-det.games').open = true; }")
        assert page.evaluate("document.documentElement.scrollWidth") <= width
        table = page.locator(".rv-games")
        head, row = table.locator(".tr.th"), table.locator(".tr:not(.th)").first
        in_columns = row.evaluate("r => getComputedStyle(r).display") == "grid"
        assert head.is_visible() == in_columns
        assert in_columns == (text == 14)


@pytest.mark.parametrize("width,beside", [(320, False), (360, False), (600, False), (720, True)])
def test_a_reports_count_shares_a_line_with_its_details(
    at: Callable[..., Any], width: int, beside: bool
) -> None:
    with at(REPORT, width, zoom=200) as page:
        heads = page.locator(".ig-info > summary:visible").all()
        assert len(heads) >= 3
        for head in heads:
            n, d = head.locator(".n").bounding_box(), head.locator(".disc").bounding_box()
            if beside:
                assert min(n["y"] + n["height"], d["y"] + d["height"]) - max(n["y"], d["y"]) > 10, (n, d)
            else:
                assert -1 <= d["y"] - n["y"] - n["height"] < 20 and n["width"] > d["width"], (n, d)
            assert d["x"] + d["width"] <= width


@pytest.mark.parametrize("width,zoom", [(360, 100), (600, 200), (1280, 100)])
def test_a_reports_details_button_is_as_high_as_its_sister(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at(REPORT, width, zoom=zoom) as page:
        want = page.locator(".ig-more .disc:visible").first.bounding_box()["height"]
        for one in page.locator(".ig-info .disc:visible").all():
            pill, row = one.bounding_box(), one.locator("xpath=ancestor::summary").bounding_box()
            assert abs(pill["height"] - want) <= 2
            assert row["y"] <= pill["y"] and pill["y"] + pill["height"] <= row["y"] + row["height"], pill


@pytest.mark.parametrize("width,zoom", [(320, 200), (360, 100), (360, 200)])
def test_a_long_user_name_stays_inside_a_thread(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/forum/thread/700002", width, zoom=zoom) as page:
        page.evaluate(
            "() => { const n = 'a_very_long_user_name_'.repeat(3);"
            " document.querySelector('.fm-post .ph b').textContent = n;"
            " const s = document.querySelector('.fm .phead .ui-sub');"
            " s.textContent = 'Started by ' + n; }"
        )
        for sel in (".fm-post .ph b", ".fm .phead .ui-sub"):
            assert page.locator(sel).evaluate("e => e.getBoundingClientRect().right") <= width - 14


@pytest.mark.parametrize("sid", ["how-compare", "exp-fresh", "exp-approvals"])
@pytest.mark.parametrize("width", [344, 360, 600, 673])
def test_a_guide_title_leaves_no_word_alone(at: Callable[..., Any], sid: str, width: int) -> None:
    with at(f"/guide/{sid}", width, zoom=200) as page:
        head = page.locator(f"#{sid}-h")
        assert not head.evaluate(LAST_ALONE)
        assert head.evaluate("h => h.scrollWidth <= h.clientWidth + 1")


def test_a_tool_name_that_fits_its_line_stays_whole(at: Callable[..., Any]) -> None:
    with at("/guide/ref-tools", 360, zoom=200) as page:
        lines = page.evaluate(LINES, ".gadv td code")
        long = page.evaluate(
            "() => [...document.querySelectorAll('.gadv td code')].map(c => {"
            " const r = document.createRange(), td = c.closest('td'), s = getComputedStyle(td);"
            " r.selectNodeContents(c);"
            " const room = td.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);"
            " return [...r.getClientRects()].reduce((w, x) => w + x.width, 0) > room; })"
        )
        assert len(lines) > 20
        assert [n for n, wide in zip(lines, long, strict=True) if not wide and n > 1] == []


@pytest.mark.parametrize("width,zoom", [(320, 200), (344, 200), (360, 200), (360, 100), (1280, 100)])
def test_a_posts_menu_stands_on_its_first_line(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/forum/thread/700002", width, zoom=zoom) as page:
        for head in page.locator(".fm-post .ph:has(> .kebab)").all():
            menu, face = head.locator(".kebab").bounding_box(), head.locator(".avatar").bounding_box()
            name = head.locator("b").bounding_box()
            assert abs(menu["y"] + menu["height"] / 2 - face["y"] - face["height"] / 2) <= 2
            assert name["x"] + name["width"] <= menu["x"] + 1
            assert min(menu["width"], menu["height"]) >= 44


def test_both_text_styles_count_when_the_choice_starts_inside_a_word(at: Callable[..., Any]) -> None:
    with at("/forum/thread/700002", 1280) as page:
        words = page.locator("form.newcomment textarea")
        for first, second, want in (
            ("bold", "italic", "_**one two**_\n_**three**_ four"),
            ("italic", "bold", "**_one two_**\n**_three_** four"),
        ):
            words.fill("one two\nthree four")
            words.evaluate("t => { t.focus(); t.setSelectionRange(1, 11); }")
            page.locator(f".rt button[data-mark={first}]").click()
            page.locator(f".rt button[data-mark={second}]").click()
            assert words.input_value() == want


def test_a_reports_label_under_its_title_keeps_a_gap(at: Callable[..., Any]) -> None:
    with at("/reports", 360, zoom=200) as page:
        for row in page.locator(".rp-t .tr:has(.stin)").all():
            words = row.locator(".t a").evaluate(
                "a => { const r = document.createRange(); r.selectNodeContents(a);"
                " return r.getBoundingClientRect().bottom; }"
            )
            assert row.locator(".stin").bounding_box()["y"] >= words + 2


@pytest.mark.parametrize("width", [320, 344, 360, 390, 430])
def test_the_facts_of_a_history_row_stay_clear_of_its_buttons(at: Callable[..., Any], width: int) -> None:
    with at("/history", width) as page:
        for row in page.locator(".hy-table .tr:has(.act):not(.group)").all():
            facts, acts = row.locator(".sub").bounding_box(), row.locator(".act").bounding_box()
            assert facts["y"] >= acts["y"] + acts["height"] or facts["x"] + facts["width"] <= acts["x"] + 1
        assert page.evaluate("document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize("width,zoom", [(900, 200), (960, 200), (1280, 200), (1280, 100)])
def test_the_guides_side_list_holds_its_words(at: Callable[..., Any], width: int, zoom: int) -> None:
    with at("/guide/how-layout", width, zoom=zoom) as page:
        wide = page.evaluate(
            "() => [...document.querySelectorAll('.gnav .part, .gnav li ul a')]"
            ".filter(e => e.scrollWidth > e.clientWidth).map(e => e.textContent)"
        )
        assert wide == []
        part, link = page.locator(".gnav .part").first, page.locator(".gsearch input").first
        assert abs(part.bounding_box()["x"] - link.bounding_box()["x"]) <= 18
