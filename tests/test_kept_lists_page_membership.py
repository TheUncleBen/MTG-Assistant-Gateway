from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import anyio
import httpx
import mcp_types as types
import pytest
from mcp import Client
from starlette.responses import PlainTextResponse

from mtg_gateway import latepage, lists_page, membership, mf_proxy, modes, theme
from mtg_gateway.db import Database, DatabaseBusy, ReadThrough, read_through
from mtg_gateway.membership import Membership, MembershipChecker
from mtg_gateway.oidc import IdPTokens, IdPUnavailable, OIDCClient

from .conftest import FakeIdP, Harness, Stack, make_settings, running
from .fake_mystic_forge import fake_mystic_forge
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import Browser, mcp_token
from .test_late_pages import PAGE, _linked, _slow
from .test_lists_page import WHO, _member, _post, _seed
from .test_live_membership import whoami

ROOT = Path(__file__).parents[1]


@pytest.fixture
async def lists(stack: Stack):
    _seed(stack.ark)
    b = await _member(stack)
    try:
        yield b
    finally:
        await b.aclose()


async def test_an_ended_session_drops_every_page_kept_for_it(stack: Stack) -> None:
    b = await _linked(stack)
    try:
        _slow(stack, 1.2)
        r = await b.http.get("/notifications", headers=PAGE)
        key = re.search(r"data-late='(/late/[A-Za-z0-9_-]+)'", r.text).group(1)
        assert (await b.http.get(key)).json()["ready"] is True
        store = stack.h.app.state.gateway.late_pages
        assert store.by_key
        stack.h.db.delete_browser_sessions_for("user-1", "elsewhere")
        assert (await b.http.get("/notifications", headers=PAGE)).status_code in (302, 303)
        assert store.by_key == {}
    finally:
        await b.aclose()


@contextlib.asynccontextmanager
async def late_pages(stack: Stack, app: Any) -> AsyncIterator[tuple[Browser, httpx.AsyncClient]]:
    b = await _linked(stack)
    late = latepage.LatePageMiddleware(app, stack.gw, after=0.01)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=late),
            base_url=str(b.http.base_url),
            cookies=b.http.cookies,
            headers=PAGE,
        ) as http:
            yield b, http
    finally:
        await b.aclose()


async def finish_late_page(b: Browser, frame: httpx.Response, go: asyncio.Event) -> None:
    key = re.search(r"data-late='(/late/[A-Za-z0-9_-]+)'", frame.text).group(1)
    go.set()
    assert (await b.http.get(key)).json()["ready"] is True


@pytest.mark.parametrize("wrote_part", [True, False])
async def test_a_late_page_partly_written_is_never_run_again_and_answers_busy(
    stack: Stack, wrote_part: bool
) -> None:
    runs: list[int] = []
    go = asyncio.Event()

    async def app(scope: Any, receive: Any, send: Any) -> None:
        runs.append(1)
        if len(runs) == 1:
            await go.wait()
            if wrote_part:
                stack.gw.db.upsert_user("half", email=None, name=None, preferred_username=None, groups=[])
            raise DatabaseBusy
        await PlainTextResponse("ran again")(scope, receive, send)

    async with late_pages(stack, app) as (b, http):
        token = read_through.set(ReadThrough(stack.gw.db, time.monotonic() + 5))
        try:
            frame = await http.get("/notifications")
        finally:
            read_through.reset(token)
        await finish_late_page(b, frame, go)
        page = await http.get("/notifications")
    assert (page.status_code, len(runs)) == ((503, 1) if wrote_part else (200, 2)), page.text


def test_only_the_member_who_made_a_list_change_can_use_its_undo() -> None:
    token = lists_page.keep_undo("user-1", "tags", {"op": "delete", "name": "Cut"}, "Cut")
    assert lists_page.take_undo("user-2", "tags", token) is None
    token = lists_page.keep_undo("user-1", "tags", {"op": "delete", "name": "Cut"}, "Cut")
    assert lists_page.take_undo("user-1", "tags", token) is not None


@pytest.mark.parametrize("printing", [{"set_code": "cst"}, {"finish": "Foil"}])
def test_a_pins_printing_change_offers_no_undo_as_archidekt_has_no_way_back(printing: dict) -> None:
    before = {"quantity": 1, "notes": "old"}
    change = {"op": "edit", "pin_id": 31, "quantity": 2, **printing}
    assert lists_page.reverse_of("pins", change, before) is None


@pytest.mark.parametrize("cost", ["{X}{G}", "{Y}{G}", "{Z}{G}", "{X}{X}{G}"])
def test_x_y_and_z_count_as_no_mana_as_archidekt_counts_them(cost: str) -> None:
    assert lists_page.cmc_of(cost) == 1


