from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient

from .fake_scryfall import FakeScryfall
from .test_deck_menu_browser import Server, _chromium, _page
from .test_kept_deck_1_browser import _custom
from .waits import expect, open_page

pytest.importorskip("playwright")

EDIT = re.compile(r"/api/v1/decks/42/edit$")
CUSTOM = re.compile(r"/api/v1/decks/42/custom_cards$")
SAVES = re.compile(r"/api/v1/saves/")
BINDER = re.compile(r"/collection/api/add$")
FALSE_WORDS = re.compile(r"nothing was changed|not saved|is back", re.I)
WAIT = 20000
HOWS = ["dropped", "html"]


class Lost:
    def __init__(self, server: Server, page: Any):
        self.server, self.page = server, page
        self.sent: list[str] = []
        self.ids: list[str] = []

    def lose(self, url: re.Pattern[str], how: str, *, keep_from_server: bool = False) -> None:
        done: list[bool] = []

        def take(route: Any) -> None:
            body = route.request.post_data or ""
            if '"refresh"' in body or done:
                if '"refresh"' not in body:
                    self.sent.append(body)
                route.continue_()
                return
            done.append(True)
            self.ids.append(route.request.headers.get("x-save-id", ""))
            self.sent.append(body)
            if not keep_from_server:
                route.fetch()
            if how == "dropped":
                route.abort("connectionreset")
            else:
                route.fulfill(status=502, content_type="text/html", body="<h1>Bad gateway</h1>")

        self.page.route(url, take)

    def cut(self, url: re.Pattern[str]) -> None:
        def take(route: Any) -> None:
            if '"refresh"' not in (route.request.post_data or ""):
                route.fetch()
            route.abort("connectionreset")

        self.page.route(url, take)

    def card(self, name: str) -> Any:
        return self.page.locator(f'.deckview .row[data-card="{name}"]')

    def menu(self, name: str) -> Any:
        self.card(name).first.scroll_into_view_if_needed()
        self.card(name).first.click(button="right")
        menu = self.page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=5000)
        return menu

    def remove(self, name: str) -> None:
        self.menu(name).get_by_role("menuitem", name="Remove from deck").click()

    def add(self, name: str) -> None:
        self.page.locator("#quick").fill(name)
        self.page.locator("#quick").press("Enter")
        self.page.locator(".addbox-preview button[type=submit]").click(timeout=8000)

    def note(self, text: str) -> Any:
        found = self.page.locator(".deck-toast .msg", has_text=text)
        expect(found).to_be_visible(timeout=WAIT)
        return found

    def said(self) -> str:
        return " ".join(self.page.locator(".toast, [role=alert]").all_inner_texts())

    def rows(self, name: str) -> list[dict[str, Any]]:
        return [c for c in self.server.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]

    def count(self, name: str) -> int:
        return sum(r["quantity"] for r in self.rows(name))


@pytest.fixture
def lost(tmp_path: Path) -> Iterator[Lost]:
    from playwright.sync_api import sync_playwright

    server = Server(tmp_path)
    card = _custom(41, "Grizzled Mentor")
    server.ark.account.customs["alice"] = [card]
    server.ark.decks[42]["customCards"] = [
        {"id": 3001, "quantity": 1, "categories": ["Artifact"], "card": card}
    ]
    scan = server.app.state.gateway.scan
    scan.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=FakeScryfall().client())
    scan.names.set_names(["Swamp", "Cultivate"])
    server.start()
    _chromium()
    sid = server.sign_in_and_link()
    try:
        with sync_playwright() as p:
            browser, page, errors = _page(p, server, sid, 1280)
            open_page(page, f"{server.base}/decks/42?view=text", idle=False)
            yield Lost(server, page)
            assert errors == [], errors
            browser.close()
    finally:
        server.stop()


@pytest.mark.parametrize("how", HOWS)
def test_a_removal_whose_answer_got_lost_is_shown_as_saved(lost: Lost, how: str) -> None:
    lost.lose(EDIT, how)
    lost.remove("Cultivate")
    lost.note("Saved.")
    assert lost.count("Cultivate") == 0
    assert not FALSE_WORDS.search(lost.said()), lost.said()
    expect(lost.card("Cultivate")).to_have_count(0)
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note("Undone.")
    assert lost.count("Cultivate") == 1
    assert len(lost.sent) == 2


