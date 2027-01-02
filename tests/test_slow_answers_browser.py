from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .test_editor_browser import PNG, _link
from .test_scan_browser import Server as ScanServer
from .test_scan_browser import _chromium_path
from .test_scan_browser import server as scan_server  # noqa: F401
from .test_suggest_browser import Server
from .waits import expect, open_page, poll, quiet, reload_page

pytest.importorskip("playwright")

SESSIONS = "**/scan/api/sessions*"


class Held:
    def __init__(self, page, pattern, method: str | tuple[str, ...] = "POST") -> None:
        self.page = page
        self.methods = (method,) if isinstance(method, str) else method
        self.waiting: list = []
        self.seen: list = []
        self.open = False
        page.route(pattern, self._take)

    def _take(self, route) -> None:
        if route.request.method not in self.methods:
            route.fallback()
            return
        self.seen.append(route.request)
        if self.open:
            route.fallback()
        else:
            self.waiting.append(route)

    def wait(self, n: int = 1) -> None:
        poll(self.page, lambda: len(self.seen) >= n, timeout=10_000)

    def let_go(self) -> None:
        self.waiting.pop(0).fallback()

    def let_all_go(self) -> None:
        self.open = True
        while self.waiting:
            self.let_go()


@contextmanager
def signed_in(server, sid: str, **ctx_opts) -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 1280, "height": 900}, service_workers="block", **ctx_opts
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        yield page
        assert errors == []
        browser.close()


CARD = (
    "([name, n]) => window.__scan.addItem({status: 'exact', quantity: n, card: {name,"
    " scryfall_id: 'id-' + name, set: 'cmr', collector_number: '1'}})"
)


@pytest.fixture
def scan(scan_server: ScanServer):  # noqa: F811
    with signed_in(scan_server, scan_server.sign_in()) as page:
        page.gateway = scan_server
        open_page(page, f"{scan_server.base}/scan", idle=False)
        page.get_by_role("tab", name="Type").click()
        page.evaluate(CARD, ["Sol Ring", 1])
        yield page


def _list(page, name: str = "") -> None:
    page.get_by_role("tab", name="List").click()
    if name:
        page.fill("#session-name", name)


def _saved(page) -> list[tuple[str, dict[str, int]]]:
    with page.gateway.db.tx() as c:
        rows = c.execute("SELECT name, items_json FROM scan_sessions ORDER BY created_at").fetchall()
    return [(r["name"], {i["name"]: i["quantity"] for i in json.loads(r["items_json"])}) for r in rows]


def test_a_card_changed_while_the_scan_is_saved_stays_unsaved(scan) -> None:
    _list(scan, "Trade")
    held = Held(scan, SESSIONS)
    scan.click("#save-btn")
    held.wait()
    scan.locator("#items .plus").click()
    held.let_all_go()
    expect(scan.locator("#list-msg")).to_contain_text("Saved as Trade")
    expect(scan.locator("#summary")).to_contain_text("unsaved changes")
    expect(scan.locator("#items input")).to_have_value("2")
    assert _saved(scan) == [("Trade", {"Sol Ring": 1})]
    scan.click("#save-btn")
    poll(scan, lambda: _saved(scan) == [("Trade", {"Sol Ring": 2})])
    expect(scan.locator("#summary")).not_to_contain_text("unsaved changes")


def test_a_name_typed_while_the_scan_is_saved_is_kept(scan) -> None:
    _list(scan, "Trade")
    held = Held(scan, SESSIONS)
    scan.click("#save-btn")
    held.wait()
    scan.fill("#session-name", "Trade binder")
    held.let_all_go()
    expect(scan.locator("#list-msg")).to_contain_text("Saved as Trade.")
    expect(scan.locator("#session-name")).to_have_value("Trade binder")
    expect(scan.locator("#summary")).to_contain_text("unsaved changes")


