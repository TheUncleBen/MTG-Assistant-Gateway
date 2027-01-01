from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import parse_qs

import pytest

from mtg_gateway.decks import DeckError

from .test_deck_category_as_picked_browser import _cats, _open
from .test_deck_saves_as_sent_browser import NAME, Net
from .test_fixall_g2_saves_browser import _all_picked, _bulk, _checked, _fresh, _lines, _pick, _state
from .test_lost_answers_browser import EDIT, Lost, _list_of, _move, _quiet_saves, _step, _undo, lost
from .waits import expect, open_page, poll

__all__ = ["lost"]

RING = "Sol Ring"
SIGNET = "Simic Signet"


def _sleepy(lost: Lost, nth: int) -> list[int]:
    ark, seen = lost.server.ark, []

    def take(route: Any) -> None:
        if '"refresh"' not in (route.request.post_data or ""):
            seen.append(1)
            ark.timeout_card_writes = len(seen) == nth
            route.fulfill(response=route.fetch())
            ark.timeout_card_writes = False
            return
        route.continue_()

    lost.page.route(EDIT, take)
    return seen


def _late(lost: Lost, nth: int) -> None:
    seen: list[int] = []

    def take(route: Any) -> None:
        if '"refresh"' in (route.request.post_data or ""):
            route.continue_()
            return
        seen.append(1)
        if len(seen) != nth:
            route.continue_()
            return
        late = {"ok": False, "error": "archidekt", "message": "Archidekt didn't answer."}
        kept = {"may_have_changed": True, "receipt": True}
        route.fulfill(status=502, json={**route.fetch().json(), **late, **kept})

    lost.page.route(EDIT, take)


def _rows(lost: Lost, name: str = NAME) -> list[tuple[int, int, str]]:
    return [(r["id"], r["quantity"], r.get("label") or "") for r in lost.rows(name)]


def _main(lost: Lost, name: str) -> list[tuple[int, list[str]]]:
    return [c for c in _cats(lost, name) if c[1] != ["Maybeboard"]]


def _remove_row(lost: Lost, rel: int) -> None:
    lost.page.locator(f'.deckview .row[data-rel="{rel}"]').click(button="right")
    lost.page.get_by_role("menuitem", name="Remove from deck").click()
    poll(lost.page, lambda: rel not in [r[0] for r in _rows(lost)])
    _quiet_saves(lost)


def _finishes(lost: Lost, others: str, few: str, *at: int) -> list[dict[str, Any]]:
    cards = lost.server.ark.decks[42]["cards"]
    main = lost.page.locator('.deckview .row[data-zone="main"]').evaluate_all(
        "(all) => all.map((c) => Number(c.dataset.rel))"
    )
    for row in cards:
        row["card"]["options"] = ["Normal", "Foil"]
        row["modifier"] = few if row["id"] in [main[i] for i in at] else others
    _fresh(lost)
    return cards


def _set_finish(lost: Lost, to: str) -> None:
    lost.page.locator('.bulktools select[aria-label^="Set the finish"]').select_option(to, force=True)


def _bar(lost: Lost) -> Any:
    return lost.page.locator(".bulkbar .status")


def test_set_finish_leaves_out_the_cards_that_have_it(lost: Lost) -> None:
    cards = _finishes(lost, "Normal", "Foil", 50, 51, 52)
    net = Net(lost, [])
    _all_picked(lost)
    _set_finish(lost, "normal")
    poll(lost.page, lambda: all(r["modifier"] == "Normal" for r in cards))
    _quiet_saves(lost)
    assert [len(part) for part in net.sent] == [3]
    lost.page.locator(".pickstart").click()
    lost.page.locator(".bulktools button", has_text="Select all shown").click()
    _set_finish(lost, "normal")
    expect(_bar(lost)).to_contain_text("Those cards are normal already.")
    assert len(net.sent) == 1


