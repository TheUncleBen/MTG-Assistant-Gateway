from __future__ import annotations

import gc
import json
import re
import time

import pytest

from mtg_gateway.saves import Answers

from . import test_kept_data_safe_browser as base
from .test_kept_data_safe_browser import (
    BUSY,
    ROWS,
    Lost,
    Planned,
    _free,
    _owned,
    _plus,
    _put,
    _shown,
)
from .waits import expect, open_page

pytest.importorskip("playwright")

opened, server = base.opened, base.server
STRIP = "#col-notes .notice[data-strip]"
OFFLINE = "() => Object.defineProperty(navigator, 'onLine', { get: () => false, configurable: true })"
BACK = "() => { delete navigator.onLine; }"


def _list(page, server, extra: str = "") -> None:
    open_page(page, f"{server.base}/collection?view=list{extra}")


def _lost_plus(page, server, rid: int) -> None:
    Lost(page, ROWS, 3)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("not known", timeout=15000)
    _free(page, rid)


def test_the_note_about_an_earlier_press_goes_with_the_next_press(opened, server) -> None:
    page, first, second = opened, _put(server), _put(server, 5, condition=2)
    _list(page, server)
    _lost_plus(page, server, first)
    _plus(page, first)
    note = page.locator(STRIP)
    expect(note).to_contain_text("already saved this", timeout=15000)
    _plus(page, second)
    expect(_shown(page, second)).to_have_text("6", timeout=15000)
    expect(note).to_have_count(0)
    assert _owned(server) == [3, 6]


