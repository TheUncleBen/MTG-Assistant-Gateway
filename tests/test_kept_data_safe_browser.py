from __future__ import annotations

import copy
import json
import os
import random
import re
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from .test_printing_picker_browser import Server as Gateway
from .test_printing_picker_browser import _chromium, _page
from .test_scan_layout_browser import CARD
from .waits import expect, form_aged, open_page, resize

pytest.importorskip("playwright")

SOL = 9003
ADD = re.compile(r"/collection/api/add$")
ROWS = re.compile(r"/collection/api/rows/")


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Gateway]:
    s = Gateway(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture
def opened(server: Gateway):
    from playwright.sync_api import sync_playwright

    _chromium()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, server.sign_in_and_link(), 1280)
        yield page
        assert errors == []
        browser.close()


def _put(server: Gateway, quantity: int = 2, **body) -> int:
    ark = server.ark
    ark.next_coll_id += 1
    row = ark._collection_row(
        ark.next_coll_id,
        copy.deepcopy(ark.printing(SOL)),
        {"quantity": quantity, "condition": 1, "language": 1, **body},
    )
    ark.collections.setdefault("alice", {})[row["id"]] = row
    return row["id"]


def _in_foil_too(server: Gateway) -> None:
    for printing in server.ark._deck_printings():
        printing["options"] = ["Normal", "Foil", "Etched"]


def _owned(server: Gateway) -> list[int]:
    return sorted(r["quantity"] for r in server.ark.collections.get("alice", {}).values())


class Lost:
    def __init__(self, page, url: re.Pattern[str], times: int, method: str = "POST"):
        self.left, self.method, self.ids = times, method, []
        page.route(url, self)

    def __call__(self, route) -> None:
        if route.request.method != self.method:
            route.continue_()
            return
        self.ids.append(route.request.headers["x-save-id"])
        if self.left:
            self.left -= 1
            route.fetch()
            route.abort("connectionreset")
        else:
            route.continue_()


def _scan(page, server: Gateway, card: str = CARD) -> None:
    open_page(page, f"{server.base}/scan", idle=False)
    page.wait_for_function("() => window.__scan && window.__scan.showTab")
    page.evaluate(
        "() => { const s = window.__scan; s.state.items = [{quantity: 2, name: 'Sol Ring', status: 'exact',"
        f" note: '', card: {card}}}]; s.showTab('list'); }}"
    )


def _more(page, card: str = CARD) -> None:
    page.evaluate(
        "() => { const s = window.__scan; s.state.items.push({quantity: 2, name: 'Sol Ring', status: 'exact',"
        f" note: '', card: {card}}}); s.showTab('list'); }}"
    )


def _save(page) -> None:
    page.get_by_role("button", name="Save to binder").click()


def test_a_scan_whose_answer_got_lost_is_in_the_binder_once(opened, server: Gateway) -> None:
    page = opened
    _scan(page, server)
    lost = Lost(page, ADD, 1)
    _save(page)
    note = page.locator("#list-msg .notice")
    expect(note).to_contain_text("Saved 1 card (2 copies)", timeout=15000)
    assert _owned(server) == [2] and len(set(lost.ids)) == 1 and len(lost.ids) == 2
    lost.left = 3
    lost.ids.clear()
    _more(page)
    _save(page)
    expect(note).to_contain_text("it is not known whether the cards were added", timeout=15000)
    assert _owned(server) == [4]
    _save(page)
    expect(note).to_contain_text("Saved 1 card (2 copies)", timeout=15000)
    assert _owned(server) == [4] and len(set(lost.ids)) == 1, lost.ids
    _more(page)
    _save(page)
    page.wait_for_function("() => !document.querySelector('#list-msg').textContent.includes('Saving')")
    assert _owned(server) == [6] and len(set(lost.ids)) == 2, lost.ids


def test_a_list_that_changed_after_a_lost_save_is_not_sent_before_the_person_looked(
    opened, server: Gateway
) -> None:
    page = opened
    _scan(page, server)
    Lost(page, ADD, 3)
    _save(page)
    note = page.locator("#list-msg .notice")
    expect(note).to_contain_text("it is not known whether", timeout=15000)
    page.evaluate("() => { window.__scan.state.items[0].quantity = 5; }")
    _save(page)
    expect(note).to_contain_text("The list has changed since a save whose answer was lost", timeout=5000)
    assert _owned(server) == [2]


