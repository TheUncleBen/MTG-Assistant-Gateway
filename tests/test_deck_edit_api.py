from __future__ import annotations

import asyncio
import time

import pytest

from mtg_gateway import api as api_module
from mtg_gateway import decks as decks_mod
from mtg_gateway.archidekt import Pacer

from .conftest import COLLECTION, Stack, stack_with
from .test_browse_collection import api, linked
from .test_round4_data import _app_token

stack_options = stack_with(COLLECTION)


def _deck_card(st: Stack, name: str, *, zone: str | None = None) -> list[dict]:
    rows = [c for c in st.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]
    if zone == "side":
        return [c for c in rows if c["categories"] == ["Maybeboard"]]
    if zone == "main":
        return [c for c in rows if c["categories"] != ["Maybeboard"]]
    return rows


def _legal_commander_deck(st: Stack) -> None:
    st.ark.decks[42]["deckFormat"] = 3
    for name, sup in (("Aesi, Tyrant of Gyre Strait", "Legendary"), ("Forest", "Basic"), ("Island", "Basic")):
        for row in _deck_card(st, name):
            row["card"]["oracleCard"]["superTypes"] = [sup]


async def test_quantity_remove_and_category_edits_answer_with_fresh_rows_and_checks(stack: Stack) -> None:
    stack.ark.decks[42]["deckFormat"] = 3
    b = await linked(stack)
    try:
        patches = len(stack.ark.patches)
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["ok"] and d["applied"] is True and d["snapshot_id"] and d["stale"] is False
        assert d["result"]["result"]["archidekt_backup"] == "skipped", d["result"]
        assert len(stack.ark.patches) > patches
        assert d["rows"] == [
            {
                "name": "Cultivate",
                "qty": 2,
                "zone": "main",
                "categories": d["rows"][0]["categories"],
                "relation_id": d["rows"][0]["relation_id"],
                "finish": "Normal",
                "label": "",
                "mana_value": None,
                "notes": "",
                "companion": False,
                "back_face": False,
                "set_code": d["rows"][0]["set_code"],
                "collector_number": d["rows"][0]["collector_number"],
                "image": d["rows"][0]["image"],
                "price": d["rows"][0]["price"],
            }
        ]
        assert d["rows"][0]["set_code"] and d["rows"][0]["collector_number"]
        assert _deck_card(stack, "Cultivate")[0]["quantity"] == 2
        st = d["stats"]
        assert st["card_count"] == 101 and st["checks"]["deck_size"]["ok"] is False
        assert st["legal"] is False and st["problems"] == [] and st["format"] == "commander"
        assert "deck has 101 cards" in " ".join(st["checks"]["problems"])
        assert "class='legal bad'" in d["banner_html"] and "deck has 101 cards" in d["banner_html"]
        assert d["checks_html"].startswith("<div class='checks'><h3>Deck checks</h3>")
        assert "101 of 100" in d["checks_html"] and "class='bad'" in d["checks_html"]
        assert "Not legal in Commander" in d["legality_html"]
        listed = (await b.http.get("/api/v1/proposals")).json()["proposals"]
        assert listed[0]["id"] == d["proposal_id"] and listed[0]["state"] == "applied"

        r = await api(
            b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "remove", "card_name": "Cultivate"}]}
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True and d["rows"] == []
        assert _deck_card(stack, "Cultivate") == []
        assert d["stats"]["card_count"] == 99 and d["stats"]["checks"]["deck_size"]["ok"] is False

        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_category", "card_name": "Acidic Slime", "category": "Removal"}]},
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True
        assert d["rows"] == [
            {
                "name": "Acidic Slime",
                "qty": 1,
                "zone": "main",
                "categories": ["Removal"],
                "relation_id": d["rows"][0]["relation_id"],
                "finish": "Normal",
                "label": "",
                "mana_value": None,
                "notes": "",
                "companion": False,
                "back_face": False,
                "set_code": d["rows"][0]["set_code"],
                "collector_number": d["rows"][0]["collector_number"],
                "image": d["rows"][0]["image"],
                "price": d["rows"][0]["price"],
            }
        ]
        assert d["rows"][0]["set_code"] and d["rows"][0]["collector_number"]
        assert _deck_card(stack, "Acidic Slime")[0]["categories"] == ["Removal"]
    finally:
        await b.aclose()


