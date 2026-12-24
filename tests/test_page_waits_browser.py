from __future__ import annotations

import pytest

from .test_scan_browser import _chromium_path
from .waits import open_page, page_ready

pytest.importorskip("playwright")


BUSY = """<!doctype html><title>x</title><body><script>
document.addEventListener("DOMContentLoaded", () => {
  const end = performance.now() + 700;
  while (performance.now() < end) {}
  const i = new Image();
  i.src = "/soon";
  document.body.append(i);
});
</script>"""


@pytest.mark.parametrize("again", [False, True])
def test_a_page_whose_script_was_busy_before_its_last_request_gets_quiet(again: bool) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page()
        page.route("**/soon", lambda r: r.fulfill(content_type="image/svg+xml", body="<svg/>"))
        page.route("**/page", lambda r: r.fulfill(content_type="text/html", body=BUSY))
        open_page(page, "http://waits.test/page", idle=not again, timeout=5_000)
        if again:
            page_ready(page, idle=True, timeout=5_000)
        browser.close()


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
