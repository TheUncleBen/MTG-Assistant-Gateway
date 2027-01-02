from __future__ import annotations

import pytest

from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import quiet, redrawn, still

ROWS = """(sel) => {
  const n = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length)
    .sort((a, b) => b.children.length - a.children.length)[0];
  const home = n.getBoundingClientRect(), k = [...n.children].filter((e) => e.getClientRects().length)
    .map((e) => e.getBoundingClientRect());
  const row = k.filter((q) => Math.abs(q.top - k[0].top) < 3).sort((a, b) => a.left - b.left);
  return {n: row.length, left: row[0].left - home.left, gaps: row.slice(1).map((q, i) =>
    q.left - row[i].right)};
}"""
OWNER = """([own, name, alone]) => {
  const all = [...document.querySelectorAll('.deck')], d = all[0];
  if (alone) all.slice(1).forEach((x) => x.remove());
  const s = d.querySelector('.sub');
  s.innerHTML = 'by <span class="brk"></span><span class="gap"> </span><time class="ui-when">Oct 3</time>';
  s.querySelector('.brk').innerHTML = own.slice(0, -1) + '<span class="tail">' + own.slice(-1)
    + '<span class="hang">\\u00a0\\u00b7</span></span>';
  d.querySelector('.name').textContent = name;
}"""
LINES = """(sel) => {
  const e = document.querySelector(sel), w = document.createTreeWalker(e, 4), r = document.createRange(),
    out = [];
  let t;
  while ((t = w.nextNode())) for (let i = 0; i < t.length; i++) {
    r.setStart(t, i); r.setEnd(t, i + 1);
    const b = r.getClientRects()[0];
    if (!b || !b.width) continue;
    const y = (b.top + b.bottom) / 2, l = out[out.length - 1];
    if (l && Math.abs(l[0] - y) < 6) l[1] += t.data[i]; else out.push([y, t.data[i]]);
  }
  return out.map((l) => l[1].replace(/\\u00a0/g, ' ').trim());
}"""
DOTS = """([tile, text]) => [...document.querySelectorAll(tile)].filter((t) =>
  t.getClientRects().length).map((t) => {
  const k = t.querySelector('.kebab').getBoundingClientRect(), mid = (k.top + k.bottom) / 2;
  const words = [...t.querySelectorAll(text)].filter((e) => e.getClientRects().length)
    .map((e) => e.getBoundingClientRect());
  return {name: t.textContent.trim().slice(0, 30), mid, right: t.getBoundingClientRect().right - k.right,
    top: Math.min(...words.map((q) => q.top)), end: Math.max(...words.map((q) => q.bottom))};
})"""


@pytest.mark.parametrize(
    "path,sel",
    [
        ("/decks/45?view=grid", ".deckview.grid .cards"),
        ("/cards?q=s", ".cardgrid"),
        ("/collection?view=grid", ".cardgrid"),
    ],
)
@pytest.mark.parametrize("width,mode", [(600, None), (720, None), (884, "browser")])
def test_cards_of_a_row_stand_together_at_the_left(
    go,  # noqa: F811
    path: str,
    sel: str,
    width: int,
    mode: str | None,
) -> None:
    page = go(path, width)
    _scale(page, mode)
    got = page.evaluate(ROWS, sel)
    assert got["n"] > 1 and abs(got["left"]) <= 1, got
    assert max(got["gaps"]) <= 18, got