def test_set_finish_says_which_cards_stay_as_they_are(lost: Lost) -> None:
    _finishes(lost, "Normal", "Normal")
    lost.rows(NAME)[0]["categories"] = ["Maybeboard"]
    _fresh(lost)
    lost.page.locator(".pickstart").click()
    for name in (NAME, RING):
        lost.card(name).first.click()
    _set_finish(lost, "foil")
    expect(_bar(lost)).to_have_text("Finish set to foil. 1 card on the maybeboard was left as it is.")
    assert lost.rows(NAME)[0]["modifier"] == "Normal" and lost.rows(RING)[0]["modifier"] == "Foil"


@pytest.mark.parametrize("how", ["all of it", "a part of it"])
@pytest.mark.parametrize("nth", [1, 2])
def test_a_late_part_of_a_large_change_counts_and_goes_back(lost: Lost, nth: int, how: str) -> None:
    cards = _finishes(lost, "Normal", "Normal")
    if how == "all of it":
        _late(lost, nth)
    else:
        _sleepy(lost, nth)
    _all_picked(lost)
    picked = lost.page.locator('.deckview .row.picked[data-zone="main"]').count()
    _set_finish(lost, "foil")
    lost.page.wait_for_function(
        "() => !/^Saving/.test(document.querySelector('.bulkbar .status').textContent)"
    )
    _quiet_saves(lost)
    foil = sum(r["modifier"] == "Foil" for r in cards)
    words = _bar(lost).inner_text()
    if how == "all of it":
        assert foil == picked and words.startswith("Finish set to foil.")
    else:
        verb = "is" if foil == 1 else "are"
        assert foil and re.match(rf"{foil} of the \d+ cards {verb} saved\.", words), (foil, words)
    _undo(lost)
    lost.note("Undone.")
    assert not [r["card"]["oracleCard"]["name"] for r in cards if r["modifier"] != "Normal"]


@pytest.mark.parametrize("nth", [2, 3])
def test_an_undo_with_a_late_part_says_so_and_ends_whole(lost: Lost, nth: int) -> None:
    before = _state(lost)
    seen = _sleepy(lost, 2 + nth - 1)
    _all_picked(lost)
    _bulk(lost, "move")
    _quiet_saves(lost)
    assert len(seen) == 2 and _state(lost) != before
    _undo(lost)
    if _state(lost) != before:
        assert "Undone in part." in lost.said()
        lost.page.locator(".deck-toast button", has_text="Undo the rest").click()
        _quiet_saves(lost)
    assert _state(lost) == before, lost.said()


@pytest.mark.parametrize("what", ["move", "tag"])
@pytest.mark.parametrize("gone", [True, False], ids=["taken out", "changed"])
def test_undo_of_a_large_change_goes_on_past_a_card_changed_elsewhere(
    lost: Lost, what: str, gone: bool
) -> None:
    before = _state(lost)
    _all_picked(lost)
    _bulk(lost, what)
    _quiet_saves(lost)
    deck, row = lost.server.ark.decks[42], lost.rows(NAME)[0]
    if gone:
        deck["cards"] = [r for r in deck["cards"] if r is not row]
    else:
        row.update({"categories": ["Land"]} if what == "move" else {"label": "Theirs,#ff0000"})
    _undo(lost)
    lost.note("Undone in part.")
    assert NAME in lost.said()
    others = [r for r in _state(lost) if r[0] != NAME]
    assert others == [r for r in before if r[0] != NAME]


def test_redo_of_an_add_grows_the_row_that_grew(lost: Lost) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    own = lost.rows(NAME)[0]
    cards.append({**copy.deepcopy(own), "id": 7003, "label": "Mine,#ff0000"})
    _fresh(lost)
    lost.add(f"1 {NAME}")
    lost.note("Added")
    _quiet_saves(lost)
    grown = next(rel for rel, qty, _ in _rows(lost) if qty == 2)
    _remove_row(lost, grown)
    end = [(qty, label) for _, qty, label in _rows(lost)]
    for _ in range(3):
        for way in ("Undo", "Undo", "Redo", "Redo"):
            _undo(lost, way)
        assert [(qty, label) for _, qty, label in _rows(lost)] == end, lost.said()


