from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from mtg_gateway import alerts_push, assistants, notify, profile_page
from mtg_gateway import app as app_module
from mtg_gateway import db as dbmod
from mtg_gateway import decks as decks_mod
from mtg_gateway.approve import apply_on_review_page
from mtg_gateway.archidekt import ArchidektClient, ArchidektError, Pacer
from mtg_gateway.archidekt_csv import MAX_COLUMNS, parse_export
from mtg_gateway.db import Database

from .conftest import AUTO_PROXY, FakeIdP, Stack, make_settings, open_stack
from .test_alerts_push import _arrive, _calls, _note, _set_up
from .test_approval_modes import _set_mode
from .test_companion import COMPANION
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_in_chat_approve import _ctx
from .test_navigation_speed import NAV, _linked
from .test_notify_app import OPTIONS
from .test_round4_data import _app_token
from .test_upgrade_backup import _add_table, _newer, _old_database, _phone, _read

SUB = "user-1"
RELOAD = {**NAV, "Cache-Control": "max-age=0"}


@pytest.fixture(autouse=True)
def _forget_counts():
    for kept in (profile_page._PROFILE, profile_page._COUNT, profile_page._LIST):
        kept.clear()
    yield
    for kept in (profile_page._PROFILE, profile_page._COUNT, profile_page._LIST):
        kept.clear()


@pytest.mark.parametrize("stack_options", [OPTIONS])
async def test_the_first_alerts_round_leaves_phones_a_minute_to_reconnect_and_one_bad_round_is_survived(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    watch = stack.gw.alerts
    waited: list[float] = []
    rounds: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    async def run_round() -> int:
        rounds.append(sum(waited))
        if len(rounds) == 1:
            raise RuntimeError("one bad round")
        raise asyncio.CancelledError

    monkeypatch.setattr(watch, "run_round", run_round)
    monkeypatch.setattr(alerts_push.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await watch.loop()
    monkeypatch.undo()
    assert len(rounds) == 2 and rounds[0] >= 60


@pytest.mark.parametrize("stack_options", [OPTIONS])
@pytest.mark.parametrize(("gone_hours", "looked"), [(11.9, 1), (13, 0)])
async def test_a_phone_is_still_looked_after_as_long_as_ntfy_keeps_its_messages(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, gone_hours: float, looked: int
) -> None:
    b, watch = await _set_up(stack, phone=False)
    try:
        topic = notify.prefs(stack.h.db, SUB)["ntfy_topic"]
        stack.gw.notifier.claim(topic)
        stack.gw.notifier.release(topic)
        later = SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + gone_hours * 3600)
        monkeypatch.setattr(notify, "time", later)
        await watch.run_round()
        assert _calls(stack, "notificationCount") == looked
    finally:
        await b.aclose()


@pytest.mark.parametrize("stack_options", [OPTIONS])
async def test_one_members_look_failing_unexpectedly_does_not_stop_the_next(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, watch = await _set_up(stack)
    try:
        _arrive(stack, _note("bob replied", selfId=7))
        real = stack.gw.decks.client.notification_count
        asked: list[int] = []

        async def first_fails(token: str, uid: int) -> int:
            asked.append(uid)
            if len(asked) == 1:
                raise RuntimeError("odd answer")
            return await real(token, uid)

        monkeypatch.setattr(stack.gw.decks.client, "notification_count", first_fails)
        monkeypatch.setattr(watch, "members", lambda: [SUB, SUB])
        assert await watch.run_round() == 2
        assert len(asked) == 2
    finally:
        await b.aclose()


async def test_a_change_still_waiting_on_the_review_page_is_not_a_failed_tool(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mtg_gateway import tools_decks

    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    changes = [{"action": "add", "card_name": "Opt"}]
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes}))
    client, _ = _ctx("accept")

    async def opened(_ctx_: object, describe):
        return await apply_on_review_page(client, describe, wait_seconds=0)

    monkeypatch.setattr(tools_decks, "apply_on_review_page", opened)
    out = await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]})
    assert structured(out)["error"] == "browser_pending", out
    assert not out.get("isError"), out


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("propose_delete_report", {"report_id": "rep_none"}),
        ("remove_card_model", {"card_name": "Opt"}),
    ],
)
async def test_a_read_only_app_is_refused_even_proposals_that_delete_nothing(
    tmp_path: Path, idp: FakeIdP, tool: str, args: dict
) -> None:
    async with open_stack(tmp_path, idp, AUTO_PROXY) as st:
        reader, _ = await _app_token(st.h, "reader", scope="mtg.read")
        res = await call(st.h, reader, tool, args)
        assert res.get("isError") and "insufficient_scope" in json.dumps(res), res


