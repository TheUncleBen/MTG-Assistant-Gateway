from __future__ import annotations

import contextlib
import re
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient

from .fake_scryfall import FakeScryfall
from .test_deck_menu_browser import Server, _chromium, _page
from .test_kept_deck_1_browser import _custom
from .test_kept_deck_6_browser import pick
from .test_printing_picker_browser import sol_ring_printings
from .test_scan_browser import _free_port, _serve
from .waits import expect, open_page, poll, resize, styled

pytest.importorskip("playwright")

EDIT = re.compile(r"/api/v1/decks/42/edit$")
CUSTOM = re.compile(r"/api/v1/decks/42/custom_cards$")
SAVES = re.compile(r"/api/v1/saves/")
BINDER = re.compile(r"/collection/api/add$")
FALSE_WORDS = re.compile(r"nothing was changed|not saved|is back", re.I)
WAIT = 20000
HOWS = ["dropped", "html"]


class Cable:
    def __init__(self, front: socket.socket, target: int):
        self.front, self.target = front, target
        self.cut = self.seen = 0
        self.url = b""
        front.listen(64)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                near = self.front.accept()[0]
            except OSError:
                return
            try:
                far = socket.create_connection(("127.0.0.1", self.target))
            except OSError:
                near.close()
                continue
            state = {"cut": False}
            threading.Thread(target=self._up, args=(near, far, state), daemon=True).start()
            threading.Thread(target=self._down, args=(near, far, state), daemon=True).start()

    def _up(self, near: socket.socket, far: socket.socket, state: dict[str, bool]) -> None:
        try:
            while data := near.recv(65536):
                if self.url and b"POST " + self.url in data:
                    self.seen += 1
                    if self.cut:
                        self.cut -= 1
                        state["cut"] = True
                far.sendall(data)
        except OSError:
            pass

    def _down(self, near: socket.socket, far: socket.socket, state: dict[str, bool]) -> None:
        try:
            while data := far.recv(65536):
                if state["cut"]:
                    break
                near.sendall(data)
        except OSError:
            pass
        for end in (near, far):
            with contextlib.suppress(OSError):
                end.shutdown(socket.SHUT_RDWR)
            end.close()


class Lost:
    def __init__(self, server: Server, page: Any, cable: Cable | None = None):
        self.server, self.page, self.cable = server, page, cable
        self.sent: list[str] = []
        self.ids: list[str] = []

    def lose(
        self, url: re.Pattern[str], how: str, *, keep_from_server: bool = False, every: bool = False
    ) -> None:
        done: list[bool] = []

        def take(route: Any) -> None:
            body = route.request.post_data or ""
            if '"refresh"' in body or (done and not every):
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

    @contextlib.contextmanager
    def waiting(self) -> Iterator[None]:
        asked: list[Any] = []
        self.page.route(SAVES, asked.append)
        yield
        self.page.unroute(SAVES)
        asked[0].continue_()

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
def lost(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Lost]:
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
    cable = None
    if getattr(request, "param", "") == "cable":
        behind = _free_port()
        server.thread = threading.Thread(target=_serve(server.server, behind), daemon=True)
        cable = Cable(socket.create_server(("127.0.0.1", server.port)), behind)
    server.start()
    _chromium()
    sid = server.sign_in_and_link()
    try:
        with sync_playwright() as p:
            browser, page, errors = _page(p, server, sid, 1280)
            open_page(page, f"{server.base}/decks/42?view=text", idle=False)
            yield Lost(server, page, cable)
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
        lost.note("It is not known whether “Swamp” was added. Reload the page to see.")
    assert not FALSE_WORDS.search(lost.said()), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Try again")).to_have_count(0)
    lost.page.unroute(EDIT)
    lost.page.unroute(SAVES)
    with lost.page.expect_navigation():
        lost.page.locator(".deck-toast button", has_text="Reload").click()
    lost.page.locator("#quick").wait_for()
    expect(lost.card("Cultivate")).to_have_count(0 if change == "remove" else 1)
    expect(lost.card("Swamp")).to_have_count(0 if change == "remove" else 1)


def test_a_change_made_without_a_connection_comes_back_and_claims_nothing(lost: Lost) -> None:
    lost.page.context.set_offline(True)
    lost.remove("Cultivate")
    said = lost.note("Removal: no connection").inner_text()
    assert "it is not known whether it was saved" in said and "nothing was changed" not in said, said
    assert "The page shows Cultivate as before" in said, said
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
    lost.note("Change to Grizzled Mentor not saved: the connection was lost")
    assert len(_customs(lost)) == 1
    expect(lost.card("Grizzled Mentor")).to_have_count(1)


@pytest.mark.parametrize("how", HOWS)
def test_add_to_binder_keeps_its_name_and_is_not_offered_twice(lost: Lost, how: str) -> None:
    lost.lose(BINDER, how, every=True)
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    alert = view.locator("p.notice.error[role=alert]")
    expect(alert).to_contain_text(
        "It is not known whether “Cultivate” was added to your binder.", timeout=WAIT
    )
    expect(view.get_by_role("button", name="Add to binder")).to_be_disabled()
    expect(alert.get_by_role("link", name="Open binder")).to_have_attribute("href", "/collection?q=Cultivate")
    assert len(lost.sent) == 3 and len(set(lost.ids)) == 1 and lost.ids[0]


@pytest.mark.parametrize("how", HOWS)
def test_one_lost_answer_of_an_add_to_the_binder_is_asked_for_again(lost: Lost, how: str) -> None:
    lost.lose(BINDER, how)
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    expect(view.get_by_role("button", name="Added to your binder")).to_be_disabled(timeout=WAIT)
    expect(view.locator("p.notice.error[role=alert]")).to_have_count(0)
    rows = lost.server.ark.collections["alice"].values()
    assert len(lost.sent) == 2 and [r["quantity"] for r in rows] == [1]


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
        lost.note("Add not saved: the gateway's answer could not be read; nothing was changed.")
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
            "Could not save: the connection was lost; nothing was changed.", timeout=WAIT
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
        lost.page.locator("#mv-input").fill("7")
        lost.page.locator(".mtgbox .acts button[form=mv-form][type=submit]").click()
    if arrives:
        lost.note("Saved.")
        assert not FALSE_WORDS.search(lost.said()), lost.said()
    else:
        lost.note("not saved: the connection was lost; nothing was changed.")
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
    expect(lost.page.locator(".toolbar .addways")).to_be_focused()


@pytest.mark.parametrize("arrives", [True, False])
def test_a_list_added_on_a_filtered_page_loses_no_line(lost: Lost, arrives: bool) -> None:
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q=Cultivate", idle=False)
    had = lost.count("Swamp")
    lost.lose(EDIT, "dropped", keep_from_server=not arrives)
    _paste_list(lost, "99 Swamp\n" * 41, "Add 4059 cards")
    if arrives:
        lost.note("Added 4059 cards.")
        assert lost.count("Swamp") == had + 4059
        return
    lost.note("4059 cards of the list weren't added; Paste a list holds them.")
    assert lost.count("Swamp") == had
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added 4059 cards.")
    assert lost.count("Swamp") == had + 4059


