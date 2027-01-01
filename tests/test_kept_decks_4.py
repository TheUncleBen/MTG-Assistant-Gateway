from __future__ import annotations

import asyncio
import gc
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest

from mtg_gateway import decks as decks_mod
from mtg_gateway.decks import DeckError

from .conftest import Stack
from .test_approval_modes import _set_mode
from .test_decks_and_proxy import call, linked_user, structured
from .test_round4_data import _app_token
from .test_track_a_card_hold import _held_replacement

SUB = "user-1"


class Clock:
    def __init__(self) -> None:
        self.ahead = 0.0

    def monotonic(self) -> float:
        return time.monotonic() + self.ahead

    def time(self) -> float:
        return time.time() + self.ahead

    def __getattr__(self, name: str) -> Any:
        return getattr(time, name)


def _decks(stack: Stack) -> Any:
    return stack.h.app.state.gateway.decks


def _keeping(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> Any:
    svc = _decks(stack)
    monkeypatch.setattr(svc, "page_deck_seconds", decks_mod.PAGE_DECK_SECONDS)
    return svc


def _reads(stack: Stack) -> int:
    return sum(1 for m, p in stack.ark.calls if m == "GET" and p == "/api/decks/42/")


def _writes(stack: Stack, since: int = 0) -> list[tuple[str, str]]:
    return [(m, p) for m, p in stack.ark.calls[since:] if m != "GET"]


def _around(stack: Stack, hook: Callable[[httpx.Request, httpx.Response], Any]) -> None:
    orig = stack.ark.transport.handler

    async def handler(req: httpx.Request) -> httpx.Response:
        resp = orig(req)
        if asyncio.iscoroutine(resp):
            resp = await resp
        out = hook(req, resp)
        if asyncio.iscoroutine(out):
            out = await out
        return resp if out is None else out

    stack.ark.transport.handler = handler


def _add(name: str, **more: Any) -> dict[str, Any]:
    return {"action": "add", "card_name": name, **more}


def _remove_on_site(stack: Stack, name: str) -> None:
    deck = stack.ark.decks[42]
    deck["cards"] = [c for c in deck["cards"] if c["card"]["oracleCard"]["name"] != name]
    deck["updatedAt"] = "2026-10-08T00:00:00Z"


async def _propose(stack: Stack, token: str, changes: list, **more: Any) -> str:
    args = {"deck_id": "42", "changes": changes, "separate": True, **more}
    out = structured(await call(stack.h, token, "propose_deck_changes", args))
    assert out["ok"], out
    return out["proposal_id"]


def _expire(stack: Stack, pid: str) -> None:
    with stack.h.db.tx() as c:
        c.execute("UPDATE proposals SET expires_at = ? WHERE id = ?", (int(time.time()) - 5, pid))


async def test_a_page_read_under_way_during_a_write_is_not_kept(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _keeping(stack, monkeypatch)
    entered, gate = asyncio.Event(), asyncio.Event()

    async def hold(req: httpx.Request, _resp: httpx.Response) -> None:
        if req.url.path == "/api/decks/42/" and not entered.is_set():
            entered.set()
            await asyncio.wait_for(gate.wait(), 5)

    _around(stack, hold)
    reading = asyncio.create_task(svc.page_deck(SUB, "42"))
    await asyncio.wait_for(entered.wait(), 5)
    for listener in svc.client.write_listeners:
        listener("/decks/folders/")
    gate.set()
    await reading
    before = _reads(stack)
    await svc.page_deck(SUB, "42")
    assert _reads(stack) == before + 1
    await svc.page_deck(SUB, "42")
    assert _reads(stack) == before + 1


async def test_a_page_that_changes_its_deck_does_not_change_the_next_view(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _keeping(stack, monkeypatch)
    await svc.page_deck(SUB, "42")
    shown = await svc.page_deck(SUB, "42")
    count = len(shown.cards)
    shown.cards.clear()
    assert count and len((await svc.page_deck(SUB, "42")).cards) == count


@pytest.mark.parametrize(
    ("kind", "stands_in"),
    [("unavailable", True), ("rate_limited", True), ("not_found", False), ("forbidden", False)],
)
async def test_the_last_good_read_stands_in_only_when_archidekt_cannot_be_asked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, kind: str, stands_in: bool
) -> None:
    await linked_user(stack)
    svc = _keeping(stack, monkeypatch)
    first = await svc.page_deck(SUB, "42")
    for listener in svc.client.write_listeners:
        listener("/decks/42/modifyCards/v2/")

    async def refuse(*_: object, **__: object) -> None:
        raise DeckError(kind, "no")

    monkeypatch.setattr(svc, "get_any_deck", refuse)
    if stands_in:
        deck, how = await svc.page_deck_view(SUB, "42")
        assert deck.name == first.name and how["held_at"]
    else:
        with pytest.raises(DeckError) as refused:
            await svc.page_deck_view(SUB, "42")
        assert refused.value.kind == kind


async def test_a_kept_deck_is_handed_out_only_while_a_page_view_would_still_reuse_it(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    svc = _keeping(stack, monkeypatch)
    clock = Clock()
    monkeypatch.setattr(decks_mod, "time", clock)
    await svc.page_deck(SUB, "42")
    assert svc.kept_page_deck(SUB, "42") is not None
    clock.ahead = decks_mod.PAGE_DECK_SECONDS + 1
    assert svc.kept_page_deck(SUB, "42") is None


async def test_malformed_changes_are_refused_before_archidekt_is_asked_anything(stack: Stack) -> None:
    await linked_user(stack)
    before = len(stack.ark.calls)
    changes = [{"action": "set_label", "card_name": "Sol Ring", "label": "Keep"}, {"action": "nonsense"}]
    with pytest.raises(DeckError) as refused:
        await _decks(stack).propose(SUB, "42", changes)
    assert refused.value.kind == "invalid"
    assert stack.ark.calls[before:] == []


async def test_the_read_for_a_new_proposal_rechecks_the_decks_other_waiting_ones(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    first = await _propose(stack, token, [{"action": "remove", "card_name": "Acidic Slime"}])
    assert stack.h.db.get_proposal(first, SUB)["status"] != "needs_look"
    _remove_on_site(stack, "Acidic Slime")
    await _propose(stack, token, [_add("Opt")])
    assert stack.h.db.get_proposal(first, SUB)["status"] == "needs_look"


async def test_a_new_deck_is_not_made_in_another_account_that_took_the_same_name(stack: Stack) -> None:
    from .test_decks_and_proxy import Browser
    from .track_a_helpers import apply_any

    token = await linked_user(stack)
    args = {"name": "Mine", "cards": [{"card_name": "Sol Ring"}]}
    made = structured(await call(stack.h, token, "propose_new_deck", args))
    assert made["ok"], made
    stack.ark.users["alice"]["id"] = 987654
    b = Browser(stack.h)
    try:
        await b.login()
        assert (await b.link("alice", "pw-alice")).status_code == 303
    finally:
        await b.aclose()
    decks_before = set(stack.ark.decks)
    out = await apply_any(stack.h, token, made["proposal_id"])
    assert not out["ok"] and out["error"] == "other_account", out
    assert set(stack.ark.decks) == decks_before


async def test_checking_a_big_proposals_cards_costs_no_more_than_a_bounded_number_of_lookups(
    stack: Stack,
) -> None:
    token = await linked_user(stack)

    async def lookups(prefix: str, count: int) -> int:
        before = len(stack.ark.calls)
        changes = [_add(f"{prefix} Wurm {i}") for i in range(count)]
        await _propose(stack, token, changes)
        return sum(1 for _m, p in stack.ark.calls[before:] if "cards" in p)

    fewer = await lookups("Umber", 16)
    assert fewer > 0
    assert await lookups("Ochre", 32) == fewer


async def test_an_assistants_proposal_keeps_its_backup_even_if_asked_to_skip_it(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt")])
    svc = _decks(stack)
    svc.keep_no_backup(SUB, pid)
    before = len(stack.ark.calls)
    out = await svc.apply(SUB, pid, via="browser", archidekt_backup=False)
    assert out["state"] == "applied", out
    assert ("POST", "/api/decks/copy/") in stack.ark.calls[before:]


async def test_where_it_was_applied_is_unknown_once_the_log_has_forgotten(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt")])
    svc = _decks(stack)
    done = await svc.apply(SUB, pid, via="browser")
    assert done["applied_via"] == "browser"
    with stack.h.db.tx() as c:
        c.execute("DELETE FROM audit_log WHERE event = 'proposal_applied'")
    later = svc.describe(SUB, pid)
    assert later["state"] == "applied" and later["applied_via"] is None


async def test_an_expired_proposal_no_longer_says_it_waits_for_a_press(stack: Stack) -> None:
    await linked_user(stack)
    await _set_mode(stack.h, "manual")
    a, _ = await _app_token(stack.h, "Claude")
    b, _ = await _app_token(stack.h, "ChatGPT")
    theirs = await _propose(stack, b, [_add("Opt")])
    mine = await _propose(stack, a, [_add("Arcane Signet")], replaces=[theirs])
    svc = _decks(stack)
    assert svc.describe(SUB, mine)["press_reason"]
    _expire(stack, mine)
    gone = svc.describe(SUB, mine)
    assert gone["state"] == "expired" and "press_reason" not in gone


async def test_the_admins_expiry_setting_decides_how_long_a_proposal_waits(stack: Stack) -> None:
    token = await linked_user(stack)
    _decks(stack).live.set("proposal_expiry_days", 2, by="admin-1")
    row = stack.h.db.get_proposal(await _propose(stack, token, [_add("Opt")]), SUB)
    assert row["expires_at"] - row["created_at"] == pytest.approx(2 * 86400, abs=5)


async def test_only_added_cards_are_marked_as_guessed_from_a_scan(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    guesses = {"sol ring": "S0l Rlng", "opt": "0pt"}
    monkeypatch.setattr(_decks(stack), "guessed_names", lambda _sub: guesses)
    pid = await _propose(stack, token, [{"action": "remove", "card_name": "Sol Ring"}, _add("Opt")])
    rows = {r["name"]: r for r in stack.h.db.get_proposal(pid, SUB)["rows"]}
    assert rows["Opt"]["guessed_from"] == "0pt"
    assert "guessed_from" not in rows["Sol Ring"]


async def test_old_closed_proposals_are_dropped_so_they_cannot_fill_the_disk(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    monkeypatch.setattr(decks_mod, "MAX_CLOSED_PROPOSALS", 2)
    closed = []
    for name in ("Opt", "Swamp", "Island", "Forest", "Arcane Signet"):
        pid = await _propose(stack, token, [_add(name)])
        out = structured(await call(stack.h, token, "reject_proposal", {"proposal_id": pid}))
        assert out["ok"], out
        closed.append(pid)
    await _propose(stack, token, [_add("Delver of Secrets")])
    kept = [pid for pid in closed if stack.h.db.get_proposal(pid, SUB) is not None]
    assert len(kept) == 2


async def test_an_apply_that_fails_after_the_caller_left_is_never_reported_unretrieved(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt")])
    gate = asyncio.Event()

    async def refuse(req: httpx.Request, _resp: httpx.Response) -> httpx.Response | None:
        if req.method == "PATCH" and "modifyCards" in req.url.path:
            await asyncio.wait_for(gate.wait(), 5)
            return httpx.Response(400, json={"detail": "no"})
        return None

    _around(stack, refuse)
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    previous = loop.get_exception_handler()
    loop.set_exception_handler(lambda _loop, context: reported.append(context))
    try:
        out = await _decks(stack).apply(SUB, pid, via="browser", wait=0.05)
        assert out["state"] == "applying", out
        gate.set()
        async with asyncio.timeout(5):
            while stack.h.db.get_proposal(pid, SUB)["state"] == "applying":
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        gc.collect()
    finally:
        loop.set_exception_handler(previous)
    assert stack.h.db.get_proposal(pid, SUB)["state"] == "failed"
    assert not [c for c in reported if "never retrieved" in str(c.get("message"))], reported


async def test_a_hold_nobody_has_recorded_yet_still_stops_an_older_card(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    first = await _propose(stack, token, [_add("Opt")])
    second = await _propose(stack, token, [_add("Arcane Signet")], depends_on=[first])
    _expire(stack, first)
    before = len(stack.ark.calls)
    with pytest.raises(DeckError) as refused:
        await _decks(stack).apply(SUB, second, via="browser", shown_status="")
    assert refused.value.kind == "now_held"
    assert _writes(stack, before) == []


async def test_what_is_applied_is_read_after_the_claim_so_a_late_note_on_it_counts(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt", category="Ramp")])
    svc = _decks(stack)
    real = svc.archidekt_slot
    renamed: list[bool] = []

    @asynccontextmanager
    async def renamed_while_waiting(sub: str | None, **kw: Any):
        async with real(sub, **kw):
            if not renamed:
                renamed.append(True)
                deck = await svc.get_any_deck(SUB, "42")
                svc.recheck_waiting(SUB, deck, renamed={"Ramp": "Acceleration"})
            yield

    monkeypatch.setattr(svc, "archidekt_slot", renamed_while_waiting)
    before = len(stack.ark.calls)
    with pytest.raises(DeckError):
        await svc.apply(SUB, pid, via="browser")
    assert _writes(stack, before) == []


async def test_an_account_action_left_unanswered_points_at_the_account_not_a_deck(stack: Stack) -> None:
    token = await linked_user(stack)
    stack.ark.private.discard(43)
    args = {"deck_id": "43", "action": "like"}
    made = structured(await call(stack.h, token, "propose_account_action", args))
    assert made["ok"], made

    def lose(req: httpx.Request, _resp: httpx.Response) -> None:
        if req.method != "GET" and "vote" in req.url.path.lower():
            raise httpx.ReadTimeout("no answer", request=req)

    _around(stack, lose)
    with pytest.raises(DeckError) as failed:
        await _decks(stack).apply(SUB, made["proposal_id"], via=decks_mod.REVIEW_PAGE)
    said = f"{failed.value} {stack.h.db.get_proposal(made['proposal_id'], SUB)['result']}"
    assert "check your Archidekt account" in said, said
    assert "deck rows" not in said and "check the deck" not in said


async def test_the_record_of_an_apply_is_on_disk_before_each_write_is_sent(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt")])
    seen: list[Any] = []

    def look(req: httpx.Request, _resp: httpx.Response) -> None:
        if req.method == "PATCH" and "modifyCards" in req.url.path:
            seen.append(stack.h.db.get_proposal(pid, SUB)["result"])

    _around(stack, look)
    await _decks(stack).apply(SUB, pid, via="browser")
    assert seen and all((r or {}).get("apply_progress", {}).get("writes_started") for r in seen), seen


async def test_a_second_apply_on_a_deck_starts_only_when_the_first_is_done(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    first = await _propose(stack, token, [_add("Opt")])
    second = await _propose(stack, token, [_add("Arcane Signet")])
    entered, gate = asyncio.Event(), asyncio.Event()
    svc = _decks(stack)
    real = svc.client.modify_card

    async def answered_then_held(*a: Any, **kw: Any) -> Any:
        out = await real(*a, **kw)
        if not entered.is_set():
            entered.set()
            await asyncio.wait_for(gate.wait(), 5)
        return out

    monkeypatch.setattr(svc.client, "modify_card", answered_then_held)
    one = asyncio.create_task(svc.apply(SUB, first, via="browser"))
    await asyncio.wait_for(entered.wait(), 5)
    before = len(stack.ark.calls)
    out = await svc.apply(SUB, second, via="browser", wait=0.5)
    assert out["state"] == "applying", out
    assert stack.ark.calls[before:] == [], stack.ark.calls[before:]
    gate.set()
    assert (await one)["state"] == "applied"
    await svc.wait_applied(second)
    assert stack.h.db.get_proposal(second, SUB)["state"] == "applied"


async def test_a_failed_apply_holds_the_changes_that_depend_on_it(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    first = await _propose(stack, token, [_add("Opt")])
    second = await _propose(stack, token, [_add("Arcane Signet")], depends_on=[first])

    def refuse(req: httpx.Request, _resp: httpx.Response) -> httpx.Response | None:
        if req.method == "PATCH" and "modifyCards" in req.url.path:
            return httpx.Response(400, json={"detail": "no"})
        return None

    _around(stack, refuse)
    with pytest.raises(DeckError):
        await _decks(stack).apply(SUB, first, via="browser")
    assert stack.h.db.get_proposal(first, SUB)["state"] == "failed"
    assert stack.h.db.get_proposal(second, SUB)["status"] == "held"


async def test_a_deck_that_changed_owner_is_refused_at_apply_with_nothing_sent(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    pid = await _propose(stack, token, [_add("Opt")])
    stack.ark.decks[42]["owner"] = {"username": "amy"}
    before = len(stack.ark.calls)
    with pytest.raises(DeckError):
        await _decks(stack).apply(SUB, pid, via="browser")
    assert _writes(stack, before) == []


async def test_a_held_proposal_stays_held_when_the_deck_is_checked_again(stack: Stack) -> None:
    _h, _a, pid, _code = await _held_replacement(stack)
    before = stack.h.db.get_proposal(pid, SUB)
    svc = _decks(stack)
    svc.recheck_waiting(SUB, await svc.get_any_deck(SUB, "42"))
    after = stack.h.db.get_proposal(pid, SUB)
    assert after["status"] == "held" and after["status_reason"] == before["status_reason"]


async def test_data_deleted_during_an_apply_sends_nothing_even_once_relinked(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    from .test_decks_and_proxy import Browser

    token = await linked_user(stack)
    pid = await _propose(stack, token, [_add("Opt")])
    entered, gate = asyncio.Event(), asyncio.Event()

    svc = _decks(stack)
    real = svc.get_own_deck

    async def read_then_hold(*a: Any, **kw: Any) -> Any:
        deck = await real(*a, **kw)
        if not entered.is_set():
            entered.set()
            await asyncio.wait_for(gate.wait(), 5)
        return deck

    monkeypatch.setattr(svc, "get_own_deck", read_then_hold)
    b, again = Browser(stack.h), Browser(stack.h)
    try:
        await b.login()
        csrf = await b.csrf("/account/details")
        task = asyncio.create_task(call(stack.h, token, "apply_proposal", {"proposal_id": pid}))
        await asyncio.wait_for(entered.wait(), 5)
        form = {"csrf": csrf, "action": "delete_data", "confirm": "yes"}
        assert (await b.http.post("/account", data=form)).headers["location"] == "/data-deleted"
        await again.login()
        assert (await again.link("alice", "pw-alice")).status_code == 303
        before = len(stack.ark.calls)
        gate.set()
        out = structured(await task)
        assert not out["ok"], out
        assert _writes(stack, before) == []
    finally:
        await b.aclose()
        await again.aclose()
