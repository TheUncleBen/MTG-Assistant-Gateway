# ruff: noqa: E501
from __future__ import annotations

import pytest

from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server

pytest.importorskip("playwright")

CASES = [
    ("/decks/42?view=stacks", "fold-600", 2, "cut-short"),
    ("/collection?view=grid", "fold-673", 1, "cut-short"),
    ("/decks?view=list", "fold-open", 2, "cut-short"),
    ("/history/reports/r1", "app", 2, "chart-cut"),
    ("/history/reports/r1", "fold-open", 2, "chart-cut"),
    ("/history/reports/r1", "phone", 2, "chart-cut"),
    ("/decks/42/package", "phone", 2, "sheet-body"),
    ("/decks/new", "fold-cover", 2, "sheet-body"),
    ("/decks/42/export", "fold-884", 2, "sheet-body"),
    ("/proposals", "phone", 2, "lost-action"),
    ("/history", "app", 2, "lost-action"),
    ("/watchlist", "phone", 1, "lost-action"),
    ("/proposals/PENDING", "laptop", 2, "lost-action"),
    ("/decks/42", "fold-673", 2, "squeezed-text"),
    ("/", "fold-open", 2, "rail-pill"),
    ("/", "phone", 2, "no-grow"),
    ("/", "desktop", 2, "topbar-more"),
    ("/decks/42", "app", 2, "no-grow"),
    ("/decks/42", "phone", 2, "two-line-btn"),
    ("/decks/42", "phone", 2, "tall-chip"),
    ("/search", "phone", 2, "chip-wrap"),
    ("/collection?view=grid", "phone", 2, "seg-width"),
    ("/decks/42", "fold-600", 2, "stranded"),
    ("/decks/42", "fold-600", 2, "off-centre-group"),
    ("/skill", "fold-720", 2, "copy-cut"),
    ("/skill", "fold-720", 2, "squeezed"),
    ("/history/reports/r1", "fold-600", 2, "row-trail"),
    ("/decks/42?view=table", "phone", 2, "column-lost"),
    ("/decks/42", "phone", 1, "target"),
    ("/notifications", "fold-720", 2, "overlap"),
    ("/history/reports/r1", "desktop", 2, "overlap"),
    ("/decks/50", "desktop", 2, "chip-wrap"),
    ("/decks/42/package", "laptop", 2, "chip-wrap"),
    ("/decks/42?view=stacks", "fold-673", 2, "chip-wrap"),
    ("/account", "laptop", 1, "link-blue"),
    ("/app", "laptop", 1, "raw-value"),
    ("/history/reports/r1", "phone", 2, "lone-word"),
    ("/", "phone", 2, "nav-label"),
    ("/", "app", 2, "nav-label"),
    ("/", "fold-cover", 2, "nav-label"),
    ("/", "fold-600", 2, "nav-label"),
    ("/", "laptop", 2, "nav-label"),
    ("/", "app", 2, "bar-overflow"),
    ("/", "fold-600", 2, "bar-overflow"),
    ("/", "app", 2, "no-grow"),
    ("/collection?view=grid", "laptop", 2, "pic-grow"),
    ("/collection?view=grid", "app", 2, "pic-grow"),
    ("/admin/settings", "app", 2, "id-break"),
    ("/install?for=claude", "phone", 1, "id-break"),
    ("/install?for=claude-code", "phone", 2, "mid-word"),
    ("/install?for=codex", "app", 1, "mid-word"),
    ("/decks/42", "app", 2, "mid-word"),
    ("/admin/settings", "phone", 2, "lone-word"),
    ("/decks/42/package", "phone", 2, "lone-word"),
    ("/history/models#mmopen", "phone", 2, "two-line-btn"),
    ("/history/reports/r1#rvcard", "phone", 2, "two-line-btn"),
    ("/admin/settings", "app", 2, "value-cut"),
    ("/history/reports/r1", "fold-600", 2, "two-line-btn"),
    ("/decks/42", "laptop", 1, "cap-in-text"),
    ("/decks/42/settings", "laptop", 1, "save-left"),
    ("/decks/42/settings", "laptop", 1, "ctl-contrast"),
    ("/admin/settings", "laptop", 1, "ctl-contrast"),
]


@pytest.mark.parametrize(("path", "display", "text", "kind"), CASES)
def test_the_pass4_class_is_gone_where_it_was_found(
    server: Server,  # noqa: F811
    path: str,
    display: str,
    text: int,
    kind: str,
) -> None:
    res = _sweep(server, [path], [display], (text,), kinds={kind})
    assert res.errors == [], "\n".join(res.errors)
    assert [f.line() for f in res.findings] == []


