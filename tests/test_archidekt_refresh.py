from __future__ import annotations

import base64
import json
import time

import httpx
import pytest
from cryptography.fernet import Fernet

from mtg_gateway.archidekt import ArchidektClient, ArchidektError, Pacer, jwt_exp

from .conftest import AUTO_PROXY, Stack, stack_with
from .fake_archidekt import FakeArchidekt
from .test_decks_and_proxy import call, linked_user, structured

stack_options = stack_with(AUTO_PROXY)


def _fernet(stack: Stack) -> Fernet:
    return Fernet(stack.h.settings.fernet_key.encode())


def _jwt(claims: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"eyJhbGciOiJIUzI1NiJ9.{payload}.sig"


def test_jwt_exp_reads_the_claim_without_verifying() -> None:
    assert jwt_exp(_jwt({"exp": 1_800_000_000, "iat": 1})) == 1_800_000_000
    assert jwt_exp(_jwt({"exp": 1_800_000_000.0})) == 1_800_000_000
    assert jwt_exp(_jwt({"iat": 1})) is None
    assert jwt_exp(_jwt({"exp": "soon"})) is None
    assert jwt_exp(_jwt({"exp": True})) is None
    assert jwt_exp("opaque-token") is None
    assert jwt_exp("a.b.c") is None
    assert jwt_exp("a.!!!.c") is None
    assert jwt_exp("") is None


async def test_client_refresh_returns_new_access_and_maps_rejections_to_auth() -> None:
    ark = FakeArchidekt()
    client = ArchidektClient("https://ark.test/api", "t", Pacer(0.0), http=ark.client())
    session = await client.login("alice", "pw-alice")
    new = await client.refresh(session["refresh"])
    assert new != session["access"] and ark.tokens[new] == "alice"
    assert jwt_exp(new) is not None and jwt_exp(new) > time.time() + 3000
    assert ark.calls[-1] == ("POST", "/api/rest-auth/token/refresh/")
    with pytest.raises(ArchidektError) as e:
        await client.refresh("ref-nobody")
    assert e.value.kind == "auth"


async def test_client_refresh_treats_400_as_auth_and_bad_shape_as_contract() -> None:
    answers = iter(
        [
            httpx.Response(400, json={"refresh": ["This field may not be blank."]}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: next(answers)))
    client = ArchidektClient("https://ark.test/api", "t", Pacer(0.0), http=http)
    with pytest.raises(ArchidektError) as e:
        await client.refresh("")
    assert e.value.kind == "auth"
    with pytest.raises(ArchidektError) as e:
        await client.refresh("ref-x")
    assert e.value.kind == "contract"


def _secret(stack: Stack, sub: str = "user-1") -> dict:
    row = stack.h.db.get_link(sub)
    assert row is not None
    return json.loads(_fernet(stack).decrypt(row["secret_enc"].encode()).decode())


def _audit_events(stack: Stack, event: str) -> list[dict]:
    rows = stack.h.db._conn.execute(
        "SELECT detail_json FROM audit_log WHERE event = ? ORDER BY id", (event,)
    ).fetchall()
    return [json.loads(r[0]) if r[0] else {} for r in rows]


async def test_proactive_refresh_when_access_token_is_about_to_expire(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    ark.access_ttl = 120
    token = await linked_user(stack)
    old_access = _secret(stack)["access"]
    assert ark.refresh_calls == 0
    ark.access_ttl = 3600
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is True, out
    assert ark.refresh_calls == 1
    secret = _secret(stack)
    assert secret["access"] != old_access and secret["refresh"] == "ref-alice"
    assert ark.tokens[secret["access"]] == "alice"
    events = _audit_events(stack, "archidekt_session_refreshed")
    assert len(events) == 1 and events[0]["reason"] == "expiring"
    assert structured(await call(h, token, "list_my_decks"))["ok"] is True
    assert ark.refresh_calls == 1
    row = h.db.get_link("user-1")
    assert row is not None and row["archidekt_username"] == "alice" and row["archidekt_user_id"] == "77"


async def test_unreadable_access_token_is_refreshed_before_use(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    row = h.db.get_link("user-1")
    blob = json.dumps(
        {"p": "archidekt_session", "s": "user-1", "access": "opaque-not-a-jwt", "refresh": "ref-alice"}
    )
    h.db.save_link(
        "user-1",
        username=row["archidekt_username"],
        user_id=row["archidekt_user_id"],
        secret_enc=_fernet(stack).encrypt(blob.encode()).decode(),
    )
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is True, out
    assert ark.refresh_calls == 1
    assert _secret(stack)["access"] != "opaque-not-a-jwt"


async def test_reactive_refresh_on_401_then_retry_succeeds(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    old_access = _secret(stack)["access"]
    ark.expire_access_tokens()
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is True, out
    assert ark.refresh_calls == 1
    assert [c for c in ark.calls if c[1] == "/api/decks/v3/"], ark.calls
    assert _secret(stack)["access"] != old_access
    assert h.db.get_link("user-1") is not None
    events = _audit_events(stack, "archidekt_session_refreshed")
    assert len(events) == 1 and events[0]["reason"] == "rejected"
    assert _audit_events(stack, "archidekt_link_expired") == []


async def test_expired_access_token_by_clock_is_refreshed(stack: Stack, monkeypatch) -> None:
    h, ark = stack.h, stack.ark
    ark.access_ttl = 1
    token = await linked_user(stack)
    wall = time.time
    monkeypatch.setattr(time, "time", lambda: wall() + 1.1)
    ark.access_ttl = 3600
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is True, out
    assert ark.refresh_calls >= 1 and h.db.get_link("user-1") is not None


async def test_refresh_failure_revokes_the_link(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    ark.tokens.clear()
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is False and out["error"] == "not_linked" and "Relink" in out["message"]
    assert ark.refresh_calls == 1
    assert h.db.get_link("user-1") is None
    events = _audit_events(stack, "archidekt_link_expired")
    assert len(events) == 1 and events[0]["reason"] == "rejected, refresh rejected"
    assert _audit_events(stack, "archidekt_session_refreshed") == []


async def test_no_refresh_token_revokes_as_before(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    ark.issue_refresh = False
    token = await linked_user(stack)
    assert _secret(stack)["refresh"] is None
    ark.expire_access_tokens()
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is False and out["error"] == "not_linked"
    assert ark.refresh_calls == 0
    assert h.db.get_link("user-1") is None
    events = _audit_events(stack, "archidekt_link_expired")
    assert len(events) == 1 and events[0]["reason"] == "rejected, no refresh token"


async def test_refresh_outage_is_reported_not_treated_as_relink(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    ark.expire_access_tokens()
    real = ark.handle

    def outage(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/rest-auth/token/refresh/":
            return httpx.Response(503, json={"detail": "down"})
        return real(request)

    ark.transport.handler = outage
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is False and out["error"] == "unavailable", out
    assert h.db.get_link("user-1") is not None


async def test_refresh_that_races_an_unlink_does_not_resurrect_the_link(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    ark.expire_access_tokens()
    service = h.app.state.gateway.decks
    real_refresh = service.client.refresh

    async def refresh_then_unlink(refresh_token: str) -> str:
        access = await real_refresh(refresh_token)
        h.db.revoke_link("user-1")
        return access

    service.client.refresh = refresh_then_unlink
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is False and out["error"] == "not_linked", out
    assert h.db.get_link("user-1") is None
    assert _audit_events(stack, "archidekt_session_refreshed") == []


async def test_a_dropped_link_is_named_when_the_read_without_it_fails_too(stack: Stack) -> None:
    from mtg_gateway.decks import DeckError

    h, ark = stack.h, stack.ark
    await linked_user(stack)
    ark.tokens.clear()
    ark.inject = [(401, None)] * 3
    with pytest.raises(DeckError) as err:
        await h.app.state.gateway.decks.get_any_deck("user-1", "42", fresh=True)
    assert err.value.kind == "not_linked"
    assert "no longer accepts the stored session" in str(err.value)
    assert "/account" in str(err.value)
    assert h.db.get_link("user-1") is None
    assert not ark.inject


async def test_a_dropped_link_is_named_when_the_read_without_it_works(stack: Stack) -> None:
    from .test_decks_and_proxy import Browser

    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    ark.tokens.clear()
    ark.inject = [(401, None)] * 2
    out = structured(await call(h, token, "get_deck", {"deck_ref": "42"}))
    assert out["ok"] is True, out
    assert "no longer accepts the stored session" in out["link_notice"]
    assert "/account" in out["link_notice"]
    assert h.db.get_link("user-1") is None
    cached = await h.app.state.gateway.decks.client.get_deck(None, "42")
    assert cached.link_notice == ""
    assert not ark.inject
    again = structured(await call(h, token, "get_deck", {"deck_ref": "42"}))
    assert "link_notice" not in again
    b = Browser(h)
    try:
        await b.login()
        ark.tokens.clear()
        await linked_user(stack)
        ark.tokens.clear()
        ark.inject = [(401, None)] * 2
        page = (await b.http.get("/decks/42", headers={"cache-control": "max-age=0"})).text
    finally:
        await b.aclose()
    assert "no longer accepts the stored session" in page


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(403, text="<html>Attention Required!</html>"),
        httpx.Response(200, text="<html>Just a moment...</html>"),
        httpx.Response(408, text="timeout"),
    ],
    ids=["403-block-page", "200-not-json", "408"],
)
async def test_a_refusal_that_says_nothing_about_the_token_keeps_the_link(
    stack: Stack, answer: httpx.Response
) -> None:
    from .test_decks_and_proxy import call, linked_user, structured

    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    ark.expire_access_tokens()
    real = ark.handle

    def blocked(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/rest-auth/token/refresh/":
            return answer
        return real(request)

    ark.transport.handler = blocked
    out = structured(await call(h, token, "list_my_decks"))
    assert out["ok"] is False
    assert h.db.get_link("user-1") is not None
    assert "relink" not in str(out).lower()
