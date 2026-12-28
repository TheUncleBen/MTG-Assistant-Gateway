from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from . import fake_archidekt as FA
from .test_editor_browser import _link
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

OPTIONS = {
    "ok": True,
    "partial": False,
    "sets": [],
    "blocks": [],
    "criteria": [],
    "types": [{"label": "Card types", "values": ["Creature", "Goblin"]}],
}
DECKS = {"ok": True, "decks": [{"id": 1, "name": "Alpha"}, {"id": 2, "name": "Beta"}]}


def _li(name: str, **data: str) -> str:
    attrs = "".join(f" data-{k}='{v}'" for k, v in data.items())
    pic = f"<button type='button' class='pic' data-card='{name}'{attrs}>{name}</button>"
    return f"<ul class='cardgrid'><li>{pic}<button type='button' data-add='{name}'>Add</button></li></ul>"


def _found(html: str) -> dict:
    return {"ok": True, "html": html, "total": 1, "has_more": False, "page": 1}


def _json(route, body: dict) -> None:
    route.fulfill(content_type="application/json", body=json.dumps(body))


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    s = Server(Path(tmp_path_factory.mktemp("va01c")))
    s.ark.users["alice"] = dict(FA.FakeArchidekt().users["alice"])
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        sid = _link(s)
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            try:
                yield s, browser, sid
            finally:
                browser.close()
    finally:
        s.stop()


@pytest.fixture
def cards(site) -> Iterator[tuple]:
    server, browser, sid = site
    contexts = []
    errors: list[str] = []

    def make(width: int = 1280, *, options: dict | None = None, init: str = "", clock: bool = False):
        ctx = browser.new_context(viewport={"width": width, "height": 860}, has_touch=width < 900)
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        if init:
            page.add_init_script(init)
        if clock:
            page.clock.install()
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/api/" in r.url else None)
        page.route("**/cards/api/options", lambda r: _json(r, options or OPTIONS))
        page.route("**/cards/api/search?*", lambda r: _json(r, _found(_li("Sample Card"))))
        page.route("**/cards/api/text?*", lambda r: _json(r, {"ok": True, "card": {"text": "Draw a card."}}))
        page.route("**/api/decks/mine", lambda r: _json(r, DECKS))
        page.route(
            "**/api/v1/decks/*?cards=0",
            lambda r: _json(r, {"ok": True, "categories": [f"Cat of {r.request.url.split('?')[0][-1]}"]}),
        )
        return page, asked

    make.base = server.base
    yield make
    for ctx in contexts:
        ctx.close()
    assert not errors, errors


def _searches(asked: list[str]) -> list[dict]:
    return [parse_qs(urlsplit(u).query) for u in asked if "/cards/api/search" in u]


def _search_for(page, text: str) -> None:
    page.locator("#cs-form [name=q]").fill(text)
    page.locator("#cs-results .pic").wait_for()


def _show_filters(page) -> None:
    if not page.locator("#p-t").is_visible():
        page.locator("#cs-form .sp-open").click()


def _open_add(page) -> None:
    page.locator("#cs-results button[data-add]").click()
    page.locator(".addsheet.open").wait_for()
    page.locator("#ad-cat option", has_text="Cat of").wait_for(state="attached")


def test_filter_rows_left_empty_send_nothing(cards) -> None:
    page, asked = cards()
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    assert not {"st", "sto", "stv", "pc", "po", "pv", "fs", "f"} & set(_searches(asked)[-1])


def test_a_changed_query_dims_the_results_before_anything_is_asked(cards) -> None:
    page, asked = cards()
    open_page(page, f"{cards.base}/cards")
    busy = page.evaluate(
        "() => { const q = document.querySelector('#cs-form [name=q]'); q.value = 'sol';"
        " q.dispatchEvent(new Event('input', {bubbles: true}));"
        " return document.getElementById('cs-results').getAttribute('aria-busy'); }"
    )
    assert busy == "true" and _searches(asked) == []


def test_a_shared_address_leaves_the_view_to_its_reader(cards) -> None:
    page, asked = cards()
    open_page(page, f"{cards.base}/cards?view=list")
    _search_for(page, "sol")
    assert _searches(asked)[-1]["view"] == ["list"]
    assert parse_qs(urlsplit(page.url).query) == {"q": ["sol"]}


