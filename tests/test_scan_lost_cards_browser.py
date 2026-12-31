from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient, summarize

from .fake_scryfall import FakeScryfall
from .test_deck_menu_browser import Server, _chromium, _page
from .waits import open_page, reload_page

OWNER = "user-1"
SESSIONS = re.compile(r"/scan/api/sessions$")
LISTED = """() => window.__scan.state.items.map((i) => [i.quantity, i.name, i.card ? i.card.set : '',
  i.finish === 'etched' ? 'etched' : i.foil === true ? 'foil' : ''])"""


class Scan:
    def __init__(self, server: Server, page: Any, scryfall: FakeScryfall):
        self.server, self.page, self.scryfall = server, page, scryfall
        self.service = server.app.state.gateway.scan

    def card(self, name: str, set_code: str) -> dict[str, Any]:
        return summarize(next(c for c in self.scryfall.cards if (c["name"], c["set"]) == (name, set_code)))

    def open(self, page: Any = None) -> Any:
        page = page or self.page
        open_page(page, f"{self.server.base}/scan")
        page.wait_for_function("() => window.__scan")
        return page

    def again(self) -> None:
        reload_page(self.page)
        self.page.wait_for_function("() => window.__scan")

    def tab(self, name: str) -> None:
        self.page.get_by_role("tab", name=name).click()

    def add(self, name: str, set_code: str, copies: int = 1, page: Any = None, **res: Any) -> None:
        (page or self.page).evaluate(
            "([r, n]) => window.__scan.addItem(r, n)",
            [{"status": "printing", "card": self.card(name, set_code), **res}, copies],
        )

    def listed(self, page: Any = None) -> list[list[Any]]:
        return (page or self.page).evaluate(LISTED)

    def stored(self) -> list[tuple[str, int]]:
        return [(s["name"], s["card_count"]) for s in self.service.list_sessions(OWNER)]

    def store(self, name: str, card: str, set_code: str, copies: int = 1) -> dict[str, Any]:
        item = {"quantity": copies, "name": card, "card": self.card(card, set_code), "status": "printing"}
        return self.service.new_session(OWNER, name, [{**item, "foil": False}], source="browser")

    def save(self) -> str:
        self.page.locator("#save-btn").click()
        return self.said()

    def said(self) -> str:
        note = self.page.locator("#list-msg .notice.ok, #list-msg .notice.error")
        note.wait_for()
        return note.inner_text()

    def paste(self, text: str) -> None:
        self.tab("Type")
        self.page.locator("#paste-input").fill(text)
        self.resolve()

    def resolve(self) -> None:
        with self.page.expect_response(re.compile("/scan/api/resolve")):
            self.page.get_by_role("button", name="Resolve list").click()
        self.page.locator("#type-result .notice", has_text="to the list").wait_for()

    def pasted(self) -> str:
        return self.page.locator("#paste-input").input_value()

    def lose_answers(self, times: int, status: int = 0) -> list[int]:
        left = [times]

        def take(route: Any) -> None:
            if route.request.method != "POST" or not left[0]:
                route.continue_()
                return
            left[0] -= 1
            route.fetch()
            if status:
                route.fulfill(status=status, content_type="text/html", body="<h1>Bad gateway</h1>")
            else:
                route.abort("connectionreset")

        self.page.route(SESSIONS, take)
        return left


@pytest.fixture(scope="module")
def shared(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str, FakeScryfall]]:
    _chromium()
    server = Server(tmp_path_factory.mktemp("scan"))
    scryfall = FakeScryfall()
    etched = next(c for c in scryfall.cards if (c["name"], c["set"]) == ("Cultivate", "msc"))
    ident = "11111111-1111-4111-8111-111111111111"
    scryfall.cards.append(
        {**etched, "id": ident, "set": "tst", "collector_number": "7", "finishes": ["nonfoil", "etched"]}
    )
    server.app.state.gateway.scan.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=scryfall.client()
    )
    server.start()
    yield server, server.sign_in_and_link(), scryfall
    server.stop()