def test_a_scans_undo_whose_answer_got_lost_takes_the_copies_out_once(opened, server: Gateway) -> None:
    page = opened
    _scan(page, server)
    _save(page)
    note = page.locator("#list-msg .notice").first
    expect(note).to_contain_text("Saved 1 card", timeout=15000)
    next(iter(server.ark.collections["alice"].values()))["quantity"] = 5
    page.evaluate("() => { document.querySelector('#list-msg').textContent = ''; }")
    _more(page)
    _save(page)
    expect(note).to_contain_text("Saved 1 card", timeout=15000)
    assert _owned(server) == [7]
    Lost(page, ROWS, 3)
    page.locator("#list-msg").get_by_role("button", name="Undo").click()
    expect(note).to_contain_text("it is not known whether the next card was taken out", timeout=15000)
    assert _owned(server) == [5]
    page.locator("#list-msg").get_by_role("button", name="Undo").click()
    expect(note).to_contain_text("Taken out of your binder again.", timeout=15000)
    assert _owned(server) == [5]


def test_an_etched_line_is_saved_as_etched(opened, server: Gateway) -> None:
    page = opened
    etched = json.dumps({**json.loads(CARD), "finishes": ["nonfoil", "etched"]})
    _scan(page, server, etched)
    sent = []
    page.on("request", lambda r: sent.append(json.loads(r.post_data)) if ADD.search(r.url) else None)
    page.evaluate(
        f"() => {{ const s = window.__scan; s.state.items = []; const card = {etched};"
        " s.addItem({status: 'printing', quantity: 1, card, finish: 'etched'});"
        " s.addItem({status: 'printing', quantity: 2, card, foil: false}); s.showTab('list'); }"
    )
    assert page.locator("ul.items .ui-tag.foil").all_inner_texts() == ["Etched"]
    _save(page)
    expect(page.locator("#list-msg .notice")).to_contain_text("Saved", timeout=15000)
    assert [(i["quantity"], i["finish"]) for i in sent[0]["items"]] == [(1, "etched"), (2, "nonfoil")]


def _plus(page, rid: int) -> None:
    page.locator(f"li[data-id='{rid}'] form.qty button[value=inc]").first.click()


def _shown(page, rid: int):
    return page.locator(f"li[data-id='{rid}'] form.qty output").first


def test_plus_after_a_lost_answer_counts_each_press_once(opened, server: Gateway) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    lost = Lost(page, ROWS, 1)
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("4", timeout=15000)
    assert _owned(server) == [4] and len(set(lost.ids)) == 2, lost.ids
    lost.left = 3
    _plus(page, rid)
    page.wait_for_function("() => document.querySelector('#col-notes .notice[data-strip]')", timeout=15000)
    said = page.locator("#col-notes .notice[data-strip]").inner_text()
    assert "not known" in said and "not changed" not in said, said
    assert _owned(server) == [5]
    open_page(page, f"{server.base}/collection?view=list")
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("6", timeout=15000)
    assert _owned(server) == [6]


def test_plus_whose_answer_archidekt_lost_shows_the_new_count(opened, server: Gateway) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    real, left = server.ark.transport.handler, [1]

    def handler(request: httpx.Request) -> httpx.Response:
        resp = real(request)
        if request.method != "GET" and "/collection/" in request.url.path and left:
            left.pop()
            raise httpx.ReadTimeout("no answer", request=request)
        return resp

    server.ark.transport.handler = handler
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3] and not left


def test_undo_of_a_removed_entry_leaves_the_equal_entrys_tags_and_price(opened, server: Gateway) -> None:
    page = opened
    server.ark.collection_tag_lists["alice"] = {
        301: {"id": 301, "name": "trade", "color": "#c81e28"},
        302: {"id": 302, "name": "plain", "color": "#336699"},
    }
    stays = _put(server, 2, tags=[301], purchasePrice=3.5)
    goes = _put(server, 1, tags=[302], purchasePrice=9.0)
    open_page(page, f"{server.base}/collection?view=list")
    page.locator(f"li[data-id='{goes}'] form.qty button[value=dec]").first.click()
    page.locator(".toast button", has_text="Undo").click()
    said = page.locator("#col-notes .notice[data-strip]")
    expect(said).to_contain_text("keeps its own tags and price", timeout=15000)
    assert "the tags and price paid of the removed one are not back" in said.inner_text()
    row = server.ark.collections["alice"][stays]
    assert (row["quantity"], row["tags"], row["purchasePrice"]) == (3, [301], 3.5)
    assert _owned(server) == [3]
    expect(_shown(page, stays)).to_have_text("3")


