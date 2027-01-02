from __future__ import annotations

from typing import Any

import pytest

from .kept_browser import one_browser  # noqa: F401
from .test_round8_g7_pages_browser import (
    APP,
    F600,
    F673,
    F720,
    F800,
    F884,
    LAPTOP,
    OPEN,
    PHONE,
    REPORT,
    boxes,
    lines,
    on_display,
    poll,
    same_widths,
    show,
    site,
)
from .waits import redrawn, reload_page

pytest.importorskip("playwright")

__all__ = ["show", "site"]

LINES = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length).map((e) => {
  const g = document.createRange(); g.selectNodeContents(e); const tops = [];
  for (const r of g.getClientRects()) {
    if (r.width > 1 && !tops.some((t) => Math.abs(t - r.top) < r.height / 2)) tops.push(r.top); }
  return [e.textContent.trim(), tops.length]; })"""

CAPSULES = """() => { const back = document.querySelector('.set-back > a');
  const plain = Object.assign(document.createElement('a'), {className: 'ui-cap', textContent: 'Plain'});
  document.querySelector('main').append(plain);
  const looks = [back, plain].map((e) => { const s = getComputedStyle(e);
    return [s.paddingLeft, s.paddingRight, s.columnGap].join(' '); });
  plain.remove(); return looks; }"""


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("key", ["phone", "app", "fold-cover"])
def test_every_section_of_admin_settings_ends_with_the_way_back(site: Any, key: str, large: bool) -> None:
    with on_display(site, key, "/admin/settings", large) as page:
        page.evaluate("document.querySelectorAll('.set-group > details').forEach((d) => { d.open = true; })")
        redrawn(page)
        sections = boxes(page, ".set-group")
        backs = boxes(page, ".set-back > a")
        assert len(sections) == len(backs) > 5
        for section, back in zip(sections, backs, strict=True):
            assert section["y"] < back["y"] and back["h"] >= 43.9
            assert section["b"] - back["b"] <= (60 if large else 30), (section, back)
            assert back["x"] >= section["x"] and back["r"] <= section["r"]
        assert {n for _w, n in page.evaluate(LINES, ".set-back > a")} == {1}
        size = page.evaluate("parseFloat(getComputedStyle(document.querySelector('.set-back > a')).fontSize)")
        assert size >= (24 if large else 12), size
        if not large:
            looks = page.evaluate(CAPSULES)
            assert len(set(looks)) == 1, looks
        last = page.locator(".set-back > a").last
        last.scroll_into_view_if_needed()
        last.click()
        poll(
            page, lambda: page.evaluate("document.querySelector('.set-nav').getBoundingClientRect().top") >= 0
        )
        top = page.evaluate("document.querySelector('.set-nav').getBoundingClientRect().top")
        bar = page.evaluate("document.querySelector('header').getBoundingClientRect().bottom")
        assert bar - 1 <= top <= 400, (bar, top)
        assert page.evaluate("document.activeElement.classList.contains('set-nav')")


@pytest.mark.parametrize("width", [355, 360, 375])
def test_the_way_back_stays_on_one_line_on_narrow_phones(show: Any, width: int) -> None:
    page = show("/admin/settings", width, True)
    assert {n for _w, n in page.evaluate(LINES, ".set-back > a")} == {1}


def test_wider_screens_keep_their_sections_without_the_way_back(show: Any) -> None:
    for width in (F600, LAPTOP):
        assert boxes(show("/admin/settings", width), ".set-back > a") == []


@pytest.mark.parametrize("key", ["app", "fold-cover", "fold-600", "fold-673", "fold-884"])
def test_a_save_button_on_its_own_line_takes_the_line(site: Any, key: str) -> None:
    with on_display(site, key, "/admin/settings", True) as page:
        alone = page.evaluate(
            """() => [...document.querySelectorAll('.save-head.save-under')].map((h) => {
              const b = h.querySelector('.primary').getBoundingClientRect(), r = h.getBoundingClientRect();
              return [b.width, r.width]; })"""
        )
        assert alone
        assert all(button >= row - 1 for button, row in alone), alone


@pytest.mark.parametrize("key", ["phone", "app", "fold-cover"])
def test_a_name_beside_its_switch_takes_two_lines_at_most(site: Any, key: str) -> None:
    with on_display(site, key, "/admin/settings", True) as page:
        poll(page, lambda: page.locator(".name-over").count() > 0)
        long = [x for x in page.evaluate(LINES, ".set-row.sw .set-label") if x[1] > 2]
        assert [x for x in long if x[0] != "Keep a backup copy on Archidekt" or key == "app"] == []
        for row in page.locator(".set-row.sw.name-over").all():
            rows = row.locator(".set-label").evaluate(
                "(n) => { const g = document.createRange(); g.selectNodeContents(n);"
                " return [...g.getClientRects()].map((r) => [r.left, r.right, r.top, r.bottom]); }"
            )
            switch = row.locator(".set-ctl .track").bounding_box()
            assert abs(switch["y"] + switch["height"] / 2 - (rows[0][2] + rows[0][3]) / 2) <= 2.5
            assert rows[0][1] <= switch["x"] - 4
    with on_display(site, key, "/account/details/email", True) as page:
        assert [x for x in page.evaluate(LINES, ".ui-row.sw .lab") if x[1] > 2] == []
        assert [x for x in page.evaluate(LINES, ".ui-row.sw .help") if x[1] > 3] == []


ROWS_OF_WORDS = """() => [...document.querySelectorAll('.set-row.sw .set-label')]
  .filter((e) => e.getClientRects().length && e.innerText.trim()).map((e) => {
    const g = document.createRange(), rows = [];
    g.selectNodeContents(e);
    for (const r of g.getClientRects()) if (r.width > 1) rows.push(r.width);
    return [e.innerText.trim(), rows, e.getBoundingClientRect().top,
      e.closest('.set-row').querySelector('.set-ctl .track').getBoundingClientRect().bottom,
      e.closest('.name-over') !== null]; })"""


@pytest.mark.parametrize("width", [320, 330, 340])
def test_a_name_over_its_switch_breaks_evenly_too(show: Any, width: int) -> None:
    page = show("/admin/settings", width, True)
    page.wait_for_timeout(300)
    found = {n[0]: n[1] for n in page.evaluate(ROWS_OF_WORDS)}["Watchlist and price features"]
    assert len(found) == 2 and min(found) >= max(found) * 0.8, found


@pytest.mark.parametrize("key", ["phone", "app", "fold-cover"])
def test_the_last_line_of_a_setting_beside_its_switch_is_not_one_short_word(site: Any, key: str) -> None:
    with on_display(site, key, "/admin/settings", True) as page:
        poll(page, lambda: page.locator(".set-label.even").count() > 0)
        names = page.evaluate(ROWS_OF_WORDS)
        two = [n for n in names if len(n[1]) == 2]
        assert len(two) >= 5
        assert [n for n in two if n[1][-1] < max(n[1]) * 0.55] == []
        assert [n for n in names if not n[4] and n[2] >= n[3]] == []


@pytest.mark.parametrize("key", ["phone", "app"])
def test_the_tab_key_reaches_save_where_it_is_seen(site: Any, key: str) -> None:
    with on_display(site, key, "/account/details/profile") as page:
        seen = page.evaluate(
            """() => [...document.querySelectorAll(
                '#pr-f :is(a, button, input:not([type=hidden]), textarea)')]
              .filter((e) => e.getClientRects().length)
              .map((e) => [e.textContent.trim() || e.id, Math.round(e.getBoundingClientRect().top / 30)])"""
        )
        assert [t for _n, t in seen] == sorted(t for _n, t in seen), seen
        page.locator("#pr-bio").fill("A bio that was not saved")
        page.wait_for_timeout(700)
        reload_page(page)
        note = page.locator("#pr-f > .draft-note")
        note.wait_for()
        bottom = note.bounding_box()["y"] + note.bounding_box()["height"]
        assert bottom <= page.locator("#pr-f .pr-pic > .lab").bounding_box()["y"]
        if key == "app":
            assert bottom <= page.locator("#pr-f .form-save button").bounding_box()["y"]


@pytest.mark.parametrize("key", ["phone", "fold-cover"])
def test_a_long_card_name_runs_over_its_menu_button(site: Any, key: str) -> None:
    with on_display(site, key, "/admin/models", True) as page:
        poll(page, lambda: page.locator(".name-over").count() > 0)
        row = page.locator(".tr.model.name-over").first
        name, menu = (row.locator(s).bounding_box() for s in (".title > .t", ".kebab"))
        assert menu["y"] >= name["y"] + name["height"] - 1
        assert name["x"] + name["width"] >= menu["x"] + menu["width"] - 24
        row.locator(".kebab").click()
        page.locator(".ctxmenu:visible, .menu:visible").first.wait_for()


@pytest.mark.parametrize("key", ["phone", "app", "fold-cover"])
def test_the_title_of_email_and_alerts_never_ends_in_one_word(site: Any, key: str) -> None:
    with on_display(site, key, "/account/details/email", True) as page:
        for width in range(240, 420, 12):
            page.evaluate("(w) => { document.querySelector('h1').style.width = w + 'px'; }", width)
            last = page.evaluate(
                """() => { const h = document.querySelector('h1'), t = h.firstChild;
                  const g = document.createRange();
                  const top = (w) => { const i = t.data.indexOf(w); g.setStart(t, i);
                    g.setEnd(t, i + w.length);
                    return g.getBoundingClientRect().top; };
                  return [top('on'), top('Archidekt')]; }"""
            )
            assert abs(last[0] - last[1]) <= 2, (width, last)


@pytest.mark.parametrize("key", ["app", "phone", "fold-cover"])
def test_on_a_phone_the_picture_and_its_button_share_a_line_at_twice_the_text_size(
    site: Any, key: str
) -> None:
    with on_display(site, key, "/account/details/profile?picture=1", True) as page:
        picture, button = (boxes(page, s)[0] for s in (".pr-box .big", "#pr-pick"))
        text, bar = boxes(page, ".pr-box .body > p")[0], boxes(page, ".pr-box .body")[0]
        line = page.evaluate(
            "parseFloat(getComputedStyle(document.querySelector('.pr-box .body > p')).fontSize)"
        )
        assert page.evaluate("document.activeElement.id") == "pr-pick"
        page.keyboard.press("Tab")
        assert page.evaluate("document.activeElement.closest('.pr-pick') === null")
        assert button["y"] >= bar["y"] and button["b"] <= bar["b"] - 20
        assert picture["r"] < button["x"] and picture["y"] < button["b"] and button["y"] < picture["b"]
        assert text["b"] - bar["y"] >= line * 1.4
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [F600, LAPTOP])
def test_the_box_for_a_new_picture_keeps_its_button_beside_the_picture(show: Any, width: int) -> None:
    page = show("/account/details/profile?picture=1", width)
    picture, pick, button = (boxes(page, s)[0] for s in (".pr-box .big", ".pr-pick", "#pr-pick"))
    assert picture["r"] < button["x"] and picture["y"] < button["b"] and button["y"] < picture["b"]
    assert pick["w"] <= button["w"] * 1.5


@pytest.mark.parametrize("width", [PHONE, LAPTOP])
def test_an_empty_part_has_the_edge_of_its_group(show: Any, width: int) -> None:
    page = show("/account/assistants", width)
    looks = page.evaluate(
        """() => ['.ygrp .rows', '.ygrp > .ui-empty'].map((s) => { const c = getComputedStyle(
          document.querySelector(s)); 
          return [c.borderTopColor, c.borderTopWidth, c.borderTopLeftRadius]; })"""
    )
    assert looks[0] == looks[1]


@pytest.mark.parametrize("width", [PHONE, F720, LAPTOP])
def test_the_words_of_save_profile_stand_one_space_apart(show: Any, width: int) -> None:
    page = show("/account/details/profile", width)
    gap = page.evaluate(
        """() => { const b = document.querySelector('#pr-f .form-save button'), g = document.createRange();
          const edge = (n) => { g.selectNodeContents(n); return g.getBoundingClientRect(); };
          const t = b.querySelector('.save-rest');
          return [edge(t).left - edge(t.previousSibling).right, edge(t).width, b.textContent]; }"""
    )
    assert abs(gap[0]) < 1 and gap[2] == "Save profile", gap


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("key", ["app", "fold-cover", "fold-720", "fold-open"])
def test_save_shares_the_line_of_the_first_name_in_the_app(site: Any, key: str, large: bool) -> None:
    with on_display(site, key, "/account/details/profile", large) as page:
        name, save = boxes(page, "#pr-f .lab")[0], boxes(page, "#pr-f .form-save button")[0]
        assert abs((name["y"] + name["b"]) / 2 - (save["y"] + save["b"]) / 2) <= 2, (name, save)
        assert name["r"] <= save["x"]
        helps = boxes(page, "#pr-f .help")[0]
        assert helps["y"] >= save["b"] - 1
        assert page.evaluate(LINES, "#pr-f .lab")[0][1] == 1
        assert page.get_by_role("button", name="Save profile").count() == 1
        if key in ("app", "fold-cover"):
            assert save["h"] <= (72 if large else 46)
        picture, user = boxes(page, "#pr-f .pr-me")[0], boxes(page, "#pr-f .ui-row:not(.pr-pic)")[0]
        assert user["y"] - picture["b"] >= 6
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [F600, F720, F884])
def test_the_six_tiles_of_the_overview_stand_in_pairs(show: Any, width: int) -> None:
    tiles = boxes(show("/admin", width), ".ui-widgets > .wdg")
    assert [len(line) for line in lines(tiles)] == [2, 2, 2]
    same_widths(tiles)


@pytest.mark.parametrize("width", [PHONE, LAPTOP])
def test_one_line_stands_between_the_sections_and_the_first_part(show: Any, width: int) -> None:
    page = show(REPORT, width)
    edges = page.evaluate(
        """() => { const j = document.querySelector('.rv-jump'), n = j.nextElementSibling;
          return [getComputedStyle(j).borderBottomWidth, getComputedStyle(n).borderTopWidth]; }"""
    )
    assert edges[0] == "0px" and edges[1] != "0px"


@pytest.mark.parametrize("width", [APP, F673, LAPTOP])
def test_the_lines_of_a_tile_stand_at_one_distance(show: Any, width: int) -> None:
    page = show(REPORT, width)
    gaps = page.evaluate(
        """() => { const t = [...document.querySelectorAll('.wdg .tx.ui-dots')]
            .find((e) => /need opponents/.test(e.textContent));
          t.style.width = '6em'; t.classList.remove('balanced'); const g = document.createRange(), ys = [];
          for (const s of t.children) { g.selectNodeContents(s);
            for (const r of g.getClientRects()) if (r.width > 1) ys.push(r.top); }
          const y = [...new Set(ys.map(Math.round))].sort((a, b) => a - b);
          return y.slice(1).map((v, i) => v - y[i]); }"""
    )
    assert len(gaps) >= 2 and max(gaps) - min(gaps) <= 1.5, gaps


def test_an_opened_card_model_has_filled_dots(show: Any) -> None:
    page = show("/history/models", LAPTOP)
    assert page.evaluate("getComputedStyle(document.querySelector('.mm-does')).listStyleType") == "disc"


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("width", [F600, LAPTOP])
def test_tick_box_button_and_menu_of_a_proposal_stand_in_the_middle_or_at_the_first_line(
    show: Any, width: int, large: bool
) -> None:
    page = show("/proposals", width, large)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.pr-table .tr:not(.th)')].filter((t) =>
            t.querySelector('.act') && t.querySelector('.chk')).map((t) => {
          const m = (s) => { const r = t.querySelector(s).getBoundingClientRect();
            return (r.top + r.bottom) / 2; };
          const a = t.querySelector('.act').getBoundingClientRect(),
            w = t.querySelector('.title, .m').getBoundingClientRect();
          const g = document.createRange(); g.selectNodeContents(t.querySelector('.title .t, .m'));
          const f = [...g.getClientRects()].find((q) => q.height > 8);
          return [m('.chk'), m('.act > :first-child'), (w.top + w.bottom) / 2, a.top >= w.bottom - 1,
            (f.top + f.bottom) / 2]; })"""
    )
    assert len(rows) >= 2
    for tick, button, middle, under, first in rows:
        assert abs(tick - (first if under else middle)) <= 3, rows
        assert under or abs(button - tick) <= 1.5, rows


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("width", [PHONE, APP])
def test_the_day_of_a_card_model_runs_on_under_the_arrow(show: Any, width: int, large: bool) -> None:
    page = show("/history/models", width, large)
    page.evaluate(
        "document.querySelectorAll('.mm-when .ui-when').forEach((e) => { e.textContent = 'Dec 25, 2026'; })"
    )
    redrawn(page)
    found = page.evaluate(LINES, ".mm-item:not(.wide-word) .mm-when")
    assert len(found) >= 2 and all(n == 1 for _t, n in found), found
    clear = page.evaluate(
        """() => [...document.querySelectorAll('.mm-item:not(.wide-word) .mm-sum')].every((s) => {
          const a = s.querySelector('.chev').getBoundingClientRect(),
            w = s.querySelector('.mm-when').getBoundingClientRect();
          return a.bottom <= w.top + 6; })"""
    )
    assert clear


