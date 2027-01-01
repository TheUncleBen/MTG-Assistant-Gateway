from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.responses import JSONResponse, Response

from mtg_gateway import packages, saves
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decks import (
    CATEGORY_NOT_BACK,
    MAX_RESTORE_ENTRIES,
    _applied_words,
    _settings_words,
    restore_rows,
    row_line,
)

from .fake_archidekt import FakeArchidekt
from .test_account_actions import _browser_apply
from .test_decks_and_proxy import Stack, call, linked_user, structured
from .test_fixall_g2_points_for_g4 import _card
from .test_fixall_g4_plans import _twin
from .test_fixall_g4_points import SUB, _request, _row
from .test_packages import _new_package

ASKED = {
    "label": {"action": "set_label", "label": "Lend", "color": "#112233"},
    "category": {"action": "set_category", "category": "Draw"},
    "finish": {"action": "set_finish", "finish": "etched"},
}


def _turn(row: dict[str, Any], change: str) -> None:
    if change == "finish":
        row["modifier"] = "Foil"
    else:
        row["card"].update(id=9001998, collectorNumber="77", edition={"editioncode": "plst"})


@pytest.mark.parametrize("applied_at_once", [False, True])
@pytest.mark.parametrize(
    ("asked", "change"),
    [("label", "finish"), ("category", "finish")] + [(asked, "printing") for asked in ASKED],
)
async def test_a_waiting_change_names_its_row_as_it_is_now(
    stack: Stack, asked: str, change: str, applied_at_once: bool
) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1, modifier="Normal")
    _twin(ark, "Sol Ring", categories=["Ramp"], quantity=2)
    ark.bump(42)
    here = {"card_name": "Sol Ring", "relation_id": first["id"], **ASKED[asked]}
    p = await decks.propose(SUB, "42", [here], row_flags=True)
    old = p["diff"]
    new = "Foil" if change == "finish" else "PLST 77"
    assert new not in old and "(the row " in old, old
    _turn(first, change)
    ark.decks[42]["updatedAt"] = "2026-11-03T00:00:00Z"
    if applied_at_once:
        await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    else:
        decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
        assert decks.describe(SUB, p["proposal_id"])["status"] == "updated"
    now = decks.db.get_proposal(p["proposal_id"], SUB)
    assert new in now["diff_text"] and new in now["rows"][0]["row"], now["diff_text"]
    assert now["diff_text"].partition(")")[2] == old.partition(")")[2] and now["version"] == 1


async def test_a_row_that_got_a_twin_is_named(stack: Stack) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1)
    here = {"card_name": "Sol Ring", "relation_id": first["id"], **ASKED["label"]}
    p = await decks.propose(SUB, "42", [here], row_flags=True)
    assert "(the row " not in p["diff"]
    _twin(ark, "Sol Ring", categories=["Draw"], modifier="Foil", quantity=1)
    ark.bump(42)
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    now = decks.describe(SUB, p["proposal_id"])
    assert now["status"] == "updated" and "(the row " in now["diff"] and "in Ramp" in now["diff"], now["diff"]


def _lands(monkeypatch: pytest.MonkeyPatch, *counts: int) -> list[dict[str, Any]]:
    monkeypatch.setattr(packages, "block_of", lambda deck: {})
    deck = SimpleNamespace(id=1, format="commander", cards=[], is_commander=lambda c: False)
    cards = [_card("Forest", n, "Basic") for n in counts] + [_card("Sol Ring", 120)]
    package = SimpleNamespace(id=2, name="Lands", in_deck=lambda c: True, cards=cards)
    return packages.adds(deck, package)[1]


