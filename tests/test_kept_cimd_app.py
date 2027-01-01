from __future__ import annotations

import asyncio
import shutil
import sqlite3
import time
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from mcp.shared.auth import OAuthClientInformationFull

from mtg_gateway import (
    auth_provider,
    cimd,
    update_check,
    upgrade_backup,
)
from mtg_gateway import (
    db as dbmod,
)
from mtg_gateway.app import create_app
from mtg_gateway.clickguard import guarded_form

from .conftest import (
    AUTO_PROXY,
    FakeIdP,
    Harness,
    Stack,
    make_settings,
    running,
)
from .test_cimd import CLIENT_URL, DocHost, document, start
from .test_decks_and_proxy import call, linked_user, mcp_token
from .test_late_pages import PAGE, _linked, _slow
from .test_unanswered_writes import ONE, _propose

SUB = "user-1"


async def test_the_login_key_cookie_is_lax_so_no_cross_site_post_carries_it(gw: Harness) -> None:
    client = await gw.register()
    r, _ = await gw.start_login(client)
    (cookie,) = r.headers.get_list("set-cookie")
    attrs = [a.strip().lower() for a in cookie.split(";")[1:]]
    assert "samesite=lax" in attrs


async def test_an_apply_left_running_by_the_previous_process_is_marked_failed_at_start(
    stack: Stack, idp: FakeIdP
) -> None:
    token = await linked_user(stack)
    pid = await _propose(stack.h, token, ONE)
    with stack.h.db.tx() as c:
        c.execute("UPDATE proposals SET state = 'applying' WHERE id = ?", (pid,))
    async with running(Harness(stack.h.settings, idp)):
        row = stack.h.db._conn.execute("SELECT state FROM proposals WHERE id = ?", (pid,)).fetchone()
        assert row[0] == "failed"


@pytest.mark.parametrize("enabled", [True, False])
async def test_github_is_asked_for_a_release_only_with_the_update_check_on(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    asked = asyncio.Event()

    def github(request: httpx.Request) -> httpx.Response:
        asked.set()
        return httpx.Response(404)

    def client(**kw: Any) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(github), **kw)

    fake = SimpleNamespace(
        AsyncClient=client,
        Timeout=httpx.Timeout,
        HTTPError=httpx.HTTPError,
        TimeoutException=httpx.TimeoutException,
    )
    monkeypatch.setattr(update_check, "FIRST_DELAY", 0)
    monkeypatch.setattr(update_check, "httpx", fake)
    monkeypatch.setattr(update_check, "last", dict(update_check.last))
    async with running(Harness(make_settings(tmp_path, update_check=enabled), idp)):
        went_out = True
        try:
            await asyncio.wait_for(asked.wait(), 10 if enabled else 0.5)
        except TimeoutError:
            went_out = False
        assert went_out is enabled


async def test_at_start_the_upgrade_copies_drop_what_ended_since_they_were_saved(
    tmp_path: Path, idp: FakeIdP
) -> None:
    settings = make_settings(tmp_path)
    first = Harness(settings, idp)
    folder = upgrade_backup.folder_for(settings.backup_dir, settings.db_path)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    copy = folder / f"mtg-gateway-before-upgrade-{stamp}-schema{len(dbmod.MIGRATIONS)}.sqlite"
    with first.db.tx() as c:
        c.execute(
            "INSERT INTO users (sub, name, email, groups_json, first_login_at, last_login_at) "
            "VALUES ('gone', 'n', '', '[]', 1, 1)"
        )
    aside = sqlite3.connect(copy)
    first.db._conn.backup(aside)
    aside.close()
    with first.db.tx() as c:
        c.execute("DELETE FROM users WHERE sub = 'gone'")
    first.db.close()
    await first.aclose()
    second = create_app(settings)
    try:
        held = sqlite3.connect(copy)
        assert held.execute("SELECT count(*) FROM users").fetchone()[0] == 0
        held.close()
    finally:
        second.state.gateway.db.close()
        shutil.rmtree(folder)


@pytest.mark.parametrize("stack_options", [AUTO_PROXY])
async def test_a_call_the_proxy_answers_is_still_counted(stack: Stack) -> None:
    token = await mcp_token(stack.h)
    out = await call(stack.h, token, "scryfall_named", {"name": "Sol Ring"})
    assert out.get("isError") is not True
    counted = {(t["kind"], t["name"]) for t in stack.h.db.metrics_totals(1)}
    assert ("tool", "scryfall_named") in counted


