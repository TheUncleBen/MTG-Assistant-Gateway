from __future__ import annotations

import re
from collections.abc import Iterator

import pytest

from .test_editor_browser import _link
from .test_lists_page import WHO, _seed
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import expect, open_page, page_ready

pytest.importorskip("playwright")

PICTURE_WAY = re.compile(r".*/lists/api/custom_picture/.*")


@pytest.fixture(scope="module")
def server(tmp_path_factory) -> Iterator[tuple[Server, str]]:
    s = Server(tmp_path_factory.mktemp("kept_vb03b"))
    _seed(s.ark)
    s.ark.account.customs[WHO][0]["frontImageUrl"] = "https://cdn.example/41.png"
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        yield s, _link(s)
    finally:
        s.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            yield b
        finally:
            b.close()


@pytest.fixture
def visit(server, browser) -> Iterator:
    s, sid = server
    made: list = []
    errors: list[str] = []

    def go(path: str, *, width: int = 1280, script: str = "", setup=None):
        ctx = browser.new_context(viewport={"width": width, "height": 700}, reduced_motion="reduce")
        made.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        if script:
            ctx.add_init_script(script)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        if setup:
            setup(page)
        open_page(page, f"{s.base}{path}")
        return page

    yield go
    for ctx in made:
        ctx.close()
    assert errors == []


def test_a_browser_that_refuses_scroll_options_still_runs_the_rest_of_the_page(visit) -> None:
    page = visit(
        "/lists/templates",
        script="Element.prototype.scrollIntoView = function (o) {"
        " if (typeof o === 'object') throw new TypeError('no options'); };",
    )
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Ramp").first
    row.locator(".kebab").click()
    expect(page.locator(".ctxmenu")).to_be_visible()


def test_new_after_an_edit_opens_an_empty_box(visit) -> None:
    page = visit("/lists/templates")
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Ramp").first
    row.locator(".kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
    name = page.locator("#tpl-box input[name=name]")
    expect(name).to_have_value("Ramp")
    page.keyboard.press("Escape")
    page.locator(".mtgbox-scrim").wait_for(state="detached")
    page.locator(".lp [data-box-open='tpl-box']").first.click()
    expect(name).to_be_visible()
    expect(name).to_have_value("")


def test_a_boxs_form_is_sent_once_however_often_it_is_pressed_before_the_page_returns(visit) -> None:
    page = visit("/lists/templates")
    page.evaluate(
        "() => { window.__sent = 0;"
        " addEventListener('submit', (e) => { window.__sent++; e.preventDefault(); }); }"
    )
    page.locator(".lp [data-box-open='tpl-box']").first.click()
    page.locator("#tpl-box input[name=name]").fill("Draw")
    send = page.locator("#tpl-box .acts button[type=submit]").last
    send.click()
    send.click(force=True)
    assert page.evaluate("() => window.__sent") == 1
    expect(send).to_be_disabled()


def test_the_member_hears_why_an_undo_failed_and_the_page_shows_it_once_it_worked(visit) -> None:
    page = visit("/collection/wants")
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Sol Ring").first
    count = row.locator(".lp-step b.n")
    expect(count).to_have_text("1")
    row.locator(".lp-step button").last.click()
    expect(count).to_have_text("2")
    undo = page.locator(".toast button", has_text="Undo")
    expect(undo).to_be_visible()
    page.route("**/lists/pins", lambda route: route.abort())
    undo.click()
    expect(page.locator(".toast", has_text="No connection")).to_be_visible()
    page.unroute("**/lists/pins")
    row.locator(".lp-step button").last.click()
    expect(count).to_have_text("3")
    with page.expect_navigation(timeout=8000):
        page.locator(".toast button:enabled", has_text="Undo").last.click()
    page_ready(page)
    expect(count).to_have_text("2")


def test_the_themed_deck_list_says_what_the_box_is_doing_and_what_it_was_told(visit) -> None:
    page = visit("/lists/templates")
    held: list = []
    page.route("**/api/decks/mine*", lambda route: held.append(route))
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Ramp").first
    row.locator(".kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Add to a deck…").click()
    shown = page.locator(".mtgbox[role=dialog]:not([hidden]) select[name=deck] + button.msel-btn")
    expect(shown).to_have_text("Reading your decks…")
    held[0].fulfill(json={"ok": True, "decks": [], "message": "No decks here yet."})
    expect(shown).to_have_text("No decks here yet.")


def test_a_custom_picture_that_failed_before_the_script_ran_is_named_too(visit) -> None:
    def late(p) -> None:
        p.route(PICTURE_WAY, lambda route: route.fulfill(status=404))
        failed = "() => [...document.images].some((i) => i.src && i.complete && !i.naturalWidth)"
        p.route(
            re.compile(r".*/lists[^/]*[.]js.*"),
            lambda route: (p.wait_for_function(failed, polling=50), route.continue_()),
        )

    page = visit("/lists/custom", setup=late)
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Grizzled Mentor").first
    expect(row.locator(".lp-thumb-none")).to_be_visible()


def test_a_custom_picture_that_cannot_be_served_leaves_one_glyph_tile_and_no_name_tile(visit) -> None:
    page = visit(
        "/lists/custom",
        setup=lambda p: p.route(PICTURE_WAY, lambda route: route.fulfill(status=404)),
    )
    row = page.locator(".lp .ui-table .tr[data-row]", has_text="Grizzled Mentor").first
    expect(row.locator(".lp-thumb-none")).to_be_visible()
    expect(row).to_contain_text("picture unavailable")
    expect(row.locator(".img-fallback")).to_have_count(0)
