from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium, _page
from .test_suggest_browser import Server
from .waits import expect, frame, open_page, page_ready

pytest.importorskip("playwright")

NAMES = ["Shelob, Child of Ungoliant", "Shelob, Dread Weaver", "Shelob's Ambush"]

FORM = """<!doctype html><title>pick</title>
<form action="/went"><input name="q" data-suggest="static" data-suggest-submit
 data-options='["Sol Ring"]'></form>
<script>
window.handled = 0;
%s
</script>
<script src="/static/suggest.js"></script>"""

HOLD = (
    "document.querySelector('form').addEventListener('submit',"
    " e => { window.handled++; e.preventDefault(); });"
)


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("vc00c"))
    s.start()
    try:
        yield s
    finally:
        s.stop()


@contextmanager
def site_box(server: Server) -> Iterator:

    exe = _chromium()
    sid = server.sign_in()
    peeks: list[list[str]] = []

    def search(route) -> None:
        q = parse_qs(urlsplit(route.request.url).query)["q"][0].lower()
        names = NAMES[1:] if q == "she" else NAMES
        route.fulfill(content_type="application/json", body=json.dumps({"names": names, "complete": False}))

    def peek(route) -> None:
        names = parse_qs(urlsplit(route.request.url).query)["names"][0].split("|")
        peeks.append(names)
        cards = [{"name": n, "mana_cost": "{3}{B}", "type_line": "Creature"} for n in names]
        route.fulfill(content_type="application/json", body=json.dumps({"cards": cards}))

    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        page.route("**/scan/api/search*", search)
        page.route("**/scan/api/peek*", peek)
        open_page(page, f"{server.base}/account")
        yield page, peeks
        assert errors == []
        browser.close()


def typed(page, text: str):
    box = page.locator("#site-q")
    box.click()
    box.fill(text)
    expect(page.locator(".suggest-list li[role=option] .rich").first).to_be_visible()
    return box


def test_the_matched_letters_stay_marked_in_a_name_with_a_comma(server: Server) -> None:
    with site_box(server) as (page, _peeks):
        typed(page, "dread")
        row = page.locator(".suggest-list li[data-name='Shelob, Dread Weaver']")
        assert row.locator("mark").all_inner_texts() == ["Dread"]


def test_a_highlight_never_splits_a_card_name_apart(server: Server) -> None:
    with site_box(server) as (page, _peeks):
        typed(page, "elob")
        gaps = page.locator(".suggest-list li[data-name='Shelob, Dread Weaver'] mark").evaluate(
            "m => { const box = n => { const r = document.createRange(); r.selectNodeContents(n);"
            " return r.getBoundingClientRect(); };"
            " return [box(m).left - box(m.previousSibling).right,"
            " box(m.nextSibling).left - box(m).right]; }"
        )
        assert all(abs(g) <= 1 for g in gaps), gaps


def test_a_rows_watch_button_is_read_after_the_cards_name(server: Server) -> None:
    with site_box(server) as (page, _peeks):
        page.locator("#site-q").evaluate("i => i.setAttribute('data-suggest-watch', '[]')")
        typed(page, "shel")
        for row in page.locator(".suggest-list li[role=option][data-name^=Shelob]:not(.go)").all():
            assert row.locator(".wbtn").count() == 1
            assert row.evaluate("li => li.textContent.startsWith(li.dataset.name)")
            assert row.evaluate("li => li.lastElementChild.classList.contains('wbtn')")


def test_card_details_are_asked_for_only_once_for_each_name(server: Server) -> None:
    with site_box(server) as (page, peeks):
        typed(page, "shel")
        with page.expect_response("**/scan/api/search?q=she"):
            page.locator("#site-q").fill("she")
        expect(page.locator(".suggest-list li[role=option]:not(.go)")).to_have_count(2)
        expect(page.locator(".suggest-list li[role=option] .rich")).to_have_count(2)
        asked = [name for names in peeks for name in names]
        assert sorted(asked) == sorted(NAMES), peeks


