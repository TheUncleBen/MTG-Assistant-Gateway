from __future__ import annotations

import re
from typing import Any

import pytest

from .test_scan_kept_lists_browser import _copy, _named
from .test_scan_lost_cards_browser import (  # noqa: F401
    OWNER,
    Scan,
    _empty_binder,
    _in_binder,
    _lose_binder_answers,
    _to_binder,
    pictures,
    scan,
    shared,
)
from .waits import frame, open_page, poll

PRICES = {"usd": "2.00", "usd_foil": "8.00", "usd_etched": "30.00"}
NO_LOCKS = "Object.defineProperty(Navigator.prototype, 'locks', {get: () => undefined});"
KEY = "(k) => Object.keys(localStorage).filter((x) => x.startsWith('mtg-scan-list-v1:'))"


def _clear_note(scan: Scan) -> None:  # noqa: F811
    scan.page.evaluate("() => document.querySelector('#list-msg').replaceChildren()")


def _open_saved(scan: Scan, name: str) -> None:  # noqa: F811
    scan.tab("Sessions")
    scan.page.locator("ul.sessions a", has_text=name).click()
    scan.page.locator("#session-name").wait_for()
    scan.page.wait_for_function("(n) => document.querySelector('#session-name').value === n", arg=name)


def test_a_pasted_export_with_headings_adds_its_cards(scan: Scan) -> None:  # noqa: F811
    scan.paste("Commander\n1 Cultivate\n\n// Lands\nDeck\n5 Fire Icee\nTotal: 2")
    assert scan.listed() == [[1, "Cultivate", "msc", ""]]
    assert scan.pasted() == "5 Fire Icee"
    assert "Added 1 line to the list. 1 needs a decision" in scan.page.locator("#type-result").inner_text()
    assert scan.page.locator("#type-result .result").count() == 1
    scan.page.locator("#type-result button.add").click()
    assert scan.listed()[1][:2] == [5, "Fire // Ice"] and scan.pasted() == ""


def test_pasted_headings_alone_are_said_to_be_headings(scan: Scan) -> None:  # noqa: F811
    scan.tab("Type")
    scan.page.locator("#paste-input").fill("Commander\nSideboard")
    scan.page.get_by_role("button", name="Resolve list").click()
    note = scan.page.locator("#type-result .notice")
    note.wait_for()
    assert note.inner_text() == "These lines are headings, not cards, so nothing was added."
    assert scan.listed() == []


@pytest.fixture
def priced(scan: Scan, monkeypatch: pytest.MonkeyPatch) -> Scan:  # noqa: F811
    for card in scan.scryfall.cards:
        monkeypatch.setitem(card, "prices", PRICES)
    return scan


def _summary(scan: Scan, words: str) -> None:  # noqa: F811
    scan.page.locator("#summary", has_text=words).wait_for(timeout=5_000)


@pytest.mark.parametrize("by", ["opened", "reloaded"])
def test_a_saved_scan_opened_again_shows_its_worth(priced: Scan, by: str) -> None:
    priced.store("Box", "Sol Ring", "c21", 3)
    _open_saved(priced, "Box")
    _summary(priced, "$6.00")
    if by == "reloaded":
        priced.page.evaluate(
            "() => { const k = Object.keys(localStorage).find((x) => x.startsWith('mtg-scan-list-v1:'));"
            " const d = JSON.parse(localStorage[k]); d.items.forEach((i) => { delete i.card.prices; });"
            " localStorage[k] = JSON.stringify(d); }"
        )
        priced.again()
        priced.tab("List")
        _summary(priced, "$6.00")
    said = priced.page.locator("#summary").inner_text()
    assert "saved as Box" in said and "unsaved changes" not in said
    priced.add("Island", "fdn", 1)
    priced.tab("List")
    _summary(priced, "$8.00")


def test_a_worth_that_can_not_be_read_says_so(priced: Scan) -> None:
    priced.page.route(
        "**/scan/api/prices", lambda r: r.fulfill(status=503, json={"ok": False, "error": "unavailable"})
    )
    priced.store("Box", "Sol Ring", "c21", 3)
    _open_saved(priced, "Box")
    _summary(priced, "prices could not be read")


