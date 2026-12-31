from __future__ import annotations

from typing import Any

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_extras_browser import _chromium, _link, _open_from_deck_menu, _page, _wait_names, server
from .test_kept_decksettings_browser import settings_page
from .test_lost_answers_browser import WAIT
from .waits import expect, open_page

pytest.importorskip("playwright")

__all__ = ["server"]


@pytest.fixture
def extras(server: Any) -> Any:
    sid = _link(server)
    exe = _chromium()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        open_page(page, f"{server.base}/decks/42?view=text")
        yield page
        assert errors == [], errors
        browser.close()


def test_the_package_name_field_has_the_magnifier(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Add a package…", "package")
    field = box.locator(".ui-search:has(#dx-pkq)")
    expect(field.locator("svg")).to_have_count(1)
    assert box.locator("label[for=dx-pkq]").inner_text() == "Package name"


def test_a_filter_typed_just_before_a_chip_is_used(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Add a package…", "package")
    _wait_names(extras, box, ["Golgari staples"])
    asked: list[str] = []
    extras.on("request", lambda r: asked.append(r.url))
    extras.evaluate(
        """() => { const q = document.querySelector('#dx-pkq'); q.value = 'shocks';
          q.dispatchEvent(new Event('input', {bubbles: true}));
          document.querySelector('.ui-chip[data-whose=all]').click(); }"""
    )
    _wait_names(extras, box, ["Amy shocks"])
    assert "shocks" in next(u for u in asked if "package" in u)


def test_a_typed_package_link_takes_the_tick_off_the_list(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Add a package…", "package")
    _wait_names(extras, box, ["Golgari staples"])
    box.locator("input[type=radio]").first.check(force=True)
    box.locator("[name=package]").fill("https://archidekt.com/decks/990099")
    expect(box.locator("input[type=radio]:checked")).to_have_count(0)


def test_the_registration_box_reads_well(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Registration PDF…", "pdf")
    want = "() => new Date().toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'})"
    assert box.locator("[name=date]").input_value() == extras.evaluate(want)
    mark = box.get_by_text("No change on Archidekt")
    above = box.locator("p", has_text="category.").first
    assert mark.bounding_box()["y"] >= above.bounding_box()["y"] + above.bounding_box()["height"] - 1


def test_one_word_of_a_report_is_one_word(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Deck help…", "help")
    area = box.locator("textarea[data-words]").first
    area.fill("wrong")
    expect(box.locator("[data-words-count]").first).to_have_text("1 word (10 to 200)")
    area.fill("wrong card")
    expect(box.locator("[data-words-count]").first).to_have_text("2 words (10 to 200)")


def test_a_setting_that_may_be_stored_is_not_called_unsaved(server: Any) -> None:
    with settings_page(server) as (page, _errors):
        page.route("**/api/v1/saves/**", lambda r: r.abort("connectionreset"))
        page.route(
            "**/decks/42/settings",
            lambda r: r.abort("connectionreset") if r.request.method == "POST" else r.continue_(),
        )
        field = page.locator("textarea#name")
        field.fill("Another name")
        field.press("Tab")
        said = page.get_by_text("What you typed is still in its field").first
        said.wait_for(timeout=WAIT)
        assert "not saved" not in said.inner_text(), said.inner_text()
        assert field.get_attribute("aria-invalid") is None
