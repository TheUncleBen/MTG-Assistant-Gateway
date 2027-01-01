from __future__ import annotations

from typing import Any

import pytest

from .test_look_points_browser import site, visit
from .waits import page_ready, redrawn, settled

__all__ = ["site", "visit"]

LINES = """() => {
  const h = document.querySelector('.banner h1'), g = document.createRange(), tops = [];
  g.selectNodeContents(h);
  for (const r of g.getClientRects())
    if (r.width > 1 && !tops.some(t => Math.abs(t - r.top) < r.height / 2)) tops.push(r.top);
  return tops.length; }"""
DRAWN = """() => { const h = document.querySelector('.banner h1');
  return parseFloat(getComputedStyle(h).fontSize) * (h.currentCSSZoom || 1); }"""
CHOSEN = """() => { const c = document.querySelector('.ui-chips [aria-current=true]'),
  n = c.closest('.ui-chips').getBoundingClientRect(), r = c.getBoundingClientRect();
  return [r.left - n.left, n.right - r.right]; }"""
COVERED = """() => { const a = document.activeElement, bar = document.querySelector('.apply .choice');
  if (!a || a === document.body || bar.contains(a)) return null;
  const r = a.getBoundingClientRect(), b = bar.getBoundingClientRect();
  if (a.closest('.tabbar, .topbar') || !r.height) return null;
  return [a.textContent.trim().slice(0, 40), b.top - r.top]; }"""
SHOWN = """n => { const s = [...document.querySelectorAll('main select')].filter(x => x.name === n).pop();
  return [s.value, s.options[s.selectedIndex].text,
    s.parentNode.querySelector('.msel-btn').textContent.trim()]; }"""
CHOOSE = """([n, v]) => {
  const s = [...document.querySelectorAll('main select')].filter(x => x.name === n).pop();
  s.value = v; s.dispatchEvent(new Event('change', {bubbles: true})); }"""


@pytest.mark.parametrize("width", [720, 800, 834, 884])
def test_a_long_deck_name_takes_the_whole_width_instead_of_a_tower(visit: Any, width: int) -> None:
    assert visit("/decks/49", width, 2).evaluate(LINES) <= 5


def test_a_one_word_deck_name_is_not_smaller_on_a_wider_screen(visit: Any) -> None:
    sizes = [visit("/decks/47", w).evaluate(DRAWN) for w in (600, 673, 720)]
    assert sizes == sorted(sizes)


def test_a_heading_fits_again_when_only_its_own_room_changes(visit: Any) -> None:
    page = visit("/decks/46", 940, 2, touch=False)
    assert page.evaluate(LINES) == 1
    before = page.evaluate(DRAWN)
    page.evaluate("() => { document.querySelector('.banner .info').style.paddingRight = '20px'; }")
    redrawn(page)
    settled(page)
    assert page.evaluate(DRAWN) < before
    assert page.evaluate(LINES) == 1


def test_a_failed_reading_of_my_decks_is_seen_on_compare(visit: Any) -> None:
    page = visit("/decks", 1280, touch=False)
    page.evaluate(
        """() => { const d = document.createElement('section'); d.className = 'ygrp cmp-list';
        d.innerHTML = "<h3 class='ui-group'>My decks</h3><div class='cmp-chips'>" +
          "<p class='ui-hint'>Words <button type='button' class='btn'>Try again</button></p></div>";
        document.querySelector('main').append(d); }"""
    )
    assert page.locator(".cmp-chips .btn").is_visible()


def test_an_empty_group_still_hides(visit: Any) -> None:
    page = visit("/decks", 1280, touch=False)
    page.evaluate(
        """() => { const d = document.createElement('section'); d.className = 'ygrp probe';
        d.innerHTML = "<h3 class='ui-group'>None</h3><div class='rows'></div>";
        document.querySelector('main').append(d); }"""
    )
    assert not page.locator(".ygrp.probe").is_visible()


@pytest.mark.parametrize("width", [360, 412])
def test_the_chosen_chip_is_brought_into_view(visit: Any, width: int) -> None:
    left, right = visit("/proposals?show=all", width).evaluate(CHOSEN)
    assert left >= 0
    assert right >= 0


@pytest.mark.parametrize("key", ["Tab", "Shift+Tab"])
def test_the_decision_bar_never_covers_the_control_in_focus(visit: Any, key: str) -> None:
    page = visit("/proposals/p01", 360)
    page.set_viewport_size({"width": 360, "height": 780})
    redrawn(page)
    seen = []
    for _ in range(45):
        page.keyboard.press(key)
        got = page.evaluate(COVERED)
        if got:
            seen.append(got)
    assert len(seen) > 5
    assert [s for s in seen if s[1] <= 0] == []


@pytest.mark.parametrize(
    ("path", "name", "value", "width"),
    [
        ("/decks/42?view=grid", "view", "text", 1280),
        ("/history", "group", "deck", 1280),
        ("/notifications", "show", "unread", 412),
    ],
)
def test_after_back_a_filter_holds_what_it_shows(
    visit: Any, path: str, name: str, value: str, width: int
) -> None:
    page = visit(path, width, touch=width < 600)
    before = page.evaluate(SHOWN, name)
    with page.expect_navigation():
        page.evaluate(CHOOSE, [name, value])
    page_ready(page)
    page.go_back()
    page_ready(page)
    redrawn(page)
    assert page.evaluate(SHOWN, name) == before


def test_after_back_an_unsent_choice_in_a_form_stays_and_shows(visit: Any) -> None:
    page = visit("/decks/42/settings", 1280, touch=False)
    page.evaluate(CHOOSE, ["edh_bracket", "4"])
    page.goto(page.url.split("/decks")[0] + "/decks")
    page_ready(page)
    page.go_back()
    page_ready(page)
    redrawn(page)
    value, text, button = page.evaluate(SHOWN, "edh_bracket")
    assert text == button
