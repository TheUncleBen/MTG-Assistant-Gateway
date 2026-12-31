from __future__ import annotations

from typing import Any

import pytest

from .test_deck_saves_as_sent_browser import MENTOR, NAME, both_finishes
from .test_fixall_g2_saves_browser import (
    OLDER,
    CustomNet,
    Net,
    _all_picked,
    _bulk,
    _checked,
    _fresh,
    _lines,
    _paste,
    _pick,
    _state,
)
from .test_lost_answers_browser import EDIT, SAVES, Lost, _customs, _quiet_saves, _step, _undo, lost, two_rows
from .waits import expect, poll

pytest.importorskip("playwright")

__all__ = ["both_finishes", "lost", "two_rows"]


def _without(lost: Lost, name: str) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows(name)]
    _fresh(lost)


def _pasted_unseen(lost: Lost, text: str) -> None:
    _lines(lost)
    _without(lost, NAME)
    done: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        said = answer.json()
        rows = [r for r in said["rows"] if r["relation_id"] not in said["new_rows"]]
        route.fulfill(status=answer.status, json={**said, "stale": True, "rows": rows})

    lost.page.route(EDIT, take)
    _paste(lost, text)
    lost.note("Added")
    _quiet_saves(lost)


def _two_parts(lost: Lost) -> tuple[Net, list[tuple[Any, ...]]]:
    _step(lost, "Sol Ring", 1)
    _quiet_saves(lost)
    first = _state(lost)
    net = Net(lost, [])
    _all_picked(lost)
    _bulk(lost, "move")
    poll(lost.page, lambda: len(net.sent) >= 2)
    _quiet_saves(lost)
    return net, first


def _filed_elsewhere(lost: Lost, change: dict[str, Any]) -> dict[str, Any]:
    row = next(r for r in lost.server.ark.decks[42]["cards"] if r["id"] == change["relation_id"])
    row["categories"] = ["Ramp"]
    return row


@pytest.mark.parametrize("elsewhere", ["more of one", "one gone, more of the other", "more, page not read"])
def test_undo_of_two_added_rows_leaves_the_copies_someone_else_added(
    both_finishes: Lost, elsewhere: str
) -> None:
    lost = both_finishes
    pasted = f"1 {NAME}\n1 {NAME} *F*"
    if elsewhere == "more, page not read":
        _lines(lost)
        _without(lost, NAME)
        done: list[bool] = []
        back: list[bool] = []

        def take(route: Any) -> None:
            read = '"refresh"' in (route.request.post_data or "")
            if read and done and not back:
                route.abort("connectionreset")
            elif read or done:
                route.continue_()
            else:
                done.append(True)
                route.fetch()
                route.abort("connectionreset")

        lost.page.route(EDIT, take)
        _paste(lost, pasted)
        lost.note("could not be read again")
        back.append(True)
    else:
        _pasted_unseen(lost, pasted)
    want = 3
    if elsewhere == "one gone, more of the other":
        lost.server.ark.decks[42]["cards"].remove(lost.rows(NAME)[1])
        lost.rows(NAME)[0]["quantity"] = 2
        want = 1
    else:
        lost.rows(NAME)[0]["quantity"] = 4
    _undo(lost)
    assert lost.count(NAME) == want, lost.said()
    left = f"{want}\u00a0cop{'y' if want == 1 else 'ies'} of {NAME} stayed: that change didn't add "
    assert left + ("it." if want == 1 else "them.") in lost.said()


def test_undo_of_uneven_added_rows_takes_nothing_it_is_not_sure_of(both_finishes: Lost) -> None:
    lost = both_finishes
    _pasted_unseen(lost, f"2 {NAME}\n1 {NAME} *F*")
    lost.rows(NAME)[0]["quantity"] += 3
    _undo(lost)
    assert lost.count(NAME) == 6, lost.said()
    assert f"the page can't tell which row of {NAME} it added; reload the page" in lost.said()


def test_undo_of_uneven_added_rows_takes_them_when_nothing_else_changed(both_finishes: Lost) -> None:
    lost = both_finishes
    _pasted_unseen(lost, f"2 {NAME}\n1 {NAME} *F*")
    _undo(lost)
    lost.note("Undone.")
    assert lost.count(NAME) == 0, lost.said()


def test_an_added_card_is_drawn_once_a_late_answer_shows_it(lost: Lost) -> None:
    _pasted_unseen(lost, f"2 {NAME}")
    expect(lost.card(NAME)).to_have_count(1)
    expect(lost.card(NAME)).to_have_attribute("data-qty", "2")


def test_a_part_of_redo_that_was_changed_elsewhere_says_in_part(lost: Lost) -> None:
    net, first = _two_parts(lost)
    second = net.sent[1][3]
    _undo(lost)
    assert _state(lost) == first
    row = _filed_elsewhere(lost, second)
    _undo(lost, "Redo")
    said = lost.note("Redone in part.").inner_text()
    assert "was changed somewhere else" in said and "nothing was changed" not in said, said
    assert row["categories"] == ["Ramp"]
    _undo(lost)
    lost.note("Undone.")
    now = _state(lost)
    assert [r[0] for r in first if first.count(r) > now.count(r)] == [second["card_name"]]