def test_redo_of_a_removal_never_takes_a_row_of_someone_else(lost: Lost) -> None:
    cards = lost.server.ark.decks[42]["cards"]
    own = lost.rows(NAME)[0]
    cards += [{**copy.deepcopy(own), "id": rel, "modifier": "Foil"} for rel in (7001, 7002)]
    _fresh(lost)
    cards.append({**copy.deepcopy(own), "id": 7003, "modifier": "Foil"})
    _remove_row(lost, 7002)
    _undo(lost)
    next(r for r in lost.rows(NAME) if r["id"] == 7003)["label"] = "Theirs,#00ff00"
    _undo(lost, "Redo")
    assert sorted(r[0] for r in _rows(lost)) == [own["id"], 7001, 7003]


def _listed(lost: Lost, text: str, *to: str) -> None:
    _lines(lost)
    box = _checked(lost, text)
    for at, cat in enumerate(to):
        _pick(box, at, cat)
    box.locator("button.primary", has_text="Add ").click()
    _quiet_saves(lost)


def test_one_undo_takes_back_an_add_and_its_move_when_the_row_was_replaced(lost: Lost) -> None:
    lost.rows(RING)[0]["categories"] = ["Artifact"]
    _fresh(lost)
    seen: list[int] = []

    def take(route: Any) -> None:
        if '"refresh"' not in (route.request.post_data or ""):
            seen.append(1)
            if len(seen) == 2:
                lost.rows(RING)[0]["id"] += 9000
        route.continue_()

    lost.page.route(EDIT, take)
    _listed(lost, "1 Sol Ring", "Creature")
    assert _main(lost, RING) == [(2, ["Creature"])]
    _undo(lost)
    lost.note("Undone.")
    assert _main(lost, RING) == [(1, ["Artifact"])]


def test_a_long_list_is_one_change_with_the_whole_count(lost: Lost) -> None:
    before = _state(lost)
    names = list(dict.fromkeys(r["card"]["oracleCard"]["name"] for r in lost.server.ark.decks[42]["cards"]))
    names = names[1:46]
    lost.page.route("**/scan/api/resolve", _list_of(names))
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    box = lost.page.locator(".mtgbox.batchbox")
    box.locator("textarea").fill("1 x")
    box.locator("button", has_text="Check the list").click()
    box.locator("button.primary", has_text=f"Add {len(names)} cards").click()
    lost.note(f"Added {len(names)} cards.")
    _quiet_saves(lost)
    after = _state(lost)
    for _ in range(2):
        lost.page.locator(".histtools button", has_text="Undo").click()
        lost.page.locator(".mtgbox:visible button.danger").click()
        _quiet_saves(lost)
        assert _state(lost) == before, lost.said()
        expect(lost.page.locator(".histtools button", has_text="Undo")).to_be_hidden()
        _undo(lost, "Redo")
        assert _state(lost) == after, lost.said()


def test_plus_then_minus_twice_goes_back_and_forth_exactly(lost: Lost) -> None:
    steps = lost.menu(NAME).locator(".qtyrow .step")
    steps.nth(1).click()
    poll(lost.page, lambda: [r[1] for r in _rows(lost)] == [2])
    steps.nth(0).click()
    steps.nth(0).click()
    lost.page.keyboard.press("Escape")
    _quiet_saves(lost)
    states = [[r[1] for r in _rows(lost)]]
    for _ in range(2):
        _undo(lost)
        assert "Undone." in lost.said()
        states.append([r[1] for r in _rows(lost)])
    assert states == [[], [2], [1]]
    for want in states[-2::-1]:
        _undo(lost, "Redo")
        assert "Redone." in lost.said()
        assert [r[1] for r in _rows(lost)] == want


def test_a_late_redo_of_a_pasted_list_keeps_its_move(lost: Lost) -> None:
    before = _main(lost, RING)
    _listed(lost, "1 Sol Ring", "Creature")
    assert _main(lost, RING) == [(2, ["Creature"])]
    _undo(lost)
    assert _main(lost, RING) == before
    _sleepy(lost, 2)
    _undo(lost, "Redo")
    assert "not moved" not in lost.said()
    lost.page.unroute(EDIT)
    assert _main(lost, RING) == [(2, ["Creature"])]
    _undo(lost)
    assert _main(lost, RING) == before, lost.said()


