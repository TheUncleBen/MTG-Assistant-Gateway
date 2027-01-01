from __future__ import annotations

import time

import pytest

from .test_app_signin_browser import _leg_url, idp_server  # noqa: F401
from .test_consent_browser import _chromium_or_skip, _launch
from .waits import open_page, poll

pytest.importorskip("playwright")

EARLY_STYLE = """new MutationObserver(function (list) {
  list.forEach(function (m) { m.addedNodes.forEach(function (n) {
    if (n.nodeType === 1 && (n.matches('button, .btn, body') || n.querySelector('button, .btn')))
      document.querySelectorAll('body, button, .btn').forEach(function (e) {
        getComputedStyle(e).backgroundColor; });
  }); });
}).observe(document, {childList: true, subtree: true});"""

RUNS = """window.__runs = [];
document.addEventListener('transitionrun', function (e) {
  window.__runs.push(e.target.tagName + '.' + e.target.className + ' ' + e.propertyName); }, true);"""

RUNNING = """() => document.getAnimations().filter(a => a.transitionProperty)
  .map(a => a.effect.target.tagName + '.' + a.effect.target.className + ' ' + a.transitionProperty)"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_nothing_fades_in_from_the_browsers_own_colours(idp_server, scheme: str) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        try:
            ctx = browser.new_context(viewport={"width": 412, "height": 800}, color_scheme=scheme)
            ctx.add_init_script(EARLY_STYLE)
            ctx.add_init_script(RUNS)
            page = ctx.new_page()

            def late(route, _request=None) -> None:
                time.sleep(0.3)
                route.continue_()

            page.route("**/static/site.css*", late)
            open_page(page, _leg_url(idp_server.base), idle=False)
            assert page.evaluate(RUNNING) == []
            assert page.evaluate("() => window.__runs") == []
            cancel = page.get_by_role("button", name="Cancel")
            surface = {"light": "rgb(250, 250, 250)", "dark": "rgb(35, 35, 35)"}[scheme]
            assert cancel.evaluate("e => getComputedStyle(e).backgroundColor") == surface
            poll(page, lambda: page.evaluate("() => !document.documentElement.classList.contains('preload')"))
            page.get_by_role("button", name="Continue").hover()
            page.wait_for_function("() => window.__runs.some(a => a.startsWith('BUTTON.primary '))")
            ctx.close()
        finally:
            browser.close()
