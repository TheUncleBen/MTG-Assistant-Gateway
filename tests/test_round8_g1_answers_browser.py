from __future__ import annotations

import re
from typing import Any

import pytest

from mtg_gateway.forum_page import crumbs_html

from .test_look_points_browser import site, visit
from .waits import redrawn, resize, settled

__all__ = ["site", "visit"]


@pytest.mark.parametrize(("width", "touch"), [(600, False), (1280, False), (412, True), (360, True)])
def test_a_long_name_in_the_binder_keeps_one_line_as_on_cards(visit: Any, width: int, touch: bool) -> None:
    page = visit("/collection?view=grid", width, touch=touch)
    settled(page)
    got = page.evaluate(
        """() => { const at = t => { const li = [...document.querySelectorAll('.collgrid > li')]
            .find(l => l.textContent.includes(t)), g = document.createRange();
          g.selectNodeContents(li.querySelector('.nm > .name'));
          const r = [...g.getClientRects()].filter(q => q.width > 0);
          const k = li.querySelector('.kebab').getBoundingClientRect();
          return [new Set(r.map(q => Math.round(q.top))).size, r[r.length - 1].bottom,
            (k.top + k.bottom) / 2]; };
          return [at('Aesi, Tyrant'), at('Sol Ring')]; }"""
    )
    (lines, low, dots), (short, end, beside) = got
    assert lines == 1 and dots > low, got
    assert short == 1 and beside < end, got


@pytest.mark.parametrize("text", [1, 2])
def test_the_assistant_panel_of_home_starts_where_the_deck_tiles_start(visit: Any, text: int) -> None:
    page = visit("/", 360, text)
    got = page.evaluate(
        "() => { const s = getComputedStyle(document.querySelector('.home .connect .wdg'));"
        " return [s.paddingLeft, s.paddingRight]; }"
    )
    assert got == ["14px", "14px"]


@pytest.mark.parametrize("path", ["/lists/templates", "/lists/defaults"])
@pytest.mark.parametrize("width", [360, 412])
def test_the_part_switch_shows_two_letters_of_the_next_part(visit: Any, path: str, width: int) -> None:
    page = visit(path, width, 2)
    settled(page)
    got = page.evaluate(
        """() => { const n = document.querySelector('.hubseg'), r = n.getBoundingClientRect(),
          c = n.querySelector('[aria-current=page]'), words = e => { const g = document.createRange();
            g.selectNodeContents(e.firstChild.nodeType === 3 ? e.firstChild : e); return g; };
          const next = document.createTreeWalker(c.nextElementSibling, NodeFilter.SHOW_TEXT).nextNode();
          const g = document.createRange(); g.setStart(next, 0); g.setEnd(next, 2);
          return [r.right - g.getBoundingClientRect().right,
            words(c).getBoundingClientRect().left - r.left]; }"""
    )
    assert got[0] >= -4 and got[1] >= 0, got


def test_a_stack_alone_in_its_row_has_cards_of_the_usual_size(visit: Any) -> None:
    page = visit("/decks/42?view=stacks", 360)
    settled(page)
    wide = "() => document.querySelector('.stack .c').getBoundingClientRect().width"
    assert page.evaluate(wide) < 165
    page.evaluate(
        "() => { document.querySelector('.stackhead .title').textContent = 'Planeswalkerenchantment'; }"
    )
    resize(page, {"width": 361, "height": 800})
    resize(page, {"width": 360, "height": 800})
    redrawn(page)
    settled(page)
    lefts = "() => new Set([...document.querySelectorAll('.stack')].filter(s => s.offsetWidth)"
    assert page.evaluate(lefts + ".map(s => Math.round(s.getBoundingClientRect().left))).size") == 1
    assert 180 < page.evaluate(wide) <= 188


@pytest.mark.parametrize("text", [1, 2])
def test_two_stacks_side_by_side_keep_their_size_at_large_text(visit: Any, text: int) -> None:
    page = visit("/decks/42?view=stacks", 360, text)
    settled(page)
    wide = page.evaluate("() => document.querySelector('.stack .c').getBoundingClientRect().width")
    assert 155 < wide < 165