def test_with_watchlists_off_a_list_page_keeps_a_trail_back_to_lists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", False)
    head = lists_page.top_html(lists_page.BY_SLUG["templates"])
    trail = re.search(r"<nav class='crumbs[^']*'.*?</nav>", head, re.S)
    assert trail and f"href='{lists_page.HUB}'" in trail.group(0)


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_a_template_added_to_a_deck_keeps_no_archidekt_backup_copy(
    lists: Browser, stack: Stack
) -> None:
    stack.ark.account.templates[WHO].append(
        {"id": 14, "name": "Legends", "includedInDeck": True, "includedInPrice": True, "isPremier": True}
    )
    decks = set(stack.ark.decks)
    r = await _post(lists, "templates", action="add_to_deck", was_name="Legends", deck="42")
    assert r.status_code == 303 and r.headers["location"].startswith("/proposals/"), r.text
    pid = r.headers["location"].rsplit("/", 1)[1]
    out = await stack.h.app.state.gateway.decks.apply("user-1", pid, via="browser")
    assert out["state"] == "applied", out
    assert set(stack.ark.decks) == decks


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_a_custom_card_change_that_needs_a_second_look_waits_on_the_review_page(
    lists: Browser, stack: Stack
) -> None:
    r = await _post(
        lists,
        "custom",
        action="add_to_deck",
        custom_id="41",
        was_name="Grizzled Mentor",
        deck="42",
        category="Commander",
    )
    assert r.status_code == 303 and r.headers["location"].startswith("/proposals/"), r.text
    assert not stack.ark.decks[42].get("customCards")


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_an_apply_still_running_on_archidekt_sends_the_member_to_the_review_page(
    lists: Browser, stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def still_going(*args: Any, **kw: Any) -> dict:
        return {"state": "applying"}

    monkeypatch.setattr(stack.h.app.state.gateway.decks, "apply", still_going)
    r = await _post(
        lists, "custom", action="add_to_deck", custom_id="41", was_name="Grizzled Mentor", deck="42"
    )
    assert r.status_code == 303 and r.headers["location"].startswith("/proposals/"), r.text


@pytest.mark.parametrize("stack_options", [SHIPPED])
async def test_setting_a_pin_below_one_copy_asks_before_removing_it(lists: Browser, stack: Stack) -> None:
    r = await _post(lists, "pins", action="edit", pin_id="31", quantity="0")
    assert r.status_code == 303 and "remove=31" in r.headers["location"], r.text
    assert [p["id"] for p in stack.ark.account.pins[WHO]] == [31]


def _checker(tmp_path: Path, db: Any = None, oidc: Any = None) -> MembershipChecker:
    return MembershipChecker(make_settings(tmp_path, membership_check_ttl=60), db, oidc)


def _signed_in(tmp_path: Path, holders: tuple[str, ...], oidc: Any) -> MembershipChecker:
    db = Database(tmp_path / "members.sqlite")
    db.upsert_user("u", email=None, name=None, preferred_username=None, groups=[])
    settings = make_settings(tmp_path, membership_check_ttl=60)
    before = MembershipChecker(settings, db, None)
    for holder in holders:
        before.store(holder, "u", IdPTokens(f"access-{holder}", 0, "refresh"))
    return MembershipChecker(settings, db, oidc)


async def test_a_full_list_of_unreachable_sessions_drops_only_the_oldest_so_recent_ones_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(membership, "MAX_CACHED", 3)

    async def userinfo(access: str) -> None:
        raise IdPUnavailable("down")

    checker = _signed_in(tmp_path, ("h1", "h2", "h3", "h4"), SimpleNamespace(userinfo=userinfo))
    for holder in ("h1", "h2", "h3", "h4"):
        assert await checker.check("u", holder) is Membership.UNAVAILABLE
    for holder in ("h2", "h3", "h4"):
        assert await checker.check("u", holder, page=True) is Membership.UNAVAILABLE, holder
    assert await checker.check("u", "h1", page=True) is Membership.ALLOWED
    await checker.aclose()


async def test_trimming_the_locks_never_drops_one_that_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(membership, "MAX_CACHED", 1)
    release = asyncio.Event()
    asked: list[str] = []

    async def userinfo(access: str) -> None:
        asked.append(access)
        if access == "access-busy":
            await release.wait()
        raise IdPUnavailable("down")

    checker = _signed_in(tmp_path, ("busy", "other"), SimpleNamespace(userinfo=userinfo))
    first = asyncio.create_task(checker.check("u", "busy"))
    await asyncio.sleep(0.01)
    await checker.check("u", "other")
    second = asyncio.create_task(checker.check("u", "busy"))
    await asyncio.sleep(0.01)
    assert asked == ["access-busy", "access-other"]
    release.set()
    await asyncio.gather(first, second)
    await checker.aclose()


async def test_a_member_whose_provider_stops_sending_groups_loses_the_ones_on_file(
    tmp_path: Path, idp: FakeIdP
) -> None:
    idp.user["groups"] = ["mtg-admins"]
    settings = make_settings(tmp_path, required_group=None, membership_check_ttl=0)
    async with running(Harness(settings, idp)) as h:
        token = await mcp_token(h)
        assert (await whoami(h, token)).status_code == 200
        assert h.db.get_user("user-1")["groups"] == ["mtg-admins"]
        idp.userinfo_omit = {"groups"}
        assert (await whoami(h, token)).status_code == 200
        assert h.db.get_user("user-1")["groups"] == []


async def test_a_token_renewal_waits_while_a_check_holds_the_same_session(tmp_path: Path) -> None:
    looked: list[str] = []
    checker = _checker(tmp_path, db=SimpleNamespace(get_user=looked.append, get_idp_grant=lambda h: None))
    check = checker._locks.setdefault("h", asyncio.Lock())
    async with check:
        renewal = asyncio.create_task(checker._renew_later("u", "h", 0.0))
        await asyncio.sleep(0.02)
        assert looked == []
    await renewal
    assert looked == ["u"]


async def test_shutdown_lets_a_refresh_under_way_finish_so_the_rotated_token_is_kept(
    tmp_path: Path,
) -> None:
    asked = asyncio.Event()
    kept: list[str] = []

    async def refresh(token: str) -> IdPTokens:
        asked.set()
        await asyncio.sleep(0.05)
        return IdPTokens("new-access", 0, "new-refresh")

    checker = _checker(tmp_path, oidc=SimpleNamespace(refresh=refresh))
    grant = {"sub": "u", "refresh_enc": checker._seal("old-refresh"), "updated_at": 0}
    checker.db = SimpleNamespace(
        get_user=lambda sub: {},
        get_idp_grant=lambda holder: grant,
        replace_idp_grant=lambda holder, **kw: kept.append(checker._open(kw["refresh_enc"])),
    )
    checker._start_renewal("u", "h", 0.0, keep_alive=True)
    await asyncio.wait_for(asked.wait(), 2)
    await checker.aclose()
    assert kept == ["new-refresh"]


async def test_a_provider_that_does_not_rotate_keeps_the_members_refresh_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "a2"}))
    )
    oidc = OIDCClient("https://idp.test", "id", "secret", "https://mtg.test/cb", "openid", http=http)

    async def metadata() -> dict:
        return {"token_endpoint": "https://idp.test/token"}

    monkeypatch.setattr(oidc, "metadata", metadata)
    tokens = await oidc.refresh("the-old-one")
    assert tokens.refresh_token == "the-old-one"
    await http.aclose()