def test_the_binders_ids_are_used_once_when_cards_have_tags(opened, server: Gateway) -> None:
    page = opened
    server.ark.collection_tag_lists["alice"] = {301: {"id": 301, "name": "trade", "color": "#c81e28"}}
    _put(server, tags=[301])
    open_page(page, f"{server.base}/collection")
    csrf = page.locator("input[name=csrf]").first.input_value()
    page.request.post(f"{server.base}/collection", form={"csrf": csrf, "action": "value"})
    open_page(page, f"{server.base}/binder")
    twice = page.evaluate(
        "() => { const n = {};"
        " document.querySelectorAll('[id]').forEach(e => { n[e.id] = (n[e.id] || 0) + 1; });"
        " return Object.keys(n).filter(k => n[k] > 1); }"
    )
    assert page.locator("#bn-tagged").count() == 1 and twice == []


@pytest.mark.parametrize("readable", [True, False])
def test_a_setting_whose_answer_got_lost_shows_what_is_stored(
    opened, server: Gateway, readable: bool
) -> None:
    page = opened
    open_page(page, f"{server.base}/account/details/defaults")
    form_aged(page)
    box = page.locator("form[data-saves] input[type=checkbox]").first
    before = box.is_checked()
    real, left = server.ark.transport.handler, [1]

    def handler(request: httpx.Request) -> httpx.Response:
        if not left and not readable:
            return httpx.Response(503, json={"detail": "down"})
        resp = real(request)
        if request.method == "PATCH" and left:
            left.pop()
            raise httpx.ReadTimeout("no answer", request=request)
        return resp

    server.ark.transport.handler = handler
    box.evaluate("e => e.click()")
    toast = page.locator(".toast .msg").first
    if readable:
        expect(toast).to_contain_text("Saved on Archidekt.", timeout=20000)
        assert box.is_checked() is not before
    else:
        expect(toast).to_contain_text("may have taken this change", timeout=20000)
    assert not left


def test_minus_on_an_old_count_takes_one_copy(opened, server: Gateway) -> None:
    page, rid = opened, _put(server, quantity=1)
    rows = server.ark.collections["alice"]
    open_page(page, f"{server.base}/collection?view=list")
    rows[rid]["quantity"] = 5
    page.locator(f"li[data-id='{rid}'] form.qty button[value=dec]").first.click()
    expect(_shown(page, rid)).to_have_text("4", timeout=15000)
    assert _owned(server) == [4]
    page.locator(f"li[data-id='{rid}'] form.qty button[value=dec]").first.click()
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3]


def test_a_watched_printing_has_the_chosen_finish(opened, server: Gateway) -> None:
    page = opened
    open_page(page, f"{server.base}/decks/42?view=text")
    page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']").first.evaluate(
        "e => e.dispatchEvent(new MouseEvent('contextmenu',"
        " {bubbles: true, cancelable: true, clientX: 150, clientY: 200}))"
    )
    page.locator(".ctxmenu [role=menuitem]", has_text="Printings").first.click()
    page.locator(".printpick .pptile", has_text="C21 #263").first.click()
    seen = page.locator(".pppreview")
    watch = seen.locator(".ppwatch")
    seen.locator(".ppfinish label", has_text="Foil").click()
    with page.expect_request(re.compile(r"/watchlist/api/watch$")) as sent:
        watch.click()
    assert json.loads(sent.value.post_data)["finish"] == "foil"
    expect(watch).to_have_text("On your watchlist")
    expect(page.locator(".toast .msg", has_text="“Sol Ring (Foil)” added to your watchlist")).to_be_visible()
    seen.locator(".ppfinish label", has_text="Normal").click()
    expect(watch).to_have_text("Watch this printing")
    expect(watch).to_be_enabled()


SPELLED = ["Fire-Lit Thicket", "Will-o'-the-Wisp", "Plains Of Rest 2000 Cards"]