def test_a_list_that_can_not_be_checked_stays_in_the_box_with_a_warning(lost: Lost) -> None:
    lost.cut(EDIT)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    said = lost.note("It is not known whether 2 × “Swamp” were added.").inner_text()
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
    lost.lose(BINDER, "dropped", every=True)
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    expect(view.locator("p.notice.error[role=alert]")).to_be_visible(timeout=WAIT)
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


on_a_cable = pytest.mark.parametrize("lost", ["cable"], indirect=True)


def _cut_once(lost: Lost, url: bytes) -> Cable:
    cable = lost.cable
    assert cable is not None
    cable.url, cable.cut, cable.seen = url, 1, 0
    return cable


@on_a_cable
@pytest.mark.parametrize("change", ["add", "remove"])
def test_a_save_the_browser_sends_twice_on_a_cut_connection_lands_once(lost: Lost, change: str) -> None:
    cable = _cut_once(lost, b"/api/v1/decks/42/edit")
    if change == "add":
        lost.add("Swamp")
        lost.note("Added Swamp")
        assert lost.count("Swamp") == 1
    else:
        lost.remove("Cultivate")
        lost.note("Saved.")
        assert lost.count("Cultivate") == 0
        expect(lost.card("Cultivate")).to_have_count(0)
    assert cable.seen >= 2, "the browser did not repeat the request, so this test shows nothing"
    assert not FALSE_WORDS.search(lost.said()), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Try again")).to_have_count(0)


@on_a_cable
def test_a_list_and_a_custom_card_sent_twice_on_a_cut_connection_land_once(lost: Lost) -> None:
    cable = _cut_once(lost, b"/api/v1/decks/42/edit")
    _paste_list(lost, "2 Swamp\n1 Cultivate", "Add 3 cards")
    lost.note("Added 3 cards.")
    assert cable.seen >= 2 and (lost.count("Swamp"), lost.count("Cultivate")) == (2, 2)
    cable = _cut_once(lost, b"/api/v1/decks/42/custom_cards")
    lost.menu("Grizzled Mentor").locator(".qtyrow .step").nth(1).click()
    lost.page.keyboard.press("Escape")
    lost.note("Saved Grizzled Mentor: 2 copies.")
    assert cable.seen >= 2 and _customs(lost)[0]["quantity"] == 2


@on_a_cable
def test_add_to_binder_sent_twice_on_a_cut_connection_adds_one_copy(lost: Lost) -> None:
    lost.menu("Cultivate").get_by_role("menuitem", name="Open card").click()
    cable = _cut_once(lost, b"/collection/api/add")
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    expect(view.get_by_role("button", name="Added to your binder")).to_be_visible(timeout=WAIT)
    rows = lost.server.ark.collections["alice"].values()
    assert cable.seen >= 2 and [r["quantity"] for r in rows] == [1]


def test_a_list_check_whose_answer_got_lost_says_that_nothing_was_added(lost: Lost) -> None:
    lost.page.route(re.compile(r"/scan/api/resolve$"), lambda route: route.abort("connectionreset"))
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("2 Swamp")
    box.locator("button", has_text="Check the list").click()
    expect(box.get_by_text("No connection; nothing was added.")).to_be_visible()