@pytest.mark.parametrize(
    "width,large", [(APP, False), (F720, True), (F800, True), (OPEN, True), (LAPTOP, True)]
)
def test_two_pick_lists_on_a_row_of_their_own_are_equal(show: Any, width: int, large: bool) -> None:
    page = show("/notifications", width, large)
    search, picks = boxes(page, ".ui-tools .search")[0], boxes(page, ".ui-tools .f")
    assert len(picks) == 2
    if picks[0]["y"] >= search["b"] - 1:
        same_widths(picks)


def test_the_way_to_card_search_has_its_picture(show: Any) -> None:
    page = show(REPORT, LAPTOP)
    page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'rv-cards';
          t.innerHTML = "<div class='tr' data-card='Opt' tabindex='0'><span class='title'>Opt</span></div>";
          document.querySelector('.rv-page').prepend(t); }"""
    )
    row = page.locator(".rv-cards .tr[data-card]").first
    row.click()
    link = page.locator("a.btn", has_text="Search cards").first
    link.wait_for()
    assert link.locator("svg").count() == 1
    page.keyboard.press("Escape")


def test_the_line_of_visibility_has_the_room_of_the_other_cards(show: Any) -> None:
    looks = {}
    for path, sel in (
        ("/collection?view=list", "#visibility"),
        ("/decks/42", ".toolbar.panel.compact"),
    ):
        looks[sel] = show(path, LAPTOP).evaluate(
            """(s) => { const c = getComputedStyle(document.querySelector(s));
              return [c.paddingTop, c.paddingLeft].join(' '); }""",
            sel,
        )
    assert looks["#visibility"] == looks[".toolbar.panel.compact"]


@pytest.mark.parametrize("day", ["Dec 28, 2026", "May 30, 2026", "Mar 26, 2026"])
@pytest.mark.parametrize("key", ["phone", "app", "fold-cover"])
def test_the_day_of_a_card_with_a_very_long_word_stands_on_one_line(site: Any, key: str, day: str) -> None:
    with on_display(site, key, "/history/models", True) as page:
        page.evaluate(
            "(d) => document.querySelectorAll('.mm-when .ui-when').forEach((e) => { e.textContent = d; })",
            day,
        )
        redrawn(page)
        assert page.locator(".mm-item.wide-word").count()
        assert {n for _w, n in page.evaluate(LINES, ".mm-item .mm-when")} == {1}
        rows = page.evaluate(
            """() => [...document.querySelectorAll('.mm-item')].map((i) => {
              const b = (s) => i.querySelector(s).getBoundingClientRect(), g = document.createRange();
              g.selectNodeContents(i.querySelector('.mm-when'));
              const w = g.getBoundingClientRect(), a = b('.mm-sum .chev'), d = b(':scope > .kebab svg');
              return [i.classList.contains('wide-word') ? a.left - w.right : 9, a.right, d.left]; })"""
        )
        assert all(room >= -1 and arrow <= dots + 8 for room, arrow, dots in rows), rows
        assert len({round(arrow) for _room, arrow, _dots in rows}) == 1, rows


def test_revoke_has_one_picture_in_the_menu_and_in_its_box(show: Any) -> None:
    page = show("/admin/users", LAPTOP)
    page.locator(".tr.mem .kebab").first.click()
    row = page.locator("[role=menuitem]", has_text="Revoke tokens and sessions").first
    menu = row.locator("svg").inner_html()
    row.click()
    button = page.locator("button.danger, .btn-danger", has_text="Revoke tokens and sessions").locator(
        "visible=true"
    )
    button.first.wait_for()
    assert button.first.locator("svg").inner_html() == menu
    page.keyboard.press("Escape")


@pytest.mark.parametrize("width", [320, 340, 360, 412])
def test_a_switch_stands_at_the_first_line_of_a_settings_name_whose_words_fit_beside_it(
    show: Any, width: int
) -> None:
    page = show("/admin/settings", width, True)
    page.wait_for_timeout(300)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.set-row.sw:not(.wide-word)')]
          .filter((r) => r.getClientRects().length && r.querySelector('.set-label').innerText.trim())
          .map((r) => {
            const g = document.createRange(); g.selectNodeContents(r.querySelector('.set-label'));
            const all = [...g.getClientRects()], t = r.querySelector('.track').getBoundingClientRect();
            const s = r.querySelector('.set-ctl').getBoundingClientRect(), x = document.createElement('span');
            x.style.cssText = 'position:absolute;white-space:nowrap;font:' + getComputedStyle(
              r.querySelector('.set-label')).font;
            document.body.append(x);
            const word = Math.max(...r.querySelector('.set-label').innerText.trim().split(/\\s+/).map((w) => {
              x.textContent = w; return x.getBoundingClientRect().width; }));
            x.remove();
            const c = getComputedStyle(r), room = r.clientWidth - parseFloat(c.paddingLeft)
              - parseFloat(c.paddingRight) - s.width - 8;
            return [r.id, (t.top + t.bottom) / 2 - (all[0].top + all[0].bottom) / 2, word > room]; })"""
    )
    assert rows and [r for r in rows if not r[2] and abs(r[1]) > 3] == [], rows
    assert width < 355 or not [r for r in rows if r[2]], rows


