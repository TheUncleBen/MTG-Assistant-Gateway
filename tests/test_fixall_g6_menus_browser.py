from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from .test_row_menus_browser import DECK, box, browser, pick, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import expect, open_page, settled

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

RECT = "e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; }"
ICON = "b => b.querySelector('svg') ? b.querySelector('svg').innerHTML : ''"
NAMED = """n => { const d = document.createElement('i');
  d.appendChild(window.MtgMenu.icon(n)); return d.firstChild.innerHTML; }"""


def _package(id_: str, name: str) -> dict[str, str]:
    return {"id": id_, "name": name, "line": "alice · 3 cards", "budget": "$", "formats": "Modern"}


@contextmanager
def _packages(browser, rows, query: str) -> Iterator[Any]:
    body = json.dumps(
        {"ok": True, "packages": [_package("777", "Ghost ramp"), _package("778", "Burn")], "more": False}
    )
    with at(browser, rows, "/lists") as page:
        page.route("**/decks/api/packages**", lambda r: r.fulfill(content_type="application/json", body=body))
        open_page(page, f"{rows[0].base}/decks?show=packages{query}")
        page.wait_for_function("() => /package/.test(document.querySelector('#decks-total')?.textContent)")
        settled(page)
        yield page


@pytest.mark.parametrize(
    ("query", "shown", "words"),
    [
        ("", ["777", "778"], ""),
        ("&q=ghost", ["777"], ""),
        ("&q=RAMP", ["777"], ""),
        ("&q=nothing", [], "No packages matching “nothing”."),
        ("&c=W", [], "No packages match these filters."),
    ],
)
def test_the_filters_of_my_decks_hide_packages_too(
    browser, rows, query: str, shown: list[str], words: str
) -> None:
    with _packages(browser, rows, query) as page:
        seen = page.locator("li.deck.pkg:visible").evaluate_all(
            "es => es.map(e => e.getAttribute('data-deck-id')).sort()"
        )
        assert seen == shown
        n = len(shown)
        assert page.locator("#decks-total").inner_text() == f"{n} package{'' if n == 1 else 's'}"
        empty = page.locator("#pk-empty")
        assert (empty.inner_text() if n == 0 else words) == words
        assert n == 0 or empty.count() == 0 or empty.is_hidden()


def test_typing_in_the_filter_hides_and_shows_packages(browser, rows) -> None:
    with _packages(browser, rows, "") as page:
        field = page.locator("main input[name=q]:visible").first
        field.fill("burn")
        field.press("Enter")
        expect(page.locator("li.deck.pkg[data-deck-id='777']")).to_be_hidden()
        expect(page.locator("li.deck.pkg[data-deck-id='778']")).to_be_visible()
        expect(page.locator("#decks-total")).to_have_text("1 package")


def test_the_gateway_sends_the_shown_name_of_a_decks_format(rows) -> None:
    import httpx

    server, sid = rows
    got = httpx.get(f"{server.base}/api/decks/mine", cookies={"mtg_session": sid}).json()["decks"]
    assert {d["format_label"] for d in got} >= {"Commander"}


@pytest.mark.parametrize("where", ["tile", "deck"])
def test_clone_in_a_menu_sends_a_number(browser, rows, where: str) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        sent: list[str] = []

        def hold(route) -> None:
            sent.append(route.request.post_data or "")
            route.fulfill(content_type="text/html", body="<title>made</title>")

        page.route("**/decks/42/clone", hold)
        for _ in range(2):
            pick(page, DECK, "Clone deck")
            page.wait_for_function("() => document.title === 'made'")
            open_page(page, f"{rows[0].base}/decks?folder=503")
        numbers = [re.search(r"menu_id=([0-9a-f]{24})", s) for s in sent]
        assert len(numbers) == 2 and all(numbers), sent
        assert numbers[0].group(1) != numbers[1].group(1)


@pytest.mark.parametrize("scale", [1, 2])
def test_every_field_of_the_price_alert_box_has_its_unit_inside(browser, rows, scale: int) -> None:
    with at(browser, rows, "/watchlist", 412, 860) as page:
        pick(page, "#wr-w_one", "Price alert…")
        if scale == 2:
            grow(page)
        fields = box(page).locator(".field:has(input)")
        assert fields.count() == 5
        for i, unit in enumerate(("%", "%", "%", "$", "$")):
            field = fields.nth(i)
            assert "(" not in field.locator("label").inner_text()
            assert field.locator(".unit").inner_text() == unit
            sign, edge = field.locator(".unit").evaluate(RECT), field.locator("input").evaluate(RECT)
            assert sign[0] >= edge[0] and sign[2] <= edge[2] and sign[1] >= edge[1] - 1, (sign, edge)
        gaps = fields.evaluate_all(
            "es => es.slice(1).map((e, i) => Math.round(e.getBoundingClientRect().top - "
            "es[i].getBoundingClientRect().bottom))"
        )
        assert len(set(gaps)) == 1, gaps


def test_the_main_button_of_a_box_has_the_picture_of_its_verb(browser, rows) -> None:
    with at(browser, rows, "/decks?folder=503") as page:
        pictures = {n: page.evaluate(NAMED, n) for n in ("check", "folder")}
        pick(page, DECK, "Rename…")
        assert box(page).locator(".acts .primary").evaluate(ICON) == pictures["check"]
        page.keyboard.press("Escape")
        pick(page, DECK, "Move to folder…")
        expect(box(page).locator(".acts .primary")).to_have_text("Move")
        assert box(page).locator(".acts .primary").evaluate(ICON) == pictures["folder"]
        open_page(page, f"{rows[0].base}/decks")
        for words, picture in (("Rename", "check"), ("Move", "folder")):
            pick(page, "li.folder[data-folder-id='504']", words)
            main = box(page).locator(".acts .primary")
            main.wait_for()
            assert main.evaluate(ICON) == pictures[picture], words
            page.keyboard.press("Escape")
            box(page).wait_for(state="detached")


@pytest.mark.parametrize("known", [True, False])
def test_move_to_folder_on_home_has_the_decks_folder_chosen(browser, rows, known: bool) -> None:
    server, _ = rows
    with at(browser, rows, "/decks/42") as page:
        open_page(page, f"{server.base}/")
        tile = page.locator(".recent .rd[data-deck-id='42']")
        tile.wait_for()
        if not known:
            tile.evaluate("e => e.removeAttribute('data-folder')")
        tile.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Move to folder…").click()
        chosen = box(page).locator("input[type=radio]:checked")
        chosen.wait_for(state="attached")
        assert chosen.get_attribute("value") == "503"
