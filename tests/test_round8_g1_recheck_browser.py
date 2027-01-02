from __future__ import annotations

from typing import Any

import pytest

from . import ui_matrix as M
from .test_look_points_browser import ONE_CATEGORY, site, visit
from .waits import open_page, redrawn, resize, settled

__all__ = ["site", "visit"]

CARD = """() => {
  const c = [...document.querySelectorAll('.deckview.stacks .stack .c')].find(e => e.offsetWidth);
  return c.getBoundingClientRect().width; }"""
WIDTHS = """() => new Promise(done => { const seen = new Set(); let n = 0;
  const look = () => { const c = [...document.querySelectorAll('.stack .c')].find(e => e.offsetWidth);
    seen.add(Math.round(c.getBoundingClientRect().width));
    if (++n < 30) requestAnimationFrame(look); else done([...seen]); }; look(); })"""


@pytest.mark.parametrize(
    ("path", "width", "text"),
    [("/history", 360, 1.3), ("/history", 360, 2), ("/proposals", 412, 2), ("/reports", 360, 1.3)],
)
def test_the_rows_of_a_phone_keep_their_words_inside_at_large_text(
    visit: Any, path: str, width: int, text: float
) -> None:
    out = visit(path, width, text).evaluate(
        """() => [document.documentElement.scrollWidth - innerWidth,
          ...[...document.querySelectorAll('.ui-table .tr .sub *')].filter(e => e.getClientRects().length)
            .map(e => e.getBoundingClientRect().right - e.closest('.tr').getBoundingClientRect().right)]"""
    )
    assert len(out) > 1
    assert max(out) <= 0


@pytest.mark.parametrize("width", [600, 1280])
def test_two_buttons_under_each_other_keep_their_height(visit: Any, width: int) -> None:
    high = visit("/collection", width, touch=width < 1000).evaluate(
        """() => [...document.querySelectorAll('.wdg .go > *')].map(e =>
          e.getBoundingClientRect().height)"""
    )
    assert high
    assert max(high) < 60


def test_chips_moved_by_hand_stay_where_they_are(visit: Any) -> None:
    page = visit("/proposals", 360)
    at = page.evaluate(
        "() => { const c = document.querySelector('.ui-chips'); c.scrollLeft = 150; return c.scrollLeft; }"
    )
    assert at > 20
    redrawn(page)
    resize(page, {"width": 360, "height": 800})
    redrawn(page)
    settled(page)
    assert abs(page.evaluate("() => document.querySelector('.ui-chips').scrollLeft") - at) < 2


def test_in_the_app_save_never_parts_a_heading_from_its_sentence(site: Any) -> None:
    server, sid, browser = site
    context = browser.new_context(**next(d for d in M.DISPLAYS if d.key == "app").context())
    context.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = context.new_page()
    open_page(page, server.base + "/account/assistants/default")
    page.evaluate(M.TEXT_SCALE, 2)
    redrawn(page)
    settled(page)
    tops = page.evaluate(
        """() => ['h2', 'p', 'button'].map(s =>
          document.querySelector('.save-head ' + s).getBoundingClientRect().top)"""
    )
    context.close()
    assert tops == sorted(tops)


def test_stacks_of_a_long_category_name_come_to_rest(visit: Any) -> None:
    page = visit("/decks/50?view=stacks", 600, 2)
    settled(page)
    assert page.evaluate(WIDTHS) == [184]


@pytest.mark.parametrize("width", [834, 1280])
def test_cards_in_stacks_have_one_size_at_every_text_size(visit: Any, width: int) -> None:
    sizes = []
    for text in (1, 2):
        page = visit("/decks/42?view=stacks", width, text, touch=width < 1000)
        settled(page)
        sizes.append(page.evaluate(CARD))
    assert abs(sizes[0] - sizes[1]) < 1


