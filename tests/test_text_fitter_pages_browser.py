from __future__ import annotations

import re

import pytest

from . import glued_runs as G
from . import ui_matrix as M
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_text_fitter_browser import LINES
from .waits import open_page, redrawn, resize

pytest.importorskip("playwright")

FOLDER = """async (extra) => {
  const wait = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const n = [...document.querySelectorAll('ul.folderlist .folder > a .text > .name')]
    .find(e => /\\S{40,}/.test(e.textContent));
  const a = n.closest('a'), t = n.firstChild, m = /\\S{40,}/.exec(t.data), g = document.createRange();
  const run = () => { g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
    return [...g.getClientRects()].filter(q => q.width > 0); };
  n.style.letterSpacing = '';
  const s = getComputedStyle(a), room = ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']
    .reduce((x, k) => x - parseFloat(s[k]), a.getBoundingClientRect().width);
  const w = run().reduce((x, q) => x + q.width, 0);
  n.style.letterSpacing = ((room + extra - w) / m[0].length) + 'px';
  n.parentElement.appendChild(document.createTextNode(''));
  await wait(); await wait(); await wait(); await wait();
  return [run().length, a.classList.contains('wide-word')]; }"""


def test_a_folder_name_at_the_edge_of_its_row_is_never_a_finding(pages) -> None:  # noqa: F811
    first = pages("/decks", 884)
    display = {d.key: d for d in M.DISPLAYS}["fold-884"]
    ctx = first.context.browser.new_context(**display.context())
    ctx.add_cookies(first.context.cookies())
    page = ctx.new_page()
    open_page(page, first.url, timeout=30_000)
    seen = []
    for step in range(-10, 11):
        parts, marked = page.evaluate(FOLDER, step / 10)
        checks = page.evaluate(M.CHECKS, {"touch": True, "text": 1, "app": False})
        found = [f["msg"] for f in checks if f["kind"] == "mid-word"]
        seen.append((step / 10, parts, marked, found))
    assert [s for s in seen if s[3]] == []
    assert seen[0][1] == 1 and seen[-1][1] > 1, seen


@pytest.mark.parametrize("spacing", [0, -0.3, -0.5, -0.8, -1.2])
def test_the_collection_count_is_never_cut(pages, spacing: float) -> None:  # noqa: F811
    page = pages("/collection", 320, scale=2)
    page.add_style_tag(content=f"main h1{{letter-spacing:{spacing}px !important}}")
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    resize(page, {"width": 321, "height": 1000})
    redrawn(page)
    resize(page, {"width": 320, "height": 1000})
    page.evaluate(G.STILL)
    count = page.locator("main h1 .cn").first.inner_text().strip()
    lines = page.evaluate(LINES, "main h1")
    assert any(re.search(rf"(^| ){re.escape(count)}$", line) for line in lines), lines


def test_the_wants_count_shares_the_line_with_its_word(pages) -> None:  # noqa: F811
    page = pages("/collection/wants", 412, scale=2)
    page.evaluate(G.STILL)
    assert page.evaluate(LINES, "main h1, main h2")[-1].count(" ") >= 1


STOPS = """() => [...document.querySelectorAll('main .mdaddr')]
  .filter(a => a.getClientRects().length).map(a => {
  const w = document.createTreeWalker(a.closest('p, li'), NodeFilter.SHOW_TEXT);
  let t, last = null, on = false;
  const box = (n, i) => {
    const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
    return r.getBoundingClientRect(); };
  while ((t = w.nextNode())) {
    const ours = a.contains(t);
    for (let i = 0; i < t.length; i++) {
      if (/\\s/.test(t.data[i])) { if (on && !ours) return null; continue; }
      const q = box(t, i);
      if (/[.]/.test(t.data[i]) && on && (!ours || t.parentElement.closest('.stop')))
        return [Math.round(q.left), Math.abs(q.left - last.right) < 2
          && Math.abs((q.top + q.bottom) - (last.top + last.bottom)) < q.height];
      if (ours) { on = true; last = q; }
    }
  }
  return null; }).filter(Boolean)"""


@pytest.mark.parametrize(
    ("path", "width"),
    [("/install?for=claude", 412), ("/install?for=claude", 360), ("/install", 412), ("/app", 360)],
)
def test_the_full_stop_stays_on_the_line_of_its_address(pages, path: str, width: int) -> None:  # noqa: F811
    page = pages(path, width, scale=2)
    page.evaluate(G.STILL)
    got = page.evaluate(STOPS)
    assert got and all(same for _, same in got), got


