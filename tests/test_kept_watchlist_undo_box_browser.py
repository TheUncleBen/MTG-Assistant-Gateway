from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import pytest

from mtg_gateway import clickguard, theme

from .test_cardsearch_browser import _chromium
from .test_suggest_browser import Server
from .test_watchlist_browser import _seed_watchlist
from .waits import frame, open_page

pytest.importorskip("playwright")

BASE = "http://app.test"
UNDO_FORM = (
    "<form method='post' action='/proposals/undo' class='undo' data-undo-box>"
    "<input type='hidden' name='action' value='preview'>"
    "<button class='btn-plain'>Undo this change</button></form>"
)
UNDO_CARD = (
    "<div class='card' id='undo-confirm'><h2>Goblins</h2><p>Undo puts the deck back.</p>"
    "<form method='post' action='/proposals/undo' class='guarded'></form></div>"
)


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(Path(tmp_path_factory.mktemp("watch")), watchlists_enabled=True)
    s.app.state.gateway.scan.names.set_names(["Sol Ring", "Opt", *s.sf.catalog])
    s.start()
    try:
        _seed_watchlist(s)
        with s.db.tx() as c:
            c.execute("UPDATE watch_cards SET list_name = 'Trades' WHERE id = 'w_one'")
            c.execute("UPDATE watch_cards SET list_name = 'Wants' WHERE id = 'w_two'")
        yield s
    finally:
        s.stop()


@pytest.fixture
def watch(browser: Any, server: Server) -> Iterator[Callable[[], Any]]:
    contexts: list[Any] = []

    def go() -> Any:
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        contexts.append(ctx)
        sid = server.sign_in()
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda route: route.abort())
        page = ctx.new_page()
        page.posted = []
        page.asked = []

        def keep(route: Any) -> None:
            if route.request.method != "POST":
                route.fallback()
                return
            page.posted.append(parse_qs(route.request.post_data or ""))
            route.fulfill(content_type="text/html", body="<p id='sent'>sent</p>")

        page.route(re.compile(r".*/watchlist(\?.*)?$"), keep)
        page.on("request", lambda r: page.asked.append(r.url))
        open_page(page, f"{server.base}/watchlist")
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def heading(page: Any, words: str) -> None:
    page.wait_for_function("w => document.querySelector('#wx-w_one .wx-h h3').textContent === w", arg=words)


def days(page: Any) -> int:
    return int(page.locator("#wx-w_one .wx-tbl tbody tr").count())


FULL = "#wx-w_one button[data-range=full]"
SHORT = "#wx-w_one button[data-range='30']"


def test_a_rows_full_history_is_read_only_once(watch: Callable[[], Any]) -> None:
    page = watch()
    page.click("#wr-w_one .more")
    page.click(FULL)
    heading(page, "Price, full history")
    page.click(SHORT)
    page.click(FULL)
    heading(page, "Price, full history")
    assert days(page) == 45
    assert len([u for u in page.asked if "/watchlist/api/card" in u]) == 1


def test_a_late_history_answer_never_overwrites_the_range_chosen_meanwhile(
    watch: Callable[[], Any],
) -> None:
    page = watch()
    held: list[Any] = []
    page.route("**/watchlist/api/card*", lambda route: held.append(route))
    page.click("#wr-w_one .more")
    with page.expect_request("**/watchlist/api/card*"):
        page.click(FULL)
    page.click(SHORT)
    with page.expect_response("**/watchlist/api/card*") as answer:
        held[0].fallback()
    answer.value.finished()
    frame(page)
    assert days(page) == 30
    assert "full history" not in page.locator("#wx-w_one .wx-h h3").inner_text()


def test_select_is_shown_once_the_script_that_works_it_runs(watch: Callable[[], Any]) -> None:
    page = watch()
    assert page.locator(".watch-page .w-select").is_visible()


@pytest.mark.parametrize(
    ("listed", "item", "press"),
    [("Trades", "Rename list…", "Rename"), ("Wants", "Delete list…", "Delete list")],
    ids=["rename", "delete"],
)
def test_a_lists_box_acts_on_the_list_whose_menu_opened_it(
    watch: Callable[[], Any], listed: str, item: str, press: str
) -> None:
    page = watch()
    page.click(f".wgrp[data-list='{listed}'] summary")
    page.get_by_role("menuitem", name=item).click()
    with page.expect_navigation():
        page.locator(".mtgbox").get_by_role("button", name=press, exact=True).click()
    assert page.posted[-1]["name"] == [listed]