@pytest.mark.parametrize(("width", "side"), [(360, 14), (599, 14), (600, 28), (1280, 28)])
def test_a_panels_side_room_grows_with_the_text_from_600_px(visit: Any, width: int, side: int) -> None:
    page = visit("/decks", width, 2, touch=width < 600)
    got = page.evaluate(
        """() => ['panel', 'card'].map(c => { const e = document.createElement('div'); e.className = c;
          document.querySelector('main').append(e); const s = getComputedStyle(e);
          return [s.paddingLeft, s.paddingRight]; })"""
    )
    assert got == [[f"{side}px"] * 2] * 2


@pytest.mark.parametrize(
    ("sel", "words", "kept"),
    [
        ("<p style='width:9em'>Your deck is in bracket 3 now</p>", "bracket 3", "bracket"),
        ("<p class='ww' style='width:7.5em'>Archidekt lists › Tags</p>", "lists ›", "lists"),
    ],
    ids=["bracket", "path-mark"],
)
def test_a_number_and_a_path_mark_stay_with_the_word_before(
    visit: Any, sel: str, words: str, kept: str
) -> None:
    page = visit("/decks", 412)
    page.evaluate(
        "(h) => { const d = document.createElement('div'); d.id = 'x'; d.innerHTML = h;"
        " document.querySelector('main').prepend(d); }",
        sel,
    )
    redrawn(page)
    settled(page)
    text = """([a, widths]) => { const p = document.querySelector('#x > p'), bad = [];
      for (const w of widths) { p.style.width = w + 'px';
        const walk = document.createTreeWalker(p, NodeFilter.SHOW_TEXT), all = []; let n;
        while ((n = walk.nextNode())) for (const m of n.data.matchAll(/[^\\s\\u00a0]+/g)) {
          const g = document.createRange(); g.setStart(n, m.index); g.setEnd(n, m.index + m[0].length);
          all.push([m[0], Math.round(g.getBoundingClientRect().top)]); }
        const i = all.findIndex(x => x[0] === a);
        if (i < 0 || Math.abs(all[i][1] - all[i + 1][1]) > 2) bad.push(w); }
      return bad; }"""
    assert page.evaluate(text, [kept, list(range(70, 240, 6))]) == [], words


@pytest.mark.parametrize("width", [320, 360, 393])
def test_the_short_text_of_the_plugin_button(visit: Any, width: int) -> None:
    page = visit("/install?for=claude", width, 2)
    settled(page)
    got = page.evaluate(
        "() => [...document.querySelectorAll('main a, main button')].filter(a => a.getClientRects().length)"
        ".map(a => a.innerText.trim()).filter(t => /plugin.*ZIP/.test(t))"
    )
    assert len(got) == 1 and got[0].startswith("Download plugin (ZIP)"), got


def test_the_heading_of_a_pick_list_leaves_out_required(visit: Any) -> None:
    page = visit("/cards", 412)
    page.evaluate(
        """() => { const d = document.createElement('div'); d.innerHTML =
          "<label for='pk'>Deck (required)</label><select id='pk'><option>A<option>B</select>";
          document.querySelector('main').prepend(d); }"""
    )
    page.locator("main .msel-btn").first.click()
    assert page.locator(".sheet > .head.title").first.text_content() == "Deck"


