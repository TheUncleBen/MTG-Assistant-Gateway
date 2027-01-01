from __future__ import annotations

import pytest

from .test_look_points_browser import site, visit
from .waits import redrawn, settled

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

SEEN = "(q) => [...document.querySelectorAll(q)].filter((e) => e.checkVisibility() && e.offsetWidth)"
BOX = "(e) => e.getBoundingClientRect()"

CHECKS: dict[str, tuple[str, float, tuple[tuple[int, float], ...], str]] = {
    "a notice and its button leave no wide gap and no room below": (
        "/decks/42/settings",
        16,
        ((1280, 1),),
        """(seen, box) => { const r = seen('#ds-delete .ui-row.plain').at(-1);
          const b = r.querySelector('button, .btn');
          const p = r.closest('.panel, section, .ui-rows') || r.parentElement;
          return [p.getBoundingClientRect().bottom - box(b).bottom]; }""",
    ),
    "the menu dots of a column of stacks share one line": (
        "/decks/42?view=stacks",
        1,
        ((412, 2), (1280, 2)),
        """(seen, box) => { const by = {};
          for (const h of seen('.stackhead')) { const k = h.querySelector('.kebab'); if (!k) continue;
            const x = Math.round(box(h).right); (by[x] = by[x] || []).push(box(k).right); }
          return Object.values(by).map((v) => Math.max(...v) - Math.min(...v)); }""",
    ),
    "the arrow and the menu dots of a list stand in one column": (
        "/history",
        1.5,
        ((320, 1), (360, 2), (412, 2)),
        """(seen, box) => { const mid = (e) => (box(e).left + box(e).right) / 2;
          return seen('.ui-table .tr .act').map((a) => ['.chev', '.kebab'].map((q) => a.querySelector(q)))
            .filter(([a, b]) => a && b && a.checkVisibility() && b.checkVisibility())
            .filter(([a, b]) => box(a).bottom <= box(b).top + 14)
            .map(([a, b]) => Math.abs(mid(a) - mid(b))).concat(0); }""",
    ),
    "a panel of a report has the same room at its bottom": (
        "/history/reports/r1",
        20,
        ((1280, 1), (412, 1)),
        """(seen, box) => { return seen('.rv-page .rv-sec')
          .filter((s) => parseFloat(getComputedStyle(s).borderBottomWidth))
          .map((s) => box(s).bottom - Math.max(...[...s.children].filter((c) => c.offsetHeight)
            .map((c) => box(c).bottom))); }""",
    ),
    "a label below a name starts at the names edge": (
        "/reports",
        1,
        ((360, 1), (412, 1), (412, 2)),
        """(seen, box) => { return seen('.ui-table .title .t > .stin')
          .map((s) => [s, s.previousElementSibling || s.previousSibling])
          .filter(([, p]) => p).map(([s, p]) => { const g = document.createRange(); g.selectNode(p);
            const q = g.getBoundingClientRect(), l = s.matches('.ui-lbl') ? s : s.firstElementChild || s;
            return box(l).top >= q.bottom - 4 ? Math.abs(box(l).left - q.left) : 0; }).concat(0); }""",
    ),
    "the switch between grid and list keeps its own width": (
        "/decks?view=grid",
        4,
        ((360, 2), (412, 2)),
        """(seen, box) => { return seen('.spanel .segc:not(.seg-col)').filter((s) => s.querySelector('svg'))
          .map((s) => { const k = [...s.children].filter((c) => c.offsetWidth);
            return Math.max(...k.map((c) => {
              const i = c.querySelector('svg');
              const em = parseFloat(getComputedStyle(document.documentElement).fontSize);
              return box(c).width - box(i).width - 2 * em - 16; })); }).concat(0); }""",
    ),
}


@pytest.mark.parametrize("name", CHECKS)
def test_a_low_point_of_the_shared_look_stays_away(visit, name: str) -> None:
    path, most, sizes, code = CHECKS[name]
    for width, text in sizes:
        page = visit(path, width, text, touch=width < 900)
        got = page.evaluate(f"({code})({SEEN}, {BOX})")
        assert got and max(got) <= most, (name, width, text, got)
        page.context.close()


def test_the_room_under_a_page_title_is_the_same_on_every_touch_screen(visit) -> None:
    room = []
    for width in (360, 412, 600):
        page = visit("/notifications", width, 2)
        room.append(
            page.evaluate(
                """() => { const at = (q) => document.querySelector(q).getBoundingClientRect();
                  return at('.al-head .ui-sub').top - at('.al-head h1').bottom; }"""
            )
        )
        page.context.close()
    assert max(room) - min(room) <= 1, room