def test_a_part_of_undo_that_was_changed_elsewhere_leaves_the_other_part_to_undo(lost: Lost) -> None:
    net, first = _two_parts(lost)
    change = net.sent[1][3]
    row = _filed_elsewhere(lost, change)
    _undo(lost)
    lost.note("Undo goes on with the other cards of that change.")
    _undo(lost)
    lost.note("Undone.")
    assert row["categories"] == ["Ramp"]
    sent = {c["card_name"] for c in net.sent[0]}
    assert [r for r in _state(lost) if r[0] in sent] == [r for r in first if r[0] in sent]


@pytest.mark.parametrize("label", ["Undo", "Redo"])
def test_a_part_whose_end_is_unknown_says_in_part(lost: Lost, label: str) -> None:
    net, _ = _two_parts(lost)
    if label == "Redo":
        _undo(lost)
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    net.answers = ["ok", "drop"]
    lost.page.locator(".histtools button", has_text=label).click()
    lost.note(f"{label.removesuffix('o')}one in part. It is not known whether")


@pytest.mark.parametrize("saved", [True, False])
@pytest.mark.parametrize("then", ["plus", "remove"])
def test_a_custom_card_is_read_again_after_a_save_of_unknown_end(lost: Lost, saved: bool, then: str) -> None:
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    net = CustomNet(lost, ["hold"])
    _step(lost, MENTOR, 1)
    net.wait()
    if then == "plus":
        _step(lost, MENTOR, 1)
        lost.page.wait_for_timeout(600)
    net.free("lose" if saved else "drop")
    lost.note(f"It is not known whether the change to {MENTOR} was saved.")
    if then == "remove":
        menu = lost.menu(MENTOR)
        menu.get_by_role("menuitem", name="Remove from").click()
        poll(lost.page, lambda: not _customs(lost), timeout=30000)
    else:
        lost.note(f"Saved {MENTOR}")
        assert [r["quantity"] for r in _customs(lost)] == [3 if saved else 2]
    _quiet_saves(lost)
    assert "somewhere else" not in lost.said()


@pytest.mark.parametrize("name", [NAME, MENTOR])
def test_a_save_nobody_can_be_asked_about_is_called_unknown(lost: Lost, name: str) -> None:
    lost.page.evaluate("() => Object.defineProperty(navigator, 'onLine', {get: () => false})")
    lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    net = (CustomNet if name == MENTOR else Net)(lost, ["lose"])
    _step(lost, name, 1)
    said = lost.note("it is not known whether it was saved").inner_text()
    assert "nothing was changed" not in said and "is back to" not in said and "as before" in said, said
    if name == NAME:
        lost.page.locator(".deck-toast button", has_text="Try again").click()
    else:
        _step(lost, name, 1)
    poll(lost.page, lambda: len(net.sent) >= 2)
    _quiet_saves(lost)
    rows = _customs(lost) if name == MENTOR else lost.rows(name)
    assert [r["quantity"] for r in rows] == [2], lost.said()


@pytest.mark.parametrize("finish", ["Normal", "Foil"])
def test_a_reprinted_row_is_the_same_one_only_in_its_finish(lost: Lost, finish: str) -> None:
    deck, own = lost.server.ark.decks[42], lost.rows(NAME)[0]
    new = {**own, "id": 9999, "modifier": finish, "card": {**own["card"], "collectorNumber": "999"}}
    deck["cards"] = [r for r in deck["cards"] if r is not own] + [new]
    _step(lost, NAME, 1)
    _quiet_saves(lost)
    assert lost.count(NAME) == (2 if finish == "Normal" else 1), lost.said()


def test_the_end_of_older_undo_steps_is_still_said_when_the_list_moves_a_card(lost: Lost) -> None:
    _lines(lost)
    _step(lost, "Sol Ring", 1)
    _quiet_saves(lost)
    done: list[bool] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or "") or done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        route.fulfill(status=answer.status, json={**answer.json(), "already": ["Swamp"]})

    lost.page.route(EDIT, take)
    box = _checked(lost, f"1 Swamp\n1 {NAME}")
    _pick(box, 1, "Artifact")
    box.locator("button.primary", has_text="Add ").click()
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])
    _quiet_saves(lost)
    assert lost.said().count(OLDER) == 1, lost.said()


def test_redo_of_a_removal_says_that_later_copies_were_not_taken_out(lost: Lost) -> None:
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _undo(lost)
    lost.rows(NAME)[0]["quantity"] = 3
    _undo(lost, "Redo")
    lost.note(f"2\u00a0copies of {NAME} stayed: that change didn't take them out.")
    assert lost.count(NAME) == 2
