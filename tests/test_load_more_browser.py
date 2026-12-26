from __future__ import annotations

import time
from pathlib import Path

import pytest

from .test_history_page import seed_history
from .test_scan_browser import _chromium_path
from .test_social_browser import Server
from .waits import open_page, reload_page

pytest.importorskip("playwright")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize(("width", "scheme"), [(390, "dark"), (1280, "light")])
def test_load_more_adds_rows_in_place(server: Server, width: int, scheme: str) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in_and_link()
    seed_history(server.db, "user-1", now=int(time.time()))
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            ctx = browser.new_context(
                viewport={"width": width, "height": 900}, color_scheme=scheme, has_touch=width < 900
            )
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            for path, table in (("/history", ".hy-table"), ("/proposals?show=all", ".pr-table")):
                open_page(page, f"{server.base}{path}")
                rows = page.locator(f"{table} > .tr:not(.th):not(.daygroup):not(.group)")
                before = rows.count()
                assert before == 25, (path, before)
                btn = page.locator(".loadmore [data-load-more]")
                box = btn.bounding_box()
                assert box is not None and box["height"] >= (44 if width < 900 else 36)
                url = page.url
                btn.click()
                for _ in range(100):
                    if rows.count() > before:
                        break
                    page.wait_for_timeout(50)
                assert rows.count() > before and page.url == url, path
                days = page.locator(f"{table} > .daygroup").all_inner_texts()
                plain = [d.split("·")[0].strip() for d in days]
                assert len(plain) == len(set(plain)), plain
                assert page.locator(".ui-pager").count() == 0
            assert errors == []
        finally:
            browser.close()


ROWS = "document.querySelectorAll('.hy-table > .tr:not(.th):not(.daygroup):not(.group)').length"
NO_CONNECTION = "No connection; nothing more could be loaded. Try again."
DID_NOT_WORK = "That did not work; nothing more could be loaded. Try again."
SIGNED_OUT = "You're signed out, so nothing more could be loaded. Try again."


def _history(p, server: Server, sid: str, exe: str):
    browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    open_page(page, f"{server.base}/history")
    return browser, page, errors


def test_the_pages_loaded_come_back_after_back_and_a_reload_with_the_scroll(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in_and_link()
    seed_history(server.db, "user-1", now=int(time.time()))
    with sync_playwright() as p:
        browser, page, errors = _history(p, server, sid, exe)
        try:
            assert page.evaluate(f"() => {ROWS}") == 25
            page.locator(".loadmore [data-load-more]").click()
            page.wait_for_function(f"() => {ROWS} > 25", timeout=5000)
            n = page.evaluate(f"() => {ROWS}")
            assert page.evaluate("() => history.state && history.state.mtgmore") == 1
            page.evaluate("() => window.scrollTo(0, 500)")
            page.wait_for_function(
                "() => window.scrollY > 0 && history.state && history.state.mtgscroll === window.scrollY"
            )
            y = page.evaluate("() => window.scrollY")
            assert y > 0
            open_page(page, f"{server.base}/account")
            page.go_back()
            page.wait_for_function(f"() => {ROWS} === {n}", timeout=5000)
            page.wait_for_function(f"() => Math.abs(window.scrollY - {y}) < 40", timeout=5000)
            assert page.evaluate("() => history.state && history.state.mtgmore") == 1
            reload_page(page)
            page.wait_for_function(f"() => {ROWS} === {n}", timeout=5000)
            page.wait_for_function(f"() => Math.abs(window.scrollY - {y}) < 40", timeout=5000)
            assert errors == [], errors
        finally:
            browser.close()


def test_a_page_that_could_not_be_loaded_says_so_in_the_one_wording(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in_and_link()
    seed_history(server.db, "user-1", now=int(time.time()))
    with sync_playwright() as p:
        browser, page, errors = _history(p, server, sid, exe)
        try:
            btn = page.locator(".loadmore [data-load-more]")
            href = btn.get_attribute("href")
            how = {"answer": "abort"}

            def answer(route):
                if how["answer"] == "abort":
                    route.abort()
                elif how["answer"] == "500":
                    route.fulfill(status=500, content_type="text/html", body="<p>broken</p>")
                else:
                    route.fulfill(status=401, content_type="text/html", body="<p>signed out</p>")

            page.route(lambda u: u == f"{server.base}{href}", answer)
            for answer_kind, words in (("abort", NO_CONNECTION), ("500", DID_NOT_WORK), ("401", SIGNED_OUT)):
                how["answer"] = answer_kind
                page.evaluate("() => document.querySelectorAll('.toast').forEach(t => t.remove())")
                btn.click()
                toast = page.locator(".toast:not(.session-toast)")
                toast.wait_for(state="visible", timeout=5000)
                assert toast.inner_text().strip().startswith(words), (answer_kind, toast.inner_text())
                page.wait_for_function(
                    "() => !document.querySelector('.loadmore [data-load-more][aria-busy]')"
                )
                assert page.evaluate(f"() => {ROWS}") == 25
            assert toast.locator("a, button", has_text="Sign in").count() == 1
            assert errors == [], errors
        finally:
            browser.close()


def test_a_reload_with_a_layer_open_keeps_the_pages_loaded(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid = server.sign_in_and_link()
    seed_history(server.db, "user-1", now=int(time.time()))
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            ctx = browser.new_context(viewport={"width": 390, "height": 800}, has_touch=True)
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            open_page(page, f"{server.base}/history")
            assert page.evaluate("() => MtgLayers.mode") == "history"
            page.locator(".loadmore [data-load-more]").click()
            page.wait_for_function(f"() => {ROWS} > 25", timeout=5000)
            n = page.evaluate(f"() => {ROWS}")
            page.evaluate("() => MtgLayers.open({name: 'probe', close: function () {}})")
            assert page.evaluate("() => !!(history.state && history.state.mtglayer)")
            reload_page(page)
            page.wait_for_function(f"() => {ROWS} === {n}", timeout=5000)
            assert page.evaluate("() => !(history.state && history.state.mtglayer)")
            assert page.evaluate("() => history.state && history.state.mtgmore") == 1
            assert errors == [], errors
        finally:
            browser.close()