async def test_an_add_puts_a_card_back_under_every_category(stack: Stack) -> None:
    row = _deck_card(stack, "Cultivate")[0]
    row.update(categories=["Ramp", "Value"], notes="fetches both")
    b = await linked(stack)
    try:
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "set_quantity",
                      "card_name": "Cultivate", "quantity": 2}]})  # fmt: skip
        assert r.status_code == 201 and r.json()["rows"][0]["notes"] == "fetches both", r.text
        gone = {"changes": [{"action": "remove", "card_name": "Cultivate"}]}
        r = await api(b, "POST", "/api/v1/decks/42/edit", gone)
        assert r.json()["needs_confirm"] and "has a card note" in r.json()["why"], r.text
        assert _deck_card(stack, "Cultivate") != []
        r = await api(b, "POST", "/api/v1/decks/42/edit", {**gone, "notes_told": ["Cultivate"]})
        assert r.status_code == 201 and _deck_card(stack, "Cultivate") == [], r.text
        add = {"action": "add", "card_name": "Cultivate", "quantity": 2, "category": "Ramp",
               "categories": ["Ramp", "Value"]}  # fmt: skip
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add]})
        assert r.status_code == 201, r.text
        assert [x["categories"] for x in r.json()["rows"]] == [["Ramp", "Value"]]
        back = _deck_card(stack, "Cultivate")
        assert len(back) == 1 and back[0]["categories"] == ["Ramp", "Value"] and back[0]["quantity"] == 2
        for bad in (
            {"action": "set_quantity", "card_name": "Cultivate", "quantity": 1, "categories": ["Ramp"]},
            {"action": "add", "card_name": "Opt", "category": "Draw", "categories": ["Ramp", "Draw"]},
            {"action": "add", "card_name": "Opt", "categories": "Ramp"},
        ):
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [bad]})
            assert r.status_code == 400 and r.json()["error"] == "invalid", (bad, r.text)
    finally:
        await b.aclose()


async def test_undo_puts_back_a_maybeboard_row_in_the_commander_zone(stack: Stack) -> None:
    stack.ark.add_side_row(42, "Sol Ring", quantity=2)
    side = _deck_card(stack, "Sol Ring", zone="side")[0]
    side["categories"] = ["Maybeboard", "Commander"]
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "remove", "card_name": "Sol Ring", "zone": "side"}]},
        )
        d = r.json()
        if d.get("needs_confirm"):
            r = await api(
                b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"], "version": d["version"]}
            )
        assert r.status_code in (200, 201), r.text
        rows = [c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == "Sol Ring"]
        assert all(c["categories"] != ["Maybeboard", "Commander"] for c in rows), rows
        undo = {"action": "add", "card_name": "Sol Ring", "quantity": 2, "zone": "side",
                "category": "Maybeboard", "categories": ["Maybeboard", "Commander"]}  # fmt: skip
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [undo]})
        d = r.json()
        assert r.status_code == 201 and d["needs_confirm"] is True, r.text
        assert d["why"] == "This adds or changes a row with a commander-zone category.", d
        r = await api(
            b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"], "version": d["version"]}
        )
        assert r.status_code in (200, 201) and r.json().get("applied") is True, r.text
        back = [
            (c["quantity"], c["categories"])
            for c in stack.ark.decks[42]["cards"]
            if c["card"]["oracleCard"]["name"] == "Sol Ring"
            and c["categories"]
            and c["categories"][0] == "Maybeboard"
        ]
        assert back == [(2, ["Maybeboard", "Commander"])], back
    finally:
        await b.aclose()


async def test_a_move_puts_a_card_back_under_every_category(stack: Stack) -> None:
    row = _deck_card(stack, "Cultivate")[0]
    row.update(categories=["Ramp", "Value"])
    b = await linked(stack)
    try:
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "set_category",
                      "card_name": "Cultivate", "category": "Lands"}]})  # fmt: skip
        assert r.status_code == 201 and _deck_card(stack, "Cultivate")[0]["categories"] == ["Lands"], r.text
        back = {"action": "set_category", "card_name": "Cultivate", "category": "Ramp",
                "categories": ["Ramp", "Value"]}  # fmt: skip
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [back]})
        assert r.status_code == 201, r.text
        assert [x["categories"] for x in r.json()["rows"]] == [["Ramp", "Value"]]
        assert _deck_card(stack, "Cultivate")[0]["categories"] == ["Ramp", "Value"]
        for bad in (
            {
                "action": "set_category",
                "card_name": "Cultivate",
                "category": "Value",
                "categories": ["Ramp", "Value"],
            },
            {"action": "set_commander", "card_name": "Cultivate", "categories": ["Commander", "Ramp"]},
            {"action": "set_category", "card_name": "Cultivate", "categories": "Ramp"},
        ):
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [bad]})
            assert r.status_code == 400 and r.json()["error"] == "invalid", (bad, r.text)
    finally:
        await b.aclose()


async def test_a_move_can_be_taken_back_to_no_category(stack: Stack) -> None:
    row = _deck_card(stack, "Cultivate")[0]
    row.update(categories=["Ramp"])
    b = await linked(stack)
    try:
        back = {"action": "set_category", "card_name": "Cultivate", "relation_id": row["id"], "back": True}
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [back]})
        assert r.status_code == 201, r.text
        assert [x["categories"] for x in r.json()["rows"]] == [[]]
        assert not _deck_card(stack, "Cultivate")[0]["categories"]
        for bad in ({**back, "back": False}, {k: v for k, v in back.items() if k != "relation_id"}):
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [bad]})
            assert r.status_code == 400 and r.json()["error"] == "invalid", (bad, r.text)
    finally:
        await b.aclose()