def test_an_etched_row_is_worth_its_etched_price(priced: Scan) -> None:
    priced.add("Cultivate", "tst", 2, finish="etched")
    priced.tab("List")
    _summary(priced, "$60.00")


def _late_suggestions(scan: Scan, names: list[str]) -> list[Any]:  # noqa: F811
    held: list[Any] = []
    scan.page.route("**/scan/api/search*", held.append)
    scan.tab("Type")
    field = scan.page.locator("#type-input")
    field.press_sequentially("Sol Ring", delay=0)
    poll(scan.page, lambda: held)
    return held


@pytest.mark.parametrize("names", [["Sol Ring", "Sol Ringer"], []])
def test_enter_ends_the_search_for_suggestions(scan: Scan, names: list[str]) -> None:  # noqa: F811
    held = _late_suggestions(scan, names)
    scan.page.locator("#type-input").press("Enter")
    scan.page.locator("#typed-card h3", has_text="Sol Ring").wait_for()
    for route in held:
        try:
            route.fulfill(json={"ok": True, "names": names, "complete": True})
        except Exception:
            continue
    frame(scan.page)
    assert scan.page.locator(".suggest-list:visible").count() == 0
    scan.page.locator("#typed-card button.add").click()
    scan.page.locator("#typed-card", has_text="Added 1").wait_for()
    scan.page.wait_for_timeout(400)
    assert scan.page.locator(".suggest-list:visible").count() == 0
    assert scan.page.locator("#type-input").input_value() == ""


def test_enter_before_the_search_starts_ends_it_too(scan: Scan) -> None:  # noqa: F811
    asked: list[str] = []
    scan.page.on("request", lambda r: asked.append(r.url) if "/scan/api/search" in r.url else None)
    scan.tab("Type")
    scan.page.evaluate(
        """() => { const i = document.querySelector('#type-input'); i.focus(); i.value = 'Sol Ring';
        i.dispatchEvent(new Event('input', {bubbles: true}));
        i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true, cancelable: true})); }"""
    )
    scan.page.locator("#typed-card h3", has_text="Sol Ring").wait_for()
    scan.page.wait_for_timeout(400)
    assert asked == [] and scan.page.locator(".suggest-list:visible").count() == 0


@pytest.mark.parametrize("kept", [False, True])
def test_a_second_save_to_binder_adds_nothing_again(scan: Scan, kept: bool) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    if kept:
        scan.page.evaluate("() => window.__scan.addItem({status: 'not_found', name: 'Qwxyz', card: null}, 1)")
        _named(scan, "Box")
        scan.tab("List")
        scan.save()
        _clear_note(scan)
    scan.tab("List")
    assert "Saved 1 card (3 copies)" in _to_binder(scan)
    _clear_note(scan)
    assert "saved to your binder already" in _to_binder(scan)
    assert _in_binder(scan) == 3
    if kept:
        sid = scan.page.evaluate("() => window.__scan.state.sessionId")

        def told() -> bool:
            kept_items = scan.service.get_session(OWNER, sid)["items"]
            return any((i.get("in_binder") or {}).get("n") == 3 for i in kept_items)

        poll(scan.page, told)
        assert "unsaved changes" not in scan.page.locator("#summary").inner_text()
        scan.page.evaluate("() => localStorage.clear()")
        page = scan.page.context.new_page()
        scan.page.close()
        scan.page = scan.open(page)
        _open_saved(scan, "Box")
        assert "saved to your binder already" in _to_binder(scan)
        assert _in_binder(scan) == 3
        _clear_note(scan)
    scan.page.locator("#items input[type=number]").first.fill("5")
    scan.page.locator("#items input[type=number]").first.press("Tab")
    assert "Saved 1 card (2 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 5


