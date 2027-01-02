from __future__ import annotations

import pytest

from . import test_look_points_browser as look
from .test_lists_page import WHO, _seed
from .waits import expect, quiet, redrawn

pytest.importorskip("playwright")
site, visit = look.site, look.visit
MIDDLE = "(e) => { const r = e.getBoundingClientRect(); return (r.top + r.bottom) / 2; }"


@pytest.fixture(autouse=True)
def lists(site):
    _seed(site[0].ark)


@pytest.mark.parametrize("text", [1, 2])
def test_arrow_and_menu_of_a_watched_card_stand_side_by_side(visit, text):
    page = visit("/watchlist", 360, text)
    row = page.locator(".watch-page .w-t .tr:not(.th, .group, .wgrp) > .act:has(.kebab)").first
    spots = row.evaluate(f"(a) => [...a.children].filter(e => e.offsetWidth).map({MIDDLE})")
    assert len(spots) == 2 and abs(spots[0] - spots[1]) < 3, spots


@pytest.mark.parametrize("box", ["bn-alerts", "bn-list", "bn-remove"])
def test_an_empty_line_of_a_binder_box_takes_no_room_and_can_still_speak(visit, box):
    page = visit("/binder?show=all", 884)
    page.evaluate("(id) => MtgBox.openElement(document.getElementById(id))", box)
    seen = page.evaluate(
        """(id) => { const form = document.querySelector(`#${id} form`);
          const empty = [...form.querySelectorAll('p')].filter(p => !p.textContent);
          const shown = empty.every(p => getComputedStyle(p).display !== 'none');
          const tall = form.getBoundingClientRect().height;
          empty.forEach(p => p.remove());
          return {n: empty.length, shown, less: tall - form.getBoundingClientRect().height}; }""",
        box,
    )
    assert seen["n"] and seen["shown"] and abs(seen["less"]) < 1, seen


def test_a_list_without_entries_has_no_name_search(site, visit):
    page = visit("/lists/pins", 884)
    expect(page.locator(".lp input[name=q]")).to_have_count(1)
    site[0].ark.account.pins[WHO] = []
    page = visit("/lists/pins", 884)
    expect(page.locator(".lp input[name=q]")).to_have_count(0)


@pytest.mark.parametrize("width", [360, 1280])
def test_watch_a_card_stands_at_its_heading(visit, width):
    page = visit("/watchlist", width, touch=width < 900)
    expect(page.locator(".ui-tools").get_by_text("Watch a card")).to_have_count(0)
    at = page.locator(".w-secacts", has_text="Watch a card").locator(".btn:visible")
    boxes = at.evaluate_all("(a) => a.map(e => e.getBoundingClientRect().width)")
    assert len(boxes) == 2 and abs(boxes[0] - boxes[1]) < 1, boxes


@pytest.mark.parametrize("text", [1, 2])
def test_a_binder_tag_names_its_color_code_on_a_phone(visit, text):
    page = visit("/lists/btags", 360, text)
    row = page.locator(".lp .tr:has(code)").last
    label = row.locator(".cl:visible", has_text="Color")
    expect(label).to_have_count(1)
    gap = row.evaluate(
        "(r) => [...r.querySelectorAll('code')].find(e => e.offsetWidth).getBoundingClientRect().left"
        " - [...r.querySelectorAll('.cl')].find(e => e.offsetWidth).getBoundingClientRect().right"
    )
    assert gap >= 4, gap


@pytest.mark.parametrize(("width", "text"), [(360, 1), (884, 1), (1280, 1), (673, 2), (834, 2), (1280, 2)])
def test_the_printing_line_stands_at_one_height_in_a_row_of_tiles(visit, width, text):
    page = visit("/collection?view=grid", width, text, touch=width < 900)
    redrawn(page)
    quiet(page)
    rows = page.evaluate(
        """() => { const rows = {};
          document.querySelectorAll('ul.collgrid > li.cc').forEach(t => {
            const top = Math.round(t.getBoundingClientRect().top);
            const line = t.querySelector('.meta > .ty').getBoundingClientRect().top;
            (rows[top] = rows[top] || []).push(line); });
          return Object.values(rows); }"""
    )
    assert any(len(r) > 1 for r in rows)
    assert all(max(r) - min(r) < 2 for r in rows), rows