def test_the_dot_of_an_option_stays_with_the_word_before_it(visit) -> None:
    page = visit("/decks", 360, 1)
    words = page.evaluate(
        """async () => { const s = document.createElement('select');
          s.innerHTML = '<option>One</option><option>Long categories · commander</option>';
          document.querySelector('main').prepend(s);
          await new Promise((r) => setTimeout(r, 300));
          const b = s.parentElement.querySelector('.msel-btn') || s.nextElementSibling;
          b.click(); await new Promise((r) => setTimeout(r, 300));
          return [...document.querySelectorAll('[role=option]')].map((o) => o.textContent); }"""
    )
    assert any("categories\u00a0·" in w for w in words), words


def test_a_number_among_mana_symbols_is_level_with_them(visit) -> None:
    page = visit("/cards", 1280, 2, touch=False)
    page.evaluate(
        """() => { const p = document.createElement('p'); p.id = 'probe';
          p.innerHTML = '<span class="pip">2</span><span class="pip"><img alt="" width="1"></span>';
          document.querySelector('main').prepend(p); }"""
    )
    redrawn(page)
    tops = page.evaluate(
        "() => [...document.querySelectorAll('#probe .pip')].map((e) => e.getBoundingClientRect().top)"
    )
    assert abs(tops[0] - tops[1]) <= 1, tops


def test_a_box_that_is_open_follows_a_change_of_the_theme(visit) -> None:
    page = visit("/decks", 360, 2)
    page.evaluate(
        """() => { const d = document.createElement('div'); d.id = 'probe';
          d.innerHTML = '<p>One sentence of the box.</p>'.repeat(30);
          window.MtgBox.open({ title: 'A box', body: d, actions: [window.MtgBox.button('Close')] }); }"""
    )
    settled(page)
    page.evaluate("() => { document.querySelector('.mtgbox:has(#probe)').scrollTop = 200; }")
    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
    settled(page)
    redrawn(page)
    light = page.evaluate(
        """() => { const b = document.querySelector('.mtgbox:has(#probe)'), out = [];
          for (const e of [b, ...b.querySelectorAll('*')]) for (const at of [null, '::before', '::after']) {
            const s = getComputedStyle(e, at), c = (s.backgroundColor.match(/[\\d.]+/g) || []).map(Number);
            if ((c.length >= 3 && (c[3] ?? 1) > .5 && Math.min(...c.slice(0, 3)) > 235) ||
              /rgb\\(250, 250, 250\\)/.test(s.backgroundImage)) out.push(e.className + (at || '')); }
          return out; }"""
    )
    assert light == [], light


def test_a_number_stays_with_its_unit(visit) -> None:
    page = visit("/decks", 1280, 1, touch=False)
    page.evaluate(
        """() => { const d = document.createElement('div');
          d.innerHTML = Array.from({ length: 40 }, (_, i) => `<p style='width:${90 + 5 * i}px'>
            Checked about 5 min ago with 40 damage by turn 10 in all</p>`).join('');
          d.id = 'probe'; document.querySelector('main').prepend(d); }"""
    )
    settled(page)
    redrawn(page)
    split = page.evaluate(
        """() => [...document.querySelectorAll('#probe p')].flatMap((p) => ['5 min', '40 damage', 'turn 10']
          .filter((w) => { const t = document.createTreeWalker(p, NodeFilter.SHOW_TEXT), chars = [];
            for (let n; (n = t.nextNode());) [...n.data].forEach((c, i) => chars.push([n, i, c]));
            const at = chars.map((c) => c[2]).join('').replace(/\\s/g, ' ').indexOf(w);
            const top = ([n, i]) => { const g = document.createRange();
              g.setStart(n, i);
              g.setEnd(n, i + 1);
              return Math.round(g.getBoundingClientRect().top); };
            return top(chars[at]) !== top(chars[at + w.length - 1]); })
          .map((w) => p.style.width + ' ' + w))"""
    )
    assert split == [], split


@pytest.mark.parametrize(("width", "text"), [(1280, 1), (360, 2)])
def test_a_card_name_in_a_stack_starts_at_its_neighbours_height(visit, width: int, text: float) -> None:
    page = visit("/decks/42?view=stacks", width, text, touch=width < 900)
    down = page.evaluate(
        """() => [...document.querySelectorAll('.deckview.stacks .c[data-qty="1"] > .ph > .t')]
          .filter((t) => !t.closest('.c').querySelector(
              ':scope > :is(.corner, .owned, .finish)') && t.checkVisibility())
          .map((t) => parseFloat(getComputedStyle(t, '::before').height) || 0)"""
    )
    assert down and max(down) == 0, down


def test_the_save_of_a_section_stands_beside_its_heading_where_both_fit(visit) -> None:
    page = visit("/admin/settings", 800, 2)
    got = page.evaluate(
        """() => { document.body.classList.add('app');
          const d = document.createElement('div');
          d.innerHTML = '<div class="save-head" style="width:15em"><h2>Tests</h2>'
            + '<div class="form-save"><button class="btn">Save</button></div></div>';
          document.querySelector('main').prepend(d);
          const [h, b] = ['h2', 'button'].map((q) => d.querySelector(q).getBoundingClientRect());
          return b.top < h.bottom && b.left > h.left; }"""
    )
    assert got