def test_a_refused_move_of_a_redo_stays_in_the_change(lost: Lost) -> None:
    before = _main(lost, RING)
    _listed(lost, "1 Sol Ring", "Creature")
    _undo(lost)
    Net(lost, ["ok", "refuse"])
    _undo(lost, "Redo")
    lost.note("Redone in part.")
    lost.page.unroute(EDIT)
    _undo(lost)
    _quiet_saves(lost)
    assert _main(lost, RING) == before, lost.said()
    _undo(lost, "Redo")
    _quiet_saves(lost)
    assert _main(lost, RING) == [(2, ["Creature"])], lost.said()


def test_the_list_says_which_row_the_copies_join(lost: Lost) -> None:
    row = lost.rows(RING)[0]
    row["categories"] = ["Artifact"]
    lost.server.ark.decks[42]["cards"].append({**copy.deepcopy(row), "id": 8801, "categories": ["Creature"]})
    _fresh(lost)
    _lines(lost)
    box = _checked(lost, "1 Sol Ring")
    _pick(box, 0, "Creature")
    expect(box.locator(".batchlist")).to_contain_text(
        "Already in the deck (Artifact and Creature). The copies join the row in Creature."
    )
    box.locator("button.primary", has_text="Add ").click()
    _quiet_saves(lost)
    assert sorted(_main(lost, RING)) == [(1, ["Artifact"]), (2, ["Creature"])]


def _late_save(lost: Lost, nth: int) -> None:
    decks = lost.server.app.state.gateway.decks
    plain, seen = decks.apply, []

    async def apply(*args: Any, **how: Any) -> Any:
        done = await plain(*args, **how)
        seen.append(done)
        if len(seen) == nth:
            raise DeckError("archidekt", "Archidekt didn't answer.")
        return done

    decks.apply = apply


def _pick_both(lost: Lost, *names: str) -> None:
    lost.page.locator(".pickstart").click()
    for name in names:
        lost.page.locator(f'.deckview .row[data-card="{name}"]').first.click()


def _remove_both(lost: Lost, *names: str) -> None:
    _pick_both(lost, *names)
    lost.page.locator(".bulktools button", has_text="Remove").click()
    poll(lost.page, lambda: not any(lost.rows(name) for name in names))
    _quiet_saves(lost)


@pytest.mark.parametrize("way", ["redo", "again"])
def test_undo_the_rest_after_a_late_answer_puts_no_card_in_twice(lost: Lost, way: str) -> None:
    both = (NAME, "Explore")
    _remove_both(lost, *both)
    _undo(lost)
    _undo(lost, "Redo") if way == "redo" else _remove_both(lost, *both)
    _sleepy(lost, 1)
    _undo(lost)
    said = lost.said()
    assert "Undone in part." in said and "in one row now" not in said and "Older changes" not in said
    lost.page.locator(".deck-toast button", has_text="Undo the rest").click()
    _quiet_saves(lost)
    assert [[r[1] for r in _rows(lost, name)] for name in both] == [[1], [1]]
    lost.note("Undone.")


@pytest.mark.parametrize("nth", [1, 2])
def test_a_late_part_of_a_list_is_in_its_one_undo(lost: Lost, nth: int) -> None:
    before = _state(lost)
    names = list(dict.fromkeys(r["card"]["oracleCard"]["name"] for r in lost.server.ark.decks[42]["cards"]))
    names = names[1:46]
    lost.page.route("**/scan/api/resolve", _list_of(names))
    _late_save(lost, nth)
    box = _checked(lost, "1 x")
    box.locator("button.primary", has_text=f"Add {len(names)} cards").click()
    lost.note(f"Added {len(names)} cards.")
    _quiet_saves(lost)
    assert sum(r[1] for r in _state(lost)) == sum(r[1] for r in before) + len(names)
    lost.page.locator(".histtools button", has_text="Undo").click()
    lost.page.locator(".mtgbox:visible button.danger").click()
    _quiet_saves(lost)
    assert _state(lost) == before, lost.said()