def test_pressing_a_list_heading_keeps_the_box_focused_and_the_list_open(server: Server) -> None:
    with site_box(server) as (page, _peeks):
        typed(page, "shel")
        head = page.locator(".suggest-list li.head", has_text="Decks").first
        head.hover()
        page.mouse.down()
        page.mouse.up()
        assert page.evaluate("document.activeElement.id") == "site-q"
        expect(head).to_be_visible()


def test_picking_a_search_row_goes_where_the_row_points(server: Server) -> None:
    with site_box(server) as (page, _peeks):
        typed(page, "shel")
        page.locator(".suggest-list li.go", has_text="Search decks named").click()
        page.wait_for_url("**/search?name=shel")


@pytest.mark.parametrize(
    "script,stays", [(HOLD, True), ("", False)], ids=["a-handler-takes-over", "no-handler"]
)
def test_without_request_submit_a_pick_leaves_the_page_only_when_no_handler_took_over(
    server: Server, script: str, stays: bool
) -> None:

    exe = _chromium()
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page()
        page.add_init_script("delete HTMLFormElement.prototype.requestSubmit;")
        page.route("**/pick-form", lambda r: r.fulfill(content_type="text/html", body=FORM % script))
        page.route("**/went*", lambda r: r.fulfill(content_type="text/html", body="<title>went</title>"))
        open_page(page, f"{server.base}/pick-form")
        assert page.evaluate("() => !('requestSubmit' in HTMLFormElement.prototype)")
        page.locator("input[name=q]").click()
        page.locator("input[name=q]").fill("sol")
        page.locator(".suggest-list li[role=option]").click()
        if stays:
            page.wait_for_function("() => window.handled === 1")
            page.evaluate("() => new Promise(r => setTimeout(r, 100))")
            page_ready(page)
            assert urlsplit(page.url).path == "/pick-form"
        else:
            page.wait_for_url("**/went?q=Sol+Ring")
        browser.close()


PAGE = """<!doctype html><title>box</title><meta name="viewport" content="width=device-width">
<form action="/went"><div style="height:%dpx"></div>%s<div style="height:1500px"></div></form>
<script src="/static/suggest.js"></script>"""

TYPED_BOX = '<input name="q" data-suggest="cards" data-suggest-submit>'


def picklist(rows: int) -> str:
    options = json.dumps([f"Member {i}" for i in range(rows)])
    return f'<input name="q" data-suggest="list" data-options=\'{options}\'>'


@contextmanager
def small_page(server: Server, body: str, *, above: int = 0, height: int = 700) -> Iterator:

    exe = _chromium()
    with borrowed() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 390, "height": height}, reduced_motion="reduce")
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        html = PAGE % (above, body)
        page.route("**/box", lambda r: r.fulfill(content_type="text/html", body=html))
        page.route("**/went*", lambda r: r.fulfill(content_type="text/html", body="<title>went</title>"))
        open_page(page, f"{server.base}/box")
        yield page
        assert errors == []
        browser.close()


@contextmanager
def typed_box(server: Server, *, complete: bool = True) -> Iterator:
    asked: list[str] = []
    mode: dict[str, str] = {}
    held: list = []

    def search(route) -> None:
        q = parse_qs(urlsplit(route.request.url).query)["q"][0]
        asked.append(q)
        how = mode.get(q, "")
        if how == "hold":
            held.append(route)
        elif how == "busy":
            route.fulfill(status=503, content_type="application/json", body="{}")
        elif how == "offline":
            route.abort()
        else:
            names = [n for n in ("Shelob", "Shellfish", "Abbey") if q.lower() in n.lower()]
            route.fulfill(
                content_type="application/json", body=json.dumps({"names": names, "complete": complete})
            )

    with small_page(server, TYPED_BOX) as page:
        page.route("**/scan/api/search*", search)
        yield page, asked, mode, held


ROWS = ".suggest-list li[role=option]"


def fill(page, text: str, rows: list[str]) -> None:
    page.locator("input[name=q]").fill(text)
    expect(page.locator(ROWS)).to_have_text(rows)


