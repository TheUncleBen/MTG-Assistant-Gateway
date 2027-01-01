from __future__ import annotations

from typing import Any

import pytest

from .test_look_points_browser import site, visit

__all__ = ["site", "visit"]

GAPS = """() => [...document.querySelectorAll('.pip-run')].filter(r => r.offsetWidth).flatMap(r => {
  const t = r.firstChild;
  if (!t || t.nodeType !== 3 || !t.data.trim()) return [];
  const g = document.createRange();
  g.setStart(t, t.data.length - 1); g.setEnd(t, t.data.length);
  const at = r.querySelector('.pip').getBoundingClientRect(), to = g.getBoundingClientRect();
  return at.top < to.bottom && at.left > to.left ? [at.left - to.right] : []; })"""
RINGS = """() => [...new Set([...document.querySelectorAll('.pip')].filter(p => p.offsetWidth)
  .map(p => getComputedStyle(p).boxShadow))]"""
SIGNS = """() => ['G/U', '2/W', 'C/W', 'G/U/P', 'G'].map(s => {
  const d = document.createElement('div');
  d.append(window.MtgMana.pip(s));
  return [...d.querySelectorAll('use')].map(u => u.getAttribute('href').slice(4)).join('') +
    [...d.querySelectorAll('b')].map(b => b.textContent).join(''); })"""
ROOM = """() => [...document.querySelectorAll('.deckview .mana')].filter(m => m.offsetWidth)
  .slice(0, 12).map(m => {
  const r = m.closest('li, tr, .r, .c').getBoundingClientRect(), b = m.getBoundingClientRect();
  return Math.abs((b.top - r.top) - (r.bottom - b.bottom)); })"""
LINES = """() => [...document.querySelectorAll('.pips li')].map(l =>
  Math.max(...[...l.children].map(c => c.getBoundingClientRect().top)) -
  Math.min(...[...l.children].map(c => c.getBoundingClientRect().bottom)))"""


@pytest.mark.parametrize("text", [1, 2])
def test_a_mana_symbol_stands_clear_of_the_bracket_before_it(visit: Any, text: int) -> None:
    gaps = visit("/decks/42?view=brewer", 1280, text, touch=False).evaluate(GAPS)
    assert gaps
    assert min(gaps) >= 2


def test_every_mana_symbol_has_the_same_even_ring(visit: Any) -> None:
    rings = visit("/decks/42?view=text", 1280, touch=False).evaluate(RINGS)
    assert len(rings) == 1
    assert rings[0].endswith(" 0px 0px 0px 1px")


def test_the_browser_draws_both_signs_of_a_symbol(visit: Any) -> None:
    drawn = visit("/decks/42", 1280, touch=False).evaluate(SIGNS)
    assert drawn == ["GU", "W2", "CW", "P", "G"]


@pytest.mark.parametrize("text", [1, 2])
def test_a_cost_stands_in_the_middle_of_its_row(visit: Any, text: int) -> None:
    off = visit("/decks/50?view=text", 1920, text, touch=False).evaluate(ROOM)
    assert off
    assert max(off) <= 3


def test_a_colors_name_and_numbers_share_a_line_where_they_fit(visit: Any) -> None:
    gaps = visit("/history/reports/r1", 600, 2).evaluate(LINES)
    assert gaps
    assert max(gaps) < 0
