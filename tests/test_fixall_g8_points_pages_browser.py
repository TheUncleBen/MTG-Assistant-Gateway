from __future__ import annotations

import pytest

from .test_fixall_g8_browser import REPORT, _box
from .test_fixall_g8_browser import counted as counted
from .test_look_points_browser import redrawn
from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .ui_matrix import APP_UA, TEXT_SCALE, open_page

BOXES = """es => es.map(e => { const r = e.getBoundingClientRect();
  return {x: r.x, y: r.y, r: r.right, b: r.bottom, w: r.width, h: r.height}; })"""


def _boxes(page, where: str) -> list[dict]:
    return page.locator(where).evaluate_all(BOXES)


@pytest.mark.parametrize(("width", "text", "beside"), [(1280, 2, False), (1280, 1, True)])
def test_a_reports_charts_stand_one_below_the_other_at_large_text(visit, width, text, beside) -> None:
    page = visit(REPORT, width, text, touch=False)
    one, two = _boxes(page, ".rv-chart")[:2]
    assert (abs(one["y"] - two["y"]) <= 1) is beside
    hidden = page.locator(".rv-chart .chart-scroll").evaluate_all(
        "es => es.filter(e => e.scrollWidth > e.clientWidth + 1).length"
    )
    assert hidden == 0


def test_two_charts_beside_each_other_start_at_one_height(visit) -> None:
    page = visit(REPORT, 1100, touch=False)
    page.locator(".rv-chart .ui-hint").nth(2).evaluate("e => { e.textContent += ' More words.'.repeat(12); }")
    drawn, said = _boxes(page, ".rv-chart .chart-scroll"), _boxes(page, ".rv-chart .ui-hint")
    assert abs(drawn[2]["y"] - drawn[3]["y"]) <= 1 and drawn[2]["y"] >= said[2]["b"]
    legend = _boxes(page, ".rv-chart .chart-scroll + *")[0]
    assert legend["y"] >= drawn[0]["b"] - 1


@pytest.mark.parametrize(("width", "text"), [(1280, 1), (1280, 2), (800, 1)])
def test_the_key_numbers_have_equal_cells(visit, width: int, text: int) -> None:
    page = visit(REPORT, width, text, touch=False)
    wide = [b["w"] for b in _boxes(page, ".rv-stats > .tile")]
    assert len(wide) == 7 and max(wide) - min(wide) <= 1


@pytest.mark.parametrize("width", [360, 800, 1000])
def test_a_value_under_its_name_stands_close_to_it(visit, width: int) -> None:
    page = visit(REPORT, width, 2)
    row = "#rv-g-unmodeled .ig-cards > li:has(.v)"
    names, values = _boxes(page, f"{row} .cardlink"), _boxes(page, f"{row} > .v")
    for name, value in zip(names[:6], values[:6], strict=True):
        assert name["h"] >= 44
        middle = (value["y"] + value["b"]) / 2
        beside = name["y"] <= middle <= name["b"] and value["x"] >= name["r"] - 1
        assert beside or value["y"] <= name["b"]


def test_a_dot_stands_on_the_first_line_of_its_label(visit) -> None:
    page = visit(REPORT, 1000, 2)
    for dot, label in zip(_boxes(page, ".ig-sum .dot"), _boxes(page, ".ig-sum .nm > span"), strict=True):
        assert dot["r"] <= label["x"] and label["y"] <= dot["y"] and dot["b"] <= label["y"] + 40


@pytest.mark.parametrize(("width", "text", "beside"), [(1280, 1, True), (884, 1, True), (800, 2, False)])
def test_the_two_buttons_under_the_cards_are_equally_wide(visit, width, text, beside) -> None:
    page = visit(REPORT, width, text)
    one, two = _boxes(page, ".ig-actions.two > *")
    assert abs(one["w"] - two["w"]) <= 1
    assert (abs(one["y"] - two["y"]) <= 1) is beside


def test_a_reports_deck_name_has_the_whole_width(visit) -> None:
    page = visit(REPORT, 1024, touch=False)
    head, name = _box(page, ".rv-head"), _box(page, ".rv-deck")
    assert name["w"] >= head["w"] - 1
    assert _box(page, ".rv-acts")["y"] >= name["b"] - 1


def test_a_report_can_be_downloaded_in_words(visit) -> None:
    page = visit(REPORT, 1280, touch=False)
    page.locator(".rv-acts details.dd > summary").click()
    said = page.locator(".rv-acts .menu").inner_text()
    assert "Download Markdown" in said and "Download HTML page" in said


@pytest.mark.parametrize("width", [360, 412])
def test_an_activity_rows_title_has_the_whole_width_at_large_text(visit, width: int) -> None:
    page = visit("/admin/activity", width, 2)
    row, title = _box(page, ".act-table .tr.ev"), _box(page, ".act-table .tr.ev .c-ev")
    assert title["w"] >= row["w"] - 40
    detail = _box(page, ".act-table .tr.ev .c-det")
    assert detail["y"] >= _box(page, ".act-table .tr.ev .c-btns")["b"] - 1