def test_a_late_save_is_the_first_that_undo_takes_back(lost: Lost) -> None:
    _open(lost, Simic_Signet=["Ramp"], Cultivate=["Removal"], Explore=["Removal"])
    _late_save(lost, 3)
    _move(lost, "Explore", "Ramp")
    _quiet_saves(lost)
    _move(lost, NAME, "Artifact")
    _quiet_saves(lost)
    _move(lost, NAME, "Ramp")
    lost.note("this is what the deck shows now")
    lost.page.locator(".deck-toast button", has_text="Undo").click()
    _quiet_saves(lost)
    assert _cats(lost, NAME) == [(1, ["Artifact"])] and _cats(lost, "Explore") == [(1, ["Ramp"])]
    _undo(lost)
    _undo(lost)
    assert _cats(lost, NAME) == [(1, ["Removal"])] and _cats(lost, "Explore") == [(1, ["Removal"])]


def test_a_card_that_could_not_be_put_back_can_be_tried_again(lost: Lost) -> None:
    both = (NAME, "Explore")
    _remove_both(lost, *both)
    decks = lost.server.app.state.gateway.decks
    plain = decks.propose

    async def propose(sub: str, deck_id: str, changes: Any, **how: Any) -> Any:
        if any(ch["card_name"] == NAME and ch["action"] == "add" for ch in changes):
            raise DeckError("invalid", "No good.")
        return await plain(sub, deck_id, changes, **how)

    decks.propose = propose
    _undo(lost)
    lost.note(f"Undone in part. Change to {NAME} not saved: No good. Undo tries it again.")
    decks.propose = plain
    _undo(lost)
    lost.note("Undone.")
    assert [[r[1] for r in _rows(lost, name)] for name in both] == [[1], [1]]
    _undo(lost, "Redo")
    assert not lost.rows(NAME) and not lost.rows("Explore")
    _undo(lost)
    assert [[r[1] for r in _rows(lost, name)] for name in both] == [[1], [1]]


def test_a_card_that_never_comes_back_does_not_hold_up_the_undo(lost: Lost) -> None:
    counts = [r[1] for r in _rows(lost, RING)]
    _step(lost, RING, 1)
    _quiet_saves(lost)
    _remove_both(lost, NAME, "Explore")
    decks = lost.server.app.state.gateway.decks
    plain = decks.propose

    async def propose(sub: str, deck_id: str, changes: Any, **how: Any) -> Any:
        if any(ch["card_name"] == NAME and ch["action"] == "add" for ch in changes):
            raise DeckError("invalid", "No good.")
        return await plain(sub, deck_id, changes, **how)

    decks.propose = propose
    for _ in range(3):
        _undo(lost)
    assert [r[1] for r in _rows(lost, RING)] == counts and not lost.rows(NAME)


def test_redo_after_a_change_of_a_card_that_was_back_takes_only_the_rest(lost: Lost) -> None:
    both = (NAME, "Explore")
    _remove_both(lost, *both)
    _sleepy(lost, 1)
    _undo(lost)
    assert "Undone in part." in lost.said()
    back = next(name for name in both if lost.rows(name))
    _step(lost, back, 1)
    _quiet_saves(lost)
    for _ in range(2):
        _undo(lost)
        _undo(lost)
        assert [[r[1] for r in _rows(lost, name)] for name in both] == [[1], [1]], lost.said()
        _undo(lost, "Redo")
        _undo(lost, "Redo")
        assert [r[1] for name in both for r in _rows(lost, name)] == [2], lost.said()


