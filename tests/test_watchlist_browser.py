"""The card viewer's Price history in headless Chromium (static/cardview.js): a card not watched
says so and offers Watch this card; pressing it watches the card through the page's form token
and shows today's price in a table. Skipped without a Chromium build."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from .test_cardview_browser import PNG
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, page_ready, redrawn, sideways

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, watchlists_enabled=True)
    s.app.state.gateway.scan.names.set_names(["Sol Ring", *s.sf.catalog])
    s.start()
    try:
        yield s
    finally:
        s.stop()


def test_card_viewer_watches_a_card_and_shows_its_price(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 390, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_page(page, f"{server.base}/cards?q=Sol Ring")
        page.locator(".cardgrid .pic[data-card='Sol Ring']").first.click()
        page.wait_for_selector(".cardview.open", timeout=3000)
        page_ready(page, idle=True)
        btn = page.get_by_role("button", name="Price history")
        btn.click()
        page.wait_for_selector("#cardview-prices >> text=not on your watchlist", timeout=3000)
        assert btn.get_attribute("aria-expanded") == "true"
        page.get_by_role("button", name="Watch this card").click()
        page.wait_for_selector("#cardview-prices table", timeout=5000)
        text = page.locator("#cardview-prices").inner_text()
        assert "$" in text and "Nonfoil" in text and "nonfoil" not in text, text
        # the way to the watchlist is a capsule button, not a plain blue link, and opens the card's row
        link = page.locator("#cardview-prices a", has_text="Open the watchlist")
        assert "btn" in (link.get_attribute("class") or "").split()
        wid = server.app.state.gateway.prices.watched_cards("user-1")[0]["id"]
        assert link.get_attribute("href") == f"/watchlist?open={wid}#wr-{wid}"
        box = link.bounding_box()  # a standard control: 39 px with a mouse, 44 px on touch
        assert box is not None and box["height"] >= 39, box
        overflow = sideways(page)
        assert overflow == 0
        assert errors == []
        browser.close()
    assert [w["name"] for w in server.app.state.gateway.prices.watched_cards("user-1")] == ["Sol Ring"]


def test_card_viewer_has_no_price_buttons_with_watchlists_off(tmp_path: Path) -> None:
    """MTG_WATCHLISTS_ENABLED=false: the viewer offers no Price history."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    server = Server(tmp_path, watchlists_enabled=False)
    server.app.state.gateway.scan.names.set_names(["Sol Ring", *server.sf.catalog])
    server.start()
    try:
        sid = server.sign_in()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            ctx = browser.new_context(viewport={"width": 390, "height": 800})
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
            )
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            open_page(page, f"{server.base}/cards?q=Sol Ring")
            page.locator(".cardgrid .pic[data-card='Sol Ring']").first.click()
            page.wait_for_selector(".cardview.open", timeout=3000)
            page_ready(page, idle=True)
            assert page.get_by_role("button", name="Rulings").count() == 1
            assert page.get_by_role("button", name="Price history").count() == 0
            assert page.locator("#cardview-prices").count() == 0
            assert errors == []
            browser.close()
    finally:
        server.stop()


def _seed_watchlist(server: Server) -> None:
    """Two watched cards (one with 45 days of prices) and a deck with 40 days of values."""
    import json
    import math
    import time

    now = int(time.time())
    with server.db.tx() as c:
        for i, (wid, name, sfid, days) in enumerate(
            (("w_one", "Sol Ring", "s-one", 45), ("w_two", "Opt", "s-two", 12))
        ):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
                "alert_pct, alert_above, alert_below, created_at) "
                "VALUES (?, 'user-1', ?, '', '', 'nonfoil', ?, ?, NULL, NULL, ?)",
                (wid, name, sfid, 10 if i == 0 else None, now),
            )
            for d in range(days):
                c.execute(
                    "INSERT INTO price_points (scryfall_id, day, usd) VALUES (?, date('now', ?), ?)",
                    (sfid, f"-{d} day", round(2 + math.sin(d / 3), 2)),
                )
        c.execute(
            "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, refreshed_at, created_at) "
            "VALUES ('user-1', '42', 'Meren Graveyard Value', ?, ?, ?)",
            (json.dumps([{"qty": 100}]), now, now),
        )
        for d in range(40):
            c.execute(
                "INSERT INTO deck_values (sub, deck_id, day, usd, eur) "
                "VALUES ('user-1', '42', date('now', ?), ?, 1)",
                (f"-{d} day", 400 + d),
            )


