from __future__ import annotations

import re
from typing import Any

import pytest

from .test_deck_category_as_picked_browser import _open
from .test_deck_saves_as_sent_browser import MENTOR, NAME, both_finishes
from .test_fixall_g2_points_browser import BIG_TEXT, GAP, _category_menu
from .test_fixall_g2_saves_after_check_browser import _doubt, _offline, _online, _pasted_unseen
from .test_fixall_g2_saves_browser import CustomNet, Net, _fresh
from .test_lost_answers_browser import (
    EDIT,
    Lost,
    _customs,
    _finish,
    _move,
    _quiet_saves,
    _step,
    _undo,
    lost,
    two_rows,
)
from .waits import expect, frame, open_page, poll, still

pytest.importorskip("playwright")

__all__ = ["both_finishes", "lost", "two_rows"]

ENDS = ["asked, no answer", "no connection"]


def _presses(lost: Lost, name: str, times: int, way: int = 1) -> None:
    lost.menu(name).locator(".qtyrow .step").nth(way).evaluate(
        "(b, n) => { for (let i = 0; i < n; i++) b.click(); }", times
    )
    lost.page.keyboard.press("Escape")
    _quiet_saves(lost)


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize("saved", ["lose", "drop"])
@pytest.mark.parametrize("times", [1, 2])
def test_a_count_of_a_custom_card_set_elsewhere_is_never_overwritten(
    lost: Lost, end: str, saved: str, times: int
) -> None:
    _doubt(lost, end)
    CustomNet(lost, [saved])
    _step(lost, MENTOR, 1)
    lost.note("not known whether")
    _quiet_saves(lost)
    _online(lost)
    _customs(lost)[0]["quantity"] = 5
    _presses(lost, MENTOR, times)
    lost.note("somewhere else")
    assert _customs(lost)[0]["quantity"] == 5


def test_minus_on_a_custom_card_set_elsewhere_changes_nothing(lost: Lost) -> None:
    _customs(lost)[0]["quantity"] = 4
    _fresh(lost)
    _offline(lost, True)
    CustomNet(lost, ["drop"])
    _step(lost, MENTOR, -1)
    lost.note("not known whether")
    _offline(lost, False)
    _customs(lost)[0]["quantity"] = 9
    _presses(lost, MENTOR, 1, 0)
    assert _customs(lost)[0]["quantity"] == 9


@pytest.mark.parametrize("name", [NAME, MENTOR])
@pytest.mark.parametrize("then", ["plus", "remove"])
def test_the_same_count_set_by_someone_else_is_not_taken_for_ones_own(
    lost: Lost, name: str, then: str
) -> None:
    custom = name == MENTOR
    _offline(lost, True)
    (CustomNet if custom else Net)(lost, ["drop"])
    _step(lost, name, 1)
    lost.note("not known whether")
    _offline(lost, False)
    row = (_customs(lost) if custom else lost.rows(name))[0]
    row["quantity"] = 2
    if then == "plus":
        _presses(lost, name, 2)
    else:
        lost.remove(name)
    lost.note("somewhere else")
    _quiet_saves(lost)
    assert (_customs(lost) if custom else lost.rows(name))[0]["quantity"] == 2


@pytest.mark.parametrize("name", [NAME, MENTOR])
@pytest.mark.parametrize("then", ["plus", "remove"])
def test_two_unknown_ends_in_a_row_still_know_their_own_copy(lost: Lost, name: str, then: str) -> None:
    custom = name == MENTOR
    _offline(lost, True)
    (CustomNet if custom else Net)(lost, ["lose", "lose"])
    _step(lost, name, 1)
    lost.note("not known whether")
    _quiet_saves(lost)
    _presses(lost, name, 2)
    _offline(lost, False)
    if then == "plus":
        want = [int(lost.card(name).get_attribute("data-qty") or 0) + 2]
        _presses(lost, name, 2)
    else:
        lost.remove(name)
        want = []
    poll(
        lost.page,
        lambda: [r["quantity"] for r in (_customs(lost) if custom else lost.rows(name))] == want,
    )
    _quiet_saves(lost)
    assert "somewhere else" not in lost.said()


