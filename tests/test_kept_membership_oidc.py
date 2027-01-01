from __future__ import annotations

import asyncio
import base64
import contextlib
import datetime as _dt
import json
import sqlite3
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from joserfc.jwk import RSAKey
from mcp.client import Client

from mtg_gateway import dbwait, masked, membership
from mtg_gateway.db import Database
from mtg_gateway.membership import Membership
from mtg_gateway.metrics import Metrics
from mtg_gateway.mf_proxy import MysticForgeProxy
from mtg_gateway.notify import Notifier, save_prefs
from mtg_gateway.oidc import OIDCClient, OIDCError

from .conftest import CLIENT_ID, IDP, FakeIdP, Harness, make_settings, running
from .fake_mystic_forge import fake_mystic_forge
from .test_decks_and_proxy import Browser, mcp_token
from .test_live_membership import (
    SUB,
    _age_last_check,
    _background_checks,
    _call,
    grants,
    live,
    whoami,
)


def refreshes(idp: FakeIdP) -> int:
    return len([c for c in idp.token_calls if c.get("grant_type") == "refresh_token"])


async def until(check: Callable[[], bool], seconds: float = 4.0) -> None:
    end = asyncio.get_running_loop().time() + seconds
    while not check():
        assert asyncio.get_running_loop().time() < end, "never happened"
        await asyncio.sleep(0.01)


def checked(tmp_path: Path, idp: FakeIdP) -> Harness:
    return Harness(make_settings(tmp_path, required_group="mtg-users"), idp)


@pytest.mark.parametrize("copy", [bytes(range(160, 192)).hex().upper(), None], ids=["plain", "masked"])
def test_a_token_retyped_in_capitals_is_not_accepted(copy: str | None) -> None:
    key = bytes(range(160, 192))
    given = copy or masked.mask(key)
    assert masked.matches(key, given.lower())
    assert not masked.matches(key, given.upper())


async def test_a_session_from_before_each_sign_in_kept_its_own_grant_still_works(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(live(tmp_path), idp)) as h:
        b = Browser(h)
        await b.login()
        await mcp_token(h)
        with h.db.tx() as c:
            c.execute("DELETE FROM idp_grants WHERE holder NOT LIKE 'ai:%'")
        assert len(grants(h)) == 1
        h.app.state.gateway.membership.forget(SUB)
        assert (await b.http.get("/account/details")).status_code == 200
        await b.aclose()


@pytest.mark.parametrize("refused", [0, 1])
async def test_one_sign_in_still_honoured_answers_when_another_is_refused(
    tmp_path: Path, idp: FakeIdP, refused: int
) -> None:
    async with running(Harness(live(tmp_path), idp)) as h:
        browsers = [Browser(h), Browser(h)]
        issued = []
        for b in browsers:
            before = set(idp.access_tokens), set(idp.refresh_tokens)
            await b.login()
            issued.append((set(idp.access_tokens) - before[0], set(idp.refresh_tokens) - before[1]))
        for token in issued[refused][0]:
            del idp.access_tokens[token]
        for token in issued[refused][1]:
            del idp.refresh_tokens[token]
        assert await h.app.state.gateway.membership.check(SUB) is Membership.ALLOWED
        for b in browsers:
            await b.aclose()