@pytest.mark.parametrize("width", [720, 1280])
def test_the_gap_between_stacks_is_that_of_every_screen(visit: Any, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, touch=width < 1000)
    settled(page)
    gaps = page.evaluate(
        """() => { const x = [...new Map([...document.querySelectorAll('.stack')].filter(e => e.offsetWidth)
          .map(e => { const r = e.querySelector('.c').getBoundingClientRect();
            return [Math.round(r.left), r]; })).values()]
          .sort((a, b) => a.left - b.left); return x.slice(1).map((r, i) => r.left - x[i].right); }"""
    )
    assert gaps
    assert all(10 < g < 20 for g in gaps), gaps


def test_the_owned_mark_never_covers_the_number_of_copies(visit: Any) -> None:
    page = visit("/decks/42?view=stacks", 360, 2)
    settled(page)
    over = page.evaluate(
        """() => { const B = e => e.getBoundingClientRect(), out = [];
          for (const c of document.querySelectorAll('.stack .c')) {
            const o = c.querySelector(':scope > .owned'),
            q = c.querySelector(':scope > .qty:not([hidden])');
              if (o && q && o.offsetWidth && q.offsetWidth)
              out.push(B(o).left >= B(q).right || B(o).top >= B(q).bottom); } return out; }"""
    )
    assert over
    assert all(over)


def test_a_one_word_deck_name_keeps_its_size_from_a_narrow_to_a_wide_screen(visit: Any) -> None:
    sizes = [
        visit("/decks/47", width).evaluate(
            """() => { const h = document.querySelector('.banner .content h1');
              return parseFloat(getComputedStyle(h).fontSize) * (parseFloat(h.style.zoom) || 1); }"""
        )
        for width in (720, 800, 834)
    ]
    assert sizes == sorted(sizes)


def test_a_deck_name_gives_the_menu_way_where_it_saves_lines(visit: Any) -> None:
    high = visit("/decks", 360, 2).evaluate(
        """() => { const n = [...document.querySelectorAll('ul.decklist.grid .deck .name')]
          .find(e => e.textContent.startsWith('Aesi')); return n.getBoundingClientRect().height
            / parseFloat(getComputedStyle(n).lineHeight); }"""
    )
    assert round(high) <= 4


def test_a_short_message_keeps_its_button_beside_its_words(visit: Any) -> None:
    page = visit("/decks/42", 412)
    got = page.evaluate(
        """() => { const t = document.createElement('div'); t.className = 'toast cards-toast';
          t.innerHTML = '<span class="msg">Name copied.</span><button class="close" type="button">x</button>';
          document.body.append(t); const m = t.querySelector('.msg');
          return m.getBoundingClientRect().height / parseFloat(getComputedStyle(m).lineHeight); }"""
    )
    assert got < 1.2


def test_a_message_under_a_pick_list_of_a_box_keeps_clear_of_it(visit: Any) -> None:
    page = visit("/decks/42", 412)
    gap = page.evaluate(
        """() => { const b = document.createElement('div'); b.className = 'mtgbox open';
          b.innerHTML = '<div class="body"><button class="msel-btn">Deck</button>' +
            '<p class="field-err">Pick a deck first.</p></div>';
          document.body.append(b); return parseFloat(getComputedStyle(b.querySelector('p')).marginTop); }"""
    )
    assert gap > 4


def test_every_label_on_a_phone_keeps_clear_of_its_field(visit: Any) -> None:
    gaps = visit("/decks/42/settings", 360).evaluate(
        """() => { const B = e => e.getBoundingClientRect();
          return [...document.querySelectorAll('.ui-row')].filter(e =>
            e.offsetWidth && !e.querySelector('.switch')
            && e.querySelector(':scope > .ctl > :is(input, textarea, .msel-btn, .msel)')).map(e =>
            B(e.querySelector(':scope > .ctl > *')).top
              - B(e.querySelector(':scope > .help') || e.querySelector('label, .lab')).bottom); }"""
    )
    assert gaps
    assert min(gaps) > 6, gaps


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_the_words_of_a_grey_label_in_the_open_row_are_read_well(visit: Any, theme: str) -> None:
    page = visit("/proposals/p01", 1280, touch=False)
    got = page.evaluate(
        """theme => { document.documentElement.dataset.theme = theme;
          const t = document.querySelector('.ui-table .tr .title').closest('.tr'); t.classList.add('open');
          const l = document.createElement('span'); l.className = 'ui-lbl grey'; l.textContent = 'Expired';
          t.querySelector('.title').append(l); const s = getComputedStyle(l);
          const c = v => { const p = v.match(/[0-9.]+/g).slice(0, 3).map(x => x / 255)
            .map(x => x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4);
              return .2126 * p[0] + .7152 * p[1] + .0722 * p[2]; };
          const a = c(s.color), b = c(s.backgroundColor); return (Math.max(a, b) + .05) / (Math.min(a,
            b) + .05); }""",
        theme,
    )
    assert got >= 4.5


