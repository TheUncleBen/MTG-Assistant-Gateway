from __future__ import annotations

import copy
import json
import os
import random
from typing import Any

import pytest

from .conftest import COLLECTION, Stack, stack_with
from .test_browse_collection import api, linked
from .test_decks_and_proxy import mcp_token

stack_options = stack_with(COLLECTION)

NAME = "Cultivate"


def _rows(st: Stack, name: str = NAME) -> list[dict[str, Any]]:
    return [c for c in st.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]


async def _save(b: Any, *changes: dict[str, Any], **more: Any) -> dict[str, Any]:
    r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": list(changes), "confirmed": True, **more})
    assert r.status_code == 201, r.text
    return r.json()


async def _undo(b: Any, *ids: str, **more: Any) -> list[dict[str, Any]]:
    out = []
    for pid in reversed(ids):
        while True:
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": pid, "confirmed": True, **more})
            d = r.json()
            out.append(d)
            if r.status_code != 201 or not d["undone"]["more"]:
                break
    return out


async def test_undo_and_redo_many_times_end_where_they_began(stack: Stack) -> None:
    b = await linked(stack)
    try:
        rel = _rows(stack)[0]["id"]
        first = await _save(
            b,
            {"action": "set_category", "card_name": NAME, "relation_id": rel, "category": "Ramp"},
        )
        last = await _save(b, {"action": "remove", "card_name": NAME, "relation_id": rel, "seen": 1})
        past, future = [[first["proposal_id"]], [last["proposal_id"]]], []
        for _ in range(4):
            assert not _rows(stack)
            for _ in range(2):
                done = (await _undo(b, *past.pop()))[-1]["undone"]
                assert not done["changed"] and not done["gone"] and not done["nothing"]
                future.append(done["receipts"])
            row = _rows(stack)
            assert [(r["quantity"], r["categories"] or []) for r in row] == [(1, [])]
            for _ in range(2):
                done = (await _undo(b, *future.pop()))[-1]["undone"]
                past.append(done["receipts"])
    finally:
        await b.aclose()


async def test_undo_takes_off_only_the_copies_it_put_in(stack: Stack) -> None:
    b = await linked(stack)
    try:
        saved = await _save(b, {"action": "add", "card_name": NAME, "quantity": 2})
        assert _rows(stack)[0]["quantity"] == 3
        _rows(stack)[0]["quantity"] = 7
        done = (await _undo(b, saved["proposal_id"]))[-1]["undone"]
        assert _rows(stack)[0]["quantity"] == 5
        assert done["extra"] == [{"name": NAME, "n": 4}] or done["extra"] == []
        (await _undo(b, *done["receipts"]))[-1]
        assert _rows(stack)[0]["quantity"] == 7
    finally:
        await b.aclose()


async def test_undo_keeps_a_field_that_was_changed_since_and_names_the_card(stack: Stack) -> None:
    b = await linked(stack)
    try:
        rel, other = _rows(stack)[0]["id"], _rows(stack, "Explore")[0]["id"]
        saved = await _save(
            b,
            {"action": "set_category", "card_name": NAME, "relation_id": rel, "category": "Ramp"},
            {"action": "set_category", "card_name": "Explore", "relation_id": other, "category": "Ramp"},
        )
        _rows(stack)[0]["categories"] = ["Land"]
        done = (await _undo(b, saved["proposal_id"]))[-1]["undone"]
        assert done["changed"] == [NAME] and not done["nothing"]
        assert _rows(stack)[0]["categories"] == ["Land"]
        assert not _rows(stack, "Explore")[0]["categories"]
    finally:
        await b.aclose()


async def test_undo_finds_a_row_that_got_a_new_number(stack: Stack) -> None:
    b = await linked(stack)
    try:
        rel = _rows(stack)[0]["id"]
        saved = await _save(
            b, {"action": "set_category", "card_name": NAME, "relation_id": rel, "category": "Ramp"}
        )
        _rows(stack)[0]["id"] = 9900
        moved = await _save(
            b, {"action": "set_quantity", "card_name": NAME, "relation_id": 9900, "quantity": 2, "seen": 1}
        )
        assert (await _undo(b, moved["proposal_id"]))[-1]["undone"]["nothing"] is False
        assert (await _undo(b, saved["proposal_id"]))[-1]["undone"]["nothing"] is False
        assert [(r["id"], r["quantity"], r["categories"] or []) for r in _rows(stack)] == [(9900, 1, [])]
    finally:
        await b.aclose()