@pytest.mark.parametrize("view", ["list", "grid"])
def test_every_binder_action_works_for_each_spelling_of_a_name(opened, server: Gateway, view: str) -> None:
    page, rids = opened, []
    rows = server.ark.collections.setdefault("alice", {})
    for i, name in enumerate(SPELLED):
        rid = _put(server)
        card = rows[rid]["card"]
        rows[rid]["card"] = {**card, "id": 77_000 + i, "oracleCard": {**card["oracleCard"], "name": name}}
        rids.append(rid)
    posted = []
    page.on("request", lambda r: posted.append(r) if r.method != "GET" else None)
    for rid, name in zip(rids, SPELLED, strict=True):
        open_page(page, f"{server.base}/collection?view={view}")
        row = page.locator(f"[data-id='{rid}']").first
        plain = name.replace("-", "[-\u2011]").replace(" ", "\\s")
        expect(row.locator(".name")).to_have_text(re.compile(f"^{plain}$"))
        page.wait_for_function("() => document.fonts.status === 'loaded'")
        row.locator(".name").evaluate(
            "(e, v) => { e.textContent = v; }", name.replace("-", "\u2011").replace(" ", "\u00a0")
        )
        _plus(page, rid)
        expect(_shown(page, rid)).to_have_text("3", timeout=15000)
        row.locator("a.kebab").click()
        menu = page.locator(".ctxmenu")
        expect(menu.locator(".head").first).to_have_text(re.compile(f"^{plain}$"))
        link = menu.locator("a[href*='scryfall.com/search']").get_attribute("href")
        assert "%E2%80%91" not in link and "%C2%A0" not in link, link
        menu.locator("[role=menuitem]", has_text="Watch this card").click()
        page.wait_for_function("() => !document.querySelector('.ctxmenu')")
        for r in posted:
            sent = f"{r.url} {r.post_data or ''}"
            assert not re.search("%E2%80%91|%C2%A0|\u2011|\u00a0|\\\\u2011|\\\\u00a0", sent), sent
        row.locator("form.rm button").evaluate("b => b.click()")
        page.wait_for_function(f"() => !document.querySelector('li[data-id=\"{rid}\"]')", timeout=15000)
        assert rid not in rows


def test_a_description_that_was_not_saved_stays_until_it_is(opened, server: Gateway) -> None:
    page = opened
    open_page(page, f"{server.base}/decks/42/settings")
    typed = "A long description that took five minutes to write. " * 4
    failing = {"on": True}

    def answer(route) -> None:
        if failing["on"] and route.request.method == "POST":
            route.fulfill(status=503, json={"ok": False, "message": "Archidekt had a problem answering."})
        else:
            route.continue_()

    page.route(re.compile(r"/decks/42/settings(\?.*)?$"), answer)
    field = page.locator("#ds-main [name=description]")
    field.fill(typed)
    page.locator("#ds-main [name=name]").focus()
    toast = page.locator(".cards-toast, .deck-toast").filter(has_text="still in its field").first
    expect(toast).to_be_visible(timeout=15000)
    expect(field).to_have_value(typed)
    expect(field).to_have_attribute("aria-invalid", "true")
    failing["on"] = False
    box = page.locator("#ds-main input[type=checkbox][name]").first
    with page.expect_response(lambda r: r.request.method == "POST" and "/settings" in r.url):
        box.evaluate("e => e.click()")
    expect(page.locator(".cards-toast, .deck-toast").filter(has_text="Saved").first).to_be_visible(
        timeout=15000
    )
    open_page(page, f"{server.base}/decks/42/settings")
    expect(page.locator("#ds-main [name=description]")).to_have_value(typed)


BUSY = {
    "status": 503,
    "headers": {"X-MTG-Busy": "1", "Content-Type": "application/json"},
    "body": '{"ok":false,"error":"busy","message":"The gateway is busy. Nothing was changed; try again."}',
}
SECOND = {
    "busy": BUSY,
    "proxy": {"status": 503, "content_type": "text/plain", "body": "no available server"},
    "signed out": {
        "status": 401,
        "content_type": "application/json",
        "body": '{"ok":false,"error":"unauthenticated","message":"Sign in."}',
    },
    "too many": {
        "status": 429,
        "content_type": "application/json",
        "body": '{"ok":false,"error":"rate_limited","message":"Wait a moment. Nothing was changed."}',
    },
    "refused": {
        "status": 403,
        "content_type": "application/json",
        "body": '{"ok":false,"error":"csrf","message":"Nothing was changed."}',
    },
}


