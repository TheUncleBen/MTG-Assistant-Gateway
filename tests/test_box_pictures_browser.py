from __future__ import annotations

import re

import pytest

from . import ui_matrix as M
from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_editor_browser import PNG
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, redrawn, settled

pytest.importorskip("playwright")

SHOWN = """() => { const p = document.querySelector('.mtgbox-scrim > .mtgbox'), r = p.getBoundingClientRect();
  const s = p.matches('[data-stepped]') ? p : p.querySelector('[data-stepped]') || p;
  return [s.scrollTop, s.scrollHeight - s.clientHeight, [...p.querySelectorAll('.acts button')].every((b) => {
    const q = b.getBoundingClientRect(); return q.top >= r.top - 1 && q.bottom <= r.bottom + 1; })]; }"""
CLEAR = """() => { const t = document.querySelector('.gtop').getBoundingClientRect();
  return { shown: t.height > 0, under: [...document.querySelectorAll('.gturn a')].filter((a) => {
    const r = a.getBoundingClientRect(); return r.bottom > t.top && r.top < t.bottom && r.right > t.left
      && r.left < t.right; }).map((a) => a.textContent.trim()) }; }"""


def _open(browser, srv, sid: str, key: str, path: str, text: int):
    d = next(d for d in M.DISPLAYS if d.key == key)
    ctx = browser.new_context(**d.context())
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": srv.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    page = ctx.new_page()
    open_page(page, srv.base + path, idle=False)
    settled(page)
    if text > 1:
        page.evaluate(M.TEXT_SCALE, text)
    redrawn(page)
    return ctx, page


def test_the_checks_leave_a_scrolled_box_where_it_is_and_its_buttons_can_be_reached(server) -> None:  # noqa: F811
    exe, (sid, _) = _chromium_path(), _seed(server)
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx, page = _open(browser, server, sid, "app", "/decks/new-package", 2)
        for _ in range(M._STEP_MOST):
            if not page.evaluate(M.SHEET_STEP):
                break
            redrawn(page)
        else:
            pytest.fail("the box never came to its end")
        page.evaluate(M.CHECKS, {"touch": True, "text": 2, "app": True})
        redrawn(page)
        at, end, whole = page.evaluate(SHOWN)
        assert end > 0 and at >= end - 1 and whole, (at, end, whole)
        ctx.close()
        browser.close()


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", ["phone", "app", "fold-600", "tablet", "laptop"])
def test_back_to_top_lies_on_no_topic_button_at_the_end_of_a_guide_page(server, key: str, text: int) -> None:  # noqa: F811
    exe, (sid, _) = _chromium_path(), _seed(server)
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx, page = _open(browser, server, sid, key, "/guide/ref-assistant", text)
        page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
        redrawn(page)
        for step in (-24, 20):
            page.evaluate("y => window.scrollBy(0, y)", step)
            redrawn(page)
        got = page.evaluate(CLEAR)
        assert got["shown"] and got["under"] == [], got
        ctx.close()
        browser.close()