@pytest.mark.parametrize(
    "complete,asked", [(True, ["sh"]), (False, ["sh", "shell"])], ids=["whole", "marked-incomplete"]
)
def test_only_a_complete_shorter_answer_is_narrowed_without_asking_again(
    server: Server, complete: bool, asked: list[str]
) -> None:
    with typed_box(server, complete=complete) as (page, requests, _mode, _held):
        page.locator("input[name=q]").click()
        fill(page, "sh", ["Shelob", "Shellfish"])
        fill(page, "shell", ["Shellfish"])
        assert requests == asked


def test_an_error_answer_is_neither_shown_as_no_such_card_nor_remembered(server: Server) -> None:
    with typed_box(server, complete=False) as (page, requests, mode, _held):
        page.locator("input[name=q]").click()
        fill(page, "sh", ["Shelob", "Shellfish"])
        mode["ab"] = "busy"
        with page.expect_response("**/scan/api/search?q=ab"):
            page.locator("input[name=q]").fill("ab")
        expect(page.locator(".suggest-list")).to_be_hidden()
        assert page.locator(".suggest-list li.none").count() == 0
        mode.clear()
        fill(page, "sh", ["Shelob", "Shellfish"])
        fill(page, "ab", ["Abbey"])
        assert requests.count("ab") == 2


def test_an_offline_lookup_keeps_the_names_already_shown(server: Server) -> None:
    with typed_box(server, complete=False) as (page, _requests, mode, _held):
        page.locator("input[name=q]").click()
        fill(page, "sh", ["Shelob", "Shellfish"])
        mode["shel"] = "offline"
        with page.expect_event("requestfailed"):
            page.locator("input[name=q]").fill("shel")
        frame(page)
        expect(page.locator(ROWS)).to_have_text(["Shelob", "Shellfish"])


def test_a_late_answer_never_replaces_the_newer_list(server: Server) -> None:
    with typed_box(server, complete=False) as (page, _requests, mode, held):
        page.locator("input[name=q]").click()
        fill(page, "ab", ["Abbey"])
        mode["sh"] = "hold"
        with page.expect_request("**/scan/api/search?q=sh"):
            page.locator("input[name=q]").fill("sh")
        fill(page, "ab", ["Abbey"])
        with page.expect_event("requestfinished"):
            held[0].fulfill(content_type="application/json", body='{"names": ["Shelob"]}')
        frame(page)
        expect(page.locator(ROWS)).to_have_text(["Abbey"])


def test_enter_over_an_older_list_sends_the_typed_text_when_the_answer_has_no_row(server: Server) -> None:
    with typed_box(server, complete=False) as (page, _requests, mode, held):
        page.locator("input[name=q]").click()
        fill(page, "sh", ["Shelob", "Shellfish"])
        mode["shzz"] = "hold"
        with page.expect_request("**/scan/api/search?q=shzz"):
            page.locator("input[name=q]").fill("shzz")
        page.locator("input[name=q]").press("Enter")
        assert urlsplit(page.url).path == "/box"
        held[0].fulfill(content_type="application/json", body='{"names": []}')
        page.wait_for_url("**/went?q=shzz")


def box_top(page) -> float:
    return page.locator("input[name=q]").evaluate("i => i.getBoundingClientRect().top")


@pytest.mark.parametrize(
    "above,rows,moved", [(600, 30, True), (100, 4, False)], ids=["low-on-the-screen", "list-fits"]
)
def test_a_pick_list_that_would_open_under_the_keyboard_brings_its_box_to_the_top(
    server: Server, above: int, rows: int, moved: bool
) -> None:
    with small_page(server, picklist(rows), above=above) as page:
        page.locator("input[name=q]").click()
        expect(page.locator(ROWS)).to_have_count(rows)
        frame(page)
        assert (box_top(page) < 40) is moved, box_top(page)


def test_a_keyboard_that_opens_after_the_focus_moves_the_box_up_then(server: Server) -> None:
    with small_page(server, picklist(12), above=200, height=900) as page:
        page.locator("input[name=q]").click()
        expect(page.locator(ROWS)).to_have_count(12)
        frame(page)
        assert box_top(page) > 180
        page.set_viewport_size({"width": 390, "height": 380})
        page.wait_for_function("() => document.querySelector('input').getBoundingClientRect().top < 40")
