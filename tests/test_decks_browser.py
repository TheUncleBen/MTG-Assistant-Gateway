"""Render first, in headless Chromium: a cold /decks and home go out with a placeholder while the
deck list is still being read, and decks.js swaps the real list in from /api/decks/mine without a
page error. Skipped without Chromium."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from .test_editor_browser import PNG, _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    svc = s.app.state.gateway.decks
    svc.deck_list_wait = 0.05  # the page waits this long for a cold list...
    real_list = svc.client.list_decks

    async def slow_list(*args, **kw):  # ...and Archidekt's queue takes longer
        await asyncio.sleep(0.4)
        return await real_list(*args, **kw)

    svc.client.list_decks = slow_list
    s.start()
    try:
        yield s
    finally:
        s.stop()


DECKS_API = re.compile(r".*/api/decks/mine\?.*")


def _goto_held(page, url: str, skeleton: str, while_held=None) -> None:
    """Open a page whose deck list loads after it, holding that read until the placeholder has
    been seen (and ``while_held`` has looked at the page), so a fast answer can never swap the
    placeholder out before the test looks."""
    held: list = []
    page.route(DECKS_API, lambda route: held.append(route))
    page.goto(url, wait_until="commit")
    page.wait_for_selector(skeleton, state="attached")
    for _ in range(200):
        if held:
            break
        page.wait_for_timeout(50)  # fixed wait: poll interval of a loop with a deadline
    assert held, "the page never asked for the deck list"
    if while_held:
        while_held()
    for route in held:
        route.continue_()
    page.unroute(DECKS_API)


def test_cold_deck_pages_fill_their_placeholders(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    svc = server.app.state.gateway.decks
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # the shell first: the placeholder list and a blank total...
        def blank_total() -> None:
            assert page.locator("#decks-total").inner_text() == "Decks"

        _goto_held(page, f"{server.base}/decks", "ul.decklist.skeleton", blank_total)
        # ...then the list itself, as the server renders it, and the toolbar filled in
        page.wait_for_selector("ul.decklist li.deck", timeout=10_000)
        assert page.locator("ul.decklist.skeleton").count() == 0
        assert page.locator("[aria-busy=true]").count() == 0
        assert "Sample Commander Deck" in page.locator("ul.decklist").inner_text()
        assert page.locator("#decks-total").inner_text() == "1 deck"
        assert page.locator("#folder-field").count() == 0  # opening folders replaced the dropdown
        assert page.locator(".ui-head [data-new-folder]").inner_text().strip() == "New folder"
        # home, cold again
        svc.deck_lists.drop("user-1")
        _goto_held(page, f"{server.base}/", ".recent.skeleton")
        page.wait_for_selector(".recent a", timeout=10_000)
        # (the count keeps to the heading's last word by a no-break space: pass-4 answer Q4)
        assert "My decks\xa01" in page.locator("[data-decks-src]").inner_text()
        assert page.locator(".skeleton").count() == 0
        assert errors == [], errors
        browser.close()


def test_a_deck_list_that_cannot_be_read_says_so_with_try_again(server: Server) -> None:
    """On a cold /decks, when the deck list can't be read: the placeholder becomes the notice (no
    "No decks yet", no total), and Try again loads the page again, which reads Archidekt again."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    svc, ark = server.app.state.gateway.decks, server.ark
    real_row = ark._listing_row
    ark._listing_row = lambda d: {**real_row(d), "owner": None}
    svc.deck_lists.drop("user-1")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 390, "height": 844})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        page.set_default_timeout(10_000)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        _goto_held(page, f"{server.base}/decks", "ul.decklist.skeleton")
        note = page.wait_for_selector(".decks-unreadable[role=alert]")
        assert note.inner_text().startswith("Your deck list couldn't be read from Archidekt.")
        assert page.locator("ul.decklist").count() == 0 and "No decks yet" not in page.content()
        assert not page.locator("#decks-total").is_visible()
        again = page.get_by_role("link", name="Try again")
        box = again.bounding_box()
        assert box is not None and box["height"] >= 44, box
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        ark._listing_row = real_row  # Archidekt reads normally again
        with page.expect_navigation():
            again.click()
        page.wait_for_selector("ul.decklist li.deck")
        assert page.locator(".decks-unreadable").count() == 0
        assert page.locator("#decks-total").inner_text() == "1 deck"
        assert errors == [], errors
        browser.close()