@pytest.mark.parametrize(
    ("path", "width", "sel", "text"),
    [
        ("/history/models", 360, ".mm-item .mm-sum .nm", "Archangel of Thune"),
        ("/decks/42?view=table", 412, "main h1", "Sample Commander Deck"),
    ],
)
def test_a_name_never_ends_with_one_word_alone(
    pages,  # noqa: F811
    path: str,
    width: int,
    sel: str,
    text: str,
) -> None:
    page = pages(path, width, scale=2)
    page.evaluate(G.STILL)
    found = page.evaluate(
        """([sel, text]) => { const e = [...document.querySelectorAll(sel)].find(
          (n) => n.getClientRects().length && n.textContent.replace(/\\s+/g, ' ').includes(text));
          if (e) e.id = 'under-test'; return !!e; }""",
        [sel, text],
    )
    assert found
    lines = page.evaluate(LINES, "#under-test")
    assert len(lines) > 1 and " " in lines[-1], lines


PLANT = """([text, px]) => {
  const p = document.createElement('p'), g = document.createElement('span');
  p.id = 'planted'; p.style.cssText = 'margin:0;padding:0;overflow-wrap:break-word;font-size:16px';
  g.textContent = text; g.setAttribute('data-noglue', ''); p.appendChild(g);
  p.style.width = 'max-content'; document.querySelector('main').prepend(p);
  p.style.width = (g.getBoundingClientRect().width + px) + 'px'; }"""


@pytest.mark.parametrize("text", ["collection\u00a010", "Jack\u2011in\u2011the\u2011Mox"])
@pytest.mark.parametrize(("spare", "fires"), [(-1, True), (1, False)])
def test_the_glued_run_check_sees_a_planted_run(pages, text: str, spare: float, fires: bool) -> None:  # noqa: F811
    page = pages("/guide", 360, scripts=False)
    page.evaluate(PLANT, [text, spare])
    hits = [h for h in page.evaluate(G.BROKEN) if text[:4] in h["text"]]
    assert bool(hits) is fires


@pytest.mark.parametrize(
    "path", ["/", "/decks", "/collection", "/install?for=claude", "/decks/42?view=stacks"]
)
def test_no_glued_run_breaks_at_any_width(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 900)
    found = []
    for text in (1, 2):
        page.evaluate(M.TEXT_SCALE, text)
        for width in range(320, 901, 116):
            resize(page, {"width": width, "height": 1000})
            page.evaluate(G.STILL)
            found += [(text, width, h) for h in page.evaluate(G.BROKEN)]
    assert found == []


def test_a_count_filled_in_later_joins_its_heading(pages) -> None:  # noqa: F811
    page = pages("/decks/42/goldfish", 360)
    page.evaluate(
        """() => { const h = document.createElement('h2'); h.id = 'late'; h.style.width = 'max-content';
          h.innerHTML = 'Command zone <span></span>'; document.querySelector('main').append(h); }"""
    )
    page.evaluate(G.STILL)
    page.evaluate(
        """() => { const h = document.getElementById('late'); h.style.width = h.offsetWidth + 6 + 'px';
          h.querySelector('span').textContent = '(1)'; }"""
    )
    page.evaluate(G.STILL)
    assert page.evaluate(LINES, "#late") == ["Command", "zone (1)"]


def test_a_menu_button_keeps_clear_of_the_words_when_a_next_line_appears(pages) -> None:  # noqa: F811
    page = pages("/decks/50", 412)
    page.evaluate(
        """() => { const s = document.querySelector('.stack[data-group^="Rampand"]');
          const n = s.cloneNode(true), k = n.querySelector('.kebab');
          k.parentElement.className = ''; k.className = 'kebab'; k.removeAttribute('style');
          n.id = 'late'; n.style.width = '180px'; n.querySelector('.meta').style.display = 'none';
          n.querySelector('.meta').className = 'meta'; s.after(n); }"""
    )
    page.evaluate(G.STILL)
    clear = """() => { const head = document.querySelector('#late .stackhead');
      const i = head.querySelector('.kebab svg').getBoundingClientRect(), h = head.getBoundingClientRect();
      const w = document.createTreeWalker(head, NodeFilter.SHOW_TEXT), over = []; let t, last = 0;
      while ((t = w.nextNode())) { const g = document.createRange(); g.selectNodeContents(t);
        for (const r of g.getClientRects()) { last = Math.max(last, r.bottom);
          if (r.right > i.left + 1 && r.left < i.right - 1 && r.bottom > i.top + 4 && r.top < i.bottom - 4)
            over.push(t.nodeValue); } }
      return [over, i.right <= h.right + 1, i.top < last && i.bottom <= last + 8]; }"""
    assert page.evaluate(clear) == [[], True, True]
    page.evaluate(
        """() => { const m = document.querySelector('#late .meta'); m.style.display = '';
          m.parentElement.append(document.createElement('i')); }"""
    )
    page.evaluate(G.STILL)
    assert page.evaluate(clear) == [[], True, True]


