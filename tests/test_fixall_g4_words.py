from __future__ import annotations

import copy
import json
from typing import Any

import httpx
import pytest
from starlette.responses import JSONResponse, Response

from mtg_gateway import export_formats, saves
from mtg_gateway.archidekt import format_label, parse_deck
from mtg_gateway.archidekt_csv import parse_export
from mtg_gateway.decks import (
    CATEGORY_NOT_BACK,
    DeckError,
    _settings_words,
    normalise_cards,
    parse_changes,
    parse_custom_card_changes,
    restore_rows,
)

from .conftest import COLLECTION, Stack, open_stack
from .fake_archidekt import FakeArchidekt
from .test_backup_delete_later import _finished
from .test_browse_collection import linked
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_fixall_g4_plans import AESI, SUB, _category, _change, _plan, _rows, _twin
from .track_a_helpers import apply_any


def _said(what: Any, *args: Any, **more: Any) -> str:
    with pytest.raises(DeckError) as refused:
        what(*args, **more)
    return str(refused.value)


async def test_a_binder_change_whose_last_answer_is_lost_may_be_whole(tmp_path, idp, monkeypatch) -> None:
    async with open_stack(tmp_path, idp, COLLECTION) as cs:
        h, ark = cs.h, cs.ark
        b = await linked(cs)
        try:
            token = await mcp_token(h)
            p = structured(
                await call(h, token, "propose_collection_changes", {"add": ["Sol Ring", "Arcane Signet"]})
            )
            orig = ark.transport.handler
            sent: list[int] = []

            def second_answer_lost(req: httpx.Request) -> httpx.Response:
                answer = orig(req)
                if req.method == "POST" and req.url.path == "/api/collection/v2/":
                    sent.append(1)
                    if len(sent) > 1:
                        raise httpx.ReadTimeout("no answer", request=req)
                return answer

            ark.transport.handler = second_answer_lost
            csrf = await b.csrf("/collection")
            await b.http.post(
                f"/api/v1/proposals/{p['proposal_id']}/apply",
                headers={"X-CSRF-Token": csrf},
                json={"version": p["version"]},
            )
            row = await _finished(h, p["proposal_id"])
        finally:
            await b.aclose()
    assert len(ark.collection_posts) == 2 and row["state"] == "failed"
    detail = row["result"]["detail"]
    assert "partly changed" not in detail, detail
    assert "the last one may be in it too, so your binder may have the whole change" in detail, detail


