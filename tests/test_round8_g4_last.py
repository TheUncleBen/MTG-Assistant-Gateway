from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_module
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decklist import DecklistError, parse_decklist
from mtg_gateway.decks import BROWSER_CLIENT, DeckError, current_client

from .conftest import COLLECTION, Stack, stack_with
from .fake_archidekt import PRINTINGS
from .test_decks_and_proxy import Browser, linked_user
from .test_folder_move_delete import SUB, _setup
from .test_forge import FakeForge, _ran
from .test_forge_jobs import _service
from .test_round8_g4_fifth import boards, rows_of
from .test_round8_g4_restore import stop_at
from .test_round8_g4_rows import OPT, TO, apply, own_rows, propose, second_row

stack_options = stack_with(COLLECTION)


def told(label: str) -> list[dict[str, Any]]:
    tag = {"label": label, "color": "#ff0000"}
    return [{"action": "set_label", "name": "Forest", **tag}, {"action": "add", "name": "Opt", **tag}]


@pytest.mark.parametrize("only_add", [True, False])
async def test_a_waiting_add_gets_the_new_spelling_of_its_tag(stack: Stack, only_add: bool) -> None:
    token = await linked_user(stack)
    first = await propose(stack, token, told("Buy")[only_add:])
    made = await propose(stack, token, told("BUY")[only_add:])
    assert made["proposal_id"] == first["proposal_id"] and "Already in" not in made.get("note", "")
    await apply(stack, made["proposal_id"])
    assert [(c["label"], c["quantity"]) for c in rows_of(stack, "Opt")] == [("BUY,#ff0000", 1)]
    assert only_add or {c["label"] for c in rows_of(stack, "Forest")} == {"BUY,#ff0000"}


async def test_an_add_keeps_the_spelling_that_another_waiting_card_has(stack: Stack) -> None:
    token = await linked_user(stack)
    await propose(stack, token, told("Buy"))
    made = await propose(stack, token, told("BUY")[1:])
    await apply(stack, made["proposal_id"])
    assert {c["label"] for n in ("Opt", "Forest") for c in rows_of(stack, n)} == {"Buy,#ff0000"}


def three_rows(stack: Stack) -> int:
    boards(stack, Maybeboard=False, Sideboard=False)
    second_row(stack, label="", customCmc=7)
    main, side = own_rows(stack)
    main.update(categories=["Ramp"], customCmc=4)
    side.update(categories=["Sideboard"], customCmc=0)
    return int(side["id"])


def shown(stack: Stack) -> list[tuple[Any, ...]]:
    return sorted((c["id"], c["quantity"], tuple(c["categories"]), c["customCmc"]) for c in own_rows(stack))


