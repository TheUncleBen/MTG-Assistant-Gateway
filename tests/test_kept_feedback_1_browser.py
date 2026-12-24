from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from mtg_gateway.theme import CSS

from .test_kept_feedback_draft_browser import ORIGIN, browser, small_page
from .waits import expect, frame, poll, settled

pytest.importorskip("playwright")

__all__ = ["browser"]

MENU_CSS = (
    ".dd{position:absolute;top:10px}.dd>summary{width:40px}"
    ".menu{position:absolute;top:30px;width:200px;height:50px}"
    "#l{left:0}#l .menu{right:0}#r{right:0}#r .menu{left:0}"
)


def menu(key: str) -> str:
    return f"<details class='dd' id='{key}'><summary>{key}</summary><div class='menu'>item</div></details>"


def open_menu(page, key: str = "l") -> None:
    page.click(f"#{key} > summary")
    page.wait_for_function("() => window.MtgLayers ? MtgLayers.isOpen() : true")
    frame(page)


def test_a_menu_whose_button_a_resize_hid_closes_and_gives_its_layer_back(browser) -> None:
    css = MENU_CSS + "@media (min-width:700px){.dd>summary{display:none}}"
    watch = "<script>addEventListener('resize', () => { window.__w = innerWidth; })</script>"
    with small_page(browser, menu("l") + watch, "layers", "feedback", css=css, width=390) as (page, _, _e):
        open_menu(page)
        page.set_viewport_size({"width": 600, "height": 800})
        page.wait_for_function("() => window.__w === 600")
        assert page.get_attribute("#l", "open") is not None
        page.set_viewport_size({"width": 900, "height": 800})
        page.wait_for_function("() => !document.getElementById('l').open && !MtgLayers.isOpen()")


@pytest.mark.parametrize(
    "key", [pytest.param("l", id="past-the-left"), pytest.param("r", id="past-the-right")]
)
def test_a_menu_that_would_leave_the_window_is_moved_back_inside(browser, key: str) -> None:
    with small_page(browser, menu(key), "feedback", css=MENU_CSS, width=390) as (page, _, _errors):
        open_menu(page, key)
        box = page.locator(f"#{key} .menu").bounding_box()
        assert box["x"] >= 7.5 and box["x"] + box["width"] <= 382.5


def test_a_menu_closed_for_a_box_gives_its_layer_back_at_once(browser) -> None:
    with small_page(browser, menu("l"), "layers", "feedback", css=MENU_CSS, width=390) as (page, _, _e):
        open_menu(page)
        still = page.evaluate(
            "() => { MtgDropdowns.close(document.getElementById('l')); return MtgLayers.isOpen(); }"
        )
        assert still is False


BRIDGE = """window.__calls = [];
window.MtgNative = {
  share(a) { if (this !== window.MtgNative) throw new Error('bridge'); window.__calls.push(a || 'none'); },
  mode() { return 'on'; },
  connect() { throw new Error('older app'); },
};"""


def test_the_apps_bridge_is_called_on_the_bridge_itself_with_and_without_an_argument(browser) -> None:
    body = (
        "<button id='a' data-native='share'>A</button>"
        "<button id='b' data-native='share' data-native-arg='deck'>B</button>"
    )
    with small_page(browser, body, "feedback", init=BRIDGE) as (page, _, _errors):
        page.click("#a")
        page.click("#b")
        assert page.evaluate("() => window.__calls") == ["none", "deck"]


def test_an_older_app_shows_no_button_or_row_for_what_it_cannot_do(browser) -> None:
    body = (
        "<button id='has' data-native='share'>A</button><button id='lacks' data-native='newThing'>B</button>"
        "<div id='row' hidden data-native-row data-native-state='mode'>row</div>"
        "<div id='newrow' hidden data-native-row data-native-state='newState'>row</div>"
    )
    with small_page(browser, body, "feedback", init=BRIDGE) as (page, _, _errors):
        assert page.is_visible("#has") and page.is_visible("#row")
        assert not page.is_visible("#lacks")
        assert not page.is_visible("#newrow")


def test_an_automatic_call_an_older_app_fails_does_not_stop_the_page_script(browser) -> None:
    body = (
        "<div data-native-state='mode'><button data-native='connect' data-native-auto>C</button></div>"
        "<button id='a' data-native='share'>A</button>"
    )
    with small_page(browser, body, "feedback", init=BRIDGE, at="/page?connect=1") as (page, _, errors):
        page.click("#a")
        assert page.evaluate("() => window.__calls") == ["none"]
        assert errors == []


def test_a_link_an_older_app_has_no_method_for_still_opens(browser) -> None:
    with small_page(browser, "<p id='p'>page</p>", "feedback", init=BRIDGE) as (page, _, _errors):
        page.evaluate(
            "() => document.getElementById('p').insertAdjacentHTML('afterend',"
            " \"<a href='/next' data-native='newThing'>Next</a>\")"
        )
        page.click("a")
        page.wait_for_url(f"{ORIGIN}/next")


def zone_cookie(page) -> str:
    return page.evaluate("() => (document.cookie.match(/(?:^|; )mtg_tz=([^;]*)/) || [])[1] || ''")