ADDCAT = """() => { const a = document.querySelector('.deckview .addcat'), s = document.querySelector('#stats');
  if (!a || !s) return null;
  const r = a.getBoundingClientRect(), q = s.getBoundingClientRect();
  return q.top >= r.bottom - 1 && q.top < r.bottom + 200 ? Math.round(q.top - r.bottom) : 99; }"""


def test_add_category_keeps_its_gap_from_the_deck_stats_panel(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42", "/decks/50"], ["phone", "laptop"], (1, 2), kinds=set(), probe=ADDCAT)
    assert res.errors == []
    gaps = [(p[0], p[1], p[3], p[4]) for p in res.probes]
    assert gaps and all(g[3] is not None for g in gaps), gaps
    assert [g for g in gaps if g[3] < 8] == []


CHART_GAPS = """() => { let m = 1e9;
  document.querySelectorAll('.chart svg').forEach(svg => { for (const sel of ['text.x', 'text.v', 'text.y']) {
    const ts = [...svg.querySelectorAll(sel)].filter(t => t.getAttribute('display') !== 'none').map(t => t.getBoundingClientRect());
    for (const a of ts) for (const b of ts) { if (a === b) continue;
      const vov = a.top < b.bottom && b.top < a.bottom, hov = a.left < b.right && b.left < a.right;
      if (vov && hov) m = -1; else if (vov && a.right <= b.left) m = Math.min(m, b.left - a.right);
      else if (hov && a.bottom <= b.top) m = Math.min(m, b.top - a.bottom); } } });
  return Math.round(m); }"""


def test_chart_labels_keep_eight_pixels_apart(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/history/reports/r1"],
        ["fold-600", "fold-open", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=CHART_GAPS,
    )
    assert res.errors == []
    assert res.probes
    assert [(p[1], p[3], p[4]) for p in res.probes if p[4] < 8] == []


ALERT_ICON = """() => [...document.querySelectorAll('.al-ic')].filter(c => c.getClientRects().length).map(c => {
  const r = c.getBoundingClientRect(), i = c.querySelector('svg').getBoundingClientRect();
  return i.width <= r.width * 0.75 + 0.5 && i.height <= r.height * 0.75 + 0.5; })"""


def test_the_alert_icon_stays_inside_its_circle(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/notifications"], ["fold-720", "laptop"], (1, 2), kinds=set(), probe=ALERT_ICON)
    assert res.errors == []
    assert res.probes and all(p[4] for p in res.probes), res.probes
    assert all(all(p[4]) for p in res.probes), res.probes


GRID_EDGES = """() => [...document.querySelectorAll('ul.collgrid > li.cc')].slice(0, 4).map(li =>
  Math.round(li.querySelector('.nm .name').getBoundingClientRect().left - li.querySelector('.ty').getBoundingClientRect().left))"""


def test_a_collection_tile_lines_up_its_name_with_its_lines(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/collection?view=grid"],
        ["app", "fold-600", "laptop"],
        (1, 2),
        kinds=set(),
        probe=GRID_EDGES,
    )
    assert res.errors == []
    assert res.probes and all(p[4] for p in res.probes)
    assert [(p[1], p[3], p[4]) for p in res.probes if any(abs(d) > 1 for d in p[4])] == []


VIEWER_TITLE = """async () => { window.MtgCardView.open({name: 'Opt', type: 'Instant', mana: '{U}'}, []);
  await new Promise(r => setTimeout(r, 300));
  const v = document.querySelector('.cardview.open');
  return Math.round(v.querySelector('.head h3').getBoundingClientRect().left - v.querySelector('.head').getBoundingClientRect().left); }"""


def test_the_card_viewer_title_starts_at_its_left_edge(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks/42"],
        ["phone", "fold-600", "fold-673", "laptop"],
        (1, 2),
        kinds=set(),
        probe=VIEWER_TITLE,
    )
    assert res.errors == []
    assert res.probes
    assert [(p[1], p[3], p[4]) for p in res.probes if p[4] > 1] == []


NOT_NOW = """() => { const c = document.querySelector('.apply form.guarded .choice');
  return c ? [...c.querySelectorAll('.btn, button')].filter(b => b.getClientRects().length).map(b => b.innerText.trim()) : null; }"""


def test_the_proposal_bar_keeps_not_now_on_a_phone(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/proposals/PENDING"], ["phone", "app", "laptop"], (1,), kinds=set(), probe=NOT_NOW)
    assert res.errors == []
    assert res.probes
    assert [(p[1], p[4]) for p in res.probes if not p[4] or "Not now" not in p[4]] == []


ROW_HEIGHT = """() => { const ctl = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--ctl')) || 44;
  const hs = [...document.querySelectorAll('.ygrp .yrow')].filter(e => e.getClientRects().length).map(e => e.getBoundingClientRect().height);
  const probe = document.createElement('div'); probe.style.height = 'var(--ctl)'; document.body.appendChild(probe);
  const want = probe.getBoundingClientRect().height; probe.remove();
  return hs.length ? Math.round(Math.min(...hs) - want) : null; }"""


def test_a_grouped_list_row_grows_with_the_text_on_every_screen(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/account", "/install"],
        ["fold-open", "phone", "laptop"],
        (2,),
        kinds=set(),
        probe=ROW_HEIGHT,
    )
    assert res.errors == []
    assert res.probes and all(p[4] is not None for p in res.probes), res.probes
    assert [(p[0], p[1], p[4]) for p in res.probes if p[4] < -1] == []


FOLDS = """() => [...document.querySelectorAll('details.csvhelp > summary, details.mm-raw > summary')]
  .map(s => s.className + (s.querySelector(':scope > svg') ? ' +icon' : ''))"""


def test_the_folds_are_the_one_capsule(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/collection?view=list", "/history/models"],
        ["phone", "laptop"],
        (1,),
        kinds=set(),
        probe=FOLDS,
    )
    assert res.errors == []
    seen = [c for p in res.probes for c in (p[4] or [])]
    assert seen, res.probes
    assert [c for c in seen if c != "fold-btn"] == []


EXPORT_FOCUS = """() => { const t = document.querySelector('#export textarea');
  return [document.activeElement === t, getComputedStyle(t).borderTopColor === getComputedStyle(t).borderLeftColor]; }"""


def test_the_export_box_opens_without_ringing_its_text(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42/export"], ["phone", "laptop"], (1,), kinds=set(), probe=EXPORT_FOCUS)
    assert res.errors == []
    assert res.probes and [p for p in res.probes if p[4] != [False, True]] == [], res.probes


GF_SOLO = """() => { const bs = [...document.querySelectorAll('.gf-solo .gf-acts button, .gf-solo .gf-acts .btn')];
  const r = bs.map(b => b.getBoundingClientRect());
  const cells = [...document.querySelectorAll('#gf-hand .gf-c')].map(c => [c.getBoundingClientRect().width,
    c.querySelector('.gf-card').getBoundingClientRect().width,
    (c.querySelector('.ph .nm') || c).getBoundingClientRect().left - c.querySelector('.gf-card').getBoundingClientRect().left]);
  return {n: bs.length, oneLine: r.every(x => Math.abs(x.top - r[0].top) < 2), full: r.every(x => Math.abs(x.width - r[0].width) < 2),
    centred: cells.filter(c => c[0] - c[1] > 2).length, nm: [...new Set(cells.map(c => Math.round(c[2])))]}; }"""


def test_goldfish_buttons_share_a_line_and_cards_fill_their_cells(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server, ["/decks/42/goldfish"], ["phone", "tablet", "laptop"], (1, 2), kinds=set(), probe=GF_SOLO
    )
    assert res.errors == []
    assert res.probes
    for p in res.probes:
        v = p[4]
        assert v["n"] == 2 and (v["oneLine"] or v["full"]), (p[1], p[3], v)
        assert v["centred"] == 0 and len(v["nm"]) == 1, (p[1], p[3], v)


STAT_CTL = """() => [...document.querySelectorAll('#stats .statctl')].map(c => {
  const l = c.querySelector(':scope > .lbl').getBoundingClientRect(), g = c.querySelector('.ui-chips').getBoundingClientRect();
  return [g.top >= l.bottom - 1, !!c.querySelector('.ui-seg [data-set=curve], .ui-seg [data-set=chart]')]; })"""


def test_a_chart_choice_is_the_compact_switch_under_its_label(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42?view=text"], ["phone", "laptop"], (1, 2), kinds=set(), probe=STAT_CTL)
    assert res.errors == []
    assert res.probes and all(p[4] == [[True, True], [True, True]] for p in res.probes), res.probes


STAT_GAP = """() => { const g = document.querySelector('#stats .grid');
  return Math.max(...[...g.children].map(c => { const ks = [...c.children].filter(k => k.getClientRects().length);
    return c.getBoundingClientRect().bottom - Math.max(...ks.map(k => k.getBoundingClientRect().bottom)); })); }"""


def test_deck_stats_columns_end_together(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks/42?view=text"], ["laptop", "desktop"], (1, 2), kinds=set(), probe=STAT_GAP)
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4] > 120] == []


DECK_SETTINGS_ROWS = """() => { const R = e => e.getBoundingClientRect();
  const spare = id => { const row = document.querySelector(id).parentElement;
    const ks = [...row.children].filter(c => c.getClientRects().length && R(c).width > 2);
    return Math.round(R(row).right - Math.max(...ks.map(c => R(c).right))); };
  const f = document.querySelector('#catnew'), i = R(f.querySelector('#newcat')), b = R(f.querySelector('.btn')),
    w = R(f.querySelector('.ds-sw'));
    return [spare('#folder_id'), w.top >= i.bottom - 1 && b.top >= w.bottom - 1]; }"""


def test_deck_settings_rows_fill_and_keep_one_order(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks/42/settings"],
        ["phone", "fold-720", "laptop"],
        (1, 2),
        kinds=set(),
        probe=DECK_SETTINGS_ROWS,
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4] != [0, True]] == []


VIEWER_FLOW = """() => { const R = s => document.querySelector(s).getBoundingClientRect();
  const p = R('.cardview .pane'), t = R('.cardview .cardtext'), pr = R('.cardview .printrow');
  return {beside: t.left > p.right - 1, clear: pr.top >= p.bottom - 1 || pr.left > p.right - 1,
    cols: getComputedStyle(document.querySelector('.cardview .box')).gridTemplateColumns.trim().split(/\\s+/).length}; }"""


def test_the_card_viewer_puts_the_card_text_beside_the_picture_where_it_fits(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks/42#viewer"],
        ["fold-600", "fold-673", "laptop"],
        (1, 2),
        kinds=set(),
        probe=VIEWER_FLOW,
    )
    assert res.errors == []
    got = {(p[1], p[3]): p[4] for p in res.probes}
    assert got[("fold-600", 1)]["beside"] and got[("fold-673", 1)]["beside"], got
    assert all(v["clear"] for v in got.values()), got
    assert got[("laptop", 2)]["cols"] == 2 and got[("laptop", 1)]["cols"] == 2, got


STACK_BAND = """() => { const d = document.querySelector('.deckview.stacks');
  const ks = [...d.children].filter(k => k.getClientRects().length);
  const r = d.getBoundingClientRect();
  return Math.round((r.right - Math.max(...ks.map(k => k.getBoundingClientRect().right))) -
    (Math.min(...ks.map(k => k.getBoundingClientRect().left)) - r.left)); }"""


def test_the_stacks_leave_no_empty_column(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks/42?view=stacks"],
        ["tablet", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=STACK_BAND,
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4] > 2] == []


STACK_STILL = """async () => { const d = document.querySelector('.deckview.stacks'); let n = 0;
  const mo = new MutationObserver(ms => { n += ms.length; }); mo.observe(d, {attributes: true, subtree: true});
  await new Promise(r => setTimeout(r, 1500)); mo.disconnect(); return n; }"""


def test_the_stacks_settle_at_every_text_size(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks/42?view=stacks"],
        ["laptop", "desktop"],
        (1.5, 1.75, 2),
        kinds={"mid-word"},
        probe=STACK_STILL,
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4]] == []
    assert [f.line() for f in res.findings] == []


FOLDER_TILES = """() => [...document.querySelectorAll('ul.folderlist .folder > a')].map(a => Math.round(a.getBoundingClientRect().height))"""


def test_folder_tiles_side_by_side_are_one_height(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/decks"], ["laptop", "desktop"], (1,), kinds=set(), probe=FOLDER_TILES)
    assert res.errors == []
    assert res.probes and all(len(p[4]) >= 2 and len(set(p[4])) == 1 for p in res.probes), res.probes


SHEET_FOOT = """async () => { const sh = document.querySelector('.sp-filters.open'); if (!sh) return null;
  sh.scrollTop = 1e6; await new Promise(r => requestAnimationFrame(r));
  const foot = sh.querySelector('.sp-sheet-foot'), fr = foot.getBoundingClientRect();
  const f = [...sh.querySelectorAll('input,select,button,a,summary,label')].filter(e => e.getClientRects().length && !foot.contains(e));
  return Math.round(fr.top - Math.max(...f.map(e => e.getBoundingClientRect().bottom))); }"""


def test_a_filter_sheet_scrolls_its_last_control_clear_of_its_foot(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/decks#filters", "/search#filters", "/collection?view=grid#filters"],
        ["phone", "app"],
        (1, 2),
        kinds=set(),
        probe=SHEET_FOOT,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3], p[4]) for p in res.probes if p[4] is None or p[4] < 0] == []


RBAR_ORDER = """() => { const b = document.querySelector('.spanel .rbar'); if (!b) return null;
  const vis = e => e && e.getClientRects().length > 0;
  const pos = e => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.left)]; };
  const sort = b.querySelector(':scope > .g.sort'), view = b.querySelector(':scope > .segc, :scope > .g.view');
  const size = b.querySelector(':scope > .g.size, :scope > .g.cardsize');
  const before = (a, c) => { const A = pos(a), C = pos(c); return A[0] < C[0] - 4 || (Math.abs(A[0] - C[0]) <= 4 && A[1] < C[1]); };
  return {viewFirst: !vis(view) || !vis(sort) || before(view, sort), size: vis(size)}; }"""


def test_the_results_bar_keeps_one_order_and_one_place_for_the_card_size(server: Server) -> None:  # noqa: F811
    displays = ["phone", "app", "fold-600", "fold-673", "fold-720", "fold-800", "fold-884", "laptop"]
    res = _sweep(server, ["/decks", "/collection?view=grid"], displays, (1, 2), kinds=set(), probe=RBAR_ORDER)
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3]) for p in res.probes if not p[4]["viewFirst"]] == []
    phones = {p[4]["size"] for p in res.probes if p[1] in ("phone", "app")}
    wide = {p[4]["size"] for p in res.probes if p[1] not in ("phone", "app")}
    assert phones == {False} and wide == {True}, res.probes


