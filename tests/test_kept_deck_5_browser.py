from __future__ import annotations

import json
import re

import pytest

from .kept_browser import one_browser  # noqa: F401
from .test_kept_deck_4_browser import EDIT, deck_page, edit_log
from .test_printing_picker_browser import Server, server
from .waits import expect, settled

pytest.importorskip("playwright")

__all__ = ["server"]


def row(page, name: str, zone: str = "main"):
    return page.locator(f".deckview .row[data-card='{name}'][data-zone='{zone}']").first


def menu_of(page, card):
    card.click(button="right")
    menu = page.locator(".ctxmenu[role=menu]")
    menu.wait_for(timeout=3000)
    return menu


def pick(menu, *labels: str) -> None:
    for label in labels:
        menu.locator("[role^=menuitem]", has_text=label).first.click()


def step(page, card, which: int = 1) -> None:
    menu_of(page, card).locator(".qtyrow .step").nth(which).click()
    page.keyboard.press("Escape")


def saved(page, text: str = "Saved"):
    note = page.locator(".deck-toast", has=page.locator(".msg", has_text=text))
    note.wait_for(timeout=8000)
    return note


def undo_button(page):
    return page.locator(".histtools button", has_text="Undo")


def add_twin(server: Server, name: str, category: str, finish: str = "Normal") -> None:
    deck = server.ark.decks[42]
    mine = [c for c in deck["cards"] if c["card"]["oracleCard"]["name"] == name]
    twin = json.loads(json.dumps(mine[0]))
    server.ark.next_rel_id += 1
    twin.update(id=server.ark.next_rel_id, quantity=1, modifier=finish, categories=[category])
    deck["cards"].append(twin)


def whole_rows(server: Server, name: str) -> list[tuple]:
    plain = {"Sol Ring": "Artifact", "Cultivate": "Sorcery"}[name]
    return sorted(
        (
            c["quantity"],
            c["modifier"],
            "" if (c["categories"] or [""])[0] == plain else (c["categories"] or [""])[0],
            (c.get("label") or "").removeprefix(",#656565"),
            c["card"]["collectorNumber"],
        )
        for c in server.ark.decks[42]["cards"]
        if c["card"]["oracleCard"]["name"] == name
    )


def undo_puts_back(page, server: Server, note, before: dict[str, list[tuple]]) -> None:
    after = {name: whole_rows(server, name) for name in before}
    assert all(after[name] != before[name] for name in before)
    note.locator("button", has_text="Undo").click()
    saved(page, "Undone.")
    assert {name: whole_rows(server, name) for name in before} == before


def held_edits(page) -> list:
    held: list = []
    page.route(re.compile(r"/api/v1/decks/42/edit$"), lambda r: held.append(r))
    return held


def stack_of(card) -> str:
    return card.evaluate("c => c.closest('.stack').getAttribute('data-group')")


def stacks(page) -> list[str]:
    return page.locator("#cards .stack").evaluate_all("es => es.map(e => e.getAttribute('data-group'))")


def test_a_new_category_goes_before_the_maybeboard_which_stays_last(server: Server) -> None:
    with deck_page(server) as (page, errors):
        assert stacks(page)[-1] == "Maybeboard"
        pick(menu_of(page, row(page, "Cultivate")), "Move to", "New category")
        box = page.locator(".mtgbox:not([hidden]) input[type=text]")
        box.fill("Zz Extras")
        box.press("Enter")
        saved(page)
        assert stacks(page)[-2:] == ["Zz Extras", "Maybeboard"]


def test_a_land_given_a_mana_value_stays_with_the_lands(server: Server) -> None:
    with deck_page(server, "?view=text&group=mv") as (page, errors):
        for name, value in (("Cultivate", "7"), ("Forest", "3")):
            pick(menu_of(page, row(page, name)), "Mana value")
            page.locator("#mv-input").fill(value)
            with page.expect_response(EDIT):
                page.locator("#mv-input").press("Enter")
            settled(page)
        assert stack_of(row(page, "Cultivate")) == "7 mana value"
        assert stack_of(row(page, "Forest")) == "Land"


def test_a_mana_value_out_of_range_is_answered_in_the_box_itself(server: Server) -> None:
    with deck_page(server) as (page, errors):
        sent = edit_log(page)
        menu = menu_of(page, row(page, "Cultivate"))
        pick(menu, "Mana value")
        said = page.locator(".mtgbox .boxnote.error:visible")
        page.locator("#mv-input").fill("7")
        assert said.count() == 0
        page.locator("#mv-input").fill("99")
        page.locator(".mtgbox .acts button[form=mv-form][type=submit]").click()
        assert said.is_visible() and said.inner_text()
        assert sent == []


def test_a_finish_of_one_of_two_rows_that_differ_is_undone_for_that_row(server: Server) -> None:
    add_twin(server, "Sol Ring", "Ramp", "Foil")
    with deck_page(server) as (page, errors):
        step(page, row(page, "Cultivate"))
        expect(undo_button(page)).to_be_visible(timeout=8000)
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-finish='Normal'][data-zone='main']")
        before = {"Sol Ring": whole_rows(server, "Sol Ring")}
        pick(menu_of(page, card), "Finish", "Etched")
        undo_puts_back(page, server, saved(page, "Sol Ring is etched now"), before)
        expect(undo_button(page)).to_be_visible()


def test_a_deck_left_with_no_priced_card_hides_the_banner_cost_and_dashes_its_tile(server: Server) -> None:
    with deck_page(server) as (page, errors):
        cost = page.locator(".banner .cost")
        big = page.locator(".stats .tiles .tile .unpriced-big")
        priced = [3]

        def answered(route) -> None:
            answer = route.fetch()
            data = answer.json()
            data["stats"].update(priced_cards=priced[0], price_total=5 if priced[0] else 0)
            route.fulfill(response=answer, json=data)

        page.route(EDIT, answered)
        step(page, row(page, "Cultivate"))
        saved(page)
        assert not cost.evaluate("e => e.hidden") and big.count() == 0
        priced[0] = 0
        with page.expect_response(EDIT):
            step(page, row(page, "Cultivate"))
        expect(big).to_have_count(1)
        assert cost.evaluate("e => e.hidden")
        assert page.locator(".stats .tiles .unpriced-cap").count() == 1


def test_a_failed_undo_keeps_its_step_to_try_again(server: Server) -> None:
    with deck_page(server) as (page, errors):
        step(page, row(page, "Cultivate"))
        expect(undo_button(page)).to_be_enabled(timeout=8000)
        page.route(EDIT, lambda r: r.fulfill(json={"ok": False, "message": "Archidekt said no."}))
        undo_button(page).click()
        page.locator(".deck-toast.error .msg").wait_for(timeout=8000)
        expect(undo_button(page)).to_be_visible()


def test_a_stale_answer_to_an_undo_is_read_once_more(server: Server) -> None:
    with deck_page(server) as (page, errors):
        step(page, row(page, "Cultivate"))
        expect(undo_button(page)).to_be_enabled(timeout=8000)

        def stale(route) -> None:
            answer = route.fetch()
            data = answer.json()
            if "changes" in json.loads(route.request.post_data):
                data["stale"] = True
            route.fulfill(response=answer, json=data)

        page.route(EDIT, stale)
        with page.expect_request(
            lambda r: r.method == "POST" and json.loads(r.post_data or "{}").get("refresh") is True,
            timeout=8000,
        ):
            undo_button(page).click()
