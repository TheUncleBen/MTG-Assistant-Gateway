from __future__ import annotations

import json

import pytest

from .conftest import Stack
from .test_round8_g9_settings import _js, _undo, member

__all__ = ["member"]

BOLD = {"ops": [{"insert": "Bold", "attributes": {"bold": True}}, {"insert": " text\n"}]}


@pytest.mark.parametrize("steps", [["plain"], ["Bold text and more", "plain"]])
async def test_undo_puts_a_formatted_description_back_with_its_look(stack: Stack, member, steps: list[str]):
    deck = stack.ark.decks[42]
    deck["description"] = json.dumps(BOLD)
    stack.ark.bump(42)
    seen, done = [], []
    for text in steps:
        seen.append(deck["description"])
        got = await _js(member, description=text)
        assert got["ok"], got
        done.append(got["undo"])
    for was, pid in zip(reversed(seen), reversed(done), strict=True):
        got = await _undo(member, pid)
        assert got["ok"], got
        assert json.loads(deck["description"]) == json.loads(was)
    plain = None
    for turn in range(5):
        got = await _undo(member, got["undo"])
        assert got["ok"], (turn, got)
        if turn % 2:
            assert json.loads(deck["description"]) == json.loads(seen[0])
        else:
            plain = plain or deck["description"]
            assert deck["description"] == plain != seen[0]