@pytest.mark.parametrize("counts", [(99,), (100,), (198,), (250,), (60, 60), (99, 1), (150, 150)])
def test_every_copy_of_a_basic_land_in_a_package_is_added(
    monkeypatch: pytest.MonkeyPatch, counts: tuple[int, ...]
) -> None:
    changes = _lands(monkeypatch, *counts)
    lands = [c["quantity"] for c in changes if c["card_name"] == "Forest"]
    assert sum(lands) == sum(counts) and all(1 <= n <= 99 for n in lands), lands
    assert len(lands) == -(-sum(counts) // 99)
    assert [c["quantity"] for c in changes if c["card_name"] == "Sol Ring"] == [1]


@pytest.mark.parametrize("path", ["/decks/api/add", "/collection/api/lists/add", "/collection/api/add/"])
async def test_only_the_binders_own_add_waits_its_turn(path: str) -> None:
    answers, go = saves.Answers(), asyncio.Event()

    async def work() -> Response:
        await go.wait()
        return JSONResponse({"ok": True})

    running = [asyncio.ensure_future(answers.once(SUB, _request(f"a{n}", path), work)) for n in range(6)]
    await asyncio.sleep(0.01)
    go.set()
    assert {r.status_code for r in await asyncio.gather(*running)} == {200}


@pytest.mark.parametrize(("name", "counts"), [("Forest", (250,)), ("Swamp", (150, 150)), ("Swamp", (100,))])
async def test_a_package_of_many_basic_lands_is_applied_whole(
    stack: Stack, name: str, counts: tuple[int, ...]
) -> None:
    token = await linked_user(stack)
    made = await _browser_apply(
        stack.h, (await _new_package(stack, token, decklist_text="1 Opt"))["proposal_id"]
    )
    pkg_id = int(made["result"]["deck_id"])
    land = next(c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Forest")
    cards = []
    for n, count in enumerate(counts):
        card = copy.deepcopy(land)
        card.update(id=880100 + n, quantity=count, categories=[["Land", "Ramp"][n]])
        if name != "Forest":
            card["card"].update(id=9004100, collectorNumber="278")
            card["card"]["oracleCard"].update(name=name, colorIdentity=[])
        card["card"]["oracleCard"]["superTypes"] = ["Basic"]
        cards.append(card)
    stack.ark.decks[pkg_id]["cards"] = cards
    decks = stack.gw.decks

    async def copies() -> int:
        return (await decks.get_own_deck(SUB, "42")).counts_by_name().get(name, 0)

    had = await copies()
    args = {"deck_id": "42", "package_id": str(pkg_id), "skip_existing": False}
    p = structured(await call(stack.h, token, "propose_add_package", args))
    assert p["ok"], p
    package = next(r for r in p["rows"] if r["kind"] == "package")
    assert package["cards"] == [name] and f"{sum(counts)} cards" in package["text"], package
    done = await _browser_apply(stack.h, p["proposal_id"])
    assert done["state"] == "applied" and done["result"]["verified"] is True, done
    assert await copies() == had + sum(counts)


@pytest.mark.parametrize("rows", [76, 100, 150])
@pytest.mark.parametrize("anew", [False, True])
@pytest.mark.parametrize("moved", [("categories",), ("modifier",), ("categories", "modifier")])
def test_a_restore_writes_a_moved_row_once(moved: tuple[str, ...], anew: bool, rows: int) -> None:
    body = FakeArchidekt().decks[42]
    some = body["cards"]
    body["cards"] = []
    for i in range(rows):
        card = copy.deepcopy(some[i % len(some)])
        card["id"], card["card"]["id"] = 5000 + i, 60000 + i
        card["card"]["oracleCard"]["name"] = f"Card {i}"
        body["cards"].append(card)
    now = copy.deepcopy(body)
    for card in now["cards"]:
        card["id"] += 90000 if anew else 0
        card.update({k: {"categories": ["Moved"], "modifier": "Etched"}[k] for k in moved})
    payload, _lines = restore_rows(parse_deck(body), parse_deck(now))
    assert len(payload) == rows <= MAX_RESTORE_ENTRIES


async def test_a_snapshot_with_many_copies_in_a_row_makes_a_new_deck(stack: Stack) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    _row(ark, "Forest")["quantity"] = 250
    p = await decks.propose(SUB, "42", [{"action": "remove", "card_name": "Cultivate"}])
    done = await decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    ark.decks.pop(42)
    made = await decks.propose_deck_from_snapshot(SUB, done["result"]["snapshot_id"])
    out = await decks.apply(SUB, made["proposal_id"], via="browser", version=1)
    cards = ark.decks[int(out["result"]["deck_id"])]["cards"]
    lands = [c["quantity"] for c in cards if c["card"]["oracleCard"]["name"] == "Forest"]
    assert sum(lands) == 250


@pytest.mark.parametrize("name", ["Ramp", "Maybeboard"])
@pytest.mark.parametrize("premier", [False, True])
@pytest.mark.parametrize("in_deck", [False, True])
@pytest.mark.parametrize("in_price", [False, True])
def test_the_sentence_for_a_category_names_each_switch_once(
    name: str, premier: bool, in_deck: bool, in_price: bool
) -> None:
    state = {"name": name, "isPremier": premier, "includedInDeck": in_deck, "includedInPrice": in_price}
    said = CATEGORY_NOT_BACK.format(name=name, what=_settings_words(state))
    side = name == "Maybeboard"
    words = ["Premier on"] if premier else []
    words += [f"Not in deck {'off' if in_deck else 'on'}"] if in_deck is side else []
    words += [f"Not in price {'off' if in_price else 'on'}"] if in_price is side else []
    start = f"Category “{name}”: the new deck starts with its usual settings."
    assert said == f"{start} Set on its Categories page: {', '.join(words)}."


@pytest.mark.parametrize("which", [0, 1])
async def test_of_two_equal_rows_only_the_changed_one_gets_new_words(stack: Stack, which: int) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1, modifier="Normal")
    rows = [first, _twin(ark, "Sol Ring", categories=["Ramp"], quantity=1, modifier="Normal")]
    ark.bump(42)
    asked = [{"card_name": "Sol Ring", "relation_id": r["id"], **ASKED["label"]} for r in rows]
    p = await decks.propose(SUB, "42", asked, row_flags=True)
    for finish in ("Foil", "Etched"):
        rows[which]["modifier"] = finish
        ark.decks[42]["updatedAt"] = f"2026-11-03T00:00:0{len(finish)}Z"
        decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
        now = decks.db.get_proposal(p["proposal_id"], SUB)
        said = now["diff_text"].split("\n")
        assert said == [row_line(r) for r in now["rows"]] and len(said) == 2
        assert finish in said[which] and "Normal" in said[1 - which], said


async def test_a_held_change_names_its_row_as_it_is_now(stack: Stack) -> None:
    await linked_user(stack)
    decks, ark = stack.gw.decks, stack.ark
    first = _row(ark, "Sol Ring")
    first.update(categories=["Ramp"], quantity=1, modifier="Normal")
    _twin(ark, "Sol Ring", categories=["Ramp"], quantity=2)
    ark.bump(42)
    here = {"card_name": "Sol Ring", "relation_id": first["id"], **ASKED["label"]}
    p = await decks.propose(SUB, "42", [here], row_flags=True)
    assert decks.db.set_hold(p["proposal_id"], SUB, "replaces:gone")
    _turn(first, "finish")
    ark.decks[42]["updatedAt"] = "2026-11-03T00:00:00Z"
    decks.recheck_waiting(SUB, await decks.get_own_deck(SUB, "42"))
    now = decks.db.get_proposal(p["proposal_id"], SUB)
    assert now["status"] == "held" and "Foil" in now["diff_text"], now["diff_text"]


@pytest.mark.parametrize("read_back", [True, False])
def test_the_row_of_a_removed_card_has_one_name(read_back: bool) -> None:
    words = _applied_words("action", {"action": "purge_removed"}, {"verified": read_back})
    assert "row of the card you removed" in words
    assert "removed card's row" not in words


async def test_the_note_on_the_apply_setting_names_the_page_as_the_menu_does(stack: Stack) -> None:
    note = stack.gw.decks.mode_info(SUB)["approval_mode_note"]
    assert note.endswith("The user sets it for each assistant on Assistants (Account).")


def test_the_import_page_of_the_docs_says_what_a_binder_csv_leaves_out() -> None:
    text = " ".join((Path(__file__).parent.parent / "docs/EXPORT-IMPORT.md").read_text().split())
    assert (
        "does not read its tags or price paid; the result says for how many lines they were left out." in text
    )