@pytest.mark.parametrize("width", [673, 834, 1280])
def test_the_menu_stands_beside_a_short_name_at_large_text(visit, width):
    page = visit("/collection?view=grid", width, 2, touch=width < 900)
    redrawn(page)
    quiet(page)
    off = page.evaluate(
        """() => { const t = [...document.querySelectorAll('ul.collgrid > li.cc')]
            .find(e => e.querySelector('.name').textContent.trim() === 'Opt');
          const n = t.querySelector('.name').getBoundingClientRect();
          const k = t.querySelector('.kebab').getBoundingClientRect();
          return (k.top + k.bottom) / 2 - n.top; }"""
    )
    assert 0 < off < 45, off


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (884, 1), (884, 2), (1280, 1), (1280, 2)])
def test_tags_stand_before_the_facts_in_the_binder_list(visit, width, text):
    page = visit("/collection?view=list", width, text, touch=width < 900)
    seen = page.evaluate(
        """() => { const r = [...document.querySelectorAll('ul.colllist .tr.row')]
            .find(e => e.querySelector('.tagrow'));
          const tags = r.querySelector('.tagrow').getBoundingClientRect();
          return [...r.querySelectorAll('.sub, .smline, .setc')].filter(e => e.offsetWidth && e.offsetHeight)
            .map(e => e.getBoundingClientRect()).filter(q => q.left < tags.right && q.right > tags.left)
            .map(q => q.top - tags.bottom); }"""
    )
    assert all(gap > -1 for gap in seen), seen


@pytest.mark.parametrize("text", [1, 2])
def test_the_picture_stands_beside_the_name_in_the_binder_list(visit, text):
    page = visit("/collection?view=list", 360, text)
    over = page.evaluate(
        "() => [...document.querySelectorAll('ul.colllist .tr.row')].map(r =>"
        " r.querySelector('.tx .name').getBoundingClientRect().top"
        " - r.querySelector('.thumbbtn').getBoundingClientRect().bottom)"
    )
    assert over and max(over) < 0, over


def test_the_way_back_is_hidden_where_the_lists_stand_beside_the_cards(visit):
    page = visit("/binder?show=want", 884, 2)
    both = page.evaluate(
        "() => [...document.querySelectorAll('.bn-one .ui-back-line, .bn-lib')].filter(e => e.offsetHeight)"
        ".map(e => e.className)"
    )
    assert any("ui-back-line" in c for c in both) and any("bn-lib" in c for c in both), both
    page = visit("/binder?show=want", 1280)
    expect(page.locator(".bn-lib")).to_be_visible()
    expect(page.locator(".bn-one .ui-back-line")).to_be_hidden()
    page = visit("/binder?show=want", 360)
    expect(page.locator(".bn-one .ui-back-line")).to_be_visible()


def test_the_example_of_a_list_keeps_each_row_on_one_line(visit):
    page = visit("/collection?add=import", 360)
    field = page.locator("#importtext:visible")
    expect(field).to_have_count(1)
    wide = field.evaluate(
        """(f) => { const s = getComputedStyle(f), p = document.createElement('div');
          p.style.cssText = `position:absolute;font:${s.font};white-space:pre`;
          p.textContent = f.placeholder; document.body.append(p);
          const room = f.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
          return [p.getBoundingClientRect().width, room]; }"""
    )
    assert 0 < wide[0] <= wide[1], wide


def test_one_pinned_card_opens_its_own_box(visit):
    page = visit("/lists/pins", 1280, touch=False)
    page.locator("[data-only-row]").evaluate(
        "(e) => { const d = e.closest('details'); if (d) d.open = true; }"
    )
    page.locator("[data-only-row]").click()
    box = page.locator(".mtgbox:visible, dialog[open]").first
    expect(box).to_contain_text("Remove pin")
    expect(box.locator("button", has_text="Remove pin").locator("svg")).to_have_count(1)
    assert "all" not in box.locator("h2").first.inner_text().lower()


def test_plus_in_two_tabs_tells_the_second_one(site, visit):
    pin = site[0].ark.account.pins[WHO][0]
    one, two = visit("/lists/pins", 1280, touch=False), visit("/lists/pins", 1280, touch=False)
    plus = ".lp .tr[data-row] button[value=inc], .lp .tr[data-row] button[aria-label*='one more' i]"
    one.locator(plus).first.click()
    expect(one.locator("[role=group][aria-label^='Copies of']").first).to_contain_text("2")
    expect(one.locator("body")).to_contain_text("Saved on Archidekt.")
    two.locator(plus).first.click()
    expect(two.locator("body")).to_contain_text(
        "Copies is 2 now: an earlier press of yours or a change in another place was saved.", timeout=10000
    )
    assert pin["quantity"] == 2