@pytest.fixture
def scan(shared: tuple[Server, str, FakeScryfall]) -> Iterator[Scan]:
    from playwright.sync_api import sync_playwright

    server, sid, scryfall = shared
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        page.set_default_timeout(15_000)
        made = Scan(server, page, scryfall)
        for s in made.service.list_sessions(OWNER):
            made.service.delete_session(OWNER, s["id"])
        made.open()
        yield made
        assert errors == []
        browser.close()


@pytest.mark.parametrize("way", ["link", "menu"])
def test_opening_a_saved_scan_asks_before_it_replaces_an_unsaved_list(scan: Scan, way: str) -> None:
    scan.store("Old scan", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 30)
    scan.tab("Sessions")

    def press() -> None:
        if way == "link":
            scan.page.locator("ul.sessions a").click()
        else:
            scan.page.locator("ul.sessions .kebab").click()
            scan.page.get_by_role("menuitem", name="Open", exact=True).click()

    press()
    box = scan.page.locator(".mtgbox")
    assert "Your list of 30 cards is not saved" in box.inner_text()
    box.get_by_role("button", name="Cancel").click()
    assert scan.listed() == [[30, "Sol Ring", "c21", ""]]
    press()
    box.get_by_role("button", name="Open without saving").click()
    scan.page.locator("#items").wait_for()
    assert scan.listed() == [[1, "Cultivate", "msc", ""]]