@pytest.mark.parametrize("size", [("laptop", 1280), ("desktop", 1920)], ids=["laptop", "desktop"])
def test_a_proposal_beside_the_list_keeps_a_way_to_its_buttons(visit: Any, size: tuple[str, int]) -> None:
    page = visit("/proposals?show=waiting", size[1], 1, touch=False)
    path = page.locator("main a[href*='/proposals/p']").first.get_attribute("href")
    page = visit(path, size[1], 1, touch=False)
    settled(page)
    assert page.locator(".choice-go").count() == 0
    page = visit(path, size[1], 2, touch=False)
    settled(page)
    bar = page.locator(".choice-go button")
    seen = """(s) => { const r = document.querySelector(s).getBoundingClientRect(),
      d = document.querySelector('.ui-drawer').getBoundingClientRect();
      return r.top >= d.top && r.bottom <= Math.min(d.bottom, innerHeight) + 1; }"""
    assert bar.inner_text() == "Review and apply"
    assert page.evaluate(seen, ".choice-go button")
    assert not page.evaluate(seen, ".choice [data-guard]")
    bar.click()
    page.wait_for_function(seen, arg=".choice [data-guard]")
    page.wait_for_function("() => document.querySelector('.choice-go').hidden")
    assert page.evaluate("() => document.activeElement.className") == "choice"


@pytest.mark.parametrize("path", ["/collection", "/decks/42", "/history/reports/r1"])
@pytest.mark.parametrize("width", [360, 1280])
def test_more_stands_last_for_the_eye_and_the_tab_key(visit: Any, path: str, width: int) -> None:
    page = visit(path, width, touch=width < 600)
    settled(page)
    got = page.evaluate(
        """() => { const m = [...document.querySelectorAll('main summary, main button')]
            .find(s => /^\\s*More$/.test(s.textContent.trimEnd()) && s.getClientRects().length)
            .closest('details, button');
          const all = [...m.parentElement.children].filter(x => x.getClientRects().length
            && !x.matches('.sr-only'));
          const last = all.slice().sort((a, b) => { const p = a.getBoundingClientRect(),
            q = b.getBoundingClientRect();
            return Math.abs(p.top - q.top) > 9 ? p.top - q.top : p.left - q.left; }).pop();
          return [all.length, all[all.length - 1] === m, last === m]; }"""
    )
    assert got[0] > 1 and got[1:] == [True, True], got


def test_a_long_list_in_the_export_box_uses_the_height_of_the_window(visit: Any) -> None:
    page = visit("/decks/42/export", 1280, touch=False)
    area = page.locator("#export .xpane:visible textarea").first
    area.evaluate("(e) => { e.value = 'Sol Ring\\n'; }")
    redrawn(page)
    low = area.bounding_box()["height"]
    area.evaluate("(e) => { e.value = Array(100).fill('1 Sol Ring').join('\\n'); }")
    redrawn(page)
    high = area.bounding_box()["height"]
    assert 120 < low < 230
    assert 440 <= high <= 451


def test_a_long_pick_list_on_a_phone_keeps_its_heading_in_sight(visit: Any) -> None:
    page = visit("/collection?view=grid", 360)
    page.locator("main .msel-btn:visible").first.click()
    got = page.evaluate(
        """async () => { const l = document.querySelector('.msel-list.sheet'); l.style.maxHeight = '200px';
          const h = l.querySelector('.head.title'), first = l.querySelector('[role=option]');
          l.scrollTop = 70; await new Promise(r => setTimeout(r, 200));
          const a = l.getBoundingClientRect(), b = h.getBoundingClientRect();
          return [l.scrollTop, Math.abs(b.top - a.top) < 2, first.getBoundingClientRect().top < b.bottom,
            document.elementFromPoint(b.left + 30, b.bottom - 4) === h]; }"""
    )
    assert got[0] > 40 and got[1:] == [True, True, True], got


@pytest.mark.parametrize("text", [1, 2])
def test_tick_boxes_of_a_pick_list_start_under_its_heading(visit: Any, text: int) -> None:
    page = visit("/cards", 360, text)
    page.locator("button:has-text('Filters'):visible").first.click()
    page.locator(".pickm > summary:visible").first.click()
    page.locator(".pickm-pop > .head.title:visible").wait_for()
    got = page.evaluate(
        """() => { const p = [...document.querySelectorAll('.pickm-pop')].find(x => x.offsetWidth),
          g = document.createRange(); g.selectNodeContents(p.querySelector('.head.title'));
          return [g.getBoundingClientRect().left, p.querySelector('input').getBoundingClientRect().left]; }"""
    )
    assert abs(got[0] - got[1]) < 1, got


