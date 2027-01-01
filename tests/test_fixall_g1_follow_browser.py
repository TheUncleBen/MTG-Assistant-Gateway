from __future__ import annotations

import pytest

from .test_archidekt_parity_gaps_browser import _chromium, _link, _page, server  # noqa: F401
from .waits import open_page, quiet, redrawn


@pytest.mark.parametrize("width", [884, 984])
def test_a_follow_leaves_the_buttons_of_a_member_beside_the_name(server, width: int) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid = _link(server)
    exe = _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        open_page(page, f"{server.base}/users/bo")
        page.evaluate(
            """() => { const n = document.querySelector('section.profile .uname');
              n.textContent = 'Wolfeschlegelsteinhausen';
              dispatchEvent(new Event('resize')); }"""
        )
        redrawn(page)
        quiet(page)
        wide = "() => document.querySelector('section.profile').classList.contains('wide-word')"
        before = page.evaluate(wide)
        page.locator("[data-social=follow]").click()
        page.locator(".confirm button", has_text="Follow").click()
        page.wait_for_function("() => document.querySelector('[data-social=follow]').dataset.state === '1'")
        redrawn(page)
        quiet(page)
        redrawn(page)
        assert page.evaluate(wide) is before
        browser.close()
    assert errors == []
