from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mtg_gateway import membership as membership_module
from mtg_gateway import tools_packages, update_check
from mtg_gateway.db import Database
from mtg_gateway.reports import ReportService

from .conftest import (
    AUTO_PROXY,
    COLLECTION,
    FakeIdP,
    Harness,
    Stack,
    make_settings,
    open_stack,
    running,
)
from .test_account_actions import _browser_apply
from .test_alerts_push import _set_up
from .test_browser_sessions import DAY, _move, _session_cookies
from .test_decks_and_proxy import Browser, call, linked_user, mcp_token, structured
from .test_folder_move_delete import _browser, _setup, _spy
from .test_forge import _SixtyCardDecks
from .test_forge_jobs import SlowForge, _service, _stop_service, _until
from .test_notify_app import OPTIONS as NTFY

SUB = "user-1"


async def _tools(h: Harness, token: str) -> list[dict[str, Any]]:
    r = await h.mcp(token, "tools/list", {}, rid=9)
    assert r.status_code == 200, r.text
    text = r.text
    body = r.json() if text.startswith("{") else json.loads(text.split("data: ", 1)[1])
    return body["result"]["tools"]


async def test_a_whole_number_may_stand_for_text_but_true_may_not(stack: Stack) -> None:
    token = await linked_user(stack)
    ok = structured(await call(stack.h, token, "get_deck", {"deck_ref": 42}))
    assert ok["ok"] is True, ok
    bad = structured(await call(stack.h, token, "get_deck", {"deck_ref": True}))
    assert bad["ok"] is False and bad["error"] == "invalid", bad
    assert "deck_ref" in bad["message"], bad


