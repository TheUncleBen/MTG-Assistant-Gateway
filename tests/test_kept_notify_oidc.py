from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from pathlib import Path

import httpx
import pytest
from starlette.responses import Response
from starlette.routing import Route

from mtg_gateway import decks as decks_mod
from mtg_gateway import modes, notify
from mtg_gateway.db import Database
from mtg_gateway.decks import BROWSER_CLIENT, current_client
from mtg_gateway.oidc import Identity, IdPUnavailable, OIDCClient

from .conftest import AUTO, FakeIdP, Harness, Stack, StackOptions, aged_stamp, make_settings, running
from .test_applied_undo import _add, _propose, _signed_in
from .test_background_apply import _hold, _until
from .test_decks_and_proxy import call, linked_user, mcp_token, structured
from .test_live_membership import live, whoami
from .test_notify_app import OPTIONS as NTFY
from .test_notify_app import Stream, _member
from .test_signin_errors import _browser_signin

SUB = "user-1"


@pytest.mark.parametrize("stack_options", [AUTO.but(settings={"writes_enabled": True})])
async def test_on_a_fresh_install_or_an_unreadable_default_every_change_waits_for_the_member(
    stack: Stack,
) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "card_name": "Opt"}]
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes}))
    assert p["ok"] and p["assistant_may_apply"] is False, p
    assert modes.effective_mode(None, default="not a mode", cap="auto") == "manual"


def test_a_change_to_binder_tags_is_never_low_risk() -> None:
    rows = [{"kind": "binder_tags", "name": "Sol Ring", "before": "", "new": "trade", "quantity": 1}]
    assert modes.risk_of("collection", [{"kind": "add", "name": "Sol Ring", "quantity": 1}])[0] == "low"
    assert modes.risk_of("collection", rows)[0] == "high"


