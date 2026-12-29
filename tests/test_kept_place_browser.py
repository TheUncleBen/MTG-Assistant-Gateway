from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from . import ui_matrix as M
from .test_look_points_browser import site
from .waits import redrawn, settled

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
    page.reload()
    page.wait_for_timeout(1000)
    assert abs(page.evaluate("scrollY") - top) <= 1


@pytest.mark.parametrize(("path", "width", "top"), PLACES[:2])
def test_going_back_leaves_the_page_where_it_was(at, path: str, width: int, top: int) -> None:
    page = at(path, width, top)
    here = page.url
    page.goto(here.split("/users")[0] + "/install")
    page.go_back()
    page.wait_for_url(here)
    page.wait_for_timeout(1000)
    assert abs(page.evaluate("scrollY") - top) <= 1


def test_a_person_who_scrolls_after_a_reload_is_not_pulled_back(at) -> None:
    page = at("/users/alice", 673, 137)
    page.reload()
    page.mouse.move(300, 400)
    page.mouse.wheel(0, 400)
    page.wait_for_function("scrollY > 300")
    page.wait_for_timeout(1000)
    assert page.evaluate("scrollY") > 300