def test_opening_a_saved_scan_from_a_saved_list_does_not_ask(scan: Scan) -> None:
    scan.store("Old scan", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    assert scan.save().startswith("Saved as")
    scan.tab("Sessions")
    scan.page.locator("ul.sessions a", has_text="Old scan").click()
    scan.page.locator("#items").wait_for()
    assert scan.listed() == [[1, "Cultivate", "msc", ""]]


FOUND = """(cards) => window.__scan.addPicture({card: cards[0], status: 'picture', quantity: 1, input: {},
  picture: {}, others: [], sameArt: cards, foil: false, note: ''}, false)"""


@pytest.fixture
def pictures(scan: Scan, monkeypatch: pytest.MonkeyPatch) -> Scan:
    monkeypatch.setattr(scan.service, "pictures_ready", lambda: True)
    scan.again()
    scan.tab("Camera")
    return scan


def _found(scan: Scan) -> None:
    scan.page.evaluate(FOUND, [scan.card("Sol Ring", s) for s in ("c21", "ltc", "frc")])


def _to_ltc(scan: Scan) -> None:
    scan.tab("List")
    scan.page.locator("#items .setbtn").first.click()
    scan.page.locator("#picker .tile", has_text="LTC").click()
    scan.page.locator("#picker").wait_for(state="detached")
    scan.tab("Camera")


def test_undo_takes_out_the_scanned_card_after_its_printing_was_changed(pictures: Scan) -> None:
    _found(pictures)
    _to_ltc(pictures)
    assert "LTC 284" in pictures.page.locator("#added-bar").inner_text()
    pictures.page.locator("#undo-card").click()
    assert pictures.listed() == []


def test_undo_takes_one_copy_from_the_row_the_scanned_card_was_joined_with(pictures: Scan) -> None:
    pictures.add("Sol Ring", "ltc", 4, foil=False)
    _found(pictures)
    pictures.tab("List")
    pictures.page.locator("#items .setbtn").last.click()
    pictures.page.locator("#picker .tile", has_text="LTC").click()
    pictures.page.locator("#picker").wait_for(state="detached")
    assert pictures.listed() == [[5, "Sol Ring", "ltc", ""]]
    pictures.tab("Camera")
    pictures.page.locator("#undo-card").click()
    assert pictures.listed() == [[4, "Sol Ring", "ltc", ""]]


def test_change_leaves_one_card_after_its_printing_was_changed_in_the_list(pictures: Scan) -> None:
    _found(pictures)
    _to_ltc(pictures)
    pictures.page.locator("#change-card").click()
    sheet = pictures.page.locator(".change-sheet")
    sheet.locator(".same-art button", has_text="FRC").click()
    sheet.locator("#add-card").click()
    sheet.wait_for(state="detached")
    assert pictures.listed() == [[1, "Sol Ring", "frc", ""]]


def test_undo_of_the_scan_before_leaves_an_opened_scan_alone(pictures: Scan) -> None:
    pictures.store("Box A", "Sol Ring", "c21", 2)
    _found(pictures)
    pictures.tab("Sessions")
    pictures.page.locator("ul.sessions a").click()
    pictures.page.get_by_role("button", name="Open without saving").click()
    pictures.page.locator("#items").wait_for()
    pictures.tab("Camera")
    assert pictures.page.locator("#undo-card").is_hidden()
    assert pictures.page.evaluate("() => window.__scan.undoLastAdd()") is None
    assert pictures.listed() == [[2, "Sol Ring", "c21", ""]]


def test_undo_says_so_when_the_card_is_no_longer_in_the_list(pictures: Scan) -> None:
    _found(pictures)
    said = pictures.page.evaluate(
        "() => { window.__scan.state.items.splice(0, 1); window.__scan.undoLastAdd();"
        " return document.getElementById('cam-status').innerText; }"
    )
    assert said == "Sol Ring is no longer in the list, so nothing was removed."


@pytest.mark.parametrize(
    ("line", "said", "row"),
    [
        ("2 Cultivate (TST) 7 *F*", "has no foil", [2, "Cultivate", "tst", ""]),
        ("2 Sol Ring (LTC) 284 *F*", "only exists in Normal", [2, "Sol Ring", "ltc", ""]),
        ("2 Sol Ring (C21) 999", "C21 999 is no printing of Sol Ring", [2, "Sol Ring", "c21", ""]),
        ("2 Sol Ring (XYZ)", "not in XYZ", [2, "Sol Ring", "frc", ""]),
        ("2 Sol Ring (LTC) 284 *E*", "has no etched finish", [2, "Sol Ring", "ltc", ""]),
    ],
)
def test_a_pasted_finish_or_printing_that_does_not_exist_is_asked_about(
    scan: Scan, line: str, said: str, row: list[Any]
) -> None:
    scan.paste(line)
    assert scan.listed() == []
    assert said in scan.page.locator("#type-result .result").inner_text()
    assert scan.pasted() == line
    scan.page.locator("#type-result button.add").click()
    assert scan.listed() == [row]
    assert scan.pasted() == ""


def test_a_pasted_etched_card_stays_etched(scan: Scan) -> None:
    scan.paste("3 Cultivate (TST) 7 *E*")
    assert scan.listed() == [[3, "Cultivate", "tst", "etched"]]


def test_each_open_line_stays_until_it_is_decided_and_nothing_is_added_twice(scan: Scan) -> None:
    scan.paste("2 Cultivate\n3 Sol Rng\n4 Aesi, Tyrant of Gyre Stralt\n5 Fire Icee")
    assert scan.pasted() == "3 Sol Rng\n4 Aesi, Tyrant of Gyre Stralt\n5 Fire Icee"
    scan.page.locator("#type-result button.add").first.click()
    assert scan.page.locator("#type-result .result").count() == 2
    assert scan.pasted() == "3 Sol Rng\n5 Fire Icee"
    first = [[2, "Cultivate", "msc", ""], [4, "Aesi, Tyrant of Gyre Strait", "dsc", ""]]
    assert scan.listed() == first
    scan.tab("List")
    scan.tab("Type")
    assert scan.pasted() == "3 Sol Rng\n5 Fire Icee"
    scan.resolve()
    assert scan.listed() == first
    scan.page.locator("#type-result button.add").click()
    assert scan.listed() == [*first, [5, "Fire // Ice", "dmr", ""]]
    assert scan.pasted() == "3 Sol Rng"


def test_a_suggestion_keeps_the_copies_of_its_line_and_the_other_lines(scan: Scan) -> None:
    scan.paste("4 Aesi\n5 Fire Icee")
    scan.page.locator("#type-result .chips button", has_text="Aesi, Tyrant of Gyre Strait").first.click()
    scan.page.locator("#type-result h3", has_text="Aesi").wait_for()
    assert scan.page.locator("#type-result input[type=number]").first.input_value() == "4"
    assert scan.page.locator("#type-result .result").count() == 2
    scan.page.locator("#type-result button.add").first.click()
    assert [r[:2] for r in scan.listed()] == [[4, "Aesi, Tyrant of Gyre Strait"]]
    assert scan.pasted() == "5 Fire Icee"


def test_another_printing_of_an_open_line_is_chosen_in_its_place(scan: Scan) -> None:
    scan.paste("2 Sol Ring (XYZ)\n5 Fire Icee")
    scan.page.locator("#type-result button.printings").first.click()
    scan.page.locator("#picker .tile", has_text="LTC").click()
    scan.page.locator("#picker").wait_for(state="detached")
    assert scan.page.locator("#type-result .result").count() == 2
    scan.page.locator("#type-result button.add").first.click()
    assert scan.listed() == [[2, "Sol Ring", "ltc", ""]]


def test_a_line_added_by_hand_against_its_set_and_number_reaches_a_deck(scan: Scan) -> None:
    scan.paste("2 Sol Ring (MSC) 172")
    assert "different card" in scan.page.locator("#type-result .result").inner_text()
    scan.page.locator("#type-result button.add").click()
    scan.tab("List")
    assert scan.save().startswith("Saved as")
    kept = scan.service.get_session(OWNER, scan.service.list_sessions(OWNER)[0]["id"])
    assert [(c["card_name"], c["quantity"]) for c in kept["changes"]] == [("Sol Ring", 2)]


def test_a_typed_card_is_added_in_the_finish_it_shows(scan: Scan) -> None:
    for card in scan.scryfall.cards:
        if (card["name"], card["set"]) == ("Cultivate", "msc"):
            assert set(card["finishes"]) == {"nonfoil", "foil"}
    scan.page.evaluate("() => window.__scan.setFoilDefault(true)")
    scan.tab("Type")
    scan.page.locator("#type-input").fill("Cultivate")
    scan.page.locator("#type-input").press("Enter")
    shown = scan.page.locator("#type-result .printing").inner_text()
    scan.page.locator("#type-result button.add").click()
    assert "Foil" in shown and scan.listed()[0][3] == "foil"


@pytest.mark.parametrize("status", [0, 502])
def test_a_save_whose_answer_was_lost_is_stored_once(scan: Scan, status: int) -> None:
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    scan.page.locator("#session-name").fill("Trade pile")
    scan.lose_answers(3, status)
    assert "nothing is done twice" in scan.save()
    assert scan.stored() == [("Trade pile", 3)]
    scan.again()
    scan.add("Cultivate", "msc", 2)
    scan.tab("List")
    assert scan.save().startswith("Saved as Trade pile")
    assert scan.stored() == [("Trade pile", 5)]


def test_a_lost_answer_is_asked_for_again_without_a_press(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    left = scan.lose_answers(1)
    assert scan.save().startswith("Saved as")
    assert left == [0] and [n for _, n in scan.stored()] == [3]


@pytest.mark.parametrize("changed", [True, False])
@pytest.mark.parametrize("press", ["Save scan", "New deck from these cards"])
def test_a_scan_deleted_elsewhere_is_stored_again(scan: Scan, changed: bool, press: str) -> None:
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    assert scan.save().startswith("Saved as")
    scan.service.delete_session(OWNER, scan.service.list_sessions(OWNER)[0]["id"])
    if changed:
        scan.add("Cultivate", "msc", 2)
    scan.tab("List")
    scan.page.get_by_role("button", name=press).click()
    if press == "Save scan":
        assert scan.said().startswith("Saved as")
    else:
        scan.page.wait_for_url(re.compile("/decks/new"))
    assert [n for _, n in scan.stored()] == [5 if changed else 3]


@pytest.mark.parametrize("copies", ["-3", "0", "", "5000", "1.5"])
def test_wrong_copies_are_refused_and_nothing_is_added(scan: Scan, copies: str) -> None:
    scan.tab("Type")
    scan.page.locator("#type-input").fill("Cultivate")
    scan.page.locator("#type-input").press("Enter")
    field = scan.page.locator("#type-result input[type=number]")
    field.fill(copies)
    scan.page.locator("#type-result button.add").click()
    assert "Copies must be a whole number from 1 to 999." in scan.page.locator("#type-result").inner_text()
    assert scan.listed() == []
    field.fill("12")
    scan.page.locator("#type-result button.add").click()
    assert scan.listed() == [[12, "Cultivate", "msc", ""]]


def test_copies_over_999_of_one_card_are_all_kept(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 600)
    scan.add("Sol Ring", "c21", 600)
    assert sum(r[0] for r in scan.listed()) == 1200
    scan.tab("List")
    assert scan.save().startswith("Saved as")
    assert [n for _, n in scan.stored()] == [1200]


def _to_binder(scan: Scan) -> str:
    scan.page.get_by_role("button", name="Save to binder").click()
    return scan.said()


def test_a_scan_with_open_cards_is_kept_after_save_to_binder(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 2)
    scan.page.evaluate("() => window.__scan.addItem({status: 'not_found', name: 'Qwxyz', card: null}, 1)")
    scan.tab("List")
    scan.page.locator("#session-name").fill("Trade pile")
    scan.save()
    said = _to_binder(scan)
    assert "left out" in said and "The saved scan was kept." in said
    assert scan.stored() == [("Trade pile", 3)]
    assert "saved as Trade pile" in scan.page.locator("#summary").inner_text()


def test_undo_of_save_to_binder_brings_the_saved_scan_back(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 2)
    scan.tab("List")
    scan.page.locator("#session-name").fill("Trade pile")
    scan.save()
    before = scan.service.list_sessions(OWNER)[0]["id"]
    _to_binder(scan)
    assert scan.stored() == []
    assert "not saved yet" in scan.page.locator("#summary").inner_text()
    scan.page.locator("#list-msg").get_by_role("button", name="Undo").click()
    scan.page.locator("#list-msg", has_text="The saved scan is back too.").wait_for()
    assert scan.stored() == [("Trade pile", 2)]
    assert scan.service.list_sessions(OWNER)[0]["id"] == before
    summary = scan.page.locator("#summary").inner_text()
    assert "saved as Trade pile" in summary and "unsaved" not in summary
    scan.add("Cultivate", "msc", 1)
    scan.tab("List")
    scan.save()
    assert scan.stored() == [("Trade pile", 3)]


def test_two_tabs_keep_their_own_lists(scan: Scan) -> None:
    other = scan.open(scan.page.context.new_page())
    scan.add("Sol Ring", "c21", 20)
    scan.add("Island", "fdn", 1, page=other)
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]
    reload_page(other)
    other.wait_for_function("() => window.__scan")
    assert scan.listed(other) == [[1, "Island", "fdn", ""]]
    assert scan.page.locator("#other-lists").count() == other.locator("#other-lists").count() == 0


def test_the_lists_of_closed_tabs_come_back(scan: Scan) -> None:
    context = scan.page.context
    second = scan.open(context.new_page())
    scan.add("Sol Ring", "c21", 20)
    scan.page.wait_for_timeout(20)
    scan.add("Island", "fdn", 1, page=second)
    for page in (scan.page, second):
        page.close()
    page = scan.page = scan.open(context.new_page())
    assert scan.listed() == [[1, "Island", "fdn", ""]]
    offer = page.locator("#other-lists")
    offer.wait_for()
    assert "20 cards" in offer.inner_text()
    offer.get_by_role("button", name="Open it").click()
    page.wait_for_function("() => window.__scan.state.items[0].quantity === 20")
    page.locator("#other-lists", has_text="1 card").wait_for()
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]
    offer.get_by_role("button", name="Delete it").click()
    page.locator(".mtgbox").get_by_role("button", name="Delete", exact=True).click()
    offer.wait_for(state="detached")
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]


