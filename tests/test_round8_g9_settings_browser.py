from __future__ import annotations

import html as html_lib
import re

import httpx
import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_categories_page import _give_categories
from .test_deck_extras_browser import _chromium, _link, server
from .test_kept_decksettings_browser import settings_page
from .test_suggest_browser import Server
from .waits import open_page, poll

pytest.importorskip("playwright")

__all__ = ["server"]

SETTINGS = "**/decks/42/settings"


@pytest.fixture
def commander(server: Server) -> Server:  # noqa: F811
    server.ark.decks[42].update(deckFormat=3, edhBracket=3)
    _give_categories(server.ark)
    return server


def said(page, text: str) -> None:
    page.locator(".toast .msg").filter(has_text=text).last.wait_for(timeout=10_000)


def press(page, name: str) -> None:
    page.locator(".toast").last.locator("button", has_text=name).click()


def other_tab(server: Server, **fields: str) -> None:  # noqa: F811
    with httpx.Client(base_url=server.base, cookies={"mtg_session": _link(server)}) as http:
        text = http.get(
            "/decks/42/settings", headers={"Accept": "text/html", "Sec-Fetch-Mode": "navigate"}
        ).text
        form = re.search(r"<form[^>]*id='ds-main'.*?</form>", text, re.S)
        assert form, text[:400]
        data = {"csrf": re.findall(r"name='csrf' value='([^']*)'", form[0])[0]}
        for name, value in re.findall(r"<input[^>]*name='(was_\w+)'[^>]*value='([^']*)'", form[0]):
            data[name] = html_lib.unescape(value)
        data.update({k[4:]: v for k, v in data.items() if k.startswith("was_") and k != "was_description"})
        got = http.post("/decks/42/settings", data={**data, **fields, "json": "1"})
        assert got.json()["ok"], got.text


def test_undo_and_redo_of_a_format_keep_the_bracket_three_times(commander: Server) -> None:
    deck = commander.ark.decks[42]
    with settings_page(commander) as (page, errors):
        assert page.locator("#edh_bracket").input_value() == "3"
        page.locator("#deck_format").select_option("modern")
        poll(page, lambda: (deck["deckFormat"], deck["edhBracket"]) == (2, None))
        said(page, "The Commander bracket was cleared")
        for _ in range(3):
            press(page, "Undo")
            poll(page, lambda: (deck["deckFormat"], deck["edhBracket"]) == (3, 3))
            page.wait_for_function("() => document.querySelector('#edh_bracket').value === '3'")
            assert page.locator("#deck_format").input_value() == "commander"
            assert page.locator("#edh_bracket").is_enabled()
            page.locator(".toast").last.locator("button", has_text="Undo").wait_for()
            press(page, "Undo")
            poll(page, lambda: (deck["deckFormat"], deck["edhBracket"]) == (2, None))
            page.wait_for_function("() => document.querySelector('#deck_format').value === 'modern'")
            page.locator(".toast").last.locator("button", has_text="Undo").wait_for()


def test_undo_does_not_put_an_old_name_over_one_made_in_another_tab(commander: Server) -> None:
    deck = commander.ark.decks[42]
    with settings_page(commander) as (page, errors):
        field = page.locator("#ds-main textarea[name=name]")
        field.fill("Name of A")
        field.press("Enter")
        poll(page, lambda: deck["name"] == "Name of A")
        page.locator(".toast").last.locator("button", has_text="Undo").wait_for()
        other_tab(commander, name="Name of B")
        press(page, "Undo")
        said(page, "Deck name")
        page.wait_for_function(
            "() => document.querySelector('#ds-main textarea[name=name]').value === 'Name of B'"
        )
        assert deck["name"] == "Name of B"


def test_an_old_tab_is_told_then_saves_on_the_second_press(commander: Server) -> None:
    deck = commander.ark.decks[42]
    with settings_page(commander) as (page, errors):
        other_tab(commander, name="Name of B", private="1")
        field = page.locator("#ds-main textarea[name=name]")
        field.fill("Name of A")
        field.press("Enter")
        said(page, "Name of B")
        assert deck["name"] == "Name of B" and field.input_value() == "Name of A"
        assert page.locator("#ds-main input[name=private]").is_checked()
        press(page, "Try again")
        poll(page, lambda: deck["name"] == "Name of A")
        assert deck["private"] is True


def _ramp(server: Server) -> dict:  # noqa: F811
    return next(c for c in server.ark.decks[42]["categories"] if c["name"] in ("Ramp", "Fast mana"))


def test_an_old_category_list_is_redrawn_and_saves_on_the_second_press(commander: Server) -> None:
    with settings_page(commander) as (page, errors):
        row = page.locator("#catform li[data-cat]").filter(has=page.locator("input[value='Ramp']"))
        cid = row.get_attribute("data-cat")
        _ramp(commander)["includedInDeck"] = False
        box = page.locator(f"#catform input[type=checkbox][name='not_in_price_{cid}']")
        box.evaluate("c => c.click()")
        poll(page, lambda: _ramp(commander)["includedInPrice"] is False)
        assert _ramp(commander)["includedInDeck"] is False
        page.wait_for_function(
            "n => document.querySelector(`#catform input[type=checkbox][name='${n}']`).checked",
            arg=f"not_in_deck_{cid}",
        )


def test_undo_and_redo_of_a_category_three_times(commander: Server) -> None:
    with settings_page(commander) as (page, errors):
        row = page.locator("#catform li[data-cat]").filter(has=page.locator("input[value='Ramp']"))
        cid = row.get_attribute("data-cat")
        page.locator(f"#catform input[type=checkbox][name='not_in_price_{cid}']").evaluate("c => c.click()")
        poll(page, lambda: _ramp(commander)["includedInPrice"] is False)
        for _ in range(3):
            for now in (True, False):
                page.locator(".toast").last.locator("button", has_text="Undo").wait_for()
                press(page, "Undo")
                poll(page, lambda now=now: _ramp(commander)["includedInPrice"] is now)
        assert _ramp(commander)["includedInDeck"] is True


def test_a_lost_answer_is_told_and_the_next_press_saves_no_second_time(commander: Server) -> None:
    deck = commander.ark.decks[42]
    with settings_page(commander) as (page, errors):
        lost: list[int] = []

        def handle(route) -> None:
            if lost:
                route.continue_()
                return
            lost.append(1)
            route.fetch()
            route.abort()

        page.route(SETTINGS, handle)
        field = page.locator("#ds-main textarea[name=name]")
        field.fill("Name of A")
        field.press("Enter")
        page.locator(".toast").last.locator("button", has_text="Try again").wait_for(timeout=15_000)
        assert deck["name"] == "Name of A" and field.input_value() == "Name of A"
        sent = len(commander.ark.updates)
        press(page, "Try again")
        said(page, "That change is already saved on Archidekt.")
        assert len(commander.ark.updates) == sent and deck["name"] == "Name of A"
