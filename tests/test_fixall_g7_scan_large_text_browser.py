from __future__ import annotations

import pytest

from .test_kept_scan_1_browser import browser, scan_page  # noqa: F401
from .test_kept_scan_geometry_browser import gateway  # noqa: F401
from .test_scan_look_browser import opened  # noqa: F401
from .waits import poll, settled

NAMES = ["Sol Ring", "Solemn Simulacrum", "Sol Talisman", "Solitude", "Soltari Priest", "Solar Blaze"]
LIST = """() => {
  const l = document.querySelector('.suggest-list:not([hidden])'), b = document.querySelector('.tabbar');
  if (!l) return null;
  const r = l.getBoundingClientRect(), bar = b && b.getBoundingClientRect();
  const top = document.querySelector('.topbar').getBoundingClientRect();
  return {end: r.bottom, room: Math.min(innerHeight, bar && bar.height ? bar.top : innerHeight),
          field: document.querySelector('#type-input').getBoundingClientRect().top,
          head: Math.max(0, top.bottom)};
}"""
TAB = """() => {
  const row = document.querySelector('.tabs'), r = row.getBoundingClientRect();
  const b = document.querySelector('#list-badge').getBoundingClientRect();
  const start = row.classList.contains('more-start') ? 24 : 0;
  const end = row.classList.contains('more-end') ? 24 : 0;
  return [b.left - r.left - start, r.right - end - b.right];
}"""

SHOWN = """() => { const l = document.querySelector('.suggest-list:not([hidden])');
  return !!l && [...l.querySelectorAll('[role=option]')].some((i) => { const r = i.getBoundingClientRect();
    return i.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)); }); }"""


@pytest.mark.parametrize("width,height", [(360, 640), (360, 740), (320, 640)])
def test_p169_the_suggestions_are_seen_while_a_message_shows_and_after_it(
    opened,  # noqa: F811
    width: int,
    height: int,
) -> None:
    page = opened(width=width, height=height, text=200)
    page.route("**/api/suggest**", lambda r: r.fulfill(json={"ok": True, "names": NAMES}))
    page.get_by_role("tab", name="Type").click()
    page.evaluate("() => window.MtgMenu.toast('The card could not be added to your binder.', {error: true})")
    settled(page)
    page.locator("#type-input").focus()
    page.keyboard.type("sol")
    page.wait_for_function(SHOWN)
    settled(page)
    assert page.evaluate(SHOWN)
    page.locator(".toast .close").last.evaluate("(e) => e.click()")
    settled(page)
    page.wait_for_function(SHOWN)


@pytest.mark.parametrize("height", [640, 740])
def test_p169_the_suggestions_come_into_view_at_large_text(opened, height: int) -> None:  # noqa: F811
    page = opened(width=360, height=height, text=200)
    page.route("**/api/suggest**", lambda r: r.fulfill(json={"ok": True, "names": NAMES}))
    page.get_by_role("tab", name="Type").click()
    page.locator("#type-input").fill("sol")
    poll(page, lambda: page.evaluate(LIST) is not None)
    settled(page)

    def seen() -> bool:
        at = page.evaluate(LIST)
        return at["end"] <= at["room"] or abs(at["field"] - at["head"]) < 160

    poll(page, seen)
    at = page.evaluate(LIST)
    assert at["field"] >= at["head"], at


@pytest.mark.parametrize("width", [320, 344, 360])
def test_p170_the_lists_number_is_seen_after_add(opened, width: int) -> None:  # noqa: F811
    page = opened(width=width, height=740, text=200)
    page.get_by_role("tab", name="Type").click()
    page.evaluate("() => { document.querySelector('.tabs').scrollLeft = 0; }")
    settled(page)
    page.evaluate(
        "() => window.__scan.addItem({status: 'printing', card: {name: 'Sol Ring', scryfall_id: 'x',"
        " set: 'cmr', collector_number: '472'}}, 12)"
    )
    poll(page, lambda: min(page.evaluate(TAB)) >= 0)
