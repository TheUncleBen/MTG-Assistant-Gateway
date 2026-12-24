from __future__ import annotations

import re

import pytest

from . import glued_runs as G
from . import ui_matrix as M
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_text_fitter_browser import LINES
from .waits import open_page, redrawn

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
    page.set_viewport_size({"width": 321, "height": 1000})
    redrawn(page)
    page.set_viewport_size({"width": 320, "height": 1000})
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
        return [Math.round(q.left), Math.abs((q.top + q.bottom) - (last.top + last.bottom)) < q.height];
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


PLANT = """([px]) => {
  const p = document.createElement('p'), g = document.createElement('span');
  p.id = 'planted'; p.style.cssText = 'margin:0;padding:0;overflow-wrap:break-word;font-size:16px';
  g.textContent = 'collection\\u00a010'; g.setAttribute('data-noglue', ''); p.appendChild(g);
  p.style.width = 'max-content'; document.querySelector('main').prepend(p);
  p.style.width = (g.getBoundingClientRect().width + px) + 'px'; }"""


@pytest.mark.parametrize(("spare", "fires"), [(-1, True), (1, False)])
def test_the_glued_run_check_sees_a_planted_pair(pages, spare: float, fires: bool) -> None:  # noqa: F811
    page = pages("/guide", 360, scripts=False)
    page.evaluate(PLANT, [spare])
    hits = [h for h in page.evaluate(G.BROKEN) if "collection" in h["text"]]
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
            page.set_viewport_size({"width": width, "height": 1000})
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


def test_a_menu_button_moves_to_the_next_line_when_that_line_appears(pages) -> None:  # noqa: F811
    page = pages("/decks/50", 412)
    page.evaluate(
        """() => { const s = document.querySelector('.stack[data-group^="Rampand"]');
          const n = s.cloneNode(true), k = n.querySelector('.kebab');
          k.parentElement.className = ''; k.className = 'kebab'; k.removeAttribute('style');
          n.id = 'late'; n.querySelector('.meta').style.display = 'none';
          n.querySelector('.meta').className = 'meta'; s.after(n); }"""
    )
    page.evaluate(G.STILL)
    marks = "() => [...document.querySelectorAll('#late h2.wide-word, #late .kebab.ww-trail')].length"
    assert page.evaluate(marks) == 1
    page.evaluate(
        """() => { const m = document.querySelector('#late .meta'); m.style.display = '';
          m.parentElement.append(document.createElement('i')); }"""
    )
    page.evaluate(G.STILL)
    assert page.evaluate(marks) == 2