def test_the_ring_on_a_chosen_hub_part_is_seen_in_the_dark(visit: Any) -> None:
    page = visit("/decks/42", 1280, touch=False)
    color = page.evaluate(
        """() => { document.documentElement.dataset.theme = 'dark';
          const n = document.createElement('nav'); n.className = 'hubseg';
          n.innerHTML = '<button aria-pressed="true">Camera</button>'; document.body.append(n);
          const b = n.firstChild; b.focus({focusVisible: true}); return getComputedStyle(b).outlineColor;
            }"""
    )
    assert color == "rgb(255, 169, 77)"


@pytest.mark.parametrize("path", ["/proposals", "/history", "/history/reports/r1", "/collection"])
@pytest.mark.parametrize("width", [320, 360])
def test_a_label_that_hugs_its_words_comes_to_rest(visit: Any, path: str, width: int) -> None:
    page = visit(path, width, 2)
    settled(page)
    count = page.evaluate(
        """() => new Promise(done => { let n = 0, left = 20;
          const m = new MutationObserver(list => { n += list.length; });
          m.observe(document.body, {subtree: true, attributes: true, attributeFilter: ['style']});
          const look = () => { if (--left) requestAnimationFrame(look); else { m.disconnect(); done(n); } };
          look(); })"""
    )
    assert count == 0
    grown = page.evaluate(
        """() => [...document.querySelectorAll('.ui-lbl, summary.fold-btn')].filter(e => e.style.width)
          .map(e => { const held = e.style.width, high = e.offsetHeight; e.style.width = '';
            const free = e.offsetHeight; e.style.width = held; return [e.textContent, held, high, free]; })
          .filter(x => x[2] > x[3] + 1)"""
    )
    assert grown == []


def test_two_buttons_of_a_box_stay_equal_when_words_are_looked_at_again(visit: Any) -> None:
    page = visit("/decks/42", 1280, touch=False)
    page.evaluate("() => MtgBox.openElement('package')")
    settled(page)
    widths = page.evaluate(
        """() => new Promise(done => {
          const seen = () => [...document.querySelectorAll('.mtgbox .acts > :is(button, .btn)')]
            .filter(e => e.offsetWidth).map(e => e.getBoundingClientRect().width);
          const first = seen();
          const more = document.createElement('p');
          more.textContent = 'Review the cards';
          document.body.append(more);
          let left = 6;
          const look = () => { if (--left) requestAnimationFrame(look); else done([first, seen()]); };
          look(); })"""
    )
    assert len(widths[0]) == 2
    assert widths[0] == widths[1]
    assert abs(widths[1][0] - widths[1][1]) < 1


@pytest.mark.parametrize("path", ["/account/details/profile", "/decks/42/settings"])
def test_a_text_box_keeps_clear_of_its_label_on_a_laptop(visit: Any, path: str) -> None:
    gaps = visit(path, 1280, touch=False).evaluate(
        """() => { const B = e => e.getBoundingClientRect();
          return [...document.querySelectorAll('.ui-row.full textarea')].filter(e => e.offsetWidth).map(e =>
            B(e).top - B(e.closest('.ui-row').querySelector(':scope > .help')
              || e.closest('.ui-row').querySelector('label, .lab')).bottom); }"""
    )
    assert gaps
    assert min(gaps) > 8, gaps