def test_set_category_categories_round_trip_through_the_stored_proposal() -> None:
    from mtg_gateway.decks import parse_changes

    ch = parse_changes([{"action": "set_category", "card_name": "Opt", "categories": ["Draw", "Cantrip"]}])[0]
    assert ch.category == "Draw" and ch.categories == ("Draw", "Cantrip")
    assert parse_changes([ch.as_dict()]) == [ch]
    one = parse_changes([{"action": "set_category", "card_name": "Opt", "category": "Draw"}])[0]
    assert "categories" not in one.as_dict()


async def test_an_add_puts_back_the_companion_and_flip_flags(stack: Stack) -> None:
    row = _deck_card(stack, "Cultivate")[0]
    row.update(companion=True, flippedDefault=True)
    b = await linked(stack)
    try:
        r = await api(
            b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "remove", "card_name": "Cultivate"}]}
        )
        assert r.status_code == 201 and _deck_card(stack, "Cultivate") == [], r.text
        add = {"action": "add", "card_name": "Cultivate", "quantity": 1, "category": "Ramp",
               "companion": True, "flipped_default": True}  # fmt: skip
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add]})
        assert r.status_code == 201, r.text
        back = _deck_card(stack, "Cultivate")
        assert [(x["companion"], x["flippedDefault"]) for x in back] == [(True, True)]
        r = await api(
            b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "add", "card_name": "Opt"}]}
        )
        assert r.status_code == 201 and _deck_card(stack, "Opt")[0]["companion"] is False, r.text
        for bad in (
            {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2, "companion": True},
            {"action": "add", "card_name": "Opt", "flipped_default": "yes"},
        ):
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [bad]})
            assert r.status_code == 400 and r.json()["error"] == "invalid", (bad, r.text)
    finally:
        await b.aclose()


def test_add_flags_round_trip_through_the_stored_proposal() -> None:
    from mtg_gateway.decks import DeckError, parse_changes

    ch = parse_changes(
        [{"action": "add", "card_name": "Lurrus", "companion": True, "flipped_default": True}], row_flags=True
    )[0]
    assert ch.companion and ch.flipped_default
    assert parse_changes([ch.as_dict()], row_flags=True) == [ch]
    with pytest.raises(DeckError, match="then use set_companion"):
        parse_changes([ch.as_dict()])
    plain = parse_changes([{"action": "add", "card_name": "Opt"}])[0].as_dict()
    assert "companion" not in plain and "flipped_default" not in plain


def test_add_categories_round_trip_through_the_stored_proposal() -> None:
    from mtg_gateway.decks import parse_changes

    ch = parse_changes([{"action": "add", "card_name": "Opt", "categories": ["Draw", "Cantrip", "Draw"]}])[0]
    assert ch.category == "Draw" and ch.categories == ("Draw", "Cantrip")
    assert parse_changes([ch.as_dict()]) == [ch]
    assert "categories" not in parse_changes([{"action": "add", "card_name": "Opt"}])[0].as_dict()


async def test_side_zone_edits_target_the_maybeboard_row(stack: Stack) -> None:
    stack.ark.add_side_row(42, "Sol Ring", 1)
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Sol Ring", "quantity": 3, "zone": "side"}]},
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True and d["stale"] is False
        rows = {(x["zone"], x["qty"]) for x in d["rows"]}
        assert ("side", 3) in rows, d["rows"]
        assert ("main", 1) in rows, d["rows"]
        assert d["stats"]["side_count"] == 3 and d["stats"]["card_count"] == 100
        assert _deck_card(stack, "Sol Ring", zone="side")[0]["quantity"] == 3
        assert _deck_card(stack, "Sol Ring", zone="main")[0]["quantity"] == 1
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {
                "changes": [
                    {"action": "set_category", "card_name": "Sol Ring", "category": "Ramp", "zone": "side"}
                ]
            },
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True
        assert [x["zone"] for x in d["rows"]] == ["main", "main"] and ["Ramp"] in [
            x["categories"] for x in d["rows"]
        ]
        assert d["stats"]["side_count"] == 0 and d["stats"]["card_count"] == 103
    finally:
        await b.aclose()


