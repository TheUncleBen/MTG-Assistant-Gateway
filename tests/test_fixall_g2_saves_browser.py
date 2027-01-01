from __future__ import annotations

import copy
import json
import re
from typing import Any

import pytest

from .test_deck_category_as_picked_browser import _named, _open, _rename
from .test_deck_saves_as_sent_browser import (
    MENTOR,
    NAME,
    _batch,
    _bulk_remove,
    _page_is_the_deck,
    _pick_rows,
    _whole_rows,
    both_finishes,
)
from .test_deck_saves_as_sent_browser import Net as SentNet
from .test_lost_answers_browser import (
    CUSTOM,
    EDIT,
    SAVES,
    Lost,
    _again,
    _agree,
    _customs,
    _finish,
    _list_of,
    _move,
    _quiet_saves,
    _step,
    _tag,
    _undo,
    lost,
    two_rows,
)
from .waits import expect, open_page, poll, reload_page

pytest.importorskip("playwright")

__all__ = ["both_finishes", "lost", "two_rows"]

OLDER = "Older changes can't be undone here any more"
LINE = re.compile(r"(?:SB: )?(\d+) (.+?)(?: \((\w+)\) (\w+))?( \*F\*)?$")


class Net(SentNet):
    def end(self, route: Any, how: str) -> None:
        if how == "drop":
            route.abort("connectionreset")
        else:
            super().end(route, how)


class CustomNet(Net):
    def __init__(self, lost: Lost, answers: list[str]):
        super().__init__(lost, answers)
        lost.page.unroute(EDIT)
        lost.page.route(CUSTOM, self.take)


def _fresh(lost: Lost) -> None:
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)


def _lines(lost: Lost) -> None:
    def answer(route: Any) -> None:
        lines = json.loads(route.request.post_data or "{}")["cards"]
        piles: dict[tuple[Any, ...], int] = {}
        for line in lines:
            m = LINE.match(line)
            assert m, line
            key = (m[2], m[3] or "", m[4] or "", bool(m[5]))
            piles[key] = piles.get(key, 0) + int(m[1])
        cards, changes = [], []
        parts = [(key, min(99, n - at)) for key, n in piles.items() for at in range(0, n, 99)]
        for (name, made, number, foil), n in parts:
            change: dict[str, Any] = {"action": "add", "card_name": name, "quantity": n}
            if made:
                change |= {"set_code": made.lower(), "collector_number": number}
            if foil:
                change["foil"] = True
            changes.append(change)
            card = {"name": name, "type_line": "Sorcery"}
            cards.append({"quantity": n, "input": {"name": name}, "card": card, "note": ""})
        route.fulfill(json={"ok": True, "changes": changes, "cards": cards})

    lost.page.route("**/scan/api/resolve", answer)


def _checked(lost: Lost, text: str) -> Any:
    box = _batch(lost)
    box.locator("textarea").fill(text)
    box.locator("button", has_text="Check the list").click()
    box.locator("button.primary", has_text="Add ").wait_for()
    return box


def _paste(lost: Lost, text: str) -> None:
    _checked(lost, text).locator("button.primary", has_text="Add ").click()
    _quiet_saves(lost)


def _pick(box: Any, at: int, to: str) -> None:
    box.locator(".batchlist select").nth(at).select_option(to, force=True)


def _picks(box: Any) -> list[str]:
    return box.locator(".batchlist select").evaluate_all("(all) => all.map((s) => s.value)")


def test_plus_twice_on_a_custom_card_counts_from_what_is_saved(lost: Lost) -> None:
    net = CustomNet(lost, ["hold"])
    _step(lost, MENTOR, 1)
    net.wait()
    _step(lost, MENTOR, 1)
    lost.page.wait_for_timeout(500)
    net.free("refuse")
    lost.note(f"Saved {MENTOR}")
    assert "somewhere else" not in lost.said()
    assert net.sent[1][0]["quantity"] == 2 and net.sent[1][0]["seen"] == 1
    _agree(lost, MENTOR, [(2, "Artifact", "")])


def test_undo_of_a_custom_card_that_is_back_already_says_so(lost: Lost) -> None:
    kept = copy.deepcopy(_customs(lost)[0])
    lost.remove(MENTOR)
    lost.note(f"Removed {MENTOR}.")
    _customs(lost).append({**kept, "id": 3055, "quantity": 2})
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note(f"{MENTOR} is in the deck already; nothing was changed.")
    assert "set_quantity" not in lost.said()
    _agree(lost, MENTOR, [(2, "Artifact", "")])