def test_small_stacks_on_a_just_unfolded_phone_use_the_whole_width(visit: Any) -> None:
    got = visit("/decks/42?view=stacks", 600, size="s").evaluate(
        """() => { const c = [...document.querySelectorAll('.deckview.stacks .cards')].map(e =>
            e.getBoundingClientRect()).filter(r => r.width);
          const at = [...new Set(c.map(r => Math.round(r.left)))].sort((a, b) => a - b);
          return at.slice(1).map((x, i) => x - at[i] - c[0].width); }"""
    )
    assert got
    assert max(got) < 20, got


@pytest.mark.parametrize(("width", "text"), [(344, 1), (344, 2), (360, 1), (360, 2)])
def test_the_words_of_a_mode_stay_out_of_its_round_button(visit: Any, width: int, text: float) -> None:
    got = visit("/account/assistants/default", width, text).evaluate(
        """() => [...document.querySelectorAll('.mode-pick')].filter(e => e.offsetWidth).map(e => {
          const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), g = document.createRange();
          let t, end = 0;
          while ((t = w.nextNode())) { if (!t.nodeValue.trim()) continue; g.selectNodeContents(t);
            for (const r of g.getClientRects()) if (r.width > 1) end = Math.max(end, r.right); }
          const b = e.parentElement.querySelector('.mode-info > summary').getBoundingClientRect();
          const o = e.parentElement.querySelector('.disc.round').getBoundingClientRect();
          return [b.left - end, b.width, e.closest('.mode-list').getBoundingClientRect().right - o.right,
            o.width - o.height]; })"""
    )
    assert len(got) >= 3
    assert min(x[0] for x in got) >= -0.1, got
    assert min(x[1] for x in got) >= 44, got
    assert min(x[2] for x in got) >= 0, got
    assert max(abs(x[3]) for x in got) < 1, got


@pytest.mark.parametrize("width", [570, 599, 600])
def test_a_large_card_keeps_its_width_when_the_other_stacks_go(visit: Any, width: int) -> None:
    page = visit("/decks/42?view=stacks", width, size="l")
    first = """() => [...document.querySelectorAll('.deckview.stacks .c')]
      .find(e => e.offsetWidth).getBoundingClientRect().width"""
    before = page.evaluate(first)
    page.evaluate(ONE_CATEGORY)
    redrawn(page)
    redrawn(page)
    assert abs(page.evaluate(first) - before) < 0.6


TORN = """() => { const bad = [];
  for (const t of document.querySelectorAll('.deckview.stacks .stackhead .title')) {
    if (!t.getClientRects().length) continue;
    const walk = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) for (const m of n.nodeValue.matchAll(/\\S+/g)) {
      const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
      const lines = new Set([...r.getClientRects()].filter(q => q.width > 0).map(q => Math.round(q.top)));
      if (lines.size > 1) bad.push(m[0]);
    }
  }
  return bad; }"""
NAMES = ["Planeswalkers", "Counterspells", "Enchantments", "Recommendations", "Miscellaneous"]


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("text", [1, 2, 32 / 14])
@pytest.mark.parametrize("touch", [True, False])
def test_a_one_word_heading_of_a_stack_never_breaks(visit: Any, size: str, text: float, touch: bool) -> None:
    widths = (320, 360, 412, 480, 560, 599) if touch else (600, 673, 720, 884, 1068, 1280, 1920)
    page = visit("/decks/42?view=stacks", widths[0], text, touch=touch)
    page.evaluate("(s) => { document.documentElement.dataset.cardSize = s; }", size)
    for names in ([], NAMES):
        page.evaluate(
            """(names) => [...document.querySelectorAll('.deckview.stacks .stackhead .title')]
              .filter(t => t.getClientRects().length).forEach((t, i) => {
                if (names[i]) t.textContent = names[i]; })""",
            names,
        )
        for width in widths:
            resize(page, {"width": width, "height": 800})
            redrawn(page)
            settled(page)
            assert page.evaluate(TORN) == [], (width, names)
            assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0, width