def test_cards_taken_out_again_can_be_added_again(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    _to_binder(scan)
    scan.page.locator("#list-msg").get_by_role("button", name="Undo").click()
    scan.page.locator("#list-msg", has_text="Taken out of your binder again").wait_for()
    assert _in_binder(scan) == 0
    _clear_note(scan)
    assert "Saved 1 card (3 copies)" in _to_binder(scan)
    assert _in_binder(scan) == 3


def test_another_printing_of_a_card_in_the_binder_is_added(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 2)
    scan.tab("List")
    _to_binder(scan)
    scan.page.locator("#items .setbtn").first.click()
    scan.page.locator("#picker .tile", has_text="LTC").click()
    scan.page.locator("#picker").wait_for(state="detached")
    _clear_note(scan)
    assert "Saved 1 card (2 copies)" in _to_binder(scan)


def test_a_later_scan_never_takes_over_the_number_of_a_finished_save(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    way = _lose_binder_answers(scan)
    assert "nothing is done twice" in _to_binder(scan)
    scan.save()
    held: list[Any] = []
    scan.page.unroute(re.compile("/collection/api/add"))
    scan.page.route(re.compile("/collection/api/add"), held.append)
    way[0] = "answered"
    _clear_note(scan)
    scan.page.get_by_role("button", name="Save to binder").click()
    poll(scan.page, lambda: held)
    ident = scan.page.evaluate("() => window.__scan.state.sessionId")
    scan.tab("Sessions")
    scan.page.locator("ul.sessions .kebab").click()
    scan.page.get_by_role("menuitem", name="Delete…").click()
    scan.page.locator(".mtgbox").get_by_role("button", name="Delete", exact=True).click()
    scan.page.wait_for_function("(id) => window.__scan.state.sessionId !== id", arg=ident)
    with scan.page.expect_response(re.compile("/collection/api/add")):
        held[0].continue_()
    drafts = (
        "() => Object.entries(localStorage).filter(([k]) => k.startsWith('mtg-scan-list-v1:'))"
        ".map(([, v]) => JSON.parse(v).binder || null)"
    )
    poll(scan.page, lambda: scan.page.evaluate(drafts) == [None])


def test_the_question_about_one_card_and_a_scan_without_a_name_are_whole_sentences(
    scan: Scan,  # noqa: F811
) -> None:
    context = scan.page.context
    second = scan.open(context.new_page())
    scan.add("Sol Ring", "c21", 1)
    scan.add("Island", "fdn", 2, page=second)
    scan.page.close()
    second.close()
    page = scan.page = scan.open(context.new_page())
    page.locator("#other-lists").get_by_role("button", name="Delete it").click()
    assert "Its 1 card is not saved anywhere else." in page.locator(".mtgbox").inner_text()
    page.locator(".mtgbox").get_by_role("button", name="Cancel").click()
    scan.store("Old", "Cultivate", "msc")
    scan.tab("List")
    scan.save()
    page.evaluate("() => { window.__scan.state.sessionName = ''; }")
    scan.add("Island", "fdn", 1)
    scan.tab("Sessions")
    page.locator("ul.sessions a", has_text="Old").click()
    said = page.locator(".mtgbox").inner_text()
    assert "The changes to this scan are not saved." in said and "“”" not in said


@pytest.mark.parametrize("typed", ["5000", "0", "1.5", ""])
def test_a_number_of_copies_that_can_not_be_is_refused(scan: Scan, typed: str) -> None:  # noqa: F811
    scan.add("Sol Ring", "c21", 7)
    scan.tab("List")
    field = scan.page.locator("#items input[type=number]")
    field.fill(typed)
    field.press("Tab")
    scan.page.get_by_text("Copies must be a whole number from 1 to 999.").wait_for()
    assert scan.listed() == [[7, "Sol Ring", "c21", ""]]
    assert field.input_value() == "7"


def test_a_card_whose_set_was_not_found_is_no_exact_match(scan: Scan) -> None:  # noqa: F811
    scan.paste("2 Sol Ring (XYZ)")
    scan.page.locator("#type-result button.add").click()
    scan.tab("List")
    row = scan.page.locator("#items > li")
    assert "Exact match" not in row.inner_text()
    scan.save()
    kept = scan.service.get_session(OWNER, scan.service.list_sessions(OWNER)[0]["id"])
    assert kept["items"][0]["printing_not_found"] is True


def test_without_locks_two_tabs_of_one_list_keep_their_own(scan: Scan) -> None:  # noqa: F811
    context = scan.page.context
    context.add_init_script(NO_LOCKS)
    scan.again()
    scan.add("Sol Ring", "c21", 20)
    copy = _copy(scan)
    assert copy.evaluate("() => navigator.locks === undefined")
    scan.add("Island", "fdn", 5)
    scan.add("Cultivate", "msc", 1, page=copy)
    first = [[20, "Sol Ring", "c21", ""], [5, "Island", "fdn", ""]]
    second = [[20, "Sol Ring", "c21", ""], [1, "Cultivate", "msc", ""]]
    assert (scan.listed(), scan.listed(copy)) == (first, second)
    scan.again()
    open_page(copy, copy.url)
    copy.wait_for_function("() => window.__scan")
    assert (scan.listed(), scan.listed(copy)) == (first, second)


def test_a_tab_whose_list_is_open_elsewhere_starts_empty_and_offers_the_copy(
    scan: Scan,  # noqa: F811
) -> None:
    scan.add("Sol Ring", "c21", 20)
    copy = _copy(scan)
    take = copy.get_by_role("button", name="Copy it here")
    take.wait_for()
    assert scan.listed(copy) == []
    assert copy.get_by_text("This list is open in another tab, so this tab starts an empty one.").count()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]
    take.click()
    assert scan.listed(copy) == [[20, "Sol Ring", "c21", ""]]
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]