def test_undo_of_a_move_after_its_category_was_renamed(lost: Lost) -> None:
    _open(lost, Sol_Ring=["Artifact"])
    before = _whole_rows(lost)
    _step(lost, NAME, 1)
    poll(lost.page, lambda: lost.count(NAME) == 2)
    _move(lost, NAME, "Artifact")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])
    _quiet_saves(lost)
    _rename(lost, "Artifact", "Rocks")
    _named(lost, "Rocks")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Rocks"])
    for _ in range(2):
        _undo(lost)
        lost.note("Undone.")
    assert _whole_rows(lost) == before
    _page_is_the_deck(lost)


def test_a_move_that_waits_while_its_category_is_renamed_can_be_undone(lost: Lost) -> None:
    _open(lost, Sol_Ring=["Artifact"])
    before = _whole_rows(lost)
    net = Net(lost, ["hold"])
    _step(lost, "Sol Ring", 1)
    net.wait()
    _move(lost, NAME, "Artifact")
    _rename(lost, "Artifact", "Rocks")
    net.free()
    _named(lost, "Rocks")
    _quiet_saves(lost)
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Rocks"])
    _undo(lost)
    lost.note("Undone.")
    assert _whole_rows(lost) == before


@pytest.mark.parametrize("text", ["2 Swamp\n1 Swamp *F*", "1 Swamp\n1 Swamp *F*", "1 Swamp *F*\n3 Swamp"])
def test_a_list_that_grows_a_row_and_makes_one_goes_back_and_forth(lost: Lost, text: str) -> None:
    def stored() -> list[tuple[int, str]]:
        return sorted((r["quantity"], r["modifier"]) for r in lost.rows("Swamp"))

    _lines(lost)
    lost.add("Swamp")
    lost.note("Added Swamp")
    _quiet_saves(lost)
    before = stored()
    _paste(lost, text)
    full = stored()
    assert len(full) == len(before) + 1, lost.said()
    for _ in range(2):
        _undo(lost)
        lost.note("Undone.")
        assert stored() == before, lost.said()
        _undo(lost, "Redo")
        lost.note("Redone.")
        assert stored() == full, lost.said()
    _undo(lost)
    assert stored() == before, lost.said()


def test_lines_past_the_limit_stay_in_the_box(lost: Lost) -> None:
    _lines(lost)
    long = "1 " + "x" * 320
    lines = ["1 Swamp"] * 250 + ["2 Sol Ring", "Sideboard", "1 Sol Ring"]
    box = _checked(lost, "\n".join([long, *lines]))
    said = box.locator(".box-note, .note, [role=alert]").all_inner_texts()
    assert any("2 lines past the first 250; 1 line too long to be a card line" in t for t in said), said
    box.locator("button.primary", has_text="Add ").click()
    poll(lost.page, lambda: lost.count("Swamp") >= 250, timeout=15000)
    _quiet_saves(lost)
    reload_page(lost.page, idle=False)
    lost.page.locator(".toolbar .addways").wait_for()
    left = _batch(lost).locator("textarea").input_value()
    assert left.split("\n") == [long, "2 Sol Ring", "Sideboard", "1 Sol Ring"]


def test_plus_on_a_card_whose_printing_was_changed_elsewhere_works_at_once(lost: Lost) -> None:
    deck = lost.server.ark.decks[42]
    own = lost.rows(NAME)[0]
    card = {**own["card"], "collectorNumber": "999"}
    deck["cards"] = [r for r in deck["cards"] if r is not own] + [{**own, "id": 9999, "card": card}]
    _step(lost, NAME, 1)
    lost.note("Saved. ")
    assert [r["quantity"] for r in lost.rows(NAME)] == [2], lost.said()
    _page_is_the_deck(lost)
    _undo(lost)
    assert [r["quantity"] for r in lost.rows(NAME)] == [1], lost.said()