@pytest.mark.parametrize("width,mode", [(599, None), (600, None), (884, "browser")])
def test_stacks_start_at_the_left_edge_of_their_column(go, width: int, mode: str | None) -> None:  # noqa: F811
    page = go("/decks/45?view=stacks", width)
    _scale(page, mode)
    got = page.evaluate(
        """() => { const v = document.querySelector('.deckview.stacks').getBoundingClientRect();
          return [...document.querySelectorAll('.deckview.stacks > .stack')].map((e) =>
            e.getBoundingClientRect().left - v.left); }"""
    )
    assert min(got) == pytest.approx(0, abs=1) and max(got) > 100, got
    wide = page.evaluate(
        """() => { const v = document.querySelector('.deckview.stacks'),
          b = v.querySelector(':scope > .whole-span');
          return b ? [b.getBoundingClientRect().width, v.getBoundingClientRect().width] : null; }"""
    )
    assert wide is None or wide[0] == pytest.approx(wide[1], abs=1), wide


@pytest.mark.parametrize("width", [600, 884])
def test_the_dots_of_a_stacked_deck_tile_stand_beside_its_text(go, width: int) -> None:  # noqa: F811
    page = go("/users/alice", width)
    _scale(page, "browser")
    got = page.evaluate(DOTS, ["ul.decklist.grid .deck", ".info .text"])
    assert len(got) > 2
    assert [d for d in got if not d["top"] <= d["mid"] <= d["end"]] == []


def test_the_dots_of_a_folder_leave_its_name_the_whole_width(go) -> None:  # noqa: F811
    page = go("/decks", 360)
    _scale(page, "browser")
    got = page.evaluate(
        """() => [...document.querySelectorAll('.folderlist .folder')].map((f) => {
          const k = f.querySelector('.kebab').getBoundingClientRect(),
            s = f.querySelector('.ic').getBoundingClientRect();
          const n = f.querySelector('.name').getBoundingClientRect(), a = f.getBoundingClientRect();
          return {mid: (k.top + k.bottom) / 2 - (s.top + s.bottom) / 2, name: n.width / a.width,
            low: n.bottom - k.top}; })"""
    )
    assert len(got) == 2
    for f in got:
        assert abs(f["mid"]) <= 3 and f["name"] > 0.8, got
    lines = page.evaluate(LINES, ".folderlist .folder .name")
    assert len(lines[-1]) > 1, lines


def test_the_dots_of_a_list_row_stand_beside_the_text_not_the_tags(go) -> None:  # noqa: F811
    page = go("/decks?view=list", 360)
    got = page.evaluate(
        """() => [...document.querySelectorAll('ul.decklist.list .deck')].map((d) => {
          const at = (q) => d.querySelector(q).getBoundingClientRect(), k = at('.kebab'), i = at('.info'),
            t = at('.tags');
          const p = at('.thumb'), top = Math.min(p.top, i.top), end = Math.max(p.bottom, i.bottom),
            r = d.getBoundingClientRect();
          return {off: (k.top + k.bottom) / 2 - (top + end) / 2, tags: t.top - i.bottom, high: t.height,
            room: r.right - t.right}; }).filter((d) => d.high && d.tags > -2)"""
    )
    assert len(got) >= 2, got
    for d in got:
        assert abs(d["off"]) <= 2 and 0 < d["room"] < 16, got


CARDS = """() => [...document.querySelectorAll('.cardgrid > .cc')].map((c) => {
  const at = (e) => e.getBoundingClientRect(), k = at(c.querySelector('.kebab')),
    mid = (k.top + k.bottom) / 2;
  const lines = [...c.querySelectorAll('.nm > span:first-child, .nm > .mana, .ty')].filter((e) =>
    at(e).height > 1);
  const r = document.createRange();
  const rows = (e) => { r.selectNodeContents(e); return new Set([...r.getClientRects()].filter((q) =>
    q.width > 1)
    .map((q) => Math.round((q.top + q.bottom) / 2 / 6))).size; };
  const n = c.querySelector('.nm > span:first-child'), was = rows(n), old = n.style.cssText;
  return {name: n.textContent, high: Math.round(k.top - at(n).top), mid,
    beside: lines.some((e) => mid >= at(e).top - 2 && mid <= at(e).bottom + 2), lines: was,
    on: c.querySelector('.nm').classList.contains('wide-word'), type:
      c.querySelector('.ty').textContent.trim()};
})"""