async def test_a_card_taken_out_and_added_in_another_category_is_a_move(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [
        {"action": "remove", "name": "Cultivate"},
        {"action": "add", "name": "Cultivate", "quantity": 1, "category": "Ramp"},
    ]
    p = await _plan(stack, token, changes)
    assert p["ok"], p
    assert "Cultivate" in p["diff"] and "Ramp" in p["diff"] and "unchanged" not in p, p
    await apply_any(stack.h, token, p["proposal_id"])
    (row,) = _rows(stack.ark, "Cultivate")
    assert row["categories"] == ["Ramp"] and row["quantity"] == 1


async def test_some_copies_moved_to_another_category_are_refused_with_words(stack: Stack) -> None:
    token = await linked_user(stack)
    _rows(stack.ark, "Cultivate")[0]["quantity"] = 3
    changes = [
        {"action": "remove", "name": "Cultivate", "quantity": 1},
        {"action": "add", "name": "Cultivate", "quantity": 1, "category": "Ramp"},
        {"action": "add", "name": "Opt"},
    ]
    p = await _plan(stack, token, changes)
    assert not p["ok"] and "Make the two changes one after the other" in p["message"], p


async def test_changes_that_come_to_nothing_are_named(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [
        {"action": "remove", "name": "Cultivate", "quantity": 1},
        {"action": "add", "name": "Cultivate", "quantity": 1},
        {"action": "add", "name": "Opt"},
    ]
    p = await _plan(stack, token, changes)
    assert p["ok"], p
    said = "“Cultivate” is already that way, so its remove and add change nothing and are left out."
    assert said in p["warnings"], p
    assert {u["name"] for u in p["unchanged"]} == {"Cultivate"}


@pytest.mark.parametrize("categories", [["Creature"], ["Sideboard"]])
def test_the_arena_export_finds_a_companion_by_its_mark(categories: list[str]) -> None:
    body = FakeArchidekt().decks[42]
    row = next(c for c in body["cards"] if c["card"]["oracleCard"]["name"] == "Cultivate")
    row["companion"], row["categories"] = True, categories
    text = export_formats.to_arena(parse_deck(body))
    block = next(x for x in text.split("\n\n") if x.startswith("Companion\n"))
    assert "1 Cultivate" in block and text.count("Cultivate") == 1, text


async def test_a_connected_app_cannot_ask_for_the_save_numbers_of_the_pages(stack: Stack) -> None:
    token = await linked_user(stack)
    b = await linked(stack)
    try:
        app = await stack.h.http.get("/api/v1/saves/abc123", headers={"Authorization": f"Bearer {token}"})
        assert app.status_code == 404 and app.json()["message"] == "No such save.", app.text
        assert (await b.http.get("/api/v1/saves/abc123")).json()["state"] == "absent"
    finally:
        await b.aclose()


async def test_a_sent_time_of_400_digits_is_no_error() -> None:
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "query_string": b"",
        "headers": [(saves.HEADER.lower().encode(), b"a1"), (saves.SENT_AGO.lower().encode(), b"9" * 400)],
    }

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def work() -> Response:
        return JSONResponse({"ok": True})

    answer = await saves.Answers().once(SUB, Request(scope, receive), work)
    assert answer.status_code == 409


async def test_a_new_deck_plan_names_the_printing_and_finish_of_each_line(stack: Stack) -> None:
    token = await linked_user(stack)
    text = "1 Sol Ring (cmr) 472\n1 Sol Ring (cmr) 472 *F*\n1 Opt"
    p = structured(await call(stack.h, token, "propose_new_deck", {"name": "Two", "decklist_text": text}))
    assert p["ok"], p
    lines = [x for x in p["diff"].splitlines() if "Sol Ring" in x]
    assert len(lines) == len(set(lines)) == 2, p["diff"]
    assert "(CMR 472)" in lines[0] and "(CMR 472, Foil)" in lines[1], lines


def test_a_new_deck_with_too_many_cards_names_the_same_limit_whichever_check_finds_it() -> None:
    many = _said(normalise_cards, json_text=json.dumps({"cards": [{"name": "Island", "quantity": 401}]}))
    more = _said(normalise_cards, json_text=json.dumps({"cards": [{"name": "Island", "quantity": 10_000}]}))
    assert "300 rows, 400 cards" in many
    assert "400" in more and "9,999" not in more, more


@pytest.mark.parametrize("name", ["Sideboard", "Maybeboard"])
@pytest.mark.parametrize(
    ("in_deck", "in_price", "words"),
    [
        (False, True, "Not in price off"),
        (True, False, "Not in deck off"),
        (True, True, "Not in deck off, Not in price off"),
        (False, False, ""),
    ],
)
def test_the_words_for_a_side_category_name_only_what_differs(
    name: str, in_deck: bool, in_price: bool, words: str
) -> None:
    state = {"name": name, "isPremier": False, "includedInDeck": in_deck, "includedInPrice": in_price}
    assert _settings_words(state) == words


def test_the_sentence_for_a_category_that_starts_as_usual_reads_well() -> None:
    state = {"name": "Ramp", "isPremier": False, "includedInDeck": True, "includedInPrice": False}
    said = CATEGORY_NOT_BACK.format(name="Ramp", what=_settings_words(state))
    assert said.endswith("Set on its Categories page: Not in price on.") and "to on on" not in said


BAD = {"action": "nope", "card_name": "Opt"}


@pytest.mark.parametrize(
    ("read", "given", "words"),
    [
        (parse_changes, [_change("add", "Opt"), BAD], "Change 2: "),
        (parse_changes, ["x"], "Change 1 must"),
        (parse_custom_card_changes, [{"action": "nope"}], "Change 1: "),
        (lambda x: normalise_cards(cards=x), [{"card_name": ""}], "Card 1: "),
        (lambda x: normalise_cards(json_text=json.dumps({"cards": x})), [{"quantity": 0}], "Card 1: "),
    ],
)
def test_messages_count_changes_and_cards_from_one(read: Any, given: Any, words: str) -> None:
    assert _said(read, given).startswith(words)


async def test_check_plan_names_the_change_that_is_wrong(stack: Stack) -> None:
    await linked_user(stack)
    out = await stack.gw.decks.check_plan(
        SUB, "42", [_change("add", "Opt"), BAD, _change("nope", "Sol Ring")]
    )
    said = [x["message"] for x in out["problems"]]
    assert [x.split(":")[0] for x in said] == ["Change 2", "Change 3"], said


async def test_a_package_tag_that_is_wrong_is_not_called_change_0(stack: Stack) -> None:
    await linked_user(stack)
    deck = await stack.gw.decks.get_own_deck(SUB, "42")
    with pytest.raises(DeckError) as refused:
        await stack.gw.decks._package_tag(SUB, deck, "a,b", "#112233")
    assert str(refused.value).startswith("A label is at most")


async def test_two_rows_of_a_card_in_one_category_do_not_read_alike(stack: Stack) -> None:
    token = await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["categories"] = ["Ramp"]
    foil = _twin(stack.ark, "Cultivate", modifier="Foil", categories=["Ramp"])
    changes = [
        {"action": "set_quantity", "name": "Cultivate", "quantity": 2, "relation_id": r["id"]}
        for r in (row, foil)
    ]
    p = await _plan(stack, token, changes)
    assert p["ok"], p
    lines = [x for x in p["diff"].splitlines() if "Cultivate" in x]
    assert len(set(lines)) == 2 and any("Foil" in x for x in lines), p["diff"]


@pytest.mark.parametrize("amend", [False, True])
@pytest.mark.parametrize("zone", ["side", "main"])
async def test_a_row_of_the_other_zone_is_refused(stack: Stack, zone: str, amend: bool) -> None:
    token = await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    if zone == "main":
        _category(stack.ark, "Maybeboard", counts=False)
        row["categories"] = ["Maybeboard"]
    change = {"action": "remove", "name": "Cultivate", "relation_id": row["id"], "zone": zone}
    if amend:
        first = await _plan(stack, token, [{"action": "add", "name": "Opt"}])
        args = {"proposal_id": first["proposal_id"], "version": 1, "changes": [change]}
        p = structured(await call(stack.h, token, "amend_proposal", args))
    else:
        p = await _plan(stack, token, [change])
    assert not p["ok"] and f"row {row['id']} is in the" in p["message"], p


async def test_a_row_of_the_zone_named_is_changed(stack: Stack) -> None:
    token = await linked_user(stack)
    _category(stack.ark, "Maybeboard", counts=False)
    row = _rows(stack.ark, "Cultivate")[0]
    row["categories"] = ["Maybeboard"]
    change = {"action": "remove", "name": "Cultivate", "relation_id": row["id"], "zone": "side"}
    assert (await _plan(stack, token, [change]))["ok"]


async def test_a_page_s_waiting_change_can_be_amended_with_what_it_holds(stack: Stack) -> None:
    await linked_user(stack)
    svc = stack.gw.decks
    own = {**_change("add", "Opt"), "mana_value": 7, "companion": True, "flipped_default": True}
    p = await svc.propose(SUB, "42", [own], row_flags=True)
    held = svc.db.get_proposal(p["proposal_id"], SUB)["changes"]
    out = await svc.amend(SUB, p["proposal_id"], [*held, _change("add", "Shock")], version=1)
    now = svc.db.get_proposal(out["proposal_id"], SUB)["changes"]
    assert now[0] == held[0] and now[0]["mana_value"] == 7 and now[0]["companion"] is True
    assert [c["card_name"] for c in now] == ["Opt", "Shock"]
    with pytest.raises(DeckError, match="mana_value does not go with add"):
        await svc.amend(SUB, p["proposal_id"], [{**held[0], "mana_value": 9}], version=2)


@pytest.mark.parametrize("change", ["add", "set_quantity"])
async def test_a_new_copy_of_a_commander_in_two_rows_goes_to_the_other_row(stack: Stack, change: str) -> None:
    await linked_user(stack)
    lead = _rows(stack.ark, AESI)[0]
    other = _twin(stack.ark, AESI, categories=["Creatures"], quantity=1)
    count = 1 if change == "add" else lead["quantity"] + 2
    p = await stack.gw.decks.propose(SUB, "42", [_change(change, AESI, quantity=count)])
    assert "stays in the commander zone, now with 1 copy" in p["diff"], p["diff"]
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert (lead["quantity"], other["quantity"]) == (1, 2)


def test_two_counts_of_one_row_are_refused() -> None:
    row = {"relation_id": 1052}
    two = [_change("set_quantity", "Sol Ring", quantity=n, **row) for n in (2, 3)]
    assert "two counts in one change, 2 and 3" in _said(parse_changes, two)
    assert "two counts in one change" in _said(parse_changes, two, row_flags=True)
    assert len(parse_changes(two, row_flags=True, stored=True)) == 2
    assert len(parse_changes([two[0], two[0]])) == 2
    assert len(parse_changes([two[0], {**two[1], "relation_id": 1053}])) == 2


async def test_combining_two_counts_of_one_card_says_what_to_do(stack: Stack) -> None:
    await linked_user(stack)
    ids = []
    for n in (2, 3):
        p = await stack.gw.decks.propose(SUB, "42", [_change("set_quantity", "Sol Ring", quantity=n)])
        ids.append(p["proposal_id"])
    with pytest.raises(DeckError, match="More than one of these proposals sets its count"):
        await stack.gw.decks.combine(SUB, ids)


async def test_the_plan_names_the_row_that_gets_the_copy(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["categories"], row["quantity"] = ["Ramp"], 1
    _twin(stack.ark, "Cultivate", modifier="Foil", categories=["Green"], quantity=2)
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", "Cultivate", finish="foil")])
    (line,) = [x for x in p["diff"].splitlines() if "Cultivate" in x]
    assert "Foil" in line and "Green" in line and "(3 -> 4)" in line, line


@pytest.mark.parametrize("stored", ["", ",#656565", "Buy, later", "Have,#37d67a"])
def test_a_restore_writes_the_tag_as_it_was(stored: str) -> None:
    then = FakeArchidekt().decks[42]
    for c in then["cards"]:
        c["label"] = stored
    now = copy.deepcopy(then)
    now["cards"][0]["quantity"] += 1
    now["cards"][1]["label"] = "Lend,#112233"
    gone = now["cards"].pop(2)
    payload, _lines = restore_rows(parse_deck(then), parse_deck(now))
    sent = {e["cardid"]: e["modifications"].get("label") for e in payload}
    assert len(sent) == 3 and set(sent.values()) == {stored}, (gone["card"]["id"], sent)


async def test_a_tag_taken_off_is_written_as_the_site_writes_it(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["label"] = "Have,#37d67a"
    p = await stack.gw.decks.propose(SUB, "42", [_change("set_label", "Cultivate", label="")])
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert row["label"] == ",#656565"


def test_a_commander_line_from_before_the_update_gives_no_count() -> None:
    from mtg_gateway.decks import commander_stays_text

    assert commander_stays_text({"name": "Aesi", "qty": 3}) == "Aesi stays in the commander zone."
    assert "now with 1 copy" in commander_stays_text({"name": "Aesi", "qty": 1, "others": 2})


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_a_new_finish_row_takes_the_tag_and_mana_value_of_the_card(stack: Stack, zone: str) -> None:
    await linked_user(stack)
    stack.ark.add_side_row(42, "Swamp", category="Sideboard")
    row = _rows(stack.ark, "Swamp")[-1]
    categories = ["Basics"] if zone == "main" else ["Sideboard"]
    row |= {"label": "Have,#37d67a", "customCmc": 2, "categories": categories}
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", "Swamp", finish="foil", zone=zone)])
    assert "Have" in p["diff"] and "mana value 2" in p["diff"], p["diff"]
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    new = next(c for c in _rows(stack.ark, "Swamp") if c["modifier"] == "Foil")
    assert (new["label"], new["customCmc"], new["categories"]) == ("Have,#37d67a", 2, categories), new


@pytest.mark.parametrize(("usual", "said"), [("Creature", "in Creature"), ("", "without a category")])
async def test_a_new_finish_row_beside_a_lone_commander_says_where_it_goes(
    stack: Stack, usual: str, said: str
) -> None:
    await linked_user(stack)
    lead = _rows(stack.ark, AESI)[0]
    lead["card"]["oracleCard"]["defaultCategory"] = usual
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", AESI, finish="normal")])
    assert said in p["diff"], p["diff"]
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    (new,) = [c for c in _rows(stack.ark, AESI) if c["id"] != lead["id"]]
    assert (new["categories"] or []) == ([usual] if usual else []), new


async def test_a_two_faced_card_added_by_its_front_name_keeps_the_finish_in_the_line(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    full = "Malakir Rebirth // Malakir Mire"
    row["card"]["oracleCard"]["name"] = full
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", "Malakir Rebirth", finish="foil")])
    (line,) = [x for x in p["diff"].splitlines() if "Malakir" in x]
    assert "Foil" in line, line


@pytest.mark.parametrize("value", [-1, float("nan"), "x"])
def test_a_wrong_custom_mana_value_is_named_in_words(value: Any) -> None:
    text = json.dumps({"cards": [{"name": "Opt"}, {"name": "Shock", "custom_mana_value": value}]})
    said = _said(normalise_cards, json_text=text)
    assert said.startswith("Card 2") and "custom mana value" in said and "_" not in said, said


@pytest.mark.parametrize("value", ["-1", "nan", "abc", "2,5"])
def test_a_wrong_custom_mana_value_in_a_csv_is_named_with_its_line(value: str) -> None:
    text = f'Quantity,Name,Custom Mana Value\n1,Opt,\n1,Shock,"{value}"\n'
    said = _said(normalise_cards, csv_text=text)
    assert "Line 3" in said and "custom mana value" in said and "Card 0" not in said, said


@pytest.mark.parametrize("way", ["csv", "json", "archidekt.txt"])
async def test_a_tag_with_a_comma_and_no_color_stays_whole(stack: Stack, way: str) -> None:
    _rows(stack.ark, "Cultivate")[0]["label"] = "Buy, later"
    b = await linked(stack)
    try:
        text = (await b.http.get(f"/decks/42/export.{way}")).text
    finally:
        await b.aclose()
    if way == "csv":
        assert next(c for c in parse_export(text) if c.name == "Cultivate").label == "Buy, later"
    field = {"csv": "csv_text", "json": "json_text"}.get(way, "decklist_text")
    cards = normalise_cards(**{field: text})
    assert next(c for c in cards if c["name"] == "Cultivate")["label"] == "Buy, later,#656565"


@pytest.mark.parametrize("way", ["new deck", "restore"])
async def test_a_snapshot_with_a_huge_mana_value_can_be_used(stack: Stack, way: str) -> None:
    await linked_user(stack)
    svc = stack.gw.decks
    body = stack.ark.decks[42]
    _rows(stack.ark, "Cultivate")[0]["customCmc"] = 2_000_000
    p = await svc.propose(SUB, "42", [_change("remove", "Cultivate")])
    done = await svc.apply(SUB, p["proposal_id"], via="browser", version=1)
    snap = done["result"]["snapshot_id"]
    if way == "new deck":
        stack.ark.decks.pop(42)
        made = await svc.propose_deck_from_snapshot(SUB, snap)
    else:
        made = await svc.propose_restore(SUB, snap)
    out = await svc.apply(SUB, made["proposal_id"], via="browser", version=1)
    deck = stack.ark.decks[int(out["result"]["deck_id"])] if way == "new deck" else body
    row = next(c for c in deck["cards"] if c["card"]["oracleCard"]["name"] == "Cultivate")
    assert row["customCmc"] == 2_000_000


def test_a_deck_without_a_format_is_not_called_custom() -> None:
    assert format_label(None) == "No format set" and format_label("custom") == "Custom"


@pytest.mark.parametrize("ramp", [0, 1])
async def test_a_move_of_a_card_in_two_rows_takes_both(stack: Stack, ramp: int) -> None:
    token = await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["categories"] = ["Green"]
    twin = _twin(stack.ark, "Cultivate", categories=["Ramp" if ramp else "Green"], modifier="Foil")
    changes = [
        {"action": "remove", "name": "Cultivate"},
        {"action": "add", "name": "Cultivate", "quantity": 2, "category": "Ramp"},
        {"action": "add", "name": "Opt"},
    ]
    p = await _plan(stack, token, changes)
    assert p["ok"] and "unchanged" not in p, p
    await apply_any(stack.h, token, p["proposal_id"])
    assert (row["categories"], twin["categories"]) == (["Ramp"], ["Ramp"])
    assert (row["quantity"], twin["quantity"]) == (1, 1)


async def test_the_same_move_asked_again_joins_the_waiting_one(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [
        {"action": "remove", "name": "Cultivate"},
        {"action": "add", "name": "Cultivate", "quantity": 1, "category": "Ramp"},
    ]
    first = await _plan(stack, token, changes)
    again = await _plan(stack, token, [*changes, {"action": "add", "name": "Opt"}])
    assert again["proposal_id"] == first["proposal_id"], again


@pytest.mark.parametrize("change", [("add", 1), ("set_quantity", 4), ("remove", 1)])
async def test_a_commander_in_two_commander_rows_is_not_said_to_lose_rows(
    stack: Stack, change: tuple[str, int]
) -> None:
    await linked_user(stack)
    _rows(stack.ark, AESI)[0]["quantity"] = 2
    _twin(stack.ark, AESI, modifier="Normal", quantity=1)
    p = await stack.gw.decks.propose(SUB, "42", [_change(change[0], AESI, quantity=change[1])])
    assert "stays in the commander zone, now with" in p["diff"], p["diff"]
    assert "are removed" not in p["diff"] and "other rows" not in p["diff"], p["diff"]


async def test_a_list_pasted_on_the_page_joins_the_row_it_then_moves(stack: Stack) -> None:
    await linked_user(stack)
    _category(stack.ark, "Sideboard", counts=False)
    stack.ark.add_side_row(42, "Swamp", category="Maybeboard")
    held = _rows(stack.ark, "Swamp")[-1]
    before = len(stack.ark.decks[42]["cards"])
    add = _change("add", "Swamp", quantity=2, zone="side", category="Sideboard")
    p = await stack.gw.decks.propose(SUB, "42", [add], row_flags=True)
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert held["quantity"] == 3 and len(stack.ark.decks[42]["cards"]) == before


async def test_two_finishes_in_one_plan_are_two_new_rows_in_words(stack: Stack) -> None:
    await linked_user(stack)
    stack.ark.add_side_row(42, "Swamp", category="Sideboard")
    row = _rows(stack.ark, "Swamp")[-1]
    row |= {"categories": ["Basics"], "label": "Have,#37d67a", "customCmc": 2_000_000}
    adds = [_change("add", "Swamp", finish=f) for f in ("foil", "etched")]
    p = await stack.gw.decks.propose(SUB, "42", adds)
    assert "mana value 2000000, Foil" in p["diff"] and "mana value 2000000, Etched" in p["diff"], p["diff"]
    assert "e+06" not in p["diff"]


async def test_a_tag_on_a_two_faced_card_added_by_its_front_name_is_not_called_missing(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["card"]["oracleCard"]["name"] = "Delver of Secrets // Insectile Aberration"
    add = _change("add", "Delver of Secrets", label="Buy", color="#112233")
    p = await stack.gw.decks.propose(SUB, "42", [add])
    done = await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert done["result"]["verified"] is True, done


async def test_check_deck_changes_works_beside_a_waiting_change(stack: Stack) -> None:
    token = await linked_user(stack)
    await _plan(stack, token, [{"action": "add", "name": "Opt"}])
    args = {"deck_id": "42", "changes": [{"action": "set_label", "name": "Cultivate", "label": "Buy"}]}
    out = structured(await call(stack.h, token, "check_deck_changes", args))
    assert out["ok"] and "adds_to" in out, out


@pytest.mark.parametrize("maker", ["set_category", "add"])
async def test_a_later_commander_request_replaces_any_earlier_one(stack: Stack, maker: str) -> None:
    token = await linked_user(stack)
    first = "Fathom Mage" if maker == "set_category" and _rows(stack.ark, "Fathom Mage") else "Opt"
    if maker == "set_category" and first == "Opt":
        first = "Cultivate"
    await _plan(stack, token, [{"action": maker, "name": first, "category": "Commander"}])
    p = await _plan(stack, token, [{"action": "set_commander", "name": "Sol Ring"}])
    assert "no longer made the commander" in json.dumps(p, ensure_ascii=False), p
    await apply_any(stack.h, token, p["proposal_id"])
    lead = [
        c["card"]["oracleCard"]["name"]
        for c in stack.ark.decks[42]["cards"]
        if "Commander" in (c["categories"] or [])
    ]
    assert lead == ["Sol Ring"]
    if maker == "add":
        assert _rows(stack.ark, "Opt")


async def test_a_change_waiting_from_before_an_update_is_looked_at_again(stack: Stack) -> None:
    await linked_user(stack)
    svc = stack.gw.decks
    _twin(stack.ark, AESI, categories=["Creatures"])
    p = await svc.propose(SUB, "42", [_change("add", AESI)])
    rows = svc.db.get_proposal(p["proposal_id"], SUB)["rows"]
    rows[0]["fold"] = {**rows[0]["fold"], "qty": 2, "others": 1}
    with svc.db._lock:
        svc.db._conn.execute(
            "UPDATE proposals SET rows_json = ? WHERE id = ?", (json.dumps(rows), p["proposal_id"])
        )
    sent = len(stack.ark.patches)
    with pytest.raises(DeckError, match="The deck or the gateway changed since this was made. Reviewed"):
        await svc.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert len(stack.ark.patches) == sent


async def test_an_add_in_a_finish_the_card_is_not_offered_in_is_warned_in_the_plan(stack: Stack) -> None:
    await linked_user(stack)
    _rows(stack.ark, "Cultivate")[0]["card"]["options"] = ["Normal"]
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", "Cultivate", finish="foil")])
    assert "does not come in Foil" in " ".join(p["warnings"]), p
    with pytest.raises(DeckError, match="does not come in Foil"):
        await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)


async def test_two_adds_go_to_the_two_rows_they_name(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Cultivate")[0]
    row["categories"] = ["Green"]
    twin = _twin(stack.ark, "Cultivate", categories=["Ramp"])
    lead = _rows(stack.ark, AESI)[0]
    other = _twin(stack.ark, AESI, categories=["Creatures"])
    adds = [
        _change("add", "Cultivate", quantity=1, category="Ramp"),
        _change("add", "Cultivate", quantity=2, category="Green"),
        _change("add", AESI, quantity=2, category="Creatures"),
        _change("add", AESI, quantity=1, category="Commander"),
    ]
    p = await stack.gw.decks.propose(SUB, "42", adds)
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    assert [r["quantity"] for r in (row, twin, lead, other)] == [3, 2, 2, 3], p["diff"]


@pytest.mark.parametrize("way", ["counts in the deck", "finish"])
async def test_a_side_add_without_a_side_category_stays_beside_the_card(stack: Stack, way: str) -> None:
    await linked_user(stack)
    _category(stack.ark, "Maybeboard", counts=False)
    _category(stack.ark, "Considering", counts=False)
    stack.ark.add_side_row(42, "Swamp", category="Considering")
    more = {"category": "Draw"} if way == "counts in the deck" else {"finish": "foil"}
    p = await stack.gw.decks.propose(SUB, "42", [_change("add", "Swamp", quantity=2, zone="side", **more)])
    await stack.gw.decks.apply(SUB, p["proposal_id"], via="browser", version=1)
    rows = [c for c in _rows(stack.ark, "Swamp") if c["categories"]]
    assert {c["categories"][0] for c in rows} == {"Considering"}, p["diff"]
    assert sum(c["quantity"] for c in rows) == 3


async def test_the_finish_warning_stands_on_its_own_row_only(stack: Stack) -> None:
    await linked_user(stack)
    row = _rows(stack.ark, "Sol Ring")[0]
    twin = _twin(stack.ark, "Sol Ring", categories=["Ramp"])
    twin["card"] |= {"edition": {"editioncode": "sld"}, "collectorNumber": "9", "options": ["Normal", "Foil"]}
    row["card"]["options"] = ["Normal"]
    changes = [_change("set_finish", "Sol Ring", finish="foil", relation_id=r["id"]) for r in (row, twin)]
    p = await stack.gw.decks.propose(SUB, "42", changes)
    assert ["not_made" in r for r in p["rows"]] == [True, False], p["rows"]


async def test_a_tag_known_on_the_deck_keeps_its_color(stack: Stack) -> None:
    await linked_user(stack)
    _rows(stack.ark, "Sol Ring")[0]["label"] = "Trade,#00ff00"
    p = await stack.gw.decks.propose(SUB, "42", [_change("set_label", "Cultivate", label="trade")])
    assert "(#00ff00)" in p["diff"], p["diff"]