def test_the_zone_name_is_told_even_when_the_offset_cookie_is_already_right(browser) -> None:
    zone = "America/New_York"
    east = int(datetime.now(ZoneInfo(zone)).utcoffset().total_seconds() // 60)
    init = f"if (!document.cookie) document.cookie = 'mtg_tzo={east}; path=/';"
    with small_page(browser, "<p>p</p>", "feedback", init=init, timezone_id=zone) as (page, _, _errors):
        assert zone_cookie(page) == zone


@pytest.mark.parametrize(
    ("zone", "loads"),
    [
        pytest.param("Europe/London", 2, id="utc-only-in-winter-is-read-again"),
        pytest.param("Africa/Abidjan", 1, id="utc-all-year-is-not"),
    ],
)
def test_a_first_visit_at_utc_reads_the_days_again_only_if_the_zone_has_seasons(
    browser, zone: str, loads: int
) -> None:
    init = (
        "sessionStorage.setItem('loads', 1 + Number(sessionStorage.getItem('loads') || 0));"
        " const Real = Date; window.Date = class extends Real { constructor(...a) {"
        " if (a.length) super(...a); else super(Real.UTC(2027, 0, 15, 12)); } };"
    )
    count = "() => Number(sessionStorage.getItem('loads'))"
    body = "<div data-local-days>days</div>"
    with small_page(browser, body, "feedback", init=init, timezone_id=zone) as (page, _, _errors):
        poll(page, lambda: page.evaluate(count) >= loads)
        page.wait_for_load_state("load")
        assert page.evaluate(count) == loads


def test_with_storage_blocked_days_stay_utc_and_the_rest_of_the_script_runs(browser) -> None:
    init = (
        "Object.defineProperty(window, 'sessionStorage',"
        " {get() { throw new DOMException('blocked', 'SecurityError'); }});"
    )
    body = "<div data-local-days><time datetime='2027-03-04T05:06:00Z'>raw</time></div>"
    with small_page(browser, body, "feedback", init=init, timezone_id="America/New_York", locale="en-US") as (
        page,
        _,
        errors,
    ):
        assert "2027" in page.inner_text("time") and page.inner_text("time") != "raw"
        assert errors == []


@contextmanager
def broken_pictures(browser, body: str, css: str = "") -> Iterator:
    with small_page(browser, "<main></main>", "feedback", css=css) as opened:
        opened[0].evaluate("html => document.querySelector('main').innerHTML = html", body)
        yield opened


def test_a_decorative_pictures_stand_in_is_named_from_its_card_and_stays_silent(browser) -> None:
    body = (
        "<div data-card='Sol Ring'><img src='/a.png' alt=''></div>"
        "<div><img src='/b.png' alt='Command Tower'></div>"
    )
    with broken_pictures(browser, body) as (page, _, _errors):
        stand = page.locator("[data-card] .img-fallback")
        expect(stand).to_have_text("Sol Ring")
        assert stand.get_attribute("aria-hidden") == "true"
        assert stand.get_attribute("aria-label") is None
        named = page.locator("span.img-fallback[role=img]")
        expect(named).to_have_attribute("aria-label", re.compile("Command Tower"))


def test_a_narrow_tile_sized_only_by_its_words_keeps_them_and_a_thumbnail_does_not(browser) -> None:
    body = (
        "<div id='tile' style='width:50px'><img src='/a.png' alt='Sol Ring'></div>"
        "<div id='thumb' style='width:50px;height:70px'><img src='/b.png' alt='Sol Ring'></div>"
    )
    css = CSS + "#tile .img-fallback{height:auto;min-height:0}"
    with broken_pictures(browser, body, css) as (page, _, _errors):
        page.wait_for_function("() => document.querySelectorAll('.img-fallback').length === 2")
        size = "e => [parseFloat(getComputedStyle(e).fontSize), e.getBoundingClientRect().height]"
        font, height = page.eval_on_selector("#tile .img-fallback", size)
        assert font > 0 and height >= 12
        assert page.eval_on_selector("#thumb .img-fallback", size)[0] == 0


def test_a_deep_link_whose_id_holds_a_members_text_is_opened_and_marked(browser) -> None:
    body = "<details><summary>s</summary><div id='card-Sol Ring'>row</div></details>"
    with small_page(browser, body, "feedback", at="/page#card-Sol%20Ring") as (page, _, _errors):
        target = page.locator("[id='card-Sol Ring']")
        expect(target).to_have_class("target")
        assert page.get_attribute("details", "open") is not None
        assert target.evaluate("e => e === document.activeElement")


@pytest.mark.parametrize(
    ("anchor", "marked"),
    [
        pytest.param("cat-Ramp", True, id="an-editor-link-is-marked"),
        pytest.param("linking", False, id="a-plain-anchor-is-left-to-the-browser"),
    ],
)
def test_only_the_editors_deep_links_are_taken_over(browser, anchor: str, marked: bool) -> None:
    body = f"<h2 id='{anchor}'>Section</h2>"
    with small_page(browser, body, "feedback", at=f"/page#{anchor}") as (page, _, _errors):
        settled(page)
        assert (page.get_attribute("h2", "class") == "target") is marked
        assert (page.get_attribute("h2", "tabindex") == "-1") is marked


def test_a_load_that_never_arrives_does_not_leave_the_progress_bar_running(browser) -> None:
    with small_page(browser, "<a href='/nothing'>go</a>", "feedback", clock=True) as (page, _, _errors):
        page.click("a", no_wait_after=True)
        page.clock.run_for(10)
        assert "navigating" in (page.get_attribute("html", "class") or "")
        page.clock.run_for(60_000)
        assert "navigating" not in (page.get_attribute("html", "class") or "")
