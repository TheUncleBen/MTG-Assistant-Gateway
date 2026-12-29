from __future__ import annotations

from typing import Any

import pytest

from . import ui_matrix as M
from .test_look_points_browser import site, visit
from .waits import redrawn, resize, settled, sized

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

HEADINGS = """() => {
  const root = parseFloat(getComputedStyle(document.documentElement).fontSize), out = [];
  const zoom = (e) => (e ? parseFloat(getComputedStyle(e).zoom) * zoom(e.parentElement) : 1);
  const px = (e) => parseFloat(getComputedStyle(e).fontSize) * zoom(e);
  const label = (e) => e.closest('.ui-group') || getComputedStyle(e).textTransform === 'uppercase';
  const above = new Map();
  for (const h of document.querySelectorAll('h1, h2, h3, h4')) {
    if (!h.getClientRects().length || h.closest('.sr-only') || label(h)) continue;
    const box = h.closest('[role=dialog]'), level = Number(h.tagName[1]), size = px(h);
    const chain = (above.get(box) || []).filter((x) => x.level < level);
    const name = h.tagName + ' ' + h.textContent.trim().slice(0, 40);
    if (size < root - 0.05) out.push(`${name}: ${size.toFixed(1)} px under the text's ${root}`);
    for (const x of chain) if (size > x.size + 0.05)
      out.push(`${name}: ${size.toFixed(1)} px over ${x.name}, ${x.size.toFixed(1)}`);
    above.set(box, [...chain, { level, size, name }]);
  }
  return out;
}"""


def _sizes(page: Any, width: int, text: float) -> list[str]:
    resize(page, {"width": width, "height": 900})
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px'; }"), 14 * text)
    settled(page)
    redrawn(page)
    return page.evaluate(HEADINGS)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/decks",
        "/decks/42",
        "/decks/46",
        "/decks/42/settings",
        "/decks/42/goldfish",
        "/decks/new",
        "/collection?view=list",
        "/cards?q=s",
        "/search",
        "/forum/thread/700001",
        "/guide",
        "/history/reports/r1",
        "/proposals/p01",
        "/install?for=claude",
        "/admin",
        "/users/alice",
        "/account",
        "/history",
        "/collection",
        "/collection?view=watchlist",
        "/admin/settings",
    ],
)
def test_no_heading_is_smaller_than_the_text_or_bigger_than_the_one_above_it(visit, path: str) -> None:
    page = visit(path, 360)
    for width, text in ((320, 2), (360, 2), (412, 1.5), (600, 2), (640, 2), (360, 1), (1280, 2)):
        assert not (wrong := _sizes(page, width, text)), (width, text, wrong)


def test_the_headings_of_the_card_viewer_follow_the_same_rule(visit) -> None:
    page = visit("/decks/42", 360)
    js, opened = M.STATES["viewer"][:2]
    page.evaluate("() => {" + js + "}")
    page.locator(opened).first.wait_for()
    for width in (320, 412):
        assert not (wrong := _sizes(page, width, 2)), (width, wrong)


@pytest.mark.parametrize("text", [1, 2])
def test_a_deck_name_too_long_for_its_line_stays_a_title(visit, text: float) -> None:
    page = visit("/decks/46", 320)
    assert not _sizes(page, 320, text)
    name = page.locator("h1.deckname")
    assert name.evaluate("(h) => h.scrollWidth <= h.clientWidth + 1")
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("hidden", [False, True])
def test_a_title_stays_above_a_section_that_comes_later(visit, hidden: bool) -> None:
    page = visit("/users/alice", 700)
    page.evaluate(sized("() => { document.documentElement.style.fontSize = '28px'; }"))
    page.evaluate(
        """(hidden) => {
          document.querySelectorAll('main h2, main h3, main h4').forEach((x) => x.remove());
          document.querySelector('h1').textContent = 'Donaudampfschifffahrtsgesellschaft'.repeat(2);
          document.querySelector('main').insertAdjacentHTML('beforeend', hidden
            ? '<section id=late hidden><h2>Later</h2></section>' : '<section><div id=late></div></section>');
        }""",
        hidden,
    )
    settled(page)
    redrawn(page)
    page.evaluate(
        """(hidden) => {
          if (hidden) document.getElementById('late').hidden = false;
          else document.getElementById('late').innerHTML = '<h2>Later</h2>';
        }""",
        hidden,
    )
    settled(page)
    redrawn(page)
    assert not page.evaluate(HEADINGS)
