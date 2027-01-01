from __future__ import annotations

from typing import Any

import pytest

from .test_deck_saves_as_sent_browser import MENTOR, NAME, _batch, both_finishes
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
from .test_lost_answers_browser import (
    EDIT,
    SAVES,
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
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

__all__ = ["both_finishes", "lost", "two_rows"]


def _without(lost: Lost, name: str) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    cards[:] = [r for r in cards if r not in lost.rows(name)]
    _fresh(lost)


def _pasted_unseen(lost: Lost, text: str, look: str = "") -> None:
    _lines(lost)
    _without(lost, NAME)
    if look:
        open_page(lost.page, f"{lost.server.base}/decks/42?view=text{look}", idle=False)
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
    if elsewhere == "one gone, more of the other":
        assert f"1\u00a0{NAME} stayed: changed somewhere else since." in lost.said()
    else:
        assert f"{want}\u00a0copies of {NAME} stayed: that change didn't add them." in lost.said()


def test_undo_of_uneven_added_rows_leaves_the_copies_someone_else_added(both_finishes: Lost) -> None:
    lost = both_finishes
    _pasted_unseen(lost, f"2 {NAME}\n1 {NAME} *F*")
    lost.rows(NAME)[0]["quantity"] += 3
    _undo(lost)
    lost.note("Undone.")
    assert lost.count(NAME) == 3, lost.said()
    assert f"3\u00a0copies of {NAME} stayed: that change didn't add them." in lost.said()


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
    assert "changed somewhere else since" in said and "nothing was changed" not in said, said
    assert row["categories"] == ["Ramp"]
    _undo(lost)
    lost.note("Undone.")
    now = _state(lost)
    assert [r[0] for r in first if first.count(r) > now.count(r)] == [second["card_name"]]


def test_a_part_of_undo_that_was_changed_elsewhere_puts_back_all_the_others(lost: Lost) -> None:
    net, first = _two_parts(lost)
    change = net.sent[1][3]
    row = _filed_elsewhere(lost, change)
    _undo(lost)
    lost.note("Undone in part.")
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
    lost.note(f"The deck shows 2\u00a0copies of {name} already; nothing was sent.")
    _quiet_saves(lost)
    expect(lost.card(name)).to_have_attribute("data-qty", "2")
    assert len(net.sent) == (1 if name == MENTOR else 2)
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


def _offline(lost: Lost, on: bool) -> None:
    said = "false" if on else "true"
    lost.page.evaluate(
        "() => Object.defineProperty(navigator, 'onLine', {get: () => " + said + ", configurable: true})"
    )
    if on:
        lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    else:
        lost.page.unroute(SAVES)


def _online(lost: Lost) -> None:
    _offline(lost, True)
    _offline(lost, False)


def _doubt(lost: Lost, end: str) -> None:
    if end == "asked, no answer":
        lost.page.route(SAVES, lambda route: route.abort("connectionreset"))
    else:
        _offline(lost, True)


def test_try_again_never_adds_a_copy_the_first_try_saved(lost: Lost) -> None:
    _offline(lost, True)
    Net(lost, ["lose"])
    _step(lost, NAME, 1)
    lost.note("Try again never saves it twice")
    _offline(lost, False)
    _quiet_saves(lost)
    _finish(lost, NAME, "Foil")
    poll(lost.page, lambda: lost.rows(NAME)[0]["modifier"] == "Foil")
    _quiet_saves(lost)
    lost.page.locator(".deck-toast button", has_text="Try again").click()
    lost.note(f"Change to {NAME} not sent again: its count has changed since.")
    assert lost.count(NAME) == 2


@pytest.mark.parametrize("lines", [2, 60])
def test_a_list_of_unknown_end_warns_before_it_is_added_again(lost: Lost, lines: int) -> None:
    _lines(lost)
    _offline(lost, True)
    Net(lost, ["lose"])
    text = "\n".join([f"2 {NAME}"] + [f"1 Swamp (AAA) {i}" for i in range(1, lines)])
    _checked(lost, text).locator("button.primary", has_text="Add ").click()
    lost.note("Paste a list still holds what may be missing; check the deck before you add it again.")
    assert "it is not known whether it was saved" in lost.said()
    _offline(lost, False)
    expect(_batch(lost)).to_contain_text("sent to the deck before")


@pytest.mark.parametrize("end", ["asked, no answer", "no connection"])
@pytest.mark.parametrize("name", [NAME, MENTOR])
def test_two_quick_presses_after_an_unknown_end_count_from_what_was_shown(
    lost: Lost, name: str, end: str
) -> None:
    _doubt(lost, end)
    (CustomNet if name == MENTOR else Net)(lost, ["lose"])
    _step(lost, name, 1)
    lost.note("not known whether")
    _quiet_saves(lost)
    _online(lost)
    lost.menu(name).locator(".qtyrow .step").nth(1).evaluate("(b) => { b.click(); b.click(); }")
    lost.note("Saved")
    rows = _customs(lost) if name == MENTOR else lost.rows(name)
    assert [r["quantity"] for r in rows] == [3], lost.said()


@pytest.mark.parametrize("end", ["asked, no answer", "no connection"])
def test_a_removal_after_an_unknown_end_knows_its_own_copy(lost: Lost, end: str) -> None:
    _doubt(lost, end)
    Net(lost, ["lose"])
    _step(lost, NAME, 1)
    lost.note("not known whether")
    _quiet_saves(lost)
    _online(lost)
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _quiet_saves(lost)
    assert "somewhere else" not in lost.said()
    _undo(lost)
    lost.note("Undone.")
    assert lost.count(NAME) == 2


def test_an_unseen_add_is_undone_after_its_own_removal_was_undone(lost: Lost) -> None:
    _pasted_unseen(lost, f"2 {NAME}")
    lost.remove(NAME)
    poll(lost.page, lambda: not lost.rows(NAME))
    _quiet_saves(lost)
    _undo(lost)
    assert lost.count(NAME) == 2
    _undo(lost)
    assert lost.count(NAME) == 0, lost.said()


def test_one_missing_row_does_not_keep_the_rest_of_a_list(lost: Lost) -> None:
    _pasted_unseen(lost, f"2 {NAME}\n2 Sol Ring *F*")
    cards = lost.server.ark.decks[42]["cards"]
    cards.remove(max(lost.rows("Sol Ring"), key=lambda r: r["id"]))
    others = lost.count("Sol Ring")
    _undo(lost)
    lost.note("Undone.")
    assert lost.count(NAME) == 0 and lost.count("Sol Ring") == others


def test_a_redo_changed_elsewhere_keeps_the_older_steps(lost: Lost) -> None:
    _step(lost, "Sol Ring", 1)
    _quiet_saves(lost)
    _move(lost, NAME, "Artifact")
    poll(lost.page, lambda: lost.rows(NAME)[0]["categories"] == ["Artifact"])
    _quiet_saves(lost)
    _undo(lost)
    lost.rows(NAME)[0]["categories"] = ["Ramp"]
    _undo(lost, "Redo")
    assert "was changed somewhere else" in lost.said() and OLDER not in lost.said(), lost.said()
    assert lost.rows(NAME)[0]["categories"] == ["Ramp"]
    had = lost.count("Sol Ring")
    _undo(lost)
    poll(lost.page, lambda: lost.count("Sol Ring") == had - 1)


@pytest.mark.parametrize("label", ["Undo", "Redo"])
def test_a_part_changed_elsewhere_keeps_the_older_steps(lost: Lost, label: str) -> None:
    net, _ = _two_parts(lost)
    if label == "Redo":
        _undo(lost)
    _filed_elsewhere(lost, net.sent[1][3])
    _undo(lost, label)
    assert "stays as it is: changed somewhere else since." in lost.said() and OLDER not in lost.said()
    had = lost.count("Sol Ring")
    for _ in range(1 if label == "Undo" else 2):
        _undo(lost)
        _quiet_saves(lost)
    assert lost.count("Sol Ring") == had - 1, lost.said()


def test_a_late_answer_never_draws_a_card_that_was_undone(lost: Lost) -> None:
    _lines(lost)
    _without(lost, NAME)
    done: list[bool] = []
    held: list[Any] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            if done and not held:
                held.append((route, route.fetch()))
            else:
                route.continue_()
            return
        if done:
            route.continue_()
            return
        done.append(True)
        answer = route.fetch()
        said = answer.json()
        rows = [r for r in said["rows"] if r["relation_id"] not in said["new_rows"]]
        route.fulfill(status=answer.status, json={**said, "stale": True, "rows": rows})

    lost.page.route(EDIT, take)
    _checked(lost, f"2 {NAME}").locator("button.primary", has_text="Add ").click()
    poll(lost.page, lambda: bool(held), timeout=10000)
    _undo(lost)
    poll(lost.page, lambda: not lost.rows(NAME))
    held[0][0].fulfill(response=held[0][1])
    lost.page.wait_for_timeout(1500)
    expect(lost.card(NAME)).to_have_count(0)
    assert "Added" not in lost.said()