class Planned:
    def __init__(self, page, url: re.Pattern[str], *acts):
        self.acts, self.ids = list(acts), []
        page.route(url, self)

    def __call__(self, route) -> None:
        if route.request.method == "GET":
            route.continue_()
            return
        self.ids.append(route.request.headers["x-save-id"])
        act = self.acts.pop(0) if self.acts else "pass"
        if act == "pass":
            route.continue_()
        elif isinstance(act, dict):
            route.fulfill(**act)
        else:
            if act == "lost":
                route.fetch()
            route.abort("connectionreset")


def _free(page, rid: int) -> None:
    expect(page.locator(f"li[data-id='{rid}'] form.qty button[value=inc]").first).to_be_enabled(timeout=15000)


@pytest.mark.parametrize("second", SECOND)
def test_a_lost_plus_keeps_its_number_when_the_second_try_is_turned_away(
    opened, server: Gateway, second: str
) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    away = [SECOND[second]] * (2 if second == "proxy" else 1)
    sent = Planned(page, ROWS, "lost", *away)
    _plus(page, rid)
    if second == "busy":
        page.locator(".busy-toast button.close").click(timeout=15000)
    _free(page, rid)
    said = " ".join(page.locator(".notice[data-strip], .toast .msg").all_inner_texts())
    assert "not known" in said and "was not changed" not in said and "Nothing was changed" not in said, said
    assert _owned(server) == [3]
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3] and len(sent.ids) == 2 + len(away) and len(set(sent.ids)) == 1, sent.ids
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("4", timeout=15000)
    assert _owned(server) == [4]


def test_a_lost_plus_that_meets_a_busy_gateway_counts_once_after_try_again(opened, server: Gateway) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    Planned(page, ROWS, "lost", BUSY)
    _plus(page, rid)
    note = page.locator(".busy-toast .msg")
    expect(note).to_contain_text("It is not known whether your change was saved", timeout=15000)
    assert "Nothing was changed" not in note.inner_text()
    page.locator(".busy-toast button", has_text="Try again").click(timeout=15000)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3]


@pytest.mark.parametrize("arrived", ["lost", "never"])
@pytest.mark.parametrize("between", ["minus", "drawn again"])
def test_a_plus_after_another_change_is_never_swallowed_without_a_word(
    opened, server: Gateway, arrived: str, between: str
) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    Planned(page, ROWS, *[arrived] * 3)
    _plus(page, rid)
    _free(page, rid)
    have = 3 if arrived == "lost" else 2
    assert _owned(server) == [have]
    if between == "minus":
        page.locator(f"li[data-id='{rid}'] form.qty button[value=dec]").first.click()
        have -= 1
    else:
        page.locator("#col-q").fill("Sol")
        expect(page.locator("#col-count")).to_have_text("1 entry", timeout=15000)
        page.wait_for_function("() => !document.querySelector('[aria-busy=true]')")
    expect(_shown(page, rid)).to_have_text(str(have), timeout=15000)
    _plus(page, rid)
    if arrived == "lost":
        expect(page.locator("#col-notes .notice[data-strip]")).to_contain_text("Press again", timeout=15000)
        expect(_shown(page, rid)).to_have_text(str(have), timeout=15000)
        assert _owned(server) == [have]
        _free(page, rid)
        _plus(page, rid)
    expect(_shown(page, rid)).to_have_text(str(have + 1), timeout=15000)
    assert _owned(server) == [have + 1]


def test_the_same_card_scanned_again_after_a_lost_save_is_saved_too(opened, server: Gateway) -> None:
    page = opened
    _scan(page, server)
    sent = Planned(page, ADD, "lost", "lost", "lost")
    _save(page)
    note = page.locator("#list-msg .notice")
    expect(note).to_contain_text("it is not known whether the cards were added", timeout=15000)
    assert _owned(server) == [2]
    page.locator("ul.items .kebab").first.click()
    page.get_by_role("menuitem", name="Remove").first.click()
    page.wait_for_function("() => !window.__scan.state.items.length")
    page.evaluate(
        f"() => {{ const s = window.__scan; s.addItem({{status: 'exact', quantity: 2, card: {CARD}}});"
        " s.showTab('list'); }"
    )
    _save(page)
    expect(note).to_contain_text("Saved 1 card (2 copies)", timeout=15000)
    assert _owned(server) == [4] and len(set(sent.ids)) == 2, sent.ids