NEW_SHEET = """() => { const box = document.querySelector('.mtgbox:not([hidden])'); const body = box.querySelector('.body');
  const kids = [...body.querySelectorAll('form > *, form .nd-fields > *')].filter(e => e.getClientRects().length);
  const last = Math.max(...kids.map(e => e.getBoundingClientRect().bottom));
  const sw = [...box.querySelectorAll('.switch')].filter(e => e.getClientRects().length);
  const gaps = sw.slice(1).map((e, i) => Math.round(e.getBoundingClientRect().top - sw[i].getBoundingClientRect().bottom));
  const ini = box.querySelector('.nd-prev .ini');
  return {band: Math.round(box.querySelector('.acts').getBoundingClientRect().top - last), gaps,
    lines: sw.filter(e => !e.parentElement.matches('.dx-switches') && getComputedStyle(e).borderTopStyle !== 'none').length,
    ini: ini ? ini.textContent : ''}; }"""


def test_new_deck_and_package_sheets_hold_no_empty_band(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server, ["/decks/new", "/decks/new-package"], ["phone", "app"], (1, 2), kinds=set(), probe=NEW_SHEET
    )
    assert res.errors == []
    for p in res.probes:
        v = p[4]
        assert v["band"] < 48 and all(g <= 1 for g in v["gaps"]) and v["lines"] == 0 and v["ini"] != "?", (
            p[0],
            p[1],
            p[3],
            v,
        )


