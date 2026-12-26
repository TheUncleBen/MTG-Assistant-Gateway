from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from mtg_gateway import approve
from mtg_gateway.app import WRITE_TOOLS
from mtg_gateway.approve import (
    APPROVAL_META_KEY,
    CARD_URI,
    apply_on_review_page,
    approval_code,
    approval_matches,
)

from .conftest import (
    FakeIdP,
    Stack,
    StackOptions,
    open_stack,
    sse_json,
    stack_with,
)
from .fake_archidekt import FakeArchidekt
from .test_background_apply import _every_patch_429, quick_waits  # noqa: F401
from .test_decks_and_proxy import Browser, call, linked_user, mcp_token, structured

CARD_TOOLS = (
    "propose_deck_changes",
    "propose_new_deck",
    "propose_restore_snapshot",
    "propose_deck_details",
    "propose_clone_deck",
)


MANUAL = StackOptions(settings={"writes_enabled": True, "approval_mode_default": "manual"})
stack_options = stack_with(MANUAL)


@pytest.fixture
async def no_card(tmp_path, idp: FakeIdP):
    settings = {**MANUAL.settings, "apply_in_chat": False}
    async with open_stack(tmp_path, idp, MANUAL.but(settings=settings)) as st:
        yield st


async def _propose(h, token: str, card: str = "Sol Ring") -> dict:
    return await call(
        h,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": "add", "card_name": card}], "separate": True},
    )


async def _tools(h, token: str) -> dict[str, dict]:
    r = await h.mcp(token, "tools/list", {}, rid=3)
    assert r.status_code == 200, r.text
    return {t["name"]: t for t in sse_json(r)["result"]["tools"]}


def _writes(ark: FakeArchidekt) -> int:
    return len([c for c in ark.calls if c[0] in ("POST", "PUT", "PATCH", "DELETE") and "/decks" in c[1]])


async def test_proposal_tools_carry_the_card_and_confirm_is_app_only(stack: Stack) -> None:
    tools = await _tools(stack.h, await mcp_token(stack.h))
    for name in CARD_TOOLS:
        meta = tools[name]["_meta"]
        assert meta["ui"]["resourceUri"] == CARD_URI and meta["ui/resourceUri"] == CARD_URI, name
    confirm = tools["confirm_proposal"]["_meta"]
    assert confirm["ui"] == {"visibility": ["app"]}
    assert confirm["openai/visibility"] == "private" and confirm["openai/widgetAccessible"] is True
    assert "resourceUri" not in confirm["ui"]
    read = tools["get_proposal"]["_meta"]
    assert read["ui"] == {"visibility": ["app"]} and read["openai/visibility"] == "private"
    assert tools["apply_proposal"]["_meta"]["anthropic/requiresUserInteraction"] is True
    assert "confirm_proposal" in WRITE_TOOLS
    assert "_meta" not in tools["reject_proposal"] or "ui" not in tools["reject_proposal"]["_meta"]


async def test_card_resource_is_served_as_an_mcp_app(stack: Stack) -> None:
    h = stack.h
    token = await mcp_token(h)
    r = await h.mcp(token, "resources/read", {"uri": CARD_URI}, rid=4)
    assert r.status_code == 200, r.text
    content = sse_json(r)["result"]["contents"][0]
    assert content["mimeType"] == "text/html;profile=mcp-app"
    html = content["text"]
    assert html.startswith("<!DOCTYPE html>") and "ui/initialize" in html and "confirm_proposal" in html
    assert "<script src=" not in html and "import " not in html
    assert content["_meta"]["ui"]["csp"]["resourceDomains"] == approve.CARD_IMAGE_HOSTS
    assert content["_meta"]["ui"]["prefersBorder"] is True
    tools = await _tools(h, token)
    assert tools["propose_deck_changes"]["_meta"]["ui"]["resourceUri"] == CARD_URI


