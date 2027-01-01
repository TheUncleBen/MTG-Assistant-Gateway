from __future__ import annotations

from .conftest import Stack, StackOptions, stack_with
from .test_browse_collection import api, linked
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(StackOptions(settings={"writes_enabled": True, "approval_mode_default": "manual"}))

_ADD = {"action": "add", "card_name": "Opt", "quantity": 1, "companion": True, "flipped_default": True}


def _flags(st: Stack, name: str) -> list[tuple[bool, bool]]:
    return [
        (bool(c.get("companion")), bool(c.get("flippedDefault")))
        for c in st.ark.decks[42]["cards"]
        if c["card"]["oracleCard"]["name"] == name
    ]


async def test_an_assistant_proposal_cannot_set_the_flags(stack: Stack) -> None:
    token = await linked_user(stack)
    res = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [_ADD]})
    assert "then use set_companion" in str(structured(res)), res
    assert _flags(stack, "Opt") == []


async def test_a_proposal_through_the_api_cannot_set_the_flags(stack: Stack) -> None:
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/proposals",
            {"kind": "edit", "deck_id": "42", "changes": [_ADD], "apply": True},
        )
        assert r.status_code == 400 and "then use set_companion" in r.text, r.text
        assert _flags(stack, "Opt") == []
    finally:
        await b.aclose()