async def stopped_then_rest(stack: Stack, asked: list[dict[str, Any]], step: int) -> None:
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await decks.propose(sub, "42", asked, row_flags=True)
    usual, _seen = stop_at(stack, step, False)
    with pytest.raises(DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = usual
    rest = await decks.propose_rest(sub, made["proposal_id"])
    await decks.apply(sub, rest["proposal_id"], via="browser")


async def test_the_rest_keeps_the_mana_value_of_a_row_that_moved_boards(stack: Stack) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    row = {"card_name": "Sol Ring", "relation_id": three_rows(stack), "zone": "side"}
    asked = [
        {"action": "set_category", **row, "categories": ["Draw"]},
        {"action": "set_mana_value", "card_name": "Sol Ring", "mana_value": None},
        {"action": "add", "card_name": "Opt"},
    ]
    await stopped_then_rest(stack, asked, 2)
    assert [s[2:] for s in shown(stack)] == [(("Ramp",), None), (("Draw",), 0)]
    assert len(rows_of(stack, "Opt")) == 1


@pytest.mark.parametrize("step", [1, 2])
async def test_the_rest_keeps_the_category_of_a_row_that_moved_boards(stack: Stack, step: int) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    three_rows(stack)
    second_row(stack, id=90003, categories=["Maybeboard"], label="")
    own_rows(stack)[0]["id"] = 90009
    stack.ark.decks[42]["cards"].sort(key=lambda c: int(c["id"]))
    asked = [
        {"action": "set_category", "card_name": "Sol Ring", "zone": "side", "categories": ["Draw"]},
        {"action": "set_category", "card_name": "Sol Ring", "categories": ["Draw", "Ramp"]},
    ]
    await stopped_then_rest(stack, asked, step)
    assert [s[2] for s in shown(stack)] == [("Draw",), ("Draw",), ("Draw", "Ramp")]


def unanswered(stack: Stack, after: int = 0) -> tuple[Any, list[httpx.Request]]:
    usual, kept, seen = stack.ark.transport.handler, [], [0]

    def late(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/42/modifyCards" in req.url.path and not kept:
            seen[0] += 1
            if seen[0] <= after:
                return usual(req)
            kept.append(req)
            raise httpx.ReadTimeout("late", request=req)
        return usual(req)

    stack.ark.transport.handler = late
    return usual, kept


async def test_a_change_that_arrives_late_is_told_and_not_sent_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_module, "EDIT_REREAD_DELAY", 0.001)
    token = await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await propose(stack, token, [OPT])
    usual, kept = unanswered(stack)
    with pytest.raises(DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = usual
    usual(kept[0])
    for _ in range(2):
        with pytest.raises(DeckError, match="Archidekt took this change after all"):
            await decks.apply(sub, made["proposal_id"], via="browser")
    b = Browser(stack.h)
    await b.login()
    assert (
        "Archidekt took this change after all" in (await b.http.get(f"/proposals/{made['proposal_id']}")).text
    )
    assert [c["quantity"] for c in rows_of(stack, "Opt")] == [1]
    kept_row = stack.gw.db.get_proposal(made["proposal_id"], sub)
    more = await decks.amend(
        sub, made["proposal_id"], [{"action": "add", "card_name": "Opt"}], version=kept_row["version"]
    )
    await decks.apply(sub, more["proposal_id"], via="browser")
    assert sum(c["quantity"] for c in rows_of(stack, "Opt")) == 2


class BrokenForge(FakeForge):
    def handler(self, request: httpx.Request) -> httpx.Response:
        done = super().handler(request)
        if request.method == "POST" and request.url.path == "/jobs":
            return httpx.Response(504, text="<html>Gateway Timeout</html>")
        return done


async def test_an_error_page_to_a_start_says_games_may_be_running(tmp_path: Path) -> None:
    _, reports = _service(tmp_path, BrokenForge())
    said = str((await _ran(reports, "alice", "42", games=300, options={"seed": 1}))["forge"]["error"])
    assert "may be running there" in said and "no Forge games were played" not in said


@pytest.mark.parametrize(
    ("line", "want"),
    [
        ("1 Sol Ring (c21) 263*F*", ("Sol Ring", "c21", "263", "Foil")),
        ("1 Opt (inv) 64**E*", ("Opt", "inv", "64*", "Etched")),
        ("B.F.M. (Big Furry Monster)", ("B.F.M. (Big Furry Monster)", "", "", "")),
        ("B.F.M. (Big Furry Monster, Right Side)", ("B.F.M. (Big Furry Monster, Right Side)", "", "", "")),
        ("Erase (Not the Urza's Legacy One)", ("Erase (Not the Urza's Legacy One)", "", "", "")),
    ],
)
def test_a_list_line_is_read(line: str, want: tuple[str, ...]) -> None:
    (card,) = parse_decklist(line)
    assert (card.name, card.set_code, card.collector_number, card.finish) == want


def test_other_brackets_without_a_number_are_still_named() -> None:
    with pytest.raises(DecklistError, match="could not read line"):
        parse_decklist("Mana curve (avg 2.3)")


async def test_the_line_about_the_commander_is_not_counted_as_a_row(stack: Stack) -> None:
    await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    current_client.set(BROWSER_CLIENT)
    lead = next(c for c in parse_deck(stack.ark.decks[42]).cards if "Commander" in c.categories)
    made = await decks.propose(
        sub, "42", [{"action": "remove", "card_name": lead.name}, {"action": "add", "card_name": "Opt"}]
    )
    rows = stack.gw.db.get_proposal(made["proposal_id"], sub)["rows"]
    assert "commander" in {r["kind"] for r in rows}
    assert decks_module.modes.rows_touched(rows) == 2


async def test_the_backup_folders_box_starts_with_the_reason(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    backup = next(f for f in stack.ark.folders["alice"] if f["id"] == ids["backup"])
    backup["name"] = "Old copies"
    stack.h.app.state.gateway.db.record_backup_folder(SUB, ids["backup"])
    current_client.set(BROWSER_CLIENT)
    with pytest.raises(DeckError) as exc:
        await stack.gw.decks.folder_contents(SUB, ids["backup"])
    assert str(exc.value).startswith("The gateway keeps the backup copies of your decks in this folder")


def test_the_delete_box_says_what_can_be_done() -> None:
    assert decks_module.DELETE_KEPT_NOTE == (
        "Archidekt has no undo for a deleted deck. A snapshot stays under History, and History can make a "
        "new deck from it."
    )


@pytest.mark.parametrize(
    "change",
    [
        {"action": "set_label", "label": "Mine", "color": "#0000ff"},
        {"action": "set_mana_value", "mana_value": 7},
        {"action": "set_finish", "finish": "foil"},
        {"action": "set_companion", "companion": True},
    ],
)
async def test_a_row_that_is_right_already_is_not_counted(stack: Stack, change: dict[str, Any]) -> None:
    await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    current_client.set(BROWSER_CLIENT)
    done = {"label": "Mine,#0000ff", "customCmc": 7, "modifier": "Foil", "companion": True}
    second_row(stack, **done)
    second_row(stack, id=90003)
    own_rows(stack)[-1].update(label="", customCmc=None, modifier="Normal", companion=False)
    made = await decks.propose(sub, "42", [{**change, "card_name": "Sol Ring"}], row_flags=True)
    rows = stack.gw.db.get_proposal(made["proposal_id"], sub)["rows"]
    assert decks_module.modes.rows_touched([r for r in rows if r["kind"] != "card_note"]) == 2


@pytest.mark.parametrize("how", ["one row", "one of two", "one has it"])
@pytest.mark.parametrize("again", ["try again", "the rest"])
async def test_a_new_printing_that_arrives_late_is_not_added_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, how: str, again: str
) -> None:
    monkeypatch.setattr(decks_module, "EDIT_REREAD_DELAY", 0.001)
    token = await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    first = own_rows(stack)[0]
    first["quantity"] = 2
    if how != "one row":
        second_row(stack, quantity=1)
    if how == "one has it":
        card = next(
            p for p in PRINTINGS if p["edition"]["editioncode"] == "sld" and p["collectorNumber"] == "1075"
        )
        own_rows(stack)[1]["card"] = copy.deepcopy(card)
    change = {**TO} if how == "one has it" else {**TO, "relation_id": first["id"]}
    asked = [change] if again == "try again" else [OPT, change]
    made = await propose(stack, token, asked)
    usual, kept = unanswered(stack, 0 if again == "try again" else 1)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    if again == "the rest":
        current_client.set(BROWSER_CLIENT)
        made = await decks.propose_rest(sub, made["proposal_id"])
    assert len(kept) == 1
    usual(kept[0])
    landed = sum(c["quantity"] for c in own_rows(stack))
    with pytest.raises(DeckError, match="of that printing in the deck already"):
        await decks.apply(sub, made["proposal_id"], via="browser")
    assert sum(c["quantity"] for c in own_rows(stack)) == landed


@pytest.mark.parametrize("into", ["deck", "maybeboard"])
async def test_the_rest_keeps_the_printing_of_a_row_that_moved_boards(stack: Stack, into: str) -> None:
    await linked_user(stack)
    current_client.set(BROWSER_CLIENT)
    three_rows(stack)
    main, side = own_rows(stack)
    side["card"] = copy.deepcopy(next(p for p in PRINTINGS if p["collectorNumber"] == "1074"))
    side["modifier"] = "Etched"
    new = {"action": "set_printing", "card_name": "Sol Ring", "set_code": "sld", "collector_number": "1075"}
    move = {"action": "set_category", "card_name": "Sol Ring"}
    asked = (
        [{**new, "finish": "foil"}, {**move, "zone": "side", "categories": ["Draw"]}]
        if into == "deck"
        else [{**new, "zone": "side", "finish": "foil"}, {**move, "categories": ["Maybeboard"]}]
    )
    await stopped_then_rest(stack, asked, 1)
    other = ("1074", "Etched") if into == "deck" else (str(main["card"]["collectorNumber"]), "Normal")
    assert sorted((c["card"]["collectorNumber"], c["modifier"]) for c in own_rows(stack)) == sorted(
        [("1075", "Foil"), other]
    )


async def test_a_late_change_is_still_told_after_a_press_that_could_not_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(decks_module, "EDIT_REREAD_DELAY", 0.001)
    token = await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    made = await propose(stack, token, [OPT])
    usual, kept = unanswered(stack)
    with pytest.raises(DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = lambda req: httpx.Response(503, json={"detail": "busy"})
    with pytest.raises(DeckError):
        await decks.apply(sub, made["proposal_id"], via="browser")
    stack.ark.transport.handler = usual
    usual(kept[0])
    with pytest.raises(DeckError, match="Archidekt took this change after all") as told_so:
        await decks.apply(sub, made["proposal_id"], via="browser")
    assert "Amend it" not in str(told_so.value)


async def test_a_new_commander_counts_every_row_it_touches(stack: Stack) -> None:
    await linked_user(stack)
    decks, sub = stack.gw.decks, stack.h.idp.user["sub"]
    current_client.set(BROWSER_CLIENT)
    second_row(stack)
    made = await decks.propose(sub, "42", [{"action": "set_commander", "card_name": "Sol Ring"}])
    rows = stack.gw.db.get_proposal(made["proposal_id"], sub)["rows"]
    assert decks_module.modes.rows_touched(rows) == 3


async def test_an_add_apart_from_a_waiting_tag_takes_its_spelling(stack: Stack) -> None:
    token = await linked_user(stack)
    tag = {"name": "Forest", "color": "#ff0000"}
    for change in ({"action": "set_label", "label": "Buy"}, {"action": "add", "label": "BUY"}):
        made = await propose(stack, token, [{**tag, **change}])
    row = stack.gw.db.get_proposal(made["proposal_id"], stack.h.idp.user["sub"])
    assert [(c["action"], c["label"]) for c in row["changes"]] == [("add", "Buy")]