def test_save_pressed_twice_keeps_one_scan_with_the_latest_cards(scan) -> None:
    _list(scan, "Trade")
    held = Held(scan, SESSIONS)
    scan.click("#save-btn")
    held.wait()
    scan.click("#save-btn")
    scan.locator("#items .plus").click()
    scan.click("#save-btn")
    held.let_all_go()
    poll(scan, lambda: _saved(scan) == [("Trade", {"Sol Ring": 2})])
    expect(scan.locator("#list-msg .notice")).to_have_count(1)
    expect(scan.locator("#summary")).not_to_contain_text("unsaved changes")
    assert len(held.seen) == 1


def test_new_deck_pressed_while_the_scan_is_saved_uses_that_scan(scan) -> None:
    _list(scan, "Trade")
    held = Held(scan, SESSIONS)
    scan.click("#save-btn")
    held.wait()
    scan.locator("#items .plus").click()
    scan.get_by_role("button", name="New deck from these cards").click()
    held.let_all_go()
    scan.wait_for_url("**/decks/new?scan_session=*")
    assert _saved(scan) == [("Trade", {"Sol Ring": 2})]


def test_a_new_scan_started_during_a_save_is_its_own_scan(scan) -> None:
    _list(scan, "Trade")
    held = Held(scan, SESSIONS)
    scan.click("#save-btn")
    held.wait()
    scan.get_by_role("button", name="New scan").click()
    scan.locator(".mtgbox").get_by_role("button", name="Start new scan").click()
    scan.evaluate(CARD, ["Counterspell", 3])
    held.let_all_go()
    expect(scan.locator("#list-msg")).to_contain_text("Saved as Trade")
    _list(scan, "Second")
    scan.click("#save-btn")
    poll(scan, lambda: len(_saved(scan)) == 2)
    assert _saved(scan) == [("Trade", {"Sol Ring": 1}), ("Second", {"Counterspell": 3})]


def _saved_scans(page, *names: str) -> None:
    for name in names:
        page.evaluate(
            "(name) => window.__scan.api('/scan/api/sessions', 'POST',"
            " {name, items: window.__scan.state.items})",
            name,
        )
    page.get_by_role("tab", name="Sessions").click()


def _open_saved(page, name: str, asks: bool = True) -> None:
    page.locator(".sessions li a", has_text=name).click()
    if asks:
        page.locator(".mtgbox").get_by_role("button", name="Open without saving").click()


def test_a_saved_scan_opened_late_does_not_replace_a_new_scan(scan) -> None:
    _saved_scans(scan, "First")
    held = Held(scan, "**/scan/api/sessions/*", "GET")
    _open_saved(scan, "First")
    held.wait()
    _list(scan)
    scan.get_by_role("button", name="New scan").click()
    scan.locator(".mtgbox").get_by_role("button", name="Start new scan").click()
    scan.evaluate(CARD, ["Counterspell", 3])
    held.let_all_go()
    scan.wait_for_timeout(300)
    assert scan.evaluate("() => window.__scan.state.items.map(i => i.name)") == ["Counterspell"]


def test_a_saved_scan_opened_late_does_not_replace_the_next_one(scan) -> None:
    _saved_scans(scan, "First", "Second")
    held = Held(scan, "**/scan/api/sessions/*", "GET")
    _open_saved(scan, "First")
    held.wait()
    _list(scan)
    scan.get_by_role("tab", name="Sessions").click()
    _open_saved(scan, "Second")
    held.wait(2)
    held.waiting.pop().fallback()
    expect(scan.locator("#session-name")).to_have_value("Second")
    held.let_go()
    scan.wait_for_timeout(300)
    assert scan.evaluate("() => window.__scan.state.sessionName") == "Second"


def test_a_scan_deleted_during_its_save_opens_no_new_deck(scan) -> None:
    _list(scan, "Trade")
    scan.click("#save-btn")
    expect(scan.locator("#list-msg")).to_contain_text("Saved as Trade")
    scan.locator("#items .plus").click()
    late = []

    def keep_the_answer(route) -> None:
        if route.request.method == "PUT":
            late.append((route, route.fetch()))
        else:
            route.fallback()

    scan.route("**/scan/api/sessions/*", keep_the_answer)
    scan.get_by_role("button", name="New deck from these cards").click()
    poll(scan, lambda: len(late) == 1)
    scan.get_by_role("tab", name="Sessions").click()
    scan.get_by_role("button", name="Delete Trade").click()
    scan.locator(".mtgbox").get_by_role("button", name="Delete").click()
    poll(scan, lambda: _saved(scan) == [])
    late[0][0].fulfill(response=late[0][1])
    scan.wait_for_timeout(300)
    assert scan.url.endswith("/scan")


