from __future__ import annotations

import asyncio
import difflib
import json
import logging
import re
import sqlite3
import time
import zoneinfo
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from mtg_gateway import forge as forge_module
from mtg_gateway import formatting, localday, mf_proxy
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.db import Database
from mtg_gateway.export_formats import to_edhplay
from mtg_gateway.forge import ForgeClient
from mtg_gateway.home import Unread, recent_decks
from mtg_gateway.membership import Membership
from mtg_gateway.mf_proxy import MysticForgeProxy, rewrite_text
from mtg_gateway.reports import ReportService

from .conftest import FakeIdP, Harness, Stack, running
from .fake_archidekt import FakeArchidekt
from .test_browse_collection import linked
from .test_decks_and_proxy import Browser, mcp_token
from .test_forge import FakeForge, _Decks, _ran
from .test_late_pages import PAGE, _slow
from .test_live_membership import live, whoami

SUB = "user-1"


def test_a_list_with_only_a_sideboard_has_no_blank_line_before_its_heading() -> None:
    ark = FakeArchidekt()
    ark.add_side_row(42, "Sol Ring", quantity=1, category="Sideboard")
    deck = parse_deck(ark.decks[42])
    deck.cards = [c for c in deck.cards if not deck.in_deck(c)]
    assert to_edhplay(deck).text.startswith("Sideboard\n1 Sol Ring")


def test_a_companion_named_only_by_its_category_still_asks_the_member_to_set_it() -> None:
    ark = FakeArchidekt()
    assert not to_edhplay(parse_deck(ark.decks[42])).companion
    ark.add_side_row(42, "Yavimaya Elder", quantity=1, category="Companion")
    deck = parse_deck(ark.decks[42])
    assert not any(c.companion for c in deck.cards)
    out = to_edhplay(deck)
    assert out.companion and "Sideboard\n1 Yavimaya Elder" in out.text


