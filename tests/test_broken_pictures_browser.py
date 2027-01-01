from __future__ import annotations

import re

import pytest

from . import ui_popups as U
from .test_overflow_sweep_browser import Server, _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, poll

pytest.importorskip("playwright")

FAILED = """() => [...document.querySelectorAll('main .thumbbtn img')]
  .filter((i) => i.currentSrc && i.complete && !i.naturalWidth).length"""
NAMED = "() => document.querySelectorAll('main .thumbbtn img.img-broken + .img-fallback').length"


def test_a_picture_that_failed_before_the_script_came_still_gets_its_tile(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with U.pictured(server), sync_playwright() as p:
        sid, _ = _seed(server)
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 940, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.fulfill(status=404))
        held: list = []
        ctx.route("**/static/feedback.js*", held.append)
        page = ctx.new_page()
        page.goto(f"{server.base}/collection?view=list", wait_until="commit")
        poll(page, lambda: held and page.evaluate(FAILED) > 3)
        assert page.evaluate(NAMED) == 0
        failed = page.evaluate(FAILED)
        held[0].continue_()
        page.wait_for_load_state("load")
        assert page.evaluate(NAMED) >= failed
        assert (
            page.evaluate("() => document.querySelectorAll('main .img-fallback + .img-fallback').length") == 0
        )
        browser.close()


LOOKS = """() => {
  const real = Element.prototype.getBoundingClientRect;
  window.__looks = 0;
  Element.prototype.getBoundingClientRect = function () {
    if (this.classList.contains('img-fallback')) window.__looks += 1;
    return real.call(this);
  };
  const box = document.createElement('div');
  box.id = 'many';
  document.querySelector('main').append(box);
  const add = (side, name) => {
    const held = document.createElement('div'), img = document.createElement('img');
    held.style.cssText = `width:${side}px;height:${side}px`;
    img.alt = name;
    held.append(img);
    box.append(held);
    return img;
  };
  const all = [];
  for (let n = 0; n < 100; n += 1) {
    all.push(add(40, 'Small ' + n), add(120, 'Large ' + n), add(12, 'Thin ' + n));
  }
  all.forEach((img) => img.dispatchEvent(new Event('error')));
  return [window.__looks, box.querySelectorAll('.img-fallback').length];
}"""
TILES = """() => [...document.querySelectorAll('#many .img-fallback')].map((tile) =>
  [tile.getAttribute('aria-label').split(' ')[0],
    tile.classList.contains('img-fallback-mini'), tile.title])"""


def test_many_pictures_that_fail_at_once_are_measured_together(server: Server) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        sid, _ = _seed(server)
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 940, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, f"{server.base}/account")
        assert page.evaluate(LOOKS) == [0, 300]
        page.wait_for_function("() => document.querySelectorAll('#many .img-fallback-mini').length > 0")
        tiles = page.evaluate(TILES)
        assert {(kind, mini, bool(title)) for kind, mini, title in tiles} == {
            ("Small", True, True),
            ("Large", False, False),
            ("Thin", False, False),
        }
        browser.close()
