"""The 0.7.48 loop pass 2's classes (tests/issue_rules.py IR-47 to IR-49, and the pass-1 rules
the review widened), each on the page, screen and text size where the pass-2 review saw it, so none
can come back unseen: a control alone on its line (Q1); the deck toolbar's hole on a laptop (Q2);
one list drawn two ways (Q3); a table column folded away with nothing standing in for it (Q4); the
proposal's pinned answer over a third of its panel (Q5); a button's words on two lines or lines of
uneven buttons (Q6); a copy box cut short, a switch row squeezed, the odds table's columns pushed
out of view (Q7). The whole matrix (tests/test_ui_matrix_browser.py) runs the same checks on every
page; these name the places the review found, at the text sizes between 100% and 200% too."""

# ruff: noqa: E501 - the probes are scripts the browser runs, kept one statement a line

from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server

pytest.importorskip("playwright")


# (page, screen, text size, the kind that finds it)
CASES = [
    # Q1 (IR-34, widened): a control alone on its line, the 20em measured at 100% text
    ("/", "app", 2, "stranded"),  # Home's All decks under My decks
    ("/", "phone", 2, "stranded"),
    ("/notifications", "app", 2, "stranded"),  # Alerts' Settings under the title
    ("/notifications", "fold-600", 2, "stranded"),
    ("/decks/42/goldfish", "app", 1, "stranded"),  # Card size alone at its line's start
    ("/decks/42/goldfish", "fold-600", 1, "stranded"),
    ("/decks/42/goldfish", "app", 2, "stranded"),  # ... and Hide the guide
    ("/history/models", "fold-720", 2, "stranded"),  # the Card name filter at 80% of its line
    ("/precons", "fold-673", 2, "stranded"),  # the switches alone at the right of their line
    ("/watchlist", "fold-884", 1, "stranded"),  # Any finish under the sort box
    # Q2 (IR-47): the deck toolbar's first row ends at 60% with the filter alone on the next
    ("/decks/42", "laptop", 1, "row-hole"),
    ("/decks/42?view=grid", "laptop", 1, "row-hole"),
    ("/decks/42?view=table", "desktop", 1, "row-hole"),
    ("/decks/42?view=stacks", "desktop", 1, "row-hole"),
    ("/decks/42?view=scroll", "laptop", 1, "row-hole"),
    # Q3 (IR-49): rows of one group set in two ways; counts trailing in some rows only
    ("/account", "app", 2, "row-mixed"),
    ("/account", "tablet", 2, "row-mixed"),
    ("/account/details", "fold-800", 2, "row-mixed"),
    ("/binder", "app", 2, "row-mixed"),
    ("/collection/lists", "app", 2, "row-mixed"),
    # Q4 (IR-48): Admin tables' columns folded away with nothing standing in for them
    ("/admin/metrics", "fold-600", 1, "column-lost"),
    ("/admin/users", "fold-600", 1, "column-lost"),
    ("/admin/models", "fold-600", 1, "column-lost"),
    ("/admin/metrics", "fold-884", 2, "column-lost"),
    ("/admin/users", "fold-open", 2, "column-lost"),
    ("/admin/models", "fold-open", 2, "column-lost"),
    # Q5 (IR-41, one third): the proposal's pinned answer at the text sizes between 100% and 200%
    ("/proposals/PENDING", "laptop", 1.25, "pinned-box"),
    ("/proposals/PENDING", "desktop", 1.75, "pinned-box"),
    # Q6 (IR-42): words on two lines though the button fits whole; lines of uneven buttons
    ("/history/reports/r1", "phone", 1, "two-line-btn"),
    ("/history/reports/r1", "fold-cover", 1, "two-line-btn"),
    ("/decks/42?view=stacks", "fold-600", 2, "two-line-btn"),
    ("/decks/42?view=stacks", "fold-884", 2, "two-line-btn"),
    ("/history/reports/r1", "fold-673", 2, "uneven-lines"),
    ("/history/reports/r1", "fold-720", 2, "uneven-lines"),
    # Q7 (IR-39, widened): the Description box cut mid-sentence
    ("/install?for=chatgpt", "phone", 1, "copy-cut"),
    ("/install?for=chatgpt", "fold-673", 2, "copy-cut"),
]


