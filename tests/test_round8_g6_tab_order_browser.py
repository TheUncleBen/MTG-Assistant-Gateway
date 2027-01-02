from __future__ import annotations

import pytest

from .test_round8_g6_boxes_browser import BREWS, DECK, box, pick
from .test_round8_g6_cards_browser import PHONE
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow, picker, site
from .waits import expect, redrawn, resize, settled, still

__all__ = ["browser", "rows", "site"]

TURNED = """(where) => { const wrong = [];
  for (const row of document.querySelectorAll(where)) {
    const all = [...row.children].filter((e) => e.getClientRects().length
      && (e.matches('a, button, select, input') || e.querySelector('a, button, select, input, summary')));
    all.forEach((e, i) => { if (!i) return;
      const a = all[i - 1].getBoundingClientRect(), b = e.getBoundingClientRect();
      const line = a.top < (b.top + b.bottom) / 2 && b.top < (a.top + a.bottom) / 2;
      if (line ? b.left < a.left - 2 : b.top < a.top - 2)
        wrong.push(all[i - 1].textContent.trim() + ' before ' + e.textContent.trim()); });
  }
  return wrong; }"""
AT = "() => document.activeElement.textContent.trim()"
ACTS = ".mtgbox-scrim .mtgbox .acts"


@pytest.mark.parametrize("big", [False, True])
@pytest.mark.parametrize("path", ["/decks", "/collection?view=list", "/decks/42/settings"])
def test_every_box_has_its_buttons_in_the_order_that_is_seen(browser, rows, path: str, big: bool) -> None:
    with at(browser, rows, path, 360, 800, **PHONE) as page:
        if big:
            grow(page)
        names = page.evaluate(
            """() => [...new Set([...document.querySelectorAll('[data-box-open]')]
              .map((e) => e.getAttribute('data-box-open')))].filter((n) => document.getElementById(n))"""
        )
        assert names
        for name in names:
            page.evaluate("(n) => { window.MtgBox.openElement(document.getElementById(n), {}); }", name)
            redrawn(page)
            assert page.evaluate(TURNED, ACTS) == [], name
            page.evaluate("() => window.MtgBox.close()")
            redrawn(page)


@pytest.mark.parametrize(
    ("path", "width"), [("/decks", 360), ("/decks", 800), ("/collection?view=list", 412)]
)
def test_the_heads_and_bars_of_a_page_follow_the_order_that_is_seen(browser, rows, path, width) -> None:
    with at(browser, rows, path, width, 800) as page:
        for big in (False, True):
            if big:
                grow(page)
            settled(page)
            still(page)
            assert page.evaluate(TURNED, ".ui-head > .acts, .rbar") == [], big


def test_tab_goes_down_through_stacked_buttons_and_back_in_a_wide_box(browser, rows) -> None:
    with at(browser, rows, BREWS, 360, 780, **PHONE) as page:
        grow(page)
        pick(page, DECK, "Delete")
        field = box(page).locator("#mb-typed")
        field.fill(field.get_attribute("placeholder"))
        redrawn(page)
        seen = []
        for _ in range(2):
            page.keyboard.press("Tab")
            seen.append(page.evaluate(AT))
        assert seen == ["Delete this deck", "Keep it"]
        resize(page, {"width": 1280, "height": 800})
        redrawn(page)
        assert page.evaluate(AT) == "Keep it"
        assert page.evaluate(TURNED, ACTS) == []
        field.focus()
        page.keyboard.press("Tab")
        assert page.evaluate(AT) == "Keep it"


def test_a_question_still_starts_at_the_button_that_changes_nothing(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 780, **PHONE) as page:
        grow(page)
        page.evaluate(
            """() => { const b = window.MtgBox;
              b.open({ title: 'Sure?', body: document.createElement('p'), actions: [
                b.button('Keep everything as it is'),
                b.button('Delete all of it now', 'danger')] }); }"""
        )
        redrawn(page)
        assert page.evaluate(AT) == "Keep everything as it is"
        assert page.evaluate(TURNED, ACTS) == []
        expect(page.locator(f"{ACTS} button").first).to_have_text("Delete all of it now")


def test_the_buttons_of_a_printing_follow_the_order_that_is_seen(browser, site) -> None:
    for width, height in ((1280, 600), (1280, 800), (360, 780)):
        with at(browser, site, "/decks/42", width, height) as page:
            picker(page, ", deck: true, onWatch: () => Promise.resolve()")
            page.locator(".pptile").first.wait_for()
            page.locator(".pptile").nth(2).evaluate("(e) => e.click()")
            redrawn(page)
            assert page.evaluate(TURNED, ".printpick .ppacts") == [], width
            page.locator(".printpick .ppwatch").click()
            page.locator(".printpick .ppwatched").first.wait_for()
            redrawn(page)
            assert page.evaluate(TURNED, ".printpick .ppacts") == [], width
