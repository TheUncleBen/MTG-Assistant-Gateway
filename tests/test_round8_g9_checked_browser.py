from __future__ import annotations

import json

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_extras_browser import server
from .test_kept_decksettings_browser import settings_page
from .test_round8_g9_settings_browser import SETTINGS, commander, press, said
from .test_suggest_browser import Server
from .waits import poll

pytest.importorskip("playwright")

__all__ = ["commander", "server"]

BOTH = """() => {
  const li = document.querySelector("#catform li[data-name='Ramp']");
  const name = li.querySelector("input[type=text]");
  name.value = "Mana";
  li.querySelector("input[name^=not_in_price_]").checked = true;
  name.dispatchEvent(new Event("change", {bubbles: true}));
}"""


def _ramp(server: Server) -> dict:
    return next(c for c in server.ark.decks[42]["categories"] if c["name"] in ("Ramp", "Mana"))


def test_undo_twice_leaves_a_switch_that_another_page_set(commander: Server) -> None:
    ramp = _ramp(commander)
    with settings_page(commander) as (page, _errors):
        page.evaluate(BOTH)
        poll(page, lambda: (ramp["name"], ramp["includedInPrice"]) == ("Mana", False))
        page.locator(".toast").last.locator("button", has_text="Undo").wait_for()
        press(page, "Undo")
        poll(page, lambda: (ramp["name"], ramp["includedInPrice"]) == ("Ramp", True))
        said(page, "Undone on Archidekt")
        ramp["includedInPrice"] = False
        commander.ark.bump(42)
        press(page, "Undo")
        poll(page, lambda: ramp["name"] == "Mana")
        page.locator("#catform li[data-name='Mana']").wait_for()
        page.locator(".toast").last.locator("button", has_text="Undo").wait_for()
        press(page, "Undo")
        poll(page, lambda: ramp["name"] == "Ramp")
        assert ramp["includedInPrice"] is False


def test_the_delete_forms_know_the_names_after_a_save_on_the_same_page(commander: Server) -> None:
    ramp = _ramp(commander)
    with settings_page(commander) as (page, _errors):
        name = page.locator("#catform li[data-name='Ramp'] input[type=text]")
        name.fill("Mana")
        name.press("Enter")
        poll(page, lambda: ramp["name"] == "Mana")
        page.locator("#catform li[data-name='Mana']").wait_for()
        assert page.locator(f"#catdel input[name=was_name_{ramp['id']}]").input_value() == "Mana"
        shown = page.locator("button[form=catunused]")
        listed = json.loads(shown.get_attribute("data-names")) if shown.count() else []
        assert json.loads(page.locator("#catunused input[name=unused_names]").input_value()) == listed


@pytest.mark.parametrize("lost", [True, False])
def test_a_name_that_may_have_gone_through_is_not_marked_wrong(commander: Server, lost: bool) -> None:
    with settings_page(commander) as (page, _errors):
        was = page.locator("#ds-main input[name=was_name]").input_value()
        told = {
            "ok": False,
            "message": "Archidekt had a problem answering.",
            **({"lost": True} if lost else {}),
        }
        page.route(
            SETTINGS,
            lambda r: r.fulfill(status=400, json=told) if r.request.method == "POST" else r.continue_(),
        )
        field = page.locator("#ds-main textarea[name=name]")
        field.fill(was + " two")
        field.press("Enter")
        said(page, "What you typed is still in its field" + ("." if lost else ", not saved."))
        assert (field.get_attribute("aria-invalid") == "true") is not lost