def test_the_side_room_of_the_filter_panel_is_that_of_the_other_panels(visit: Any) -> None:
    for width, side in ((1280, "28px"), (360, "14px")):
        page = visit("/collection", width, 2, touch=width < 600)
        assert page.evaluate("() => getComputedStyle(document.querySelector('.spanel')).paddingLeft") == side


def test_a_path_of_the_forum_never_starts_a_line_with_its_mark() -> None:
    steps = re.findall(
        r"<span class='step'>(.*?)</span>(?=<span class='step'>|</nav>)",
        crumbs_html(("General", "/forum/g"), ("A thread", "")),
    )
    plain = [re.sub("<[^>]+>", "", s) for s in steps]
    assert plain == ["Forum›", "General›", "A thread"]


def test_a_part_switch_scrolled_by_hand_stays_when_only_the_height_changes(visit: Any) -> None:
    page = visit("/lists/defaults", 360)
    settled(page)
    at = page.evaluate(
        "() => { const n = document.querySelector('.hubseg'); n.scrollLeft = 999; return n.scrollLeft; }"
    )
    resize(page, {"width": 360, "height": 700})
    redrawn(page)
    settled(page)
    assert at > 150 and page.evaluate("() => document.querySelector('.hubseg').scrollLeft") == at


def test_cards_of_the_binder_use_their_whole_tile_on_a_phone(visit: Any) -> None:
    page = visit("/collection?view=grid", 360)
    got = page.evaluate(
        "() => [...document.querySelectorAll('.collgrid > li')].map(l => l.clientWidth"
        " - l.querySelector('.meta').getBoundingClientRect().width)"
    )
    assert got and max(got) < 2


@pytest.mark.parametrize("path", ["/lists/templates", "/lists/defaults", "/lists/tags"])
def test_the_part_switch_shows_two_letters_of_the_next_part_on_the_smallest_phone(
    visit: Any, path: str
) -> None:
    page = visit(path, 320, 2)
    settled(page)
    got = page.evaluate(
        """() => { const n = document.querySelector('.hubseg'), r = n.getBoundingClientRect(),
            c = n.querySelector('[aria-current=page]'), b = c.getBoundingClientRect(),
            t = document.createTreeWalker(c.nextElementSibling, 4).nextNode(), g = document.createRange();
          g.setStart(t, 0); g.setEnd(t, 2);
          return [b.left - r.left, r.right - g.getBoundingClientRect().right, b.height]; }"""
    )
    assert got[0] >= 0 and got[1] >= 0 and got[2] >= 44, got


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize(
    ("width", "text"),
    [(320, 1), (360, 1), (600, 1), (673, 1), (820, 1), (820, 2), (1280, 1), (1280, 2), (1920, 1)],
)
def test_the_picture_of_a_deck_fills_its_tile_on_every_screen(
    visit: Any, width: int, text: int, size: str
) -> None:
    page = visit("/decks", width, text, touch=width < 1000, size=size)
    settled(page)
    bare = page.evaluate(
        """() => [...document.querySelectorAll('ul.decklist.grid > li')].map(k => {
          const a = k.getBoundingClientRect(), h = k.querySelector('.thumb').getBoundingClientRect();
          return [h.left - a.left, a.right - h.right]; })"""
    )
    assert bare and max(x for pair in bare for x in pair) <= 2, bare