async def test_undo_guesses_no_new_number_when_two_rows_came_from_elsewhere(stack: Stack) -> None:
    b = await linked(stack)
    try:
        rel = _rows(stack)[0]["id"]
        saved = await _save(
            b,
            {
                "action": "set_label",
                "card_name": NAME,
                "relation_id": rel,
                "label": "Want",
                "color": "#37d67a",
            },
        )
        own = _rows(stack)[0]
        stack.ark.decks[42]["cards"].append({**copy.deepcopy(own), "id": 7001})
        own.update(id=7002, quantity=2)
        d = (await _undo(b, saved["proposal_id"]))[-1]
        assert d["ok"] is False and "changed somewhere else" in d["message"]
        assert [r["label"].split(",")[0] for r in _rows(stack)] == ["Want", "Want"]
    finally:
        await b.aclose()


async def test_a_new_number_is_known_by_how_the_row_looked_last(stack: Stack) -> None:
    b = await linked(stack)
    try:
        row = _rows(stack)[0]
        row["card"]["options"] = ["Normal", "Foil"]
        at = {"card_name": NAME, "relation_id": row["id"]}
        plus = await _save(b, {"action": "set_quantity", **at, "quantity": 2, "seen": 1})
        await _save(b, {"action": "set_finish", **at, "finish": "foil"})
        _rows(stack)[0].update(id=7002, modifier="Normal")
        d = (await _undo(b, plus["proposal_id"]))[-1]
        assert d["ok"] is False and _rows(stack)[0]["quantity"] == 2
    finally:
        await b.aclose()


async def test_a_removed_row_comes_back_beside_an_alike_row_of_someone_else(stack: Stack) -> None:
    b = await linked(stack)
    try:
        own = _rows(stack)[0]
        twin = {**copy.deepcopy(own), "id": 7002}
        stack.ark.decks[42]["cards"].append(twin)
        saved = await _save(b, {"action": "remove", "card_name": NAME, "relation_id": 7002, "seen": 1})
        done = (await _undo(b, saved["proposal_id"]))[-1]["undone"]
        new = done["numbers"]["7002"]
        assert sorted(r["id"] for r in _rows(stack)) == sorted([own["id"], new])
        again = (await _undo(b, *done["receipts"]))[-1]["undone"]
        assert [r["id"] for r in _rows(stack)] == [own["id"]] and not again["nothing"]
    finally:
        await b.aclose()


async def test_a_late_undo_can_be_sent_again_without_doing_it_twice(stack: Stack) -> None:
    b = await linked(stack)
    try:
        saved = await _save(b, {"action": "add", "card_name": NAME, "quantity": 2})
        stack.ark.timeout_card_writes = True
        d = (await _undo(b, saved["proposal_id"]))[-1]
        stack.ark.timeout_card_writes = False
        assert d["ok"] is True and d["undone"]["receipts"], d
        again = (await _undo(b, saved["proposal_id"]))[-1]["undone"]
        assert _rows(stack)[0]["quantity"] == 1 and again["changes"] == []
        await _undo(b, *d["undone"]["receipts"])
        assert _rows(stack)[0]["quantity"] == 3
    finally:
        await b.aclose()