def test_writing_the_search_into_the_address_keeps_the_history_entrys_state(cards) -> None:
    page, _ = cards()
    open_page(page, f"{cards.base}/cards")
    page.evaluate("() => history.replaceState({mark: 7}, '')")
    _search_for(page, "sol")
    assert "q=sol" in page.url
    assert page.evaluate("() => history.state && history.state.mark") == 7


def test_a_frame_that_refuses_to_rewrite_the_address_still_searches(cards) -> None:
    page, _ = cards(init="history.replaceState = () => { throw new DOMException('no', 'SecurityError'); };")
    page.route("**/static/searchpanel.js*", lambda r: r.fulfill(content_type="text/javascript", body=""))
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")


def test_a_newer_search_cancels_the_older_so_its_late_answer_is_never_shown(cards) -> None:
    page, _ = cards()
    held: list = []
    page.route("**/cards/api/search?*", lambda r: held.append(r))
    open_page(page, f"{cards.base}/cards")
    box = page.locator("#cs-form [name=q]")
    with page.expect_request(lambda r: "q=old" in r.url):
        box.fill("old")
    with page.expect_request(lambda r: "q=new" in r.url):
        box.fill("new")
    poll(page, lambda: len(held) == 2)
    _json(held[1], _found(_li("Newer Card")))
    page.locator("#cs-results .pic[data-card='Newer Card']").wait_for()
    _json(held[0], _found(_li("Older Card")))
    page.evaluate("() => fetch('/cards/api/options').then(r => r.json())")
    assert page.locator("#cs-results .pic").get_attribute("data-card") == "Newer Card"


@pytest.mark.parametrize(
    "answer,wait_ms",
    [({**OPTIONS, "partial": True}, 61_000), ({"ok": False, "message": "Lists are busy."}, 6_000)],
    ids=["a-part-list-is-asked-again-only-after-a-minute", "a-failed-read-is-retold-for-a-few-seconds"],
)
def test_a_pickers_list_is_never_asked_for_once_per_keystroke(cards, answer: dict, wait_ms: int) -> None:
    page, asked = cards(options=answer, clock=True)
    with page.expect_response("**/cards/api/options"):
        open_page(page, f"{cards.base}/cards")
    _show_filters(page)
    box = page.locator("#p-t")
    box.press_sequentially("gobl")
    page.locator("#o-t li").first.wait_for()
    if not answer["ok"]:
        assert page.locator("#o-t li").inner_text() == "Lists are busy."
    assert sum("/cards/api/options" in u for u in asked) == 1
    page.clock.fast_forward(wait_ms)
    with page.expect_response("**/cards/api/options"):
        box.press("i")
    assert sum("/cards/api/options" in u for u in asked) == 2


def test_only_the_chosen_chips_are_searched_never_what_is_typed_in_the_picker(cards) -> None:
    page, asked = cards()
    open_page(page, f"{cards.base}/cards")
    _show_filters(page)
    page.locator("#p-t").click()
    page.locator("#o-t li.opt", has_text="Creature").click()
    page.locator("#p-t").fill("gob")
    with page.expect_request("**/cards/api/search?*q=sol*"):
        page.locator("#cs-form [name=q]").fill("sol")
    assert _searches(asked)[-1]["t"] == ["creature"]


def test_a_pickers_list_closes_when_focus_leaves_it_from_a_chips_button(cards) -> None:
    page, _ = cards(clock=True)
    open_page(page, f"{cards.base}/cards")
    _show_filters(page)
    page.locator("#p-t").click()
    page.locator("#o-t li.opt", has_text="Creature").click()
    page.locator("#p-t").press("g")
    page.locator("#o-t").wait_for()
    page.locator("[data-picker=t] .chips .x").focus()
    page.clock.run_for(500)
    assert page.locator("#o-t").is_visible()
    page.locator("#cs-form [name=q]").focus()
    page.clock.run_for(500)
    assert page.locator("#o-t").is_hidden()


@pytest.mark.parametrize("name", ["Sample Card", "constructor"])
def test_opening_a_card_reads_its_text_once_whatever_it_is_called(cards, name: str) -> None:
    page, asked = cards()
    page.route("**/cards/api/search?*", lambda r: _json(r, _found(_li(name))))
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    page.locator("#cs-results .pic").click()
    page.locator(".cardview.open", has_text="Draw a card.").wait_for(timeout=5_000)
    assert sum("/cards/api/text" in u for u in asked) == 1