@pytest.mark.parametrize(("path", "display", "text", "kind"), CASES)
def test_the_pass2_class_is_gone_where_it_was_found(
    server: Server,  # noqa: F811
    path: str,
    display: str,
    text: float,
    kind: str,
) -> None:
    res = _sweep(server, [path], [display], (text,), kinds={kind})
    assert res.errors == [], "\n".join(res.errors)
    assert [f.line() for f in res.findings] == []


# Q1.4: Precons at Fold 673 and 200%: the view and size switches share their line with another
# piece of the results bar or fill it (before: alone at the right of line 2, its left 45% empty)
SWITCH_LINE = """() => { const b = document.querySelector('.rbar'); if (!b) return 'no bar';
  const kids = [...b.children].filter(k => k.getClientRects().length && k.getBoundingClientRect().height > 2);
  const sw = b.querySelector(':scope > .segc.view'); if (!sw) return 'no switch';
  const r = sw.getBoundingClientRect(), br = b.getBoundingClientRect();
  const line = kids.filter(k => { const q = k.getBoundingClientRect();
    return Math.min(q.bottom, r.bottom) - Math.max(q.top, r.top) > Math.min(q.height, r.height) * .5; });
  const L = Math.min(...line.map(k => k.getBoundingClientRect().left)), R = Math.max(...line.map(k => k.getBoundingClientRect().right));
  const others = line.filter(k => k !== sw && !k.matches('.size, .cardsize'));
  return others.length || R - L >= br.width * .9 ? 'ok' : Math.round((1 - (R - L) / br.width) * 100) + '% of the line empty'; }"""