@pytest.mark.parametrize(
    ("old", "new", "asks"),
    [("Sideboard", "Ramp", True), ("Maybeboard", "Ramp", True), ("Ramp", "Mana", False)],
)
async def test_a_rename_from_sideboard_or_maybeboard_asks_before_saving(
    stack: Stack, old: str, new: str, asks: bool
) -> None:
    await linked_user(stack)
    deck = stack.ark.decks[42]
    kept = [c for c in deck["categories"] if c["name"] not in ("Maybeboard", "Sideboard", old, new)]
    added = {"name": old, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    deck["categories"] = [*kept, added]
    deck["cards"][-1]["categories"] = [old]
    token = current_client.set(BROWSER_CLIENT)
    try:
        p = await stack.h.app.state.gateway.decks.propose_categories(
            SUB, "42", [{"category": old, "rename_to": new}]
        )
    finally:
        current_client.reset(token)
    asked = modes.hand_edit_confirm("categories", p["rows"])
    assert asked == (modes.CATEGORY_COUNTS_CONFIRM if asks else None), p["rows"]


def test_a_custom_card_row_with_an_unreadable_count_is_never_low_risk() -> None:
    row = {"name": "Homemade Card", "before": 1, "after": 2}
    assert modes.risk_of("custom_cards", [row])[0] == "low"
    assert modes.risk_of("custom_cards", [{**row, "after": "many"}])[0] != "low"


def test_a_members_topic_must_start_mtg_so_it_never_reaches_the_operators_own(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.sqlite")
    db.upsert_user(SUB, email=None, name=None, preferred_username=None, groups=[])
    with pytest.raises(ValueError):
        notify.save_prefs(db, SUB, ntfy_topic="operator-server-alarms")
    assert notify.prefs(db, SUB)["ntfy_topic"] != "operator-server-alarms"
    notify.save_prefs(db, SUB, ntfy_topic="mtg-operator-server-alarms")
    assert notify.prefs(db, SUB)["ntfy_topic"] == "mtg-operator-server-alarms"


@pytest.mark.parametrize("stack_options", [NTFY])
@pytest.mark.parametrize("quiet_for", [50, 59])
async def test_a_quiet_stream_sends_a_keepalive_before_nginx_cuts_it_and_outlasts_ntfys_45_seconds(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, quiet_for: int
) -> None:
    b, key = await _member(stack)
    s = Stream(stack, key)
    try:
        await s.start()
        stack.ntfy.say(id="o1", time=1, event="open", topic=key)
        assert (await s.line())["event"] == "open"
        await asyncio.sleep(0.02)
        real = time.monotonic
        monkeypatch.setattr(time, "monotonic", lambda: real() + quiet_for)
        assert (await s.line(timeout=0.5))["event"] == "keepalive"
    finally:
        monkeypatch.undo()
        await s.close()
        await b.aclose()


@pytest.mark.parametrize("stack_options", [NTFY])
async def test_changes_close_together_are_counted_once_after_a_short_delay(stack: Stack) -> None:
    counted: list[str] = []
    notifier = stack.gw.notifier

    def count(sub: str) -> dict[str, tuple[str, int, str]]:
        counted.append(sub)
        return {}

    notifier.watch_waiting(count)
    notifier.proposals_changed(SUB, "42")
    await asyncio.sleep(0.05)
    notifier.proposals_changed(SUB, "43")
    await notifier.drain()
    assert counted == [SUB]


@pytest.mark.parametrize("stack_options", [NTFY])
async def test_a_test_message_goes_to_the_phone_and_not_to_the_alerts_page(stack: Stack) -> None:
    b, _key = await _member(stack)
    try:
        await stack.gw.notifier.drain()
        kept = len(stack.h.db.gateway_alerts(SUB))
        sent = len(stack.ntfy.published)
        data = {"csrf": await b.csrf("/account/details"), "action": "notify_test"}
        r = await b.http.post("/account", data=data)
        assert r.status_code == 303, r.text
        await stack.gw.notifier.drain()
        assert len(stack.ntfy.published) == sent + 1
        assert len(stack.h.db.gateway_alerts(SUB)) == kept
    finally:
        await b.aclose()


def test_a_sign_ins_provider_tokens_never_show_when_it_is_printed() -> None:
    who = Identity(
        sub=SUB,
        email=None,
        name=None,
        preferred_username=None,
        groups=[],
        raw_claims={},
        idp_access_token="access-9f8e7d",
        idp_refresh_token="refresh-6c5b4a",
    )
    for shown in (repr(who), str(who), f"{who}"):
        assert "access-9f8e7d" not in shown and "refresh-6c5b4a" not in shown


async def test_a_refresh_answer_that_is_not_json_refuses_the_request_but_signs_nobody_out(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async def proxy_page(_request: object) -> Response:
        return Response("<html>maintenance</html>", media_type="text/html")

    idp.access_ttl = 1
    async with running(Harness(live(tmp_path), idp)) as h:
        token = await mcp_token(h)
        idp.app.router.routes.insert(0, Route("/application/o/token/", proxy_page, methods=["POST"]))
        r = await whoami(h, token)
        assert r.status_code == 503 and r.json()["error"] == "idp_unavailable", r.text
        assert h.db.idp_grants_for(SUB)
        del idp.app.router.routes[0]
        assert (await whoami(h, token)).status_code == 200


async def test_a_typical_providers_4_kb_id_token_logs_no_size_warning(
    tmp_path: Path, idp: FakeIdP, caplog: pytest.LogCaptureFixture
) -> None:
    idp.id_token_claims = {"profile_note": "n" * 2500}
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        padded = base64.b64encode(json.dumps(idp.id_token_claims).encode())
        assert 3 * 1024 < len(padded) < 4 * 1024
        with caplog.at_level(logging.WARNING):
            r = await _browser_signin(h)
        assert r.status_code == 302, r.text
        assert "unusually large" not in caplog.text


@pytest.mark.parametrize("size", [2000, 8192 - len("Authorization: Bearer \r\n") + 1, 20_000])
async def test_a_token_too_long_for_nginxs_8_kb_header_line_goes_in_a_post_body(size: int) -> None:
    asked: list[httpx.Request] = []

    def provider(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("openid-configuration"):
            base = "https://idp.test/o"
            return httpx.Response(
                200,
                json={
                    "issuer": base,
                    "authorization_endpoint": f"{base}/authorize",
                    "token_endpoint": f"{base}/token",
                    "jwks_uri": f"{base}/jwks",
                    "userinfo_endpoint": f"{base}/userinfo",
                },
            )
        asked.append(request)
        return httpx.Response(200, json={"sub": SUB})

    client = OIDCClient(
        "https://idp.test/o",
        "id",
        "secret",
        "https://mtg.test/auth/callback",
        "openid",
        http=httpx.AsyncClient(transport=httpx.MockTransport(provider)),
    )
    token = "t" * size
    try:
        assert await client.userinfo(token) == {"sub": SUB}
    except IdPUnavailable as exc:
        pytest.fail(str(exc))
    (sent,) = asked
    if size < 4000:
        assert sent.method == "GET" and sent.headers["authorization"] == f"Bearer {token}"
    else:
        assert sent.method == "POST" and "authorization" not in sent.headers
        assert token.encode() in sent.content


async def test_a_package_limit_above_the_50_rows_of_one_listing_page_is_refused(stack: Stack) -> None:
    token = await linked_user(stack)
    fits = structured(await call(stack.h, token, "list_card_packages", {"limit": 50}))
    assert fits["ok"] is True, fits
    over = structured(await call(stack.h, token, "list_card_packages", {"limit": 51}))
    assert over["ok"] is False and "50" in over["message"], over


@pytest.fixture
def held_apply(monkeypatch: pytest.MonkeyPatch) -> StackOptions:
    monkeypatch.setattr(decks_mod, "APPLY_WAIT_SECONDS", 0.2)
    return AUTO


async def test_only_a_browser_without_scripts_reloads_the_whole_page_while_applying(
    held_apply: StackOptions, stack: Stack
) -> None:
    h, ark = stack.h, stack.ark
    token, b = await _signed_in(stack)
    release = _hold(ark, lambda r: r.method == "PATCH")
    try:
        pid = await _propose(h, token, _add("Opt"))
        csrf = await b.csrf("/proposals")
        r = await b.http.post(
            "/proposals/select",
            data={"csrf": csrf, "action": "apply", "pick": pid, f"v_{pid}": "1", "back": "/proposals"},
        )
        hidden = dict(re.findall(r"name='([a-zA-Z_0-9-]+)' value='([^']*)'", r.text))
        hidden["shown"] = aged_stamp(h.settings, "select:user-1")
        r = await b.http.post("/proposals/apply", data=hidden)
        assert r.status_code == 303, r.text
        page = (await b.http.get(r.headers["location"])).text
        assert "/static/applied-live.js" in page
        fallbacks = re.findall(r"<noscript>.*?</noscript>", page, re.S)
        assert any("http-equiv='refresh'" in part for part in fallbacks)
        assert "http-equiv='refresh'" not in re.sub(r"<noscript>.*?</noscript>", "", page, flags=re.S)
    finally:
        release.set()
        await _until(lambda: h.db.get_proposal(pid, "user-1")["state"] != "applying")
        await b.aclose()
