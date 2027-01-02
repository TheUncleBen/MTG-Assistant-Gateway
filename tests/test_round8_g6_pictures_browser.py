from __future__ import annotations

import re

import pytest

from mtg_gateway import theme

from .test_row_menus_browser import BREWS, DECK, FOLDER, browser, rows
from .test_viewer_menus_printings_browser import at
from .waits import open_page, redrawn

__all__ = ["browser", "rows"]

SHARED = ("search", "card", "newtab", "moveto", "up", "down", "eye", "eye-off", "swap", "bookmark")
DRAWN = "(e) => { const s = e.querySelector('svg'); return s ? s.innerHTML : ''; }"
DRAW = "(n) => window.MtgMenu.icon(n).innerHTML"


def row_pictures(page, opener) -> dict[str, str]:
    opener.click()
    page.locator(".ctxmenu").wait_for()
    got = page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll('.ctxmenu [role=menuitem]')]
          .map((e) => [e.textContent.trim(), (e.querySelector('svg') || {}).innerHTML || '']))"""
    )
    page.keyboard.press("Escape")
    page.locator(".ctxmenu").wait_for(state="detached")
    return got


def test_the_scripts_draw_the_pictures_of_the_shared_set(browser, rows) -> None:
    same = """([n, svg]) => { const s = document.createElement('div'); s.innerHTML = svg;
      return window.MtgMenu.icon(n).innerHTML === s.firstElementChild.innerHTML; }"""
    with at(browser, rows, "/decks") as page:
        for name in SHARED:
            assert page.evaluate(same, [name, f"<svg>{theme.ICONS[name]}</svg>"]), name


def test_each_row_of_a_deck_and_folder_menu_has_the_picture_of_its_meaning(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        deck = row_pictures(page, page.locator(f"{DECK} .kebab").first)
        open_page(page, page.url.split("?")[0])
        folder = row_pictures(page, page.locator(f"{FOLDER} .kebab").first)
        draw = {n: page.evaluate(DRAW, n) for n in (*SHARED, "external", "decks")}
    assert deck["Open"] == draw["decks"]
    assert deck["Open in a new tab"] == folder["Open in a new tab"] == draw["newtab"]
    assert deck["Open on Archidekt"] == folder["Open on Archidekt"] == draw["external"]
    assert deck["Move to folder…"] == folder["Move to folder…"] == draw["moveto"]
    assert deck["Compare with…"] == draw["swap"]
    assert deck.get("Watch deck price", draw["eye"]) == draw["eye"]


def test_the_menu_of_a_card_opens_with_a_card_and_watches_with_an_eye(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """() => window.MtgCardMenu.open(
              { name: 'Test Card', onOpen() {}, watch: { onWatch() {} } }, 20, 90)"""
        )
        page.locator(".ctxmenu").wait_for()
        row = page.locator(".ctxmenu [role=menuitem]")
        assert row.filter(has_text="Open card").evaluate(DRAWN) == page.evaluate(DRAW, "card")
        assert row.filter(has_text="Watch this card").evaluate(DRAWN) == page.evaluate(DRAW, "eye")


@pytest.mark.parametrize(
    ("words", "picture"),
    [
        ("Stop watching", "eye-off"),
        ("Watch card", "eye"),
        ("Move", "moveto"),
        ("Review the entry", "proposals"),
    ],
)
def test_the_main_button_of_a_box_has_the_picture_of_its_meaning(browser, rows, words, picture) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """(words) => { const b = window.MtgBox;
              b.open({ title: 'Box', body: document.createElement('p'),
                actions: [b.button(words, 'primary')] }); }""",
            words,
        )
        redrawn(page)
        got = page.locator(".mtgbox-scrim .acts .primary").evaluate(DRAWN)
        assert got == page.evaluate(DRAW, picture)


def test_the_search_panel_keeps_the_eye_for_watching() -> None:
    from mtg_gateway import searchpanel

    source = searchpanel.__file__
    with open(source, encoding="utf-8") as f:
        assert not re.search(r"icon\([\"']eye", f.read())