@pytest.mark.parametrize("there", [False, True])
@pytest.mark.parametrize("how", ["stale", "unread"])
def test_an_add_can_be_undone_after_an_answer_without_fresh_rows(lost: Lost, how: str, there: bool) -> None:
    if not there:
        cards = lost.server.ark.decks[42]["cards"]
        cards[:] = [r for r in cards if r not in lost.rows(NAME)]
        _fresh(lost)
    before = _whole_rows(lost)
    done: list[bool] = []

    def take(route: Any) -> None:
        fresh = '"refresh"' in (route.request.post_data or "")
        if fresh and how == "unread" and len(done) == 1 and "undo" not in done:
            route.abort("connectionreset")
            return
        if fresh or done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        if how == "unread":
            route.abort("connectionreset")
            return
        old = answer.json()
        old["stale"] = True
        old["rows"] = [r for r in old["rows"] if r["relation_id"] not in old["new_rows"]]
        for r in old["rows"]:
            r["qty"] = 1
        route.fulfill(status=answer.status, json=old)

    lost.page.route(EDIT, take)
    lost.add(NAME)
    lost.page.locator(".deck-toast button", has_text="Undo").wait_for(timeout=30000)
    _quiet_saves(lost)
    lost.page.unroute(EDIT)
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note("Undone.")
    assert _whole_rows(lost) == before


def test_undo_of_an_add_says_which_copies_stay(lost: Lost) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows(NAME)]
    _fresh(lost)
    lost.add(NAME)
    lost.note(f"Added {NAME}")
    _quiet_saves(lost)
    lost.rows(NAME)[0]["quantity"] = 3
    _undo(lost)
    lost.note(f"2\u00a0copies of {NAME} stayed: that change didn't add them.")
    assert lost.count(NAME) == 2


def test_an_add_by_name_to_a_card_in_two_rows_can_be_undone(both_finishes: Lost) -> None:
    lost = both_finishes
    before = _whole_rows(lost)
    lost.add(NAME)
    lost.note(f"Added {NAME}")
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    lost.note("Undone.")
    assert _whole_rows(lost) == before


@pytest.mark.parametrize("foil", ["", " *F*"])
def test_a_list_that_adds_to_a_card_with_two_rows_keeps_the_older_steps(
    both_finishes: Lost, foil: str
) -> None:
    lost = both_finishes
    _lines(lost)
    before = _whole_rows(lost)
    _step(lost, "Sol Ring", 1)
    poll(lost.page, lambda: lost.count("Sol Ring") > 1)
    _quiet_saves(lost)
    rings = lost.count("Sol Ring")
    _paste(lost, f"1 {NAME}{foil}")
    _undo(lost)
    assert _whole_rows(lost) == before
    _undo(lost)
    assert lost.count("Sol Ring") == rings - 1


def test_dropped_older_steps_are_said(both_finishes: Lost) -> None:
    lost = both_finishes
    _step(lost, "Sol Ring", 1)
    poll(lost.page, lambda: lost.page.locator(".histtools button", has_text="Undo").is_visible())
    _quiet_saves(lost)

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        answer = route.fetch()
        data = answer.json()
        data["already"] = [NAME]
        route.fulfill(status=answer.status, json=data)

    lost.page.route(EDIT, take)
    _step(lost, "Sol Ring", 1)
    lost.note(OLDER)


def test_a_removed_foil_row_comes_back_as_its_own_row(both_finishes: Lost) -> None:
    lost = both_finishes
    before = _whole_rows(lost)
    lost.page.locator(f'.deckview .row[data-card="{NAME}"][data-finish="Foil"]').click(button="right")
    menu = lost.page.locator(".ctxmenu[role=menu]")
    menu.get_by_role("menuitem", name="Remove from deck").click()
    poll(lost.page, lambda: len(lost.rows(NAME)) == 1)
    _undo(lost)
    assert _whole_rows(lost) == before
    _page_is_the_deck(lost)


ABSENT = {"ok": True, "state": "absent"}


def test_try_again_after_a_removal_without_a_known_count(lost: Lost) -> None:
    lost.page.route(SAVES, lambda r: r.fulfill(json=ABSENT))
    lost.page.evaluate(
        """(name) => document.querySelectorAll('.deckview .row').forEach((c) => {
          if (c.dataset.card === name) c.removeAttribute('data-rel'); })""",
        NAME,
    )
    net = Net(lost, ["drop"])
    lost.add(NAME)
    _again(lost).wait_for()
    again = _again(lost).element_handle()
    lost.remove(NAME)
    poll(lost.page, lambda: lost.count(NAME) == 0)
    _quiet_saves(lost)
    again.evaluate("(b) => b.click()")
    poll(lost.page, lambda: lost.count(NAME) == 1)
    _quiet_saves(lost)
    assert len(net.sent) == 3 and "was changed after" not in lost.said()
    _page_is_the_deck(lost)