async def test_approval_code_travels_only_in_meta(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    code = res["_meta"][APPROVAL_META_KEY]
    assert len(code) >= 30
    text = res["content"][0]["text"]
    assert code not in text and code not in json.dumps(res["structuredContent"])
    sc = res["structuredContent"]
    assert not text.lstrip().startswith("{")
    assert text.startswith(f"Proposal {sc['proposal_id']} for ")
    for key in ("proposal_id", "state", "review_url", "next_step", "assistant_may_apply", "approval_mode"):
        assert f"\n{key}: " in text, key
    assert "assistant_may_apply: false" in text and "\nChanges:\n  Add 1 Sol Ring (1 -> 2)" in text, text
    assert "approval" not in res["structuredContent"]
    again = await call(
        h,
        token,
        "get_proposal",
        {"proposal_id": sc["proposal_id"], "card_seq": res["_meta"][approve.CARD_SEQ_META_KEY]},
    )
    assert again["_meta"][APPROVAL_META_KEY] == code
    bad = await call(h, token, "get_proposal", {"proposal_id": "nope"})
    assert structured(bad)["ok"] is False and "_meta" not in bad


async def test_card_approve_applies_and_the_code_is_spent(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    own_res = await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]})
    own = structured(own_res)
    assert own["ok"] is False and own["error"] == "browser_required"
    assert _writes(stack.ark) == 0
    assert APPROVAL_META_KEY not in (own_res.get("_meta") or {}) and own_res.get("isError") is False
    done = await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    got = structured(done)
    assert got["ok"] is True and got["state"] == "applied", got
    assert "_meta" not in done
    assert _writes(stack.ark) > 0
    sent = _writes(stack.ark)
    twice = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert twice["ok"] is False and twice["error"] == "already_applied"
    assert _writes(stack.ark) == sent
    audit = [r for r in h.db.audit_for_user("user-1", 50) if r["event"] == "proposal_applied"]
    assert audit and audit[0]["detail"]["via"] == "app"