@pytest.mark.parametrize(("width", "height"), [(360, 300), (640, 300), (780, 360), (1280, 500)])
def test_a_long_export_keeps_its_list_lower_than_a_very_low_window(
    visit: Any, width: int, height: int
) -> None:
    page = visit("/decks/42/export", width, 2, touch=width < 1000)
    resize(page, {"width": width, "height": height})
    area = page.locator("#export .xpane:visible textarea").first
    area.evaluate("(e) => { e.value = Array(100).fill('1 Sol Ring').join('\\n'); }")
    redrawn(page)
    assert area.bounding_box()["height"] < height
    copy = page.locator("#export button:visible", has_text="Copy").first
    copy.scroll_into_view_if_needed()
    box = copy.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= height


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize(("width", "text"), [(600, 1), (820, 1), (1280, 1), (1280, 2), (1920, 1), (1920, 2)])
def test_a_very_long_one_word_heading_of_a_stack_stays_whole(
    visit: Any, width: int, text: int, size: str
) -> None:
    page = visit("/decks/42?view=stacks", width, text, touch=width < 1000, size=size)
    page.locator(".stackhead .title").first.evaluate(
        "(e) => { e.textContent = 'Landfallandrampsynergiesforall'; }"
    )
    resize(page, {"width": width - 1, "height": 900})
    settled(page)
    got = page.evaluate(
        """() => { const e = document.querySelector('.stackhead .title'), g = document.createRange();
          g.selectNodeContents(e);
          return [new Set([...g.getClientRects()].map(r => Math.round(r.top))).size,
            document.documentElement.scrollWidth - innerWidth]; }"""
    )
    assert got[0] == 1 and got[1] <= 0, got


@pytest.mark.parametrize("width", [673, 800, 1280])
def test_a_long_heading_gets_smaller_before_it_leaves_one_column(visit: Any, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, 2, touch=width < 1000)
    page.evaluate(
        "(w) => document.querySelectorAll('.stackhead .title').forEach((t) => { t.textContent = w; })",
        "Counterspellsandtricksandmore",
    )
    resize(page, {"width": width - 1, "height": 900})
    settled(page)
    got = page.evaluate(
        """() => { const t = [...document.querySelectorAll('.stackhead .title')].filter(e => e.offsetWidth),
            rows = e => { const g = document.createRange(); g.selectNodeContents(e);
              return new Set([...g.getClientRects()].map(r => Math.round(r.top))).size; };
          const s = [...document.querySelectorAll('.stack')].filter(e => e.offsetWidth);
          return [new Set(s.map(e => Math.round(e.getBoundingClientRect().left))).size,
            Math.max(...t.map(rows)), t[0].getBoundingClientRect().height]; }"""
    )
    assert got[0] >= 2 or width == 673, got
    assert got[1] == 1 and got[2] >= 21, got


@pytest.mark.parametrize(
    ("path", "width", "text"),
    [
        ("/lists/templates", 344, 1),
        ("/lists/tags", 344, 1),
        ("/lists/templates", 412, 1.3),
        ("/admin/settings", 344, 1.3),
        ("/admin/settings", 412, 1.5),
    ],
)
def test_a_part_switch_that_goes_on_ends_in_the_words_of_a_part(
    visit: Any, path: str, width: int, text: float
) -> None:
    page = visit(path, width, text)
    settled(page)
    got = page.evaluate(
        """() => { const n = document.querySelector('.hubseg'), r = n.getBoundingClientRect();
          return [n.scrollWidth - n.clientWidth, n.scrollLeft, [...n.children].map(c => {
            const g = document.createRange(); g.selectNodeContents(c); const q = g.getBoundingClientRect();
            return [q.left - r.left, q.right - r.left]; }), n.clientWidth]; }"""
    )
    over, _, words, end = got
    assert over <= 1 or any(a <= end - 12 and b >= end + 4 for a, b in words), got


@pytest.mark.parametrize(("width", "text"), [(360, 2), (820, 1), (820, 1.3), (820, 2), (1280, 1), (1280, 2)])
def test_the_picture_of_a_deck_on_home_fills_its_tile(visit: Any, width: int, text: float) -> None:
    page = visit("/", width, text, touch=width < 1000)
    page.wait_for_selector(".home .recent .cover")
    redrawn(page)
    bare = page.evaluate(
        """() => [...document.querySelectorAll('.home .recent a')].map(a => a.getBoundingClientRect().width
          - a.querySelector('.cover').getBoundingClientRect().width)"""
    )
    assert bare and max(bare) <= 1, bare


