from __future__ import annotations

import pytest

from .test_deck_menu_browser import Server, _chromium, _page
from .test_deck_stats_browser import server
from .waits import expect, open_page

pytest.importorskip("playwright")

__all__ = ["server"]


def test_a_stats_choice_follows_the_member_to_another_browser(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, _ = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        with page.expect_response("**/api/v1/prefs"):
            page.locator("#stats [data-set=curve][data-value=type]").click()
        browser.close()
        browser, page, _ = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        expect(page.locator("#stats [data-curve=type]")).to_be_visible()
        browser.close()
