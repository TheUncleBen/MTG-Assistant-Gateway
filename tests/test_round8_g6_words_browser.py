from __future__ import annotations

import json
import re

import pytest

from .test_round8_g6_boxes_browser import FOLDER, box, pick
from .test_round8_g6_cards_browser import PHONE
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow, picker, site
from .waits import expect, redrawn

__all__ = ["browser", "rows", "site"]


def test_the_menu_of_a_change_says_that_reject_asks_again(browser, rows) -> None:
    with at(browser, rows, "/proposals") as page:
        page.locator(".kebab").first.click()
        words = page.locator(".ctxmenu [role=menuitem]").all_inner_texts()
        assert "Reject…" in words and "Reject" not in words


def test_a_refused_copy_says_what_to_do(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """() => { document.execCommand = () => false;
              Object.defineProperty(navigator, 'clipboard', { value: undefined });
              window.MtgMenu.copyAndSay('x', 'Copied.'); }"""
        )
        expect(page.locator(".toast")).to_contain_text("Select the text or the address and copy it yourself.")


def test_the_delete_folder_box_names_the_snapshot_once(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        contents = {"ok": True, "name": "Box", "decks": 2, "packages": 0, "folders": 0}
        page.route(
            re.compile(r".*/folders/\d+/contents$"),
            lambda r: r.fulfill(content_type="application/json", body=json.dumps(contents)),
        )
        pick(page, FOLDER, "Delete")
        box(page).locator("ul").first.wait_for()
        assert box(page).locator(".body").inner_text().count("snapshot under History") == 1
        assert "makes the snapshot" not in box(page).locator(".body").inner_text()


@pytest.mark.parametrize(("extra", "words"), [(", deck: true", "In the deck now"), ("", "Shown now")])
def test_the_printing_in_use_is_named_alike_on_its_tile_and_beside_it(browser, site, extra, words) -> None:
    with at(browser, site, "/decks/42", 1280, 800) as page:
        picker(page, extra)
        tile = page.locator(".pptile.current")
        tile.wait_for()
        expect(tile.locator(".ppmark")).to_have_text(words)
        tile.evaluate("(e) => e.click()")
        expect(page.locator(".pppreview .ppmine")).to_have_text(words)


@pytest.mark.parametrize("big", [False, True])
def test_paste_a_list_is_as_high_as_its_content_on_a_phone(browser, rows, big: bool) -> None:
    with at(browser, rows, "/decks", 360, 780, **PHONE) as page:
        if big:
            grow(page)
        page.evaluate(
            """() => { const b = window.MtgBox, p = document.createElement('p'); p.textContent = 'One line.';
              b.open({ title: 'Paste a list', wide: true, body: p,
                actions: [b.button('Check', 'primary')] }); }"""
        )
        redrawn(page)
        room = box(page).evaluate(
            """(e) => e.querySelector('.acts').getBoundingClientRect().top
              - e.querySelector('.body p').getBoundingClientRect().bottom"""
        )
        assert room <= 40