def test_a_copied_tab_keeps_its_cards_when_the_first_is_emptied_and_closed(
    scan: Scan,  # noqa: F811
) -> None:
    scan.add("Sol Ring", "c21", 20)
    copy = _copy(scan)
    scan.page.evaluate("() => { window.__scan.state.items.length = 0; window.__scan.setSetLock(''); }")
    key = scan.page.evaluate("() => Object.keys(localStorage).find((x) => x.startsWith('mtg-scan-list-v1:'))")
    scan.page.evaluate("(k) => localStorage.removeItem(k)", key)
    scan.page.close()
    scan.page = copy
    copy.wait_for_timeout(2500)
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]
    scan.again()
    assert scan.listed() == [[20, "Sol Ring", "c21", ""]]


@pytest.mark.parametrize("what", ["Delete", "Rename"])
def test_a_lost_answer_is_not_called_a_failure(scan: Scan, what: str) -> None:  # noqa: F811
    scan.store("Trade", "Cultivate", "msc")
    scan.tab("Sessions")

    def lose(route: Any) -> None:
        if route.request.method in ("DELETE", "PUT"):
            route.fetch()
            route.abort("connectionreset")
        else:
            route.continue_()

    scan.page.route(re.compile("/scan/api/sessions/scan_"), lose)
    scan.page.locator("ul.sessions .kebab").click()
    scan.page.get_by_role("menuitem", name=what, exact=False).first.click()
    box = scan.page.locator(".mtgbox")
    if what == "Rename":
        box.locator("input").fill("Trade 2")
        box.get_by_role("button", name=re.compile("^(Rename|Save)")).click()
        said = box.locator("[role=alert], .notice.error, .err").first
    else:
        box.get_by_role("button", name="Delete", exact=True).click()
        said = scan.page.locator("#panel .notice.error")
    said.wait_for()
    words = said.inner_text()
    assert "not known whether" in words and "Could not" not in words


def test_an_offline_browser_never_says_a_sent_save_was_not_done(scan: Scan) -> None:  # noqa: F811
    _empty_binder(scan)
    scan.add("Sol Ring", "c21", 3)
    scan.tab("List")
    way = _lose_binder_answers(scan)
    scan.page.evaluate("() => Object.defineProperty(navigator, 'onLine', {get: () => false})")
    said = _to_binder(scan)
    assert "not known whether" in said, said
    assert _in_binder(scan) == 3
    way[0] = "answered"
    _clear_note(scan)
    _to_binder(scan)
    assert _in_binder(scan) == 3


def test_the_change_sheet_says_normal(pictures: Scan) -> None:  # noqa: F811
    pictures.page.evaluate(
        """(c) => window.__scan.addPicture({card: c, status: 'picture', quantity: 1, input: {}, picture: {},
        others: [], sameArt: [c], foil: false, note: ''}, false)""",
        pictures.card("Cultivate", "msc"),
    )
    pictures.page.locator("#change-card").click()
    assert pictures.page.locator(".change-sheet .finish button").all_inner_texts() == ["Normal", "Foil"]
