from __future__ import annotations

import json
import time

import httpx
import pytest

from mtg_gateway.archidekt import rich_text
from mtg_gateway.decks import REVIEW_PAGE, DeckError, _next_step, try_again_step

from .conftest import AUTO, Stack, stack_with
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import call, linked_user, structured
from .test_track_a_formatting import FORMATTED

stack_options = stack_with(
    AUTO.but(settings={"writes_enabled": True, "approval_mode_default": "auto", "auto_big_edit_rows": 2})
)
NAMES = ("Ramp", "Draw", "Removal", "Lands", "Wincons", "Pets")


async def test_the_24_hour_cap_holds_a_bigger_change_like_a_smaller_one(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    have = {c["name"] for c in ark.decks[42]["categories"]}
    ark.decks[42]["categories"] += [
        {"name": n, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
        for n in NAMES
        if n not in have
    ]
    await _set_mode(h, "auto")
    assert int(stack.gw.decks.live.get("auto_big_edit_rows")) == 2

    async def propose(names):
        return structured(
            await call(
                h,
                token,
                "propose_deck_categories",
                {"deck_id": "42", "changes": [{"category": n, "not_in_price": True} for n in names]},
            )
        )

    first = await propose(NAMES[:1])
    assert first["ok"] and len(first["rows"]) == 1 and first["assistant_may_apply"] is True, first
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": first["proposal_id"]}))
    assert out["state"] == "applied", out

    two = await propose(NAMES[1:3])
    assert len(two["rows"]) == 2 and two["assistant_may_apply"] is False, two
    assert "in 24 hours to 3, more than 2" in two["risk_reason"], two["risk_reason"]
    refused = structured(await call(h, token, "apply_proposal", {"proposal_id": two["proposal_id"]}))
    assert refused["ok"] is False and refused["error"] == "browser_required", refused

    three = await propose(NAMES[3:6])
    assert len(three["rows"]) == 3 and three["assistant_may_apply"] is False, three
    refused = structured(await call(h, token, "apply_proposal", {"proposal_id": three["proposal_id"]}))
    assert refused["ok"] is False and refused["error"] == "browser_required", refused
    assert h.db.assistant_applied_rows("user-1", "42", int(time.time()) - 86400) == 1


async def test_one_category_change_over_the_cap_still_goes_on_its_own(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    have = {c["name"] for c in ark.decks[42]["categories"]}
    ark.decks[42]["categories"] += [
        {"name": n, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
        for n in NAMES
        if n not in have
    ]
    await _set_mode(h, "auto")
    changes = [{"category": n, "not_in_price": True} for n in NAMES[:3]]
    p = structured(await call(h, token, "propose_deck_categories", {"deck_id": "42", "changes": changes}))
    assert len(p["rows"]) == 3 and p["assistant_may_apply"] is True, p


@pytest.mark.parametrize("mode", ["auto", "semi", "manual"])
async def test_a_formatted_description_names_only_the_review_page(stack: Stack, mode: str) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, mode)
    ark.decks[42]["description"] = FORMATTED
    new = rich_text(FORMATTED).replace("Great", "Fun")
    p = structured(
        await call(h, token, "propose_deck_details", {"deck_id": "42", "details": {"description": new}})
    )
    row = h.db.get_proposal(p["proposal_id"], "user-1")
    assert stack.gw.decks.card_may_approve(row) is False
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert out["error"] == "browser_required", out
    assert "review page" in out["message"] and "proposal card" not in out["message"], out["message"]


async def test_a_change_its_card_can_approve_still_names_the_card(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    p = structured(
        await call(h, token, "propose_deck_details", {"deck_id": "42", "details": {"name": "New name"}})
    )
    assert stack.gw.decks.card_may_approve(h.db.get_proposal(p["proposal_id"], "user-1")) is True
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert out["error"] == "browser_required" and "proposal card" in out["message"], out


def test_try_again_names_the_card_only_where_it_can_approve() -> None:
    assert "its card or review page" in try_again_step(on_card=True)
    assert "card" not in try_again_step(on_card=False)


@pytest.mark.parametrize("formatted", [True, False])
async def test_a_waiting_change_names_the_card_only_where_it_can_approve(
    stack: Stack, formatted: bool
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    ark.decks[42]["description"] = FORMATTED
    details = {"description": rich_text(FORMATTED).replace("Great", "Fun")} if formatted else {"name": "New"}
    p = structured(await call(h, token, "propose_deck_details", {"deck_id": "42", "details": details}))
    inner = ark.transport.handler
    ark.transport.handler = lambda r: (
        httpx.Response(503, json={"detail": "down"}) if r.method in ("PUT", "PATCH") else inner(r)
    )
    with pytest.raises(DeckError):
        await stack.gw.decks.apply("user-1", p["proposal_id"], via=REVIEW_PAGE)
    said = json.dumps(stack.gw.decks.describe("user-1", p["proposal_id"]), default=str)
    assert "press Try again on" in said, said
    assert ("Try again on its card or review page" in said) is not formatted


async def test_clearing_the_binder_is_not_called_deleting_a_deck(stack: Stack) -> None:
    await linked_user(stack)
    step = _next_step("pending", True, risk="destructive", kind="clear_collection", card_may_approve=False)
    assert "approved only on its review page" in step and "deck is" not in step, step