async def test_a_deck_changed_on_archidekt_is_judged_as_it_is_now(stack: Stack) -> None:
    _legal_commander_deck(stack)
    b = await linked(stack)
    try:
        page = await b.http.get("/decks/42", headers={"Accept": "text/html"})
        assert page.status_code == 200 and "Size: 100" in page.text
        assert "class='legal ok'" in page.text and "Legal in Commander" in page.text
        before = (await b.http.get("/api/v1/decks/42/stats")).json()["stats"]
        assert before["card_count"] == 100 and before["checks"]["legal"] is True

        _deck_card(stack, "Forest")[0]["quantity"] += 1
        stack.ark.decks[42]["updatedAt"] = "2026-10-10T12:00:00Z"

        page = await b.http.get("/decks/42", headers={"Accept": "text/html"})
        assert "Size: 100" in page.text
        decks = stack.h.app.state.gateway.decks
        decks._page_decks = {k: (t - decks.page_deck_seconds, d) for k, (t, d) in decks._page_decks.items()}
        page = await b.http.get("/decks/42", headers={"Accept": "text/html"})
        assert "Size: 100" in page.text
        await asyncio.gather(*decks._page_refreshing.values())

        page = await b.http.get("/decks/42", headers={"Accept": "text/html"})
        assert "Size: 101" in page.text and "class='legal ok'" not in page.text
        assert "class='legal bad'" in page.text and "deck has 101 cards; Commander wants 100" in page.text
        assert "Not legal in Commander" in page.text and "101 of 100" in page.text
        after = (await b.http.get("/api/v1/decks/42/stats")).json()["stats"]
        assert after["card_count"] == 101 and "legality_problems" not in after
        assert after["checks"]["legality"]["banned"] == []
        assert after["checks"]["legal"] is False and after["checks"]["ok"] is False
        assert after["checks"]["legal_problems"] == ["deck has 101 cards; Commander wants 100"]

        _deck_card(stack, "Forest")[0]["quantity"] += 1
        page = await b.http.get("/decks/42", headers={"Accept": "text/html"})
        assert "Size: 101" in page.text
        decks._page_decks = {
            k: (t - decks_mod.PAGE_DECK_RELOAD - 1, d) for k, (t, d) in decks._page_decks.items()
        }
        page = await b.http.get("/decks/42", headers={"Accept": "text/html", "Cache-Control": "max-age=0"})
        assert "Size: 101" in page.text and "data-reload='1'" in page.text
        await asyncio.gather(*decks._page_refreshing.values())
        page = await b.http.get("/decks/42", headers={"Accept": "text/html", "Cache-Control": "max-age=0"})
        assert "Size: 102" in page.text
    finally:
        await b.aclose()


async def test_save_anyway_keeps_the_editors_unticked_backup_box(stack: Stack) -> None:
    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        for keep_copy, batch in ((False, names[:9]), (True, names[9:18])):
            changes = [{"action": "remove", "card_name": n} for n in batch]
            body = {"kind": "edit", "deck_id": "42", "changes": changes, "apply": True}
            r = await api(b, "POST", "/api/v1/proposals", {**body, "archidekt_backup": keep_copy})
            d = r.json()
            assert r.status_code == 201 and d["needs_confirm"] is True, r.text
            r = await api(
                b,
                "POST",
                f"/api/v1/proposals/{d['proposal_id']}/apply",
                {"version": d["version"], "archidekt_backup": keep_copy},
            )
            a = r.json()
            assert r.status_code == 200 and a["state"] == "applied", r.text
            if keep_copy:
                assert a["result"].get("backup_url"), a["result"]
            else:
                assert a["result"].get("archidekt_backup") == "skipped", a["result"]
                assert not a["result"].get("backup_url"), a["result"]
    finally:
        await b.aclose()


async def test_an_assistants_proposal_applied_from_the_browser_keeps_its_backup_copy(stack: Stack) -> None:
    b = await linked(stack)
    try:
        token, _cid = await _app_token(stack.h, "assistant-test")
        r = await stack.h.http.post(
            "/api/v1/proposals",
            json={
                "kind": "edit",
                "deck_id": "42",
                "changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 3}],
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 201, r.text
        pid = r.json()["proposal_id"]
        r = await api(b, "POST", f"/api/v1/proposals/{pid}/apply", {"version": 1, "archidekt_backup": False})
        a = r.json()
        assert r.status_code == 200 and a["state"] == "applied", r.text
        assert a["result"].get("backup_url") and "archidekt_backup" not in a["result"], a["result"]
    finally:
        await b.aclose()


async def test_a_saved_choice_of_no_backup_copy_holds_when_applied_later(stack: Stack) -> None:
    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        editor = {
            "kind": "edit",
            "deck_id": "42",
            "changes": [{"action": "remove", "card_name": n} for n in names[:9]],
            "apply": True,
            "archidekt_backup": False,
        }
        r = await api(b, "POST", "/api/v1/proposals", editor)
        asked_editor = r.json()
        page = {"changes": [{"action": "remove", "card_name": n} for n in names[9:18]]}
        r = await api(b, "POST", "/api/v1/decks/42/edit", page)
        asked_page = r.json()
        for d in (asked_editor, asked_page):
            assert d["needs_confirm"] is True, d
            waiting = (await api(b, "GET", f"/api/v1/proposals/{d['proposal_id']}")).json()
            assert waiting["state"] == "pending" and waiting["result"] is None, waiting
            r = await api(b, "POST", f"/api/v1/proposals/{d['proposal_id']}/apply", {"version": d["version"]})
            a = r.json()
            assert r.status_code == 200 and a["state"] == "applied", r.text
            assert a["result"].get("archidekt_backup") == "skipped" and not a["result"].get("backup_url"), a
    finally:
        await b.aclose()


@pytest.mark.parametrize("box", [None, False, "deck page"])
async def test_an_own_save_an_app_changed_in_any_version_keeps_its_backup_copy(stack: Stack, box) -> None:
    from mtg_gateway.decks import BROWSER_CLIENT

    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "remove", "card_name": n} for n in names[:9]]},
        )
        d = r.json()
        assert d["needs_confirm"] is True, d
        db, pid = stack.h.db, d["proposal_id"]
        row = db.get_proposal(pid, "user-1")
        for version, client in ((1, "some-app"), (2, BROWSER_CLIENT)):
            kept = dict(
                changes=row["changes"], rows=row["rows"], diff_text=row["diff_text"], by_client=client
            )
            assert db.amend_proposal(pid, "user-1", expect_version=version, **kept) == version + 1
        assert db.get_proposal(pid, "user-1")["amended_by_client"] == BROWSER_CLIENT
        if box == "deck page":
            r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": pid, "version": 3})
            assert r.status_code == 201 and r.json()["applied"] is True, r.text
            result = r.json()["result"]["result"]
        else:
            body = {"version": 3} if box is None else {"version": 3, "archidekt_backup": box}
            r = await api(b, "POST", f"/api/v1/proposals/{pid}/apply", body)
            assert r.status_code == 200 and r.json()["state"] == "applied", r.text
            result = r.json()["result"]
        assert result.get("backup_url") and "archidekt_backup" not in result, result
    finally:
        await b.aclose()