GUIDE_PARTS = """() => { const ps = [...document.querySelectorAll('.gcontents .gpart')];
  const inside = Math.max(...ps.map(p => { const ks = [...p.children].filter(k => k.getClientRects().length);
    return p.getBoundingClientRect().bottom - Math.max(...ks.map(k => k.getBoundingClientRect().bottom)); }));
  const lefts = [...new Set(ps.map(p => Math.round(p.getBoundingClientRect().left)))];
  const g = document.querySelector('.gcontents').getBoundingClientRect();
  const spare = Math.max(...lefts.map(l => g.bottom - Math.max(...ps.filter(p => Math.round(p.getBoundingClientRect().left) === l).map(p => p.getBoundingClientRect().bottom))));
  return [Math.round(inside), Math.round(spare)]; }"""


def test_the_guide_parts_are_their_own_height(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/guide"],
        ["tablet", "fold-open", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=GUIDE_PARTS,
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4][0] > 40 or p[4][1] > 200] == []


REPORT_LINES = """() => { if (!document.querySelector('.rv-page')) return null;
  const R = e => e.getBoundingClientRect(), vis = e => e && e.getClientRects().length > 0;
  const bad = [];
  const rows = (kids) => { const m = new Map(); kids.forEach(k => { const t = Math.round(R(k).top);
    if (!m.has(t)) m.set(t, []); m.get(t).push(k); }); return [...m.values()]; };
  const lines = (box, kids, name, alone) => { const rs = rows(kids); if (rs.length < 2) return;
    const edges = new Set(); rs[0].forEach(k => { edges.add(Math.round(R(k).left)); edges.add(Math.round(R(k).right)); });
    const near = x => [...edges].some(e => Math.abs(e - x) <= 1);
    rs.forEach((r, i) => { if (alone && r.length === 1 && rs.some(o => o.length > 1)) bad.push(name + ' alone on row ' + i);
      r.forEach(k => { if (!near(R(k).left) || !near(R(k).right)) bad.push(name + ' off the columns on row ' + i); }); }); };
  document.querySelectorAll('.rv-page .tiles').forEach(t => lines(t, [...t.children].filter(vis), 'strip ' + t.className, true));
  const w = document.querySelector('.rv-page .rv-w'); if (w) lines(w, [...w.children].filter(vis), 'widgets', false);
  const h2 = document.querySelector('.rv-page .rv-flat h2, .rv-page section h2');
  const box = document.querySelector('.rv-page .ig-sum');
  if (box && vis(box)) { const L = Math.round(R(box).left), Rr = Math.round(R(box).right);
    document.querySelectorAll('.rv-page .ig-info h3, .rv-page .ig-foot').forEach(h => {
      if (vis(h) && Math.abs(Math.round(R(h).left) - L) > 1) bad.push('inset ' + h.textContent.trim().slice(0, 20)); });
    document.querySelectorAll('.rv-page .ig-actions').forEach(a => {
      if (vis(a) && (Math.abs(Math.round(R(a).left) - L) > 1 || Math.abs(Math.round(R(a).right) - Rr) > 1)) bad.push('actions inset'); });
    const f = document.querySelector('.rv-page .ig-foot'), fl = parseFloat(getComputedStyle(f).lineHeight);
    const a = f && f.querySelector('a'); if (a && R(a).height > fl * 2.1 && a.getClientRects().length < 2) bad.push('foot link box ' + Math.round(R(a).height)); }
  document.querySelectorAll('.rv-page .sc-cards .cardlink').forEach(c => {
    if (getComputedStyle(c).backgroundColor === 'rgba(0, 0, 0, 0)') bad.push('outlined pill'); });
  document.querySelectorAll('.rv-page .sc-top').forEach(t => { const n = t.querySelector('.sc-t'), l = t.querySelector('.ui-lbl');
    if (n && l && R(l).top < R(n).bottom - 1) bad.push('label beside ' + n.textContent.slice(0, 16)); });
  return bad.slice(0, 8).join(' | '); }"""


