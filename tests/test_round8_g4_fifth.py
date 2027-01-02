from __future__ import annotations

import contextlib
import json
from typing import Any

import httpx
import pytest

from mtg_gateway.decks import Change, DeckError, normalise_cards

from .conftest import COLLECTION, Stack, stack_with
from .test_deck_custom_cards import _seed
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_round8_g4_rows import OPT, apply, own_rows, propose, second_row, stop_after
from .test_round8_g4_second import tags

stack_options = stack_with(COLLECTION)


def rows_of(stack: Stack, name: str) -> list[dict[str, Any]]:
    return [c for c in stack.ark.decks[42]["cards"] if c["card"]["oracleCard"]["name"] == name]


def boards(stack: Stack, **counted: bool) -> None:
    deck = stack.ark.decks[42]
    kept = [c for c in deck["categories"] if c["name"] not in ("Maybeboard", "Sideboard")]
    deck["categories"] = kept + [
        {"id": 70 + i, "name": n, "isPremier": False, "includedInDeck": on, "includedInPrice": on}
        for i, (n, on) in enumerate(counted.items())
    ]


async def test_a_card_for_the_maybeboard_stays_out_when_the_maybeboard_counts(stack: Stack) -> None:
    token = await linked_user(stack)
    boards(stack, Maybeboard=True)
    made = await propose(stack, token, [{"action": "add", "name": "Opt", "zone": "side"}])
    assert (await apply(stack, made["proposal_id"]))["state"] == "applied"
    assert [c["categories"] for c in rows_of(stack, "Opt")] == [["Sideboard"]]


@pytest.mark.parametrize("named", ["Maybeboard", "Sideboard"])
@pytest.mark.parametrize("turned", [False, True])
async def test_an_add_grows_the_row_of_the_named_board(stack: Stack, named: str, turned: bool) -> None:
    token = await linked_user(stack)
    boards(stack, Maybeboard=False, Sideboard=False)
    second_row(stack, label="")
    both = ["Maybeboard", "Sideboard"]
    for row, board in zip(own_rows(stack), both[::-1] if turned else both, strict=True):
        row["categories"] = [board]
    made = await propose(
        stack, token, [{"action": "add", "name": "Sol Ring", "zone": "side", "category": named}]
    )
    assert named in made["diff"]
    await apply(stack, made["proposal_id"])
    assert {c["categories"][0]: c["quantity"] for c in own_rows(stack)} == {
        b: 2 if b == named else 1 for b in both
    }


@pytest.mark.parametrize("joined", [False, True])
async def test_one_plan_gives_a_new_tag_one_color(stack: Stack, joined: bool) -> None:
    token = await linked_user(stack)
    first = {"action": "set_label", "name": "Forest", "label": "Buy", "color": "#ff0000"}
    then = {"action": "add", "name": "Opt", "label": "buy"}
    made = await propose(stack, token, [first] if joined else [first, then])
    if joined:
        made = await propose(stack, token, [then])
    await apply(stack, made["proposal_id"])
    assert tags(stack) == ["Buy,#ff0000"]


async def test_a_waiting_tag_can_get_another_spelling(stack: Stack) -> None:
    token = await linked_user(stack)
    for said in ("Buy", "BUY"):
        made = await propose(
            stack, token, [{"action": "set_label", "name": "Forest", "label": said, "color": "#ff0000"}]
        )
    await apply(stack, made["proposal_id"])
    assert tags(stack) == ["BUY,#ff0000"]


@pytest.mark.parametrize("page", [False, True])
async def test_the_tag_of_a_custom_card_can_get_another_spelling(stack: Stack, page: bool) -> None:
    await linked_user(stack)
    _seed(stack.ark)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    if page:
        rows_of(stack, "Forest")[0]["label"] = "Buy,#ff0000"
    for change in ({"action": "add", "label": "Buy"}, {"action": "set_quantity", "label": "BUY"}):
        asked = [{**change, "custom_card_id": 41, "color": "#ff0000"}]
        made = await decks.propose_custom_cards(sub, "42", asked, back_ok=page)
        await decks.apply(sub, made["proposal_id"], via="browser")
    assert [c["label"] for c in stack.ark.decks[42]["customCards"]] == ["BUY,#ff0000"]