def test_a_duplicated_tab_gets_a_list_of_its_own(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 20)
    held = scan.page.evaluate(
        "() => Object.entries(sessionStorage).filter(([k]) => k.startsWith('mtg-scan-tab'))"
    )
    copy = scan.page.context.new_page()
    copy.add_init_script(
        f"for (const [k, v] of {held!r}) if (!sessionStorage[k]) sessionStorage.setItem(k, v);"
    )
    scan.open(copy)
    scan.add("Island", "fdn", 1, page=copy)
    copy.wait_for_function(
        "(was) => !Object.entries(sessionStorage).some(([k, v]) => was.some(([a, b]) => a === k && b === v))",
        arg=held,
    )
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]
    reload_page(copy)
    copy.wait_for_function("() => window.__scan")
    assert scan.listed(copy) == [[20, "Sol Ring", "c21", ""], [1, "Island", "fdn", ""]]


def test_the_list_of_the_version_before_is_taken_over(scan: Scan) -> None:
    context, base = (
        scan.page.context,
        scan.page.evaluate(
            "() => 'mtg-scan-draft-v1:' + JSON.parse(document.querySelector('#scan-config').text).draft"
        ),
    )
    item = {"quantity": 7, "name": "Sol Ring", "card": scan.card("Sol Ring", "c21"), "status": "printing"}
    old = {"items": [item], "sessionId": None, "sessionName": "Old", "dirty": True, "setLock": "cmr"}
    scan.page.evaluate(
        "([k, v]) => { localStorage.clear(); localStorage.setItem(k, JSON.stringify(v)); }", [base, old]
    )
    page = scan.page = scan.open(context.new_page())
    assert scan.listed() == [[7, "Sol Ring", "c21", ""]]
    assert page.evaluate("() => window.__scan.getSetLock()") == "cmr"
    scan.again()
    assert scan.listed() == [[7, "Sol Ring", "c21", ""]]


