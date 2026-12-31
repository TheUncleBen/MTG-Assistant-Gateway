from __future__ import annotations

import re
from typing import Any

import pytest

from .test_deck_category_as_picked_browser import _open
from .test_deck_saves_as_sent_browser import MENTOR, NAME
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
)
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

__all__ = ["lost"]

ENDS = ["asked, no answer", "no connection"]


def _presses(lost: Lost, name: str, times: int, way: int = 1) -> None:
    lost.menu(name).locator(".qtyrow .step").nth(way).evaluate(
        "(b, n) => { for (let i = 0; i < n; i++) b.click(); }", times
    )
    lost.page.keyboard.press("Escape")
    lost.page.wait_for_timeout(600)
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
        _presses(lost, name, 2)
        want = [3]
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
    page.wait_for_timeout(400)
    page.mouse.move(1, 1)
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
    lost.page.route(re.compile(r"\.(jpg|png|webp)"), lambda r: r.abort())
    open_page(lost.page, f"{lost.server.base}/decks/42/goldfish", idle=False)
    types = lost.page.evaluate(
        """() => { const data = document.querySelector('.gf-card .ph .ty');
        return [...document.querySelectorAll('.gf-card .ty')].map((n) => n.textContent); }"""
    )
    assert types is not None
    script = lost.page.evaluate(
        "() => [...document.scripts].map((s) => s.src).find((s) => /goldfish/.test(s))"
    )
    text = lost.page.evaluate("(u) => fetch(u).then((r) => r.text())", script)
    assert 'replace(/ \\u2014 /g, " \\u2014\\u00a0")' in text
    assert not [t for t in types if " \u2014 " in t]


@pytest.mark.parametrize("name", ["", "x" * 40])
def test_the_counter_of_a_new_package_shares_the_line_of_the_error(lost: Lost, name: str) -> None:
    page = lost.page
    open_page(page, f"{lost.server.base}/decks", idle=False)
    page.goto(f"{lost.server.base}/decks/new-package")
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