@pytest.mark.parametrize(("width", "text"), [(360, 1), (360, 2), (600, 1), (1280, 1)])
def test_the_buttons_of_a_row_keep_their_place_while_one_works(visit: Any, width: int, text: int) -> None:
    page = visit("/account/details?signout=1", width, text, touch=width < 1000)
    page.route("**/*", lambda r: None if r.request.method == "POST" else r.fallback())
    button = page.locator(".mtgbox button:visible", has_text="Sign out").last
    button.wait_for()
    settled(page)
    places = (
        "() => [...document.querySelectorAll('.mtgbox button')].filter(e => e.offsetWidth)"
        ".map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })"
    )
    before = page.evaluate(places)
    page.evaluate(
        """() => { const b = [...document.querySelectorAll('.mtgbox button')]
            .filter(e => e.offsetWidth && /Sign out/.test(e.textContent)).pop();
          const f = b.form; f.addEventListener('submit', e => setTimeout(() => e, 0));
          f.action = 'about:blank#'; f.target = 'nowhere'; f.requestSubmit(b); }"""
    )
    page.wait_for_selector(".mtgbox [aria-busy=true]")
    redrawn(page)
    for was, now in zip(before, page.evaluate(places), strict=True):
        assert max(abs(a - b) for a, b in zip(was, now, strict=True)) <= 1, (before, now)


def test_the_name_of_a_group_starts_over_the_pictures_of_its_rows(visit: Any) -> None:
    for width, text in ((360, 1), (360, 2), (600, 2), (1280, 1)):
        page = visit("/account", width, text, touch=width < 1000)
        got = page.evaluate(
            """() => [...document.querySelectorAll('.ui-group')].filter(e => e.offsetWidth).map(l => {
              const g = document.createRange(); g.selectNodeContents(l);
              const s = l.parentElement.querySelector('.yrow svg.i');
              return [g.getBoundingClientRect().left, s.getBoundingClientRect().left]; })"""
        )
        assert got and all(abs(a - b) <= 1.5 for a, b in got), (width, text, got)


def test_a_tag_of_the_binder_breaks_only_at_its_hyphens_on_the_smallest_phone(visit: Any) -> None:
    page = visit("/collection?view=grid", 320, 2)
    settled(page)
    cut = page.evaluate(
        """() => { const out = []; for (const t of document.querySelectorAll('.collgrid .pill.tag .t')) {
            const n = t.firstChild, g = document.createRange();
            for (const m of n.data.matchAll(/[^\\s-]+/g)) { g.setStart(n, m.index);
              g.setEnd(n, m.index + m[0].length);
              if (new Set([...g.getClientRects()].map(r => Math.round(r.top))).size > 1) out.push(m[0]); } }
          return out; }"""
    )
    assert cut == []


@pytest.mark.parametrize("width", [344, 360])
def test_the_plugin_button_has_two_lines_in_its_middle(visit: Any, width: int) -> None:
    page = visit("/install?for=claude", width, 2)
    settled(page)
    got = page.evaluate(
        """() => { const b = [...document.querySelectorAll('a.btn')].find(e => /plugin/.test(e.textContent)),
            r = b.getBoundingClientRect(), g = document.createRange(), s = b.querySelector('.sw-s');
          if (!s) return null;
          g.selectNodeContents(s); const q = [...g.getClientRects()];
          const left = b.querySelector('svg').getBoundingClientRect().left;
          return [new Set(q.map(x => Math.round(x.top))).size, left - r.left,
            r.right - Math.max(...q.map(x => x.right))]; }"""
    )
    assert got and got[0] == 2 and abs(got[1] - got[2]) <= 6, got


def test_the_fade_of_a_deck_cards_menu_has_the_color_under_it(visit: Any) -> None:
    page = visit("/decks/42?view=grid", 1280, 2, touch=False)
    page.locator(".deckview .c[data-card]").first.click(button="right")
    menu = page.locator(".ctxmenu")
    menu.wait_for()
    menu.locator(".more").first.click()
    redrawn(page)
    page.wait_for_function(
        "() => document.querySelector('.ctxmenu').style.cssText.includes('--fade-')", timeout=5000
    )