async def test_a_box_ticked_before_save_anyway_makes_the_backup_copy(stack: Stack) -> None:
    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        body = {
            "kind": "edit",
            "deck_id": "42",
            "changes": [{"action": "remove", "card_name": n} for n in names[:9]],
            "apply": True,
            "archidekt_backup": False,
        }
        d = (await api(b, "POST", "/api/v1/proposals", body)).json()
        assert d["needs_confirm"] is True, d
        r = await api(
            b,
            "POST",
            f"/api/v1/proposals/{d['proposal_id']}/apply",
            {"version": d["version"], "archidekt_backup": True},
        )
        a = r.json()
        assert r.status_code == 200 and a["state"] == "applied", r.text
        assert a["result"].get("backup_url") and "archidekt_backup" not in a["result"], a["result"]
    finally:
        await b.aclose()


async def test_an_own_save_stopped_and_waiting_again_keeps_its_choice(stack: Stack) -> None:
    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "remove", "card_name": n} for n in names[:9]]},
        )
        d = r.json()
        assert d["needs_confirm"] is True, d
        db, pid = stack.h.db, d["proposal_id"]
        db.finish_proposal(pid, state="pending", result={"error": "rate_limited", "detail": "Wait."})
        assert db.get_proposal(pid, "user-1")["result"]["error"] == "rate_limited"
        r = await api(b, "POST", f"/api/v1/proposals/{pid}/apply", {"version": d["version"]})
        a = r.json()
        assert r.status_code == 200 and a["state"] == "applied", r.text
        assert a["result"].get("archidekt_backup") == "skipped" and not a["result"].get("backup_url"), a
        assert "no_backup_copy" not in db.get_proposal(pid, "user-1")["result"]
    finally:
        await b.aclose()


@pytest.mark.parametrize("stop", ["writes off", "rate limit"])
@pytest.mark.parametrize("first_box", [False, True])
async def test_the_box_at_a_stopped_save_anyway_is_the_saves_choice(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, stop: str, first_box: bool
) -> None:
    import dataclasses

    import httpx

    from mtg_gateway.archidekt import ArchidektClient

    async def no_wait(self, seconds: float) -> None:
        return None

    monkeypatch.setattr(ArchidektClient, "_wait_out", no_wait)
    b = await linked(stack)
    try:
        decks = stack.h.app.state.gateway.decks
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]]
        body = {
            "kind": "edit",
            "deck_id": "42",
            "changes": [{"action": "remove", "card_name": n} for n in names[:9]],
            "apply": True,
            "archidekt_backup": first_box,
        }
        d = (await api(b, "POST", "/api/v1/proposals", body)).json()
        assert d["needs_confirm"] is True, d
        pid, pressed = d["proposal_id"], not first_box
        orig = stack.ark.transport.handler
        if stop == "writes off":
            decks.settings = dataclasses.replace(decks.settings, writes_enabled=False)
        else:

            def slow(req: httpx.Request) -> httpx.Response:
                if req.method == "PATCH" and "modifyCards" in req.url.path:
                    return httpx.Response(429, json={"detail": "slow down"}, headers={"Retry-After": "0"})
                return orig(req)

            stack.ark.transport.handler = slow
        r = await api(
            b,
            "POST",
            f"/api/v1/proposals/{pid}/apply",
            {"version": d["version"], "archidekt_backup": pressed},
        )
        assert r.status_code >= 400, r.text
        waiting = stack.h.db.get_proposal(pid, "user-1")
        assert waiting["state"] == "pending", waiting
        if not pressed:
            assert waiting["result"]["no_backup_copy"] is True, waiting["result"]
        decks.settings = dataclasses.replace(decks.settings, writes_enabled=True)
        stack.ark.transport.handler = orig
        r = await api(b, "POST", f"/api/v1/proposals/{pid}/apply", {"version": waiting["version"]})
        a = r.json()
        assert r.status_code == 200 and a["state"] == "applied", r.text
        if pressed:
            assert a["result"].get("backup_url"), a["result"]
        else:
            assert a["result"].get("archidekt_backup") == "skipped" and not a["result"].get("backup_url"), a
    finally:
        await b.aclose()


