from __future__ import annotations

from .conftest import Stack
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_in_chat_approve import _tools
from .test_track_a_board import SUB, _change, _mode, _propose
from .track_a_helpers import card_read


async def _check(h, token: str, changes: list, deck: str = "42") -> dict:
    out = structured(await call(h, token, "check_deck_changes", {"deck_id": deck, "changes": changes}))
    assert out["ok"], out
    return out


def _catalog(h) -> None:
    h.app.state.gateway.scan.names.set_names(["Opt", "Ponder", "Brainstorm", "Preordain", "Swamp", "Island"])


async def _pending(h, token: str) -> list[dict]:
    return structured(await call(h, token, "list_my_proposals", {"pending_only": True}))["proposals"]


async def test_the_check_draws_no_card_and_saves_and_asks_nothing(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    tools = await _tools(h, token)
    assert "ui" not in (tools["check_deck_changes"].get("_meta") or {})
    assert tools["check_deck_changes"]["annotations"]["readOnlyHint"] is True
    before = len(stack.ark.calls)
    out = await _check(h, token, _change("Opt"))
    assert out["suggest"] == "propose" and out["problems"] == [] and out["waiting_on_deck"] == []
    assert out["changes"] == 1
    assert len(stack.ark.calls) == before
    assert await _pending(h, token) == []


async def test_a_plan_touching_the_apps_own_waiting_proposal_is_added_to_it(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    first = await _propose(h, token, _change("Opt"))
    out = await _check(h, token, [*_change("Opt"), *_change("Ponder")])
    assert out["suggest"] == "propose" and "amend" not in out
    assert out["adds_to"] == {
        "proposal_id": first["proposal_id"],
        "board_no": first["board_no"],
        "version": 1,
    }
    assert out["waiting_on_deck"][0]["shares_cards"] == ["Opt"]
    assert "overlaps" not in out
    assert f"it is added to #{first['board_no']}" in out["next_step"]
    same = await _check(h, token, _change("Opt"))
    assert same["suggest"] == "already_waiting" and same["duplicate_of"] == first["proposal_id"]
    other = await mcp_token(h)
    theirs = await _check(h, other, [*_change("Opt"), *_change("Brainstorm")])
    assert theirs["suggest"] == "propose" and "adds_to" not in theirs
    assert theirs["waiting_on_deck"][0]["own"] is False
    assert theirs["overlaps"] == [f"Opt: #{first['board_no']} changes it too."]


async def test_a_plan_a_proposal_would_refuse_comes_back_as_problems(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    out = await _check(h, token, _change("Opt", action="set_quantity"))
    assert out["suggest"] == "fix" and out["problems"][0]["error"] == "invalid"
    assert await _pending(h, token) == []


async def test_the_cards_read_after_an_amend_carries_the_new_versions_code(stack: Stack) -> None:
    from mtg_gateway.approve import APPROVAL_META_KEY

    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    res = await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": _change("Opt")})
    pid, old = structured(res)["proposal_id"], res["_meta"][APPROVAL_META_KEY]
    amend = {"proposal_id": pid, "version": 1, "changes": _change("Ponder")}
    amended = structured(await call(h, token, "amend_proposal", amend))
    assert amended["ok"] and amended["version"] == 2
    read = await card_read(h, token, pid)
    assert structured(read)["version"] == 2
    new = read["_meta"][APPROVAL_META_KEY]
    assert new != old
    stale = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": pid, "approval": old, "decision": "reject"})
    )
    assert stale["ok"] is False and stale["error"] == "changed"
    done = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": pid, "approval": new, "decision": "reject"})
    )
    assert done["ok"] and done["state"] == "rejected"


def test_every_guide_says_each_call_draws_a_card_and_to_check_first() -> None:
    from mtg_gateway.app import server_instructions

    from .test_skill_docs import CHATGPT, SKILL_DIR

    skill = " ".join((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split())
    assert "every propose, amend and combine call puts a card in the chat, a refused one too" in skill
    assert "check a deck edit with `check_deck_changes` first" in skill
    block = CHATGPT.read_text(encoding="utf-8").split("```text\n", 1)[1]
    assert (
        "amend_proposal. Each propose/amend makes a card: check_deck_changes first, follow its suggest."
        in block
    )
    told = server_instructions("https://gateway.example.com")
    assert "each propose, amend or combine call puts a card in the chat, a refused one too" in told
    assert "check_deck_changes first" in told


def test_a_cards_code_is_for_the_version_the_result_shows() -> None:
    from types import SimpleNamespace

    from mtg_gateway.approve import card_approval
    from mtg_gateway.decks import current_client

    asked: list[int | None] = []
    row = {"id": "p-1", "created_by_client": "c1", "version": 2, "created_at": 1}
    decks = SimpleNamespace(
        db=SimpleNamespace(get_proposal=lambda pid, sub: row),
        card_may_approve=lambda r: True,
        approval_for=lambda sub, r, version=None: asked.append(version) or f"code-{version}",
    )
    shown = {"ok": True, "state": "pending", "proposal_id": "p-1", "version": 1}
    token = current_client.set("c1")
    try:
        assert card_approval(shown, decks=decks, sub="u", in_chat=True) == ("code-1", False)
    finally:
        current_client.reset(token)
    assert asked == [1]


async def test_a_plan_is_added_to_the_newest_own_draft_in_one_call(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    await _propose(h, token, _change("Brainstorm"))
    second = await _propose(h, token, [*_change("Opt"), *_change("Ponder")])
    out = await _check(h, token, _change("Preordain"))
    assert out["suggest"] == "propose" and out["adds_to"]["proposal_id"] == second["proposal_id"]
    done = structured(
        await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": _change("Preordain")})
    )
    assert done["ok"] and done["proposal_id"] == second["proposal_id"] and done["version"] == 2, done
    assert {r["name"] for r in done["rows"]} == {"Opt", "Ponder", "Preordain"}


async def test_a_held_proposal_is_never_offered_to_amend(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    mine = await _propose(h, token, _change("Opt"))
    assert h.db.set_hold(mine["proposal_id"], SUB, "depends:x")
    out = await _check(h, token, [*_change("Opt"), *_change("Ponder")])
    assert out["suggest"] == "propose" and "amend" not in out
    assert "other waiting changes share cards" in out["next_step"]


async def test_at_the_waiting_limit_adding_to_the_draft_or_a_repeat_is_still_suggested(
    stack: Stack, monkeypatch
) -> None:
    from mtg_gateway import decks as decks_mod

    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    await _propose(h, token, _change("Opt"))
    monkeypatch.setattr(decks_mod, "MAX_PENDING_PROPOSALS", 1)
    out = await _check(h, token, [*_change("Opt"), *_change("Ponder")])
    assert out["suggest"] == "propose" and out["problems"] == [] and out["adds_to"]
    assert (await _check(h, token, _change("Opt")))["suggest"] == "already_waiting"
    other = await mcp_token(h)
    full = await _check(h, other, _change("Ponder"))
    assert full["suggest"] == "fix" and full["problems"][0]["error"] == "rate_limited"


async def test_a_name_no_magic_card_has_is_a_problem(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    h.app.state.gateway.scan.names.set_names(["Island", "Swamp"])
    out = await _check(h, token, [*_change("Islend"), *_change("Swamp")])
    assert out["suggest"] == "fix" and out["problems"][0]["unknown_cards"] == ["Islend"]
    assert "passes only if the deck already has it" in out["next_step"]
    assert "a proposal now would be refused" not in out["next_step"]


async def test_another_apps_change_on_the_same_cards_is_named_in_the_next_step(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    _catalog(h)
    await _mode(h, "manual")
    await _propose(h, token, _change("Opt"))
    other = await mcp_token(h)
    out = await _check(h, other, [*_change("Opt"), *_change("Ponder")])
    assert out["suggest"] == "propose" and "other waiting changes share cards" in out["next_step"]
    assert (
        out["next_step"].startswith("Nothing found in the list itself")
        and "Nothing stops" not in out["next_step"]
    )
    url = await _check(h, other, _change("Ponder"), deck="https://archidekt.com/decks/42/sample")
    assert url["deck_id"] == "42" and len(url["waiting_on_deck"]) == 1


def test_the_in_app_guide_lists_the_check() -> None:
    from mtg_gateway.guide import guide_body

    page = guide_body(site="Gateway", writes_enabled=True, has_collection=True)
    assert "<code>check_deck_changes</code>" in page


async def test_a_name_the_catalog_cannot_judge_is_looked_up_and_one_archidekt_lacks_is_a_problem(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _mode(h, "manual")
    out = await _check(h, token, [*_change("Ponderr Xyzzy"), *_change("Opt")])
    assert out["suggest"] == "fix", out
    missing = next(p for p in out["problems"] if p["error"] == "missing_on_archidekt")
    assert missing["missing_on_archidekt"] == ["Ponderr Xyzzy"], missing
    assert "Archidekt doesn't have “Ponderr Xyzzy”" in missing["message"]
    assert "Nothing found" not in out["next_step"]
    looked = len([c for c in ark.calls if "/cards/" in c[1]])
    assert looked >= 2
    p = await _propose(h, token, [*_change("Ponderr Xyzzy"), *_change("Opt")])
    assert p["risk"] == "high" and p["missing_on_archidekt"] == ["Ponderr Xyzzy"], p
    assert len([c for c in ark.calls if "/cards/" in c[1]]) == looked
    ok = await _check(h, token, _change("Swamp"))
    assert ok["suggest"] == "propose" and ok["problems"] == [], ok


async def test_a_name_nothing_could_check_is_said_and_never_passed(stack: Stack) -> None:
    from .test_assistant_flow import _card_search_fails

    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    _card_search_fails(stack.ark)
    out = await _check(h, token, _change("Islend"))
    assert out["suggest"] == "fix", out
    assert out["problems"] == [
        {
            "error": "unchecked_names",
            "message": "Couldn't check that “Islend” is a card.",
            "unchecked_names": ["Islend"],
        }
    ], out
    assert "Nothing found" not in out["next_step"]
    assert "scryfall_named" in out["next_step"] and "high risk" in out["next_step"], out["next_step"]
    p = await _propose(h, token, _change("Islend"))
    assert p["risk"] == "high" and p["unchecked_names"] == ["Islend"], p


SEEN_AT_PROPOSE = (
    "Nothing found in the list itself. The deck is read only when you propose (that it exists, is the "
    "user's own and holds each card a change needs), so propose it in one call and that call says so."
)


async def test_the_check_claims_only_what_it_looked_at(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    await _mode(h, "manual")
    out = await _check(h, token, _change("Ponderr Xyzzy"))
    missing = next(p for p in out["problems"] if p["error"] == "missing_on_archidekt")
    assert (
        missing["message"]
        == "Archidekt doesn't have “Ponderr Xyzzy”, so applying the change would leave it out."
    )
    _catalog(h)
    for deck, changes in (
        ("999999", _change("Opt")),
        ("43", _change("Opt")),
        ("42", _change("Brainstorm", "remove")),
    ):
        out = await _check(h, token, changes, deck=deck)
        assert out["suggest"] == "propose" and out["next_step"] == SEEN_AT_PROPOSE, (deck, out)