def test_a_failed_save_stays_on_screen_when_another_save_was_waiting(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    with lost.waiting():
        lost.add("Swamp")
        lost.remove("Explore")
    lost.note("Add not saved: the connection was lost")
    lost.page.wait_for_function("() => !window.mtgHolds.some((h) => h())")
    assert lost.count("Explore") == 0
    lost.note("Add not saved: the connection was lost")
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added Swamp")
    assert lost.count("Swamp") == 1


def test_two_failed_saves_are_both_named_and_both_tried_again(lost: Lost) -> None:
    lost.page.route(EDIT, lambda route: route.abort("connectionreset"))
    with lost.waiting():
        lost.add("Swamp")
        lost.remove("Explore")
    said = lost.note("Removal not saved").inner_text()
    assert "Add not saved" in said, said
    lost.page.unroute(EDIT)
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.page.wait_for_function("() => !window.mtgHolds.some((h) => h())")
    expect(lost.card("Swamp")).to_have_count(1)
    expect(lost.card("Explore")).to_have_count(0)
    assert (lost.count("Swamp"), lost.count("Explore")) == (1, 0)


def test_a_list_saved_in_part_is_not_offered_again(lost: Lost) -> None:
    def part(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        real = route.fetch().json()
        real.update({"ok": False, "error": "archidekt_error", "may_have_changed": True})
        real["message"] = "1 of 2 deck row changes had already been sent."
        real["rows"] = [r for r in real["rows"] if r["name"] != "Swamp"]
        route.fulfill(status=502, json=real)

    lost.page.route(EDIT, part)
    _paste_list(lost, "1 Cultivate\n1 Swamp", "Add 2 cards")
    said = lost.note("Archidekt may have saved only a part of it; this is what the deck shows now.")
    said = said.inner_text()
    assert "check the deck before you add it again" in said, said
    expect(lost.page.locator(".deck-toast button", has_text="Try again")).to_have_count(0)


def test_the_longest_message_fits_a_small_screen_at_200_percent(lost: Lost) -> None:
    lost.cut(EDIT)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    lost.note("It is not known whether 2 × “Swamp” were added.")
    resize(lost.page, {"width": 360, "height": 800})
    styled(lost.page, "html{font-size:200%!important}")
    top, shut = (
        lost.page.locator(at).evaluate("(e) => e.getBoundingClientRect().top")
        for at in (".deck-toast", ".deck-toast .close")
    )
    assert top >= 0 and shut >= 0, (top, shut)


def test_a_removal_of_a_card_that_is_gone_already_draws_the_deck_as_it_is(lost: Lost) -> None:
    lost.server.ark.decks[42]["cards"] = [
        c for c in lost.server.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] != "Cultivate"
    ]
    lost.remove("Cultivate")
    lost.note("Saved.")
    expect(lost.card("Cultivate")).to_have_count(0)
    assert "is back" not in lost.said(), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Undo")).to_have_count(0)


def test_a_failed_add_stays_named_while_the_member_goes_on(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    lost.add("Swamp")
    lost.note("Add not saved: the connection was lost")
    lost.add("Cultivate")
    said = lost.note("Added Cultivate").inner_text()
    assert "Add not saved: the connection was lost" in said, said
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added Swamp")
    assert (lost.count("Swamp"), lost.count("Cultivate")) == (1, 2)


def test_a_saved_card_the_page_can_not_draw_is_told_beside_a_failure(lost: Lost) -> None:
    fails = [True]

    def take(route: Any) -> None:
        if '"refresh"' not in (route.request.post_data or ""):
            if fails:
                fails.clear()
            else:
                route.fetch()
        route.abort("connectionreset")

    lost.page.route(EDIT, take)
    with lost.waiting():
        lost.add("Swamp")
        lost.add("Cultivate")
    said = lost.note("The deck could not be read again").inner_text()
    assert "Add not saved" in said and "Added Cultivate" in said, said
    assert (lost.count("Swamp"), lost.count("Cultivate")) == (0, 2)


def test_two_changes_still_on_their_way_each_keep_their_review_page(lost: Lost) -> None:
    page, sent = lost.page, []
    page.route(EDIT, lambda r: r.fulfill(status=500, json={"error": "archidekt", "message": "Resting."}))
    lost.remove("Cultivate")
    lost.note("Resting")

    def later(route: Any) -> None:
        sent.append(1)
        route.fulfill(status=202, json={"ok": True, "status": 202, "proposal_id": f"p{len(sent)}"})

    page.route(CUSTOM, later)
    ways = page.locator(".deck-toast .acts a", has_text="Review page")
    for n in (1, 2):
        lost.menu("Grizzled Mentor").locator(".step").last.click()
        expect(ways).to_have_count(n)
        page.evaluate("() => document.querySelector('.ctxmenu')?.remove()")
    assert [w.get_attribute("href") for w in ways.all()] == ["/proposals/p1", "/proposals/p2"]
    assert page.locator(".deck-toast .msg").inner_text().count("Still saving") == 1


def test_failed_adds_in_one_note_each_name_their_card(lost: Lost) -> None:
    lost.page.route(EDIT, lambda route: route.abort("connectionreset"))
    with lost.waiting():
        lost.add("Swamp")
        lost.add("Cultivate")
    said = lost.note("Cultivate wasn't added.").inner_text()
    assert "Swamp wasn't added." in said and said.count("Add not saved") == 2, said


def test_a_lost_refusal_of_a_removal_never_says_the_card_is_back(lost: Lost) -> None:
    lost.server.ark.decks[42]["cards"] = [
        c for c in lost.server.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] != "Cultivate"
    ]
    lost.lose(EDIT, "dropped")
    lost.remove("Cultivate")
    lost.note("this is what the deck shows now.")
    expect(lost.card("Cultivate")).to_have_count(0)
    assert "is back" not in lost.said() and "Try again" not in lost.said(), lost.said()


def test_a_removal_that_works_the_second_time_takes_its_old_note_away(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    lost.remove("Cultivate")
    lost.note("Cultivate is back in the deck.")
    lost.remove("Cultivate")
    said = lost.note("Saved.").inner_text()
    assert "not saved" not in said and "is back" not in said, said
    assert lost.count("Cultivate") == 0


def test_a_second_removal_keeps_the_notes_of_other_changes(lost: Lost) -> None:
    lost.page.route(EDIT, lambda route: route.abort("connectionreset"))
    with lost.waiting():
        lost.add("Swamp")
        lost.remove("Explore")
    lost.note("Explore is back")
    lost.page.unroute(EDIT)
    lost.remove("Explore")
    said = lost.note("Saved.").inner_text()
    assert "Swamp wasn't added." in said and "Explore is back" not in said, said
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("Added Swamp")
    assert (lost.count("Swamp"), lost.count("Explore")) == (1, 0)


def test_a_custom_card_change_that_can_not_be_checked_names_the_card(lost: Lost) -> None:
    lost.cut(CUSTOM)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    lost.remove("Grizzled Mentor")
    lost.note("It is not known whether the change to Grizzled Mentor was saved.")


def _again(lost: Lost) -> Any:
    return lost.page.locator(".deck-toast button", has_text="Try again")


def _step(lost: Lost, name: str, way: int) -> None:
    lost.menu(name).locator(".qtyrow .step").nth(way).click()
    lost.page.keyboard.press("Escape")


def _move(lost: Lost, name: str, to: str) -> None:
    menu = lost.menu(name)
    menu.get_by_role("menuitem", name="Move to").click()
    menu.locator(".sub button", has_text=to).first.click()


def _gone(lost: Lost, name: str) -> None:
    deck = lost.server.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c["card"]["oracleCard"]["name"] != name]


def test_an_add_made_again_by_hand_is_not_offered_again(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    lost.add("Swamp")
    lost.note("Swamp wasn't added.")
    lost.add("Swamp")
    said = lost.note("Added Swamp").inner_text()
    assert "wasn't added" not in said, said
    expect(_again(lost)).to_have_count(0)
    assert lost.count("Swamp") == 1


@pytest.mark.parametrize("then", ["remove", "again", "move"])
def test_a_failed_count_is_not_offered_after_a_later_change_of_the_card(lost: Lost, then: str) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    _step(lost, "Cultivate", 1)
    lost.note("Cultivate is back to 1 copy.")
    if then == "remove":
        lost.remove("Cultivate")
    elif then == "again":
        _step(lost, "Cultivate", 1)
    else:
        _move(lost, "Cultivate", "Artifact")
    said = lost.note("Saved.").inner_text()
    assert "is back to" not in said, said
    expect(_again(lost)).to_have_count(0)
    assert lost.count("Cultivate") == {"remove": 0, "again": 2, "move": 1}[then]


def test_a_failed_move_is_not_offered_after_the_next_move(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    _move(lost, "Cultivate", "Artifact")
    lost.note("Cultivate is back in")
    _move(lost, "Cultivate", "Maybeboard")
    said = lost.note("Saved.").inner_text()
    assert "is back in" not in said, said
    expect(_again(lost)).to_have_count(0)


def test_a_count_that_fails_while_the_card_is_being_removed_is_not_offered(lost: Lost) -> None:
    lost.lose(EDIT, "dropped", keep_from_server=True)
    with lost.waiting():
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_function("() => window.mtgHolds.some((h) => h())")
        lost.page.wait_for_timeout(600)
        lost.remove("Cultivate")
    lost.note("Saved.")
    expect(_again(lost)).to_have_count(0)
    assert lost.count("Cultivate") == 0


@pytest.mark.parametrize("change", ["move", "finish"])
def test_a_lost_refusal_of_a_change_to_a_card_that_is_gone_draws_the_deck(lost: Lost, change: str) -> None:
    _gone(lost, "Cultivate")
    lost.lose(EDIT, "dropped")
    if change == "move":
        _move(lost, "Cultivate", "Artifact")
    else:
        menu = lost.menu("Cultivate")
        menu.get_by_role("menuitem", name="Finish").click()
        menu.locator(".finsub button", has_text="Foil").first.click()
    lost.note("This is what the deck shows now.")
    expect(lost.card("Cultivate")).to_have_count(0)
    expect(_again(lost)).to_have_count(0)
    assert "is back" not in lost.said(), lost.said()


def test_a_custom_card_removed_the_second_time_has_its_undo_and_no_old_note(lost: Lost) -> None:
    lost.lose(CUSTOM, "dropped", keep_from_server=True)
    lost.remove("Grizzled Mentor")
    lost.note("Change to Grizzled Mentor not saved")
    lost.remove("Grizzled Mentor")
    said = lost.note("Removed Grizzled Mentor.").inner_text()
    assert "not saved" not in said and _customs(lost) == [], said
    expect(lost.page.locator(".deck-toast button", has_text="Undo")).to_have_count(1)


def test_a_lost_refusal_for_a_custom_card_that_is_gone_draws_the_deck(lost: Lost) -> None:
    _customs(lost).clear()
    lost.lose(CUSTOM, "dropped")
    lost.remove("Grizzled Mentor")
    lost.note("This is what the deck shows now.")
    expect(lost.card("Grizzled Mentor")).to_have_count(0)


def test_a_failed_removal_is_told_before_the_deck_is_read_again(lost: Lost) -> None:
    reads: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            reads.append(route)
        else:
            route.abort("connectionreset")

    lost.page.route(EDIT, take)
    lost.remove("Cultivate")
    lost.note("Cultivate is back in the deck.")
    expect(lost.card("Cultivate")).to_have_count(1)
    poll(lost.page, lambda: bool(reads))
    reads[0].abort("connectionreset")


def _resolved(route: Any) -> None:
    route.fulfill(
        json={
            "ok": True,
            "changes": [
                {"action": "add", "card_name": f"Planted Card {n}", "quantity": 1} for n in range(45)
            ],
            "cards": [
                {"quantity": 1, "input": {"name": f"Planted Card {n}"}, "card": {"name": f"Planted Card {n}"}}
                for n in range(45)
            ],
        }
    )


def test_a_long_list_that_fails_twice_counts_every_card_of_it(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _resolved)
    lost.page.route(EDIT, lambda route: route.abort("connectionreset"))
    names = "\n".join(f"1 Planted Card {n}" for n in range(45))
    _paste_list(lost, names, "Add 45 cards")
    lost.note("45 cards of the list weren't added")
    _again(lost).click()
    lost.note("45 cards weren't added.")


def test_a_count_and_its_sign_stay_together_in_a_note(lost: Lost) -> None:
    lost.page.route(EDIT, lambda route: route.abort("connectionreset"))
    _paste_list(lost, "2 Swamp", "Add 2 cards")
    said = lost.note("weren't added").evaluate("(e) => e.textContent")
    assert "2\u00a0× Swamp" in said, said


@contextlib.contextmanager
def _held(lost: Lost, answers: list[str], url: re.Pattern[str] = EDIT) -> Iterator[list[Any]]:
    kept: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        how = answers.pop(0) if answers else "sent"
        if how == "held":
            kept.append(route)
        elif how == "refused":
            route.fetch()
            kept.append(route)
        elif how == "failed":
            route.abort("connectionreset")
        else:
            route.continue_()

    lost.page.route(url, take)
    yield kept


def _quiet_saves(lost: Lost) -> None:
    lost.page.wait_for_function("() => !window.mtgHolds.some((h) => h())")


def _count_of(lost: Lost, name: str) -> list[Any]:
    return [(r["quantity"], (r["categories"] or [""])[0]) for r in lost.rows(name)]


def test_a_count_that_fails_after_the_card_was_moved_is_not_offered(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        lost.note("Saved.")
    assert "Quantity not saved: Resting." in lost.said(), lost.said()
    expect(_again(lost)).to_have_count(0)
    assert _count_of(lost, "Cultivate") == [(1, "Maybeboard")]


def test_a_second_try_that_fails_after_a_later_move_is_not_offered(lost: Lost) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        _move(lost, "Cultivate", "Artifact")
        lost.note("is back in")
        _again(lost).click()
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Creature")
        kept[0].abort("connectionreset")
        lost.note("Saved.")
    expect(_again(lost)).to_have_count(0)
    assert _count_of(lost, "Cultivate") == [(1, "Creature")]


def test_a_move_that_waits_takes_the_old_try_again_away_at_once(lost: Lost) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Maybeboard")
        expect(_again(lost)).to_have_count(0)
        kept[0].continue_()
        _quiet_saves(lost)
    assert _count_of(lost, "Cultivate") == [(1, "Maybeboard")]


def test_a_note_read_long_ago_loses_its_try_again_too(lost: Lost) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        lost.add("Swamp")
        lost.note("Swamp wasn't added.")
        lost.page.clock.install()
        lost.page.clock.fast_forward(7000)
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        expect(_again(lost)).to_have_count(0)
        kept[0].continue_()
        _quiet_saves(lost)
    assert lost.count("Swamp") == 1


def _list_of(names: list[str]) -> Any:
    def answer(route: Any) -> None:
        cards = [{"quantity": 1, "input": {"name": n}, "card": {"name": n}} for n in names]
        changes = [{"action": "add", "card_name": n, "quantity": 1} for n in names]
        route.fulfill(json={"ok": True, "changes": changes, "cards": cards})

    return answer


def test_a_card_from_the_end_of_a_long_list_added_by_hand_is_not_offered_again(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Cultivate"] * 40 + ["Swamp"]))
    with _held(lost, ["failed"]):
        _paste_list(lost, "1 Cultivate", "Add 41 cards")
        lost.note("41 cards of the list weren't added")
        lost.add("Swamp")
        said = lost.note("Added Swamp").inner_text()
    assert "weren't added; Paste a list holds them." in said, said
    expect(_again(lost)).to_have_count(0)


def test_a_failed_card_added_during_a_long_list_keeps_its_note(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Cultivate"] * 80 + ["Swamp"]))
    with _held(lost, ["held", "failed"]) as kept:
        _paste_list(lost, "1 Cultivate", "Add 81 cards")
        poll(lost.page, lambda: bool(kept))
        lost.add("Swamp")
        kept[0].continue_()
        lost.note("Added 81 cards.")
    assert "Swamp wasn't added." in lost.said(), lost.said()
    expect(_again(lost)).to_have_count(1)


def test_a_failure_stays_named_when_the_card_was_moved_meanwhile(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        menu = lost.menu("Cultivate")
        menu.get_by_role("menuitem", name="Finish").click()
        menu.locator(".finsub button", has_text="Foil").first.click()
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].abort("connectionreset")
        lost.note("Saved.")
        lost.page.wait_for_timeout(1500)
    assert "Finish not saved" in lost.said() and "what the deck shows" not in lost.said(), lost.said()


def test_a_custom_removal_beside_a_failure_keeps_its_undo(lost: Lost) -> None:
    with _held(lost, ["held"], CUSTOM) as kept:
        _step(lost, "Grizzled Mentor", 1)
        poll(lost.page, lambda: bool(kept))
        lost.remove("Grizzled Mentor")
        kept[0].abort("connectionreset")
        lost.note("Removed Grizzled Mentor.")
        lost.page.wait_for_timeout(1500)
    assert "Change to Grizzled Mentor not saved" in lost.said(), lost.said()
    expect(lost.page.locator(".deck-toast button", has_text="Undo")).to_have_count(1)


def test_a_bulk_change_that_is_refused_on_the_page_leaves_the_note(lost: Lost) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        lost.page.locator("button.pickstart").click()
        lost.card("Cultivate").click()
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        lost.page.locator(".bulktools select[aria-label^='Set the finish']").select_option("foil")
        expect(lost.page.locator(".bulkbar .status")).to_contain_text("still saving")
        expect(_again(lost)).to_have_count(1)
        kept[0].continue_()
        _quiet_saves(lost)


def test_a_short_list_with_one_card_added_by_hand_says_where_the_rest_is(lost: Lost) -> None:
    with _held(lost, ["failed"]):
        _paste_list(lost, "1 Swamp\n1 Cultivate", "Add 2 cards")
        lost.note("2 cards weren't added.")
        lost.add("Swamp")
        said = lost.note("Added Swamp").inner_text()
    assert "Paste a list still holds what may be missing" in said, said
    expect(_again(lost)).to_have_count(0)


def _finish(lost: Lost, name: str, to: str) -> None:
    menu = lost.menu(name)
    menu.get_by_role("menuitem", name="Finish").click()
    menu.locator(".finsub button", has_text=to).first.click()


@pytest.mark.parametrize("kind", ["finish", "move", "custom"])
def test_a_card_that_is_gone_leaves_the_page_after_two_quick_changes(lost: Lost, kind: str) -> None:
    name = "Grizzled Mentor" if kind == "custom" else "Cultivate"
    if kind == "custom":
        _customs(lost).clear()
    else:
        _gone(lost, name)
    with _held(lost, ["refused"], CUSTOM if kind == "custom" else EDIT) as kept:
        for to in {"finish": ("Foil", "Normal"), "move": ("Artifact", "Creature"), "custom": (1, 1)}[kind]:
            if kind == "finish":
                _finish(lost, name, str(to))
            elif kind == "move":
                _move(lost, name, str(to))
            else:
                _step(lost, name, 1)
            poll(lost.page, lambda: bool(kept))
        kept[0].abort("connectionreset")
        expect(lost.card(name)).to_have_count(0, timeout=WAIT)


def test_a_count_that_waited_is_not_offered_after_a_later_add(lost: Lost) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(700)
        lost.add("3 Cultivate")
        kept[0].continue_()
        lost.note("Added 3")
        _quiet_saves(lost)
    expect(_again(lost)).to_have_count(0)
    assert lost.count("Cultivate") == 4


def test_a_count_that_waited_is_not_offered_after_a_later_move(lost: Lost) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(700)
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].continue_()
        lost.note("Quantity not saved")
        _quiet_saves(lost)
    expect(_again(lost)).to_have_count(0)
    assert _count_of(lost, "Cultivate") == [(1, "Maybeboard")]


def _choose_printing(lost: Lost, name: str, label: str, finish: str) -> None:
    pick(lost.menu(name), "Printings")
    lost.page.locator(".printpick.open .pptile", has_text=label).first.click()
    lost.page.locator(".pppreview .ppfinish label", has_text=finish).click()
    lost.page.locator(".pppreview .ppuse").click()
    lost.page.locator(".printpick.open").wait_for(state="detached")


@pytest.mark.parametrize("first", ["finish", "printing"])
def test_a_finish_and_a_printing_never_overwrite_each_other_again(lost: Lost, first: str) -> None:
    fake = FakeScryfall()
    fake.extra_cards, fake.page_size = sol_ring_printings(0), 175
    lost.server.app.state.gateway.scan.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=fake.client()
    )
    changes = [
        lambda: _finish(lost, "Sol Ring", "Foil" if first == "finish" else "Etched"),
        lambda: _choose_printing(lost, "Sol Ring", "SLD #1075", "Etched" if first == "finish" else "Foil"),
    ]
    with _held(lost, ["held"]) as kept:
        for change in changes if first == "finish" else changes[::-1]:
            change()
            poll(lost.page, lambda: bool(kept))
        kept[0].abort("connectionreset")
        lost.note("not saved")
        _quiet_saves(lost)
    expect(_again(lost)).to_have_count(0)


def test_a_card_removed_during_the_second_try_of_a_list_is_not_offered(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + ["Cultivate"]))
    with _held(lost, ["failed", "held", "sent", "failed"]) as kept:
        _paste_list(lost, "1 Swamp", "Add 41 cards")
        lost.note("41 cards of the list weren't added")
        _again(lost).click()
        poll(lost.page, lambda: bool(kept))
        lost.remove("Cultivate")
        kept[0].continue_()
        lost.note("Cultivate was taken out of the deck meanwhile")
        _quiet_saves(lost)
    expect(_again(lost)).to_have_count(0)
    assert lost.count("Cultivate") == 0


def test_the_page_shows_the_count_a_second_try_saved(lost: Lost) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        _again(lost).click()
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        _step(lost, "Cultivate", 0)
        kept[0].continue_()
        _quiet_saves(lost)
    assert lost.card("Cultivate").get_attribute("data-qty") == str(lost.count("Cultivate"))


def test_undo_of_a_custom_removal_keeps_another_cards_failure(lost: Lost) -> None:
    with _held(lost, ["failed"]):
        lost.add("Swamp")
        lost.note("Swamp wasn't added.")
        lost.remove("Grizzled Mentor")
        lost.note("Removed Grizzled Mentor.")
        lost.page.locator(".deck-toast button", has_text="Undo").click()
        said = lost.note("Grizzled Mentor is back in").inner_text()
    assert "Swamp wasn't added." in said and len(_customs(lost)) == 1, said
    expect(_again(lost)).to_have_count(1)


def test_a_corrected_note_keeps_the_undo_beside_it(lost: Lost) -> None:
    _gone(lost, "Cultivate")
    reads: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            reads.append(route)
        else:
            route.fetch()
            route.abort("connectionreset")

    lost.page.route(EDIT, take)
    _move(lost, "Cultivate", "Artifact")
    lost.note("Cultivate is back in")
    poll(lost.page, lambda: bool(reads))
    lost.remove("Grizzled Mentor")
    lost.note("Removed Grizzled Mentor.")
    reads[0].continue_()
    poll(lost.page, lambda: len(reads) > 1 or lost.card("Cultivate").count() == 0, timeout=WAIT)
    if len(reads) > 1:
        reads[1].continue_()
    lost.note("This is what the deck shows now.")
    expect(lost.page.locator(".deck-toast button", has_text="Undo")).to_have_count(1)


def _shown(lost: Lost, name: str) -> list[tuple[int, str, str]]:
    return lost.page.evaluate(
        "(n) => [...document.querySelectorAll('.deckview .row')].filter(c => c.dataset.card === n)"
        ".map(c => [+c.dataset.qty, c.dataset.cat, c.dataset.finish || ''])",
        name,
    )


def _agree(lost: Lost, name: str, want: list[tuple[int, str, str]]) -> None:
    def deck() -> list[tuple[int, str, str]]:
        if name == "Grizzled Mentor":
            return [(r["quantity"], r["categories"][0], "") for r in _customs(lost)]
        return [(r["quantity"], (r["categories"] or ["Sorcery"])[0], r["modifier"]) for r in lost.rows(name)]

    def page() -> list[tuple[int, str, str]]:
        return [(n, cat or "Sorcery", finish) for n, cat, finish in _shown(lost, name)]

    _quiet_saves(lost)
    with contextlib.suppress(AssertionError):
        poll(lost.page, lambda: deck() == want and page() == want, timeout=6000)
    _quiet_saves(lost)
    assert (deck(), page()) == (want, want), lost.said()


def _let_go(lost: Lost, kept: list[Any], how: str) -> None:
    if how == "refused":
        kept[0].abort("connectionreset")
    else:
        kept[0].continue_()


@pytest.mark.parametrize("n", [1, 3])
def test_a_plus_during_an_add_of_the_same_card_keeps_every_copy(lost: Lost, n: int) -> None:
    with _held(lost, ["held"]) as kept:
        lost.add(f"{n} Cultivate")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        kept[0].continue_()
        _agree(lost, "Cultivate", [(n + 2, "Sorcery", "Normal")])


@pytest.mark.parametrize("then", ["finish", "move"])
def test_a_refused_change_during_an_add_leaves_the_right_count(lost: Lost, then: str) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        lost.add("3 Cultivate")
        poll(lost.page, lambda: bool(kept))
        if then == "finish":
            _finish(lost, "Cultivate", "Foil")
        else:
            _move(lost, "Cultivate", "Artifact")
        kept[0].continue_()
        lost.note("not saved")
        _agree(lost, "Cultivate", [(4, "Sorcery", "Normal")])
        _step(lost, "Cultivate", 1)
        _agree(lost, "Cultivate", [(5, "Sorcery", "Normal")])


def test_a_refused_removal_during_an_add_shows_the_card_once(lost: Lost) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        lost.add("Cultivate")
        poll(lost.page, lambda: bool(kept))
        lost.remove("Cultivate")
        kept[0].continue_()
        lost.note("Removal not saved")
        _agree(lost, "Cultivate", [(2, "Sorcery", "Normal")])


def test_undo_of_a_removal_during_an_add_brings_every_copy_back(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        lost.add("3 Cultivate")
        poll(lost.page, lambda: bool(kept))
        lost.remove("Cultivate")
        kept[0].continue_()
        poll(lost.page, lambda: lost.count("Cultivate") == 0, timeout=WAIT)
        _quiet_saves(lost)
        lost.page.locator(".deck-toast button", has_text="Undo").click()
        lost.note("Undone.")
        _agree(lost, "Cultivate", [(4, "Sorcery", "Normal")])


def test_try_again_sends_the_last_count_when_the_first_of_two_presses_is_refused(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        kept[0].abort("connectionreset")
        lost.note("is back to 1")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])
        _again(lost).click()
        _agree(lost, "Cultivate", [(3, "Sorcery", "Normal")])


def test_presses_that_cancel_out_are_not_offered_after_a_refusal(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 0)
        lost.page.wait_for_timeout(600)
        kept[0].abort("connectionreset")
        lost.note("is back to 1")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])
    expect(_again(lost)).to_have_count(0)


def test_try_again_sends_the_count_and_the_move_when_both_were_refused(lost: Lost) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].abort("connectionreset")
        lost.note("Move not saved")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])
        _again(lost).click()
        _agree(lost, "Cultivate", [(2, "Maybeboard", "Normal")])


