# ruff: noqa: E501
from __future__ import annotations

import re
import time

import pytest

from .test_fix_round_pages_browser import BROWSER_TEXT, SCREENS, _browser, _skip_without_chromium
from .test_lists_page import _seed as _seed_lists
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server
from .waits import redrawn, sideways

PAGES = (
    "/watchlist",
    "/collection?view=list",
    "/forum",
    "/forum/Archidekt/General",
    "/activity",
    "/admin/activity",
    "/admin/metrics",
    "/admin/models",
    "/admin/users",
    "/lists/templates",
    "/lists/defaults",
    "/lists/tags",
    "/lists/btags",
    "/lists/pins",
    "/lists/custom",
    "/binder",
    "/binder?show=all",
    "/decks/new",
    "/decks/42",
)

SEEN = """() => {
  const out = {}, w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = w.nextNode())) {
    const e = n.parentElement;
    if (!n.data.trim() || !e.closest('.ui-table, .bn, .nd-form, ul.rows') || e.closest('.sr-only, option, select, textarea, script, h1, h2')) continue;
    const r = document.createRange(); r.selectNodeContents(n);
    const b = r.getBoundingClientRect(), c = getComputedStyle(e);
    if (b.width < 2 || b.height < 2 || c.visibility !== 'visible' || !e.checkVisibility()) continue;
    const said = n.data.trim().replace(/[\\u00ad\\u200b\\u2060]/g, '').replace(/\\u2011/g, '-').replace(/\\s+/g, ' ').replace(/\\d+ (s|min|h) ago|just now/, 'when').toUpperCase();
    const zoom = b.height / 2 > 0 ? parseFloat(c.fontSize) * (e.currentCSSZoom || 1) : 0;
    out[said] = Math.max(out[said] || 0, zoom);
  }
  return out;
}"""

LABELS = """() => {
  const bad = new Set(), words = s => [...s].map(e => e.textContent.trim());
  for (const t of document.querySelectorAll('.ui-table.stk')) {
    const heads = words(t.querySelectorAll(':scope > .th > .cel'));
    if (!heads.length) bad.add('a table without named columns');
    for (const r of t.querySelectorAll(':scope > .tr:not(.th)')) {
      const said = words(r.querySelectorAll(':scope > .cel > .cl'));
      if (said.length && !said.every(s => heads.includes(s))) bad.add(said.join(', ') + ' under ' + heads.join(', '));
    }
  }
  return [...bad];
}"""


def _fill(s: Server) -> None:
    _seed_lists(s.ark)
    day = time.strftime("%Y-%m-%d", time.gmtime())
    for kind, name, n in (("tool", "search_decks", 84), ("tool", "whoami", 5), ("error", "server_error", 3)):
        s.db.metrics_increment(day, "user-1", kind, name, n)


SAME = {"›": "DETAILS", "NO APPS": "NONE"}


def _words(said: str) -> set[str]:
    said = re.sub(r"^IN (?=\d+ DAYS?$)", "", SAME.get(said, said))
    said = re.sub(r"^(\d+) REPL(Y|IES)$", r"\1 REPLIES", said)
    return set(said.split()) - {"·"}


def _lost(before: dict[str, float], after: dict[str, float]) -> list[str]:
    out = []
    kept = set().union(*(_words(said) for said in after))
    for said, size in before.items():
        if said in after:
            if after[said] < size * 1.93:
                out.append(f"{said!r} grows {after[said] / size:.2f} times")
        elif not _words(said) <= kept:
            out.append(f"{said!r} is gone")
    return out


@pytest.mark.parametrize("display", SCREENS)
def test_large_text_hides_nothing_and_doubles_every_word(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    wrong = []
    with _browser(server) as open_at:
        _fill(server)
        for path in PAGES:
            page = open_at(path, display, 1)
            before = page.evaluate(SEEN)
            assert before, path
            wrong += [(path, "labels", said) for said in page.evaluate(LABELS)]
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            wrong += [(path, "browser", said) for said in _lost(before, page.evaluate(SEEN))]
            if sideways(page) > 0:
                wrong.append((path, "browser", "wider than the screen"))
            page.context.close()
            page = open_at(path, display, 2)
            wrong += [(path, "text", said) for said in _lost(before, page.evaluate(SEEN))]
            page.context.close()
    assert wrong == [], "\n".join(" ".join(w) for w in wrong)


def test_the_chosen_list_comes_first_when_the_binder_is_stacked(server: Server) -> None:  # noqa: F811
    _skip_without_chromium()
    tops = "() => ['.bn-main', '.bn-lib'].map(c => document.querySelector(c).getBoundingClientRect().top)"
    with _browser(server) as open_at:
        main, lib = open_at("/binder?show=all", "laptop", 2).evaluate(tops)
        assert main < lib
        main, lib = open_at("/binder", "laptop", 2).evaluate(tops)
        assert lib < main


ICONS = """() => [...document.querySelectorAll('.glance-lbl, .folderlist a, .gtoc a, .inst .btn, .mtgbox .tree label')]
  .filter(e => e.getClientRects().length && e.querySelector('svg'))
  .map(e => [e.textContent.trim().slice(0, 40), [...e.querySelectorAll('svg')].filter(s => s.getClientRects().length).length])"""


@pytest.mark.parametrize("display", ["phone", "fold-cover", "laptop"])
def test_large_text_keeps_every_icon(server: Server, display: str) -> None:  # noqa: F811
    _skip_without_chromium()
    with _browser(server) as open_at:
        for path in ("/decks", "/collection", "/guide", "/install", "/admin/users"):
            page = open_at(path, display, 1)
            if path == "/decks":
                page.locator("button.kebab[aria-label^='Menu for Commander decks']").first.click()
                page.get_by_text("Move to folder…").last.click()
                page.locator(".mtgbox .tree label").first.wait_for()
            before = page.evaluate(ICONS)
            page.evaluate(BROWSER_TEXT)
            redrawn(page)
            assert page.evaluate(ICONS) == before, path
            assert sideways(page) == 0, path
            page.context.close()
            if display == "phone":
                assert before, path