@pytest.mark.parametrize("how", ["printing", "maybeboard"])
def test_undo_of_a_list_says_which_card_stayed(lost: Lost, how: str) -> None:
    _pasted_unseen(lost, f"2 {NAME}\n2 Sol Ring *F*")
    row = lost.rows(NAME)[0]
    if how == "printing":
        row["id"] += 9000
        row["card"] = {**row["card"], "collectorNumber": "999"}
    else:
        row["categories"] = ["Maybeboard"]
    _undo(lost)
    lost.note("Undone")
    _quiet_saves(lost)
    assert (f"2 {NAME} stayed: changed somewhere else since." in lost.said().replace("\u00a0", " ")) == (
        lost.count(NAME) == 2
    )
    assert not [r for r in lost.rows("Sol Ring") if r["modifier"] == "Foil"]


def _scan(lost: Lost) -> Any:
    change = {"card_name": NAME, "action": "add", "quantity": 2}
    line = {"card": {"name": NAME, "type_line": "Sorcery"}, "status": "matched"}
    page = lost.page
    page.route(
        re.compile(r"/scan/api/sessions$"),
        lambda r: r.fulfill(json={"ok": True, "sessions": [{"id": "s1", "name": "Pile", "card_count": 2}]}),
    )
    page.route(
        re.compile(r"/scan/api/sessions/s1$"),
        lambda r: r.fulfill(json={"ok": True, "changes": [change], "items": [line]}),
    )
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Add from a scan").click()
    return page.locator(".mtgbox:visible button.primary", has_text="Add ")


def test_a_scan_of_unknown_end_does_not_say_the_cards_were_not_added(lost: Lost) -> None:
    add = _scan(lost)
    _offline(lost, True)
    Net(lost, ["lose"])
    add.click()
    lost.note("it is not known whether it was saved")
    assert lost.count(NAME) == 3
    assert "added." not in lost.said()
    assert "Try again never saves it twice" in lost.said()


def test_the_last_words_of_a_save_are_said_after_a_quick_next_change(lost: Lost) -> None:
    done: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        route.fulfill(
            status=answer.status,
            json={**answer.json(), "stale": True, "warnings": ["The deck is over its limit."]},
        )

    lost.page.route(EDIT, take)
    lost.add("Swamp")
    lost.note("Refreshing")
    _move(lost, NAME, "Artifact")
    lost.note("The deck is over its limit.")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])


def test_a_stopped_try_again_says_its_sentence_once(lost: Lost) -> None:
    _offline(lost, True)
    Net(lost, ["lose"])
    _step(lost, NAME, 1)
    lost.note("Try again never saves it twice")
    _offline(lost, False)
    _quiet_saves(lost)
    _finish(lost, NAME, "Foil")
    poll(lost.page, lambda: lost.rows(NAME)[0]["modifier"] == "Foil")
    _quiet_saves(lost)
    lost.page.route(
        EDIT,
        lambda r: r.abort("connectionreset") if '"refresh"' in (r.request.post_data or "") else r.fallback(),
    )
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note("not sent again: its count has changed since.")
    assert lost.said().count("Change to") == 1
    assert lost.count(NAME) == 2


def test_the_way_to_the_templates_looks_the_same_in_both_lock_boxes(lost: Lost) -> None:
    page, look = lost.page, "(n) => [n.className, getComputedStyle(n).backgroundColor]"
    open_page(page, f"{lost.server.base}/decks/42/lock?card={NAME}", idle=False)
    make = page.locator("[data-lock-make]")
    expect(make).to_be_visible()
    by_address = make.evaluate(look)
    said = page.locator(".ui-box:visible .body").inner_text()
    assert "Left out" not in said, said
    _fresh(lost)
    lost.menu(NAME).get_by_role("menuitem", name="Lock").first.click()
    expect(make).to_be_visible()
    page.mouse.move(1, 1)
    still(page)
    assert make.evaluate(look) == by_address