def test_a_refused_count_is_not_offered_when_the_move_after_it_worked(lost: Lost) -> None:
    with _held(lost, ["held", "sent"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].abort("connectionreset")
        lost.note("Quantity not saved")
        _agree(lost, "Cultivate", [(1, "Maybeboard", "Normal")])
    expect(_again(lost)).to_have_count(0)


@pytest.mark.parametrize("then", ["finish", "tag"])
def test_a_refused_count_stays_offered_after_a_change_that_leaves_the_count(lost: Lost, then: str) -> None:
    with _held(lost, ["failed"]):
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        if then == "finish":
            _finish(lost, "Cultivate", "Foil")
        else:
            _tag(lost, "Have")
        poll(
            lost.page,
            lambda: (
                lost.rows("Cultivate")[0]["modifier"] == "Foil"
                if then == "finish"
                else "Have" in (lost.rows("Cultivate")[0].get("label") or "")
            ),
            timeout=WAIT,
        )
        _quiet_saves(lost)
        lost.note("is back to 1")
        _again(lost).click()
        _agree(lost, "Cultivate", [(2, "Sorcery", "Foil" if then == "finish" else "Normal")])


def _tag(lost: Lost, name: str) -> None:
    lost.menu("Cultivate").get_by_role("menuitem", name="Color tag").click()
    form = lost.page.locator(".tagform")
    form.locator("input[type=text]").fill(name)
    form.get_by_role("button", name="Apply").click()


def test_a_count_that_waits_is_saved_before_a_move_to_the_maybeboard(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        lost.add("Swamp")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        _move(lost, "Cultivate", "Maybeboard")
        kept[0].continue_()
        _agree(lost, "Cultivate", [(2, "Maybeboard", "Normal")])
    assert "not saved" not in lost.said(), lost.said()


@pytest.mark.parametrize("kind", ["count", "place"])
def test_two_refused_changes_of_a_custom_card_show_what_the_deck_holds(lost: Lost, kind: str) -> None:
    with _held(lost, ["held", "failed"], CUSTOM) as kept:
        for to in ("Creature", "Land"):
            if kind == "count":
                _step(lost, "Grizzled Mentor", 1)
                lost.page.wait_for_timeout(600)
            else:
                _move(lost, "Grizzled Mentor", to)
            poll(lost.page, lambda: bool(kept))
        kept[0].abort("connectionreset")
        lost.note("Change to Grizzled Mentor not saved")
        _agree(lost, "Grizzled Mentor", [(1, "Artifact", "")])


def test_a_refused_count_of_a_custom_card_is_not_saved_by_its_move(lost: Lost) -> None:
    with _held(lost, ["held"], CUSTOM) as kept:
        _step(lost, "Grizzled Mentor", 1)
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Grizzled Mentor", "Land")
        kept[0].abort("connectionreset")
        lost.note("Moved Grizzled Mentor to Land.")
        _agree(lost, "Grizzled Mentor", [(1, "Land", "")])


def test_three_presses_on_a_custom_card_are_all_counted(lost: Lost) -> None:
    with _held(lost, ["held", "held"], CUSTOM) as kept:
        _step(lost, "Grizzled Mentor", 1)
        poll(lost.page, lambda: len(kept) == 1)
        _step(lost, "Grizzled Mentor", 1)
        lost.page.wait_for_timeout(600)
        kept[0].continue_()
        poll(lost.page, lambda: len(kept) == 2, timeout=WAIT)
        _step(lost, "Grizzled Mentor", 1)
        lost.page.wait_for_timeout(600)
        kept[1].continue_()
        poll(lost.page, lambda: _customs(lost)[0]["quantity"] == 4, timeout=WAIT)
        _agree(lost, "Grizzled Mentor", [(4, "Artifact", "")])


@pytest.mark.parametrize("how", ["failed", "refused"])
def test_the_undo_of_a_custom_removal_stays_when_it_fails(lost: Lost, how: str) -> None:
    undo = lost.page.locator(".deck-toast button", has_text="Undo")
    lost.remove("Grizzled Mentor")
    lost.note("Removed Grizzled Mentor.")
    answers = [how]

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or not answers:
            route.continue_()
        elif answers.pop() == "failed":
            route.abort("connectionreset")
        else:
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})

    lost.page.route(CUSTOM, take)
    undo.click()
    lost.note("Change to Grizzled Mentor not saved")
    undo.click()
    lost.note("Grizzled Mentor is back in Artifact.")
    assert "not saved" not in lost.said(), lost.said()
    _agree(lost, "Grizzled Mentor", [(1, "Artifact", "")])


