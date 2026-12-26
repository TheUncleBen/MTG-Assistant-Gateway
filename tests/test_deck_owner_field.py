from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway.archidekt import _owned_by, parse_deck
from mtg_gateway.decks import DeckError, owns_deck

from .conftest import COLLECTION, Stack, stack_with
from .test_browse_collection import linked

stack_options = stack_with(COLLECTION)

LINK = {"archidekt_username": "alice", "archidekt_user_id": "7"}


def _deck(owner: Any) -> Any:
    return parse_deck({"id": 42, "name": "Mine", "owner": owner, "cards": [], "categories": []})


def test_a_null_username_is_no_owner_not_the_word_none() -> None:
    deck = _deck({"id": None, "username": None})
    assert deck.owner == "" and deck.owner_id is None


@pytest.mark.parametrize(
    "owner",
    [None, {}, {"id": None, "username": None}, {"userId": 7, "name": "alice"}, "alice", 7],
)
def test_an_unreadable_owner_is_unknown_never_someone_else(owner: Any) -> None:
    assert owns_deck(_deck(owner), LINK) is None


def test_ownership_by_id_or_username() -> None:
    assert owns_deck(_deck({"id": 7, "username": "alice"}), LINK) is True
    assert owns_deck(_deck({"id": 7, "username": "alice_renamed"}), LINK) is True
    assert owns_deck(_deck({"username": "ALICE"}), LINK) is True
    assert owns_deck(_deck({"id": None, "username": "alice"}), LINK) is True
    assert owns_deck(_deck({"id": 8, "username": "amy"}), LINK) is False
    assert owns_deck(_deck({"id": 8}), LINK) is False
    assert owns_deck(_deck({"username": "amy"}), {"archidekt_username": "alice"}) is False


def test_ids_decide_when_both_are_known_and_an_empty_username_never_matches() -> None:
    assert owns_deck(_deck({"id": 8, "username": "alice"}), LINK) is False
    assert _owned_by({"id": 8, "username": "alice"}, "alice", "7") is False
    assert _owned_by({"id": 7, "username": "someone"}, "alice", "7") is True
    assert owns_deck(_deck({"id": 8, "username": "alice"}), {"archidekt_username": "alice"}) is True
    assert _owned_by({"username": "Alice"}, "alice", "7") is True
    assert _owned_by("alice", "alice", None) is True
    assert _owned_by({"username": ""}, "", None) is False
    assert _owned_by("", "", "7") is False
    assert owns_deck(_deck({"id": 8, "username": "amy"}), {"archidekt_username": ""}) is False


async def test_editing_a_deck_whose_owner_cannot_be_read_is_refused_plainly(stack: Stack) -> None:
    b = await linked(stack)
    ark, svc = stack.ark, stack.h.app.state.gateway.decks
    sub = stack.h.app.state.gateway.db._one("SELECT sub FROM users", ())["sub"]
    real = ark._deck_for
    try:
        for owner in (None, {"id": None, "username": None}, {"userId": 7}):
            ark._deck_for = lambda d, who, owner=owner: {**real(d, who), "owner": owner}
            with pytest.raises(DeckError) as err:
                await svc.get_own_deck(sub, "42")
            assert err.value.kind == "contract", owner
            assert "did not say who owns this deck" in str(err.value) and "None" not in str(err.value)
        ark._deck_for = lambda d, who: {**real(d, who), "owner": {"id": 78, "username": "amy"}}
        with pytest.raises(DeckError) as err:
            await svc.get_own_deck(sub, "42")
        assert err.value.kind == "forbidden" and "belongs to amy" in str(err.value)
        ark._deck_for = lambda d, who: {**real(d, who), "owner": {"id": 78}}
        with pytest.raises(DeckError) as err:
            await svc.get_own_deck(sub, "42")
        assert err.value.kind == "forbidden" and "belongs to another Archidekt account" in str(err.value)
    finally:
        ark._deck_for = real
        await b.aclose()
