from __future__ import annotations

import pytest

from .test_scan_browser import _chromium_path
from .waits import open_page

pytest.importorskip("playwright")


def test_a_page_that_never_gets_quiet_names_what_it_waits_for() -> None:
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page()
        page.route("**/never", lambda route: None)
        page.route("**/soon", lambda route: route.fulfill(body="ok"))
        page.route(
            "**/page",
            lambda route: route.fulfill(
                content_type="text/html",
                body="<!doctype html><title>x</title><script>fetch('/soon'); fetch('/never')</script>",
            ),
        )
        with pytest.raises(PWTimeout, match=r"Unanswered: GET http://waits\.test/never\.$"):
            open_page(page, "http://waits.test/page", timeout=2_000)
        browser.close()