def test_the_report_keeps_one_set_of_columns_and_one_left_edge(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/history/reports/r1"],
        ["app", "fold-600", "fold-800", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=REPORT_LINES,
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4]] == []


LINES_UP = """() => { const R = e => e.getBoundingClientRect(), vis = e => e && e.getClientRects().length > 0, bad = [];
  document.querySelectorAll('ol').forEach(o => { if (!vis(o) || o.children.length < 10) return;
    if (getComputedStyle(o.children[9]).listStyleType === 'none') { const c = getComputedStyle(o.children[9], '::before');
      if (parseFloat(c.width) < 1.3 * parseFloat(c.fontSize)) bad.push('circle ' + c.width + ' for 10. at ' + c.fontSize); return; }
    const pl = parseFloat(getComputedStyle(o).paddingLeft), li = o.children[9], fs = parseFloat(getComputedStyle(li).fontSize);
    if (pl < 1.9 * fs) bad.push('ol padding ' + Math.round(pl) + ' for 10. at ' + fs); });
  document.querySelectorAll('.ygrp .rows > a.yrow').forEach(r => { const l = r.querySelector('.lbl');
    if (!vis(r) || !l || r.querySelector('.val:not(:empty)')) return;
    const d = Math.abs((R(l).top + R(l).bottom) / 2 - (R(r).top + R(r).bottom) / 2);
    if (d > 1.5) bad.push('label off centre ' + Math.round(d) + ' ' + l.textContent.trim().slice(0, 12)); });
  document.querySelectorAll('label.bn-num').forEach(n => { const l = n.firstElementChild, i = n.querySelector('input');
    if (!vis(i) || n.querySelector('.pre:not(:empty)')) return;
    if (R(i).top > R(l).bottom - 1 && Math.abs(R(i).left - R(l).left) > 1.5) bad.push('box in ' + Math.round(R(i).left - R(l).left)); });
  document.querySelectorAll('.cardgrid .pic .ph').forEach(p => { if (vis(p) && p.scrollWidth > p.clientWidth + 1) bad.push('stand-in cut ' + p.textContent.slice(0, 12)); });
  document.querySelectorAll('.bn-rows').forEach(l => { const k = [...l.querySelectorAll('.bn-open')].filter(vis).map(o => {
      const n = o.querySelector('.nm'), p = o.querySelector('.pr'); return p && R(p).top >= R(n).bottom - 1 ? 'under' : 'beside'; });
    if (new Set(k).size > 1) bad.push('binder list mixes ' + k.join(',')); });
  return bad.slice(0, 6).join(' | '); }"""


