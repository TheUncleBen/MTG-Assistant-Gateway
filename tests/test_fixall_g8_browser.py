from __future__ import annotations

import datetime as dt
import re
from typing import Any

import pytest

from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .waits import redrawn

REPORT = "/history/reports/r1"
BOX = """e => { const r = e.getBoundingClientRect();
  return {x: r.x, y: r.y, r: r.right, b: r.bottom, w: r.width, h: r.height}; }"""


LAST_NOTE = """f => { const all = [...document.querySelectorAll('main p')].filter(
    p => p.textContent.includes('Signing out all your devices') || p.textContent.includes('every browser'));
  return {b: all.pop().getBoundingClientRect().bottom}; }"""


def _box(page: Any, sel: str, js: str = BOX) -> dict[str, float]:
    return page.locator(sel).first.evaluate(js)


@pytest.fixture
def counted(site) -> None:
    db = site[0].db
    today = dt.datetime.now(dt.UTC).date()
    for n, name in enumerate(("search_cards", "get_deck", "list_my_decks", "whoami")):
        db.metrics_increment(today.isoformat(), "user-1", "tool", name, 10 ** (3 - n) * 3)
    db.metrics_increment((today - dt.timedelta(days=3)).isoformat(), "user-1", "tool", "whoami", 2)


def test_the_count_beside_your_card_models_is_quiet_like_the_other_lists(visit) -> None:
    look = """h => { const s = getComputedStyle(h.querySelector('span')), c = getComputedStyle(h);
      return [s.fontSize, s.color, parseFloat(s.fontSize) < parseFloat(c.fontSize)]; }"""
    mine = visit("/history/models", 884).locator("#mm-mine-h").evaluate(look)
    other = visit("/admin/activity", 884).locator(".list-head h2:has(.ui-sub)").first.evaluate(look)
    assert mine[2] and mine == other


@pytest.mark.parametrize("width", [720, 800])
def test_the_buttons_of_a_report_reach_the_columns_edge_when_they_wrap(visit, width: int) -> None:
    page = visit(REPORT, width, 2)
    row, head = _box(page, ".rv-acts"), _box(page, ".rv-page header")
    last = _box(page, ".rv-acts details.dd > summary")
    first = _box(page, ".rv-acts > :first-child")
    assert last["y"] > first["b"]
    assert abs(row["r"] - head["r"]) <= 1 and abs(last["r"] - head["r"]) <= 1


@pytest.mark.parametrize("width", [360, 720])
def test_a_copied_word_never_lies_over_the_next_button(visit, width: int) -> None:
    page = visit(REPORT, width, 2)
    status = page.locator(".ig-actions .ask [role=status]").first
    assert status.count()
    got = status.evaluate(
        "e => { e.textContent = 'Copied'; const r = e.getBoundingClientRect(); return [r.width, r.height]; }"
    )
    assert max(got) <= 1.5


def test_the_more_menu_of_a_report_has_a_line_above_delete(visit) -> None:
    page = visit(REPORT, 720)
    page.locator(".rv-acts details.dd > summary").click()
    line = _box(page, ".rv-acts .menu .danger", "e => e.previousElementSibling.className")
    assert line == "sep"


def test_the_numbers_of_the_deck_statistics_stand_on_one_line(visit) -> None:
    page = visit(REPORT, 720)
    rows = page.locator("#rv-stats .rv-dstats .tile").evaluate_all(
        "ts => ts.map(t => [t.getBoundingClientRect().y, t.querySelector('b').getBoundingClientRect().bottom,"
        " t.querySelector('span:last-child').getBoundingClientRect().height])"
    )
    assert len({round(r[0]) for r in rows}) == 1
    assert max(r[2] for r in rows) > min(r[2] for r in rows) * 1.5
    assert max(r[1] for r in rows) - min(r[1] for r in rows) <= 1


@pytest.mark.parametrize(("width", "touch"), [(720, True), (1280, False)])
def test_the_chosen_app_of_the_steps_list_looks_chosen(visit, width: int, touch: bool) -> None:
    page = visit("/skill", width, touch=touch)
    page.locator(".stepsfor > summary").click()
    got = page.evaluate(
        """() => { const on = document.querySelector('.stepsfor .menu a.on'), c = getComputedStyle(on);
        const off = getComputedStyle(document.querySelector('.stepsfor .menu a:not(.on)'));
        const head = document.querySelector('.stepsfor .menu .head');
        return [c.backgroundColor, off.backgroundColor, c.boxShadow, c.color, off.color,
          !!head && head.offsetHeight > 0]; }"""
    )
    assert got[0] != got[1] and "inset" in got[2] and got[3] == got[4]
    assert got[5] is touch