@pytest.mark.parametrize("width", [600, 720, 800])
def test_the_dots_of_a_card_tile_never_take_a_line_of_their_own_where_one_has_room(go, width: int) -> None:  # noqa: F811
    page = go("/cards?q=s", width)
    _scale(page, "browser")
    got = page.evaluate(CARDS)
    short = [c for c in got if c["type"] in ("Sorcery", "Instant", "Artifact")]
    assert short, got
    assert [c for c in short if not c["beside"]] == []


@pytest.mark.parametrize("width", [600, 1280])
def test_a_card_tile_looks_the_same_whatever_stands_beside_it(go, width: int) -> None:  # noqa: F811
    page = go("/cards?q=s", width)
    _scale(page, "browser")
    with_others: dict[str, list] = {}
    for c in page.evaluate(CARDS):
        with_others.setdefault(c["name"], []).append((c["on"], c["high"]))
    alone = {}
    for name in list(with_others)[:5]:
        page = go("/cards?q=s", width)
        page.evaluate(
            """(name) => { const g = document.querySelector('.cardgrid');
              [...g.children].forEach((c) => {
                if (c.querySelector('.nm > span').textContent !== name) c.remove(); }); }""",
            name,
        )
        _scale(page, "browser")
        alone[name] = [(c["on"], c["high"]) for c in page.evaluate(CARDS)]
    assert {n: with_others[n] for n in alone} == alone


@pytest.mark.parametrize("width", [600, 1024, 1280])
def test_a_card_name_that_fits_one_line_keeps_it_beside_nothing(go, width: int) -> None:  # noqa: F811
    page = go("/cards?q=s", width)
    page.evaluate(
        "() => document.querySelectorAll('.cardgrid .nm > span:first-child')"
        ".forEach((s) => { s.textContent = 'Sol Talisman'; })"
    )
    _scale(page, "text")
    quiet(page)
    redrawn(page)
    assert {c["lines"] for c in page.evaluate(CARDS)} == {1}


def test_the_dots_of_a_folder_stay_inside_its_tile(go) -> None:  # noqa: F811
    page = go("/decks", 412)
    page.evaluate(
        "() => { document.querySelector('.folderlist .folder .name').textContent ="
        " 'Archiveddecksnolongerplayedbutkeptforreference'; window.dispatchEvent(new Event('resize')); }"
    )
    still(page)
    redrawn(page)
    got = page.evaluate(
        """() => { const f = document.querySelector('.folderlist .folder'),
          a = f.querySelector('a').getBoundingClientRect(), k =
            f.querySelector('.kebab').getBoundingClientRect();
          return [f.querySelector('a.wide-word') !== null, k.top - a.top, a.bottom - k.bottom]; }"""
    )
    assert got[0] and min(got[1:]) >= -1, got


def test_a_cell_with_a_control_is_centred_on_the_line_of_its_row(go) -> None:  # noqa: F811
    page = go("/collection?view=list", 1024)
    _scale(page, "browser")
    got = page.evaluate(
        """() => [...document.querySelectorAll('ul.colllist .tr .cel:has(button)')].map((c) => {
          const l = c.querySelector('.cl').getBoundingClientRect(), v = c.querySelector('.cv')
            .getBoundingClientRect();
          return l.height ? (l.top + l.bottom - v.top - v.bottom) / 2 : null; }).filter((x) => x !== null)"""
    )
    assert got and max(abs(x) for x in got) <= 2, got


OWN = "Averyveryverylongusername_with_partsDk1"


@pytest.mark.parametrize("path", ["/search?q=a", "/users/alice"])
def test_the_date_stays_on_the_last_line_of_a_long_owner_name(go, path: str) -> None:  # noqa: F811
    page = go(path, 884)
    page.evaluate(OWNER, [OWN, "Sample Commander Deck", False])
    quiet(page)
    still(page)
    redrawn(page)
    got = page.evaluate(LINES, ".deck .sub")
    assert len(got) >= 2 and got[-1] != "Oct 3" and got[-1].endswith("Oct 3"), got


