from __future__ import annotations

import pytest

from .test_viewer_menus_printings_browser import at, browser, grow, picker, site
from .waits import redrawn, resize, settled

__all__ = ["browser", "site"]

HIDDEN = """() => { const pane = document.querySelector('.printpick .pppreview');
  const b = pane.getBoundingClientRect();
  const box = document.querySelector('.printpick .ppbox').getBoundingClientRect();
  const low = Math.min(b.bottom, box.bottom) + .5;
  return [...pane.querySelectorAll('.ppacts > *')].filter((e) => e.getClientRects().length)
    .filter((e) => { const r = e.getBoundingClientRect(); return r.top < b.top || r.bottom > low; })
    .map((e) => e.textContent); }"""


@pytest.mark.parametrize(
    "width,height", [(1280, 800), (1366, 740), (1366, 768), (1024, 768), (1280, 1000), (1280, 720)]
)
def test_the_buttons_of_every_printing_are_in_sight_at_large_text(browser, site, width, height) -> None:
    with at(browser, site, "/decks/42", width, height) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        grow(page)
        settled(page)
        for n in range(page.locator(".pptile").count()):
            page.locator(".pptile").nth(n).evaluate("(e) => e.click()")
            redrawn(page)
            assert page.evaluate(HIDDEN) == [], n


BEHIND = """() => { const e = document.activeElement, r = e.getBoundingClientRect();
  const a = document.querySelector('.printpick .ppacts').getBoundingClientRect();
  const b = document.querySelector('.printpick .pppreview').getBoundingClientRect();
  return [e.type, r.top >= b.top - 1 && r.bottom <= a.top + 1, r.top, r.bottom, a.top]; }"""


@pytest.mark.parametrize(
    "width,height,big",
    [(1024, 768, True), (1280, 800, True), (1366, 730, True), (1920, 600, True), (1280, 729, True)]
    + [(1280, 600, False)],
)
def test_a_finish_chosen_with_the_keyboard_is_in_sight(browser, site, width, height, big) -> None:
    with at(browser, site, "/decks/42", width, height) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        if big:
            grow(page)
        settled(page)
        page.locator(".pptile").nth(2).evaluate("(e) => e.click()")
        redrawn(page)
        assert page.evaluate("() => document.querySelector('.printpick .pppreview').scrollTop") == 0
        page.locator(".printpick .ppacts button:visible").first.focus()
        for key in ("Shift+Tab", "ArrowDown", "ArrowDown", "ArrowUp"):
            page.keyboard.press(key)
            redrawn(page)
            kind, seen, *where = page.evaluate(BEHIND)
            assert kind == "radio" and seen, (key, where)
        page.keyboard.press("Tab")
        redrawn(page)
        assert page.evaluate(HIDDEN) == []


@pytest.mark.parametrize("width,height", [(1280, 730), (1280, 800), (1366, 768), (1500, 600), (1024, 768)])
def test_a_finish_stays_in_sight_when_the_buttons_grow(browser, site, width, height) -> None:
    with at(browser, site, "/decks/42", width, height) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        grow(page)
        settled(page)
        page.locator(".pptile").nth(4).evaluate("(e) => e.click()")
        redrawn(page)
        page.locator(".printpick .ppwatch").click()
        page.locator(".printpick .ppwatched").first.wait_for()
        page.locator(".printpick .ppfin input").last.focus()
        for key in ("ArrowUp", "ArrowUp", "ArrowDown"):
            page.keyboard.press(key)
            redrawn(page)
            redrawn(page)
            kind, seen, *where = page.evaluate(BEHIND)
            assert kind == "radio" and seen, (key, where)


@pytest.mark.parametrize("change", [(0, -60), (0, 60), (-40, 0)])
def test_a_new_window_size_leaves_the_pane_where_the_reader_scrolled_it(browser, site, change) -> None:
    with at(browser, site, "/decks/42", 360, 780) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        page.locator(".pptile").nth(2).click()
        grow(page)
        settled(page)
        page.locator(".printpick .ppfin input").first.focus()
        pane = "document.querySelector('.printpick .pppreview')"
        page.evaluate(f"() => {{ {pane}.scrollTop = 0; }}")
        redrawn(page)
        resize(page, {"width": 360 + change[0], "height": 780 + change[1]})
        redrawn(page)
        assert page.evaluate(f"() => {pane}.scrollTop") == 0


@pytest.mark.parametrize("width", [900, 1280])
def test_a_finish_stays_in_sight_when_the_buttons_are_pinned_again(browser, site, width) -> None:
    with at(browser, site, "/decks/42", width, 600) as page:
        picker(page, ", deck: true, onWatch: () => Promise.resolve()")
        page.locator(".pptile").first.wait_for()
        page.locator(".pptile").nth(2).evaluate("(e) => e.click()")
        redrawn(page)
        page.locator(".printpick .ppwatch").click()
        page.locator(".printpick .ppwatched").first.wait_for()
        page.locator(".printpick .ppfin input").first.focus()
        page.keyboard.press("ArrowDown")
        redrawn(page)
        redrawn(page)
        kind, seen, *where = page.evaluate(BEHIND)
        assert kind == "radio" and seen, where