async def test_big_removal_asks_first_then_the_proposal_id_applies_it(stack: Stack) -> None:
    b = await linked(stack)
    try:
        deck = stack.ark.decks[42]
        names = [c["card"]["oracleCard"]["name"] for c in deck["cards"] if c["categories"] != ["Commander"]][
            :9
        ]
        changes = [{"action": "remove", "card_name": n} for n in names]
        before = len(stack.ark.patches)
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": changes})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is False and d["needs_confirm"] is True and "cards" in d["why"]
        assert "rows" not in d and len(stack.ark.patches) == before
        assert d["version"] == 1
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"], "version": 1})
        assert r.status_code == 201, r.text
        a = r.json()
        assert a["applied"] is True and a["proposal_id"] == d["proposal_id"] and a["rows"] == []
        assert a["stats"]["card_count"] == 91 and len(stack.ark.patches) > before
        other = await api(b, "POST", "/api/v1/proposals", {"kind": "clone", "deck_id": "42"})
        assert other.status_code == 201
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": other.json()["proposal_id"]})
        assert r.status_code == 400 and r.json()["error"] == "invalid"
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {
                "changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}],
                "confirmed": True,
            },
        )
        assert r.status_code == 201 and r.json()["applied"] is True, r.text
    finally:
        await b.aclose()


async def test_save_anyway_applies_only_the_version_the_question_showed(stack: Stack) -> None:
    b = await linked(stack)
    try:
        names = [
            c["card"]["oracleCard"]["name"]
            for c in stack.ark.decks[42]["cards"]
            if c["categories"] != ["Commander"]
        ][:9]
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "remove", "card_name": n} for n in names]},
        )
        d = r.json()
        assert r.status_code == 201 and d["needs_confirm"] is True and d["version"] == 1, r.text
        decks = stack.h.app.state.gateway.decks
        await decks.amend(
            "user-1",
            d["proposal_id"],
            [{"action": "remove", "card_name": "Aesi, Tyrant of Gyre Strait"}],
            version=1,
        )
        before = len(stack.ark.patches)
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"]})
        assert r.status_code == 400 and r.json()["error"] == "invalid", r.text
        assert r.json()["message"] == "Send the version of the proposal the page showed."
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"], "version": "1"})
        assert r.status_code == 400 and r.json()["message"] == "version must be a whole number.", r.text
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": d["proposal_id"], "version": 1})
        assert r.status_code == 409 and r.json()["error"] == "changed", r.text
        assert len(stack.ark.patches) == before
        assert any(
            c["card"]["oracleCard"]["name"] == "Aesi, Tyrant of Gyre Strait"
            for c in stack.ark.decks[42]["cards"]
        )
    finally:
        await b.aclose()


async def test_edit_needs_the_browser_session_and_the_csrf_header(stack: Stack) -> None:
    b = await linked(stack)
    try:
        body = {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]}
        r = await b.http.post("/api/v1/decks/42/edit", json=body)
        assert r.status_code == 403 and r.json()["error"] == "csrf"
        r = await api(b, "POST", "/api/v1/decks/42/edit", body, csrf="0" * 64)
        assert r.status_code == 403 and r.json()["error"] == "csrf"
        token, _cid = await _app_token(stack.h, "deck-page-test")
        r = await stack.h.http.post(
            "/api/v1/decks/42/edit", json=body, headers={"Authorization": f"Bearer {token}"}
        )
        assert r.status_code == 403 and r.json()["error"] == "browser_required", r.text
        assert _deck_card(stack, "Cultivate")[0]["quantity"] == 1
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": []})
        assert r.status_code == 400 and r.json()["error"] == "invalid"
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": 7})
        assert r.status_code == 400 and r.json()["error"] == "invalid"
        r = await api(b, "POST", "/api/v1/decks/42/edit", {})
        assert r.status_code == 400 and r.json()["error"] == "invalid"
    finally:
        await b.aclose()