@pytest.mark.parametrize("how", ["refused", "saved"])
def test_the_undo_of_a_custom_removal_brings_the_saved_count(lost: Lost, how: str) -> None:
    with _held(lost, ["held"], CUSTOM) as kept:
        _step(lost, "Grizzled Mentor", 1)
        poll(lost.page, lambda: bool(kept))
        lost.remove("Grizzled Mentor")
        _let_go(lost, kept, how)
        lost.note("Removed Grizzled Mentor.")
        lost.page.locator(".deck-toast button", has_text="Undo").click()
        lost.note("Grizzled Mentor is back in Artifact.")
        _agree(lost, "Grizzled Mentor", [(1 if how == "refused" else 2, "Artifact", "")])


@pytest.mark.parametrize("change", ["finish", "move"])
def test_a_second_try_is_drawn_although_two_presses_cancel_out(lost: Lost, change: str) -> None:
    with _held(lost, ["failed", "held"]) as kept:
        if change == "finish":
            _finish(lost, "Cultivate", "Foil")
        else:
            _move(lost, "Cultivate", "Artifact")
        lost.note("not saved")
        _again(lost).click()
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        _step(lost, "Cultivate", 0)
        kept[0].continue_()
        want = (1, "Sorcery", "Foil") if change == "finish" else (1, "Artifact", "Normal")
        _agree(lost, "Cultivate", [want])


