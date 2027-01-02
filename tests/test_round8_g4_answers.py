from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from mtg_gateway.decks import MAX_DESCRIPTION, DeckError, parse_deck
from mtg_gateway.tool_labels import TOOLS

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import linked_user
from .test_round8_g4_lists import again
from .test_round8_g4_rows import OPT, apply, own_rows, propose, second_row

stack_options = stack_with(COLLECTION)
RING = {"action": "add", "name": "Sol Ring"}


async def test_a_deck_from_the_gateways_file_keeps_description_and_bracket(stack: Stack) -> None:
    await linked_user(stack)
    stack.ark.decks[42].update(description="Ramp, then dragons.", edhBracket=3)
    new, made, done = await again(stack, "json", "json_text")
    assert "Ramp, then dragons." in made["diff"] and "racket" in made["diff"]
    assert "Ramp, then dragons." in new["description"] and new["edhBracket"] == 3
    assert done["result"]["verified"]


def file_of(**more: Any) -> str:
    return json.dumps({"cards": [{"name": "Opt", "quantity": 1}], **more})


@pytest.mark.parametrize(
    "odd",
    [
        {"edh_bracket": 9},
        {"edh_bracket": True},
        {"edh_bracket": "3"},
        {"description": 4},
        {"description": " "},
    ],
)
async def test_odd_values_in_a_strangers_file_are_passed_over(stack: Stack, odd: dict[str, Any]) -> None:
    await linked_user(stack)
    sub = stack.h.idp.user["sub"]
    made = await stack.gw.decks.propose_new_deck(
        sub, name="Odd", deck_format="commander", json_text=file_of(**odd)
    )
    assert "details" not in stack.gw.db.get_proposal(made["proposal_id"], sub)["changes"]


async def test_a_description_too_long_for_a_deck_is_named_as_left_out(stack: Stack) -> None:
    await linked_user(stack)
    text = file_of(description="a" * (MAX_DESCRIPTION + 1), edh_bracket=2)
    made = await stack.gw.decks.propose_new_deck(
        stack.h.idp.user["sub"], name="Long", deck_format="commander", json_text=text
    )
    assert "The file's description is left out: it has 20,001 characters" in made["diff"]
    assert (await apply(stack, made["proposal_id"]))["result"]["verified"]


async def test_a_bracket_in_the_file_of_another_format_is_left_out(stack: Stack) -> None:
    await linked_user(stack)
    made = await stack.gw.decks.propose_new_deck(
        stack.h.idp.user["sub"],
        name="Modern",
        deck_format="modern",
        json_text=file_of(description="Mine.", edh_bracket=2),
    )
    assert "racket" not in made["diff"] and "Mine." in made["diff"]


def adds(*categories: list[str], card: int = 7, qty: int = 1) -> list[dict[str, Any]]:
    return [
        {
            "action": "add",
            "cardid": card,
            "patchId": str(n),
            "categories": c,
            "modifications": {"quantity": qty},
        }
        for n, c in enumerate(categories)
    ]


def row(card: int, rel: int, categories: list[str], qty: int = 1) -> dict[str, Any]:
    return {
        "id": rel,
        "quantity": qty,
        "categories": categories,
        "modifier": "Normal",
        "card": {
            "id": card,
            "collectorNumber": "1",
            "edition": {"editioncode": "abc"},
            "oracleCard": {"name": f"Card {card}", "types": ["Instant"], "colorIdentity": []},
        },
    }


@pytest.mark.parametrize(
    ("before", "batch", "now", "missing"),
    [
        ([], adds([]), [row(7, 1, ["Instant"])], []),
        ([], adds([]), [], ["0"]),
        ([], adds([], []), [row(7, 1, ["Instant"])], ["1"]),
        ([], adds([], []), [row(7, 1, ["Instant"], 2)], []),
        ([], adds([], ["Draw"]), [row(7, 1, ["Draw"])], ["0"]),
        ([], adds([], ["Draw"]), [row(7, 1, ["Instant"])], ["1"]),
        ([], adds([], ["Draw"]), [row(7, 1, ["Instant"]), row(7, 2, ["Draw"])], []),
        ([row(7, 9, ["Ramp"])], adds([]), [row(7, 9, ["Ramp"])], ["0"]),
        ([row(7, 9, ["Ramp"])], adds([]), [row(7, 9, ["Ramp"], 2)], []),
        ([row(7, 9, ["Ramp"])], adds([]), [row(7, 9, ["Ramp"]), row(7, 10, ["Instant"])], []),
        ([row(7, 9, ["Ramp"], 3)], adds([], qty=2), [row(7, 9, ["Ramp"], 3)], ["0"]),
        ([row(8, 9, ["Ramp"])], adds([]), [row(8, 9, ["Ramp"])], ["0"]),
    ],
)
async def test_an_add_without_a_category_is_looked_for_by_printing_and_count(
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
    before: list[dict[str, Any]],
    batch: list[dict[str, Any]],
    now: list[dict[str, Any]],
    missing: list[str],
) -> None:
    decks = stack.gw.decks
    monkeypatch.setattr("mtg_gateway.decks.EDIT_REREAD_DELAY", 0)
    base = {**stack.ark.decks[42], "cards": before}

    async def read(*_a: Any, **_k: Any) -> Any:
        return parse_deck({**base, "cards": now})

    seen: list[Any] = []

    async def lost(*_a: Any) -> Any:
        seen.append(1)
        raise DeckError("unavailable", "no answer", sent=True)

    monkeypatch.setattr(decks, "get_deck", read)
    monkeypatch.setattr(decks, "_call", lost)
    real, found = decks._entries_missing, []

    async def kept(*args: Any) -> Any:
        found.extend(await real(*args))
        return found

    monkeypatch.setattr(decks, "_entries_missing", kept)
    progress: dict[str, Any] = {}
    sending = decks._send_batched("sub", "42", batch, progress, held=parse_deck(base))
    if missing:
        with pytest.raises(DeckError):
            await sending
    else:
        await sending
    assert [e["patchId"] for e in found] == missing