@pytest.mark.parametrize("width,length", [(360, 40), (720, 37)])
def test_a_long_deck_name_that_gains_nothing_does_not_cost_the_owner_line_its_room(
    go,  # noqa: F811
    width: int,
    length: int,
) -> None:
    page = go("/search?q=a", width)
    page.evaluate(OWNER, [OWN, "Archiveddecksnolongerplayedbutkeptforreferenceonly"[:length], True])
    quiet(page)
    still(page)
    redrawn(page)
    got = page.evaluate(LINES, ".deck .sub")
    assert got[0].startswith("by A") and len(got) <= 2, got


@pytest.mark.parametrize("words", ["Board wipes for all", "Instants or a Rock"])
def test_the_dots_of_a_heading_in_a_stack_use_the_line_of_the_name_first(go, words: str) -> None:  # noqa: F811
    page = go("/decks/45?view=stacks", 884)
    _scale(page, "browser")
    page.evaluate(
        "(w) => document.querySelectorAll('.stackhead .title').forEach((t) => { t.textContent = w; })", words
    )
    quiet(page)
    still(page)
    redrawn(page)
    got = page.evaluate(
        """() => [...document.querySelectorAll('.stackhead')].map((s) => {
          const k = s.querySelector('.kebab').getBoundingClientRect(), t = s.querySelector('.title');
          const r = document.createRange(), b = t.getBoundingClientRect();
          r.selectNodeContents(t);
          const over = [...r.getClientRects()].some((q) => q.right > k.left + 1 && q.bottom > k.top + 20
            && q.top < k.bottom - 20);
          return {at: (k.top + k.bottom) / 2 - b.top, high: b.height, over}; })"""
    )
    assert [g for g in got if not 0 <= g["at"] <= g["high"] or g["over"]] == [], got


@pytest.mark.parametrize("width", [600, 720, 800, 1280])
def test_two_printings_in_a_row_stand_as_close_as_many(go, width: int) -> None:  # noqa: F811
    page = go("/decks/45?view=grid", width)
    _scale(page, "text")
    page.locator(".deckview .c[data-card]").first.click()
    page.locator(".cardview button", has_text="rinting").first.click()
    page.locator(".printpick .pptile").first.wait_for(timeout=5000)
    still(page)
    redrawn(page)
    gaps = page.evaluate(
        """() => { const all = [...document.querySelectorAll('.printpick .pptile')];
          const t = all.map((x) => x.getBoundingClientRect());
          const row = t.filter((q) => Math.abs(q.top - t[0].top) < 4);
          return row.slice(1).map((q, i) => q.left - row[i].right); }"""
    )
    assert gaps and max(gaps) <= 24, gaps


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("width", [720, 1280])
def test_the_type_lines_of_a_row_of_cards_stand_level_at_large_text(go, width: int, size: str) -> None:  # noqa: F811
    page = go("/cards?q=s", width)
    page.evaluate("(size) => { document.documentElement.dataset.cardSize = size; }", size)
    _scale(page, "browser")
    still(page)
    redrawn(page)
    rows = page.evaluate(
        """() => { const rows = {};
          for (const c of document.querySelectorAll('.cardgrid > .cc')) {
            const top = Math.round(c.getBoundingClientRect().top);
            (rows[top] = rows[top] || []).push([c.querySelectorAll('.nm > span')[0].textContent,
              Math.round(c.querySelector('.ty').getBoundingClientRect().top - top),
              Math.round(c.querySelector('.nm').getBoundingClientRect().height)]); }
          return Object.values(rows); }"""
    )
    assert rows
    off = [row for row in rows if max(c[1] for c in row) - min(c[1] for c in row) > 2]
    assert off == []