def test_an_ended_sign_in_keeps_the_unsaved_list(scan: Scan) -> None:
    scan.add("Sol Ring", "c21", 20)
    scan.tab("List")
    scan.page.route(
        SESSIONS,
        lambda route: route.fulfill(
            status=401, json={"ok": False, "error": "unauthenticated", "login": "/scan"}
        ),
    )
    with scan.page.expect_navigation():
        scan.page.locator("#save-btn").click()
    scan.page.wait_for_function("() => window.__scan")
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]


def test_the_copied_decklist_names_the_finish(scan: Scan) -> None:
    scan.page.evaluate(
        """() => Object.defineProperty(navigator, 'clipboard',
             {value: {writeText: async (t) => { window.copied = t; }}})"""
    )
    scan.add("Cultivate", "msc", 2, foil=True)
    scan.add("Cultivate", "tst", 1, finish="etched")
    scan.tab("List")
    scan.page.get_by_role("button", name="Copy deck list").click()
    scan.page.wait_for_function("() => window.copied")
    assert scan.page.evaluate("() => window.copied") == "2 Cultivate (MSC) 172 *F*\n1 Cultivate (TST) 7 *E*"


def _pick_tst(scan: Scan, foil: str) -> None:
    switch = scan.page.locator("#picker .sheet-tools .ui-chip")
    scan.page.locator("#picker .tile").first.wait_for()
    assert switch.get_attribute("aria-pressed") == "true"
    for _ in range({"left on": 0, "off": 1, "off and on": 2}[foil]):
        switch.click()
    scan.page.locator("#picker .tile", has_text="TST").click()
    scan.page.locator("#picker").wait_for(state="detached")