async def test_someone_elses_deck_is_refused(stack: Stack) -> None:
    stack.ark.private.discard(43)
    b = await linked(stack)
    try:
        before = len(stack.ark.patches)
        r = await api(
            b,
            "POST",
            "/api/v1/decks/43/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Acidic Slime", "quantity": 2}]},
        )
        assert r.status_code == 403 and r.json()["error"] == "forbidden", r.text
        assert len(stack.ark.patches) == before
    finally:
        await b.aclose()


async def test_a_lagging_re_read_is_read_again_and_marked_stale(
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_module, "EDIT_REREAD_DELAY", 0.01)
    b = await linked(stack)
    try:
        decks = stack.h.app.state.gateway.decks
        real = decks.get_own_deck
        reads: list[str] = []

        async def lagging(sub: str, deck_id: str):
            deck = await real(sub, deck_id)
            reads.append(deck_id)
            if len(reads) >= 2:
                for c in deck.cards:
                    if c.name == "Cultivate":
                        c.quantity = 1
            return deck

        monkeypatch.setattr(decks, "get_own_deck", lagging)
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True and d["stale"] is False, d
        assert d["rows"][0]["qty"] == 2 and len(reads) == 1, reads
        assert _deck_card(stack, "Cultivate")[0]["quantity"] == 2
    finally:
        await b.aclose()


async def test_an_assistants_pending_proposal_is_not_applied_by_the_page(stack: Stack) -> None:
    b = await linked(stack)
    try:
        token, _cid = await _app_token(stack.h, "assistant-test")
        before = len(stack.ark.patches)
        r = await stack.h.http.post(
            "/api/v1/proposals",
            json={
                "kind": "edit",
                "deck_id": "42",
                "changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 3}],
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        assert r.status_code == 201, r.text
        pid = r.json()["proposal_id"]
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": pid})
        assert r.status_code == 400 and r.json()["error"] == "invalid", r.text
        assert "assistant" in r.json()["message"] and r.json()["review_url"] == f"/proposals/{pid}"
        assert len(stack.ark.patches) == before and _deck_card(stack, "Cultivate")[0]["quantity"] == 1
        r = await api(b, "GET", f"/api/v1/proposals/{pid}")
        assert r.status_code == 200 and r.json()["state"] == "pending", r.text
        names = [
            c["card"]["oracleCard"]["name"]
            for c in stack.ark.decks[42]["cards"]
            if c["categories"] != ["Commander"]
        ][:9]
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "remove", "card_name": n} for n in names]},
        )
        assert r.status_code == 201 and r.json()["needs_confirm"] is True, r.text
        own = r.json()["proposal_id"]
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": own, "version": 1})
        assert r.status_code == 201 and r.json()["applied"] is True, r.text
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"proposal_id": own, "version": 1})
        assert r.status_code == 400 and "applied" in r.json()["message"], r.text
    finally:
        await b.aclose()


async def test_a_one_click_edit_costs_three_archidekt_calls(stack: Stack, monkeypatch) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 60.0)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        stack.ark.calls.clear()
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
            csrf=csrf,
        )
        assert r.status_code == 201 and r.json()["applied"] is True, r.text
        deck_calls = [(m, p) for m, p in stack.ark.calls if p.startswith("/api/decks/42/")]
        assert [m for m, _p in deck_calls] == ["GET", "PATCH", "GET"], deck_calls
        assert len(stack.ark.calls) <= 3, stack.ark.calls
        assert r.json()["rows"][0]["qty"] == 2 and r.json()["stale"] is False
    finally:
        await b.aclose()


async def test_a_read_too_old_to_reuse_is_made_again(stack: Stack, monkeypatch) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 0.0)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        stack.ark.calls.clear()
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
            csrf=csrf,
        )
        assert r.status_code == 201, r.text
        gets = [m for m, p in stack.ark.calls if p == "/api/decks/42/" and m == "GET"]
        assert len(gets) == 4
    finally:
        await b.aclose()


async def test_a_second_edit_of_a_sitting_is_not_judged_stale(stack: Stack, monkeypatch) -> None:
    slept: list[float] = []
    real_sleep = asyncio.sleep

    async def sleep(delay: float, *a, **k):
        if delay == api_module.EDIT_REREAD_DELAY:
            slept.append(delay)
            delay = 0
        return await real_sleep(delay, *a, **k)

    monkeypatch.setattr(api_module.asyncio, "sleep", sleep)
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 60.0)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        snapshots, stale, calls = set(), [], []
        for name in ("Cultivate", "Forest", "Island"):
            stack.ark.calls.clear()
            r = await api(
                b,
                "POST",
                "/api/v1/decks/42/edit",
                {"changes": [{"action": "set_quantity", "card_name": name, "quantity": 7}]},
                csrf=csrf,
            )
            assert r.status_code == 201 and r.json()["applied"] is True, r.text
            stale.append(r.json()["stale"])
            calls.append([m for m, _p in stack.ark.calls if _p == "/api/decks/42/" and m == "GET"])
            snapshots.add(r.json()["snapshot_id"])
        assert len(snapshots) == 1
        assert stale == [False, False, False]
        assert slept == []
        assert [len(gets) for gets in calls] == [len(calls[0])] * 3
    finally:
        await b.aclose()