@pytest.mark.parametrize("width", [360, 1280])
def test_a_list_sent_after_a_restart_stays_with_its_button_at_the_right(
    opened, server: Gateway, monkeypatch, width: int
) -> None:
    from mtg_gateway import saves

    page = opened
    resize(page, {"width": width, "height": 900})
    open_page(page, f"{server.base}/collection?add=1&tab=import")
    monkeypatch.setattr(saves, "BOOT", "00000000")
    page.evaluate(
        """() => { const f = document.getElementById('col-importform');
             f.querySelector('[name=text]').value = '2 Island'; HTMLFormElement.prototype.submit.call(f); }"""
    )
    form = page.locator("form.sendagain")
    expect(form.locator("textarea")).to_have_value("2 Island", timeout=15000)
    if where := os.environ.get("MTG_SHOTS"):
        page.screenshot(path=f"{where}/again-{width}.png", full_page=True)
    box, button = form.bounding_box(), form.locator("button", has_text="Import").bounding_box()
    right = box["x"] + box["width"] - button["x"] - button["width"]
    assert 0 <= right <= 32, right
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_two_entries_of_one_card_keep_a_number_each_while_the_gateway_is_busy(
    opened, server: Gateway
) -> None:
    page, first, second = opened, _put(server), _put(server, 5, condition=2)
    open_page(page, f"{server.base}/collection?view=list")
    Planned(page, ROWS, "lost", BUSY)
    _plus(page, first)
    again = page.locator(".busy-toast button", has_text="Try again")
    expect(again).to_be_visible(timeout=15000)
    _plus(page, second)
    expect(_shown(page, second)).to_have_text("6", timeout=15000)
    again.click()
    expect(_shown(page, first)).to_have_text("3", timeout=15000)
    assert sorted(_owned(server)) == [3, 6]


def test_remove_of_ticked_cards_takes_only_the_copies_the_page_shows(opened, server: Gateway) -> None:
    page, old, new = opened, _put(server, 1), _put(server, 2, condition=2)
    open_page(page, f"{server.base}/collection?view=list")
    _plus(page, new)
    expect(_shown(page, new)).to_have_text("3", timeout=15000)
    server.ark.collections["alice"][old]["quantity"] = 4
    page.locator(".collection .col-select").click()
    page.locator(".collection .col-all").click()
    page.locator("button[form=col-bulk][value=remove]").click()
    said = page.locator("#col-notes .notice[data-strip], .notice").filter(has_text="removed from your binder")
    expect(said.first).to_contain_text("1 card removed", timeout=15000)
    expect(said.first).to_contain_text("your binder holds 4 now, not 1")
    assert _owned(server) == [4]


def test_a_slow_plus_that_is_pressed_again_after_a_search_counts_once(opened, server: Gateway) -> None:
    page, rid, kept = opened, _put(server), []
    open_page(page, f"{server.base}/collection?view=list")

    def late(route) -> None:
        if len(kept) < 3 and route.request.method == "POST":
            kept.append((route.request.url, route.request.all_headers(), route.request.post_data))
            route.abort("connectionreset")
        else:
            route.continue_()

    page.route(ROWS, late)
    _plus(page, rid)
    _free(page, rid)
    page.locator("#col-q").fill("Sol")
    expect(page.locator("#col-count")).to_have_text("1 entry", timeout=15000)
    page.wait_for_function("() => !document.querySelector('[aria-busy=true]')")
    expect(_shown(page, rid)).to_have_text("2")
    url, headers, body = kept[0]
    headers = {k: v for k, v in headers.items() if k not in ("content-length", "host")}
    assert page.request.post(url, headers=headers, data=body).ok and _owned(server) == [3]
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3]


def test_an_undo_pressed_again_after_a_lost_answer_and_a_search_puts_back_once(
    opened, server: Gateway
) -> None:
    page, kept = opened, []
    other, rid = _put(server, 5, condition=2), _put(server, 1)
    open_page(page, f"{server.base}/collection?view=list")
    page.locator(f"li[data-id='{rid}'] form.qty button[value=dec]").first.click()
    undo = page.locator("button:visible", has_text=re.compile("^Undo$"))
    expect(undo).to_be_visible(timeout=15000)
    page.evaluate("id => document.querySelector(`li[data-id='${id}']`).remove()", other)

    def late(route) -> None:
        if len(kept) < 3 and route.request.method == "POST":
            kept.append((route.request.url, route.request.all_headers(), route.request.post_data))
            route.abort("connectionreset")
        else:
            route.continue_()

    page.route(ADD, late)
    undo.click()
    expect(undo).to_be_enabled(timeout=15000)
    page.locator("#col-q").fill("Sol")
    expect(page.locator(f"li[data-id='{other}']")).to_have_count(1, timeout=15000)
    page.wait_for_function("() => !document.querySelector('[aria-busy=true]')")
    url, headers, body = kept[0]
    headers = {k: v for k, v in headers.items() if k not in ("content-length", "host")}
    assert page.request.post(url, headers=headers, data=body).ok and sorted(_owned(server)) == [1, 5]
    undo.click()
    expect(page.get_by_text("is back in your binder").first).to_be_visible(timeout=15000)
    expect(page.locator("#cards > li[data-id]")).to_have_count(2)
    assert sorted(_owned(server)) == [1, 5]