def test_a_new_scan_deleted_during_its_first_save_opens_no_new_deck(scan) -> None:
    _list(scan, "Trade")
    late = []

    def keep_the_answer(route) -> None:
        if route.request.method == "POST":
            late.append((route, route.fetch()))
        else:
            route.fallback()

    scan.route("**/scan/api/sessions", keep_the_answer)
    scan.get_by_role("button", name="New deck from these cards").click()
    poll(scan, lambda: len(late) == 1)
    scan.get_by_role("tab", name="Sessions").click()
    scan.get_by_role("button", name="Delete Trade").click()
    scan.locator(".mtgbox").get_by_role("button", name="Delete").click()
    poll(scan, lambda: _saved(scan) == [])
    late[0][0].fulfill(response=late[0][1])
    scan.wait_for_timeout(300)
    assert scan.url.endswith("/scan")
    assert scan.evaluate("() => window.__scan.state.sessionId") is None
    assert scan.evaluate("() => window.__scan.state.dirty") is True


def test_a_scan_whose_delete_failed_during_its_first_save_is_kept(scan) -> None:
    _list(scan, "Trade")
    late, deletes = [], []

    def keep_the_answer(route) -> None:
        if route.request.method == "POST":
            late.append((route, route.fetch()))
        else:
            route.fallback()

    def hold_the_delete(route) -> None:
        if route.request.method == "DELETE":
            deletes.append(route)
        else:
            route.fallback()

    scan.route("**/scan/api/sessions", keep_the_answer)
    scan.route("**/scan/api/sessions/*", hold_the_delete)
    scan.click("#save-btn")
    poll(scan, lambda: len(late) == 1)
    scan.get_by_role("tab", name="Sessions").click()
    scan.get_by_role("button", name="Delete Trade").click()
    scan.locator(".mtgbox").get_by_role("button", name="Delete").click()
    poll(scan, lambda: len(deletes) == 1)
    late[0][0].fulfill(response=late[0][1])
    scan.wait_for_timeout(300)
    deletes[0].fulfill(
        status=500, headers={"X-MTG-Answered": "1"}, content_type="application/json", body='{"ok": false}'
    )
    poll(scan, lambda: scan.evaluate("() => !!window.__scan.state.sessionId"))
    assert scan.evaluate("() => window.__scan.state.dirty") is False
    assert _saved(scan) == [("Trade", {"Sol Ring": 1})]
    expect(scan.locator("#panel .notice.error")).to_contain_text("Could not delete “Trade”")


def test_a_saved_scan_that_cannot_be_opened_says_so(scan) -> None:
    _saved_scans(scan, "First")
    scan.route(
        "**/scan/api/sessions/*",
        lambda route: route.fulfill(status=500, content_type="application/json", body='{"ok": false}'),
    )
    _open_saved(scan, "First")
    expect(scan.locator("#panel .notice.error")).to_contain_text("Could not open “First”")


def test_a_save_that_names_the_scan_does_not_stop_the_next_one_from_opening(scan) -> None:
    _saved_scans(scan, "Second")
    _list(scan)
    saving = Held(scan, "**/scan/api/sessions")
    scan.click("#save-btn")
    saving.wait()
    opening = Held(scan, "**/scan/api/sessions/*", "GET")
    scan.get_by_role("tab", name="Sessions").click()
    _open_saved(scan, "Second", asks=False)
    opening.wait()
    saving.let_all_go()
    poll(scan, lambda: scan.evaluate("() => !!window.__scan.state.sessionName"))
    opening.let_all_go()
    expect(scan.locator("#session-name")).to_have_value("Second")


