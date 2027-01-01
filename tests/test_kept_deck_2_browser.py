from __future__ import annotations

import re
from collections.abc import Callable

import pytest

from .test_kept_deck_1_browser import (  # noqa: F401
    PROPOSAL,
    Deck,
    applied,
    browser,
    deck,
    fulfil,
    make_deck,
    row,
    server,
)
from .waits import expect, frame, poll

pytest.importorskip("playwright")

APP_UA = "Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.7.47"
APP_STUB = "window.MtgNative = { version: () => '0.7.47', pullAllowed: () => {} };"
HELD = "() => (window.mtgHolds || []).some((h) => h())"
MAY_PULL = "() => window.mtgMayPull(document.querySelector('main') || document.body)"
MENU_JS = (
    'const open = (name) => document.querySelector(`.deckview .row[data-card="${name}"]`)'
    ".dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }));"
    "const steps = () => document.querySelectorAll('.ctxmenu .qtyrow .step');"
    "const item = (text) => [...document.querySelectorAll('.ctxmenu button')]"
    ".find((b) => b.textContent.includes(text));"
)


def _refused(body: dict | None = None) -> dict:
    return {"ok": False, "error": "unavailable", "message": "Archidekt is down."}


def test_the_page_holds_the_pull_while_a_quantity_step_waits_to_be_sent(deck: Deck) -> None:  # noqa: F811
    assert deck.page.evaluate(HELD) is False
    held = deck.page.evaluate(
        f"() => {{ {MENU_JS} open('Cultivate'); steps()[1].click();"
        " return window.mtgHolds.some((h) => h()); }"
    )
    assert deck.sent == []
    assert held is True


def test_the_app_holds_the_pull_while_a_save_is_still_being_applied(
    make_deck: Callable[..., Deck],  # noqa: F811
) -> None:
    d = make_deck(user_agent=APP_UA)
    d.page.context.add_init_script(APP_STUB)
    d.open()
    asked: list[object] = []
    d.page.route(PROPOSAL, lambda route: asked.append(route))
    d.reply = lambda body: applied(row("Cultivate", 1)) if body.get("refresh") else (202, _later())
    assert d.page.evaluate(MAY_PULL) is True
    d.move("Cultivate", "Maybeboard")
    poll(d.page, lambda: bool(asked), timeout=10_000)
    d.page.evaluate("() => window.scrollTo(0, 0)")
    assert d.page.evaluate(MAY_PULL) is False
    fulfil(asked[0], {"ok": True, "state": "applied"})
    d.wait_sent(2)
    d.page.evaluate("() => window.scrollTo(0, 0)")
    d.page.wait_for_function(MAY_PULL, timeout=5000)


def _later() -> dict:
    return {"ok": True, "proposal_id": "p1"}


def test_two_removals_made_in_the_same_instant_are_saved_one_at_a_time_in_order(deck: Deck) -> None:  # noqa: F811
    deck.page.evaluate(
        f"() => {{ {MENU_JS}"
        " open('Cultivate'); item('Remove from deck').click();"
        " open('Explore'); item('Remove from deck').click(); }"
    )
    deck.wait_sent(1)
    frame(deck.page)
    deck.release(applied())
    deck.wait_sent(2)
    deck.release(applied())
    assert deck.log == ["sent 1", "answered", "sent 2", "answered"]
    assert [b["changes"][0]["card_name"] for b in deck.sent] == ["Cultivate", "Explore"]
    expect(deck.page.locator(".deck-toast.error")).to_have_count(0)


def test_a_removal_made_while_an_undo_runs_waits_for_it_and_is_then_saved(deck: Deck) -> None:  # noqa: F811
    deck.plus("Cultivate")
    deck.release(applied(row("Cultivate", 2)))
    deck.page.locator(".deck-toast button", has_text="Undo").click()
    deck.wait_sent(2)
    deck.remove("Explore")
    frame(deck.page)
    deck.release(applied(row("Cultivate", 1)))
    deck.wait_sent(3)
    assert deck.log == ["sent 1", "answered", "sent 2", "answered", "sent 3"]
    assert deck.sent[2]["changes"][0]["card_name"] == "Explore"


def test_the_saving_note_is_not_redrawn_when_the_save_it_announced_starts(deck: Deck) -> None:  # noqa: F811
    deck.page.evaluate(
        f"() => {{ {MENU_JS} open('Cultivate'); steps()[1].click();"
        " window.__note = document.querySelector('.deck-toast'); }"
    )
    deck.page.keyboard.press("Escape")
    deck.wait_sent(1)
    assert deck.page.evaluate("() => window.__note === document.querySelector('.deck-toast')") is True


def test_a_queued_save_whose_turn_comes_leaves_the_error_of_the_one_before(deck: Deck) -> None:  # noqa: F811
    deck.plus("Cultivate")
    deck.wait_sent(1)
    deck.remove("Explore")
    deck.release(_refused())
    deck.wait_sent(2)
    expect(deck.page.locator(".deck-toast.error .msg")).to_contain_text("Archidekt is down")
    expect(deck.retry()).to_have_count(1)


def test_a_step_taken_back_drops_its_own_note_and_leaves_another_cards(deck: Deck) -> None:  # noqa: F811
    note = deck.page.evaluate(
        f"async () => {{ {MENU_JS}"
        " open('Cultivate'); steps()[1].click(); steps()[0].click();"
        " open('Explore'); steps()[1].click();"
        " await new Promise((r) => setTimeout(r, 0));"
        " return [...document.querySelectorAll('.deck-toast .msg')].map((m) => m.textContent); }"
    )
    assert deck.sent == []
    assert len(note) == 1 and "Explore" in note[0], note


def test_a_step_taken_back_takes_its_own_note_down(deck: Deck) -> None:  # noqa: F811
    deck.page.evaluate(f"() => {{ {MENU_JS} open('Cultivate'); steps()[1].click(); steps()[0].click(); }}")
    expect(deck.note()).to_have_count(1)
    deck.page.keyboard.press("Escape")
    expect(deck.note()).to_have_count(0)
    assert deck.sent == []


def _refused_move_note(deck: Deck, then: str) -> str:  # noqa: F811
    deck.move("Cultivate", "Maybeboard")
    deck.wait_sent(1)
    if then == "move":
        deck.move("Cultivate", "Commander")
    elif then == "remove":
        deck.menu("Cultivate").get_by_role("menuitem", name=re.compile("^Remove from")).click()
    deck.release(_refused())
    note = deck.page.locator(".deck-toast.error .msg")
    expect(note).to_contain_text("Archidekt is down")
    text = note.inner_text()
    deck.page.locator(".deck-toast .close").click()
    return text


@pytest.mark.parametrize(
    ("then", "mentions_it"),
    [("move", True), ("remove", False)],
    ids=["a-later-move-is-said-to-be-dropped", "a-later-removal-is-not-since-it-is-still-sent"],
)
def test_a_refused_move_counts_only_later_moves_as_not_sent(
    make_deck: Callable[..., Deck],  # noqa: F811
    then: str,
    mentions_it: bool,
) -> None:
    alone = make_deck()
    alone.open()
    plain = _refused_move_note(alone, "nothing")
    d = make_deck()
    d.open()
    said = _refused_move_note(d, then)
    waiting = " Removing Cultivate…"
    assert (len(said.removesuffix(waiting)) > len(plain)) is mentions_it, (plain, said)
    if not mentions_it:
        assert (
            said.startswith("Change to Cultivate not saved: Archidekt is down.") and "is back in" not in said
        ), said
        d.wait_sent(2)
        assert d.sent[1]["changes"][0]["action"] == "remove"