def test_a_second_failure_names_its_card(lost: Lost) -> None:
    with _held(lost, ["failed"] * 4):
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        lost.remove("Explore")
        lost.note("Removal not saved")
        _again(lost).click()
        said = lost.note("Change to Explore not saved").inner_text()
    assert "Change to Cultivate not saved" in said, said
    expect(_again(lost)).to_have_count(1)


def test_the_color_tag_box_unlocks_when_the_save_before_it_ends(lost: Lost) -> None:
    locked = lost.page.locator(".tagform button:disabled, .bulktools button:disabled")
    with _held(lost, ["held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        lost.menu("Cultivate").get_by_role("menuitem", name="Color tag").click()
        expect(locked.first).to_be_attached()
        kept[0].continue_()
        _quiet_saves(lost)
        expect(locked).to_have_count(0)


def test_try_again_of_a_move_and_a_count_never_makes_a_second_row(lost: Lost) -> None:
    with _held(lost, ["held", "failed"]) as kept:
        _move(lost, "Cultivate", "Maybeboard")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        kept[0].abort("connectionreset")
        lost.note("Quantity not saved")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])
        _again(lost).click()
        _agree(lost, "Cultivate", [(2, "Maybeboard", "Normal")])


def test_a_mana_value_that_waits_for_a_refused_move_is_saved_where_the_card_is(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _move(lost, "Cultivate", "Maybeboard")
        poll(lost.page, lambda: bool(kept))
        lost.menu("Cultivate").get_by_role("menuitem", name="Mana value").click()
        lost.page.locator("#mv-input").fill("5")
        lost.page.locator("#mv-input").press("Enter")
        kept[0].abort("connectionreset")
        lost.note("Move not saved")
        _quiet_saves(lost)
        poll(lost.page, lambda: lost.rows("Cultivate")[0].get("customCmc") == 5, timeout=WAIT)
    assert "Change to" not in lost.said() and "Mana value not saved" not in lost.said(), lost.said()


def test_a_refused_move_of_a_card_that_was_removed_does_not_say_it_is_back(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _move(lost, "Cultivate", "Artifact")
        poll(lost.page, lambda: bool(kept))
        lost.remove("Cultivate")
        kept[0].abort("connectionreset")
        lost.note("Change to Cultivate not saved")
        _agree(lost, "Cultivate", [])
    assert "is back" not in lost.said(), lost.said()


def test_a_refused_count_before_an_add_does_not_give_an_old_count(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        lost.add("Cultivate")
        kept[0].abort("connectionreset")
        lost.note("Added Cultivate.")
        _agree(lost, "Cultivate", [(2, "Sorcery", "Normal")])
    assert "Change to Cultivate not saved" in lost.said() and "is back to" not in lost.said(), lost.said()


@pytest.mark.parametrize("change", ["count", "move"])
def test_a_card_changed_during_the_second_try_of_its_removal_leaves_the_page(lost: Lost, change: str) -> None:
    answers = ["never", "held", "held"]
    kept: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or not answers:
            route.continue_()
        elif answers.pop(0) == "never":
            route.abort("connectionreset")
        else:
            kept.append(route)

    lost.page.route(EDIT, take)
    lost.remove("Cultivate")
    lost.note("Cultivate is back in the deck.")
    _again(lost).click()
    poll(lost.page, lambda: len(kept) == 1)
    if change == "count":
        _step(lost, "Cultivate", 1)
    else:
        _move(lost, "Cultivate", "Artifact")
    kept[0].continue_()
    if change == "move":
        poll(lost.page, lambda: len(kept) == 2, timeout=WAIT)
        kept[1].fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
    why = "it is no longer in the deck." if change == "count" else "Resting."
    lost.note(f"Change to Cultivate not saved: {why}")
    _agree(lost, "Cultivate", [])
    assert "is back" not in lost.said(), lost.said()


def _refuse(kept: list[Any], n: int = 0) -> None:
    kept[n].fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})


def _undo(lost: Lost, label: str = "Undo") -> None:
    _quiet_saves(lost)
    lost.page.locator(".histtools button", has_text=label).click()
    _quiet_saves(lost)


@pytest.mark.parametrize("then", ["count", "finish"])
def test_a_refused_removal_is_not_offered_after_the_card_was_used_again(lost: Lost, then: str) -> None:
    with _held(lost, ["failed"]):
        lost.remove("Cultivate")
        lost.note("Cultivate is back in the deck.")
        if then == "count":
            _step(lost, "Cultivate", 1)
            _agree(lost, "Cultivate", [(2, "Sorcery", "Normal")])
        else:
            _finish(lost, "Cultivate", "Foil")
            _agree(lost, "Cultivate", [(1, "Sorcery", "Foil")])
    expect(_again(lost)).to_have_count(0)


@pytest.mark.parametrize("how", ["still saving", "not known"])
def test_a_second_custom_change_is_sent_while_the_first_is_open(lost: Lost, how: str) -> None:
    kept: list[Any] = []
    lost.page.route(CUSTOM, lambda route: route.continue_() if kept else kept.append(route))
    if how == "not known":
        lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    _step(lost, "Grizzled Mentor", 1)
    poll(lost.page, lambda: bool(kept))
    _step(lost, "Grizzled Mentor", 0)
    lost.page.wait_for_timeout(600)
    if how == "not known":
        kept[0].fetch()
        kept[0].abort("connectionreset")
    else:
        _customs(lost)[0]["quantity"] = 2
        kept[0].fulfill(status=202, json={"ok": True, "applied": False, "proposal_id": "p1"})
    poll(lost.page, lambda: _customs(lost)[0]["quantity"] == 1, timeout=WAIT)
    _agree(lost, "Grizzled Mentor", [(1, "Artifact", "")])


def _companion(lost: Lost) -> None:
    lost.menu("Cultivate")
    lost.page.locator(".ctxmenu [role^=menuitem]", has_text="Companion").first.click()


def _is_companion(lost: Lost, want: bool) -> None:
    _quiet_saves(lost)
    expect(lost.card("Cultivate").locator(".compmark")).to_have_count(1 if want else 0)
    assert bool(lost.rows("Cultivate")[0].get("companion")) is want


def test_undo_and_redo_of_companion_are_drawn_and_end_an_old_try_again(lost: Lost) -> None:
    with _held(lost, ["sent", "failed"]):
        _companion(lost)
        _is_companion(lost, True)
        _companion(lost)
        lost.note("Companion not saved")
        _undo(lost)
        _is_companion(lost, False)
        _undo(lost, "Redo")
        _is_companion(lost, True)
    expect(_again(lost)).to_have_count(0)


@pytest.mark.parametrize("name", ["Swamp", "Cultivate"])
def test_undo_of_a_second_try_of_an_add_keeps_the_other_add(lost: Lost, name: str) -> None:
    had = lost.count(name)
    with _held(lost, ["held"]) as kept:
        lost.add(f"3 {name}")
        poll(lost.page, lambda: bool(kept))
        lost.add(name)
        _refuse(kept)
        lost.note("Added")
        _quiet_saves(lost)
        _again(lost).click()
        poll(lost.page, lambda: lost.count(name) == had + 4, timeout=WAIT)
        _undo(lost)
        assert lost.count(name) == had + 1


def test_a_count_refused_during_a_long_list_is_not_offered_when_the_list_adds_the_card(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + ["Cultivate"] * 3))
    with _held(lost, ["held", "failed"]) as kept:
        _paste_list(lost, "1 Swamp", "Add 43 cards")
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        kept[0].continue_()
        poll(lost.page, lambda: lost.count("Cultivate") == 4, timeout=WAIT)
        _quiet_saves(lost)
    assert "Quantity not saved" in lost.said() or "Change to Cultivate not saved" in lost.said(), lost.said()
    expect(_again(lost)).to_have_count(0)