async def test_an_unlisted_kind_of_bad_argument_still_reads_must_be(stack: Stack) -> None:
    token = await linked_user(stack)
    out = await call(stack.h, token, "get_forum", {"page": float("inf")})
    said = json.dumps(out).lower()
    assert out.get("isError") and "page must be a finite number" in said, said
    assert "input should be" not in said


@pytest.mark.parametrize("stack_options", [COMPANION])
async def test_a_reload_of_a_deck_page_reads_nothing_else_again_before_it_is_drawn(stack: Stack) -> None:
    b = await _linked(stack)
    try:
        for path in ("/decks", "/decks/42", "/decks/42"):
            assert (await b.http.get(path, headers=NAV)).status_code == 200
        before = len(stack.ark.calls)
        assert (await b.http.get("/decks/42", headers=RELOAD)).status_code == 200
        assert stack.ark.calls[before:] == []
    finally:
        await b.aclose()


async def test_a_failure_tidying_stored_sessions_never_stops_the_gateway_starting(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    tried: list[bool] = []

    def broken(_self: object) -> int:
        tried.append(True)
        raise RuntimeError("unreadable row")

    monkeypatch.setattr(decks_mod.DeckService, "reseal_legacy_links", broken)
    async with asyncio.timeout(20), open_stack(tmp_path, idp) as st:
        r = await st.h.http.get("/healthz")
        assert tried and r.status_code == 200


def test_a_topic_replaced_at_start_leaves_the_upgrade_copies_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, folder = tmp_path / "g.sqlite", tmp_path / "backups" / "before-upgrade"
    typed = "mtg-" + "MyOwnTopicIsTwentyTwoC"
    _old_database(path, 24)
    _phone(path, "u1", typed)
    _newer(monkeypatch, _add_table)
    settings = dataclasses.replace(
        make_settings(tmp_path, ntfy_url="http://ntfy.test"), backup_dir=folder.parent
    )
    Database(path, upgrade_dir=folder).close()
    (copy,) = folder.glob("*.sqlite")
    assert _read(copy, "SELECT ntfy_topic FROM notify_prefs") == [(typed,)]
    db = Database(path, upgrade_dir=folder)
    app_module.create_app(settings, db=db)
    try:
        assert db.schema_version == len(dbmod.MIGRATIONS)
        assert _read(copy, "SELECT ntfy_topic FROM notify_prefs") != [(typed,)]
    finally:
        db.close()


async def test_remove_card_model_is_hinted_as_a_proposal_since_it_removes_nothing(
    tmp_path: Path, idp: FakeIdP
) -> None:
    from .test_decks_and_proxy import sse_json

    async with open_stack(tmp_path, idp, AUTO_PROXY) as st:
        token = await mcp_token(st.h)
        r = await st.h.mcp(token, "tools/list", {}, rid=7)
        hints = {t["name"]: t.get("annotations") or {} for t in sse_json(r)["result"]["tools"]}
        got = hints["remove_card_model"]
        assert got.get("readOnlyHint") is True and "destructiveHint" not in got, got


async def test_a_proposals_text_says_its_changes_once_as_diff_lines(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "card_name": "Opt"}]
    res = await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    text = res["content"][0]["text"]
    assert "Changes:" in text and "Opt" in text, text
    assert not [ln for ln in text.splitlines() if ln.startswith(("rows:", "changes:"))], text


