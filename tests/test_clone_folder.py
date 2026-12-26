from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway import formatting
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.decks import DeckError, split_label

from .conftest import Stack
from .fake_archidekt import FakeArchidekt
from .test_deck_custom_cards import _seed as seed_custom_cards
from .test_decks_and_proxy import Browser, call, linked_user, structured

SUB = "user-1"


async def _apply(stack: Stack, pid: str) -> dict:
    out = await stack.h.app.state.gateway.decks.apply(SUB, pid, via="browser")
    assert out.get("state") == "applied", out
    return out


async def test_a_clone_into_a_folder_lands_there_with_the_default_name(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    await linked_user(stack)
    decks = h.app.state.gateway.decks
    folder = await decks.create_folder(SUB, "Brews")
    p = await decks.propose_clone(SUB, "42", folder_id=int(folder["id"]))
    assert p["changes"]["folder_id"] == int(folder["id"]), p
    assert p["rows"][0]["folder"] == "Brews", p["rows"]
    before = set(ark.decks)
    await _apply(stack, p["proposal_id"])
    (new_id,) = set(ark.decks) - before
    assert ark.decks[new_id]["name"] == "Copy of - Sample Commander Deck"
    assert ark.deck_folder[new_id] == int(folder["id"])


async def test_a_clone_without_a_folder_still_goes_to_the_root_folder(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    await linked_user(stack)
    decks = h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42", "Plain copy")
    assert "folder_id" not in p["changes"], p
    before = set(ark.decks)
    await _apply(stack, p["proposal_id"])
    (new_id,) = set(ark.decks) - before
    assert ark.decks[new_id]["name"] == "Plain copy"
    assert ark.deck_folder[new_id] == 1000 + ark.users["alice"]["id"]


async def test_a_clone_into_a_folder_that_is_not_the_members_is_refused(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    await linked_user(stack)
    decks = h.app.state.gateway.decks
    before = decks.db.count_pending_proposals(SUB)
    calls = len(ark.calls)
    with pytest.raises(DeckError) as exc:
        await decks.propose_clone(SUB, "42", folder_id=987654)
    assert exc.value.kind == "not_found"
    assert decks.db.count_pending_proposals(SUB) == before
    assert all(m == "GET" for m, _p in ark.calls[calls:]), ark.calls[calls:]


FORMATTED = json.dumps(
    {
        "ops": [
            {"insert": "Beats"},
            {"attributes": {"header": 1}, "insert": "\n"},
            {"insert": "Play "},
            {"attributes": {"bold": True}, "insert": {"card-link": "Sol Ring"}},
            {"insert": " early.\n"},
        ]
    }
)
NO_DESCRIPTION = "but it does not have the source deck's description."


@pytest.mark.parametrize("deck_id", ["42", "43"])
@pytest.mark.parametrize("description", [FORMATTED, "Plain words, as older decks have them", "", "\n"])
async def test_a_copy_holds_its_sources_description_with_the_formatting(
    stack: Stack, deck_id: str, description: str
) -> None:
    ark = stack.ark
    await linked_user(stack)
    ark.private.discard(43)
    ark.decks[int(deck_id)]["description"] = description
    decks = stack.h.app.state.gateway.decks
    out = await _apply(stack, (await decks.propose_clone(SUB, deck_id, "Copy"))["proposal_id"])
    made = ark.decks[int(out["result"]["deck_id"])]
    assert formatting.same_description(made["description"], description)
    assert out["result"]["verified"] is True and out["result"]["mismatched_fields"] == []
    assert ark.decks[int(deck_id)]["description"] == description
    assert len(ark.updates) == bool(description)


async def test_a_copy_that_lost_the_description_is_not_called_complete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    token = await linked_user(stack)
    ark.decks[42]["description"] = FORMATTED
    ark.fail_deck_update = True
    decks = h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42", "Bare copy")
    before = set(ark.decks)
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    (new_id,) = set(ark.decks) - before
    said = f"Archidekt made the copy (https://archidekt.com/decks/{new_id}) {NO_DESCRIPTION}"
    assert exc.value.kind == "verify_mismatch" and str(exc.value) == said
    got = structured(await call(h, token, "get_proposal", {"proposal_id": p["proposal_id"]}))
    assert got["state"] == "failed"
    assert got["result"]["verified"] is False and got["result"]["mismatched_fields"] == ["description"]
    assert got["result"]["deck_id"] == str(new_id) and got["result"]["mismatched_cards"] == []
    b = Browser(h)
    await b.login()
    try:
        page = (await b.http.get(f"/proposals/{p['proposal_id']}")).text.replace("&#x27;", "'")
        assert f"{said} Check the new deck on Archidekt" in page
    finally:
        await b.aclose()


async def test_a_copy_whose_formatting_was_flattened_is_not_called_complete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    ark.decks[42]["description"] = FORMATTED
    inner = ark.transport.handler

    def flatten(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.method == "PATCH":
            made = ark.decks[max(ark.decks)]
            made["description"] = json.dumps({"ops": [{"insert": "Beats\nPlay Sol Ring early.\n"}]})
        return answer

    ark.transport.handler = flatten
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    assert str(exc.value).endswith(NO_DESCRIPTION)


def test_two_descriptions_are_the_same_only_with_the_same_words_and_formatting() -> None:
    def doc(*ops: dict) -> str:
        return json.dumps({"ops": list(ops)})

    same = formatting.same_description
    bold = {"attributes": {"bold": True}, "insert": "b"}
    assert same("a", doc({"insert": "a\n"})) and same("", "\n") and same("", doc({"insert": "\n"}))
    assert same(doc({"insert": "a"}, {"insert": "b\n"}), doc({"insert": "ab\n"}))
    assert same(doc(bold), doc(bold, {"insert": "\n"}))
    assert not same(doc(bold), "b") and not same("a", "b") and not same("a", "")


MARKS = {"customCmc": 4, "flippedDefault": True, "companion": True, "label": "Cut,#ff0000"}


def _marks(ark: FakeArchidekt, deck_id: int) -> list[tuple]:
    return [
        (
            c["card"]["id"],
            c["quantity"],
            c["categories"],
            c.get("customCmc"),
            bool(c.get("flippedDefault")),
            bool(c.get("companion")),
            split_label(tag) if (tag := c.get("label") or "")[:1] not in ("", ",") else None,
        )
        for c in ark.decks[deck_id]["cards"]
    ]


def _mark(ark: FakeArchidekt) -> None:
    deck = ark.decks[42]
    deck["edhBracket"] = 3
    deck["cards"][0].update(MARKS)
    deck["cards"][1].update(customCmc=0)
    deck["cards"][2].update(flippedDefault=True)
    for c in deck["cards"][:3]:
        c.setdefault("label", ",#656565")


async def test_a_copy_gets_back_the_marks_archidekt_drops(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    _mark(ark)
    decks = stack.h.app.state.gateway.decks
    out = await _apply(stack, (await decks.propose_clone(SUB, "42", "Copy"))["proposal_id"])
    made = int(out["result"]["deck_id"])
    assert _marks(ark, made) == _marks(ark, 42) and ark.decks[made]["edhBracket"] == 3
    assert [len(p["cards"]) for p in ark.patches] == [3]
    assert out["result"]["verified"] is True and out["result"]["mismatched_cards"] == []


async def test_two_rows_of_one_card_keep_their_own_marks(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    row = ark.decks[42]["cards"][0]
    ark.decks[42]["cards"].insert(0, {**json.loads(json.dumps(row)), "id": 990001})
    row.update(customCmc=5)
    decks = stack.h.app.state.gateway.decks
    out = await _apply(stack, (await decks.propose_clone(SUB, "42", "Copy"))["proposal_id"])
    made = int(out["result"]["deck_id"])
    assert sorted(_marks(ark, made), key=str) == sorted(_marks(ark, 42), key=str)
    assert [len(p["cards"]) for p in ark.patches] == [1]


async def test_a_copy_without_the_marks_or_the_bracket_says_which(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    _mark(ark)
    names = [c["card"]["oracleCard"]["name"] for c in ark.decks[42]["cards"][:3]]
    ark.fail_deck_update = ark.fail_card_writes = True
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    assert str(exc.value).endswith(
        f" but it does not match the source for: “{names[0]}” (mana value none, not 4; show back face off, "
        f"not on), “{names[1]}” (mana value none, not 0), “{names[2]}” (show back face off, not on), "
        "and it does not have the source deck's bracket."
    ), str(exc.value)


async def test_a_backup_copy_holds_the_marks_and_the_bracket_too(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    _mark(ark)
    was = _marks(ark, 42)
    decks = stack.h.app.state.gateway.decks
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
    out = await _apply(stack, (await decks.propose(SUB, "42", [change]))["proposal_id"])
    backup = int(out["result"]["backup_deck_id"])
    assert _marks(ark, backup) == was and ark.decks[backup]["edhBracket"] == 3
    assert "Automatic backup made by" in ark.decks[backup]["description"]


async def test_a_backup_copy_whose_marks_are_refused_does_not_stop_the_edit(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    _mark(ark)
    inner = ark.transport.handler
    refused = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/modifyCards/v2/") and "/decks/42/" not in request.url.path:
            refused.append(request.url.path)
            return httpx.Response(503, json={"detail": "Service unavailable."})
        return inner(request)

    ark.transport.handler = handler
    decks = stack.h.app.state.gateway.decks
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
    out = await _apply(stack, (await decks.propose(SUB, "42", [change]))["proposal_id"])
    assert len(refused) == 1 and out["result"]["backup_deck_id"]


async def test_a_custom_card_or_a_maybeboard_card_left_out_of_a_copy_is_named(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    seed_custom_cards(ark)
    ark.decks[42]["cards"][0]["categories"] = ["Maybeboard"]
    side = ark.decks[42]["cards"][0]["card"]["oracleCard"]["name"]
    decks = stack.h.app.state.gateway.decks
    change = {"action": "add", "custom_card_id": 41, "quantity": 2}
    await _apply(stack, (await decks.propose_custom_cards(SUB, "42", [change]))["proposal_id"])
    [custom] = parse_deck(ark.decks[42]).custom_cards
    p = await decks.propose_clone(SUB, "42")
    inner = ark.transport.handler

    def drop(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path == "/api/decks/copy/":
            made = ark.decks[max(ark.decks)]
            made["cards"] = made["cards"][1:]
            ark.custom_adds_dropped = True
        return answer

    ark.transport.handler = drop
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    assert side in str(exc.value) and custom.name in str(exc.value)


def _other_finish(rows: list[dict]) -> None:
    rows[0]["modifier"] = "Foil"


def _other_category(rows: list[dict]) -> None:
    rows[0]["categories"] = ["Elsewhere"]


def _other_printing(rows: list[dict]) -> None:
    rows[0]["card"]["id"] += 99999


def _rows_merged(rows: list[dict]) -> None:
    rows[1]["quantity"] += rows.pop(0)["quantity"]


@pytest.mark.parametrize("change", [_other_finish, _other_category, _other_printing, _rows_merged])
async def test_a_copy_with_a_row_changed_is_not_called_complete(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, change: Callable[[list[dict]], None]
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    row = ark.decks[42]["cards"][0]
    if change is _rows_merged:
        ark.decks[42]["cards"].insert(0, {**json.loads(json.dumps(row)), "id": 990001})
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    inner = ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path == "/api/decks/copy/":
            change(ark.decks[max(ark.decks)]["cards"])
        return answer

    ark.transport.handler = handler
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    name = row["card"]["oracleCard"]["name"]
    where = ", ".join(row["categories"] or []) or "no category"
    assert exc.value.kind == "verify_mismatch"
    assert f"“{name}” (no row of {row['quantity']}× (" in str(exc.value)
    assert f") in {where})" in str(exc.value), str(exc.value)


def _refuse_brackets(ark: FakeArchidekt) -> None:
    inner = ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH" and b"edhBracket" in request.content:
            return httpx.Response(400, json={"edhBracket": ["Not for this format."]})
        return inner(request)

    ark.transport.handler = handler


async def test_a_refused_bracket_does_not_cost_a_copy_its_description(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    ark.decks[42].update(description=FORMATTED, edhBracket=3)
    _refuse_brackets(ark)
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    assert str(exc.value).endswith(" but it does not have the source deck's bracket.")
    assert formatting.same_description(ark.decks[max(ark.decks)]["description"], FORMATTED)


async def test_a_refused_bracket_does_not_cost_a_backup_copy_its_description(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    ark.decks[42]["edhBracket"] = 3
    _refuse_brackets(ark)
    decks = stack.h.app.state.gateway.decks
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
    out = await _apply(stack, (await decks.propose(SUB, "42", [change]))["proposal_id"])
    backup = int(out["result"]["backup_deck_id"])
    assert "Automatic backup made by" in ark.decks[backup]["description"]


async def test_a_backup_copy_read_too_early_still_gets_its_marks(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    _mark(ark)
    was = _marks(ark, 42)
    inner = ark.transport.handler
    early = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == f"/api/decks/{max(ark.decks)}/" and max(ark.decks) > 43:
            early.append(path)
            if len(early) == 1:
                return httpx.Response(404, json={"detail": "Not found."})
        return inner(request)

    ark.transport.handler = handler
    decks = stack.h.app.state.gateway.decks
    change = {"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}
    out = await _apply(stack, (await decks.propose(SUB, "42", [change]))["proposal_id"])
    assert len(early) >= 2 and _marks(ark, int(out["result"]["backup_deck_id"])) == was


async def test_a_custom_card_in_another_category_of_the_copy_is_named(stack: Stack) -> None:
    ark = stack.ark
    await linked_user(stack)
    seed_custom_cards(ark)
    decks = stack.h.app.state.gateway.decks
    change = {"action": "add", "custom_card_id": 41, "quantity": 2, "category": "Ramp"}
    await _apply(stack, (await decks.propose_custom_cards(SUB, "42", [change]))["proposal_id"])
    source, copy = parse_deck(ark.decks[42]), parse_deck(ark.decks[42])
    [card] = copy.custom_cards
    assert decks_mod.copy_marks(source, copy) == ([], [], [])
    card.categories = ["Elsewhere"]
    assert decks_mod.copy_marks(source, copy) == ([], [], [f"“{card.name}” (no row of 2× in Ramp)"])


def _reorder_after_writes(ark: FakeArchidekt, turn: Callable[[list[str]], list[str]]) -> None:
    inner = ark.transport.handler

    def handler(request: httpx.Request) -> httpx.Response:
        answer = inner(request)
        if request.url.path.endswith("/modifyCards/v2/"):
            for row in ark.decks[int(request.url.path.split("/")[3])]["cards"]:
                row["categories"] = turn(row["categories"] or [])
        return answer

    ark.transport.handler = handler


async def test_a_copy_whose_later_categories_come_back_in_another_order_is_right(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    _mark(ark)
    ark.decks[42]["cards"][0]["categories"] = ["Ramp", "Win Con", "Land", "Creature"]
    _reorder_after_writes(ark, lambda c: [*c[:1], *sorted(c[1:])])
    decks = stack.h.app.state.gateway.decks
    out = await _apply(stack, (await decks.propose_clone(SUB, "42", "Copy"))["proposal_id"])
    made = ark.decks[int(out["result"]["deck_id"])]
    assert made["cards"][0]["categories"] == ["Ramp", "Creature", "Land", "Win Con"]
    assert out["result"]["verified"] is True


async def test_a_copy_with_another_first_category_is_still_named(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    ark = stack.ark
    monkeypatch.setattr(decks_mod, "EDIT_REREAD_DELAY", 0.0)
    await linked_user(stack)
    _mark(ark)
    ark.decks[42]["cards"][0]["categories"] = ["Ramp", "Win Con"]
    _reorder_after_writes(ark, lambda c: c[::-1])
    decks = stack.h.app.state.gateway.decks
    p = await decks.propose_clone(SUB, "42")
    with pytest.raises(DeckError) as exc:
        await decks.apply(SUB, p["proposal_id"], via="browser")
    assert "in Ramp, Win Con)" in str(exc.value)


def test_a_restore_leaves_a_card_alone_whose_later_categories_only_changed_order() -> None:
    raw = json.loads(json.dumps(FakeArchidekt().decks[42]))
    raw["cards"][0]["categories"] = ["Ramp", "Win Con", "Land"]
    then = parse_deck(json.loads(json.dumps(raw)))
    raw["cards"][0]["categories"] = ["Ramp", "Land", "Win Con"]
    assert decks_mod.restore_rows(then, parse_deck(json.loads(json.dumps(raw)))) == ([], [])
    raw["cards"][0]["categories"] = ["Land", "Ramp", "Win Con"]
    assert decks_mod.restore_rows(then, parse_deck(raw))[0]