def test_an_error_of_a_proxy_in_json_is_not_told_as_nothing_changed(opened, server: Gateway) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")

    def timed_out(route) -> None:
        if route.request.method == "GET":
            route.continue_()
            return
        route.fetch()
        route.fulfill(status=524, content_type="application/problem+json", body='{"title": "timeout"}')

    page.route(ROWS, timed_out)
    _plus(page, rid)
    note = page.locator("#col-notes .notice[data-strip]")
    expect(note).to_contain_text("not known", timeout=15000)
    assert "was not changed" not in note.inner_text() and _owned(server) == [3]


QUICK = """() => {
  const wait = window.setTimeout, ask = window.fetch;
  window.setTimeout = (f, ms, ...rest) => wait(f, ms >= 1000 && ms <= 2500 ? 20 : ms, ...rest);
  window.asking = 0; window.asked = 0;
  window.fetch = (...a) => {
    window.asking += 1;
    const done = () => { window.asking -= 1; window.asked = performance.now(); };
    const p = ask.apply(window, a);
    p.then(done, done);
    return p;
  };
}"""
STILL = "() => !window.asking && performance.now() - window.asked > 150"
SHOWN = """() => [...document.querySelectorAll('#cards li[data-id]')].map((li) =>
  li.dataset.id + ' ' + li.querySelector('form.qty output').textContent + ' ' + li.dataset.fin)"""
ANSWERS = [
    *[["pass"]] * 6,
    ["lost"],
    ["never"],
    ["never", "lost"],
    ["lost", "lost", "lost"],
    ["lost", "lost", "lost"],
    ["never", "never", "never"],
    ["never", "never", "lost"],
]


@pytest.mark.parametrize("seed", range(6))
def test_random_presses_with_lost_answers_never_save_more_or_tell_more(
    opened, server: Gateway, seed: int
) -> None:
    page, rnd = opened, random.Random(seed)
    _in_foil_too(server)
    _put(server, 3)
    _put(server, 2, condition=2)
    page.add_init_script(f"({QUICK})()")
    open_page(page, f"{server.base}/collection?view=list")
    sent = Planned(page, re.compile(r"/collection/api/(add$|rows/)"))
    undo = page.locator("button:visible", has_text=re.compile("^Undo$"))
    log: list[str] = []

    def stored() -> dict[int, tuple[int, str]]:
        rows = server.ark.collections["alice"].values()
        return {r["id"]: (r["quantity"], "foil" if r["modifier"] == "Foil" else "nonfoil") for r in rows}

    def drawn(rows: dict[int, tuple[int, str]]) -> bool:
        return rows == {int(i): (int(n), f) for i, n, f in (x.split() for x in page.evaluate(SHOWN))}

    def total(rows: dict[int, tuple[int, str]]) -> int:
        return sum(n for n, _f in rows.values())

    removed, put_back = 0, False
    for _ in range(25):
        have = stored()
        rid = rnd.choice(list(have) or [0])
        can = [*(["plus", "minus", "minus", "details", "search"] if have else []), *(["undo"] * 3)]
        what = rnd.choice(can)
        if what == "undo" and not undo.count():
            continue
        if what == "search":
            box = page.locator("#col-q")
            other = [q for q in ("Sol", "Sol R", "ring") if q != box.input_value()]
            with page.expect_response(re.compile(r"/collection/api/rows\?")):
                box.fill(rnd.choice(other))
            page.wait_for_function(STILL)
            assert drawn(have), log
            continue
        row = page.locator(f"li[data-id='{rid}']")
        if what != "undo" and not row.count():
            continue
        if what != "undo":
            page.evaluate(
                "() => document.querySelectorAll('#col-notes .notice[data-strip]').forEach((n) => n.remove())"
            )
        plan = rnd.choice(ANSWERS)
        sent.acts[:] = plan
        delta, finish = 0, ""
        if what == "plus":
            delta = 1
            row.locator("form.qty button[value=inc]").first.click()
        elif what == "minus":
            delta = -1
            removed = 1 if have[rid][0] == 1 else removed
            row.locator("form.qty button[value=dec]").first.click()
        elif what == "undo":
            delta = removed
            undo.first.click()
        else:
            finish = "nonfoil" if have[rid][1] == "foil" else "foil"
            row.locator(".kebab").first.click()
            page.get_by_role("menuitem", name="Details…").click()
            page.locator("#col-details select[name=finish]").select_option(finish)
            page.locator("button[form=col-detailsform][value=details]:visible").click()
        page.wait_for_function(STILL)
        sent.acts.clear()
        said = " ".join(page.locator("#col-notes .notice[data-strip]").all_inner_texts())
        now = stored()
        log.append(f"{what} {rid} {plan} {have} -> {now}: {said}")
        moved = total(now) - total(have)
        if "not known" in said:
            assert moved in (0, delta), log
        elif "already saved" in said:
            assert now == have or ("lost" in plan and moved == delta), log
        elif what == "undo" and put_back:
            assert moved == 0, log
        else:
            assert moved == delta and (not finish or now[rid][1] == finish), log
        put_back = what == "undo" and "not known" in said and (moved == delta or put_back)
        assert drawn(now), log
        if finish and page.locator("#col-details").is_visible():
            page.keyboard.press("Escape")
            expect(page.locator("#col-details")).to_be_hidden()
    assert log


