from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pytest

from .test_kept_deck_1_browser import (  # noqa: F401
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

CARD_SVG = b"<svg xmlns='http://www.w3.org/2000/svg' width='223' height='311'/>"
PEEK = re.compile(r"/scan/api/peek\?")
PICK_FOIL = (
    "() => { window.MtgPrintPick.open = (o) =>"
    " o.onPick({ set: 'cmr', collector_number: '424' }, { finish: 'FINISH' }); }"
)


def found(name: str, **more: Any) -> dict:
    return {"ok": True, "cards": [{"name": name, **more}]}


def type_card(d: Deck, name: str) -> None:
    d.page.locator("#quick").fill(name)
    d.page.locator("#quick").press("Enter")


def preview(d: Deck, name: str, answer: dict | tuple[int, dict] | None = None) -> Any:
    d.page.unroute(PEEK)
    reply = answer if answer is not None else found(name)
    d.page.route(PEEK, lambda route: fulfil(route, reply))
    type_card(d, name)
    box = d.page.locator(".mtgbox.addbox-preview")
    box.wait_for(timeout=5000)
    return box


def press_add(box: Any) -> None:
    box.get_by_role("button", name="Add to deck").click()


@pytest.mark.parametrize(
    "type_line",
    ["Artifact Creature — Golem", "Land Creature — Dryad"],
    ids=["an-artifact-creature-is-a-creature", "a-land-creature-is-a-creature"],
)
def test_the_automatic_category_is_picked_by_type_priority_not_word_order(deck: Deck, type_line: str) -> None:  # noqa: F811
    preview(deck, "Test Golem", found("Test Golem", type_line=type_line))
    assert deck.page.locator("#ap-cat option").first.inner_text() == "Auto: Creature"


def test_a_plain_add_names_no_printing_so_archidekt_uses_its_default(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Cultivate", found("Cultivate", set="cmr", collector_number="424"))
    press_add(box)
    deck.wait_sent(1)
    assert deck.sent[0]["changes"] == [{"action": "add", "card_name": "Cultivate", "quantity": 1}]


def test_storage_that_refuses_writes_does_not_stop_a_printing_being_picked_and_added(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Cultivate", found("Cultivate", oracle_id="o-1"))
    deck.page.evaluate(
        "() => { Storage.prototype.setItem = () => { throw new DOMException('no', 'QuotaExceededError'); }; }"
    )
    deck.page.evaluate(PICK_FOIL.replace("FINISH", "foil"))
    box.locator("#ap-print").click()
    expect(box.locator("#ap-print")).to_contain_text("CMR #424")
    press_add(box)
    deck.wait_sent(1)
    change = deck.sent[0]["changes"][0]
    assert (change["set_code"], change["collector_number"], change["finish"]) == ("cmr", "424", "foil")
    assert deck.errors == []


@pytest.mark.parametrize("name", ["SideBoard", "MAYBEBOARD"])
def test_a_card_added_to_a_side_category_in_any_case_is_sent_as_outside_the_deck(
    deck: Deck,  # noqa: F811
    name: str,
) -> None:
    box = preview(deck, "Cultivate")
    deck.page.locator("#ap-cat").evaluate(
        "(s) => { s.value = [...s.options].pop().value; s.dispatchEvent(new Event('change')); }"
    )
    box.get_by_label("New category name").fill(name)
    press_add(box)
    deck.wait_sent(1)
    assert deck.sent[0]["changes"][0]["zone"] == "side", deck.sent


def test_the_one_card_the_gateway_answers_with_is_taken_however_it_spells_the_name(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Jotun Grunt", found("Jötun Grunt"))
    press_add(box)
    deck.wait_sent(1)
    assert deck.sent[0]["changes"][0]["card_name"] == "Jötun Grunt"


def test_escape_in_the_new_category_field_goes_back_to_the_list_and_keeps_the_box(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Cultivate")
    deck.page.locator("#ap-cat").evaluate(
        "(s) => { s.value = [...s.options].pop().value; s.dispatchEvent(new Event('change')); }"
    )
    box.get_by_label("New category name").press("Escape")
    frame(deck.page)
    expect(box.get_by_label("New category name")).to_have_count(0)
    expect(deck.page.locator(".mtgbox-scrim:not(.out) .addbox-preview")).to_have_count(1)


def test_a_second_press_of_add_while_the_box_fades_adds_the_card_once(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Cultivate")
    deck.reply = lambda body: applied(row("Cultivate", 2))
    box.get_by_role("button", name="Add to deck").evaluate("(b) => { b.click(); b.click(); }")
    expect(deck.note()).to_contain_text("Added Cultivate")
    deck.page.wait_for_function("() => !window.mtgHolds.some((h) => h())")
    frame(deck.page)
    assert len(deck.sent) == 1, deck.sent


def test_a_typed_card_goes_in_with_enter_twice_because_the_add_button_takes_the_focus(deck: Deck) -> None:  # noqa: F811
    box = preview(deck, "Cultivate")
    expect(box.get_by_role("button", name="Add to deck")).to_be_focused()
    deck.page.keyboard.press("Enter")
    deck.wait_sent(1)
    assert deck.sent[0]["changes"][0]["card_name"] == "Cultivate"


@pytest.mark.parametrize(
    ("path", "card", "finish", "undo"),
    [
        ("/decks/42?view=text", "Cultivate", None, True),
        ("/decks/42?view=text", "Cultivate", "foil", False),
        ("/decks/42?view=text", "Cultivate", "normal", True),
        ("/decks/42?view=text", "Harmonize", None, False),
        ("/decks/42?view=text&q=Cultivate", "Cultivate", None, False),
    ],
    ids=[
        "one-row-that-grows-can-be-undone",
        "the-same-printing-in-another-finish-makes-its-own-row",
        "the-same-printing-and-finish-grows-the-row",
        "two-rows-leave-no-safe-undo",
        "a-filtered-page-does-not-hold-every-row",
    ],
)
def test_an_add_offers_undo_only_when_setting_the_count_back_is_safe(
    make_deck: Callable[..., Deck],  # noqa: F811
    path: str,
    card: str,
    finish: str | None,
    undo: bool,
) -> None:
    d = make_deck()
    d.open(path)
    d.reply = lambda body: applied(row(card, 2))
    box = preview(d, card, found(card, oracle_id="o-1"))
    if finish:
        d.page.evaluate(PICK_FOIL.replace("FINISH", finish))
        box.locator("#ap-print").click()
        expect(box.locator("#ap-print")).to_contain_text("CMR #424")
    press_add(box)
    expect(d.note()).to_contain_text(f"Added {card}")
    expect(d.note().get_by_role("button", name="Undo")).to_have_count(1 if undo else 0)


def test_the_filter_covers_a_card_a_save_has_since_drawn(deck: Deck) -> None:  # noqa: F811
    find = deck.page.locator("#q")
    find.fill("cultivate")
    find.fill("")
    drawn = (
        "<li class='row' tabindex='0' data-name='test newcomer' data-card='Test Newcomer' data-qty='1'"
        " data-zone='main'><span class='q'>1</span><span class='name'>Test Newcomer</span></li>"
    )
    stack = deck.card("Cultivate").evaluate("(c) => c.closest('.stack').dataset.group")
    newcomer_row = {**row("Test Newcomer", 1), "html": drawn, "stack": stack}
    deck.reply = lambda body: applied(newcomer_row)
    press_add(preview(deck, "Test Newcomer"))
    newcomer = deck.card("Test Newcomer")
    expect(newcomer).to_be_visible()
    find.fill("cultivate")
    expect(deck.card("Cultivate")).to_be_visible()
    expect(newcomer).to_be_hidden()


def test_a_late_card_lookup_never_replaces_a_box_opened_meanwhile(deck: Deck) -> None:  # noqa: F811
    held: list[Any] = []
    deck.page.route(PEEK, lambda route: held.append(route))
    type_card(deck, "Cultivate")
    poll(deck.page, lambda: bool(held))
    deck.page.locator("form.quick .addways").click()
    deck.page.get_by_role("menuitem", name="Paste a list…").click()
    batch = deck.page.locator(".mtgbox.batchbox")
    batch.wait_for(timeout=5000)
    looking = deck.page.locator("form.quick.looking")

    def answered() -> bool:
        while held:
            fulfil(held.pop(), found("Cultivate"))
        return looking.count() == 0

    poll(deck.page, answered)
    frame(deck.page)
    expect(deck.page.locator(".addbox-preview")).to_have_count(0)
    expect(batch).to_have_count(1)


@pytest.mark.parametrize(
    "answer",
    [
        (503, {"ok": False, "error": "unavailable"}),
        (429, {"ok": False, "error": "rate_limited"}),
        (503, {"ok": False, "error": "busy"}),
        None,
    ],
    ids=["down", "rate-limited", "busy", "unreadable"],
)
def test_with_the_card_lookup_out_the_typed_name_can_still_be_added(
    deck: Deck,  # noqa: F811
    answer: tuple[int, dict] | None,
) -> None:
    deck.page.route(
        PEEK,
        lambda route: (
            fulfil(route, answer)
            if answer
            else route.fulfill(status=502, content_type="text/html", body="<p>")
        ),
    )
    type_card(deck, "Typed Name")
    box = deck.page.locator(".mtgbox.addbox-preview")
    box.wait_for(timeout=5000)
    press_add(box)
    deck.wait_sent(1)
    assert deck.sent[0]["changes"][0]["card_name"] == "Typed Name"


def test_opening_more_ways_to_add_reads_no_packages_until_a_package_is_chosen(deck: Deck) -> None:  # noqa: F811
    asked: list[str] = []
    deck.page.on(
        "request", lambda r: asked.append(r.url) if "package" in r.url and "/api/" in r.url else None
    )
    deck.page.locator("form.quick .addways").click()
    choice = deck.page.get_by_role("menuitem", name="Add a package…")
    choice.wait_for(timeout=5000)
    frame(deck.page)
    assert asked == []
    choice.click()
    poll(deck.page, lambda: bool(asked))


def test_paste_a_list_opens_when_storage_refuses_to_be_read(deck: Deck) -> None:  # noqa: F811
    deck.page.evaluate(
        "() => { Storage.prototype.getItem = () => { throw new DOMException('no', 'SecurityError'); }; }"
    )
    deck.page.locator("form.quick .addways").click()
    deck.page.get_by_role("menuitem", name="Paste a list…").click()
    expect(deck.page.locator(".mtgbox.batchbox textarea")).to_be_visible()
    assert deck.errors == []


def test_a_hovered_rows_picture_follows_it_when_the_page_scrolls(make_deck: Callable[..., Deck]) -> None:  # noqa: F811
    d = make_deck()
    d.page.context.route(
        re.compile(r"/custom_picture/"),
        lambda route: route.fulfill(status=200, content_type="image/svg+xml", body=CARD_SVG),
    )
    d.open()
    card = d.card("Grizzled Mentor")
    card.evaluate("(r) => window.scrollBy(0, r.getBoundingClientRect().top - 120)")
    frame(d.page)
    card.locator(".name").hover()
    picture = card.locator(".hover")
    expect(picture).to_be_visible()

    def gap() -> float:
        return picture.bounding_box()["y"] - card.bounding_box()["y"]

    before = gap()
    top = card.bounding_box()["y"]
    d.page.evaluate("() => window.scrollBy(0, 8)")
    frame(d.page)
    assert card.bounding_box()["y"] < top - 6
    assert abs(gap() - before) < 2, (before, gap())


def test_a_hovered_rows_picture_stays_on_the_screen_near_the_bottom(make_deck: Callable[..., Deck]) -> None:  # noqa: F811
    d = make_deck()
    d.page.context.route(
        re.compile(r"/custom_picture/"),
        lambda route: route.fulfill(status=200, content_type="image/svg+xml", body=CARD_SVG),
    )
    d.page.set_viewport_size({"width": 1280, "height": 500})
    d.open()
    card = d.card("Grizzled Mentor")
    card.evaluate("(r) => window.scrollBy(0, r.getBoundingClientRect().top - 400)")
    frame(d.page)
    card.locator(".name").hover()
    picture = card.locator(".hover")
    expect(picture).to_be_visible()
    frame(d.page)
    shown = picture.bounding_box()
    assert card.bounding_box()["y"] + 30 + shown["height"] > 500
    assert shown["y"] >= 0 and shown["y"] + shown["height"] <= 500, shown


def test_a_focused_rows_ring_is_drawn_inside_the_row(deck: Deck) -> None:  # noqa: F811
    card = deck.card("Sol Ring")
    deck.page.keyboard.press("Tab")
    card.focus()
    ring = card.evaluate(
        "(r) => { const s = getComputedStyle(r); return [r.matches(':focus-visible'), s.outlineStyle,"
        " parseFloat(s.outlineWidth), parseFloat(s.outlineOffset)]; }"
    )
    assert ring[0] and ring[1] != "none" and ring[2] > 0, ring
    assert ring[2] + ring[3] <= 0, ring


def test_the_odds_controls_are_finger_sized_on_a_touch_screen(make_deck: Callable[..., Deck]) -> None:  # noqa: F811
    d = make_deck(has_touch=True, is_mobile=True)
    d.open()
    d.page.locator(".odds .oddsform input").first.wait_for(state="attached")
    d.page.evaluate(
        "() => { for (let e = document.querySelector('.odds'); e; e = e.parentElement) {"
        " if (e.tagName === 'DETAILS') e.open = true; e.hidden = false; } }"
    )
    heights = d.page.locator(".odds .oddsform input").evaluate_all(
        "es => es.map(e => e.getBoundingClientRect().height)"
    )
    assert len(heights) == 2 and min(heights) >= 44, heights
