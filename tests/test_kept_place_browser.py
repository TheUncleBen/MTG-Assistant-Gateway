from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from . import ui_matrix as M
from .test_look_points_browser import site
from .waits import open_page, poll, redrawn, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["site"]

TOUCH = (
    "--blink-settings=primaryPointerType=2,availablePointerTypes=2,primaryHoverType=1,availableHoverTypes=1"
)
PLACES = [
    ("/users/alice", 1280, 236),
    ("/users/alice", 673, 137),
    ("/collection?view=list", 673, 993),
    ("/decks?view=list", 360, 478),
]


@pytest.fixture(scope="module")
def touch_browser(site) -> Iterator[Any]:
    browser = site[2].browser_type.launch(args=[TOUCH])
    yield browser
    browser.close()


@pytest.fixture
def at(site, touch_browser) -> Iterator[Any]:
    server, sid, _ = site
    contexts = []

    def go(path: str, width: int, top: int) -> Any:
        context = touch_browser.new_context(viewport={"width": width, "height": 900})
        contexts.append(context)
        context.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = context.new_page()
        M.open_page(page, server.base + path)
        settled(page)
        page.evaluate("(top) => scrollTo({ top, behavior: 'instant' })", top)
        redrawn(page)
        assert abs(page.evaluate("scrollY") - top) <= 1
        return page

    yield go
    for context in contexts:
        context.close()


@pytest.mark.parametrize(("path", "width", "top"), PLACES)
def test_a_reload_leaves_the_page_where_it_was(at, path: str, width: int, top: int) -> None:
    page = at(path, width, top)
    reload_page(page)
    page.wait_for_timeout(1000)
    assert abs(page.evaluate("scrollY") - top) <= 1


@pytest.mark.parametrize(("path", "width", "top"), PLACES[:2])
def test_going_back_leaves_the_page_where_it_was(at, path: str, width: int, top: int) -> None:
    page = at(path, width, top)
    here = page.url
    open_page(page, here.split("/users")[0] + "/install")
    page.go_back()
    page.wait_for_url(here)
    page.wait_for_timeout(1000)
    assert abs(page.evaluate("scrollY") - top) <= 1


def test_a_person_who_scrolls_after_a_reload_is_not_pulled_back(at) -> None:
    page = at("/users/alice", 673, 137)
    page.reload(wait_until="domcontentloaded")
    page.mouse.move(300, 400)
    page.mouse.wheel(0, 400)
    page.wait_for_function("() => scrollY > 300")
    page.wait_for_timeout(1000)
    assert page.evaluate("scrollY") > 300


def test_a_person_who_scrolls_before_the_scripts_ran_is_not_pulled_back(at) -> None:
    page = at("/decks/42?view=text", 390, 300)
    held = []
    page.route("**/static/feedback.js*", held.append)
    page.reload(wait_until="commit")
    page.locator("main h1").first.wait_for()
    page.wait_for_function("() => window.MtgStill")
    page.mouse.move(300, 400)
    page.mouse.wheel(0, 400)
    page.wait_for_function("() => scrollY > 600")
    held[0].continue_()
    page.wait_for_load_state("load")
    page.wait_for_timeout(1000)
    assert page.evaluate("scrollY") > 600


def test_a_scroll_before_a_late_early_script_is_kept(at) -> None:
    page = at("/decks/42?view=text", 390, 300)
    held = []
    page.route("**/static/still.js*", held.append)
    page.reload(wait_until="commit")
    page.locator("main h1").first.wait_for()
    page.wait_for_function(
        "() => performance.now() - performance.getEntriesByType('paint')[0]?.startTime > 200"
    )
    page.mouse.move(300, 400)
    page.mouse.wheel(0, 400)
    page.wait_for_function("() => scrollY > 600")
    held[0].continue_()
    page.wait_for_load_state("load")
    page.wait_for_timeout(1000)
    assert page.evaluate("scrollY") > 600


def test_without_its_early_script_a_page_is_left_to_the_browser(at) -> None:
    page = at("/users/alice", 1280, 236)
    page.route("**/static/still.js*", lambda route: route.abort())
    page.add_init_script(
        "const go = window.scrollTo;"
        "window.scrollTo = function (...a) { window.pulled = true; go.apply(window, a); };"
    )
    reload_page(page)
    page.wait_for_timeout(1000)
    assert not page.evaluate("window.pulled")


def test_going_back_twice_in_a_row_ends_at_the_first_place(at) -> None:
    page = at("/history/reports/r1", 390, 300)
    page.evaluate("() => { location.hash = '#rv-stats'; }")
    settled(page)
    page.evaluate("() => scrollTo({ top: 2099, behavior: 'instant' })")
    redrawn(page)
    first = page.url.split("#")[0]
    open_page(page, first.split("/history")[0] + "/install")
    page.go_back()
    page.evaluate("() => history.back()")
    page.wait_for_url(first)
    poll(page, lambda: abs(page.evaluate("scrollY") - 300) <= 10, timeout=10_000)
    page.wait_for_timeout(1000)
    assert page.url == first and abs(page.evaluate("scrollY") - 300) <= 10


def test_going_back_again_before_the_page_has_loaded_ends_at_the_first_place(at) -> None:
    page = at("/history/reports/r1", 390, 300)
    page.evaluate("() => { location.hash = '#rv-stats'; }")
    settled(page)
    page.evaluate("() => scrollTo({ top: 2099, behavior: 'instant' })")
    redrawn(page)
    first = page.url.split("#")[0]
    open_page(page, first.split("/history")[0] + "/install")
    held = []
    page.route("**/static/mana.js*", held.append)
    page.go_back(wait_until="commit")
    page.wait_for_function("() => scrollY > 1000")
    page.evaluate("() => history.back()")
    page.wait_for_function("() => !location.hash")
    held[0].continue_()
    page.wait_for_load_state("load")
    page.wait_for_timeout(1000)
    assert page.url == first and abs(page.evaluate("scrollY") - 300) <= 10


def test_a_scroll_without_a_key_or_pointer_is_kept(at) -> None:
    page = at("/history/reports/r1", 390, 300)
    page.reload(wait_until="domcontentloaded")
    page.evaluate(
        "() => new Promise((done) => { const go = () => setTimeout(() => {"
        " scrollTo({ top: 900, behavior: 'instant' }); done(); }, 300);"
        " if (document.readyState === 'complete') go(); else addEventListener('load', go); })"
    )
    page.wait_for_timeout(1000)
    assert abs(page.evaluate("scrollY") - 900) <= 1


def test_a_browser_that_cannot_name_a_place_keeps_none(at) -> None:
    page = at("/users/alice", 673, 0)
    page.add_init_script("delete window.navigation;")
    reload_page(page)
    page.evaluate("() => scrollTo({ top: 137, behavior: 'instant' })")
    redrawn(page)
    reload_page(page)
    assert page.evaluate("() => [window.navigation, sessionStorage.getItem('mtg_place')]") == [None, None]