@pytest.mark.parametrize(("foil", "stored"), [("left on", "etched"), ("off", ""), ("off and on", "etched")])
def test_the_picker_of_a_list_row_stores_the_finish_that_was_chosen(
    scan: Scan, foil: str, stored: str
) -> None:
    scan.paste("2 Cultivate (TST) 7 *E*")
    scan.tab("List")
    assert scan.listed() == [[2, "Cultivate", "tst", "etched"]]
    scan.page.locator("#items .setbtn").click()
    _pick_tst(scan, foil)
    assert scan.listed() == [[2, "Cultivate", "tst", stored]]


@pytest.mark.parametrize(("foil", "shown", "stored"), [("left on", "Foil", "etched"), ("off", "Normal", "")])
def test_change_stores_the_finish_it_shows(pictures: Scan, foil: str, shown: str, stored: str) -> None:
    page = pictures.page
    page.evaluate(
        """(c) => window.__scan.addPicture({card: c, status: 'picture', quantity: 1, input: {}, picture: {},
        others: [], sameArt: [c], foil: true, note: ''}, false)""",
        pictures.card("Cultivate", "tst"),
    )
    page.locator("#change-card").click()
    page.locator(".change-sheet .printings").click()
    _pick_tst(pictures, foil)
    assert page.locator(".change-sheet .finish [aria-pressed=true]").inner_text() == shown
    page.locator(".change-sheet #add-card").click()
    page.locator(".change-sheet").wait_for(state="detached")
    assert pictures.listed() == [[1, "Cultivate", "tst", stored]]