@pytest.fixture
def two_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    class Twins(Server):
        def __init__(self, *args: Any, **more: Any):
            super().__init__(*args, **more)
            rows = self.ark.decks[42]["cards"]
            row = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
            rows.append({**row, "id": 5001, "modifier": "Foil"})

    monkeypatch.setitem(globals(), "Server", Twins)


def test_a_refused_finish_leaves_the_other_row_of_the_card_alone(two_rows: None, lost: Lost) -> None:
    normal = lost.page.locator('.deckview .row[data-card="Cultivate"][data-finish="Normal"]')
    with _held(lost, ["failed"]):
        normal.click(button="right")
        menu = lost.page.locator(".ctxmenu[role=menu]")
        menu.get_by_role("menuitem", name="Finish").click()
        menu.locator(".finsub button", has_text="Etched").first.click()
        lost.note("Finish not saved")
        _quiet_saves(lost)
    assert sorted(f for _n, _c, f in _shown(lost, "Cultivate")) == ["Foil", "Normal"]


def test_a_finish_and_a_printing_both_refused_show_what_the_deck_holds(lost: Lost) -> None:
    fake = FakeScryfall()
    fake.extra_cards, fake.page_size = sol_ring_printings(0), 175
    lost.server.app.state.gateway.scan.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=fake.client()
    )
    with _held(lost, ["held", "failed"]) as kept:
        _finish(lost, "Sol Ring", "Foil")
        poll(lost.page, lambda: bool(kept))
        _choose_printing(lost, "Sol Ring", "SLD #1075", "Etched")
        _refuse(kept)
        lost.note("Printing not saved")
        _quiet_saves(lost)
    assert {r["modifier"] for r in lost.rows("Sol Ring")} == {"Normal"}
    assert {f for _n, _c, f in _shown(lost, "Sol Ring")} == {"Normal"}, lost.said()