@pytest.mark.parametrize("width", [360, 1280])
def test_buttons_that_share_a_row_are_equally_wide_in_the_collection(visit, width):
    page = visit("/collection", width, touch=width < 900)
    head = page.locator(".collection .ui-head .acts").evaluate(
        "(a) => [...a.children].filter(e => e.offsetWidth).map(e => e.getBoundingClientRect().width)"
    )
    assert len(head) == 2 and abs(head[0] - head[1]) < 1, head


def test_the_size_buttons_change_the_binder_list_too(visit):
    wide = {}
    for size in ("s", "m", "l"):
        page = visit("/collection?view=list", 1280, touch=False, size=size)
        wide[size] = page.locator("ul.colllist .thumb").first.evaluate(
            "(e) => e.getBoundingClientRect().width"
        )
    assert wide["s"] < wide["m"] < wide["l"], wide


@pytest.mark.parametrize("width", [360, 1280])
def test_undo_stands_at_the_right_of_its_note(visit, width):
    page = visit("/collection", width, touch=width < 900)
    left = page.evaluate(
        """() => { const n = document.querySelector('#col-notes');
          n.innerHTML = "<div class='notice ok'><button class='nx'>x</button><div class='nt'>3 cards removed."
            + "<form class='inline'><button class='btn small'>Undo</button></form></div></div>";
          const t = n.querySelector(".nt").getBoundingClientRect();
          const b = n.querySelector('.btn').getBoundingClientRect();
          return [t.right - b.right, t.bottom - b.bottom]; }"""
    )
    assert abs(left[0]) < 2 and left[1] > -1, left


@pytest.mark.parametrize("width", [360, 673])
def test_the_count_beside_the_title_of_a_list_stands_still_at_large_text(visit, width):
    page = visit("/lists/templates", width, 2)
    moved = page.evaluate(
        """() => new Promise(done => { let n = 0; const o = new MutationObserver(all => { n += all.length; });
          o.observe(document.querySelector('.lp-head, .ui-head'), {subtree: true, childList: true,
            attributes: true, characterData: true});
          setTimeout(() => { o.disconnect(); done(n); }, 1000); })"""
    )
    assert moved < 4, moved


def test_the_cards_heading_of_the_watchlist_keeps_one_row_on_a_laptop(visit):
    page = visit("/watchlist", 1280, touch=False)
    spots = page.locator("#w-cards .w-secacts").evaluate(
        f"(a) => [...a.children].filter(e => e.offsetWidth).map({MIDDLE})"
    )
    assert len(spots) == 3 and max(spots) - min(spots) < 4, spots


def test_a_changed_number_does_not_measure_every_tile_again(visit):
    page = visit("/collection?view=grid", 1280, touch=False)
    redrawn(page)
    quiet(page)
    asked = page.evaluate(
        """() => new Promise(done => { const real = Element.prototype.getBoundingClientRect; let n = 0;
          Element.prototype.getBoundingClientRect = function () {
            if (this.matches('ul.collgrid > li.cc')) n += 1; return real.call(this); };
          document.querySelector('ul.collgrid output').textContent = '9';
          setTimeout(() => { Element.prototype.getBoundingClientRect = real; done(n); }, 400); })"""
    )
    assert asked == 0


def test_tiles_that_come_later_line_up_with_the_row_they_join(visit):
    page = visit("/collection?view=grid", 1280, touch=False)
    redrawn(page)
    quiet(page)
    page.evaluate(
        """() => { const grid = document.querySelector('ul.collgrid'), one = grid.querySelector('li.cc');
          const next = one.cloneNode(true); next.querySelector('.name').textContent =
            'Okiri, Belligerent Bannerkeeper of the Greatest Grand Army of the North'; grid.append(next); }"""
    )
    redrawn(page)
    quiet(page)
    lines = page.evaluate(
        """() => { const tiles = [...document.querySelectorAll('ul.collgrid > li.cc')];
          const top = tiles.at(-1).getBoundingClientRect().top;
          return tiles.filter(t => Math.abs(t.getBoundingClientRect().top - top) < 2)
            .map(t => t.querySelector('.meta > .ty').getBoundingClientRect().top); }"""
    )
    assert len(lines) > 1 and max(lines) - min(lines) < 2, lines


@pytest.mark.parametrize("text", [1, 1.5])
@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("width", [673, 1280])
def test_the_printing_line_stands_at_one_height_while_cards_are_picked(visit, width, size, text):
    page = visit("/collection?view=grid", width, text, touch=width < 900, size=size)
    page.locator(".collection .col-select").click()
    redrawn(page)
    quiet(page)
    rows = page.evaluate(
        """() => { const rows = {};
          document.querySelectorAll('ul.collgrid > li.cc').forEach(t => {
            const top = Math.round(t.getBoundingClientRect().top);
            const line = t.querySelector('.meta > .ty').getBoundingClientRect().top;
            (rows[top] = rows[top] || []).push(line); });
          return Object.values(rows); }"""
    )
    assert any(len(r) > 1 for r in rows)
    assert all(max(r) - min(r) < 2 for r in rows), rows


