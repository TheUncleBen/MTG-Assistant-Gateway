from __future__ import annotations

import json
import re

import pytest

from .test_row_menus_browser import BREWS, DECK, FOLDER, box, browser, pick, rows
from .test_viewer_menus_printings_browser import at
from .waits import poll, redrawn

__all__ = ["browser", "rows"]

RENAME = re.compile(r".*/decks/api/(decks|folders)/\d+/rename$")


def sent_by(page) -> list[dict]:
    sent: list[dict] = []

    def answer(route) -> None:
        sent.append(json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json", body='{"ok": false, "message": "Kept."}')

    page.route(RENAME, answer)
    return sent


@pytest.mark.parametrize("where", ["menu of a deck", "menu of a folder", "deck page"])
def test_enter_saves_in_the_rename_box(browser, rows, where: str) -> None:
    with at(
        browser, rows, "/decks/42" if where == "deck page" else BREWS if "deck" in where else "/decks"
    ) as page:
        sent = sent_by(page)
        if where == "deck page":
            page.locator(".banner .deckmenu").click()
            page.locator(".ctxmenu [role=menuitem]", has_text="Rename").first.click()
        else:
            pick(page, DECK if "deck" in where else FOLDER, "Rename")
        field = box(page).locator("input[type=text]")
        field.fill("A new name")
        field.press("Enter")
        poll(page, lambda: len(sent) == 1)
        assert sent[0]["name"] == "A new name"
        field.fill("")
        field.press("Enter")
        redrawn(page)
        assert len(sent) == 1


def test_enter_deletes_nothing(browser, rows) -> None:
    with at(browser, rows, BREWS) as page:
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        pick(page, DECK, "Delete")
        field = box(page).locator("#mb-typed")
        field.fill(field.get_attribute("placeholder"))
        sent.clear()
        field.press("Enter")
        redrawn(page)
        assert sent == [] and box(page).is_visible()


@pytest.mark.parametrize("second", ["input", "textarea"])
def test_enter_sends_nothing_where_a_box_has_two_fields(browser, rows, second: str) -> None:
    with at(browser, rows, "/decks") as page:
        pressed = """(second) => { const b = window.MtgBox, body = document.createElement('div');
          body.append(document.createElement('input'), document.createElement(second));
          window.__pressed = 0;
          b.open({ title: 'Two', body,
            actions: [b.button('Save', 'primary', () => { window.__pressed++; })] }); }"""
        page.evaluate(pressed, second)
        field = box(page).locator("input").first
        field.press("Enter")
        assert page.evaluate("window.__pressed") == 0
        box(page).locator(f"{second} >> nth=-1").evaluate("(e) => e.remove()")
        field.press("Enter")
        assert page.evaluate("window.__pressed") == 1