def test_home_my_decks_panel_says_the_list_could_not_be_read(server: Server) -> None:
    """On a cold home page, when the deck list can't be read: the My decks panel's placeholder
    becomes the /decks notice with Try again (never "No decks yet"), at phone width without
    sideways scroll, and Try again loads the page again, which reads Archidekt again."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    svc, ark = server.app.state.gateway.decks, server.ark
    real_row = ark._listing_row
    ark._listing_row = lambda d: {**real_row(d), "owner": None}
    svc.deck_lists.drop("user-1")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 344, "height": 882})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        page.set_default_timeout(10_000)
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        # the panel's own read is held until the placeholder has been seen, so a fast answer can
        # never swap it out first (a busy run missed it)
        held: list = []
        page.route(re.compile(r".*/api/decks/mine\?shape=recent$"), lambda route: held.append(route))
        page.goto(f"{server.base}/", wait_until="commit")
        page.wait_for_selector(".recent.skeleton", state="attached")
        for _ in range(200):
            if held:
                break
            page.wait_for_timeout(50)  # fixed wait: poll interval of a loop with a deadline
        assert held, "the panel never asked for the deck list"
        held.pop().continue_()
        page.unroute(re.compile(r".*/api/decks/mine\?shape=recent$"))
        note = page.wait_for_selector(".home .decks-unreadable[role=alert]")
        assert note.inner_text().startswith("Your deck list couldn't be read from Archidekt.")
        assert "No decks yet" not in page.content() and page.locator(".skeleton").count() == 0
        again = page.get_by_role("link", name="Try again")
        box = again.bounding_box()
        assert box is not None and box["height"] >= 44, box
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        ark._listing_row = real_row  # Archidekt reads normally again
        with page.expect_navigation():
            again.click()
        page.wait_for_selector(".recent a", timeout=10_000)
        assert page.locator(".decks-unreadable").count() == 0
        assert '<h2>My decks&nbsp;<span class="ui-sub">1</span></h2>' in page.content()
        assert errors == [], errors
        browser.close()


def test_a_slow_or_busy_cold_list_says_it_is_still_reading_and_tries_again(server: Server) -> None:
    """Polish AD4 (0fe11813): on a cold /decks the page frame goes out at once, but while Archidekt
    takes its time (up to 25 s) the list was only grey bars, and an answer that Archidekt was busy
    (503 with Retry-After) became "could not be loaded" at once. After a few seconds the placeholder
    says, in words, that the decks are still being read; a busy answer is asked again once, after
    the wait it names."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = _link(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 390, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        held: list = []
        page.route(DECKS_API, lambda route: held.append(route))
        page.goto(f"{server.base}/decks", wait_until="commit")
        page.wait_for_selector("ul.decklist.skeleton", state="attached")
        still = page.get_by_text("Still reading your decks from Archidekt")
        still.wait_for(state="visible", timeout=8000)
        assert held
        # Archidekt is busy: the answer names a wait, and the page asks again after it
        asked_again: list[str] = []
        for route in held:
            route.fulfill(status=503, headers={"Retry-After": "1"}, body="busy")
        page.unroute(DECKS_API)  # (the page asks again only after the second it was told)
        page.route(DECKS_API, lambda route: (asked_again.append(route.request.url), route.continue_()))
        page.wait_for_selector("ul.decklist li.deck", timeout=10_000)
        assert len(asked_again) == 1, asked_again
        assert page.locator("ul.decklist.skeleton").count() == 0
        assert page.get_by_text("could not be loaded").count() == 0
        assert errors == [], errors
        browser.close()