def test_an_etched_card_changed_to_a_printing_made_in_foil_becomes_foil(scan: Scan) -> None:
    scan.paste("2 Cultivate (TST) 7 *E*")
    scan.tab("List")
    scan.page.locator("#items .setbtn").click()
    scan.page.locator("#picker .tile", has_text="MSC").first.click()
    scan.page.locator("#picker").wait_for(state="detached")
    assert scan.listed() == [[2, "Cultivate", "msc", "foil"]]


@pytest.fixture
def two_at_most(monkeypatch: pytest.MonkeyPatch) -> None:
    from mtg_gateway.scan import service, store

    monkeypatch.setattr(store, "MAX_SESSIONS_PER_USER", 2)
    monkeypatch.setattr(service, "MAX_SESSIONS_PER_USER", 2)


def test_a_scan_past_the_most_is_refused_and_the_list_stays(scan: Scan, two_at_most: None) -> None:
    scan.store("Oldest", "Cultivate", "msc")
    scan.store("Older", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    said = scan.save()
    assert "You have 2 saved scans, the most this gateway keeps" in said, said
    assert "Delete one under Sessions" in said, said
    assert sorted(scan.stored()) == [("Older", 1), ("Oldest", 1)]
    assert scan.listed() == [[3, "Sol Ring", "c21", ""]]
    scan.again()
    assert scan.listed() == [[3, "Sol Ring", "c21", ""]]
    scan.service.delete_session(OWNER, scan.service.find_session(OWNER, "Older")["id"])
    scan.tab("List")
    assert "Saved as" in scan.save()
    assert ("Oldest", 1) in scan.stored() and len(scan.stored()) == 2
    scan.add("Sol Ring", "c21", 1)
    assert "Saved as" in scan.save()
    assert sorted(n for _name, n in scan.stored()) == [1, 4]


def test_undo_that_cannot_bring_the_scan_back_keeps_the_list_as_not_saved(
    scan: Scan, two_at_most: None
) -> None:
    scan.store("Oldest", "Cultivate", "msc")
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    scan.save()
    scan.page.get_by_role("button", name="Save to binder").click()
    undo = scan.page.locator("#list-msg").get_by_role("button", name="Undo")
    undo.wait_for()
    scan.store("Meanwhile", "Cultivate", "msc")
    undo.click()
    scan.page.locator(
        "#list-msg", has_text="the saved scan is not back yet: You have 2 saved scans"
    ).wait_for()
    assert sorted(scan.stored()) == [("Meanwhile", 1), ("Oldest", 1)]
    assert scan.page.evaluate("() => window.__scan.state.dirty") is True
    scan.service.delete_session(OWNER, scan.service.find_session(OWNER, "Meanwhile")["id"])
    undo.click()
    scan.page.locator("#list-msg", has_text="The saved scan is back too").wait_for()
    assert sorted(n for _name, n in scan.stored()) == [1, 3]


def test_sessions_lists_every_saved_scan(scan: Scan) -> None:
    for n in range(60):
        scan.store(f"Scan {n}", "Cultivate", "msc")
    scan.tab("Sessions")
    scan.page.locator("ul.sessions > li").nth(59).wait_for()
    assert scan.page.locator("ul.sessions > li").count() == 60


def _lose_binder_answers(scan: Scan) -> list[str]:
    way = ["lost"]

    def take(route: Any) -> None:
        if way[0] == "lost":
            route.fetch()
            route.abort("connectionreset")
        elif way[0] == "never arrived":
            route.abort("connectionreset")
        elif way[0] == "signed out":
            route.fulfill(status=401, json={"ok": False, "error": "unauthenticated", "login": "/scan"})
        else:
            route.continue_()

    scan.page.route(re.compile("/collection/api/add"), take)
    return way


def _in_binder(scan: Scan) -> int:
    return sum(r["quantity"] for rows in scan.server.ark.collections.values() for r in rows.values())


def _empty_binder(scan: Scan) -> None:
    for rows in scan.server.ark.collections.values():
        rows.clear()


@pytest.mark.parametrize(
    "between",
    [
        "offline",
        "signed out",
        "reload",
        "scan saved, then reopened",
        "scan reopened after a reload",
        "closed",
    ],
)
def test_save_to_binder_after_a_lost_answer_is_not_doubled(scan: Scan, between: str) -> None:
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    way = _lose_binder_answers(scan)
    assert "nothing is done twice" in _to_binder(scan)
    assert _in_binder(scan) == 3
    if between == "offline":
        scan.page.context.set_offline(True)
        scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")
        assert "nothing is done twice" in _to_binder(scan)
        scan.page.context.set_offline(False)
    elif between == "signed out":
        way[0] = "signed out"
        scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")
        assert "nothing is done twice" in _to_binder(scan)
        scan.again()
        scan.tab("List")
        with scan.page.expect_navigation():
            scan.page.get_by_role("button", name="Save to binder").click()
        scan.page.wait_for_function("() => window.__scan")
        scan.tab("List")
    elif between == "reload":
        scan.again()
        scan.tab("List")
    elif between == "closed":
        page = scan.page.context.new_page()
        scan.page.close()
        scan.page = page
        scan.open()
        scan.page.locator("#list-badge", has_text="3").wait_for()
        scan.tab("List")
    else:
        assert "Saved as" in scan.save()
        other = scan.store("Other", "Cultivate", "msc")
        if "reload" in between:
            scan.again()
        for name in (other["name"], next(n for n, _ in scan.stored() if n != "Other")):
            scan.tab("Sessions")
            scan.page.locator("ul.sessions a", has_text=name).click()
            scan.page.locator("#session-name").wait_for()
            scan.page.wait_for_function(
                "(n) => document.querySelector('#session-name').value === n", arg=name
            )
    way[0] = "answered"
    scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")
    assert "Saved 1 card (3 copies) to your binder" in _to_binder(scan)
    assert _in_binder(scan) == 3
    scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")
    assert "saved to your binder already" in _to_binder(scan)
    assert _in_binder(scan) == 3
    scan.add("Sol Ring", "c21", 2)
    scan.tab("List")
    assert "Saved 1 card (2 copies) to your binder" in _to_binder(scan)
    assert _in_binder(scan) == 5


def test_after_a_lost_answer_and_a_reload_a_changed_list_is_not_sent_without_a_look(scan: Scan) -> None:
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    way = _lose_binder_answers(scan)
    _to_binder(scan)
    scan.again()
    way[0] = "answered"
    scan.add("Cultivate", "msc", 1)
    scan.tab("List")
    assert "The list has changed since a save whose answer was lost" in _to_binder(scan)
    assert _in_binder(scan) == 3


def test_after_a_lost_answer_older_than_the_gateways_memory_it_asks_for_a_look(scan: Scan) -> None:
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    way = _lose_binder_answers(scan)
    way[0] = "never arrived"
    _to_binder(scan)
    scan.page.evaluate(
        """() => {
          const key = Object.keys(localStorage).find((k) => k.startsWith('mtg-scan-list-v1:'));
          const kept = JSON.parse(localStorage.getItem(key));
          kept.binder.at -= 864e5;
          localStorage.setItem(key, JSON.stringify(kept));
        }"""
    )
    scan.again()
    way[0] = "answered"
    scan.tab("List")
    assert "Look at your binder before you send it again" in _to_binder(scan)
    assert _in_binder(scan) == 0
    scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")
    assert "Saved 1 card (3 copies) to your binder" in _to_binder(scan)
    assert _in_binder(scan) == 3