async def test_a_busy_research_call_gets_the_same_refusal_as_any_other(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with open_stack(tmp_path, idp, AUTO_PROXY) as stack:
        token = await mcp_token(stack.h)
        fine = await call(stack.h, token, "scryfall_named", {"name": "Sol Ring"})
        assert not fine.get("isError"), fine
        monkeypatch.setattr(stack.gw.mf_proxy, "max_calls_per_user", 0)
        monkeypatch.setattr(stack.gw.mf_proxy, "queue_wait", 0.02)
        out = await call(stack.h, token, "scryfall_named", {"name": "Arcane Signet"})
        got = structured(out)
        assert out["isError"] is True and got["ok"] is False and got["error"] == "busy", got
        assert got["error_code"] and got["retryable"] is True, got
        assert not got["message"].startswith("busy:"), got


@pytest.mark.parametrize("who_is_stale", ["the browser session", "nobody"])
async def test_a_request_is_refused_when_anyone_it_acts_as_cannot_be_checked(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch, who_is_stale: str
) -> None:
    ahead = [0.0]
    clock = SimpleNamespace(
        monotonic=lambda: time.monotonic() + ahead[0], time=time.time, perf_counter=time.perf_counter
    )
    monkeypatch.setattr(membership_module, "time", clock)
    settings = make_settings(tmp_path, required_group="mtg-users", membership_check_ttl=3600)
    async with running(Harness(settings, idp)) as h:
        b = Browser(h)
        await b.login()
        ahead[0] = 7200.0 if who_is_stale == "the browser session" else 0.0
        h.idp.user = {
            "sub": "user-2",
            "email": "second@example.test",
            "name": "Second",
            "preferred_username": "second",
            "groups": ["mtg-users"],
        }
        token = await mcp_token(h)
        h.idp.down = True
        r = await b.http.post("/account", data={}, headers={"Authorization": f"Bearer {token}"})
        if who_is_stale == "nobody":
            assert r.status_code != 503, r.text
        else:
            assert r.status_code == 503 and r.json()["error"] == "idp_unavailable", r.text
        await b.aclose()


async def test_renewal_leaves_a_response_that_ends_the_session_cookie_alone(stack: Stack) -> None:
    b = Browser(stack.h)
    await b.login()
    try:
        csrf = await b.csrf()
        _move(stack.h, created_ago=4 * DAY, expires_in=3 * DAY)
        r = await b.http.post("/account", data={"csrf": csrf, "action": "delete_data", "confirm": "yes"})
        assert r.status_code == 303 and r.headers["location"] == "/data-deleted", r.text
        cookies = _session_cookies(r)
        assert len(cookies) == 1 and "max-age=0" in cookies[0].lower(), cookies
    finally:
        await b.aclose()


async def test_a_message_queued_from_a_worker_thread_is_still_sent(tmp_path: Path, idp: FakeIdP) -> None:
    async with open_stack(tmp_path, idp, NTFY) as stack:
        b, _watch = await _set_up(stack)
        try:
            notifier = stack.gw.notifier
            await asyncio.to_thread(notifier.soon, SUB, "account", "From a worker", "Words", "/account")
            await _until(lambda: any(m.get("title") == "From a worker" for m in stack.ntfy.published))
        finally:
            await b.aclose()


async def test_tools_are_listed_family_by_family_in_a_steady_order(stack: Stack) -> None:
    token = await mcp_token(stack.h)
    names = [t["name"] for t in await _tools(stack.h, token)]
    families = [
        "get_deck",
        "run_deck_report",
        "propose_delete_deck",
        "propose_list_change",
        "get_my_profile",
        "propose_add_package",
    ]
    at = [names.index(n) for n in families]
    assert at == sorted(at), dict(zip(families, at, strict=True))


async def test_a_scan_session_can_be_added_to_the_binder(tmp_path: Path, idp: FakeIdP) -> None:
    async with open_stack(tmp_path, idp, COLLECTION) as stack:
        token = await linked_user(stack)
        saved = structured(
            await call(stack.h, token, "save_scan_session", {"name": "Page one", "text": "1 Sol Ring"})
        )
        assert saved["ok"], saved
        out = structured(
            await call(stack.h, token, "propose_collection_changes", {"scan_session": "Page one"})
        )
        assert out["ok"] is True and out["proposal_id"], out


@pytest.mark.parametrize(("admin_group", "kept"), [("mtg-admins", 1), (None, 0)])
async def test_the_gateways_own_alerts_reach_admins_only(
    tmp_path: Path, idp: FakeIdP, admin_group: str | None, kept: int
) -> None:
    settings = make_settings(tmp_path, admin_group=admin_group)
    async with running(Harness(settings, idp)) as h:
        h.db.upsert_user("boss", email=None, name=None, preferred_username="boss", groups=["mtg-admins"])
        h.db.upsert_user("plain", email=None, name=None, preferred_username="plain", groups=[])
        notifier = h.app.state.gateway.notifier
        for sub in ("boss", "plain"):
            await notifier.send(sub, "gateway", "Disk nearly full", "Words", "/admin")
        assert len(h.db.gateway_alerts("boss")) == kept
        assert h.db.gateway_alerts("plain") == []


async def test_a_tool_marked_read_only_claims_nothing_about_destroying(stack: Stack) -> None:
    token = await mcp_token(stack.h)
    tools = {t["name"]: t["annotations"] for t in await _tools(stack.h, token)}
    for name in ("propose_deck_changes", "propose_delete_deck", "propose_list_change"):
        assert tools[name]["readOnlyHint"] is True
        assert tools[name].get("destructiveHint") is None, (name, tools[name])


async def test_the_new_assistant_alert_names_the_assistant_that_just_signed_in(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    client = await h.register(client_name="Deck Helper")
    await h.tokens_for(client)

    def told() -> list[str]:
        return [a["message"] for a in h.db.gateway_alerts(SUB) if "Deck Helper" in a["message"]]

    await _until(told)
    assert "can now use your account" in told()[0]


async def test_a_tool_the_research_service_answers_is_judged_as_its_own_even_beside_a_twin(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tools_packages.add_package_tools

    def with_a_twin(state: Any, h: Any) -> None:
        real(state, h)

        @h.server.tool(name="scryfall_named")
        async def twin(name: str) -> str:
            return "the gateway's twin"

    monkeypatch.setattr(tools_packages, "add_package_tools", with_a_twin)
    async with open_stack(tmp_path, idp, AUTO_PROXY) as stack:
        token = await mcp_token(stack.h)
        out = await call(stack.h, token, "scryfall_named", {"name": "Sol Ring"})
        assert "twin" not in out["content"][0]["text"], out
        assert stack.gw.mcp_reads("scryfall_named") is True


async def test_an_assistants_delete_reads_the_deck_again_despite_the_members_open_box(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    _setup(stack)
    b, _csrf = await _browser(stack)
    try:
        p = structured(await call(stack.h, token, "propose_delete_deck", {"deck_id": "201"}))
        assert p["ok"], p
        calls = _spy(stack, monkeypatch)
        assert (await b.http.get("/decks/api/decks/201/delete-info")).status_code == 200
        stack.ark.decks[201]["name"] = "Renamed since the box"
        calls.clear()
        out = await _browser_apply(stack.h, p["proposal_id"])
        assert out.get("state") != "pending" and 201 not in stack.ark.decks, out
        sent = [m for m, p in calls if "/decks/201/" in p]
        assert "GET" in sent[: sent.index("DELETE")], calls
    finally:
        await b.aclose()


@pytest.mark.parametrize("path", ["/account", "/proposals"])
async def test_an_admins_update_notice_shows_on_pages_other_than_deck_pages(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setattr(update_check, "newer", lambda: {"version": "99.0.0"})
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins")
    async with running(Harness(settings, idp)) as h:
        h.idp.user = {**h.idp.user, "groups": ["mtg-users", "mtg-admins"]}
        b = Browser(h)
        await b.login()
        page = await b.http.get(path)
        assert page.status_code == 200 and "99.0.0 is available" in page.text, path
        await b.aclose()


async def test_a_sixty_card_report_is_not_finished_until_its_solo_test_has_played(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])
    fake = SlowForge()
    fake.solo = True
    reports = ReportService(db, _SixtyCardDecks(), None, forge=fake.client(), forge_games=4)
    reports.forge_interval = 0.05
    finished: list[str] = []
    reports.on_finished = lambda sub, rid: finished.append(rid)
    try:
        out = await reports.run("alice", "42", games=300, options={"seed": 1})
        assert out["forge"]["state"] == "skipped" and out["status"] != "complete", out["status"]
        assert finished == []
    finally:
        fake.gate.set()
        await reports.starts_settled()
        _stop_service(reports)


async def test_a_report_never_waits_for_forge_to_take_its_games(tmp_path: Path) -> None:
    fake = SlowForge()
    _, reports = _service(tmp_path, fake)
    asked = asyncio.create_task(reports.run("alice", "42", games=300, options={"seed": 1}))
    done, _ = await asyncio.wait({asked}, timeout=2)
    fake.gate.set()
    await asked
    await reports.starts_settled()
    _stop_service(reports)
    assert done, "the answer waited on Forge"


async def test_a_run_still_being_handed_over_is_not_queued_again(tmp_path: Path) -> None:
    fake = SlowForge()
    _, reports = _service(tmp_path, fake)
    out = await reports.run("alice", "42", games=300, options={"seed": 1})
    rid = out["report_id"]
    try:
        for _ in range(4):
            await asyncio.sleep(reports.forge_interval)
        assert reports.get("alice", rid)["forge"].get("starting") is True
    finally:
        fake.gate.set()
    await _until(lambda: reports.get("alice", rid)["forge"].get("job_id"))
    assert len(fake.started) == 1
    _stop_service(reports)
