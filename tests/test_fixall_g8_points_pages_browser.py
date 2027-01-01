from __future__ import annotations

from types import SimpleNamespace

import pytest

from mtg_gateway import notify

from .test_fixall_g8_browser import REPORT, _box
from .test_fixall_g8_browser import counted as counted
from .test_look_points_browser import redrawn
from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .ui_matrix import APP_UA, TEXT_SCALE, open_page

PREFS = notify.prefs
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
def test_every_save_of_the_apps_settings_stands_beside_or_under_its_heading_at_large_text(
    site, width, text
) -> None:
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
        for save, head in zip(saves, heads, strict=True):
            beside = save["x"] >= head["r"] and save["y"] <= head["b"] and save["b"] >= head["y"]
            under = save["y"] >= head["b"] - 1 and abs(save["x"] - head["x"]) <= 1
            assert beside or under, (save, head)
        assert len({round(s["w"]) for s, h in zip(saves, heads, strict=True) if s["y"] >= h["b"] - 1}) <= 1
        assert len({round(b["r"]) for b in saves}) == 1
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


def test_buttons_that_share_a_row_are_equally_wide(visit, site, monkeypatch) -> None:
    page = visit(REPORT, 1280, touch=False)
    wide = [b["w"] for b in _boxes(page, ".rv-acts > :not(.sr-only)") if b["w"]]
    assert len(wide) == 3 and max(wide) - min(wide) <= 1
    page = visit("/account/details/notifications", 884)
    monkeypatch.setattr(notify, "prefs", lambda db, sub: {**PREFS(db, sub), "ntfy_on": 1, "ntfy_topic": "t"})
    monkeypatch.setattr(notify, "_phone_html", lambda *a: "")
    state = SimpleNamespace(
        db=site[0].db, notifier=SimpleNamespace(enabled=True, is_admin=lambda *a, **k: False), prices=None
    )
    card = notify.account_card_html(state, "admin-1", "")
    assert "Send test" in card
    page.locator(".nf-card").first.evaluate("(e, h) => { e.outerHTML = h; }", card)
    one, two = _boxes(page, ".nf-pair button")
    assert abs(one["w"] - two["w"]) <= 1 and one["y"] == two["y"]


def test_the_way_to_the_alerts_stands_before_the_choices(visit) -> None:
    page = visit("/account/details/notifications", 884)
    way, first = _box(page, ".nf-open"), _box(page, ".nf-kinds legend")
    assert first["y"] - way["b"] >= 10


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (600, 2), (1280, 1), (1280, 2)])
@pytest.mark.parametrize("path", ["/no-such-page", "/logout"])
def test_a_small_page_has_its_main_button_on_top_or_last_and_both_equally_wide(
    visit, path: str, width: int, text: int
) -> None:
    page = visit(path, width, text, touch=width < 1000)
    boxes = page.locator(".sio-p .ui-actions").evaluate(
        """a => [...a.querySelectorAll('.btn,button')].map(b => { const r = b.getBoundingClientRect();
          return {main: b.matches('.btn-primary,.primary') || getComputedStyle(b).backgroundColor
            === 'rgb(255, 140, 18)', x: r.x, y: r.y, w: r.width, words: b.textContent}; })"""
    )
    assert len(boxes) == 2, boxes
    assert abs(boxes[0]["w"] - boxes[1]["w"]) < 1.5, boxes
    main = next(b for b in boxes if b["main"])
    other = next(b for b in boxes if b is not main)
    if abs(main["y"] - other["y"]) < 2:
        assert main["x"] > other["x"], boxes
    else:
        assert main["y"] < other["y"], boxes


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (1280, 1)])
def test_the_arrow_of_an_approval_mode_keeps_off_its_words(visit, width: int, text: int) -> None:
    page = visit("/admin/settings", width, text, touch=width < 1000)
    rows = page.locator(".mode-opt").evaluate_all(
        """(os, text) => os.map(o => { const s = o.querySelector('summary').getBoundingClientRect(),
          l = o.querySelector('.mode-pick'), k = getComputedStyle(l), b = o.getBoundingClientRect(),
          r = document.createRange(); r.selectNodeContents(l);
          const words = [...r.getClientRects()].filter(q => q.width), first = words[0];
          if (text === 2 && innerWidth < 400 && s.top >= Math.max(...words.map(q => q.bottom)) - 1)
            return [s.right - b.right, 0, 0];
          return [Math.max(...[...r.getClientRects()].map(q => q.right)) - s.left,
            Math.abs((s.top + s.bottom) / 2 - (first.top + first.bottom) / 2), b.top - s.top]; })""",
        text,
    )
    assert rows
    for over, off, above in rows:
        assert over <= 1, rows
        assert off < 4 * text, rows
        assert above <= 1, rows


@pytest.mark.parametrize("width", [1100, 1280])
def test_the_report_buttons_reach_the_right_edge_once_they_wrap(visit, width: int) -> None:
    page = visit(REPORT, width, 2, touch=False)
    head = _boxes(page, ".rv-head")[0]
    acts = _boxes(page, ".rv-acts")[0]
    assert abs(head["r"] - acts["r"]) < 2, (head, acts)


def test_copied_details_of_an_event_hold_plain_hyphens(visit) -> None:
    page = visit("/admin/activity", 1280, touch=False)
    page.evaluate(
        """() => { window.copied = [];
          document.execCommand = () => { window.copied.push(document.activeElement.value); return true; };
          const row = document.querySelector('.act-table .tr.ev');
          row.querySelector('.c-ev .en').textContent = 'Read\u2011only app';
          const dd = row.querySelectorAll('.more-body dd');
          dd[0].textContent = 'sign\u2011in_re\u00adfused'; dd[4].textContent = 'app-1 a\u20111'; }"""
    )
    page.locator(".act-table .tr.ev .kebab").first.click()
    page.get_by_role("menuitem", name="Copy details").click()
    page.get_by_text("Details copied.").first.wait_for()
    said = page.evaluate("window.copied[0]")
    assert said.splitlines()[0] == "Read-only app"
    assert "Event: sign-in_refused" in said and "Detail: app-1 a-1" in said
    assert "\u2011" not in said and "\u00ad" not in said