def test_the_box_of_a_deck_delete_has_a_plain_title(site) -> None:
    from mtg_gateway import pages

    assert "dangerbox" not in pages._confirm_box("Delete this deck?", "<p>Gone.</p>", "Keep it", "Delete")


def test_the_gateways_own_picture_is_as_tall_as_its_neighbours(visit) -> None:
    page = visit("/account/details", 720)
    tall = page.locator(".ygrp:has(#identity) .yrow").evaluate_all(
        """rs => rs.map(r => r.querySelector('svg.i')).filter(s => s && s.getClientRects().length).map(s => {
          const b = [...s.querySelectorAll('path,rect,circle,line,polyline,polygon')]
            .map(p => p.getBoundingClientRect());
          return Math.max(...b.map(r => r.bottom)) - Math.min(...b.map(r => r.top)); })"""
    )
    assert len(tall) > 3
    assert max(tall[1:]) - 0.5 <= tall[0] <= 16


@pytest.mark.parametrize(
    "path", ["/install?for=claude", "/install?for=chatgpt", "/install?for=codex", "/skill"]
)
def test_the_steps_of_every_set_up_page_have_their_number_in_a_circle(visit, path: str) -> None:
    page = visit(path, 673)
    got = page.locator("ol.setup > li").evaluate_all(
        """ls => ls.map(l => { const c = getComputedStyle(l, '::before'), w = parseFloat(c.width);
          return [getComputedStyle(l).listStyleType, c.borderTopLeftRadius, w, parseFloat(c.height)]; })"""
    )
    assert got
    for style, radius, w, h in got:
        assert style == "none" and radius.startswith(("50%", "999")) and w > 20 and abs(w - h) <= 1, got


@pytest.mark.parametrize("width", [360, 412, 720, 1280])
def test_sign_out_stands_last_and_right_under_its_note(visit, width: int) -> None:
    page = visit("/logout", width)
    note = _box(page, "form[action='/logout']", LAST_NOTE)
    every, one = _box(page, "button[name=everywhere]"), _box(page, "form[action='/logout'] button.primary")
    row = _box(page, "form[action='/logout'] .ui-actions")
    assert note["b"] <= every["y"] + 1
    assert one["y"] > every["y"] + 5 or one["x"] >= every["r"]
    assert abs(one["r"] - row["r"]) <= 1


@pytest.mark.parametrize("path", ["/admin", "/admin/metrics", "/admin/activity"])
def test_a_day_with_nothing_is_a_short_dash_in_every_chart(visit, counted, path: str) -> None:
    page = visit(path, 884)
    low = page.locator(".spark i").evaluate_all(
        "bs => Math.min(...bs.map(b => b.getBoundingClientRect().height))"
    )
    assert low >= 1.9


@pytest.mark.parametrize("width", [820, 1280])
def test_the_views_of_a_slow_page_start_under_its_name(visit, width: int) -> None:
    visit("/decks", width, touch=False)
    page = visit("/admin", width, touch=False)
    got = page.evaluate(
        """() => { const from = document.querySelector('.ao #speed .ui-row');
        const row = from.cloneNode(true), lab = row.querySelector('.lab');
        const at = e => e.getBoundingClientRect().left;
        lab.innerHTML = '<span class="name">/decks/{deck_id}</span> <span class="muted">20 views</span>';
        from.after(row); lab.style.width = lab.querySelector('.name').offsetWidth + 4 + 'px';
        return [at(row.querySelector('.muted')), at(lab)]; }"""
    )
    assert abs(got[0] - got[1]) <= 1


def test_a_unit_follows_the_number_that_is_typed(visit) -> None:
    page = visit("/admin/settings", 673)
    unit = page.locator(".ui-unit.has-u:has(input[type=number], input[inputmode]) .unit").first
    field = unit.locator("xpath=..").locator("input").first
    field.fill("1")
    one = unit.inner_text()
    field.fill("2")
    assert unit.inner_text() == one + "s"


@pytest.mark.parametrize("width", [360, 420, 600, 1280])
def test_the_buttons_of_an_activity_row_never_stand_alone_on_a_line(visit, width: int) -> None:
    page = visit("/admin/activity", width, 2)
    rows = page.locator(".act-table .tr.ev").evaluate_all(
        """rs => rs.map(r => {
          const b = r.querySelector('.c-btns').getBoundingClientRect(), mid = (b.top + b.bottom) / 2;
          const words = [...r.querySelectorAll('.c-ev,.cel')].map(e => e.getBoundingClientRect())
            .filter(q => q.width);
          return [words.some(q => q.top < mid && q.bottom > mid),
            words.some(q => q.right > b.left + 1 && q.top < b.bottom && q.bottom > b.top)]; })"""
    )
    assert rows
    assert rows == [[True, False]] * len(rows)