def test_lists_rows_and_boxes_line_up(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/install?for=chatgpt", "/search", "/binder/settings", "/collection?view=grid", "/binder?show=all"],
        ["app", "tablet", "laptop"],
        (1, 2),
        kinds=set(),
        probe=LINES_UP,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3], p[4]) for p in res.probes if p[4]] == []


CHECK_ALL = """() => { const b = document.querySelector(".pr-table input.all[data-all='*']");
  return b ? (b.getClientRects().length > 0 && b.getBoundingClientRect().width > 0 ? 'shown' : 'hidden') : 'none'; }"""


def test_the_check_every_change_box_is_on_every_screen(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/proposals"],
        ["phone", "app", "fold-600", "tablet", "laptop"],
        (1, 2),
        kinds=set(),
        probe=CHECK_ALL,
    )
    assert res.errors == []
    assert res.probes and {p[4] for p in res.probes} == {"shown"}


UNDERLINES = """() => { const m = new Set(); document.querySelectorAll('main a').forEach(a => {
  if (!a.getClientRects().length || a.closest('nav, .ui-chips, .btn, .tabbar')) return;
  const cs = getComputedStyle(a); if (/underline/.test(cs.textDecorationLine)) m.add(cs.textDecorationColor === cs.color ? 'text' : cs.textDecorationColor); });
  return m.size; }"""