async def test_a_late_undo_of_two_cards_after_a_redo_puts_neither_in_twice(stack: Stack) -> None:
    b = await linked(stack)
    try:
        both = [
            {"action": "remove", "card_name": name, "relation_id": _rows(stack, name)[0]["id"], "seen": 1}
            for name in (NAME, "Explore")
        ]
        saved = await _save(b, *both)
        undone = (await _undo(b, saved["proposal_id"]))[-1]["undone"]["receipts"]
        redone = (await _undo(b, *undone))[-1]["undone"]["receipts"]
        assert not _rows(stack) and not _rows(stack, "Explore")
        stack.ark.timeout_card_writes = True
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": redone[-1], "confirmed": True})
        stack.ark.timeout_card_writes = False
        assert r.json()["undone"]["more"] is True and r.json()["undone"]["joined"] == [], r.text
        await _undo(b, redone[-1])
        assert [[r["quantity"] for r in _rows(stack, name)] for name in (NAME, "Explore")] == [[1], [1]]
    finally:
        await b.aclose()


async def test_undo_moves_a_count_by_the_difference(stack: Stack) -> None:
    b = await linked(stack)
    try:
        row = _rows(stack)[0]
        at = {"card_name": NAME, "relation_id": row["id"]}

        async def count(was: int, now: int) -> str:
            row["quantity"] = was
            saved = await _save(b, {"action": "set_quantity", **at, "quantity": now, "seen": was})
            return saved["proposal_id"]

        minus = await count(3, 2)
        row["quantity"] = 3
        assert (await _undo(b, minus))[-1]["undone"]["receipts"] and row["quantity"] == 4

        plus = await count(3, 4)
        row["quantity"] = 3
        d = (await _undo(b, plus))[-1]["undone"]
        assert d["before"] == [NAME] and d["nothing"] is True and not d["receipts"]
        assert row["quantity"] == 3

        row["quantity"] = 2
        added = (await _save(b, {"action": "add", "card_name": NAME, "quantity": 2}))["proposal_id"]
        row["quantity"] = 3
        d = (await _undo(b, added))[-1]
        assert d["ok"] is False and "changed somewhere else; nothing was changed" in d["message"]
        assert row["quantity"] == 3
    finally:
        await b.aclose()


async def test_two_pages_that_each_take_back_their_copies_leave_none(stack: Stack) -> None:
    b = await linked(stack)
    try:
        foil = {"action": "add", "card_name": "Explore", "quantity": 2, "finish": "foil"}
        for made in stack.ark._deck_printings():
            made["options"] = ["Normal", "Foil"]
        pasted = (await _save(b, foil))["proposal_id"]
        row = next(r for r in _rows(stack, "Explore") if r["modifier"] == "Foil")
        at = {"card_name": "Explore", "relation_id": row["id"]}
        plus = (await _save(b, {"action": "set_quantity", **at, "quantity": 3, "seen": 2}))["proposal_id"]
        await _undo(b, pasted)
        assert row["quantity"] == 1
        last = (await _undo(b, plus))[-1]["undone"]
        assert last["receipts"] and [r["modifier"] for r in _rows(stack, "Explore")] == ["Normal"]
    finally:
        await b.aclose()


