from __future__ import annotations

import json
import re

import pytest

from . import test_printing_picker_browser as picker
from .waits import open_page, settled, sized

pytest.importorskip("playwright")

PRINTS = re.compile(r"/scan/api/prints\?")
WORD = "Asmoranomardicadaistinaculdacar"

server = picker.server


def test_a_live_answer_shows_no_as_of_note(server: picker.Server) -> None:
    from playwright.sync_api import sync_playwright

    picker._chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, _ = picker._page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        picker._open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
        assert page.locator(".printpick .pptile").count() > 0
        assert not page.locator(".printpick .ppasof").is_visible()
        browser.close()


def test_a_long_name_on_a_printing_without_a_picture_stays_inside_its_box_at_large_text(
    server: picker.Server,
) -> None:
    from playwright.sync_api import sync_playwright

    picker._chromium()
    sid = server.sign_in_and_link()

    def pictureless(route) -> None:
        answer = route.fetch()
        data = answer.json()
        for card in data["cards"]:
            card.update({"name": WORD, "image_normal": "", "image_small": ""})
        route.fulfill(status=answer.status, content_type="application/json", body=json.dumps(data))

    with sync_playwright() as p:
        browser, page, _ = picker._page(p, server, sid, 360, touch=True, height=800)
        page.route(PRINTS, pictureless)
        open_page(page, f"{server.base}/decks/42?view=text")
        page.evaluate(
            sized("() => document.documentElement.style.setProperty('font-size', '28px', 'important')")
        )
        picker._open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
        settled(page)
        face = page.locator(".printpick .pptile .ph").first
        face.scroll_into_view_if_needed()
        seen = face.evaluate(
            "e => { const own = e.getBoundingClientRect(), r = document.createRange();"
            " r.selectNodeContents(e); const all = [...r.getClientRects()];"
            " return {lines: all.length, left: Math.min(...all.map(x => x.left)) - own.left,"
            " right: own.right - Math.max(...all.map(x => x.right)), text: e.textContent}; }"
        )
        assert seen["text"] == WORD
        assert seen["left"] >= -1 and seen["right"] >= -1, seen
        browser.close()
