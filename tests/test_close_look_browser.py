from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_look_points_browser import site, visit  # noqa: F401
from .waits import open_page, redrawn, resize, sized

pytest.importorskip("playwright")
BACK = sized("""() => { for (const e of document.querySelectorAll('html, body, body *'))
  e.style.removeProperty('font-size'); }""")


def _text(page, to: float) -> None:
    page.evaluate(M.TEXT_SCALE, to) if to > 1 else page.evaluate(BACK)
    redrawn(page)
    redrawn(page)


NAME = """() => { const n = [...document.querySelectorAll('.deckview .ph .nm')]
  .find(e => /Molimo/.test(e.textContent));
  return [n.closest('.t').matches('.wide-word'), Math.round(n.getBoundingClientRect().height)]; }"""


def test_a_card_name_takes_its_place_back_after_a_wider_window(visit) -> None:  # noqa: F811
    page = visit("/decks/42?view=stacks", 360)
    first = page.evaluate(NAME)
    for width in (1280, 360):
        resize(page, {"width": width, "height": 900})
        redrawn(page)
        redrawn(page)
    assert page.evaluate(NAME) == first


HERO = """() => { const h = document.querySelector('main .ui-head'), t = h.querySelector('h1');
  return [h.className, Math.round(t.getBoundingClientRect().height)]; }"""


def test_homes_greeting_looks_the_same_after_a_narrow_moment(visit) -> None:  # noqa: F811
    page = visit("/", 360)
    first = page.evaluate(HERO)
    for width in (320, 360):
        resize(page, {"width": width, "height": 900})
        redrawn(page)
        redrawn(page)
    assert page.evaluate(HERO) == first


def test_the_apply_box_is_pinned_again_after_large_text(site, visit) -> None:  # noqa: F811
    page = visit("/proposals", 360)
    open_page(page, page.locator("a[href*='/proposals/']").first.evaluate("a => a.href"))
    redrawn(page)
    where = "() => getComputedStyle(document.querySelector('form.guarded .choice')).position"
    assert page.evaluate(where) == "fixed"
    _text(page, 2)
    assert page.evaluate(where) == "static"
    _text(page, 1)
    assert page.evaluate(where) == "fixed"


ROWS = """() => new Set([...document.querySelectorAll('.rv-acts > .btn, .rv-acts > button')]
  .filter(e => e.offsetWidth).map(e => Math.round(e.getBoundingClientRect().top))).size"""


def test_a_reports_buttons_stand_as_before_after_large_text(visit) -> None:  # noqa: F811
    page = visit("/history/reports/r1", 360)
    first = page.evaluate(ROWS)
    _text(page, 2)
    _text(page, 1)
    assert page.evaluate(ROWS) == first


PASSES = """async () => { const v = document.querySelector('.deckview.stacks'); let n = 0;
  const old = v.style.removeProperty.bind(v.style);
  v.style.removeProperty = (k) => { if (k === 'column-count') n++; return old(k); };
  const c = v.querySelector('.c'); c.after(c.cloneNode(true));
  for (let i = 0; i < 20; i++) await new Promise(r => requestAnimationFrame(r));
  return n; }"""


def test_one_added_card_lays_the_stacks_out_once(visit) -> None:  # noqa: F811
    page = visit("/decks/42?view=stacks", 1280, touch=False)
    assert page.evaluate(PASSES) == 1