def test_cards_taken_off_the_list_do_not_go_to_the_binder(scan) -> None:
    scan.evaluate(CARD, ["Counterspell", 3])
    _list(scan)
    held = Held(scan, "**/collection/api/add")
    scan.locator("#items .minus").first.click()
    scan.get_by_role("button", name="Save to binder").click()
    held.wait()
    assert [i["card"]["name"] for i in held.seen[0].post_data_json["items"]] == ["Counterspell"]


def test_text_typed_while_a_list_is_resolved_stays(scan) -> None:
    held = Held(scan, "**/scan/api/resolve")
    box = scan.locator("#paste-input")
    button = scan.get_by_role("button", name="Resolve list")
    box.fill("2 Sol Ring")
    button.click()
    held.wait()
    expect(button).to_be_disabled()
    box.press("End")
    box.type("\n1 Counterspell")
    held.let_all_go()
    expect(scan.locator("#type-result")).to_contain_text("Added 1 line")
    expect(box).to_have_value("1 Counterspell")
    expect(button).to_be_enabled()
    box.fill("1 Sol Ring")
    button.click()
    expect(box).to_have_value("")


def test_other_text_put_in_while_a_list_is_resolved_stays(scan) -> None:
    held = Held(scan, "**/scan/api/resolve")
    box = scan.locator("#paste-input")
    box.fill("2 Sol Ring")
    scan.get_by_role("button", name="Resolve list").click()
    held.wait()
    box.fill("1 Counterspell")
    held.let_all_go()
    expect(scan.locator("#type-result")).to_contain_text("Added 1 line")
    expect(box).to_have_value("1 Counterspell")


def test_the_last_saved_scan_pressed_is_the_one_opened(scan) -> None:
    _saved_scans(scan, "First", "Second")
    held = Held(scan, "**/scan/api/sessions/*", "GET")
    _open_saved(scan, "First")
    held.wait()
    _open_saved(scan, "Second")
    held.wait(2)
    second = held.waiting.pop()
    second.fallback()
    expect(scan.locator("#session-name")).to_have_value("Second")
    held.let_go()
    scan.wait_for_timeout(300)
    expect(scan.locator("#session-name")).to_have_value("Second")


@pytest.fixture
def gateway(tmp_path):
    from .test_deck_categories import _give_categories
    from .test_lists_page import _seed

    s = Server(tmp_path)
    _seed(s.ark)
    _give_categories(s.ark)
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    s.start()
    try:
        with signed_in(s, _link(s)) as page:
            page.gateway = s
            page.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
            )
            yield page
    finally:
        s.stop()


def _post_comment(page, text: str) -> None:
    page.fill("#ctext", text)
    page.locator("form.newcomment button[type=submit]").click()
    page.locator("form.newcomment .confirmbar button", has_text="Post").click()