@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("name", ["Swamp", "Cultivate"])
def test_an_add_whose_answer_got_lost_adds_exactly_once(lost: Lost, how: str, name: str) -> None:
    had = lost.count(name)
    lost.lose(EDIT, how)
    lost.add(name)
    lost.note(f"Added {name}")
    assert not FALSE_WORDS.search(lost.said()), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Try again")).to_have_count(0)
    expect(lost.card(name)).to_have_count(1)
    assert lost.count(name) == had + 1 and len(lost.sent) == 1


@pytest.mark.parametrize("how", HOWS)
def test_a_quantity_whose_answer_got_lost_stays(lost: Lost, how: str) -> None:
    lost.lose(EDIT, how)
    lost.menu("Cultivate").locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    lost.note("Saved.")
    assert lost.count("Cultivate") == 2 and lost.card("Cultivate").get_attribute("data-qty") == "2"
    assert not FALSE_WORDS.search(lost.said()), lost.said()


@pytest.mark.parametrize("how", HOWS)
@pytest.mark.parametrize("to", ["Artifact", "Maybeboard"])
def test_a_move_whose_answer_got_lost_stays(lost: Lost, how: str, to: str) -> None:
    lost.lose(EDIT, how)
    menu = lost.menu("Cultivate")
    menu.get_by_role("menuitem", name="Move to").click()
    menu.locator(".sub button", has_text=to).first.click()
    lost.note("Saved.")
    assert lost.rows("Cultivate")[0]["categories"][0] == to
    assert lost.card("Cultivate").get_attribute("data-cat") == to
    assert not FALSE_WORDS.search(lost.said()), lost.said()


@pytest.mark.parametrize("how", HOWS)
def test_a_finish_whose_answer_got_lost_stays(lost: Lost, how: str) -> None:
    lost.lose(EDIT, how)
    menu = lost.menu("Cultivate")
    menu.get_by_role("menuitem", name="Finish").click()
    menu.locator(".finsub button", has_text="Foil").first.click()
    lost.note("Saved.")
    assert lost.rows("Cultivate")[0]["modifier"] == "Foil"
    assert lost.card("Cultivate").get_attribute("data-finish") == "Foil"
    assert not FALSE_WORDS.search(lost.said()), lost.said()