async def test_card_reject_sends_nothing(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    got = structured(
        await call(
            h,
            token,
            "confirm_proposal",
            {"proposal_id": p["proposal_id"], "approval": code, "decision": "reject"},
        )
    )
    assert got["ok"] is True and got["state"] == "rejected"
    assert _writes(stack.ark) == 0
    bad = structured(
        await call(
            h,
            token,
            "confirm_proposal",
            {"proposal_id": p["proposal_id"], "approval": code, "decision": "maybe"},
        )
    )
    assert bad["ok"] is False and bad["error"] == "invalid"


@pytest.mark.parametrize("given", ["", "x", None, 1, "A" * 65])
async def test_wrong_or_missing_code_is_refused_and_logged(stack: Stack, given) -> None:
    h = stack.h
    token = await linked_user(stack)
    p = structured(await _propose(h, token))
    args = {"proposal_id": p["proposal_id"]}
    if given is not None:
        args["approval"] = given
    r = await h.mcp(token, "tools/call", {"name": "confirm_proposal", "arguments": args}, rid=8)
    body = sse_json(r)
    if "error" in body or body["result"].get("isError"):
        pass
    else:
        got = body["result"]["structuredContent"]
        assert got["ok"] is False and got["error"] == "invalid_approval", got
        assert got["review_url"].endswith(p["proposal_id"])
        assert any(a["event"] == "approval_refused" for a in h.db.audit_for_user("user-1", 20))
    assert _writes(stack.ark) == 0
    assert (
        structured(await call(h, token, "get_proposal", {"proposal_id": p["proposal_id"]}))["state"]
        == "pending"
    )


async def test_code_is_bound_to_the_proposal_the_member_and_the_app(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    a = await _propose(h, token)
    b = await _propose(h, token, "Arcane Signet")
    pa, ca = structured(a)["proposal_id"], a["_meta"][APPROVAL_META_KEY]
    pb, cb = structured(b)["proposal_id"], b["_meta"][APPROVAL_META_KEY]
    assert ca != cb
    got = structured(await call(h, token, "confirm_proposal", {"proposal_id": pa, "approval": cb}))
    assert got["ok"] is False and got["error"] == "invalid_approval"
    other = await mcp_token(h)
    got = structured(await call(h, other, "confirm_proposal", {"proposal_id": pa, "approval": ca}))
    assert got["ok"] is False and got["error"] == "invalid_approval"
    assert approval_code("s" * 48, proposal_id=pa, sub="someone-else", client_id="c", created_at=1) != ca
    assert _writes(stack.ark) == 0
    got = structured(await call(h, token, "confirm_proposal", {"proposal_id": pa, "approval": ca}))
    assert got["ok"] is True and got["state"] == "applied"
    assert pb and structured(await call(h, token, "get_proposal", {"proposal_id": pb}))["state"] == "pending"


async def test_card_cannot_apply_what_the_browser_already_rejected(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    b = Browser(h)
    await b.login()
    page = await b.http.get(f"/proposals/{p['proposal_id']}")
    assert "Reject this proposal" in page.text
    assert h.db.reject_proposal(p["proposal_id"], "user-1")
    await b.aclose()
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["error"] == "not_pending"
    assert got["state"] == "rejected" and got["closed_at"] and got["error_code"] == "FAILED_PRECONDITION"
    assert got["retryable"] is False and "already rejected" in got["message"]
    assert _writes(stack.ark) == 0


async def test_a_failed_approve_says_whether_the_proposal_waits_again_or_failed(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    wrong = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": "x"})
    )
    assert wrong["ok"] is False and wrong["error"] == "invalid_approval" and wrong["state"] == "pending"
    stack.ark.fail_card_writes = True
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["state"] == "pending" and got["try_again"] is True, got
    assert "Nothing was changed on Archidekt" in got["message"] and "Try again" in got["message"], got
    now = structured(await call(h, token, "proposal_status", {"proposal_id": p["proposal_id"]}))
    assert (
        now["state"] == "pending"
        and now["try_again"] is True
        and "Don't retry it yourself" in now["next_step"]
    )
    stack.ark.fail_card_writes = False
    done = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert done["ok"] and done["state"] == "applied", done
    res = await _propose(h, token, "Arcane Signet")
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    stack.ark.decks.pop(42)
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["state"] == "failed", got


@pytest.mark.usefixtures("quick_waits")
async def test_the_review_page_right_after_a_failed_apply_says_it_once(stack: Stack) -> None:
    from mtg_gateway import archidekt as ark_mod

    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    orig = stack.ark.transport.handler
    _every_patch_429(stack.ark)
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["error"] == "rate_limited" and got["state"] == "pending", got
    assert got["message"] == (
        f"{ark_mod.PATIENCE_SPENT} Nothing was changed on Archidekt. The proposal is still pending, so it "
        "can be approved again later."
    ), got["message"]
    b = Browser(h)
    await b.login()
    page = (await b.http.get(f"/proposals/{p['proposal_id']}?err=failed")).text
    assert "could not be applied" not in page and "new proposal" not in page
    assert page.count(f">{ark_mod.PATIENCE_SPENT}") == 1
    assert (
        f"<div class='notice error'>{ark_mod.PATIENCE_SPENT} Nothing was changed on Archidekt. The "
        "proposal is still pending, so you can apply it again later.</div>"
    ) in page
    assert page.count("class='notice") == 1
    assert "Waiting</span>" in page
    assert "Apply these changes to Archidekt" in page
    stack.ark.transport.handler = orig
    again = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert again["ok"] is True and again["state"] == "applied", again

    stack.ark.transport.handler = orig
    stack.ark.fail_card_writes = True
    res = await _propose(h, token, "Arcane Signet")
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["state"] == "pending" and got["try_again"], got
    page = (await b.http.get(f"/proposals/{p['proposal_id']}?err=failed")).text
    assert "could not be applied" not in page and "new proposal" not in page
    assert (
        "<div class='notice error'>Archidekt didn&#x27;t answer, so nothing was changed. The change is "
        "waiting again: press Try again.</div>"
    ) in page
    assert ">Try again</button>" in page or ">Try again<" in page
    assert page.count("class='notice") == 1
    stack.ark.fail_card_writes = False
    res = await _propose(h, token, "Opt")
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    stack.ark.decks.pop(42)
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["state"] == "failed", got
    page = (await b.http.get(f"/proposals/{p['proposal_id']}?err=failed")).text
    assert page.count("This change could not be applied:") == 1
    assert page.count("Nothing was changed on Archidekt. Ask your assistant for a new proposal") == 1
    assert page.count("class='notice") == 1
    await b.aclose()


async def test_a_reject_names_who_closed_the_proposal(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    got = structured(await call(h, token, "reject_proposal", {"proposal_id": p["proposal_id"]}))
    assert got["ok"] is True and got["state"] == "rejected"
    assert got["closed_by"] == "assistant" and got["closed_by_app"] == "t" and got["closed_at"]
    assert "Rejected through t (the assistant's reject_proposal)" in got["next_step"]
    assert "Rejected by the user" not in got["next_step"]
    late = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert late["ok"] is False and late["error"] == "not_pending" and late["state"] == "rejected"
    assert late["closed_by"] == "assistant" and late["closed_by_app"] == "t"
    again = structured(await call(h, token, "reject_proposal", {"proposal_id": p["proposal_id"]}))
    assert again["error"] == "not_pending" and again["state"] == "rejected"
    res = await _propose(h, token)
    q, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    got = structured(
        await call(
            h,
            token,
            "confirm_proposal",
            {"proposal_id": q["proposal_id"], "approval": code, "decision": "reject"},
        )
    )
    assert got["closed_by"] == "card" and "Rejected by the user on the proposal card" in got["next_step"]
    assert _writes(stack.ark) == 0
    b = Browser(h)
    await b.login()
    page = (await b.http.get(f"/proposals/{p['proposal_id']}")).text
    assert "rejected by your assistant (its reject_proposal call)" in page and "rejected_by" not in page
    page = (await b.http.get(f"/proposals/{q['proposal_id']}")).text
    assert "rejected on the proposal card in your chat" in page
    await b.aclose()


async def test_read_only_token_cannot_confirm(stack: Stack) -> None:
    from .test_round4_data import _app_token

    h = stack.h
    await linked_user(stack)
    token, _cid = await _app_token(h, "reader", scope="mtg.read")
    res = await call(h, token, "confirm_proposal", {"proposal_id": "p", "approval": "c"})
    assert res.get("isError") and "insufficient_scope" in json.dumps(res), res


async def test_a_read_only_token_of_the_same_app_gets_no_approval_codes(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    client = await h.register(client_name="app", scope="mtg mtg.read")

    async def token_for(scope: str) -> str:
        code, verifier = await h.full_login(client, scope=scope)
        r = await h.token(
            client,
            grant_type="authorization_code",
            code=code,
            code_verifier=verifier,
            redirect_uri="https://client.test/cb",
        )
        assert r.status_code == 200, r.text
        return r.json()["access_token"]

    full = await token_for("mtg")
    results = [await _propose(h, full, card) for card in ("Sol Ring", "Opt")]
    drawn = [{**structured(r), "card_seq": r["_meta"][approve.CARD_SEQ_META_KEY]} for r in results]
    pids = [p["proposal_id"] for p in drawn]
    reader = await token_for("mtg.read")
    for token, codes in ((full, True), (reader, False)):
        got = await call(h, token, "get_proposal", {"proposal_id": pids[0], "card_seq": drawn[0]["card_seq"]})
        assert structured(got)["ok"] and (approve.APPROVAL_META_KEY in got.get("_meta", {})) is codes
        board = await call(h, token, "show_waiting_changes", {"deck_id": "42"})
        assert structured(board)["own_count"] == 2
        meta = board.get("_meta") or {}
        assert (approve.APPROVALS_META_KEY in meta) is codes and (
            approve.APPROVAL_SET_META_KEY in meta
        ) is codes


async def test_in_chat_off_means_no_card_no_code_no_confirm(no_card: Stack) -> None:
    h = no_card.h
    token = await linked_user(no_card)
    tools = await _tools(h, token)
    for name in CARD_TOOLS:
        assert "ui" not in tools[name].get("_meta", {}), name
    res = await _propose(h, token)
    assert "_meta" not in res
    p = structured(res)
    assert "card" not in p["next_step"] and "review page" in p["next_step"]
    code = approval_code(
        "s" * 48, proposal_id=p["proposal_id"], sub="user-1", client_id="", created_at=p["created_at"]
    )
    got = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert got["ok"] is False and got["error"] == "in_chat_disabled"
    assert _writes(no_card.ark) == 0
    r = await h.mcp(token, "resources/read", {"uri": CARD_URI}, rid=4)
    body = sse_json(r)
    assert "error" in body or body["result"].get("isError"), body


def test_approval_code_shape() -> None:
    code = approval_code("secret", proposal_id="p", sub="u", client_id="c", created_at=1)
    assert code == approval_code("secret", proposal_id="p", sub="u", client_id="c", created_at=1)
    assert code != approval_code("secret", proposal_id="p", sub="u", client_id="c", created_at=2)
    assert code != approval_code("other", proposal_id="p", sub="u", client_id="c", created_at=1)
    assert approval_matches(code, code) and not approval_matches(code, code[:-1])
    assert not approval_matches(code, None) and not approval_matches(code, "")


def _ctx(action: str | None, *, url: bool = True):
    calls: list[tuple] = []

    async def elicit_url(message, url_, elicitation_id):
        calls.append(("elicit", message, url_, elicitation_id))
        if action is None:
            raise RuntimeError("client refused")
        return SimpleNamespace(action=action)

    async def send_elicit_complete(elicitation_id):
        calls.append(("complete", elicitation_id))

    caps = SimpleNamespace(elicitation=SimpleNamespace(url=SimpleNamespace() if url else None, form=None))
    return SimpleNamespace(
        client_capabilities=caps,
        elicit_url=elicit_url,
        session=SimpleNamespace(send_elicit_complete=send_elicit_complete),
    ), calls


async def test_apply_waits_for_the_review_page_after_a_url_elicitation() -> None:
    state = {"state": "pending", "review_url": "https://mtg.test/proposals/p1", "proposal_id": "p1"}
    ctx, calls = _ctx("accept")
    ticks = []

    async def sleep(n):
        ticks.append(n)
        if len(ticks) == 2:
            state["state"] = "applied"

    out = await apply_on_review_page(
        ctx, lambda: dict(state), wait_seconds=30, poll_seconds=0.01, sleep=sleep
    )
    assert out["ok"] is True and out["state"] == "applied"
    assert calls[0][0] == "elicit" and calls[0][2] == state["review_url"]
    assert calls[-1] == ("complete", calls[0][3])
    assert len(ticks) == 2


async def test_apply_reports_a_still_pending_proposal_and_declines() -> None:
    state = {"state": "pending", "review_url": "u", "proposal_id": "p1"}
    ctx, _ = _ctx("accept")

    async def sleep(_n):
        return None

    out = await apply_on_review_page(ctx, lambda: dict(state), wait_seconds=0, poll_seconds=0, sleep=sleep)
    assert out["ok"] is False and out["error"] == "browser_pending" and out["state"] == "pending"
    ctx, _ = _ctx("decline")
    out = await apply_on_review_page(ctx, lambda: dict(state), wait_seconds=0, poll_seconds=0, sleep=sleep)
    assert out["ok"] is False and out["error"] == "browser_required"
    ctx, _ = _ctx("accept", url=False)
    assert await apply_on_review_page(ctx, lambda: dict(state)) is None
    ctx, _ = _ctx(None)
    assert await apply_on_review_page(ctx, lambda: dict(state)) is None
    assert await apply_on_review_page(SimpleNamespace(client_capabilities=None), lambda: dict(state)) is None


async def test_apply_proposal_without_elicitation_is_unchanged(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    p = structured(await _propose(h, token))
    got = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert got["ok"] is False and got["error"] == "browser_required" and got["review_url"] == p["review_url"]
    assert _writes(stack.ark) == 0
    assert time.time() > 0 and asyncio.iscoroutinefunction(apply_on_review_page)


def _copies(ark: FakeArchidekt, name: str) -> int:
    return sum(
        int(c["quantity"])
        for c in ark.decks[42]["cards"]
        if c["card"]["oracleCard"]["name"] == name and not c.get("deletedAt")
    )


async def test_card_undo_puts_the_deck_back_and_is_the_cards_alone(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    tools = await _tools(h, token)
    assert tools["undo_proposal"]["_meta"]["ui"]["visibility"] == ["app"]
    assert "undo_proposal" in WRITE_TOOLS
    before = _copies(stack.ark, "Sol Ring")
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    done = structured(
        await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert done["state"] == "applied" and done["kind"] == "edit" and done["snapshot_id"], done
    assert _copies(stack.ark, "Sol Ring") == before + 1
    deck_after = json.dumps(stack.ark.decks[42], sort_keys=True)
    bad = structured(
        await call(h, token, "undo_proposal", {"proposal_id": p["proposal_id"], "approval": "x"})
    )
    assert bad["ok"] is False and bad["error"] == "invalid_approval", bad
    assert json.dumps(stack.ark.decks[42], sort_keys=True) == deck_after
    undone = structured(
        await call(h, token, "undo_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert undone["ok"] is True and undone["undone"] is True, undone
    assert undone["state"] == "applied" and undone["kind"] == "restore"
    assert undone["message"] == "Undone. The deck is back as it was before that change."
    assert _copies(stack.ark, "Sol Ring") == before
    audit = [r for r in h.db.audit_for_user("user-1", 50) if r["event"] == "proposal_applied"]
    assert audit and audit[0]["detail"]["via"] == "app"
    assert undone["undo_of"] == p["proposal_id"] and undone["proposal_id"] != p["proposal_id"]
    sent = _writes(stack.ark)
    again = structured(
        await call(h, token, "undo_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert again["ok"] is False and again["error"] == "nothing_to_undo", again
    assert _writes(stack.ark) == sent


async def test_card_undo_refuses_when_more_than_the_change_would_go_back(stack: Stack) -> None:
    h = stack.h
    token = await linked_user(stack)
    before = _copies(stack.ark, "Sol Ring"), _copies(stack.ark, "Arcane Signet")
    res = await _propose(h, token)
    p, code = structured(res), res["_meta"][APPROVAL_META_KEY]
    assert (
        structured(
            await call(h, token, "confirm_proposal", {"proposal_id": p["proposal_id"], "approval": code})
        )["state"]
        == "applied"
    )
    later = await _propose(h, token, "Arcane Signet")
    p2, code2 = structured(later), later["_meta"][APPROVAL_META_KEY]
    assert (
        structured(
            await call(h, token, "confirm_proposal", {"proposal_id": p2["proposal_id"], "approval": code2})
        )["state"]
        == "applied"
    )
    sent = _writes(stack.ark)
    refused = structured(
        await call(h, token, "undo_proposal", {"proposal_id": p["proposal_id"], "approval": code})
    )
    assert refused["ok"] is False and refused["error"] == "more_would_go_back", refused
    assert "review page" in refused["message"] and refused["review_url"].endswith(p["proposal_id"])
    assert _writes(stack.ark) == sent
    assert (_copies(stack.ark, "Sol Ring"), _copies(stack.ark, "Arcane Signet")) == (
        before[0] + 1,
        before[1] + 1,
    )