async def test_a_late_undo_of_a_new_row_keeps_the_copies_of_someone_else(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.decks[42]["cards"].remove(_rows(stack)[0])
        ring = _rows(stack, "Sol Ring")[0]["quantity"]
        saved = await _save(
            b,
            {"action": "add", "card_name": NAME, "quantity": 3},
            {"action": "add", "card_name": "Sol Ring", "quantity": 2},
        )
        _rows(stack)[0]["quantity"] = 5
        stack.ark.timeout_card_writes = True
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": saved["proposal_id"], "confirmed": True})
        stack.ark.timeout_card_writes = False
        assert r.status_code in (201, 503), r.text
        _rows(stack)[0]["quantity"] += 1
        await _undo(b, saved["proposal_id"])
        assert _rows(stack)[0]["quantity"] == 3 and _rows(stack, "Sol Ring")[0]["quantity"] == ring
    finally:
        await b.aclose()


async def test_plus_and_minus_on_two_pages_keep_the_card(stack: Stack) -> None:
    b = await linked(stack)
    try:
        row = _rows(stack)[0]
        at = {"action": "set_quantity", "card_name": NAME, "relation_id": row["id"]}
        plus = await _save(b, {**at, "quantity": 2, "seen": 1})
        minus = await _save(b, {**at, "quantity": 1, "seen": 2})
        d = (await _undo(b, plus["proposal_id"]))[-1]["undone"]
        assert d["before"] == [NAME] and row["quantity"] == 1 and _rows(stack)
        await _undo(b, minus["proposal_id"])
        assert row["quantity"] == 2
    finally:
        await b.aclose()


async def test_two_pages_undone_in_mixed_order_end_with_the_card_from_before(stack: Stack) -> None:
    b = await linked(stack)
    try:
        at = {"action": "set_quantity", "card_name": NAME, "relation_id": _rows(stack)[0]["id"]}
        saves = [
            (await _save(b, {**at, "quantity": to, "seen": was}))["proposal_id"]
            for was, to in ((1, 2), (2, 1), (1, 3), (3, 5))
        ]
        for at_ in (0, 3, 2, 1):
            await _undo(b, saves[at_])
        assert [r["quantity"] for r in _rows(stack)] == [1]
    finally:
        await b.aclose()


async def test_redo_on_the_other_page_puts_the_copy_in_the_row_that_came_back(stack: Stack) -> None:
    b = await linked(stack)
    try:
        at = {"action": "set_quantity", "card_name": NAME, "relation_id": _rows(stack)[0]["id"]}
        plus = (await _save(b, {**at, "quantity": 2, "seen": 1}))["proposal_id"]
        own = [
            [(await _save(b, {**at, "quantity": to, "seen": was}))["proposal_id"]]
            for was, to in ((2, 1), (1, 3), (3, 5))
        ]
        other = (await _undo(b, plus))[-1]["undone"]["receipts"]
        for _ in range(3):
            for i in (2, 1, 0) if _ != 1 else (0, 1, 2):
                own[i] = (await _undo(b, *own[i]))[-1]["undone"]["receipts"]
        assert [r["quantity"] for r in _rows(stack)] == [1]
        other = (await _undo(b, *other))[-1]["undone"]["receipts"]
        assert [r["quantity"] for r in _rows(stack)] == [2]
        await _undo(b, *other)
        assert [r["quantity"] for r in _rows(stack)] == [1]
    finally:
        await b.aclose()


async def test_undo_of_a_minus_puts_nothing_in_when_someone_removed_the_card(stack: Stack) -> None:
    b = await linked(stack)
    try:
        stack.ark.decks[42]["cards"].remove(_rows(stack)[0])
        saved = (await _save(b, {"action": "add", "card_name": NAME, "quantity": 3}))["proposal_id"]
        undone = (await _undo(b, saved))[-1]["undone"]["receipts"]
        await _undo(b, *undone)
        at = {"card_name": NAME, "relation_id": _rows(stack)[0]["id"]}
        minus = await _save(b, {"action": "set_quantity", **at, "quantity": 2, "seen": 3})
        stack.ark.decks[42]["cards"].remove(_rows(stack)[0])
        d = (await _undo(b, minus["proposal_id"]))[-1]
        assert d["ok"] is False and "changed somewhere else" in d["message"] and not _rows(stack)
    finally:
        await b.aclose()


async def test_an_undo_tried_again_names_the_card_that_someone_took_from(stack: Stack) -> None:
    b = await linked(stack)
    try:
        both = (NAME, "Explore")
        saved = await _save(b, *({"action": "add", "card_name": name, "quantity": 3} for name in both))
        stack.ark.timeout_card_writes = True
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": saved["proposal_id"], "confirmed": True})
        stack.ark.timeout_card_writes = False
        assert r.json()["undone"]["more"] is True, r.text
        left = next(name for name in both if _rows(stack, name)[0]["quantity"] == 4)
        _rows(stack, left)[0]["quantity"] = 2
        d = (await _undo(b, saved["proposal_id"]))[-1]
        assert d["undone"]["changed"] == [left] and _rows(stack, left)[0]["quantity"] == 2
    finally:
        await b.aclose()


async def test_undo_takes_only_a_saved_change_of_this_deck(stack: Stack) -> None:
    b = await linked(stack)
    try:
        for bad in ("nothing", 5, None, ["a"]):
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": bad})
            assert r.status_code in (400, 404), r.text
        saved = await _save(b, {"action": "add", "card_name": NAME, "quantity": 1})
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"undo": saved["proposal_id"], "renamed": [[1]]})
        assert r.status_code == 400
    finally:
        await b.aclose()