@pytest.mark.parametrize("width", [344, 390, 673, 1280])
def test_watchlist_rows_open_in_place_and_draw_the_full_history(server: Server, width: int) -> None:
    """On the Watchlist, "Details" opens one row in place (the other closes, no page load), "Full history (45
    days)" draws the year's points from /watchlist/api/card and "30 days" brings the month back; a
    deck draws its own; nothing scrolls sideways at 100% or 200% text, in light and dark."""
    from playwright.sync_api import sync_playwright

    from .test_text_zoom_browser import TEXT_200

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in()
    _seed_watchlist(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for scheme in ("light", "dark"):
            ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=scheme)
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.abort())
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
            open_page(page, f"{server.base}/watchlist")
            page.evaluate("window.__same = true")
            sol = page.locator("#wr-w_one .more")
            word = sol.locator(".sm-hide")
            narrow = not sol.is_visible()

            def toggle(rid: str, page=page, narrow=narrow) -> None:
                # a narrow row (under 25em: a 344 px phone) leaves its chevron out, as the shared
                # row list does, and its ⋮ holds Details (loop pass 1, P1.3); otherwise the chevron
                if narrow:
                    page.locator(f"#{rid} .kebab").click()
                    page.locator("[role=menu] [role=menuitem]").filter(
                        has_text=re.compile(r"^(Details|Close details)$")
                    ).first.click()
                else:
                    page.locator(f"#{rid} .more").click()

            assert word.text_content() == "Details"
            if not narrow:
                # a phone's row has the 44 px chevron (the word is the button's name, ui.row_open)
                assert sol.bounding_box()["height"] >= 36
                assert sol.inner_text().strip() == ("›" if width < 600 else "Details")
            toggle("wr-w_one")
            assert page.locator("#wx-w_one").is_visible() and word.text_content() == "Close"
            assert sol.get_attribute("aria-expanded") == "true"
            toggle("wr-w_two")
            assert page.locator("#wx-w_two").is_visible() and not page.locator("#wx-w_one").is_visible()
            toggle("wr-w_one")
            chart = page.locator("#wx-w_one .pcl")
            short = chart.get_attribute("aria-label")
            with page.expect_response(lambda r: "/watchlist/api/card" in r.url):
                page.locator("#wx-w_one button[data-range=full]").click()
            page.wait_for_function(
                "() => document.querySelector('#wx-w_one h3').textContent === 'Price, full history'"
            )
            assert page.locator("#wx-w_one .wx-tbl tbody tr").count() == 45
            assert chart.count() == 0 or page.locator("#wx-w_one .pcl").get_attribute("aria-label") != short
            page.locator("#wx-w_one button[data-range='30']").click()
            assert page.locator("#wx-w_one .wx-tbl tbody tr").count() == 30
            # a deck's full history is in its row
            toggle("wr-d42")
            page.locator("#wx-d42 button[data-range=full]").click()
            page.wait_for_function(
                "() => document.querySelectorAll('#wx-d42 .wx-tbl tbody tr').length === 40"
            )
            assert page.evaluate("window.__same === true")  # all in place
            for zoom in (None, TEXT_200):
                if zoom:
                    page.evaluate(zoom)
                    redrawn(page)
                out = page.evaluate(
                    """() => [document.documentElement.scrollWidth, innerWidth,
                      [...document.querySelectorAll('main *')].filter(e => e.getClientRects().length
                        && e.getBoundingClientRect().right > innerWidth + 1 && !e.closest('.tbl')
                        && !e.closest('.ui-chips') && !e.closest('.hubseg')
                        && !e.closest('.ui-seg'))
                        .map(e => e.tagName + '.' + e.className).slice(0, 5)]"""
                )
                assert out[0] <= out[1] and not out[2], (scheme, zoom, out)
            assert errors == [], errors
            ctx.close()
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_load_more_adds_the_next_rows_in_place(server: Server, width: int) -> None:
    """Load more under the cards asks for only the rows the list lacks and adds them under the
    ones shown (no page load, the rows before stay as they were, an open row stays open); its
    line and link follow, and the last press ends the list. A new row's Details opens in place
    and its ⋮ is there."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in()
    with server.db.tx() as c:
        for i in range(60):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, created_at) "
                "VALUES (?, 'user-1', ?, '', '', 'nonfoil', 0)",
                (f"w{i:03d}", f"Card {i:03d}"),
            )
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": width, "height": 900}, has_touch=width < 900)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.abort())
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "part=" in r.url else None)
        open_page(page, f"{server.base}/watchlist")
        page.evaluate("window.__same = true")
        rows = "() => document.querySelectorAll('.w-t[aria-label=\"Watched cards\"] .tr:not(.th)').length"
        assert page.evaluate(rows) == 25
        page.locator("#wr-w003 .more").click()
        assert page.locator("#wx-w003").is_visible()
        page.get_by_role("link", name="Load more cards").click()
        page.wait_for_function(f"{rows} === 50", timeout=5000)
        assert page.evaluate("window.__same === true")
        assert len(asked) == 1 and "part=cards" in asked[0] and "from=25" in asked[0], asked
        assert page.locator("#wx-w003").is_visible()  # the rows before are untouched
        focused = "() => (document.activeElement.closest('.tr') || {}).id"
        assert page.evaluate(focused) == "wr-w025"  # the first new row's Details has the focus
        more = page.locator(".w-t[aria-label='Watched cards'] + .loadmore")
        assert "50 of 60" in more.inner_text()
        page.locator("#wr-w040 .more").click()
        assert page.locator("#wx-w040").is_visible() and not page.locator("#wx-w003").is_visible()
        assert page.locator("#wr-w040 .act .kebab").count() == 1
        page.get_by_role("link", name="Load more cards").click()
        page.wait_for_function(f"{rows} === 60", timeout=5000)
        assert "All 60 cards shown." in more.inner_text()
        assert page.get_by_role("link", name="Load more cards").count() == 0
        over = sideways(page)
        assert over <= 0 and page.evaluate("window.__same === true")
        assert errors == [], errors
        browser.close()


def test_the_rows_menu_sits_beside_details_and_the_card_size_switch_is_on_the_page(server: Server) -> None:
    """FIXES 2026-10-21: the row's ⋮ (static/menus.js) wrapped under Details; the action column
    now holds both side by side at every width, and the card size switch (R-175) is on the page."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        # watch a card from the card search's Watch button first
        ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        open_page(page, f"{server.base}/cards?q=Sol Ring")
        page.locator(".cardgrid .wbtn[data-watch='Sol Ring']").first.click()
        page.wait_for_selector(".cardgrid .wbtn.on", timeout=5000)
        ctx.close()
        for width in (344, 390, 810, 1280):
            ctx = browser.new_context(viewport={"width": width, "height": 800}, has_touch=width < 900)
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
            )
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e, errs=errors: errs.append(str(e)))
            open_page(page, f"{server.base}/watchlist")
            row = page.locator(".w-t .tr[id^='wr-']").first
            more = row.locator(".act .more").bounding_box()
            kebab = row.locator(".act .kebab").bounding_box()
            title = row.locator(".title").bounding_box()
            assert kebab and title, width
            # at the row's end, on the title's line, never under it (loop pass 1, P1.3)
            assert (
                kebab["y"] < title["y"] + title["height"] and kebab["x"] >= title["x"] + title["width"] - 1
            ), (
                width,
                kebab,
                title,
            )
            # the row keeps its main action at every width (loop pass 4, A5: a narrow row had
            # left its chevron out)
            assert more is not None, width
            if width < 400 and abs(more["y"] - kebab["y"]) >= 4:
                # a narrow phone (the table under 25em): the chevron over the ⋮ at the row's end,
                # as the shared row list's, so the name keeps one control's width more (pass 4
                # builder, FIX-LOG 33)
                assert abs(kebab["y"] - (more["y"] + more["height"])) < 4, (width, more, kebab)
                assert abs(kebab["x"] + kebab["width"] - more["x"] - more["width"]) < 2, (width, more, kebab)
                assert more["y"] < title["y"] + title["height"], (width, more, title)
            else:
                assert abs(more["y"] - kebab["y"]) < 4, (width, more, kebab)  # on one line
                assert kebab["x"] >= more["x"] + more["width"] - 1, (width, more, kebab)  # beside, not under
            assert page.locator(".w-size .sizeseg").is_visible()
            over = sideways(page)
            assert over <= 0, width
            assert errors == []
            ctx.close()
        browser.close()