def test_an_undo_cut_off_half_way_never_says_that_nothing_was_changed(lost: Lost) -> None:
    _all_picked(lost)
    _bulk(lost, "move")
    _quiet_saves(lost)
    seen: list[int] = []

    def take(route: Any) -> None:
        if '"undo"' in (route.request.post_data or ""):
            seen.append(1)
            if len(seen) == 2:
                route.abort("connectionreset")
                return
        route.continue_()

    lost.page.route(EDIT, take)
    _undo(lost)
    lost.note("Undone in part. The rest not saved: the connection was lost.")
    assert "nothing was changed" not in lost.said()


def test_a_partly_done_undo_keeps_the_redo_of_the_undo_before_it(lost: Lost) -> None:
    both = (NAME, "Explore")
    _remove_both(lost, *both)
    _step(lost, RING, 1)
    _quiet_saves(lost)
    counts = [r[1] for r in _rows(lost, RING)]
    _undo(lost)
    _sleepy(lost, 1)
    _undo(lost)
    assert "Undone in part." in lost.said()
    _undo(lost)
    _undo(lost, "Redo")
    assert not any(lost.rows(name) for name in both)
    _undo(lost, "Redo")
    assert [r[1] for r in _rows(lost, RING)] == counts


def test_undo_clears_what_the_bar_said_before(lost: Lost) -> None:
    _finishes(lost, "Normal", "Normal")
    _sleepy(lost, 2)
    _all_picked(lost)
    _set_finish(lost, "foil")
    poll(lost.page, lambda: "cards are saved." in _bar(lost).inner_text())
    _quiet_saves(lost)
    _undo(lost)
    lost.note("Undone.")
    assert "saved" not in _bar(lost).inner_text()


def _category_menu(lost: Lost, name: str) -> Any:
    kebab = lost.page.locator(f'.stack[data-group="{name}"] .stackhead .kebab')
    expect(kebab).to_have_count(1)
    kebab.scroll_into_view_if_needed()
    kebab.click()
    menu = lost.page.locator(".ctxmenu")
    menu.wait_for()
    return menu


def _delete_box(lost: Lost, name: str) -> Any:
    _category_menu(lost, name).get_by_role("menuitem", name="Delete").click()
    box = lost.page.locator(".mtgbox:visible")
    box.wait_for()
    return box


def test_delete_a_category_counts_the_cards_it_has_now(lost: Lost) -> None:
    _open(lost, Simic_Signet=["Ramp"], Cultivate=["Removal"], Explore=["Removal"])
    for name in (NAME, "Explore"):
        _move(lost, name, "Ramp")
        _quiet_saves(lost)
    box = _delete_box(lost, "Ramp")
    expect(box).to_contain_text("Its 3 cards")
    box.locator("button.danger").click()
    lost.note("Its 3 cards are")
    assert not [c for n in (NAME, SIGNET, "Explore") for c in _cats(lost, n) if "Ramp" in c[1]]


def test_delete_on_a_filtered_page_counts_the_cards_of_the_whole_deck(lost: Lost) -> None:
    _open(lost, Simic_Signet=["Ramp"], Cultivate=["Removal"], Explore=["Removal"])
    lost.rows(SIGNET)[0]["categories"] = ["Maybeboard", "Ramp"]
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text&q=sorcery", idle=False)
    for name in (NAME, "Explore"):
        _move(lost, name, "Ramp")
        _quiet_saves(lost)
    box = _delete_box(lost, "Ramp")
    expect(box).to_contain_text("2 of its 3 cards")
    box.locator("select").select_option("Removal", force=True)
    expect(box).to_contain_text("2 of its 3 cards")
    expect(box).to_contain_text("1 card stays out of the deck")
    box.locator("button.danger").click()
    lost.note("Its 3 cards are")


