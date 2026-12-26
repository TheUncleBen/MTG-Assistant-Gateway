from __future__ import annotations

import json
import re
from typing import Any

import pytest

from mtg_gateway import app as app_module
from mtg_gateway.tidy import tidy_float, tidy_text, tidy_value

from .conftest import COLLECTION, Stack, stack_with
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(COLLECTION)


def _rows(deck: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["name"]: r for r in deck["cards"]}


async def test_get_deck_rows_use_the_write_tools_finishes_and_color_letters(stack: Stack) -> None:
    deck = stack.ark.decks[42]
    deck["cards"][0]["modifier"] = "Foil"
    deck["cards"][0]["card"]["oracleCard"]["colorIdentity"] = ["Green", "Blue"]
    token = await linked_user(stack)
    out = structured(await call(stack.h, token, "get_deck", {"deck_ref": "42", "view": "cards"}))
    finishes = {r["finish"] for r in out["cards"]}
    assert finishes <= {"nonfoil", "foil", "etched"} and "foil" in finishes, finishes
    first = _rows(out)[deck["cards"][0]["card"]["oracleCard"]["name"]]
    assert first["color_identity"] == ["G", "U"], first


async def test_get_deck_cards_leave_out_flavor_artist_and_split_types(stack: Stack) -> None:
    deck = stack.ark.decks[42]
    oracle = deck["cards"][0]["card"]["oracleCard"]
    deck["cards"][0]["card"]["flavor"] = "A long flavor text."
    deck["cards"][0]["card"]["artist"] = "Some Artist"
    token = await linked_user(stack)
    args = {"deck_ref": "42", "view": "cards", "include_text": True}
    cards = structured(await call(stack.h, token, "get_deck", args))
    row = _rows(cards)[oracle["name"]]
    assert "oracle_text" in row and "type_line" in row, row
    assert not {"flavor_text", "artist", "types", "subtypes"} & set(row), row
    full = structured(await call(stack.h, token, "get_deck", {**args, "view": "full"}))
    assert _rows(full)[oracle["name"]]["flavor_text"] == "A long flavor text.", _rows(full)


async def test_get_deck_text_carries_the_headline_numbers_not_the_whole_stats(stack: Stack) -> None:
    token = await linked_user(stack)
    text = structured(await call(stack.h, token, "get_deck", {"deck_ref": "42"}))
    assert "stats" not in text and text["stats_brief"]["card_count"] == text["card_count"], text
    assert {"legal", "problems", "color_identity", "price_total", "bracket_estimate"} <= set(
        text["stats_brief"]
    )
    summary = structured(await call(stack.h, token, "get_deck", {"deck_ref": "42", "view": "summary"}))
    stats = structured(await call(stack.h, token, "deck_stats", {"deck_ref": "42"}))
    assert "mana_curve" in summary["stats"] and "mana_curve" in str(stats), summary


async def test_stats_use_one_spelling_and_one_legality_list(stack: Stack) -> None:
    token = await linked_user(stack)
    out = await call(stack.h, token, "get_deck", {"deck_ref": "42", "view": "summary"})
    stats = structured(out)["stats"]
    assert {"color_pips", "color_identity", "cards_color_identity"} <= set(stats), sorted(stats)
    assert "colour" not in out["content"][0]["text"], out["content"][0]["text"][:300]
    assert "legality_problems" not in stats and "color_identity_violations" in stats["checks"], stats


def test_long_floats_are_sent_at_three_significant_digits() -> None:
    assert tidy_float(0.32691781564606526) == 0.327
    assert tidy_float(12.349999999) == 12.35 and tidy_float(1234.5678901) == 1234.57
    assert tidy_float(0.000123456789) == 0.000123
    assert tidy_value({"a": [0.32691781564606526, 3, 1.5, True], "b": "x"}) == {
        "a": [0.327, 3, 1.5, True],
        "b": "x",
    }
    text = '## Metrics\n```json\n{"ci": [0.31234567891, 0.4], "version": "0.7.46"}\n```'
    assert tidy_text(text) == '## Metrics\n```json\n{"ci": [0.312, 0.4], "version": "0.7.46"}\n```'