@pytest.mark.parametrize(
    ("change", "field", "want"),
    [
        ({"action": "set_finish", "finish": "foil"}, "modifier", "Foil"),
        ({"action": "set_label", "label": "Buy", "color": "#ff0000"}, "label", "Buy,#ff0000"),
        ({"action": "set_mana_value", "mana_value": 3}, "customCmc", 3),
    ],
)
async def test_a_row_that_is_right_is_not_written_again(
    stack: Stack, change: dict[str, Any], field: str, want: Any
) -> None:
    token = await linked_user(stack)
    second_row(stack, label="")
    own_rows(stack)[0][field] = want
    made = await propose(stack, token, [{**change, "name": "Sol Ring"}])
    sent: list[int] = []
    usual = stack.ark.transport.handler

    def seen(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/42/modifyCards" in req.url.path:
            sent.extend(c["deckRelationId"] for c in json.loads(req.content)["cards"])
        return usual(req)

    stack.ark.transport.handler = seen
    assert (await apply(stack, made["proposal_id"]))["state"] == "applied"
    assert sent == [90002]
    assert [c[field] for c in own_rows(stack)] == [want, want]


async def test_the_rest_counts_a_card_in_order(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Ramp"]
    asked = [
        {"action": "set_quantity", "name": "Sol Ring", "quantity": 3},
        {"action": "add", "name": "Sol Ring", "label": "Buy", "categories": ["New one"]},
        {"action": "add", "name": "Sol Ring", "label": "Later"},
    ]
    made = await propose(stack, token, asked)
    usual = stop_after(stack, 1)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    lines = [line for line in rest["diff"].splitlines() if "Sol Ring" in line]
    assert len(lines) == 2 and "the row" in lines[0] and "the row" not in lines[1], rest["diff"]


async def test_our_own_csv_keeps_a_tag_named_default(stack: Stack) -> None:
    await linked_user(stack)
    own_rows(stack)[0]["label"] = "default"
    b = Browser(stack.h)
    await b.login()
    text = (await b.http.get("/decks/42/export.csv")).text
    sol = next(c for c in normalise_cards(csv_text=text) if c["name"] == "Sol Ring")
    assert sol["label"] == "default,#656565"


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_a_count_beside_an_add_with_the_tag_of_the_only_row(stack: Stack, zone: str) -> None:
    token = await linked_user(stack)
    boards(stack, Maybeboard=False)
    own_rows(stack)[0].update(label="Buy,#ff0000", categories=["Maybeboard"] if zone == "side" else [])
    asked = [
        {"action": "set_quantity", "name": "Sol Ring", "quantity": 3, "zone": zone},
        {"action": "add", "name": "Sol Ring", "label": "Buy", "zone": zone},
    ]
    made = await propose(stack, token, asked)
    assert made["ok"], made
    assert (await apply(stack, made["proposal_id"]))["state"] == "applied"
    assert [(c["quantity"], c["label"]) for c in own_rows(stack)] == [(4, "Buy,#ff0000")]


@pytest.mark.parametrize("sent", [1, 2])
async def test_the_rest_keeps_each_board_and_the_count(stack: Stack, sent: int) -> None:
    token = await linked_user(stack)
    boards(stack, Maybeboard=False, Sideboard=False, Later=False)
    own_rows(stack)[0].update(label="Buy,#ff0000", categories=["Sideboard"], quantity=3)
    add = {"action": "add", "name": "Sol Ring", "zone": "side"}
    asked = [
        {**add, "label": "Buy", "category": "Maybeboard"},
        {**add, "label": "Buy", "category": "Later"},
        {**add, "category": "Sideboard", "quantity": 2},
    ]
    made = await propose(stack, token, asked)
    usual = stop_after(stack, sent)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    await apply(stack, rest["proposal_id"])
    ends = {c["categories"][0]: c["quantity"] for c in own_rows(stack)}
    assert ends == {"Maybeboard": 1, "Later": 1, "Sideboard": 5}


@pytest.mark.parametrize("joined", [False, True])
async def test_a_new_color_of_a_tag_goes_to_the_next_card_too(stack: Stack, joined: bool) -> None:
    token = await linked_user(stack)
    rows_of(stack, "Forest")[0]["label"] = "Buy,#ff0000"
    first = {"action": "set_label", "name": "Forest", "label": "Buy", "color": "#00ff00"}
    then = {"action": "add", "name": "Opt", "label": "buy"}
    made = await propose(stack, token, [first] if joined else [first, then])
    if joined:
        made = await propose(stack, token, [then])
    await apply(stack, made["proposal_id"])
    assert tags(stack) == ["Buy,#00ff00"]


async def test_the_rest_sees_a_row_that_grew_in_the_only_finish(stack: Stack) -> None:
    token = await linked_user(stack)
    printing = {"set_code": "sld", "collector_number": "1074"}
    deck = stack.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c not in own_rows(stack)]
    first = await propose(
        stack,
        token,
        [{"action": "add", "name": "Sol Ring", **printing, "finish": "etched", "category": "Ramp"}],
    )
    await apply(stack, first["proposal_id"])
    asked = [
        {"action": "add", "name": "Sol Ring", **printing, "quantity": 2},
        {"action": "set_finish", "name": "Forest", "finish": "foil"},
    ]
    made = await propose(stack, token, asked)
    usual = stop_after(stack, 1)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    await apply(stack, rest["proposal_id"])
    assert sum(c["quantity"] for c in own_rows(stack)) == 3


async def test_a_category_is_not_lent_to_another_add(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Draw"]
    asked = [
        {"action": "add", "name": "Sol Ring", "quantity": 2, "category": "Ramp"},
        {"action": "add", "name": "Sol Ring", "label": "Buy"},
    ]
    made = await propose(stack, token, asked)
    await apply(stack, made["proposal_id"])
    assert sorted((c["quantity"], c["categories"]) for c in own_rows(stack)) == [(1, ["Draw"]), (3, ["Draw"])]


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_the_plan_knows_the_only_finish_of_a_printing_in_the_deck(stack: Stack, zone: str) -> None:
    token = await linked_user(stack)
    boards(stack, Maybeboard=False, Sideboard=False)
    deck = stack.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c not in own_rows(stack)]
    a, b = ("Ramp", "Draw") if zone == "main" else ("Sideboard", "Maybeboard")
    add = {"action": "add", "name": "Sol Ring", "zone": zone}
    printing = {"set_code": "sld", "collector_number": "1074"}
    first = await propose(stack, token, [{**add, **printing, "finish": "etched", "category": a}])
    await apply(stack, first["proposal_id"])
    asked = [{**add, **printing, "quantity": 2, "category": b}, {**add, "category": a}, OPT]
    made = await propose(stack, token, asked)
    assert ("new row" in made["diff"]) is (zone == "side"), made["diff"]
    usual = stop_after(stack, 1)
    with pytest.raises(DeckError):
        await apply(stack, made["proposal_id"])
    stack.ark.transport.handler = usual
    rest = structured(await call(stack.h, token, "propose_rest", {"proposal_id": made["proposal_id"]}))
    await apply(stack, rest["proposal_id"])
    ends = {c["categories"][0]: c["quantity"] for c in own_rows(stack)}
    assert ends == ({a: 4} if zone == "main" else {a: 2, b: 2})


@pytest.mark.parametrize("refused", [False, True])
async def test_the_finish_lookups_of_one_plan_have_a_limit(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, refused: bool
) -> None:
    await linked_user(stack)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    deck = await decks.get_own_deck(sub, "42")
    cards = [c for c in deck.cards if c.set_code and c.collector_number][:20]
    for c in cards:
        c.modifier = "Foil"
    asked: list[str] = []

    async def silent(_wanted: Any) -> dict[Any, Any]:
        return {}

    async def look(_token: str, name: str, **_more: Any) -> dict[str, Any]:
        asked.append(name)
        if refused:
            raise DeckError("upstream", "busy")
        return {"id": 1, "options": ["Foil"]}

    monkeypatch.setattr(decks, "_made_as", silent)
    monkeypatch.setattr(decks.client, "resolve_card", look)
    adds = [
        Change("add", c.name, set_code=c.set_code.lower(), collector_number=c.collector_number) for c in cards
    ]
    with pytest.raises(DeckError) as err:
        await decks._own_finishes(sub, deck, adds)
    assert err.value.kind == "unavailable" and "Name the finish" in str(err.value)
    assert len(asked) == (1 if refused else 8)
    if not refused:
        for _ in range(2):
            with contextlib.suppress(DeckError):
                made = await decks._own_finishes(sub, deck, adds)
        assert len(asked) == 20 and all(ch.finish == "Foil" for ch in made)


WHERE = [("main", "Ramp", "Draw"), ("side", "Sideboard", "Maybeboard")]
SLD = {"set_code": "sld", "collector_number": "1074"}


async def only_etched(stack: Stack, token: str, zone: str, board: str) -> dict[str, Any]:
    boards(stack, Maybeboard=False, Sideboard=False)
    deck = stack.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c not in own_rows(stack)]
    add = {"action": "add", "name": "Sol Ring", "zone": zone}
    first = await propose(stack, token, [{**add, **SLD, "finish": "etched", "category": board}])
    await apply(stack, first["proposal_id"])
    return add