@pytest.mark.parametrize("root", [14, 16, 28])
def test_the_gap_over_the_buttons_grows_with_the_text(lost: Lost, root: int) -> None:
    lost.page.add_init_script(BIG_TEXT.replace("28px", f"{root}px"))
    _open(lost, Sol_Ring=["Artifact"])
    gaps = []
    for box in ("Rename", "Add category"):
        _category_menu(lost, "Artifact", box)
        lost.page.locator("#catname").wait_for()
        gaps.append(lost.page.evaluate(GAP))
        lost.page.keyboard.press("Escape")
        expect(lost.page.locator("#catname")).to_have_count(0)
    assert abs(gaps[0] - gaps[1]) <= 2, gaps


def test_the_heading_without_a_price_says_so_after_a_change(lost: Lost) -> None:
    lost.rows(NAME)[0]["categories"] = ["Maybeboard"]
    _fresh(lost)
    lost.card(NAME).evaluate("(n) => n.removeAttribute('data-price')")
    _step(lost, NAME, 1)
    lost.note("Saved")
    _quiet_saves(lost)
    head = lost.page.locator(".stack[data-group='Maybeboard'] .stackhead .meta")
    assert head.inner_text().replace("\u00a0", " ").endswith("not priced")


def test_the_priced_tile_keeps_its_two_numbers_after_a_change(lost: Lost) -> None:
    tile = lost.page.locator(".stats .tiles .tile").nth(3).locator("b")
    tile.evaluate("(n) => { n.textContent = '1 of 2'; }")
    lost.add("Swamp")
    lost.note("Added Swamp")
    _quiet_saves(lost)
    said = re.fullmatch(r"(\d+) of (\d+)", tile.text_content() or "")
    assert said and int(said[2]) == len(
        {
            r["card"]["oracleCard"]["name"]
            for r in lost.server.ark.decks[42]["cards"]
            if not {"Maybeboard", "Sideboard"} & set(r["categories"] or [])
        }
    )


def test_an_unknown_mana_value_has_a_dash_in_the_table(lost: Lost) -> None:
    open_page(lost.page, f"{lost.server.base}/decks/42?view=table", idle=False)
    cell = lost.card(NAME).locator(".mv")
    lost.card(NAME).evaluate("(n) => n.removeAttribute('data-cmc')")
    lost.menu(NAME).get_by_role("menuitem", name="Mana value").click()
    lost.page.locator("#mv-input").fill("3")
    lost.page.locator("#mv-input").press("Enter")
    expect(cell).to_have_text("3")
    _quiet_saves(lost)
    _undo(lost)
    expect(cell.get_by_role("img", name="Not known")).to_have_text("\u2013")


def test_a_type_line_in_an_empty_picture_place_keeps_its_dash_with_the_next_word(lost: Lost) -> None:
    for row in lost.server.ark.decks[42]["cards"]:
        row["card"]["oracleCard"].update(types=["Creature"], subTypes=["Elf"], superTypes=[])
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42/goldfish", idle=False)
    types = lost.page.locator("#gf-hand .gf-card .ph .ty")
    types.first.wait_for()
    assert set(types.all_text_contents()) == {"Creature \u2014\u00a0Elf"}


@pytest.mark.parametrize("name", ["", "x" * 40])
def test_the_counter_of_a_new_package_shares_the_line_of_the_error(lost: Lost, name: str) -> None:
    page = lost.page
    open_page(page, f"{lost.server.base}/decks/new-package", idle=False)
    field = page.locator("#np-name")
    field.fill(name)
    count = page.locator("#np-name-c")
    before = count.evaluate("(n) => n.getBoundingClientRect().top")
    if not name:
        page.locator("[form=npf][type=submit]").click()
        err = page.locator(".field-err:visible")
        if err.count():
            middle = "(n) => { const b = n.getBoundingClientRect(); return b.top + b.height / 2; }"
            assert abs(err.evaluate(middle) - count.evaluate(middle)) <= 6
    assert abs(count.evaluate("(n) => n.getBoundingClientRect().top") - before) <= 6


