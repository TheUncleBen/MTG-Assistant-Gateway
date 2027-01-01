from __future__ import annotations

from typing import Any

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_extras_browser import _chromium, _link, _open_from_deck_menu, _page, _wait_names, server
from .test_kept_decksettings_browser import settings_page
from .test_lost_answers_browser import WAIT
from .waits import expect, open_page, poll, quiet, resize, sized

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


def test_a_setting_that_was_stored_counts_as_saved_after_try_again(server: Any) -> None:
    with settings_page(server) as (page, _errors):
        lose = [True]
        page.route("**/api/v1/saves/**", lambda r: r.abort("connectionreset"))

        def take(route: Any) -> None:
            if route.request.method == "POST" and lose:
                lose.clear()
                route.fetch()
                route.abort("connectionreset")
            elif lose or route.request.method != "POST":
                route.continue_()
            else:
                route.fulfill(
                    status=400,
                    json={
                        "ok": False,
                        "error": "invalid",
                        "message": "The deck already has these details; nothing would change.",
                    },
                )

        page.route("**/decks/42/settings", take)
        field = page.locator("textarea#name")
        field.fill("Another name")
        field.press("Tab")
        page.get_by_text("What you typed is still in its field").first.wait_for(timeout=WAIT)
        with page.expect_response(lambda r: r.request.method == "POST"):
            page.locator("button", has_text="Try again").first.click()
        quiet(page)
        expect(page.get_by_text("not saved")).to_have_count(0)
        assert field.get_attribute("aria-invalid") is None


def test_a_filter_typed_just_before_load_more_is_used(extras: Any) -> None:
    box = _open_from_deck_menu(extras, "Add a package…", "package")
    _wait_names(extras, box, ["Golgari staples"])
    asked: list[str] = []
    extras.on("request", lambda r: asked.append(r.url))
    extras.evaluate(
        """() => { const q = document.querySelector('#dx-pkq'); q.value = 'shocks';
          q.dispatchEvent(new Event('input', {bubbles: true}));
          document.querySelector('.dx-more .btn').click(); }"""
    )
    poll(extras, lambda: any("q=shocks" in u for u in asked))
    quiet(extras)
    mine = [u for u in asked if "/decks/api/packages" in u]
    assert mine and all("q=shocks" in u for u in mine), mine


@pytest.mark.parametrize(
    ("row", "box_id", "button", "field"),
    [
        ("Deck help…", "help", "Review the request", "goals"),
        ("Report deck…", "report", "Send report", "message"),
    ],
)
def test_an_empty_field_of_a_deck_box_says_so_at_the_field(
    extras: Any, row: str, box_id: str, button: str, field: str
) -> None:
    box = _open_from_deck_menu(extras, row, box_id)
    box.locator(".acts button", has_text=button).click()
    expect(box.locator(".field-err")).to_be_visible()
    assert box.locator(f"[name={field}]").get_attribute("aria-invalid") == "true"


def test_the_empty_package_list_has_the_edge_of_a_field(extras: Any) -> None:
    extras.route(
        "**/decks/api/packages**",
        lambda r: r.fulfill(json={"ok": True, "packages": [], "more": False}),
    )
    box = _open_from_deck_menu(extras, "Add a package…", "package")
    box.locator(".tree .ui-empty").wait_for()
    edge = "(n) => getComputedStyle(n).borderTopColor"
    assert box.locator(".tree .ui-empty").evaluate(edge) == box.locator("#dx-pk").evaluate(edge)


def test_the_sentence_of_delete_this_deck_stands_level_with_its_button(server: Any) -> None:
    with settings_page(server) as (page, _errors):
        middle = "(n) => { const b = n.getBoundingClientRect(); return b.top + b.height / 2; }"
        lab, button = (page.locator(f"#ds-delete {s}").evaluate(middle) for s in (".lab", ".btn"))
        assert abs(lab - button) <= 2, (lab, button)


@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("root", ["100%", "200%"])
def test_built_in_stays_on_one_line(server: Any, width: int, root: str) -> None:
    with settings_page(server) as (page, _errors):
        page.evaluate(sized("(z) => { document.documentElement.style.fontSize = z; }"), root)
        resize(page, {"width": width, "height": 800})
        lines = page.locator(".fixed.muted", has_text="built").evaluate_all(
            """(all) => all.map((n) => { const r = document.createRange(); r.selectNodeContents(n);
            return new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size; })"""
        )
        assert lines and set(lines) == {1}, lines