def test_a_scans_undo_belongs_to_its_own_save(opened, server: Gateway) -> None:
    page = opened
    _put(server, 3)
    note = page.locator("#list-msg .notice").first
    for times in (3, 0):
        _scan(page, server)
        _save(page)
        expect(note).to_contain_text("Saved 1 card", timeout=15000)
        have = sum(_owned(server))
        lost = Lost(page, ROWS, times, "DELETE")
        page.locator("#list-msg").get_by_role("button", name="Undo").click()
        expect(note).to_contain_text("not known" if times else "Taken out", timeout=15000)
        assert sum(_owned(server)) == have - 2
        page.unroute(ROWS, lost)


def test_a_lost_plus_pressed_again_when_the_browser_calls_itself_offline_counts_once(
    opened, server: Gateway
) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    lost = Lost(page, ROWS, 3)
    _plus(page, rid)
    page.wait_for_function("() => document.querySelector('#col-notes .notice[data-strip]')", timeout=15000)
    assert _owned(server) == [3]
    page.evaluate(
        "() => Object.defineProperty(navigator, 'onLine', { get: () => false, configurable: true })"
    )
    _free(page, rid)
    _plus(page, rid)
    expect(page.locator("body")).to_contain_text("already saved this", timeout=15000)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3] and len(lost.ids) == 4 and len(set(lost.ids)) == 1, lost.ids


def test_the_name_of_a_scan_is_kept_as_typed(opened, server: Gateway) -> None:
    page, typed = opened, "Trade binder " + "x" * 100
    _scan(page, server)
    field = page.locator("#session-name")
    field.fill("")
    field.press_sequentially(typed)
    shown = field.input_value()
    assert shown == typed[:80]
    page.locator("#save-btn").click()
    page.wait_for_function("() => window.__scan.state.sessionId", timeout=15000)
    assert page.evaluate("() => window.__scan.state.sessionName") == shown


def test_a_plus_pressed_offline_counts_once_with_the_next_press(opened, server: Gateway) -> None:
    page, rid = opened, _put(server)
    open_page(page, f"{server.base}/collection?view=list")
    lost = Lost(page, ROWS, 1)
    page.evaluate(
        "() => Object.defineProperty(navigator, 'onLine', { get: () => false, configurable: true })"
    )
    _plus(page, rid)
    said = page.locator("#col-notes .notice[data-strip]")
    expect(said).to_contain_text("it is not known whether", timeout=15000)
    page.evaluate("() => { delete navigator.onLine; }")
    _free(page, rid)
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3] and len(lost.ids) == 2 and len(set(lost.ids)) == 1, lost.ids
