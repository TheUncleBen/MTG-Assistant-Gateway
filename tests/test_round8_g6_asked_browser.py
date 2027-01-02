from __future__ import annotations

import pytest

from .test_alerts_center_browser import _alerts
from .test_row_menus_browser import browser, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import expect, redrawn, settled, sized

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

PHONE = {"has_touch": True, "is_mobile": True}


@pytest.fixture(autouse=True)
def without_waiting(rows) -> None:
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0


def _foot(page) -> list[dict]:
    page.locator(".fbtn.sp-open").first.click()
    redrawn(page)
    return page.evaluate(
        """() => [...document.querySelectorAll('.sp-sheet-foot > *')].filter((e) => e.offsetWidth)
          .map((e) => { const r = e.getBoundingClientRect();
            return { words: e.textContent, left: r.left, top: r.top, width: r.width, right: r.right,
              picture: !!e.querySelector('svg') }; })"""
    )


@pytest.mark.parametrize("path", ["/decks", "/cards"])
def test_a_lone_button_of_the_filters_sheet_keeps_its_own_width(browser, rows, path: str) -> None:
    with at(browser, rows, path, 360, 780, **PHONE) as page:
        (show,) = _foot(page)
        assert show["width"] < 180 and show["right"] > 340 and show["picture"], show
        x = page.locator(".sp-sheet-head .close")
        assert x.evaluate("(e) => getComputedStyle(e).borderTopWidth") == "0px"


def test_two_buttons_of_the_filters_sheet_are_equal_and_stack_with_the_main_one_on_top(browser, rows) -> None:
    with at(browser, rows, "/decks?q=zz", 360, 780, **PHONE) as page:
        clear, show = _foot(page)
        assert abs(clear["width"] - show["width"]) <= 1 and abs(clear["top"] - show["top"]) <= 1
        grow(page)
        show, clear = page.evaluate(
            """() => [...document.querySelectorAll('.sp-sheet-foot > *')].filter((e) => e.offsetWidth)
              .map((e) => e.getBoundingClientRect()).map((r) => [r.top, r.width])"""
        )
        assert show[0] < clear[0] and abs(show[1] - clear[1]) <= 1, (clear, show)


@pytest.mark.parametrize("path", ["/search", "/precons"])
def test_the_link_to_the_other_search_stands_beside_the_field_where_it_fits(browser, rows, path: str) -> None:
    with at(browser, rows, path, 960, 1000, **PHONE) as page:
        grow(page)
        settled(page)
        assert page.evaluate(
            """() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
              const a = r('.spanel .xlink'), b = r('.spanel .sp-name input');
              return a.top < b.bottom && a.bottom > b.top; }"""
        )


def test_a_message_of_success_is_marked_as_one(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        page.evaluate("() => window.MtgMenu.toast('Saved.', { ok: true })")
        expect(page.locator(".toast.ok")).to_contain_text("Saved.")


def test_the_copies_stepper_of_a_card_menu_is_the_one_of_every_page(browser, rows) -> None:
    with at(browser, rows, "/collection?view=grid") as page:
        page.locator("ul.collgrid li.c .kebab").first.click()
        expect(page.locator(".ctxmenu .steps.ui-step")).to_be_visible()


def test_a_button_is_measured_again_when_its_words_change(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        got = page.evaluate(
            """() => { const seen = []; document.addEventListener('mtg:short-words', (e) =>
                seen.push(e.detail && e.detail[0] && e.detail[0].textContent));
              const f = document.createElement('form');
              f.innerHTML = '<button data-busy-text="Testing…"><span>Run</span></button>';
              f.target = 'nowhere'; f.action = 'about:blank';
              document.body.append(f);
              window.addEventListener('submit', (e) => e.preventDefault());
              f.querySelector('button').click();
              return seen; }"""
        )
        assert "Testing…" in got, got


def test_an_emptied_alerts_page_looks_like_every_empty_page(browser, rows) -> None:
    _alerts(rows[0])
    with at(browser, rows, "/notifications") as page:
        page.evaluate(
            """() => [...document.querySelectorAll('main .al-list > *')]
              .filter((e) => /Waiting now/.test(e.textContent)).forEach((e) => e.replaceWith())"""
        )
        page.locator("main [data-al-all]", has_text="Clear all").first.click()
        again = page.locator(".mtgbox[role=dialog]:not([hidden]) .acts button", has_text="Clear")
        if again.count():
            again.first.click()
        empty = page.locator("main .ui-empty.panel")
        expect(empty.locator(".t")).to_have_text("You're all caught up.")
        expect(empty.locator(".d")).to_contain_text("Changes waiting for you")


def test_the_fade_of_a_menu_has_the_ground_of_the_part_under_it(browser, rows) -> None:
    with at(browser, rows, "/decks", 1280, 400) as page:
        got = page.evaluate(
            """() => { const M = window.MtgMenu, part = document.createElement('div');
              part.className = 'sub'; part.style.background = 'rgb(1, 2, 3)';
              for (let i = 0; i < 40; i++) part.append(M.item('Row ' + i, null, () => {}));
              const m = M.open({ head: 'Long', label: 'Long', items: [part] }, 300, 60);
              return new Promise((done) => setTimeout(() =>
                done([m.className, getComputedStyle(m, '::after').backgroundImage]), 300)); }"""
        )
        assert "more-end" in got[0] and "rgb(1, 2, 3)" in got[1], got


def test_the_profile_picture_field_says_that_nothing_is_chosen(browser, rows) -> None:
    with at(browser, rows, "/account/details/profile?picture=1") as page:
        name = page.locator("#pr-filename")
        if not name.count():
            pytest.skip("no picture field on this page")
        file = page.locator("input[type=file]").first
        file.set_input_files({"name": "words.txt", "mimeType": "text/plain", "buffer": b"x"})
        assert name.evaluate("(e) => [e.hidden, e.textContent]") == [False, "No picture chosen yet"]


@pytest.mark.parametrize("width", [600, 673, 720, 800, 884])
def test_the_filters_button_comes_before_the_link_to_the_other_search(browser, rows, width: int) -> None:
    with at(browser, rows, "/cards", width, 900) as page:
        page.evaluate(sized("() => { document.documentElement.style.fontSize = '200%'; }"))
        redrawn(page)
        field, button, link = (
            page.locator(f".spanel .srow {s}").first.bounding_box() for s in (".search", ".sp-open", ".xlink")
        )
        assert field["y"] <= button["y"] and button["y"] <= link["y"] + 1, (field, button, link)