def test_an_add_that_never_reached_the_gateway_can_be_tried_again_and_lands_once(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    lost.add("Swamp")
    lost.note("Add not saved: the connection was lost")
    assert lost.count("Swamp") == 0
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added Swamp")
    assert lost.count("Swamp") == 1


def test_a_request_that_comes_in_after_the_page_gave_it_up_changes_nothing(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    lost.add("Swamp")
    lost.note("Add not saved: the connection was lost")
    late = lost.page.context.request.post(
        lost.page.url.split("?")[0].replace("/decks/42", "/api/v1/decks/42/edit"),
        headers={
            "X-CSRF-Token": lost.page.locator("input[name=csrf]").first.input_value(),
            "X-Save-Id": lost.ids[0],
        },
        data=lost.sent[0],
    )
    assert late.status == 409, late.text()
    assert lost.count("Swamp") == 0
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added Swamp")
    expect(lost.card("Swamp")).to_have_count(1)
    assert lost.count("Swamp") == 1 and len(lost.sent) == 2


@pytest.mark.parametrize("change", ["remove", "add"])
def test_a_save_that_can_not_be_checked_says_that_it_is_not_known(lost: Lost, change: str) -> None:
    lost.cut(EDIT)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    if change == "remove":
        lost.remove("Cultivate")
        lost.note("It is not known whether the removal was saved. Reload the page to see.")
    else:
        lost.add("Swamp")
        lost.note("It is not known whether the added card was saved. Reload the page to see.")
    assert not FALSE_WORDS.search(lost.said()), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Try again")).to_have_count(0)
    lost.page.unroute(EDIT)
    lost.page.unroute(SAVES)
    with lost.page.expect_navigation():
        lost.page.locator(".deck-toast button", has_text="Reload").click()
    lost.page.locator("#quick").wait_for()
    expect(lost.card("Cultivate")).to_have_count(0 if change == "remove" else 1)
    expect(lost.card("Swamp")).to_have_count(0 if change == "remove" else 1)


def test_a_change_made_without_a_connection_still_says_that_nothing_was_changed(lost: Lost) -> None:
    lost.page.context.set_offline(True)
    lost.remove("Cultivate")
    said = lost.note("Removal not saved").inner_text()
    assert "no connection, nothing was changed" in said and "Cultivate is back" in said, said
    expect(lost.card("Cultivate")).to_have_count(1)
    lost.page.context.set_offline(False)
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Saved.")
    assert lost.count("Cultivate") == 0


def _customs(lost: Lost) -> list[dict[str, Any]]:
    return lost.server.ark.decks[42]["customCards"]


@pytest.mark.parametrize("how", HOWS)
def test_a_custom_card_change_whose_answer_got_lost_is_shown_as_it_is(lost: Lost, how: str) -> None:
    lost.lose(CUSTOM, how)
    lost.remove("Grizzled Mentor")
    lost.note("Removed Grizzled Mentor.")
    assert _customs(lost) == []
    expect(lost.card("Grizzled Mentor")).to_have_count(0)
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note("Grizzled Mentor is back in Artifact.")
    assert len(_customs(lost)) == 1 and _customs(lost)[0]["quantity"] == 1


def test_a_custom_card_change_that_never_arrived_is_put_back(lost: Lost) -> None:
    lost.lose(CUSTOM, "dropped", keep_from_server=True)
    lost.remove("Grizzled Mentor")
    lost.note("Not saved: the connection was lost")
    assert len(_customs(lost)) == 1
    expect(lost.card("Grizzled Mentor")).to_have_count(1)


@pytest.mark.parametrize("how", HOWS)
def test_add_to_binder_keeps_its_name_and_is_not_offered_twice(lost: Lost, how: str) -> None:
    lost.lose(BINDER, how)
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    alert = view.locator("p.notice.error[role=alert]")
    expect(alert).to_contain_text("It is not known whether Cultivate was added.")
    expect(view.get_by_role("button", name="Add to binder")).to_be_disabled()
    expect(alert.get_by_role("link", name="Open binder")).to_have_attribute("href", "/collection?q=Cultivate")
    assert len(lost.sent) == 1


def test_an_undo_whose_answer_got_lost_is_not_done_twice(lost: Lost) -> None:
    lost.remove("Cultivate")
    lost.note("Saved.")
    lost.lose(EDIT, "dropped")
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note("Undone.")
    expect(lost.card("Cultivate")).to_have_count(1)
    assert lost.count("Cultivate") == 1 and len(lost.sent) == 1


@pytest.mark.parametrize("arrives", [True, False])
def test_a_list_whose_answer_got_lost_is_added_once_and_kept_only_when_it_is_missing(
    lost: Lost, arrives: bool
) -> None:
    had = lost.count("Swamp")
    lost.lose(EDIT, "html", keep_from_server=not arrives)
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("2 Swamp")
    box.locator("button", has_text="Check the list").click()
    box.locator("button", has_text="Add 2 cards").click()
    if arrives:
        lost.note("Added 2 cards.")
        assert not FALSE_WORDS.search(lost.said()), lost.said()
    else:
        lost.note("Add not saved: the gateway's answer could not be read, nothing was changed.")
        lost.page.locator(".deck-toast button", has_text="Try again").click()
        lost.note("Added 2 cards.")
    assert lost.count("Swamp") == had + 2
    kept = lost.page.evaluate("() => Object.values(sessionStorage).join('|')")
    assert "Swamp" not in kept, kept


def test_the_gateways_own_error_answer_is_checked_too(lost: Lost) -> None:
    def broken(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        route.fetch()
        route.fulfill(
            status=500, json={"ok": False, "error": "server_error", "message": "Something went wrong."}
        )

    lost.page.route(EDIT, broken)
    lost.remove("Cultivate")
    lost.note("Saved.")
    assert lost.count("Cultivate") == 0
    expect(lost.card("Cultivate")).to_have_count(0)


@pytest.mark.parametrize("arrives", [True, False])
def test_picked_cards_whose_answer_got_lost_are_shown_as_they_are(lost: Lost, arrives: bool) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=not arrives)
    lost.page.locator("button.pickstart").click()
    for name in ("Cultivate", "Explore"):
        lost.card(name).click()
    lost.page.locator(".bulktools select[aria-label^='Set the finish']").select_option("foil")
    if arrives:
        lost.note("Saved.")
        expect(lost.card("Explore")).to_have_attribute("data-finish", "Foil")
    else:
        expect(lost.page.locator(".bulkbar .status")).to_contain_text(
            "Could not save: the connection was lost, nothing was changed.", timeout=WAIT
        )
        expect(lost.card("Explore")).to_have_attribute("data-finish", "Normal")
    assert lost.rows("Explore")[0]["modifier"] == ("Foil" if arrives else "Normal")


def test_a_saved_change_whose_deck_can_not_be_read_is_still_called_saved(lost: Lost) -> None:
    lost.cut(EDIT)
    lost.remove("Cultivate")
    lost.note("Saved.")
    assert "could not be read again" in lost.said() and not FALSE_WORDS.search(lost.said()), lost.said()
    assert lost.count("Cultivate") == 0
    expect(lost.card("Cultivate")).to_have_count(0)


@pytest.mark.parametrize("arrives", [True, False])
@pytest.mark.parametrize("what", ["Mana value", "Companion"])
def test_a_change_the_rows_say_little_about_is_told_right(lost: Lost, arrives: bool, what: str) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=not arrives)
    menu = lost.menu("Cultivate")
    more = menu.get_by_role("menuitem", name="More")
    if more.count():
        more.click()
    menu.locator("[role^=menuitem]", has_text=what).first.click()
    if what == "Mana value":
        form = lost.page.locator(".ctxmenu form")
        form.locator("input").first.fill("7")
        form.locator("button[type=submit]").click()
    if arrives:
        lost.note("Saved.")
        assert not FALSE_WORDS.search(lost.said()), lost.said()
    else:
        lost.note("not saved: the connection was lost, nothing was changed.")
    row = lost.rows("Cultivate")[0]
    has = {
        "Mana value": row.get("customCmc") == 7,
        "Companion": bool(row.get("companion")),
    }
    assert has[what] is arrives, row


def _paste_list(lost: Lost, text: str, button: str) -> None:
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill(text)
    box.locator("button", has_text="Check the list").click()
    box.locator("button", has_text=button).click()


@pytest.mark.parametrize("arrives", [True, False])
def test_a_list_added_on_a_filtered_page_loses_no_line(lost: Lost, arrives: bool) -> None:
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q=Cultivate", idle=False)
    had = lost.count("Swamp")
    lost.lose(EDIT, "dropped", keep_from_server=not arrives)
    _paste_list(lost, "99 Swamp\n" * 41, "Add 4059 cards")
    if arrives:
        lost.note("Added 99 cards.")
        assert lost.count("Swamp") == had + 4059
        return
    lost.note("4059 cards of the list weren't added; Paste a list holds them.")
    assert lost.count("Swamp") == had
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added 99 cards.")
    assert lost.count("Swamp") == had + 4059


def test_a_list_that_can_not_be_checked_stays_in_the_box_with_a_warning(lost: Lost) -> None:
    lost.cut(EDIT)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    said = lost.note("It is not known whether the added cards were saved.").inner_text()
    assert "check the deck before you add it again" in said, said
    kept = lost.page.evaluate("() => sessionStorage.getItem('mtg-paste-42')")
    assert "2 Swamp" in kept, kept


def test_an_add_on_a_page_that_is_out_of_date_lands_once(lost: Lost) -> None:
    lost.server.ark.decks[42]["cards"] = [
        c for c in lost.server.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] != "Cultivate"
    ]
    lost.lose(EDIT, "dropped")
    lost.add("Cultivate")
    lost.note("Added Cultivate")
    assert lost.count("Cultivate") == 1 and len(lost.sent) == 1


def test_a_lost_add_to_the_binder_is_not_offered_when_the_card_is_opened_again(lost: Lost) -> None:
    lost.lose(BINDER, "dropped")
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    expect(view.locator("p.notice.error[role=alert]")).to_be_visible()
    lost.page.keyboard.press("Escape")
    expect(view).to_have_count(0)
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    expect(view.get_by_role("button", name="Add to binder")).to_be_disabled()
    expect(view.locator("p.notice.error[role=alert]")).to_contain_text("It is not known whether")


@pytest.mark.parametrize("arrives", [True, False])
def test_a_color_tag_whose_answer_got_lost_is_told_right(lost: Lost, arrives: bool) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=not arrives)
    lost.menu("Cultivate").get_by_role("menuitem", name="Color tag").click()
    form = lost.page.locator(".tagform")
    form.locator("input[type=text]").fill("Have")
    form.get_by_role("button", name="Apply").click()
    if arrives:
        lost.note("Saved.")
        expect(lost.page.locator(".bulkbar .status.error")).to_have_count(0)
    else:
        expect(lost.page.locator(".bulkbar .status")).to_contain_text("nothing was changed.", timeout=WAIT)
    assert (lost.rows("Cultivate")[0].get("label") or "").startswith("Have") is arrives