async def test_a_card_archidekt_files_itself_is_not_sent_twice(stack: Stack) -> None:
    await linked_user(stack)
    usual, seen = stack.ark.transport.handler, [0]

    def files_it(req: httpx.Request) -> httpx.Response:
        out = usual(req)
        if "/modifyCards" in req.url.path and "/42/" not in req.url.path:
            seen[0] += 1
            new = stack.ark.decks[int(req.url.path.split("/")[3])]
            for c in new["cards"]:
                c["categories"] = c["categories"] or ["Instant"]
            if seen[0] == 1:
                return httpx.Response(200, text="<html>Saved</html>")
        return out

    stack.ark.transport.handler = files_it
    sub = stack.h.idp.user["sub"]
    made = await stack.gw.decks.propose_new_deck(
        sub, name="Filed", deck_format="commander", decklist_text="1 Opt\n2 Harmonize"
    )
    done = await apply(stack, made["proposal_id"])
    cards = stack.ark.decks[int(done["result"]["deck_id"])]["cards"]
    assert sorted((c["card"]["oracleCard"]["name"], c["quantity"]) for c in cards) == [
        ("Harmonize", 2),
        ("Opt", 1),
    ]


LEFT = "“Sol Ring” is already in the deck, so it stays where it is and the category given is left out."


async def test_an_add_to_a_row_says_once_that_its_category_is_left_out(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Ramp"]
    made = await propose(stack, token, [{**RING, "category": "Draw"}])
    assert made["warnings"].count(LEFT) == 1
    await apply(stack, made["proposal_id"])
    assert [(c["quantity"], c["categories"]) for c in own_rows(stack)] == [(2, ["Ramp"])]


async def test_two_such_adds_share_one_warning(stack: Stack) -> None:
    token = await linked_user(stack)
    more = {"action": "add", "name": "Cultivate", "category": "Draw"}
    made = await propose(stack, token, [{**RING, "category": "Draw"}, more])
    said = [w for w in made["warnings"] if "left out" in w]
    assert said == [
        "“Sol Ring” and “Cultivate” are already in the deck, so they stay where they are and the "
        "categories given are left out."
    ]


@pytest.mark.parametrize(
    "changes",
    [
        [RING],
        [{**RING, "category": "ramp"}],
        [{**OPT, "category": "Draw"}],
    ],
)
async def test_no_such_warning_where_nothing_is_left_out(stack: Stack, changes: list[Any]) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["categories"] = ["Ramp"]
    made = await propose(stack, token, changes)
    assert made.get("ok") and not [w for w in made.get("warnings") or [] if "left out" in w], made


async def test_a_second_row_in_the_category_takes_the_add(stack: Stack) -> None:
    token = await linked_user(stack)
    second_row(stack, label="")
    made = await propose(stack, token, [{**RING, "category": "Draw"}])
    assert made.get("ok") and not [w for w in made.get("warnings") or [] if "left out" in w], made


def test_no_two_tools_share_an_example() -> None:
    asks = [w.ask for w in TOOLS.values()]
    assert len(asks) == len(set(asks))
    assert sum("bookmark" in a.lower() for a in asks) == 1


async def test_half_a_character_in_a_file_is_replaced(stack: Stack) -> None:
    await linked_user(stack)
    made = await stack.gw.decks.propose_new_deck(
        stack.h.idp.user["sub"],
        name="Half",
        deck_format="commander",
        json_text='{"cards": [{"name": "Opt", "categories": ["A\\ud800"]}], '
        '"description": "B\\udc00 \\ud83d\\ude00"}',
    )
    assert "[A?]" in made["diff"] and "B? 😀" in made["diff"]


async def test_a_file_nested_too_deeply_is_refused(stack: Stack) -> None:
    await linked_user(stack)
    with pytest.raises(DeckError, match="could not be read: It is nested too deeply"):
        await stack.gw.decks.propose_new_deck(
            stack.h.idp.user["sub"], name="Deep", deck_format="commander", json_text="[" * 100_000
        )


@pytest.mark.parametrize("landed", [True, False])
async def test_a_card_filed_before_is_not_taken_for_a_later_add(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, landed: bool
) -> None:
    monkeypatch.setattr("mtg_gateway.decks.EDIT_REREAD_DELAY", 0)
    cards = [row(7, 1, ["Instant"]), *([row(7, 2, ["Instant"])] if landed else [])]

    async def read(*_a: Any) -> Any:
        return parse_deck({**stack.ark.decks[42], "cards": cards})

    monkeypatch.setattr(stack.gw.decks, "get_deck", read)
    later = adds(["Instant"])
    found = await stack.gw.decks._entries_missing("sub", "42", adds([]), later)
    assert found == ([] if landed else later)