def test_the_results_bars_switches_never_sit_alone_on_a_part_filled_line(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/precons"], ["fold-673"], (2,), kinds=set(), probe=SWITCH_LINE)
    assert res.errors == []
    assert [p[4] for p in res.probes] == ["ok"]


# Q1.5: Watchlist tools at Fold 884, 100%: no control floats between two lines (before: "Any
# finish" under the sort box at the row's end, Search, Watch a card and Select half a line down)
FLOAT = """() => { const t = document.querySelector('.ui-tools.w-top'); if (!t) return 'no tools';
  const cs = [...t.querySelectorAll('input[type=search], .btn, button, .msel-btn')].filter(k =>
    k.getClientRects().length && k.getBoundingClientRect().height > 10 && !k.closest('.menu, [hidden]'));
  const bad = [];
  cs.forEach((a, i) => cs.slice(i + 1).forEach(b => { const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    const ov = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
    if (ov > 0 && Math.abs(p.top - q.top) > 6 && Math.abs(p.bottom - q.bottom) > 6)
      bad.push((a.textContent || a.placeholder || '').trim().slice(0, 14) + ' / ' + (b.textContent || b.placeholder || '').trim().slice(0, 14)); }));
  return bad; }"""


def test_no_watchlist_tool_floats_between_two_lines(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/watchlist"], ["fold-884"], (1,), kinds=set(), probe=FLOAT)
    assert res.errors == []
    assert [p[4] for p in res.probes] == [[]]


# Q2: at 1280 and 1920 px, in each of the five views, the toolbar's boxes sit on one row under the
# add row, and View as, Group by and Sort by start at the same places in every view
TOOLBAR = """() => { const v = document.querySelector('.toolbar .views'); if (!v) return null;
  const ks = [...v.children].filter(k => k.getBoundingClientRect().width > 0);
  const tops = new Set(ks.map(k => Math.round(k.getBoundingClientRect().top)));
  const sel = ks.filter(k => !k.matches('.filter, .cardsize'));
  return {rows: tops.size, lefts: sel.map(k => Math.round(k.getBoundingClientRect().left)),
    widths: sel.map(k => Math.round(k.getBoundingClientRect().width)),
    end: Math.round(Math.max(...ks.map(k => k.getBoundingClientRect().right))), room: Math.round(v.getBoundingClientRect().right)}; }"""
VIEWS = [
    "/decks/42",
    "/decks/42?view=table",
    "/decks/42?view=grid",
    "/decks/42?view=stacks",
    "/decks/42?view=scroll",
]


def test_the_deck_toolbar_is_one_row_with_the_selects_in_place_in_every_view(server: Server) -> None:  # noqa: F811
    res = _sweep(server, VIEWS, ["laptop", "desktop"], (1,), kinds=set(), probe=TOOLBAR)
    assert res.errors == []
    by: dict[str, list] = {}
    for path, disp, _theme, _text, ans in res.probes:
        assert ans and ans["rows"] == 1, (path, disp, ans)
        assert abs(ans["end"] - ans["room"]) <= 1, (path, disp, ans)  # the row runs to its end
        by.setdefault(disp, []).append((ans["lefts"], ans["widths"]))
    for disp, got in by.items():
        assert all(g == got[0] for g in got), (disp, got)


# Q3: Binder at 412 px and 200%: every count trails its label, on the label's line
COUNTS = """() => [...document.querySelectorAll('.ygrp .rows > .yrow')].filter(r => r.getBoundingClientRect().height > 0)
  .map(r => { const row = r.matches('details') ? r.querySelector(':scope > summary') : r;
    const v = row.querySelector(':scope > .val'), l = row.querySelector(':scope > .lbl');
    if (!v || !l || !/^\\d[\\d,]*$/.test(v.textContent.trim())) return null;
    return v.getBoundingClientRect().top < l.getBoundingClientRect().bottom - 2 ? null : l.textContent.trim().slice(0, 30); })
  .filter(Boolean)"""


def test_every_count_in_the_binder_trails_its_label_at_large_text(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/binder", "/collection/lists"], ["app", "phone"], (2,), kinds=set(), probe=COUNTS)
    assert res.errors == []
    assert [p for p in res.probes if p[4]] == []


# Q5: at 1280 x 800 and 125% text, the panel at its top: "What will change" and its first change
# are drawn whole above the pinned buttons once they open (the click guard's "Locked for a moment"
# line goes at the first move of the mouse); while it shows, the heading is still above them.
# (Since loop pass 4 the summary reads "1 added", "1 removed" (owner's answer Q16), a fourth pill
# that takes a second line, and Undo's line opens the pinned box (A31): the locked line then covers
# the first change's last 17 px for that moment. FIX-LOG deviation 56.)
ABOVE = """() => { const d = document.querySelector('.ui-split.with-panel .ui-drawer'); if (!d) return 'no panel';
  d.scrollTop = 0;
  const hint = d.querySelector('.apply .guard-hint');
  const h0 = [...d.querySelectorAll('h2, h3, .ui-section')].find(e => /What will change/.test(e.textContent));
  const p0 = d.querySelector('.apply .choice');
  if (hint && !hint.hidden && h0 && p0 && h0.getBoundingClientRect().bottom > p0.getBoundingClientRect().top + 1)
    return ['locked: ' + h0.textContent.trim().slice(0, 30)];
  if (hint) hint.hidden = true;  // the buttons open (clickguard.js hides the line)
  // the pinned part: the buttons, or (before pass 2) the whole answer block around them
  const pin = [d.querySelector('.apply .choice'), d.querySelector('.apply')].find(e => e && getComputedStyle(e).position === 'sticky');
  if (!pin) return [];
  const pr = pin.getBoundingClientRect();
  const h = [...d.querySelectorAll('h2, h3, .ui-section')].find(e => /What will change/.test(e.textContent));
  const li = d.querySelector('ul.changes > li');
  if (!h || !li) return 'no change list';
  const bad = [h, li].filter(e => { const r = e.getBoundingClientRect(); return !pin.contains(e) && r.bottom > pr.top + 1; });
  return bad.map(e => e.textContent.trim().slice(0, 30)); }"""


def test_the_answer_buttons_leave_the_change_list_in_view_at_125_percent(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/proposals/PENDING"], ["laptop"], (1.25,), kinds=set(), probe=ABOVE)
    assert res.errors == []
    assert [p[4] for p in res.probes] == [[]]


# Q5: at 100% text the buttons stay pinned to the panel's foot on a laptop and a desktop
PINNED = """() => { const c = document.querySelector('.ui-split.with-panel .ui-drawer .apply .choice');
  return c ? getComputedStyle(c).position : 'none'; }"""


def test_the_answer_buttons_stay_pinned_at_100_percent(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/proposals/PENDING"], ["laptop", "desktop"], (1,), kinds=set(), probe=PINNED)
    assert res.errors == []
    assert [p[4] for p in res.probes] == ["sticky", "sticky"]


# Q6: the report's buttons at 673 and 720 px, 200%: lines of equal counts (the last may hold fewer)
# and equal widths within a line
REPORT_BTNS = """() => { const row = document.querySelector('.rv-page .rv-acts');
  const ks = [...row.children].filter(k => k.getBoundingClientRect().width > 2 && k.getBoundingClientRect().height > 2);
  const lines = [];
  for (const k of ks) { const r = k.getBoundingClientRect(); const ln = lines.find(l => Math.abs(l.t - r.top) < r.height / 2);
    if (ln) ln.w.push(Math.round(r.width)); else lines.push({t: r.top, w: [Math.round(r.width)]}); }
  return {counts: lines.map(l => l.w.length), widths: lines.map(l => l.w),
    tall: ks.map(k => Math.round(k.getBoundingClientRect().height))}; }"""


def test_the_reports_buttons_are_even_lines_of_whole_words(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/history/reports/r1"],
        ["phone", "fold-673", "fold-720"],
        (1, 2),
        kinds=set(),
        probe=REPORT_BTNS,
    )
    assert res.errors == []
    got = {(p[1], p[3]): p[4] for p in res.probes}
    for disp in ("fold-673", "fold-720"):
        ans = got[(disp, 2)]
        counts, widths = ans["counts"], ans["widths"]
        assert all(c == counts[0] for c in counts[:-1]) and counts[-1] <= counts[0], (disp, ans)
        for w in widths:
            assert max(w) - min(w) <= 2 or len(w) == 1, (disp, ans)
    tall = got[("phone", 1)]["tall"]
    assert len(set(tall)) == 1, tall  # all six one line: the same height


# Q7: the Description box shows its last word at 360 px; deck settings' Private text takes at least
# half the row at 834 px and 200%; the odds table's Odds header stays inside its box
# (the box is preformatted text since loop pass 4, A21: all of it showing, no textarea to scroll)
DESC = """() => { const t = document.getElementById('gpt-desc');
  if (!t) return 'no box'; const v = (t.value !== undefined ? t.value : t.textContent).trim();
  return t.scrollHeight <= t.clientHeight + 2 && v.endsWith('gateway.') ? '' : 'cut'; }"""


def test_the_chatgpt_description_box_shows_its_whole_value(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/install?for=chatgpt"], ["phone"], (1,), kinds=set(), probe=DESC)
    assert res.errors == []
    assert [p[4] for p in res.probes] == [""]


SWITCH_ROW = """() => { const i = document.getElementById('private'); const row = i.closest('.ui-row');
  const lab = row.querySelector('.lab'), rr = row.getBoundingClientRect(), sw = i.closest('.switch').getBoundingClientRect();
  const help = row.querySelector('.help');
  const textW = Math.max(lab.getBoundingClientRect().width, help ? help.getBoundingClientRect().width : 0);
  return {half: textW >= rr.width / 2, end: Math.abs(sw.right - rr.right) <= 2}; }"""


def test_a_switch_row_gives_its_words_the_room_and_ends_with_the_switch(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42/settings"], ["tablet"], (2,), kinds=set(), probe=SWITCH_ROW)
    assert res.errors == []
    assert [p[4] for p in res.probes] == [{"half": True, "end": True}]


ODDS = """() => { const t = document.querySelector('.odds .oddstable'); if (!t) return 'no table';
  const box = t.closest('.qtyscroll').getBoundingClientRect(), th = t.querySelector('th:last-child').getBoundingClientRect();
  return th.right <= box.right + 1 && th.left >= box.left - 1 ? '' : 'Odds out of view'; }"""


def test_the_odds_tables_columns_stay_in_view(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/50"], ["app", "laptop"], (1, 2), kinds=set(), probe=ODDS)
    assert res.errors == []
    got = {(p[1], p[3]): p[4] for p in res.probes}
    assert (got[("app", 1)], got[("laptop", 2)]) == ("", "")


def test_the_matrix_draws_the_text_sizes_between_100_and_200_percent() -> None:
    """The checks run at 125%, 150% and 175% too (the answer box failed only between the two sizes
    the matrix drew): the text is scaled by the size given, and the shot's name says it."""
    assert M.pct(1.25) == 125 and M.pct(2) == 200
    assert "(f) =>" in M.TEXT_SCALE
    assert "/decks/42?view=stacks" in M.pages("p") and "/decks/42?view=scroll" in M.pages("p")