@pytest.mark.parametrize(("width", "hint"), [(360, "Cards by name|Cards"), (1280, "Cards by name|Cards")])
def test_the_admins_card_model_field_says_what_it_looks_for(visit, width: int, hint: str) -> None:
    page = visit("/admin/models", width)
    assert (
        page.locator(".ui-toolbar input[type=search], .toolbar input[name=q], input[name=q]").last.evaluate(
            "i => i.placeholder"
        )
        in hint.split("|")[:1]
    )


@pytest.mark.parametrize("width", [884, 1280])
def test_share_and_its_values_end_at_one_edge(visit, counted, width: int) -> None:
    page = visit("/admin/metrics", width, touch=False)
    page.evaluate("() => document.querySelectorAll('details').forEach(d => { d.open = true; })")
    got = page.evaluate(
        """() => { const table = document.querySelector('.am .ui-table:has(.mrow)');
        const ends = e => { const g = document.createRange(); g.selectNodeContents(e);
          return g.getBoundingClientRect().right; };
        const head = [...table.querySelectorAll('.th > span')]
          .find(e => e.textContent.trim() === 'Share');
        return [ends(head), [...table.querySelectorAll('.mrow > .sm-hide .am-p')]
          .filter(e => e.getClientRects().length).map(ends)]; }"""
    )
    head, values = got
    assert len(values) > 2
    assert all(abs(v - head) <= 1.5 for v in values), got


@pytest.mark.parametrize("text", [1, 1.3])
def test_the_chosen_topic_of_the_guide_stands_clear_of_the_fades(visit, text: int) -> None:
    page = visit("/guide/how-app", 1280, text, touch=False)
    got = page.evaluate(
        """() => { const s = document.querySelector('.gside .gnav');
        const a = s.querySelector('[aria-current=page]');
        const b = s.getBoundingClientRect(), r = a.getBoundingClientRect();
        return [s.scrollHeight > s.clientHeight, r.top - b.top, b.bottom - r.bottom,
          getComputedStyle(s).maskImage]; }"""
    )
    assert got[0] and got[1] >= 23 and got[2] >= 23
    assert re.search(r"24px", got[3]) and "rem" not in got[3]


def test_the_side_list_stays_where_the_focus_is(visit) -> None:
    page = visit("/guide/how-app", 1280, touch=False)
    page.locator("#guide-q").focus()
    page.set_viewport_size({"width": 1280, "height": 860})
    redrawn(page)
    seen = page.evaluate(
        """() => { const s = document.querySelector('.gside').getBoundingClientRect();
        const q = document.querySelector('#guide-q').getBoundingClientRect();
        return q.top >= s.top - 1 && q.bottom <= s.bottom + 1; }"""
    )
    assert seen


def test_every_count_of_the_admin_overview_has_its_comma(visit, counted) -> None:
    page = visit("/admin", 1280, touch=False)
    said = page.locator(".adm").inner_text() + " ".join(
        page.locator(".adm [aria-label]").evaluate_all("es => es.map(e => e.getAttribute('aria-label'))")
    )
    assert re.search(r"\d,\d{3} today", said)
    assert re.findall(r"(?<![\d,.:/-])[1-9]\d{3,}(?![\d.:/-])", said.replace("2026", "")) == []


def test_the_line_under_the_title_has_one_colour_on_every_topic(visit) -> None:
    colours = set()
    for topic, first in (("ref-tools", ".gadv p"), ("ref-pages", ".gsec p")):
        page = visit(f"/guide/{topic}", 673)
        colours.add(page.locator(first).first.evaluate("e => getComputedStyle(e).color"))
    assert len(colours) == 1


def test_a_tool_name_keeps_its_box_where_there_is_room(visit) -> None:
    page = visit("/guide/ref-tools", 673, 2)
    got = page.locator(".gadv td code").evaluate_all(
        "cs => cs.map(c => [getComputedStyle(c).backgroundColor, c.getBoundingClientRect().right,"
        " c.closest('td').getBoundingClientRect().right])"
    )
    assert got and all(bg != "rgba(0, 0, 0, 0)" and right <= edge + 1 for bg, right, edge in got)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