def test_one_page_underlines_its_links_in_one_colour(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/install?for=chatgpt", "/install", "/guide"],
        ["laptop"],
        (1,),
        kinds=set(),
        probe=UNDERLINES,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[4]) for p in res.probes if p[4] > 1] == []


ADMIN_TILES = """() => { const R = e => e.getBoundingClientRect(), vis = e => e && e.getClientRects().length > 0, bad = [];
  document.querySelectorAll('.adm .wdg .lab .t').forEach(t => { if (/\\d \\w/.test(t.textContent)) bad.push('count not glued ' + t.textContent); });
  document.querySelectorAll('.adm .wdg .lbls .lg').forEach(g => { const m = new Map();
    [...g.children].forEach(k => { const y = Math.round(R(k).top); m.set(y, (m.get(y) || 0) + 1); });
    const rows = [...m.values()]; if (rows.length > 1 && new Set(rows).size > 1) bad.push('label rows ' + rows.join('+')); });
  document.querySelectorAll('.adm .ui-widgets > .wdg').forEach(w => { const none = /^0(?![0-9])/.test((w.querySelector('.big') || w).textContent.trim());
    if (vis(w) && !none && !w.querySelector('.go a, .go button')) bad.push('no button ' + w.querySelector('.lab').textContent.trim()); });
  const sparks = [...document.querySelectorAll('.adm .ui-widgets .spark')].filter(vis);
  sparks.forEach(s => { [...s.children].forEach((b, i) => { if (/height:\\s*0%/.test(b.getAttribute('style')) && Math.abs(R(b).height - 2) > 0.5) bad.push('zero bar not a dash'); }); });
  const byRow = new Map(); sparks.forEach(s => { const w = s.closest('.wdg'), g = w.querySelector('.go');
    const y = Math.round(R(w).top) + ':' + (g ? Math.round(R(g).height) : 0);
    if (!byRow.has(y)) byRow.set(y, new Set()); byRow.get(y).add(Math.round(R(s).bottom)); });
  byRow.forEach(v => { if (v.size > 1) bad.push('spark baselines ' + [...v].join('/')); });
  return bad.slice(0, 6).join(' | '); }"""


def test_admin_tiles_keep_their_counts_rows_and_baselines(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/admin", "/admin/metrics"],
        ["app", "fold-884", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=ADMIN_TILES,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3], p[4]) for p in res.probes if p[4]] == []


SETTINGS_ROWS = """() => { const R = e => e.getBoundingClientRect(), vis = e => e && e.getClientRects().length > 0, bad = [];
  document.querySelectorAll('.set-row').forEach(r => { if (!vis(r)) return;
    const name = r.querySelector('.set-label'), b = r.querySelector('.set-badge');
    if (b && name && R(b).top < R(name).bottom - 1) bad.push('badge beside ' + r.id);
    const tr = r.querySelector('.set-sw .track'); if (tr && getComputedStyle(tr).outlineStyle !== 'none') bad.push('ring ' + r.id);
    const rg = r.querySelector('.range'); if (rg && /\\d{4}/.test(rg.textContent)) bad.push('no comma ' + rg.textContent);
    const sw = r.querySelector('.set-sw input'), src = r.querySelector('.set-src');
    if (sw && src && /until it restarts/.test(src.textContent) && !/Saved as|Default: O/.test(src.textContent)) bad.push('state vs words ' + r.id);
    const t = r.querySelector('.set-text'), c = r.querySelector('.set-ctl > .ui-unit');
    if (c && Math.abs(R(t).top - R(c).top) < 4 && R(t).width < 0.65 * R(r).width) bad.push('name squeezed ' + r.id + ' ' + Math.round(100 * R(t).width / R(r).width) + '%'); });
  return bad.slice(0, 6).join(' | '); }"""


def test_settings_rows_say_their_state_and_give_the_name_the_room(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server, ["/admin/settings"], ["app", "fold-720", "laptop"], (1, 2), kinds=set(), probe=SETTINGS_ROWS
    )
    assert res.errors == []
    assert res.probes and [(p[1], p[3], p[4]) for p in res.probes if p[4]] == []


