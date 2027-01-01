from __future__ import annotations

import pytest

from .kept_browser import one_browser  # noqa: F401
from .test_deck_views_browser import _pause_clock
from .test_kept_deck_4_browser import EDIT, deck_page, edit_log
from .test_kept_deck_5_browser import (
    add_twin,
    held_edits,
    menu_of,
    pick,
    row,
    saved,
    stack_of,
    stacks,
    step,
    undo_puts_back,
    whole_rows,
)
from .test_printing_picker_browser import Server, server
from .waits import expect, poll, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["server"]


def test_a_move_beside_another_row_of_the_card_is_undone_for_that_row(server: Server) -> None:
    with deck_page(server) as (page, errors):
        pick(menu_of(page, row(page, "Cultivate")), "Move to", "Land")
        expect(saved(page).locator("button", has_text="Undo")).to_have_count(1)
        reload_page(page)
        before = {"Sol Ring": whole_rows(server, "Sol Ring")}
        pick(menu_of(page, row(page, "Sol Ring")), "Move to", "Maybeboard")
        undo_puts_back(page, server, saved(page), before)


def test_a_move_keeps_the_keyboard_on_the_card_and_its_undo_goes_back_where_it_was(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        card = row(page, "Cultivate")
        was = stack_of(card)
        to = next(n for n in stacks(page) if n not in (was, "Maybeboard", "Commander"))
        card.focus()
        page.keyboard.press("Shift+F10")
        menu = page.locator(".ctxmenu[role=menu]")
        for label in ("Move to", to):
            menu.locator("[role=menuitem]", has_text=label).first.focus()
            page.keyboard.press("Enter")
        note = saved(page)
        assert stack_of(card) == to
        assert card.evaluate("c => c === document.activeElement")
        note.locator("button", has_text="Undo").click()
        saved(page, "Undone")
        assert sent[-1]["undo"]
        assert stack_of(card) == was


def test_the_undo_of_a_move_of_one_of_two_rows_names_the_same_row(server: Server) -> None:
    add_twin(server, "Cultivate", "Draw")
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        card = page.locator(".deckview .row[data-card='Cultivate'][data-cat='Draw']")
        rel = int(card.get_attribute("data-rel"))
        pick(menu_of(page, card), "Move to", "Land")
        saved(page).locator("button", has_text="Undo").click()
        saved(page, "Undone")
        assert sent[0]["changes"][0].get("relation_id") == rel and sent[1]["undo"]
        now = {c["id"]: c["categories"] for c in server.ark.decks[42]["cards"]}
        assert now[rel] == ["Draw"]


def test_removing_the_focused_card_leaves_the_keyboard_on_another_card(server: Server) -> None:
    with deck_page(server) as (page, errors):
        card = row(page, "Cultivate")
        card.focus()
        page.keyboard.press("Shift+F10")
        page.locator(".ctxmenu [role=menuitem].danger").focus()
        page.keyboard.press("Enter")
        expect(card).to_have_count(0)
        assert page.evaluate("() => !!document.activeElement.closest('#cards .row')")


def test_quantity_steps_wait_for_the_last_press_before_one_save(server: Server) -> None:
    with deck_page(server, clock=True) as (page, errors):
        sent = edit_log(page)
        plus = menu_of(page, row(page, "Cultivate")).locator(".qtyrow .step").nth(1)
        _pause_clock(page)
        for _ in range(3):
            plus.click()
            page.clock.run_for(300)
        assert sent == []
        with page.expect_request(EDIT):
            page.clock.run_for(100)
        page.clock.resume()
        assert [e["changes"][0]["quantity"] for e in sent] == [4]


def test_the_undo_of_a_removal_restores_the_count_the_page_showed(server: Server) -> None:
    with deck_page(server, clock=True) as (page, errors):
        sent = edit_log(page)
        menu = menu_of(page, row(page, "Cultivate"))
        _pause_clock(page)
        menu.locator(".qtyrow .step").nth(1).click()
        menu.locator("[role=menuitem].danger").dispatch_event("click")
        page.clock.resume()
        saved(page).locator("button", has_text="Undo").click()
        saved(page, "Undone")
        assert [next(iter(e)) for e in sent] == ["changes", "changes", "refresh", "undo"]
        expect(row(page, "Cultivate")).to_have_attribute("data-qty", "2")
        assert [
            c["quantity"]
            for c in server.ark.decks[42]["cards"]
            if c["card"]["oracleCard"]["name"] == "Cultivate"
        ] == [2]


def test_a_retried_step_that_goes_through_never_puts_the_old_count_back(server: Server) -> None:
    with deck_page(server) as (page, errors):
        page.route(EDIT, lambda r: r.fulfill(json={"ok": False, "message": "Busy."}), times=1)
        card = row(page, "Cultivate")
        step(page, card)
        page.locator(".deck-toast.error button", has_text="Try again").click()
        saved(page)
        settled(page)
        assert card.get_attribute("data-qty") == "2"


def test_an_answer_never_redraws_a_card_that_a_waiting_removal_took_off(server: Server) -> None:
    with deck_page(server) as (page, errors):
        held = held_edits(page)
        card = row(page, "Cultivate")
        step(page, card)
        poll(page, lambda: len(held) == 1)
        pick(menu_of(page, card), "Remove from deck")
        expect(card).to_have_count(0)
        held[0].continue_()
        poll(page, lambda: len(held) == 2)
        assert page.locator(".deckview .row[data-card='Cultivate']").count() == 0


def test_a_refused_move_leaves_a_card_removed_meanwhile_off_the_page(server: Server) -> None:
    with deck_page(server) as (page, errors):
        held = held_edits(page)
        card = row(page, "Cultivate")
        pick(menu_of(page, card), "Move to", "Land")
        poll(page, lambda: len(held) == 1)
        pick(menu_of(page, card), "Remove from deck")
        expect(card).to_have_count(0)
        held[0].fulfill(json={"ok": False, "message": "No."})
        poll(page, lambda: len(held) == 2)
        assert page.locator(".deckview .row[data-card='Cultivate']").count() == 0