@pytest.mark.parametrize("name", [NAME, MENTOR])
def test_a_page_loaded_during_a_save_shows_what_was_saved(lost: Lost, name: str) -> None:
    held: list[Any] = []
    url = CUSTOM if name == MENTOR else EDIT

    def hold(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or held:
            route.continue_()
        else:
            held.append(route)

    lost.page.route(url, hold)
    _step(lost, name, 1)
    poll(lost.page, lambda: bool(held))
    states: list[str] = []

    def state(route: Any) -> None:
        states.append(route.request.url)
        done = len(states) > 1
        if done and len(states) == 2:
            rows = _customs(lost) if name == MENTOR else lost.rows(name)
            rows[0]["quantity"] = 2
        route.fulfill(json={"ok": True, "state": "saved" if done else "saving"})

    lost.page.route(SAVES, state)
    lost.page.once("dialog", lambda d: d.accept())
    reload_page(lost.page, idle=False)
    expect(lost.card(name)).to_have_attribute("data-qty", "2", timeout=15000)


@pytest.mark.parametrize("again", [False, True])
def test_a_known_note_is_not_asked_about_twice(lost: Lost, again: bool) -> None:
    lost.rows(NAME)[0]["notes"] = "mine"
    _fresh(lost)
    bodies: list[dict[str, Any]] = []
    left = ["refuse"] if again else []

    def take(route: Any) -> None:
        body = json.loads(route.request.post_data or "{}")
        if body.get("refresh"):
            route.continue_()
            return
        bodies.append(body)
        if left:
            left.pop()
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        else:
            route.continue_()

    lost.page.route(EDIT, take)
    if not again:
        lost.rows(NAME)[0]["id"] += 9000
    lost.remove(NAME)
    lost.page.locator(".mtgbox button", has_text="Remove anyway").click()
    if again:
        _again(lost).click()
    poll(lost.page, lambda: lost.count(NAME) == 0)
    _quiet_saves(lost)
    assert [b.get("notes_told") for b in bodies] == [[NAME]] * 2


def test_the_tag_without_a_color_is_sent_back_as_it_was(lost: Lost) -> None:
    lost.rows(NAME)[0]["label"] = "Have"
    _fresh(lost)
    _tag(lost, "Want")
    poll(lost.page, lambda: lost.rows(NAME)[0]["label"].startswith("Want"))
    _undo(lost)
    poll(lost.page, lambda: lost.rows(NAME)[0]["label"] == "Have")


def _all_picked(lost: Lost) -> None:
    lost.page.locator(".pickstart").click()
    lost.page.locator(".bulktools button", has_text="Select all shown").click()
    lost.page.locator('.deckview .row.picked[data-cat="Commander"]').click()


def _state(lost: Lost) -> list[tuple[Any, ...]]:
    return sorted(
        (
            r["card"]["oracleCard"]["name"],
            r["quantity"],
            tuple(r["categories"] or []),
            r["modifier"],
            "" if r.get("label") in (None, ",#656565") else r["label"],
        )
        for r in lost.server.ark.decks[42]["cards"]
    )


def _bulk(lost: Lost, what: str) -> None:
    tools = lost.page.locator(".bulktools")
    if what == "move":
        tools.locator('select[aria-label="Move the selected cards to a category"]').select_option(
            "Maybeboard", force=True
        )
    elif what == "tag":
        tools.locator("button", has_text="Color tag").click()
        lost.page.locator(".tagform input[type=text]").fill("Have")
        lost.page.locator(".tagform button", has_text="Apply").click()
    else:
        tools.locator("button", has_text="Remove").click()
        lost.page.locator(".mtgbox button.danger", has_text="different cards").click()


@pytest.mark.parametrize("what", ["move", "tag", "remove"])
def test_more_than_forty_selected_cards_are_one_step(lost: Lost, what: str) -> None:
    before = _state(lost)
    _step(lost, "Sol Ring", 1)
    poll(lost.page, lambda: _state(lost) != before)
    _quiet_saves(lost)
    first = _state(lost)
    net = Net(lost, [])
    _all_picked(lost)
    _bulk(lost, what)
    poll(lost.page, lambda: len(net.sent) >= 2)
    _quiet_saves(lost)
    lost.page.locator(".pickstart").wait_for()
    changed = _state(lost)
    assert all(len(c) <= 40 for c in net.sent) and changed != first, lost.said()
    if what == "remove":
        assert len(changed) < len(first) - 40
    _undo(lost)
    lost.note("Undone")
    assert _state(lost) == first, lost.said()
    if what != "remove":
        _undo(lost, "Redo")
    else:
        lost.page.locator(".histtools button", has_text="Redo").click()
        lost.page.locator(".mtgbox button.danger", has_text="different cards").click()
        _quiet_saves(lost)
    lost.note("Redone")
    assert _state(lost) == changed, lost.said()
    for _ in range(2):
        _undo(lost)
        lost.note("Undone")
    assert _state(lost) == before, lost.said()


def test_a_part_that_fails_keeps_the_rest_picked(lost: Lost) -> None:
    first = _state(lost)
    net = Net(lost, ["ok", "refuse"])
    _all_picked(lost)
    total = lost.page.locator(".deckview .row.picked").count()
    _bulk(lost, "move")
    status = lost.page.locator(".bulkbar .status")
    expect(status).to_contain_text("The others were not saved: Resting.", timeout=20000)
    left = lost.page.locator(".deckview .row.picked").count()
    assert left == total - 40
    expect(status).to_contain_text(f"{len(net.sent[0])} of the ")
    _bulk(lost, "move")
    poll(lost.page, lambda: len(net.sent) == 3)
    _quiet_saves(lost)
    for _ in range(2):
        _undo(lost)
        lost.note("Undone.")
    assert _state(lost) == first


def test_a_card_pasted_twice_comes_back_with_both_categories(lost: Lost) -> None:
    _lines(lost)
    net = Net(lost, ["hold", "refuse"])
    _step(lost, "Sol Ring", 1)
    net.wait()
    for n, to in ((1, "Artifact"), (2, "Creature")):
        box = _checked(lost, f"{n} Explore")
        _pick(box, 0, to)
        box.locator("button.primary", has_text="Add ").click()
    net.answers = ["refuse", "refuse"]
    net.free()
    poll(lost.page, lambda: len(net.sent) == 3)
    _quiet_saves(lost)
    box = _batch(lost)
    box.locator("button.primary", has_text="Add 3 cards").wait_for()
    assert _picks(box) == ["Artifact", "Creature"]
    assert box.locator(".batchlist .q").all_inner_texts() == ["1", "2"]
    reload_page(lost.page, idle=False)
    lost.page.locator(".toolbar .addways").wait_for()
    box = _batch(lost)
    box.locator("button.primary", has_text="Add 3 cards").wait_for()
    assert _picks(box) == ["Artifact", "Creature"]


def test_a_list_that_comes_back_leaves_the_checked_list_checked(lost: Lost) -> None:
    _lines(lost)
    net = Net(lost, ["hold"])
    held = _checked(lost, "1 Explore")
    held.locator("button.primary", has_text="Add ").click()
    net.wait()
    box = _checked(lost, "2 Swamp\n1 Sol Ring")
    _pick(box, 0, "Artifact")
    _pick(box, 1, "Creature")
    net.free("refuse")
    box.locator("button.primary", has_text="Add 4 cards").wait_for(timeout=15000)
    assert _picks(box) == ["", "Artifact", "Creature"]
    assert box.locator("textarea").input_value() == "1 Explore\n2 Swamp\n1 Sol Ring"


def test_a_refused_second_try_does_not_say_the_lines_were_sent(lost: Lost) -> None:
    _lines(lost)
    lost.page.route(SAVES, lambda r: r.fulfill(json=ABSENT))
    net = Net(lost, ["drop", "refuse"])
    _checked(lost, "1 Explore").locator("button.primary", has_text="Add ").click()
    _again(lost).click()
    poll(lost.page, lambda: len(net.sent) == 2)
    _quiet_saves(lost)
    box = _batch(lost)
    box.locator("button.primary", has_text="Add 1 card").wait_for()
    assert "sent to the deck before" not in box.inner_text()


def test_lines_sent_meanwhile_are_named_before_they_are_added(lost: Lost) -> None:
    _lines(lost)
    net = Net(lost, ["refuse"])
    _checked(lost, "1 Explore").locator("button.primary", has_text="Add ").click()
    _again(lost).wait_for()
    _quiet_saves(lost)
    box = _checked(lost, "1 Explore\n1 Swamp")
    assert "sent to the deck before" not in box.inner_text()
    _again(lost).evaluate("(b) => b.click()")
    poll(lost.page, lambda: lost.count("Explore") == 1)
    _quiet_saves(lost)
    add = box.locator("button.primary", has_text="Add 2 cards")
    add.click()
    expect(box).to_contain_text("These lines were sent to the deck before")
    assert len(net.sent) == 2
    add.click()
    poll(lost.page, lambda: len(net.sent) == 3)
    _quiet_saves(lost)


def test_the_auto_line_names_the_category_the_other_line_moves_to(lost: Lost) -> None:
    _lines(lost)
    made = lost.page.locator(f'.deckview .row[data-card="{NAME}"]').get_attribute("data-set").split(" ")
    box = _checked(lost, f"1 {NAME}\n1 {NAME} ({made[0]}) {made[1]}")
    _pick(box, 1, "Artifact")
    for at in (0, 1):
        expect(box.locator(".batchlist .inDeck").nth(at)).to_contain_text("All its copies move to Artifact.")
    _pick(box, 1, "")
    for at in (0, 1):
        expect(box.locator(".batchlist .inDeck").nth(at)).to_contain_text("The copies join it there.")


def test_several_cards_taken_out_meanwhile_were_taken_out(lost: Lost) -> None:
    lost.page.route("**/scan/api/resolve", _list_of(["Swamp"] * 40 + [NAME, "Sol Ring"]))
    net = Net(lost, ["hold"])
    box = _batch(lost)
    box.locator("textarea").fill("1 Swamp")
    box.locator("button", has_text="Check the list").click()
    box.locator("button.primary", has_text="Add 42 cards").click()
    net.wait()
    lost.remove(NAME)
    lost.remove("Sol Ring")
    net.free()
    lost.note(f"{NAME}, Sol Ring were taken out of the deck meanwhile")
    _quiet_saves(lost)


def test_a_finish_undone_after_an_undone_removal_leaves_an_equal_row_alone(lost: Lost) -> None:
    _finish(lost, NAME, "Foil")
    poll(lost.page, lambda: lost.rows(NAME)[0]["modifier"] == "Foil")
    _quiet_saves(lost)
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _undo(lost)
    lost.note("Undone.")
    own = lost.rows(NAME)[0]
    lost.server.ark.decks[42]["cards"].append({**copy.deepcopy(own), "id": 8001})
    _undo(lost)
    now = {r["id"]: r["modifier"] for r in lost.rows(NAME)}
    assert now == {own["id"]: "Normal", 8001: "Foil"}, lost.said()


@pytest.mark.parametrize("name", [NAME, MENTOR])
def test_a_save_that_arrived_while_the_browser_calls_itself_offline_is_saved(lost: Lost, name: str) -> None:
    lost.page.evaluate("() => Object.defineProperty(navigator, 'onLine', {get: () => false})")
    net = (CustomNet if name == MENTOR else Net)(lost, ["lose"])
    _step(lost, name, 1)
    lost.note("Saved")
    assert "nothing was changed" not in lost.said()
    rows = _customs(lost) if name == MENTOR else lost.rows(name)
    assert [r["quantity"] for r in rows] == [2] and len(net.sent) == 1
    expect(lost.card(name)).to_have_attribute("data-qty", "2")


def test_nothing_is_sent_while_undo_reads_the_deck(lost: Lost) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows(NAME)]
    _fresh(lost)
    lost.add(NAME)
    lost.note(f"Added {NAME}")
    _quiet_saves(lost)
    held: list[Any] = []
    sent: list[str] = []

    def take(route: Any) -> None:
        body = route.request.post_data or ""
        if '"refresh"' in body and not held:
            held.append(route)
            return
        if '"refresh"' not in body:
            sent.append(body)
        route.continue_()

    lost.page.route(EDIT, take)
    lost.page.locator(".histtools button", has_text="Undo").click()
    poll(lost.page, lambda: bool(held))
    before = lost.count("Forest")
    _step(lost, "Forest", 1)
    lost.page.wait_for_timeout(900)
    assert sent == []
    held[0].continue_()
    poll(lost.page, lambda: lost.count("Forest") == before + 1)
    _quiet_saves(lost)
    assert lost.count(NAME) == 0
    assert "set_quantity" not in sent[0], sent


def test_an_undo_that_stops_says_what_came_back_joined(both_finishes: Lost) -> None:
    lost = both_finishes
    _step(lost, "Sol Ring", 1)
    _quiet_saves(lost)
    _pick_rows(lost, *[r["id"] for r in lost.rows(NAME)])
    _bulk_remove(lost, 0)
    sent: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
        elif sent:
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        else:
            sent.append(True)
            answer = route.fetch()
            undone = {**answer.json()["undone"], "joined": [NAME]}
            route.fulfill(status=answer.status, json={**answer.json(), "undone": undone})

    lost.page.route(EDIT, take)
    _undo(lost)
    lost.note("Undone in part.")
    said = lost.said()
    assert f"The copies of {NAME} are in one row now, not in a row of their own." in said, said
    assert OLDER in said, said