@pytest.mark.parametrize("spare", [0.2, 0.4, 1])
def test_a_hyphenated_card_name_stays_whole_at_the_edge_of_its_line(pages, spare: float) -> None:  # noqa: F811
    page = pages("/decks/42?view=grid", 1280)
    page.evaluate(G.STILL)
    width = page.evaluate(
        """(spare) => { const n = [...document.querySelectorAll('.deckview .c .ph .t > .nm')]
          .find(e => /Maro.Sorcerer/.test(e.textContent) && e.getClientRects().length); n.id = 'edge';
          const s = document.createElement('span'); s.style.cssText = 'position:absolute;white-space:nowrap';
          s.textContent = 'Maro-Sorcerer'.replace('-', '\\u2011'); n.append(s);
          const w = s.getBoundingClientRect().width; s.remove();
          const row = n.parentElement, marked = row.classList.contains('wide-word');
          row.classList.remove('wide-word');
          const more = n.getBoundingClientRect().width - w - spare;
          row.classList.toggle('wide-word', marked);
          row.style.width = row.getBoundingClientRect().width - more + 'px';
          return row.getBoundingClientRect().width; }""",
        spare,
    )
    assert width > 0
    page.evaluate(G.STILL)
    assert page.evaluate(LINES, "#edge")[-1].endswith("Maro-Sorcerer")


def test_a_button_in_a_column_gets_no_row_of_its_own(pages) -> None:  # noqa: F811
    page = pages("/guide", 360)
    page.evaluate(
        """() => { const d = document.createElement('div'); d.id = 'column';
          d.style.cssText = 'display:flex;flex-direction:column;align-items:flex-start;width:300px';
          d.innerHTML = '<button type="button" class="btn" style="width:90px">Open the whole list</button>';
          document.querySelector('main').append(d); }"""
    )
    page.evaluate(G.STILL)
    assert page.evaluate("() => document.querySelectorAll('#column .btn-row').length") == 0


HYPHENED = """() => [...document.querySelectorAll('.deckview .c .ph .t > .nm')]
  .filter(e => /\\S[-\\u2011]\\S/.test(e.textContent) && e.getClientRects().length).map(e => {
    const t = e.firstChild, m = /\\S+[-\\u2011]\\S+/.exec(t.data), g = document.createRange();
    g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
    const rows = [...g.getClientRects()].filter(q => q.width > 0), row = e.parentElement;
    const width = rows.reduce((w, q) => w + q.width, 0);
    return [m[0], rows.length, row.classList.contains('wide-word'), Math.round(width),
      Math.round(row.clientWidth), Math.round(e.getBoundingClientRect().width)]; })"""


@pytest.mark.parametrize("width", [884, 834, 1280])
def test_hyphenated_names_stay_whole_in_the_stacks_at_large_text(pages, width: int) -> None:  # noqa: F811
    page = pages("/decks/42?view=stacks", width, scale=2)
    page.evaluate(G.STILL)
    seen = page.evaluate(HYPHENED)
    assert seen
    assert [x for x in seen if x[1] > 1] == []


@pytest.mark.parametrize("width", [884, 1280])
def test_a_hyphenated_name_that_fits_beside_its_cost_stays_there(pages, width: int) -> None:  # noqa: F811
    page = pages("/decks/42?view=grid", width)
    page.evaluate(G.STILL)
    seen = [x for x in page.evaluate(HYPHENED) if x[0].startswith("Maro")]
    assert seen and all(x[1] == 1 for x in seen), seen
    assert all(not x[2] or x[3] > 75 for x in seen), seen


@pytest.mark.parametrize("path", ["/install?for=claude", "/install"])
def test_the_full_stop_stays_with_its_address_at_every_width(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 412)
    alone = []
    for width in range(400, 319, -1):
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        stops = page.evaluate(STOPS)
        assert stops
        alone += [width for _, near in stops if not near]
    assert alone == []


@pytest.mark.parametrize("width", [340, 345, 350, 351, 352, 353, 354, 356])
def test_the_full_stop_stays_with_its_address_on_a_new_page(pages, width: int) -> None:  # noqa: F811
    page = pages("/install?for=claude", width)
    page.evaluate(G.STILL)
    stops = page.evaluate(STOPS)
    assert stops
    assert [s for s in stops if not s[1]] == []