def nobody_answers(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []

    async def silent(_wanted: Any) -> dict[Any, Any]:
        return {}

    async def busy(_token: str, name: str, **_more: Any) -> dict[str, Any]:
        asked.append(name)
        raise DeckError("unavailable", "busy")

    decks = stack.gw.decks
    decks._printings.clear()
    monkeypatch.setattr(decks, "_made_as", silent)
    monkeypatch.setattr(decks.client, "resolve_card", busy)
    return asked


@pytest.mark.parametrize(("zone", "a", "b"), WHERE)
async def test_the_deck_itself_tells_the_finish_of_its_printing(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, zone: str, a: str, b: str
) -> None:
    token = await linked_user(stack)
    add = await only_etched(stack, token, zone, a)
    own_rows(stack)[0]["card"]["options"] = ["Etched"]
    with monkeypatch.context() as quiet:
        asked = nobody_answers(stack, quiet)
        changes = [{**add, **SLD, "quantity": 2, "category": b}, {**add, "category": a}]
        made = await propose(stack, token, changes)
    assert made["ok"] and not asked, made
    assert ("new row" in made["diff"]) is (zone == "side"), made["diff"]
    await apply(stack, made["proposal_id"])
    ends = {c["categories"][0]: c["quantity"] for c in own_rows(stack)}
    assert ends == ({a: 4} if zone == "main" else {a: 2, b: 2})


@pytest.mark.parametrize(("zone", "a", "b"), WHERE)
async def test_a_plan_never_names_a_row_it_does_not_know(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, zone: str, a: str, b: str
) -> None:
    token = await linked_user(stack)
    add = await only_etched(stack, token, zone, a)
    own_rows(stack)[0]["card"].pop("options", None)
    nobody_answers(stack, monkeypatch)
    plain = [{**add, **SLD, "quantity": 2, "category": b}]
    made = await propose(stack, token, plain)
    assert not made["ok"] and made["message"] == (
        "The finishes of “Sol Ring” (SLD 1074) can't be looked up right now, so this change can't tell which "
        "row the copies go to. Name the finish (normal, foil or etched), or try again."
    )
    for sure in ({"finish": "etched"}, {"label": "Buy"}):
        assert (await propose(stack, token, [{**plain[0], **sure}]))["ok"]


async def test_a_new_row_needs_no_finish(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    token = await linked_user(stack)
    await only_etched(stack, token, "side", "Sideboard")
    own_rows(stack)[0]["card"].pop("options", None)
    nobody_answers(stack, monkeypatch)
    made = await propose(stack, token, [{"action": "add", "name": "Sol Ring", **SLD}])
    assert made["ok"] and "Add 1 Sol Ring" in made["diff"]