@pytest.mark.parametrize("width", [360, 820, 1280])
def test_a_word_too_long_for_the_row_costs_the_other_stacks_nothing(visit: Any, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, touch=width < 1000)
    count = (
        "() => new Set([...document.querySelectorAll('.stack')].filter(e => e.offsetWidth)"
        ".map(e => Math.round(e.getBoundingClientRect().left))).size"
    )
    settled(page)
    before = page.evaluate(count)
    page.locator(".stackhead .title").first.evaluate("(e) => { e.textContent = 'Landfall'.repeat(25); }")
    resize(page, {"width": width - 1, "height": 900})
    settled(page)
    assert page.evaluate(count) == before


@pytest.mark.parametrize(("width", "text"), [(360, 2), (820, 1), (984, 2)])
def test_the_dots_of_all_deck_tiles_stand_as_far_from_the_edge(visit: Any, width: int, text: int) -> None:
    page = visit("/decks", width, text)
    settled(page)
    gaps = page.evaluate(
        """() => [...document.querySelectorAll('ul.decklist.grid .deck')].map(k =>
          k.getBoundingClientRect().right - k.querySelector('.kebab').getBoundingClientRect().right)"""
    )
    assert len(gaps) > 1 and max(gaps) - min(gaps) <= 1, gaps


def test_the_count_under_a_smaller_heading_is_not_larger_than_it(visit: Any) -> None:
    page = visit("/decks/42?view=stacks", 800, 2)
    page.locator(".stackhead .title").first.evaluate(
        "(e) => { e.textContent = 'Counterspellsandtricksandmore'; }"
    )
    resize(page, {"width": 799, "height": 900})
    settled(page)
    title, meta = page.evaluate(
        """() => ['.title', '.meta'].map(s => { const e = document.querySelector('.stackhead ' + s);
          return parseFloat(getComputedStyle(e).fontSize) * e.currentCSSZoom; })"""
    )
    assert title < 28 and meta < title, (title, meta)


def test_a_new_deck_button_has_its_words_again_after_a_stop(visit: Any) -> None:
    page = visit("/decks", 360)
    page.evaluate(
        """() => { const f = document.createElement('form'); f.id = 'probe'; f.method = 'post';
          f.action = '/nowhere'; f.innerHTML = "<div><button type='button' class='btn'>Cancel</button>"
            + "<button class='btn' data-busy-label='Creating…'>Create the whole deck</button></div>";
          document.querySelector('main').append(f); }"""
    )
    page.evaluate("() => addEventListener('submit', (e) => e.preventDefault())")
    look = (
        "() => [...document.querySelectorAll('#probe button')].map(b => [b.textContent, b.style.cssText,"
        " Math.round(b.getBoundingClientRect().width)])"
    )
    before = page.evaluate(look)
    page.evaluate(
        "() => { const f = document.forms.probe; f.requestSubmit(f.querySelector('.btn:last-child')); }"
    )
    busy = page.evaluate(look)
    assert busy[1][0] == "Creating…" and busy[1][2] == before[1][2], (before, busy)
    page.evaluate("() => dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true }))")
    assert page.evaluate(look) == before


def test_held_buttons_let_go_when_the_phone_is_turned(visit: Any) -> None:
    page = visit("/account/details?signout=1", 780)
    page.evaluate(
        """() => { const b = [...document.querySelectorAll('.mtgbox button')]
            .filter(e => e.offsetWidth && /Sign out/.test(e.textContent)).pop();
          b.form.action = 'about:blank#'; b.form.target = 'nowhere'; b.form.requestSubmit(b); }"""
    )
    page.wait_for_selector(".mtgbox [aria-busy=true]")
    resize(page, {"width": 360, "height": 780})
    redrawn(page)
    ends = page.evaluate(
        "() => [...document.querySelectorAll('.mtgbox button')].filter(e => e.offsetWidth)"
        ".map(e => e.getBoundingClientRect().right)"
    )
    assert max(ends) <= 360, ends
