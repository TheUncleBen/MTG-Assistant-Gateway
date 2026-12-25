from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from pathlib import Path

import httpx
import pytest

from mtg_gateway import collection
from mtg_gateway.app_signin import AppSignins, return_body
from mtg_gateway.approve import approval_code, stored_words_note
from mtg_gateway.db import Database, read_through

from .conftest import (
    AUTO_PROXY,
    GATEWAY,
    FakeIdP,
    Harness,
    Stack,
    make_settings,
    open_stack,
    running,
)
from .test_db_lock_wait import _hold
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_late_pages import PAGE, _linked
from .test_live_membership import live
from .test_unanswered_writes import ONE

SESSION = "__Host-mtg_session"


async def test_each_browsers_login_key_is_its_own_even_for_the_very_same_link(stack: Stack) -> None:
    keys = []
    for _ in range(2):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=stack.h.app), base_url=GATEWAY
        ) as http:
            r = await http.get("/login", params={"next": "/decks"})
            keys.append(next(v for k, v in r.cookies.items() if k.endswith("mtg_login")))
    assert keys[0] != keys[1]


async def test_a_research_call_is_counted_although_the_proxy_answers_it_itself(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with open_stack(tmp_path, idp, AUTO_PROXY) as st:
        token = await linked_user(st)
        out = await call(st.h, token, "scryfall_named", {"name": "Sol Ring"})
        assert not out.get("isError"), out
        counted = {(r["kind"], r["name"]): r["n"] for r in st.h.db.metrics_totals()}
        assert counted[("tool", "scryfall_named")] == 1


async def test_a_research_calls_numbers_reach_the_service_as_sent_for_it_to_judge(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with open_stack(tmp_path, idp, AUTO_PROXY) as st:
        token = await linked_user(st)
        await st.h.mcp(token, "tools/list")
        out = await call(st.h, token, "scryfall_named", {"name": 1996})
        assert out.get("isError") is True, out


async def test_the_research_proxy_charges_a_members_archidekt_reads_to_their_budget(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with open_stack(tmp_path, idp, AUTO_PROXY) as st:
        await linked_user(st)
        gw = st.h.app.state.gateway
        while gw.decks.budget_refusal("user-1") is None:
            pass
        out = await gw.mf_proxy.call("archidekt_deck", {"deck": "42"}, owner="user-1", internal=True)
        assert out.is_error and "Archidekt actions" in out.content[0].text, out


async def test_a_slow_pages_frame_is_drawn_in_the_members_theme_like_the_page(stack: Stack) -> None:
    b = await _linked(stack)
    release = asyncio.Event()
    ark = stack.ark

    async def held(request: httpx.Request) -> httpx.Response:
        await asyncio.wait_for(release.wait(), 10)
        return ark.handle(request)

    try:
        b.http.cookies.set("mtg_theme", "light", domain="mtg.test")
        client = stack.gw.decks.client
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(held))
        frame = await b.http.get("/notifications", headers=PAGE)
        assert "data-late=" in frame.text
        release.set()
        key = re.search(r"data-late='(/late/[A-Za-z0-9_-]+)'", frame.text).group(1)
        await b.http.get(key)
        page = await b.http.get("/notifications", headers=PAGE)
        assert "data-late=" not in page.text
        tag = re.compile(r"<html[^>]*>")
        assert "light" in tag.search(page.text).group(0)
        assert tag.search(frame.text).group(0) == tag.search(page.text).group(0)
    finally:
        release.set()
        await b.aclose()


async def test_a_reloaded_slow_page_that_met_a_lock_does_not_read_archidekt_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _linked(stack)
    release = asyncio.Event()
    ark = stack.ark
    asked: list[str] = []
    drawn: list[bool] = []
    real = collection.render

    async def held(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        await asyncio.wait_for(release.wait(), 10)
        return ark.handle(request)

    def met_a_lock_once(*args: object, **kwargs: object) -> object:
        through = read_through.get()
        if not drawn and through is not None:
            through.busy, through.committed = True, False
        drawn.append(True)
        return real(*args, **kwargs)

    try:
        client = stack.gw.decks.client
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(held))
        monkeypatch.setattr(collection, "render", met_a_lock_once)
        with monkeypatch.context() as locked:
            locked.setattr(stack.h.db, "write_free", lambda: False)
            frame = await b.http.get("/collection", headers={**PAGE, "Cache-Control": "max-age=0"})
        key = re.search(r"data-late='(/late/[A-Za-z0-9_-]+)'", frame.text).group(1)
        release.set()
        assert (await b.http.get(key)).json()["ready"] is True
        assert len(drawn) == 2, "the page was not run again after the lock"
        assert len([p for p in asked if p.startswith("/api/collection/")]) == 1, asked
    finally:
        release.set()
        await b.aclose()


@pytest.mark.parametrize("group", ["mtg-users", "someone-else"])
async def test_only_a_still_admitted_members_session_is_renewed(
    tmp_path: Path, idp: FakeIdP, group: str
) -> None:
    async with running(Harness(live(tmp_path), idp)) as h:
        b = Browser(h)
        await b.login()
        soon = int(time.time()) + 60
        with h.db.tx() as c:
            c.execute("UPDATE browser_sessions SET expires_at = ?", (soon,))
        idp.set_groups("user-1", [group])
        r = await b.http.get("/account")
        renewed = [
            v for v in r.headers.get_list("set-cookie") if v.startswith(SESSION) and "Max-Age=0" not in v
        ]
        assert bool(renewed) is (group == "mtg-users"), r.headers.get_list("set-cookie")
        await b.aclose()


def _free_outside(db: Database) -> bool:
    own = sqlite3.connect(db.path, timeout=0.1, isolation_level=None)
    try:
        own.execute("BEGIN IMMEDIATE")
        own.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        own.close()


async def test_the_membership_check_of_a_write_waits_for_the_lock_too(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(Harness(live(tmp_path), idp)) as h:
        b = Browser(h)
        await b.login()
        csrf = await b.csrf("/logout")
        checker = h.app.state.gateway.membership
        real = checker.check
        free: list[bool] = []

        async def seen(*args: object, **kwargs: object) -> object:
            free.append(await asyncio.to_thread(_free_outside, h.db))
            return await real(*args, **kwargs)

        monkeypatch.setattr(checker, "check", seen)
        holder = _hold(str(h.settings.db_path), 1.5)
        try:
            await b.http.post("/theme", data={"csrf": csrf, "theme": "dark"})
        finally:
            holder.wait(timeout=30)
        assert free and all(free), free
        await b.aclose()


async def test_an_assistants_proposal_does_not_start_while_the_lock_is_held(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = stack.h
    token = await linked_user(stack)
    real = stack.gw.decks.propose_linked
    free: list[bool] = []

    async def seen(*args: object, **kwargs: object) -> object:
        free.append(await asyncio.to_thread(_free_outside, h.db))
        return await real(*args, **kwargs)

    monkeypatch.setattr(stack.gw.decks, "propose_linked", seen)
    holder = _hold(str(h.settings.db_path), 1.5)
    try:
        out = structured(await call(h, token, "propose_deck_changes", {"deck_id": "42", "changes": ONE}))
    finally:
        holder.wait(timeout=30)
    assert out["ok"], out
    assert free and all(free), free


async def test_a_request_refused_by_an_outer_layer_is_still_timed_and_logged(
    tmp_path: Path, idp: FakeIdP, caplog: pytest.LogCaptureFixture
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        with caplog.at_level(logging.INFO):
            r = await h.http.post("/token", content=b"x" * 20_000)
        assert r.status_code == 413
        assert "total;dur=" in r.headers["server-timing"]
        assert any("/token" in m and "413" in m for m in caplog.messages), caplog.messages


def test_waiting_sign_in_codes_and_legs_are_never_held_as_the_secret_itself() -> None:
    waiting = AppSignins()
    code = waiting.issue("user-1", "challenge", "/")
    leg = waiting.start_leg("challenge", "/", None, False)
    held = repr(vars(waiting))
    assert "user-1" in held and "challenge" in held
    assert code not in held and leg not in held


def test_what_the_return_page_lets_the_browser_remember_is_not_the_code() -> None:
    code = "Zq7" * 14 + "Z"
    page = return_body(code, "org.example.app", auto=True)
    once = re.search(r"data-once='([^']+)'", page).group(1)
    other = re.search(r"data-once='([^']+)'", return_body(code[::-1], "org.example.app", auto=True))
    assert once not in code and code not in once
    assert once != other.group(1)


@pytest.mark.parametrize(("state", "noted"), [("pending", True), ("rejected", False), ("expired", False)])
def test_no_formatting_note_for_a_proposal_that_will_save_nothing(state: str, noted: bool) -> None:
    text = json.dumps({"ops": [{"insert": "Primer", "attributes": {"bold": True}}, {"insert": "\n"}]})
    p = {"state": state, "kind": "details", "changes": {"description": text}}
    assert bool(stored_words_note(p)) is noted


def test_an_approval_code_minted_for_one_app_is_not_the_code_for_another() -> None:
    def code(client: str) -> str:
        return approval_code(
            "secret", proposal_id="p1", sub="user-1", client_id=client, created_at=1_700_000_000
        )

    assert code("app-a") != code("app-b")
    assert code("app-a") == code("app-a")