@pytest.mark.parametrize("when", ["before", "after"])
def test_a_refused_add_stays_offered_beside_another_change_of_the_card(lost: Lost, when: str) -> None:
    with _held(lost, ["held"]) as kept:
        lost.add("3 Cultivate")
        poll(lost.page, lambda: bool(kept))
        if when == "before":
            _finish(lost, "Cultivate", "Foil")
        _refuse(kept)
        lost.note("weren't added")
        if when == "after":
            _finish(lost, "Cultivate", "Foil")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Foil")])
        lost.note("weren't added")
        _again(lost).click()
        _quiet_saves(lost)
        assert lost.count("Cultivate") == 4


def test_undo_of_an_add_that_waited_goes_back_to_the_saved_count(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _finish(lost, "Explore", "Foil")
        poll(lost.page, lambda: bool(kept))
        lost.add("3 Cultivate")
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        kept[0].continue_()
        _agree(lost, "Cultivate", [(5, "Sorcery", "Normal")])
        _undo(lost)
        _agree(lost, "Cultivate", [(4, "Sorcery", "Normal")])
        _undo(lost)
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])


def test_a_refused_count_is_offered_again_when_the_move_after_it_is_refused_too(lost: Lost) -> None:
    with _held(lost, ["failed", "failed"]):
        _step(lost, "Cultivate", 1)
        lost.note("is back to 1")
        _quiet_saves(lost)
        _move(lost, "Cultivate", "Maybeboard")
        lost.note("Move not saved")
        _quiet_saves(lost)
        _again(lost).click()
        _agree(lost, "Cultivate", [(2, "Maybeboard", "Normal")])


def test_try_again_sends_the_last_of_two_quick_moves(lost: Lost) -> None:
    with _held(lost, ["held"]) as kept:
        _move(lost, "Cultivate", "Artifact")
        poll(lost.page, lambda: bool(kept))
        _move(lost, "Cultivate", "Creature")
        _refuse(kept)
        lost.note("Your later move of it was not sent.")
        _agree(lost, "Cultivate", [(1, "Sorcery", "Normal")])
        _again(lost).click()
        _agree(lost, "Cultivate", [(1, "Creature", "Normal")])
        _undo(lost)
        assert (lost.rows("Cultivate")[0]["categories"] or ["Sorcery"])[0] not in ("Artifact", "Creature")


def test_a_second_try_of_two_presses_says_the_count_it_sends(lost: Lost) -> None:
    with _held(lost, ["held", "held"]) as kept:
        _step(lost, "Cultivate", 1)
        poll(lost.page, lambda: bool(kept))
        _step(lost, "Cultivate", 1)
        lost.page.wait_for_timeout(600)
        _refuse(kept)
        lost.note("is back to 1")
        _quiet_saves(lost)
        _again(lost).click()
        lost.note("Saving Cultivate: 3")
        poll(lost.page, lambda: len(kept) == 2)
        kept[1].continue_()
        _agree(lost, "Cultivate", [(3, "Sorcery", "Normal")])


def test_a_mana_value_of_one_of_two_rows_is_saved(two_rows: None, lost: Lost) -> None:
    lost.menu("Cultivate").get_by_role("menuitem", name="Mana value").click()
    lost.page.locator("#mv-input").fill("5")
    lost.page.locator("#mv-input").press("Enter")
    lost.note("Saved.")
    assert "not saved" not in lost.said() and 5 in [r.get("customCmc") for r in lost.rows("Cultivate")]


def test_a_pasted_line_with_no_copies_is_named_and_adds_nothing(lost: Lost) -> None:
    had = lost.count("Swamp")
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("2 Swamp\n0 Island")
    box.locator("button", has_text="Check the list").click()
    expect(box.get_by_text("Copies must be a whole number from 1 to 999: “0 Island”.")).to_be_visible()
    assert box.locator("textarea").input_value() == "2 Swamp\n0 Island"
    assert lost.count("Swamp") == had and lost.sent == []
