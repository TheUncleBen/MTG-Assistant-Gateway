from __future__ import annotations

from .conftest import Stack
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_track_a_board import _mode


def _cards(*names: str) -> list[dict]:
    return [{"name": n, "quantity": 1} for n in names]


async def _pending(h) -> int:
    return len([p for p in h.db.list_proposals("user-1", 100) if p["state"] == "pending"])


def _catalog(h, unknown: set[str]) -> None:

    async def known(names: list[str]) -> dict[str, bool | None]:
        return {n: n not in unknown for n in names}

    h.app.state.gateway.decks.known_cards = known


async def test_check_new_deck_asks_archidekt_about_a_name_the_catalog_cannot_judge(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    out = structured(
        await call(h, token, "check_new_deck", {"name": "Brew", "cards": _cards("Notacard Xyzzyplex", "Opt")})
    )
    assert out["suggest"] == "fix", out
    missing = next(p for p in out["problems"] if p["error"] == "missing_on_archidekt")
    assert missing["missing_on_archidekt"] == ["Notacard Xyzzyplex"], missing
    assert "Archidekt doesn't have “Notacard Xyzzyplex”" in missing["message"], missing


async def test_propose_new_deck_names_a_card_archidekt_does_not_have(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    out = structured(
        await call(
            h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Notacard Xyzzyplex", "Opt")}
        )
    )
    assert out["ok"] and out["state"] == "pending", out
    assert out["missing_on_archidekt"] == ["Notacard Xyzzyplex"], out
    assert any("Archidekt doesn't have “Notacard Xyzzyplex”" in w for w in out["warnings"]), out
    row = next(r for r in out["rows"] if "Notacard Xyzzyplex" in str(r))
    assert row.get("missing") is True, row


async def test_propose_new_deck_refuses_a_name_that_is_no_card(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h, {"Sol Rnig"})
    out = structured(
        await call(h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Sol Rnig", "Opt")})
    )
    assert out["ok"] is False and out["error"] == "unknown_cards", out
    assert out["unknown_cards"] == ["Sol Rnig"] and "No card is called “Sol Rnig”" in out["message"], out
    assert await _pending(h) == 0


async def test_an_amend_of_a_new_deck_checks_the_new_list_too(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    _catalog(h, {"Sol Rnig"})
    p = structured(await call(h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Opt")}))
    assert p["ok"] and p["state"] == "pending", p
    out = structured(
        await call(
            h,
            token,
            "amend_proposal",
            {
                "proposal_id": p["proposal_id"],
                "version": p["version"],
                "new_deck": {"cards": _cards("Opt", "Sol Rnig")},
            },
        )
    )
    assert out["ok"] is False and out["error"] == "unknown_cards", out
    assert structured(await call(h, token, "get_proposal", {"proposal_id": p["proposal_id"]}))["version"] == 1


async def test_a_new_deck_of_real_cards_is_proposed_as_before(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    p = structured(
        await call(h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Opt", "Swamp")})
    )
    assert p["ok"] and p["state"] == "pending", p
    assert "(2 cards, private)" in p["diff"], p["diff"]
    one = structured(await call(h, token, "propose_new_deck", {"name": "Solo", "cards": _cards("Opt")}))
    assert "(1 card, private)" in one["diff"], one["diff"]


async def test_a_binder_add_that_is_no_card_is_refused(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h, {"Sol Rnig"})
    out = structured(
        await call(h, token, "propose_collection_changes", {"add": [{"name": "Sol Rnig", "quantity": 1}]})
    )
    assert out["ok"] is False and out["error"] == "unknown_cards", out
    assert out["unknown_cards"] == ["Sol Rnig"], out
    assert await _pending(h) == 0


async def test_a_binder_add_archidekt_does_not_have_is_high_risk(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "semi")
    out = structured(
        await call(
            h,
            token,
            "propose_collection_changes",
            {"add": [{"name": "Notacard Xyzzyplex", "quantity": 1}, {"name": "Opt", "quantity": 1}]},
        )
    )
    assert out["ok"] and out["state"] == "pending", out
    assert out["risk"] == "high" and out["assistant_may_apply"] is False, out
    assert out["missing_on_archidekt"] == ["Notacard Xyzzyplex"], out
    ok = structured(
        await call(h, token, "propose_collection_changes", {"add": [{"name": "Opt", "quantity": 1}]})
    )
    assert ok["risk"] == "low" and ok["assistant_may_apply"] is True, ok


async def test_a_binder_change_without_a_link_is_refused(stack: Stack) -> None:
    h = stack.h
    token = await mcp_token(h)
    out = structured(
        await call(h, token, "propose_collection_changes", {"add": [{"name": "Opt", "quantity": 1}]})
    )
    assert out["ok"] is False and out["error"] == "not_linked", out
    assert "/account" in out["message"], out
    assert await _pending(h) == 0


async def test_a_copy_of_a_deck_without_a_link_is_refused(stack: Stack) -> None:
    h = stack.h
    token = await mcp_token(h)
    out = structured(await call(h, token, "propose_clone_deck", {"deck_id": "42"}))
    assert out["ok"] is False and out["error"] == "not_linked", out
    assert "/account" in out["message"], out
    assert await _pending(h) == 0


async def test_a_new_deck_is_made_without_the_card_archidekt_does_not_have(stack: Stack) -> None:
    from .track_a_helpers import review_page_apply

    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    p = structured(
        await call(
            h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Notacard Xyzzyplex", "Opt")}
        )
    )
    assert p["ok"] and p["missing_on_archidekt"] == ["Notacard Xyzzyplex"], p
    got = await review_page_apply(h, token, p["proposal_id"])
    assert got["state"] == "applied", got
    assert got["result"]["left_out"] == [
        {"name": "Notacard Xyzzyplex", "why": "Archidekt doesn't have this card"}
    ]
    assert "“Notacard Xyzzyplex” was left out: Archidekt doesn't have it." in got["applied_text"], got
    made = stack.ark.decks[int(got["result"]["deck_id"])]
    assert [c["card"]["oracleCard"]["name"] for c in made["cards"]] == ["Opt"]


async def test_a_new_deck_of_only_cards_archidekt_does_not_have_is_not_made(stack: Stack) -> None:
    from .track_a_helpers import review_page_apply

    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    decks_before = set(stack.ark.decks)
    p = structured(
        await call(h, token, "propose_new_deck", {"name": "Brew", "cards": _cards("Notacard Xyzzyplex")})
    )
    got = await review_page_apply(h, token, p["proposal_id"])
    assert got["state"] == "failed", got
    assert "Archidekt doesn't have “Notacard Xyzzyplex”, so nothing was sent." in got["result"]["detail"], got
    assert set(stack.ark.decks) == decks_before


async def test_a_new_decks_name_too_long_or_missing_is_told_which(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)

    async def said(tool: str, name: str) -> str:
        out = structured(await call(h, token, tool, {"name": name, "cards": _cards("Opt")}))
        if tool == "check_new_deck":
            return next(p["message"] for p in out["problems"] if p["error"] == "invalid")
        assert out["ok"] is False, out
        return out["message"]

    for tool in ("check_new_deck", "propose_new_deck"):
        assert await said(tool, "x" * 500) == "A deck name is at most 120 characters; this one has 500."
        assert await said(tool, "  ") == "Give the new deck a name."
    assert await _pending(h) == 0