BINDER_LOOK = """() => { const R = e => e.getBoundingClientRect(), vis = e => e && e.getClientRects().length > 0, bad = [];
  const acts = document.querySelector('.collection .ui-head .acts');
  if (acts) { const add = [...acts.children].find(k => /Add cards/.test(k.textContent)), more = acts.querySelector('details.colmore');
    if (vis(add) && vis(more)) { const a = R(add), m = R(more); if (m.top < a.top - 2 || (Math.abs(m.top - a.top) <= 2 && m.left < a.left)) bad.push('More before Add cards'); } }
  document.querySelectorAll('.hubseg a .cn').forEach(c => { if (!vis(c)) return;
    const a = c.closest('a'), bg = getComputedStyle(c).backgroundColor, under = getComputedStyle(a).backgroundColor,
      track = getComputedStyle(a.parentElement).backgroundColor;
    if (bg === (under !== 'rgba(0, 0, 0, 0)' ? under : track)) bad.push('count pill melts into ' + a.textContent.trim()); });
  const h = document.getElementById('cs-hint'); if (h) { const t = h.innerText; if (/right-click/.test(t) && /press and hold/.test(t)) bad.push('hint says both'); }
  return bad.join(' | '); }"""


def test_the_binder_has_one_order_one_count_look_and_one_hint(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/collection?view=grid", "/binder?show=all", "/cards?q=sol"],
        ["phone", "app", "fold-600", "laptop"],
        (1,),
        kinds=set(),
        probe=BINDER_LOOK,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[4]) for p in res.probes if p[4]] == []


SECTION_B = """() => { const vis = e => e && e.getClientRects().length > 0, bad = [];
  const list = document.querySelector('ul.colllist');
  if (list) { const head = [...list.querySelectorAll('.th [role=columnheader]')].find(h => /Price/.test(h.textContent));
    const cells = [...list.querySelectorAll('.tr.row .prc')].filter(vis);
    if (vis(head) && cells.length && cells.every(c => !c.textContent.trim())) bad.push('Price header over empty cells'); }
  const g = document.querySelector('.glance-lbl'); if (vis(g)) { const sp = g.querySelector(':scope > span');
    const lines = Math.round(sp.getBoundingClientRect().height / parseFloat(getComputedStyle(sp).lineHeight));
    const ic = g.querySelector(':scope > svg.i:first-child'); if (lines > 2 && vis(ic)) bad.push('bar text ' + lines + ' lines beside its icon'); }
  return bad.join(' | '); }"""


def test_the_collection_drops_an_empty_price_column_and_gives_its_bar_the_room(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/collection?view=list", "/collection?view=grid"],
        ["phone", "app", "laptop", "desktop"],
        (1, 2),
        kinds=set(),
        probe=SECTION_B,
    )
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3], p[4]) for p in res.probes if p[4]] == []


BODY_ADD = """() => new Promise(res => { const seen = [];
  const mo = new MutationObserver(ms => ms.forEach(m => { const t = m.target;
    if (t.matches && t.matches('h1, h2, h3, .tabbar .nb, .tabbar .n')) seen.push(t.tagName.toLowerCase() + '.' + t.className); }));
  mo.observe(document.body, { attributes: true, subtree: true, attributeFilter: ['style'] });
  const d = document.createElement('div'); d.className = 'menu ctxmenu';
  const b = document.createElement('button'); b.type = 'button'; b.textContent = 'An item'; d.appendChild(b);
  document.body.appendChild(d);
  requestAnimationFrame(() => requestAnimationFrame(() => { mo.disconnect(); d.remove(); res(seen.join(' | ')); })); })"""


def test_a_menu_put_on_the_page_does_not_fit_the_page_under_it_again(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/", "/decks/42"], ["app", "laptop"], (1, 2), kinds=set(), probe=BODY_ADD)
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[3], p[4]) for p in res.probes if p[4]] == []


FOLD = """() => { const f = document.querySelector('.description .ui-fold'), b = document.querySelector('.description .ui-fold-more');
  if (!f || !b) return 'no fold';
  const bad = [];
  if (!f.classList.contains('folded') || b.hidden) bad.push('a long description not folded');
  const shut = f.getBoundingClientRect().height;
  b.click();
  if (f.classList.contains('folded') || b.textContent !== 'Show less' || f.scrollHeight > f.clientHeight + 1) bad.push('Show more left it cut');
  if (!(f.getBoundingClientRect().height > shut)) bad.push('opened no taller');
  if (!f.textContent.includes('the last line of it')) bad.push('not the whole text');
  return bad.join(' | '); }"""


def test_a_long_deck_description_shows_whole_under_show_more(server: Server) -> None:  # noqa: F811
    para = "Countless historic figures have passed through these halls; bring them under your command. "
    was = server.ark.decks[42]["description"]
    server.ark.decks[42]["description"] = "\n\n".join([para * 3] * 6 + ["And the last line of it."])
    try:
        res = _sweep(server, ["/decks/42"], ["phone", "laptop"], (1, 2), kinds=set(), probe=FOLD)
    finally:
        server.ark.decks[42]["description"] = was
    assert res.errors == []
    assert res.probes and [(p[0], p[1], p[4]) for p in res.probes if p[4]] == []