def test_an_argument_refusal_in_plain_text_is_flagged_as_an_error() -> None:
    said = types.CallToolResult(
        content=[types.TextContent(type="text", text="draws cannot exceed deck_size.")]
    )
    assert mf_proxy.research_refusal(said).is_error is True


def test_a_rate_limited_source_is_never_said_to_be_paused_by_the_gateway() -> None:
    said = types.CallToolResult(content=[types.TextContent(type="text", text="Rate limited by edhrec.")])
    message = mf_proxy.upstream_refusal(said).structured_content["message"]
    assert message.startswith("EDHREC can't be reached right now.") and "paused" not in message


async def test_the_health_probe_gives_up_long_before_the_container_check_does(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    docker = (ROOT / "Dockerfile").read_text()
    limit = float(re.search(r"urlopen\('http://127\.0\.0\.1:8080/healthz', timeout=(\d+)\)", docker)[1])
    assert mf_proxy.HEALTH_DEADLINE_SECONDS < limit
    monkeypatch.setattr(mf_proxy, "HEALTH_DEADLINE_SECONDS", 0.05)

    class Hung:
        async def __aenter__(self) -> Hung:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def list_tools(self) -> None:
            await asyncio.sleep(3600)

    proxy = mf_proxy.MysticForgeProxy("http://mf.test/mcp", client_factory=Hung)
    with anyio.fail_after(1):
        assert await proxy.healthy() is False


async def test_a_deck_the_gateway_read_is_not_charged_again_to_the_members_archidekt_budget() -> None:
    spent: list[str] = []
    proxy = mf_proxy.MysticForgeProxy(
        "http://mf.test/mcp", client_factory=lambda: Client(fake_mystic_forge())
    )

    read_for: list[str] = []

    async def read(owner: str, ref: str) -> str:
        read_for.append(ref)
        return "1 Sol Ring\n59 Island"

    proxy.deck_reader = read
    proxy.archidekt_budget = spent.append
    await proxy.tools()
    await proxy.call("goldfish_annotate", {"deck": "42"}, owner="u1")
    assert read_for == ["42"] and spent == []


def test_every_point_on_the_account_page_is_a_whole_item_of_what_mode_help_says() -> None:
    said = modes.mode_help("auto").lower()
    for item in modes.mode_points("auto")[1][1]:
        assert re.search(re.escape(item.lower()) + r"(?=, |\.| or a change )", said), item