@pytest.mark.parametrize("indent", [2, None])
async def test_the_middleware_rounds_the_text_and_the_structured_content_alike(indent: int | None) -> None:
    mw = app_module.schema_error_middleware()

    class Ctx:
        method = "tools/call"

    data = {"win_rate": 0.32691781564606526, "price": 412.3}
    result = {
        "content": [{"type": "text", "text": json.dumps(data, indent=indent, separators=(",", ":"))}],
        "structuredContent": data,
    }

    async def call_next(_ctx: Any) -> Any:
        return result

    out = await mw(Ctx(), call_next)
    assert out["structuredContent"] == {"win_rate": 0.327, "price": 412.3}, out
    assert out["content"][0]["text"] == '{"win_rate":0.327,"price":412.3}', out


async def test_an_answer_that_is_only_text_is_rounded_too() -> None:
    mw = app_module.schema_error_middleware()

    class Ctx:
        method = "tools/call"

    picture = {"type": "image", "data": "0.123456789", "mimeType": "image/png"}

    async def call_next(_ctx: Any) -> Any:
        return {"content": [{"type": "text", "text": "Win rate 0.32691781564606526"}, picture]}

    out = await mw(Ctx(), call_next)
    assert out == {"content": [{"type": "text", "text": "Win rate 0.327"}, picture]}


def test_a_name_that_looks_like_a_long_number_reads_the_same_in_both_places() -> None:
    data = {
        "0.123456789": 0.123456789,
        "rate 0.123456789 pct": 0.123456789,
        '0.123456789 \u00e9 "x"\n' + "x" * 90: [0.123456789, ":30 left"],
        "win": "\n0.123456789",
        ":fire:": 1,
        "inner": json.dumps({"0.987654321": 0.987654321}),
    }
    for layout in ({}, {"indent": 2}, {"separators": (",", ":")}):
        assert json.loads(tidy_text(json.dumps(data, **layout))) == tidy_value(data)
    assert list(tidy_value(data)) == list(data)


@pytest.mark.parametrize(
    "text, shown",
    [
        ("1,005.123456 cards", "1,005.123456 cards"),
        ("12,050.500000", "12,050.500000"),
        ("1,999.999999", "1,999.999999"),
        ("1,234.567891", "1,234.57"),
        ("[1,0.123456,0.234567,512.123456]", "[1,0.123,0.235,512.12]"),
        ("0.000001234567", "0.000001234567"),
        ("1.234567e-06", "1.23e-06"),
        ('{"p": 1.2500000}', '{"p":1.25}'),
        ('{"a": 0.123456, "a": 2}', '{"a": 0.123, "a": 2}'),
        ('{"n": "bad \\ud83d", "x": 0.123456}', '{"n": "bad \\ud83d", "x": 0.123}'),
        ('{"n": "\\u00e9", "x": 0.123456, "y": NaN}', '{"n": "\\u00e9", "x": 0.123, "y": NaN}'),
        ("123456789012345678.123456", "123456789012345678.123456"),
        ("9" * 400 + ".123456", "9" * 400 + ".123456"),
        ('0.123456, "b": 0.234567 "c"', '0.123, "b": 0.235 "c"'),
    ],
)
def test_rounding_never_changes_what_a_written_number_says(text: str, shown: str) -> None:
    assert tidy_text(text) == shown


async def test_a_tool_answer_sends_no_long_floats(stack: Stack) -> None:
    from .test_history_page import store_report

    token = await linked_user(stack)
    db = stack.h.app.state.gateway.db
    store_report(db, db._one("SELECT sub FROM users", ())["sub"], "rep_long")
    out = await call(stack.h, token, "get_deck_report", {"report_id": "rep_long"})
    sent = json.dumps(out)
    assert '"avg_taken' in sent.replace("\\", ""), sent[:300]
    assert re.findall(r"\d\.\d{7,}", sent) == []


async def test_run_deck_report_answers_with_the_headline_and_get_deck_report_has_the_rest(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    rep = structured(await call(stack.h, token, "run_deck_report", {"deck_ref": "42", "games": 20}))
    assert rep["ok"] and "stats" not in rep and rep["stats_brief"]["card_count"] == 100, rep
    assert "```json" not in rep["goldfish"]["text"] and "get_deck_report" in rep["goldfish"]["text"]
    assert "quantities" not in rep["goldfish"] and "coverage" in rep, rep
    assert rep["forge"] is None or rep["forge"].get("state") != "skipped", rep
    assert "get_deck_report" in rep["full_report"], rep
    full = structured(await call(stack.h, token, "get_deck_report", {"report_id": rep["report_id"]}))
    assert "mana_curve" in full["stats"] and "```json" in full["goldfish"]["text"], full
