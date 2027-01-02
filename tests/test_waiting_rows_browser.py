from __future__ import annotations

import pytest

from .test_forge_jobs_browser import _playing
from .test_history_page import store_report
from .test_look_points_browser import site, visit
from .waits import redrawn, resize, settled, sized

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

ROWS = """(sel) => [...document.querySelectorAll(sel)].filter((e) => e.checkVisibility()).map((e) => {
  const at = document.createRange(), words = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  let n = words.nextNode();
  while (n && !n.data.trim()) n = words.nextNode();
  at.selectNodeContents(n);
  const go = e.querySelector('a.btn'), b = go.getBoundingClientRect(), r = e.getBoundingClientRect();
  const css = getComputedStyle(e);
  return {text: at.getBoundingClientRect().left - r.left, button: [b.height, css.borderTopWidth],
    right: Math.round(r.right - b.right), fill: css.backgroundColor, edge: css.borderRightColor,
    inside: b.left >= r.left && b.bottom <= r.bottom, 
    side: document.documentElement.scrollWidth - innerWidth}; })"""
SIZES = [(320, 2), (360, 1), (360, 2), (412, 1), (673, 1), (884, 2), (1280, 1)]


@pytest.fixture
def running(site):
    server = site[0]
    store_report(server.db, "user-1", "rep_wait", goldfish=None)
    _playing(server, "rep_wait", 2)
    yield server
    with server.db.tx() as c:
        c.execute("DELETE FROM reports WHERE id = 'rep_wait'")


def _at(page, width: int, text: int) -> None:
    resize(page, {"width": width, "height": 900})
    page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px'; }"), 14 * text)
    settled(page)
    redrawn(page)


def test_the_words_of_every_box_that_waits_start_at_one_edge(running, visit) -> None:
    page = visit("/", 360)
    page.evaluate("() => document.querySelector('[data-bell-row]').removeAttribute('hidden')")
    for width, text in SIZES:
        _at(page, width, text)
        rows = page.evaluate(ROWS, "section.needs li")
        assert len(rows) == 3, (width, text, rows)
        starts = [r["text"] for r in rows]
        assert max(starts) - min(starts) < 0.6, (width, text, starts)
        assert all(r["inside"] and r["side"] <= 0 for r in rows), (width, text, rows)


def test_a_running_test_has_the_same_box_on_the_deck_page_as_on_home(running, visit) -> None:
    home, deck = visit("/", 360), visit("/decks/42", 360)
    for width, text in SIZES:
        _at(home, width, text)
        _at(deck, width, text)
        (there,) = home.evaluate(ROWS, "section.needs li[data-running-live]")
        (here,) = deck.evaluate(ROWS, "[data-running-live]")
        assert here == there, (width, text)
        assert here["button"][0] >= 44 or width >= 1280, (width, text, here)
    said = deck.locator("[data-running-live]").inner_text()
    assert "Test running: Forge has played 2 of 5 games." in said and "5 min so far" in said, said
    link = deck.locator("[data-running-live] a.btn")
    assert link.inner_text() == "Open the report"
    assert link.get_attribute("href") == "/history/reports/rep_wait"


@pytest.mark.parametrize("width", [360, 1280])
def test_a_report_shows_two_buttons_and_keeps_the_rest_under_more(visit, width: int) -> None:
    from playwright.sync_api import expect

    page = visit("/history/reports/r1", width)
    row = page.locator(".rv-acts")
    shown = "(e) => [...e.children].filter((c) => c.offsetWidth > 2).map((c) => c.innerText.trim())"
    assert row.evaluate(shown) == ["Open deck", "Deck history", "More"]
    more = row.locator("summary")
    more.click()
    menu = row.locator(".menu")
    assert [t.strip() for t in menu.locator("a, button").all_inner_texts()] == [
        "Download Markdown",
        "Download HTML page",
        "Copy as Markdown",
        "Delete…",
    ]
    for text in (2, 1):
        _at(page, width, text)
        box = menu.evaluate(
            "(e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, innerWidth]; }"
        )
        assert box[0] >= 0 and box[1] <= box[2], (text, box)
    menu.get_by_text("Copy as Markdown").click()
    expect(page.locator(".toast")).to_contain_text("Report copied as Markdown.")
    expect(menu).to_be_hidden()
    expect(more).to_be_focused()
    page.locator(".toast .close").click()
    more.click()
    menu.get_by_text("Delete…").click()
    expect(page.locator("#rep-del")).to_be_visible()
    expect(menu).to_be_hidden()
    page.locator("#rep-del").get_by_text("Keep it").click()
    expect(more).to_be_focused()


@pytest.mark.parametrize("leave", ["Keep it", "Escape"])
def test_delete_opened_by_its_address_gives_the_focus_back_to_more(visit, leave: str) -> None:
    from playwright.sync_api import expect

    page = visit("/history/reports/r1?box=delete", 360)
    box = page.locator("#rep-del")
    expect(box).to_be_visible()
    if leave == "Escape":
        page.keyboard.press("Escape")
    else:
        box.get_by_text(leave).click()
    expect(box).to_be_hidden()
    expect(page.locator(".rv-acts summary")).to_be_focused()


def test_a_refused_copy_from_the_menu_says_so(visit) -> None:
    from playwright.sync_api import expect

    page = visit("/history/reports/r1", 360)
    page.evaluate(
        "() => { document.execCommand = () => false;"
        " Object.defineProperty(navigator, 'clipboard', {value: undefined, configurable: true}); }"
    )
    page.locator(".rv-acts summary").click()
    page.locator(".rv-acts .menu").get_by_text("Copy as Markdown").click()
    expect(page.locator(".toast")).to_contain_text("The browser refused to copy. Select the text")


@pytest.mark.parametrize("width", [320, 412, 1280])
def test_scan_names_typing_once_as_its_tab(visit, width: int) -> None:
    page = visit("/scan", width)
    page.locator(".controls").wait_for()
    assert page.locator(".scan").get_by_text("Type", exact=True).count() == 1
    assert page.locator("[role=tab][data-tab=type]").inner_text() == "Type"