def test_the_note_comes_after_a_second_press_that_met_a_busy_gateway(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    planned = Planned(page, ROWS, "lost", "lost", "lost", BUSY)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("not known", timeout=15000)
    _free(page, rid)
    _plus(page, rid)
    page.locator(".busy-toast button", has_text="Try again").click()
    expect(page.locator(STRIP)).to_contain_text("already saved this", timeout=15000)
    assert _owned(server) == [3] and not planned.acts


def test_the_note_fits_whichever_press_was_saved(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    Planned(page, ROWS, "never", "never", "never", "lost")
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("not known", timeout=15000)
    _free(page, rid)
    _plus(page, rid)
    note = page.locator(STRIP)
    expect(note).to_contain_text("already saved", timeout=15000)
    assert "earlier" not in note.inner_text() and _owned(server) == [3]


def test_the_note_of_a_removal_asks_for_no_second_time(opened, server) -> None:
    page, rid = opened, _put(server, 1)
    _put(server, 5, condition=2)
    _list(page, server)
    reads = re.compile(r"/collection/api/rows\?")
    page.route(reads, lambda r: r.abort("connectionreset"))
    Lost(page, ROWS, 3, "DELETE")
    minus = page.locator(f"li[data-id='{rid}'] form.qty button[value=dec]").first
    minus.click()
    note = page.locator(STRIP)
    expect(note).to_contain_text("not known", timeout=15000)
    expect(minus).to_be_enabled()
    page.unroute(reads)
    minus.click()
    expect(note).to_contain_text("already saved", timeout=15000)
    said = note.inner_text()
    assert "earlier" not in said and "second time" not in said and _owned(server) == [5]


@pytest.mark.parametrize("arrives", [True, False])
def test_a_press_while_the_browser_calls_itself_offline_is_not_told_as_unchanged(
    opened,
    server,
    arrives: bool,
) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    Planned(page, ROWS, "lost" if arrives else "never")
    page.evaluate(OFFLINE)
    _plus(page, rid)
    note = page.locator(STRIP)
    expect(note).to_contain_text(
        "No connection; it is not known whether Sol Ring was changed.", timeout=15000
    )
    expect(_shown(page, rid)).to_have_text("3" if arrives else "2", timeout=15000)
    page.evaluate(BACK)
    _free(page, rid)
    _plus(page, rid)
    if arrives:
        expect(note).to_contain_text("already saved this", timeout=15000)
        assert _owned(server) == [3]
        _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("4" if arrives else "3", timeout=15000)
    assert _owned(server) == [4 if arrives else 3]


def test_a_plain_save_while_offline_says_the_same(opened, server) -> None:
    page = opened
    _list(page, server)
    page.route("**/api/v1/**", lambda r: r.abort("connectionreset"))
    page.evaluate(OFFLINE)
    page.evaluate("() => { fetch('/api/v1/me/none', { method: 'POST' }).catch(() => {}); }")
    expect(page.locator(".offline-toast")).to_contain_text(
        "No connection; it is not known whether the change was made.", timeout=15000
    )
    said = page.evaluate(
        "async () => { const a = await window.MtgFetch.answer('/api/v1/me'); return [a.message, a.unsent]; }"
    )
    assert said == ["No connection; nothing was changed.", None]


def test_a_refusal_whose_answer_was_lost_does_not_answer_the_next_press(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    server.ark.fail_collection_reads = True
    lost = Lost(page, ROWS, 3)
    _plus(page, rid)
    note = page.locator(STRIP)
    expect(note).to_contain_text("not known", timeout=30000)
    _free(page, rid)
    server.ark.fail_collection_reads = False
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3] and len(set(lost.ids)) == 2, lost.ids
    expect(note).to_have_count(0)


def test_an_answer_that_leaves_it_open_is_not_sent_again(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    said = {"ok": False, "error": "accepted", "message": "It may or may not be saved."}
    seen: list[str] = []

    def answer(route) -> None:
        if route.request.method != "POST":
            route.continue_()
            return
        seen.append(route.request.headers["x-save-id"])
        if len(seen) <= 3:
            route.abort("connectionreset")
            return
        headers = {"Content-Type": "application/json", "X-MTG-Answered": "again"}
        route.fulfill(status=503, headers=headers, body=json.dumps(said))

    page.route(ROWS, answer)
    _plus(page, rid)
    note = page.locator(STRIP)
    expect(note).to_contain_text("not known", timeout=15000)
    _free(page, rid)
    _plus(page, rid)
    expect(note).to_contain_text("may or may not be saved", timeout=15000)
    assert len(seen) == 4 and len(set(seen)) == 1


def test_an_offline_press_needs_no_extra_press_after_a_restart(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    Planned(page, ROWS, "never")
    page.evaluate(OFFLINE)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_be_visible(timeout=15000)
    _free(page, rid)
    page.evaluate(BACK)
    kept = [o for o in gc.get_objects() if isinstance(o, Answers)]
    assert kept
    for answers in kept:
        answers._kept.clear()
        answers.started = time.monotonic()
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    assert _owned(server) == [3]


def test_the_count_of_ticked_cards_is_right_after_a_search(opened, server) -> None:
    page = opened
    first, second = _put(server), _put(server, 5, condition=2)
    _list(page, server)
    page.locator(".collection .col-select").click()
    for rid in (first, second):
        page.locator(f"li[data-id='{rid}'] .chk input").check()
    count = page.locator(".collection .ui-bar[aria-label='Selected cards'] .count")
    expect(count).to_contain_text("2")
    page.locator("#col-q").fill("no such card")
    expect(page.locator("#col-count")).to_have_text("0 entries", timeout=15000)
    expect(count).to_contain_text("0")
    page.locator("#col-q").fill("")
    expect(page.locator("#col-count")).to_have_text("2 entries", timeout=15000)
    page.locator(f"li[data-id='{first}'] .chk input").check()
    page.locator("#col-q").fill("Sol")
    page.wait_for_function("() => !document.querySelector('#cards[aria-busy=true]')")
    expect(page.locator("#col-count")).to_have_text("2 entries", timeout=15000)
    expect(count).to_contain_text("1")
    expect(page.locator(f"li[data-id='{first}'] .chk input")).to_be_checked()
    expect(page.locator(f"li[data-id='{first}']")).to_have_class(re.compile(r"\bsel\b"))


def test_add_from_the_card_menu_draws_the_row_again(opened, server) -> None:
    page = opened
    _put(server)
    _list(page, server)
    page.evaluate("() => window.MtgMenu.collect('Sol Ring')")
    expect(page.locator(".cards-toast")).to_contain_text("Added", timeout=15000)
    have = server.ark.collections["alice"]
    assert sum(_owned(server)) == 3
    expect(page.locator("#cards > li[data-id]")).to_have_count(len(have), timeout=15000)
    for one, row in have.items():
        expect(_shown(page, one)).to_have_text(str(row["quantity"]), timeout=15000)


def _stopped(server, page, ids: list[int], after: int, back: str = "/collection?view=list") -> str:
    decks, rows = server.app.state.gateway.decks, server.ark.collections["alice"]
    real, left = decks.budget_refusal, {"n": after}

    def refusal(sub: str) -> str | None:
        left["n"] -= 1
        return "Your account has used its Archidekt actions for now." if left["n"] < 0 else None

    decks.budget_refusal = refusal
    try:
        r = page.request.post(
            f"{server.base}/collection",
            form={
                "csrf": page.evaluate("() => MtgMenu.csrf()"),
                "action": "bulk",
                "do": "remove",
                "next": back,
                "sel": f"{ids[0]}:{rows[ids[0]]['quantity']} Sol Ring",
            },
            max_redirects=0,
        )
    finally:
        decks.budget_refusal = real
    return r.headers["location"]


def test_the_picked_cards_are_ticked_again_after_a_stopped_change(opened, server) -> None:
    page = opened
    ids = [_put(server, n + 1) for n in range(3)]
    open_page(page, f"{server.base}/collection?view=list")
    where = _stopped(server, page, ids, 0)
    assert len(server.ark.collections["alice"]) == 3
    open_page(page, server.base + where)
    bar = page.locator(".collection .ui-bar[aria-label='Selected cards']")
    expect(bar).to_be_visible()
    ticked = page.locator("#cards input[type=checkbox]:checked")
    expect(ticked).to_have_count(1)
    assert str(ids[0]) in ticked.input_value()
    expect(bar.locator(".count")).to_contain_text("1")


def test_a_card_not_on_the_page_stays_picked_too(opened, server) -> None:
    page = opened
    first = _put(server, 1)
    for n in range(90):
        _put(server, n + 2)
    open_page(page, f"{server.base}/collection?view=list")
    where = _stopped(server, page, [first], 0)
    open_page(page, server.base + where)
    bar = page.locator(".collection .ui-bar[aria-label='Selected cards']")
    expect(bar).to_be_visible()
    expect(page.locator("#cards input[type=checkbox]:checked")).to_have_count(0)
    expect(bar.locator(".count")).to_contain_text("1")


def test_the_binder_page_ticks_the_picked_cards_again(opened, server) -> None:
    page = opened
    ids = [_put(server, n + 1) for n in range(3)]
    server.app.state.gateway.prices.binder.replace(
        "user-1",
        [
            {
                "id": rid,
                "scryfall_id": f"s-{rid}",
                "name": f"Card {rid}",
                "finish": "nonfoil",
                "quantity": n + 1,
            }
            for n, rid in enumerate(ids)
        ],
        complete=True,
    )
    open_page(page, f"{server.base}/binder?show=owned")
    page.locator(".bn-row").first.wait_for()
    where = _stopped(server, page, ids, 0, "/binder?show=owned")
    open_page(page, server.base + where)
    expect(page.locator(".bn-row.on")).to_have_count(1)
    expect(page.locator(".bn-select")).to_have_attribute("aria-pressed", "true")


@pytest.mark.parametrize("went_in", [True, False])
def test_a_press_after_a_restart_shows_what_is_stored_and_its_note_goes_with_the_next(
    opened, server, went_in: bool
) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    down, sent = [True], []

    def answer(route):
        if not down:
            route.fallback()
            return
        if route.request.method == "POST" and ROWS.search(route.request.url) and went_in and not sent:
            sent.append(1)
            route.fetch()
        route.abort("connectionreset")

    page.route(re.compile(".*"), answer)
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("not known", timeout=20000)
    _free(page, rid)
    for answers in [o for o in gc.get_objects() if isinstance(o, Answers)]:
        answers._kept.clear()
        answers.started = time.monotonic()
    down.clear()
    _plus(page, rid)
    expect(page.locator(STRIP)).to_contain_text("no longer has the answer", timeout=15000)
    stored = 3 if went_in else 2
    expect(_shown(page, rid)).to_have_text(str(stored), timeout=15000)
    assert _owned(server) == [stored]
    _free(page, rid)
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text(str(stored + 1), timeout=15000)
    expect(page.locator(STRIP)).to_have_count(0)


def test_a_note_about_one_card_stays_while_another_is_changed(opened, server) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    _lost_plus(page, server, rid)
    page.evaluate("() => document.querySelector('#col-notes .notice[data-before]').dataset.before = 'Opt'")
    _plus(page, rid)
    expect(_shown(page, rid)).not_to_have_text("2", timeout=15000)
    expect(page.locator(STRIP)).to_have_count(1)


@pytest.mark.parametrize("how", ["offline", "refused"])
def test_a_note_that_a_press_failed_goes_when_the_next_one_worked(opened, server, how: str) -> None:
    page, rid = opened, _put(server)
    _list(page, server)
    if how == "offline":
        page.context.set_offline(True)
    else:
        server.ark.fail_collection_reads = True
    _plus(page, rid)
    expect(page.locator(STRIP)).to_be_visible(timeout=20000)
    _free(page, rid)
    page.context.set_offline(False)
    server.ark.fail_collection_reads = False
    _plus(page, rid)
    expect(_shown(page, rid)).to_have_text("3", timeout=15000)
    expect(page.locator(STRIP)).to_have_count(0)


def test_the_line_under_a_name_is_the_same_after_its_details_are_saved(opened, server) -> None:
    page, rid = opened, _put(server)
    server.ark.collections["alice"][rid]["condition"] = 3
    open_page(page, f"{server.base}/collection?view=grid")
    line = page.locator(f"li[data-id='{rid}'] .ty")
    was = line.inner_html()
    assert "&nbsp;· <span" in was
    line.evaluate("(e) => { e.dataset.old = '1'; e.firstElementChild.dataset.old = '1'; }")
    page.locator(f"li[data-id='{rid}'] .kebab").click()
    page.locator("[role=menuitem]:visible", has_text="Details").first.click()
    page.locator("button[form=col-detailsform]:visible:not([value=remove])").last.click()
    expect(page.locator(f"li[data-id='{rid}'] .ty > [data-old]")).to_have_count(0, timeout=15000)
    assert line.inner_html() == was
