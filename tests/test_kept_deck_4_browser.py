from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_menu_browser import _chromium, _page
from .test_printing_picker_browser import Server, server
from .waits import open_page, poll, settled

pytest.importorskip("playwright")

__all__ = ["server"]

EDIT = "**/api/v1/decks/42/edit"

REFUSING_STORAGE = """(() => {
  for (const name of ['setItem', 'removeItem']) {
    const real = Storage.prototype[name];
    Storage.prototype[name] = function (key, ...rest) {
      if (String(key).startsWith('mtg-paste-')) throw new DOMException('refused', 'QuotaExceededError');
      return real.call(this, key, ...rest);
    };
  }
})()"""


@contextmanager
def deck_page(
    server: Server, query: str = "?view=text", init: str = "", width: int = 1280, clock: bool = False
) -> Iterator:

    _chromium()
    sid = server.sign_in_and_link()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, width, service_workers="block")
        if init:
            page.add_init_script(init)
        if clock:
            page.clock.install()
        open_page(page, f"{server.base}/decks/42{query}")
        yield page, errors
        browser.close()


def open_paste(page):
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = page.locator(".mtgbox.batchbox")
    box.wait_for(timeout=3000)
    return box


def check_list(box, text: str) -> None:
    box.locator("textarea").fill(text)
    box.locator("button", has_text="Check the list").click()
    box.locator(".batchlist li").first.wait_for(timeout=8000)


def add_button(box):
    return box.locator("button.primary", has_text="Add ")


def stub_resolve(page, count: int) -> None:
    changes = [{"action": "add", "card_name": f"Test Card {i}", "quantity": 1} for i in range(count)]
    page.route("**/scan/api/resolve", lambda r: r.fulfill(json={"ok": True, "changes": changes}))


def edit_log(page) -> list[dict]:
    sent: list[dict] = []
    page.on(
        "request",
        lambda r: (
            sent.append(json.loads(r.post_data))
            if r.method == "POST" and r.url.endswith("/decks/42/edit")
            else None
        ),
    )
    return sent


def test_typing_a_list_in_a_window_that_refuses_storage_raises_nothing(server: Server) -> None:
    with deck_page(server, init=REFUSING_STORAGE) as (page, errors):
        box = open_paste(page)
        box.locator("textarea").press_sequentially("1 Sol Ring")
        assert box.locator("textarea").input_value() == "1 Sol Ring"
        assert errors == []


def test_a_stopped_list_still_says_what_was_not_added_when_storage_refuses(server: Server) -> None:
    server.ark.fail_card_writes = True
    with deck_page(server, init=REFUSING_STORAGE) as (page, errors):
        box = open_paste(page)
        check_list(box, "2 Sol Ring")
        add_button(box).click()
        note = page.locator(".deck-toast.error .msg")
        note.wait_for(timeout=8000)
        assert "not saved" in note.inner_text()


def test_a_second_press_while_the_box_fades_never_adds_the_list_twice(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        box = open_paste(page)
        check_list(box, "1 Sol Ring")
        add_button(box).evaluate("b => { b.click(); b.click(); }")
        page.locator(".deck-toast .msg", has_text="Added 1 card").wait_for(timeout=8000)
        settled(page)
        assert [len(e["changes"]) for e in sent] == [1]
        assert errors == []


def test_a_pasted_list_is_kept_until_its_save_has_landed(server: Server) -> None:
    with deck_page(server) as (page, errors):
        held: list = []
        page.route(EDIT, lambda r: held.append(r))
        box = open_paste(page)
        check_list(box, "3 Sol Ring")
        add_button(box).click()
        poll(page, lambda: len(held) == 1)
        box = page.locator(".mtgbox.batchbox")
        box.wait_for(state="detached")
        kept = "() => sessionStorage.getItem('mtg-paste-42')"
        assert page.evaluate(kept) == "3 Sol Ring\n"
        assert open_paste(page).locator("textarea").input_value() == ""
        page.keyboard.press("Escape")
        box.wait_for(state="detached")
        held[0].continue_()
        page.locator(".deck-toast .msg", has_text="Added 3 cards").wait_for(timeout=8000)
        assert page.evaluate(kept) is None
        assert open_paste(page).locator("textarea").input_value() == ""


def test_a_part_kept_for_review_stops_the_list_so_later_cards_are_not_sent(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        stub_resolve(page, 41)
        page.route(EDIT, lambda r: r.fulfill(json={"ok": True, "applied": False, "proposal_id": "p-test"}))
        page.route("**/proposals/p-test", lambda r: r.fulfill(status=204))
        box = open_paste(page)
        check_list(box, "41 cards")
        with page.expect_response("**/proposals/p-test"):
            add_button(box).click()
        card = page.locator(".deckview .row[data-card='Cultivate']").first
        card.click(button="right")
        page.locator(".ctxmenu .qtyrow .step").nth(1).click()
        poll(page, lambda: any(e["changes"][0]["action"] == "set_quantity" for e in sent))
        assert [(len(e["changes"]), e["changes"][0]["action"]) for e in sent] == [
            (40, "add"),
            (1, "set_quantity"),
        ]


def test_the_backup_copy_is_asked_for_once_before_the_first_part_of_a_list(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        stub_resolve(page, 41)
        page.route(EDIT, lambda r: r.fulfill(json={"ok": True, "applied": True, "rows": [], "stats": {}}))
        page.locator("form.quick").evaluate(
            "f => { f.setAttribute('data-backups', '1'); f.setAttribute('data-backup-default', '1'); }"
        )
        box = open_paste(page)
        check_list(box, "41 cards")
        add_button(box).click()
        poll(page, lambda: len(sent) == 2)
        assert [(len(e["changes"]), e.get("archidekt_backup", False)) for e in sent] == [
            (40, True),
            (1, False),
        ]


def _copies(server: Server, name: str) -> int:
    rows = server.ark.decks[42]["cards"]
    return sum(r["quantity"] for r in rows if r["card"]["oracleCard"]["name"] == name)


@pytest.mark.parametrize("query", ["?view=text", "?view=text&q=zzzqqq"], ids=["whole", "filtered"])
def test_undo_of_a_list_leaves_the_deck_as_it_was(server: Server, query: str) -> None:
    before = _copies(server, "Sol Ring")
    with deck_page(server, query) as (page, errors):
        box = open_paste(page)
        check_list(box, "1 Sol Ring")
        add_button(box).click()
        note = page.locator(".deck-toast", has_text="Added 1 card")
        note.wait_for(timeout=8000)
        assert _copies(server, "Sol Ring") == before + 1
        note.locator("button", has_text="Undo").click()
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=8000)
        assert _copies(server, "Sol Ring") == before