async def test_pages_read_during_one_background_check_do_not_start_another(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(checked(tmp_path, idp)) as h:
        b = Browser(h)
        await b.login()
        _age_last_check(h, 10)
        idp.userinfo_delay = 0.1
        idp.down = True
        calls = idp.userinfo_calls
        assert (await b.http.get("/account/details")).status_code == 200
        assert (await b.http.get("/account/details")).status_code == 200
        await _background_checks(h)
        assert idp.userinfo_calls == calls + 1
        await b.aclose()


async def test_requests_waiting_on_a_check_use_its_answer_instead_of_asking_again(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(checked(tmp_path, idp)) as h:
        token = await mcp_token(h)
        await whoami(h, token)
        _age_last_check(h, 60)
        idp.userinfo_delay = 0.1
        calls = idp.userinfo_calls
        args = {"proposal_id": "nope"}
        replies = await asyncio.gather(
            _call(h, token, "apply_proposal", args), _call(h, token, "apply_proposal", args)
        )
        assert [r.status_code for r in replies] == [200, 200]
        assert idp.userinfo_calls == calls + 1


async def test_a_slow_answer_is_only_as_fresh_as_the_moment_it_was_asked(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    ahead = [0.0]
    clock = SimpleNamespace(
        monotonic=lambda: time.monotonic() + ahead[0], time=time.time, perf_counter=time.perf_counter
    )
    monkeypatch.setattr(membership, "time", clock)
    settings = make_settings(tmp_path, required_group="mtg-users", membership_check_ttl=30)
    async with running(Harness(settings, idp)) as h:
        token = await mcp_token(h)
        real = h.oidc.userinfo

        async def slow(*args: object, **kwargs: object):
            ahead[0] += 40
            return await real(*args, **kwargs)

        monkeypatch.setattr(h.oidc, "userinfo", slow)
        ahead[0] += 60
        calls = idp.userinfo_calls
        await _call(h, token, "apply_proposal", {"proposal_id": "nope"})
        await _call(h, token, "apply_proposal", {"proposal_id": "nope"})
        assert idp.userinfo_calls == calls + 2


async def test_a_newly_planned_renewal_takes_the_place_of_the_one_for_the_old_token(
    tmp_path: Path, idp: FakeIdP
) -> None:
    idp.access_ttl = 600
    async with running(Harness(live(tmp_path), idp)) as h:
        token = await mcp_token(h)
        assert (await whoami(h, token)).status_code == 200
        idp.access_tokens.clear()
        idp.access_ttl = membership.EXPIRY_MARGIN + membership.RENEW_LEAD + 2
        before = refreshes(idp)
        assert (await whoami(h, token)).status_code == 200
        assert refreshes(idp) == before + 1
        await until(lambda: refreshes(idp) == before + 2)


async def test_the_number_of_planned_renewals_is_bounded(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(membership, "MAX_CACHED", 1)
    idp.access_ttl = membership.EXPIRY_MARGIN + membership.RENEW_LEAD + 2
    async with running(Harness(live(tmp_path), idp)) as h:
        renewed: asyncio.Queue[str] = asyncio.Queue()
        real = h.oidc.refresh

        async def seen(refresh_token: str):
            renewed.put_nowait(refresh_token)
            return await real(refresh_token)

        monkeypatch.setattr(h.oidc, "refresh", seen)
        token = await mcp_token(h)
        b = Browser(h)
        await b.login()
        assert (await whoami(h, token)).status_code == 200
        assert (await b.http.get("/account/details")).status_code == 200
        await asyncio.wait_for(renewed.get(), 4)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(renewed.get(), 2.2)
        await b.aclose()


async def test_shutdown_lets_a_renewal_already_asking_the_provider_save_its_new_token(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    idp.access_ttl = membership.EXPIRY_MARGIN + membership.RENEW_LEAD + 2
    async with running(Harness(live(tmp_path), idp)) as h:
        asking, answer = asyncio.Event(), asyncio.Event()
        real = h.oidc.refresh

        async def slow(refresh_token: str):
            asking.set()
            await answer.wait()
            return await real(refresh_token)

        monkeypatch.setattr(h.oidc, "refresh", slow)
        token = await mcp_token(h)
        assert (await whoami(h, token)).status_code == 200
        (before,) = grants(h)
        await asyncio.wait_for(asking.wait(), 4)
        closing = asyncio.ensure_future(h.app.state.gateway.membership.aclose())
        for _ in range(5):
            await asyncio.sleep(0)
        answer.set()
        await asyncio.wait_for(closing, 4)
        (after,) = grants(h)
        assert after["refresh_enc"] != before["refresh_enc"]


@pytest.mark.parametrize("zone", ["AAA-14", "BBB+12"])
def test_usage_is_counted_under_the_utc_day_whatever_the_servers_time_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, zone: str
) -> None:
    db = Database(tmp_path / "m.sqlite")
    db.upsert_user("u1", email=None, name=None, preferred_username=None, groups=[])
    monkeypatch.setenv("TZ", zone)
    time.tzset()
    try:
        before = _dt.datetime.now(_dt.UTC).date().isoformat()
        Metrics(db).record("tool", "whoami", "u1")
        after = _dt.datetime.now(_dt.UTC).date().isoformat()
        assert [r["day"] for r in db.metrics_series(30)][0] in (before, after)
    finally:
        monkeypatch.undo()
        time.tzset()
        db.close()


async def test_made_up_tool_names_are_counted_together_as_unknown(tmp_path: Path, idp: FakeIdP) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        token = await mcp_token(h)
        for name in ("invented_one", "invented_two", "whoami"):
            await _call(h, token, name)
        names = {r["name"] for r in h.db.metrics_totals(30) if r["kind"] == "tool"}
        assert names == {"(unknown)", "whoami"}


def proxy(**kwargs: object) -> MysticForgeProxy:
    return MysticForgeProxy(
        "http://mf.test/mcp", client_factory=lambda: Client(fake_mystic_forge()), **kwargs
    )


@pytest.mark.parametrize("deck", ["42", "https://archidekt.com/decks/42/sample"])
async def test_a_research_tool_given_an_archidekt_deck_spends_the_members_budget(
    deck: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    research = proxy()
    monkeypatch.setattr(research, "archidekt_budget", lambda owner: f"no Archidekt budget left for {owner}")
    out = await research.call("goldfish_odds", {"deck": deck}, owner="u1")
    assert out.is_error and "no Archidekt budget left for u1" in out.content[0].text


@pytest.mark.parametrize(("held", "mentioned"), [(0.1, False), (1.1, True)])
async def test_a_wait_of_well_under_a_second_is_not_mentioned(held: float, mentioned: bool) -> None:
    asking, release = asyncio.Event(), asyncio.Event()

    class Held(Client):
        async def call_tool(self, *args: Any, **kwargs: Any) -> Any:
            asking.set()
            await release.wait()
            return await super().call_tool(*args, **kwargs)

    research = MysticForgeProxy(
        "http://mf.test/mcp",
        client_factory=lambda: Held(fake_mystic_forge()),
        max_calls_per_user=1,
        queue_wait=5.0,
    )
    first = asyncio.ensure_future(research.call("scryfall_named", {"name": "Opt"}, owner="u1"))
    await asyncio.wait_for(asking.wait(), 5)
    asyncio.get_running_loop().call_later(held, release.set)
    out = await research.call("scryfall_named", {"name": "Sol Ring"}, owner="u1")
    await first
    assert not out.is_error and ("waited" in out.content[0].text) is mentioned, out.content[0].text


@contextlib.asynccontextmanager
async def write_lock(db: Database, seconds: float = 0.3) -> AsyncIterator[None]:
    other = sqlite3.connect(db.path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    release = asyncio.get_running_loop().call_later(seconds, other.execute, "COMMIT")
    try:
        yield
    finally:
        release.cancel()
        other.close()


@pytest.fixture
def db(tmp_path: Path):
    made = Database(tmp_path / "gw.sqlite")
    made.upsert_user("u1", email=None, name=None, preferred_username=None, groups=[])
    yield made
    made.close()


async def test_a_background_research_call_waits_out_a_write_lock_before_going_on(db: Database) -> None:
    research = proxy()
    async with write_lock(db):
        with dbwait.job(db):
            await research.call("scryfall_named", {"name": "Sol Ring"})
        assert db.write_free()


async def test_a_background_notification_waits_out_a_write_lock_before_going_on(db: Database) -> None:
    sent = httpx.MockTransport(lambda request: httpx.Response(200))
    notifier = Notifier(
        "https://ntfy.test", None, db, "https://mtg.test", http=httpx.AsyncClient(transport=sent)
    )
    async with write_lock(db):
        with dbwait.job(db):
            assert await notifier.publish("mtg-topic", "Title", "Words")
        assert db.write_free()


async def read_during_a_lock(db: Database, step: Callable[[], object]) -> int:
    async def app(scope, receive, send) -> None:
        await step()
        with db.tx() as c:
            c.execute("UPDATE users SET last_seen_at = 1 WHERE sub = 'u1'")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    wrapped = dbwait.DatabaseWaitMiddleware(app, db=db, limit=10)
    transport = httpx.ASGITransport(app=wrapped)
    async with write_lock(db), httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        return (await client.get("/page")).status_code


async def test_a_notification_is_sent_once_when_a_page_meets_a_write_lock(db: Database) -> None:
    posts: list[bytes] = []

    def take(request: httpx.Request) -> httpx.Response:
        posts.append(request.content)
        return httpx.Response(200)

    http = httpx.AsyncClient(transport=httpx.MockTransport(take))
    notifier = Notifier("https://ntfy.test", None, db, "https://mtg.test", http=http)
    save_prefs(db, "u1", ntfy_on=True, ntfy_topic="mtg-" + "a" * 22)
    assert await read_during_a_lock(db, lambda: notifier.send("u1", "test", "Title", "Words")) == 200
    assert len(posts) == 1


def provider(idp: FakeIdP) -> OIDCClient:
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=idp.app), base_url="https://idp.test")
    return OIDCClient(
        IDP, CLIENT_ID, "gateway-secret-value", "https://mtg.test/auth/callback", "openid", http=http
    )


async def test_a_renewal_is_asked_once_when_a_page_meets_a_write_lock(db: Database, idp: FakeIdP) -> None:
    idp.refresh_tokens["first"] = "user-1"
    idp.directory["user-1"] = idp.user
    oidc = provider(idp)
    assert await read_during_a_lock(db, lambda: oidc.refresh("first")) == 200
    assert refreshes(idp) == 1


async def test_a_one_time_code_is_used_once_when_a_page_meets_a_write_lock(
    db: Database, idp: FakeIdP
) -> None:
    idp.pending["the-code"] = {"nonce": "n1", "scope": "openid"}
    oidc = provider(idp)
    assert await read_during_a_lock(db, lambda: oidc.exchange_code("the-code", "verifier", "n1")) == 200
    assert len(idp.token_calls) == 1


async def test_the_refusal_never_carries_the_whole_of_an_oversized_unverified_alg() -> None:
    alg = "x" * 500
    head = base64.urlsafe_b64encode(json.dumps({"alg": alg}).encode()).decode().rstrip("=")
    meta = {
        "issuer": IDP,
        "authorization_endpoint": f"{IDP}/authorize",
        "token_endpoint": f"{IDP}/token",
        "jwks_uri": f"{IDP}/jwks",
    }

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            return httpx.Response(200, json=meta)
        if request.url.path.endswith("jwks"):
            return httpx.Response(200, json={"keys": [RSAKey.generate_key(2048).as_dict(private=False)]})
        return httpx.Response(200, json={"id_token": f"{head}.e30.c2ln", "access_token": "a"})

    oidc = OIDCClient(
        IDP,
        CLIENT_ID,
        "s",
        "https://mtg.test/auth/callback",
        "openid",
        http=httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    with pytest.raises(OIDCError) as refused:
        await oidc.exchange_code("c", "v", "n")
    assert alg not in str(refused.value) and len(str(refused.value)) < 300


async def signed_in(h: Harness) -> bool:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=h.app), base_url="https://mtg.test"
    ) as web:
        start = await web.get("/login", params={"next": "/account"})
        back = httpx.URL(await h.idp_leg(start))
        done = await web.get(f"{back.path}?{back.query.decode()}")
    return "mtg_session=" in done.headers.get("set-cookie", "")


async def test_a_sign_in_still_works_after_the_provider_changes_its_signing_key(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        assert await signed_in(h)
        idp.key = RSAKey.generate_key(2048, parameters={"kid": "test-2", "alg": "RS256", "use": "sig"})
        idp.id_token_header = {"kid": "test-2"}
        assert await signed_in(h)


@pytest.mark.parametrize(
    ("claims", "accepted"),
    [
        pytest.param({}, True, id="as-issued"),
        pytest.param({"nonce": "from-another-sign-in"}, False, id="someone-elses-nonce"),
        pytest.param({"iss": IDP + "/"}, True, id="issuer-with-a-trailing-slash"),
        pytest.param({"aud": [CLIENT_ID, "other"], "azp": CLIENT_ID}, True, id="shared-and-ours"),
        pytest.param({"aud": [CLIENT_ID, "other"], "azp": "other"}, False, id="shared-and-theirs"),
        pytest.param({"aud": [CLIENT_ID, "other"]}, False, id="shared-and-unnamed"),
    ],
)
async def test_which_id_tokens_sign_a_member_in(
    tmp_path: Path, idp: FakeIdP, claims: dict[str, object], accepted: bool
) -> None:
    idp.id_token_claims = claims
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        assert await signed_in(h) is accepted