TORN = """() => { const at = (n, i) => { const g = document.createRange(); g.setStart(n, i);
    g.setEnd(n, i + 1); return g.getBoundingClientRect(); };
  return [...document.querySelectorAll('.gsec :is(code,kbd)')].filter(c => {
    const e = c.parentElement.matches('a') ? c.parentElement : c, b = c.getBoundingClientRect();
    const n = e.nextSibling, m = e.previousSibling;
    return n && n.nodeType === 3 && /^[;:,.)]/.test(n.data) && at(n, 0).top > b.bottom - 4 ||
      m && m.nodeType === 3 && /[(“]$/.test(m.data) && at(m, m.length - 1).bottom < b.top + 4;
  }).map(c => c.textContent); }"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("topic", ["ref-syntax", "ref-pages"])
def test_a_mark_stays_on_the_line_of_its_box(visit, topic: str, text: int) -> None:
    page = visit(f"/guide/{topic}", 800, text)
    for width in range(320, 900, 6):
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate(TORN) == [], width


def test_a_late_answer_never_fills_a_field_that_was_emptied(visit) -> None:
    page = visit("/guide", 1280, touch=False)
    page.evaluate(
        """() => { const real = window.fetch; window.fetch = (...a) => {
          document.documentElement.dataset.asked = '1'; 
          return real(...a).then(r => new Promise(ok => { window.__late = () => ok(r); })); }; }"""
    )
    field = page.locator("#guide-q")
    field.fill("deck")
    page.locator("html[data-asked]").wait_for(state="attached")
    field.fill("")
    page.wait_for_function("() => !!window.__late")
    page.evaluate("() => window.__late()")
    redrawn(page)
    assert page.locator("#guide-results li:visible").count() == 0


@pytest.mark.parametrize(("path", "form"), [("archidekt?unlink=1", "unlinkf"), ("?delete=1", "deletef")])
def test_a_confirm_boxs_last_line_stands_as_near_its_buttons_as_in_the_others(visit, path, form) -> None:
    page = visit(f"/account/details/{path}" if path[0] != "?" else f"/account/details{path}", 884)
    gap = page.evaluate(
        """f => { const last = [...document.querySelectorAll('#' + f + ' > *')]
          .filter(e => e.offsetHeight).pop();
        return [getComputedStyle(last).marginBottom, last.closest('.mtgbox').querySelector('.acts')
          .getBoundingClientRect().top - last.getBoundingClientRect().bottom]; }""",
        form,
    )
    assert gap[0] == "0px" and gap[1] < 20


@pytest.mark.parametrize("path", ["/install?for=chatgpt", "/skill"])
def test_a_copy_field_of_a_step_starts_at_the_number_when_room_is_short(visit, path: str) -> None:
    page = visit(path, 360, 2)
    off = page.locator(".setup .copyfield").evaluate_all(
        "fs => fs.map(f => f.getBoundingClientRect().left - f.closest('li').getBoundingClientRect().left)"
    )
    assert off and all(abs(o) <= 1 for o in off), off


@pytest.mark.parametrize(("width", "text"), [(320, 1), (360, 2), (673, 2)])
def test_no_name_runs_out_of_its_step(visit, width: int, text: int) -> None:
    page = visit("/install?for=claude-code", width, text)
    out = page.locator(".setup li code").evaluate_all(
        "cs => cs.map(c => Math.max(...[...c.getClientRects()].map(r => r.right)) -"
        " c.closest('li').getBoundingClientRect().right)"
    )
    assert out and max(out) <= 1, out


def _alert(db: Any, title: str) -> int:
    return db.add_gateway_alert("user-1", "gateway", title, "", "/", subject=title)


def test_clear_all_leaves_an_alert_that_came_later(site, visit) -> None:
    db = site[0].db
    db.dismiss_gateway_alerts("user-1", None)
    old = _alert(db, "First")
    page = visit("/notifications", 1280, touch=False)
    late = _alert(db, "Second")
    page.evaluate(
        "() => document.querySelectorAll('.al-list .al-row:not([data-alert])').forEach(r => r.remove())"
    )
    page.locator("[data-al-all=clear_all]").first.click()
    page.get_by_text("Newer alerts came in.").wait_for()
    assert db.gateway_alert("user-1", old)["dismissed_at"] is not None
    assert db.gateway_alert("user-1", late)["dismissed_at"] is None
    page.get_by_role("link", name="Show them").click()
    page.get_by_text("Second").first.wait_for()


@pytest.mark.parametrize("width", [320, 412, 500, 560])
def test_a_switch_under_a_wide_label_stands_at_the_right(visit, width: int) -> None:
    page = visit("/admin/settings", width, 2)
    rows = page.locator(".set-row.sw:not(.locked)").evaluate_all(
        """rs => { rs.forEach(r => r.classList.add('wide-word'));
          return rs.filter(r => r.offsetHeight).map(r => {
            const c = r.querySelector('.set-ctl').getBoundingClientRect(), b = r.getBoundingClientRect();
            return [c.left - b.left, b.right - c.right]; }); }"""
    )
    assert rows and all(left > right for left, right in rows), rows