async def test_a_failed_completion_notice_never_loses_the_proposals_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = {"state": "applied", "review_url": "u", "proposal_id": "p1"}
    client, _ = _ctx("accept")
    told: list[str] = []

    async def gone(elicitation_id: str) -> None:
        told.append(elicitation_id)
        raise RuntimeError("the client closed the session")

    monkeypatch.setattr(client.session, "send_elicit_complete", gone)
    out = await apply_on_review_page(client, lambda: dict(state), wait_seconds=0)
    assert told and out["ok"] is True and out["state"] == "applied"


async def test_a_write_archidekt_forbids_is_not_reported_as_having_touched_the_deck(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    changes = [{"action": "add", "card_name": "Opt"}]
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes}))
    real = stack.ark.transport.handler
    refused: list[str] = []

    def forbid(req: httpx.Request) -> httpx.Response:
        if req.method == "PATCH" and "/modifyCards/" in req.url.path:
            refused.append(req.url.path)
            return httpx.Response(403, json={"detail": "no"})
        return real(req)

    monkeypatch.setattr(stack.ark.transport, "handler", forbid)
    out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    row = stack.h.db.get_proposal(p["proposal_id"], SUB)
    assert refused and out["ok"] is False and out["error"] == "forbidden", out
    assert not out.get("may_have_changed"), out
    assert row["state"] == "failed", row
    assert not row["result"].get("deck_written"), row["result"]


@pytest.mark.parametrize("failure", [httpx.ConnectError, httpx.ReadTimeout])
async def test_an_unreachable_forum_page_is_told_in_words_not_an_exception_name(
    failure: type[httpx.TransportError],
) -> None:
    def fail(req: httpx.Request) -> httpx.Response:
        raise failure("boom", request=req)

    http = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    client = ArchidektClient("https://ark.test/api", "test-agent", Pacer(0.0), http=http)
    try:
        with pytest.raises(ArchidektError) as got:
            await client.site_page_data("/forum")
        assert failure.__name__ not in str(got.value) and "Archidekt" in str(got.value)
    finally:
        await http.aclose()


def test_an_edition_column_is_named_as_unread_never_taken_for_the_set_code() -> None:
    unknown: list[str] = []
    (card,) = parse_export("Quantity,Name,Edition\n1,Sol Ring,Commander Masters\n", unknown)
    assert card.set_code == "" and unknown == ["Edition"]


def test_the_widest_header_may_still_take_the_pieces_of_a_split_hybrid_cost() -> None:
    header = ["Quantity", "Name", *(f"c{i}" for i in range(MAX_COLUMNS - 3)), "Mana cost"]
    row = ["1", "Some Hybrid Card", *([""] * (MAX_COLUMNS - 3)), "{W/U}", "{B/R}", "{G}"]
    (card,) = parse_export(",".join(header) + "\n" + ",".join(row) + "\n")
    assert card.mana_cost == "{W/U},{B/R},{G}"


def test_a_number_that_ends_the_card_text_stays_text_and_not_a_mana_cost() -> None:
    text = "Choose a number, such as 7"
    (card,) = parse_export(f'Quantity,Name,Card text,Mana cost\n1,Sol Ring,"{text}",\n')
    assert card.card_text == text and card.mana_cost == ""


@pytest.mark.parametrize("own", ["__browser__", "__admin__"])
def test_the_members_browser_and_the_administrator_are_never_noted_as_assistants(
    tmp_path: Path, own: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = Database(tmp_path / "gw.sqlite")
    told: list[str] = []
    try:
        db.upsert_user(SUB, email=None, name=None, preferred_username=None, groups=[])
        monkeypatch.setattr(db, "on_new_assistant", lambda sub, key, family: told.append(key))
        assistants.note_sign_in(db, SUB, own)
        assert assistants.assistant_key(db, own) is None and told == []
        assistants.note_sign_in(db, SUB, "app-one")
        assert len(told) == 1
    finally:
        db.close()