@pytest.mark.parametrize("width", [360, 500, 520, 560])
def test_no_words_run_over_back_to_default(show: Any, width: int) -> None:
    page = show("/admin/settings", width, True)
    over = page.evaluate(
        """async () => {
          const rows = [...document.querySelectorAll('.set-row.sw:not(.locked)')]
            .filter((r) => r.getClientRects().length);
          for (const r of rows) if (!r.querySelector('.reset')) {
            const b = Object.assign(document.createElement('button'),
              {type: 'button', className: 'reset btn-plain', textContent: 'Back to default'});
            r.querySelector('.set-ctl').append(b); }
          dispatchEvent(new Event('resize')); document.body.style.paddingBottom = '3px';
          await new Promise((d) => setTimeout(d, 400));
          return rows.filter((r) => { const b = r.querySelector('.reset').getBoundingClientRect();
            const g = document.createRange(); g.selectNodeContents(r.querySelector('.set-text'));
            return [...g.getClientRects()].some((q) => q.width > 1 && q.width < r.clientWidth - 2 &&
              q.right > b.left + 1 && q.left < b.right - 1 && q.bottom > b.top + 3 && q.top < b.bottom - 3);
          }).map((r) => r.innerText.slice(0, 60)); }"""
    )
    assert over == []


@pytest.mark.parametrize("large", [False, True])
def test_the_whole_arrow_of_a_card_model_opens_the_card(show: Any, large: bool) -> None:
    page = show("/history/models", PHONE, large)
    hits = page.evaluate(
        """() => [...document.querySelectorAll('.mm-item .mm-sum .chev')].map((c) => {
          c.scrollIntoView({block: 'center'});
          const r = c.getBoundingClientRect(), y = (r.top + r.bottom) / 2;
          return [.1, .5, .9].every((f) => { const e = document.elementFromPoint(r.left + r.width * f, y);
            return e && e.closest('.mm-sum'); }); })"""
    )
    assert hits and all(hits), hits
