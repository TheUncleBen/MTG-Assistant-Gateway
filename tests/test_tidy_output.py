from __future__ import annotations

import json
import re
from typing import Any

import mcp_types as types
import pytest

from mtg_gateway import app as app_module
from mtg_gateway.tidy import tidy_float, tidy_json, tidy_text, tidy_value, tidy_written
from mtg_gateway.tools_reports import short_numbers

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


async def _research_text(stack: Stack, monkeypatch: Any, tool: str, args: dict, text: str) -> str:
    token = await linked_user(stack)
    proxy = stack.gw.mf_proxy
    await proxy.tools()

    async def forward(_name: str, _arguments: Any) -> types.CallToolResult:
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)])

    monkeypatch.setattr(proxy, "_forward", forward)
    out = await call(stack.h, token, tool, args)
    assert not out.get("isError"), out
    return out["content"][0]["text"]


async def test_a_research_answer_that_is_only_text_is_rounded_too(stack: Stack, monkeypatch: Any) -> None:
    args = {"deck_size": 99, "copies": 8}
    text = "Chance by turn 3: 0.32691781564606526."
    shown = await _research_text(stack, monkeypatch, "goldfish_odds", args, text)
    assert shown == "Chance by turn 3: 0.327."


async def test_a_deck_text_made_from_the_members_deck_keeps_its_category_names(
    stack: Stack, monkeypatch: Any
) -> None:
    line = "1x Sol Ring [Ratio 1.234567]"
    shown = await _research_text(stack, monkeypatch, "format_archidekt", {"deck": "1 Sol Ring"}, line)
    assert shown == line


MEMBER_NAME = "Budget 3.14159265 build"
MEMBER_CATEGORY = "Ratio 1.234567"
MEMBER_TEXT = "Meet at ?lat=51.507351&lon=-0.127758, 2026-12-26T20:17:59.999999+00:00."


async def test_names_and_text_a_member_wrote_come_back_unchanged(stack: Stack) -> None:
    deck = stack.ark.decks[42]
    deck["name"], deck["description"] = MEMBER_NAME, MEMBER_TEXT
    deck["categories"].append({**deck["categories"][-1], "id": 987, "name": MEMBER_CATEGORY})
    card = next(c for c in deck["cards"] if "Commander" not in (c["categories"] or []))
    card["categories"] = [MEMBER_CATEGORY]
    token = await linked_user(stack)
    asked = [
        ("get_deck", {"deck_ref": "42", "view": "full"}, [MEMBER_NAME, MEMBER_CATEGORY, MEMBER_TEXT]),
        ("list_my_decks", {}, [MEMBER_NAME]),
        ("deck_stats", {"deck_ref": "42"}, []),
        ("run_deck_report", {"deck_ref": "42", "games": 20}, [MEMBER_NAME]),
    ]
    for tool, args, held in asked:
        out = await call(stack.h, token, tool, args)
        both = (out["content"][0]["text"], json.dumps(out["structuredContent"]))
        for sent in both:
            assert [t for t in held if t not in sent] == [], (tool, sent[:2000])
            assert "Ratio 1.23 " not in sent and 'Ratio 1.23"' not in sent, (tool, sent[:2000])
    change = {"action": "add", "card_name": "Arcane Signet", "category": MEMBER_CATEGORY}
    made = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change]})
    for sent in (made["content"][0]["text"], json.dumps(made["structuredContent"])):
        assert MEMBER_CATEGORY in sent and MEMBER_NAME in sent, sent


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
        assert json.loads(tidy_text(json.dumps(data, **layout))) == tidy_written(data)
        assert json.loads(tidy_json(json.dumps(data, **layout))) == tidy_value(data)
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
        ("2026-12-26T20:17:59.999999+00:00", "2026-12-26T20:17:59.999999+00:00"),
        ("2026-12-26 20:17:13.123456+00:00", "2026-12-26 20:17:13.123456+00:00"),
        ("The value is 0.8333333333333334.", "The value is 0.833."),
        ("It is 0.8333333333333334. Next", "It is 0.833. Next"),
        ("version 1.234567.8", "version 1.234567.8"),
        ("1 999.999999 cards", "1 999.999999 cards"),
        ("1\u00a0999.999999", "1\u00a0999.999999"),
        ("1\u202f999.999999", "1\u202f999.999999"),
        ("1'999.999999", "1'999.999999"),
        ("x 1,99.999999", "x 1,99.999999"),
        ("1 234.567891 cards", "1 234.57 cards"),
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


def test_the_solo_test_texts_of_a_report_are_rounded_and_nothing_else_in_it() -> None:
    side = {"ok": True, "text": "Win rate 0.32691781564606526", "note": "Mine 3.14159265"}
    out = short_numbers(
        {
            "deck_name": MEMBER_NAME,
            "goldfish_ab": {"a": side, "b": {"data": {"result": "Turns 8.123456789"}}, "note": MEMBER_NAME},
            "goldfish": None,
        }
    )
    assert out == {
        "deck_name": MEMBER_NAME,
        "goldfish_ab": {
            "a": {**side, "text": "Win rate 0.327"},
            "b": {"data": {"result": "Turns 8.12"}},
            "note": MEMBER_NAME,
        },
        "goldfish": None,
    }