@pytest.mark.parametrize("root", [16, 32])
@pytest.mark.parametrize("keyword", [False, True])
def test_the_two_fields_of_a_new_package_stand_level(lost: Lost, root: int, keyword: bool) -> None:
    page = lost.page
    page.add_init_script(BIG_TEXT.replace("28px", f"{root}px"))
    open_page(page, f"{lost.server.base}/decks/new-package", idle=False)
    if keyword:
        page.locator("#np-name").fill("Fetches")
        page.locator("[form=npf][type=submit]").click()
    still(page)
    boxes = [page.locator(s).bounding_box() for s in ("#np-name", "#np-kw")]
    assert boxes[0] and boxes[1]
    assert abs(boxes[0]["y"] - boxes[1]["y"]) <= 1 and abs(boxes[0]["height"] - boxes[1]["height"]) <= 1, (
        boxes
    )


def _again(row: dict[str, Any]) -> None:
    row["id"] += 9000
    row["card"] = {**row["card"], "collectorNumber": "999"}


def _words(lost: Lost) -> str:
    return lost.said().replace("\u00a0", " ")


def test_undo_of_a_list_on_a_filtered_page_goes_on_past_a_changed_card(lost: Lost) -> None:
    kept = {r["id"] for r in lost.rows("Sol Ring")}
    _pasted_unseen(lost, f"2 Sol Ring *F*\n2 {NAME}", "&q=Forest")
    _again(next(r for r in lost.rows("Sol Ring") if r["id"] not in kept))
    _undo(lost)
    lost.note("Undone")
    _quiet_saves(lost)
    assert lost.count(NAME) == 0
    assert "2 Sol Ring stayed: changed somewhere else since." in _words(lost)


@pytest.mark.parametrize(("lines", "stays"), [((1, 1), (1,)), ((1, 3), (1, 4))])
def test_undo_of_two_lines_of_one_card_says_what_stayed(
    both_finishes: Lost, lines: tuple[int, int], stays: tuple[int, ...]
) -> None:
    lost = both_finishes
    _pasted_unseen(lost, f"{lines[0]} {NAME}\n{lines[1]} {NAME} *F*\n2 Sol Ring *F*")
    _again(lost.rows(NAME)[0])
    _undo(lost)
    lost.note("Undone")
    _quiet_saves(lost)
    left = lost.count(NAME)
    assert left in stays
    assert f"{left} {NAME} stayed: changed somewhere else since." in _words(lost)
    assert not [r for r in lost.rows("Sol Ring") if r["modifier"] == "Foil"]


def test_undo_says_which_copies_stay_in_a_row_they_were_joined_to(lost: Lost) -> None:
    old = lost.rows("Sol Ring")[0]
    old["quantity"] = 3
    _pasted_unseen(lost, f"2 Sol Ring *F*\n2 {NAME}")
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r["modifier"] != "Foil"]
    old["quantity"] = 5
    _undo(lost)
    lost.note("Undone")
    _quiet_saves(lost)
    assert lost.count(NAME) == 0 and lost.rows("Sol Ring")[0]["quantity"] == 5
    assert "2 Sol Ring stayed: changed somewhere else since." in _words(lost)


def test_no_redo_after_a_card_stayed(lost: Lost) -> None:
    _pasted_unseen(lost, f"2 {NAME}\n2 Sol Ring *F*")
    _again(lost.rows(NAME)[0])
    _undo(lost)
    lost.note("stayed: changed somewhere else since.")
    _quiet_saves(lost)
    assert not lost.page.locator(".histtools button", has_text="Redo").is_visible()
    assert not lost.page.locator(".deck-toast button", has_text="Redo").count()