async def test_a_change_made_while_a_slow_save_ran_is_still_caught_before_the_write(
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 0.2)
    b = await linked(stack)
    try:
        decks = stack.h.app.state.gateway.decks
        real = decks._backup_shared

        async def slow(*a, **k):
            out = await real(*a, **k)
            await asyncio.sleep(0.3)
            _deck_card(stack, "Forest")[0]["quantity"] += 1
            return out

        monkeypatch.setattr(decks, "_backup_shared", slow)
        patches = len(stack.ark.patches)
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        assert r.status_code >= 400 and r.json()["ok"] is False, r.text
        assert len(stack.ark.patches) == patches
        assert _deck_card(stack, "Cultivate")[0]["quantity"] == 1
    finally:
        await b.aclose()


async def test_the_members_own_edit_starts_its_calls_from_the_page_burst(
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 60.0)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        pacer = Pacer(5.0, 30)
        stack.gw.decks.client.pacer = pacer
        start = time.perf_counter()
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
            csrf=csrf,
        )
        took = time.perf_counter() - start
        assert r.status_code == 201 and r.json()["applied"] is True, r.text
        assert took < 4.0, took
        assert len(pacer._sent) == 3
    finally:
        await b.aclose()


async def test_a_save_that_breaks_the_rules_says_so_and_an_unpriced_deck_has_no_price(stack: Stack) -> None:
    _legal_commander_deck(stack)
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "add", "card_name": "Cultivate", "quantity": 1}]},
        )
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["applied"] is True
        assert any(
            w.startswith("The deck now breaks its format's rules:")
            and "more than one copy" in w
            and "Cultivate" in w
            for w in d["warnings"]
        ), d.get("warnings")
        assert sum("breaks its format's rules" in w for w in d["warnings"]) == 1, d["warnings"]
        assert d["stats"]["priced_cards"] == 0 and d["stats"]["price_total"] in (0, 0.0, None)
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 1}]},
        )
        assert r.status_code == 201, r.text
        assert not r.json().get("warnings")
    finally:
        await b.aclose()


def test_deck_after_has_no_price_total_when_nothing_is_priced() -> None:
    from mtg_gateway.archidekt import Deck
    from mtg_gateway.decks import deck_after_block

    after = Deck(
        id="1", name="d", owner="o", updated_at="", cards=[], categories=[], raw={}, format="commander"
    )
    out = deck_after_block(
        {"price_total": 0.0, "priced_cards": 0}, {"price_total": 0.0, "priced_cards": 0}, after
    )
    assert out["price_total"] is None and out["price_change"] is None
    out = deck_after_block(
        {"price_total": 1.0, "priced_cards": 1}, {"price_total": 3.5, "priced_cards": 2}, after
    )
    assert out["price_total"] == 3.5 and out["price_change"] == 2.5
    out = deck_after_block(
        {"price_total": 1.0, "priced_cards": 1}, {"price_total": 0.0, "priced_cards": 0}, after
    )
    assert out["price_total"] is None and out["price_change"] == -1.0


async def test_a_batch_add_with_its_backup_box_ticked_gets_the_backup_copy(stack: Stack) -> None:
    b = await linked(stack)
    try:
        add = {"action": "add", "card_name": "Sol Ring", "quantity": 1, "category": "Ramp"}
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add], "archidekt_backup": True})
        assert r.status_code == 201, r.text
        result = r.json()["result"]["result"]
        assert result.get("backup_url") and "archidekt_backup" not in result, result
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add], "archidekt_backup": False})
        assert r.status_code == 201, r.text
        assert r.json()["result"]["result"]["archidekt_backup"] == "skipped"
        r = await api(b, "POST", "/api/v1/decks/42/edit", {"changes": [add], "archidekt_backup": "yes"})
        assert r.json()["result"]["result"]["archidekt_backup"] == "skipped"
    finally:
        await b.aclose()


async def test_the_old_editor_address_opens_the_deck_page(stack: Stack) -> None:
    b = await linked(stack)
    try:
        r = await b.http.get("/decks/42/edit", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/decks/42", r.headers
        r = await b.http.get("/decks/42/edit?add=Sol%20Ring&scan_session=s1&x=1", follow_redirects=False)
        assert r.status_code == 303, r.text
        assert r.headers["location"] == "/decks/42?add=Sol+Ring&scan_session=s1", r.headers
        r = await b.http.get("/decks/42", follow_redirects=False)
        assert r.status_code == 200
        assert "data-suggest-rich" in r.text and "class='btn addways'" in r.text
        assert "/decks/42/edit" not in r.text
    finally:
        await b.aclose()