BOX_SEEN = """() => new MutationObserver(() => {
  if (document.querySelector('.mtgbox-scrim')) sessionStorage.setItem('boxed', '1');
}).observe(document.body, {childList: true})"""


def test_stop_watching_goes_at_once_without_the_box_that_asks_first(
    watch: Callable[[], Any],
) -> None:
    page = watch()
    page.evaluate(BOX_SEEN)
    page.check("#wr-w_two .chk input")
    with page.expect_navigation():
        page.click(".watch-page .ui-bar a[data-box-open='w-stop']")
    assert page.evaluate("sessionStorage.getItem('boxed')") is None
    assert page.posted[-1]["do"] == ["remove"]


@pytest.fixture
def undo(browser: Any) -> Iterator[Callable[..., Any]]:
    contexts: list[Any] = []

    def go(preview_fails: bool = False) -> Any:
        answer = theme.render(
            "Page",
            UNDO_FORM,
            site="Gateway",
            signed_in=True,
            csrf="ab12",
            head_extra="<script src='/static/undo-box.js' defer></script>",
        )
        html = bytes(answer.body).decode()
        ctx = browser.new_context()
        contexts.append(ctx)

        def serve(route: Any) -> None:
            req = route.request
            path = req.url[len(BASE) :].split("?")[0]
            name = path[len("/static/") :]
            if path == "/p":
                route.fulfill(content_type="text/html; charset=utf-8", body=html)
            elif path == "/proposals/undo" and req.headers.get("x-requested-with") == "fetch":
                route.fulfill(status=500 if preview_fails else 200, content_type="text/html", body=UNDO_CARD)
            elif path == "/proposals/undo":
                route.fulfill(content_type="text/html", body="<h1 id='page'>Undo this change?</h1>")
            elif name in theme.STYLESHEETS:
                route.fulfill(content_type="text/css", body=theme.STYLESHEETS[name]())
            elif (theme.STATIC_DIR / name).is_file():
                route.fulfill(content_type="text/javascript", body=(theme.STATIC_DIR / name).read_bytes())
            else:
                route.fulfill(status=404, body="")

        ctx.route(f"{BASE}/**", serve)
        page = ctx.new_page()
        page.clock.install()
        open_page(page, f"{BASE}/p", idle=False)
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def test_the_boxs_undo_unlocks_only_after_the_gateways_minimum_form_age(
    undo: Callable[..., Any],
) -> None:
    page = undo()
    page.clock.pause_at(page.evaluate("Date.now()") + 1000)
    page.click("form[data-undo-box] button")
    press = page.locator(".mtgbox-scrim .acts button.primary")
    press.wait_for(state="attached")
    page.clock.run_for(int(clickguard.MIN_FORM_AGE * 1000))
    assert press.is_disabled()
    note = page.locator(".mtgbox-scrim #undo-lock")
    assert note.inner_text() == "Locked for a moment: it opens by itself." and note.is_visible()
    where = "b => [b.offsetTop, b.offsetHeight, b.closest('.mtgbox').offsetHeight]"
    place = press.evaluate(where)
    page.clock.run_for(2000)
    assert press.is_enabled() and not note.is_visible()
    assert press.evaluate(where) == place


def test_a_boxs_buttons_keep_their_size_from_the_first_frame_of_its_opening(
    undo: Callable[..., Any],
) -> None:
    page = undo()
    page.evaluate(
        """() => { window.sizes = new Set(); const look = () => {
          const b = document.querySelector('.mtgbox-scrim .acts button.primary');
          if (b) window.sizes.add(b.offsetWidth + 'x' + b.offsetHeight);
          requestAnimationFrame(look); }; look(); }"""
    )
    page.click("form[data-undo-box] button")
    page.locator(".mtgbox-scrim .acts button.primary:enabled").wait_for()
    assert len(page.evaluate("[...window.sizes]")) == 1, page.evaluate("[...window.sizes]")


def test_an_undo_preview_that_fails_still_reaches_the_undo_page(
    undo: Callable[..., Any],
) -> None:
    page = undo(preview_fails=True)
    with page.expect_navigation():
        page.click("form[data-undo-box] button")
    assert page.locator("#page").inner_text() == "Undo this change?"