def test_escape_closes_an_open_list_in_the_add_sheet_and_not_the_sheet(cards) -> None:
    page, _ = cards()
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    _open_add(page)
    page.locator(".addsheet .msel-btn").first.click()
    page.locator(".msel-list").wait_for()
    page.keyboard.press("Escape")
    page.locator(".msel-list").wait_for(state="detached")
    assert page.locator(".addsheet.open").count() == 1


def test_adding_still_works_where_the_browser_refuses_to_remember_the_deck(cards) -> None:
    page, _ = cards(init="Storage.prototype.setItem = () => { throw new DOMException('full'); };")
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    _open_add(page)
    page.evaluate(
        "() => { const s = document.getElementById('ad-deck'); s.value = '2';"
        " s.dispatchEvent(new Event('change', {bubbles: true})); }"
    )
    page.locator("#ad-cat option", has_text="Cat of 2").wait_for(state="attached", timeout=5_000)


def test_back_on_a_phone_closes_the_add_sheet_and_stays_on_the_page(cards) -> None:
    page, _ = cards(390)
    open_page(page, f"{cards.base}/decks")
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    _open_add(page)
    page.evaluate("() => history.back()")
    expect(page.locator(".addsheet.open")).to_have_count(0, timeout=5_000)
    assert urlsplit(page.url).path == "/cards"


@pytest.mark.parametrize("how", ["keep-it", "escape"])
def test_turning_down_save_anyway_rejects_the_proposal_made_for_the_question(cards, how: str) -> None:
    page, asked = cards()
    page.route(
        "**/api/v1/decks/1/edit",
        lambda r: _json(
            r, {"ok": True, "needs_confirm": True, "why": "Big change.", "proposal_id": "p-7", "version": 1}
        ),
    )
    page.route("**/api/v1/proposals/p-7/reject", lambda r: _json(r, {"ok": True}))
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    _open_add(page)
    page.locator(".addsheet button[type=submit]").click()
    keep = page.get_by_role("button", name="Don't save")
    keep.wait_for()
    with page.expect_request("**/api/v1/proposals/p-7/reject", timeout=5_000):
        if how == "escape":
            page.keyboard.press("Escape")
        else:
            keep.click()
    assert sum(u.endswith("/edit") for u in asked) == 1


def test_a_separator_in_the_card_viewer_never_starts_a_line(cards) -> None:
    page, _ = cards()
    li = _li("Sample Card", set="CMM 411", rarity="rare", finish="foil", price="19.99")
    page.route("**/cards/api/search?*", lambda r: _json(r, _found(li)))
    open_page(page, f"{cards.base}/cards")
    _search_for(page, "sol")
    page.locator("#cs-results .pic").click()
    value = page.locator(".cardview.open .printrow .val")
    value.wait_for()
    wrapped, stranded = value.evaluate(
        """el => {
          const node = el.firstChild, text = node.data;
          const top = i => { const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + 1);
            return r.getBoundingClientRect().top; };
          let wrapped = 0; const stranded = [];
          el.style.display = 'block'; el.style.flex = 'none';
          for (let w = 40; w <= 260; w += 2) {
            el.style.width = w + 'px';
            if (top(text.length - 1) > top(0) + 2) wrapped++;
            for (let i = text.indexOf('·'); i >= 0; i = text.indexOf('·', i + 1)) {
              let j = i - 1; while (/\\s/.test(text[j])) j--;
              if (Math.abs(top(i) - top(j)) > 2) stranded.push(w);
            }
          }
          return [wrapped, stranded];
        }"""
    )
    assert wrapped and stranded == []


def test_a_fast_typist_sends_one_search_and_not_one_per_letter(cards) -> None:
    page, asked = cards(clock=True)
    open_page(page, f"{cards.base}/cards")
    before = len(_searches(asked))
    box = page.locator("#cs-form [name=q]")
    for letter in "sol":
        box.press_sequentially(letter)
        page.clock.run_for(20)
    page.clock.run_for(3000)
    page.locator("#cs-results .pic").wait_for()
    assert [s["q"] for s in _searches(asked)[before:]] == [["sol"]]