WARNED = "The deck is over its limit."


def _warned_add(lost: Lost, every: bool = False, unread: bool = False) -> tuple[list[bool], list[Any]]:
    done: list[bool] = []
    failed: list[bool] = []
    held: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            if unread and done and len(failed) < 4:
                failed.append(True)
                route.fulfill(status=502, json={"ok": False, "error": "archidekt", "message": "Resting."})
            else:
                route.continue_()
            return
        if done and unread:
            held.append(route)
            return
        if done and not every:
            route.continue_()
            return
        answer = route.fetch()
        route.fulfill(status=answer.status, json={**answer.json(), "stale": not done, "warnings": [WARNED]})
        done.append(True)

    lost.page.route(EDIT, take)
    lost.add("Swamp")
    lost.note("Refreshing")
    return failed, held


def test_the_same_warning_is_said_once_for_two_quick_changes(lost: Lost) -> None:
    _warned_add(lost, every=True)
    _move(lost, NAME, "Artifact")
    lost.note(WARNED)
    lost.page.wait_for_timeout(4000)
    assert lost.said().count(WARNED) == 1


def test_an_undone_add_says_nothing_late(lost: Lost) -> None:
    _warned_add(lost)
    _undo(lost)
    lost.note("Undone.")
    lost.page.wait_for_timeout(4000)
    assert "Added" not in lost.said() and lost.count("Swamp") == 0


def test_the_last_words_stay_when_the_deck_could_not_be_read(lost: Lost) -> None:
    failed, held = _warned_add(lost, unread=True)
    _move(lost, NAME, "Artifact")
    poll(lost.page, lambda: len(failed) == 4 and bool(held), timeout=15000)
    frame(lost.page)
    held[0].continue_()
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])
    _quiet_saves(lost)
    expect(lost.page.locator(".deck-toast .msg")).not_to_contain_text("Moving")
    lost.note(WARNED)


@pytest.mark.parametrize("name", [NAME, MENTOR])
def test_ones_own_save_is_not_called_someone_elses_when_nobody_can_say(lost: Lost, name: str) -> None:
    _doubt(lost, ENDS[0])
    (CustomNet if name == MENTOR else Net)(lost, ["lose"])
    _step(lost, name, 1)
    lost.note("not known whether")
    _quiet_saves(lost)
    _presses(lost, name, 2)
    rows = _customs(lost) if name == MENTOR else lost.rows(name)
    poll(lost.page, lambda: [r["quantity"] for r in rows] == [3])
    assert "somewhere else" not in lost.said()


def test_plus_after_an_undo_of_unknown_end_knows_its_own_change(lost: Lost) -> None:
    net = Net(lost, ["ok", "lose"])
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.count(NAME) == 2)
    _quiet_saves(lost)
    _offline(lost, True)
    lost.page.locator(".histtools button", has_text="Undo").click()
    lost.note("not known whether")
    _quiet_saves(lost)
    assert lost.count(NAME) == 1, net.sent
    _offline(lost, False)
    _presses(lost, NAME, 1)
    assert "somewhere else" not in lost.said()
    assert lost.card(NAME).get_attribute("data-qty") == str(lost.count(NAME))


def test_a_deck_without_prices_stays_not_priced_after_a_custom_card_changed(lost: Lost) -> None:
    for row in lost.server.ark.decks[42]["cards"]:
        row["card"]["prices"] = {}
    _fresh(lost)
    tiles = lost.page.locator(".stats .tiles .tile b")
    before = tiles.all_text_contents()
    assert "Not priced yet" in before[2], before
    _step(lost, MENTOR, 1)
    lost.note(f"Saved {MENTOR}")
    _quiet_saves(lost)
    assert tiles.all_text_contents()[2:] == before[2:]