def test_a_category_renamed_elsewhere_is_named_before_it_is_deleted(lost: Lost) -> None:
    _open(lost, Cultivate=["Ramp"])
    box = _delete_box(lost, "Ramp")
    sent: list[dict[str, list[str]]] = []

    def take(route: Any) -> None:
        body = parse_qs(route.request.post_data or "")
        if body.get("action") != ["delete"]:
            route.continue_()
            return
        sent.append(body)
        if body.get("was_name") == ["Ramp"]:
            asks = {"ok": False, "needs_confirm": True, "name": "Mana", "title": "Delete “Mana”?"}
            route.fulfill(json={**asks, "text": "“Ramp” is called “Mana” now."})
        else:
            route.fulfill(status=422, json={"ok": False, "error": "invalid", "message": "Resting."})

    lost.page.route(re.compile("/decks/42/"), take)
    box.locator("button.danger").click()
    ask = lost.page.locator(".mtgbox:visible", has_text="is called “Mana” now")
    ask.locator("button.danger").click()
    poll(lost.page, lambda: len(sent) == 2)
    assert [body["was_name"] for body in sent] == [["Ramp"], ["Mana"]]
    lost.note("Resting.")
    assert _cats(lost, NAME) == [(1, ["Ramp"])]


def test_a_category_made_on_the_page_has_a_menu_and_can_be_deleted(lost: Lost) -> None:
    lost.page.locator(".addcat").click()
    lost.page.locator("input#catname").fill("Zebras")
    lost.page.locator("input#catname").press("Enter")
    lost.note("Added “Zebras”")
    _move(lost, NAME, "Zebras")
    _quiet_saves(lost)
    assert _cats(lost, NAME) == [(1, ["Zebras"])]
    box = _delete_box(lost, "Zebras")
    expect(box).to_contain_text("Its 1 card")
    expect(box.locator("select#catmove")).to_have_count(1)
    box.locator("button.danger").click()
    lost.note("Deleted “Zebras”.")
    assert "Zebras" not in str(_cats(lost, NAME))
    assert "Zebras" not in [c["name"] for c in lost.server.ark.decks[42]["categories"]]


def test_a_category_made_with_a_card_has_its_whole_menu(lost: Lost) -> None:
    ark = lost.server.ark
    plain = ark.apply_patch

    def apply_patch(deck: dict[str, Any], entries: Any, *args: Any) -> Any:
        done = plain(deck, entries, *args)
        deck["categories"].append(
            {
                "id": 70077,
                "name": "Zebras",
                "isPremier": False,
                "includedInDeck": True,
                "includedInPrice": True,
            }
        )
        return done

    ark.apply_patch = apply_patch
    menu = lost.menu(NAME)
    menu.get_by_role("menuitem", name="Move to").click()
    menu.get_by_role("menuitem", name="New category").click()
    lost.page.locator(".mtgbox input[type=text]:visible").fill("Zebras")
    lost.page.keyboard.press("Enter")
    poll(lost.page, lambda: _cats(lost, NAME) == [(1, ["Zebras"])])
    _quiet_saves(lost)
    menu = _category_menu(lost, "Zebras")
    expect(menu.get_by_role("menuitem", name="Rename")).to_have_count(1)
    expect(menu.get_by_role("menuitem", name="Delete")).to_have_count(1)


@pytest.mark.parametrize("to", ["Removal", ""], ids=["to another", "to none"])
def test_a_waiting_move_follows_a_category_that_is_deleted(lost: Lost, to: str) -> None:
    _open(lost, Cultivate=["Removal"], Simic_Signet=["Ramp"])
    net = Net(lost, ["hold"])
    lost.remove("Explore")
    net.wait()
    _move(lost, NAME, "Ramp")
    box = _delete_box(lost, "Ramp")
    expect(box).to_contain_text("Its 2 cards")
    box.locator("select#catmove").select_option(to, force=True)
    box.locator("button.danger").click()
    net.free()
    poll(lost.page, lambda: "Ramp" not in [c["name"] for c in lost.server.ark.decks[42]["categories"]])
    _quiet_saves(lost)
    lost.page.wait_for_timeout(1000)
    _quiet_saves(lost)
    for name in (NAME, SIGNET):
        assert "Ramp" not in str(_cats(lost, name)), lost.said()
        assert (to in str(_cats(lost, name))) is True