async def test_the_receipt_stays_out_of_what_an_app_reads(stack: Stack) -> None:
    b = await linked(stack)
    try:
        saved = await _save(b, {"action": "add", "card_name": NAME, "quantity": 1})
        r = await api(b, "GET", f"/api/v1/proposals/{saved['proposal_id']}")
        assert r.status_code == 200 and '"receipt"' not in json.dumps(r.json())
    finally:
        await b.aclose()


async def test_an_app_can_not_push_out_the_save_numbers_of_the_page(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/decks/42")
        app = {"Authorization": f"Bearer {await mcp_token(stack.h)}"}
        own = "pagesownnumber1"
        await b.http.post(
            "/api/v1/decks/42/edit",
            json={"changes": [{"action": "add", "card_name": "Sol Ring", "quantity": 1}]},
            headers={"X-CSRF-Token": csrf, "X-Save-Id": own},
        )
        before = (await b.http.get(f"/api/v1/saves/{own}")).json()
        assert before["state"] == "saved"
        for n in range(205):
            await stack.h.http.post("/api/v1/decks/42/edit", json={}, headers={**app, "X-Save-Id": f"app{n}"})
        assert (await b.http.get(f"/api/v1/saves/{own}")).json()["state"] == "saved"
    finally:
        await b.aclose()


@pytest.mark.parametrize("gone", [True, False])
async def test_a_plus_elsewhere_and_a_taken_row(stack: Stack, gone: bool) -> None:
    b = await linked(stack)
    try:
        rel = _rows(stack)[0]["id"]
        saved = await _save(
            b, {"action": "set_quantity", "card_name": NAME, "relation_id": rel, "quantity": 4, "seen": 1}
        )
        if gone:
            cards = stack.ark.decks[42]["cards"]
            cards.remove(_rows(stack)[0])
        else:
            _rows(stack)[0]["quantity"] = 2
        d = (await _undo(b, saved["proposal_id"]))[-1]
        if gone:
            assert d["ok"] is False and "changed somewhere else" in d["message"] and not _rows(stack)
        else:
            assert _rows(stack)[0]["quantity"] == 1
    finally:
        await b.aclose()


def _deck(st: Stack) -> list[tuple[Any, ...]]:
    return sorted(
        (
            r["card"]["oracleCard"]["name"],
            r["quantity"],
            tuple(r["categories"] or []),
            r["modifier"],
            "" if r.get("label") in (None, "", ",#656565") else r["label"],
        )
        for r in st.ark.decks[42]["cards"]
        if r["card"]["oracleCard"]["name"] in WALKED
    )


WALKED = (NAME, "Explore", "Sol Ring")


def _some_change(st: Stack, rng: random.Random, name: str = "") -> dict[str, Any] | list[dict[str, Any]]:
    if not name and rng.random() < 0.3:
        each = [_some_change(st, rng, name) for name in rng.sample(WALKED, 2)]
        return [ch for one in each for ch in (one if isinstance(one, list) else [one])]
    name = name or rng.choice(WALKED)
    if rng.random() < 0.15:
        finishes: list[dict[str, Any]] = [{}, {"finish": "foil"}]
        rng.shuffle(finishes)
        return [
            {"action": "add", "card_name": name, "quantity": rng.randint(1, 3), **one} for one in finishes
        ]
    rows = [r for r in _rows(st, name) if r["categories"] != ["Maybeboard"]]
    kind = rng.choice(["add", "add in", "count", "count", "remove", "move", "tag", "finish"])
    if not rows or kind in ("add", "add in"):
        more = {"category": rng.choice(["Ramp", "Value"])} if kind == "add in" else {}
        return {"action": "add", "card_name": name, "quantity": rng.randint(1, 3), **more}
    row = rng.choice(rows)
    at = {"card_name": name, "relation_id": row["id"]}
    if kind == "count":
        wanted = rng.choice([n for n in range(1, 6) if n != row["quantity"]])
        return {"action": "set_quantity", **at, "quantity": wanted, "seen": row["quantity"]}
    if kind == "remove":
        return {"action": "remove", **at, "seen": row["quantity"]}
    if kind == "move":
        wanted = rng.choice([c for c in ("Ramp", "Value", "Land") if c != (row["categories"] or [""])[0]])
        return {"action": "set_category", **at, "category": wanted}
    if kind == "tag":
        return {"action": "set_label", **at, "label": f"Tag {rng.randint(1, 9999)}", "color": "#ff0000"}
    return {"action": "set_finish", **at, "finish": "normal" if row["modifier"] == "Foil" else "foil"}


@pytest.mark.parametrize("seed", range(8100, 8100 + int(os.environ.get("MTG_UNDO_SEEDS", "12"))))
@pytest.mark.parametrize("how", ["alone", "late", "others", "late others"])
async def test_any_order_of_saves_undo_and_redo_gives_back_every_state(
    stack: Stack, seed: int, how: str
) -> None:
    rng = random.Random(seed)
    for row in stack.ark.decks[42]["cards"]:
        row["card"]["options"] = ["Normal", "Foil"]
    for made in stack.ark._deck_printings():
        made["options"] = ["Normal", "Foil"]
    b = await linked(stack)
    try:
        start = copy.deepcopy(stack.ark.decks[42]["cards"])
        past: list[tuple[list[str], list[Any]]] = []
        future: list[tuple[list[str], list[Any]]] = []
        for turn in range(30):
            if "others" in how and rng.random() < 0.2:
                name, n = rng.choice(WALKED), rng.randint(1, 3)
                theirs = {
                    "id": 20000 + turn,
                    "quantity": n,
                    "categories": ["Theirs"],
                    "label": f"T{turn},#00ff00",
                }
                own = next(r for r in start if r["card"]["oracleCard"]["name"] == name)
                stack.ark.decks[42]["cards"].append({**copy.deepcopy(own), **theirs, "modifier": "Normal"})
                for _, state in [*past, *future]:
                    state.append((name, n, ("Theirs",), "Normal", theirs["label"]))
                    state.sort()
            way = rng.choice(["save", "save", "undo", "undo", "redo"])
            before = _deck(stack)
            if way == "save" or not (past if way == "undo" else future):
                change = _some_change(stack, rng)
                saved = await _save(b, *(change if isinstance(change, list) else [change]))
                past.append(([saved["proposal_id"]], before))
                future = []
                continue
            ids, want = (past if way == "undo" else future).pop()
            stack.ark.timeout_card_writes = "late" in how and rng.random() < 0.5
            left, back = list(ids), list[str]()
            for _ in range(6 * len(ids)):
                answer = (await _undo(b, left[-1]))[-1]
                stack.ark.timeout_card_writes = False
                said = answer.get("undone") or {"receipts": [], "more": True}
                back += [pid for pid in said["receipts"] if pid not in back]
                if not said["more"]:
                    left.pop()
                if not left:
                    break
            assert not left, answer
            assert _deck(stack) == want, (seed, way, answer["undone"])
            (future if way == "undo" else past).append((back, before))
    finally:
        await b.aclose()


async def test_a_proposal_applied_at_once_goes_in_once_when_it_is_sent_twice(stack: Stack) -> None:
    b = await linked(stack)
    try:
        had = _rows(stack)[0]["quantity"]
        body = {
            "deck_id": "42",
            "changes": [{"action": "add", "card_name": NAME, "quantity": 1}],
            "apply": True,
        }
        headers = {"X-CSRF-Token": await b.csrf("/decks/42"), "X-Save-Id": "a" * 32}
        first = await b.http.post("/api/v1/proposals", json=body, headers=headers)
        assert first.status_code == 201 and first.json()["applied"] is True, first.text
        again = await b.http.post("/api/v1/proposals", json=body, headers=headers)
        assert again.json()["error"] == "already_applied", again.text
        assert sum(r["quantity"] for r in _rows(stack)) == had + 1
    finally:
        await b.aclose()