SPREAD = """() => { const rows = {};
  document.querySelectorAll('ul.collgrid > li.cc').forEach(t => {
    const top = Math.round(t.getBoundingClientRect().top);
    (rows[top] = rows[top] || []).push(t.querySelector('.meta > .ty').getBoundingClientRect().top); });
  return Object.values(rows).map(r => Math.max(...r) - Math.min(...r)); }"""


@pytest.mark.parametrize("text", [1, 2])
def test_a_card_that_comes_back_lines_up_with_its_row(visit, text):
    page = visit("/collection?view=grid", 1280, text, touch=False)
    page.evaluate(
        """() => { const tiles = [...document.querySelectorAll('ul.collgrid > li.cc')];
          tiles.slice(2).forEach(t => t.remove());
          tiles[1].querySelector('.name').textContent =
            'Okiri, Belligerent Bannerkeeper of the Greatest Grand Army';
          tiles[0].querySelector('.name').textContent = 'Opt'; window.last = tiles[1]; }"""
    )
    redrawn(page)
    quiet(page)
    page.evaluate("() => window.last.remove()")
    redrawn(page)
    quiet(page)
    page.evaluate("() => document.querySelector('ul.collgrid').append(window.last)")
    redrawn(page)
    quiet(page)
    assert [s for s in page.evaluate(SPREAD) if s >= 2] == []


@pytest.mark.parametrize("width", [673, 884, 1280])
def test_a_name_of_three_lines_keeps_its_row_even_while_cards_are_picked(visit, width):
    page = visit("/collection?view=grid", width, touch=width < 900, size="l")
    page.evaluate(
        """() => { const long = 'Okiri, Belligerent Bannerkeeper of the Greatest Grand Army of the North';
          document.querySelectorAll('ul.collgrid > li.cc .name').forEach((n, i) => {
            n.textContent = i % 2 ? 'Opt' : long; }); }"""
    )
    page.locator(".collection .col-select").click()
    redrawn(page)
    quiet(page)
    assert [s for s in page.evaluate(SPREAD) if s >= 2] == []


@pytest.mark.parametrize(
    ("width", "text", "picking"), [(320, 2, True), (375, 2, True), (375, 1, True), (360, 1, False)]
)
def test_the_line_under_a_name_stays_off_the_menu_and_ends_no_line_in_a_lone_dot(visit, width, text, picking):
    page = visit("/collection?view=grid", width, text)
    if picking:
        page.locator(".collection .col-select").click()
    redrawn(page)
    quiet(page)
    under, lone = page.evaluate(
        """() => { const under = []; let lone = 0;
          const firsts = [...document.querySelectorAll('ul.collgrid .meta > .ty > .brk:first-child')];
          const seconds = [...document.querySelectorAll('ul.collgrid .meta > .ty > .brk:nth-child(2)')];
          for (let n = 1; n < 14; n++) {
            firsts.concat(seconds).forEach(b => { const dot = /\\s*·$/.exec(b.textContent);
              const said = firsts.includes(b) ? 'PLST ' + '1234567890123'.slice(0, n) : 'Moderately Played';
              b.textContent = said + (dot ? dot[0] : ''); });
            document.querySelectorAll('ul.collgrid > li.cc').forEach(li => {
              const k = li.querySelector('.kebab').getBoundingClientRect(), lines = {};
              const w = document.createTreeWalker(li.querySelector('.meta > .ty'), 4);
              while (w.nextNode()) for (let i = 0; i < w.currentNode.length; i++) {
                if (!w.currentNode.data[i].trim()) continue;
                const r = document.createRange();
                r.setStart(w.currentNode, i); r.setEnd(w.currentNode, i + 1);
                const q = r.getClientRects()[0]; if (!q) continue;
                const y = Math.round(q.top / 4); lines[y] = (lines[y] || '') + w.currentNode.data[i];
                if (q.right > k.left + 1 && q.left < k.right && q.bottom > k.top + 2 && q.top < k.bottom - 2)
                  under.push([n, w.currentNode.data[i], q.top, k.bottom]); }
              if (Object.values(lines).includes('·')) lone += 1; }); }
          return [under, lone]; }"""
    )
    assert under == [] and lone == 0, (under[:5], lone)
