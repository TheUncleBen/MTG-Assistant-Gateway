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
        field.fill("Sample Commander Deck")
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


def test_enter_held_down_stops_at_the_question(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if r.method == "POST" else None)
        page.locator("[data-new-folder]").first.click()
        box(page).locator("input[type=text]").first.fill("Held")
        sent.clear()
        page.keyboard.down("Enter")
        box(page).locator(".acts .primary", has_text="Create").wait_for()
        redrawn(page)
        for _ in range(6):
            page.keyboard.down("Enter")
            redrawn(page)
        page.keyboard.up("Enter")
        assert [u for u in sent if u.endswith("/folders")] == [] and box(page).is_visible()


def test_enter_sends_no_red_form(browser, rows) -> None:
    with at(browser, rows, "/decks/42") as page:
        sent: list[str] = []
        page.route("**/decks/42/delete", lambda r: (sent.append(r.request.method), r.fulfill(status=204)))
        page.locator(".banner .deckmenu").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Delete").first.click()
        field = page.locator("input[data-typed]:visible")
        field.fill(field.get_attribute("data-typed") or "")
        field.press("Enter")
        redrawn(page)
        assert sent == [] and field.is_visible()
        page.evaluate(
            """() => { const f = document.createElement('form'), i = document.createElement('input');
              const b = document.createElement('button'); b.textContent = 'Save'; f.append(i, b);
              f.addEventListener('submit', (e) => { e.preventDefault(); window.__saved = true; });
              document.activeElement.closest('.mtgbox').querySelector('.body').append(f); i.focus(); }"""
        )
        page.keyboard.press("Enter")
        assert page.evaluate("window.__saved === true")


def test_enter_held_down_stops_at_a_question_outside_a_box(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate(
            """() => { const a = document.createElement('button'), b = document.createElement('button');
              window.__asked = window.__gone = 0; a.textContent = 'Delete'; b.textContent = 'Yes';
              a.onclick = () => { window.__asked++; a.after(b); b.focus(); };
              b.onclick = () => { window.__gone++; };
              document.querySelector('main').prepend(a); a.focus(); }"""
        )
        for _ in range(5):
            page.keyboard.down("Enter")
            redrawn(page)
        assert page.evaluate("[window.__asked, window.__gone]") == [1, 0]
        page.keyboard.up("Enter")
        page.keyboard.press("Enter")
        assert page.evaluate("window.__gone") == 1


def test_enter_held_on_clone_deck_opens_the_box_and_copies_nothing(browser, rows) -> None:
    with at(browser, rows, "/decks/42", 1280, 800) as page:
        sent: list[str] = []
        page.route("**/decks/42/clone", lambda r: (sent.append(r.request.method), r.fulfill(status=204)))
        opener = page.locator("button:visible, a:visible", has_text="Clone deck").first
        opener.focus()
        page.keyboard.down("Enter")
        box(page).locator("input[type=text]").first.wait_for()
        for _ in range(8):
            page.keyboard.down("Enter")
            redrawn(page)
        page.keyboard.up("Enter")
        assert sent == []
        box(page).locator("input[type=text]").first.press("Enter")
        poll(page, lambda: len(sent) == 1)