def test_a_comment_typed_while_another_is_posted_stays(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    held = Held(gateway, "**/social/api/decks/42/comments")
    _post_comment(gateway, "First words")
    held.wait()
    gateway.fill("#ctext", "Second words")
    gateway.locator("form.newcomment button[type=submit]").click()
    held.let_all_go()
    expect(gateway.locator(".cmt", has_text="First words")).to_have_count(1)
    expect(gateway.locator("form.newcomment .confirmbar")).to_have_count(0)
    expect(gateway.locator("#ctext")).to_have_value("Second words")
    assert len(held.seen) == 1
    reload_page(gateway)
    expect(gateway.locator("#ctext")).to_have_value("Second words")


def test_a_comment_changed_before_post_is_pressed_is_posted_as_shown(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    gateway.fill("#ctext", "First words")
    gateway.locator("form.newcomment button[type=submit]").click()
    gateway.fill("#ctext", "First words, corrected")
    held = Held(gateway, "**/social/api/decks/42/comments")
    gateway.locator("form.newcomment .confirmbar button", has_text="Post").click()
    held.wait()
    assert held.seen[0].post_data_json["text"] == "First words, corrected"
    held.let_all_go()
    expect(gateway.locator("#ctext")).to_have_value("")


def test_a_comment_stays_under_the_comment_it_answers(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    _post_comment(gateway, "Top one")
    one = gateway.locator(".cmt", has_text="Top one")
    expect(one).to_have_count(1)
    one.locator("button", has_text="Reply").click()
    held = Held(gateway, "**/social/api/decks/42/comments")
    _post_comment(gateway, "An answer")
    held.wait()
    gateway.locator(".replyto button, #replyto button").first.click()
    held.let_all_go()
    expect(gateway.locator(".cmt .replies .cmt", has_text="An answer")).to_have_count(1)


def test_an_edited_comment_saves_what_the_box_shows(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    _post_comment(gateway, "Top one")
    one = gateway.locator(".cmt", has_text="Top one")
    expect(one).to_have_count(1)
    one.locator("> .who .kebab").click()
    gateway.locator(".ctxmenu [role=menuitem]", has_text="Edit…").click()
    box = one.locator("form.editcomment textarea")
    cancel = one.locator("form.editcomment button", has_text="Cancel")
    box.fill("Top two")
    one.locator("form.editcomment button", has_text="Save").click()
    box.fill("Top three")
    held = Held(gateway, "**/social/api/decks/42/comments/*", "PATCH")
    one.locator(".confirm button", has_text="Change").click()
    held.wait()
    assert held.seen[0].post_data_json["text"] == "Top three"
    expect(box).not_to_be_editable()
    expect(cancel).to_be_disabled()
    held.let_all_go()
    expect(gateway.locator(".cmt", has_text="Top three")).to_have_count(1)


def test_a_setting_changed_while_another_is_saved_is_saved_too(gateway) -> None:
    deck = gateway.gateway.ark.decks[42]
    open_page(gateway, f"{gateway.gateway.base}/decks/42/settings")
    held = Held(gateway, "**/decks/42/settings")
    gateway.locator("#private").check(force=True)
    held.wait()
    name = gateway.locator("#name")
    name.fill("A new name")
    name.press("Tab")
    held.let_all_go()
    held.wait(2)
    poll(gateway, lambda: deck["name"] == "A new name" and deck["private"] is True)
    expect(name).to_have_value("A new name")


def test_a_name_half_typed_while_a_setting_is_saved_stays(gateway) -> None:
    deck = gateway.gateway.ark.decks[42]
    open_page(gateway, f"{gateway.gateway.base}/decks/42/settings")
    held = Held(gateway, "**/decks/42/settings")
    gateway.locator("#private").check(force=True)
    held.wait()
    name = gateway.locator("#name")
    name.fill("A new na")
    held.let_all_go()
    expect(gateway.locator("input[name=was_private]")).to_have_value("1")
    expect(name).to_have_value("A new na")
    name.press("End")
    name.type("me")
    name.press("Tab")
    poll(gateway, lambda: deck["name"] == "A new name")


def test_a_category_changed_while_another_is_saved_is_saved_too(gateway) -> None:
    deck = gateway.gateway.ark.decks[42]
    open_page(gateway, f"{gateway.gateway.base}/decks/42/settings")
    held = Held(gateway, "**/decks/42/categories")
    rows = gateway.locator("#catform li[data-cat]")
    first, second = rows.nth(1), rows.nth(2)
    boxes = "input[name^='not_in_price_']"
    old = second.locator("input[name^='was_name_']").input_value()
    first.locator(boxes).click(force=True)
    held.wait()
    name = second.locator("input[name^='name_']")
    name.fill("Fresh name")
    name.press("Tab")
    held.let_all_go()
    held.wait(2)
    poll(gateway, lambda: "Fresh name" in [c["name"] for c in deck["categories"]])
    assert old not in [c["name"] for c in deck["categories"]]
    expect(gateway.locator("#catform input[name^='was_name_'][value='Fresh name']")).to_have_count(1)


def test_two_quick_category_changes_on_the_deck_page_are_both_saved(gateway) -> None:
    deck = gateway.gateway.ark.decks[42]
    open_page(gateway, f"{gateway.gateway.base}/decks/42?view=grid")
    held = Held(gateway, "**/decks/42/categories")
    info = gateway.evaluate("() => JSON.parse(document.getElementById('cards').getAttribute('data-catinfo'))")
    cat = next(c for c in info if c["name"] == "Ramp")
    menu = gateway.get_by_role("button", name=f"Options for {cat['name']}", exact=True)
    for flag in ("In price", "In deck"):
        menu.click()
        gateway.locator("[role=menu]:visible [role^=menuitem]", has_text=flag).first.click()
    held.wait()
    held.let_all_go()
    gateway.locator(".mtgbox:visible button", has_text="Save").click()
    poll(
        gateway,
        lambda: any(
            c["name"] == cat["name"] and c["includedInDeck"] is False and c["includedInPrice"] is False
            for c in deck["categories"]
        ),
    )
    expect(gateway.locator(".toast.error")).to_have_count(0)


def _paste_box(page):
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = page.locator(".mtgbox.batchbox")
    box.wait_for()
    return box


def test_a_list_changed_while_it_is_checked_is_checked_again(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    held = Held(gateway, "**/scan/api/resolve")
    box = _paste_box(gateway)
    box.locator("textarea").fill("1 Sol Ring")
    check = box.locator("button", has_text="Check the list")
    check.click()
    held.wait()
    expect(check).to_be_disabled()
    box.locator("textarea").fill("3 Counterspell")
    expect(check).to_be_enabled()
    held.let_all_go()
    gateway.wait_for_timeout(500)
    expect(box.locator(".batchlist li")).to_have_count(0)
    check.click()
    expect(box.locator(".batchlist li")).to_have_count(1)
    expect(box.locator(".batchlist")).to_contain_text("Counterspell")


@pytest.mark.parametrize("fails", [False, True])
def test_a_second_list_typed_while_the_first_is_added_stays(gateway, fails: bool) -> None:
    open_page(gateway, f"{gateway.gateway.base}/decks/42")
    box = _paste_box(gateway)
    box.locator("textarea").fill("1 Sol Ring")
    box.locator("button", has_text="Check the list").click()
    box.locator(".batchlist li").first.wait_for()
    held = Held(gateway, "**/api/v1/decks/42/edit")
    box.locator("button", has_text="Add 1 card").click()
    held.wait()
    box = _paste_box(gateway)
    box.locator("textarea").fill("3 Counterspell")
    if fails:
        held.waiting.pop(0).fulfill(status=502, content_type="text/plain", body="bad gateway")
        gateway.unroute("**/api/v1/decks/42/edit")
        want = "1 Sol Ring\n3 Counterspell"
        gateway.locator(".toast", has_text="Add not saved").first.wait_for()
    else:
        held.let_all_go()
        want = "3 Counterspell"
        gateway.locator(".toast", has_text="Added 1 card").first.wait_for()
    gateway.wait_for_timeout(300)
    assert gateway.evaluate("() => sessionStorage.getItem('mtg-paste-42')") == want


def _add_sheet(page, n: int) -> str:
    page.locator("button[data-add]").nth(n).click()
    sheet = page.locator(".addsheet.open")
    sheet.wait_for()
    page.wait_for_function("() => !!document.querySelector('#ad-deck option[value=\"42\"]')")
    return sheet.locator("h2").inner_text()


def test_the_add_box_of_a_second_card_stays_open(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/cards?q=sol")
    first = _add_sheet(gateway, 0)
    gateway.evaluate(
        "() => { const s = document.getElementById('ad-deck'); s.value = '42';"
        " s.dispatchEvent(new Event('change', {bubbles: true})); }"
    )
    held = Held(gateway, "**/api/v1/decks/42/edit")
    gateway.locator(".addsheet.open button[type=submit]").click()
    held.wait()
    gateway.keyboard.press("Escape")
    expect(gateway.locator(".addsheet.open")).to_have_count(0)
    second = _add_sheet(gateway, 1)
    assert first != second
    held.let_all_go()
    expect(gateway.locator(".cards-toast, .toast").first).to_contain_text(first.removeprefix("Add ") + " to ")
    expect(gateway.locator(".addsheet.open h2")).to_have_text(second)


def test_a_note_changed_back_while_it_is_saved_is_saved_again(gateway) -> None:
    pins = gateway.gateway.ark.account.pins["alice"]
    was = pins[0]["notes"] or ""
    open_page(gateway, f"{gateway.gateway.base}/collection/wants")
    note = gateway.locator(".lp-note textarea").first
    held = Held(gateway, "**/lists/pins")
    note.fill("Trade for it")
    note.blur()
    held.wait()
    note.fill(was)
    note.blur()
    held.let_all_go()
    held.wait(2)
    poll(gateway, lambda: (pins[0]["notes"] or "") == was)


def test_card_details_saved_late_leave_the_next_cards_box_open(gateway) -> None:
    from .test_collection_page_browser import _seed as fill

    fill(gateway.gateway, 3)
    open_page(gateway, f"{gateway.gateway.base}/collection?view=grid")

    def details(n: int):
        gateway.locator("#cards > li[data-id]").nth(n).locator(".kebab").click()
        gateway.locator(".ctxmenu [role=menuitem]", has_text="Details…").click()
        box = gateway.locator("#col-details")
        expect(box).to_be_visible()
        return box

    box = details(0)
    held = Held(gateway, "**/collection/api/rows/*")
    box.locator("select[name=finish]").select_option("foil")
    box.locator("button.primary", has_text="Save").click()
    held.wait()
    gateway.keyboard.press("Escape")
    expect(box).to_be_hidden()
    second = details(1).locator("h2").inner_text()
    expect(box.locator("button.primary", has_text="Save")).to_be_enabled()
    held.let_all_go()
    expect(gateway.locator("#col-notes .notice.ok")).to_contain_text("Card details saved")
    gateway.wait_for_timeout(500)
    expect(box).to_be_visible()
    expect(box.locator("h2")).to_have_text(second)


def test_card_details_opened_again_stay_open_when_the_first_save_lands(gateway) -> None:
    from .test_collection_page_browser import _seed as fill

    fill(gateway.gateway, 3)
    open_page(gateway, f"{gateway.gateway.base}/collection?view=grid")
    held = Held(gateway, "**/collection/api/rows/*")
    box = gateway.locator("#col-details")
    for again in (False, True):
        gateway.locator("#cards > li[data-id] .kebab").first.click()
        gateway.locator(".ctxmenu [role=menuitem]", has_text="Details…").click()
        expect(box).to_be_visible()
        if not again:
            box.locator("button.primary", has_text="Save").click()
            held.wait()
            gateway.keyboard.press("Escape")
            expect(box).to_be_hidden()
    box.locator("select[name=finish]").select_option("foil")
    held.let_all_go()
    expect(gateway.locator("#col-notes .notice.ok")).to_contain_text("Card details saved")
    gateway.wait_for_timeout(500)
    expect(box).to_be_visible()
    expect(box.locator("select[name=finish]")).to_have_value("foil")


def test_more_rows_that_arrive_after_a_new_search_are_not_added(gateway) -> None:
    from .test_collection_page_browser import _seed as fill

    fill(gateway.gateway, 60)
    open_page(gateway, f"{gateway.gateway.base}/collection?view=list")
    held = Held(gateway, re.compile(r"/collection/api/rows\?.*offset="), "GET")
    gateway.locator(".loadmore [data-load-more]").click()
    held.wait()
    gateway.fill("#col-q", "zzzz")
    expect(gateway.locator("#col-count")).to_have_text(re.compile(r"^0 "))
    held.let_all_go()
    gateway.wait_for_timeout(500)
    expect(gateway.locator("#cards > li[data-id]")).to_have_count(0)


def test_the_last_custom_card_search_is_the_one_shown(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/lists/custom")
    rows = gateway.locator(".lp .ui-table .tr[data-row]")
    word = rows.first.locator(".t").first.inner_text()[:3]
    held = Held(gateway, re.compile(r"/lists/custom\?q="), "GET")
    search = gateway.locator(".lp .ui-tools input[type=search]")
    search.fill(word)
    held.wait()
    search.fill("zzzz")
    held.wait(2)
    held.waiting.pop().fallback()
    expect(gateway.locator(".lp-empty")).to_be_visible()
    held.let_go()
    gateway.wait_for_timeout(500)
    expect(rows).to_have_count(0)
    assert gateway.url.endswith("q=zzzz")


def test_more_rows_can_be_asked_for_again_after_a_search_that_failed(gateway) -> None:
    from .test_collection_page_browser import _seed as fill

    fill(gateway.gateway, 60)
    open_page(gateway, f"{gateway.gateway.base}/collection?view=list")
    rows = gateway.locator("#cards > li[data-id]")
    before = rows.count()
    held = Held(gateway, re.compile(r"/collection/api/rows\?.*offset="), "GET")
    more = gateway.locator(".loadmore [data-load-more]")
    more.click()
    held.wait()
    failed = []

    def fail(route) -> None:
        if "offset=" in route.request.url:
            route.fallback()
            return
        failed.append(route.request.url)
        route.fulfill(status=500, content_type="application/json", body='{"ok": false}')

    gateway.route(re.compile(r"/collection/api/rows\?"), fail)
    gateway.fill("#col-q", "Card")
    poll(gateway, lambda: failed)
    held.let_all_go()
    expect(more).not_to_have_attribute("aria-disabled", "true")
    expect(more).not_to_have_attribute("aria-busy", "true")
    more.click()
    poll(gateway, lambda: rows.count() > before)


def test_a_custom_card_search_that_failed_does_not_change_the_address(gateway) -> None:
    open_page(gateway, f"{gateway.gateway.base}/lists/custom")
    gateway.route(
        re.compile(r"/lists/custom\?q="),
        lambda route: route.fulfill(status=500, content_type="application/json", body='{"ok": false}'),
    )
    gateway.locator(".lp .ui-tools input[type=search]").fill("zzzz")
    expect(gateway.locator(".toast")).to_be_visible()
    assert "q=" not in gateway.url


def _lock_box(page, name: str):
    from .test_deck_extras_browser import _pick_card_item

    page.locator(f".deckview .row[data-card='{name}']").first.click(button="right")
    _pick_card_item(page, "Lock categories…")
    box = page.locator("#lock")
    expect(box.locator("h2")).to_contain_text(name)
    return box


def _two_cards(page) -> tuple[str, str]:
    open_page(page, f"{page.gateway.base}/decks/42?view=text")
    names = page.locator(".deckview .row[data-card]").evaluate_all(
        "rows => [...new Set(rows.map(r => r.dataset.card))].filter(n => n !== 'Sol Ring')"
    )
    return names[0], "Sol Ring"


@pytest.mark.parametrize("fails", [False, True])
def test_the_lock_box_of_a_second_card_stays_open_and_clean(gateway, fails: bool) -> None:
    first, second = _two_cards(gateway)
    waiting = []
    gateway.route("**/decks/42/lock", lambda route: waiting.append(route))
    box = _lock_box(gateway, first)
    box.locator(".acts button", has_text="Lock").click()
    poll(gateway, lambda: waiting)
    gateway.keyboard.press("Escape")
    expect(box).to_be_hidden()
    _lock_box(gateway, second)
    said = "Archidekt refused the first card." if fails else "The first card is saved."
    waiting[0].fulfill(
        status=200,
        content_type="application/json",
        body=json.dumps({"ok": not fails, "message": said, "notice": said}),
    )
    expect(gateway.locator(".toast", has_text=said)).to_be_visible()
    quiet(gateway)
    expect(box).to_be_visible()
    expect(box.locator("h2")).to_contain_text(second)
    expect(box.locator(".boxnote")).to_be_hidden()


def test_the_lock_box_shows_the_card_it_was_opened_for(gateway) -> None:
    first, second = _two_cards(gateway)
    held = Held(gateway, "**/decks/api/templates", "GET")
    box = _lock_box(gateway, first)
    held.wait()
    gateway.keyboard.press("Escape")
    expect(box).to_be_hidden()
    _lock_box(gateway, second)
    held.wait(2)
    held.waiting.pop().fallback()
    sentence = box.locator("[data-sentence]")
    expect(sentence).not_to_contain_text("Checking")
    before = sentence.inner_text()
    held.let_go()
    gateway.wait_for_timeout(500)
    assert sentence.inner_text() == before