async def test_a_long_commander_game_silent_for_two_hours_is_not_given_up() -> None:
    def silent(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no answer", request=request)

    client = ForgeClient("http://forge.test:8000", transport=httpx.MockTransport(silent))
    section = {"state": "running", "job_id": "job-1", "started_at": time.time() - 2 * 3600}
    assert (await forge_module.refresh(client, section))["state"] == "running"


@pytest.mark.parametrize("other_free", [None, 0])
async def test_an_idle_forge_image_that_reports_only_busy_counts_as_one_free_place(
    other_free: int | None,
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        health: dict[str, Any] = {"status": "ok", "busy": False, "queued": 0}
        if request.url.host == "10.0.9.1":
            health["busy"] = True
            if other_free is not None:
                health["free_places"] = other_free
        return httpx.Response(200, json=health)

    client = ForgeClient("http://forge.test:8000", transport=httpx.MockTransport(answer))
    urls = ["http://10.0.9.1:8000", "http://10.0.9.2:8000"]
    _picked, url, _copies = await client.pick(urls)
    assert url == urls[1]


async def test_a_member_is_told_forge_is_too_old_and_the_operators_advice_is_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user("alice", email=None, name=None, preferred_username=None, groups=[])
    reports = ReportService(db, _Decks(), None, forge=FakeForge().client(), forge_games=4)
    try:
        with caplog.at_level(logging.WARNING):
            out = await _ran(reports, "alice", "42", games=300, options={"seed": 3})
        said = out["forge_solo"]["error"].lower()
        assert "too old" in said
        for operator_word in ("redeploy", "rebuild", "restart", "stack", "image"):
            assert operator_word not in said
        assert "redeploy" in caplog.text
    finally:
        if reports._forge_task is not None:
            reports._forge_task.cancel()


def test_a_rewritten_20000_character_description_is_compared_by_lines_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pairs: list[int] = []

    class Counted(difflib.SequenceMatcher):
        def __init__(self, isjunk: Any = None, a: Any = "", b: Any = "", autojunk: bool = True) -> None:
            pairs.append(len(a) * len(b))
            assert pairs[-1] <= 1_000_000, pairs[-1]
            super().__init__(isjunk, a, b, autojunk)

    monkeypatch.setattr(formatting.difflib, "SequenceMatcher", Counted)
    old = "".join(f"line {i} has a few plain words\n" for i in range(700))
    assert len(old) > 20_000
    bold = {"insert": "title", "attributes": {"bold": True}}
    doc = json.dumps({"ops": [bold, {"insert": "\n" + old}]})
    old = "title\n" + old
    new = old.replace("plain", "other").replace("few", "lot of")
    merged = formatting.keep_formatting(doc, new)
    assert merged is not None and formatting.rich_text(merged[0]) == new
    assert pairs


async def test_consent_says_the_approval_mode_may_apply_changes_without_asking(gw: Harness) -> None:
    client = await gw.register()
    start, _ = await gw.start_login(client)
    page = await gw.http.get(start.headers["location"])
    assert page.status_code == 200
    assert "approval mode" in page.text and "without asking" in page.text


async def test_a_broken_databases_detail_goes_to_the_log_not_the_health_answer(
    gw: Harness, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(sub: str) -> None:
        raise sqlite3.DatabaseError("database disk image is malformed at page 77")

    monkeypatch.setattr(gw.db, "get_user", broken)
    with caplog.at_level(logging.ERROR):
        r = await gw.http.get("/healthz")
    assert r.status_code == 503
    assert "malformed" not in r.text and "page 77" not in r.text
    assert "page 77" in caplog.text


async def test_the_home_pages_deck_list_gives_up_on_a_silent_archidekt_within_ten_seconds(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def silent(sub: str, **kw: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(stack.gw.decks, "list_decks_quick", silent)
    task = asyncio.ensure_future(recent_decks(stack.gw, SUB, wait=None))
    await asyncio.sleep(0.01)
    assert not task.done()
    real = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + 10)
    try:
        await asyncio.sleep(0.05)
        assert task.done()
        assert isinstance(task.result(), Unread)
    finally:
        task.cancel()


async def test_an_unexpected_error_listing_decks_leaves_the_home_page_up(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    b = await linked(stack)
    asked: list[str] = []

    async def surprise(sub: str, **kw: Any) -> None:
        asked.append(sub)
        raise RuntimeError("surprise")

    try:
        monkeypatch.setattr(stack.gw.decks, "list_decks_quick", surprise)
        with caplog.at_level(logging.ERROR):
            r = await b.http.get("/", headers=PAGE)
        assert asked and r.status_code == 200 and "class='topbar'" in r.text
        assert "listing decks failed" in caplog.text
    finally:
        await b.aclose()


async def test_a_late_page_that_failed_still_reports_ready_so_its_address_is_loaded(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = Browser(stack.h, follow_late=False)
    await b.login("/")
    r = await b.link("alice", "pw-alice")
    assert r.status_code == 303, r.text

    def surprise(*args: Any, **kw: Any) -> None:
        raise RuntimeError("surprise")

    try:
        _slow(stack, 1.2)
        monkeypatch.setattr(stack.h.db, "gateway_alerts", surprise)
        frame = await b.http.get("/notifications", headers=PAGE)
        key = re.search(r"data-late='(/late/[A-Za-z0-9_-]+)'", frame.text).group(1)
        wait = await b.http.get(key)
        assert wait.status_code == 200 and wait.json() == {"ready": True}
    finally:
        await b.aclose()


async def test_the_lists_page_lets_the_browser_preview_a_chosen_picture_from_a_blob_address(
    stack: Stack,
) -> None:
    b = await linked(stack)
    try:
        r = await b.http.get("/lists/custom")
        assert r.status_code == 200
        csp = r.headers["content-security-policy"]
        images = next(d for d in csp.split(";") if d.strip().startswith("img-src"))
        assert "blob:" in images.split()
    finally:
        await b.aclose()


def test_a_member_at_utc_plus_14_gets_their_own_day() -> None:
    noon_utc = 1_794_312_000
    assert localday.day_of(noon_utc) == "2026-11-10"
    token = localday.set_offset(localday.offset_from_cookie("840"))
    try:
        assert localday.day_of(noon_utc) == "2026-11-11"
    finally:
        localday.reset_offset(token)


def test_every_real_zone_name_is_accepted_up_to_the_longest() -> None:
    longest = max(zoneinfo.available_timezones(), key=len)
    assert len(longest) >= 30
    for name in ("America/Argentina/Buenos_Aires", longest):
        assert localday.zone_from_cookie(name) == name


async def test_checking_a_disabled_member_refuses_them_without_dropping_their_link_or_groups(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(live(tmp_path), idp)) as h:
        await mcp_token(h)
        h.db.save_link(SUB, username="alice", user_id="1", secret_enc="sealed")
        h.db.set_user_disabled(SUB, True)
        assert await h.app.state.gateway.membership.check(SUB) is Membership.REVOKED
        assert h.db.get_link(SUB)["secret_enc"] == "sealed"
        assert h.db.get_user(SUB)["groups"] == ["mtg-users"]


async def test_a_member_revoked_on_a_wrong_identity_loses_the_required_group_from_the_stored_ones(
    tmp_path: Path, idp: FakeIdP
) -> None:
    idp.user = {**idp.user, "groups": ["mtg-users", "mtg-admins", "book-club"]}
    async with running(Harness(live(tmp_path, admin_group="mtg-admins"), idp)) as h:
        token = await mcp_token(h)
        assert set(h.db.get_user(SUB)["groups"]) == {"mtg-users", "mtg-admins", "book-club"}
        idp.directory["someone-else"] = {**idp.user, "sub": "someone-else"}
        idp.access_tokens = {t: "someone-else" for t in idp.access_tokens}
        assert (await whoami(h, token)).status_code != 200
        assert h.db.get_user(SUB)["groups"] == ["book-club"]


def test_a_solo_game_result_never_claims_a_card_underperforms() -> None:
    said = rewrite_text("Cut candidates (only this group supports 'the sim agrees this card underperforms'):")
    assert said == "Cut candidates:"


def test_a_longer_phrase_naming_hidden_tools_is_rewritten_before_the_bare_names() -> None:
    said = rewrite_text("See goldfish_run/goldfish_ab for that.")
    assert said == "See run_deck_report / compare_decks for that."


async def test_a_healthy_research_service_is_probed_at_most_every_half_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probes: list[int] = []
    server = MCPServer("fake")

    def connect() -> Client:
        probes.append(1)
        return Client(server)

    proxy = MysticForgeProxy("http://mf.test/mcp", client_factory=connect)
    now = [1_800_000_000.0]
    monkeypatch.setattr(mf_proxy.time, "time", lambda: now[0])
    for later in (0.0, 2.0, 29.0):
        now[0] = 1_800_000_000.0 + later
        assert await proxy.healthy()
    assert len(probes) == 1


@pytest.mark.parametrize("opening", ["<!DOCTYPE html>", "<html lang='en'>", "<HTML>"])
async def test_an_upstream_error_page_is_not_pasted_into_a_research_answer(opening: str) -> None:
    server = MCPServer("fake")

    @server.tool()
    def precon_search(query: str) -> str:
        page = f"{opening}<head><title>Bad gateway</title></head></html>"
        raise ToolError(f"MTGJSON API error (404): {page}")

    proxy = MysticForgeProxy("http://mf.test/mcp", client_factory=lambda: Client(server))
    out = await proxy.call("precon_search", {"query": "elves"})
    said = out.content[0].text
    assert out.is_error and "MTGJSON API error (404): " in said
    assert "<" not in said and "Bad gateway" not in said