def test_the_add_box_marks_the_printing_that_is_chosen(lost: Lost) -> None:
    from .test_deck_saves_as_sent_browser import _printings

    _printings(lost)
    lost.page.evaluate("() => { window.opened = []; }")
    lost.page.evaluate(
        "() => { var open = window.MtgPrintPick.open; window.MtgPrintPick.open = function (o) {"
        " window.opened.push(o.pending); return open.call(this, o); }; }"
    )
    lost.page.locator("#quick").fill(RING)
    lost.page.locator("#quick").press("Enter")
    button = lost.page.locator("#ap-print")
    expect(button).to_be_enabled()
    poll(lost.page, lambda: "#" in button.inner_text())
    label = button.inner_text()
    button.click()
    lost.page.locator(".printpick.open").wait_for()
    pending = lost.page.evaluate("() => window.opened[0]")
    assert pending and str(pending["number"]) == re.search(r"#(\S+)", label)[1]


def test_the_edhplay_box_is_the_shared_box(lost: Lost) -> None:
    lost.page.evaluate("() => document.querySelector('a[data-edhplay]').click()")
    box = lost.page.locator(".mtgbox.edhplay-dialog")
    box.wait_for()
    go = box.locator(".acts a")
    expect(go).to_have_text("Copy and open EDHPlay.com")
    assert go.locator("svg").count() == 1
    lost.page.keyboard.press("Escape")
    expect(lost.page.locator(".edhplay-dialog")).to_have_count(0)


def test_the_filter_of_the_view_box_has_its_magnifier(lost: Lost) -> None:
    lost.page.set_viewport_size({"width": 390, "height": 800})
    lost.page.locator(".viewbtn").click()
    sheet = lost.page.locator(".viewsheet")
    field = sheet.locator(".ui-search")
    expect(field.locator("svg")).to_have_count(1)
    ends = sheet.evaluate(
        "(s) => [s.querySelector('.ui-search input'), s.querySelector('.switch .track')]"
        ".map((e) => Math.round(e.getBoundingClientRect().right))"
    )
    assert ends[0] == ends[1], ends
    inside = field.evaluate(
        "(f) => { var a = f.getBoundingClientRect(), b = f.querySelector('svg').getBoundingClientRect();"
        " return b.left > a.left && b.right < a.left + 40; }"
    )
    assert inside


@pytest.mark.parametrize("how", ["refused", "lost"])
def test_a_failed_add_to_the_binder_is_one_sentence(lost: Lost, how: str) -> None:
    def take(route: Any) -> None:
        if route.request.method != "POST":
            route.continue_()
        elif how == "lost":
            route.abort("connectionreset")
        else:
            route.fulfill(status=400, json={"ok": False, "error": "invalid"})

    lost.page.route(re.compile(r"/collection"), take)
    lost.menu(NAME).get_by_role("menuitem", name="Open card").click()
    lost.page.locator(".cardview.open button", has_text="Add to binder").click()
    said = lost.page.locator("#binder-said .msg")
    expect(said).to_have_text(
        f"It is not known whether “{NAME}” was added to your binder."
        if how == "lost"
        else f"“{NAME}” was not added to your binder. Try again."
    )
    assert lost.page.locator("#binder-said").get_attribute("style") is None


def test_a_lost_answer_is_told_in_two_halves(lost: Lost) -> None:
    lost.lose(EDIT, "html", keep_from_server=True)
    _step(lost, NAME, 1)
    lost.note("Quantity not saved: the gateway's answer could not be read; nothing was changed.")


def test_undo_on_an_old_page_keeps_a_newer_tag(lost: Lost) -> None:
    second = lost.page.context.new_page()
    open_page(second, f"{lost.server.base}/decks/42?view=text", idle=False)
    _step(lost, NAME, 1)
    lost.note("Saved.")
    _quiet_saves(lost)
    other = Lost(lost.server, second)
    _move(other, NAME, "Artifact")
    _quiet_saves(other)
    _step(other, NAME, 1)
    _quiet_saves(other)
    poll(lost.page, lambda: lost.count(NAME) == 3)
    _undo(lost)
    assert _cats(lost, NAME) == [(2, ["Artifact"])]
    _undo(lost, "Redo")
    assert _cats(lost, NAME) == [(3, ["Artifact"])]
