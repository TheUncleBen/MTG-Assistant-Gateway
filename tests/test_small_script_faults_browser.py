from __future__ import annotations

import re

import pytest

from . import glued_runs as G
from . import ui_matrix as M
from .test_layout_checks_browser import pages  # noqa: F401
from .test_overflow_sweep_browser import server  # noqa: F401
from .waits import open_page, resize

pytest.importorskip("playwright")


def test_the_slash_key_opens_the_search_without_a_drawing_context(pages) -> None:  # noqa: F811
    first = pages("/decks", 1280)
    page = first.context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script("HTMLCanvasElement.prototype.getContext = () => null")
    open_page(page, first.url, timeout=30_000)
    page.keyboard.press("/")
    assert page.evaluate("() => document.activeElement.id") == "site-q"
    assert errors == []


@pytest.mark.parametrize("path", ["/decks/42", "/admin/settings", "/install?for=chatgpt", "/history/models"])
def test_a_shortened_button_is_named_by_the_words_it_shows(pages, path: str) -> None:  # noqa: F811
    page = pages(path, 320 if path == "/decks/42" else 360, scale=2)
    page.evaluate(G.STILL)
    shown = page.locator("a, button").filter(has=page.locator(".sw-s")).filter(visible=True)
    count = shown.count()
    assert count or path != "/decks/42"
    for i in range(count):
        control = shown.nth(i)
        visible, full = control.evaluate(
            """(e) => { const s = e.querySelector('.sw-s'), c = e.cloneNode(true);
              c.querySelectorAll('.sr-only, svg').forEach((x) => x.remove());
              return [c.textContent.trim(), s.nextElementSibling.textContent]; }"""
        )
        name = re.search(r'"((?:[^"\\]|\\.)*)"', control.aria_snapshot())
        assert name and visible in name.group(1), (visible, control.aria_snapshot())
        assert full in (control.get_attribute("title") or ""), full
        assert (full, visible) in {(a, b) for _, a, b in M.SHORT_WORDS}


def test_a_button_that_grows_back_loses_its_short_name(pages) -> None:  # noqa: F811
    page = pages("/decks/42", 320, scale=2)
    page.evaluate(G.STILL)
    assert page.locator(".sw-s").count()
    resize(page, {"width": 1920, "height": 1000})
    page.wait_for_function("() => !document.querySelector('.sw-s')", timeout=3_000)
    left = page.evaluate("() => document.querySelectorAll('[aria-labelledby^=sw-], [data-sw]').length")
    assert left == 0


def test_enter_in_a_one_line_box_marks_save_busy(pages) -> None:  # noqa: F811
    page = pages("/admin/settings", 1280)
    page.route(
        "**/admin/settings*", lambda r: r.fulfill(status=204) if r.request.method == "POST" else r.continue_()
    )
    page.evaluate(
        """() => { const t = document.querySelector('#f-server_name');
          for (let d = t; d; d = d.parentElement) if (d.tagName === 'DETAILS') d.open = true; }"""
    )
    page.locator("#f-server_name").focus()
    page.keyboard.type(" two")
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelector('#f-server_name').form.querySelector('[type=submit]')"
        ".getAttribute('aria-busy') === 'true'",
        timeout=3_000,
    )


def test_enter_in_the_deck_name_saves_it_at_once(pages) -> None:  # noqa: F811
    page = pages("/decks/42/settings", 1280)
    with page.expect_request(lambda r: r.method == "POST" and "/settings" in r.url, timeout=3_000):
        page.locator("#name").focus()
        page.keyboard.type(" two")
        page.keyboard.press("Enter")
    assert page.evaluate("() => document.activeElement.id") == "name"


def test_undo_works_after_pasting_text_with_a_line_break(pages) -> None:  # noqa: F811
    page = pages("/decks/42/settings", 1280)
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    page.evaluate("() => navigator.clipboard.writeText('one\\ntwo')")
    box = page.locator("#name")
    before = box.input_value()
    box.focus()
    page.keyboard.press("End")
    page.keyboard.press("Control+v")
    assert box.input_value() == before + "one two"
    page.keyboard.press("Control+z")
    assert box.input_value() == before


MARKED = """() => [...document.querySelectorAll('.has-btn-row')].map((p) =>
  [p.className, !!p.querySelector(':scope > .btn-row')])"""


def test_a_widened_row_drops_the_mark_of_a_button_on_its_own_line(pages) -> None:  # noqa: F811
    page = pages("/collection", 360, scale=2)
    page.evaluate(G.STILL)
    resize(page, {"width": 1280, "height": 1000})
    page.evaluate(G.STILL)
    assert [name for name, holds in page.evaluate(MARKED) if not holds] == []