def test_the_columns_of_admin_activity_stand_under_each_other(visit) -> None:
    page = visit("/admin/activity", 673)
    ends = [b["r"] for b in _boxes(page, ".act-table .tr.ev .c-when")]
    starts = [b["x"] for b in _boxes(page, ".act-table .tr.ev .c-who")]
    assert len(ends) >= 2 and max(ends) - min(ends) <= 1 and max(starts) - min(starts) <= 1


@pytest.mark.parametrize(("width", "beside"), [(412, False), (1280, None)])
def test_signing_out_of_all_devices_asks_the_same_question_on_both_pages(visit, width, beside) -> None:
    page = visit("/logout", width, touch=width < 1000)
    main, other = _box(page, ".sio-p .ui-actions .primary"), _box(page, ".sio-p .ui-actions > :not(.primary)")
    assert abs(main["w"] - other["w"]) <= 1
    if beside is False:
        assert main["b"] <= other["y"]
    page.locator(".sio-p .ui-actions > :not(.primary)").click()
    here = page.locator("#signout, [id^=signout]").filter(visible=True).first.inner_text()
    page = visit("/account/details?signout=1", width, touch=width < 1000)
    there = page.locator("#signout, [id^=signout]").filter(visible=True).first.inner_text()
    assert "Sign out on all my devices?" in here and here == there


@pytest.mark.parametrize(("width", "text"), [(600, 2), (800, 2)])
def test_every_save_of_the_apps_settings_stands_under_its_heading_at_large_text(site, width, text) -> None:
    server, sid, browser = site
    ctx = browser.new_context(
        viewport={"width": width, "height": 900}, user_agent=APP_UA, has_touch=True, is_mobile=True
    )
    try:
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, server.base + "/admin/settings")
        page.evaluate(TEXT_SCALE, text)
        redrawn(page)
        saves = [b for b in _boxes(page, ".save-head > .set-save") if b["w"]]
        heads = [b for b in _boxes(page, ".save-head > :first-child") if b["w"]]
        assert len(saves) == len(heads) > 5
        assert all(s["y"] >= h["b"] - 1 for s, h in zip(saves, heads, strict=True))
        assert len({round(b["w"]) for b in saves}) == 1
    finally:
        ctx.close()


def test_the_labels_of_the_proposals_tile_are_as_wide_as_their_words(visit) -> None:
    page = visit("/admin", 1280, touch=False)
    spare = page.locator(".adm .wdg .lbls .ui-lbl").evaluate_all(
        """es => es.map(e => { const r = document.createRange(); r.selectNodeContents(e);
        return e.getBoundingClientRect().right - r.getBoundingClientRect().right; })"""
    )
    assert spare and max(spare) <= 14


def test_a_model_is_named_as_large_as_the_heading_below_it(visit) -> None:
    page = visit("/history/models", 412, 2)
    look = "e => { const s = getComputedStyle(e); return [s.fontSize, s.fontWeight]; }"
    page.locator(".mm-sum").first.click()
    assert page.locator(".mm-sum .nm").first.evaluate(look) == page.locator(".mm-body h3").first.evaluate(
        look
    )


def test_the_time_stands_the_same_way_in_every_row_of_history(visit) -> None:
    page = visit("/history", 412, 2)
    alone = page.locator(".hy-table .sub > .ui-when").evaluate_all(
        """es => es.map(e => { const r = e.getBoundingClientRect(), p = e.previousElementSibling;
        return !p || p.getBoundingClientRect().bottom <= r.top + 1; })"""
    )
    assert len(alone) > 5 and all(alone)


def test_buttons_that_share_a_row_are_equally_wide(visit) -> None:
    page = visit(REPORT, 1280, touch=False)
    wide = [b["w"] for b in _boxes(page, ".rv-acts > :not(.sr-only)") if b["w"]]
    assert len(wide) == 3 and max(wide) - min(wide) <= 1
    page = visit("/account/details/notifications", 884)
    page.locator(".nf-card").first.evaluate(
        "e => { e.innerHTML = \"<div class='ui-actions nf-pair'><form><button class='btn-plain'>Send test"
        "</button></form><form><button class='btn-plain'>Disconnect my phones</button></form></div>\"; }"
    )
    one, two = _boxes(page, ".nf-pair button")
    assert abs(one["w"] - two["w"]) <= 1 and one["y"] == two["y"]


def test_the_way_to_the_alerts_stands_before_the_choices(visit) -> None:
    page = visit("/account/details/notifications", 884)
    way, first = _box(page, ".nf-open"), _box(page, ".nf-kinds legend")
    assert first["y"] - way["b"] >= 10