@pytest.mark.parametrize("theme", ["light", "dark"])
async def test_the_frame_of_a_slow_page_is_drawn_in_the_members_theme(stack: Stack, theme: str) -> None:
    b = await _linked(stack)
    try:
        b.http.cookies.set("mtg_theme", theme)
        _slow(stack, 1.6)
        r = await b.http.get("/notifications", headers=PAGE)
        assert "data-late=" in r.text
        assert f"data-theme={theme}" in r.text.split(">", 2)[1]
    finally:
        await b.aclose()


async def test_a_pending_sign_in_with_no_browser_binding_is_refused(gw: Harness) -> None:
    client = await gw.register()
    r, _ = await gw.start_login(client)
    url = r.headers["location"]
    assert (await gw.http.get(url)).status_code == 200
    with gw.db.tx() as c:
        c.execute("UPDATE login_sessions SET binding_hash = NULL")
    refused = await gw.http.get(url)
    assert refused.status_code >= 400 and "name='csrf'" not in refused.text


async def test_a_token_refresh_stamps_when_the_member_was_last_seen(gw: Harness) -> None:
    client = await gw.register()
    tokens = await gw.tokens_for(client)
    with gw.db.tx() as c:
        c.execute("UPDATE users SET last_seen_at = 0")
    r = await gw.token(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"])
    assert r.status_code == 200, r.text
    assert gw.db.get_user(SUB)["last_seen_at"] >= time.time() - 60


@pytest.mark.parametrize(
    "uri",
    [
        "https://*.client.test/cb",
        "https://a;b.client.test/cb",
    ],
)
async def test_wildcard_and_punctuation_redirect_hosts_are_refused(gw: Harness, uri: str) -> None:
    r = await gw.http.post("/register", json={"redirect_uris": [uri], "client_name": "t"})
    assert r.status_code == 400, r.text


def test_a_redirect_uri_with_a_backslash_is_refused_as_parsers_read_it_two_ways() -> None:
    with pytest.raises(cimd.CimdError, match="backslash"):
        cimd.validate_document(CLIENT_URL, document(redirect_uris=["https://client.test/a\\..\\cb"]))


async def test_a_client_name_loses_bidi_overrides_before_the_consent_page(gw: Harness) -> None:
    client = await gw.register(client_name="Deck\u202ereplit\u200b")
    r, _ = await gw.start_login(client)
    page = (await gw.http.get(r.headers["location"])).text
    assert "Deckreplit" in page
    assert "\u202e" not in page and "\u200b" not in page


async def test_a_document_the_client_model_cannot_be_built_from_is_rejected_not_stored(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Stricter(OAuthClientInformationFull):
        @classmethod
        def model_validate(cls, obj: Any, **kw: Any) -> Any:
            raise ValueError("this library version refuses the record")

    monkeypatch.setattr(cimd, "OAuthClientInformationFull", Stricter)
    monkeypatch.setattr(auth_provider, "OAuthClientInformationFull", Stricter)
    docs = DocHost()
    docs.serve()
    async with running(Harness(make_settings(tmp_path), idp, cimd=docs.fetcher())) as h:
        r, _ = await start(h)
        assert r.status_code == 400
        events = [e[0] for e in h.db._conn.execute("SELECT event FROM audit_log").fetchall()]
        assert "cimd_rejected" in events and "cimd_accepted" not in events


async def test_the_default_fetcher_never_follows_a_redirect_past_the_address_checks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[str] = []

    async def answer(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        sent.append(str(request.url))
        if request.url.path == "/inside":
            return httpx.Response(200, json=document())
        return httpx.Response(302, headers={"location": "https://10.0.0.1/inside"})

    async def resolve(host: str) -> list[str]:
        return ["93.184.216.34"]

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    fetcher = cimd.CimdFetcher(resolver=resolve)
    try:
        with pytest.raises(cimd.CimdError, match="302"):
            await fetcher.fetch(CLIENT_URL)
    finally:
        await fetcher.aclose()
    assert len(sent) == 1


class Hanging:
    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.sent: list[str] = []
        self.status: dict[str, int] = {}
        self.hang: set[str] = set()

    async def handle(self, request: httpx.Request) -> httpx.Response:
        url = f"https://{request.headers['host']}{request.url.path}"
        self.sent.append(url)
        if url in self.hang:
            await self.release.wait()
        return httpx.Response(self.status.get(url, 404))

    async def resolve(self, host: str) -> list[str]:
        return ["93.184.216.34"]

    def fetcher(self) -> cimd.CimdFetcher:
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return cimd.CimdFetcher(http=http, resolver=self.resolve)

    async def reached(self, n: int) -> None:
        for _ in range(500):
            if len(self.sent) >= n:
                return
            await asyncio.sleep(0)
        raise AssertionError(self.sent)


async def _drop(web: Hanging, fetcher: cimd.CimdFetcher, tasks: list[asyncio.Task]) -> None:
    web.release.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    await fetcher.aclose()


async def test_first_time_fetches_holding_every_slot_never_delay_a_signed_in_client() -> None:
    web = Hanging()
    urls = [f"https://junk{i}.test/c.json" for i in range(cimd.MAX_CONCURRENT_FETCHES)]
    web.hang = set(urls)
    fetcher = web.fetcher()
    tasks = [asyncio.create_task(fetcher.fetch(u)) for u in urls]
    try:
        await web.reached(len(urls))
        with pytest.raises(cimd.CimdError, match="404"):
            await asyncio.wait_for(fetcher.fetch(CLIENT_URL, known=True), 1)
    finally:
        await _drop(web, fetcher, tasks)


async def test_a_host_that_failed_while_a_lookup_waited_for_its_turn_is_not_asked_again() -> None:
    web = Hanging()
    first, second = "https://client.test/a.json", "https://client.test/b.json"
    web.hang = {first}
    fetcher = web.fetcher()
    tasks = [asyncio.create_task(fetcher.fetch(first))]
    try:
        await web.reached(1)
        tasks.append(asyncio.create_task(fetcher.fetch(second)))
        for _ in range(20):
            await asyncio.sleep(0)
        web.release.set()
        with pytest.raises(cimd.CimdThrottled):
            await asyncio.wait_for(tasks[1], 1)
        assert web.sent == [first]
    finally:
        await _drop(web, fetcher, tasks)


async def test_a_held_back_url_is_refused_at_once_even_with_every_slot_taken() -> None:
    web = Hanging()
    held = "https://down.test/c.json"
    web.status[held] = 503
    urls = [f"https://app{i}.test/c.json" for i in range(cimd.MAX_CONCURRENT_FETCHES)]
    web.hang = set(urls)
    fetcher = web.fetcher()
    tasks: list[asyncio.Task] = []
    try:
        with pytest.raises(cimd.CimdUnavailable):
            await fetcher.fetch(held, known=True)
        tasks = [asyncio.create_task(fetcher.fetch(u, known=True)) for u in urls]
        await web.reached(1 + len(urls))
        with pytest.raises(cimd.CimdHeldBack):
            await asyncio.wait_for(fetcher.fetch(held, known=True), 1)
    finally:
        await _drop(web, fetcher, tasks)


async def test_the_tables_of_sites_hosts_and_urls_stay_bounded_under_a_flood(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1000.0]

    class Clocked:
        @staticmethod
        def monotonic() -> float:
            return clock[0]

    web = Hanging()
    fetcher = web.fetcher()
    monkeypatch.setattr(cimd, "time", Clocked)
    try:
        for i in range(3000):
            clock[0] += 61
            with pytest.raises(cimd.CimdError):
                await fetcher.fetch(f"https://junk{i}.test/c.json")
        assert len(web.sent) == 3000
        assert max(len(v) for v in vars(fetcher).values() if isinstance(v, dict)) < 1500
    finally:
        await fetcher.aclose()


class Tree(HTMLParser):
    def __init__(self, markup: str) -> None:
        super().__init__()
        self.open: list[tuple[str, dict[str, str]]] = []
        self.seen: list[tuple[str, dict[str, str], list[str]]] = []
        self.feed(markup)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        inside = [c for _, x in self.open for c in x.get("class", "").split()]
        self.seen.append((tag, a, inside))
        if tag not in ("input", "br", "img", "meta", "link", "path", "use"):
            self.open.append((tag, a))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                return

    def with_class(self, name: str) -> list[tuple[str, dict[str, str], list[str]]]:
        return [e for e in self.seen if name in e[1].get("class", "").split()]


def _form() -> Tree:
    return Tree(
        guarded_form(
            hidden={"back": "/x'><b class='injected'>"},
            buttons=[("go", "Apply", "btn")],
            lead="<p class='lead-line'>Apply writes these changes.</p>",
        )
    )


def test_a_hidden_value_cannot_break_out_of_its_field() -> None:
    page = _form()
    fields = [a for t, a, _ in page.seen if t == "input" and a.get("name") == "back"]
    assert [f["value"] for f in fields] == ["/x'><b class='injected'>"] * 2
    assert not page.with_class("injected")


def test_the_lead_sentence_and_the_lock_note_are_inside_the_buttons_box() -> None:
    page = _form()
    leads = page.with_class("lead-line")
    assert len(leads) == 2 and all("choice" in inside for _, _, inside in leads)
    ((_, _, inside),) = page.with_class("guard-hint")
    assert "choice" in inside


def test_the_lock_note_has_its_own_words_for_touch_and_for_a_mouse() -> None:
    page = _form()
    for screen in ("on-touch", "on-mouse"):
        found = page.with_class(screen)
        assert len(found) == 1 and "guard-hint" in found[0][2], (screen, found)
