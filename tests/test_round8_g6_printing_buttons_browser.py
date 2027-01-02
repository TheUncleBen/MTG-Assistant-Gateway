from __future__ import annotations

import pytest

from .test_viewer_menus_printings_browser import at, browser, grow, picker, site
from .waits import redrawn, settled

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
