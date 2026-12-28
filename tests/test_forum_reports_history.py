from __future__ import annotations

import json

import pytest

from mtg_gateway import history_view
from mtg_gateway.formatting import has_marks, marks_doc, marks_text

ADDRESS = "https://example.com/a_b_c/_d_/e"


def _ops(text: str) -> list[dict]:
    return json.loads(marks_doc(text) or '{"ops": []}')["ops"]


@pytest.mark.parametrize("text", ["**_x_**", "_**x**_"])
def test_two_marks_on_the_same_words_are_both_kept(text: str) -> None:
    assert _ops(text)[0] == {"insert": "x", "attributes": {"bold": True, "italic": True}}
    assert marks_text(text) == "x"


def test_a_mark_around_part_of_marked_words_or_a_link_is_kept() -> None:
    assert _ops("**a _b_ c**")[:3] == [
        {"insert": "a ", "attributes": {"bold": True}},
        {"insert": "b", "attributes": {"bold": True, "italic": True}},
        {"insert": " c", "attributes": {"bold": True}},
    ]
    assert _ops("[**x**](https://example.com/a_b_c)")[0] == {
        "insert": "x",
        "attributes": {"link": "https://example.com/a_b_c", "bold": True},
    }


@pytest.mark.parametrize("text", ["my_deck_name", "élan_vital_deck", "__init__", ADDRESS, f"see {ADDRESS}."])
def test_a_low_line_inside_a_name_or_an_address_is_no_mark(text: str) -> None:
    assert not has_marks(text) and marks_doc(text) is None
    assert marks_text(text) == text


def test_marked_words_keep_the_low_lines_inside_them() -> None:
    assert _ops("_my_deck_name_")[0] == {"insert": "my_deck_name", "attributes": {"italic": True}}
    assert marks_text(f"_first_ then {ADDRESS} and **last**") == f"first then {ADDRESS} and last"


def test_history_counts_one_thing_as_one() -> None:
    snap = {"snapshot_id": "s1", "deck_id": "42", "deck_name": "Deck", "taken_at": 9, "card_count": 1}
    lines = [
        history_view.build_events([], [snap], [], csrf_input="")[0]["line"],
        history_view.build_events([], [{**snap, "deck_gone": True}], [], csrf_input="")[0]["line"],
        history_view.build_events([], [{**snap, "deck_id": history_view.BINDER_ID}], [], csrf_input="")[0][
            "line"
        ],
        history_view.build_events(
            [],
            [],
            [
                {
                    "report_id": "r1",
                    "deck_id": "42",
                    "deck_name": "Deck",
                    "taken_at": 9,
                    "metrics": {"card_count": 1, "land_count": 1},
                }
            ],
            csrf_input="",
        )[0]["line"],
    ]
    assert all("1 card" in line and "1 cards" not in line for line in lines), lines
    assert "1 land" in lines[3] and "1 lands" not in lines[3]
    assert history_view.settings_text({"games": 1}).startswith("1 game ")


def test_a_day_in_history_has_the_short_date() -> None:
    today, before = "2026-12-28", "2026-12-27"
    assert history_view._day_label(today, today, before) == "Today"
    assert history_view._day_label("2026-12-26", today, before) == "Saturday, Dec\u00a026"
    assert history_view._day_label("2025-03-24", today, before) == "Monday, Mar\u00a024,\u00a02025"