COUNTS = """() => [...document.querySelectorAll('main *, header *')].flatMap(e => [...e.childNodes])
  .filter(t => t.nodeType === 3 && t.parentElement.getClientRects().length
    && !t.parentElement.closest('script, style'))
  .map(t => t.data).filter(v => /\\d (cards?|decks?|entries|entry|printings?)\\b/.test(v)
    || /\\d\u00a0(cards?|decks?|entries|entry|printings?)\\b/.test(v))"""


@pytest.mark.parametrize("path", ["/collection", "/decks", "/decks/42"])
def test_a_count_keeps_its_ordinary_space(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 412)
    page.evaluate(G.STILL)
    counts = page.evaluate(COUNTS)
    assert counts
    assert [c for c in counts if "\u00a0" in re.sub(r"\u00a0\u00b7", "", c)] == []


CHOICE = """(width) => {
  document.getElementById('probe')?.remove();
  document.querySelector('main').insertAdjacentHTML('afterbegin', `<div id=probe
    style="width:${width}px;padding:0;border:0;margin:0"><label
    style="display:flex;align-items:center;gap:10px;margin:0;font-size:32px"><input type=radio
    style="width:22px;height:22px;flex:none;margin:0">Apply changes without asking</label></div>`); }"""
CHOSEN = """() => {
  const l = document.querySelector('#probe label'), t = l.lastChild, r = document.createRange();
  const top = {};
  let right = 0;
  for (const m of t.data.matchAll(/\\S+/g)) {
    r.setStart(t, m.index); r.setEnd(t, m.index + m[0].length);
    for (const w of m[0].split('\u00a0')) (top[Math.round(r.getBoundingClientRect().top)] ||= []).push(w);
    right = Math.max(right, r.getBoundingClientRect().right); }
  const lines = Object.entries(top).sort((a, b) => a[0] - b[0]).map(x => x[1]);
  const c = document.createElement('canvas').getContext('2d'), s = getComputedStyle(l);
  c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
  const room = l.getBoundingClientRect().width - 32, two = c.measureText('without asking').width;
  return { over: Math.round(right - l.getBoundingClientRect().right),
    last: lines.at(-1).length, spare: room - two }; }"""


def test_words_beside_a_radio_button_keep_to_the_room_they_have(pages) -> None:  # noqa: F811
    page = pages("/decks", 412)
    seen = []
    for width in range(180, 320, 4):
        page.evaluate(CHOICE, width)
        page.evaluate(G.STILL)
        seen.append((width, page.evaluate(CHOSEN)))
    assert [s for s in seen if s[1]["over"] > 0] == []
    assert [s for s in seen if s[1]["spare"] > 1 and s[1]["last"] < 2] == []
    assert seen[0][1]["spare"] < 0 < seen[-1][1]["spare"]


PAIR = """() => [...document.querySelectorAll('main .mdaddr')]
  .filter(a => a.getClientRects().length).map(a => {
  const s = a.querySelector('.stop'), k = a.querySelector('.brk, .brk-long'), p = a.closest('p, li');
  const r = document.createRange(); r.selectNodeContents(k);
  const edge = Math.min(a.getBoundingClientRect().right, p.getBoundingClientRect().right);
  return { lines: new Set([...r.getClientRects()].map(q => Math.round(q.top))).size,
    past: Math.round(10 * (s.getBoundingClientRect().right - edge)) / 10 }; })"""


@pytest.mark.parametrize("path", ["/install?for=claude", "/install?for=chatgpt"])
def test_an_address_that_fits_stays_whole_with_its_stop_inside(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 370)
    seen = []
    for width in range(370, 346, -1):
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        found = page.evaluate(M.CHECKS, {"touch": True, "text": 1, "app": False})
        seen += [(width, f["msg"]) for f in found if f["kind"] == "id-break"]
        seen += [(width, p) for p in page.evaluate(PAIR) if p["past"] > 0.5]
    assert seen == []


FILE_NAME = """() => {
  const g = [...document.querySelectorAll('.glue')].find(e => /IDP-/.test(e.textContent));
  const r = document.createRange(); r.selectNodeContents(g);
  return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; }"""


def test_a_file_name_after_a_slash_moves_down_whole(pages) -> None:  # noqa: F811
    page = pages("/admin", 412, scale=2)
    split = []
    for width in [*range(412, 338, -4), 347, 345, 343, 341, 339, 412]:
        resize(page, {"width": width, "height": 900})
        page.evaluate(G.STILL)
        if page.evaluate(FILE_NAME) > 1:
            split.append(width)
    assert split == []
