from __future__ import annotations

import pytest

from mtg_gateway.decks import DeckError

from .conftest import Stack
from .test_backup_delete_later import _calm, _due_now, _kept, _stop, quick_waits, stack_options
from .test_decks_and_proxy import linked_user

__all__ = ["quick_waits", "stack_options"]
SUB = "user-1"


@pytest.mark.usefixtures("quick_waits")
async def test_a_not_found_answered_for_an_old_link_never_counts_the_copy_as_gone(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h, ark = stack.h, stack.ark
    svc = stack.h.app.state.gateway.decks
    token = await linked_user(stack)
    pid, result, seen = await _stop(h, ark, token)
    copy, snap_id = int(result["backup_deck_id"]), result["snapshot_id"]
    _calm(h, ark, seen)

    async def relink_then_not_found(*_a, **_k):
        await svc.link(SUB, "alice", "pw-alice")
        raise DeckError("not_found", "No such deck.")

    monkeypatch.setattr(svc.client, "get_deck", relink_then_not_found)
    _due_now(h)
    assert await svc.delete_one_queued_backup() == {"relinked": snap_id}
    _kept(h, pid, snap_id, copy, ark, "relinked")
